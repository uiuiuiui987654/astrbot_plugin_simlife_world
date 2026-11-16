"""The memory panel's follow-ups and special days."""

import sys
import tempfile
import unittest
from pathlib import Path

from astrbot_plugin_simlife_world.core import followups

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import panel_server  # noqa: E402


class SavingConfig(dict):
    saves = 0

    def save_config(self):
        self.saves += 1


class Reminders(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.api = panel_server.make_api(self.dir)
        self.api.plugin.config = SavingConfig({"calendar_settings": {"special_days": ["01-01 新年"]}})
        (self.dir / "followups.json").unlink(missing_ok=True)
        now = self.api.plugin._now()
        followups.note_message(self.dir, "x:FriendMessage:1", "明天下午3点面试", now)

    def tearDown(self):
        self.tmp.cleanup()

    def test_list_and_close(self):
        data = self.api.dispatch("reminders", "GET", {}, {})
        self.assertEqual([item["text"] for item in data["followups"]], ["明天下午3点面试"])
        item = data["followups"][0]
        self.assertTrue(item["private"])
        self.assertFalse(item["due_now"])
        self.assertTrue(self.api.dispatch("reminders/close", "POST", {}, {"id": item["id"], "umo": item["umo"]})["ok"])
        self.assertEqual(self.api.dispatch("reminders", "GET", {}, {})["followups"], [])

    def test_special_days(self):
        today = self.api.plugin._now()
        line = f"{today:%m-%d} 今天的纪念日"
        result = self.api.dispatch("reminders/special_days", "POST", {}, {"lines": [line, "  ", "2025-05-20   认识"]})
        self.assertEqual(result["special_days"], [line, "2025-05-20 认识"])
        self.assertEqual(self.api.plugin.config.saves, 1)
        upcoming = self.api.dispatch("reminders", "GET", {}, {})["upcoming"]
        self.assertEqual(upcoming[0], {"date": today.date().isoformat(), "in_days": 0, "name": "今天的纪念日"})
        bad = self.api.dispatch("reminders/special_days", "POST", {}, {"lines": ["乱写"]})
        self.assertFalse(bad["ok"])
        self.assertEqual(self.api.plugin.config["calendar_settings"]["special_days"][0], line)


if __name__ == "__main__":
    unittest.main()
