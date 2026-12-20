"""Out with the owner (2026-12-18): no texting him from the next seat, and her own messages last the day."""

import json
import random
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

from astrbot_plugin_simlife_world.core import affection, food, garage, life_memory, schedule_edit, together
from astrbot_plugin_simlife_world.core.models import DailyPlan
from astrbot_plugin_simlife_world.core.proactive import SAVING, ProactivePolicy, paced_allowance

from tests.fixtures import outfit_payload
from tests.test_audit2_proactive import attempt_host
from tests.test_proactive_concurrency import FRIEND, NOW, PERSONA

TZ = ZoneInfo("Asia/Shanghai")


def day(*rows, when="2026-12-18"):
    """A plan from ``(start, end, activity, location, state)`` rows."""
    return DailyPlan.from_dict({
        "date": when, "persona_id": "alice", "theme": "日常", "mood": "平静", "outfit": outfit_payload(),
        "timeline": [
            {"id": f"t{index}", "start": start, "end": end, "activity": activity, "location": location,
             "state": state, "availability": "normal"}
            for index, (start, end, activity, location, state) in enumerate(rows)
        ],
        "budget_bonus": {"private": 0, "group": 0},
    })


def block(activity, location="商场", state="available"):
    return {"activity": activity, "location": location, "state": state}


class BesideHim(unittest.TestCase):
    def test_the_lines_the_panel_writes_count(self):
        for activity in (
            "主人开车载她去商场", "和主人在商场逛了几家店，试了两件外套", "主人开车载她从商场回家", "载他去海边",
            "和主人一起在老街慢慢逛", "陪主人去医院复查", "主人陪她在江边散步", "主人带她去吃火锅",
        ):
            with self.subTest(activity=activity):
                self.assertTrue(together.with_owner(block(activity)))

    def test_thinking_of_him_is_not_being_with_him(self):
        for activity in (
            "窝在沙发上给主人发消息", "和主人视频了一会儿", "在玄关等主人来接", "在书店的推荐台前翻新书",
            "自己开车去书店", "在商场逛了几家店", "和老朋友一起吃火锅", "翻出手机给老朋友回了消息", "",
        ):
            with self.subTest(activity=activity):
                self.assertFalse(together.with_owner(block(activity)))
        self.assertFalse(together.with_owner(None))

    def test_the_chat_is_told_he_is_right_there(self):
        note = together.chat_note(block("和主人在商场逛了几家店"))
        self.assertIn("和主人在商场", note)
        self.assertIn("就在你身边", note)
        self.assertIn("别问他在哪", note)
        car = together.chat_note(block("主人开车载她去商场", "路上", "transit"))
        self.assertIn("在车上", car)
        self.assertIn("坐在你旁边", car)
        self.assertEqual(together.chat_note(block("在书店翻新书", "书店")), "")


class WhatSheCallsHim(unittest.TestCase):
    """The schedule model writes him the way the persona does: 「和老大在书店挑手账本」."""

    def test_the_address_set_for_the_persona_counts(self):
        line = block("和老大在书店挑了本新的手账本", "书店")
        self.assertFalse(together.with_owner(line))
        self.assertTrue(together.with_owner(line, ("老大",)))
        self.assertIn("【你们现在在一起】", together.chat_note(line, ("老大",)))
        self.assertFalse(together.with_owner(block("给老大发了条消息", "客厅"), ("老大",)))

    def test_it_is_read_from_her_own_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(together.names(Path(tmp), "p"), ())
            affection.set_nickname(Path(tmp), "p", "老大")
            self.assertEqual(together.names(Path(tmp), "p"), ("老大",))
            affection.set_nickname(Path(tmp), "p", "主人")
            self.assertEqual(together.names(Path(tmp), "p"), ())
        self.assertEqual(together.names(None, "p"), ())


