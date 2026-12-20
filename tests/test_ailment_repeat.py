"""The same stomach line on every reply (a real chat, 11-16): throttled, never renewed, cut when unasked."""

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from astrbot_plugin_simlife_world.core import her_ailments, reply_rhythm

TZ = timezone(timedelta(hours=8))
NOW = datetime(2026, 11, 16, 9, 0, tzinfo=TZ)


class Throttle(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        her_ailments.note(self.dir, "p", "胃里还在烧，到家得灌点温水", NOW.date() - timedelta(days=1))

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_note_no_longer_asks_for_a_mention(self):
        note = her_ailments.chat_note(self.dir, "p", NOW.date(), NOW, "在干嘛")
        self.assertIn("他没问就别提这件事", note)
        self.assertNotIn("优先于", note)
        self.assertIn("他在问你身体", her_ailments.chat_note(self.dir, "p", NOW.date(), NOW, "你胃好点了吗"))

    def test_quiet_for_a_few_hours_after_she_said_it(self):
        her_ailments.note(self.dir, "p", "胃里还在烧", NOW.date(), renew=False, at=NOW)
        self.assertEqual(her_ailments.chat_note(self.dir, "p", NOW.date(), NOW + timedelta(hours=2), "在干嘛"), "")
        # he asks: she may answer
        self.assertIn("胃", her_ailments.chat_note(self.dir, "p", NOW.date(), NOW + timedelta(hours=2), "胃还疼吗"))
        # a day later the note is back (the complaint is still running)
        later = NOW + timedelta(hours=6)
        self.assertIn("胃", her_ailments.chat_note(self.dir, "p", later.date(), later, "在干嘛"))

    def test_her_own_words_do_not_extend_the_complaint(self):
        day = NOW.date()
        for offset in range(0, 4):
            her_ailments.note(self.dir, "p", "胃里还在烧", day + timedelta(days=offset), renew=False)
        # first said on 11-15; it runs out after 3 days, and her repeating it changes nothing
        self.assertEqual(her_ailments.active(self.dir, "p", day + timedelta(days=2)), [])
        self.assertEqual(her_ailments.active(self.dir, "p", day + timedelta(days=3)), [])

    def test_a_new_complaint_from_her_own_words_is_recorded(self):
        her_ailments.note(self.dir, "p", "头疼得要命", NOW.date(), renew=False)
        self.assertEqual({entry["kind"] for entry in her_ailments.active(self.dir, "p", NOW.date())}, {"头", "胃"})

class BodyTail(unittest.TestCase):
    def test_real_replies_lose_their_stomach_line(self):
        cases = {
            "粥都差点没顾上，那你那半块吐司是多好吃啊。 我这胃这两天缓得差不多，晚上就煮了点清淡的。": "粥都差点没顾上，那你那半块吐司是多好吃啊。",
            "那就好，我这锅南瓜粥算白熬了。 胃这两天缓过来不少，话也多了。": "那就好，我这锅南瓜粥算白熬了。",
            "哪有那么容易被吵醒，我这觉浅。 胃比前两天顺了，昨晚那点咸也没折腾我。": "哪有那么容易被吵醒，我这觉浅。",
            "那就行。 我这腰躺着僵了半天，正一点点拉开呢。": "那就行。",
        }
        for reply, expected in cases.items():
            with self.subTest(reply=reply):
                self.assertEqual(reply_rhythm.drop_body_tail(reply, "在干啥呢"), expected if len(expected) >= 4 else reply)

    def test_kept_when_he_asked_or_when_it_is_about_him(self):
        reply = "还行，比昨天好些了。 胃这两天缓过来不少。"
        self.assertEqual(reply_rhythm.drop_body_tail(reply, "你胃好点了吗"), reply)
        about_him = "那就行。 你那边的胃还闹不闹。"
        self.assertEqual(reply_rhythm.drop_body_tail(about_him, "不闹了"), about_him)
        short = "嗯。 胃好多了。"  # nothing but the stomach would be left
        self.assertEqual(reply_rhythm.drop_body_tail(short, "在干嘛"), short)


class Turnabout(unittest.TestCase):
    REAL = [
        "早一回很稀奇？我平时起得也不晚，就是今天格外顺。 你倒像专门掐着点来盯我。",
        "哪有那么容易被吵醒，我这觉浅。 倒是你，一大早就惦记着问我这个。",
        "冒什么冒，我夹菜又没端着锅往嘴里倒。 倒是你那句“都不说话”，说得像我在轮班等你点名。",
    ]

    def test_a_closing_jab_is_cut_after_a_run_of_them(self):
        reply = "令使。 你发两遍，是怕我第一遍没看清？倒是你这眼神，怕是只认大图。"
        self.assertEqual(reply_rhythm.drop_turnabout(reply, self.REAL), "令使。 你发两遍，是怕我第一遍没看清？")
        # the first or second time it is fine: she is allowed her habits
        self.assertEqual(reply_rhythm.drop_turnabout(reply, self.REAL[:1]), reply)
        self.assertEqual(reply_rhythm.drop_turnabout("令使，别问了。", self.REAL), "令使，别问了。")
        self.assertEqual(reply_rhythm.drop_turnabout("倒是你。", self.REAL), "倒是你。")  # nothing else to say

    def test_the_next_prompt_asks_for_something_else(self):
        note = reply_rhythm.rhythm_note(self.REAL + ["你倒是会挑时候。 说得像我多闲。"], "在干嘛")
        self.assertIn("最近几条都在回头损对方", note)
        self.assertEqual(reply_rhythm.rhythm_note(["嗯。", "行。", "好的。", "知道了。"], "在干嘛").count("回头损"), 0)

class SelfAs(unittest.TestCase):
    EARLIER = ["早，别熬夜，先喝热奶，别让自己熬成烤鸡腿。", "别把自己煮成烤鸡腿，先喝热茶、吃点药。"]

    def test_the_third_time_the_joke_goes(self):
        reply = "赶紧喝杯咖啡，别让自己变成灰姑娘。"
        self.assertEqual(reply_rhythm.drop_self_as(reply, self.EARLIER), "赶紧喝杯咖啡。")
        self.assertEqual(reply_rhythm.drop_self_as(reply, self.EARLIER[:1]), reply)  # once is a habit, not a tic
        self.assertEqual(reply_rhythm.drop_self_as("别让自己变成灰姑娘。", self.EARLIER), "别让自己变成灰姑娘。")  # nothing left

    def test_the_prompt_asks_for_something_else(self):
        note = reply_rhythm.rhythm_note(self.EARLIER + ["行。"], "在干嘛")
        self.assertIn("别让自己变成……", note)


if __name__ == "__main__":
    unittest.main()