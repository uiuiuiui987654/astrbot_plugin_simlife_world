"""Audit round 2, schedule batch: regressions for the confirmed schedule / long-term / persona bugs."""

import asyncio
import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from astrbot_plugin_simlife_world.core import (
    calendar_notes,
    day_variety,
    generator as generator_module,
    persona_builder,
    schedule_repair,
    timeline_rules,
)
from astrbot_plugin_simlife_world.core.generator import (
    _read_outfit,
    _read_schedule,
    validate_timeline_realism,
)
from astrbot_plugin_simlife_world.core.long_term import LongTermTimelineStore, validate_stage, validate_stage_bundle
from astrbot_plugin_simlife_world.core.models import DailyPlan, ProactiveWindow, TimelineItem
from astrbot_plugin_simlife_world.core.persona import PersonaContext
from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

from tests.fixtures import outfit_payload
from tests.test_generator import ScriptedLLM, answer, config, generator
from tests.test_long_term import bare, semester

TZ = timezone(timedelta(hours=8))
ALICE = PersonaContext("alice", "persona")
DAY = date(2026, 7, 14)


def block(id_, start, end, state="available", availability="normal", activity="看书", location="家"):
    return {"id": id_, "start": start, "end": end, "activity": activity, "state": state,
            "availability": availability, "location": location}


def run(coro):
    return asyncio.run(coro)


# --------------------------------------------------------------------- schedule-gen#1


class MultistopSplitKeepsWindows(unittest.TestCase):
    def test_a_commute_alias_is_split_before_windows_are_checked(self):
        payload = {
            "timeline": [
                block("s", "00:00", "07:00", "sleep", "blocked", "睡觉"),
                block("t", "07:00", "08:00", "commute", "low", "步行回家，顺路在便利店买牛奶"),
                block("h", "08:00", "24:00"),
            ],
            "proactive_windows": [{"id": "w", "at": "07:02", "intent": "问候", "source_item_id": "t"}],
            "budget_bonus": {},
        }
        timeline, windows, _ = _read_schedule(payload, (None, None))
        self.assertEqual([item["id"] for item in timeline], ["s", "t~a", "t", "t~b", "h"])
        self.assertEqual(windows[0]["source_item_id"], "t~a")
        items = tuple(TimelineItem.from_dict(item) for item in timeline)
        DailyPlan(date="2026-11-24", persona_id="p", theme="", mood="", outfit=None, timeline=items,
                  proactive_windows=tuple(ProactiveWindow.from_dict(w) for w in windows))

    def test_a_stored_unsplit_plan_is_split_with_its_windows(self):
        items = tuple(TimelineItem.from_dict(item) for item in [
            block("s", "00:00", "07:00", "sleep", "blocked", "睡觉"),
            block("t", "07:00", "08:00", "transit", "low", "步行回家，顺路在便利店买牛奶"),
            block("h", "08:00", "24:00"),
        ])
        plan = DailyPlan(date="2026-11-24", persona_id="p", theme="", mood="", outfit=None, timeline=items,
                         proactive_windows=(ProactiveWindow(id="w", at="07:00", intent="问候", source_item_id="t"),))
        with self.assertRaises(ValueError):  # what the old startup step did
            from dataclasses import replace
            replace(plan, timeline=timeline_rules.split_plan_timeline(plan.timeline))
        split = timeline_rules.split_plan(plan)
        self.assertEqual([item.id for item in split.timeline], ["s", "t~a", "t", "t~b", "h"])
        self.assertEqual(split.proactive_windows[0].source_item_id, "t~a")
        self.assertIs(timeline_rules.split_plan(split), split)  # nothing left to split


# --------------------------------------------------------------------- schedule-gen#5


