"""Settings that would otherwise fail quietly."""

import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from astrbot_plugin_simlife_world.core import auto_backup, model_usage, setting_checks

NOW = datetime(2026, 11, 11, 20, 0)


def texts(findings):
    return [item["text"] for item in findings]


class Checks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.context = SimpleNamespace(get_provider_by_id=lambda pid: object() if pid == "ok" else None)

    def tearDown(self):
        self.tmp.cleanup()

    def test_all_well(self):
        self.assertEqual(setting_checks.check({}, self.dir, self.context, NOW), [])

    def test_missing_model_and_bad_special_day(self):
        config = {
            "schedule_settings": {"schedule_llm_provider": "ok", "interaction_llm_provider": "gone"},
            "calendar_settings": {"special_days": ["11-20 生日", "下周三 什么"]},
        }
        found = texts(setting_checks.check(config, self.dir, self.context, NOW))
        self.assertEqual(found[0], "小互动用的模型「gone」找不到，现在用的是默认模型")
        self.assertIn("「下周三 什么」", found[1])

    def test_daily_limit(self):
        config = {"cost_settings": {"daily_call_limit": 2}}
        model_usage.record(self.dir, "interaction_1", prompt_chars=1, output_chars=1, seconds=1, ok=True, now=NOW)
        model_usage.record(self.dir, "interaction_1", prompt_chars=1, output_chars=1, seconds=1, ok=True, now=NOW)
        self.assertIn("已到上限（2/2）", texts(setting_checks.check(config, self.dir, self.context, NOW))[0])

    def test_backups(self):
        (self.dir / "plans.json").write_text(json.dumps({"plans": {}}), encoding="utf-8")
        self.assertIn("还没有自动备份", texts(setting_checks.check({}, self.dir, self.context, NOW))[0])
        auto_backup.take_daily(self.dir, NOW - timedelta(days=5))
        self.assertIn("5 天前", texts(setting_checks.check({}, self.dir, self.context, NOW))[0])
        auto_backup.take_daily(self.dir, NOW)
        self.assertEqual(setting_checks.check({}, self.dir, self.context, NOW), [])


if __name__ == "__main__":
    unittest.main()
