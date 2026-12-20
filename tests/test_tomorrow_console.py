"""明日控制台: the next day's weather set by hand, and what that day must contain."""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

from astrbot_plugin_simlife_world.core import calendar_notes, models, must_do, weather_override
from astrbot_plugin_simlife_world.core.models import DailyPlan, Weather

from tests.fixtures import life_timeline, outfit_payload
from tests.test_generator import ALICE, DAY, ScriptedLLM, answer, config, generator

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import panel_server  # noqa: E402

SNOW = Weather("大雪", -5, 1, "下了一夜的雪")


class Reset(unittest.TestCase):
    """Hand-set weather is process-wide: every test starts and ends without any."""

    def setUp(self):
        models.set_weather_overrides({})
        self.addCleanup(models.set_weather_overrides, {})
        self.data_dir = Path(tempfile.mkdtemp(prefix="simlife-tomorrow-"))


class WeatherSetByHand(Reset):
    def test_everything_that_asks_for_the_day_gets_it(self):
        simulated = models.weather_for_date(DAY)
        weather_override.set_day(self.data_dir, DAY, SNOW)
        self.assertEqual(models.weather_for_date(DAY), SNOW)
        self.assertEqual(models.simulated_weather_for_date(DAY), simulated)
        self.assertEqual(models.weather_for_date(DAY + timedelta(days=1)), models.simulated_weather_for_date(DAY + timedelta(days=1)))
        # the trend note of the day before announces it, and a plan made for the day carries it
        self.assertIn("明天 大雪 -5~1°C", calendar_notes.weather_note(DAY - timedelta(days=1)))
        plan = DailyPlan.from_dict({
            "date": DAY.isoformat(), "persona_id": "alice", "theme": "日常", "mood": "平静",
            "outfit": outfit_payload(), "timeline": life_timeline(),
        })
        self.assertEqual(plan.weather, SNOW)

    def test_survives_a_restart_and_can_be_taken_back(self):
        weather_override.set_day(self.data_dir, DAY, SNOW)
        models.set_weather_overrides({})  # the process went away
        self.assertEqual(weather_override.install(self.data_dir), 1)
        self.assertEqual(models.weather_for_date(DAY), SNOW)
        self.assertTrue(weather_override.clear_day(self.data_dir, DAY))
        self.assertFalse(weather_override.clear_day(self.data_dir, DAY))
        self.assertEqual(models.weather_for_date(DAY), models.simulated_weather_for_date(DAY))

    def test_days_long_past_are_dropped_and_a_broken_entry_is_skipped(self):
        old, recent = DAY - timedelta(days=10), DAY - timedelta(days=1)
        (self.data_dir / weather_override.FILE).write_text(json.dumps({"schema_version": 1, "days": {
            old.isoformat(): SNOW.to_dict(), recent.isoformat(): SNOW.to_dict(), DAY.isoformat(): SNOW.to_dict(),
            "not-a-day": SNOW.to_dict(), (DAY + timedelta(days=1)).isoformat(): {"condition": "", "temperature_low": 1, "temperature_high": 2},
        }}), encoding="utf-8")
        self.assertEqual(weather_override.install(self.data_dir, DAY), 2)
        self.assertIsNone(models.weather_set_by_hand(old))
        self.assertEqual(models.weather_set_by_hand(recent), SNOW)
        stored = json.loads((self.data_dir / weather_override.FILE).read_text(encoding="utf-8"))["days"]
        self.assertEqual(sorted(stored), [recent.isoformat(), DAY.isoformat()])

    def test_plans_already_made_follow_and_let_go(self):
        from types import SimpleNamespace

        def plan(persona, day=DAY):
            return DailyPlan.from_dict({
                "date": day.isoformat(), "persona_id": persona, "theme": "日常", "mood": "平静",
                "outfit": outfit_payload(), "timeline": life_timeline(),
            })

        simulated = models.simulated_weather_for_date(DAY)
        storage = SimpleNamespace(plans={"a": plan("alice"), "b": plan("bob"), "c": plan("alice", DAY + timedelta(days=1))})
        self.assertEqual(weather_override.apply_to_plans(storage, DAY), 0)  # nothing set: nothing to do
        weather_override.set_day(self.data_dir, DAY, SNOW)
        self.assertEqual(weather_override.apply_to_plans(storage, DAY), 2)
        self.assertEqual([storage.plans[key].weather for key in "ab"], [SNOW, SNOW])
        self.assertNotEqual(storage.plans["c"].weather, SNOW)
        self.assertEqual(weather_override.apply_to_plans(storage, DAY), 0)
        weather_override.clear_day(self.data_dir, DAY)
        self.assertEqual(weather_override.apply_to_plans(storage, DAY), 0)  # not told what had been set
        self.assertEqual(weather_override.apply_to_plans(storage, DAY, was=SNOW), 2)
        self.assertEqual(storage.plans["a"].weather, simulated)

    def test_a_day_planned_again_takes_the_weather_set_for_it(self):
        base = DailyPlan.from_dict({
            "date": DAY.isoformat(), "persona_id": "alice", "theme": "日常", "mood": "平静",
            "outfit": outfit_payload(), "timeline": life_timeline("old", "旧日程"),
        })
        weather_override.set_day(self.data_dir, DAY, SNOW)

        stale = replace(base, weather=models.simulated_weather_for_date(DAY))
        llm = ScriptedLLM(answer())
        plan = asyncio.run(generator(llm)[0].generate(DAY, ALICE, include_outfit=False, base_plan=stale))
        self.assertEqual(plan.weather, SNOW)
        self.assertIn("大雪", llm.prompts[0])

    def test_no_file_means_no_days(self):
        models.set_weather_overrides({DAY.isoformat(): SNOW})
        self.assertEqual(weather_override.install(self.data_dir), 0)
        self.assertIsNone(models.weather_set_by_hand(DAY))

    def test_preset_shifts_the_days_own_temperatures(self):
        simulated = models.simulated_weather_for_date(DAY)
        self.assertEqual(weather_override.preset(DAY, simulated.condition), simulated)
        for name in models.WEATHER_KINDS:
            with self.subTest(name=name):
                usual = weather_override.preset(DAY, name)
                self.assertEqual(usual.condition, name)
                self.assertLessEqual(usual.temperature_low, usual.temperature_high)
        unknown = weather_override.preset(DAY, "大雪")
        self.assertEqual((unknown.condition, unknown.description), ("大雪", ""))


