"""Audit 2 wave 2, reply text: greetings back, the sentence cap, short-ack closers, lead-ins,
"me too" tails, the generic question note and the camera / group-tool follow-ups."""

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from astrbot_plugin_simlife_world.core import camera_events, her_name
from astrbot_plugin_simlife_world.core.mixins.group_chat import GroupChatMixin
from astrbot_plugin_simlife_world.core.reply_rhythm import (
    drop_status_tail,
    drop_tic,
    greets,
    rhythm_note,
    settle_good_night,
    strip_speaker_label,
    tidy_opening,
)

MORNINGS = ["老大早安～", "老大早安，起这么早？", "老大早安，太阳晒屁股了。"]


class GreetingBack(unittest.TestCase):  # nat-postprocess#P1
    def test_greets(self):
        for said in ("早", "早呀", "早上好呀，今天好冷", "下午好，今天好困", "困了，先睡了", "好梦"):
            with self.subTest(said=said):
                self.assertTrue(greets(said))
        for said in ("早点睡", "下午好困", "在吗", "早餐吃啥"):
            with self.subTest(said=said):
                self.assertFalse(greets(said))

    def test_tidy_opening_keeps_the_greeting(self):
        for reply, said in (
            ("早上好呀，今天降温了。", "早上好"),
            ("中午好呀，吃了没？", "中午好"),
            ("下午好呀，在忙吗？", "下午好"),
            ("晚安呀，明天还要早起吗？", "晚安"),
        ):
            with self.subTest(reply=reply):
                self.assertEqual(tidy_opening(reply, said), reply)
        self.assertEqual(settle_good_night(tidy_opening("晚安呀，明天还要早起吗？", "晚安"), "晚安"), "晚安呀。")
        # still cut: his own words read back
        self.assertEqual(tidy_opening("好困呀，先补个睡，别熬到夜里。", "下午好困"), "先补个睡，别熬到夜里。")
        self.assertEqual(settle_good_night("这么早就睡？", "晚安"), "这么早就睡？")

    def test_drop_tic_keeps_a_greeting_back(self):
        self.assertEqual(drop_tic("老大早安，今天降温了。", MORNINGS, greeted=True), "老大早安，今天降温了。")
        self.assertEqual(
            drop_tic("老大早安，在画画呢，手都酸了。", MORNINGS, greeted=greets("在干嘛")), "在画画呢，手都酸了。"
        )

    def test_note_does_not_forbid_the_greeting_back(self):
        self.assertNotIn("老大早安", rhythm_note(MORNINGS, "早"))
        self.assertIn("「老大早安」", rhythm_note(MORNINGS, "在干嘛"))

    def test_echo_guard(self):
        hum = GroupChatMixin._humanize_reply
        self.assertEqual(hum("晚安", "晚安"), "晚安")
        self.assertEqual(hum("早！", "早"), "早！")
        self.assertEqual(hum("早呀～", "早呀"), "早呀～")
        self.assertEqual(hum("中午好", "中午好"), "中午好")
        self.assertEqual(hum("在吗", "在吗"), "嗯。")


