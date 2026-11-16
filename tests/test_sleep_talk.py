"""A message that reaches her while she sleeps gets an answer from bed."""

import asyncio
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from astrbot_plugin_simlife_world.core import life_memory, sleep_talk
from astrbot_plugin_simlife_world.core.models import DailyPlan
from tests.fixtures import outfit_payload


def block(start, end, activity, state="available"):
    return {"id": start, "start": start, "end": end, "activity": activity, "state": state, "availability": "blocked" if state == "sleep" else "normal"}


# 2026-11-10 as generated: asleep until 09:40, lights out at 21:50
PLAN = DailyPlan.from_dict({
    "date": "2026-11-10", "persona_id": "p", "theme": "x", "mood": "y", "outfit": outfit_payload(),
    "timeline": [
        block("00:00", "09:40", "睡觉，鲸鱼连帽睡衣裹着被子睡到自然醒", "sleep"),
        block("09:40", "13:40", "起床、吃早饭、去公园"),
        block("13:40", "14:20", "窝在客厅沙发靠抱枕午睡一会儿", "sleep"),
        block("14:20", "21:50", "画画、做饭、泡澡"),
        block("21:50", "24:00", "关灯睡觉，鲸鱼印花睡衣裹着被子", "sleep"),
    ],
})


def at(hour, minute=0):
    return datetime(2026, 11, 10, hour, minute)


class Phases(unittest.TestCase):
    def test_phases_through_the_night(self):
        self.assertEqual(sleep_talk.phase(PLAN, at(21, 52)), "in_bed")  # "说的我是小孩一样" at 21:52
        self.assertEqual(sleep_talk.phase(PLAN, at(23, 30)), "woken")
        self.assertEqual(sleep_talk.phase(PLAN, at(3, 0)), "woken")
        self.assertEqual(sleep_talk.phase(PLAN, at(9, 20)), "waking")
        self.assertEqual(sleep_talk.phase(PLAN, at(13, 50)), "")  # a nap, not a night
        self.assertEqual(sleep_talk.phase(PLAN, at(16, 0)), "")

    def test_just_after_midnight_she_has_not_been_asleep_long(self):
        late = DailyPlan.from_dict({
            "date": "2026-11-10", "persona_id": "p", "theme": "x", "mood": "y", "outfit": outfit_payload(),
            "timeline": [block("00:00", "08:00", "睡觉", "sleep"), block("08:00", "23:40", "白天"), block("23:40", "24:00", "睡觉", "sleep")],
        })
        self.assertEqual(sleep_talk.phase(late, at(0, 10)), "in_bed")
        self.assertEqual(sleep_talk.phase(late, at(2, 0)), "woken")


class Hook(unittest.TestCase):
    def run_hook(self, now, umo="qq:FriendMessage:1"):
        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        class Part:
            def __init__(self, text):
                self.text = text

            def mark_as_temp(self):
                return self

        plugin = object.__new__(SimLifeWorldPlugin)
        plugin.data_dir = Path(self.tmp.name)
        plugin._now = lambda: now

        async def ensure(_umo):
            return SimpleNamespace(id="p"), PLAN

        plugin._ensure_plan_for_umo = ensure
        req = SimpleNamespace(extra_user_content_parts=[])
        with mock.patch("astrbot_plugin_simlife_world.core.mixins.hooks.TextPart", Part):
            asyncio.run(plugin._add_sleep_note(SimpleNamespace(unified_msg_origin=umo), req))
        return [part.text for part in req.extra_user_content_parts]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_woken_at_night_is_remembered_once(self):
        self.assertIn("【被吵醒】", self.run_hook(at(3, 0))[0])
        self.run_hook(at(3, 20))
        items = life_memory.day_items(Path(self.tmp.name), "p", date(2026, 11, 10))
        self.assertEqual([item["text"] for item in items], ["半夜被主人的消息吵醒，迷迷糊糊回了一句"])

    def test_awake_and_group(self):
        self.assertEqual(self.run_hook(at(16, 0)), [])
        self.assertEqual(self.run_hook(at(3, 0), "qq:GroupMessage:1"), [])


class Busy(unittest.TestCase):
    def test_short_reply_while_busy_or_on_the_way(self):
        ride = SimpleNamespace(activity="骑单车去美术馆", state="transit", availability="low")
        self.assertIn("在路上（骑单车去美术馆）", sleep_talk.busy_note(ride))
        work = SimpleNamespace(activity="接单画插图", state="focus", availability="low")
        self.assertIn("正在专心接单画插图", sleep_talk.busy_note(work))
        free = SimpleNamespace(activity="阳台晒太阳", state="available", availability="normal")
        self.assertEqual(sleep_talk.busy_note(free), "")
        self.assertEqual(sleep_talk.busy_note(None), "")


if __name__ == "__main__":
    unittest.main()
