"""Audit round 2, infra / tools batch: JSON repair, date rollover, usage timezone, integrations,
storage robustness, LLM tools, admin rewrite race, proactive decision parsing and cleanup,
the AstrBot stub and the owner-sleep note."""

import asyncio
import json
import tempfile
import unittest
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

from astrbot_plugin_simlife_world.core import model_usage
from astrbot_plugin_simlife_world.core.integrations import collect_integrations
from astrbot_plugin_simlife_world.core.message_generator import (
    PROACTIVE_MARK,
    ProactiveMessageGenerator,
    wrong_hour,
    wrong_season,
)
from astrbot_plugin_simlife_world.core.mixins import llm_tools
from astrbot_plugin_simlife_world.core.mixins.admin_commands import AdminCommandsMixin
from astrbot_plugin_simlife_world.core.mixins.llm_tools import LLMToolsMixin
from astrbot_plugin_simlife_world.core.models import DailyPlan
from astrbot_plugin_simlife_world.core.persona import PersonaContext
from astrbot_plugin_simlife_world.core.storage import PluginStorage
from astrbot_plugin_simlife_world.core.user_state import UserStateStore
from astrbot_plugin_simlife_world.core.utils import extract_json_object, parse_schedule_date_range

from tests.fixtures import life_timeline, outfit_payload

TZ = ZoneInfo("Asia/Shanghai")
NOW = datetime(2026, 11, 24, 10, 0, tzinfo=TZ)
FRIEND = "aiocqhttp:FriendMessage:42"
GROUP = "aiocqhttp:GroupMessage:123"


# ------------------------------------------------------------------ infra#1


class ExtractJsonObject(unittest.TestCase):
    def test_outer_object_with_trailing_comma_wins_over_nested_block(self):
        raw = '{"schedule": {"insert": true, "activity": "看电影", "minutes": 90,}, "food": {"ingredients": []}}'
        result = extract_json_object(raw)
        self.assertIs(result["schedule"]["insert"], True)
        self.assertEqual(result["food"], {"ingredients": []})

    def test_trailing_comma_inside_list_keeps_outer_object(self):
        result = extract_json_object('{"timeline": [{"id":"a"},{"id":"b"},], "outfit": "x"}')
        self.assertEqual(result["outfit"], "x")
        self.assertEqual(len(result["timeline"]), 2)

    def test_truncated_outer_object_is_repaired(self):
        result = extract_json_object('{"timeline": [{"id":"a"},{"id":"b"}], "outfit": {"top":"白')
        self.assertEqual(len(result["timeline"]), 2)

    def test_stray_braces_in_prose_still_skipped(self):
        self.assertEqual(extract_json_object('说明{注意} {"a":1,}'), {"a": 1})
        self.assertEqual(extract_json_object('说明{注意} {"a": 1}'), {"a": 1})
        self.assertEqual(extract_json_object('我想想{ 然后 {"a":1}'), {"a": 1})
        self.assertEqual(extract_json_object('先列个大纲{\n然后输出：\n{"a":1, "b":2}'), {"a": 1, "b": 2})
        self.assertEqual(extract_json_object('{"a":1} {"b":2}'), {"a": 1})


# ------------------------------------------------------------------ infra#2


class DateRollover(unittest.TestCase):
    def test_start_rolls_forward(self):
        dec30 = date(2026, 12, 30)
        self.assertEqual(parse_schedule_date_range("1-3", dec30), (date(2027, 1, 3), date(2027, 1, 3)))
        self.assertEqual(parse_schedule_date_range("1-3..1-5", dec30), (date(2027, 1, 3), date(2027, 1, 5)))
        nov28 = date(2026, 11, 28)
        self.assertEqual(parse_schedule_date_range("3", nov28), (date(2026, 12, 3), date(2026, 12, 3)))
        self.assertEqual(parse_schedule_date_range("28", nov28), (nov28, nov28))
        # an explicit year never moves
        self.assertEqual(parse_schedule_date_range("2026-01-03", dec30)[0], date(2026, 1, 3))
        # unchanged earlier behaviour
        july = date(2026, 7, 27)
        self.assertEqual(parse_schedule_date_range("8-3", july)[0], date(2026, 8, 3))
        self.assertEqual(parse_schedule_date_range("29", july)[0], date(2026, 7, 29))

    def test_rolled_day_that_does_not_exist_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "开始日期不对"):
            parse_schedule_date_range("30", date(2027, 1, 31))  # Feb 30


