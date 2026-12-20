"""Wave 2, agent A: the notes that go into a private chat request."""

import asyncio
import json
import tempfile
import unittest
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from astrbot_plugin_simlife_world.core import (
    affection,
    calendar_notes,
    chat_digest,
    diary,
    garage,
    life_memory,
    model_usage,
    money,
    owner_mood,
    sleep_talk,
)
from astrbot_plugin_simlife_world.core.context_injection import SmartContextInjector, _plain_body
from astrbot_plugin_simlife_world.core.environment import environment_context
from astrbot_plugin_simlife_world.core.human_style import SELFIE_CHAT_RULE
from astrbot_plugin_simlife_world.core.long_term import LongTermTimelineStore
from astrbot_plugin_simlife_world.core.mixins import hooks
from astrbot_plugin_simlife_world.core.mixins.hooks import HooksMixin, _address_note, _diary_for_chat
from astrbot_plugin_simlife_world.core.mixins.incoming import IncomingMixin
from astrbot_plugin_simlife_world.core.mixins.life_context import LifeContextMixin
from astrbot_plugin_simlife_world.core.mixins.planning import PlanningMixin
from astrbot_plugin_simlife_world.core.mixins.runtime_state import RuntimeStateMixin
from astrbot_plugin_simlife_world.core.models import DailyPlan, ProactiveWindow, TimelineItem
from astrbot_plugin_simlife_world.core.wardrobe import appearance_context
from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin
from tests.fixtures import outfit_payload

ROOT = Path(__file__).resolve().parents[1]
UMO = "qq:FriendMessage:1"
TZ = timezone(timedelta(hours=8))
SHIPPED = {
    key: value["default"]
    for key, value in json.loads(ROOT.joinpath("_conf_schema.json").read_text(encoding="utf-8"))[
        "smart_context_injection"
    ]["items"].items()
    if "default" in value
}


class Text(SimpleNamespace):
    def mark_as_temp(self):
        return self


def block(start, end, activity, state="available", availability="normal", location="家", **extra):
    return {
        "id": f"b{start}", "start": start, "end": end, "activity": activity,
        "state": state, "availability": availability, "location": location, **extra,
    }


def day(*blocks, **overrides):
    return DailyPlan.from_dict({
        "date": "2026-11-12", "persona_id": "p", "theme": "普通的一天", "mood": "平静",
        "outfit": outfit_payload(), "timeline": list(blocks), **overrides,
    })


def all_day(location, activity="用数位屏画插画"):
    return day(block("00:00", "24:00", activity, location=location))


class Address(unittest.TestCase):
    """nat-prompts#P1"""

    def test_the_persona_address_is_not_contradicted(self):
        note = _address_note("", "你叫月月，「月月」是你唯一的名字。称呼你的主人为「老大」。")
        self.assertEqual(note, "你称呼主人为「老大」。")

    def test_an_explicit_nickname_still_wins(self):
        note = _address_note("小笨蛋", "称呼你的主人为「老大」。")
        self.assertIn("「小笨蛋」", note)
        self.assertIn("不要叫错", note)
        self.assertNotIn("老大", note)

    def test_no_clause_no_line(self):
        self.assertEqual(_address_note("", "你是一个温和、乐于帮忙的伙伴。"), "")
        self.assertEqual(_address_note(None, None), "")

    def test_snapshot_tells_the_set_name_from_the_display_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            empty = affection.snapshot(Path(tmp), "p")
            self.assertEqual((empty["nickname"], empty["custom_nickname"]), ("主人", ""))
            affection.set_nickname(Path(tmp), "p", "小笨蛋")
            self.assertEqual(affection.snapshot(Path(tmp), "p")["custom_nickname"], "小笨蛋")