class MultistopNeedsAStop(unittest.TestCase):
    def test_doing_something_on_the_way_is_not_a_stop(self):
        for text in ("坐地铁去公司，途中刷手机看新闻", "开车路过海边回家"):
            with self.subTest(text):
                result = timeline_rules.split_multistop_transit([block("t1", "08:00", "08:40", "transit", "low", text, "地铁")])
                self.assertEqual(len(result), 1)
                self.assertEqual(result[0]["state"], "transit")

    def test_real_stops_still_split(self):
        for text in ("步行回家，顺路在杂货铺买东西", "骑车回家，路过花店买了一束花", "坐公交回家，途中去驿站取快递"):
            with self.subTest(text):
                result = timeline_rules.split_multistop_transit([block("t1", "17:00", "17:40", "transit", "low", text)])
                self.assertEqual([item["id"] for item in result], ["t1~a", "t1", "t1~b"])
                self.assertEqual(result[1]["state"], "available")


# --------------------------------------------------------------------- schedule-gen#2 / x-concurrency#3


def planning_host(stored=None):
    plugin = object.__new__(SimLifeWorldPlugin)
    plans = {}
    if stored is not None:
        plans[f"{stored.date}::{stored.persona_id}"] = stored
    plugin.storage = SimpleNamespace(
        plans=plans,
        plan_key=lambda day, pid: f"{day}::{pid}",
        get_plan=lambda day, pid: plans.get(f"{day}::{pid}"),
        save_sessions=AsyncMock(),
    )
    calls = []

    async def fake_generate(persona, target, existing, *, extra, preserve_disabled):
        calls.append(target)
        await asyncio.sleep(0.02)
        plan = DailyPlan(date=target.isoformat(), persona_id=persona.id, theme=f"theme-{len(calls)}", mood="",
                         outfit=None, timeline=())
        plans[f"{target.isoformat()}::{persona.id}"] = plan
        return plan

    plugin._generate_and_store_plan = fake_generate
    return plugin, calls


class PlanGenerationIsSerialised(unittest.IsolatedAsyncioTestCase):
    async def test_concurrent_callers_generate_the_day_once(self):
        plugin, calls = planning_host()
        plans = await asyncio.gather(*(plugin._ensure_plan(ALICE, DAY) for _ in range(3)))
        self.assertEqual(len(calls), 1)
        self.assertEqual({plan.theme for plan in plans}, {"theme-1"})

    async def test_a_forced_refresh_waiting_on_a_lazy_caller_takes_its_plan(self):
        plugin, calls = planning_host()
        lazy = asyncio.create_task(plugin._ensure_plan(ALICE, DAY))
        await asyncio.sleep(0)
        forced = await plugin._ensure_plan(ALICE, DAY, force=True)
        self.assertEqual((await lazy).theme, "theme-1")
        self.assertEqual(forced.theme, "theme-1")
        self.assertEqual(len(calls), 1)

    async def test_a_forced_rewrite_with_its_own_request_still_regenerates(self):
        good = DailyPlan(date=DAY.isoformat(), persona_id="alice", theme="old", mood="", outfit=None, timeline=())
        plugin, calls = planning_host(good)
        plan = await plugin._ensure_plan(ALICE, DAY, force=True, extra="下午去看电影")
        self.assertEqual((plan.theme, len(calls)), ("theme-1", 1))

    async def test_the_retry_schedules_a_plan_stored_meanwhile(self):
        good = DailyPlan(date=DAY.isoformat(), persona_id="alice", theme="居家日", mood="", outfit=None, timeline=())
        plugin = object.__new__(SimLifeWorldPlugin)
        plugin.refresh_lock = asyncio.Lock()
        plugin._now = lambda: datetime(2026, 7, 14, 0, 21, tzinfo=TZ)
        plugin.storage = SimpleNamespace(get_plan=Mock(return_value=good), save_sessions=AsyncMock())
        plugin.policy = SimpleNamespace(enabled_sessions=Mock(return_value=["friend-1", "group-1"]))
        plugin.personas = SimpleNamespace(resolve=AsyncMock(return_value=SimpleNamespace(id="alice")))
        plugin._ensure_plan = AsyncMock()
        plugin._schedule_session = AsyncMock()
        await plugin._retry_failed_plan("alice", DAY.isoformat(), 1)
        plugin._ensure_plan.assert_not_awaited()
        self.assertEqual([call.args[0] for call in plugin._schedule_session.await_args_list], ["friend-1", "group-1"])
        self.assertIs(plugin._schedule_session.await_args_list[0].args[2], good)


