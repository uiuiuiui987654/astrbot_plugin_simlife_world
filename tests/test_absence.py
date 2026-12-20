"""When the owner has been away for days."""

import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from astrbot_plugin_simlife_world.core import absence, followups, owner_rhythm

TZ = timezone(timedelta(hours=8))
UMO = "qq:FriendMessage:1"
LAST = datetime(2026, 11, 8, 22, 0, tzinfo=TZ)


class Absence(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.assertIsNone(owner_rhythm.record(self.dir, UMO, LAST))

    def tearDown(self):
        self.tmp.cleanup()

    def test_check_ins_on_day_two_and_five_only(self):
        queued = {}
        for back in range(1, 8):
            morning = (LAST + timedelta(days=back)).replace(hour=7)
            queued[back] = asyncio.run(absence.queue_check_in(self.dir, UMO, morning))
            if back == 3:
                item = followups.due(self.dir, UMO, morning.replace(hour=19, minute=40))
                self.assertEqual(followups.label(item), "你已经 2 天没来了，她想问问你")
                self.assertIn("最近是不是很忙", followups.intent_for(item, morning))
        self.assertEqual([day for day, done in queued.items() if done], [3, 6])  # 2 and 5 whole days away

    def test_coming_back(self):
        asyncio.run(absence.queue_check_in(self.dir, UMO, LAST + timedelta(days=2, hours=9)))
        back = LAST + timedelta(days=3)
        away = owner_rhythm.record(self.dir, UMO, back)
        self.assertEqual(absence.days_away(away), 3)
        self.assertIn("主人已经 3 天没来找你了", absence.welcome_note(3))
        self.assertLess(owner_rhythm.record(self.dir, UMO, back + timedelta(minutes=5)), absence.WELCOME_AFTER)

    def test_plugin_flags_the_first_message_back_and_closes_the_check_in(self):
        from types import SimpleNamespace

        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        plugin = object.__new__(SimLifeWorldPlugin)
        plugin.data_dir = self.dir
        plugin.config = {"delivery_settings": {"owner_mood_enable": False, "owner_profile_enable": False, "follow_up_enable": False}}
        asyncio.run(absence.queue_check_in(self.dir, UMO, LAST + timedelta(days=2, hours=9)))
        extras = {}
        event = SimpleNamespace(set_extra=extras.__setitem__)
        asyncio.run(plugin._note_followups(UMO, "我回来啦", LAST + timedelta(days=2, hours=20), event=event))
        self.assertEqual(extras, {"simlife_welcome_back_days": 2})
        self.assertEqual(followups.pending(self.dir, UMO, LAST + timedelta(days=2, hours=20)), [])


if __name__ == "__main__":
    unittest.main()
