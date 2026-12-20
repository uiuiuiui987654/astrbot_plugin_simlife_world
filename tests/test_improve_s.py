"""Improve round, agent S: schedule validation, plan retries, must-do matching, day variety,
multistop splitting, the day's small event, diary facts and her small ailments."""

import asyncio
import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from astrbot_plugin_simlife_world.core import (
    books,
    day_variety,
    diary,
    diary_voice,
    generator as generator_module,
    her_ailments,
    item_effects,
    money,
    must_do,
    timeline_rules,
    world_events,
)
from astrbot_plugin_simlife_world.core.generator import AWAY_PHASES, _Job, validate_timeline_realism
from astrbot_plugin_simlife_world.core.mixins import life_events as life_events_module
from astrbot_plugin_simlife_world.core.mixins import planning
from astrbot_plugin_simlife_world.core.mixins.life_events import LifeEventsMixin
from astrbot_plugin_simlife_world.core.models import DailyPlan, ScheduleRequirement, TimelineItem
from astrbot_plugin_simlife_world.core.persona import PersonaContext
from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

from tests.fixtures import life_timeline, outfit_payload
from tests.test_generator import ScriptedLLM, answer, config, generator

TZ = timezone(timedelta(hours=8))
ALICE = PersonaContext("alice", "persona")


def rows(*entries):
    """``(start, end, state, location, activity)`` tuples → timeline dicts."""
    return [
        {"id": f"b{index}", "start": start, "end": end, "state": state, "location": location, "activity": activity,
         "availability": "blocked" if state == "sleep" else "normal"}
        for index, (start, end, state, location, activity) in enumerate(entries)
    ]


