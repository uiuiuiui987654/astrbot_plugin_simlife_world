"""Now and then she wants to try something new."""

import random
import unittest
from datetime import date, timedelta

from astrbot_plugin_simlife_world.core import day_variety


class Novelty(unittest.TestCase):
    def test_about_one_day_in_ten(self):
        start = date(2026, 1, 1)
        days = [day_variety.novelty_block("p", start + timedelta(days=offset), []) for offset in range(365)]
        self.assertTrue(15 < sum(1 for block in days if block) < 65)

    def test_not_something_she_already_does(self):
        history = [{"timeline": [{"activity": f"{key}{idea}"} for key, idea in day_variety.NEW_THINGS[1:]]}]
        rng = random.Random(1)
        rng.random = lambda: 0.0  # force the "try something new" draw
        block = day_variety.novelty_block("p", date(2026, 1, 1), history, rng=rng)
        self.assertIn(day_variety.NEW_THINGS[0][1], block)


if __name__ == "__main__":
    unittest.main()