# --------------------------------------------------------------------- x-concurrency#2


class DailyRefreshKeepsAGoodPlan(unittest.IsolatedAsyncioTestCase):
    def host(self, stored, tmp):
        plugin = object.__new__(SimLifeWorldPlugin)
        plugin.config = {}
        plugin.data_dir = Path(tmp)
        plugin.refresh_lock = asyncio.Lock()
        plugin._now = lambda: datetime(2026, 7, 14, 7, 0, tzinfo=TZ)
        plans = {f"{DAY.isoformat()}::alice": stored} if stored else {}
        plugin.storage = SimpleNamespace(
            plans=plans,
            get_plan=lambda day, pid: plans.get(f"{day}::{pid}"),
            prune_schedule_requirements=Mock(),
            save_plans=AsyncMock(),
            save_sessions=AsyncMock(),
        )
        plugin.policy = SimpleNamespace(enabled_sessions=Mock(return_value=["friend-1"]))
        plugin.personas = SimpleNamespace(resolve=AsyncMock(return_value=ALICE))
        for name in (
            "_check_long_term_renewals", "_record_completed_personal_network_events", "_process_deliveries",
            "_ensure_world_event", "_record_garage_returns", "_settle_work_income", "_write_daily_diary",
            "_write_weekly_diary", "_write_monthly_diary", "_write_yearly_diary", "_record_anniversary",
            "_schedule_session", "_queue_special_days", "_archive_yesterday", "_queue_weekly_note",
            "_queue_absence_check_ins", "_digest_chats",
        ):
            setattr(plugin, name, AsyncMock())
        plugin._fit_world_event = Mock()
        plugin._queue_plan_retry = Mock()
        plugin._ensure_plan = AsyncMock(side_effect=lambda persona, day, force=False: stored or GOOD_PLAN)
        return plugin

    async def test_an_ok_plan_is_not_regenerated(self):
        with tempfile.TemporaryDirectory() as tmp:
            plugin = self.host(GOOD_PLAN, tmp)
            await plugin._daily_refresh()
            plugin._ensure_plan.assert_awaited_once_with(ALICE, DAY, force=False)

    async def test_a_failed_or_missing_plan_is_still_regenerated(self):
        failed = DailyPlan(date=DAY.isoformat(), persona_id="alice", theme="生成失败", mood="", outfit=None,
                           timeline=(), status="failed")
        for stored in (failed, None):
            with self.subTest(stored=stored), tempfile.TemporaryDirectory() as tmp:
                plugin = self.host(stored, tmp)
                await plugin._daily_refresh()
                plugin._ensure_plan.assert_awaited_once_with(ALICE, DAY, force=True)


GOOD_PLAN = DailyPlan(date=DAY.isoformat(), persona_id="alice", theme="居家日", mood="", outfit=None, timeline=())


# --------------------------------------------------------------------- schedule-gen#3


def night(wake, bed):
    return [{"start": "00:00", "end": wake, "activity": "睡觉", "state": "sleep"},
            {"start": wake, "end": bed, "activity": "白天", "state": "available"},
            {"start": bed, "end": "24:00", "activity": "关灯睡觉", "state": "sleep"}]


class LongConfiguredRhythm(unittest.TestCase):
    def test_the_configured_rhythm_itself_passes(self):
        day_variety.check_sleep(night("08:00", "22:00"), "08:00", "22:00", weekend=False, rest_more=False)
        day_variety.check_sleep(night("09:00", "23:00"), "09:00", "23:00", weekend=False, rest_more=False)

    def test_drifting_further_is_still_sent_back(self):
        with self.assertRaises(ValueError):
            day_variety.check_sleep(night("09:30", "21:30"), "08:00", "22:00", weekend=False, rest_more=False)


# --------------------------------------------------------------------- schedule-gen#4


