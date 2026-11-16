"""Small schedule slips fixed in place instead of a full regeneration."""

import unittest

from astrbot_plugin_simlife_world.core import schedule_repair
from astrbot_plugin_simlife_world.core.generator import _read_schedule


def block(id_, start, end, state="available", availability="normal", activity="看书"):
    return {"id": id_, "start": start, "end": end, "activity": activity, "state": state, "availability": availability}


class Labels(unittest.TestCase):
    def test_a_state_written_as_availability(self):
        # a simulated day: unknown availability 'busy'
        timeline = [block("a", "00:00", "24:00", state="busy", availability="busy")]
        schedule_repair.fix_labels(timeline)
        self.assertEqual(timeline[0]["availability"], "low")

    def test_unknown_labels_follow_the_state(self):
        timeline = [block("a", "00:00", "24:00", state="sleeping", availability="???")]
        schedule_repair.fix_labels(timeline)
        self.assertEqual((timeline[0]["state"], timeline[0]["availability"]), ("sleep", "blocked"))


class Seams(unittest.TestCase):
    def test_a_short_gap_and_overlap_close(self):
        # a simulated day: "timeline 在 17:00-17:30 之间留有空档"
        timeline = [
            block("a", "00:10", "17:00"), block("b", "17:30", "20:15"), block("c", "20:00", "23:45"),
        ]
        schedule_repair.close_seams(timeline)
        self.assertEqual(
            [(item["start"], item["end"]) for item in timeline],
            [("00:00", "17:30"), ("17:30", "20:00"), ("20:00", "24:00")],
        )

    def test_a_long_gap_stays_for_the_validator(self):
        timeline = [block("a", "00:00", "12:00"), block("b", "15:00", "24:00")]
        schedule_repair.close_seams(timeline)
        self.assertEqual(timeline[0]["end"], "12:00")

    def test_out_of_order_blocks_are_sorted(self):
        timeline = [block("b", "12:00", "24:00"), block("a", "00:00", "12:00")]
        schedule_repair.close_seams(timeline)
        self.assertEqual([item["id"] for item in timeline], ["a", "b"])


class Windows(unittest.TestCase):
    def test_a_window_moves_to_the_block_that_holds_its_time(self):
        # a simulated day: "a proactive window time must fall inside its source segment"
        timeline = [block("a", "00:00", "18:30"), block("b", "18:30", "24:00")]
        windows = [{"id": "w", "at": "18:40", "source_item_id": "a"}]
        schedule_repair.fix_windows(timeline, windows)
        self.assertEqual(windows[0]["source_item_id"], "b")

    def test_a_window_with_no_holder_moves_to_its_block_start(self):
        timeline = [block("a", "08:00", "12:00")]
        windows = [{"id": "w", "at": "07:00", "source_item_id": "a"}]
        schedule_repair.fix_windows(timeline, windows)
        self.assertEqual(windows[0]["at"], "08:00")


class Reading(unittest.TestCase):
    def test_a_wrapped_answer_with_only_a_timeline(self):
        payload = {"schedule": {"timeline": [block("a", "00:00", "24:00", availability="busy")]}}
        timeline, windows, bonus = _read_schedule(payload, (None, None))
        self.assertEqual((len(timeline), windows, bonus), (1, [], {}))
        self.assertEqual(timeline[0]["availability"], "low")

    def test_no_timeline_is_still_an_error(self):
        with self.assertRaises(ValueError):
            _read_schedule({"proactive_windows": []}, (None, None))


if __name__ == "__main__":
    unittest.main()
