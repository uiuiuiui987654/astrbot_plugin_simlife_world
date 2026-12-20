from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, StarTools
from astrbot.core.config.astrbot_config import AstrBotConfig
from astrbot.core.provider.entities import LLMResponse, ProviderRequest
from astrbot.core.star.filter.command import GreedyStr

from .core.context_injection import SmartContextInjector
from .core import chat_schedule as chat_schedule_events
from .core import migrations
from .core import character_assets
from .core import her_name
from .core import wardrobe
from .core import weather_override
from .core import (
    affection,
    diary,
    goods,
    model_usage,
)
from .core.generator import DailyPlanGenerator
from .core.image_renderer import ScheduleImageRenderer
from .core.interaction import InteractionService
from .core.long_term import LongTermTimelineStore
from .core.message_generator import ProactiveMessageGenerator
from .core.message_segmenter import ProactiveMessageSegmenter
from .core.persona import PersonaResolver
from .core.proactive import ProactivePolicy
from .core.reply_delay import (
    ReplyDelayCoordinator,
    ReplyDelayPolicy,
)
from .core.runtime import SchedulerRuntime
from .core.storage import PluginStorage
from .core.user_state import UserStateStore
from .core.utils import (
    format_plan,
)
from .core.view_api import LifeViewAPI
from .core.mixins.common import (
    _plugin_version,
)
from .core.mixins.runtime_state import RuntimeStateMixin
from .core.mixins.personal_network import PersonalNetworkMixin
from .core.mixins.planning import PlanningMixin
from .core.mixins.scheduling import SchedulingMixin
from .core.mixins.proactive import ProactiveMixin
from .core.mixins.interactions import InteractionsMixin
from .core.mixins.long_term import LongTermMixin
from .core.mixins.reply_delay import ReplyDelayMixin
from .core.mixins.incoming import IncomingMixin
from .core.mixins.group_chat import GroupChatMixin
from .core.mixins.group_reply import GroupReplyMixin
from .core.mixins.knowledge import KnowledgeMixin
from .core.mixins.life_context import LifeContextMixin
from .core.mixins.chat_activity import ChatActivityMixin
from .core.mixins.life_events import LifeEventsMixin
from .core.mixins.admin_commands import AdminCommandsMixin
from .core.mixins.llm_tools import LLMToolsMixin
from .core.mixins.user_commands import UserCommandsMixin
from .core.mixins.hooks import HooksMixin


def _free_text(value) -> str:
    """The rest of the command line (a GreedyStr argument); "" when nothing was given."""
    return value.strip() if isinstance(value, str) else ""


