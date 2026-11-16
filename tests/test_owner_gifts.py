"""Gifts she prepares for his special days, and their timeline."""

import random
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from astrbot_plugin_simlife_world.core import affection, diary, followups, money, on_this_day, our_timeline, owner_gifts, owner_profile

NOW = datetime(2026, 11, 20, 8, 0)


class Gifts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_from_his_likes_and_paid_once(self):
        owner_profile.note_message(self.dir, "我最爱喝冰美式", NOW)
        money.add(self.dir, "p", 500, "工资", at=NOW)
        gift = owner_gifts.prepare(self.dir, "p", "主人生日", NOW)
        self.assertEqual((gift["name"], gift["because"]), ("一份冰美式", "喜欢喝冰美式"))
        self.assertEqual(money.balance(self.dir, "p"), 465)
        again = owner_gifts.prepare(self.dir, "p", "主人生日", NOW.replace(hour=20))
        self.assertEqual(again["name"], "一份冰美式")
        self.assertEqual(money.balance(self.dir, "p"), 465)  # not bought twice
        self.assertIn("给主人准备了一份冰美式", diary.list_entries(self.dir, "p")[-1]["summary"])
        self.assertIn("主人生日，她送了一份冰美式", [entry["text"] for entry in our_timeline.entries(self.dir, "p")])
        self.assertIn("别报价格", owner_gifts.mention(gift))

    def test_handmade_when_she_cannot_afford_it(self):
        owner_profile.note_message(self.dir, "我怕冷", NOW)
        money.add(self.dir, "p", 100, "零花", at=NOW)  # a 89 scarf is more than 40% of it
        self.assertIn(owner_gifts.prepare(self.dir, "p", "纪念日", NOW, random.Random(1))["name"], ("一张手写的卡片", "一张自己画的小画"))
        self.assertEqual(money.balance(self.dir, "p"), 100)

    def test_never_what_he_avoids(self):
        owner_profile.note_message(self.dir, "我不吃巧克力", NOW)
        money.add(self.dir, "p", 1000, "工资", at=NOW)
        for seed in range(10):
            self.assertNotIn("巧克力", owner_gifts.choose(self.dir, "p", random.Random(seed))["name"])

    def test_special_day_intent_mentions_the_gift(self):
        followups.add(
            self.dir, "qq:FriendMessage:1", topic=followups.SPECIAL_DAY, text="主人生日",
            due=NOW, expires=NOW.replace(hour=23), now=NOW, extra={"gift": {"name": "一条厚围巾", "because": "怕冷"}},
        )
        item = followups.due(self.dir, "qq:FriendMessage:1", NOW)
        self.assertIn("你给他准备了一条厚围巾（因为他怕冷）", followups.intent_for(item, NOW))


class Timeline(unittest.TestCase):
    def test_merged_and_used_on_this_day(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            met = datetime(2025, 11, 20, 21, 0)
            affection.add(data, "p", 5, "聊天", now=met)
            our_timeline.add(data, "p", "news", "主人说：面试通过了", met)
            self.assertFalse(our_timeline.add(data, "p", "news", "主人说：面试通过了", met))
            entries = our_timeline.entries(data, "p", NOW)
            self.assertEqual([entry["text"] for entry in entries], ["第一次聊天", "主人说：面试通过了"])
            on_this_day.archive_day(data, "p", met.date())
            memory = on_this_day.pick(data, "p", NOW.date())
            self.assertEqual((memory["ago"], memory["who"]), ("去年今天", "us"))
            self.assertIn("你们之间的事", on_this_day.intent_for(memory))


if __name__ == "__main__":
    unittest.main()
