"""How the owner seems to feel, from private chat."""

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from astrbot_plugin_simlife_world.core import owner_mood

TZ = timezone(timedelta(hours=8))
NOW = datetime(2026, 11, 11, 21, 0, tzinfo=TZ)
UMO = "qq:FriendMessage:1"


class Detect(unittest.TestCase):
    def test_kinds(self):
        cases = {
            "今天好累，加班到现在": ("tired", "今天好累"),
            "烦死了这个需求": ("stressed", "烦死了这个需求"),
            "有点难过": ("down", "有点难过"),
            "面试通过了！！": ("happy", "面试通过了"),
            "好多了，谢谢": ("clear", ""),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(owner_mood.detect(text), expected)

    def test_not_a_feeling(self):
        for text in ("今天不累", "在干嘛", "/模拟人生 好累", "我不太难过啦"):
            with self.subTest(text=text):
                self.assertIsNone(owner_mood.detect(text))


class Store(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_chat_note_then_wears_off(self):
        owner_mood.note_message(self.dir, UMO, "今天好累，加班到现在", NOW)
        note = owner_mood.chat_note(self.dir, UMO, NOW + timedelta(minutes=5))
        self.assertIn("主人刚才说「今天好累」，看起来很累", note)
        self.assertIn("主人今天 21:00说",  owner_mood.chat_note(self.dir, UMO, NOW + timedelta(hours=2)))
        self.assertEqual(owner_mood.chat_note(self.dir, UMO, NOW + timedelta(hours=11)), "")
        self.assertEqual(owner_mood.chat_note(self.dir, "qq:FriendMessage:2", NOW), "")

    def test_cleared_and_latest_wins(self):
        owner_mood.note_message(self.dir, UMO, "有点难过", NOW)
        owner_mood.note_message(self.dir, UMO, "好开心！", NOW + timedelta(minutes=10))
        self.assertEqual(owner_mood.current(self.dir, UMO, NOW + timedelta(minutes=20))["kind"], "happy")
        owner_mood.note_message(self.dir, UMO, "没事了", NOW + timedelta(minutes=30))
        self.assertIsNone(owner_mood.current(self.dir, UMO, NOW + timedelta(minutes=40)))

    def test_proactive_care_once_and_not_too_soon(self):
        owner_mood.note_message(self.dir, UMO, "压力好大", NOW)
        self.assertEqual(owner_mood.proactive_note(self.dir, UMO, NOW + timedelta(minutes=10)), "")
        later = NOW + timedelta(hours=2)
        self.assertIn("「压力好大」，看起来有点烦、压力大", owner_mood.proactive_note(self.dir, UMO, later))
        # he told her himself: a real model turned "主人说过" into "听说你…"
        self.assertIn("亲口跟你说过", owner_mood.proactive_note(self.dir, UMO, later))
        owner_mood.mark_cared(self.dir, UMO, later)
        self.assertEqual(owner_mood.proactive_note(self.dir, UMO, later), "")
        self.assertNotEqual(owner_mood.chat_note(self.dir, UMO, later), "")  # replies still meet it


if __name__ == "__main__":
    unittest.main()
