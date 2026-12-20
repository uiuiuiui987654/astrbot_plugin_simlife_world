"""Regression tests for the audit2 life_state batch."""

import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from astrbot_plugin_simlife_world.core import health_journal
from astrbot_plugin_simlife_world.core.environment import environment_context
from astrbot_plugin_simlife_world.core.life_state import compute
from astrbot_plugin_simlife_world.core.life_state.base import (
    _activity_kind,
    _history_mood_average,
    _low_mood_streak,
)
from astrbot_plugin_simlife_world.core.life_state.body import _recent_harmful_actions
from astrbot_plugin_simlife_world.core.life_state.habits import _apply_furniture_effects
from astrbot_plugin_simlife_world.core.life_state.meals import (
    _apply_hydration_effects,
    _hydration_at,
    _late_caffeine,
)
from astrbot_plugin_simlife_world.core.life_state.sleep import (
    _nap_minutes,
    _sleep_debt,
    _sleep_regularity_minutes,
)
from astrbot_plugin_simlife_world.core.life_state.weather import (
    _heat_exposure_minutes,
    _sunburn_on,
    _sunlight_minutes,
    _weather_exposure_minutes,
    _weather_is_bad,
)


def seg(start, end, activity, state="available", location=""):
    return {"start": start, "end": end, "activity": activity, "state": state, "location": location}


def day_plan(day, timeline, mood="平静", weather=None):
    plan = {"date": day, "mood": mood, "timeline": timeline}
    if weather is not None:
        plan["weather"] = weather
    return plan


class MealWords(unittest.TestCase):
    """life-state-compute#2"""

    def test_meal_wordings_are_eat(self):
        for text in ("午饭：番茄炒蛋盖饭", "宵夜", "早饭", "中饭", "晚饭", "起床洗漱，吃早餐"):
            self.assertEqual(_activity_kind(text, "available"), "eat", text)
        for text in ("晚饭后洗澡", "泡澡", "洗漱"):
            self.assertEqual(_activity_kind(text, "available"), "bath", text)

    def test_breakfast_with_washup_and_lunch_wording(self):
        def run(breakfast, lunch):
            plan = day_plan("2026-11-24", [
                seg("00:00", "07:00", "睡觉", "sleep", "卧室"),
                seg("07:00", "07:40", breakfast, location="餐厅"),
                seg("07:40", "12:00", "在客厅看书", location="客厅"),
                seg("12:00", "12:40", lunch, location="餐厅"),
                seg("12:40", "15:30", "在客厅看书", location="客厅"),
            ])
            return compute(plan, datetime(2026, 11, 24, 15, 30))

        worded = run("起床洗漱，吃早餐：豆浆油条", "午饭：番茄炒蛋盖饭（公司食堂）")
        plain = run("在餐桌吃早餐", "在餐桌吃午餐")
        self.assertFalse(worded["breakfast_skipped"])
        self.assertFalse(worded["lunch_skipped"])
        self.assertEqual(worded["satiety"], plain["satiety"])


class LateClamp(unittest.TestCase):
    """life-state-compute#3"""

    def _hist(self):
        hist = []
        for offset in (3, 2, 1):
            day = (datetime(2026, 11, 24) - timedelta(days=offset)).date().isoformat()
            hist.append(day_plan(day, [
                seg("00:00", "05:30", "睡觉", "sleep", "卧室"),
                seg("05:30", "06:00", "起床洗漱", location="浴室"),
                seg("06:00", "24:00", "加班写报告", "busy", "办公室"),
            ], mood="疲惫焦虑"))
        return hist

    def test_values_are_ints_in_range(self):
        today = day_plan("2026-11-24", [
            seg("00:00", "05:30", "睡觉", "sleep", "卧室"),
            seg("05:30", "24:00", "加班写报告", "busy", "办公室"),
        ], mood="焦虑")
        for hour in (12, 20, 23):
            r = compute(today, datetime(2026, 11, 24, hour, 0), history_plans=self._hist())
            for key in ("energy", "mood", "satiety", "hygiene"):
                self.assertIsInstance(r[key], int, (hour, key, r[key]))
                self.assertTrue(0 <= r[key] <= 100, (hour, key, r[key]))
            self.assertNotIn("精力 -", r["summary"])


