"""真实模型（本地 deepseek-r1 / gpt-oss）跑出来的回复问题，以及被误删的正常回复。"""
import unittest
from datetime import datetime, timedelta

from tests import astrbot_stub  # noqa: F401
from tests.test_audit2_proactive import attempt_host
from tests.test_proactive_concurrency import FRIEND, PERSONA, PLAN, host, writer
from tests.test_window_retry import host as window_host

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from astrbot_plugin_simlife_world.core import generator, group_recall, life_memory, message_generator, reply_rhythm as rr, schedule_repair, sleep_talk
from astrbot_plugin_simlife_world.core.mixins import scheduling
from astrbot_plugin_simlife_world.core.mixins.proactive import MODEL_FAILED, ModelCallFailed
from astrbot_plugin_simlife_world.core.mixins.group_chat import GroupChatMixin as Chat


class KeptReplies(unittest.TestCase):
    def test_the_answer_to_his_question_is_not_an_echo(self):
        for said, reply in (
            ("你喜欢我吗", "喜欢啊，不喜欢谁搭理你这么久。"),
            ("你到公司了吗", "到公司了，刚坐下。"),
            ("你爱不爱我", "爱啊，不然图你什么。"),
            ("你在不在家", "在家啊，窝着呢。"),
            ("你猜我今天遇到谁了", "谁？前任？高中同学？"),
            ("我爱你", "我爱你，早点回来。"),
        ):
            self.assertEqual(rr.tidy_opening(reply, said), reply)

    def test_reading_his_statement_back_is_still_cut(self):
        self.assertEqual(rr.tidy_opening("到公司了啊，今天都忙什么呢？", "到公司了"), "今天都忙什么呢？")
        self.assertEqual(rr.tidy_opening("好困呀，先补个觉。", "下午好困"), "先补个觉。")
        self.assertEqual(rr.tidy_opening("晚上吃什么好呢？饺子怎么样？", "晚上吃什么好呢"), "饺子怎么样？")

    def test_line_breaks_survive(self):
        self.assertEqual(rr.drop_meta("吃火锅。\n你来不来。"), "吃火锅。\n你来不来。")
        self.assertEqual(rr.drop_meta("以下是她的回复：月月啊。\n还能是谁。"), "月月啊。\n还能是谁。")

    def test_lists_are_not_speaker_labels(self):
        for text in ("早饭：小米粥。午饭：排骨。", "红色：显白。蓝色：耐脏。"):
            self.assertEqual(rr.strip_speaker_label(text), text)
        self.assertEqual(rr.strip_speaker_label("你：早。"), "早。")

    def test_help_is_not_cut_to_three_sentences(self):
        reply = "看了。第三条违约金写得太狠，别签。第五条也有坑，让他们改。还有，盖章前再核一遍日期。"
        self.assertEqual(Chat._trim_chat_flow(reply, "帮我看看这个合同"), reply)
        chat = "今天风好大。楼下的猫又来了。它胖了一圈。我喂了点粮。它没理我。"
        self.assertEqual(Chat._trim_chat_flow(chat, "外面怎么样啊").count("。"), 3)