class BackHome(unittest.IsolatedAsyncioTestCase):
    """After the outing it is a memory of two people, not news for him."""

    def plan(self):
        return day(
            ("00:00", "09:00", "睡觉", "卧室", "sleep"), ("09:00", "13:00", "在家休息", "客厅", "available"),
            ("13:00", "13:30", "主人开车载她去商场", "路上", "transit"),
            ("13:30", "15:30", "和主人在商场逛了几家店，试了两件外套", "商场", "available"),
            ("15:30", "16:00", "主人开车载她从商场回家", "路上", "transit"), ("16:00", "24:00", "在家休息", "客厅", "available"),
            when=NOW.date().isoformat(),
        )

    def at(self, clock):
        hour, minute = clock.split(":")
        return datetime(2026, 12, 18, int(hour), int(minute), tzinfo=TZ)

    def test_only_once_it_is_over(self):
        timeline = self.plan().timeline
        self.assertEqual(together.shared_today(timeline, self.at("12:00")), "")
        self.assertEqual(together.shared_today(timeline, self.at("14:00")), "")
        self.assertEqual(together.shared_today(timeline, self.at("15:45")), "")  # still in his car
        note = together.shared_today(timeline, self.at("16:30"))
        self.assertIn("13:30–15:30 和主人在商场逛了几家店", note)
        self.assertNotIn("开车载她", note)
        self.assertIn("他全程都在你旁边", note)
        self.assertEqual(together.shared_today((), self.at("16:30")), "")

    async def test_her_next_message_knows_he_was_there(self):
        plugin = attempt_host(AsyncMock(return_value=False))  # NOW is 16:00: just back
        await plugin._attempt_unsolicited(FRIEND, PERSONA, self.plan(), "忽然想说点什么", "decision")
        intent = plugin._deliver.await_args.args[3]
        self.assertTrue(intent.startswith("忽然想说点什么"))
        self.assertIn("【今天你们一起做过的事】", intent)
        plugin = attempt_host(AsyncMock(return_value=False))
        plugin.config["delivery_settings"]["together_enable"] = False
        await plugin._attempt_unsolicited(FRIEND, PERSONA, self.plan(), "忽然想说点什么", "decision")
        self.assertEqual(plugin._deliver.await_args.args[3], "忽然想说点什么")


class TextPartStub(SimpleNamespace):
    def mark_as_temp(self):
        return self


class HeIsRightThere(unittest.IsolatedAsyncioTestCase):
    async def parts(self, umo, activity="和主人在商场逛了几家店", config=None, earlier="在家休息"):
        from unittest.mock import Mock, patch

        from astrbot_plugin_simlife_world.core.mixins.hooks import HooksMixin

        plugin = HooksMixin()
        if config is not None:
            plugin.config = config
        plugin.data_dir = plugin.long_term = None
        plugin._now = lambda: datetime(2026, 12, 18, 14, 0)
        plan = day(("00:00", "13:00", earlier, "商场", "available"), ("13:00", "24:00", activity, "商场", "available"))
        plugin._ensure_plan_for_umo = AsyncMock(return_value=(SimpleNamespace(id="alice"), plan))
        plugin._life_memory_context = Mock(return_value="")
        plugin._furniture_activity_context = Mock(return_value=({}, ""))
        plugin._life_needs = Mock(return_value={})
        plugin._life_history_plans = Mock(return_value=[])
        plugin.smart_context_injector = SimpleNamespace(enabled=True, build_details=Mock(return_value=("", (), 1600)))
        req = SimpleNamespace(extra_user_content_parts=[])
        event = SimpleNamespace(unified_msg_origin=umo, get_message_str=lambda: "这件好看吗")
        with patch("astrbot_plugin_simlife_world.core.mixins.hooks.TextPart", TextPartStub):
            await plugin._inject_plan_context(event, req)
        return [part.text for part in req.extra_user_content_parts]

    async def test_a_private_message_during_the_outing_gets_the_note(self):
        texts = await self.parts(FRIEND)
        self.assertEqual(len(texts), 1)
        self.assertIn("【你们现在在一起】", texts[0])
        self.assertIn("和主人在商场", texts[0])

    async def test_later_the_same_day_it_is_a_shared_memory(self):
        texts = await self.parts(FRIEND, activity="在家休息", earlier="和主人在商场逛了几家店")
        self.assertEqual(len(texts), 1)
        self.assertIn("【今天你们一起做过的事】", texts[0])
        self.assertIn("和主人在商场逛了几家店", texts[0])

    async def test_not_in_groups_not_when_alone_not_when_switched_off(self):
        self.assertEqual(await self.parts("aiocqhttp:GroupMessage:42"), [])
        self.assertEqual(await self.parts(FRIEND, activity="在商场逛了几家店"), [])
        self.assertEqual(await self.parts(FRIEND, config={"delivery_settings": {"together_enable": False}}), [])