# ------------------------------------------------------------------ infra#3


class UsageTimezone(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        model_usage.set_timezone(None)
        self.tmp.cleanup()

    def test_calls_without_now_count_on_the_plugin_date(self):
        utc_moment = datetime(2026, 11, 24, 20, 30, tzinfo=timezone.utc)  # 11-25 04:30 in Shanghai

        class HostClock(datetime):
            @classmethod
            def now(cls, tz=None):
                return utc_moment.astimezone(tz) if tz else utc_moment.replace(tzinfo=None)

        class Provider:
            async def text_chat(self, **kwargs):
                return SimpleNamespace(completion_text="好")

        model_usage.set_timezone(TZ)
        config = {"cost_settings": {"daily_call_limit": 5}}
        with patch.object(model_usage, "datetime", HostClock):
            for _ in range(5):
                asyncio.run(model_usage.text_chat(
                    Provider(), data_dir=self.dir, config=config, session_id="proactive_message::x", prompt="p"
                ))
            with self.assertRaises(model_usage.DailyLimitReached):
                asyncio.run(model_usage.text_chat(
                    Provider(), data_dir=self.dir, config=config, session_id="proactive_message::x", prompt="p"
                ))
        stored = json.loads((self.dir / model_usage.FILE).read_text(encoding="utf-8"))
        self.assertEqual(list(stored["days"]), ["2026-11-25"])
        self.assertEqual(model_usage.summary(self.dir, utc_moment.astimezone(TZ))["today"], 5)


# ------------------------------------------------------------------ infra#4


class Integrations(unittest.TestCase):
    def test_loaded_plugin_with_other_folder_name_is_listed_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for folder in ("astrbot_plugin_meme_manager", "astrbot_plugin_unloaded"):
                (root / "plugins" / folder).mkdir(parents=True)
                (root / "plugins" / folder / "metadata.yaml").write_text("version: 1.0\n", encoding="utf-8")
            data_dir = root / "plugin_data" / "astrbot_plugin_simlife_world"
            data_dir.mkdir(parents=True)
            meta = SimpleNamespace(name="meme_manager", root_dir_name="astrbot_plugin_meme_manager", activated=True, reserved=False)
            plugin = SimpleNamespace(data_dir=data_dir, context=SimpleNamespace(get_all_stars=lambda: [meta]))
            result = collect_integrations(plugin)
        self.assertEqual(result["counts"], {"total": 2, "active": 1, "inactive": 1})
        names = {item["name"]: item["activated"] for item in result["items"]}
        self.assertNotIn("astrbot_plugin_meme_manager", names)
        self.assertIs(names["astrbot_plugin_unloaded"], False)


# ------------------------------------------------------------------ infra#5


class StorageRobustness(unittest.TestCase):
    def test_broken_entries_are_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            good = {"date": "2026-11-24", "persona_id": "a", "timeline": life_timeline()}
            (folder / "plans.json").write_text(json.dumps({
                "plans": {
                    "2026-11-24::a": good,
                    "2026-11-23::a": {"date": "2026-11-23", "persona_id": "a", "timeline": ["x"], "status": "failed"},
                    "2026-11-22::a": {**good, "date": "2026-11-22", "budget_bonus": "x"},
                    "2026-11-21::a": "x",
                },
                "schedule_requirements": {"r": "x"},
            }), encoding="utf-8")
            (folder / "sessions.json").write_text(json.dumps({
                "sessions": {"ok": {"date": "2026-11-24"}, "bad": "x", "nodate": {"foo": 1}},
            }), encoding="utf-8")
            storage = PluginStorage(folder)
            asyncio.run(storage.load())
            self.assertIn("2026-11-24::a", storage.plans)
            self.assertNotIn("2026-11-23::a", storage.plans)
            self.assertNotIn("2026-11-21::a", storage.plans)
            self.assertEqual(storage.schedule_requirements, {})
            self.assertEqual(set(storage.sessions), {"ok"})

    def test_non_object_containers_read_as_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "plans.json").write_text(json.dumps({"plans": [], "schedule_requirements": "x"}), encoding="utf-8")
            (folder / "sessions.json").write_text(json.dumps({"sessions": "x"}), encoding="utf-8")
            storage = PluginStorage(folder)
            asyncio.run(storage.load())
            self.assertEqual((storage.plans, storage.schedule_requirements, storage.sessions), ({}, {}, {}))


