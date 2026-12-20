"""Things the owner mentioned, asked about once there should be news."""

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from astrbot_plugin_simlife_world.core import followups

TZ = timezone(timedelta(hours=8))
NOW = datetime(2026, 11, 11, 21, 0, tzinfo=TZ)  # a Wednesday
UMO = "qq:FriendMessage:1"


class Extract(unittest.TestCase):
    def due(self, text):
        found = followups.extract(text, NOW)
        return [(item["topic"], item["due"].strftime("%m-%d %H:%M")) for item in found]

    def test_day_and_time(self):
        self.assertEqual(self.due("明天下午3点面试，好紧张"), [("面试", "11-12 17:00")])
        self.assertEqual(self.due("后天要考试"), [("考试", "11-13 18:30")])
        self.assertEqual(self.due("周五体检"), [("体检", "11-13 18:30")])
        self.assertEqual(self.due("下周一出差"), [("出差", "11-16 18:30")])
        self.assertEqual(self.due("15号答辩"), [("考试", "11-15 18:30")])
        self.assertEqual(self.due("5号搬家"), [("搬家", "12-05 18:30")])

    def test_health_is_asked_a_few_hours_later(self):
        self.assertEqual(self.due("今天有点发烧"), [("身体", "11-12 01:00")])
        self.assertEqual(self.due("已经不发烧了，好多了"), [])

    def test_ignored(self):
        for text in ("面试好难啊", "明天的面试取消了", "/模拟人生 面试", "昨天考试", "今天上午9点开会"):
            with self.subTest(text=text):
                self.assertEqual(self.due(text), [])


class Store(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_due_then_asked(self):
        followups.note_message(self.dir, UMO, "明天下午3点面试", NOW)
        self.assertIsNone(followups.due(self.dir, UMO, NOW))
        later = NOW + timedelta(hours=21)
        item = followups.due(self.dir, UMO, later)
        self.assertEqual(item["text"], "明天下午3点面试")
        intent = followups.intent_for(item, later)
        self.assertIn("主人昨天提到「明天下午3点面试」", intent)
        followups.mark_done(self.dir, UMO, item["id"])
        self.assertIsNone(followups.due(self.dir, UMO, later))

    def test_owner_bringing_it_up_closes_it(self):
        followups.note_message(self.dir, UMO, "明天下午3点面试", NOW)
        later = NOW + timedelta(hours=21)
        followups.note_message(self.dir, UMO, "面试结束啦", later)
        self.assertEqual(followups.pending(self.dir, UMO, later), [])

    def test_a_new_time_replaces_the_old_one_and_items_expire(self):
        followups.note_message(self.dir, UMO, "明天面试", NOW)
        followups.note_message(self.dir, UMO, "面试改成后天上午10点了", NOW)
        items = followups.pending(self.dir, UMO, NOW)
        self.assertEqual([item["due"][5:16] for item in items], ["11-13T12:00"])
        self.assertEqual(followups.pending(self.dir, UMO, NOW + timedelta(days=5)), [])

    def test_chat_knows_when_it_happens_from_today(self):
        # a real run: "明天下午3点面试" said on 11-10; on 11-11 at 22:50 she still wished him luck for it
        followups.note_message(self.dir, UMO, "明天下午3点面试，有点紧张", NOW)  # 11-11 21:00 -> 11-12 15:00
        before = followups.chat_timeline_note(self.dir, UMO, NOW + timedelta(hours=1))
        self.assertIn("明天 15:00，还没到", before)
        same_day = followups.chat_timeline_note(self.dir, UMO, NOW + timedelta(hours=14))  # 11-12 11:00
        self.assertIn("今天 15:00，还没到", same_day)
        soon = followups.chat_timeline_note(self.dir, UMO, NOW + timedelta(hours=17, minutes=30))  # 11-12 14:30
        self.assertIn("今天 15:00，马上就到，还有30分钟", soon)
        self.assertIn("快到了，还有一个多小时", followups.chat_timeline_note(self.dir, UMO, NOW + timedelta(hours=16, minutes=30)))
        during = followups.chat_timeline_note(self.dir, UMO, NOW + timedelta(hours=18, minutes=20))  # 11-12 15:20
        self.assertIn("今天 15:00，就是这会儿，刚开始不久", during)
        night = followups.chat_timeline_note(self.dir, UMO, NOW + timedelta(hours=25, minutes=50))  # 11-12 22:50
        self.assertIn("今天 15:00，已经过去了，结果他还没说", night)
        self.assertIn("别再说「到时候加油」", night)
        next_day = followups.chat_timeline_note(self.dir, UMO, NOW + timedelta(hours=36))  # 11-13 09:00
        self.assertIn("昨天 15:00，已经过去了", next_day)
        # he told her how it went
        followups.note_message(self.dir, UMO, "面试结束啦，感觉还行", NOW + timedelta(hours=21))
        told = followups.chat_timeline_note(self.dir, UMO, NOW + timedelta(hours=22))
        self.assertIn("他跟你说过情况了", told)

    def test_asking_does_not_pretend_she_heard(self):
        followups.note_message(self.dir, UMO, "明天下午3点面试", NOW)
        item = followups.due(self.dir, UMO, NOW + timedelta(hours=21))
        self.assertIn("别写「听说」", followups.intent_for(item, NOW + timedelta(hours=21)))

    def test_no_note_without_dated_events(self):
        followups.note_message(self.dir, UMO, "我感冒了", NOW)
        self.assertEqual(followups.chat_timeline_note(self.dir, UMO, NOW), "")

    def test_sessions_are_separate(self):
        followups.note_message(self.dir, UMO, "我感冒了", NOW)
        self.assertEqual(followups.pending(self.dir, "qq:FriendMessage:2", NOW), [])
        self.assertEqual(len(followups.pending(self.dir, UMO, NOW)), 1)


class PluginUse(unittest.TestCase):
    def setUp(self):
        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        self.tmp = tempfile.TemporaryDirectory()
        self.plugin = object.__new__(SimLifeWorldPlugin)
        self.plugin.data_dir = Path(self.tmp.name)
        self.plugin.config = {"delivery_settings": {}}
        self.plugin._now = lambda: NOW + timedelta(hours=21)
        followups.note_message(self.plugin.data_dir, UMO, "明天下午3点面试", NOW)

    def tearDown(self):
        self.tmp.cleanup()

    def test_due_only_for_private_daytime_messages(self):
        later = NOW + timedelta(hours=21)
        self.assertEqual(self.plugin._due_followup(UMO, "decision", later)["topic"], "面试")
        self.assertIsNone(self.plugin._due_followup(UMO, "sleep", later))
        self.assertIsNone(self.plugin._due_followup("qq:GroupMessage:1", "window", later))
        self.plugin.config["delivery_settings"]["follow_up_enable"] = False
        self.assertIsNone(self.plugin._due_followup(UMO, "decision", later))

    def test_command_lists_them(self):
        self.assertIn("明天下午3点面试（11-12 17:00 以后会问）", self.plugin._cmd_followups(UMO))
        self.assertEqual(self.plugin._cmd_followups("qq:GroupMessage:1"), "待跟进只在私聊里记。")


if __name__ == "__main__":
    unittest.main()
