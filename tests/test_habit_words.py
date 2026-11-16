"""Habits are read from what she does, not from the room she does it in."""

import unittest
from types import SimpleNamespace

from astrbot_plugin_simlife_world.core.continuity import habits_on


def plan(*activities, location="一楼·健身室"):
    return SimpleNamespace(timeline=[SimpleNamespace(activity=text, location=location) for text in activities])


class HabitWords(unittest.TestCase):
    def test_real_days(self):
        day = plan("在健身室对着健身镜做一组低强度拉伸，缓解腿酸", "在画室用数位屏勾一会儿线稿，试两支新笔刷", "靠床头翻两页睡前读物")
        self.assertEqual(habits_on(day), {"瑜伽拉伸", "画画", "看书"})
        self.assertIn("健身", habits_on(plan("在健身室对着健身镜跟练一套核心训练")))
        self.assertNotIn("看书", habits_on(plan("在书店挑书，翻推荐台")))

    def test_reading_for_fun_is_time_off(self):
        from astrbot_plugin_simlife_world.core.life_state.base import _activity_kind

        self.assertEqual(_activity_kind("靠床头翻两页睡前读物", "available"), "rest")
        self.assertEqual(_activity_kind("在书房摊开手账写日记", "available"), "rest")
        self.assertEqual(_activity_kind("在书房复习考试资料，看书做题", "focus"), "work")
        self.assertEqual(_activity_kind("写报告", "busy"), "work")


if __name__ == "__main__":
    unittest.main()
