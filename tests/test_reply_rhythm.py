"""Her chat replies shouldn't all come out in the same shape."""

import json
import unittest
from pathlib import Path

from astrbot_plugin_simlife_world.core.reply_rhythm import recent_replies, rhythm_note

# four replies in a row from a real evening
SAME_SHAPE = [
    "早睡？现在才九点半，我这叫给自己留点喘气的工夫。\n\n倒是你，名单写好了没。",
    "实话就是没有，真让我点名，那得先有人干出点值得我记仇的事。\n\n你追着问了四回，比群里那帮人还执着。",
    "生气？那帮人连让我火大的本事都没有，顶多算吵。\n\n真让我上心，还是你这五遍追问。",
    "还没吃？那你打算拖到几点，直接跟晚饭一起算了？\n\n我这儿腊肠还没下锅。",
]


class Rhythm(unittest.TestCase):
    def test_the_real_evening_gets_a_note(self):
        note = rhythm_note(SAME_SHAPE, "当然是直接吃晚饭了", seed="u")
        self.assertIn("【这一条的说话节奏】", note)
        self.assertIn("还没吃？", note)
        self.assertTrue(any(word in note for word in ("一句", "几个字")))

    def test_varied_replies_get_nothing(self):
        varied = ["嗯", "行，忙你的。", "小孩至少还听话，你连杯子都得人催。\n\n行了，忙完记得关灯。", "晚安"]
        self.assertEqual(rhythm_note(varied, "我去洗澡了"), "")

    def test_a_plain_ack_is_answered_briefly(self):
        self.assertIn("随口应了一声", rhythm_note([], "行"))
        self.assertIn("随口应了一声", rhythm_note(SAME_SHAPE, "知道了"))
        self.assertNotIn("别分两段", rhythm_note(SAME_SHAPE, "知道了"))

    def test_good_night(self):
        self.assertIn("要去睡了", rhythm_note([], "晚安"))
        self.assertIn("要去睡了", rhythm_note([], "困了，先睡了"))

    def test_a_question_gets_an_answer(self):
        # a real model with her persona answered "中午吃什么好呢" with "老大，想吃啥？"
        self.assertIn("直接给一个具体的答案", rhythm_note([], "中午吃什么好呢"))
        self.assertIn("直接给一个具体的答案", rhythm_note([], "晚上去哪儿好"))
        # … and "在干嘛" with "在你先把自己收拾好再来打扰我"
        for asked in ("在干嘛", "你干嘛呢", "你吃了吗", "你现在心情怎么样"):
            self.assertIn("照实回答问题本身", rhythm_note([], asked), asked)
        for told in ("我去洗澡了", "不知道该干嘛", "今天吃了什么都忘了", "下班了"):
            self.assertEqual(rhythm_note([], told), "", told)
        # good night still wins
        self.assertNotIn("照实回答", rhythm_note([], "你睡了吗，我先睡了"))

    def test_an_unasked_status_tail_is_dropped(self):
        from astrbot_plugin_simlife_world.core.reply_rhythm import drop_status_tail

        # real replies from a local model
        self.assertEqual(drop_status_tail("试试那家新开的麻辣烫，味道不错。最近在画海报呢。", "中午吃什么好呢"), "试试那家新开的麻辣烫，味道不错。")
        self.assertEqual(drop_status_tail("别担心，准备充分就好。我正画一幅新稿呢。", "明天面试有点紧张"), "别担心，准备充分就好。")
        # asked about her, or the status is the whole reply: kept
        self.assertEqual(drop_status_tail("刚吃完。最近在画海报呢。", "在干嘛"), "刚吃完。最近在画海报呢。")
        self.assertEqual(drop_status_tail("在画海报呢。", "嗯"), "在画海报呢。")
        self.assertEqual(drop_status_tail("好啊。晚上一起吃火锅吧。", "嗯"), "好啊。晚上一起吃火锅吧。")
        self.assertEqual(drop_status_tail("行。我也忙着画稿呢。", "今天好累"), "行。我也忙着画稿呢。")  # rest too short

    def test_being_called_out_is_owned_up_to(self):
        # real chat: she said a pen-display drawing had to dry, then defended it twice
        for said in ("你不是用数位屏吗 怎么要等干", "？", "你自己问我醒着没", "睡蒙了是吧", "不对吧"):
            self.assertIn("别编更离谱的理由硬圆", rhythm_note([], said), said)
        self.assertNotIn("说不通", rhythm_note([], "今天好冷"))
        self.assertNotIn("说不通", rhythm_note([], "中午吃什么好呢"))
        from astrbot_plugin_simlife_world.core.reply_rhythm import question_note

        self.assertIn("说不通", question_note("怎么会有蒜味"))

    def test_a_group_question_gets_the_same_note_and_nothing_else(self):
        from astrbot_plugin_simlife_world.core.reply_rhythm import question_note

        # in a group a real model answered "晚上吃什么好呢" with "想吃点清淡的还是想吃点辣？"
        self.assertIn("直接给一个具体的答案", question_note("晚上吃什么好呢"))
        self.assertIn("照实回答问题本身", question_note("在干嘛"))
        self.assertEqual(question_note("下班了"), "")
        self.assertEqual(question_note("晚安"), "")
        # a real group reply to this ended "我也忙着画稿呢"
        tired = question_note("今天好累，加班到现在")
        self.assertIn("看起来很累", tired)
        self.assertIn("别顺带讲你自己在忙什么", tired)
        self.assertIn("跟着他一起高兴", question_note("面试过了！好开心"))
        self.assertEqual(question_note("没事了，好多了"), "")

    def test_good_night_loses_the_question_she_tacked_on(self):
        from astrbot_plugin_simlife_world.core.reply_rhythm import settle_good_night

        # a real reply to "晚安" from a local model
        self.assertEqual(settle_good_night("晚安，今天的画稿完成了吗？祝你有个好梦。", "晚安"), "晚安，祝你有个好梦。")
        self.assertEqual(settle_good_night("晚安。明天几点起，要不要我叫你？", "困了，先睡了"), "晚安。")
        self.assertEqual(settle_good_night("早点睡，明天还去面试吗？", "晚安啦"), "早点睡。")
        # nothing but the question: leave it, and leave other chats alone
        self.assertEqual(settle_good_night("这么早就睡？", "晚安"), "这么早就睡？")
        self.assertEqual(settle_good_night("吃了吗？", "下班了"), "吃了吗？")
        self.assertEqual(settle_good_night("晚安，做个好梦。", "晚安"), "晚安，做个好梦。")

    def test_his_own_sentence_is_not_read_back_to_him(self):
        from astrbot_plugin_simlife_world.core.reply_rhythm import tidy_opening

        # a real reply to "到公司了"
        self.assertEqual(tidy_opening("到公司了啊，今天都忙什么呢？", "到公司了"), "今天都忙什么呢？")
        self.assertEqual(tidy_opening("加班到现在啊，辛苦了。", "今天好累，加班到现在"), "辛苦了。")
        self.assertEqual(tidy_opening("老大下班了呀，路上慢点。", "下班了"), "路上慢点。")
        # two characters are an answer, not an echo; and something has to be left
        self.assertEqual(tidy_opening("好累啊，抱抱", "好累"), "好累啊，抱抱")
        self.assertEqual(tidy_opening("到公司了啊，嗯", "到公司了"), "到公司了啊，嗯")
        self.assertEqual(tidy_opening("今天风大，多穿点。", "到公司了"), "今天风大，多穿点。")

    def test_always_giving_orders(self):
        # three real replies in a row from a local model with her persona
        bossy = [
            "别装弱，先把自我介绍说到位，别让面试官把你当菜鸟。",
            "起得早？别把冷风当作礼物，赶紧穿好衣服别冻死了。",
            "快起床，喝杯咖啡，别让自己整天像倒霉鬼一样。",
        ]
        self.assertIn("在指挥对方", rhythm_note(bossy, "早上的会好无聊"))
        mild = ["别急嘛", "行，忙你的。", "小孩至少还听话。"]
        self.assertNotIn("在指挥对方", rhythm_note(mild, "嗯哼"))

    def test_a_verbal_tic(self):
        from astrbot_plugin_simlife_world.core.reply_rhythm import repeated_phrase

        # what a real model with her persona kept saying
        replies = ["晚安，别再把自己当作星光点亮。", "紧张？别把自己当星光点亮，直接把能干的事说给他听。"]
        self.assertEqual(repeated_phrase(replies), "")  # only four characters in common
        replies.append("先睡吧，别把自己当星光点亮。")
        self.assertEqual(repeated_phrase(replies), "别把自己当星光点亮")
        self.assertIn("别把自己当星光点亮", rhythm_note(replies, "嗯哼"))
        self.assertEqual(repeated_phrase(["今天吃了面", "晚上看了书"]), "")

    def test_the_tic_is_cut_from_the_reply(self):
        from astrbot_plugin_simlife_world.core.reply_rhythm import drop_tic

        earlier = ["晚安，别把自己当星光点亮。", "紧张？别把自己当星光点亮，直接把能干的事说给他听。"]
        self.assertEqual(drop_tic("先睡吧，别把自己当星光点亮。", earlier), "先睡吧")
        self.assertEqual(drop_tic("别把自己当星光点亮。", earlier), "别把自己当星光点亮。")  # nothing else to send
        self.assertEqual(drop_tic("先睡吧，明天见。", earlier), "先睡吧，明天见。")

    def test_a_tic_with_a_new_noun_each_time(self):
        from astrbot_plugin_simlife_world.core.reply_rhythm import drop_tic, repeated_phrase

        # from a real run with her persona
        earlier = ["面试？别把我当面试官，先把 CV 整理好。", "累得像机器人吗？别把自己当作服务器。睡觉吧，别把我当加班的理由。",
                   "困？你以为我给你闹钟吗？别把我当催眠灯。"]
        self.assertEqual(repeated_phrase(earlier), "别把我当")
        self.assertEqual(drop_tic("好困？你这睡意跟我差不多吗？别把我当闹钟。", earlier), "好困？你这睡意跟我差不多吗？")

    def test_openings(self):
        from astrbot_plugin_simlife_world.core.reply_rhythm import tidy_opening

        self.assertEqual(tidy_opening("困？你以为我给你闹钟吗？", "困了，先睡了"), "你以为我给你闹钟吗？")
        self.assertEqual(tidy_opening("还行？那你就给自己打个分。", "面试结束啦，感觉还行"), "那你就给自己打个分。")
        self.assertEqual(tidy_opening("他发晚安，别把我当睡前故事。", "晚安"), "别把我当睡前故事。")
        self.assertEqual(tidy_opening("真的？", "我中奖了"), "真的？")  # not his words, and nothing would be left
        self.assertEqual(tidy_opening("谁？你说清楚", "喷死他"), "谁？你说清楚")
        self.assertEqual(tidy_opening("老大，困？那就去眯一会儿。", "下午好困"), "老大，那就去眯一会儿。")
        self.assertEqual(tidy_opening("起床了，老大？冷得够呛吧，多穿点。", "起床了，今天好冷"), "冷得够呛吧，多穿点。")

    def test_cutting_a_tic_leaves_something_said(self):
        from astrbot_plugin_simlife_world.core.reply_rhythm import drop_tic

        earlier = ["别怕，面试官肯定被你这鲸鱼尾巴的光芒吸引。", "冷得像被鲸鱼尾巴夹住了？", "困得像被鲸鱼尾巴压住了？"]
        reply = "早安，老大，今天又想被我这鲸鱼尾巴光芒照见吗？"
        self.assertEqual(drop_tic(reply, earlier), reply)  # "早安，老大" alone would be an empty shell

    def test_reads_assistant_turns_from_the_request(self):
        contexts = [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": [{"type": "text", "text": "嗯"}]},
            {"role": "assistant", "content": None, "tool_calls": []},
            {"role": "assistant", "content": "在"},
        ]
        self.assertEqual(recent_replies(contexts), ["嗯", "在"])

    def test_switch_is_in_the_schema(self):
        schema = json.loads((Path(__file__).resolve().parents[1] / "_conf_schema.json").read_text(encoding="utf-8"))
        self.assertTrue(schema["interaction_settings"]["items"]["reply_rhythm_enable"]["default"])