class SocialAfterglow(unittest.TestCase):
    """life-state-compute#4"""

    def _hist(self, social_day):
        hist = []
        for d in range(19, 24):
            day = f"2026-11-{d:02d}"
            timeline = [seg("00:00", "07:00", "睡觉", "sleep", "卧室"), seg("09:00", "11:00", "在书房看书", location="书房")]
            if d == social_day:
                timeline.append(seg("15:00", "17:00", "和朋友喝咖啡聊天", "social", "咖啡馆"))
            hist.append(day_plan(day, timeline))
        return hist

    def _today(self):
        return day_plan("2026-11-24", [seg("00:00", "07:00", "睡觉", "sleep", "卧室"), seg("07:00", "12:00", "在客厅看书", location="客厅")])

    def test_two_days_ago_is_lonely_not_afterglow(self):
        r = compute(self._today(), datetime(2026, 11, 24, 12, 0), history_plans=self._hist(22))
        self.assertEqual(r["days_since_social"], 2)
        self.assertTrue(r["lonely"])
        self.assertFalse(r["social_afterglow"])
        self.assertNotIn("昨天和人聊过天", r["summary"])
        self.assertNotIn("昨天和人聊过天", "".join(r.get("details") or []))

    def test_yesterday_is_afterglow(self):
        r = compute(self._today(), datetime(2026, 11, 24, 12, 0), history_plans=self._hist(23))
        self.assertTrue(r["social_afterglow"])
        self.assertFalse(r["lonely"])


class MoodHistoryWindow(unittest.TestCase):
    """life-state-compute#5"""

    def test_old_low_days_do_not_count(self):
        today = day_plan("2026-11-24", [], mood="平静")
        night = [seg("00:00", "07:00", "睡觉", "sleep", "卧室")]
        hist = [day_plan("2026-10-01", night, mood="疲惫"), day_plan("2026-10-02", night, mood="焦虑")]
        self.assertEqual(_low_mood_streak(hist, today), 0)
        self.assertIsNone(_history_mood_average(hist, today))
        full = day_plan("2026-11-24", [seg("00:00", "07:00", "睡觉", "sleep", "卧室"), seg("07:00", "12:00", "在客厅看书", location="客厅")])
        with_old = compute(full, datetime(2026, 11, 24, 12, 0), history_plans=hist)
        without = compute(full, datetime(2026, 11, 24, 12, 0), history_plans=[])
        self.assertEqual(with_old["low_mood_streak"], 0)
        self.assertEqual((with_old["mood"], with_old["health"]), (without["mood"], without["health"]))

    def test_gap_breaks_streak(self):
        today = day_plan("2026-11-24", [])
        gap = [day_plan("2026-11-21", [], mood="疲惫"), day_plan("2026-11-23", [], mood="焦虑")]
        self.assertEqual(_low_mood_streak(gap, today), 1)
        both = [day_plan("2026-11-22", [], mood="疲惫"), day_plan("2026-11-23", [], mood="焦虑")]
        self.assertEqual(_low_mood_streak(both, today), 2)
        self.assertEqual(_history_mood_average(both, today), 46)


class IndoorExposure(unittest.TestCase):
    """life-state-modules#1"""

    def _plan(self, location, condition="晴"):
        return day_plan("2026-07-15", [
            seg("07:00", "08:30", "起床吃早餐", location="卧室"),
            seg("08:30", "09:00", "坐地铁通勤", "transit", "路上"),
            seg("09:00", "17:30", "专注工作", "busy", location),
            seg("17:30", "23:59", "在客厅休息", location="一楼·客厅"),
        ], weather={"condition": condition, "temperature_high": 34, "temperature_low": 24})

    def test_indoor_places_are_sheltered(self):
        for location in ("公司办公室", "办公室", "图书馆", "商场", "电影院", "旅店"):
            plan = self._plan(location)
            self.assertEqual(_heat_exposure_minutes(plan, 24 * 60), 0, location)
            self.assertFalse(_sunburn_on(plan), location)
            self.assertEqual(_sunlight_minutes(plan, 24 * 60), 30, location)
            rainy = self._plan(location, "小雨")
            self.assertEqual(_weather_exposure_minutes(rainy, 24 * 60), 30, location)
        r = compute(self._plan("公司办公室"), datetime(2026, 7, 15, 18, 0))
        self.assertFalse(r["sunburn"])

    def test_outdoor_control(self):
        plan = self._plan("公园")
        self.assertEqual(_heat_exposure_minutes(plan, 24 * 60), 420)
        self.assertTrue(_sunburn_on(plan))
        walk = day_plan("2026-07-15", [seg("10:00", "11:00", "出门散步")], weather={"condition": "晴", "temperature_high": 34})
        self.assertEqual(_heat_exposure_minutes(walk, 24 * 60), 60)