class MustItems(unittest.TestCase):
    def test_build_and_parse_round_trip(self):
        timed = must_do.build(" 去书店买手账 ", "14:00", "16:00")
        self.assertEqual(must_do.requirement_text(timed), "【必须安排】14:00-16:00 去书店买手账")
        self.assertEqual(must_do.parse(must_do.requirement_text(timed)), timed)
        free = must_do.build("给主人打个电话")
        self.assertEqual(must_do.parse(must_do.requirement_text(free)), free)
        self.assertIsNone(must_do.parse("那天穿红裙子"))

    def test_bad_entries_say_why(self):
        for text, start, end, word in (
            ("", "", "", "空的"), ("x" * 200, "", "", "太长"), ("去书店", "14:00", "", "都填"),
            ("去书店", "16:00", "14:00", "晚于"), ("去书店", "25:00", "26:00", "14:00"),
        ):
            with self.subTest(text=text[:5], start=start, end=end):
                with self.assertRaises(ValueError) as caught:
                    must_do.build(text, start, end)
                self.assertIn(word, str(caught.exception))

    def test_split_keeps_ordinary_wishes_apart(self):
        must, wishes = must_do.split(["【必须安排】去书店买手账", "那天穿红裙子"])
        self.assertEqual(([item.text for item in must], wishes), (["去书店买手账"], ["那天穿红裙子"]))

    def test_timeline_is_checked_by_its_own_words_and_time(self):
        bookshop = must_do.build("去书店买手账", "14:00", "16:00")
        call = must_do.build("给主人打个电话")
        plain = life_timeline()
        self.assertEqual(must_do.missing([bookshop, call], plain), [bookshop, call])
        with self.assertRaises(ValueError) as caught:
            must_do.check([bookshop], plain)
        self.assertIn("14:00-16:00 去书店买手账", str(caught.exception))
        # worded differently, same place, at that time
        there = life_timeline(activity="在书店挑手账", location="街角书店")
        self.assertEqual(must_do.missing([bookshop], there), [])
        # the right thing at the wrong time does not count
        morning_only = [entry for entry in there if entry["id"] != "all-afternoon"] + [
            {"id": "x", "start": "13:30", "end": "18:00", "activity": "在家看书", "location": "客厅"}
        ]
        self.assertEqual(must_do.missing([bookshop], morning_only), [bookshop])
        # without a time, anywhere in the day will do
        phoned = plain + [{"id": "y", "start": "20:00", "end": "20:10", "activity": "给他打电话聊了几句", "location": "客厅"}]
        self.assertEqual(must_do.missing([call], phoned), [])
        must_do.check([], plain)

    def test_prompt_lists_every_entry(self):
        section = must_do.prompt_section([must_do.build("去书店买手账", "14:00", "16:00"), must_do.build("给主人打个电话")])
        for needle in ("必须安排", "- 14:00-16:00 去书店买手账", "- 给主人打个电话"):
            self.assertIn(needle, section)
        self.assertEqual(must_do.prompt_section([]), "")