# the real 2026-12-14 / 12-15 days (plans.json), the evening blocks of 12-15 copied from 12-14
DEC_14 = rows(
    ("00:00", "09:40", "sleep", "二楼·卧室", "裹着鲸鱼印花上下装睡衣睡着，被子拉到下巴，窗外风声一阵一阵"),
    ("09:40", "10:10", "available", "一楼·浴室", "起床洗漱，先灌一杯温水，把银白长发松松扎成低马尾"),
    ("10:10", "10:40", "available", "一楼·厨房", "把剩的米饭加点水煮成一小锅热粥，配半个咸鸭蛋，坐在早餐桌前慢慢喝"),
    ("10:40", "11:45", "available", "一楼·客厅", "在客厅展开瑜伽垫，对着健身镜做肩颈和腿后侧的慢拉伸，身体有点僵"),
    ("11:45", "12:10", "transit", "路上", "裹上外套围巾，坐公交去市区，车窗上蒙着一层灰白的天光"),
    ("12:10", "12:50", "social", "食堂", "在食堂慢慢吃番茄意面，坐在靠里的位置，把手捂在碗边暖和一下"),
    ("12:50", "13:20", "available", "杂货铺", "顺路去杂货铺补了一根腊肠和一袋小米，跟老板闲扯两句这风刮得人站不住"),
    ("13:20", "13:45", "transit", "路上", "提着袋子坐公交回家，袋子里小米轻轻晃"),
    ("13:45", "14:30", "available", "一楼·客厅", "窝在沙发上盖着毯子小睡一会儿，风声在外头响，睡得不深"),
    ("14:30", "15:30", "focus", "二楼·书房", "在书房接着读上次没看完的书，读到喜欢的段落用钢笔抄两句，又写了写今天的大风天"),
    ("15:30", "16:10", "focus", "一楼·客厅", "坐回钢琴前，把新琴谱里卡住的那段挑出来左右手分开慢慢练"),
    ("16:10", "16:45", "available", "一楼·阳台", "去阳台给绿植浇水剪枯叶，把晾着的衣服收进来，隔着栏杆看外面被风吹得乱晃的街"),
    ("16:45", "17:30", "available", "一楼·厨房", "把剩的米饭热一热，切半根腊肠和几片青椒一起炒了，配一小碟泡菜"),
    ("17:30", "18:10", "available", "一楼·餐厅", "在餐厅慢慢吃腊肠炒饭配泡菜，暖热的一口一口吃完"),
    ("18:10", "19:00", "available", "一楼·浴室", "冲个热水澡洗头，把出门沾的风寒冲掉，浴室里水汽蒙蒙"),
    ("19:00", "20:00", "available", "二楼·影音室", "在影音室放一部纪录片，抱着毯子窝在观影沙发上看，风把窗子吹得有点响"),
    ("20:00", "20:40", "available", "二楼·书房", "翻出手账本把今天去食堂和杂货铺的事补完，在旁边画了一小团乱晃的树影"),
    ("20:40", "21:40", "available", "一楼·客厅", "翻出那张很久没放的唱片，窝在沙发上跟着哼了两句，听一会儿风声里的安静"),
    ("21:40", "22:20", "available", "一楼·客厅", "铺开瑜伽垫做了几个缓慢的深呼吸和放松拉伸，让肩颈松下来"),
    ("22:20", "23:00", "available", "二楼·卧室", "靠床头翻两页睡前读物，把今天抄的句子又读了一遍，看了一会儿月亮挂画"),
    ("23:00", "23:40", "available", "二楼·卧室", "放空一会儿，听着窗外风声慢慢把呼吸放慢"),
    ("23:40", "24:00", "available", "二楼·卧室", "调暗床头灯，合上书关灯准备睡，外头风声还没停"),
)
DEC_15 = rows(
    ("00:00", "09:50", "sleep", "二楼·卧室", "裹着鲸鱼连帽连体睡衣睡着，被子拉到下巴，窗外风声还没停"),
    ("09:50", "10:20", "available", "一楼·浴室", "起床洗漱，先灌一杯温水，把银白长发松松扎成低马尾"),
    ("10:20", "10:50", "available", "一楼·厨房", "烤了两片可颂，热了一盒牛奶，坐在早餐桌前慢慢吃"),
    ("10:50", "11:30", "transit", "一楼·玄关", "裹上厚外套围好围巾，下楼去玄关换鞋，拿钥匙出门"),
    ("11:30", "11:55", "transit", "路上", "坐公交去市区，车窗上蒙着一层灰白的天光"),
    ("11:55", "12:25", "available", "菜市场", "在菜市场挑了一把青菜、两个土豆和一根玉米，又跟摊主问了问鱼头新不新鲜"),
    ("12:25", "13:10", "available", "食堂", "在食堂慢慢吃日式咖喱饭，坐在靠里的位置，把手捂在碗边暖和一下"),
    ("13:10", "13:35", "transit", "路上", "提着菜袋坐公交回家，袋子里青菜轻轻晃"),
    ("13:35", "14:20", "available", "一楼·客厅", "窝在沙发上盖着毯子小睡一会儿，风声在外头响，睡得不深"),
    ("14:20", "15:10", "focus", "二楼·书房", "在书房接着读上次没看完的那本书，读到喜欢的段落用钢笔抄了两句"),
    ("15:10", "15:55", "focus", "一楼·客厅", "坐回钢琴前，把新琴谱里卡住的那段挑出来左右手分开慢慢练，有一小节认错了就再弹一遍"),
    ("15:55", "16:35", "available", "一楼·客厅", "把客厅靠近沙发那角的杂志和桌游重新归位，顺手用吸尘器吸了吸地毯边的碎屑"),
    ("16:35", "17:20", "available", "一楼·阳台", "去阳台给绿植浇水剪枯叶，把晾着的衣服收进来叠好，隔着栏杆看外面被风吹得乱晃的街"),
    ("17:20", "18:05", "available", "一楼·厨房", "做鱼头豆腐汤（鱼头煎一下，和豆腐姜片下砂锅慢炖），又热了一小碗米饭"),
    ("18:05", "18:45", "available", "一楼·餐厅", "在餐厅慢慢吃鱼头豆腐汤配米饭，热汤喝下去整个人暖起来"),
    ("18:45", "19:30", "available", "一楼·浴室", "冲个热水澡洗头，把出门沾的风寒冲掉，浴室里水汽蒙蒙"),
    ("19:30", "20:20", "available", "二楼·影音室", "在影音室放一部纪录片，抱着毯子窝在观影沙发上看，风把窗子吹得有点响"),
    ("20:20", "21:35", "focus", "二楼·书房", "翻出手账本把今天去菜市场和食堂的事补完，在旁边画了一小兜青菜和乱晃的树影"),
    ("21:35", "22:15", "available", "一楼·客厅", "铺开瑜伽垫做了几个缓慢的深呼吸和肩颈放松拉伸，让身子松下来"),
    ("22:15", "23:00", "available", "二楼·卧室", "靠床头翻两页睡前读物，把今天抄的句子又读了一遍，看了一会儿月亮挂画"),
    ("23:00", "23:40", "available", "二楼·卧室", "放空一会儿，听着窗外风声慢慢把呼吸放慢"),
    ("23:40", "24:00", "available", "二楼·卧室", "调暗床头灯，合上书关灯准备睡，外头风声还没停"),
)


