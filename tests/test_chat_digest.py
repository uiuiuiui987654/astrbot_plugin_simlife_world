"""A few lines a day about what they talked about."""

import asyncio
import tempfile
import unittest
from datetime import date
from pathlib import Path

from astrbot_plugin_simlife_world.core import chat_digest

UMO = "qq:FriendMessage:1"


def history(*pairs):
    messages = []
    for user, assistant in pairs:
        messages += [{"role": "user", "content": user}, {"role": "assistant", "content": assistant}]
    return messages


class Digest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.calls = []

    def tearDown(self):
        self.tmp.cleanup()

    async def complete(self, prompt, session_id):
        self.calls.append((prompt, session_id))
        return "1. 他明天下午要面试\n- 约了周末去爬山\n以下是要点"

    def run_digest(self, messages, day):
        return asyncio.run(chat_digest.digest(self.dir, UMO, messages, self.complete, day))

    def test_only_new_messages_and_only_when_enough(self):
        first = history(("明天面试", "加油！"), ("周末爬山吗", "好呀"))
        self.assertEqual(self.run_digest(first, date(2026, 11, 10)), ["他明天下午要面试", "约了周末去爬山"])
        self.assertIn("主人：明天面试", self.calls[0][0])
        self.assertEqual(self.calls[0][1], f"chat_digest_{UMO}_2026-11-10")
        self.assertEqual(self.run_digest(first, date(2026, 11, 11)), [])  # nothing new: no call
        more = first + history(("今天好累", "抱抱"), ("面试过了", "太棒了"))
        self.run_digest(more, date(2026, 11, 11))
        self.assertEqual(len(self.calls), 2)
        self.assertNotIn("明天面试", self.calls[1][0])
        self.assertEqual(self.run_digest(history(("嗯", "嗯")), date(2026, 11, 12)), [])

    def test_chat_note_shows_the_last_days_before_today(self):
        for day in (8, 9, 10, 11):
            chat_digest.store(self.dir, UMO, date(2026, 11, day), [f"第{day}天的事"], None)
        note = chat_digest.chat_note(self.dir, UMO, date(2026, 11, 11))
        self.assertTrue(note.startswith("【最近聊过】11-08：第8天的事；11-09"))
        self.assertNotIn("第11天", note)
        self.assertEqual(chat_digest.chat_note(self.dir, "qq:FriendMessage:2", date(2026, 11, 11)), "")

    def test_parse(self):
        self.assertEqual(chat_digest.parse("无"), [])
        self.assertEqual(chat_digest.parse("· 一\n2) 二\n3、三\n4. 四"), ["一", "二", "三"])


if __name__ == "__main__":
    unittest.main()
