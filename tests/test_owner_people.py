"""People in the owner's life."""

import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from astrbot_plugin_simlife_world.core import owner_people

NOW = datetime(2026, 11, 8, 21, 0)


def who(text):
    return [entry["key"] for entry in owner_people.extract(text)]


class Extract(unittest.TestCase):
    def test_people(self):
        self.assertEqual(who("我妈感冒了"), ["妈妈"])
        self.assertEqual(who("我同事小王又甩锅给我，烦死了"), ["同事小王"])
        self.assertEqual(who("我的朋友阿杰要结婚了"), ["朋友阿杰"])
        self.assertEqual(who("我爸妈周末来看我"), ["爸妈"])
        self.assertEqual(who("我家猫又把杯子打翻了"), ["家里的猫"])

    def test_not_people(self):
        for text in ("我妈", "我哥们今天请客", "我姐妹结婚了", "你妈妈好吗", "/模拟人生 我妈"):
            with self.subTest(text=text):
                self.assertEqual(who(text), [])


class Remembered(unittest.TestCase):
    def test_picked_up_when_mentioned_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            owner_people.note_message(data, "我妈感冒了", NOW)
            self.assertEqual(owner_people.chat_note(data, "我妈感冒了", NOW), "")  # nothing earlier yet
            later = NOW + timedelta(days=2)
            note = owner_people.chat_note(data, "我妈今天打电话给我了", later)
            self.assertIn("妈妈：之前说过 11-08「我妈感冒了」", note)
            self.assertEqual(owner_people.chat_note(data, "今天加班", later), "")
            owner_people.note_message(data, "我妈今天打电话给我了", later)
            person = owner_people.people(data)[0]
            self.assertEqual((person["key"], person["mentions"], len(person["facts"])), ("妈妈", 2, 2))
            self.assertTrue(owner_people.remove(data, "妈妈"))
            self.assertEqual(owner_people.people(data), [])


if __name__ == "__main__":
    unittest.main()
