"""How she types: no full stops, a line per sentence, and the checks that read her replies by line."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from astrbot_plugin_simlife_world.core import reply_rhythm, typing_style
from astrbot_plugin_simlife_world.core.human_style import HUMAN_CHAT_RULE, HUMAN_PROACTIVE_RULE
from astrbot_plugin_simlife_world.core.interaction import InteractionService
from astrbot_plugin_simlife_world.core.reply_rhythm import rhythm_note

ROOT = Path(__file__).resolve().parents[1]

# her replies in the real chat, as the model wrote them → as a person would have typed them
REAL = (
    ("行。", "行"),
    ("在。", "在"),
    ("嗯。", "嗯"),
    ("知道了。这句我收着了。", "知道了\n这句我收着了"),
    ("嗯，路上呢，到了再说。", "嗯 路上呢，到了再说"),
    ("要，盖着踏实点。", "要 盖着踏实点"),
    ("行，你挑，我跟着看，别挑太吓人的就好。", "行 你挑，我跟着看，别挑太吓人的就好"),
    ("没昏头，就是绕得有点乱。片子还没挑呢。", "没昏头，就是绕得有点乱\n片子还没挑呢"),
    ("看恐怖片？那待会儿灯别全关，我怕半夜不敢一个人上楼。", "看恐怖片？那待会儿灯别全关，我怕半夜不敢一个人上楼"),
    ("惊喜？你不是说好去桂林吗，怎么这就回来了——行李都还没动呢吧。", "惊喜？你不是说好去桂林吗，怎么这就回来了 行李都还没动呢吧"),
    ("刚到桂林，落地后去民宿冲了个澡。\n你还没睡？", "刚到桂林，落地后去民宿冲了个澡\n你还没睡？"),
)


class CasualTest(unittest.TestCase):
    def test_real_replies(self):
        for written, typed in REAL:
            with self.subTest(written=written):
                self.assertEqual(typing_style.casual(written), typed)
                self.assertEqual(typing_style.casual(typed), typed)  # nothing more to do the second time

    def test_what_people_do_type_stays(self):
        for text in ("真的假的？", "不要！", "嗯……", "好吧。。。", "哈哈哈哈", "3.5 万还是 3 万", "来了来了~"):
            with self.subTest(text=text):
                self.assertEqual(typing_style.casual(text), text)

    def test_quotes_are_not_cut_in_two(self):
        self.assertEqual(typing_style.casual("他就回了句「行。」然后没了。"), "他就回了句「行」然后没了")
        self.assertEqual(typing_style.casual("她说「好。走吧」就出门了。"), "她说「好 走吧」就出门了")

    def test_written_answers_are_left_alone(self):
        code = "改这一行就行。\n```python\nprint('好。')\n```"
        steps = "1. 打开设置。\n2. 把存储权限打开。"
        link = "看这个。https://example.com/a。b"
        long = "这个报错是权限没开。" * 20
        for text in (code, steps, link, long, "", "   "):
            with self.subTest(text=text[:20]):
                self.assertEqual(typing_style.casual(text), text)

    def test_a_longer_first_clause_keeps_its_comma(self):
        self.assertEqual(typing_style.casual("这两天压腿压得狠了点，大腿后侧还僵着。"), "这两天压腿压得狠了点，大腿后侧还僵着")
        self.assertEqual(typing_style.casual("老大，在吗。"), "老大 在吗")

    def test_setting(self):
        self.assertTrue(typing_style.enabled({}))
        self.assertTrue(typing_style.enabled(None))
        self.assertTrue(typing_style.enabled({"interaction_settings": None}))
        self.assertFalse(typing_style.enabled({"interaction_settings": {"typing_style_enable": False}}))
        schema = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
        self.assertTrue(schema["interaction_settings"]["items"]["typing_style_enable"]["default"])


class BubblesTest(unittest.TestCase):
    """Whether AstrBot's own segmented reply would send two lines as two bubbles."""

    DEFAULT = {"enable": True, "words_count_threshold": 150, "split_mode": "regex", "regex": ".*?[。？！~…]+|.+$"}

    def test_default_pattern_does_not_cut_at_a_line_break(self):
        self.assertTrue(typing_style.astrbot_keeps_lines_together(self.DEFAULT, "知道了\n这句我收着了"))

    def test_a_pattern_with_line_breaks_is_left_to_astrbot(self):
        settings = {**self.DEFAULT, "regex": ".*?(?:\\r?\\n+|[。？！~…]+)|.+$"}
        self.assertFalse(typing_style.astrbot_keeps_lines_together(settings, "知道了\n这句我收着了"))

    def test_words_mode(self):
        words = {**self.DEFAULT, "split_mode": "words", "split_words": ["。", "？"]}
        self.assertTrue(typing_style.astrbot_keeps_lines_together(words, "甲\n乙"))
        self.assertFalse(typing_style.astrbot_keeps_lines_together({**words, "split_words": ["。", "\n"]}, "甲\n乙"))

    def test_nothing_to_do(self):
        off = {**self.DEFAULT, "enable": False}
        self.assertFalse(typing_style.astrbot_keeps_lines_together(off, "甲\n乙"))  # one message, two lines
        self.assertFalse(typing_style.astrbot_keeps_lines_together(self.DEFAULT, "只有一行"))
        self.assertFalse(typing_style.astrbot_keeps_lines_together(self.DEFAULT, "甲\n" + "乙" * 200))
        self.assertFalse(typing_style.astrbot_keeps_lines_together(self.DEFAULT, "甲\n乙", "dingtalk"))
        self.assertFalse(typing_style.astrbot_keeps_lines_together(None, "甲\n乙"))
        self.assertTrue(typing_style.astrbot_keeps_lines_together({**self.DEFAULT, "regex": "("}, "甲\n乙"))


