"""Audit 2 regressions: chat-context injection and what she learns about the owner."""

import asyncio
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from astrbot_plugin_simlife_world.core import (
    activity_facts,
    chat_digest,
    followups,
    her_ailments,
    her_feelings,
    item_effects,
    owner_mood,
    owner_profile,
    owner_rhythm,
    owner_routines,
)
from astrbot_plugin_simlife_world.core.context_injection import SmartContextInjector, build_state_snapshot
from astrbot_plugin_simlife_world.core.life_state.base import _label
from astrbot_plugin_simlife_world.core.long_term import LongTermTimelineStore, validate_stage
from astrbot_plugin_simlife_world.core.mixins.life_context import LifeContextMixin, sync_need_summary
from astrbot_plugin_simlife_world.core.models import DailyPlan
from astrbot_plugin_simlife_world.core.shared_links import link_note, shared_link

from tests.fixtures import outfit_payload

TZ = timezone(timedelta(hours=8))
TUESDAY = datetime(2026, 11, 24, 10, 0, tzinfo=TZ)
UMO = "qq:FriendMessage:1"


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()


# ---------------------------------------------------------------- context-injection#1


class ItemEffectsSummary(Tmp):
    SUMMARY = "精力 58/100（正常），饱腹 36/100（有点饿），心情 60/100（平稳）；肚子有点空"

    def test_summary_and_labels_follow_the_adjusted_numbers(self):
        needs = {"energy": 58, "satiety": 36, "mood": 60, "labels": {"energy": "正常", "satiety": "有点饿", "mood": "平稳"},
                 "summary": self.SUMMARY}
        item_effects.add(self.dir, "p", {"satiety": 45}, now=datetime(2026, 11, 24, 15))
        adjusted = item_effects.apply(self.dir, "p", needs, datetime(2026, 11, 24, 15, 5))
        out = sync_need_summary(needs, adjusted)
        self.assertEqual(out["satiety"], 81.0)
        self.assertIn(f"饱腹 81/100（{_label('satiety', 81)}）", out["summary"])
        self.assertNotIn("饱腹 36/100", out["summary"])
        self.assertIn("精力 58/100（正常）", out["summary"])
        self.assertIn("心情 60/100（平稳）", out["summary"])
        self.assertEqual(out["labels"]["satiety"], _label("satiety", 81))
        self.assertEqual(needs["labels"]["satiety"], "有点饿")  # input not mutated
        self.assertEqual(sync_need_summary({"energy": 10}, {"energy": 0}), {"energy": 0})

    def test_life_needs_injects_the_adjusted_summary(self):
        plugin = LifeContextMixin()
        plugin.data_dir = self.dir
        plugin.storage = SimpleNamespace(plans={})
        plugin._furniture_activity_context = lambda now: ({}, "")
        plan = DailyPlan(date="2026-11-24", persona_id="p", theme="", mood="", outfit=None, timeline=())
        now = datetime(2026, 11, 24, 15)
        before = plugin._life_needs(plan, now)
        item_effects.add(self.dir, "p", {"satiety": 45, "mood": 4}, now=now)
        after = plugin._life_needs(plan, now)
        self.assertNotEqual(before["satiety"], after["satiety"])
        self.assertIn(f"饱腹 {int(round(after['satiety']))}/100（{_label('satiety', after['satiety'])}）", after["summary"])
        self.assertIn(f"心情 {int(round(after['mood']))}/100", after["summary"])


# ---------------------------------------------------------------- life-state-compute#1


class HistoryWindow(unittest.TestCase):
    def test_fourteen_days_of_history(self):
        plugin = LifeContextMixin()
        today = date(2026, 11, 24)
        plans = {}
        for back in range(0, 20):
            day = (today - timedelta(days=back)).isoformat()
            plans[day] = DailyPlan(date=day, persona_id="p", theme="", mood="", outfit=None, timeline=())
        plans["other"] = DailyPlan(date="2026-11-23", persona_id="q", theme="", mood="", outfit=None, timeline=())
        plugin.storage = SimpleNamespace(plans=plans)
        history = plugin._life_history_plans(plans[today.isoformat()])
        self.assertEqual(len(history), 14)
        self.assertEqual(history[0].date, "2026-11-10")
        self.assertEqual(history[-1].date, "2026-11-23")
        self.assertTrue(all(plan.persona_id == "p" for plan in history))

    def test_a_gap_does_not_pull_in_older_plans(self):
        plugin = LifeContextMixin()
        plans = {d: DailyPlan(date=d, persona_id="p", theme="", mood="", outfit=None, timeline=())
                 for d in ("2026-10-01", "2026-11-20", "2026-11-24")}
        plugin.storage = SimpleNamespace(plans=plans)
        self.assertEqual([p.date for p in plugin._life_history_plans(plans["2026-11-24"])], ["2026-11-20"])