class Questions(unittest.TestCase):
    """nat-prompts#P2"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = LongTermTimelineStore(Path(self.tmp.name))

    def modules(self, text, **settings):
        injector = SmartContextInjector({**SHIPPED, "enable": True, **settings})
        return injector.build_details(all_day("画室"), datetime(2026, 11, 12, 12, 10), self.store, text)[1]

    def test_questions_about_her_bring_the_matching_state(self):
        for text in ("你今天穿的什么", "你穿了啥"):
            with self.subTest(text=text):
                self.assertEqual(self.modules(text), ("outfit",))
        for text in ("干嘛呢", "你在做什么", "你现在在哪呢", "你人在哪儿？", "今天啥安排", "下午有空不",
                     "几点睡", "几点下班", "我们明天什么安排", "之后你有空吗"):
            with self.subTest(text=text):
                self.assertIn("schedule", self.modules(text))

    def test_brush_offs_and_his_own_news_bring_nothing(self):
        for text in ("之后再说吧", "有空再聊", "我明天安排了面试", "我几点下班还不知道", "你在哪买的这个"):
            with self.subTest(text=text):
                self.assertEqual(self.modules(text), ())

    def test_each_line_of_a_merged_batch_is_judged_on_its_own(self):
        self.assertEqual(self.modules("我下班了\n几点睡"), ("schedule",))
        self.assertEqual(self.modules("我明天安排了面试\n有空再聊"), ())

    def test_an_emptied_keyword_list_still_turns_the_module_off(self):
        self.assertEqual(self.modules("干嘛呢", schedule_keywords=[]), ())
        self.assertEqual(self.modules("你今天穿的什么", outfit_keywords=[]), ())


BODY = (
    "精力 30/100（有点累），饱腹 47/100（有点饿），清洁 68/100（正常），水分 30/100（很渴），心情 57/100（平静），"
    "意愿 58/100（正常），健康 93/100（状态不错）；有点口渴；没吃早饭，上午有点没力气"
)
SCENE_WORDS = ("/100", "层高", "界面", "立绘", "她此刻", "窗光", "木楼梯")


class ChatState(unittest.TestCase):
    """nat-prompts#P3"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = LongTermTimelineStore(Path(self.tmp.name))
        self.injector = SmartContextInjector({**SHIPPED, "enable": True})
        self.now = datetime(2026, 11, 12, 12, 10)

    def build(self, location, text="在干嘛"):
        return self.injector.build(all_day(location), self.now, self.store, text, health_summary=BODY)

    def test_no_meters_and_no_scene_prose(self):
        text = self.build("画室")
        for word in SCENE_WORDS:
            with self.subTest(word=word):
                self.assertNotIn(word, text)
        self.assertIn("身体：有点累；有点饿；有点口渴；没吃早饭", text)
        self.assertNotIn("很渴", text)
        self.assertIn("你在家里2楼的画室", text)
        self.assertIn("没被问到就不用主动提", text)

    def test_places_outside_keep_only_the_place(self):
        self.assertIn("不要凭空假定自己在家", self.build("公司"))
        home = self.build("家")
        self.assertNotIn("不要凭空假定自己在家", home)
        self.assertIn("你在自己家里", home)

    def test_balcony_and_terrace_keep_the_weather(self):
        for room, words in (("露台", "没有屋顶"), ("阳台", "有遮檐")):
            with self.subTest(room=room):
                text = environment_context(room, self.now, {"condition": "小雨"}, "发呆", compact=True)
                self.assertIn(words, text)
                self.assertNotIn("界面预览", text)

    def test_environment_module_is_compact_too(self):
        injector = SmartContextInjector({**SHIPPED, "enable": True, "environment_enable": True})
        text = injector.build(all_day("画室"), self.now, self.store, "早", health_summary=BODY)
        self.assertIn("你在家里2楼的画室", text)
        for word in SCENE_WORDS:
            self.assertNotIn(word, text)

    def test_proactive_keeps_the_scene_but_no_meters_or_chat_line(self):
        text = self.injector.build_proactive_context(all_day("画室"), self.now, self.store, health_summary=BODY)
        self.assertIn("层高", text)
        self.assertIn("说到自己时和这些对得上。", text)
        self.assertNotIn("没被问到就不用主动提", text)
        self.assertNotIn("/100", text)

    def test_plain_body(self):
        self.assertEqual(_plain_body("有点口渴；嘴巴很干"), "有点口渴；嘴巴很干")
        self.assertEqual(_plain_body(""), "")
        self.assertEqual(_plain_body("精力 70/100（正常），心情 60/100（平静）"), "")

    def test_outfit_line_has_no_ui_wording(self):
        worn = appearance_context("画室", "画画", "available", self.now, outfit=all_day("画室").outfit)
        self.assertIn("以此为准回应穿着问题", worn)
        self.assertNotIn("立绘", worn)


