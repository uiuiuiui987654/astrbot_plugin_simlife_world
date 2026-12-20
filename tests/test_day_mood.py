"""Her mood for the day follows yesterday and what happened, and sometimes she just has a bad day."""

import json
import random
import tempfile
import unittest
from datetime import date
from pathlib import Path

from astrbot_plugin_simlife_world.core import day_mood
from astrbot_plugin_simlife_world.core.life_state.base import _mood_score


class DayMood(unittest.TestCase):
    def test_words_are_feelings_the_body_model_reads(self):
        rng = random.Random(3)
        self.assertEqual(_mood_score({"mood": day_mood.word_for(85, [], rng)}), 78)
        self.assertEqual(_mood_score({"mood": day_mood.word_for(40, [], rng)}), 46)
        self.assertEqual(day_mood.word_for(62, ["慵懒", "浪漫"], rng), "慵懒")  # the configured word when it fits

    def test_a_bad_yesterday_and_a_bad_event_pull_today_down(self):
        good = [day_mood.level(85, 3, random.Random(seed), usual=70) for seed in range(200)]
        bad = [day_mood.level(40, -4, random.Random(seed), usual=70) for seed in range(200)]
        self.assertGreater(sum(good) / 200 - sum(bad) / 200, 20)

    def test_a_dull_stretch_does_not_spiral(self):
        """Low evening scores that are normal for her don't make every next day worse."""
        from astrbot_plugin_simlife_world.core.life_state.base import _mood_score

        rng, history, low = random.Random(11), [], 0
        for _ in range(300):
            usual = sum(history[-7:]) / len(history[-7:]) if len(history) >= 3 else None
            value = day_mood.level(history[-1] if history else None, rng.choice([-2, 0, 1, 2]), rng, usual)
            word = day_mood.word_for(value, [], rng)
            low += word in ("烦躁", "疲惫", "低落", "难过", "失落")
            history.append(_mood_score({"mood": word}) - 10 + rng.gauss(0, 3))  # a model whose evenings score low
        self.assertLess(low, 60, low)

    def test_some_days_are_low_but_not_most(self):
        rng, low = random.Random(7), 0
        for _ in range(1000):
            if day_mood.level(80, rng.choice([-3, -2, 0, 1, 2, 3]), rng) < 58:
                low += 1
        self.assertTrue(40 < low < 250, low)

    def test_reads_yesterday_and_the_days_event(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "mood_history.json").write_text(json.dumps({"personas": {"p": [{"date": "2026-11-10", "mood": 31.0}]}}), encoding="utf-8")
            (Path(tmp) / "world_events.json").write_text(json.dumps({"personas": {"p": {"2026-11-11": {"mood": -4}}}}), encoding="utf-8")
            self.assertEqual(day_mood.yesterday_mood(Path(tmp), "p", date(2026, 11, 11)), 31.0)
            self.assertEqual(day_mood.event_mood(Path(tmp), "p", date(2026, 11, 11)), -4)
            self.assertIn(day_mood.pick(Path(tmp), "p", date(2026, 11, 11), []), sum((words for _, words in day_mood.TIERS), ()))


if __name__ == "__main__":
    unittest.main()