class ColdIsBadWeather(unittest.TestCase):
    """life-state-modules#3"""

    def test_temperature_low_key(self):
        from astrbot_plugin_simlife_world.core.models import Weather

        self.assertTrue(_weather_is_bad({"weather": {"condition": "晴", "temperature_low": -3, "temperature_high": 4}}))
        self.assertFalse(_weather_is_bad({"weather": {"condition": "晴", "temperature_low": 12, "temperature_high": 20}}))
        self.assertTrue(_weather_is_bad({"weather": {"condition": "晴", "temp_low": -3}}))
        weather = Weather.from_dict({"condition": "晴", "temperature_low": -3, "temperature_high": 4})
        self.assertTrue(_weather_is_bad({"weather": weather}))


class RecoveryBonusRefresh(unittest.TestCase):
    """life-state-modules#4"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_bonus_not_reapplied_on_refresh(self):
        base = datetime(2026, 11, 20, 20, 0)
        health_journal.update(self.data_dir, "p", {"sick": True, "health": 35, "fever": False}, base)
        needs = {"sick": False, "illness_severity": "severe", "health": 60, "sleep_debt_minutes": 100, "good_sleep_streak": True}
        day1 = datetime(2026, 11, 21, 9, 0)
        for minutes in (0, 10, 20):
            result = health_journal.update(self.data_dir, "p", dict(needs), day1 + timedelta(minutes=minutes))
            self.assertEqual(result["health_status"], "recovering")
            self.assertEqual(result["recovery_required_days"], 2)
        self.assertEqual(health_journal.update(self.data_dir, "p", dict(needs), datetime(2026, 11, 22, 9, 0))["health_status"], "recovering")
        self.assertEqual(health_journal.update(self.data_dir, "p", dict(needs), datetime(2026, 11, 22, 9, 30))["health_status"], "recovering")
        self.assertEqual(health_journal.update(self.data_dir, "p", dict(needs), datetime(2026, 11, 23, 9, 0))["health_status"], "healthy")


class EveningSleepIsNotNap(unittest.TestCase):
    """life-state-modules#5"""

    def test_bedtime_block(self):
        plan = day_plan("2026-11-24", [
            seg("00:00", "07:00", "睡觉", "sleep", "卧室"),
            seg("07:00", "22:30", "在家", location="客厅"),
            seg("22:30", "24:00", "关灯睡觉", "sleep", "卧室"),
        ])
        self.assertEqual(_nap_minutes(plan, 23 * 60 + 45), 0)
        r = compute(plan, datetime(2026, 11, 24, 23, 45))
        self.assertFalse(r["nap_inertia"])
        self.assertNotIn("午睡睡太久", r["summary"])

    def test_real_nap(self):
        plan = day_plan("2026-11-24", [
            seg("00:00", "07:00", "睡觉", "sleep", "卧室"),
            seg("07:00", "13:00", "在家", location="客厅"),
            seg("13:00", "14:30", "午睡", "sleep", "卧室"),
            seg("14:30", "18:00", "在客厅看书", location="客厅"),
        ])
        self.assertEqual(_nap_minutes(plan, 15 * 60), 90)
        self.assertTrue(compute(plan, datetime(2026, 11, 24, 15, 0))["nap_inertia"])


class SleepDebtTimeGate(unittest.TestCase):
    """life-state-modules#6"""

    def test_later_events_do_not_count_yet(self):
        morning = [seg("00:00", "07:30", "睡觉", "sleep", "卧室"), seg("07:30", "08:00", "在餐桌吃早餐", location="餐厅")]
        plan_a = day_plan("2026-11-24", list(morning))
        plan_b = day_plan("2026-11-24", morning + [
            seg("17:00", "18:40", "坐地铁回家", "transit", "路上"),
            seg("20:10", "21:00", "和朋友吃麻辣火锅", "social", "老街"),
            seg("21:30", "22:00", "吃夜宵泡面", location="厨房"),
        ])
        hist = [day_plan("2026-11-23", [seg("00:00", "07:00", "睡觉", "sleep", "卧室")])]
        morning_now = datetime(2026, 11, 24, 9, 30)
        self.assertEqual(_sleep_debt(hist, plan_a, now=morning_now), _sleep_debt(hist, plan_b, now=morning_now))
        self.assertEqual(
            compute(plan_a, morning_now, history_plans=hist)["sleep_debt_minutes"],
            compute(plan_b, morning_now, history_plans=hist)["sleep_debt_minutes"],
        )
        night = datetime(2026, 11, 24, 23, 0)
        self.assertGreater(_sleep_debt(hist, plan_b, now=night), _sleep_debt(hist, plan_a, now=night))


