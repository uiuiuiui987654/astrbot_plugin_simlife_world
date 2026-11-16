"""Intensity presets and the first-use wizard endpoints."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

from astrbot_plugin_simlife_world.core import presets

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import panel_server  # noqa: E402


class SavingConfig(dict):
    saves = 0

    def save_config(self):
        self.saves += 1


class Presets(unittest.TestCase):
    def test_apply_changes_only_frequency_settings_in_place(self):
        friend = {"enable": True, "session_list": ["qq:FriendMessage:1"], "daily_budget_max": 3}
        config = {"friend_settings": friend}
        changed = presets.apply(config, "沉浸")
        self.assertIs(config["friend_settings"], friend)  # running policies keep seeing the same dict
        self.assertEqual((friend["daily_budget_max"], friend["session_list"], friend["enable"]), (5, ["qq:FriendMessage:1"], True))
        self.assertIn("friend_settings.daily_budget_max", changed)
        self.assertEqual(presets.matching(config), "沉浸")
        self.assertEqual(presets.apply(config, "沉浸"), [])

    def test_each_preset_is_recognised(self):
        for name in presets.names():
            config = {}
            presets.apply(config, name)
            self.assertEqual(presets.matching(config), name)
        self.assertEqual(presets.matching({}), "")

    def test_unknown_name(self):
        with self.assertRaisesRegex(ValueError, "轻度、标准、沉浸"):
            presets.apply({}, "狂热")

    def test_keys_exist_in_the_schema(self):
        schema = json.loads((Path(__file__).resolve().parents[1] / "_conf_schema.json").read_text(encoding="utf-8"))
        for preset in presets.PRESETS.values():
            for section, values in preset["settings"].items():
                for key in values:
                    with self.subTest(section=section, key=key):
                        self.assertIn(key, schema[section]["items"])


class WizardRoutes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.api = panel_server.make_api(Path(self.tmp.name))
        self.api.plugin.config = SavingConfig()
        (Path(self.tmp.name) / "setup_state.json").unlink()

    def tearDown(self):
        self.tmp.cleanup()

    def test_flow(self):
        setup = self.api.dispatch("setup", "GET", {}, {})
        self.assertEqual((setup["onboarded"], setup["preset"], setup["sessions"]), (False, "", []))
        result = self.api.dispatch("setup/preset", "POST", {}, {"name": "标准"})
        self.assertEqual((result["ok"], result["preset"], self.api.plugin.config.saves), (True, "标准", 1))
        self.assertFalse(self.api.dispatch("setup/preset", "POST", {}, {"name": "?"})["ok"])
        self.assertTrue(self.api.dispatch("setup/done", "POST", {}, {})["ok"])
        self.assertTrue(self.api.dispatch("setup", "GET", {}, {})["onboarded"])


if __name__ == "__main__":
    unittest.main()