# ---------------------------------------------------------------- context-injection#2/#3/#7


def history(*pairs):
    messages = []
    for user, assistant in pairs:
        messages += [{"role": "user", "content": user}, {"role": "assistant", "content": assistant}]
    return messages


class Digest(Tmp):
    def setUp(self):
        super().setUp()
        self.calls = []
        self.reply = "他明天下午要面试\n约了周末去爬山"

    async def complete(self, prompt, session_id):
        self.calls.append((prompt, session_id))
        return self.reply

    def run_digest(self, messages, day):
        return asyncio.run(chat_digest.digest(self.dir, UMO, messages, self.complete, day))

    def test_second_run_same_day_keeps_digest_and_skips_model(self):
        first = history(("明天面试", "加油！"), ("周末爬山吗", "好呀"))
        self.run_digest(first, date(2026, 11, 23))
        more = first + history(("午饭吃面", "好吃吗"), ("还行", "嗯"))
        self.reply = "聊了午饭吃面"
        self.assertEqual(self.run_digest(more, date(2026, 11, 23)), [])  # plugin reload on 11-24
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(chat_digest.days(self.dir, UMO)["2026-11-23"], ["他明天下午要面试", "约了周末去爬山"])
        self.run_digest(more, date(2026, 11, 24))
        self.assertEqual(len(self.calls), 2)
        self.assertIn("午饭吃面", self.calls[1][0])
        self.assertNotIn("明天面试", self.calls[1][0])

    def test_nothing_reply_still_counts_as_done(self):
        self.reply = "无"
        first = history(("在吗", "在"), ("没事", "嗯"))
        self.run_digest(first, date(2026, 11, 23))
        self.run_digest(first + history(("吃了吗", "吃了"), ("好", "嗯")), date(2026, 11, 23))
        self.assertEqual(len(self.calls), 1)

    def test_repeated_last_message_does_not_skip_a_day(self):
        first = history(("明天面试", "加油！"), ("晚安", "晚安～"))
        self.run_digest(first, date(2026, 11, 10))
        second = first + history(("今天升职了", "太棒了"), ("请你吃饭", "好呀"), ("晚安", "晚安～"))
        self.run_digest(second, date(2026, 11, 11))
        self.assertEqual(len(self.calls), 2)
        self.assertIn("今天升职了", self.calls[1][0])
        self.assertNotIn("明天面试", self.calls[1][0])

    def test_repeat_mid_day_keeps_the_earlier_messages(self):
        first = history(("明天面试", "加油！"), ("周末去吗", "好呀"))
        self.run_digest(first, date(2026, 11, 10))
        second = first + history(("今天升职了", "好呀"), ("请你吃饭", "真的吗"), ("周六见", "嗯嗯"))
        self.run_digest(second, date(2026, 11, 11))
        self.assertIn("今天升职了", self.calls[1][0])

    def test_truncated_history_still_finds_the_resume_point(self):
        first = history(("明天面试", "加油！"), ("晚安", "晚安～"))
        self.run_digest(first, date(2026, 11, 10))
        later = (first + history(("今天升职了", "太棒了"), ("晚安", "晚安～")))[1:]  # front trimmed
        self.run_digest(later, date(2026, 11, 11))
        self.assertIn("今天升职了", self.calls[1][0])

    def test_nothing_variants_are_dropped(self):
        for reply in ("无。", "「无」", "没有。", "没有值得记的", "1. 无。"):
            with self.subTest(reply=reply):
                self.assertEqual(chat_digest.parse(reply), [])
        self.assertEqual(chat_digest.parse("聊了面试。"), ["聊了面试。"])

    def test_note_has_no_doubled_full_stops(self):
        chat_digest.store(self.dir, UMO, date(2026, 11, 22), ["聊了他面试的事。", "周末想去爬山"], None)
        note = chat_digest.chat_note(self.dir, UMO, date(2026, 11, 23))
        self.assertNotIn("。。", note)
        self.assertNotIn("。，", note)
        self.assertIn("聊了他面试的事，周末想去爬山。", note)


