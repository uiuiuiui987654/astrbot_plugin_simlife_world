"""Start v3 on data written by v2.1.0 (produced by running v2.1.0 in tools/simulate.py)."""

import asyncio
import json
import shutil
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import simulate  # noqa: E402

V2_DATA = Path(__file__).resolve().parent / "data" / "v2_1_0"


class UpgradeFromV2(unittest.TestCase):
    def test_runs_on_v2_data_and_tells_private_chats_once(self):
        root = Path(tempfile.mkdtemp(prefix="simlife-upgrade-"))
        try:
            report = asyncio.run(simulate.simulate(2, date(2026, 11, 14), root, seed=5, from_data=V2_DATA))
            data = root / "astrbot_plugin_simlife_world"
            plans = json.loads((data / "plans.json").read_text(encoding="utf-8"))["plans"]
            manifest = json.loads((data / "data_manifest.json").read_text(encoding="utf-8"))
        finally:
            shutil.rmtree(root, ignore_errors=True)
        self.assertEqual(report["problems"], [])
        notices = [line for line in report["transcript"] if "插件更新到 3.0" in line["text"]]
        self.assertEqual([line["chat"] for line in notices], ["私聊"])
        dates = sorted(plan["date"] for plan in plans.values())
        self.assertEqual(dates[0], "2026-11-10")  # the v2 days are still there
        self.assertIn("2026-11-15", dates)
        self.assertEqual(manifest["plugin_version"], "v3.0.0")
        self.assertTrue(all(item["status"] == "current" for item in manifest["files"].values()))


if __name__ == "__main__":
    unittest.main()
