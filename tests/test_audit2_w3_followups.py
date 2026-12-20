"""第二轮修复收尾：跨文件接线。"""
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from tests import astrbot_stub  # noqa: F401

from core import human_style, owner_mood, reply_rhythm


class AsksAboutHer(unittest.TestCase):
    def test_his_complaints_are_not_questions_about_her(self):
        for text in ("你刚才说什么", "你现在知道错了吗"):
            self.assertNotIn("问你自己的事", reply_rhythm.question_note(text), text)

    def test_real_questions_still_count(self):
        for text in ("你现在说话方便吗", "你今天心情不错吗", "你昨天怎么样"):
            self.assertIn("问你自己的事", reply_rhythm.question_note(text), text)


class LaterMoodNote(unittest.TestCase):
    def test_care_first_only_for_the_message_that_says_it(self):
        with tempfile.TemporaryDirectory() as folder:
            now = datetime(2026, 11, 24, 20, 0)
            owner_mood.note_message(Path(folder), "u:FriendMessage:1", "今天好累", now)
            later = now + timedelta(minutes=20)
            first = owner_mood.chat_note(Path(folder), "u:FriendMessage:1", now, "今天好累")
            after = owner_mood.chat_note(Path(folder), "u:FriendMessage:1", later, "晚上吃什么")
            self.assertTrue(first)
            self.assertTrue(after)
            self.assertNotEqual(first.split("】")[1], after.split("】")[1])


class StillUp(unittest.TestCase):
    def test_exception_list_has_the_new_note(self):
        text = "".join(str(v) for v in vars(human_style).values() if isinstance(v, str))
        self.assertIn("【还醒着】", text)


if __name__ == "__main__":
    unittest.main()
