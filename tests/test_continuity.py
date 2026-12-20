"""Mood and habits carried from one day to the next."""

import json
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from astrbot_plugin_simlife_world.core import continuity, mood_history

TARGET = date(2026, 11, 20)


def plan(day: date, *activities: str, mood: str = "平静"):
    items = [SimpleNamespace(activity=text, location="") for text in activities]
    return SimpleNamespace(date=day.isoformat(), mood=mood, timeline=items)


def days_back(*backs: int):
    return [TARGET - timedelta(days=back) for back in backs]


class Habits(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def plans(self):
        result = []
        for back in range(1, 15):
            day = TARGET - timedelta(days=back)
            activities = ["吃早饭"]
            if back != 3:
                activities.append("小区晨跑")  # kept: 6 of the last 7, 7 of the 7 before
            if back in (1, 2):
                activities.append("背单词")  # new
            if back >= 8 and back % 2 == 0 or back in (8, 9):
                activities.append("弹钢琴")  # slipping: earlier only
            result.append(plan(day, *activities))
        return result

    def test_kept_new_and_slipping(self):
        result = continuity.assess_habits(self.dir, "p", self.plans(), TARGET)
        self.assertEqual([item["name"] for item in result["kept"]], ["跑步"])
        self.assertEqual(result["kept"][0]["since"], (TARGET - timedelta(days=14)).isoformat())
        self.assertEqual([item["name"] for item in result["new"]], ["学外语"])
        self.assertEqual([item["name"] for item in result["slipping"]], ["练琴"])
        note = continuity.habits_note(result, TARGET)
        self.assertIn("一直在坚持：跑步（近 7 天有 6 天，坚持了 14 天）", note)
        self.assertIn("最近刚开始：学外语", note)
        self.assertIn("快要放下了：练琴", note)

    def test_since_is_remembered_beyond_the_window(self):
        continuity.assess_habits(self.dir, "p", self.plans(), TARGET)
        later = TARGET + timedelta(days=21)
        plans = [plan(later - timedelta(days=back), "夜跑") for back in range(1, 15)]
        result = continuity.assess_habits(self.dir, "p", plans, later)
        self.assertEqual(result["kept"][0]["since"], (TARGET - timedelta(days=14)).isoformat())
        self.assertIn("坚持了 5 周", continuity.habits_note(result, later))
        stored = json.loads((self.dir / "habits.json").read_text(encoding="utf-8"))
        self.assertIn("跑步", stored["personas"]["p"])

    def test_nothing_to_say(self):
        self.assertEqual(continuity.habits_note(continuity.assess_habits(self.dir, "p", [], TARGET), TARGET), "")
        self.assertEqual(continuity.context(self.dir, "p", [], TARGET), "")


class Mood(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def record(self, back: int, value: float):
        day = TARGET - timedelta(days=back)
        mood_history.record(self.dir, "p", {"mood": value}, now=datetime.combine(day, datetime.min.time()).replace(hour=21))

    def test_falling_mood_asks_for_a_gradual_recovery(self):
        for back, value in ((3, 70), (2, 52), (1, 33)):
            self.record(back, value)
        plans = [plan(day, "发呆", mood=word) for day, word in zip(days_back(3, 2, 1), ("开心", "有点累", "低落"))]
        note = continuity.mood_note(self.dir, "p", plans, TARGET)
        self.assertIn("11-17 开心，不错 70", note)
        self.assertIn("11-19 低落，有点低落 33（在往下走）", note)
        self.assertIn("不会一觉醒来就完全没事", note)

    def test_only_plan_words(self):
        note = continuity.mood_note(self.dir, "p", [plan(TARGET - timedelta(days=1), "x", mood="雀跃")], TARGET)
        self.assertEqual(note, "这几天的心情：11-19 雀跃。今天的心情从这里自然延续，有起伏要有原因。")
        self.assertEqual(continuity.mood_note(self.dir, "p", [], TARGET), "")


class WeeklyRoute(unittest.TestCase):
    def test_weekly_report_lists_habits(self):
        import sys

        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
        import panel_server

        with tempfile.TemporaryDirectory() as tmp:
            api = panel_server.make_api(Path(tmp))
            data = api.dispatch("weekly", "GET", {"persona": panel_server.PERSONA}, {})
            self.assertIn("看书", [item["name"] for item in data["habits"]["new"]])


if __name__ == "__main__":
    unittest.main()