class BadTemplates(unittest.TestCase):
    def test_a_brace_in_a_template_fails_the_day_instead_of_raising(self):
        cases = {
            "complete_generation_prompt_template": (True, True),
            "schedule_prompt_template": (True, False),
            "outfit_prompt_template": (False, True),
        }
        for key, (with_schedule, with_outfit) in cases.items():
            for text in ('X {date} {"timeline": []}', "X {", "X {0}"):
                with self.subTest(key=key, text=text):
                    llm = ScriptedLLM(answer())
                    gen, _ = generator(llm, config(**{key: text}))
                    plan = run(gen.generate(DAY, ALICE, include_schedule=with_schedule, include_outfit=with_outfit))
                    self.assertEqual(plan.status, "failed")
                    self.assertEqual(llm.calls, 0)
                    self.assertFalse(gen.generating)


# --------------------------------------------------------------------- schedule-gen#6


def realism_day(midday, evening, rest=None):
    rows = [block("n", "00:00", "07:00", "sleep", "blocked", "睡觉", "卧室"),
            block("m", "07:00", "12:00", "busy", "low", "写代码", "书房")]
    if rest:
        rows += [block("a", "12:00", "13:00", activity=midday), block("r", "13:00", "14:00", "sleep", "blocked", rest, "卧室"),
                 block("b", "14:00", "18:00", activity="看书")]
    else:
        rows += [block("a", "12:00", "18:00", activity=midday)]
    rows += [block("e", "18:00", "23:00", activity=evening), block("z", "23:00", "24:00", "sleep", "blocked", "睡觉", "卧室")]
    return tuple(TimelineItem.from_dict(item) for item in rows)


class RealismChecks(unittest.TestCase):
    def test_the_night_sleep_is_not_an_afternoon_rest(self):
        with self.assertRaisesRegex(ValueError, "休息"):
            validate_timeline_realism(realism_day("吃午饭然后开会", "晚饭后写报告"))

    def test_words_that_only_look_like_food_are_not_meals(self):
        with self.assertRaisesRegex(ValueError, "吃饭"):
            validate_timeline_realism(realism_day("去面试", "去菜市场看看", rest="午睡"))

    def test_a_real_day_passes(self):
        validate_timeline_realism(realism_day("吃午饭", "做晚饭", rest="午睡"))


def cold_rows(trips, stops=1):
    """A full day with ``trips`` separate trips out in the afternoon, each visiting ``stops`` places."""
    rows = [block("n", "00:00", "07:00", "sleep", "blocked", "睡觉", "卧室"),
            block("m", "07:00", "12:00", activity="吃早饭后看书"),
            block("a", "12:00", "13:00", activity="吃午饭"),
            block("r", "13:00", "14:00", "sleep", "blocked", "午睡", "卧室")]
    minute = 14 * 60

    def add(id_, length, **fields):
        nonlocal minute
        start, end = minute, minute + length
        rows.append(block(id_, f"{start // 60:02d}:{start % 60:02d}", f"{end // 60:02d}:{end % 60:02d}", **fields))
        minute = end

    for trip in range(trips):
        add(f"go{trip}", 10, state="transit", activity="出门", location="路上")
        for stop in range(stops):
            add(f"o{trip}_{stop}", 20, activity="逛逛", location=f"商场{trip}_{stop}")
        add(f"back{trip}", 10, state="transit", activity="回家", location="路上")
        add(f"h{trip}", 20, activity="在家歇会儿", location="客厅")
    rows += [block("e", f"{minute // 60:02d}:{minute % 60:02d}", "23:00", activity="做晚饭"),
             block("z", "23:00", "24:00", "sleep", "blocked", "睡觉", "卧室")]
    return rows


def cold_day(trips, stops=1):
    return tuple(TimelineItem.from_dict(item) for item in cold_rows(trips, stops))


COLD = SimpleNamespace(prompt_text="晴朗，3~12°C", temperature_low=3, temperature_high=12)


