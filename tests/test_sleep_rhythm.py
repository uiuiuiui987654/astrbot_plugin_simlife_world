"""She keeps the hours set in the rhythm, and a midnight bedtime is not turned into 22:00."""

import unittest

from astrbot_plugin_simlife_world.core import day_variety
from astrbot_plugin_simlife_world.core.generator import DailyPlanGenerator


def day(wake, bed):
    timeline = [{"start": "00:00", "end": wake, "activity": "睡觉", "state": "sleep"},
                {"start": wake, "end": bed if bed != "24:00" else "24:00", "activity": "白天", "state": "available"}]
    if bed != "24:00":
        timeline.append({"start": bed, "end": "24:00", "activity": "关灯睡觉", "state": "sleep"})
    return timeline


class Rhythm(unittest.TestCase):
    def test_the_real_drift_is_sent_back(self):
        # rhythm set to 09:40 / 24:00; the plans had her in bed at 22:10 — 11.5 hours of sleep
        with self.assertRaises(ValueError) as caught:
            day_variety.check_sleep(day("09:40", "22:10"), "09:40", "24:00", weekend=False, rest_more=False)
        self.assertIn("11 小时 30 分", str(caught.exception))
        day_variety.check_sleep(day("09:40", "24:00"), "09:40", "24:00", weekend=False, rest_more=False)

    def test_usual_hours_pass_and_rest_days_get_more(self):
        day_variety.check_sleep(day("07:10", "23:20"), "07:00", "23:30", weekend=False, rest_more=False)
        with self.assertRaises(ValueError):
            day_variety.check_sleep(day("10:30", "23:30"), "07:00", "23:30", weekend=False, rest_more=False)
        day_variety.check_sleep(day("09:30", "23:30"), "07:00", "23:30", weekend=True, rest_more=False)
        day_variety.check_sleep(day("08:30", "22:30"), "07:00", "23:30", weekend=False, rest_more=True)  # sick: 10 hours
        with self.assertRaises(ValueError):
            day_variety.check_sleep(day("09:00", "22:00"), "07:00", "23:30", weekend=False, rest_more=True)

    def test_midnight_bedtime_rule_does_not_ask_for_evening_sleep(self):
        rule = DailyPlanGenerator._sleep_rule("09:40", "24:00")
        self.assertIn("一直到 24:00 都是清醒", rule)
        self.assertNotIn("入睡到 24:00 必须是 sleep", rule)
        late = DailyPlanGenerator._sleep_rule("10:00", "01:30")
        self.assertIn("00:00-01:30 是昨晚还没睡的时间", late)
        self.assertIn("入睡到 24:00 必须是 sleep", DailyPlanGenerator._sleep_rule("07:00", "23:30"))


if __name__ == "__main__":
    unittest.main()
