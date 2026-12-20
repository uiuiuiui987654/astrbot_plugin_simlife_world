"""Audit 2, reply text: post-processing must not cut or mangle natural replies."""

import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

from astrbot_plugin_simlife_world.core import example_copy, group_recall
from astrbot_plugin_simlife_world.core.mixins.group_chat import GroupChatMixin
from astrbot_plugin_simlife_world.core.reply_rhythm import (
    drop_body_tail,
    drop_meta,
    drop_status_tail,
    question_note,
    rhythm_note,
    says_good_night,
    settle_good_night,
    strip_speaker_label,
    tidy_opening,
)


class PokeResidue(unittest.TestCase):  # reply-postprocess#1
    def test_her_own_words_stay(self):
        hum = GroupChatMixin._humanize_reply
        self.assertEqual(hum("你戳了我好几下了，有事？", "[戳一戳]"), "你戳了我好几下了，有事？")
        self.assertEqual(hum("刚才你戳了我一下，干嘛呀"), "刚才你戳了我一下，干嘛呀")

    def test_transcript_residue_goes(self):
        hum = GroupChatMixin._humanize_reply
        self.assertEqual(hum("你戳了戳我(ID:123456)\n干嘛呀"), "干嘛呀")
        self.assertNotIn("ID", hum("你戳了戳我（ID：123456），怎么了"))


class StatusTail(unittest.TestCase):  # reply-postprocess#2
    def test_orders_praise_and_wishes_stay(self):
        for reply, said in (
            ("这么晚了还没走。赶紧回家！", "还在加班"),
            ("这么晚了还没走。赶快回家吧！", "还在加班"),
            ("这只猫好可爱。画得真好！", "看我画的"),
            ("作业多就慢慢来。写完早点睡！", "作业好多"),
            ("今天辛苦啦。做个好梦。", "晚安"),
            ("这道题挺难的。做完记得检查。", "在写作业"),
        ):
            with self.subTest(reply=reply):
                self.assertEqual(drop_status_tail(reply, said), reply)

    def test_her_status_is_still_cut(self):
        self.assertEqual(drop_status_tail("试试那家新开的麻辣烫，味道不错。最近在画海报呢。", "中午吃什么好呢"), "试试那家新开的麻辣烫，味道不错。")
        self.assertEqual(drop_status_tail("别担心，准备充分就好。我正画一幅新稿呢。", "明天面试有点紧张"), "别担心，准备充分就好。")
        self.assertEqual(drop_status_tail("别担心，准备充分就好。在赶稿。", "明天面试有点紧张"), "别担心，准备充分就好。")
        self.assertEqual(drop_status_tail("别担心，准备充分就好。画海报呢。", "明天面试有点紧张"), "别担心，准备充分就好。")


class GoodNight(unittest.TestCase):  # reply-postprocess#3
    def test_past_sleep_is_not_good_night(self):
        for said in ("我睡了一下午，现在才醒", "昨晚我先睡了，没看到你消息", "刚醒，我睡了十个小时", "他早就去睡了"):
            with self.subTest(said=said):
                self.assertFalse(says_good_night(said))
                self.assertNotIn("要去睡了", rhythm_note([], said))
        self.assertEqual(
            settle_good_night("睡这么久？头疼不疼？起来喝点水。", "我睡了一下午，现在才醒"),
            "睡这么久？头疼不疼？起来喝点水。",
        )
        self.assertTrue(question_note("我睡了一下午，你在干嘛"))

    def test_real_good_nights(self):
        for said in ("晚安", "困了，先睡了", "我先睡了，明天说", "那我先睡了哦", "我去睡了哈", "昨天没睡好，晚安"):
            with self.subTest(said=said):
                self.assertTrue(says_good_night(said))
        self.assertIn("要去睡了", rhythm_note([], "我先睡了，明天说"))


class FollowUpQuestions(unittest.TestCase):  # reply-postprocess#4
    def test_follow_ups_stay(self):
        for reply, said in (
            ("感冒严重吗？多喝热水。", "我感冒了"),
            ("面试怎么样？紧张不紧张。", "我今天去面试了"),
            ("火锅好吃吗？我也想吃", "今天吃火锅了"),
            ("发烧几度啊？赶紧吃药。", "我发烧了"),
        ):
            with self.subTest(reply=reply):
                self.assertEqual(tidy_opening(reply, said), reply)

    def test_real_echoes_still_go(self):
        self.assertEqual(tidy_opening("感冒了？严重吗？多喝热水。", "我感冒了"), "严重吗？多喝热水。")
        self.assertEqual(tidy_opening("好困？去睡", "下午好困"), "去睡")