class WhatTheyDoThere(unittest.TestCase):
    def test_every_destination_has_something_to_do(self):
        for destination in garage.DESTINATIONS:
            with self.subTest(destination=destination):
                line = together.outing(destination, "2026-12-18")
                self.assertTrue(line.startswith(f"和主人在{destination}"))
                self.assertGreater(len(line), len(f"和主人在{destination}玩"))
                self.assertTrue(together.with_owner(block(line, destination)))
                alone = together.outing(destination, "2026-12-18", owner=False)
                self.assertTrue(alone.startswith(f"在{destination}"))
                self.assertFalse(together.with_owner(block(alone, destination)))

    def test_same_day_same_line_and_days_differ(self):
        self.assertEqual(together.outing("商场", "2026-12-18"), together.outing("商场", "2026-12-18"))
        lines = {together.outing("商场", f"2026-12-{number:02d}") for number in range(1, 29)}
        self.assertEqual(len(lines), len(together.OUTINGS["商场"]))
        self.assertEqual(together.outing("月球", "2026-12-18"), "和主人在月球玩")

    def test_no_meal_or_purchase_is_made_up(self):
        # meals and shopping are read back from the timeline: 「吃」「买」 would be charged and remembered
        for destination, options in together.OUTINGS.items():
            for line in options:
                with self.subTest(line=line):
                    self.assertNotIn("买", line)
                    if destination != "食堂":
                        self.assertNotIn("吃", line)

    def test_a_drive_out_says_what_they_did(self):
        plan = day(("00:00", "09:00", "睡觉", "卧室", "sleep"), ("09:00", "24:00", "在家休息", "客厅", "available"))
        leave = datetime(2026, 12, 18, 13, 0, tzinfo=TZ)
        legs = [item for item in schedule_edit.insert_drive_outing(plan, leave, "商场").timeline if "商场" in item.activity]
        self.assertEqual([item.activity for item in legs], [
            "主人开车载她去商场", together.outing("商场", "2026-12-18"), "主人开车载她从商场回家",
        ])
        self.assertTrue(all(together.with_owner(item) for item in legs))
        alone = [item for item in schedule_edit.insert_drive_outing(plan, leave, "商场", driver="self").timeline if "商场" in item.activity]
        self.assertFalse(any(together.with_owner(item) for item in alone))


class NoTextingFromTheNextSeat(unittest.IsolatedAsyncioTestCase):
    def plan(self):
        clock = NOW.strftime("%H:%M")
        return day(
            ("00:00", "09:00", "睡觉", "卧室", "sleep"), ("09:00", clock, "在家休息", "客厅", "available"),
            (clock, "23:00", "和主人在商场逛了几家店", "商场", "available"), ("23:00", "24:00", "睡觉", "卧室", "sleep"),
            when=NOW.date().isoformat(),
        )

    async def test_no_message_of_her_own_while_they_are_out(self):
        for trigger in ("decision", "idle", "window", "morning"):
            with self.subTest(trigger=trigger):
                plugin = attempt_host(AsyncMock(return_value=True))
                self.assertEqual(await plugin._attempt_unsolicited(FRIEND, PERSONA, self.plan(), "intent", trigger),
                                 (False, together.REFUSAL))
                plugin._deliver.assert_not_awaited()
                plugin.policy.evaluate.assert_not_called()

    async def test_groups_and_the_switch(self):
        group = "aiocqhttp:GroupMessage:42"
        plugin = attempt_host(AsyncMock(return_value=False))
        plugin._group_chimes_only = lambda _umo: False
        sent, reason = await plugin._attempt_unsolicited(group, PERSONA, self.plan(), "intent", "decision")
        self.assertNotEqual(reason, together.REFUSAL)
        plugin = attempt_host(AsyncMock(return_value=False))
        plugin.config["delivery_settings"]["together_enable"] = False
        sent, reason = await plugin._attempt_unsolicited(FRIEND, PERSONA, self.plan(), "intent", "decision")
        self.assertEqual((sent, reason), (False, "decided to stay quiet"))