def day_with_nap(nap):
    return rows(
        ("00:00", "08:00", "sleep", "卧室", "睡觉"),
        ("08:00", "08:30", "available", "厨房", "吃早饭"),
        ("08:30", "12:00", "focus", "书房", "看书"),
        ("12:00", "12:40", "available", "餐厅", "吃午饭"),
        ("12:40", "13:10", "available", "客厅", "练琴"),
        ("13:10", "14:10", "available", "客厅", nap),
        ("14:10", "18:00", "focus", "书房", "看书"),
        ("18:00", "19:00", "available", "餐厅", "吃晚饭"),
        ("19:00", "23:00", "available", "书房", "练琴"),
        ("23:00", "24:00", "sleep", "卧室", "睡觉"),
    )


# --------------------------------------------------------------------- rest-words-miss-naps


class NapsCountAsRest(unittest.TestCase):
    def test_the_ways_she_writes_a_nap_pass(self):
        for nap in (
            "窝在沙发里盖着毯子眯一会儿，雨天屋里暗，睡得比平时沉一点",  # 12-04
            "裹着毯子小睡了一会儿",
            "靠在摇椅上打个盹",
            "坐在阳台上歇一会儿",
            "看完书对着水族箱发了会儿呆",  # 12-06
        ):
            with self.subTest(nap):
                validate_timeline_realism(day_with_nap(nap))

    def test_a_nap_she_can_be_woken_from_still_counts_against_sleep_debt(self):
        from astrbot_plugin_simlife_world.core.life_state import sleep

        day = {"timeline": day_with_nap("窝在沙发里盖着毯子眯一会儿")}
        self.assertEqual(sleep._nap_minutes(day, 15 * 60), 60)
        self.assertEqual(sleep._nap_minutes({"timeline": day_with_nap("看书")}, 15 * 60), 0)

    def test_a_day_without_any_rest_after_noon_is_still_sent_back(self):
        for busy in ("看书", "整理衣柜", "楼下那家店今天歇业，换去另一家"):
            with self.subTest(busy), self.assertRaisesRegex(ValueError, "休息"):
                validate_timeline_realism(day_with_nap(busy))


# --------------------------------------------------------------------- travel-day-home-weather

COLD = SimpleNamespace(prompt_text="晴朗，2~9°C", temperature_low=2, temperature_high=9)
STORM = SimpleNamespace(prompt_text="暴雨，2~9°C", temperature_low=2, temperature_high=9)
TRIP_DAY = rows(
    ("00:00", "08:00", "sleep", "漓江边的民宿", "在民宿睡觉"),
    ("08:00", "08:40", "available", "漓江边的民宿", "在民宿吃早饭"),
    ("08:40", "09:10", "transit", "路上", "坐车去象鼻山"),
    ("09:10", "11:30", "available", "象鼻山", "沿江看象鼻山"),
    ("11:30", "12:10", "transit", "路上", "坐车去阳朔"),
    ("12:10", "13:10", "available", "阳朔西街", "在西街吃啤酒鱼"),
    ("13:10", "14:10", "available", "漓江边的民宿", "回民宿躺一会儿"),
    ("14:10", "17:30", "available", "阳朔西街", "逛西街的小店"),
    ("17:30", "18:30", "available", "夜市", "在夜市吃米粉"),
    ("18:30", "19:00", "transit", "路上", "走回民宿"),
    ("19:00", "23:00", "available", "漓江边的民宿", "在民宿整理照片"),
    ("23:00", "24:00", "sleep", "漓江边的民宿", "睡觉"),
)