# ------------------------------------------------------------------ tools / admin host


def plan_for(day: str, outfit_summary: str = "清爽的日常造型") -> DailyPlan:
    return DailyPlan.from_dict({
        "date": day, "persona_id": "alice", "timeline": life_timeline(), "outfit": outfit_payload(outfit_summary),
    })


class Personas:
    async def resolve(self, umo):
        return SimpleNamespace(id="alice", prompt="")


class Generator:
    """Fake plan generator; ``during`` runs while the "model" is working."""

    def __init__(self, during=None, fail=False):
        self.during, self.fail, self.calls = during, fail, []

    async def rewrite_outfit(self, plan, persona, *, extra=""):
        self.calls.append(("outfit", plan.date, extra))
        if self.fail:
            raise RuntimeError("boom")
        if self.during:
            self.during(plan)
        return replace(plan, outfit=plan_for(plan.date, "红色连衣裙").outfit, revision="rewritten")

    async def rewrite_schedule(self, plan, persona, **kwargs):
        self.calls.append(("schedule", plan.date, kwargs.get("extra")))
        if self.during:
            self.during(plan)
        return replace(plan, theme="重写后的日程", revision="rewritten")


class Host(LLMToolsMixin, AdminCommandsMixin):
    def __init__(self, data_dir: Path, generator=None, private=True):
        self.storage = PluginStorage(data_dir)
        self.personas = Personas()
        self.plan_generator = generator or Generator()
        self.data_dir = data_dir
        self.config = {"long_term_settings": {"enable": False}}
        self.private = private
        self.context = SimpleNamespace(send_message=AsyncMock(return_value=True))

    def _now(self):
        return NOW

    def _schedule_available_for_umo(self, umo):
        return self.private and "Group" not in umo

    def _daily_generation_flags(self):
        return True, True

    async def _ensure_plan_for_umo(self, umo, **kwargs):
        return SimpleNamespace(id="alice", prompt=""), self.storage.get_plan(NOW.date().isoformat(), "alice")

    async def _reschedule_plan_sessions(self, persona, plan):
        return None

    async def _personal_network_context(self, persona_id):
        return ""


def ev(umo=FRIEND):
    return SimpleNamespace(unified_msg_origin=umo, is_admin=lambda: True)


class ToolsBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def host(self, **kwargs):
        host = Host(self.dir, **kwargs)
        return host

    @staticmethod
    def store(host, plan):
        host.storage.plans[host.storage.plan_key(plan.date, "alice")] = plan


# ------------------------------------------------------------------ commands-tools#6


class SelfieInGroups(ToolsBase):
    def test_group_selfie_is_refused_before_anything_is_rendered(self):
        host = self.host()
        with patch.object(llm_tools.camera_photo, "generate", AsyncMock()) as generate:
            reply = asyncio.run(host._do_take_selfie(ev(GROUP), "笑"))
        self.assertIn("私聊", reply)
        generate.assert_not_awaited()
        host.context.send_message.assert_not_awaited()


# ------------------------------------------------------------------ commands-tools#7 / x-llm-io#4


