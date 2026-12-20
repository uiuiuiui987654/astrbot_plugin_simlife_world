"""Fixes from the December chat review (agent P): digest speakers, meals, money, memories, reply clean-up."""

import asyncio
import json
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from astrbot_plugin_simlife_world.core import (
    chat_digest,
    encounters,
    example_copy,
    followups,
    life_memory,
    money,
    on_this_day,
    outfit_answer,
    reply_rhythm,
    typing_style,
)
from astrbot_plugin_simlife_world.core.interaction import InteractionService, is_repetitive
from astrbot_plugin_simlife_world.core.models import TimelineItem, Weather

UMO = "qq:FriendMessage:1"
REMINDER = "<system_reminder>User ID: 1, Nickname: 猫\nCurrent datetime: 2026-12-11 11:09 (CST)</system_reminder>"


class Tmp(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()


# ------------------------------------------------------------------ chat digest: who did what


class DigestSpeakers(Tmp):
    HISTORY = [
        {"role": "user", "content": [
            {"type": "text", "text": "（你主动发起的消息）\n背景：突然想起一个月前的今天（11-10）自己的事：洗澡时突然想到一个不错的点子"},
            {"type": "text", "text": "<system_reminder>Current datetime: 2026-12-10 12:07</system_reminder>"},
        ]},
        {"role": "assistant", "content": "对了 一个月前的今天，洗澡洗到一半突然冒出个点子"},
        {"role": "user", "content": f"啥事情 {REMINDER}"},
        {"role": "assistant", "content": "就是昨天随口提的那个，我自己瞎琢磨的小事"},
        {"role": "user", "content": "（这条是你自己主动发的）\n起因：忽然想说点什么"},
        {"role": "assistant", "content": "车上晃了半天，肚子空得有点后悔没吃早饭"},
        {"role": "user", "content": "<delayed_user_messages>\n这些消息是你忙的时候陆续收到的（按时间先后）：\n"
                                    "[15:52:43] 用户：好问题\n[15:52:55] 用户：我手机上也有\n</delayed_user_messages> " + REMINDER},
        {"role": "assistant", "content": "那可巧了"},
        {"role": "user", "content": "（在观察窗里对你说）（你伸手牵住月月） <system_reminder>Current datetime: 2026-12-13 20:54</system_reminder>"},
        {"role": "assistant", "content": "手还挺热的"},
    ]

    def test_her_own_messages_are_hers_and_the_plugin_notes_are_nobodys(self):
        said = chat_digest.transcript(self.HISTORY)
        self.assertIn(("你（主动说起）", "对了 一个月前的今天，洗澡洗到一半突然冒出个点子"), said)
        self.assertIn(("你（主动说起）", "车上晃了半天，肚子空得有点后悔没吃早饭"), said)
        self.assertIn(("主人", "啥事情"), said)
        self.assertIn(("你", "就是昨天随口提的那个，我自己瞎琢磨的小事"), said)
        # the delayed batch is his two lines; the panel action is his hand, not hers
        self.assertIn(("主人", "好问题"), said)
        self.assertIn(("主人", "我手机上也有"), said)
        self.assertIn(("主人", "（在观察窗里）（主人伸手牵住月月）"), said)
        text = "\n".join(line for _, line in said)
        for leak in ("背景：", "起因：", "system_reminder", "delayed_user_messages", "主动发起"):
            self.assertNotIn(leak, text)

    def test_prompt_says_her_lines_are_written_as_me(self):
        calls = []

        async def complete(prompt, session_id):
            calls.append(prompt)
            return "我说想到个点子"

        asyncio.run(chat_digest.digest(self.dir, UMO, self.HISTORY, complete, date(2026, 12, 13)))
        prompt = calls[0]
        self.assertIn("你（主动说起）：车上晃了半天", prompt)
        self.assertNotIn("主人：（你主动发起的消息）", prompt)
        self.assertIn("写成「我……」，别写成「他」", prompt)
        # a vague callback ("有件事没说完") is not worth a line
        self.assertIn("说不出是什么的就不记", prompt)

    def test_plugin_notes_do_not_count_as_his_turns(self):
        calls = []

        async def complete(prompt, session_id):
            calls.append(prompt)
            return "无"

        only_her = [
            {"role": "user", "content": "（你主动发起的消息）\n背景：想说说今天"},
            {"role": "assistant", "content": "今天风好大"},
            {"role": "user", "content": "（这条是你自己主动发的）\n起因：忽然想说点什么"},
            {"role": "assistant", "content": "路上看到一只猫"},
        ]
        self.assertEqual(asyncio.run(chat_digest.digest(self.dir, UMO, only_her, complete, date(2026, 12, 13))), [])
        self.assertEqual(calls, [])

    def test_chat_note_says_who_we_and_he_are(self):
        chat_digest.store(self.dir, UMO, date(2026, 12, 11), ["我坐车去市区吃云吞面", "他手机上也有细纹"], None)
        note = chat_digest.chat_note(self.dir, UMO, date(2026, 12, 12))
        self.assertIn("「他」是主人，「我」是你自己", note)


# ------------------------------------------------------------------ meals cooked and eaten in one block


def plan_for(day, rows, low=12, high=18, condition="阴"):
    items = tuple(
        TimelineItem.from_dict({"id": f"t{i}", "start": s, "end": e, "activity": a, "location": loc, "state": "available",
                                "availability": "normal"})
        for i, (s, e, a, loc) in enumerate(rows)
    )
    weather = Weather.from_dict({"condition": condition, "temperature_low": low, "temperature_high": high})
    return SimpleNamespace(date=day.isoformat(), timeline=items, weather=weather, persona_id="p")


DEC11 = date(2026, 12, 11)


class HomeMeals(Tmp):
    def write_food(self, day, log, menu=None):
        (self.dir / "food_state.json").write_text(json.dumps({
            "log": [{"date": day.isoformat(), "persona_id": "p", **entry} for entry in log],
            "menus": {f"{day.isoformat()}::p": menu} if menu else {},
        }, ensure_ascii=False), encoding="utf-8")

    def meals(self, day, rows, hour=23):
        items = life_memory.sync_day(self.dir, "p", day, plan_for(day, rows), now=datetime.combine(day, datetime.min.time()).replace(hour=hour))
        return {item["key"]: item for item in items if item["kind"] == "meal"}

    def test_breakfast_cooked_and_eaten_in_one_block_is_remembered(self):
        # 12-11: she had oats at home, then said on the bus she regretted skipping breakfast
        self.write_food(DEC11, [{"meal": "早餐", "dish": "燕麦牛奶碗", "source": "home"}])
        rows = [("10:15", "10:50", "做燕麦牛奶碗（食材：燕麦、牛奶；做法：燕麦下锅用牛奶小火煮到软稠，盛进碗里），坐在早餐桌前热热地吃", "厨房")]
        meals = self.meals(DEC11, rows, hour=11)
        self.assertEqual(meals["meal:早餐"]["text"], "早餐吃了燕麦牛奶碗（在家做的）")
        self.assertEqual(meals["meal:早餐"]["completed_at"], "10:50")

    def test_drunk_and_slowly_eaten_forms(self):
        self.write_food(date(2026, 12, 7), [
            {"meal": "早餐", "dish": "南瓜小米粥", "source": "home"},
            {"meal": "午餐", "dish": "腊肠煲仔饭", "source": "home"},
        ])
        rows = [
            ("10:20", "10:55", "做南瓜小米粥（食材：南瓜、小米；做法：南瓜切小块，和小米一起下锅慢熬到软稠），端着在早餐桌前热热地喝完", "厨房"),
            ("12:30", "13:05", "做腊肠煲仔饭（食材：腊肠、大米、青菜；做法：腊肠切片和米一起下锅焖到收汁），盛出来慢慢吃", "厨房"),
        ]
        meals = self.meals(date(2026, 12, 7), rows)
        self.assertEqual(meals["meal:早餐"]["text"], "早餐吃了南瓜小米粥（在家做的）")
        self.assertEqual(meals["meal:午餐"]["completed_at"], "13:05")

    def test_cooking_only_or_eating_later_is_not_the_meal(self):
        self.write_food(DEC11, [{"meal": "晚餐", "dish": "香菇豆腐煲", "source": "home"}])
        only_cooking = [("16:00", "16:40", "做香菇豆腐煲（食材：香菇、豆腐；做法：小火煲到入味，配米饭吃）", "厨房")]
        self.assertNotIn("meal:晚餐", self.meals(DEC11, only_cooking))
        later = [("16:00", "16:40", "做香菇豆腐煲（食材：香菇、豆腐），留着晚上再吃", "厨房")]
        self.assertNotIn("meal:晚餐", self.meals(DEC11, later))

    def test_a_separate_eating_block_still_wins(self):
        self.write_food(DEC11, [{"meal": "晚餐", "dish": "香菇豆腐煲", "source": "home"}])
        rows = [
            ("16:00", "16:40", "做香菇豆腐煲（食材：香菇、豆腐），尝了一口咸淡", "厨房"),
            ("18:20", "18:50", "在餐厅慢慢吃完香菇豆腐煲，配了一小碗米饭", "餐厅"),
        ]
        self.assertEqual(self.meals(DEC11, rows)["meal:晚餐"]["completed_at"], "18:50")


# ------------------------------------------------------------------ a meal told before or while eating it


DEC14 = date(2026, 12, 14)


class MealToldEarly(Tmp):
    def setUp(self):
        super().setUp()
        (self.dir / "food_state.json").write_text(json.dumps({"log": [], "menus": {f"{DEC14.isoformat()}::p": {
            "meals": [{"meal": "早餐", "dish": "", "source": "simple"},
                      {"meal": "午餐", "dish": "番茄意面", "source": "out"},
                      {"meal": "晚餐", "dish": "腊肠炒饭配泡菜", "source": "home"}],
            "windows": {"早餐": "10:00-11:30", "午餐": "12:00-13:30", "晚餐": "17:30-19:30"},
        }}}, ensure_ascii=False), encoding="utf-8")

    def test_lunch_talked_about_before_it_is_eaten_counts_as_told(self):
        # 11:51 「等会儿准备去食堂吃碗番茄意面」; lunch is written to memory only at 12:50
        at = datetime(2026, 12, 14, 11, 51)
        told = life_memory.note_meals_told(self.dir, "p", DEC14, "等会儿准备去食堂吃碗番茄意面，暖和一下手", now=at)
        self.assertEqual(told, ["午餐吃番茄意面"])
        known = life_memory.meals_told(self.dir, "p", DEC14)
        self.assertEqual([item["key"] for item in known], ["meal:午餐"])
        # 12:28 and 12:48, both sent: now caught
        self.assertTrue(life_memory.meals_mentioned("刚在食堂坐下吃面，碗边捂着手还挺暖", known))
        self.assertTrue(life_memory.meals_mentioned("这风刮得食堂的棚子都在响，面吃一半汤就凉了半截", known))
        # once eaten, the memory's own item has the same key and is still known as told
        life_memory.remember(self.dir, "p", DEC14, "12:10", "meal", "午餐吃了番茄意面（在外面吃的）", key="meal:午餐")
        self.assertEqual([item["text"] for item in life_memory.meals_told(self.dir, "p", DEC14)], ["午餐吃了番茄意面（在外面吃的）"])

    def test_dinner_hours_away_is_not_told_yet(self):
        at = datetime(2026, 12, 14, 9, 30)
        self.assertEqual(life_memory.note_meals_told(self.dir, "p", DEC14, "晚饭打算吃腊肠炒饭", now=at), [])
        self.assertEqual(life_memory.meals_told(self.dir, "p", DEC14), [])

    def test_plain_talk_about_eating_is_not_a_meal(self):
        items = [{"kind": "meal", "key": "meal:晚餐", "text": "晚餐吃腊肠炒饭配泡菜"}]
        self.assertEqual(life_memory.meals_mentioned("周末一起吃饭吧", items), [])
        self.assertEqual(life_memory.meals_mentioned("路上碰到个人问路", items), [])


# ------------------------------------------------------------------ whose money it is


class OwnersMoney(Tmp):
    def plugin(self):
        from astrbot_plugin_simlife_world.core.mixins.hooks import HooksMixin

        plugin = HooksMixin()
        plugin.data_dir = self.dir
        return plugin

    def test_wallet_filled_by_him_says_so(self):
        money.add(self.dir, "p", 600, "零花钱", kind="master", at=datetime(2026, 11, 5, 10, 0))
        money.add(self.dir, "p", 10000, "生活费", kind="master", at=datetime(2026, 11, 7, 10, 0))
        note = self.plugin()._owner_money_note("p", "元")
        self.assertIn("钱包里的钱大多是主人给的", note)
        self.assertIn("10600", note)
        self.assertIn("别说成你请他", note)

    def test_her_own_earnings_say_nothing(self):
        money.add(self.dir, "p", 3000, "工资", kind="work", at=datetime(2026, 11, 5, 10, 0))
        money.add(self.dir, "p", 200, "零花钱", kind="master", at=datetime(2026, 11, 7, 10, 0))
        self.assertEqual(self.plugin()._owner_money_note("p", "元"), "")
        self.assertEqual(self.plugin()._owner_money_note("nobody", "元"), "")

    def test_called_out_note_has_no_line_to_copy(self):
        note = reply_rhythm.question_note("但你不是花的我的钱吗")
        self.assertIn("说不通或说错了", note)
        self.assertNotIn("行行行", note)
        self.assertNotIn("是我说岔了", note)


# ------------------------------------------------------------------ on this day


class Memories(Tmp):
    def archive(self, day, hers=(), owner=(), ours=()):
        payload = json.loads((self.dir / on_this_day.FILE).read_text(encoding="utf-8")) if (self.dir / on_this_day.FILE).exists() else {"personas": {}}
        payload["personas"].setdefault("p", {})[day.isoformat()] = {"hers": list(hers), "owner": list(owner), "ours": list(ours)}
        (self.dir / on_this_day.FILE).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    def test_last_weeks_small_thing_and_tier_change_are_not_memories(self):
        today = date(2026, 12, 12)
        self.archive(date(2026, 12, 5), hers=["手机屏幕不知道什么时候多了一道细纹"])
        self.assertIsNone(on_this_day.pick(self.dir, "p", today))
        self.archive(date(2026, 12, 6), hers=["随手拍了一张窗外的照片"], ours=["关系变成了「熟悉」"])
        self.assertIsNone(on_this_day.pick(self.dir, "p", date(2026, 12, 13)))
        # what he said a week ago still is
        self.archive(date(2026, 12, 5), owner=["明天面试"])
        self.assertEqual(on_this_day.pick(self.dir, "p", today)["who"], "owner")

    def test_a_month_back_skips_what_the_sunday_note_already_told(self):
        self.archive(date(2026, 11, 10), hers=["洗澡时突然想到一个不错的点子，赶紧记下来"])
        followups.add(self.dir, UMO, topic=followups.WEEKLY_NOTE,
                      text="- 11-10 洗澡时突然想到一个不错的点子，赶紧记下来\n- 坚持了：瑜伽",
                      due=datetime(2026, 11, 15, 20, 0), expires=datetime(2026, 11, 15, 23, 0), now=datetime(2026, 11, 15, 12, 0))
        self.assertIsNotNone(on_this_day.pick(self.dir, "p", date(2026, 12, 10)))
        item = followups.pending(self.dir, UMO, datetime(2026, 11, 15, 12, 0))[0]
        followups.mark_done(self.dir, UMO, item["id"], "asked")
        self.assertIsNone(on_this_day.pick(self.dir, "p", date(2026, 12, 10)))

    def test_a_day_is_brought_up_once(self):
        self.archive(date(2026, 11, 11), owner=["明天面试"])
        memory = on_this_day.pick(self.dir, "p", date(2026, 12, 11))
        self.assertEqual(memory["date"], "2026-11-11")
        on_this_day.mark_used(self.dir, UMO, datetime(2026, 12, 11, 15, 0), memory=memory, persona="p")
        self.assertIsNone(on_this_day.pick(self.dir, "p", date(2026, 12, 11)))
        # the old call without the memory still works
        on_this_day.mark_used(self.dir, UMO, datetime(2026, 12, 12, 15, 0))

    def test_intent_says_when_and_invents_no_photos(self):
        her = on_this_day.intent_for({"ago": "上周的今天", "date": "2026-12-05", "text": "手机屏幕多了一道细纹", "who": "her"})
        self.assertIn("这是上周的事，不是今天", her)
        self.assertIn("别说成今天、上午刚发生的", her)
        us = on_this_day.intent_for({"ago": "一个月前的今天", "date": "2026-11-06", "text": "关系变成了「熟悉」", "who": "us"})
        self.assertNotIn("像翻到旧照片", us)
        self.assertIn("别编照片", us)
        self.assertIn("不是那时才认识", us)
        owner = on_this_day.intent_for({"ago": "去年今天", "date": "2025-12-11", "text": "明天面试", "who": "owner"})
        self.assertIn("这是去年的事", owner)


# ------------------------------------------------------------------ encounters: weekly repeats, winter


class Encounters(Tmp):
    def test_december_is_cold_and_never_warm(self):
        tags = encounters.context_tags("坐公交去市区", "路上", "阴", 12, 12, 3)
        self.assertIn("cold", tags)
        self.assertNotIn("warm", tags)
        for index in range(300):
            text = encounters.pick(f"s{index}", tags, chance=1)
            self.assertNotIn("冰淇淋", text)
            self.assertNotIn("树荫", text)
        summer = encounters.context_tags("步行去公司", "路上", "晴", 12, 31, 22)
        self.assertIn("warm", summer)
        self.assertNotIn("cold", summer)
        # only the high known (old callers): a mild day is neither
        self.assertEqual({"cold", "warm"} & encounters.context_tags("步行", "路上", "", 15, 14), set())

    def test_three_weeks_without_the_same_little_scene(self):
        rows = [("08:00", "08:40", "坐公交去图书馆", "路上"), ("17:00", "17:40", "坐公交回家", "路上")]
        start = date(2026, 12, 1)
        seen: dict[str, date] = {}
        for offset in range(21):
            day = start + timedelta(days=offset)
            items = life_memory.sync_day(self.dir, "p", day, plan_for(day, rows, low=3, high=12), now=datetime.combine(day, datetime.min.time()).replace(hour=23))
            for item in items:
                if item["kind"] != "encounter":
                    continue
                text = item["text"].split("时，", 1)[-1]
                self.assertNotIn(text, seen, f"{text} again on {day}, first on {seen.get(text)}")
                seen[text] = day


# ------------------------------------------------------------------ reply clean-up


PROACTIVE_1543 = "上午翻手机才发现屏上多了一道细纹，什么时候磕的都想不起来"


class ReplyCleanup(unittest.TestCase):
    def test_one_earlier_use_is_the_topic_not_a_tic(self):
        earlier = [PROACTIVE_1543]
        for reply in ("那可巧了，我这细纹也不知道什么时候磕的", "那可巧了 我这细纹也不知道什么时候磕的"):
            self.assertEqual(reply_rhythm.drop_tic(reply, earlier), reply)
        yunton = ["车上晃了半天，肚子空得有点后悔没吃早饭\n等会儿到市区先去吃碗鲜虾云吞面"]
        self.assertEqual(reply_rhythm.drop_tic("吃上了，鲜虾云吞面汤头挺鲜，虾也大", yunton), "吃上了，鲜虾云吞面汤头挺鲜，虾也大")

    def test_a_phrase_from_two_earlier_replies_is_still_cut_even_after_a_space(self):
        earlier = ["别把自己累成熬夜机器，早点睡", "今天也别把自己累成熬夜机器", "嗯"]
        self.assertEqual(reply_rhythm.drop_tic("刚洗完澡，别把自己累成熬夜机器", earlier), "刚洗完澡")
        self.assertEqual(reply_rhythm.drop_tic("刚洗完澡 别把自己累成熬夜机器", earlier), "刚洗完澡")
        # he said good night: one earlier use is enough, as before
        self.assertEqual(
            reply_rhythm.drop_tic("晚安，老大，别把自己累成熬夜机器", ["别把自己累成熬夜机器，早点睡"], bare_ok=True),
            "晚安，老大。",
        )

    def test_space_separated_clauses(self):
        self.assertEqual(reply_rhythm.split_clauses("那可巧了 我这细纹也不知道"), ["那可巧了 ", "我这细纹也不知道"])
        self.assertEqual(reply_rhythm.split_clauses("我用 iPhone 15 拍的"), ["我用 iPhone 15 拍的"])
        self.assertEqual("".join(reply_rhythm.split_clauses("嗯，围巾也绕好了 你记得自己弄点吃的")), "嗯，围巾也绕好了 你记得自己弄点吃的")
        # a status tail after a space is a sentence of its own too
        self.assertEqual(reply_rhythm.drop_status_tail("那挺好的 我正在画画呢", "今天好累"), "那挺好的")
        self.assertEqual(reply_rhythm.drop_status_tail("那挺好的，我们周末去吧", "今天好累"), "那挺好的，我们周末去吧")

    def test_asks_doing_needs_her_as_the_subject(self):
        for text in ("猜猜我在干嘛", "你猜我在做什么", "我在干嘛你管得着吗", "他在干嘛啊", "我在做什么好吃的你知道吗", "他又在干嘛", "她们干啥呢"):
            self.assertFalse(outfit_answer.asks_doing(text), text)
            self.assertEqual(reply_rhythm.question_note(text), "", text)
        for text in ("你现在在干嘛", "在干啥呢", "宝贝在干嘛", "我刚到家，你在干嘛", "我问你在忙什么", "又在干嘛呢"):
            self.assertTrue(outfit_answer.asks_doing(text), text)
        activity = "在书房把那本整理书翻完"
        self.assertFalse(outfit_answer.doing_misses("打游戏？还是又在敲代码", "猜猜我在干嘛", activity))
        self.assertTrue(outfit_answer.doing_misses("在等你呢", "在干嘛", activity))
        # 「猜猜我在干嘛」: her status tail is trimmed as usual
        self.assertEqual(reply_rhythm.drop_status_tail("打游戏？还是又在敲代码。我在画画呢", "猜猜我在干嘛"), "打游戏？还是又在敲代码。")

    def test_example_copy_on_a_reply_typed_line_by_line(self):
        examples = ["今天也记得吃早饭呀。", "不无聊，我看书呢。", "围着谁转是我的事，不劳你操心。"]
        self.assertEqual(example_copy.copied("早 老大\n今天也记得吃早饭呀", examples), ["今天也记得吃早饭呀。"])
        self.assertEqual(example_copy.without("早 老大\n今天也记得吃早饭呀", examples), "早 老大")
        self.assertEqual(example_copy.without("今天也记得吃早饭呀\n我先去洗个澡", examples), "我先去洗个澡")
        self.assertEqual(example_copy.without("嗯\n不无聊 我看书呢\n你呢", examples), "嗯\n你呢")
        self.assertEqual(example_copy.without("刚到家\n外面好冷", examples), "刚到家\n外面好冷")

    def test_dash_between_numbers_or_letters_stays(self):
        self.assertEqual(typing_style.casual("大概要等3—5天吧。"), "大概要等3—5天吧")
        self.assertEqual(typing_style.casual("价格在100--200之间。"), "价格在100--200之间")
        self.assertEqual(typing_style.casual("C++和C--不一样。"), "C++和C--不一样")
        self.assertEqual(typing_style.casual("我想想——算了"), "我想想 算了")
        self.assertEqual(typing_style.casual("其实—也还行"), "其实 也还行")
        once = typing_style.casual("大概要等3—5天吧。")
        self.assertEqual(typing_style.casual(once), once)


# ------------------------------------------------------------------ panel: good night, history, fridge


class PanelGoodNight(Tmp):
    def history(self, *rows):
        (self.dir / "interactions").mkdir(exist_ok=True)
        items = [{"id": f"h{i}", "kind": "chat", "persona": "p", "item_name": name, "action": action, "speech": speech}
                 for i, (name, action, speech) in enumerate(rows)]
        (self.dir / "interactions" / "history.json").write_text(json.dumps({"items": items}, ensure_ascii=False), encoding="utf-8")

    def test_last_nights_good_night_is_compared(self):
        self.history(
            ("床", "睡觉", "晚安老大，被子盖好，眼睛一闭就别想事了"),
            ("沙发", "窝着看剧", "你窝着看啥剧"),
            ("床", "睡觉", "晚安老大，被子盖好。我也迷糊着，雨声听着听着就睡了。"),
            ("床", "睡觉", "晚安老大，被子盖好。我也迷糊着，雨声听着听着就睡了。"),
        )
        service = InteractionService(self.dir)
        lines = service.same_action_speeches({"item_name": "床", "action": "睡觉"}, 3, persona="p")
        self.assertEqual(lines, ["晚安老大，被子盖好。我也迷糊着，雨声听着听着就睡了。", "晚安老大，被子盖好，眼睛一闭就别想事了"])
        self.assertEqual(service.same_action_speeches({"item_name": "床", "action": "睡觉"}, 3, persona="q"), [])
        self.assertEqual(service.same_action_speeches({"item_name": "床", "action": ""}, 3, persona="p"), [])
        self.assertTrue(is_repetitive("晚安老大，把被子拉高点，风这么大别冻着", lines))

    def test_handler_retries_a_good_night_like_last_nights(self):
        from astrbot_plugin_simlife_world.core.mixins.interactions import InteractionsMixin

        self.history(("床", "睡觉", "晚安老大，被子盖好，别让寒气钻进来"))
        plugin = InteractionsMixin()
        plugin.data_dir, plugin.config = self.dir, {}
        plugin.interactions = InteractionService(self.dir)
        plugin._now = datetime.now
        plugin.personas = SimpleNamespace(resolve=AsyncMock(return_value=SimpleNamespace(id="p", prompt="角色")))
        plugin.storage = SimpleNamespace(get_plan=Mock(return_value=None))
        plugin.user_states = SimpleNamespace(is_sleeping=Mock(return_value=False), clear=Mock())
        plugin._detect_user_sleep = Mock(return_value=False)
        plugin._interaction_history = AsyncMock(return_value=("", []))
        plugin._interaction_ingredients = Mock(return_value=[])
        plugin.plan_generator = SimpleNamespace(complete=AsyncMock(side_effect=[
            json.dumps({"speech": "晚安老大，把被子拉高点，风这么大别冻着"}, ensure_ascii=False),
            json.dumps({"speech": "睡吧，我把灯关了"}, ensure_ascii=False),
        ]))
        plugin._maybe_queue_give_request = Mock()
        plugin._insert_interaction_activity = AsyncMock()
        plugin._sync_interaction_qq = AsyncMock(return_value={"sent": False, "umo": "", "error": ""})
        plugin._record_interaction_turn = AsyncMock()
        request = {"id": "r1", "kind": "chat", "item_name": "床", "action": "睡觉", "text": "我上床睡觉了，晚安。",
                   "current": {"kind": "home"}, "created_at": datetime.now().isoformat(timespec="seconds")}
        asyncio.run(plugin._handle_interaction(request, {}))
        calls = plugin.plan_generator.complete.await_args_list
        self.assertEqual(len(calls), 2)
        self.assertTrue(calls[1].args[2].startswith("interaction_retry_"))
        self.assertIn("别让寒气钻进来", calls[0].args[0] + calls[0].args[1])


class PanelHistoryIsTyped(Tmp):
    def test_the_chat_history_keeps_what_qq_got(self):
        from astrbot_plugin_simlife_world.core.mixins.interactions import InteractionsMixin

        pairs = []
        manager = SimpleNamespace(
            get_curr_conversation_id=AsyncMock(return_value="c1"),
            get_conversation=AsyncMock(return_value=SimpleNamespace()),
            add_message_pair=AsyncMock(side_effect=lambda cid, user, assistant: pairs.append(assistant)),
        )
        plugin = InteractionsMixin()
        plugin.config = {}
        plugin.context = SimpleNamespace(conversation_manager=manager)
        plugin._interaction_umo = Mock(return_value=UMO)
        plugin._matches_interaction_persona = AsyncMock(return_value=True)
        plugin._now = lambda: datetime(2026, 12, 13, 20, 54)
        speech = "手还挺热的。手账刚好写到明天那两行，写完就陪你。"
        asyncio.run(plugin._record_interaction_turn({"kind": "chat", "text": "（你伸手牵住月月）", "persona": "p"}, {"speech": speech}, {}))
        self.assertEqual(pairs[0]["content"][0]["text"], typing_style.casual(speech))
        self.assertNotIn("。", pairs[0]["content"][0]["text"])
        plugin.config = {"interaction_settings": {"typing_style_enable": False}}
        asyncio.run(plugin._record_interaction_turn({"kind": "chat", "text": "嗯", "persona": "p"}, {"speech": speech}, {}))
        self.assertEqual(pairs[1]["content"][0]["text"], speech)


class FridgeUnderLock(Tmp):
    def test_dish_from_the_panel_is_deducted_holding_the_state_lock(self):
        from astrbot_plugin_simlife_world.core import jsonio
        from astrbot_plugin_simlife_world.core.mixins.interactions import InteractionsMixin

        held = []
        service = InteractionService(self.dir)

        def consume(dish, config):
            # RLock: the current thread owns it when acquire(blocking=False) succeeds re-entrantly
            # and no other thread can; check from another thread that it is taken
            import threading

            taken = []
            probe = threading.Thread(target=lambda: taken.append(not jsonio.STATE_LOCK.acquire(blocking=False)))
            probe.start()
            probe.join()
            held.append(taken[0])
            return {"used": [], "missing": []}

        service.consume_dish = consume
        plugin = InteractionsMixin()
        plugin.data_dir, plugin.config = self.dir, {}
        plugin.interactions = service
        plugin._now = datetime.now
        plugin.personas = SimpleNamespace(resolve=AsyncMock(return_value=SimpleNamespace(id="p", prompt="角色")))
        plugin.storage = SimpleNamespace(get_plan=Mock(return_value=None))
        plugin.user_states = SimpleNamespace(is_sleeping=Mock(return_value=False), clear=Mock())
        plugin._detect_user_sleep = Mock(return_value=False)
        plugin._interaction_history = AsyncMock(return_value=("", []))
        plugin._interaction_ingredients = Mock(return_value=[])
        plugin.plan_generator = SimpleNamespace(complete=AsyncMock(return_value=json.dumps(
            {"speech": "番茄炒蛋好了", "dish": {"name": "番茄炒蛋", "ingredients": ["番茄", "鸡蛋"]}}, ensure_ascii=False)))
        plugin._maybe_queue_give_request = Mock()
        plugin._insert_interaction_activity = AsyncMock()
        plugin._sync_interaction_qq = AsyncMock(return_value={"sent": False, "umo": "", "error": ""})
        plugin._record_interaction_turn = AsyncMock()
        request = {"id": "d1", "kind": "dish", "text": "做点吃的", "current": {"kind": "home"},
                   "created_at": datetime.now().isoformat(timespec="seconds")}
        asyncio.run(plugin._handle_interaction(request, {}))
        self.assertEqual(held, [True])


# ------------------------------------------------------------------ a merged batch is the message


class BatchMessageStr(unittest.TestCase):
    def test_other_plugins_read_the_whole_batch(self):
        from astrbot_plugin_simlife_world.core.mixins.reply_delay import EXTRA
        from astrbot_plugin_simlife_world.core.reply_delay import QueuedMessage
        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        noon = datetime(2026, 12, 13, 23, 12)
        messages = [QueuedMessage(noon, "42", "用户", "我问你啊", (), ()),
                    QueuedMessage(noon + timedelta(seconds=9), "42", "用户", "你觉得人生的意义是什么", (), ())]
        extras = {EXTRA + "batch": object(), EXTRA + "messages": messages, EXTRA + "settled_at": noon}

        class Event(SimpleNamespace):
            def get_message_str(self):
                return self.message_str

        event = Event(unified_msg_origin=UMO, message_str="我问你啊", get_extra=extras.get, set_extra=extras.__setitem__,
                      track_temporary_local_file=Mock())
        req = SimpleNamespace(prompt="我问你啊", image_urls=[], audio_urls=[], extra_user_content_parts=[])
        plugin = object.__new__(SimLifeWorldPlugin)
        plugin.storage = SimpleNamespace(get_plan=lambda *_: None)

        class Text(SimpleNamespace):
            def mark_as_temp(self):
                return self

        with patch("astrbot_plugin_simlife_world.core.mixins.reply_delay.TextPart", Text), \
             patch("astrbot_plugin_simlife_world.core.mixins.reply_delay.format_delay_context", return_value=""):
            plugin._apply_reply_delay_batch(event, req)
        self.assertEqual(event.get_message_str(), "我问你啊\n你觉得人生的意义是什么")
        self.assertEqual(extras[EXTRA + "first_message_str"], "我问你啊")

        group = Event(unified_msg_origin="qq:GroupMessage:9", message_str="我问你啊", get_extra=extras.get,
                      set_extra=extras.__setitem__, track_temporary_local_file=Mock())
        with patch("astrbot_plugin_simlife_world.core.mixins.reply_delay.TextPart", Text), \
             patch("astrbot_plugin_simlife_world.core.mixins.reply_delay.format_delay_context", return_value=""):
            plugin._apply_reply_delay_batch(group, req)
        self.assertEqual(group.get_message_str(), "我问你啊")


if __name__ == "__main__":
    unittest.main()
