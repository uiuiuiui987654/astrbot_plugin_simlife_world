"""Her feelings when he is harsh; his birthday from chat; the companion block's budget."""

import asyncio
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from astrbot_plugin_simlife_world.core import calendar_notes, followups, her_feelings, owner_context

TZ = timezone(timedelta(hours=8))
NOW = datetime(2026, 11, 12, 20, 0, tzinfo=TZ)
UMO = "qq:FriendMessage:1"


class Feelings(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_hurt_then_soothed(self):
        self.assertEqual(her_feelings.note_message(self.dir, UMO, "你烦不烦啊", NOW), "hurt")
        self.assertTrue(her_feelings.is_hurt(self.dir, UMO, NOW + timedelta(hours=1)))
        self.assertIn("你有点受伤", her_feelings.chat_note(self.dir, UMO, NOW + timedelta(minutes=5)))
        self.assertEqual(her_feelings.note_message(self.dir, UMO, "对不起嘛，别生气", NOW + timedelta(minutes=20)), "soothed")
        self.assertFalse(her_feelings.is_hurt(self.dir, UMO, NOW + timedelta(minutes=21)))
        self.assertIn("你不在意了", her_feelings.chat_note(self.dir, UMO, NOW + timedelta(minutes=25)))
        self.assertEqual(her_feelings.chat_note(self.dir, UMO, NOW + timedelta(hours=2)), "")

    def test_wears_off_and_jokes_do_not_hurt(self):
        her_feelings.note_message(self.dir, UMO, "闭嘴", NOW)
        self.assertFalse(her_feelings.is_hurt(self.dir, UMO, NOW + timedelta(hours=4)))
        self.assertEqual(her_feelings.note_message(self.dir, "qq:FriendMessage:2", "哈哈哈滚吧你", NOW), "")
        self.assertEqual(her_feelings.note_message(self.dir, "qq:FriendMessage:2", "对不起", NOW), "")  # nothing to soothe


class Birthday(unittest.TestCase):
    def test_detect(self):
        today = date(2026, 11, 12)
        self.assertEqual(calendar_notes.birthday_in("我生日是3月5号", today), ("03-05", False))
        self.assertEqual(calendar_notes.birthday_in("今天是我生日！", today), ("11-12", True))
        self.assertIsNone(calendar_notes.birthday_in("你生日是几月几号？", today))
        self.assertIsNone(calendar_notes.birthday_in("我生日是13月5号", today))

    def test_config_and_today(self):
        class Config(dict):
            saves = 0

            def save_config(self):
                self.saves += 1

        config = Config({"calendar_settings": {"special_days": ["01-01 新年", "02-02 主人生日"]}})
        self.assertTrue(calendar_notes.add_birthday(config, "03-05"))
        self.assertEqual(config["calendar_settings"]["special_days"], ["01-01 新年", "03-05 主人生日"])
        self.assertFalse(calendar_notes.add_birthday(config, "03-05"))
        self.assertEqual(config.saves, 1)

        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        with tempfile.TemporaryDirectory() as tmp:
            plugin = object.__new__(SimLifeWorldPlugin)
            plugin.data_dir = Path(tmp)
            plugin.config = Config({"calendar_settings": {"prepare_gifts": False}})
            plugin.personas = SimpleNamespace(resolve=lambda umo: _done(SimpleNamespace(id="p")))
            asyncio.run(plugin._note_birthday(UMO, "今天是我生日", NOW))
            item = followups.due(plugin.data_dir, UMO, NOW)
            self.assertEqual(item["text"], "主人生日")


async def _done(value):
    return value


class Budget(unittest.TestCase):
    def test_background_goes_first(self):
        notes = {"mood": "情绪" * 50, "profile": "喜好" * 100, "digest": "回顾" * 100, "people": ""}
        block = owner_context.join(notes, 300)
        self.assertTrue(block.startswith("情绪"))
        self.assertNotIn("回顾", block)
        self.assertLessEqual(len(block), 300)
        self.assertEqual(owner_context.join({"mood": "", "digest": " "}), "")


if __name__ == "__main__":
    unittest.main()