class FutureOutfit(ToolsBase):
    def call(self, host, when, outfit="红色连衣裙"):
        return asyncio.run(host._do_set_future_outfit(ev(), when, outfit))

    def test_today_is_applied_now_not_stored(self):
        host = self.host()
        self.store(host, plan_for("2026-11-24"))
        reply = self.call(host, "今天")
        self.assertNotIn("已记住", reply)
        self.assertIn("换好了", reply)
        (call,) = host.plan_generator.calls
        self.assertEqual(call[:2], ("outfit", "2026-11-24"))
        self.assertIn("红色连衣裙", call[2])
        self.assertEqual(host.storage.get_plan("2026-11-24", "alice").revision, "rewritten")
        self.assertEqual(host.storage.schedule_requirements, {})

    def test_failed_rewrite_is_reported_honestly(self):
        host = self.host(generator=Generator(fail=True))
        before = plan_for("2026-11-24")
        self.store(host, before)
        reply = self.call(host, "今天")
        self.assertNotIn("已记住", reply)
        self.assertIn("没换成", reply)
        self.assertIs(host.storage.get_plan("2026-11-24", "alice"), before)
        self.assertEqual(host.storage.schedule_requirements, {})

    def test_range_over_planned_and_unplanned_days(self):
        host = self.host()
        self.store(host, plan_for("2026-11-24"))
        reply = self.call(host, "2026-11-24..2026-11-26")
        self.assertIn("2026-11-24 的穿搭换好了", reply)
        self.assertIn("已记住 2026-11-25 至 2026-11-26", reply)
        (item,) = host.storage.schedule_requirements.values()
        self.assertEqual(item.consumed_dates, ("2026-11-24",))
        self.assertEqual(host.storage.active_schedule_requirements("alice", date(2026, 11, 24)), [])
        self.assertEqual(len(host.storage.active_schedule_requirements("alice", date(2026, 11, 25))), 1)

    def test_per_day_cap_on_unplanned_days(self):
        host = self.host()
        for _ in range(10):
            self.assertIn("已记住", self.call(host, "明天"))
        self.assertIn("太多", self.call(host, "明天"))
        self.assertEqual(len(host.storage.active_schedule_requirements("alice", date(2026, 11, 25))), 10)

    def test_span_cap(self):
        host = self.host()
        self.assertIn("366", self.call(host, "2026-11-25..2031-11-25"))
        self.assertEqual(host.storage.schedule_requirements, {})

    def test_past_part_of_a_range_is_ignored(self):
        host = self.host()
        self.store(host, plan_for("2026-11-20"))
        self.call(host, "2026-11-20..2026-11-25")
        self.assertEqual(host.plan_generator.calls, [])  # a past day is never rewritten
        (item,) = host.storage.schedule_requirements.values()
        self.assertEqual(item.start_date, "2026-11-24")


# ------------------------------------------------------------------ x-concurrency#4


class RewriteRace(ToolsBase):
    def test_outfit_rewrite_keeps_edits_made_meanwhile(self):
        host = None

        def chat_inserts(plan):
            self.store(host, replace(plan, theme="和主人视频"))

        host = self.host(generator=Generator(during=chat_inserts))
        self.store(host, plan_for("2026-11-24"))
        asyncio.run(host._cmd_rewrite_part(ev(), "", part="outfit"))
        stored = host.storage.get_plan("2026-11-24", "alice")
        self.assertEqual(stored.theme, "和主人视频")
        self.assertEqual(stored.outfit.summary, "红色连衣裙")

    def test_schedule_rewrite_is_dropped_when_the_plan_changed(self):
        host = None

        def chat_inserts(plan):
            self.store(host, replace(plan, theme="和主人视频"))

        host = self.host(generator=Generator(during=chat_inserts))
        self.store(host, plan_for("2026-11-24"))
        reply = asyncio.run(host._cmd_rewrite_part(ev(), "", part="schedule"))
        self.assertIn("再试", reply)
        self.assertEqual(host.storage.get_plan("2026-11-24", "alice").theme, "和主人视频")

    def test_unchanged_plan_is_stored_as_before(self):
        host = self.host()
        self.store(host, plan_for("2026-11-24"))
        asyncio.run(host._cmd_rewrite_part(ev(), "", part="schedule"))
        self.assertEqual(host.storage.get_plan("2026-11-24", "alice").theme, "重写后的日程")