class RealModelArtefacts(unittest.TestCase):
    def test_quotes_around_the_whole_reply(self):
        self.assertEqual(rr.unwrap_quotes("「早呀。」"), "早呀。")
        self.assertEqual(rr.unwrap_quotes("「今天穿的是白色连衣裙。"), "今天穿的是白色连衣裙。")
        for text in ("在看「夜航西飞」。", "他说「今天不行」", "「甲」和「乙」"):
            self.assertEqual(rr.unwrap_quotes(text), text)

    def test_the_same_clause_twice(self):
        self.assertEqual(
            rr.drop_repeats("我这儿前台呢，刚泡了杯咖啡提神。老大到公司啦，我这儿前台呢，刚泡了杯咖啡提神。"),
            "我这儿前台呢，刚泡了杯咖啡提神。老大到公司啦。",
        )
        for text in ("别怕别怕，有我在呢，有我在呢。", "https://example.com/a，https://example.com/a"):
            self.assertEqual(rr.drop_repeats(text), text)

    def test_asking_him_what_he_just_said(self):
        self.assertEqual(rr.drop_echo_question("路上注意安全～刚码完字，你下班啦？", "下班了"), "路上注意安全～刚码完字。")
        for said, reply in (
            ("我想吃火锅", "走啊，今晚就去。你想吃火锅还是烤肉？"),
            ("你下班了吗", "下了。你下班了吗？"),
            ("我买了新键盘", "不错。什么轴的？"),
        ):
            self.assertEqual(rr.drop_echo_question(reply, said), reply)

    def test_his_title_in_front_of_every_reply(self):
        every = ["老大，先喝点水。", "吃了，你呢？", "老大，早点睡。"]
        self.assertEqual(rr.drop_address_opener("老大，面试别紧张。", every), "面试别紧张。")
        self.assertEqual(rr.drop_address_opener("老大，面试别紧张。", every[1:]), "老大，面试别紧张。")
        self.assertEqual(rr.drop_address_opener("老大，嗯。", every), "老大，嗯。")
        self.assertEqual(rr.drop_address_opener("面试别紧张，老大。", every), "面试别紧张，老大。")

    def test_analysis_headings_and_bold(self):
        cleaned = rr.drop_meta(Chat._humanize_reply("好的，现在分析月月对他的回应：**月月的回应：**\n饺子吧。", "中午吃什么"))
        self.assertEqual(cleaned.strip(), "饺子吧。")


class BusyAndGreetings(unittest.TestCase):
    def test_talk_later_is_not_asked_for_every_time(self):
        item = SimpleNamespace(state="busy", availability="low", activity="洗碗")
        first, again = sleep_talk.busy_note(item), sleep_talk.busy_note(item, put_off_before=True)
        self.assertIn("不必每次都说", first)
        self.assertIn("这条别再说", again)
        self.assertIn("先好好接住", again)
        self.assertTrue(sleep_talk.put_off(["累了吧，等我把碗盘收完再聊。"]))
        self.assertFalse(sleep_talk.put_off(["再来一碗。", "好吃吗？"]))
        self.assertFalse(sleep_talk.put_off(["忙完找你。", "好。", "行。", "嗯。"]))

    def test_greetings_at_the_wrong_hour(self):
        for text, hour, wrong in (
            ("早安，老大，听轻音乐的我正等你。", 12, "早安"),
            ("老大，早上好。", 15, "早上好"),
            ("晚安，做个好梦。", 10, "晚安"),
            ("早安，老大。", 8, ""),
            ("晚安，老大。", 23, ""),
            ("晚上好啊。", 19, ""),
            ("他早上还跟我说早安呢。", 14, ""),
        ):
            self.assertEqual(message_generator.wrong_hour(text, hour), wrong, (text, hour))


class ModelFailure(unittest.IsolatedAsyncioTestCase):
    """模型出错时，主动消息不能悄悄丢掉时间点，也不能重复发。"""

    async def test_writing_fails_before_anything_is_sent(self):
        async def deliver(*_args, **_kwargs):
            raise ModelCallFailed("HTTP 500")

        plugin = attempt_host(deliver)
        self.assertEqual(
            await plugin._attempt_unsolicited(FRIEND, PERSONA, PLAN, "intent", "window"), (False, MODEL_FAILED)
        )

    async def test_deliver_marks_the_model_error(self):
        async def broken(**_kwargs):
            raise RuntimeError("HTTP 500: prediction aborted")

        plugin = writer(host(), broken)
        with self.assertRaises(ModelCallFailed):
            await plugin._deliver(FRIEND, PERSONA, PLAN, "intent", 0, 0)

    def test_the_window_is_tried_again_soon(self):
        plugin = window_host()
        self.assertTrue(plugin._should_retry_window(FRIEND, MODEL_FAILED))
        run_at = plugin._window_retry_run_at(FRIEND, PLAN, MODEL_FAILED)
        self.assertLessEqual(run_at - plugin._now(), timedelta(minutes=21))
        self.assertNotIn(MODEL_FAILED, scheduling.IDLE_STOP_REASONS)


