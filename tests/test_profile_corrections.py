import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from astrbot_plugin_simlife_world.core import owner_profile as profile

NOW = datetime(2026, 11, 17, 12)


class ProfileCorrections(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for message in ("我怕冷", "我不吃香菜", "我对芒果过敏", "我喜欢猫"):
            profile.note_message(self.root, message, NOW)

    def test_questions_commands_and_overlong_text_do_not_erase_memory(self):
        before = (self.root / profile.FILE).read_bytes()
        for message in ("我不怕冷了吗？", "我现在能吃香菜了吗", "我对芒果不过敏吗？",
                        "你记错了猫的喜好吗？", "/模拟人生 我不怕冷了", "我不怕冷了。" + "背景" * 110):
            with self.subTest(message=message):
                (self.root / profile.FILE).write_bytes(before)
                profile.note_message(self.root, message, NOW)
                self.assertEqual((self.root / profile.FILE).read_bytes(), before)

    def test_one_negative_statement_does_not_invert_another_preference(self):
        found = profile.extract("我现在不喝咖啡了，但我喜欢猫")
        self.assertEqual({item["object"]: item["kind"] for item in found}, {"咖啡": "avoid", "猫": "like"})

    def test_last_explicit_statement_about_same_object_wins(self):
        for message, kind in (("我不喜欢猫，但我喜欢猫", "like"),
                              ("我喜欢猫，但我不喜欢猫", "dislike")):
            with self.subTest(message=message):
                found = profile.extract(message)
                self.assertEqual(len(found), 1)
                self.assertEqual(found[0]["kind"], kind)

    def test_no_longer_liking_something_updates_existing_preference(self):
        profile.note_message(self.root, "我不再喜欢猫了", NOW)
        self.assertEqual(next(item for item in profile.items(self.root) if item["object"] == "猫")["kind"], "dislike")

    def test_denied_statement_is_not_stored_again(self):
        profile.note_message(self.root, "你记错了，我没说过我喜欢猫，但我喜欢狗", NOW)
        objects = {item["object"]: item["kind"] for item in profile.items(self.root)}
        self.assertNotIn("猫", objects)
        self.assertEqual(objects["狗"], "like")
        self.assertNotIn("喜欢猫", profile.chat_note(self.root))
        self.assertNotIn("喜欢猫", profile.schedule_note(self.root))

    def test_later_retraction_is_not_readded_from_an_earlier_sentence(self):
        for message in ("我怕冷。我不怕冷了", "我怕冷，但我不怕冷了"):
            with self.subTest(message=message):
                profile.note_message(self.root, "我怕冷", NOW)
                profile.note_message(self.root, message, NOW)
                self.assertNotIn("冷", [item["object"] for item in profile.items(self.root)])
        profile.note_message(self.root, "我不怕冷了。我怕冷", NOW)
        self.assertIn("冷", [item["object"] for item in profile.items(self.root)])

    def test_correction_and_replacement_are_one_write(self):
        write = profile.atomic_write_json
        with patch.object(profile, "atomic_write_json", wraps=write) as saved:
            profile.note_message(self.root, "我不怕冷了。你记错了，我不喜欢猫", NOW)
        self.assertEqual(saved.call_count, 1)
        objects = {item["object"]: item["kind"] for item in profile.items(self.root)}
        self.assertNotIn("冷", objects)
        self.assertEqual(objects["猫"], "dislike")
        self.assertEqual(objects["芒果"], "allergy")

    def test_failed_replacement_keeps_the_entire_original_profile(self):
        before = (self.root / profile.FILE).read_bytes()
        write = profile.atomic_write_json
        def fail_when_replacement_appears(path, payload):
            if any(item["kind"] == "dislike" for item in payload["items"]):
                raise OSError("disk unavailable")
            write(path, payload)
        with patch.object(profile, "atomic_write_json", side_effect=fail_when_replacement_appears):
            with self.assertRaises(OSError):
                profile.note_message(self.root, "你记错了，我不喜欢猫", NOW)
        self.assertEqual((self.root / profile.FILE).read_bytes(), before)
