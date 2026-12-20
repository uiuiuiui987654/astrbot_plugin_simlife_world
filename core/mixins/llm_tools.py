"""Bodies of the LLM tools (money, goods, books, outfit, selfies, memory …).

The decorated handlers stay in ``main.py`` (AstrBot reads their signatures and
docstrings); they forward here.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import timedelta

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, MessageChain
from astrbot.api.message_components import Image

from .. import her_name
from .. import platforms
from .. import (
    books,
    camera_photo,
    cooking,
    diary,
    garage,
    goods,
    home_art,
    home_change,
    home_decor,
    kitchen_store,
    money,
    view_state,
    weekly,
)
from ..interaction import InteractionService
from ..message_generator import at_home
from .admin_commands import rebase_rewrite
from .planning import MAX_REQUIREMENT_SPAN_DAYS, MAX_REQUIREMENTS_PER_DAY
from ..models import (
    ScheduleRequirement,
)
from ..schedule_edit import insert_garage_trip
from ..proactive import session_kind
from ..utils import (
    parse_schedule_date_range,
)

SELFIE_TAGS = "selfie, looking at viewer, holding a phone"



class LLMToolsMixin:
    async def _do_query_cookbook(self, event: AstrMessageEvent, query: str = "") -> str:
        if session_kind(event.unified_msg_origin) != "friend":
            return "请在私聊里查询冰箱库存和可做的菜。"
        if not isinstance(query, str):
            return "请提供菜名或食材关键词。"
        if len(query) > 120:
            return "搜索词请精简到 120 字以内。"
        try:
            settings = InteractionService.settings(self._interaction_settings())
            return await asyncio.to_thread(
                cooking.cookbook_reply, self.plan_generator.food, query, self._now(),
                reserve=settings["consume_ingredients"],
            )
        except (cooking.RecipeDataError, kitchen_store.KitchenDataError) as exc:
            return str(exc)
        except (OSError, ValueError, TypeError):
            logger.debug("[模拟人生] 查询菜谱失败", exc_info=True)
            return "菜谱和冰箱暂时读不到，请稍后再查。"

    async def _do_manage_recipe_shopping(
        self, event: AstrMessageEvent, action: str = "", name: str = "",
    ) -> str:
        if session_kind(event.unified_msg_origin) != "friend":
            return "请在私聊里查看或修改采购清单。"
        name = name.strip()
        usage = "用「/日程 采购」查看清单，「/日程 采购 加入 菜名」补齐缺项，或「/日程 采购 移除 食材名」。"
        if action in ("", "查看"):
            if name:
                return usage
        elif action in ("加入", "移除"):
            if not name:
                return usage
            if not event.is_admin():
                return "只有管理员可以修改采购清单。"
        else:
            return usage
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            if not persona.id:
                return "当前私聊没有可用的角色采购清单。"
            food = self.plan_generator.food
            now = self._now()
            enabled = cooking.shopping_requests_enabled(self.config.get("food_settings") or {})
            if action in ("", "查看"):
                await asyncio.to_thread(food.settle, now)
                names, next_at = await asyncio.to_thread(food.shopping_status, persona.id, now)
                if not names:
                    return "采购清单为空。"
                if not enabled:
                    status = "日程采购已关闭。"
                elif next_at is None:
                    status = "暂时无法核对采购日程。"
                elif next_at:
                    status = f"预计 {next_at.replace('T', ' ')} 入库。"
                else:
                    status = "暂无已安排的买菜日程。"
                return f"待采购（{len(names)} 项）：{'、'.join(names)}\n{status}"

            settings = InteractionService.settings(self._interaction_settings())
            result = await asyncio.to_thread(
                cooking.change_recipe_shopping, food, persona.id, now,
                dish=name if action == "加入" else "",
                remove=name if action == "移除" else "",
                allow_add=enabled, reserve=settings["consume_ingredients"],
            )
            if not result["ok"]:
                return result["error"]
            if action == "移除":
                removed = result["removed"]
                return f"已从采购清单移除{'、'.join(removed)}。" if removed else "清单里没有这项食材。"
            if result.get("ready"):
                return "这道菜的食材和调料已齐全。"
            added = result["added"]
            return f"已加入采购清单：{'、'.join(added)}。" if added else "这道菜的缺项已在采购清单里。"
        except (cooking.RecipeDataError, kitchen_store.KitchenDataError) as exc:
            return str(exc)
        except (OSError, ValueError, TypeError):
            logger.debug("[模拟人生] 处理采购清单失败", exc_info=True)
            return "采购清单暂时无法处理，请稍后再试。"

    async def _do_set_future_outfit(self, event: AstrMessageEvent, when: str, outfit: str, accessories: str='') -> str:
        if not self._schedule_available_for_umo(event.unified_msg_origin):
            return "群聊里不记录未来穿搭，私聊再说。"
        today = self._now().date()
        when_text = str(when or "").strip()
        aliases = {
            "今天": 0,
            "今日": 0,
            "明天": 1,
            "明日": 1,
            "后天": 2,
            "后日": 2,
        }
        try:
            if when_text in aliases:
                start = end = today + timedelta(days=aliases[when_text])
            else:
                start, end = parse_schedule_date_range(when_text, today)
        except ValueError as exc:
            return f"日期无法识别：{exc}。"
        outfit_text = str(outfit or "").strip()
        accessories_text = str(accessories or "").strip()
        if not outfit_text and not accessories_text:
            return "穿搭要求不能为空。"
        if end < today:
            return "只能记录今天或之后的穿搭。"
        start = max(start, today)  # 已经过去的日子不用管
        span = (end - start).days + 1
        if span > MAX_REQUIREMENT_SPAN_DAYS:
            return f"一次最多记 {MAX_REQUIREMENT_SPAN_DAYS} 天的穿搭。"
        if len(outfit_text) + len(accessories_text) > 500:
            return "穿搭要求太长了，精简到 500 字以内。"
        persona = await self.personas.resolve(event.unified_msg_origin)
        requirement_text = (
            f"【仅限穿搭，不要改动日程】{start.isoformat()} 至 {end.isoformat()}："
            f"{outfit_text or '保持日常穿搭'}"
            + (f"；配饰：{accessories_text}" if accessories_text else "")
            + "。耳鳍、尾巴等身体特征保持不变。"
        )
        # 日程要求只在某天第一次排日程时读；已经排好的日子（比如今天）存了也用不上，
        # 所以这些日子直接重写穿搭，只给还没排的日子留要求
        planned: list = []
        for offset in range(span):
            target = start + timedelta(days=offset)
            existing = self.storage.get_plan(target.isoformat(), persona.id)
            if existing is not None and existing.status == "ok":
                planned.append(target)
            elif len(self.storage.active_schedule_requirements(persona.id, target)) >= MAX_REQUIREMENTS_PER_DAY:
                return f"{target.isoformat()} 已有太多日程要求，无法再记录。"
        item = None
        if len(planned) < span:
            try:
                item = ScheduleRequirement(
                    id=uuid.uuid4().hex[:12],
                    persona_id=persona.id,
                    start_date=start.isoformat(),
                    end_date=end.isoformat(),
                    requirement=requirement_text,
                    created_at=self._now().isoformat(),
                    consumed_dates=tuple(day.isoformat() for day in planned),
                )
            except ValueError:
                return "穿搭要求太长了，精简一点再说。"
        changed: list[str] = []
        for target in planned:
            if not await self._apply_outfit_now(persona, target, requirement_text):
                done = f"已经把 {'、'.join(changed)} 的穿搭换好了；" if changed else ""
                return f"{done}{target.isoformat()} 的穿搭这次没换成，原来的保持不变，等会儿再试。"
            changed.append(target.isoformat())
        replies = []
        if changed:
            replies.append(f"已经把 {'、'.join(changed)} 的穿搭换好了。")
        if item is not None:
            self.storage.schedule_requirements[item.id] = item
            try:
                await self.storage.save_plans()
            except Exception as exc:
                self.storage.schedule_requirements.pop(item.id, None)
                logger.warning(
                    "[模拟人生] 未来穿搭要求保存失败 persona=%s: %s",
                    persona.id,
                    exc,
                )
                return "".join(replies) + "穿搭要求保存失败，请检查日志后重试。"
            later = [
                (start + timedelta(days=offset)).isoformat()
                for offset in range(span)
                if start + timedelta(days=offset) not in planned
            ]
            replies.append(
                f"已记住 {later[0]}"
                + (f" 至 {later[-1]}" if later[-1] != later[0] else "")
                + " 的穿搭要求。"
            )
        return "".join(replies)

    async def _apply_outfit_now(self, persona, target, requirement_text: str) -> bool:
        """Rewrite the outfit of a day whose plan already exists; ``False`` when that did not work."""
        current = self.storage.get_plan(target.isoformat(), persona.id)
        if current is None:
            return False
        try:
            plan = await self.plan_generator.rewrite_outfit(current, persona, extra=requirement_text)
        except Exception as exc:
            logger.warning("[模拟人生] 穿搭要求当场换装失败 persona=%s day=%s: %s", persona.id, target, exc)
            return False
        plan = rebase_rewrite(self.storage.get_plan(target.isoformat(), persona.id), current, plan, "outfit")
        if plan is None:
            return False
        try:
            await self._store_plan(persona, plan)
        except Exception as exc:
            logger.warning("[模拟人生] 换好的穿搭保存失败 persona=%s day=%s: %s", persona.id, target, exc)
            return False
        return True

    async def _do_take_selfie(self, event: AstrMessageEvent, action: str='') -> str:
        # 自拍会拍出她此刻的房间、活动和穿着，群聊里不能发（和其他生活工具一样按 private_only 判断）
        if not self._schedule_available_for_umo(event.unified_msg_origin):
            return "群聊里不发自拍，私聊再说。"
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            now = self._now()
            state = view_state.build_state(
                self.data_dir / "plans.json", persona.id, now=now
            )
            if not isinstance(state, dict) or state.get("ok") is False:
                return "现在没有可拍到的状态。"
            persona_visual = ""
            try:
                persona_visual = camera_photo.persona_visual_from_prompt(
                    str(getattr(persona, "prompt", "") or "")
                )
            except Exception:
                logger.debug("[模拟人生] take_selfie 出错，已忽略", exc_info=True)
                persona_visual = ""
            result = await camera_photo.generate(
                self,
                state,
                target=camera_photo.TARGET_CHARACTER,
                persona_visual=persona_visual,
                # a photo she sends him herself looks at him; the panel camera's candid shots do not
                extra_prompt=camera_photo.join_tags(SELFIE_TAGS, str(action or "").strip()[:300]),
            )
        except Exception as exc:
            logger.warning("[模拟人生] 自拍生成失败: %s", exc)
            return "这次没拍成，等会儿再试。"
        if not isinstance(result, dict) or not result.get("ok"):
            return str(
                (result or {}).get("error") if isinstance(result, dict) else ""
            ) or "这次没拍成，等会儿再试。"
        image_data = str(result.get("image") or "")

        async def deliver(component) -> bool:
            return bool(
                await self.context.send_message(
                    event.unified_msg_origin, MessageChain(chain=[component])
                )
            )

        # 不同平台接受的图片来源不同：base64 发不出去时改用本地文件再试
        sent, method = await platforms.send_image(
            deliver, Image, image_data, data_dir=self.data_dir
        )
        if not sent:
            logger.warning("[模拟人生] 自拍发送失败: %s", method)
            return "照片生成了，但当前平台发送失败。"
        return "已经把照片发到聊天里了。你可以自然补一句，也可以不说。"

    async def _do_request_money(self, event: AstrMessageEvent, amount: float, reason: str='') -> str:
        if not self._schedule_available_for_umo(event.unified_msg_origin):
            return "群聊里不能向主人要钱，私聊再说。"
        try:
            value = round(float(amount), 2)
        except (TypeError, ValueError):
            return "金额必须是数字。"
        if value <= 0:
            return "要钱的金额必须大于 0。"
        value = min(value, 1000.0)
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            pending = view_state.load_pending_actions(
                self.data_dir / "plans.json", persona.id
            )
            if any(
                str(action.get("kind") or "") == "money"
                for action in pending
            ):
                return "你已经有一个要钱按钮在观察窗里了，等主人处理完再开口。"
            label = f"给{her_name.get()}一点钱"
            action = view_state.queue_pending_action(
                self.data_dir / "plans.json",
                persona=persona.id,
                label=label,
                source=(
                    f"{her_name.get()}想跟你要点钱（她想要约 "
                    f"{money.format_money(value)} 元）："
                    f"{str(reason or '').strip() or '没有说明'}"
                ),
                kind="money",
                amount=value,
                reason=str(reason or "").strip(),
                now=self._now(),
            )
            balance = money.balance(self.data_dir, persona.id)
        except Exception as exc:
            logger.warning("[模拟人生] 发起要钱请求失败: %s", exc)
            return "要钱请求暂时发不出去，等会儿再试。"
        return (
            f"已向主人发起要钱请求：{action.get('label')}。"
            "主人可以在观察窗里自己填写金额给你。"
            f"你当前钱包余额是 {money.format_money(balance)} 元。"
        )

    async def _do_spend_money(self, event: AstrMessageEvent, amount: float, reason: str='') -> str:
        if not self._schedule_available_for_umo(event.unified_msg_origin):
            return "群聊里不能花钱，私聊再说。"
        settings = self._money_settings()
        if not bool(settings.get("enable_spending", True)):
            return "现在不能花钱。"
        try:
            value = round(float(amount), 2)
        except (TypeError, ValueError):
            return "金额必须是数字。"
        if value <= 0:
            return "花钱的金额必须大于 0。"
        value = min(value, 500.0)
        reason_text = str(reason or "").strip()[:120]
        if not reason_text:
            return "要说明这笔钱花在什么地方。"
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            now = self._now()
            daily_limit = float(settings.get("daily_spend_limit", 200) or 0)
            if daily_limit > 0:
                spent_today = money.spent_on(
                    self.data_dir, persona.id, now.date().isoformat()
                )
                if spent_today + value > daily_limit:
                    return (
                        f"今天已经花了 {money.format_money(spent_today)} 元，"
                        f"每日最多 {money.format_money(daily_limit)} 元；"
                        "这笔先别花了。"
                    )
            await self._settle_work_income(
                persona, now.date(), before=now
            )
            result = await asyncio.to_thread(
                money.spend,
                self.data_dir,
                persona.id,
                value,
                reason_text,
                kind="spend",
                at=now,
            )
        except Exception as exc:
            logger.warning("[模拟人生] 花钱失败: %s", exc)
            return "这笔钱暂时花不出去，等会儿再试。"
        if not result.get("ok"):
            return (
                f"{result.get('error') or '余额不足'}，"
                f"你现在只有 {money.format_money(result.get('balance') or 0)} 元。"
            )
        return (
            f"已花 {money.format_money(result['amount'])} 元：{reason_text}。"
            f"钱包余额 {money.format_money(result['balance'])} 元。"
        )

    async def _do_buy_goods(self, event: AstrMessageEvent, goods_id: str, quantity: int=1) -> str:
        if not self._schedule_available_for_umo(event.unified_msg_origin):
            return "群聊里不能买东西，私聊再说。"
        settings = self._money_settings()
        if not bool(settings.get("enable_spending", True)):
            return "现在不能花钱。"
        item = goods.find_goods(goods_id)
        if item is None:
            return "没有这件商品，先用 browse_goods 看看。"
        try:
            count = max(1, min(int(quantity or 1), 5))
        except (TypeError, ValueError):
            count = 1
        amount = round(float(item.get("price") or 0.0) * count, 2)
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            now = self._now()
            daily_limit = float(settings.get("daily_spend_limit", 200) or 0)
            if daily_limit > 0:
                spent_today = money.spent_on(
                    self.data_dir, persona.id, now.date().isoformat()
                )
                if spent_today + amount > daily_limit:
                    return (
                        f"今天已经花了 {money.format_money(spent_today)} 元，"
                        f"每日最多 {money.format_money(daily_limit)} 元；"
                        "这件先别买了。"
                    )
            await self._settle_work_income(
                persona, now.date(), before=now
            )
            result = await asyncio.to_thread(
                goods.purchase,
                self.data_dir,
                persona.id,
                str(item.get("id") or goods_id),
                count,
                at=now,
                delivery_minutes=int(
                    settings.get("delivery_minutes", 3) or 0
                ),
            )
        except Exception as exc:
            logger.warning("[模拟人生] 购买商品失败: %s", exc)
            return "这笔钱暂时花不出去，等会儿再试。"
        if not result.get("ok"):
            return (
                f"{result.get('error') or '买不了'}，"
                f"你现在只有 {money.format_money(result.get('balance') or 0)} 元。"
            )
        if result.get("delivery"):
            order = result.get("order") or {}
            delivery_at = str(order.get("deliver_at") or "")[11:16]
            return (
                f"下单了 {result['goods'].get('name')} ×{result['quantity']}，"
                f"花了 {money.format_money(result['amount'])} 元。"
                f"预计 {delivery_at} 送到家，到时候会自动放进物品里。"
                f"钱包余额 {money.format_money(result['balance'])} 元。"
            )
        return (
            f"买了 {result['goods'].get('name')} ×{result['quantity']}，"
            f"花了 {money.format_money(result['amount'])} 元。"
            f"钱包余额 {money.format_money(result['balance'])} 元。"
        )

    async def _do_use_item(self, event: AstrMessageEvent, item: str) -> str:
        if not self._schedule_available_for_umo(event.unified_msg_origin):
            return "群聊里不能用物品，私聊再说。"
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            result = await asyncio.to_thread(
                goods.use_item,
                self.data_dir,
                persona.id,
                item,
                at=self._now(),
            )
        except Exception as exc:
            logger.warning("[模拟人生] 使用物品失败: %s", exc)
            return "这件东西暂时用不了，等会儿再试。"
        if not result.get("ok"):
            return result.get("error") or "没有这件东西。"
        used = result.get("item") or {}
        effects = result.get("effects") or {}
        effect_text = "、".join(
            f"{key} {value:+g}" for key, value in effects.items()
        )
        if result.get("consumed"):
            return (
                f"用掉了{used.get('name') or '物品'}。"
                + (f"身体反馈：{effect_text}。" if effect_text else "")
            )
        return (
            f"用了一下{used.get('name') or '物品'}。"
            + (f"现在的感受：{effect_text}。" if effect_text else "")
        )

    async def _do_place_item(self, event: AstrMessageEvent, item: str, room: str) -> str:
        if not self._schedule_available_for_umo(event.unified_msg_origin):
            return "群聊里不能摆东西，私聊再说。"
        allowed = {"卧室", "浴室", "书房", "客厅", "厨房", "阳台"}
        room_name = str(room or "").strip()
        if room_name not in allowed:
            return "房间只能是：卧室、浴室、书房、客厅、厨房、阳台。"
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            result = await asyncio.to_thread(
                money.place_possession,
                self.data_dir,
                persona.id,
                item,
                room_name,
            )
        except Exception as exc:
            logger.warning("[模拟人生] 摆放物品失败: %s", exc)
            return "这件东西暂时摆不出去。"
        if not result.get("ok"):
            return result.get("error") or "没有这件东西。"
        return (
            f"把{result['item'].get('name') or '物品'}摆到了{room_name}。"
        )

    async def _do_change_home(
        self,
        event: AstrMessageEvent,
        target: str,
        action: str = "",
        content: str = "",
        room: str = "",
        picture: str = "",
    ) -> str:
        """Swap a picture, move a piece, put it away: the house changes, and the panel with it."""
        umo = event.unified_msg_origin
        if not self._schedule_available_for_umo(umo):
            return "群聊里不动家里的东西，私聊再说。"
        try:
            persona = await self.personas.resolve(umo)
            now = self._now()
            plans_path = self.data_dir / "plans.json"
            items, _ = await asyncio.to_thread(
                view_state.load_home_items, plans_path, persona.id, apply_overrides=False
            )
            if not items:
                return "家里的东西暂时读不到，这次改不了。别说已经改了。"
            timeline = ()
            try:
                plan = self.storage.get_plan(now.date().isoformat(), persona.id)
                timeline = plan.timeline if plan is not None and plan.status == "ok" else ()
            except Exception:
                logger.debug("[模拟人生] change_home 读不到今天的日程，按在家处理", exc_info=True)
            current = next(
                (
                    item for item in timeline
                    if item.start <= now.strftime("%H:%M") < item.end
                ),
                None,
            )
            here = home_change.room_in(
                str(getattr(current, "location", "") or ""),
                home_change._rooms(items),
            ) if current is not None and at_home(current.location) else ""
            result = await asyncio.to_thread(
                home_change.apply,
                self.data_dir,
                persona.id,
                items,
                target=str(target or "")[:40],
                action=str(action or "")[:20],
                content=str(content or "")[:80],
                room=str(room or "")[:20],
                here=here,
                now=now,
                back_home_at=home_change.home_arrival(timeline, now, at_home),
                by="她",
            )
        except Exception as exc:
            logger.warning("[模拟人生] 改动家里失败: %s", exc, exc_info=True)
            return "这次没改成。别说已经改了。"
        logger.info(
            "[模拟人生] 家里的改动 persona=%s target=%s action=%s content=%s → %s",
            persona.id, target, action, content, result.get("message"),
        )
        if result.get("ok"):
            setter = getattr(event, "set_extra", None)
            if callable(setter):
                setter("simlife_home_changed", True)
        if result.get("ok") and result.get("picture"):
            self._draw_home_art_later(persona, str(result.get("item_id") or ""), result.get("look") or {}, picture)
        return str(result.get("message") or "这次没改成。")

    def _draw_home_art_later(self, persona, item_id: str, look: dict, hint: str = "") -> None:
        """Have the drawing service paint what now hangs in the frame; the drawn motif stays until it is ready."""
        settings = camera_photo.camera_settings(getattr(self, "config", None))
        if not item_id or not settings.get("home_art_enable", True):
            return

        async def work() -> None:
            try:
                character = ""
                if look.get("motif") in ("couple", "portrait"):
                    character = camera_photo.persona_visual_from_prompt(str(getattr(persona, "prompt", "") or ""))
                prompt = home_art.image_prompt(
                    look,
                    hint=hint,
                    character=character,
                    style=str(settings.get("style_prompt") or camera_photo.DEFAULT_STYLE_PROMPT),
                )
                image = await camera_photo.draw(self, prompt)
                if not image:
                    return
                saved = await asyncio.to_thread(home_art.save_image, self.data_dir, persona.id, item_id, image)
                if saved and not await asyncio.to_thread(
                    home_decor.mark_picture, self.data_dir, persona.id, item_id, str(look.get("changed_at") or "")
                ):
                    # she changed the frame again while this one was being drawn
                    await asyncio.to_thread(home_art.drop_image, self.data_dir, persona.id, item_id)
            except Exception:
                logger.debug("[模拟人生] 家里的画没画出来，面板继续用手绘的样子", exc_info=True)

        tasks = getattr(self, "_home_art_tasks", None)
        if tasks is None:
            tasks = self._home_art_tasks = set()
        try:
            task = asyncio.create_task(work())
        except RuntimeError:
            return
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    async def _do_recall_life(self, event: AstrMessageEvent, days: int=7, keyword: str='') -> str:
        if not self._schedule_available_for_umo(event.unified_msg_origin):
            return "群聊里不回忆私人生活，私聊再说。"
        try:
            span = max(1, min(int(days or 7), 60))
        except (TypeError, ValueError):
            span = 7
        keyword = str(keyword or "").strip()[:30]
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            now = self._now()
            entries = [
                entry
                for entry in diary.list_entries(
                    self.data_dir, persona.id, limit=80
                )
                if str(entry.get("date") or "")
                >= (now.date() - timedelta(days=span - 1)).isoformat()
            ]
            if keyword:
                entries = [
                    entry
                    for entry in entries
                    if keyword
                    in (
                        str(entry.get("title") or "")
                        + str(entry.get("summary") or "")
                    )
                ]
            report = weekly.build(
                self.data_dir,
                persona.id,
                now=now,
                days=min(span, 30),
            )
            if keyword:
                report["entries"] = [
                    entry
                    for entry in report.get("entries") or []
                    if keyword
                    in (
                        str(entry.get("title") or "")
                        + str(entry.get("summary") or "")
                    )
                ]
        except Exception as exc:
            logger.warning("[模拟人生] 回忆生活失败: %s", exc)
            return "这段时间的记忆暂时翻不出来。"
        if keyword:
            lines = [f"关于「{keyword}」最近 {span} 天的记录："]
        else:
            lines = [f"最近 {span} 天："]
        lines.append(weekly.format_report(report))
        if entries:
            lines.append("日记：")
            for entry in entries[-6:]:
                lines.append(
                    f"· {entry.get('date')} {entry.get('title')}："
                    f"{str(entry.get('summary') or '')[:160]}"
                )
        else:
            lines.append(
                "没有找到相关日记。"
                if keyword
                else "这几天没有写日记。"
            )
        return "\n".join(lines)

    async def _do_drive_self(self, event: AstrMessageEvent, destination: str='兜风') -> str:
        if not self._schedule_available_for_umo(event.unified_msg_origin):
            return "群聊里不能自己开车出门，私聊再说。"
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            now = self._now()
            result = garage.start(
                self.data_dir,
                persona.id,
                str(destination or "兜风"),
                "self",
                now=now,
            )
        except Exception as exc:
            logger.warning("[模拟人生] 自己开车失败: %s", exc)
            return "车暂时开不出去。"
        if not result.get("ok"):
            return str(result.get("error") or "车暂时开不出去。")
        trip = result.get("trip") or {}
        try:
            plan = self.storage.get_plan(now.date().isoformat(), persona.id)
            if plan is not None:
                updated = insert_garage_trip(plan, trip, now)
                self.storage.plans[
                    self.storage.plan_key(now.date().isoformat(), persona.id)
                ] = updated
                await self.storage.save_plans()
        except Exception as exc:
            logger.warning("[模拟人生] 自己开车写入日程失败: %s", exc)
        eta = str(trip.get("eta") or "")
        eta_text = eta[11:16] if len(eta) >= 16 else eta
        return (
            f"你开车出门去{trip.get('destination') or destination}了，"
            f"预计 {eta_text} 回来。路上注意安全，回来再和主人说。"
        )

    async def _do_write_diary(self, event: AstrMessageEvent, text: str) -> str:
        if not self._schedule_available_for_umo(event.unified_msg_origin):
            return "群聊里不写日记，私聊再说。"
        content = str(text or "").strip()[:800]
        if not content:
            return "日记不能是空的。"
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            now = self._now()
            diary.add_entry(
                self.data_dir,
                persona.id,
                now.date().isoformat(),
                "今天",
                content,
                source="ai",
                now=now,
            )
        except Exception as exc:
            logger.warning("[模拟人生] 写日记失败: %s", exc)
            return "日记暂时写不进去，等会儿再试。"
        return "已经把这件事写进今天的日记了。"

    async def _do_read_book(self, event: AstrMessageEvent, book: str, chapter: int=0) -> str:
        if not self._schedule_available_for_umo(event.unified_msg_origin):
            return "群聊里不看书，私聊再说。"
        item = books.find_book(book)
        if item is None:
            suggestions = "、".join(
                str(entry.get("title") or "")
                for entry in books.list_books()[:6]
            )
            return f"没找到这本书。书架上现有：{suggestions}。"
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
        except Exception:
            logger.debug("[模拟人生] read_book 出错，已忽略", exc_info=True)
            return "现在找不到这本书的主人。"
        chapters = item.get("chapters") or []
        total = max(1, len(chapters))
        progress = books.get_progress(
            self.data_dir, persona.id, str(item.get("id") or "")
        )
        if chapter <= 0:
            target = (
                total
                if progress.get("finished")
                else min(int(progress.get("chapter") or 0) + 1, total)
            )
        else:
            target = max(1, min(int(chapter), total))
        text = books.render_book(item, target)
        result = books.record_reading(
            self.data_dir,
            persona.id,
            str(item.get("id") or ""),
            target,
            total,
        )
        suffix = (
            "（这本已经读完了。）"
            if result.get("finished")
            else f"（读到第 {result.get('chapter')} / {total} 章。）"
        )
        return f"{text}\n\n{suffix}"

    async def _do_add_reading_note(self, event: AstrMessageEvent, book: str, note: str) -> str:
        if not self._schedule_available_for_umo(event.unified_msg_origin):
            return "群聊里不写读书笔记，私聊再说。"
        item = books.find_book(book)
        if item is None:
            return "没找到这本书。"
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
        except Exception:
            logger.debug("[模拟人生] add_reading_note 出错，已忽略", exc_info=True)
            return "现在找不到这本书的主人。"
        result = books.add_note(
            self.data_dir,
            persona.id,
            str(item.get("id") or ""),
            note,
        )
        if not result.get("ok"):
            return result.get("error") or "笔记没写下来。"
        return f"已经把这条笔记写进《{item.get('title')}》的读书笔记里。"

    async def _do_set_savings_goal_tool(self, event: AstrMessageEvent, name: str, target: float, wish: str='') -> str:
        if not self._schedule_available_for_umo(event.unified_msg_origin):
            return "群聊里不能设置存款目标，私聊再说。"
        goal_name = str(name or "").strip()[:40]
        try:
            target_value = round(float(target), 2)
        except (TypeError, ValueError):
            return "目标金额必须是数字。"
        if not goal_name:
            return "要说明存款目标是什么。"
        if target_value <= 0 or target_value > 100000:
            return "目标金额需要在 0 到 100000 元之间。"
        wish_text = str(wish or "").strip()[:120]
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            result = await asyncio.to_thread(
                money.set_goal,
                self.data_dir,
                persona.id,
                goal_name,
                target_value,
                wish=wish_text,
                at=self._now(),
            )
        except Exception as exc:
            logger.warning("[模拟人生] 设置存款目标失败: %s", exc)
            return "存款目标暂时设不了，等会儿再试。"
        if not result.get("ok"):
            return result.get("error") or "设置失败。"
        return (
            f"已把「{goal_name}」设为存款目标，"
            f"目标 {money.format_money(target_value)} 元。"
            + (
                f"攒够后想让主人实现：{wish_text}。"
                if wish_text
                else "攒够后可以来向主人提愿望。"
            )
            + "之后可以慢慢攒钱，别乱花。"
        )

    async def _do_request_goal_reward(self, event: AstrMessageEvent) -> str:
        if not self._schedule_available_for_umo(event.unified_msg_origin):
            return "群聊里不能提愿望，私聊再说。"
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            result = await asyncio.to_thread(
                view_state.queue_goal_wish, self.data_dir / "plans.json", persona.id, now=self._now()
            )
        except Exception as exc:
            logger.warning("[模拟人生] 提愿望失败: %s", exc)
            return "愿望暂时提不出去，等会儿再试。"
        if not result["ok"]:
            return result["error"]
        if not result["queued"]:
            return "愿望按钮已经在观察窗里了，等主人处理。"
        return (
            f"已向主人提出愿望：{result['reason']}。"
            "观察窗里会出现按钮，主人点一下就能实现。"
        )

    async def _do_get_long_term_timeline(self, event: AstrMessageEvent) -> str:
        if not self._schedule_available_for_umo(event.unified_msg_origin):
            return "日程功能只在私聊里用，群聊中不提供大时间表查询。"
        persona = await self.personas.resolve(event.unified_msg_origin)
        stages = self.long_term.list_for_persona(persona.id)
        if not stages:
            return "她还没有确定的长期安排。"
        enriched = [self.long_term.with_holidays(stage) for stage in stages]
        return json.dumps(
            {"persona_id": persona.id, "stages": enriched}, ensure_ascii=False, indent=2
        )