class ColdDayOutings(unittest.TestCase):
    """2026-11-28: a 3°C morning sent back every attempt because the cold limit counted timeline items."""

    def test_one_trip_with_several_stops_is_one_outing(self):
        validate_timeline_realism(cold_day(1, stops=5), extreme_cold=True)

    def test_the_allowed_number_of_trips_passes(self):
        validate_timeline_realism(cold_day(generator_module.COLD_OUTINGS, stops=2), extreme_cold=True)

    def test_a_cold_day_with_too_many_trips_is_still_sent_back(self):
        with self.assertRaisesRegex(ValueError, "5°C"):
            validate_timeline_realism(cold_day(generator_module.COLD_OUTINGS + 1), extreme_cold=True)

    def test_the_last_attempt_keeps_the_day_and_reports_the_limits(self):
        broken = validate_timeline_realism(cold_day(generator_module.COLD_OUTINGS + 1), extreme_cold=True, strict=False)
        self.assertEqual(len(broken), 1)
        self.assertIn("5°C", broken[0])

    def test_the_last_attempt_still_rejects_a_broken_timeline(self):
        gappy = tuple(item for item in cold_day(1) if item.id != "a")
        with self.assertRaisesRegex(ValueError, "空档"):
            validate_timeline_realism(gappy, strict=False)

    def test_the_cold_limit_is_in_the_schedule_prompt(self):
        mild = SimpleNamespace(prompt_text="晴朗，8~16°C", temperature_low=8, temperature_high=16)
        planner = generator(ScriptedLLM())[0]
        with patch.object(generator_module, "weather_for_date", return_value=COLD):
            self.assertIn(f"最多 {generator_module.COLD_OUTINGS} 趟", planner._schedule_rhythm_prompt(DAY))
        with patch.object(generator_module, "weather_for_date", return_value=mild):
            self.assertNotIn("很冷", planner._schedule_rhythm_prompt(DAY))

    def test_the_last_attempt_keeps_a_cold_day_with_too_many_trips(self):
        busy = answer(timeline=cold_rows(generator_module.COLD_OUTINGS + 1))
        llm = ScriptedLLM(busy, busy)
        with patch.object(generator_module, "weather_for_date", return_value=COLD):
            plan = asyncio.run(generator(llm, config(retries=1))[0].generate(
                DAY, ALICE, include_schedule=True, include_outfit=False))
        self.assertEqual(len(llm.prompts), 2)  # the first answer was still sent back
        self.assertEqual(plan.status, "ok")
        self.assertTrue(plan.has_schedule)

    def test_rewriting_over_a_failed_day_saves_a_normal_plan(self):
        """/日程 重写 passes today's failed placeholder as the base; its status must not carry over."""
        failed = DailyPlan(date=DAY.isoformat(), persona_id=ALICE.id, theme="生成失败", mood="未知",
                           outfit=None, timeline=(), status="failed", revision="x")
        windowed = answer(proactive_windows=[{"id": "p1", "at": "15:00", "intent": "问候",
                                              "audience": "private", "source_item_id": "all-afternoon"}])
        llm = ScriptedLLM(windowed)
        plan = asyncio.run(generator(llm)[0].generate(
            DAY, ALICE, include_schedule=True, include_outfit=True, base_plan=failed))
        self.assertEqual(plan.status, "ok")
        self.assertTrue(plan.has_schedule)
        self.assertEqual(len(plan.proactive_windows), 1)


# --------------------------------------------------------------------- schedule-gen#7


class WrappedCompleteAnswer(unittest.TestCase):
    def test_the_outfit_inside_the_wrapper_is_found(self):
        payload = {"daily_plan": {"timeline": [block("a", "00:00", "24:00")], "outfit": outfit_payload("休闲")}}
        timeline, _, _ = _read_schedule(json.loads(json.dumps(payload)), (None, None))
        self.assertEqual(len(timeline), 1)
        self.assertEqual(_read_outfit(payload, "casual", alone=False).summary, "休闲")

    def test_an_outer_outfit_beside_a_wrapped_schedule_still_works(self):
        payload = {"schedule": {"timeline": [block("a", "00:00", "24:00")]}, "outfit": outfit_payload("外层")}
        self.assertEqual(_read_outfit(payload, "casual", alone=False).summary, "外层")


# --------------------------------------------------------------------- schedule-gen#8


