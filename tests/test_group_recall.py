"""In a private chat she remembers what she saw in the group they are both in."""

import unittest
from datetime import datetime

from astrbot_plugin_simlife_world.core import group_recall

OWNER = "10001"
SUFFIX = " / 这是来自普通群友的消息，请按照你的人格回复"
HISTORY = [
    {"role": "user", "content": "[2026-11-10 周二 15:44:56] 小雪(ID:30004): 诶她也不理我诶" + SUFFIX},
    {"role": "user", "content": "[2026-11-10 周二 15:45:45] 小雪(ID:30004): 臭月月😡\n[2026-11-10 周二 15:54:08] 阿杰(ID:10001): [At:90001|你]你没掉线吧"},
    {"role": "assistant", "content": "没掉线，就是懒得插话。"},
    {"role": "user", "content": "（你主动发起的消息）\n背景：忽然想说点什么"},
    {"role": "assistant", "content": "这群里安静得跟停电了似的"},
    {"role": "user", "content": "[2026-11-10 周二 22:01:46] 阿杰(ID:10001): [At:90001|你]喷死他"},
]


class Recall(unittest.TestCase):
    def setUp(self):
        self.entries = group_recall.parse(HISTORY)

    def test_parse(self):
        self.assertEqual([entry["who"] for entry in self.entries], ["小雪", "小雪", "阿杰", "你", "你", "阿杰"])
        self.assertEqual(self.entries[2]["text"], "@你你没掉线吧")

    def test_when_he_asks_about_the_group(self):
        note = group_recall.note(self.entries, OWNER, datetime(2026, 11, 10, 21, 23), "有好几个人@你 你都没回是为啥")
        self.assertIn("小雪：臭月月", note)
        self.assertIn("15:54 他（主人）：@你你没掉线吧", note)
        self.assertIn("- 你回：这群里安静", note)  # her own message without a made-up time
        self.assertNotIn("喷死他", note)  # 22:01 hasn't happened yet at 21:23

    def test_quiet_otherwise(self):
        self.assertEqual(group_recall.note(self.entries, OWNER, datetime(2026, 11, 10, 21, 40), "行 我再忙会"), "")
        # he was just in the group: she has it in mind
        self.assertIn("喷死他", group_recall.note(self.entries, OWNER, datetime(2026, 11, 10, 22, 30), "睡了吗"))
        self.assertEqual(group_recall.note(self.entries, OWNER, datetime(2026, 11, 12, 9, 0), "群里怎么了"), "")


if __name__ == "__main__":
    unittest.main()