class SentenceCap(unittest.TestCase):  # nat-postprocess#P2
    trim = staticmethod(GroupChatMixin._trim_chat_flow)

    def test_kept_whole(self):
        for reply, said in (
            ("哈？？你认真的？？", "我辞职了"),
            ("真的？！那太好了！", "我升职了"),
            ("才不要。。你自己去。", "帮我拿快递"),
            ("好\n马上来", "快点"),
            ("1. 牛奶\n2. 鸡蛋\n3. 面包", "冰箱缺啥"),
            ("可以啊。不过得等我把这张画完。大概还要半小时吧。", "陪我打游戏"),
            ("又被压榨到这个点。先吃口东西，别饿着肚子瘫床上。", "加班到现在"),
            ("辛苦了。先去吃点东西吧。", "好累"),
            ("“好吧。”她说。", "嗯嗯"),
        ):
            with self.subTest(reply=reply):
                self.assertEqual(self.trim(reply, said), reply)

    def test_cap_and_cuts(self):
        self.assertEqual(self.trim("嗯。我刚洗完澡。头发还湿着。等会儿吹。你呢？", "在干嘛"), "嗯。我刚洗完澡。头发还湿着。")
        self.assertEqual(self.trim("哦。那你去吧。别玩太晚。到了说一声。", "我出去吃饭"), "哦。那你去吧。到了说一声。")
        self.assertEqual(self.trim("还行。顺便说一下，楼下开了家奶茶店。", "今天咋样"), "还行。")
        self.assertEqual(self.trim("行。别熬太晚。", "行"), "行。")
        # a reply that is itself a string of orders still loses the second one
        self.assertEqual(self.trim("早点睡。别熬夜了。记得喝水。", "我还在加班"), "早点睡。记得喝水。")
        self.assertEqual(self.trim("好。你倒是先去睡？", "我还在加班"), "好。")

    def test_bossy_lately(self):
        reply = "又被压榨到这个点。先吃口东西，别饿着肚子瘫床上。"
        earlier = ["别熬夜，赶紧睡。", "记得吃饭，别饿着。", "快去洗澡，别磨蹭。"]
        self.assertEqual(self.trim(reply, "加班到现在", earlier), "又被压榨到这个点。")
        self.assertEqual(self.trim(reply, "加班到现在", ["嗯。", "好呀。"]), reply)
        # one caring sentence, even with two orders in it, is not a string of them
        self.assertEqual(self.trim("又加班。别硬撑，赶紧歇会儿。", "加班到现在"), "又加班。别硬撑，赶紧歇会儿。")


class ShortAck(unittest.TestCase):  # nat-postprocess#P3
    trim = staticmethod(GroupChatMixin._trim_chat_flow)

    def test_closers_kept(self):
        for said, reply in (
            ("好", "好，那我先去洗澡啦。"), ("好", "好，再聊。"), ("行", "行，你说了算。"),
            ("嗯", "嗯，我也想你。"), ("好", "好，先睡了。"), ("嗯", "嗯，那你去忙吧。"),
            ("好", "好，那你先忙，我去画画了。"), ("好", "好，记得吃饭。"),
            ("好", "好，那我先去洗澡啦。明天早上八点叫你起床。"),
        ):
            with self.subTest(reply=reply):
                self.assertEqual(self.trim(reply, said), reply)

    def test_orders_cut(self):
        for said, reply in (
            ("好", "好，你先把药吃了。"), ("嗯", "嗯，别熬太晚。"), ("好", "好，你早点睡。"),
            ("嗯", "嗯，你倒是快点回来。"), ("行", "行，下次别这样了。"), ("好", "好，要不你先去洗个澡。"),
            ("好", "好，去吧去吧，别磨蹭。"),
        ):
            with self.subTest(reply=reply):
                self.assertEqual(self.trim(reply, said), said + "。")

    def test_commitment_on_its_own_line_keeps_the_break(self):
        reply = "好，那我先去洗澡啦。\n明天早上八点叫你起床。"
        self.assertEqual(self.trim(reply, "好"), reply)

    def test_one_sentence_only(self):
        self.assertEqual(self.trim("嗯，我也想你。你什么时候回来？", "嗯"), "嗯，我也想你。")

    def test_not_an_ack(self):
        reply = "好，那我先去洗澡啦。你也早点睡。"
        self.assertEqual(self.trim(reply, "在干嘛"), reply)


class QuestionNote(unittest.TestCase):  # nat-postprocess#P4
    def test_wording(self):
        for asked in ("周六书店开门吗？", "你是不是不爱我了？", "真的假的？", "你觉得我该不该辞职？"):
            with self.subTest(asked=asked):
                note = rhythm_note([], asked)
                self.assertIn("第一句直接答", note)
                self.assertIn("别编", note)
                self.assertIn("答完就停", note)
                self.assertNotIn("补必要信息", note)
                self.assertNotIn("具体问题", note)


