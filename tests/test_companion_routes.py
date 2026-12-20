"""The panel's companion settings."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import panel_server  # noqa: E402


class SavingConfig(dict):
    saves = 0

    def save_config(self):
        self.saves += 1


class Companion(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.api = panel_server.make_api(Path(self.tmp.name))
        self.api.plugin.config = SavingConfig()

    def tearDown(self):
        self.tmp.cleanup()

    def rows(self):
        data = self.api.dispatch("companion", "GET", {}, {})
        return {item["key"]: item for group in data["groups"] for item in group["items"]}

    def test_defaults_from_the_schema_and_toggling(self):
        rows = self.rows()
        self.assertTrue(rows["delivery_settings.owner_profile_enable"]["value"])
        self.assertEqual(rows["calendar_settings.prepare_gifts"]["label"], "纪念日准备礼物")
        result = self.api.dispatch("companion", "POST", {}, {"key": "delivery_settings.follow_up_enable", "value": False})
        self.assertEqual((result["ok"], self.api.plugin.config.saves), (True, 1))
        self.assertFalse(self.api.plugin.config["delivery_settings"]["follow_up_enable"])
        promise = self.rows()["delivery_settings.her_promises_enable"]
        self.assertEqual((promise["value"], promise["needs_on"], promise["needs_label"]), (True, False, "惦记主人说过的事"))

    def test_only_known_keys(self):
        self.assertFalse(self.api.dispatch("companion", "POST", {}, {"key": "friend_settings.enable", "value": True})["ok"])


if __name__ == "__main__":
    unittest.main()