class MirroredGreeting(unittest.TestCase):  # reply-postprocess#5, nat-postprocess#B1
    def test_mirrors_are_kept(self):
        hum = GroupChatMixin._humanize_reply
        for reply, said in (("晚安～", "晚安"), ("晚安～", "晚安！"), ("早安！", "早安"), ("想你了", "想你了"),
                            ("爱你", "爱你"), ("新年快乐！", "新年快乐"), ("哈哈哈", "哈哈哈")):
            with self.subTest(reply=reply):
                self.assertEqual(hum(reply, said), reply)

    def test_parroting_still_guarded(self):
        hum = GroupChatMixin._humanize_reply
        self.assertEqual(hum("今天加班到十点好累啊", "今天加班到十点，好累啊"), "嗯。")
        self.assertEqual(hum("在吗", "在吗"), "嗯。")


class InCharacterMeta(unittest.TestCase):  # reply-postprocess#6
    def test_in_character_words_stay(self):
        for reply in ("什么人设不人设的，我本来就这样。", "角色扮演？你又想玩什么花样。行吧，陪你。", "哈哈，我人设是温柔的那种好吗。"):
            with self.subTest(reply=reply):
                self.assertEqual(drop_meta(reply), reply)

    def test_narration_still_goes(self):
        self.assertEqual(drop_meta("根据她的人设，我会这样回复：面试而已，你慌什么。"), "面试而已，你慌什么。")
        self.assertEqual(drop_meta("以下是根据她性格特点设计的回复："), "")
        self.assertEqual(drop_meta("在这段角色扮演中我会保持冷淡。面试而已。"), "面试而已。")


class TrimChatFlow(unittest.TestCase):  # reply-postprocess#7, #8, nat-postprocess#B3
    trim = staticmethod(GroupChatMixin._trim_chat_flow)

    def test_her_questions_are_not_nagging(self):
        self.assertEqual(self.trim("好呀。去哪家吃？", "周末一起吃饭吧"), "好呀。去哪家吃？")
        self.assertEqual(self.trim("好啊。对了，你吃饭没？", "我到家了"), "好啊。对了，你吃饭没？")
        self.assertEqual(self.trim("嗯嗯。把照片发我看看？", "我今天去海边了"), "嗯嗯。把照片发我看看？")

    def test_orders_still_cut(self):
        self.assertEqual(self.trim("早点睡。别熬夜了。记得喝水。", "我还在加班"), "早点睡。记得喝水。")
        self.assertEqual(self.trim("好。你倒是先去睡？", "我还在加班"), "好。")

    def test_line_breaks_are_kept(self):
        self.assertEqual(self.trim("好啊\n那明天见", "周末出去玩不"), "好啊\n那明天见")
        self.assertEqual(self.trim("好啊。那明天见。", "周末出去玩不"), "好啊。那明天见。")
        self.assertEqual(self.trim("早点睡。\n别熬夜了。\n记得喝水。", "我还在加班"), "早点睡。\n记得喝水。")

    def test_repeated_marks_are_one_sentence(self):
        self.assertEqual(self.trim("哈？？你认真的？？", "随便聊聊"), "哈？？你认真的？？")
        self.assertEqual(self.trim("才不要。。你自己去。", ""), "才不要。。你自己去。")
        self.assertEqual(self.trim("什么？？？你再说一遍？", ""), "什么？？？你再说一遍？")
        self.assertEqual(self.trim("哈？你认真的？真的假的。我不信。再说一遍。", ""), "哈？你认真的？真的假的。我不信。")


class BodyTail(unittest.TestCase):  # reply-postprocess#9
    def test_scene_words_are_not_her_body(self):
        for reply in (
            "挺好看的。背景还行，人物有点僵。",
            "好啊，那就这么定了。回头再说，差不多就这样。",
            "这张构图不错。镜头有点僵，光还行。",
            "嗯嗯，我知道了。里头的馅儿还行。",
            "可以啊。头像换了挺好，还行。",
        ):
            with self.subTest(reply=reply):
                self.assertEqual(drop_body_tail(reply, "我画了张画给你看看"), reply)

    def test_her_body_is_still_cut(self):
        self.assertEqual(drop_body_tail("好的呀。头还有点疼。", "在干嘛"), "好的呀。")
        self.assertEqual(drop_body_tail("好的呀。后背有点酸。", "在干嘛"), "好的呀。")