class TravelDayIgnoresHomeWeather(unittest.TestCase):
    """2026-11-28 in 桂林: five runs sent back for the cold at home."""

    def setUp(self):
        self.planner = generator(ScriptedLLM())[0]
        self.items = tuple(TimelineItem.from_dict(item) for item in TRIP_DAY)

    def test_the_weather_at_home_does_not_send_back_a_trip_day(self):
        with patch.object(generator_module, "weather_for_date", return_value=STORM):
            with self.assertRaisesRegex(ValueError, "外出"):  # the same day at home would be too much
                self.planner._check_realism(date(2026, 11, 28), "alice", self.items)
            self.planner._check_realism(date(2026, 11, 28), "alice", self.items, away=True)

    def test_at_home_limits_on_lodging_and_sights_are_not_counted(self):
        validate_timeline_realism(TRIP_DAY, willingness=10, health=30, away=True)
        with self.assertRaisesRegex(ValueError, "外出"):
            validate_timeline_realism(TRIP_DAY, willingness=10, health=30)

    def test_body_rules_still_apply_on_a_trip(self):
        short = [dict(item) for item in TRIP_DAY]
        short[0] = {**short[0], "end": "03:00"}
        short.insert(1, {**short[1], "id": "awake", "start": "03:00", "end": "08:00", "state": "available", "activity": "刷手机"})
        with self.assertRaisesRegex(ValueError, "睡眠"):
            validate_timeline_realism(short, away=True)

    def test_the_prompt_leaves_out_the_weather_at_home(self):
        job = _Job(target=date(2026, 11, 28), persona=ALICE, mode="生成日程", schedule=True, outfit=False, theme="",
                   mood="", style="", base=None, update_theme_mood=True, caps=(None, None))
        with patch.object(generator_module, "weather_for_date", return_value=COLD), \
                patch.object(self.planner, "_travel_prompt", return_value=("【旅行】", SimpleNamespace(), "away")):
            extras = self.planner._schedule_prompt_extras(job, "")
        self.assertIn("away", AWAY_PHASES)
        self.assertNotIn("很冷", extras)
        self.assertNotIn("2~9°C", extras)
        self.assertIn("【旅行】", extras)
        with patch.object(generator_module, "weather_for_date", return_value=COLD):
            self.assertIn("很冷", self.planner._schedule_rhythm_prompt(date(2026, 11, 28)))


# --------------------------------------------------------------------- rewrite-all-overwrites-good-plan

DAY = date(2026, 11, 11)
PERSONA = SimpleNamespace(id="alice", prompt="persona")
GOOD = DailyPlan.from_dict({"date": DAY.isoformat(), "persona_id": "alice", "theme": "居家日", "mood": "平静",
                            "outfit": outfit_payload(), "timeline": life_timeline()})
FAILED = DailyPlan(date=DAY.isoformat(), persona_id="alice", theme="生成失败", mood="未知", outfit=None, timeline=(), status="failed")


def planning_host(stored=None, generated=FAILED, requirements=(), now=datetime(2026, 11, 11, 9, 0, tzinfo=TZ)):
    plugin = object.__new__(SimLifeWorldPlugin)
    plugin.config = {"long_term_settings": {"enable": False}}
    plans = {} if stored is None else {f"{DAY.isoformat()}::alice": stored}
    plugin.storage = SimpleNamespace(
        plans=plans,
        schedule_requirements={item.id: item for item in requirements},
        get_plan=lambda day, pid: plans.get(f"{day}::{pid}"),
        get_recent_plans=Mock(return_value=[]),
        active_schedule_requirements=Mock(return_value=list(requirements)),
        consume_schedule_requirements=Mock(),
        plan_key=lambda day, pid: f"{day}::{pid}",
        save_plans=AsyncMock(),
    )
    plugin._personal_network_context = AsyncMock(return_value="")
    plugin._generate_new_character = AsyncMock(return_value="")
    plugin._recent_life_memory = Mock(return_value="")
    plugin._continuity_context = AsyncMock(return_value="")
    plugin._calendar_context = Mock(return_value="")
    plugin.data_dir = None
    plugin.plan_generator = SimpleNamespace(generate=AsyncMock(return_value=generated))
    plugin._now = lambda: now
    plugin.runtime = SimpleNamespace(add_date_job=Mock())
    return plugin