class Wallet(unittest.TestCase):
    """nat-prompts#P4"""

    NOW = datetime(2026, 11, 12, 18, 40)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        for amount, reason in ((-20, "早饭"), (-18, "奶茶"), (-48, "颜料")):
            money.add(self.dir, "p", amount, reason, kind="expense", at=self.NOW)
        money.add_possession(self.dir, "p", {"id": "bear", "name": "小熊"}, at=self.NOW)
        for when in ("2026-11-09", "2026-11-10"):
            diary.add_entry(self.dir, "p", when, "记录", f"主题：画画\n今天的小事：{when} 的小事\n工作 240 分钟。\n收支：收入 0 元，支出 48 元，余额 -96 元。")
        diary.add_entry(
            self.dir, "p", "2026-11-11", "夜里写的",
            "今天风好大，画到手酸。\n\n工作 240 分钟。\n收支：收入 0 元，支出 48 元，余额 -96 元。\n新东西：香薰。",
        )

    def inject(self, message, prompt="称呼你的主人为「老大」。"):
        plugin = object.__new__(SimLifeWorldPlugin)
        plugin.data_dir = self.dir
        plugin._now = lambda: self.NOW
        plugin.personas = SimpleNamespace(resolve=AsyncMock(return_value=SimpleNamespace(id="p", prompt=prompt)))
        plugin._process_deliveries = AsyncMock()
        plugin._settle_work_income = AsyncMock()
        plugin._money_settings = lambda: {}
        req = SimpleNamespace(extra_user_content_parts=[])
        event = SimpleNamespace(unified_msg_origin=UMO, get_message_str=lambda: message, get_extra=lambda *_: None)
        with patch.object(hooks, "TextPart", Text):
            asyncio.run(plugin._inject_wallet_and_relations(event, req))
        return "\n".join(part.text for part in req.extra_user_content_parts)

    def test_an_ordinary_turn_has_no_ledger_and_no_doubled_diary(self):
        text = self.inject("下班了")
        for word in ("现在欠款", "你已经拥有：小熊", "request_money", "【最近几天】", "今天风好大，画到手酸。", "今天的小事：2026-11-10 的小事"):
            with self.subTest(kept=word):
                self.assertIn(word, text)
        for word in ("最近收支", "家里摆放", "【车库】", "收支：", "工作 240", "【最近的日记】"):
            with self.subTest(dropped=word):
                self.assertNotIn(word, text)

    def test_money_talk_brings_it_back(self):
        text = self.inject("我想给你买个东西")
        self.assertIn("最近收支", text)
        self.assertIn("【车库】车库停着", text)

    def test_a_trip_under_way_is_always_known(self):
        self.assertTrue(garage.start(self.dir, "p", "海边", "master", now=self.NOW, minutes=60)["ok"])
        text = self.inject("下班了")
        self.assertIn("【车库】", text)
        self.assertIn("海边", text)

    def test_an_outing_diary_is_shown_once(self):
        diary.add_entry(self.dir, "p", "2026-11-12", "出门", "和他去了海边。", source="outing")
        text = self.inject("下班了")
        self.assertEqual(text.count("【最近的日记】"), 1)
        self.assertEqual(text.count("和他去了海边。"), 1)

    def test_the_relation_note_follows_the_persona(self):
        text = self.inject("下班了")
        self.assertIn("你称呼主人为「老大」。", text)
        self.assertNotIn("「主人」", text)
        affection.set_nickname(self.dir, "p", "小笨蛋")
        self.assertIn("你称呼主人为「小笨蛋」，不要叫错。", self.inject("下班了"))

    def test_diary_for_chat(self):
        self.assertEqual(_diary_for_chat({"source": "auto", "summary": "风好大。\n\n收支：支出 3 元。"}), "风好大。")
        ai = {"source": "ai", "summary": "第一段。\n\n第二段。"}
        self.assertEqual(_diary_for_chat(ai), "第一段。\n\n第二段。")
        self.assertEqual(_diary_for_chat({}), "")


