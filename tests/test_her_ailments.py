"""A sore stomach she mentions is remembered for a few days and changes what she eats."""

import tempfile
import unittest
from datetime import date
from pathlib import Path

from astrbot_plugin_simlife_world.core import her_ailments


class Ailments(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def test_real_lines(self):
        self.assertIn("胃", her_ailments.found_in("刚那碗麻辣烫辣得有点上头，现在骑车吹着风，胃里还在烧。"))
        self.assertIn("胃", her_ailments.found_in("热一热剩菜配米饭，简单解决晚餐，胃不舒服就吃清淡点"))
        self.assertEqual(her_ailments.found_in("你胃疼就别吃辣的"), {})  # about him
        self.assertEqual(her_ailments.found_in("胃已经不疼了"), {"胃": ""})

    def test_lasts_three_days_and_shapes_the_schedule(self):
        her_ailments.note(self.dir, "p", "胃里还在烧，到家得灌点温水", date(2026, 11, 11))
        block = her_ailments.schedule_block(self.dir, "p", date(2026, 11, 12))
        self.assertIn("避开辣的、冰的、酒和油炸", block)
        self.assertIn("胃里还在烧", her_ailments.chat_note(self.dir, "p", date(2026, 11, 13)))
        self.assertEqual(her_ailments.schedule_block(self.dir, "p", date(2026, 11, 14)), "")

    def test_better_clears_it(self):
        her_ailments.note(self.dir, "p", "头疼得要命", date(2026, 11, 11))
        her_ailments.note(self.dir, "p", "头不疼了，睡一觉就好", date(2026, 11, 12))
        self.assertEqual(her_ailments.active(self.dir, "p", date(2026, 11, 12)), [])


if __name__ == "__main__":
    unittest.main()