# ---------------------------------------------------------------- context-injection#4


class SnapshotOutfit(unittest.TestCase):
    def test_snapshot_appearance_uses_todays_outfit(self):
        plan = DailyPlan.from_dict({
            "date": "2026-11-24", "persona_id": "p", "theme": "", "mood": "",
            "outfit": outfit_payload("清爽学院风"),
            "timeline": [
                {"id": "a", "start": "00:00", "end": "09:00", "activity": "睡觉", "state": "sleep", "availability": "blocked"},
                {"id": "b", "start": "09:00", "end": "12:00", "activity": "看书", "location": "客厅"},
                {"id": "c", "start": "12:00", "end": "24:00", "activity": "午后安排"},
            ],
        })
        snapshot = build_state_snapshot(plan, datetime(2026, 11, 24, 10, 0))
        appearance = snapshot["appearance"]
        self.assertIn("清爽学院风", appearance.get("day_outfit", "") + appearance.get("description", ""))
        self.assertIn("白色短袖衬衫", appearance["description"])


# ---------------------------------------------------------------- context-injection#5


class PaintFacts(unittest.TestCase):
    def test_digital_paint_style_is_still_digital(self):
        for activity in ("在书房用数位屏画水彩风插画", "用iPad画油画风头像", "板绘练习：厚涂丙烯质感"):
            with self.subTest(activity=activity):
                note = activity_facts.chat_note(SimpleNamespace(activity=activity))
                self.assertIn("不用等干", note)
                self.assertNotIn("真颜料", note)
        self.assertIn("要等干", activity_facts.chat_note(SimpleNamespace(activity="在阳台画水彩")))


# ---------------------------------------------------------------- context-injection#6


class ShareTexts(unittest.TestCase):
    def test_old_xiaohongshu_share(self):
        text = "有没有人懂这种快乐 发布了一篇小红书笔记，快来看吧！ 😆 abcd 😆 http://xhslink.com/a/abcd，复制本条信息，打开【小红书】App查看精彩内容！"
        self.assertEqual(shared_link(text)["title"], "有没有人懂这种快乐")
        self.assertNotIn("「小红书」", link_note(text))

    def test_taobao_share(self):
        text = "【淘宝】https://m.tb.cn/h.abc?tk=x 「冬季加厚珊瑚绒睡衣」点击链接直接打开"
        self.assertEqual(shared_link(text)["title"], "冬季加厚珊瑚绒睡衣")

    def test_new_xiaohongshu_card(self):
        link = shared_link("【有没有人懂这种快乐 - 小鹿 | 小红书 - 你的生活指南】 https://www.xiaohongshu.com/discovery/item/1")
        self.assertNotIn("生活指南", link["by"])
        self.assertTrue(link["title"].startswith("有没有人懂这种快乐"))

    def test_bilibili_card_unchanged(self):
        link = shared_link("【20mm反坦克步枪VS龙卷风避难所，能挡住吗？ | Kentucky Ballistics-哔哩哔哩】 https://b23.tv/FsFIc1w")
        self.assertEqual((link["title"], link["by"]), ("20mm反坦克步枪VS龙卷风避难所，能挡住吗？", "Kentucky Ballistics"))


# ---------------------------------------------------------------- context-injection#8/#9


def stage(stage_id, name, start, end, **extra):
    return validate_stage({"id": stage_id, "name": name, "kind": "academic", "start_date": start, "end_date": end,
                           "priority": 50, **extra}, "p")


