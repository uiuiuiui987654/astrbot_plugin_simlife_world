import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from astrbot_plugin_simlife_world.core import followups

NOW = datetime(2026, 11, 18, 10, tzinfo=timezone(timedelta(hours=8)))
UMO = "qq:FriendMessage:test"


class FollowupUpdates(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def seed(self):
        return followups.note_message(self.root, UMO, "明天下午3点面试", NOW)

    def test_cancel_before_due_removes_proactive_candidate_and_updates_context(self):
        self.seed()
        followups.note_message(self.root, UMO, "明天的面试取消了", NOW)
        self.assertEqual(followups.pending(self.root, UMO, NOW), [])
        self.assertIsNone(followups.due(self.root, UMO, NOW + timedelta(days=1, hours=9)))
        note = followups.chat_timeline_note(self.root, UMO, NOW)
        self.assertIn("已取消", note)
        self.assertNotIn("明天 15:00，还没到", note)

    def test_questions_neither_create_nor_close_followups(self):
        for text in ("明天下午3点面试吗？", "我发烧了吗？"):
            self.assertEqual(followups.extract(text, NOW), [])
        self.seed()
        later = NOW + timedelta(days=1, hours=8)
        before = (self.root / followups.FILE).read_bytes()
        for text in ("面试结束了吗？", "面试取消了吗", "/模拟人生 面试", "面试。" + "背景" * 210):
            with self.subTest(text=text):
                followups.note_message(self.root, UMO, text, later)
                self.assertEqual((self.root / followups.FILE).read_bytes(), before)

    def test_explicit_rescheduling_replaces_the_old_time(self):
        for phrase in ("面试推迟到后天上午10点", "面试改到后天上午10点", "面试改成后天上午10点"):
            with self.subTest(phrase=phrase):
                self.seed()
                followups.note_message(self.root, UMO, phrase, NOW)
                pending = followups.pending(self.root, UMO, NOW)
                self.assertEqual(len(pending), 1)
                self.assertEqual(pending[0]["due"], "2026-11-20T12:00+08:00")
                self.assertNotIn("时间待定", followups.chat_timeline_note(self.root, UMO, NOW))

    def test_postponed_without_date_stops_using_the_old_date(self):
        self.seed()
        followups.note_message(self.root, UMO, "面试延期了，时间还没定", NOW)
        self.assertEqual(followups.pending(self.root, UMO, NOW), [])
        self.assertIn("时间待定", followups.chat_timeline_note(self.root, UMO, NOW))

    def test_unrelated_updates_keep_closed_events_until_a_new_time_replaces_them(self):
        for message, status in (("面试取消了", "已取消"), ("面试延期了", "时间待定")):
            with self.subTest(message=message):
                self.seed()
                followups.note_message(self.root, UMO, message, NOW)
                followups.note_message(self.root, UMO, "明天要考试", NOW)
                self.assertEqual([item["topic"] for item in followups.pending(self.root, UMO, NOW)], ["考试"])
                note = followups.chat_timeline_note(self.root, UMO, NOW, topics={"面试"})
                self.assertIn(status, note)
                self.assertNotIn("考试", note)

                followups.note_message(self.root, UMO, "后天上午10点面试", NOW)
                note = followups.chat_timeline_note(self.root, UMO, NOW, topics={"面试"})
                self.assertIn("后天 10:00", note)
                self.assertNotIn(status, note)

    def test_legacy_dates_can_be_queried_with_an_aware_clock(self):
        followups.note_message(self.root, UMO, "明天下午3点面试", NOW.replace(tzinfo=None))
        note = followups.chat_timeline_note(self.root, UMO, NOW, topics={"面试"})
        self.assertIn("明天 15:00，还没到", note)
        when_due = NOW + timedelta(days=1, hours=8)
        item = followups.due(self.root, UMO, when_due)
        self.assertEqual(item["topic"], "面试")
        followups.mark_done(self.root, UMO, item["id"])
        self.assertIsNone(followups.due(self.root, UMO, when_due))
        self.assertIn("你已经问过", followups.chat_timeline_note(self.root, UMO, when_due))

    def test_cancellation_does_not_close_another_topic_or_session(self):
        self.seed()
        followups.note_message(self.root, UMO, "明天考试", NOW)
        followups.note_message(self.root, "other", "明天面试", NOW)
        followups.note_message(self.root, UMO, "笔试取消了", NOW)
        self.assertEqual([item["topic"] for item in followups.pending(self.root, UMO, NOW)], ["考试"])
        self.assertEqual(len(followups.pending(self.root, "other", NOW)), 1)

    def test_not_cancelled_keeps_existing_event(self):
        self.seed()
        for text in ("面试没有取消", "面试没有延期", "面试没有准备好", "不用准备面试材料"):
            with self.subTest(text=text):
                followups.note_message(self.root, UMO, text, NOW)
                self.assertEqual(len(followups.pending(self.root, UMO, NOW)), 1)

    def test_next_week_uses_calendar_week_boundary(self):
        cases = [(datetime(2026, 11, 18), "下周一出差", "2026-11-23"),
                 (datetime(2026, 11, 18), "下周五出差", "2026-11-27"),
                 (datetime(2026, 11, 22), "下周一出差", "2026-11-23")]
        for now, text, day in cases:
            with self.subTest(text=text, now=now):
                self.assertEqual(followups.extract(text, now)[0]["day"], day)
