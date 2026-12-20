"""His routines, and everything about him: kept out of safe backups, exported, forgotten."""

import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from astrbot_plugin_simlife_world.core import auto_backup, owner_memory, owner_people, owner_profile, owner_routines, privacy

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import panel_server  # noqa: E402

TZ = timezone(timedelta(hours=8))
WEDNESDAY = datetime(2026, 11, 11, 18, 0, tzinfo=TZ)


class Routines(unittest.TestCase):
    def test_extract(self):
        found = owner_routines.extract("我每周二和四晚上去健身房")
        self.assertEqual([(item["days"], item["start"], item["what"]) for item in found], [([1, 3], 19.0, "去健身房")])
        self.assertEqual(owner_routines.extract("我每周六下午3点去上钢琴课")[0]["start"], 15.0)
        self.assertEqual(owner_routines.extract("我每周一到五上午都要开会")[0]["days"], [0, 1, 2, 3, 4])
        for text in ("我每天都很累", "我每天跑步", "你每周三干嘛？"):
            with self.subTest(text=text):
                self.assertEqual(owner_routines.extract(text), [])

    def test_busy_then_asked_once_a_week(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            owner_routines.note_message(data, "我每周三晚上打球", WEDNESDAY)
            self.assertIsNone(owner_routines.busy_with(data, WEDNESDAY))
            self.assertEqual(owner_routines.busy_with(data, WEDNESDAY.replace(hour=20))["what"], "打球")
            self.assertIn("这会儿他应该在打球", owner_routines.chat_note(data, WEDNESDAY.replace(hour=20)))
            self.assertIsNone(owner_routines.busy_with(data, WEDNESDAY.replace(hour=20) + timedelta(days=1)))
            after = WEDNESDAY.replace(hour=22)
            routine = owner_routines.just_finished(data, after)
            self.assertIn("应该刚结束", owner_routines.care_note(routine))
            owner_routines.mark_asked(data, routine["id"], after)
            self.assertIsNone(owner_routines.just_finished(data, after + timedelta(minutes=30)))
            self.assertIsNotNone(owner_routines.just_finished(data, after + timedelta(days=7)))


class OwnerMemory(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        now = WEDNESDAY
        owner_profile.note_message(self.dir, "我不吃香菜", now)
        owner_people.note_message(self.dir, "我妈感冒了", now)
        owner_routines.note_message(self.dir, "我每周三晚上打球", now)
        (self.dir / "plans.json").write_text(json.dumps({"plans": {}}), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_not_in_safe_backups(self):
        files = auto_backup.collect(self.dir)
        safe, report = privacy.sanitize_backup(files)
        self.assertEqual(sorted(safe), ["plans.json"])
        self.assertIn("owner_people.json", report["excluded"])

    def test_export_and_forget_including_backups(self):
        text = owner_memory.export_text(self.dir, WEDNESDAY)
        for expected in ("不吃香菜", "妈妈：", "每周三晚上打球"):
            self.assertIn(expected, text)
        auto_backup.take_daily(self.dir, WEDNESDAY)
        removed = owner_memory.forget_all(self.dir)
        self.assertIn("owner_profile.json", removed)
        self.assertTrue(any(name.startswith("backups/daily/") for name in removed))
        self.assertEqual(owner_profile.items(self.dir), [])
        snapshot = auto_backup.load(self.dir, auto_backup.snapshots(self.dir)[0]["name"])
        self.assertEqual(sorted(snapshot), ["plans.json"])
        self.assertTrue((self.dir / "plans.json").exists())  # her own life stays

    def test_routes(self):
        api = panel_server.make_api(self.dir)
        self.assertIn("不吃香菜", api.dispatch("reminders/export", "GET", {}, {})["text"])
        self.assertFalse(api.dispatch("reminders/forget_all", "POST", {}, {})["ok"])
        self.assertTrue(api.dispatch("reminders/forget_all", "POST", {}, {"confirm": "忘掉"})["ok"])
        self.assertEqual(api.dispatch("reminders", "GET", {}, {})["memory_files"], [])


if __name__ == "__main__":
    unittest.main()
