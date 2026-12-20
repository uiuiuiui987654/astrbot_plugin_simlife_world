"""The owner's "going to sleep" state set and cleared from chat."""

import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from astrbot_plugin_simlife_world.core.user_state import UserStateStore
from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

NIGHT = datetime(2026, 11, 11, 23, 30)


class SleepFromChat(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.plugin = object.__new__(SimLifeWorldPlugin)
        self.plugin.user_states = UserStateStore(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def say(self, text, at):
        self.plugin._update_user_state_from_message(text, at)
        return self.plugin.user_states.is_sleeping(at)

    def test_good_night_then_a_last_word(self):
        self.assertTrue(self.say("晚安", NIGHT))
        self.assertTrue(self.say("嗯嗯", NIGHT + timedelta(minutes=3)))  # still saying good night

    def test_talking_again_later_means_awake(self):
        self.say("晚安", NIGHT)
        self.assertFalse(self.say("在干嘛", NIGHT + timedelta(minutes=40)))

    def test_good_morning(self):
        self.say("困了", NIGHT)
        self.assertFalse(self.say("早上好呀", NIGHT + timedelta(hours=8)))


if __name__ == "__main__":
    unittest.main()
