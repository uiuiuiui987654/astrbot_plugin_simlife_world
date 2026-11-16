"""A meal she has told him about is not reported again the same day."""

import tempfile
import unittest
from datetime import date
from pathlib import Path

from astrbot_plugin_simlife_world.core import life_memory

DAY = date(2026, 11, 11)
LUNCH = {"kind": "meal", "key": "meal:午餐", "text": "午餐吃了兰州拉面（在外面吃的）"}
BREAKFAST = {"kind": "meal", "key": "meal:早餐", "text": "早餐吃了鸡蛋灌饼（在家做的）"}
DINNER = {"kind": "meal", "key": "meal:晚餐", "text": "晚餐吃了番茄豆腐汤配米饭"}
WALK = {"kind": "encounter", "key": "encounter:1", "text": "路上看到一只橘猫"}


class Mentioned(unittest.TestCase):
    def keys(self, text, items=(BREAKFAST, LUNCH, DINNER, WALK)):
        return [item["key"] for item in life_memory.meals_mentioned(text, items)]

    def test_the_real_afternoon(self):
        # 12:10, written on her own; 15:00, the schedule's reason and what she wrote from it
        self.assertEqual(self.keys("拉面汤里撒了点辣椒粉，热气腾腾"), ["meal:午餐"])
        self.assertEqual(self.keys("跟主人说我午餐吃兰州拉面，香喷喷"), ["meal:午餐"])
        self.assertEqual(self.keys("午饭吃了兰州拉面，面条配烤花生碎。"), ["meal:午餐"])

    def test_by_the_meals_name_or_a_piece_of_the_dish(self):
        self.assertEqual(self.keys("早饭还没消化完"), ["meal:早餐"])
        self.assertEqual(self.keys("那个灌饼有点咸"), ["meal:早餐"])
        self.assertEqual(self.keys("豆腐汤煮多了，明天还得喝"), ["meal:晚餐"])

    def test_other_talk_and_plain_food_words_are_not_a_meal(self):
        self.assertEqual(self.keys("刚画完一张线稿，手都酸了"), [])
        self.assertEqual(self.keys("家里米饭又煮多了"), [])  # every dinner has rice
        self.assertEqual(self.keys("鸡蛋又涨价了"), [])  # an ingredient, not the dish
        self.assertEqual(self.keys("路上看到一只橘猫"), [])


class Remembered(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        for item in (BREAKFAST, LUNCH):
            life_memory.remember(self.dir, "alice", DAY, "12:00", "meal", item["text"], key=item["key"])

    def test_told_once_then_known(self):
        self.assertEqual(life_memory.meals_told(self.dir, "alice", DAY), [])
        told = life_memory.note_meals_told(self.dir, "alice", DAY, "拉面汤里撒了点辣椒粉，热气腾腾")
        self.assertEqual(told, ["午餐吃了兰州拉面（在外面吃的）"])
        known = life_memory.meals_told(self.dir, "alice", DAY)
        self.assertEqual([item["key"] for item in known], ["meal:午餐"])
        # the 15:00 reason is about a meal she already told; breakfast is still hers to tell
        self.assertTrue(life_memory.meals_mentioned("跟主人说我午餐吃兰州拉面", known))
        self.assertFalse(life_memory.meals_mentioned("跟主人说说早餐做法", known))

    def test_a_message_about_something_else_marks_nothing(self):
        self.assertEqual(life_memory.note_meals_told(self.dir, "alice", DAY, "刚画完一张线稿"), [])
        self.assertEqual(life_memory.meals_told(self.dir, "alice", DAY), [])

    def test_the_next_day_starts_fresh(self):
        life_memory.note_meals_told(self.dir, "alice", DAY, "午饭吃了拉面")
        self.assertEqual(life_memory.meals_told(self.dir, "alice", date(2026, 11, 12)), [])


if __name__ == "__main__":
    unittest.main()