PAIRS = """主人：今天上班真的好累啊。
小雨：先歇一会儿，今晚我陪你。
主人：中午吃什么比较好呢。
小雨：吃碗热汤面吧，我也想吃了。
主人：明天要面试有点紧张。
小雨：准备了这么久，相信自己呀。
"""


class ExampleSpeaker(unittest.TestCase):  # reply-postprocess#10
    def test_attribute_lines_do_not_shift_alternation(self):
        for intro in ("你是小雨，一个爱看书的女孩。\n性格：温柔\n", "性格：温柔\n爱好：看书\n", "姓名：小雨\n"):
            with self.subTest(intro=intro):
                lines = example_copy.example_lines(intro + PAIRS)
                self.assertIn("先歇一会儿，今晚我陪你。", lines)
                self.assertNotIn("今天上班真的好累啊。", lines)
                self.assertTrue(example_copy.copied("准备了这么久，相信自己呀。", lines))


class GroupRecallOrder(unittest.TestCase):  # reply-postprocess#11
    def test_newest_lines_across_groups(self):
        owner = "10001"
        group_a = [{"role": "user", "content": "[2026-11-10 周二 21:50:00] 阿杰(ID:10001): 在吗\n"
                    "[2026-11-10 周二 21:52:00] 小林(ID:222): 臭月月"}]
        lines = ["[2026-11-10 周二 09:00:00] 阿杰(ID:10001): 早"]
        lines += [f"[2026-11-10 周二 09:{minute:02d}:00] 群友{minute}(ID:3{minute:03d}): 早上好{minute}" for minute in range(1, 15)]
        group_b = [{"role": "user", "content": "\n".join(lines)}]
        entries = group_recall.parse(group_a) + group_recall.parse(group_b)
        note = group_recall.note(entries, owner, datetime(2026, 11, 10, 22, 0), "群里谁骂你了")
        self.assertIn("臭月月", note)
        self.assertNotIn("09:01", note)
        stamps = [line[2:13] for line in note.splitlines() if line.startswith("- ")]
        self.assertEqual(stamps, sorted(stamps))


class GroupPrivacyCommute(unittest.TestCase):  # reply-postprocess#12
    def test_care_about_his_commute_stays(self):
        flt = GroupChatMixin._filter_group_reply
        self.assertEqual(flt("回家路上小心点，别淋雨。", user_text="我下班了"), "回家路上小心点，别淋雨。")
        self.assertEqual(flt("回家路上小心点，别淋雨。", user_text="刚出公司"), "回家路上小心点，别淋雨。")
        self.assertEqual(flt("我在家里画画呢。"), "这个就不在群里说了。")


class GoodNightGreetingOpening(unittest.TestCase):  # nat-postprocess#B2
    def test_greeting_is_not_an_echo(self):
        self.assertEqual(tidy_opening("晚安呀，明天还要早起吗？", "晚安"), "晚安呀，明天还要早起吗？")
        self.assertEqual(settle_good_night(tidy_opening("晚安呀，明天还要早起吗？", "晚安"), "晚安"), "晚安呀。")
        self.assertEqual(settle_good_night(tidy_opening("好梦呀，明天还画吗？", "晚安，好梦"), "晚安，好梦"), "好梦呀。")
        self.assertEqual(tidy_opening("好困呀，先补个睡，别熬到夜里。", "下午好困"), "先补个睡，别熬到夜里。")
        self.assertEqual(settle_good_night("这么早就睡？", "晚安"), "这么早就睡？")


class SpeakerLabel(unittest.TestCase):  # nat-postprocess#B6
    def test_ordinary_colon_leadins_are_kept(self):
        for value in ("三个字：不可能。", "说实话：我有点想你。", "一句话：别熬夜。", "我觉得：挺好的。",
                      "你知道吗：今天有雪。", "链接我看了：https://b23.tv/abc123 这个up主挺有意思的。"):
            with self.subTest(value=value):
                self.assertEqual(strip_speaker_label(value), value)

    def test_names_are_still_stripped(self):
        self.assertEqual(strip_speaker_label("月月：早安～\n月月：今天降温了"), "早安～\n今天降温了")
        self.assertEqual(strip_speaker_label("月月：困就睡呗。月月：省得浪费时间。"), "困就睡呗。省得浪费时间。")
        self.assertEqual(strip_speaker_label("小雨：早。", names=("月月",)), "小雨：早。")
        self.assertEqual(strip_speaker_label("说说：早。", names=("说说",)), "早。")