class SpeakerLabels(unittest.TestCase):  # nat-postprocess#P6
    def test_lead_ins_are_not_speakers(self):
        for value in (
            "三个字：不可能。", "我跟你讲：那家店早关门了。", "问你个事：明天有空吗？",
            "链接我看了：https://example.invalid/abc 这个up主挺有意思的。", "看这个：https://example.invalid/x",
            "一句话：别去。", "说真的：别去了",
        ):
            with self.subTest(value=value):
                self.assertEqual(strip_speaker_label(value), value)
        self.assertEqual(GroupChatMixin._humanize_reply("三个字：不可能。", "在吗"), "三个字：不可能。")

    def test_names_and_pronoun_labels_are_still_dropped(self):
        for value, want in (
            ("你：在呢", "在呢"), ("我：在呢", "在呢"), ("AI：在呢", "在呢"),
            ("真白：早安", "早安"), ("月月：早安", "早安"), ("月月：早安～\n月月：今天降温了", "早安～\n今天降温了"),
        ):
            with self.subTest(value=value):
                self.assertEqual(strip_speaker_label(value), want)

    def test_her_configured_name_is_a_speaker(self):
        her_name.configure({"character_settings": {"display_name": "了了"}})
        self.addCleanup(her_name.configure, None)
        self.assertEqual(strip_speaker_label("了了：早安"), "早安")


class MeToo(unittest.TestCase):  # nat-postprocess#P7
    def test_mirroring_his_activity_stays(self):
        self.assertEqual(drop_status_tail("哈哈好巧。我也在做饭呢。", "我在做饭"), "哈哈好巧。我也在做饭呢。")
        self.assertEqual(drop_status_tail("别熬太晚。我还在画画呢。", "我在画画"), "别熬太晚。我还在画画呢。")

    def test_unasked_status_still_goes(self):
        for reply, said, want in (
            ("抱抱，早点休息。最近在画海报呢。", "最近好累", "抱抱，早点休息。"),
            ("辛苦了，别太晚。我还在赶稿呢。", "还在加班", "辛苦了，别太晚。"),
            ("那你先忙。我在弄头发呢。", "我在弄PPT", "那你先忙。"),
            ("辛苦了，早点休息。我也忙着画稿呢。", "今天忙着加班好累", "辛苦了，早点休息。"),
            ("试试那家新开的麻辣烫，味道不错。最近在画海报呢。", "中午吃什么好？", "试试那家新开的麻辣烫，味道不错。"),
            ("别担心，你肯定行。我正画一幅新稿呢。", "明天面试会顺利吗", "别担心，你肯定行。"),
        ):
            with self.subTest(reply=reply):
                self.assertEqual(drop_status_tail(reply, said), want)


class _Personas:
    async def resolve(self, umo):
        return SimpleNamespace(id="p1")


def _camera_plugin():
    from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

    plugin = object.__new__(SimLifeWorldPlugin)
    plugin.data_dir = None
    plugin.personas = _Personas()
    plugin._now = lambda: __import__("datetime").datetime(2026, 11, 24, 15, 0)
    return plugin


def _event(umo="qq:FriendMessage:1", text="照片看到没"):
    return SimpleNamespace(unified_msg_origin=umo, get_message_str=lambda: text)


class CameraWording(unittest.TestCase):  # camera#9, chat_runtime optional
    def run_with(self, events, umo="qq:FriendMessage:1"):
        with patch.object(camera_events, "take_pending", return_value=events) as taken:
            text = asyncio.run(_camera_plugin()._camera_awareness_context(_event(umo)))
        return text, taken

    def test_fresh_photo_is_just_now(self):
        text, _ = self.run_with([{"target": "room", "ago_minutes": 5}])
        self.assertIn("【刚刚拍照】", text)

    def test_old_photo_is_not_just_now(self):
        text, _ = self.run_with([{"target": "room", "ago_minutes": 150}, {"target": "room", "ago_minutes": 130}])
        self.assertIn("【拍照】主人之前用观察窗相机拍过照片（约2小时前）", text)
        self.assertNotIn("刚刚", text)

    def test_group_session_takes_nothing(self):
        text, taken = self.run_with([{"target": "room", "ago_minutes": 1}], umo="qq:GroupMessage:9")
        self.assertEqual(text, "")
        taken.assert_not_called()


class GroupTools(unittest.TestCase):  # commands-tools#6
    def test_take_selfie_removed_in_groups(self):
        removed = []
        req = SimpleNamespace(
            system_prompt="", contexts=[], func_tool=SimpleNamespace(remove_tool=removed.append)
        )
        GroupChatMixin._sanitize_group_request(object(), req)
        self.assertIn("take_selfie", removed)
        self.assertIn("drive_self", removed)


if __name__ == "__main__":
    unittest.main()