class FailedRewriteKeepsTheDay(unittest.IsolatedAsyncioTestCase):
    async def test_a_failed_rewrite_does_not_replace_a_good_day(self):
        plugin = planning_host(stored=GOOD)
        plan = await plugin._ensure_plan(PERSONA, DAY, force=True, preserve_disabled=True)
        self.assertIs(plan, GOOD)
        self.assertIs(plugin.storage.plans[f"{DAY.isoformat()}::alice"], GOOD)
        plugin.storage.save_plans.assert_not_awaited()
        plugin.storage.consume_schedule_requirements.assert_not_called()

    async def test_the_command_says_the_old_day_stays(self):
        plugin = planning_host(stored=GOOD)
        plugin.personas = SimpleNamespace(resolve=AsyncMock(return_value=PERSONA))
        plugin._reschedule_plan_sessions = AsyncMock()
        reply = await plugin._cmd_rewrite_all(SimpleNamespace(unified_msg_origin="friend-1"), None)
        self.assertIn("原来的日程保持不变", reply)
        plugin._reschedule_plan_sessions.assert_not_awaited()

    async def test_a_failed_rewrite_of_an_empty_day_is_tried_again_later(self):
        plugin = planning_host(stored=None)
        plugin.personas = SimpleNamespace(resolve=AsyncMock(return_value=PERSONA))
        plugin._reschedule_plan_sessions = AsyncMock()
        reply = await plugin._cmd_rewrite_all(SimpleNamespace(unified_msg_origin="friend-1"), None)
        self.assertIn("没成功", reply)
        job_id, _run_at, _callback, *args = plugin.runtime.add_date_job.call_args.args
        self.assertEqual((job_id, args), (planning.PLAN_RETRY_JOB + "alice", ["alice", DAY.isoformat(), 1]))

    async def test_an_on_demand_failure_queues_a_retry(self):
        plugin = planning_host(stored=None)
        plan = await plugin._ensure_plan(PERSONA, DAY)
        self.assertEqual(plan.status, "failed")
        plugin.runtime.add_date_job.assert_called_once()


# --------------------------------------------------------------------- failed-day-retry-ends-at-4am


class RetriesLastTheDay(unittest.TestCase):
    def test_a_day_that_keeps_failing_is_still_retried_in_the_morning_and_afternoon(self):
        now = datetime(2026, 11, 28, 0, 0, tzinfo=TZ)
        runs = []
        for attempt in range(1, len(planning.PLAN_RETRY_MINUTES) + 2):
            plugin = planning_host(now=now)
            plugin._queue_plan_retry("alice", now.date(), attempt)
            if not plugin.runtime.add_date_job.called:
                break
            now = plugin.runtime.add_date_job.call_args.args[1]
            runs.append(now)
        self.assertTrue(any(run.hour >= 8 for run in runs))
        self.assertTrue(any(run.hour >= 14 for run in runs))
        self.assertTrue(all(run.date() == date(2026, 11, 28) for run in runs))

    def test_the_last_attempt_keeps_a_good_day_whose_outfit_is_incomplete(self):
        no_bottom = json.loads(answer())
        no_bottom["outfit"]["items"] = [item for item in no_bottom["outfit"]["items"] if item["category"] != "bottom"]
        bad = json.dumps(no_bottom, ensure_ascii=False)
        dressed = json.dumps({"outfit": outfit_payload("补搭的造型")}, ensure_ascii=False)
        llm = ScriptedLLM(bad, bad, dressed)
        plan = asyncio.run(generator(llm, config(retries=1))[0].generate(date(2026, 7, 14), ALICE))
        self.assertEqual(plan.status, "ok")
        self.assertTrue(plan.has_schedule)
        self.assertEqual(plan.outfit.summary, "补搭的造型")
        self.assertEqual(llm.calls, 3)

    def test_an_incomplete_outfit_is_still_sent_back_before_the_last_attempt(self):
        no_bottom = json.loads(answer())
        no_bottom["outfit"]["items"] = [item for item in no_bottom["outfit"]["items"] if item["category"] != "bottom"]
        llm = ScriptedLLM(json.dumps(no_bottom, ensure_ascii=False), answer())
        plan = asyncio.run(generator(llm, config(retries=1))[0].generate(date(2026, 7, 14), ALICE))
        self.assertEqual((plan.status, plan.has_outfit, llm.calls), ("ok", True, 2))
        self.assertIn("bottom", llm.prompts[1])


