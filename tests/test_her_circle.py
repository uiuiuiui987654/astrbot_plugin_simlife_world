"""A few friends who stay the same, whom she meets now and then and talks about by name."""

import tempfile
import unittest
from datetime import date
from pathlib import Path

from astrbot_plugin_simlife_world.core import her_circle


class Circle(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def test_same_three_people_every_time(self):
        first = her_circle.people(self.dir, "测试人格")
        self.assertEqual(len({person["name"] for person in first}), 3)
        self.assertEqual(her_circle.people(self.dir, "测试人格"), first)

    def test_meetings_are_remembered_and_told_to_the_schedule(self):
        name = her_circle.people(self.dir, "p")[0]["name"]
        plan = {"date": "2026-11-11", "timeline": [{"activity": f"和{name}去吃火锅，聊她最近的加班"}]}
        self.assertEqual(her_circle.note_plan(self.dir, "p", plan), [name])
        block = her_circle.schedule_block(self.dir, "p", date(2026, 11, 14))
        self.assertIn(f"上次 11-11：和{name}去吃火锅", block)
        self.assertIn("不要每天编新名字", block)
        # the day itself doesn't count as "last time" yet
        self.assertNotIn("上次 11-11", her_circle.schedule_block(self.dir, "p", date(2026, 11, 11)))

    def test_chat_note_only_when_relevant(self):
        circle = her_circle.people(self.dir, "p")
        self.assertEqual(her_circle.chat_note(self.dir, "p", date(2026, 11, 11), "今天好累"), "")
        self.assertIn(circle[1]["name"], her_circle.chat_note(self.dir, "p", date(2026, 11, 11), "你最近和朋友出去玩了吗"))
        plan = {"timeline": [{"activity": f"和{circle[2]['name']}视频通话"}]}
        self.assertIn("今天的安排里有", her_circle.chat_note(self.dir, "p", date(2026, 11, 11), "在干嘛", plan))

    def test_steps_aside_for_the_network_plugin(self):
        self.assertTrue(her_circle.enabled({}))
        self.assertFalse(her_circle.enabled({"personal_network_integration": {"enable": True}}))
        self.assertFalse(her_circle.enabled({"delivery_settings": {"her_circle_enable": False}}))

    def test_intents_written_to_a_friend(self):
        circle = [{"name": "林小满"}, {"name": "苏苏"}]
        # real intents a model wrote into the schedule's proactive windows
        self.assertEqual(her_circle.addressed_friend("邀请林小满一起讨论设计稿", circle), "林小满")
        self.assertEqual(her_circle.addressed_friend("给苏苏发消息询问是否有空一起喝咖啡", circle), "苏苏")
        self.assertEqual(her_circle.addressed_friend("跟主人说说和苏苏喝咖啡的事", circle), "")
        self.assertIn("不要写「邀请苏苏", her_circle.schedule_block(self.dir, "p", date(2026, 11, 11)))

    def test_intents_written_to_someone_unnamed(self):
        from astrbot_plugin_simlife_world.core.mixins.proactive import OTHER_AUDIENCE

        # a real reason from the schedule, for a message that goes to him
        found = OTHER_AUDIENCE.search("给朋友打招呼，聊最近的插画进展")
        self.assertEqual(found.group(2), "朋友")
        self.assertTrue(OTHER_AUDIENCE.search("在群里跟大家分享今天的绘画进展"))
        for fine in ("跟主人说说和朋友喝咖啡的事", "想起和朋友去过的那家店", "跟主人分享今天的画"):
            self.assertIsNone(OTHER_AUDIENCE.search(fine), fine)


if __name__ == "__main__":
    unittest.main()