class NoActiveStage(unittest.TestCase):
    def sections(self, *stages, target=date(2026, 11, 24)):
        store = LongTermTimelineStore(Path("unused"))
        store.stages = list(stages)
        return "".join(SmartContextInjector({})._long_term_sections(store, "p", target))

    def test_future_stage_is_not_described_as_ended(self):
        text = self.sections(stage("w", "寒假", "2027-01-10", "2027-02-20"))
        self.assertNotIn("已在 2027-02-20 结束", text)
        self.assertIn("寒假", text)
        self.assertIn("2027-01-10", text)

    def test_gap_between_stages(self):
        text = self.sections(stage("a", "秋季学期", "2026-09-01", "2026-11-20"), stage("b", "实习", "2026-12-01", "2027-03-01"))
        self.assertIn("「秋季学期」已在 2026-11-20 结束", text)
        self.assertIn("「实习」2026-12-01 才开始", text)
        self.assertNotIn("2027-03-01 结束", text)

    def test_only_past_stage_keeps_old_wording(self):
        text = self.sections(stage("a", "秋季学期", "2026-09-01", "2026-11-20"))
        self.assertIn("已在 2026-11-20 结束", text)
        self.assertIn("新的阶段还在安排中", text)

    def test_clashing_fixed_events_do_not_raise(self):
        store = LongTermTimelineStore(Path("unused"))
        store.expand_day = lambda persona_id, target: (_ for _ in ()).throw(ValueError("固定事件时间撞了"))
        lines = SmartContextInjector({})._long_term_sections(store, "p", date(2026, 11, 24))
        self.assertEqual(len(lines), 1)


# ---------------------------------------------------------------- followups-owner#1/#4/#6/#10


class FollowupDates(Tmp):
    def test_last_week_is_in_the_past(self):
        for text in ("上周三面试挂了", "上周末面试没过", "上个星期五考试考完了", "上礼拜二体检结果出来了", "上个周三面试挂了"):
            with self.subTest(text=text):
                self.assertEqual(followups.extract(text, TUESDAY), [])
        self.assertEqual(followups._event_day("下个周三面试", date(2026, 11, 24)), date(2026, 12, 2))

    def test_past_mention_keeps_the_real_pending_item(self):
        followups.note_message(self.dir, UMO, "下周五下午3点面试", TUESDAY)
        followups.note_message(self.dir, UMO, "上周三那个面试挂了", TUESDAY)
        self.assertEqual([item["day"] for item in followups.pending(self.dir, UMO, TUESDAY)], ["2026-12-04"])

    def test_unrelated_negation_keeps_the_health_followup(self):
        for text in ("我发烧了，没有力气", "感冒了，今天没有去上班", "发烧了，不是很严重", "头疼，作业还没写好了"):
            with self.subTest(text=text):
                self.assertEqual([item["topic"] for item in followups.extract(text, TUESDAY)], ["身体"])
        for text in ("已经不发烧了，好多了", "感冒好多了", "没有发烧，就是累", "发烧了，现在好多了"):
            with self.subTest(text=text):
                self.assertEqual(followups.extract(text, TUESDAY), [])

    def test_explicit_month(self):
        def day_of(text):
            return [item["day"] for item in followups.extract(text, TUESDAY)]

        self.assertEqual(day_of("1月20号考试"), ["2027-01-20"])
        self.assertEqual(day_of("下个月25号面试"), ["2026-12-25"])
        self.assertEqual(day_of("12月30日答辩"), ["2026-12-30"])
        self.assertEqual(day_of("2月30号考试"), [])
        self.assertEqual(day_of("15号答辩"), ["2026-12-15"])
        self.assertEqual(day_of("26号面试"), ["2026-11-26"])

    def test_midnight_hours(self):
        self.assertEqual(followups._event_hour("今晚12点的航班"), 24.0)
        self.assertEqual(followups._event_hour("中午1点面试"), 13.0)
        self.assertEqual(followups._event_hour("晚上11点"), 23.0)
        flight = followups.extract("今晚12点的航班", TUESDAY.replace(hour=9))
        self.assertEqual(flight[0]["due"], datetime(2026, 11, 25, 2, 0, tzinfo=TZ))


# ---------------------------------------------------------------- followups-owner#2/#3


def said(text):
    return [item["text"] for item in owner_profile.extract(text)]