# --------------------------------------------------------------------- must-do-matcher-false-negative


class MustDoSaidAnotherWay(unittest.TestCase):
    def test_the_real_day_carries_dinner_nap_and_bath(self):
        wanted = [
            must_do.build("给主人做晚饭", "17:00", "18:30"),
            must_do.build("午睡", "13:00", "14:30"),
            must_do.build("陪主人吃晚饭", "18:00", "19:00"),
            must_do.build("洗澡"),
            must_do.build("去菜市场买菜"),
        ]
        self.assertEqual(must_do.missing(wanted, DEC_15), [])

    def test_dinner_said_as_wan_can(self):
        day = rows(("17:10", "17:50", "available", "厨房", "用剩饭、青菜和鸡蛋简单做个炒饭当晚餐"))
        self.assertEqual(must_do.missing([must_do.build("做晚饭")], day), [])

    def test_a_day_without_it_still_misses_it(self):
        day = rows(
            ("17:00", "18:30", "available", "客厅", "窝在沙发上看剧，吃了两块饼干"),
            ("18:30", "19:00", "available", "菜市场", "去菜市场买菜"),
            ("13:00", "14:30", "focus", "书房", "看书"),
        )
        left = must_do.missing([must_do.build("给主人做晚饭", "17:00", "18:30"), must_do.build("午睡", "13:00", "14:30"),
                                must_do.build("洗澡")], day)
        self.assertEqual([item.text for item in left], ["给主人做晚饭", "午睡", "洗澡"])

    def test_cooking_outside_the_window_does_not_count(self):
        day = rows(("10:00", "11:00", "available", "厨房", "做鱼头豆腐汤"))
        self.assertEqual(len(must_do.missing([must_do.build("给主人做晚饭", "17:00", "18:30")], day)), 1)


def requirement(text, rid):
    return ScheduleRequirement(id=rid, persona_id="alice", start_date=DAY.isoformat(), end_date=DAY.isoformat(),
                               requirement=text, created_at="2026-11-10T20:00:00")


class LeftOutMustStaysListed(unittest.IsolatedAsyncioTestCase):
    async def test_only_the_entries_the_day_carries_are_used_up(self):
        kept = requirement(must_do.requirement_text(must_do.build("去书店", "15:00", "16:00")), "must-book")
        met = requirement(must_do.requirement_text(must_do.build("午睡", "12:00", "14:00")), "must-nap")
        wish = requirement("穿红裙子", "wish")
        plugin = planning_host(stored=None, generated=GOOD, requirements=(kept, met, wish))
        plugin.config["schedule_settings"] = {"daily_outfit_generation_enable": True}
        await plugin._ensure_plan(PERSONA, DAY)
        used = plugin.storage.consume_schedule_requirements.call_args.args[0]
        self.assertEqual(sorted(used), ["must-nap", "wish"])


# --------------------------------------------------------------------- day-variety-misses-yesterday-copy


