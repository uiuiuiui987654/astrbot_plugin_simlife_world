"""'This day a week / month / year ago' memories."""

import random
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

from astrbot_plugin_simlife_world.core import diary, followups, on_this_day

UMO = "qq:FriendMessage:1"


class OnThisDay(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write_day(self, day: date, small: str, own: str = ""):
        stamp = datetime.combine(day, datetime.min.time()).replace(hour=22)
        diary.add_entry(self.dir, "p", day.isoformat(), "小结", f"主题：宅家日\n今天的小事：{small}\n收支：0", source="auto", now=stamp)
        if own:
            diary.add_entry(self.dir, "p", day.isoformat(), "今天", own, source="ai", now=stamp)
        on_this_day.archive_day(self.dir, "p", day)

    def test_longest_ago_wins_and_owner_first(self):
        today = date(2026, 11, 11)
        self.write_day(today - timedelta(days=7), "楼下开了面馆")
        self.write_day(date(2026, 10, 11), "猫打翻了水杯", own="今天画完了第一张商稿，手都在抖")
        memory = on_this_day.pick(self.dir, "p", today)
        self.assertEqual((memory["ago"], memory["who"], memory["text"]), ("一个月前的今天", "her", "今天画完了第一张商稿，手都在抖"))
        followups.note_message(self.dir, UMO, "明天面试", datetime(2025, 11, 11, 9, 0))
        on_this_day.archive_day(self.dir, "p", date(2025, 11, 11))
        memory = on_this_day.pick(self.dir, "p", today)
        self.assertEqual((memory["ago"], memory["who"], memory["text"]), ("去年今天", "owner", "明天面试"))
        self.assertIn("主人说过「明天面试」", on_this_day.intent_for(memory))

    def test_once_a_day_and_only_sometimes(self):
        today = date(2026, 11, 11)
        # a month back: her own small things from a week ago are the Sunday note's, not a memory
        self.write_day(date(2026, 10, 11), "楼下开了面馆")
        now = datetime(2026, 11, 11, 15, 0)
        always = random.Random(0)
        always.random = lambda: 0.0
        never = random.Random(0)
        never.random = lambda: 0.99
        self.assertIsNone(on_this_day.reason_for(self.dir, UMO, "p", now, never))
        self.assertEqual(on_this_day.reason_for(self.dir, UMO, "p", now, always)["text"], "楼下开了面馆")
        on_this_day.mark_used(self.dir, UMO, now)
        self.assertIsNone(on_this_day.reason_for(self.dir, UMO, "p", now, always))
        self.assertIsNotNone(on_this_day.reason_for(self.dir, "qq:FriendMessage:2", "p", now, always))

    def test_nothing_without_history(self):
        self.assertFalse(on_this_day.archive_day(self.dir, "p", date(2026, 11, 10)))
        self.assertIsNone(on_this_day.pick(self.dir, "p", date(2026, 11, 11)))

    def test_leap_day(self):
        self.assertEqual(on_this_day._same_day_back(date(2028, 2, 29), 365), date(2027, 2, 28))
        self.assertEqual(on_this_day._same_day_back(date(2026, 3, 31), 30), date(2026, 3, 1))


if __name__ == "__main__":
    unittest.main()
