"""Cooking a soup is not drinking it, and a hot bath is not a glass of hot water."""

import unittest

from astrbot_plugin_simlife_world.core.life_state.meals import _drinks_in, _hydration_at


def plan(*activities):
    timeline, minute = [], 18 * 60
    for activity in activities:
        timeline.append({"start": f"{minute // 60:02d}:{minute % 60:02d}", "end": f"{(minute + 30) // 60:02d}:{(minute + 30) % 60:02d}", "activity": activity, "state": "available"})
        minute += 30
    return {"date": "2026-11-11", "timeline": timeline}


class Hydration(unittest.TestCase):
    def test_what_counts_as_drinking(self):
        self.assertEqual(_drinks_in("做番茄豆腐汤配米饭（番茄炒出汁加水煮开）", "work"), "")
        self.assertTrue(_drinks_in("吃番茄豆腐汤配米饭", "eat"))
        self.assertEqual(_drinks_in("用浴盐泡澡，热水澡泡到出汗", "bath"), "")
        self.assertEqual(_drinks_in("擦茶几", "awake"), "")
        self.assertTrue(_drinks_in("泡一杯热茶看书", "awake"))
        self.assertTrue(_drinks_in("喝了杯温水", "awake"))

    def test_the_soup_counts_once(self):
        cooked_and_eaten = _hydration_at(plan("做番茄豆腐汤", "吃番茄豆腐汤配米饭"), 20 * 60)
        eaten_only = _hydration_at(plan("在客厅看书", "吃番茄豆腐汤配米饭"), 20 * 60)
        self.assertAlmostEqual(cooked_and_eaten, eaten_only, places=3)


if __name__ == "__main__":
    unittest.main()