class CopyingYesterday(unittest.TestCase):
    def test_half_of_yesterday_word_for_word_is_sent_back(self):
        yesterday = day_variety.free_time({"timeline": DEC_14})
        with self.assertRaisesRegex(ValueError, "昨天"):
            day_variety.check_yesterday(DEC_15, yesterday)

    def test_a_habit_or_two_is_fine(self):
        yesterday = day_variety.free_time({"timeline": DEC_14})
        own = [dict(item) for item in DEC_15]
        for index, item in enumerate(own):
            if item["start"] >= "19:30" and item["start"] < "23:40":
                item["activity"] = f"今天换了件事做：第 {index} 件，和昨天都不一样的安排"
        day_variety.check_yesterday(own, yesterday)

    def test_only_the_day_right_before_counts(self):
        plan = DailyPlan.from_dict({"date": "2026-12-14", "persona_id": "p", "theme": "", "mood": "", "outfit": None,
                                    "timeline": DEC_14})
        self.assertTrue(day_variety.yesterday_free_time([plan], date(2026, 12, 15)))
        self.assertEqual(day_variety.yesterday_free_time([plan], date(2026, 12, 16)), [])

    def test_the_generator_retries_and_the_last_attempt_keeps_it(self):
        yesterday = DailyPlan.from_dict({"date": "2026-07-13", "persona_id": "alice", "theme": "", "mood": "",
                                         "outfit": outfit_payload(), "timeline": DEC_14})
        copy = answer(timeline=DEC_15)
        llm = ScriptedLLM(copy, copy)
        planner = generator(llm, config(retries=1))[0]
        with patch.object(planner, "_check_sleep_rhythm"):
            plan = asyncio.run(planner.generate(date(2026, 7, 14), ALICE, history_plans=[yesterday], include_outfit=False))
        self.assertEqual((plan.status, llm.calls), ("ok", 2))
        self.assertIn("昨天", llm.prompts[1])


# --------------------------------------------------------------------- multistop-split-duplicates-leg


class MultistopAlreadyWrittenOut(unittest.TestCase):
    def test_a_leg_whose_shop_comes_next_is_not_split_again(self):
        day = rows(
            ("12:15", "12:35", "transit", "路上", "撑着伞步行去超市，顺路补了香蕉和一小袋燕麦"),
            ("12:35", "13:00", "available", "超市", "在超市生鲜区挑香蕉，又在货架间慢慢逛了一圈"),
        )
        self.assertEqual(timeline_rules.split_multistop_transit(day), day)

    def test_the_stop_gets_the_shop_as_its_place(self):
        day = rows(
            ("17:00", "17:40", "transit", "路上", "步行回家，顺路在杂货铺买酱油"),
            ("17:40", "18:30", "available", "一楼·厨房", "做晚饭"),
        )
        result = timeline_rules.split_multistop_transit(day)
        self.assertEqual(len(result), 4)
        self.assertEqual((result[1]["location"], result[1]["state"]), ("杂货铺", "available"))

    def test_no_shop_named_no_split(self):
        day = rows(("12:15", "12:35", "transit", "路上", "撑着伞步行回家，顺路补了香蕉和一小袋燕麦"))
        self.assertEqual(timeline_rules.split_multistop_transit(day), day)


# --------------------------------------------------------------------- world-event-mood-while-asleep


class Host(LifeEventsMixin):
    def __init__(self, data_dir, now, plan=None):
        self.data_dir = data_dir
        self.config = {"delivery_settings": {"diary_voice_enable": False}}
        self.storage = SimpleNamespace(get_plan=lambda day, persona: plan)
        self._now = lambda: now


class TmpCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()


class SmallEventMoodLastsTheDay(TmpCase):
    def test_a_midnight_event_still_counts_in_the_afternoon(self):
        midnight = datetime(2026, 12, 15, 0, 0, tzinfo=TZ)
        event = {"created": True, "mood": -2, "title": "公交坐过站", "summary": "公交坐过一站，只好多走一段路。"}
        with patch.object(life_events_module.world_events, "get_or_create", return_value=event):
            asyncio.run(Host(self.dir, midnight)._ensure_world_event(SimpleNamespace(id="p"), midnight.date()))
        afternoon = item_effects.apply(self.dir, "p", {"mood": 60}, now=datetime(2026, 12, 15, 15, 0, tzinfo=TZ))
        self.assertEqual(afternoon["mood"], 58)
        night = item_effects.apply(self.dir, "p", {"mood": 60}, now=datetime(2026, 12, 15, 22, 30, tzinfo=TZ))
        self.assertEqual(night["mood"], 60)


# --------------------------------------------------------------------- diary-stale-book-line


