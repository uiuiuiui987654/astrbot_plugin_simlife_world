"""The owner's usual waking and sleeping time."""

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from astrbot_plugin_simlife_world.core import owner_rhythm

TZ = timezone(timedelta(hours=8))
UMO = "qq:FriendMessage:1"
START = datetime(2026, 11, 1, tzinfo=TZ)


class Rhythm(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def live(self, days, wake=(8, 10), sleep_after_midnight=(0, 40)):
        for offset in range(days):
            day = START + timedelta(days=offset)
            owner_rhythm.record(self.dir, UMO, day.replace(hour=wake[0], minute=wake[1]))
            owner_rhythm.record(self.dir, UMO, day.replace(hour=13))
            owner_rhythm.record(self.dir, UMO, (day + timedelta(days=1)).replace(hour=sleep_after_midnight[0], minute=sleep_after_midnight[1]))

    def test_needs_five_days(self):
        self.live(4)
        self.assertIsNone(owner_rhythm.estimate(self.dir, UMO, START + timedelta(days=4, hours=12)))

    def test_late_night_counts_for_the_evening_before(self):
        self.live(7)
        now = START + timedelta(days=7, hours=12)
        rhythm = owner_rhythm.estimate(self.dir, UMO, now)
        self.assertEqual((owner_rhythm.clock(rhythm["wake"]), owner_rhythm.clock(rhythm["sleep"])), ("08:10", "00:40"))
        self.assertIn("08:10 左右开始说话，00:40 左右没动静", owner_rhythm.describe(self.dir, UMO, now))

    def test_quiet_hours_with_margins(self):
        self.live(7)
        day = START + timedelta(days=7)
        cases = {(0, 30): False, (1, 20): True, (4, 0): True, (7, 30): True, (7, 45): False, (12, 0): False, (23, 50): False}
        for (hour, minute), asleep in cases.items():
            with self.subTest(at=f"{hour}:{minute}"):
                self.assertEqual(owner_rhythm.usually_asleep(self.dir, UMO, day.replace(hour=hour, minute=minute)), asleep)
        self.assertFalse(owner_rhythm.usually_asleep(self.dir, "qq:FriendMessage:2", day.replace(hour=3)))

    def test_morning_time(self):
        self.live(7)
        day = START + timedelta(days=7)
        self.assertEqual(owner_rhythm.morning_time(self.dir, UMO, day.replace(hour=6)), day.replace(hour=8, minute=25))
        self.assertIsNone(owner_rhythm.morning_time(self.dir, UMO, day.replace(hour=9)))

    def test_old_days_forgotten(self):
        self.live(30)
        stored = owner_rhythm._load(self.dir)["sessions"][UMO]
        self.assertLessEqual(len(stored), owner_rhythm.KEEP_DAYS + 1)


class MorningJob(unittest.IsolatedAsyncioTestCase):
    async def test_scheduled_after_his_usual_wake_and_skipped_once_he_spoke(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock

        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        with tempfile.TemporaryDirectory() as tmp:
            plugin = object.__new__(SimLifeWorldPlugin)
            plugin.data_dir = Path(tmp)
            plugin.config = {"delivery_settings": {}}
            for offset in range(6):
                owner_rhythm.record(plugin.data_dir, UMO, (START + timedelta(days=offset)).replace(hour=8, minute=10))
            today = START + timedelta(days=6)
            jobs = []
            plugin.runtime = SimpleNamespace(add_date_job=lambda job_id, at, *args: jobs.append((job_id, at)))
            plan = SimpleNamespace(date=today.date().isoformat(), revision="r")
            plugin._schedule_morning(UMO, SimpleNamespace(id="p"), plan, "x:plan:", today.replace(hour=6))
            plugin._schedule_morning("qq:GroupMessage:2", SimpleNamespace(id="p"), plan, "y:plan:", today.replace(hour=6))
            self.assertEqual(jobs, [("x:plan:morning", today.replace(hour=8, minute=25))])

            plugin._now = lambda: today.replace(hour=8, minute=25)
            plugin._current = AsyncMock(return_value=(SimpleNamespace(id="p"), plan))
            plugin._attempt_unsolicited = AsyncMock(return_value=(True, "sent"))
            await plugin._run_morning(UMO, "p", "r")
            self.assertEqual(plugin._attempt_unsolicited.await_args.args[-1], "morning")
            owner_rhythm.record(plugin.data_dir, UMO, today.replace(hour=8, minute=20))
            await plugin._run_morning(UMO, "p", "r")
            self.assertEqual(plugin._attempt_unsolicited.await_count, 1)  # he already said something


if __name__ == "__main__":
    unittest.main()