class FurnitureDrinkWords(unittest.TestCase):
    """life-state-modules#7"""

    NOW = datetime(2026, 11, 24, 15, 40)

    def states(self, action):
        return {"f": {"last_action": action, "updated_at": (self.NOW - timedelta(minutes=20)).isoformat()}}

    def test_not_drinks(self):
        for action in ("浇水", "给植物浇水", "接水", "灌水", "换水", "画水彩", "放水泡澡", "泡到水凉", "烧水", "摆茶杯"):
            self.assertEqual(_apply_hydration_effects(50.0, self.states(action), self.NOW), 50.0, action)
            self.assertFalse(_late_caffeine(self.states(action), self.NOW), action)
        energy = _apply_furniture_effects(50.0, 50.0, 50.0, 50.0, self.states("摆茶杯"), self.NOW)[0]
        self.assertEqual(energy, 50.0)

    def test_real_drinks(self):
        self.assertEqual(_apply_hydration_effects(50.0, self.states("喝水"), self.NOW), 70.0)
        self.assertEqual(_apply_hydration_effects(50.0, self.states("喝杯茶"), self.NOW), 66.0)
        self.assertTrue(_late_caffeine(self.states("喝杯茶"), self.NOW))
        self.assertEqual(_apply_furniture_effects(50.0, 50.0, 50.0, 50.0, self.states("来杯咖啡"), self.NOW)[0], 57.0)

    def test_fridge_is_not_harmful(self):
        self.assertEqual(_recent_harmful_actions(self.states("整理冰箱"), self.NOW), [])
        self.assertEqual(_recent_harmful_actions(self.states("翻冰箱"), self.NOW), [])
        self.assertEqual(_recent_harmful_actions(self.states("喝冰饮"), self.NOW), ["喝冰饮"])


class HotelIsNotAlcohol(unittest.TestCase):
    """life-state-modules#8"""

    @staticmethod
    def plan(*activities):
        timeline, minute = [], 18 * 60
        for activity in activities:
            timeline.append(seg(f"{minute // 60:02d}:{minute % 60:02d}", f"{(minute + 30) // 60:02d}:{(minute + 30) % 60:02d}", activity))
            minute += 30
        return {"date": "2026-11-11", "timeline": timeline}

    def test_hotel_and_izakaya(self):
        at = 20 * 60
        self.assertAlmostEqual(_hydration_at(self.plan("在酒店吃早餐", "回酒店洗漱"), at), _hydration_at(self.plan("吃早餐", "洗漱"), at), places=3)
        self.assertAlmostEqual(_hydration_at(self.plan("在小酒馆吃小菜"), at), _hydration_at(self.plan("吃小菜"), at), places=3)
        self.assertAlmostEqual(_hydration_at(self.plan("吃桂花酒酿小圆子"), at), _hydration_at(self.plan("吃小圆子"), at), places=3)
        beer = _hydration_at(self.plan("在酒吧喝啤酒"), at)
        reading = _hydration_at(self.plan("在客厅看书"), at)
        self.assertLessEqual(beer, reading - 12 + 0.01)


class SleepRegularityWrap(unittest.TestCase):
    """life-state-modules#9"""

    def test_circular_spread(self):
        hist = [
            day_plan("2026-11-20", [seg("20:00", "24:00", "睡觉", "sleep")]),
            day_plan("2026-11-21", [seg("00:00", "08:00", "睡觉", "sleep")]),
        ]
        cur = day_plan("2026-11-22", [seg("00:30", "08:30", "睡觉", "sleep")])
        self.assertEqual(_sleep_regularity_minutes(hist, cur), 390)
        hist2 = [day_plan("2026-11-20", [seg("21:00", "24:00", "睡觉", "sleep")])]
        cur2 = day_plan("2026-11-21", [seg("00:00", "07:00", "睡觉", "sleep")])
        self.assertEqual(_sleep_regularity_minutes(hist2, cur2), 300)
        hist3 = [day_plan("2026-11-20", [seg("00:00", "07:00", "睡觉", "sleep")])]
        cur3 = day_plan("2026-11-21", [seg("02:00", "09:00", "睡觉", "sleep")])
        self.assertEqual(_sleep_regularity_minutes(hist3, cur3), 120)


class BareHomeEnvironment(unittest.TestCase):
    """nat-prompts#B4"""

    def test_bare_home(self):
        for location in ("家", "家里", "在家", "家中"):
            text = environment_context(location, datetime(2026, 11, 12, 9, 30), {"condition": "晴"}, "在干嘛", "awake")
            self.assertNotIn("不要凭空假定自己在家", text, location)
            self.assertIn("家", text)

    def test_controls(self):
        unknown = environment_context("公司门口", datetime(2026, 11, 12, 9, 30), {"condition": "晴"}, "在干嘛", "awake")
        self.assertIn("不要凭空假定自己在家", unknown)
        bedroom = environment_context("卧室", datetime(2026, 11, 12, 9, 30), {"condition": "晴"}, "在干嘛", "awake")
        self.assertIn("你在自家2楼·卧室", bedroom)


if __name__ == "__main__":
    unittest.main()