class TodayMemory(unittest.TestCase):
    def test_a_reply_is_not_told_to_volunteer(self):
        with tempfile.TemporaryDirectory() as tmp:
            today = date(2026, 11, 12)
            life_memory.remember(Path(tmp), "p", today, "08:00", "meal", "早饭吃了豆浆油条", key="meal:breakfast")
            chat = life_memory.today_context(Path(tmp), "p", today, chat=True)
            self.assertIn("豆浆油条", chat)
            self.assertIn("不用主动汇报", chat)
            self.assertNotIn("自然提起", chat)
            self.assertIn("自然提起", life_memory.today_context(Path(tmp), "p", today))

    def test_chat_passes_the_flag_and_proactive_does_not(self):
        host = LifeContextMixin()
        host.data_dir = Path("unused")
        host._sync_life_memory = Mock()
        with patch.object(life_memory, "today_context", return_value="x") as read:
            host._life_memory_context("p", datetime(2026, 11, 12, 12), "在吗", chat=True)
            self.assertTrue(read.call_args.kwargs["chat"])
            host._life_memory_context("p", datetime(2026, 11, 12, 12))
            self.assertFalse(read.call_args.kwargs["chat"])


WORK_DAY = day(
    block("00:00", "08:00", "睡觉", "sleep", "blocked"),
    block("08:00", "18:00", "接单画插图", "focus", "low"),
    block("18:00", "21:50", "做饭、泡澡"),
    block("21:50", "24:00", "关灯睡觉", "sleep", "blocked"),
)