class OwnerPreferences(Tmp):
    def test_venting_is_not_a_preference(self):
        for text in ("我烦死了，加班到现在", "我烦透了", "我讨厌死了", "我烦躁", "我烦得要命", "我怕死了"):
            with self.subTest(text=text):
                self.assertEqual(said(text), [])
        self.assertEqual(said("我超烦加班"), ["不喜欢加班"])
        self.assertEqual(said("我怕热"), ["怕热"])
        self.assertEqual(said("我喜欢爆米花"), ["喜欢爆米花"])
        owner_profile.note_message(self.dir, "我烦死了", TUESDAY)
        self.assertEqual(owner_profile.chat_note(self.dir), "")

    def test_agreeing_with_a_like_keeps_it(self):
        for first, second, thing in (("我最爱喝奶茶", "我也喝奶茶", "奶茶"), ("我喜欢吃火锅", "我能吃火锅了", "火锅"),
                                     ("我爱吃辣", "我可以吃辣", "辣")):
            with self.subTest(second=second):
                owner_profile.note_message(self.dir, first, TUESDAY)
                owner_profile.note_message(self.dir, second, TUESDAY)
                kinds = {item["object"]: item["kind"] for item in owner_profile.items(self.dir)}
                self.assertEqual(kinds.get(thing), "like")

    def test_correction_still_takes_back_avoid(self):
        owner_profile.note_message(self.dir, "我不吃香菜", TUESDAY)
        owner_profile.note_message(self.dir, "我现在也能吃香菜了", TUESDAY)
        self.assertEqual(owner_profile.items(self.dir), [])


# ---------------------------------------------------------------- followups-owner#5/#6/#12, x-time#5

WEDNESDAY = datetime(2026, 11, 25, 12, 0)


class OwnerRoutines(Tmp):
    def test_repeated_weekday_prefix(self):
        commute = owner_routines.extract("我每周一到周五早上8点通勤")[0]
        self.assertEqual((commute["days"], commute["start"], commute["what"]), ([0, 1, 2, 3, 4], 8.0, "通勤"))
        ball = owner_routines.extract("我每周一和周三晚上打球")[0]
        self.assertEqual((ball["days"], ball["what"]), ([0, 2], "打球"))
        piano = owner_routines.extract("我每周六、周日上午学琴")[0]
        self.assertEqual((piano["days"], piano["start"]), ([5, 6], 9.0))
        self.assertEqual(owner_routines.extract("我每个星期一到星期五上午上课")[0]["days"], [0, 1, 2, 3, 4])
        self.assertEqual(owner_routines.extract("我每周二和四晚上打球")[0]["days"], [1, 3])

    def test_night_hours(self):
        self.assertEqual(owner_routines.extract("我每天夜里1点睡觉")[0]["start"], 1.0)
        self.assertEqual(owner_routines.extract("我每天晚上12点睡觉")[0]["start"], 0.0)
        self.assertEqual(owner_routines.extract("我每天晚上11点睡觉")[0]["start"], 23.0)
        shift = owner_routines.extract("我每周三夜里2点下班")[0]
        self.assertEqual((shift["days"], shift["start"]), ([3], 2.0))  # early Thursday
        owner_routines.note_message(self.dir, "我每天夜里1点睡觉", WEDNESDAY)
        self.assertIsNone(owner_routines.busy_with(self.dir, WEDNESDAY.replace(hour=13, minute=30)))
        self.assertIsNotNone(owner_routines.busy_with(self.dir, WEDNESDAY.replace(hour=1, minute=30)))

    def test_routine_past_midnight(self):
        owner_routines.note_message(self.dir, "我每周三晚上11点打球", WEDNESDAY)
        thursday = WEDNESDAY + timedelta(days=1)
        self.assertEqual(owner_routines.busy_with(self.dir, thursday.replace(hour=0, minute=30))["what"], "打球")
        self.assertIn("这会儿他应该在打球", owner_routines.chat_note(self.dir, thursday.replace(hour=0, minute=30)))
        self.assertIsNotNone(owner_routines.just_finished(self.dir, thursday.replace(hour=1, minute=30)))
        self.assertIsNone(owner_routines.just_finished(self.dir, thursday.replace(hour=4, minute=30)))
        self.assertIsNone(owner_routines.busy_with(self.dir, (WEDNESDAY - timedelta(days=1)).replace(hour=0, minute=30)))

    def test_default_night_slot_is_asked_after_midnight(self):
        owner_routines.note_message(self.dir, "我每周三夜里打球", WEDNESDAY)
        self.assertIsNotNone(owner_routines.just_finished(self.dir, (WEDNESDAY + timedelta(days=1)).replace(hour=1)))

    def test_daily_late_routine(self):
        owner_routines.note_message(self.dir, "我每天晚上10点打游戏", WEDNESDAY)
        self.assertIsNotNone(owner_routines.busy_with(self.dir, WEDNESDAY.replace(hour=23, minute=30)))
        self.assertIsNotNone(owner_routines.just_finished(self.dir, (WEDNESDAY + timedelta(days=1)).replace(hour=0, minute=30)))


