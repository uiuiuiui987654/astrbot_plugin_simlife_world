"""Sunday evening: a few lines about her week."""

import asyncio
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from astrbot_plugin_simlife_world.core import diary, followups, on_this_day, weekly_note

TZ = timezone(timedelta(hours=8))
SUNDAY = datetime(2026, 11, 15, 7, 0, tzinfo=TZ)
UMO = "qq:FriendMessage:1"


class WeeklyNote(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        for back, small in ((5, "巷口新开了面馆"), (3, "翻出了厚外套"), (1, "被鸟叫醒")):
            day = SUNDAY.date() - timedelta(days=back)
            diary.add_entry(self.dir, "p", day.isoformat(), "小结", f"今天的小事：{small}", source="auto", now=SUNDAY)
        diary.add_entry(self.dir, "p", "2026-11-12", "今天", "第一次一个人去看了展，人好多", source="ai", now=SUNDAY)
        followups.note_message(self.dir, UMO, "明天下午3点面试", datetime(2026, 11, 11, 15, 0, tzinfo=TZ))
        on_this_day.archive_day(self.dir, "p", date(2026, 11, 11))

    def tearDown(self):
        self.tmp.cleanup()

    def test_facts(self):
        lines = weekly_note.facts(self.dir, "p", SUNDAY)
        self.assertEqual(lines[0], "11-12 日记：第一次一个人去看了展，人好多")
        self.assertIn("11-14 被鸟叫醒", lines)
        self.assertEqual(lines[-1], "主人这周提过：「明天下午3点面试」")

    def test_queued_on_sunday_evening_once(self):
        self.assertEqual(asyncio.run(weekly_note.queue(self.dir, "p", [UMO], SUNDAY - timedelta(days=1))), 0)
        self.assertEqual(asyncio.run(weekly_note.queue(self.dir, "p", [UMO], SUNDAY)), 1)
        self.assertEqual(asyncio.run(weekly_note.queue(self.dir, "p", [UMO], SUNDAY)), 0)
        self.assertIsNone(followups.due(self.dir, UMO, SUNDAY.replace(hour=19)))
        item = followups.due(self.dir, UMO, SUNDAY.replace(hour=20, minute=30))
        self.assertEqual(followups.label(item), "周日晚上的周记")
        intent = followups.intent_for(item, SUNDAY.replace(hour=20, minute=30))
        self.assertIn("周日晚上了，想跟主人说说自己这一周", intent)
        self.assertIn("第一次一个人去看了展", intent)
        self.assertIsNone(followups.due(self.dir, UMO, SUNDAY.replace(hour=23, minute=30)))

    def test_quiet_week_has_no_note(self):
        with tempfile.TemporaryDirectory() as empty:
            self.assertEqual(asyncio.run(weekly_note.queue(Path(empty), "p", [UMO], SUNDAY)), 0)


if __name__ == "__main__":
    unittest.main()
