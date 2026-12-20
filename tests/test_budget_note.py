"""The day is planned knowing how much money she has."""

import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from astrbot_plugin_simlife_world.core import money


class Budget(unittest.TestCase):
    def test_notes(self):
        self.assertEqual(money.budget_note(9221, 52), "")
        self.assertIn("钱不多了", money.budget_note(120, 52))
        self.assertIn("欠着 96 元", money.budget_note(-96, 52))

    def test_reaches_the_schedule_prompt(self):
        from astrbot_plugin_simlife_world.core.generator import DailyPlanGenerator, _Job
        from astrbot_plugin_simlife_world.core.persona import PersonaContext

        with tempfile.TemporaryDirectory() as tmp:
            wallet = {"wallets": {"p": {"balance": -96, "transactions": []}}}
            (Path(tmp) / "money.json").write_text(json.dumps(wallet), encoding="utf-8")
            generator = DailyPlanGenerator(SimpleNamespace(), {}, Path(tmp))
            job = _Job(target=date(2026, 11, 13), persona=PersonaContext("p", "persona"), mode="完整生成", schedule=True, outfit=True,
                       theme="休闲日", mood="平静", style="x", base=None, update_theme_mood=True, caps=(None, None))
            self.assertIn("【手头很紧】", generator._schedule_prompt_extras(job, ""))


if __name__ == "__main__":
    unittest.main()