# ---------------------------------------------------------------- followups-owner#7


class HerAilments(Tmp):
    def test_unrelated_better_does_not_clear(self):
        self.assertEqual(her_ailments.found_in("胃疼，回头好了告诉你"), {"胃": "胃疼，回头好了告诉你"})
        self.assertEqual(her_ailments.found_in("胃疼好多了"), {"胃": ""})
        self.assertEqual(her_ailments.found_in("头不疼了，睡一觉就好"), {"头": ""})
        self.assertEqual(her_ailments.found_in("你胃疼就别吃辣的"), {})
        found = her_ailments.found_in("头还疼，胃好多了")
        self.assertEqual(found.get("胃"), "")
        self.assertTrue(found.get("头"))

    def test_a_meal_being_ready_keeps_the_complaint(self):
        day = date(2026, 11, 24)
        her_ailments.note(self.dir, "p", "胃疼得厉害", day)
        her_ailments.note(self.dir, "p", "胃难受，饭做好了", day, renew=False)
        self.assertEqual([entry["kind"] for entry in her_ailments.active(self.dir, "p", day)], ["胃"])


# ---------------------------------------------------------------- followups-owner#8


class HerFeelings(Tmp):
    def test_reconciling_or_quiet_please_is_not_harsh(self):
        for text in ("宝宝我们别吵架了好不好", "我先睡了，你别吵醒我", "小声点别吵到邻居", "我们别吵了好吗"):
            with self.subTest(text=text):
                self.assertEqual(her_feelings.note_message(self.dir, UMO, text, TUESDAY), "")
                self.assertFalse(her_feelings.is_hurt(self.dir, UMO, TUESDAY))
        self.assertEqual(her_feelings.note_message(self.dir, "qq:FriendMessage:2", "别吵了", TUESDAY), "hurt")


# ---------------------------------------------------------------- followups-owner#9


class OwnerMood(unittest.TestCase):
    def test_about_her_is_not_his_mood(self):
        for text in ("你今天累了吧，早点休息", "你别哭了", "宝宝你别难过", "我看你好累", "你是不是好累呀"):
            with self.subTest(text=text):
                self.assertIsNone(owner_mood.detect(text))
        self.assertEqual(owner_mood.detect("你知道吗我今天好累"), ("tired", "你知道吗我今天好累"))
        self.assertEqual(owner_mood.detect("你烦死我了")[0], "stressed")
        self.assertEqual(owner_mood.detect("今天好累")[0], "tired")


# ---------------------------------------------------------------- x-time#1


class OwnerRhythm(Tmp):
    START = datetime(2026, 11, 1)

    def test_short_evening_session_is_not_a_night(self):
        for offset in range(7):
            day = self.START + timedelta(days=offset)
            for minute in (0, 20, 40):
                owner_rhythm.record(self.dir, UMO, day.replace(hour=21, minute=minute))
        day = self.START + timedelta(days=7)
        for hour in (9, 13, 18):
            self.assertFalse(owner_rhythm.usually_asleep(self.dir, UMO, day.replace(hour=hour)))
        self.assertIsNone(owner_rhythm.morning_time(self.dir, UMO, day.replace(hour=6)))

    def test_single_morning_message_caps_the_night(self):
        for offset in range(7):
            owner_rhythm.record(self.dir, UMO, (self.START + timedelta(days=offset)).replace(hour=8, minute=10))
        day = self.START + timedelta(days=7)
        self.assertFalse(owner_rhythm.usually_asleep(self.dir, UMO, day.replace(hour=15)))
        self.assertTrue(owner_rhythm.usually_asleep(self.dir, UMO, day.replace(hour=3)))
        asleep_hours = sum(owner_rhythm.usually_asleep(self.dir, UMO, day.replace(hour=h)) for h in range(24))
        self.assertLessEqual(asleep_hours, 10)
        self.assertEqual(owner_rhythm.morning_time(self.dir, UMO, day.replace(hour=6)), day.replace(hour=8, minute=25))


if __name__ == "__main__":
    unittest.main()