class SimLifeWorldPlugin(
    RuntimeStateMixin,
    PersonalNetworkMixin,
    PlanningMixin,
    SchedulingMixin,
    ProactiveMixin,
    InteractionsMixin,
    LongTermMixin,
    ReplyDelayMixin,
    IncomingMixin,
    GroupChatMixin,
    GroupReplyMixin,
    KnowledgeMixin,
    LifeContextMixin,
    ChatActivityMixin,
    LifeEventsMixin,
    AdminCommandsMixin,
    LLMToolsMixin,
    UserCommandsMixin,
    HooksMixin,
    Star,
):
    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.context = context
        self.config = config
        her_name.configure(config)
        self.data_dir = StarTools.get_data_dir("astrbot_plugin_simlife_world")
        self.storage = PluginStorage(self.data_dir)
        self.personas = PersonaResolver(context)
        self.plan_generator = DailyPlanGenerator(context, config, self.data_dir)
        self.travel = self.plan_generator.travel
        self.interactions = InteractionService(self.data_dir)
        self.user_states = UserStateStore(self.data_dir)
        self._interaction_lock = asyncio.Lock()
        self._interaction_task: asyncio.Task | None = None
        self._decision_task: asyncio.Task | None = None
        self.message_generator = ProactiveMessageGenerator(context, config, self.data_dir)
        delivery_settings = self.config.get("delivery_settings", {}) or {}
        self.message_segmenter = ProactiveMessageSegmenter(
            delivery_settings.get("segmented_reply_settings", {}) or {},
        )
        self.long_term = LongTermTimelineStore(self.data_dir)
        self.smart_context_injector = SmartContextInjector(
            self.config.get("smart_context_injection", {}) or {},
        )
        self.reply_delay_policy = ReplyDelayPolicy(
            self.config.get("reply_delay_settings", {}) or {},
        )
        self.reply_delay_coordinator = ReplyDelayCoordinator()
        self.image_renderer = ScheduleImageRenderer(
            self.data_dir,
            self.html_render,
            self.config.get("image_settings", {}) or {},
        )
        self.timezone = self._resolve_timezone()
        # 模型调用计数按插件时区算日期（不传 now 的调用也一样）
        model_usage.set_timezone(self.timezone)
        self.view_api = LifeViewAPI(self)
        self.view_api.register()
        self.policy = ProactivePolicy(config, self.storage, self.timezone)
        self.runtime = SchedulerRuntime(self.timezone)
        self.refresh_lock = asyncio.Lock()
        self.delivery_locks: dict[str, asyncio.Lock] = {}
        self._schedule_available_umos: set[str] = set()
        self._conversation_generations: dict[str, int] = {}
        self._conversation_activity_at: dict[str, datetime] = {}
        self._sleep_note_at: dict[str, datetime] = {}
        self._active_agent_counts: dict[str, int] = {}
        self._agent_release_tasks: set[asyncio.Task] = set()
        self._pending_agent_runs: dict[str, list] = {}
        self._agent_active_since: dict[str, datetime] = {}
        self._window_retry_counts: dict[tuple[str, str, str], int] = {}
        self._quiet_decisions: dict[str, tuple] = {}  # umo -> what the last "stay quiet" was based on
        self.renewal_attempts: dict[str, int] = {}
        self._personal_network_unavailable_logged = False
        # 聊天里的确定活动 / 菜谱变化自动补写进当天日程。
        self.chat_schedule_state = chat_schedule_events.ChatScheduleState(
            self.data_dir / "chat_schedule_state.json"
        )
        self._chat_schedule_tasks: set[asyncio.Task] = set()
        self._chat_schedule_lock = asyncio.Lock()

    def _resolve_timezone(self) -> ZoneInfo:
        try:
            name = str(self.context.get_config().get("timezone") or "Asia/Shanghai")
            return ZoneInfo(name)
        except Exception:
            logger.debug("[模拟人生] _resolve_timezone 出错，已忽略", exc_info=True)
            return ZoneInfo("Asia/Shanghai")

    @filter.event_message_type(
        filter.EventMessageType.GROUP_MESSAGE, priority=sys.maxsize
    )
    async def block_group_commands(self, event: AstrMessageEvent):
        """群聊里不执行 / 或 ／ 开头的指令。

        AstrBot 的唤醒检查会先把唤前缀（通常是 /）从 event.message_str 中剥离，
        所以必须同时检查未经修改的 message_obj.message_str，否则群聊指令会漏过。
        """
        return await self._do_block_group_commands(event=event)

    async def initialize(self) -> None:
        await self._cancel_stale_loops()
        previous_version = str(migrations.load_manifest(self.data_dir).get("plugin_version") or "")
        had_data = (self.data_dir / "plans.json").exists()
        try:
            # 升级旧格式的数据文件（先备份），必须在任何模块读文件之前
            await asyncio.to_thread(
                migrations.migrate_all,
                self.data_dir,
                plugin_version=_plugin_version(),
            )
        except Exception as exc:
            logger.warning("[模拟人生] 数据版本检查失败，继续使用原数据：%s", exc)
        await self.storage.load()
        try:
            # 明日控制台里手动设定的天气：之后排日程、看天气走势都按它来
            set_days = await asyncio.to_thread(weather_override.install, self.data_dir, self._now().date())
            if set_days:
                logger.info("[模拟人生] 已载入手动设定的天气 %s 天", set_days)
                # 今天的日程已经排好的话，天气跟着设定走（她聊天时说的就是日程里的天气）
                if weather_override.apply_to_plans(self.storage, self._now().date()):
                    await self.storage.save_plans()
        except Exception:
            logger.warning("[模拟人生] 读取手动设定的天气失败，先按模拟天气", exc_info=True)
        await self._normalize_loaded_timelines()
        await self.long_term.load()
        await self.image_renderer.cleanup()
        view_assets_dir = Path(__file__).resolve().parent / "views" / "life" / "assets"
        try:
            custom_characters = await asyncio.to_thread(
                character_assets.sync_character_assets,
                self.config,
                self.data_dir,
                view_assets_dir,
            )
            wardrobe.set_custom_character_sources(
                custom_characters,
                rotation_seconds=int(
                    (self.config.get("character_settings", {}) or {}).get(
                        "rotation_seconds", 86400
                    )
                    or 86400
                ),
            )
            if custom_characters:
                logger.info(
                    "[模拟人生] 已加载自定义角色立绘 %s 个槽位 / %s 张图片",
                    len(custom_characters),
                    sum(len(value) for value in custom_characters.values()),
                )
        except Exception as exc:
            logger.warning("[模拟人生] 自定义角色立绘加载失败：%s", exc)
            wardrobe.set_custom_character_sources(None)
        schedule_settings = self.config.get("schedule_settings", {}) or {}
        generate_time = str(schedule_settings.get("generate_time", "00:00"))  # same as the settings page
        self.runtime.start(generate_time, self._daily_refresh)
        self.runtime.scheduler.add_job(
            self._check_needs, "interval", hours=1, id="pvd:self-care", replace_existing=True
        )
        await self._refresh_all(force=False)
        # Start unconditionally so toggling "即时互动" in the panel works without a reload.
        self._interaction_task = asyncio.create_task(self._interaction_loop())
        self._decision_task = asyncio.create_task(self._decision_loop())
        self._upgrade_notice_task = self._start_upgrade_notice(previous_version, had_data)
        self._warn_group_reply_conflicts()
        logger.info("[模拟人生] 已就绪，时区 %s", self.timezone.key)

    async def terminate(self) -> None:
        """Unregister the panel API, stop every job and background task, then persist state."""
        self.context.registered_web_apis[:] = [
            api for api in self.context.registered_web_apis if getattr(api[1], "__self__", None) is not self.view_api
        ]
        self.runtime.stop()
        loops = [
            task
            for task in (self._interaction_task, self._decision_task, getattr(self, "_upgrade_notice_task", None))
            if task is not None
        ]
        self._interaction_task = self._decision_task = self._upgrade_notice_task = None
        await self._cancel_tasks(loops)
        await self._cancel_stale_loops()
        await self._cancel_tasks(self._chat_schedule_tasks)
        await self._cancel_tasks(list(self._chime_task_map().values()))
        self.reply_delay_coordinator.clear()
        await self._cancel_tasks(self._agent_release_tasks)
        await self.storage.save_plans()
        await self.storage.save_sessions()

    @staticmethod
    async def _cancel_tasks(tasks) -> None:
        pending = tuple(tasks)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

    # ------------------------------------------------------- 发言机会（自主决定）

    # ------------------------------------------------------------- interactions

    @filter.event_message_type(filter.EventMessageType.PRIVATE_MESSAGE, priority=999)
    async def on_friend_message(self, event: AstrMessageEvent) -> None:
        await self._handle_incoming(event)

    @filter.event_message_type(filter.EventMessageType.GROUP_MESSAGE, priority=998)
    async def on_group_message(self, event: AstrMessageEvent) -> None:
        await self._handle_incoming(event)

    @filter.on_agent_begin()
    async def mark_agent_active(self, event: AstrMessageEvent, _run_context) -> None:
        umo = event.unified_msg_origin
        self._active_agent_counts[umo] = self._active_agent_counts.get(umo, 0) + 1
        self._mark_conversation_activity(umo)
        # 模型报错（role=err）时 AstrBot 不调用 on_agent_done，这里登记本轮，出错也能释放
        self._begin_agent_run(event)

    @filter.on_agent_done()
    async def defer_agent_release(
        self,
        event: AstrMessageEvent,
        _run_context,
        _response: LLMResponse | None,
    ) -> None:
        return await self._do_defer_agent_release(event=event, _run_context=_run_context, _response=_response)

    @filter.on_waiting_llm_request()
    async def queue_reply_delay(self, event: AstrMessageEvent) -> None:
        await self._prepare_reply_delay(event)

    @filter.on_llm_request()
    async def inject_life_state(
        self, event: AstrMessageEvent, req: ProviderRequest
    ) -> None:
        return await self._do_inject_life_state(event=event, req=req)

    # ------------------------------------------------------------ 对话回顾

    @filter.on_decorating_result(priority=90000)
    async def humanize_outgoing(self, event: AstrMessageEvent) -> None:
        return await self._do_humanize_outgoing(event=event)

    @filter.on_llm_response()
    async def track_delayed_llm_response(
        self,
        event: AstrMessageEvent,
        response: LLMResponse | None,
    ) -> None:
        return await self._do_track_delayed_llm_response(event=event, response=response)

    @filter.after_message_sent()
    async def maybe_schedule_chat_activity(self, event: AstrMessageEvent) -> None:
        """确认聊天文字已发出后，记录生活跟进并判断是否需要补写日程。"""
        return await self._do_maybe_schedule_chat_activity(event=event)

    @filter.after_message_sent()
    async def mark_active_conversation(self, event: AstrMessageEvent) -> None:
        return await self._do_mark_active_conversation(event=event)

    @filter.llm_tool(name="look_up")
    async def look_up(self, event: AstrMessageEvent, query: str, context: str = "") -> str:
        """聊天里碰到你不认识、拿不准的游戏、梗、黑话、术语、人名、新闻时调用：先翻你记过的资料，没有再上网查，查到的会记住。不认识就查，别硬接、别瞎猜。

        Args:
            query (string): 要查的词或短语，例如「战雷」「PvZ杂交版」。
            context (string): 这个词出现的那句聊天原话，帮你挑对意思，可留空。
        """
        return await self._do_look_up(event=event, query=query, context=context)

    @filter.llm_tool(name="get_daily_schedule")
    async def get_daily_schedule(self, event: AstrMessageEvent) -> str:
        """取出她今天完整的日程、穿搭和此刻在做的事。"""
        if not self._schedule_available_for_umo(event.unified_msg_origin):
            return "日程功能只在私聊里用，群聊中不提供日程查询。"
        _, plan = await self._ensure_plan_for_umo(event.unified_msg_origin)
        if plan.status != "ok":
            return "今天还没有日程，也没有穿搭。"
        return format_plan(plan, self._now())

    @filter.llm_tool(name="query_cookbook")
    async def query_cookbook(self, event: AstrMessageEvent, query: str = "") -> str:
        """在私聊里回答一道菜能不能做、缺什么，或根据冰箱推荐可制作的菜时调用。

        Args:
            query (str): 菜名，或空格分隔的食材、调料、餐次及菜系关键词。留空查看当前可制作的菜。
        """
        return await self._do_query_cookbook(event, query)

    @filter.llm_tool(name="query_shopping_list")
    async def query_shopping_list(self, event: AstrMessageEvent) -> str:
        """在私聊里查询当前角色的待采购食材及预计入库时间。"""
        return await self._do_manage_recipe_shopping(event)

    @filter.llm_tool(name="set_future_outfit")
    async def set_future_outfit(
        self,
        event: AstrMessageEvent,
        when: str,
        outfit: str,
        accessories: str = "",
    ) -> str:
        """当主人指定未来某天的穿搭、衣服或配饰时调用。

        Args:
            when (str): 日期，支持今天/明天/后天或 YYYY-MM-DD。
            outfit (str): 明确的衣服、裙裤、鞋子等穿搭要求。
            accessories (str): 耳饰、项链、发饰等配饰要求，可留空。
        """
        return await self._do_set_future_outfit(event=event, when=when, outfit=outfit, accessories=accessories)

    @filter.llm_tool(name="take_selfie")
    async def take_selfie(
        self, event: AstrMessageEvent, action: str = ""
    ) -> str:
        """想给主人看现在的自己时调用。

        Args:
            action (string): 想拍的表情、姿势或想展示的东西，可留空。
        """
        return await self._do_take_selfie(event=event, action=action)

    @filter.llm_tool(name="request_money")
    async def request_money(
        self, event: AstrMessageEvent, amount: float, reason: str = ""
    ) -> str:
        """当你想向主人要点钱时调用。

        Args:
            amount (number): 金额，单位元，最多 1000。
            reason (string): 要钱的理由，可留空。
        """
        return await self._do_request_money(event=event, amount=amount, reason=reason)

    @filter.llm_tool(name="spend_money")
    async def spend_money(
        self, event: AstrMessageEvent, amount: float, reason: str = ""
    ) -> str:
        """花自己钱包里的钱买东西或支付开销。

        Args:
            amount (number): 金额，单位元，单次最多 500。
            reason (string): 花在哪儿，可留空。
        """
        return await self._do_spend_money(event=event, amount=amount, reason=reason)

    @filter.llm_tool(name="browse_goods")
    async def browse_goods(
        self, event: AstrMessageEvent, category: str = ""
    ) -> str:
        """浏览可购买的商品，可按分类筛选。

        Args:
            category (string): 分类，例如饮品、书籍、数码、穿搭；留空看全部。
        """
        if not self._schedule_available_for_umo(event.unified_msg_origin):
            return "群聊里不能逛商店，私聊再说。"
        items = goods.list_goods(category, limit=80)
        if not items:
            return "这个分类下暂时没有商品。"
        return "商店里有：\n" + goods.format_goods(items)

    @filter.llm_tool(name="buy_goods")
    async def buy_goods(
        self,
        event: AstrMessageEvent,
        goods_id: str,
        quantity: int = 1,
    ) -> str:
        """购买商品时调用。

        Args:
            goods_id (string): 商品 id，可用 browse_goods 获得。
            quantity (number): 购买数量，默认 1。
        """
        return await self._do_buy_goods(event=event, goods_id=goods_id, quantity=quantity)

    @filter.llm_tool(name="use_item")
    async def use_item(
        self, event: AstrMessageEvent, item: str
    ) -> str:
        """使用自己的物品，例如喝奶茶、吃拉面、穿新衣服、摆弄相机。

        Args:
            item (string): 物品名称。
        """
        return await self._do_use_item(event=event, item=item)

    @filter.llm_tool(name="place_item")
    async def place_item(
        self, event: AstrMessageEvent, item: str, room: str
    ) -> str:
        """把物品摆到家里的房间，例如相机摆在书房。

        Args:
            item (string): 物品名称。
            room (string): 房间名称，例如书房、客厅。
        """
        return await self._do_place_item(event=event, item=item, room=room)

    @filter.llm_tool(name="change_home")
    async def change_home(
        self,
        event: AstrMessageEvent,
        target: str,
        action: str = "换内容",
        content: str = "",
        room: str = "",
        picture: str = "",
    ) -> str:
        """改动家里的布置，改完家里真的会变：把墙上的画、照片换成别的内容，给床单、沙发、地毯这些换颜色花色，重刷墙面、换地板，把家具挪到别的房间、收起来、放回，或恢复原样。你决定要换，或者答应了他要换的时候，当场调用，不要只在嘴上说「回头换」。

        Args:
            target (string): 要改动的东西，带上房间更准，例如 卧室的月亮挂画、客厅的装饰画、床单、客厅的沙发、卧室的墙、书房的地板。
            action (string): 换内容、挪动、收起、放回、恢复原样 之一。
            content (string): 换内容时，新的画面或样子，照他/你说的原话写，例如 我俩的合照、海边日落的油画；家具和墙面地板写颜色、花色或材质，例如 浅蓝色条纹、奶白色、木地板。
            room (string): 挪动时的目标房间，例如 书房。
            picture (string): 可选，新画面的英文描述（画什么、什么色调），用来画出真实的画面。
        """
        return await self._do_change_home(
            event=event, target=target, action=action, content=content, room=room, picture=picture
        )

    @filter.llm_tool(name="recall_life")
    async def recall_life(
        self,
        event: AstrMessageEvent,
        days: int = 7,
        keyword: str = "",
    ) -> str:
        """回忆过去几天的日记和生活统计，可按关键词筛选。

        Args:
            days (number): 回忆最近几天，1-60，默认 7。
            keyword (string): 关键词，可留空。
        """
        return await self._do_recall_life(event=event, days=days, keyword=keyword)

    @filter.llm_tool(name="drive_self")
    async def drive_self(
        self, event: AstrMessageEvent, destination: str = "兜风"
    ) -> str:
        """你想自己开车出门时调用。

        Args:
            destination (string): 目的地，默认兜风。
        """
        return await self._do_drive_self(event=event, destination=destination)

    @filter.llm_tool(name="write_diary")
    async def write_diary(
        self, event: AstrMessageEvent, text: str
    ) -> str:
        """把今天的一件事或心情写进日记。

        Args:
            text (string): 要写进日记的内容。
        """
        return await self._do_write_diary(event=event, text=text)

    @filter.llm_tool(name="read_book")
    async def read_book(
        self, event: AstrMessageEvent, book: str, chapter: int = 0
    ) -> str:
        """翻看一本书的内容。

        Args:
            book (string): 书名或 id。
            chapter (number): 第几章；为 0 时接着上次读。
        """
        return await self._do_read_book(event=event, book=book, chapter=chapter)

    @filter.llm_tool(name="add_reading_note")
    async def add_reading_note(
        self,
        event: AstrMessageEvent,
        book: str,
        note: str,
    ) -> str:
        """给正在读的书留一句笔记或感想。

        Args:
            book (string): 书名或 id。
            note (string): 笔记或感想。
        """
        return await self._do_add_reading_note(event=event, book=book, note=note)

    @filter.llm_tool(name="set_savings_goal")
    async def set_savings_goal_tool(
        self,
        event: AstrMessageEvent,
        name: str,
        target: float,
        wish: str = "",
    ) -> str:
        """给自己设置一个存钱目标，例如相机 500。

        Args:
            name (string): 目标名称，例如相机。
            target (number): 目标金额，单位元。
            wish (string): 攒够后想让主人实现的事，可留空。
        """
        return await self._do_set_savings_goal_tool(event=event, name=name, target=target, wish=wish)

    @filter.llm_tool(name="request_goal_reward")
    async def request_goal_reward(self, event: AstrMessageEvent) -> str:
        """存款目标达成后，向主人提出实现愿望的请求。"""
        return await self._do_request_goal_reward(event=event)

    @filter.llm_tool(name="get_long_term_timeline")
    async def get_long_term_timeline(self, event: AstrMessageEvent) -> str:
        """取出她所有已经确定的长期阶段（学期、项目等）。"""
        return await self._do_get_long_term_timeline(event=event)

    @filter.llm_tool(name="add_schedule_requirement")
    async def add_schedule_requirement_tool(
        self,
        event: AstrMessageEvent,
        start_date: str,
        end_date: str,
        requirement: str,
    ) -> str:
        """管理员明确要求时才调用：给以后某几天的日程预先留一条要求，在那几天第一次排日程时生效。

        Args:
            start_date(string): 从哪天开始，可写 YYYY-MM-DD、MM-DD 或 DD。
            end_date(string): 到哪天结束，格式同上；省略的年、月按开始日期往后推。
            requirement(string): 这些天排日程时要照顾的要求，500 字以内。
        """
        if not self._schedule_available_for_umo(event.unified_msg_origin):
            return "日程功能只在私聊里用，群聊中不能修改日程要求。"
        return await self._add_schedule_requirement(
            event,
            f"{str(start_date).strip()}..{str(end_date).strip()}",
            requirement,
        )

    @filter.command_group("模拟人生")
    def simlife_group(self):
        """插件本身的设置与工具；只输入组名会列出可用的子命令。"""
        pass

    @simlife_group.command("订阅会话")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def subscribe_session(self, event: AstrMessageEvent):
        """让她在这个聊天里主动找你。"""
        yield event.plain_result(await self._cmd_subscribe(event))

    @simlife_group.command("递东西")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def accept_pending_gift(self, event: AstrMessageEvent):
        """点击按钮失效时，用命令接受最近的递东西动作。"""
        async for result in self._do_accept_pending_gift(event=event):
            yield result

    @simlife_group.command("清空待处理")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def clear_pending_gift(self, event: AstrMessageEvent):
        """清空当前人格的待处理递东西动作。"""
        async for result in self._do_clear_pending_gift(event=event):
            yield result

    @simlife_group.command("钱包")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def show_wallet(self, event: AstrMessageEvent):
        """查看当前人格的钱包余额和最近收支。"""
        async for result in self._do_show_wallet(event=event):
            yield result

    @simlife_group.command("快递")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def show_deliveries(self, event: AstrMessageEvent):
        """查看正在配送的订单。"""
        async for result in self._do_show_deliveries(event=event):
            yield result

    @simlife_group.command("流水")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def show_money_ledger(self, event: AstrMessageEvent):
        """查看最近 10 条收支记录。"""
        async for result in self._do_show_money_ledger(event=event):
            yield result

    @simlife_group.command("存款目标")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def set_savings_goal_command(self, event: AstrMessageEvent):
        """设置存款目标：/模拟人生 存款目标 相机 500"""
        async for result in self._do_set_savings_goal_command(event=event):
            yield result

    @simlife_group.command("存款")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def show_savings_goal(self, event: AstrMessageEvent):
        """查看当前存款目标进度。"""
        async for result in self._do_show_savings_goal(event=event):
            yield result

    @simlife_group.command("商品")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def show_goods(self, event: AstrMessageEvent):
        """查看商店商品：/模拟人生 商品 书籍"""
        async for result in self._do_show_goods(event=event):
            yield result

    @simlife_group.command("物品")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def show_possessions(self, event: AstrMessageEvent):
        """查看她已经拥有的东西。"""
        async for result in self._do_show_possessions(event=event):
            yield result

    @simlife_group.command("使用")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def use_item_command(self, event: AstrMessageEvent):
        """使用物品：/模拟人生 使用 奶茶"""
        async for result in self._do_use_item_command(event=event):
            yield result

    @simlife_group.command("摆放")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def place_item_command(self, event: AstrMessageEvent):
        """摆放物品：/模拟人生 摆放 相机 书房"""
        async for result in self._do_place_item_command(event=event):
            yield result

    @simlife_group.command("好感")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def show_affection(self, event: AstrMessageEvent):
        """查看当前人格与主人的好感度。"""
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            text = affection.format_status(self.data_dir, persona.id)
        except Exception as exc:
            logger.warning("[模拟人生] 好感查询失败: %s", exc)
            yield event.plain_result("好感度暂时无法读取。")
            return
        yield event.plain_result(text)

    @simlife_group.command("称呼")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def set_nickname(self, event: AstrMessageEvent):
        """设置她对主人的称呼：/模拟人生 称呼 老板"""
        async for result in self._do_set_nickname(event=event):
            yield result

    @simlife_group.command("周报")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def show_weekly_report(self, event: AstrMessageEvent):
        """查看最近 7 天的生活周报。"""
        async for result in self._do_show_weekly_report(event=event):
            yield result

    @simlife_group.command("年总结")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def show_yearly_report(self, event: AstrMessageEvent):
        """查看最近一年的生活总结。"""
        async for result in self._do_show_yearly_report(event=event):
            yield result

    @simlife_group.command("月报")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def show_monthly_report(self, event: AstrMessageEvent):
        """查看最近 30 天的生活月报。"""
        async for result in self._do_show_monthly_report(event=event):
            yield result

    @simlife_group.command("日记")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def show_diary(self, event: AstrMessageEvent):
        """查看最近的日记。"""
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            entries = diary.list_entries(self.data_dir, persona.id, limit=6)
        except Exception as exc:
            logger.warning("[模拟人生] 日记查询失败: %s", exc)
            yield event.plain_result("日记暂时无法读取。")
            return
        yield event.plain_result(diary.format_entries(entries))

    @simlife_group.command("读书")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def read_book_command(self, event: AstrMessageEvent):
        """读书：/模拟人生 读书 云层以下"""
        async for result in self._do_read_book_command(event=event):
            yield result

    @simlife_group.command("书架")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def show_bookshelf(self, event: AstrMessageEvent):
        """查看她拥有的书和阅读进度。"""
        async for result in self._do_show_bookshelf(event=event):
            yield result

    @simlife_group.command("笔记")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def show_reading_notes(self, event: AstrMessageEvent):
        """查看读书笔记。"""
        async for result in self._do_show_reading_notes(event=event):
            yield result

    @simlife_group.command("给钱")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def give_money(self, event: AstrMessageEvent):
        """主人给当前人格一笔钱：/模拟人生 给钱 100"""
        async for result in self._do_give_money(event=event):
            yield result

    @simlife_group.command("测试按钮")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def create_test_pending_gift(self, event: AstrMessageEvent):
        """创建一个测试用待处理按钮，方便验证观察窗前端。"""
        async for result in self._do_create_test_pending_gift(event=event):
            yield result

    @simlife_group.command("平台测试")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def platform_test(self, event: AstrMessageEvent):
        """在当前聊天测试文字和图片的几种发送方式，结果记入 /模拟人生 自检。"""
        async for result in self._do_platform_test(event=event):
            yield result

    @simlife_group.command("预设")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def apply_preset(self, event: AstrMessageEvent, name: str = ""):
        """一键调整打扰程度：轻度 / 标准 / 沉浸；不带参数时列出各档说明。"""
        yield event.plain_result(self._cmd_preset(name))

    @simlife_group.command("待跟进")
    async def list_followups(self, event: AstrMessageEvent):
        """看看她记着要问你的事（只对当前私聊有效）。"""
        yield event.plain_result(self._cmd_followups(event.unified_msg_origin))

    @simlife_group.command("喜好")
    async def list_owner_profile(self, event: AstrMessageEvent):
        """看看她记得你的哪些喜好和忌口。"""
        yield event.plain_result(self._cmd_owner_profile())

    @simlife_group.command("自检")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def self_check(self, event: AstrMessageEvent):
        """查看当前会话的模拟人生隐私与主动消息配置。"""
        async for result in self._do_self_check(event=event):
            yield result

    @filter.command("回复延迟")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def reply_delay_command(self, event: AstrMessageEvent, action: str):
        yield event.plain_result(await self._cmd_reply_delay(event, action))

    @filter.command_group("日程")
    def daily_group(self):
        """今天的日程与穿搭；只输入组名会列出可用的子命令。"""
        pass

    @daily_group.command("要求")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def add_schedule_requirement_command(
        self,
        event: AstrMessageEvent,
        date_range: str,
        requirement=GreedyStr,
    ):
        """给以后某几天预留一条排日程时的要求。"""
        yield event.plain_result(
            await self._add_schedule_requirement(event, date_range, requirement)
        )

    @daily_group.command("查看")
    async def show_schedule(self, event: AstrMessageEvent):
        """看今天的时间线（图片）。"""
        for result in await self._cmd_show_schedule(event):
            yield result

    @daily_group.command("穿搭")
    async def show_outfit(self, event: AstrMessageEvent):
        """看今天的穿搭（图片）。"""
        for result in await self._cmd_show_outfit(event):
            yield result

    @daily_group.command("菜单")
    async def show_food_menu(self, event: AstrMessageEvent):
        """查看今天的菜品、在家做饭/外食安排和采购清单。"""
        async for result in self._do_show_food_menu(event=event):
            yield result

    @daily_group.command("菜谱")
    async def show_cookbook(self, event: AstrMessageEvent, query=GreedyStr):
        """按菜名、食材或菜系查当前冰箱能做什么，也会列出缺料。"""
        yield event.plain_result(await self._do_query_cookbook(event, query if isinstance(query, str) else ""))

    @daily_group.command("采购")
    async def cooking_shopping_command(self, event: AstrMessageEvent, action: str = "", name=GreedyStr):
        """查看当前角色的采购清单，管理员可用「加入 菜名」或「移除 食材名」修改。"""
        yield event.plain_result(await self._do_manage_recipe_shopping(
            event, action, name if isinstance(name, str) else "",
        ))

    @daily_group.command("旅行")
    async def travel_command(
        self, event: AstrMessageEvent, action: str = "", target=GreedyStr
    ):
        """查看当前旅行；管理员可用「旅行 规划 <目的地> [日期] [天数]」或「旅行 取消」。

        不带参数时显示正在进行的旅行或下一趟行程；「目的地」列出可选城市。
        """
        if not self._schedule_available_for_umo(event.unified_msg_origin):
            yield event.plain_result("日程功能只在私聊里用，群聊中不提供旅行日程。")
            return
        yield event.plain_result(
            await self._handle_travel_command(event, action, str(target or ""))
        )

    @daily_group.command("重写")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def rewrite_schedule(self, event: AstrMessageEvent, extra=GreedyStr):
        """把今天的日程和穿搭整个重排一遍。"""
        yield event.plain_result(await self._cmd_rewrite_all(event, _free_text(extra) or None))

    @daily_group.command("重写日程")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def rewrite_daily_timeline(self, event: AstrMessageEvent, extra=GreedyStr):
        """主题、心情和穿搭不动，只重排今天的时间线。"""
        yield event.plain_result(await self._cmd_rewrite_part(event, _free_text(extra) or None, part="schedule"))

    @daily_group.command("重写穿搭")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def rewrite_daily_outfit(self, event: AstrMessageEvent, extra=GreedyStr):
        """今天的日程不动，只换一套穿搭。"""
        yield event.plain_result(await self._cmd_rewrite_part(event, _free_text(extra) or None, part="outfit"))

    @filter.command_group("大时间表")
    def long_term_group(self):
        """学期、项目等长期安排；只输入组名会列出可用的子命令。"""
        pass

    @long_term_group.command("生成")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def long_term_generate(self, event: AstrMessageEvent, requirements=GreedyStr):
        """按一句话的要求，接着现有安排往后起草。"""
        yield event.plain_result(await self._cmd_long_term_generate(event, _free_text(requirements) or None))

    @long_term_group.command("导入")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def long_term_import(self, event: AstrMessageEvent, content=GreedyStr):
        """用一段 JSON 建草稿，批准后会替换现有的全部阶段。"""
        content = _free_text(content)
        if not content:
            yield event.plain_result("用法：/大时间表 导入 <JSON>")
            return
        yield event.plain_result(await self._cmd_long_term_import(event, content))

    @long_term_group.command("草稿")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def long_term_draft(self, event: AstrMessageEvent):
        """看还没批准的长期安排草稿。"""
        for result in await self._cmd_long_term_draft(event):
            yield result

    @long_term_group.command("批准")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def long_term_approve(self, event: AstrMessageEvent):
        """采用草稿，并按新安排重排今天。"""
        yield event.plain_result(await self._cmd_long_term_approve(event))

    @long_term_group.command("拒绝")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def long_term_reject(self, event: AstrMessageEvent, feedback=GreedyStr):
        """不要这份草稿；附上修改意见就按意见重新起草。"""
        yield event.plain_result(await self._cmd_long_term_reject(event, _free_text(feedback) or None))

    @long_term_group.command("列表")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def long_term_list(self, event: AstrMessageEvent):
        """列出所有已确定的长期阶段。"""
        for result in await self._cmd_long_term_list(event):
            yield result

    @long_term_group.command("查看")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def long_term_view(
        self, event: AstrMessageEvent, stage_id: str | None = None
    ):
        """看某个阶段：不带参数看当前阶段，也可以给 ID、名称或能唯一确定它的一部分。"""
        for result in await self._cmd_long_term_view(event, stage_id):
            yield result

    @long_term_group.command("重生成")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def long_term_regenerate(self, event: AstrMessageEvent, requirements=GreedyStr):
        """从今天起整个重新规划，生成替换全部阶段的草稿。"""
        yield event.plain_result(await self._cmd_long_term_regenerate(event, _free_text(requirements) or None))

    @filter.command_group("主动消息")
    def proactive_group(self):
        """她主动找你聊天的相关操作；只输入组名会列出可用的子命令。"""
        pass

    @proactive_group.command("状态")
    async def proactive_status(self, event: AstrMessageEvent):
        yield event.plain_result(await self._cmd_proactive_status(event))

    @proactive_group.command("立即")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def trigger_now(self, event: AstrMessageEvent):
        yield event.plain_result(await self._cmd_proactive_now(event))

    @proactive_group.command("执行时间")
    async def proactive_execution_times(self, event: AstrMessageEvent):
        yield event.plain_result(await self._cmd_proactive_times(event))
