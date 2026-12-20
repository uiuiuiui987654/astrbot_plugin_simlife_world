"""A few simulated days of the whole plugin with a fake model: nothing may warn or fail."""

import asyncio
import shutil
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import simulate  # noqa: E402


class Simulation(unittest.TestCase):
    def test_three_days(self):
        root = Path(tempfile.mkdtemp(prefix="simlife-sim-"))
        try:
            report = asyncio.run(simulate.simulate(3, date(2026, 11, 11), root, seed=5))
        finally:
            shutil.rmtree(root, ignore_errors=True)
        self.assertEqual(report["problems"], [])
        self.assertEqual(report["model_calls"].get("daily"), 3)
        self.assertGreater(report["sent"], 0)
        self.assertGreater(report["jobs_fired"], 0)
        # the interview (due the afternoon after it is mentioned) is asked about that evening or,
        # if her energy says no, the morning after
        said = next(
            line for line in report["transcript"] if "面试" in line["text"] and line["who"] == "主人" and line["chat"] == "私聊"
        )
        asked = next(line for line in report["transcript"] if line["who"] == "由头" and "面试" in line["text"])
        said_day = int(said["at"][3:5])
        self.assertIn(int(asked["at"][3:5]) - said_day, (1, 2))


if __name__ == "__main__":
    unittest.main()
