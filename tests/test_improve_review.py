"""Regressions found by reviewing the 12-15 fix batch, replayed on the live data."""

import json
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from astrbot_plugin_simlife_world.core import group_chatter, group_recall, group_reply, group_voice, knowledge, life_memory, money, must_do, timeline_rules
from astrbot_plugin_simlife_world.core.food import FoodSystem

DEC14 = date(2026, 12, 14)


def block(id_, start, end, activity, location, state="available"):
    return {"id": id_, "start": start, "end": end, "activity": activity, "location": location, "state": state}


class MustDoMeals(unittest.TestCase):
    """「和主人去海底捞吃火锅」 is not met by any dinner at that time."""

    DAY = [
        block("t1", "12:00", "12:40", "在食堂吃番茄意面", "食堂", "social"),
        block("t2", "17:20", "18:10", "做鱼头豆腐汤（食材：鱼头、豆腐；做法：…），端上桌慢慢吃", "一楼·厨房"),
        block("t3", "18:30", "20:00", "和主人在海底捞吃火锅，涮了一盘毛肚", "海底捞", "social"),
    ]

    def met(self, text, day):
        return not must_do.missing([must_do.parse(text)], day)

    def test_a_specific_meal_needs_its_place_or_dish(self):
        plain = self.DAY[:2]
        self.assertFalse(self.met("【必须安排】18:00-20:00 和主人去海底捞吃火锅", plain))
        self.assertTrue(self.met("【必须安排】18:00-20:00 和主人去海底捞吃火锅", self.DAY))
        self.assertFalse(self.met("【必须安排】晚上和主人一起吃烛光晚餐", plain))
        self.assertFalse(self.met("【必须安排】12:00-13:30 和闺蜜去日料店吃寿司", plain))

    def test_a_plain_meal_is_still_met_by_cooking_it(self):
        self.assertTrue(self.met("【必须安排】17:00-18:30 给主人做晚饭", self.DAY[:2]))
        self.assertTrue(self.met("【必须安排】晚饭", self.DAY[:2]))


class LateBreakfast(unittest.TestCase):
    def test_unnamed_meal_after_half_ten_is_breakfast_and_lunch_is_charged_too(self):
        # 12-05: breakfast at 10:50, then sushi for lunch
        plan = [
            block("t3", "10:50", "11:20", "做小米粥配咸鸭蛋（食材：小米、咸鸭蛋；做法：…），端着碗慢慢吃", "一楼·厨房"),
            block("t6", "12:30", "13:20", "在日料店吃寿司拼盘，配着热茶暖手", "食堂", "social"),
        ]
        labels = [segment["label"] for segment in money.expense_segments({"timeline": plan})]
        self.assertEqual(labels, ["早餐", "午餐"])

    def test_brunch_after_a_real_breakfast_is_still_lunch(self):
        plan = [
            block("t1", "08:00", "08:20", "吃早饭，一碗白粥", "一楼·餐厅"),
            block("t2", "11:00", "11:40", "吃一碗牛肉面", "食堂", "social"),
        ]
        self.assertEqual([segment["label"] for segment in money.expense_segments({"timeline": plan})], ["早餐", "午餐"])

    def test_adopting_a_cooked_dish_does_not_turn_a_late_breakfast_into_lunch(self):
        menu = {"meals": [{"meal": "早餐", "source": "home", "dish": "燕麦牛奶碗"}, {"meal": "午餐", "source": "simple", "dish": ""}]}
        timeline = [SimpleNamespace(start="10:30", activity="做燕麦牛奶碗（食材：燕麦、牛奶；做法：…），端着在早餐桌前慢慢吃完")]
        inventory = {"燕麦": {"quantity": 1}, "牛奶": {"quantity": 1}}
        adopted = FoodSystem._adopt_cooked_dishes(menu, timeline, inventory)
        self.assertEqual(adopted["meals"][1]["source"], "simple")


class NoRetroactiveCharge(unittest.TestCase):
    def test_days_settled_by_the_old_rules_are_not_charged_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            (data / "money.json").write_text(json.dumps({"wallets": {"p": {
                "balance": 100.0, "transactions": [], "settled_expense_segments": ["2026-12-14::t004"],
            }}}), encoding="utf-8")
            plan = [block("t007", "12:10", "12:50", "在食堂慢慢吃番茄意面", "食堂", "social")]
            deploy = datetime(2026, 12, 15, 9, 0)
            yesterday = money.settle_expense_segments(data, "p", "2026-12-14", {"timeline": plan}, at=deploy)
            self.assertEqual(yesterday["amount"], 0.0)
            today = money.settle_expense_segments(data, "p", "2026-12-15", {"timeline": plan}, at=deploy.replace(hour=13))
            self.assertEqual(today["amount"], 18.0)
            stored = json.loads((data / "money.json").read_text(encoding="utf-8"))["wallets"]["p"]
            self.assertEqual(stored["expense_rules_since"], "2026-12-15")