class DiaryBookLine(TmpCase):
    def write(self, activity):
        book = next(item for item in books.load_books() if len(item.get("chapters") or []) >= 6)
        money.add_possession(self.dir, "p", {"id": book["id"], "name": book["title"], "book_id": book["id"]}, at=datetime(2026, 10, 1))
        return book

    def diary_for(self, activity):
        day = date(2026, 12, 2)
        timeline = life_timeline(activity=activity)
        for item in timeline:
            if item["activity"] == "看书放松":
                item["activity"] = "听唱片放松"  # the fixture's evening is reading
        plan = DailyPlan.from_dict({"date": day.isoformat(), "persona_id": "p", "theme": "文艺日", "mood": "平静",
                                    "outfit": outfit_payload(), "timeline": timeline})
        asyncio.run(Host(self.dir, datetime(2026, 12, 3, 0, 5), plan)._write_daily_diary(SimpleNamespace(id="p", prompt=""), day))
        return diary.list_entries(self.dir, "p")[-1]["summary"]

    def test_a_finished_book_is_not_listed_every_day(self):
        book = self.write("")
        books.record_reading(self.dir, "p", book["id"], len(book["chapters"]), len(book["chapters"]))
        self.assertNotIn("书：", self.diary_for("在画室画画"))

    def test_a_book_read_that_day_is_listed(self):
        book = self.write("")
        books.record_reading(self.dir, "p", book["id"], 3, len(book["chapters"]))
        summary = self.diary_for("在书房看书")
        self.assertIn(f"《{book['title']}》读到第", summary)

    def test_a_day_without_reading_has_no_book_line(self):
        book = self.write("")
        books.record_reading(self.dir, "p", book["id"], 3, len(book["chapters"]))
        self.assertNotIn("书：", self.diary_for("在画室画画"))


# --------------------------------------------------------------------- world-event-contradicts-plan


class SmallEventFitsTheDay(unittest.TestCase):
    def test_baking_needs_an_oven_not_any_cooking(self):
        cooked = {"timeline": [{"activity": "做玉米炒蛋配米饭", "location": "厨房"}]}
        baked = {"timeline": [{"activity": "用烤箱烤饼干", "location": "厨房"}]}
        self.assertFalse(world_events.fits("烤了一盘饼干，形状不太规整但很香。", cooked))
        self.assertTrue(world_events.fits("烤了一盘饼干，形状不太规整但很香。", baked))
        self.assertTrue(world_events.fits("晚饭盐放多了。", cooked))

    def test_the_diary_sees_the_evening(self):
        timeline = [{"start": f"{hour:02d}:00", "end": f"{hour:02d}:40", "activity": f"第 {hour} 点的事", "location": "家"}
                    for hour in range(7, 23)]
        timeline[0:0] = [{"start": "00:00", "end": "07:00", "activity": "睡觉", "state": "sleep", "location": "卧室"},
                         {"start": "07:00", "end": "07:20", "activity": "起床洗漱", "location": "浴室"}]
        timeline.append({"start": "17:40", "end": "18:30", "activity": "抱着抱枕和老大窝在沙发上看剧", "location": "客厅"})
        text = diary_voice.prompt("你是月月", date(2026, 12, 8), {"timeline": timeline}, [], "", "晴")
        self.assertIn("17:40 抱着抱枕和老大窝在沙发上看剧", text)
        self.assertNotIn("起床洗漱", text)


class SmallEventsSayWhatHappened(unittest.TestCase):
    def test_no_event_leaves_out_what_the_idea_was(self):
        for _title, summary, _mood in world_events.EVENTS:
            self.assertNotIn("不错的点子", summary)
            self.assertNotIn("原定的事", summary)


# --------------------------------------------------------------------- ailment-text-wrong-half


class AilmentKeepsItsOwnWords(unittest.TestCase):
    def test_the_stomach_entry_quotes_the_stomach(self):
        found = her_ailments.found_in("在客厅瑜伽垫上做一段舒缓拉伸，把昨天发僵的腰和腿一点点拉开，胃有点不舒服就喝点粥")
        self.assertIn("胃", found["胃"])
        self.assertNotIn("瑜伽垫", found["胃"])

    def test_a_short_complaint_keeps_what_came_before(self):
        found = her_ailments.found_in("刚吃完一大碗麻辣烫，胃疼")
        self.assertEqual(found["胃"], "刚吃完一大碗麻辣烫，胃疼")


if __name__ == "__main__":
    unittest.main()
