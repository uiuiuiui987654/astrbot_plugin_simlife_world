"""Daily snapshots, retention and restoring from the panel."""

import asyncio
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from astrbot_plugin_simlife_world.core import auto_backup

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import panel_server  # noqa: E402

DAY = datetime(2026, 11, 11, 7, 0)


def write(path: Path, value) -> None:
    path.write_text(json.dumps(value), encoding="utf-8")


class Snapshots(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_once_a_day_and_keeps_seven(self):
        write(self.dir / "plans.json", {"plans": {}})
        (self.dir / "broken.json").write_text("{", encoding="utf-8")
        for back in range(10):
            self.assertIsNotNone(auto_backup.take_daily(self.dir, DAY - timedelta(days=back)))
        self.assertIsNone(auto_backup.take_daily(self.dir, DAY.replace(hour=20)))
        listed = auto_backup.snapshots(self.dir)
        self.assertEqual([item["date"] for item in listed][:2], ["2026-11-11", "2026-11-10"])
        self.assertEqual((len(listed), listed[0]["files"]), (7, 1))
        self.assertEqual(auto_backup.load(self.dir, listed[0]["name"]), {"plans.json": {"plans": {}}})

    def test_empty_directory_takes_nothing(self):
        self.assertIsNone(auto_backup.take_daily(self.dir, DAY))
        self.assertEqual(auto_backup.snapshots(self.dir), [])

    def test_load_rejects_other_paths(self):
        for name in ("../plans.json", "x.json", "2026-11-11.json"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                auto_backup.load(self.dir, name)

    def test_restore_skips_unsafe_names_and_the_manifest(self):
        write(self.dir / "plans.json", {"old": True})
        restored, skipped = auto_backup.restore_files(
            self.dir,
            {"plans.json": {"new": True}, "../x.json": {}, "data_manifest.json": {}, "notes.json": "text"},
        )
        self.assertEqual((restored, sorted(skipped)), (["plans.json"], ["../x.json", "notes.json"]))
        self.assertEqual(json.loads((self.dir / "plans.json.before_restore").read_text()), {"old": True})
        self.assertFalse((self.dir / "data_manifest.json").exists())


    def test_restore_names_cannot_leave_the_data_folder(self):
        # on Windows a drive in the name replaces the data folder when joined: "C:evil.json" wrote elsewhere
        unsafe = ["C:evil.json", "C:\\evil.json", "/etc/x.json", "..\\x.json", "evil.json:stream.json", "CON.json", "nul.json",
                  "com1.json", "LPT3.json", ".hidden.json", "a b.json", "x\u202eson.json", "无" * 90 + ".json", "plans.JSON"]
        for name in unsafe:
            with self.subTest(name=name):
                self.assertFalse(auto_backup._safe_name(name), name)
        for name in ("plans.json", "fridge_inventory.json", "cooking_history.json", "her-circle.v2.json", "日程_2026.json"):
            with self.subTest(name=name):
                self.assertTrue(auto_backup._safe_name(name), name)
        restored, skipped = auto_backup.restore_files(self.dir, {name: {"x": 1} for name in unsafe[:5]})
        self.assertEqual(restored, [])
        self.assertEqual(sorted(skipped), sorted(unsafe[:5]))
        self.assertEqual([path.name for path in self.dir.iterdir() if path.suffix == ".json"], [])

class Routes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.api = panel_server.make_api(self.dir)

    def tearDown(self):
        self.tmp.cleanup()

    def test_restore_a_snapshot_and_undo_it(self):
        listing = self.api.dispatch("backup/auto", "GET", {}, {})
        self.assertEqual((listing["ok"], len(listing["snapshots"])), (True, 3))
        oldest = listing["snapshots"][-1]["name"]
        write(self.dir / "wallet_extra.json", {"later": True})
        result = self.api.dispatch("backup/auto/restore", "POST", {}, {"name": oldest})
        self.assertTrue(result["ok"])
        self.assertTrue(result["undo"].startswith(datetime.now().date().isoformat() + "-before-restore"))
        undo = auto_backup.load(self.dir, result["undo"])
        self.assertIn("wallet_extra.json", undo)
        self.assertFalse(self.api.dispatch("backup/auto/restore", "POST", {}, {"name": "nope"})["ok"])

    def test_reload_after_restore_refreshes_storage(self):
        storage = self.api.plugin.storage
        before = len(storage.plans)
        write(self.dir / "plans.json", {"schema_version": 3, "plans": {}, "schedule_requirements": {}})
        asyncio.run(self.api._reload_after_restore())
        self.assertGreater(before, 0)
        self.assertEqual(len(storage.plans), 0)


if __name__ == "__main__":
    unittest.main()