class MissingNight(unittest.TestCase):
    def day(self, *rows):
        return [
            {"id": f"t{n}", "start": start, "end": end, "activity": what, "state": state, "availability": "normal", "location": where}
            for n, (start, end, what, state, where) in enumerate(rows)
        ]

    def test_the_night_before_is_filled_in(self):
        timeline = self.day(("07:00", "22:30", "过日子", "available", "家"), ("22:30", "24:00", "睡觉", "sleep", "卧室"))
        schedule_repair.repair(timeline, [])
        self.assertEqual(
            [(i["start"], i["end"], i["state"]) for i in timeline],
            [("00:00", "07:00", "sleep"), ("07:00", "22:30", "available"), ("22:30", "24:00", "sleep")],
        )
        self.assertEqual(timeline[0]["location"], "卧室")

    def test_a_night_written_as_one_block(self):
        timeline = self.day(("07:00", "22:30", "过日子", "available", "家"), ("22:30", "07:00", "睡觉", "sleep", "卧室"))
        schedule_repair.repair(timeline, [])
        self.assertEqual((timeline[0]["end"], timeline[-1]["end"]), ("07:00", "24:00"))

    def test_real_holes_are_left_to_the_validators(self):
        for rows in (
            (("14:00", "22:30", "过日子", "available", "家"), ("22:30", "24:00", "睡觉", "sleep", "卧室")),
            (("07:00", "22:30", "过日子", "available", "家"), ("22:30", "24:00", "画画", "focus", "书房")),
        ):
            timeline = self.day(*rows)
            schedule_repair.repair(timeline, [])
            self.assertEqual(len(timeline), 2)


class GroupFragments(unittest.IsolatedAsyncioTestCase):
    GROUP = "aiocqhttp:GroupMessage:7"

    async def send(self, written, filtered):
        async def write(**_kwargs):
            return written

        plugin = writer(host(), write)
        plugin.config["group_settings"] = {"share_life_enable": True}
        plugin._group_life_context = Mock(return_value="")
        plugin._group_topic = Mock(return_value="邻居家的猫")
        plugin._group_sharing_enabled = lambda: True
        plugin._filter_group_reply = lambda _text, **_kw: filtered
        plugin._send_text = AsyncMock(return_value=True)
        with patch.object(life_memory, "mark_shared"):
            try:
                await plugin._deliver(self.GROUP, PERSONA, PLAN, "intent", 0, 0)
            except AttributeError:
                pass  # bookkeeping after the send is not wired up here
        return plugin._send_text.await_count

    async def test_a_message_that_lost_its_opening_is_not_sent(self):
        left = "像极了刚醒过来的可爱小宝宝。"
        self.assertEqual(await self.send("窝在沙发上打盹，" + left, left), 0)

    async def test_whole_messages_are_sent(self):
        for text in ("巷口新开了一家面馆，汤头熬得很浓。", "像海面起了雾一样，早餐摊的蒸笼全是白气。"):
            self.assertEqual(await self.send(text, text), 1, text)


class GroupRecallLabels(unittest.TestCase):
    def entry(self, minute, who, text, group=0):
        return {"at": datetime(2026, 11, 24, 20, minute), "who": who, "id": who, "text": text, "her": False, "exact": True, "group": group}

    def test_lines_from_two_groups_are_told_apart(self):
        now = datetime(2026, 11, 24, 20, 30)
        both = [self.entry(1, "小王", "开黑吗"), self.entry(2, "老李", "下班没", 1), self.entry(3, "小王", "快来")]
        note = group_recall.note(both, "1", now, "群里在聊什么")
        self.assertIn("A群 小王：开黑吗", note)
        self.assertIn("B群 老李：下班没", note)
        one = group_recall.note(both[:1], "1", now, "群里在聊什么")
        self.assertNotIn("A群", one)
        self.assertIn("小王：开黑吗", one)


class ContextOverflow(unittest.TestCase):
    def test_errors_that_a_retry_cannot_fix(self):
        for text in (
            'HTTP 400: {"error":"request (11288 tokens) exceeds the available context size (8192 tokens)"}',
            "This model's maximum context length is 8192 tokens",
            "context_length_exceeded",
            "输入超过上下文长度限制",
        ):
            self.assertTrue(generator._CONTEXT_OVERFLOW.search(text), text)
        self.assertFalse(generator._CONTEXT_OVERFLOW.search("timeline item 3 overlaps item 4"))


if __name__ == "__main__":
    unittest.main()