class HonestThemeDoesNotStick(unittest.TestCase):
    def test_a_rejected_attempt_does_not_relabel_the_next_one(self):
        cfg = config(retries=1)
        cfg["creative_pool"] = {"themes": ["工作日"]}
        bad_window = {"id": "w", "at": "09:00", "intent": "问候", "audience": "both", "source_item_id": "missing"}
        llm = ScriptedLLM(answer(proactive_windows=[bad_window]), answer())
        gen, _ = generator(llm, cfg)
        seen = []

        def honest(theme, minutes):
            seen.append(theme)
            return "休闲日" if len(seen) == 1 else theme  # first answer has no work, the second has

        with patch.object(generator_module.day_variety, "honest_theme", side_effect=honest):
            plan = run(gen.generate(DAY, PersonaContext("alice", "你在一家公司上班"), include_schedule=True, include_outfit=False))
        self.assertEqual(llm.calls, 2)
        self.assertEqual(seen, ["工作日", "工作日"])
        self.assertEqual(plan.theme, "工作日")


# --------------------------------------------------------------------- schedule-gen#9


class MidnightAndCase(unittest.TestCase):
    def test_a_last_end_written_as_0000_means_24_00(self):
        timeline = [block("a", "00:00", "08:00", "sleep", "blocked"), block("b", "08:00", "23:00"),
                    block("c", "23:00", "00:00", "sleep", "blocked")]
        schedule_repair.close_seams(timeline)
        self.assertEqual(timeline[-1]["end"], "24:00")
        for item in timeline:
            TimelineItem.from_dict(item)

    def test_known_labels_in_other_case_are_lowercased(self):
        timeline = [block("a", "00:00", "24:00", state="Sleep", availability="Blocked")]
        schedule_repair.fix_labels(timeline)
        self.assertEqual((timeline[0]["state"], timeline[0]["availability"]), ("sleep", "blocked"))
        TimelineItem.from_dict(timeline[0])


# --------------------------------------------------------------------- schedule-longterm-persona#1


CLASHING_RULES = [
    {"weekdays": [1, 3], "start": "08:00", "end": "09:40", "title": "高数"},
    {"weekdays": [1], "start": "09:00", "end": "10:40", "title": "英语"},
]


class FixedEventClashes(unittest.TestCase):
    def test_overlapping_weekly_rules_are_refused(self):
        with self.assertRaisesRegex(ValueError, "重叠"):
            validate_stage(semester(weekly_rules=CLASHING_RULES), "student")

    def test_overlapping_special_dates_are_refused(self):
        dates = [{"date": "2026-09-08", "start": "14:00", "end": "16:00", "title": "讲座"},
                 {"date": "2026-09-08", "start": "15:00", "end": "17:00", "title": "社团"}]
        with self.assertRaisesRegex(ValueError, "重叠"):
            validate_stage(semester(special_dates=dates), "student")

    def test_no_clash_on_different_days_or_optional_events(self):
        rules = [dict(CLASHING_RULES[0]), {**CLASHING_RULES[1], "weekdays": [2]}]
        validate_stage(semester(weekly_rules=rules), "student")
        optional = [dict(CLASHING_RULES[0]), {**CLASHING_RULES[1], "required": False}]
        validate_stage(semester(weekly_rules=optional), "student")

    def test_a_stored_clash_degrades_instead_of_crashing(self):
        stage = validate_stage(semester(weekly_rules=[CLASHING_RULES[0]]), "student")
        stage["weekly_rules"].append({**CLASHING_RULES[1], "location": "", "participants": [], "required": True})
        store = LongTermTimelineStore(Path("unused"))
        store.stages = [stage]
        monday = date(2026, 11, 23)
        self.assertEqual([event["title"] for event in store.expand_day("student", monday)["fixed_events"]], ["高数"])
        self.assertIn("高数", store.format_day_context("student", monday))


# --------------------------------------------------------------------- schedule-longterm-persona#2 / #3


