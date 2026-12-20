"""Things she promised to do later, kept."""

import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from astrbot_plugin_simlife_world.core import followups, her_promises

NOW = datetime(2026, 11, 11, 21, 0)  # Wednesday
UMO = "qq:FriendMessage:1"


def promised(text):
    return [(item["text"], item["due"].strftime("%m-%d %H:%M")) for item in her_promises.extract(text, NOW)]


class Extract(unittest.TestCase):
    def test_promises(self):
        self.assertEqual(promised("晚点发你那家店的名字"), [("晚点发你那家店的名字", "11-11 23:00")])
        self.assertEqual(promised("明天告诉你结果，现在还没出来"), [("明天告诉你结果", "11-12 12:00")])
        self.assertEqual(promised("好呀，回头给你推荐几部电影"), [("回头给你推荐几部电影", "11-12 15:00")])
        self.assertEqual(promised("哈哈好的，周末拍给你看"), [("周末拍给你看", "11-14 14:00")])

    def test_soon_while_busy_waits_for_the_block_to_end(self):
        from datetime import timedelta

        ride_ends = NOW + timedelta(minutes=25)
        found = her_promises.extract("在骑车，等会儿跟你说", NOW, busy_until=ride_ends)
        self.assertEqual(found[0]["due"].strftime("%H:%M"), "21:35")
        # "明天告诉你" is not moved, and a block ending far away keeps the usual delay
        self.assertEqual(her_promises.extract("明天告诉你结果", NOW, busy_until=ride_ends)[0]["due"].strftime("%m-%d %H:%M"), "11-12 12:00")
        late = her_promises.extract("等会儿跟你说", NOW, busy_until=NOW + timedelta(hours=6))
        self.assertEqual(late[0]["due"].strftime("%H:%M"), "23:00")

    def test_not_promises(self):
        for text in ("今晚不能陪你了", "你明天告诉我吗", "我也不知道，等会儿再说吧", "明天要不要告诉你呢"):
            with self.subTest(text=text):
                self.assertEqual(promised(text), [])


class Kept(unittest.TestCase):
    def test_becomes_a_follow_up_with_its_own_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            self.assertEqual(her_promises.note_reply(data, UMO, "晚点发你那家店的名字", NOW), 1)
            self.assertEqual(her_promises.note_reply(data, UMO, "晚点发你那家店的名字", NOW), 0)
            item = followups.due(data, UMO, NOW.replace(hour=23, minute=5))
            self.assertEqual(followups.label(item), "她答应你：晚点发你那家店的名字")
            self.assertIn("你之前答应过主人「晚点发你那家店的名字」", followups.intent_for(item, NOW))
            self.assertEqual(followups.mentioned_on(data, "2026-11-11"), [])  # not something he said


if __name__ == "__main__":
    unittest.main()