class SleepAndBusy(unittest.TestCase):
    """nat-prompts#P5 and #P7"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.plugin = object.__new__(SimLifeWorldPlugin)
        self.plugin.data_dir = Path(self.tmp.name)
        self.plugin._ensure_plan_for_umo = AsyncMock(return_value=(SimpleNamespace(id="p"), WORK_DAY))

    def note(self, hour, minute=0, message="", umo=UMO):
        self.plugin._now = lambda: datetime(2026, 11, 12, hour, minute)
        req = SimpleNamespace(extra_user_content_parts=[])
        event = SimpleNamespace(unified_msg_origin=umo, get_message_str=lambda: message)
        with patch.object(hooks, "TextPart", Text):
            asyncio.run(self.plugin._add_sleep_note(event, req))
        return "".join(part.text for part in req.extra_user_content_parts)

    def test_asked_what_she_is_doing_while_busy(self):
        work = SimpleNamespace(activity="接单画插图", state="focus", availability="low")
        asked, plain = sleep_talk.busy_note(work, asked=True), sleep_talk.busy_note(work)
        self.assertIn("正在专心接单画插图", asked)
        self.assertIn("他问你在干嘛", asked)
        self.assertNotIn("不用解释", asked)
        self.assertIn("不用解释", plain)
        self.assertIn("不必每次都说", plain)
        for note in (asked, plain):
            self.assertNotIn("「等会儿说」", note)
            self.assertNotIn("「忙完找你」", note)
            self.assertTrue(note.endswith(sleep_talk.OVERRIDE))
        free = SimpleNamespace(activity="晒太阳", state="available", availability="normal")
        self.assertEqual(sleep_talk.busy_note(free, asked=True), "")
        self.assertEqual(sleep_talk.busy_note(None, asked=True), "")

    def test_hook_picks_the_busy_note_by_the_question(self):
        self.assertIn("他问你在干嘛", self.note(10, message="在干嘛"))
        self.assertIn("不用解释", self.note(10, message="今天好冷"))

    def test_follow_up_at_night_is_not_another_wake(self):
        self.assertIn("【被吵醒】", self.note(3, 0))
        second = self.note(3, 5)
        self.assertIn("【还醒着】", second)
        self.assertNotIn("提示音吵醒", second)
        self.assertIn("【还醒着】", self.note(3, 30))  # the window slides with every message
        self.assertIn("【被吵醒】", self.note(4, 30))
        items = life_memory.day_items(Path(self.tmp.name), "p", date(2026, 11, 12))
        self.assertEqual(len(items), 1)

    def test_chatting_from_bed_is_not_a_wake(self):
        self.assertIn("【刚躺下】", self.note(22, 30))
        self.assertIn("【还醒着】", self.note(22, 40))

    def test_groups_leave_no_mark(self):
        self.assertEqual(self.note(3, 0, umo="qq:GroupMessage:1"), "")
        self.assertIn("【被吵醒】", self.note(3, 1))

    def test_still_up_window(self):
        now = datetime(2026, 11, 12, 3, 0)
        self.assertFalse(sleep_talk.still_up(None, now))
        self.assertFalse(sleep_talk.still_up(now - timedelta(minutes=31), now))
        self.assertTrue(sleep_talk.still_up(now - timedelta(minutes=5), now))
        self.assertFalse(sleep_talk.still_up(now.replace(tzinfo=TZ), now))
        self.assertIn("别再说被他吵醒", sleep_talk.NOTES["still_up"])
        self.assertTrue(sleep_talk.NOTES["still_up"].endswith(sleep_talk.OVERRIDE))


class OwnerMood(unittest.TestCase):
    """nat-prompts#P6"""

    NOW = datetime(2026, 11, 11, 18, 40, tzinfo=TZ)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def test_care_only_on_the_message_that_says_it(self):
        owner_mood.note_message(self.dir, UMO, "今天好累，加班到现在", self.NOW)
        first = owner_mood.chat_note(self.dir, UMO, self.NOW + timedelta(minutes=1), "今天好累，加班到现在")
        self.assertIn("主人刚才说「今天好累」，看起来很累", first)
        self.assertIn("先体贴", first)
        for minutes, message in ((3, "老板又临时加需求"), (90, "晚上吃什么好呢")):
            with self.subTest(message=message):
                later = owner_mood.chat_note(self.dir, UMO, self.NOW + timedelta(minutes=minutes), message)
                self.assertIn("可能还很累", later)
                self.assertIn("别每条再提", later)
                self.assertNotIn("先体贴", later)
        again = self.NOW + timedelta(hours=2)
        owner_mood.note_message(self.dir, UMO, "还是好累", again)
        note = owner_mood.chat_note(self.dir, UMO, again, "还是好累")
        self.assertIn("先体贴", note)
        self.assertIn("主人刚才说「还是好累」", note)

    def test_every_kind_has_a_later_line_and_happy_stays_happy(self):
        self.assertEqual(set(owner_mood.LATER), set(owner_mood.KINDS))
        owner_mood.note_message(self.dir, UMO, "好开心！", self.NOW)
        note = owner_mood.chat_note(self.dir, UMO, self.NOW + timedelta(minutes=5), "在干嘛")
        self.assertIn("带着他的好心情", note)
        self.assertNotIn("语气软", note)

    def test_a_caller_without_the_message_keeps_the_full_note(self):
        owner_mood.note_message(self.dir, UMO, "今天好累", self.NOW)
        self.assertIn("先体贴", owner_mood.chat_note(self.dir, UMO, self.NOW + timedelta(hours=1)))


class Digest(unittest.TestCase):
    """nat-prompts#P8"""

    def test_relative_days_are_anchored_to_the_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            chat_digest.store(Path(tmp), UMO, date(2026, 11, 10), ["他说明天下午要面试"], None)
            note = chat_digest.chat_note(Path(tmp), UMO, date(2026, 11, 12))
            self.assertIn("11-10：他说明天下午要面试", note)
            self.assertIn("按那天算", note)
            chat_digest.store(Path(tmp), UMO, date(2026, 11, 10), ["聊了他每天加班"], None)
            self.assertNotIn("按那天算", chat_digest.chat_note(Path(tmp), UMO, date(2026, 11, 12)))

    def test_relative_time_words(self):
        for text in ("约了周末去爬山", "他下周三出差", "过几天回老家", "他说明天下午要面试"):
            self.assertIsNotNone(chat_digest.RELATIVE_TIME.search(text), text)
        for text in ("聊了他每天加班", "聊天聊到很晚", "他一周去三次健身房", "他白天很忙"):
            self.assertIsNone(chat_digest.RELATIVE_TIME.search(text), text)