class LastingTheDay(unittest.TestCase):
    def setUp(self):
        self.config = {
            "friend_settings": {"enable": True, "session_list": [FRIEND], "daily_budget_min": 5, "daily_budget_max": 5,
                                "daily_hard_max": 5, "cooldown_minutes": 0},
            "group_settings": {"enable": False, "session_list": []},
            "delivery_settings": {"max_unanswered": 3, "proactive_min_gap_minutes": 20, "decision_cooldown_minutes": 15,
                                  "availability_probabilities": {"normal": 1.0}},
        }
        self.policy = ProactivePolicy(self.config, SimpleNamespace(sessions={}), TZ)
        self.plan = day(("00:00", "24:00", "在家休息", "客厅", "available"))

    def at(self, clock):
        hour, minute = clock.split(":")
        return datetime(2026, 12, 18, int(hour), int(minute), tzinfo=TZ)

    def verdict(self, clock, sent, trigger="decision", **kwargs):
        now = self.at(clock)
        state = self.policy.ensure_state(FRIEND, "alice", self.plan, now)
        state.sent_count, state.unanswered_count = sent, 0
        state.last_proactive_at = (now - timedelta(hours=1)).isoformat() if sent else ""
        state.last_user_message_at = (now - timedelta(minutes=30)).isoformat()
        return self.policy.evaluate(umo=FRIEND, state=state, current_item=self.plan.timeline[0], now=now, trigger=trigger, **kwargs)

    def test_allowance_grows_through_the_day(self):
        allowed = [paced_allowance(5, self.at(clock)) for clock in ("07:00", "11:52", "13:35", "13:40", "16:30", "19:15", "23:00")]
        self.assertEqual(allowed, [1, 2, 2, 3, 4, 5, 5])
        self.assertEqual(paced_allowance(0, self.at("12:00")), 1)
        self.assertEqual(paced_allowance(12, self.at("12:00")), 4)

    def test_five_messages_are_not_gone_by_half_past_one(self):
        # 12-18: 11:52, 12:15, 12:35, 12:55 and 13:35, then nothing for the rest of the day
        self.assertTrue(self.verdict("11:52", 0).allowed)
        self.assertTrue(self.verdict("12:15", 1).allowed)
        held = self.verdict("12:35", 2)
        self.assertEqual((held.allowed, held.reason), (False, SAVING))
        self.assertTrue(self.verdict("13:40", 2).allowed)
        self.assertEqual(self.verdict("13:40", 3).reason, SAVING)
        self.assertEqual(self.verdict("15:00", 2, trigger="idle").allowed, True)
        self.assertEqual(self.verdict("15:00", 3, trigger="idle").reason, SAVING)
        self.assertTrue(self.verdict("19:15", 4).allowed)
        self.assertEqual(self.verdict("21:00", 5).reason, "daily quota used up")

    def test_planned_moments_and_questions_are_not_held_back(self):
        self.assertTrue(self.verdict("12:35", 2, trigger="window", attempt_key="w").allowed)
        self.assertTrue(self.verdict("12:35", 2, trigger="morning").allowed)
        self.assertTrue(self.verdict("12:35", 2, followup=True).allowed)
        self.config["delivery_settings"]["pace_budget_enable"] = False
        self.assertTrue(self.verdict("12:35", 2).allowed)