class GroupLifeLine(unittest.TestCase):  # nat-prompts#B3
    def context(self, needs):
        class Probe(GroupChatMixin):
            def _life_needs(self, plan, now):
                return needs

        return Probe()._group_life_context(None, datetime(2026, 11, 11, 12, 0))

    def test_no_doubled_titles_or_bare_health(self):
        labels = {"energy": "正常", "satiety": "正常", "hygiene": "清爽", "hydration": "水分充足",
                  "mood": "心情不错", "willingness": "正常", "health": "状态不错"}
        text = self.context({"labels": labels, "illness_label": "健康", "sick": False, "recovering": False})
        for bad in ("水分水分", "心情心情", "；健康；", "；健康\n"):
            self.assertNotIn(bad, text)
        self.assertIn("水分充足", text)

    def test_sick_is_said_once(self):
        text = self.context({"labels": {"mood": "低落"}, "illness_label": "生病中", "sick": True})
        self.assertEqual(text.count("生病中"), 1)


class GroupTopicTime(unittest.TestCase):  # nat-proactive#B3
    def plugin(self, tmp):
        from astrbot_plugin_simlife_world.core.interaction import is_repetitive

        class Probe(GroupChatMixin):
            pass

        plugin = Probe()
        plugin.data_dir = Path(tmp)
        plugin.interactions = SimpleNamespace(is_repetitive=is_repetitive)
        return plugin

    def write_event(self, tmp, summary):
        events = {"personas": {"p": {"2026-11-11": {"date": "2026-11-11", "title": "t", "summary": summary}}}}
        (Path(tmp) / "world_events.json").write_text(json.dumps(events, ensure_ascii=False), encoding="utf-8")

    def test_sunset_not_told_in_the_morning(self):
        with tempfile.TemporaryDirectory() as tmp:
            summary = "傍晚的云烧成橘红色，站在窗边看了很久。"
            self.write_event(tmp, summary)
            plugin = self.plugin(tmp)
            self.assertEqual(plugin._group_topic("p", datetime(2026, 11, 11, 9, 30), []), "")
            self.assertEqual(plugin._group_topic("p", datetime(2026, 11, 11, 18, 0), []), summary)

    def test_evening_event_waits_for_evening(self):
        with tempfile.TemporaryDirectory() as tmp:
            summary = "晚上隔壁传来断断续续的钢琴声，弹得不太熟。"
            self.write_event(tmp, summary)
            plugin = self.plugin(tmp)
            self.assertEqual(plugin._group_topic("p", datetime(2026, 11, 11, 10, 0), []), "")
            self.assertEqual(plugin._group_topic("p", datetime(2026, 11, 11, 20, 0), []), summary)

    def test_sunny_encounter_not_told_at_night(self):
        from astrbot_plugin_simlife_world.core import life_memory

        with tempfile.TemporaryDirectory() as tmp:
            life_memory.remember(Path(tmp), "p", date(2026, 11, 11), "15:00", "encounter",
                                 "路过小区围墙时，那只常见的橘猫正趴在墙头晒太阳", key="encounter:15:00")
            plugin = self.plugin(tmp)
            self.assertEqual(plugin._group_topic("p", datetime(2026, 11, 11, 16, 0), []), "那只常见的橘猫正趴在墙头晒太阳")
            self.assertEqual(plugin._group_topic("p", datetime(2026, 11, 11, 20, 30), []), "")


class PrivateHook(unittest.TestCase):  # reply-postprocess#5 / #7 through the whole private-chat hook
    def send(self, reply, said):
        import asyncio

        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        plugin = object.__new__(SimLifeWorldPlugin)
        plugin.config = {}
        plugin.data_dir = None
        extras = {"simlife_recent_replies": []}
        event = SimpleNamespace(
            unified_msg_origin="qq:FriendMessage:7", get_message_str=lambda: said,
            get_extra=lambda key, default=None: extras.get(key, default), set_extra=extras.__setitem__,
        )
        response = SimpleNamespace(completion_text=reply)
        asyncio.run(plugin._do_track_delayed_llm_response(event, response))
        return response.completion_text

    def test_hook(self):
        self.assertEqual(self.send("晚安～", "晚安"), "晚安～")
        self.assertEqual(self.send("好呀。去哪家吃？", "周末一起吃饭吧"), "好呀\n去哪家吃？")
        self.assertEqual(self.send("什么人设不人设的，我本来就这样。", "你这人设崩了啊"), "什么人设不人设的，我本来就这样")


if __name__ == "__main__":
    unittest.main()