# ------------------------------------------------------------------ cross-batch follow-ups


def send(reply, said, earlier=(), umo=UMO):
    """Her reply through the real response hook; ``earlier`` is what she said before."""
    plugin = object.__new__(SimLifeWorldPlugin)
    plugin.config = {}
    plugin.data_dir = None
    extras = {
        "simlife_recent_replies": list(earlier),
        "simlife_llm_request": SimpleNamespace(contexts=[{"role": "assistant", "content": line} for line in earlier]),
    }
    event = SimpleNamespace(
        unified_msg_origin=umo, get_message_str=lambda: said,
        get_extra=lambda key, default=None: extras.get(key, default), set_extra=extras.__setitem__,
    )
    response = SimpleNamespace(completion_text=reply)
    asyncio.run(plugin._do_track_delayed_llm_response(event, response))
    return response.completion_text


class ReplyHook(unittest.TestCase):
    MORNINGS = ["老大早安，昨晚睡得好吗。", "老大早安，外面下雨了。", "老大早安，豆浆热着呢。"]

    def test_a_greeting_returned_is_kept_private_and_group(self):
        reply = "老大早安，今天降温了。"
        for umo in (UMO, "qq:GroupMessage:1"):
            with self.subTest(umo=umo):
                self.assertEqual(send(reply, "早", self.MORNINGS, umo), reply.rstrip("。"))
                # not answering a greeting: the same opening is a tic
                self.assertNotIn("老大早安", send(reply, "外面冷不冷", self.MORNINGS, umo))

    def test_trim_looks_at_what_she_said_before(self):
        reply = "又被压榨到这个点。先吃口东西，别饿着肚子瘫床上。"
        bossy = ["快去睡，别熬夜。", "赶紧吃饭，别饿着。", "快去洗澡，别磨蹭。"]
        self.assertEqual(send(reply, "加班到现在", ["嗯。", "好呀。"]), "又被压榨到这个点\n先吃口东西，别饿着肚子瘫床上")
        self.assertEqual(send(reply, "加班到现在", bossy), "又被压榨到这个点")


