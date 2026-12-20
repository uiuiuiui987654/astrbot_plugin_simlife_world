"""The 每天几点排日程 setting never stops the plugin from starting."""

import unittest

from astrbot_plugin_simlife_world.core.runtime import daily_time


class DailyTime(unittest.TestCase):
    def test_readable_forms(self):
        for text, expected in (("00:00", (0, 0)), ("7:30", (7, 30)), ("07:00:00", (7, 0)), ("7点", (7, 0)),
                               ("7点30分", (7, 30)), ("７：３０", (7, 30))):
            with self.subTest(text=text):
                self.assertEqual(daily_time(text), expected)

    def test_unreadable_falls_back_to_midnight(self):
        # these used to raise inside int(part) for part in text.split(":") during startup
        for text in ("", None, "25:00", "abc", "7:61"):
            with self.subTest(text=text):
                self.assertEqual(daily_time(text), (0, 0))


if __name__ == "__main__":
    unittest.main()