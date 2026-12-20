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


class RoutineWording(unittest.TestCase):
    """12-16…12-18: the same wash, the same bus window and the same two drops of oil every day."""

    YESTERDAY = [
        "起床洗漱，先灌一杯温水，把银白长发松松扎成低马尾，对着镜子看今天气色不错",
        "在玄关换鞋，裹厚外套围好围巾，拿钥匙出门",
        "坐公交去菜市场，车窗外的太阳亮得晃眼，街上的旗子被晒得垂着",
        "在街边小馆吃麻辣烫，挑的菜码得满，热汤喝下去整个人暖起来",
        "换了鲸鱼印花上下装睡衣，坐在梳妆台前慢慢涂护肤品，香薰机滴了两滴精油",
        "调暗床头灯，合上书关灯准备睡，今天出了趟门游了泳，身子有点沉，很快睡着",
        "在画室铺开画纸，用颜料推车调了色，随手画了今天泳池里映着天光的水面",
    ]

    def plan(self, rows, day="2026-12-17"):
        return {"date": day, "timeline": [{"activity": text} for text in rows]}

    def test_routine_blocks_lose_their_wording_and_keep_the_fact(self):
        self.assertEqual(day_variety.brief(self.YESTERDAY[0]), "起床洗漱")
        self.assertEqual(day_variety.brief(self.YESTERDAY[2]), "坐公交去菜市场")
        self.assertEqual(day_variety.brief(self.YESTERDAY[3]), "在街边小馆吃麻辣烫")
        self.assertEqual(day_variety.brief("做香菇豆腐煲（食材：香菇、豆腐、姜；做法：小火焖到入味），又热了一小碗米饭"), "做香菇豆腐煲")
        self.assertEqual(day_variety.brief("回衣帽间换好今天的慵懒居家风，在全身镜前理了理开衫领口"), "回衣帽间换好今天的慵懒居家风")
        self.assertEqual(day_variety.brief(self.YESTERDAY[6]), self.YESTERDAY[6])  # free time stays as it was
        self.assertEqual(day_variety.brief("起床洗漱"), "起床洗漱")

    def test_only_the_day_before_counts(self):
        from datetime import date

        history = [self.plan(self.YESTERDAY)]
        self.assertEqual(len(day_variety.yesterday_routine(history, date(2026, 12, 18))), 6)
        self.assertEqual(day_variety.yesterday_routine(history, date(2026, 12, 20)), [])
        self.assertEqual(day_variety.yesterday_routine([], date(2026, 12, 18)), [])

    def test_the_same_sentences_again_are_sent_back(self):
        again = [
            "起床洗漱，灌一杯温水，把银白长发松松扎成低马尾，对着镜子看眼下还有点青",
            "在玄关换鞋，裹好厚外套围上围巾，拿钥匙出门",
            "坐公交去菜市场，车窗外的太阳亮得晃眼，街上旗子被晒得垂着",
            "换了鲸鱼连帽连体睡衣，坐在梳妆台前慢慢涂护肤品，香薰机滴了两滴精油",
            "调暗床头灯，合上书关灯准备睡，今天出了趟门，身子有点沉",
        ]
        items = self.plan(again)["timeline"]
        routine = day_variety.routine_sentences(self.plan(self.YESTERDAY))
        self.assertGreater(len(day_variety.routine_copies(items, routine)), day_variety.MAX_ROUTINE_COPIES)
        with self.assertRaises(ValueError) as caught:
            day_variety.check_routine(items, routine)
        self.assertIn("同一句", str(caught.exception))

    def test_the_same_things_in_other_words_pass(self):
        fresh = [
            "起床洗漱", "裹上围巾出门，楼道里有点冷", "坐公交去书店，车上没座，一路站着",
            "在食堂吃了碗牛肉面", "换了睡衣，头发打结梳了半天", "关灯睡觉",
        ]
        routine = day_variety.routine_sentences(self.plan(self.YESTERDAY))
        day_variety.check_routine(self.plan(fresh)["timeline"], routine)
        day_variety.check_routine(self.plan(self.YESTERDAY)["timeline"], [])  # no yesterday to compare with
        # a habit or three in the same words is fine
        day_variety.check_routine(self.plan(self.YESTERDAY[:3])["timeline"], routine)

if __name__ == "__main__":
    unittest.main()