class LinesAreSentencesTest(unittest.TestCase):
    """Her stored replies have a line per sentence: the checks that cut a last sentence still find it."""

    def test_status_tail(self):
        self.assertEqual(reply_rhythm.drop_status_tail("试试那家新开的麻辣烫\n最近在画海报呢", "中午吃什么好呢"), "试试那家新开的麻辣烫")

    def test_body_tail(self):
        self.assertEqual(reply_rhythm.drop_body_tail("那就行\n我这腰躺着僵了半天", "不闹了"), "那就行")

    def test_turnabout(self):
        earlier = ["倒是你，一大早就惦记着问我这个", "你倒像专门掐着点来盯我", "嗯"]
        self.assertEqual(reply_rhythm.drop_turnabout("泡澡呢\n倒是你那句说得像我在轮班", earlier), "泡澡呢")

    def test_his_message_copied_as_her_first_line(self):
        copied = "怎么感觉你变冷漠了\n也许是我刚读完那篇散文，没注意到你"
        self.assertEqual(reply_rhythm.tidy_opening(copied, "怎么感觉你变冷漠了"), "也许是我刚读完那篇散文，没注意到你")
        answered = "爱你\n早点睡"
        self.assertEqual(reply_rhythm.tidy_opening(answered, "爱你"), answered)  # two characters said back
        self.assertEqual(reply_rhythm.tidy_opening("早上好\n今天降温了", "早上好"), "早上好\n今天降温了")

    def test_two_lines_count_as_two_parts(self):
        same_shape = ["泡澡呢\n水刚放好", "买点东西\n冰箱快见底了", "没呢\n刚躺下", "行"]
        self.assertIn("这次", rhythm_note(same_shape, "这样啊，那我先去洗碗了"))


class ConcessionEchoTest(unittest.TestCase):
    EARLIER = ["一般就一般，也没指望你能睡得多好", "嗯", "在竹筏上呢"]

    def test_second_time_is_cut(self):
        self.assertEqual(
            reply_rhythm.drop_concession_echo("烧就烧了，还翻来覆去算。", self.EARLIER), "还翻来覆去算。"
        )

    def test_once_is_how_people_talk(self):
        reply = "烧就烧了，还翻来覆去算。"
        self.assertEqual(reply_rhythm.drop_concession_echo(reply, ["嗯", "在竹筏上呢"]), reply)

    def test_nothing_left_keeps_it(self):
        self.assertEqual(reply_rhythm.drop_concession_echo("走就走，行。", self.EARLIER), "走就走，行。")

    def test_note(self):
        note = rhythm_note(["一般就一般，没指望你", "烧就烧了，还算", "嗯"], "这样啊，那我先去洗碗了")
        self.assertIn("叠一遍", note)
        self.assertNotIn("叠一遍", rhythm_note(["一般就一般，没指望你", "行", "嗯"], "这样啊，那我先去洗碗了"))


class AsShortAsHisTest(unittest.TestCase):
    LONG = [
        "挺值的，象鼻山那边风硬得吹人，竹筏上倒是安静得很",
        "会啊，下回挑个不那么赶的时候，慢慢待几天",
        "也就这点事值得说一句，东西不沉，帮着拿着就行",
    ]

    def test_short_message_after_long_replies(self):
        self.assertIn("十个字上下", rhythm_note(self.LONG, "这么香"))

    def test_not_when_she_already_answers_briefly(self):
        self.assertNotIn("十个字上下", rhythm_note(self.LONG[:2] + ["嗯 路上呢"], "这么香"))

    def test_not_for_a_long_message_or_a_question_about_her(self):
        self.assertNotIn("十个字上下", rhythm_note(self.LONG, "今天公司楼下新开了一家面馆，排了好长的队"))
        self.assertNotIn("十个字上下", rhythm_note(self.LONG, "在干嘛"))
        self.assertNotIn("十个字上下", rhythm_note(self.LONG, "晚安"))

    def test_not_over_how_he_feels(self):
        self.assertNotIn("十个字上下", rhythm_note(self.LONG, "今天好累"))


class PromptTest(unittest.TestCase):
    def test_rules_say_how_to_type(self):
        for rule in (HUMAN_CHAT_RULE, HUMAN_PROACTIVE_RULE):
            self.assertIn("句尾不打句号", rule)
        self.assertIn("长短跟着对方走", HUMAN_CHAT_RULE)
        self.assertIn("大白话", HUMAN_CHAT_RULE)

    def test_panel_reply_on_two_lines_is_still_read(self):
        reply = InteractionService(None).parse_reply('{"speech": "来了\n别催"}') if _can_build() else None
        if reply is not None:
            self.assertEqual(reply["speech"], "来了 别催")


def _can_build() -> bool:
    try:
        InteractionService(None)
    except Exception:
        return False
    return True


if __name__ == "__main__":
    unittest.main()