class Hook(unittest.TestCase):
    def run_hook(self, umo, config=None):
        from types import SimpleNamespace

        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        plugin = object.__new__(SimLifeWorldPlugin)
        plugin.config = config or {}
        event = SimpleNamespace(unified_msg_origin=umo, get_message_str=lambda: "当然是直接吃晚饭了")
        req = SimpleNamespace(
            contexts=[{"role": "assistant", "content": reply} for reply in SAME_SHAPE],
            extra_user_content_parts=[],
        )
        class Part:
            def __init__(self, text):
                self.text = text

            def mark_as_temp(self):
                return self

        from unittest import mock

        with mock.patch("astrbot_plugin_simlife_world.core.mixins.hooks.TextPart", Part):
            plugin._add_rhythm_note(event, req)
        return [part.text for part in req.extra_user_content_parts]

    def test_private_chat_gets_the_note(self):
        parts = self.run_hook("qq:FriendMessage:1")
        self.assertEqual(len(parts), 1)
        self.assertIn("【这一条的说话节奏】", parts[0])

    def test_group_and_switched_off(self):
        self.assertEqual(self.run_hook("qq:GroupMessage:1"), [])
        off = {"interaction_settings": {"reply_rhythm_enable": False}}
        self.assertEqual(self.run_hook("qq:FriendMessage:1", off), [])


if __name__ == "__main__":
    unittest.main()