class GeneratorHoldsTheDayToIt(unittest.TestCase):
    MUST = (must_do.MustItem("去书店买手账", "14:00", "16:00"),)
    WITH = staticmethod(lambda: answer(timeline=life_timeline(activity="去书店买手账", location="书店")))

    def test_a_day_without_it_is_sent_back_with_the_entry_named(self):
        llm = ScriptedLLM(answer(), self.WITH())
        plan = asyncio.run(generator(llm, config(retries=1))[0].generate(DAY, ALICE, include_outfit=False, must=self.MUST))
        self.assertEqual(llm.calls, 2)
        self.assertIn("必须安排的行程没排进时间线：14:00-16:00 去书店买手账", llm.prompts[1])
        self.assertTrue(plan.has_schedule)
        self.assertTrue(any("书店" in item.activity for item in plan.timeline))

    def test_a_day_with_it_is_taken_at_once(self):
        llm = ScriptedLLM(self.WITH())
        plan = asyncio.run(generator(llm, config(retries=2))[0].generate(DAY, ALICE, include_outfit=False, must=self.MUST))
        self.assertEqual((llm.calls, plan.has_schedule), (1, True))

    def test_the_last_attempt_is_kept_even_without_it(self):
        llm = ScriptedLLM(answer(), answer())
        plan = asyncio.run(generator(llm, config(retries=1))[0].generate(DAY, ALICE, include_outfit=False, must=self.MUST))
        self.assertEqual((llm.calls, plan.has_schedule), (2, True))

    def test_no_entries_changes_nothing(self):
        llm = ScriptedLLM(answer())
        asyncio.run(generator(llm, config(retries=1))[0].generate(DAY, ALICE, include_outfit=False))
        self.assertEqual(llm.calls, 1)