# ------------------------------------------------------------------ proactive message generator


class Reply:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []

    async def text_chat(self, prompt, session_id):
        self.prompts.append(prompt)
        return SimpleNamespace(completion_text=self.replies.pop(0) if len(self.replies) > 1 else self.replies[0])


def generate(provider, *, decide=False, when=datetime(2026, 7, 14, 12, 0, tzinfo=TZ), delivery=None):
    context = SimpleNamespace(get_using_provider=lambda: provider, get_provider_by_id=lambda _id: None)
    config = {"delivery_settings": {"recent_chat_messages": 0, **(delivery or {})}}
    return asyncio.run(
        ProactiveMessageGenerator(context, config).generate(
            umo=FRIEND, persona=PersonaContext("alice", "persona"), current_time=when,
            current_state="在家", intent="分享午饭", unanswered_count=0, decide=decide,
        )
    )


class DecisionJson(unittest.TestCase):
    """commands-tools#2 / x-llm-io#2"""

    def test_malformed_decisions_are_never_sent_as_json(self):
        cases = {
            '{"decision":"silent","reason":"他在忙","text":"",}': "",
            '{"decision":"silent",“reason”:"r","text":""}': "",
            '{"decision":"silent","reason":"r","text":""}\n（备注：{无}）': "",
            '{"decision":"send","reason":"r","text":"刚下班"} 好的}': "刚下班",
        }
        for decide in (True, False):
            for raw, expected in cases.items():
                with self.subTest(raw=raw, decide=decide):
                    self.assertEqual(generate(Reply(raw), decide=decide), expected)

    def test_raw_line_break_inside_text(self):
        for decide in (True, False):
            result = generate(Reply('{"decision":"send","reason":"r","text":"刚把汤炖上了\n你吃了没"}'), decide=decide)
            self.assertIn("你吃了没", result)
            self.assertNotIn("{", result)
            self.assertNotIn("decision", result)

    def test_unreadable_decision_blob_stays_silent(self):
        self.assertEqual(generate(Reply('{"decision": 1, "text": [}'), decide=True), "")

    def test_plain_prose_still_passes(self):
        self.assertEqual(generate(Reply("刚把汤炖上了")), "刚把汤炖上了")

    def test_parse_decision_trailing_comma(self):
        verdict = ProactiveMessageGenerator.parse_decision('{"decision":"silent","reason":"r","text":"",}')
        self.assertEqual(verdict["decision"], "silent")


class RewritesAreCleaned(unittest.TestCase):
    """commands-tools#4: a rewrite gets the same label / stage-direction / meta cleanup."""

    def test_season_rewrite(self):
        november = datetime(2026, 11, 10, 10, 0, tzinfo=TZ)
        result = generate(Reply("夏日的午后真舒服", "月月：在家把被子叠好了。（打了个哈欠）"), when=november)
        self.assertEqual(result, "在家把被子叠好了。")

    def test_hour_rewrite_with_meta(self):
        night = datetime(2026, 7, 14, 21, 0, tzinfo=TZ)
        result = generate(Reply("窗外在晒太阳呢", "以下是根据她性格设计的回复：被子叠好了。"), when=night)
        self.assertEqual(result, "被子叠好了。")


