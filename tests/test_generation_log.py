"""Generation runs are recorded and summarised; the offline prompt check runs end to end."""

import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from astrbot_plugin_simlife_world.core.generation_log import GenerationLog, classify_error

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 11, 11, 12, 0).astimezone()


def run(at, ok=True, attempts=1, errors=()):
    from astrbot_plugin_simlife_world.core.generation_log import classify_error as kind

    return {
        "at": at.isoformat(),
        "date": at.date().isoformat(),
        "persona_id": "alice",
        "mode": "完整生成",
        "ok": ok,
        "attempts": attempts,
        "seconds": 3.0,
        "errors": list(errors),
        "error_kinds": [kind(error) for error in errors],
    }


class Classification(unittest.TestCase):
    def test_kinds(self):
        for message, kind in {
            "no JSON object found in the model output": "json",
            "the schedule part lacks budget_bonus": "missing",
            "给好友的主动窗口有 3 个，超过了额度 2": "budget",
            "timeline segments must follow each other without gaps or overlaps": "timeline",
            "the outfit is missing the underpants category": "missing",
            "an outfit without a dress needs a bottom": "missing",
            "生病时，外出安排不要超过 1 段": "realism",
            "the model returned nothing": "provider",
            "something odd": "other",
        }.items():
            with self.subTest(message):
                self.assertEqual(classify_error(message), kind)


class Log(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = GenerationLog(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_summary(self):
        self.log.record(run(NOW - timedelta(days=40), ok=False, errors=["the model returned nothing"]))  # outside 30 days
        self.log.record(run(NOW - timedelta(days=2)))
        self.log.record(run(NOW - timedelta(days=1), attempts=2, errors=["no JSON object found in the model output"]))
        self.log.record(run(NOW, ok=False, attempts=3, errors=["no JSON object found in the model output"] * 2 + ["timeline segments are out of order or overlap"]))
        summary = self.log.summary(NOW)
        self.assertEqual((summary["runs"], summary["succeeded"], summary["success_rate"], summary["first_try_rate"]), (3, 2, 0.667, 0.333))
        self.assertEqual(summary["average_attempts"], 2.0)
        self.assertEqual(summary["reasons"][0], {"kind": "json", "label": "不是合法 JSON", "count": 3})
        self.assertEqual(summary["recent_failures"][0]["error"], "timeline segments are out of order or overlap")

    def test_old_entries_are_dropped(self):
        self.log.record(run(NOW - timedelta(days=70)))
        self.log.record(run(NOW))
        self.assertEqual(len(self.log.entries()), 1)

    def test_no_directory_means_no_log(self):
        log = GenerationLog(None)
        log.record(run(NOW))
        self.assertEqual(log.entries(), [])


class PromptEvalTool(unittest.TestCase):
    def test_fake_run_writes_a_report(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import prompt_eval

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "report"
            self.assertEqual(prompt_eval.main(["--fake", "--days", "2", "--start", "2026-11-12", "--personas", "student", "--out", str(out)]), 0)
            report = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
            self.assertEqual(report[0]["metrics"]["days_requested"], 2)
            self.assertIn("一次通过率", out.with_suffix(".md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