class ShoppingWithBu(unittest.TestCase):
    SCENES = ["超市", "杂货铺", "菜市场"]

    def trip(self, activity, location):
        return FoodSystem._is_shopping_trip(SimpleNamespace(activity=activity, location=location), self.SCENES)

    def test_bu_at_the_shop_or_right_after_its_name_is_buying(self):
        self.assertTrue(self.trip("顺路去杂货铺补牛奶和草莓", "杂货铺"))
        self.assertTrue(self.trip("去超市补鲈鱼、午餐肉和豆腐", "路上"))

    def test_finishing_the_journal_is_not(self):
        self.assertFalse(self.trip("翻出手账本把今天去菜市场的事补完", "二楼·书房"))
        self.assertFalse(self.trip("把菜市场的事补完", "咖啡馆"))


class MenuMealToldOnlyByDish(unittest.TestCase):
    def test_asking_about_his_lunch_does_not_tell_hers(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            (data / "food_state.json").write_text(json.dumps({"log": [], "menus": {f"{DEC14.isoformat()}::p": {
                "meals": [{"meal": "午餐", "dish": "日式咖喱饭", "source": "out"}],
                "windows": {"午餐": "12:00-13:00"},
            }}}, ensure_ascii=False), encoding="utf-8")
            at = datetime(2026, 12, 14, 10, 30)
            self.assertEqual(life_memory.note_meals_told(data, "p", DEC14, "你午饭打算吃啥", now=at), [])
            self.assertEqual(life_memory.note_meals_told(data, "p", DEC14, "中午想去吃咖喱饭", now=at), ["午餐吃日式咖喱饭"])


class MultistopSameShop(unittest.TestCase):
    def test_a_stop_on_the_way_to_somewhere_else_is_still_split(self):
        day = [
            block("t1", "08:00", "08:40", "坐公交去公司，顺路在便利店买早餐", "路上", "transit"),
            block("t2", "08:40", "12:00", "处理工作", "公司", "busy"),
        ]
        self.assertIn("便利店", [item["location"] for item in timeline_rules.split_multistop_transit(day)])

    def test_the_shop_written_next_is_not_split_again(self):
        day = [
            block("t1", "15:00", "15:30", "撑着伞步行去超市，顺路补了香蕉", "路上", "transit"),
            block("t2", "15:30", "16:00", "在超市生鲜区挑香蕉", "超市"),
        ]
        self.assertEqual(len(timeline_rules.split_multistop_transit(day)), 2)



def row(text, name="豆豆", sender="5", minutes=1):
    at = datetime(2026, 12, 14, 12, 13)
    return SimpleNamespace(
        content=[{"type": "text", "text": text}], sender_id=sender, sender_name=name,
        created_at=at.timestamp() - minutes * 60,
    )


class GroupWordsThatAreFine(unittest.TestCase):
    def test_a_six_four_split_is_not_politics(self):
        self.assertIsNone(group_chatter.OFF_LIMITS.search("一年工资和养猪场年终奖六四开"))
        self.assertIsNone(group_chatter.OFF_LIMITS.search("这游戏有未成年防沉迷"))
        self.assertIsNotNone(group_chatter.OFF_LIMITS.search("聊聊六四事件"))

    def test_a_member_named_ai_is_another_bot(self):
        self.assertTrue(group_chatter.is_other_bot("390568712", "羊毛AI"))
        self.assertFalse(group_chatter.is_other_bot("1", "小艾"))
        self.assertFalse(group_chatter.is_other_bot("1", "Kai"))

    def test_his_mum_is_not_a_swear(self):
        self.assertIsNone(group_voice.SWEAR.search("他妈妈做的饭真好吃"))
        self.assertIsNotNone(group_voice.SWEAR.search("他妈的又堵车"))

    def test_a_definition_that_says_confused_is_kept(self):
        self.assertTrue(knowledge.note_is_usable("懵圈：网络用语，形容搞不清状况、一头雾水"))
        self.assertFalse(knowledge.note_is_usable("搜到的是游戏名，看不出这里指的是什么"))


class LimiterState(unittest.TestCase):
    def test_a_broken_state_file_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / group_reply.STATE_FILE
            path.write_text(json.dumps({"groups": [1, 2]}), encoding="utf-8")
            limiter = group_reply.ChimeLimiter(path)
            self.assertEqual(limiter.sent_today("g", datetime(2026, 12, 14, 12)), 0)

    def test_being_ignored_counts_half_the_next_day(self):
        limiter = group_reply.ChimeLimiter()
        day = datetime(2026, 12, 14, 9)
        for hours in range(6):
            limiter.note_sent("g", day + timedelta(hours=hours))
        self.assertEqual(limiter._count("g", day + timedelta(hours=8)).ignored, 6)
        self.assertEqual(limiter._count("g", day + timedelta(days=1)).ignored, 3)


class GroupRecapNotJustHer(unittest.TestCase):
    def test_her_own_lines_are_capped(self):
        start = datetime(2026, 12, 14, 21, 0)
        entries = [{"at": start + timedelta(minutes=i), "who": "你", "id": "", "text": f"她说的第{i}句", "her": True, "exact": True}
                   for i in range(10)]
        entries.insert(2, {"at": start + timedelta(minutes=2), "who": "豆豆", "id": "5", "text": "猪场年终奖六四开", "her": False, "exact": True})
        text = group_recall.note(entries, "9", start + timedelta(minutes=30), "群里刚聊啥了")
        self.assertIn("猪场年终奖", text)
        self.assertEqual(text.count("你回"), group_recall.MAX_HER_LINES)



if __name__ == "__main__":
    unittest.main()