class PlanningHandsThemOver(unittest.IsolatedAsyncioTestCase):
    """The nightly generation: must items go to the generator as fixed points, wishes stay wishes."""

    async def test_must_items_and_wishes_are_told_apart(self):
        from datetime import date
        from types import SimpleNamespace

        from tests.test_daily_generation_switches import PERSONA, host

        plugin = host()
        plugin.storage.active_schedule_requirements.return_value = [
            SimpleNamespace(id="a", requirement="【必须安排】14:00-16:00 去书店买手账"),
            SimpleNamespace(id="b", requirement="那天穿红裙子"),
        ]
        await plugin._ensure_plan(PERSONA, date(2026, 8, 14))
        sent = plugin.plan_generator.generate.await_args.kwargs
        self.assertEqual(sent["must"], (must_do.MustItem("去书店买手账", "14:00", "16:00"),))
        self.assertIn("必须安排的行程", sent["extra"])
        self.assertIn("- 14:00-16:00 去书店买手账", sent["extra"])
        self.assertIn("之前预留的要求：\n- 那天穿红裙子", sent["extra"])
        self.assertNotIn("- 【必须安排】", sent["extra"])

    async def test_outfit_only_generation_does_not_ask_for_a_timeline(self):
        from datetime import date
        from types import SimpleNamespace

        from tests.test_daily_generation_switches import PERSONA, host

        plugin = host(schedule=False)
        plugin.storage.active_schedule_requirements.return_value = [
            SimpleNamespace(id="a", requirement="【必须安排】去书店买手账"),
        ]
        await plugin._ensure_plan(PERSONA, date(2026, 8, 14))
        sent = plugin.plan_generator.generate.await_args.kwargs
        self.assertEqual(sent["must"], ())
        self.assertNotIn("必须安排", sent["extra"])