class CrossItems(unittest.TestCase):
    def test_selfie_rule_only_where_her_day_may_be_seen(self):
        for allowed in (True, False):
            with self.subTest(allowed=allowed):
                plugin = HooksMixin()
                plugin._camera_awareness_context = AsyncMock(return_value="")
                req = SimpleNamespace(system_prompt="", extra_user_content_parts=[], image_urls=[], prompt="")
                event = SimpleNamespace(
                    unified_msg_origin=UMO if allowed else "qq:GroupMessage:1", get_message_str=lambda: "发张自拍",
                )
                asyncio.run(plugin._add_chat_rules(event, req, schedule_allowed=allowed))
                self.assertEqual(SELFIE_CHAT_RULE.strip() in req.system_prompt, allowed)

    def test_reading_sees_every_book_she_owns(self):
        with tempfile.TemporaryDirectory() as tmp:
            for index in range(14):
                money.add_possession(Path(tmp), "p", {"id": f"b{index}", "name": f"书{index}"})
            plugin = HooksMixin()
            plugin.data_dir = Path(tmp)
            plugin.long_term = None
            plugin._now = lambda: datetime(2026, 11, 12, 20, 0)
            plan = day(block("00:00", "24:00", "看书"))
            plugin._ensure_plan_for_umo = AsyncMock(return_value=(SimpleNamespace(id="p"), plan))
            plugin._life_memory_context = Mock(return_value="")
            plugin._furniture_activity_context = Mock(return_value=({}, ""))
            plugin._life_needs = Mock(return_value={})
            plugin._life_history_plans = Mock(return_value=[])
            plugin.smart_context_injector = SimpleNamespace(enabled=True, build_details=Mock(return_value=("", (), 1600)))
            event = SimpleNamespace(unified_msg_origin=UMO, get_message_str=lambda: "在看什么")
            with patch.object(hooks, "TextPart", Text), patch.object(hooks.books, "reading_context", return_value="") as read:
                asyncio.run(plugin._inject_plan_context(event, SimpleNamespace(extra_user_content_parts=[])))
            self.assertEqual(len(read.call_args.args[1]), 14)

    def test_startup_split_keeps_windows_and_never_crashes(self):
        items = tuple(TimelineItem.from_dict(item) for item in (
            block("00:00", "07:00", "睡觉", "sleep", "blocked"),
            block("07:00", "08:00", "步行回家，顺路在便利店买牛奶", "transit", "low"),
            block("08:00", "24:00", "看书"),
        ))
        # the window falls in the first transit leg: replacing only the timeline raises ValueError
        plan = DailyPlan(
            date="2026-11-24", persona_id="p", theme="", mood="", outfit=None, timeline=items,
            proactive_windows=(ProactiveWindow(id="w", at="07:00", intent="问候", source_item_id="b07:00"),),
        )
        host = RuntimeStateMixin()
        host.data_dir = Path("unused")
        host.storage = SimpleNamespace(plans={"k": plan}, save_plans=AsyncMock())
        with patch("astrbot_plugin_simlife_world.core.mixins.runtime_state.money.backfill_placements", return_value=0):
            asyncio.run(host._normalize_loaded_timelines())
            stored = host.storage.plans["k"]
            self.assertEqual(len(stored.timeline), 5)
            self.assertEqual(stored.proactive_windows[0].source_item_id, "b07:00~a")
            host.storage.save_plans.assert_awaited_once()
            asyncio.run(host._normalize_loaded_timelines())  # already split: nothing to save again
        host.storage.save_plans.assert_awaited_once()

    def test_a_passing_birthday_does_not_replace_the_stored_one(self):
        host = IncomingMixin()
        host.config = {"calendar_settings": {"special_days": [f"03-05 {calendar_notes.BIRTHDAY_NAME}"]}}
        host.personas = SimpleNamespace(resolve=AsyncMock(return_value=SimpleNamespace(id="p")))
        host._queue_special_days = AsyncMock()
        now = datetime(2026, 11, 12, 9, 0)
        asyncio.run(host._note_birthday(UMO, "今天是我生日", now))
        self.assertEqual(host.config["calendar_settings"]["special_days"], [f"03-05 {calendar_notes.BIRTHDAY_NAME}"])
        asyncio.run(host._note_birthday(UMO, "我生日是4月6号", now))
        self.assertEqual(host.config["calendar_settings"]["special_days"], [f"04-06 {calendar_notes.BIRTHDAY_NAME}"])

    def test_outfit_only_generation_reads_and_consumes_the_reserved_wish(self):
        wish = SimpleNamespace(id="w", requirement="穿红裙子")
        plan = day(block("00:00", "24:00", "x"))
        plan = replace(plan, timeline=())
        host = PlanningMixin()
        host.config = {"schedule_settings": {"daily_schedule_generation_enable": False}}
        host._daily_generation_flags = lambda: (False, True)
        host.storage = SimpleNamespace(
            plans={}, schedule_requirements={}, get_plan=Mock(return_value=None),
            active_schedule_requirements=Mock(return_value=[wish]), consume_schedule_requirements=Mock(),
            plan_key=Mock(return_value="k"), save_plans=AsyncMock(),
        )
        host.plan_generator = SimpleNamespace(generate=AsyncMock(return_value=plan))
        asyncio.run(host._ensure_plan(SimpleNamespace(id="p", prompt=""), date(2026, 11, 12)))
        self.assertIn("穿红裙子", host.plan_generator.generate.await_args.kwargs["extra"])
        host.storage.consume_schedule_requirements.assert_called_once_with(["w"], date(2026, 11, 12))

    def test_model_calls_are_counted_in_the_plugin_timezone(self):
        source = ROOT.joinpath("main.py").read_text(encoding="utf-8")
        self.assertIn("model_usage.set_timezone(self.timezone)", source)
        self.assertTrue(callable(model_usage.set_timezone))


if __name__ == "__main__":
    unittest.main()