class FalseSlips(unittest.TestCase):
    """commands-tools#9"""

    def test_compounds_are_not_slips(self):
        self.assertEqual(wrong_hour("加班到现在，太阳穴有点疼", 22), "")
        self.assertEqual(wrong_hour("书房日光灯有点闪", 22), "")
        self.assertEqual(wrong_hour("他性格挺阳光的", 22), "")
        self.assertEqual(wrong_season("喝了两瓶雪花", 7), "")
        self.assertEqual(wrong_season("晚上吃雪花牛肉", 7), "")
        self.assertEqual(wrong_season("买了盒雪花酥", 7), "")

    def test_real_slips_still_caught(self):
        self.assertEqual(wrong_hour("窗外橘猫正晒太阳", 20), "晒太阳")
        self.assertEqual(wrong_hour("阳光照进来", 22), "阳光")
        self.assertEqual(wrong_season("窗外飘雪了", 7), "飘雪")
        self.assertEqual(wrong_season("窗外雪花飘飘", 7), "雪花")

    def test_message_with_a_compound_is_sent(self):
        provider = Reply("又加班，太阳穴一跳一跳的")
        result = generate(provider, when=datetime(2026, 7, 1, 22, 0, tzinfo=TZ))
        self.assertEqual(result, "又加班，太阳穴一跳一跳的")
        self.assertEqual(len(provider.prompts), 1)


class Conversations:
    def __init__(self):
        self.history = []

    async def get_curr_conversation_id(self, umo):
        return "c1"

    async def get_conversation(self, umo, cid):
        return SimpleNamespace(history=json.dumps(self.history, ensure_ascii=False))

    async def add_message_pair(self, cid, user_message, assistant_message):
        for message in (user_message, assistant_message):
            self.history.append(message.model_dump())


class CustomHistoryNote(unittest.TestCase):
    """commands-tools#5"""

    def test_custom_template_keeps_the_mark(self):
        conversations = Conversations()
        context = SimpleNamespace(conversation_manager=conversations)
        generator = ProactiveMessageGenerator(
            context, {"delivery_settings": {"proactive_history_note_template": "（你想起关于{intent}的事）"}}
        )
        for text in ("first", "second"):
            asyncio.run(generator.record_conversation(umo=FRIEND, persona_id="alice", intent="分享午饭", assistant_text=text))
        note = conversations.history[0]["content"][0]["text"]
        self.assertTrue(note.startswith(PROACTIVE_MARK))
        self.assertIn("你想起关于分享午饭的事", note)
        self.assertEqual(asyncio.run(generator.unanswered_texts(FRIEND)), ["second", "first"])
        self.assertEqual(asyncio.run(generator.recent_proactive_texts(FRIEND)), ["second", "first"])

    def test_template_that_already_has_the_mark_is_unchanged(self):
        generator = ProactiveMessageGenerator(
            None, {"delivery_settings": {"proactive_history_note_template": PROACTIVE_MARK + "\n起因：{intent}"}}
        )
        self.assertEqual(generator._history_note("x"), PROACTIVE_MARK + "\n起因：x")


# ------------------------------------------------------------------ nat-prompts#B1 / #B2


class StubTextPart(unittest.TestCase):
    def test_mark_as_temp_returns_the_same_part(self):
        from astrbot.core.agent.message import TextPart

        part = TextPart(text="x").mark_as_temp()
        self.assertEqual(part.text, "x")
        self.assertIs(part._no_save, True)


class OwnerSleepNote(unittest.TestCase):
    def test_chat_sleep_reads_naturally(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = UserStateStore(tmp)
            night = datetime(2026, 11, 24, 22, 50)
            store.set_sleeping(night, place="QQ 聊天里说要去睡", source="chat")
            text = store.describe(night + timedelta(minutes=1))
        self.assertNotIn("说要去睡睡觉", text)
        self.assertNotIn("QQ 聊天里", text)
        self.assertIn("22:50", text)
        self.assertIn("说要去睡了", text)

    def test_window_sleep_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = UserStateStore(tmp)
            night = datetime(2026, 11, 24, 23, 30)
            store.set_sleeping(night, place="卧室的床上", source="window")
            text = store.describe(night + timedelta(minutes=1))
        self.assertIn("已经在卧室的床上睡觉了（23:30 上床）", text)


if __name__ == "__main__":
    unittest.main()
