"""Regression tests for the code-audit fixes (2026-11-18)."""

import hashlib
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from astrbot_plugin_simlife_world.core import character_assets, delivery, interaction, life_memory, owner_memory, timeutil


class CharacterCopyTests(unittest.TestCase):
    def test_a_copy_cut_short_by_a_crash_is_repaired(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "src.png"
            payload = b"\x89PNG\r\n\x1a\n" + b"a" * 400
            source.write_bytes(payload)
            target_dir = Path(tmp) / "view"
            filename, _ = character_assets._copy_to_view(source, target_dir, "daily")
            target = target_dir / filename
            self.assertEqual(filename, f"daily-{hashlib.sha1(payload).hexdigest()[:12]}.png")
            target.write_bytes(payload[:50])  # what a crash during the first copy leaves behind
            character_assets._copy_to_view(source, target_dir, "daily")
            self.assertEqual(target.read_bytes(), payload)


class MixedClockTests(unittest.TestCase):
    """Stored times with and without a UTC offset must compare against either kind of "now"."""

    ZONE = ZoneInfo("Asia/Shanghai")

    def test_align(self):
        aware = datetime(2026, 11, 18, 12, 0, tzinfo=self.ZONE)
        plain = datetime(2026, 11, 18, 12, 0)
        self.assertEqual(timeutil.align(plain, aware), aware)
        self.assertIsNone(timeutil.align(aware, plain).tzinfo)
        self.assertIs(timeutil.align(aware, aware), aware)
        self.assertIsNone(timeutil.parse("not a time", aware))
        self.assertIsNone(timeutil.parse(None, plain))
        self.assertEqual(timeutil.parse("2026-11-18T12:00:00", aware), aware)

    def test_delivery_handles_both_kinds_of_now(self):
        past = datetime(2026, 11, 18, 9, 0)
        for stored_aware in (False, True):
            for now_aware in (False, True):
                with self.subTest(stored_aware=stored_aware, now_aware=now_aware), tempfile.TemporaryDirectory() as tmp:
                    data = Path(tmp)
                    placed = past.replace(tzinfo=self.ZONE) if stored_aware else past
                    delivery.place_order(data, "p", {"id": "x", "name": "n", "price": 1}, 1, 1, now=placed)
                    later = datetime(2026, 11, 18, 10, 0)
                    later = later.replace(tzinfo=self.ZONE) if now_aware else later
                    self.assertEqual(len(delivery.deliver_due(data, "p", later)), 1)
                    self.assertEqual(len(delivery.recent_delivered(data, "p", now=later)), 1)


class StateLockTests(unittest.TestCase):
    def test_read_modify_write_helpers_hold_the_state_lock(self):
        # ``synchronized`` wraps with functools.wraps, so the original shows up as __wrapped__
        self.assertTrue(hasattr(life_memory.remember, "__wrapped__"))
        self.assertTrue(hasattr(interaction.InteractionService.record, "__wrapped__"))
        self.assertTrue(hasattr(owner_memory._strip_backups, "__wrapped__"))


if __name__ == "__main__":
    unittest.main()