class StageIdCollisions(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def approved_fall(self):
        store = LongTermTimelineStore(self.path)
        fall = validate_stage_bundle({"stages": [bare("stage_1", "秋季学期", "2026-09-01", "2026-12-31")]}, "student")
        run(store.set_draft("student", fall, source="natural", admin_umo="admin", created_at="t"))
        run(store.approve_draft("student", "admin"))
        return store

    def test_an_append_draft_reusing_an_id_does_not_delete_the_current_stage(self):
        store = self.approved_fall()
        winter = validate_stage_bundle({"stages": [bare("stage_1", "寒假", "2027-01-01", "2027-02-20")]}, "student")
        draft = run(store.set_draft("student", winter, source="natural", admin_umo="admin", created_at="t"))
        self.assertNotEqual(draft["stages"][0]["id"], "stage_1")
        run(store.approve_draft("student", "admin"))
        names = [stage["name"] for stage in store.list_for_persona("student")]
        self.assertEqual(names, ["秋季学期", "寒假"])
        self.assertEqual(store.active_stage("student", date(2026, 11, 24))["name"], "秋季学期")
        self.assertEqual(len({stage["id"] for stage in store.list_for_persona("student")}), 2)

    def test_replace_all_still_replaces(self):
        store = self.approved_fall()
        spring = validate_stage_bundle({"stages": [bare("stage_1", "春季学期", "2027-02-21", "2027-06-30")]}, "student")
        run(store.set_draft("student", spring, source="import", admin_umo="admin", created_at="t", mode="replace_all"))
        run(store.approve_draft("student", "admin"))
        self.assertEqual([(s["id"], s["name"]) for s in store.list_for_persona("student")], [("stage_1", "春季学期")])

    def test_a_renewal_reusing_an_id_is_renamed_not_dropped(self):
        store = self.approved_fall()
        renewal = validate_stage_bundle({"stages": [
            bare("stage_1", "寒假", "2027-01-01", "2027-02-20"),
            bare("stage_2", "春季学期", "2027-02-21", "2027-06-30"),
        ]}, "student")
        stored = run(store.add_auto_renewal("student", renewal))
        self.assertEqual([stage["name"] for stage in stored], ["寒假", "春季学期"])
        self.assertNotEqual(stored[0]["id"], "stage_1")
        reloaded = LongTermTimelineStore(self.path)
        run(reloaded.load())
        self.assertEqual(reloaded.active_stage("student", date(2027, 1, 10))["name"], "寒假")
        self.assertEqual(reloaded.find("student", "stage_1")["name"], "秋季学期")
        self.assertEqual(len(reloaded.list_for_persona("student")), 3)


# --------------------------------------------------------------------- schedule-longterm-persona#4


class BirthdayToday(unittest.TestCase):
    TODAY = date(2026, 11, 24)

    def test_hypothetical_and_relative_phrases_are_ignored(self):
        for text in ("要是今天是我生日就好了", "今天是我生日的前一天", "真希望今天是我生日", "今天是我生日礼物到的日子"):
            with self.subTest(text):
                self.assertIsNone(calendar_notes.birthday_in(text, self.TODAY))

    def test_plain_statements_still_count(self):
        for text in ("今天是我生日！", "今天我生日", "今天是我生日", "我今天生日啦", "今天是我的生日哦"):
            with self.subTest(text):
                self.assertEqual(calendar_notes.birthday_in(text, self.TODAY), ("11-24", True))

    def test_a_passing_today_does_not_overwrite_a_stored_birthday(self):
        config = {"calendar_settings": {"special_days": ["03-05 主人生日"]}}
        self.assertFalse(calendar_notes.add_birthday(config, "11-24", replace=False))
        self.assertEqual(config["calendar_settings"]["special_days"], ["03-05 主人生日"])
        self.assertTrue(calendar_notes.add_birthday(config, "04-01"))
        self.assertEqual(config["calendar_settings"]["special_days"], ["04-01 主人生日"])


# --------------------------------------------------------------------- schedule-longterm-persona#5


class HasJob(unittest.TestCase):
    def test_his_job_and_negated_work_do_not_count(self):
        for text in ("你叫小雨，不用上班，每天在家画画玩。", "主人工作累了回家时，你会先给他倒杯水。", "你没有工作，是主人养在家里的猫娘。"):
            with self.subTest(text):
                self.assertFalse(day_variety.has_job(text))

    def test_her_own_job_counts(self):
        for text in ("你在一家咖啡店上班", "你是大学生，平时要上课", "你是一名自由插画师", "你喜欢其他手工，在工作室上班"):
            with self.subTest(text):
                self.assertTrue(day_variety.has_job(text))


# --------------------------------------------------------------------- schedule-longterm-persona#6


class LongPersonaKeptWhole(unittest.TestCase):
    def test_keep_mode_keeps_the_tail_of_a_long_persona(self):
        tail = "【结尾】最重要的口头禅是「哼」。"
        existing = "你叫阿紫，称呼你的主人为「主人」。\n" + "她喜欢安静地画画。" * 1000 + "\n" + tail
        requirements = persona_builder.clean_requirements({"existing": existing})
        text, _, _ = persona_builder.keep_original(requirements, [])
        self.assertIn(tail, text)
        template = len(persona_builder.keep_prompt(""))
        self.assertLessEqual(len(persona_builder.keep_prompt(requirements["existing"])), template + persona_builder.EXISTING_LIMIT)
        self.assertNotIn(tail, persona_builder.request_prompt(requirements))


# --------------------------------------------------------------------- schedule-longterm-persona#7


class RenewalRetry(unittest.IsolatedAsyncioTestCase):
    def host(self, tmp, now):
        plugin = object.__new__(SimLifeWorldPlugin)
        plugin.config = {"long_term_settings": {"renewal_max_attempts": 2}}
        plugin.long_term = LongTermTimelineStore(Path(tmp))
        plugin.renewal_attempts = {}
        plugin._now = lambda: now
        jobs = []
        plugin.runtime = SimpleNamespace(
            add_date_job=lambda job_id, at, callback, *args: jobs.append((job_id, callback, args)),
            scheduled_jobs=lambda: [],
        )
        plugin.jobs = jobs
        plugin.plan_generator = SimpleNamespace(generate_long_term_timeline=AsyncMock(side_effect=RuntimeError("超时")))
        plugin.personas = SimpleNamespace(resolve_id=AsyncMock(return_value=SimpleNamespace(id="student")))
        plugin.image_renderer = SimpleNamespace(invalidate_persona=Mock())
        plugin._notify_admin = AsyncMock()
        return plugin

    async def test_a_retry_after_a_manual_approval_does_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            plugin = self.host(tmp, datetime(2027, 1, 20, 0, 5, tzinfo=TZ))
            fall = validate_stage_bundle({"stages": [bare("fall", "秋季学期", "2026-09-01", "2027-01-20")]}, "student")
            await plugin.long_term.set_draft("student", fall, source="natural", admin_umo="admin", created_at="t")
            await plugin.long_term.approve_draft("student", "admin")
            await plugin._check_long_term_renewals(date(2027, 1, 20))
            self.assertEqual(len(plugin.jobs), 1)
            spring = validate_stage_bundle({"stages": [bare("spring", "寒假", "2027-01-21", "2027-02-20")]}, "student")
            await plugin.long_term.set_draft("student", spring, source="natural", admin_umo="admin", created_at="t")
            await plugin.long_term.approve_draft("student", "admin")
            _, callback, args = plugin.jobs[0]
            await callback(*args)
            plugin.plan_generator.generate_long_term_timeline.assert_awaited_once()
            self.assertNotIn("student", plugin.renewal_attempts)
            self.assertEqual(len(plugin.long_term.list_for_persona("student")), 2)

    async def test_an_exhausted_counter_does_not_carry_over_to_a_new_expiry(self):
        with tempfile.TemporaryDirectory() as tmp:
            plugin = self.host(tmp, datetime(2027, 1, 20, 0, 5, tzinfo=TZ))
            fall = validate_stage_bundle({"stages": [bare("fall", "秋季学期", "2026-09-01", "2027-01-20")]}, "student")
            await plugin.long_term.set_draft("student", fall, source="natural", admin_umo="admin", created_at="t")
            await plugin.long_term.approve_draft("student", "admin")
            plugin.renewal_attempts["student"] = 2  # used up earlier
            await plugin._check_long_term_renewals(date(2027, 1, 20))
            self.assertEqual(plugin.renewal_attempts["student"], 1)
            self.assertEqual(len(plugin.jobs), 1)  # a retry is queued again
            self.assertIn("第 1 次", plugin._notify_admin.await_args.args[1])


if __name__ == "__main__":
    unittest.main()