class Console(Reset):
    """The panel's endpoints, on the demo data the local panel server uses."""

    def setUp(self):
        super().setUp()
        self.api = panel_server.make_api(self.data_dir)
        self.tomorrow = datetime.now(self.api.plugin.timezone).date() + timedelta(days=1)

    def call(self, endpoint="tomorrow", method="GET", **payload):
        return asyncio.run(self.api._tomorrow(endpoint, method, {}, payload))

    def test_view(self):
        view = self.call()
        self.assertTrue(view["ok"])
        self.assertEqual((view["date"], view["persona"], view["planned"]), (self.tomorrow.isoformat(), "demo", False))
        self.assertFalse(view["weather"]["set_by_hand"])
        self.assertEqual([item["condition"] for item in view["presets"]], list(models.WEATHER_KINDS))
        self.assertEqual(view["entries"], [])

    def test_weather_is_set_and_taken_back(self):
        view = self.call("tomorrow/weather", "POST", condition="小雨")
        self.assertEqual((view["weather"]["condition"], view["weather"]["set_by_hand"]), ("小雨", True))
        self.assertIn("带伞", view["weather"]["description"])  # filled in from the usual note
        view = self.call("tomorrow/weather", "POST", condition="大雪", temperature_low=-5, temperature_high=1, description="下了一夜的雪")
        self.assertEqual(view["weather"]["label"], "大雪 -5~1°C")
        self.assertEqual(models.weather_for_date(self.tomorrow), SNOW)
        view = self.call("tomorrow/weather", "POST", clear=True)
        self.assertFalse(view["weather"]["set_by_hand"])
        self.assertEqual(view["weather"]["label"], view["simulated"]["label"])

    def test_weather_that_cannot_be_is_refused(self):
        for payload, word in (
            ({"condition": ""}, "选一种"), ({"condition": "晴朗", "temperature_low": 30, "temperature_high": 10}, "不能高于"),
            ({"condition": "晴朗", "temperature_low": "冷"}, "整数"), ({"condition": "晴朗", "temperature_high": 80, "temperature_low": 60}, "-30"),
            ({"condition": "非常非常非常大的暴风雪"}, "以内"),
        ):
            with self.subTest(payload=payload):
                result = self.call("tomorrow/weather", "POST", **payload)
                self.assertFalse(result["ok"])
                self.assertIn(word, result["error"])
        self.assertIsNone(models.weather_set_by_hand(self.tomorrow))

    def test_entries_are_stored_as_requirements_of_that_day(self):
        view = self.call("tomorrow/must/add", "POST", text="去书店买手账", start="14:00", end="16:00")
        view = self.call("tomorrow/must/add", "POST", text="给主人打个电话")
        self.assertEqual(
            [(entry["must"], entry["start"], entry["end"], entry["text"]) for entry in view["entries"]],
            [(True, "14:00", "16:00", "去书店买手账"), (True, "", "", "给主人打个电话")],
        )
        storage = self.api.plugin.storage
        active = storage.active_schedule_requirements("demo", self.tomorrow)
        self.assertEqual([item.requirement for item in active], ["【必须安排】14:00-16:00 去书店买手账", "【必须安排】给主人打个电话"])
        saved = json.loads((self.data_dir / "plans.json").read_text(encoding="utf-8"))["schedule_requirements"]
        self.assertEqual(len(saved), 2)
        view = self.call("tomorrow/must/remove", "POST", id=view["entries"][0]["id"])
        self.assertEqual([entry["text"] for entry in view["entries"]], ["给主人打个电话"])
        self.assertFalse(self.call("tomorrow/must/remove", "POST", id="gone")["ok"])
        self.assertFalse(self.call("tomorrow/must/add", "POST", text="去书店", start="14:00")["ok"])

    def test_a_full_day_takes_no_more(self):
        for number in range(10):
            self.assertTrue(self.call("tomorrow/must/add", "POST", text=f"第 {number} 件事")["ok"])
        result = self.call("tomorrow/must/add", "POST", text="第十一件事")
        self.assertFalse(result["ok"])
        self.assertIn("先删掉", result["error"])

    def test_a_day_already_planned_is_left_alone(self):
        storage = self.api.plugin.storage
        today = storage.get_plan((self.tomorrow - timedelta(days=1)).isoformat(), "demo")
        planned = replace(today, date=self.tomorrow.isoformat())
        storage.plans[storage.plan_key(self.tomorrow.isoformat(), "demo")] = planned
        self.assertTrue(self.call()["planned"])
        for endpoint, payload in (("tomorrow/weather", {"condition": "小雨"}), ("tomorrow/must/add", {"text": "去书店"})):
            result = self.call(endpoint, "POST", **payload)
            self.assertFalse(result["ok"])
            self.assertIn("已经排好了", result["error"])
        self.assertIsNone(models.weather_set_by_hand(self.tomorrow))

    # ---- today: the day already has its plan

    def today_plan(self):
        today = self.tomorrow - timedelta(days=1)
        return self.api.plugin.storage.get_plan(today.isoformat(), "demo")

    def test_todays_weather_shows_in_todays_plan_at_once(self):
        before = self.today_plan().weather
        view = self.call("tomorrow/weather", "POST", day="today", condition="晴朗")
        self.assertEqual((view["day"], view["locked"], view["planned"]), ("today", False, True))
        self.assertEqual((view["weather"]["condition"], view["weather"]["set_by_hand"]), ("晴朗", True))
        self.assertEqual(self.today_plan().weather.condition, "晴朗")
        saved = json.loads((self.data_dir / "plans.json").read_text(encoding="utf-8"))["plans"]
        self.assertEqual(saved[f"{self.tomorrow - timedelta(days=1)}::demo"]["weather"]["condition"], "晴朗")
        # tomorrow is another day
        self.assertFalse(self.call()["weather"]["set_by_hand"])
        view = self.call("tomorrow/weather", "POST", day="today", clear=True)
        self.assertFalse(view["weather"]["set_by_hand"])
        self.assertEqual(self.today_plan().weather, before)

    def test_todays_entries_wait_for_the_day_to_be_planned_again(self):
        view = self.call("tomorrow/must/add", "POST", day="today", text="主人开车载她去游乐园")
        self.assertEqual([(entry["must"], entry["text"]) for entry in view["entries"]], [(True, "主人开车载她去游乐园")])
        self.assertEqual(self.call()["entries"], [])  # not tomorrow's
        gone = self.call("tomorrow/must/add", "POST", day="today", text="早就过去的事", start="00:00", end="00:01")
        if datetime.now(self.api.plugin.timezone).strftime("%H:%M") > "00:01":
            self.assertIn("已经过去了", gone["error"])
        self.assertFalse(view["can_rewrite"])  # the local panel server has no schedule generator
        refused = asyncio.run(self.api._tomorrow_rewrite({}, {}))
        self.assertIn("/日程 重写", refused["error"])

    def replanner(self, answers):
        """The plugin's real replan on the demo data; only the model's answers are given."""
        from types import SimpleNamespace
        from unittest.mock import AsyncMock

        from astrbot_plugin_simlife_world.core.mixins.planning import PlanningMixin

        plugin = self.api.plugin
        plugin._plan_lock = PlanningMixin._plan_lock.__get__(plugin)
        plugin._replan_timeline = PlanningMixin._replan_timeline.__get__(plugin)
        plugin._day_long_term_context = lambda *_: ""
        plugin._personal_network_context = AsyncMock(return_value="")
        plugin._reschedule_plan_sessions = AsyncMock()
        plugin.personas.resolve_id = AsyncMock(return_value=SimpleNamespace(id="demo", prompt="persona"))
        plugin.plan_generator.rewrite_schedule = AsyncMock(side_effect=answers)
        return plugin

    def with_park(self, plan):
        park = replace(plan.timeline[6], activity="主人开车载她去游乐园，坐了摩天轮", location="游乐园")
        return replace(plan, timeline=plan.timeline[:6] + (park,) + plan.timeline[7:], revision="rewritten")

    def test_planning_today_again_keeps_the_outfit_and_reports_the_new_day(self):
        old = self.today_plan()
        new = self.with_park(old)
        plugin = self.replanner([new, new])
        self.call("tomorrow/weather", "POST", day="today", condition="晴朗")
        self.call("tomorrow/must/add", "POST", day="today", text="主人开车载她去游乐园")
        self.assertTrue(self.call(day="today")["can_rewrite"])
        result = asyncio.run(self.api._tomorrow_rewrite({}, {}))
        self.assertTrue(result["ok"] and result["rewritten"], result)
        self.assertEqual((result["left_out"], result["entries"]), ([], []))  # used up
        self.assertIn("游乐园", json.dumps(result["timeline"], ensure_ascii=False))
        sent = plugin.plan_generator.rewrite_schedule.await_args
        self.assertEqual(sent.kwargs["must"], (must_do.MustItem("主人开车载她去游乐园"),))
        for needle in ("之前已经过去的时段照原日程保留", "今天的天气：晴朗", "- 主人开车载她去游乐园"):
            self.assertIn(needle, sent.kwargs["extra"])
        self.assertEqual(sent.args[0].weather.condition, "晴朗")  # the plan it starts from is already sunny
        stored = self.today_plan()
        self.assertEqual((stored.revision, stored.outfit), ("rewritten", old.outfit))
        plugin._reschedule_plan_sessions.assert_awaited_once()
        saved = json.loads((self.data_dir / "plans.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["schedule_requirements"], {})
        # a day that came back without an entry names it, and keeps it on the list for another try
        self.call("tomorrow/must/add", "POST", day="today", text="去书店买手账")
        result = asyncio.run(self.api._tomorrow_rewrite({}, {}))
        self.assertEqual(result["left_out"], ["去书店买手账"])
        self.assertEqual([entry["text"] for entry in result["entries"]], ["去书店买手账"])

    def test_a_failed_replan_changes_nothing(self):
        old = self.today_plan()
        plugin = self.replanner([RuntimeError("model down"), RuntimeError("model down")])
        self.call("tomorrow/must/add", "POST", day="today", text="主人开车载她去游乐园")
        result = asyncio.run(self.api._tomorrow_rewrite({}, {}))
        self.assertFalse(result["ok"])
        self.assertIn("保持不变", result["error"])
        self.assertIs(self.today_plan(), old)
        self.assertEqual(len(self.call(day="today")["entries"]), 1)  # still waiting
        plugin._reschedule_plan_sessions.assert_not_awaited()
        again = asyncio.run(self.api._tomorrow_rewrite({}, {}))  # not left "still running"
        self.assertNotIn("正在重排", again["error"])

    def test_a_day_changed_meanwhile_is_not_overwritten(self):
        old = self.today_plan()
        plugin = self.replanner([])
        storage = plugin.storage
        edited = replace(old, revision="edited-by-chat")

        async def slow(current, persona, **_kwargs):
            storage.plans[storage.plan_key(old.date, "demo")] = edited  # a chat edit lands during the model call
            return self.with_park(current)

        plugin.plan_generator.rewrite_schedule = slow
        result = asyncio.run(self.api._tomorrow_rewrite({}, {}))
        self.assertFalse(result["ok"])
        self.assertIs(self.today_plan(), edited)

    # ---- a drive out, written into today without the model

    def test_drive_out_is_written_into_today(self):
        from unittest.mock import patch

        from astrbot_plugin_simlife_world.core import together

        old = self.today_plan()
        noon = datetime.now(self.api.plugin.timezone).replace(hour=9, minute=0)
        with patch("astrbot_plugin_simlife_world.core.view_routes.tomorrow.datetime") as clock:
            clock.now.return_value = noon
            view = self.call(day="today")
            self.assertTrue(view["can_drive"])
            self.assertIn("游乐园", view["destinations"])
            result = self.call("tomorrow/drive", "POST", day="today", destination="游乐园", driver="master", start="13:30", stay=120)
            self.assertTrue(result["ok"], result)
            legs = [(item["start"], item["end"], item["activity"], item["location"]) for item in result["timeline"] if "游乐园" in item["activity"]]
            self.assertEqual(legs, [
                ("13:30", "14:00", "主人开车载她去游乐园", "路上"),
                ("14:00", "16:00", together.outing("游乐园", old.date), "游乐园"),
                ("16:00", "16:30", "主人开车载她从游乐园回家", "路上"),
            ])
            stored = self.today_plan()
            self.assertEqual((stored.timeline[0].start, stored.timeline[-1].end, stored.outfit), ("00:00", "24:00", old.outfit))
            saved = json.loads((self.data_dir / "plans.json").read_text(encoding="utf-8"))["plans"][f"{old.date}::demo"]
            self.assertIn("游乐园", json.dumps(saved["timeline"], ensure_ascii=False))
            # herself at the wheel reads differently
            result = self.call("tomorrow/drive", "POST", day="today", destination="书店", driver="self", start="19:00", stay=60)
            self.assertIn("自己开车去书店", json.dumps(result["timeline"], ensure_ascii=False))
            for payload, word in (
                ({"destination": "月球", "start": "13:30"}, "从列表里选"), ({"destination": "游乐园", "start": "08:00"}, "已经过去了"),
                ({"destination": "游乐园", "start": "下午"}, "14:00"), ({"destination": "游乐园", "start": "21:30", "stay": 60}, "睡觉"),
                ({"destination": "游乐园", "start": "21:00", "stay": 240}, "零点"),
            ):
                with self.subTest(payload=payload):
                    refused = self.call("tomorrow/drive", "POST", day="today", **payload)
                    self.assertFalse(refused["ok"])
                    self.assertIn(word, refused["error"])
            self.assertFalse(self.call("tomorrow/drive", "POST", destination="游乐园", start="13:30")["ok"])  # tomorrow has no plan yet

    def test_frontend_is_wired(self):
        page = (ROOT / "views" / "life" / "index.html").read_text(encoding="utf-8")
        for needle in ('id="tomorrow-toggle"', 'data-menu-target="tomorrow-toggle"', 'id="tomorrow-modal"', 'id="tomorrow-body"'):
            self.assertIn(needle, page)
        bundle = (ROOT / "views" / "life" / "app.js").read_text(encoding="utf-8")
        for needle in ("function openTomorrow", "/api/tomorrow", "bindTomorrow();"):
            self.assertIn(needle, bundle)


if __name__ == "__main__":
    unittest.main()
