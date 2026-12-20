"""What she knows the owner likes, dislikes and cannot eat."""

import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from astrbot_plugin_simlife_world.core import owner_profile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import panel_server  # noqa: E402

NOW = datetime(2026, 11, 11, 21, 0)


def said(text):
    return [item["text"] for item in owner_profile.extract(text)]


class Extract(unittest.TestCase):
    def test_statements(self):
        self.assertEqual(said("我不吃香菜"), ["不吃香菜"])
        self.assertEqual(said("我最爱喝冰美式，你呢"), ["喜欢喝冰美式"])
        self.assertEqual(said("我对芒果过敏"), ["对芒果过敏"])
        self.assertEqual(said("我现在不爱喝咖啡了"), ["不喜欢喝咖啡"])
        self.assertEqual(sorted(said("我喜欢吃辣，但不吃香菜")), ["不吃香菜", "喜欢吃辣"])
        self.assertEqual(said("我不喝酒"), ["不喝酒"])

    def test_not_statements(self):
        for text in ("我喜欢你", "你喜欢吃什么？", "我喜欢吃辣吗", "我怕你生气", "今天我吃了火锅", "我不喜欢这个", "/模拟人生 我不吃香菜"):
            with self.subTest(text=text):
                self.assertEqual(said(text), [])


class Store(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_newest_statement_wins_and_notes(self):
        owner_profile.note_message(self.dir, "我爱喝咖啡", NOW)
        owner_profile.note_message(self.dir, "我对芒果过敏", NOW + timedelta(minutes=1))
        owner_profile.note_message(self.dir, "我现在不爱喝咖啡了", NOW + timedelta(minutes=2))
        self.assertEqual([item["text"] for item in owner_profile.items(self.dir)], ["对芒果过敏", "不喜欢喝咖啡"])
        chat = owner_profile.chat_note(self.dir)
        self.assertTrue(chat.startswith("【主人的喜好】对芒果过敏；不喜欢喝咖啡。"))
        self.assertIn("对芒果过敏", owner_profile.schedule_note(self.dir))
        self.assertNotIn("咖啡", owner_profile.schedule_note(self.dir))  # dislikes do not shape her day

    def test_corrections(self):
        for text in ("我怕冷", "我不吃香菜", "我对芒果过敏", "我喜欢猫", "我爱喝咖啡"):
            owner_profile.note_message(self.dir, text, NOW)
        owner_profile.note_message(self.dir, "我不怕冷了", NOW)
        owner_profile.note_message(self.dir, "我现在可以吃香菜了", NOW)
        owner_profile.note_message(self.dir, "我对芒果不过敏", NOW)
        owner_profile.note_message(self.dir, "你记错了，我没说过爱喝咖啡", NOW)
        owner_profile.note_message(self.dir, "你记错了，我不喜欢猫", NOW)
        self.assertEqual([item["text"] for item in owner_profile.items(self.dir)], ["不喜欢猫"])

    def test_panel_add_and_remove(self):
        item = owner_profile.add_text(self.dir, "不吃香菜", NOW)
        self.assertEqual((item["kind"], item["text"], item["source"]), ("avoid", "不吃香菜", "panel"))
        plain = owner_profile.add_text(self.dir, "周末喜欢睡懒觉", NOW)
        self.assertEqual(plain["text"], "周末喜欢睡懒觉")
        self.assertTrue(owner_profile.remove(self.dir, item["id"]))
        self.assertFalse(owner_profile.remove(self.dir, item["id"]))
        self.assertIsNone(owner_profile.add_text(self.dir, "  ", NOW))

    def test_routes(self):
        api = panel_server.make_api(self.dir)
        listed = api.dispatch("reminders", "GET", {}, {})["profile"]
        self.assertIn("不吃香菜", [item["text"] for item in listed])
        added = api.dispatch("reminders/profile/add", "POST", {}, {"text": "喜欢猫"})
        self.assertTrue(added["ok"])
        self.assertTrue(api.dispatch("reminders/profile/remove", "POST", {}, {"id": added["item"]["id"]})["ok"])
        self.assertFalse(api.dispatch("reminders/profile/add", "POST", {}, {"text": ""})["ok"])


if __name__ == "__main__":
    unittest.main()