class NotTheSameDinnerAgain(unittest.TestCase):
    """鱼头豆腐汤 on 12-12, 12-16 and 12-18: the only dish the fridge allowed, so it kept coming back."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.system = food.FoodSystem(Path(tmp.name), Path(food.__file__).with_name("food_catalog.json"))
        self.fish = {"name": "鱼头豆腐汤", "ingredients": ["鱼头", "豆腐", "姜"]}
        self.beef = {"name": "番茄炖牛腩", "ingredients": ["番茄", "牛腩", "土豆"]}
        self.rice = {"name": "腊肠煲仔饭", "ingredients": ["腊肠", "大米", "青菜", "鸡蛋"]}
        self.inventory = {name: {"name": name, "quantity": 5} for name in ("豆腐", "姜", "大米")}

    def pick(self, recent, seed=0, dishes=None, alternatives=2):
        return self.system._pick_dish(
            dishes or [self.fish, self.beef, self.rice], self.inventory, set(recent), food.DietRules(), {},
            random.Random(seed), set(), set(), 1, alternatives, date(2026, 12, 18),
        )

    def test_a_dish_she_just_had_gives_way_to_one_that_needs_shopping(self):
        for seed in range(12):
            with self.subTest(seed=seed):
                self.assertEqual(self.pick(set(), seed)[0]["name"], "鱼头豆腐汤")  # one thing missing: the easy choice
                picked, others = self.pick({"鱼头豆腐汤"}, seed)
                self.assertIn(picked["name"], ("番茄炖牛腩", "腊肠煲仔饭"))
                self.assertEqual(others[-1]["name"], "鱼头豆腐汤")  # still there, last

    def test_it_comes_back_only_when_nothing_else_can_be_made(self):
        picked, others = self.pick({"鱼头豆腐汤"}, dishes=[self.fish])
        self.assertEqual((picked["name"], others), ("鱼头豆腐汤", []))

    def test_the_schedule_model_is_told_what_she_just_had(self):
        text = self.system.format_day_prompt({"meals": [{"meal": "晚餐", "source": "simple"}], "recent": ["鱼头豆腐汤", "香菇豆腐煲"]}, {})
        self.assertIn("最近几天吃过：鱼头豆腐汤、香菇豆腐煲", text)
        self.assertNotIn("最近几天吃过", self.system.format_day_prompt({"meals": [{"meal": "晚餐", "source": "simple"}]}, {}))
        state = {"log": [{"date": "2026-12-16", "dish": "鱼头豆腐汤"}, {"date": "2026-12-10", "dish": "寿司拼盘"}]}
        self.assertEqual(food.recent_dishes(state, date(2026, 12, 18), 3), {"鱼头豆腐汤"})


class WhatHeDidInThePanel(unittest.TestCase):
    def test_his_words_are_remembered_as_a_sentence(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "interactions"
            folder.mkdir()
            (folder / "history.json").write_text(json.dumps({"items": [
                {"id": "it-1", "kind": "chat", "persona": "p", "item_name": "画作", "room": "画室", "action": "扶正", "at": "2026-12-17T19:38:58+08:00"},
                {"id": "it-2", "kind": "chat", "persona": "p", "item_name": "床", "action": "睡觉", "at": "2026-12-17T01:28:08+08:00"},
            ]}, ensure_ascii=False), encoding="utf-8")
            items = life_memory.sync_day(Path(tmp), "p", date(2026, 12, 17), SimpleNamespace(timeline=(), weather=None))
            texts = [item["text"] for item in items if item.get("kind") == "interaction"]
            self.assertIn("主人过来了，在画室的画作那儿，想扶正", texts)
            self.assertIn("主人过来了，在床那儿，想睡觉", texts)


if __name__ == "__main__":
    unittest.main()
