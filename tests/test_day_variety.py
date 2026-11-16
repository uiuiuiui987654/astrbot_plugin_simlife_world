"""Her days should not be copies of each other, and light stretching should not make her sore."""

import unittest

from astrbot_plugin_simlife_world.core import day_variety
from astrbot_plugin_simlife_world.core.life_state.body import _exercise_yesterday

# free time from three real days in a row (2026-11-09 … 11-11), plus routine blocks
REAL = [
    ["睡觉，鲸鱼印花睡衣裹着被子睡到自然醒", "吃燕麦牛奶碗", "在书房用手账本排这周的学习计划，抄两段书摘", "在健身室对着健身镜做低强度拉伸，缓解腿酸",
     "在画室用数位屏勾线稿，试两支新笔刷", "用浴盐泡澡听播客，把腿上的酸泡开", "在客厅唱片机旁选一张黑胶听，翻翻杂志"],
    ["睡觉，鲸鱼连帽睡衣裹着被子睡到自然醒", "在公园沿园路散步，在长椅坐一会儿看荷塘", "在书房用手账本复盘这周的学习计划，抄两段书摘",
     "在健身室对着健身镜做一组低强度拉伸，缓解腿酸", "在画室用数位屏勾线稿，试两支新笔刷", "用浴盐泡澡听播客，把腿上的酸泡开",
     "在客厅唱片机旁选一张黑胶听，翻翻杂志"],
    ["睡觉，鲸鱼印花睡衣裹着被子睡到自然醒", "在美术馆看展，逛文创店，顺手抄两段展签", "在书房摊开手账，排这周的阅读计划，抄两段书摘",
     "在健身室对着健身镜做一组低强度拉伸，主要照顾酸腿", "在画室用数位屏勾一会儿线稿，试两支新笔刷", "用浴盐泡澡听播客，把腿上的酸泡开",
     "在客厅唱片机旁选一张黑胶听，翻翻杂志"],
]


def day(date, activities):
    return {"date": date, "timeline": [{"activity": text, "start": "15:00", "end": "15:40"} for text in activities]}


HISTORY = [day(f"2026-11-{9 + offset:02d}", acts) for offset, acts in enumerate(REAL)]


class Variety(unittest.TestCase):
    def test_finds_what_came_back_every_day(self):
        stale = day_variety.stale_activities(HISTORY)
        self.assertEqual(len(stale), 5)
        self.assertFalse(any("睡觉" in text or "美术馆" in text for text in stale))
        self.assertIn("试两支新笔刷", day_variety.prompt_block(stale))

    def test_a_copy_is_sent_back_and_a_new_day_passes(self):
        stale = day_variety.stale_activities(HISTORY)
        with self.assertRaises(ValueError):
            day_variety.check(day("2026-11-12", REAL[2])["timeline"], stale)
        fresh = ["睡觉", "和朋友去吃火锅", "在画室给上周的线稿上色，画的是阳台的猫", "在客厅追两集新剧", "用浴盐泡澡听播客，把腿上的酸泡开"]
        day_variety.check(day("2026-11-12", fresh)["timeline"], stale)

    def test_needs_three_days(self):
        self.assertEqual(day_variety.stale_activities(HISTORY[-2:]), [])
        day_variety.check([], [])


class Soreness(unittest.TestCase):
    def yesterday(self, activity):
        before = {"date": "2026-11-11", "timeline": [{"activity": activity, "start": "15:00", "end": "15:40"}]}
        return _exercise_yesterday([before], {"date": "2026-11-12", "timeline": []})

    def test_light_stretching_does_not_make_her_sore(self):
        self.assertFalse(self.yesterday("在健身室对着健身镜做一组低强度拉伸，缓解腿酸"))
        self.assertFalse(self.yesterday("饭后拉伸放松"))

    def test_a_real_workout_does(self):
        self.assertTrue(self.yesterday("在健身室跟练一套核心训练"))
        self.assertTrue(self.yesterday("去公园慢跑"))
        self.assertTrue(self.yesterday("在健身室练瑜伽"))


class Themes(unittest.TestCase):
    POOL = ["探索日", "宅家日", "工作日", "自我提升日", "休闲日"]

    def test_not_yesterdays_theme_and_no_work_on_days_off(self):
        import random

        rng = random.Random(7)
        for _ in range(200):
            theme = day_variety.pick_theme(self.POOL, None, ["自我提升日"], day_off=True, rng=rng)
            self.assertNotIn(theme, ("自我提升日", "工作日"))
        weekday = [day_variety.pick_theme(self.POOL, None, [], day_off=False, rng=rng) for _ in range(600)]
        self.assertGreater(weekday.count("工作日"), 150)  # double weight on ordinary weekdays

    def test_a_work_day_without_work_is_a_day_off(self):
        self.assertEqual(day_variety.honest_theme("工作日", 30), "休闲日")
        self.assertEqual(day_variety.honest_theme("工作日", 240), "工作日")
        self.assertEqual(day_variety.honest_theme("文艺日", 0), "文艺日")

    def test_no_work_days_without_a_job(self):
        import random

        self.assertFalse(day_variety.has_job("你叫月月，嘴硬心软，有默认哄着对方的义务。"))
        self.assertTrue(day_variety.has_job("你是一名自由插画师"))
        rng = random.Random(3)
        themes = {day_variety.pick_theme(self.POOL, None, [], day_off=False, rng=rng, job=False) for _ in range(300)}
        self.assertNotIn("工作日", themes)


if __name__ == "__main__":
    unittest.main()
