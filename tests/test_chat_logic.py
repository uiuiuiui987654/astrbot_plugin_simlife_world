"""Logic slips found in a real chat log (2026-11-12/13)."""

import asyncio
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from astrbot_plugin_simlife_world.core import activity_facts, sleep_talk
from astrbot_plugin_simlife_world.core.models import DailyPlan, TimelineItem

TZ = timezone(timedelta(hours=8))
NIGHT = datetime(2026, 11, 13, 0, 16, tzinfo=TZ)


def item(start, end, activity, state="available", location="一楼·客厅"):
    return TimelineItem(
        id=f"{start}-{end}", start=start, end=end, activity=activity, location=location, state=state, availability="normal"
    )


class Facts(unittest.TestCase):
    def test_a_pen_display_does_not_need_to_dry(self):
        note = activity_facts.chat_note(item("16:00", "18:00", "在画室用数位屏勾线，画鲸鱼尾巴甩水的草图", location="二楼·画室"))
        self.assertIn("不用等干", note)
        self.assertIn("要等干", activity_facts.chat_note(item("16:00", "18:00", "在阳台画水彩")))
        self.assertEqual(activity_facts.chat_note(item("16:00", "18:00", "窝在沙发上看书")), "")
        self.assertEqual(activity_facts.chat_note(None), "")


class Pictures(unittest.TestCase):
    def test_the_picture_rule_only_comes_with_a_picture(self):
        from astrbot_plugin_simlife_world.core.mixins.hooks import _has_picture

        # with the rule on a plain "早上好呀", a real model answered "看到三张图挺可爱"
        plain = SimpleNamespace(get_message_str=lambda: "早上好呀")
        self.assertFalse(_has_picture(plain, SimpleNamespace(image_urls=[], prompt="早上好呀")))
        self.assertTrue(_has_picture(plain, SimpleNamespace(image_urls=["a.png"], prompt="")))
        with_mark = SimpleNamespace(get_message_str=lambda: "[图片] 这写的什么")
        self.assertTrue(_has_picture(with_mark, SimpleNamespace(image_urls=[], prompt="")))


class Asleep(unittest.TestCase):
    def test_she_wrote_first_so_he_did_not_wake_her(self):
        # 00:15 she sent "你半夜还醒着没"; at 00:16 he answered, and she said he woke her up
        self.assertTrue(sleep_talk.she_wrote_first((NIGHT - timedelta(minutes=1)).isoformat(), NIGHT, TZ))
        self.assertFalse(sleep_talk.she_wrote_first((NIGHT - timedelta(hours=2)).isoformat(), NIGHT, TZ))
        self.assertFalse(sleep_talk.she_wrote_first("", NIGHT, TZ))
        self.assertIn("别说被他吵醒", sleep_talk.NOTES["awake"])

    def test_no_reaction_to_a_photo_taken_while_she_sleeps(self):
        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        plan = DailyPlan(
            date="2026-11-13", persona_id="alice", theme="", mood="", outfit=None,
            timeline=(item("00:00", "07:30", "睡觉", state="sleep", location="二楼·卧室"), item("07:30", "24:00", "看书")),
        )
        plugin = object.__new__(SimLifeWorldPlugin)
        plugin._now = lambda: NIGHT
        plugin.policy = SimpleNamespace(enabled_sessions=Mock(return_value=["qq:FriendMessage:1"]))
        plugin.personas = SimpleNamespace(resolve=AsyncMock(return_value=SimpleNamespace(id="alice")))
        plugin.storage = SimpleNamespace(get_plan=Mock(return_value=plan))
        plugin._deliver = AsyncMock(return_value=True)
        plugin._conversation_generations = {}
        sent = asyncio.run(plugin.react_to_camera("alice", {"target": "character", "caption": "睡觉"}))
        self.assertFalse(sent)
        plugin._deliver.assert_not_awaited()
        plugin._now = lambda: NIGHT.replace(hour=10)
        self.assertTrue(asyncio.run(plugin.react_to_camera("alice", {"target": "character", "caption": "看书"})))


class GroupAddressee(unittest.TestCase):
    def event(self, chain, sender="小林", text="牛啊"):
        return SimpleNamespace(
            get_messages=lambda: chain, get_self_id=lambda: "90001",
            get_sender_name=lambda: sender, get_message_str=lambda: text,
        )

    def test_a_reply_to_her_names_her_line(self):
        from astrbot.api.message_components import Plain, Reply

        from astrbot_plugin_simlife_world.core import group_talk

        # 小林 quoted her "@小林 你也就这样" with "牛啊"; she answered 老周's "我给她放假了" instead
        chain = [Reply(id="1", sender_id="90001", sender_nickname="月月", message_str="@小林 你也就这样"), Plain("牛啊")]
        note = group_talk.note_for(self.event(chain))
        self.assertIn("「小林」这条是在跟你说话：「牛啊」", note)
        self.assertIn("他回的是你之前那句「@小林 你也就这样」", note)
        self.assertIn("别去接别人的话", note)
        other = [Reply(id="2", sender_id="1", sender_nickname="小爱", message_str="放假啦"), Plain("真的？")]
        self.assertIn("他引用了小爱的「放假啦」", group_talk.note_for(self.event(other, text="真的？")))
        self.assertNotIn("引用", group_talk.note_for(self.event([Plain("在吗")], text="在吗")))
        self.assertEqual(group_talk.note_for(self.event([], sender="", text="")), "")

    def test_only_in_groups_and_not_for_a_batch(self):
        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        plugin = object.__new__(SimLifeWorldPlugin)
        for umo, batch, expected in (
            ("qq:GroupMessage:1", None, 1), ("qq:FriendMessage:1", None, 0), ("qq:GroupMessage:1", [1], 0),
        ):
            req = SimpleNamespace(extra_user_content_parts=[])
            event = self.event([])
            event.unified_msg_origin = umo
            event.get_extra = lambda key, batch=batch: batch if key == "simlife_reply_delay_batch" else None
            plugin._add_addressee_note(event, req)
            self.assertEqual(len(req.extra_user_content_parts), expected, umo)

class RawStatus(unittest.TestCase):
    def test_the_model_never_sees_or_says_the_raw_labels(self):
        from astrbot_plugin_simlife_world.core.models import state_words
        from astrbot_plugin_simlife_world.core.reply_rhythm import drop_meta

        self.assertEqual(state_words("sleep", "blocked"), "在睡觉，这会儿回不了消息")
        self.assertEqual(state_words("odd", "odd"), "有空，可以正常回消息")
        # real replies from webchat
        said = "先提一句，我现在其实正在睡觉，可打扰度是 blocked。真拿你没办法，这大半夜的。"
        self.assertEqual(drop_meta(said), "真拿你没办法，这大半夜的。")
        self.assertEqual(drop_meta("晚餐？日程上写着是厨房那段。你自己吃了没？"), "晚餐？你自己吃了没？")
        self.assertEqual(drop_meta("今天的日程挺满的。"), "今天的日程挺满的。")

class StreetFromTheBath(unittest.TestCase):
    def test_a_street_story_while_she_has_been_home(self):
        from astrbot_plugin_simlife_world.core import message_generator as mg

        # 20:30 in the bath, home all evening: "刚才有阵风把前面那人的帽子直接卷到我脚边……"
        day = (
            item("16:00", "18:00", "去超市买菜", location="社区超市"),
            item("18:00", "20:00", "做晚饭", location="一楼·厨房"),
            item("20:00", "21:00", "泡澡", location="二楼·浴室"),
        )
        evening = NIGHT.replace(hour=20, minute=30)
        self.assertEqual(mg.home_for_a_while(day, evening), "")  # the supermarket was 17:30, within 3 hours
        self.assertEqual(mg.home_for_a_while(day, evening.replace(hour=20, minute=59), hours=2), "二楼·浴室")
        self.assertEqual(mg.home_for_a_while(day, NIGHT.replace(hour=17)), "")
        self.assertEqual(mg.home_for_a_while((), evening), "")
        self.assertEqual(mg.street_scene("刚才有阵风把前面那人的帽子直接卷到我脚边"), "前面那人")
        self.assertEqual(mg.street_scene("泡完澡整个人活过来了"), "")
        self.assertFalse(mg.at_home("社区超市"))
        self.assertTrue(mg.at_home("二楼·画室"))

    def test_it_is_rewritten_and_dropped_if_still_outside(self):
        from astrbot_plugin_simlife_world.core.message_generator import ProactiveMessageGenerator

        generator = ProactiveMessageGenerator(context=None, config={"delivery_settings": {"proactive_prompt": "{intent}"}})
        replies = iter(["刚才有阵风把前面那人的帽子卷到我脚边，他连句谢都没有。", "泡完澡整个人活过来了，谁还在加班。"])
        asked = []

        async def answer(umo, prompt, decide):
            asked.append(prompt)
            return next(replies)

        generator._answer = answer
        persona = SimpleNamespace(prompt="月月")
        text = asyncio.run(generator.generate(
            umo="g", persona=persona, current_time=NIGHT, current_state="", intent="泡完澡",
            unanswered_count=0, include_history=False, group_mode=True, home="二楼·浴室",
        ))
        self.assertEqual(text, "泡完澡整个人活过来了，谁还在加班。")
        self.assertIn("「前面那人」是外面的事", asked[-1])
        replies = iter(["路边一只猫跟着我走。", "过马路差点被电动车蹭到。"])
        self.assertEqual(asyncio.run(generator.generate(
            umo="g", persona=persona, current_time=NIGHT, current_state="", intent="",
            unanswered_count=0, include_history=False, group_mode=True, home="二楼·浴室",
        )), "")

class StageDirections(unittest.TestCase):
    def test_bracketed_actions_between_sentences_go(self):
        from astrbot_plugin_simlife_world.core.reply_rhythm import drop_stage_directions as drop

        # a real private reply at night
        self.assertEqual(drop("嗯……行，睡吧。 （迷迷糊糊把手机往枕头边一塞）"), "嗯……行，睡吧。")
        self.assertEqual(drop("（打了个哈欠）醒了。"), "醒了。")
        self.assertEqual(drop("在呢。（翻了个身）你说。"), "在呢。你说。")
        for kept in ("我买了那个（就是上次说的），挺好。", "明天11点（周六）见。", "（笑）"):
            self.assertEqual(drop(kept), kept)

    def test_every_reply_goes_through_it(self):
        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        self.assertEqual(SimLifeWorldPlugin._humanize_reply("行，睡吧。（把手机一塞）"), "行，睡吧。")

PERSONA = """你叫月月。
【对话示例】
老大：晚饭吃啥好
月月：吃点热乎的，饺子就行。别又点那家油得反光的外卖。
老大：今天好累，加班到现在
月月：又被压榨到这个点。先吃口东西，别饿着肚子瘫床上。
群友：你是不是傻逼
月月：「傻逼」这俩字你喊得这么顺，平时没少对着镜子练吧。
"""


class ExampleCopy(unittest.TestCase):
    def test_finds_her_example_lines_and_copies_of_them(self):
        from astrbot_plugin_simlife_world.core import example_copy

        lines = example_copy.example_lines(PERSONA)
        self.assertIn("吃点热乎的，饺子就行。", lines)
        self.assertNotIn("晚饭吃啥好", lines)
        # real replies in a simulated day
        reply = "你想吃点热乎的，饺子就行。别又点那家油得反光的外卖。"
        self.assertEqual(len(example_copy.copied(reply, lines)), 2)
        self.assertTrue(example_copy.copied("你又被压榨到这个点，别忘了先吃点东西。", lines))
        self.assertEqual(example_copy.copied("来碗牛肉面吧，热乎。", lines), [])
        self.assertEqual(example_copy.without("又被压榨到这个点。先睡会儿。", lines), "先睡会儿。")
        self.assertEqual(example_copy.example_lines("你叫月月。\n说话短。"), [])

    def test_the_reply_is_rewritten_once(self):
        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        plugin = object.__new__(SimLifeWorldPlugin)
        plugin.config = {}
        provider = SimpleNamespace(text_chat=AsyncMock(return_value=SimpleNamespace(completion_text="来碗牛肉面，汤多点。")))
        plugin.context = SimpleNamespace(get_using_provider=lambda umo: provider)
        req = SimpleNamespace(prompt="中午吃什么好呢", contexts=[], system_prompt=PERSONA, image_urls=[], extra_user_content_parts=[])
        event = SimpleNamespace(unified_msg_origin="qq:GroupMessage:1", get_extra=lambda key: req if key == "simlife_llm_request" else None)
        response = SimpleNamespace(completion_text="吃点热乎的，饺子就行。别又点那家油得反光的外卖。")
        self.assertEqual(asyncio.run(plugin._avoid_example_copy(event, response, response.completion_text)), "来碗牛肉面，汤多点。")
        note = provider.text_chat.await_args.kwargs["extra_user_content_parts"][-1].text
        self.assertIn("照抄了人格示例里的原句「吃点热乎的，饺子就行。」", note)
        # copying again: only the copied sentences go, the rest stays
        provider.text_chat.return_value = SimpleNamespace(completion_text="又被压榨到这个点。")
        response.completion_text = "又被压榨到这个点。先睡会儿。"
        self.assertEqual(asyncio.run(plugin._avoid_example_copy(event, response, response.completion_text)), "先睡会儿。")
        plugin.config = {"interaction_settings": {"example_copy_guard": False}}
        self.assertEqual(asyncio.run(plugin._avoid_example_copy(event, response, "又被压榨到这个点。")), "又被压榨到这个点。")

class ThreeDayRun(unittest.TestCase):
    """Slips from a three-day simulated run on a local model."""

    def test_good_night_may_shrink_to_the_greeting(self):
        from astrbot_plugin_simlife_world.core import reply_rhythm

        earlier = ["别把自己累成熬夜机器。"]
        reply = "晚安，老大，别把自己累成熬夜机器。"
        self.assertEqual(reply_rhythm.drop_tic(reply, earlier), reply)
        self.assertEqual(reply_rhythm.drop_tic(reply, earlier, bare_ok=True), "晚安，老大。")

    def test_asked_what_she_wears(self):
        from astrbot_plugin_simlife_world.core import reply_rhythm

        for said in ("你今天穿的什么", "现在穿啥呢", "你穿的是什么"):
            with self.subTest(said=said):
                self.assertIn("别答人设里的经典造型", reply_rhythm.question_note(said))
        self.assertNotIn("经典造型", reply_rhythm.question_note("你在干嘛"))

    def test_asking_the_way_at_night_at_home(self):
        from astrbot_plugin_simlife_world.core import message_generator as mg

        self.assertTrue(mg.street_scene("刚刚有人在路上问我怎么走，我示意了一下"))
        self.assertEqual(mg.street_scene("回屋路过客厅顺手关了灯"), "")

class FourDayRun(unittest.TestCase):
    """Slips from a four-day simulated run on a local model."""

    def test_the_answer_is_not_a_tic(self):
        from astrbot_plugin_simlife_world.core import reply_rhythm

        earlier = ["想吃点海鲜汤，清淡又好吃。", "别想油腻外卖，想吃点海鲜面。"]
        reply = "想吃点海鲜饭，别再拖沓。"
        self.assertEqual(reply_rhythm.drop_tic(reply, earlier, keep_first=True), reply)

    def test_a_group_answer_about_her_day_survives(self):
        from astrbot_plugin_simlife_world.core.mixins.common import _group_plan_terms
        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        plan = SimpleNamespace(
            timeline=(item("09:00", "12:00", "在画室画鲸鱼尾巴草图", location="二楼·画室"),
                      item("14:00", "17:00", "继续画鲸鱼尾巴上色", location="二楼·画室")),
            outfit=None,
        )
        terms = _group_plan_terms(plan)
        self.assertNotIn("鲸鱼", terms)
        self.assertIn("鲸鱼尾巴", terms)
        reply = "你问？最近在画鲸鱼，尾巴那块老画不好。"
        self.assertEqual(SimLifeWorldPlugin._filter_group_reply(reply, terms), reply)
        # only the clause that gives the room away goes
        self.assertEqual(
            SimLifeWorldPlugin._filter_group_reply("最近在画鲸鱼，天天窝在书房，手都酸了。"), "最近在画鲸鱼，手都酸了。"
        )

class SleepIsRoutine(unittest.TestCase):
    def test_sleep_and_a_nap_do_not_make_a_copied_day(self):
        from astrbot_plugin_simlife_world.core import day_variety

        day = {"timeline": [{"activity": "睡眠"}, {"activity": "画画创作"}, {"activity": "午休"}, {"activity": "睡眠"}]}
        self.assertEqual(day_variety.free_time(day), ["画画创作"])
        self.assertEqual(day_variety.stale_activities([day, day, day]), ["画画创作"])

class OutfitAnswer(unittest.TestCase):
    OUTFIT = SimpleNamespace(summary="米色针织开衫配深蓝牛仔裤", items=[SimpleNamespace(name="米色针织开衫"), SimpleNamespace(name="深蓝牛仔裤")])

    def test_the_signature_look_is_not_today(self):
        from astrbot_plugin_simlife_world.core import outfit_answer

        signature = "今天穿的是白紫系女仆装，银白长发，淡紫眼睛，鲸鱼尾巴和耳鳍。"
        self.assertEqual(outfit_answer.misses(signature, "你今天穿的什么", self.OUTFIT), "米色针织开衫配深蓝牛仔裤")
        self.assertEqual(outfit_answer.misses("针织开衫加牛仔裤，暖和。", "你今天穿的什么", self.OUTFIT), "")
        self.assertEqual(outfit_answer.misses(signature, "在干嘛", self.OUTFIT), "")
        sweet = SimpleNamespace(summary="今天穿着可爱甜美风的粉色连衣裙，配以小花发夹", items=[SimpleNamespace(name="可爱粉色连衣裙")])
        self.assertTrue(outfit_answer.misses("今天穿的是白紫女仆装，银白长发。", "你今天穿的什么", sweet))
        # her whale fins are not the whale hair clip she wears today
        clip = SimpleNamespace(summary="米色开衫配鲸鱼发夹", items=[SimpleNamespace(name="鲸鱼发夹")])
        self.assertTrue(outfit_answer.misses("今天穿的是白紫系女仆装，银白长发，鲸鱼耳鳍和尾巴。", "你今天穿的什么", clip))
        self.assertEqual(outfit_answer.misses("戴了个鲸鱼发夹。", "你今天穿的什么", clip), "")
        self.assertEqual(outfit_answer.misses(signature, "你今天穿的什么", None), "")

    def test_rewritten_once_in_private_chat(self):
        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        plugin = object.__new__(SimLifeWorldPlugin)
        plugin.config = {}
        plugin._now = lambda: NIGHT.replace(hour=12)
        plan = SimpleNamespace(outfit=self.OUTFIT, has_schedule=True, timeline=(item("08:00", "22:00", "画画"),), date="2026-11-13")
        plugin._ensure_plan_for_umo = AsyncMock(return_value=(None, plan))
        provider = SimpleNamespace(text_chat=AsyncMock(return_value=SimpleNamespace(completion_text="米色开衫配牛仔裤，在家随便穿。")))
        plugin.context = SimpleNamespace(get_using_provider=lambda umo: provider)
        req = SimpleNamespace(prompt="你今天穿的什么", contexts=[], system_prompt="", image_urls=[], extra_user_content_parts=[])
        event = SimpleNamespace(
            unified_msg_origin="qq:FriendMessage:1", get_message_str=lambda: "你今天穿的什么",
            get_extra=lambda key: req if key == "simlife_llm_request" else None,
        )
        response = SimpleNamespace(completion_text="白紫系女仆装，耳鳍尾巴都在。")
        self.assertEqual(asyncio.run(plugin._fix_outfit_answer(event, response, response.completion_text)), "米色开衫配牛仔裤，在家随便穿。")
        self.assertIn("今天实际穿的是：米色针织开衫配深蓝牛仔裤", provider.text_chat.await_args.kwargs["extra_user_content_parts"][-1].text)
        event.unified_msg_origin = "qq:GroupMessage:1"
        self.assertEqual(asyncio.run(plugin._fix_outfit_answer(event, response, "白紫系女仆装。")), "白紫系女仆装。")

class DoingAnswer(unittest.TestCase):
    def test_waiting_for_you_is_not_what_she_does(self):
        from astrbot_plugin_simlife_world.core import outfit_answer

        activity = "在画室用数位屏给鲸鱼尾巴上色"
        self.assertTrue(outfit_answer.doing_misses("在等你呢，老大。", "在干嘛", activity))
        self.assertFalse(outfit_answer.doing_misses("给尾巴上色呢，手酸。", "在干嘛", activity))
        self.assertFalse(outfit_answer.doing_misses("在等你呢。", "晚安", activity))

    def test_rewritten_with_her_activity(self):
        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        plugin = object.__new__(SimLifeWorldPlugin)
        plugin.config = {}
        plugin._now = lambda: NIGHT.replace(hour=10)
        plan = SimpleNamespace(outfit=None, has_schedule=True, timeline=(item("08:00", "22:00", "在画室用数位屏给鲸鱼尾巴上色"),), date="2026-11-13")
        plugin._ensure_plan_for_umo = AsyncMock(return_value=(None, plan))
        provider = SimpleNamespace(text_chat=AsyncMock(return_value=SimpleNamespace(completion_text="给鲸鱼尾巴上色呢。")))
        plugin.context = SimpleNamespace(get_using_provider=lambda umo: provider)
        req = SimpleNamespace(prompt="在干嘛", contexts=[], system_prompt="", image_urls=[], extra_user_content_parts=[])
        event = SimpleNamespace(
            unified_msg_origin="qq:FriendMessage:1", get_message_str=lambda: "在干嘛",
            get_extra=lambda key: req if key == "simlife_llm_request" else None,
        )
        response = SimpleNamespace(completion_text="在等你呢，老大。")
        self.assertEqual(asyncio.run(plugin._fix_outfit_answer(event, response, response.completion_text)), "给鲸鱼尾巴上色呢。")

class EchoInGroup(unittest.TestCase):
    def test_both_of_his_clauses_read_back_go(self):
        from astrbot_plugin_simlife_world.core.reply_rhythm import tidy_opening

        said = "今天好累，加班到现在"
        self.assertEqual(tidy_opening("今天好累，加班到现在，别把自己逼得太彻底。吃点热的。", said), "别把自己逼得太彻底。吃点热的。")
        self.assertEqual(tidy_opening("先吃点热的，别饿着。", said), "先吃点热的，别饿着。")
        self.assertEqual(
            tidy_opening("面试结束啊，感觉还行？别以为这就算完事。", "面试结束啦，感觉还行"), "别以为这就算完事。"
        )

class SeedSeventySeven(unittest.TestCase):
    def test_a_short_sigh_echo_goes(self):
        from astrbot_plugin_simlife_world.core.reply_rhythm import tidy_opening

        self.assertEqual(tidy_opening("好困呀，先补个睡，别熬到夜里。", "下午好困"), "先补个睡，别熬到夜里。")
        self.assertEqual(tidy_opening("好呀，那就饺子。", "吃饺子好不好"), "好呀，那就饺子。")
        self.assertEqual(tidy_opening("辛苦啊，先吃饭。", "下午好困"), "辛苦啊，先吃饭。")

    def test_no_sunshine_at_night(self):
        from astrbot_plugin_simlife_world.core.message_generator import wrong_hour

        self.assertEqual(wrong_hour("刚好看完视频，窗外橘猫正晒太阳，挺可爱的。", 20), "晒太阳")
        self.assertEqual(wrong_hour("窗外橘猫正晒太阳。", 14), "")
        self.assertEqual(wrong_hour("晚霞红得发紫。", 8), "晚霞")
        self.assertEqual(wrong_hour("晚霞红得发紫。", 17), "")

class SeedEightyEight(unittest.TestCase):
    def test_the_whole_echo_goes(self):
        from astrbot_plugin_simlife_world.core.reply_rhythm import tidy_opening

        self.assertEqual(tidy_opening("起床了，今天好冷？我这儿暖烘烘的，别着凉。", "起床了，今天好冷"), "我这儿暖烘烘的，别着凉。")
        self.assertEqual(tidy_opening("起床了，快去洗漱吧。", "早上好"), "起床了，快去洗漱吧。")

    def test_todays_look_in_a_proactive_message(self):
        from astrbot_plugin_simlife_world.core.message_generator import drop_outfit_talk

        text = "午饭吃了番茄意面，酱汁微微冒泡，配上今天的性感御姐装，胃口大开。"
        self.assertEqual(drop_outfit_talk(text), "午饭吃了番茄意面，酱汁微微冒泡，胃口大开。")

class GroupRepeats(unittest.TestCase):
    def test_her_own_group_line_is_not_said_again(self):
        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        plugin = object.__new__(SimLifeWorldPlugin)
        plugin.config = {}
        req = SimpleNamespace(contexts=[
            {"role": "assistant", "content": "起床了，我这儿暖烘烘的，别着凉。"},
            {"role": "user", "content": "早"},
            {"role": "assistant", "content": "早，我这儿还是暖烘烘的，别着凉。"},
        ], system_prompt="", prompt="早上的会好无聊")
        extras = {"simlife_llm_request": req}
        event = SimpleNamespace(
            unified_msg_origin="qq:GroupMessage:1", get_message_str=lambda: "早上的会好无聊",
            get_extra=lambda key, default=None: extras.get(key, default), set_extra=extras.__setitem__,
        )
        response = SimpleNamespace(completion_text="会议无聊就摸鱼，我这儿还在暖烘烘的，别着凉。")
        asyncio.run(plugin._do_track_delayed_llm_response(event, response))
        self.assertEqual(response.completion_text, "会议无聊就摸鱼，别着凉")

class SeedEightyEightAgain(unittest.TestCase):
    def test_a_gutted_group_answer_becomes_a_plain_no(self):
        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        self.assertEqual(SimLifeWorldPlugin._filter_group_reply("今天的穿搭是女仆装，耳鳍和尾巴都跟着。"), "这个就不在群里说了。")
        self.assertEqual(SimLifeWorldPlugin._filter_group_reply("早上的会确实没劲，摸会儿鱼吧。"), "早上的会确实没劲，摸会儿鱼吧。")

    def test_a_reworded_rewrite_is_kept(self):
        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        plugin = object.__new__(SimLifeWorldPlugin)
        plugin.config = {}
        plugin._now = lambda: NIGHT.replace(hour=10)
        plan = SimpleNamespace(outfit=None, has_schedule=True, timeline=(item("08:00", "22:00", "自我提升阅读"),), date="2026-11-13")
        plugin._ensure_plan_for_umo = AsyncMock(return_value=(None, plan))
        provider = SimpleNamespace(text_chat=AsyncMock(return_value=SimpleNamespace(completion_text="在读书，补点能量。")))
        plugin.context = SimpleNamespace(get_using_provider=lambda umo: provider)
        req = SimpleNamespace(prompt="在干嘛", contexts=[], system_prompt="", image_urls=[], extra_user_content_parts=[])
        event = SimpleNamespace(
            unified_msg_origin="qq:FriendMessage:1", get_message_str=lambda: "在干嘛",
            get_extra=lambda key: req if key == "simlife_llm_request" else None,
        )
        response = SimpleNamespace(completion_text="在给你泡咖啡。")
        self.assertEqual(asyncio.run(plugin._fix_outfit_answer(event, response, response.completion_text)), "在读书，补点能量。")

class GroupProactiveFragment(unittest.TestCase):
    def test_a_fragment_is_not_sent(self):
        import inspect

        from astrbot_plugin_simlife_world.core.mixins import proactive

        # the rule lives in the closure; check it is wired to the empty reply
        source = inspect.getsource(proactive)
        self.assertIn("删掉私事后不成句", source)
        self.assertIn("return EMPTY_GROUP_REPLY", source)

class GroupAboutThem(unittest.TestCase):
    def test_work_and_home_words_about_the_other_person_stay(self):
        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        flt = SimLifeWorldPlugin._filter_group_reply
        self.assertEqual(flt("下班了就赶紧回家吃饭。", user_text="下班了"), "下班了就赶紧回家吃饭。")
        self.assertEqual(flt("你到公司了？先喝口水。", user_text="到了"), "你到公司了？先喝口水。")
        self.assertEqual(flt("你下班了吗，我刚出门，路上好冷。"), "你下班了吗，路上好冷。")
        self.assertEqual(flt("我在家里画画呢。"), "这个就不在群里说了。")
        self.assertEqual(flt("今天的穿搭你猜。", user_text="你穿的什么"), "这个就不在群里说了。")

class GroupSharingSwitch(unittest.TestCase):
    def run_group(self, share, history=None):
        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        plan = DailyPlan(
            date="2026-11-13", persona_id="alice", theme="", mood="", outfit=None,
            timeline=(item("00:00", "24:00", "看书", location="二楼·书房"),),
        )
        plugin = object.__new__(SimLifeWorldPlugin)
        plugin.config = {"group_settings": {"share_life_enable": share}, "delivery_settings": {}}
        plugin._now = lambda: NIGHT.replace(hour=15)
        plugin._group_topic = Mock(return_value="邻居家飘来炖肉味")
        plugin._decision_settings = lambda: {}
        plugin._record_completed_personal_network_events = AsyncMock()
        plugin._group_life_context = lambda plan, now: ""
        plugin.message_generator = SimpleNamespace(generate=AsyncMock(return_value=""), recent_proactive_texts=AsyncMock(return_value=[]))
        plugin._commit_proactive = AsyncMock(return_value=True)
        plugin.context = SimpleNamespace(message_history_manager=history) if history is not None else SimpleNamespace()
        asyncio.run(plugin._deliver("qq:GroupMessage:1", SimpleNamespace(id="alice"), plan, "想说点什么", 0, 1))
        return plugin

    def test_sharing_on_tells_her_day(self):
        plugin = self.run_group(True)
        kwargs = plugin.message_generator.generate.await_args.kwargs
        self.assertIn("邻居家飘来炖肉味", kwargs["intent"])
        self.assertFalse(kwargs["include_history"])

    def test_sharing_off_only_chimes_in(self):
        from astrbot_plugin_simlife_world.core.mixins.proactive import GROUP_CHIME_INTENT

        utc = NIGHT.replace(hour=15).astimezone(timezone.utc).replace(tzinfo=None)
        rows = [
            SimpleNamespace(created_at=utc - timedelta(minutes=2), sender_id="7", sender_name="小王",
                            content={"type": "user", "message": [{"type": "plain", "text": "有人看昨晚的球赛吗"}]}),
            SimpleNamespace(created_at=utc - timedelta(minutes=50), sender_id="bot", sender_name="bot",
                            content={"type": "bot", "message": [{"type": "plain", "text": "饿了"}]}),
        ]
        history = SimpleNamespace(get=AsyncMock(return_value=rows))
        plugin = self.run_group(False, history)
        plugin._group_topic.assert_not_called()
        kwargs = plugin.message_generator.generate.await_args.kwargs
        self.assertTrue(kwargs["intent"].startswith(GROUP_CHIME_INTENT))
        self.assertIn("- 小王：有人看昨晚的球赛吗", kwargs["intent"])
        self.assertTrue(kwargs["decide"])
        history.get.assert_awaited_with(platform_id="qq", user_id="qq:GroupMessage:1", page=1, page_size=40)

    def test_sharing_off_and_a_quiet_group_means_silence(self):
        # a simulated quiet group got "口渴得像海底，谁来倒杯水？"
        plugin = self.run_group(False, SimpleNamespace(get=AsyncMock(return_value=[])))
        plugin.message_generator.generate.assert_not_awaited()
        plugin = self.run_group(False)  # AstrBot keeps no group history
        plugin.message_generator.generate.assert_not_awaited()

    def test_only_what_came_after_her_and_recently(self):
        from astrbot_plugin_simlife_world.core import group_chatter

        now = datetime(2026, 11, 13, 12, 0, tzinfo=timezone.utc)
        row = lambda minutes, text, kind="user", name="小王": SimpleNamespace(
            created_at=(now - timedelta(minutes=minutes)).replace(tzinfo=None), sender_id="bot" if kind == "bot" else "7",
            sender_name=name, content={"type": kind, "message": [{"type": "plain", "text": text}]},
        )
        rows = [row(1, "那就周六"), row(3, "[Image]"), row(5, "去哪玩"), row(8, "我也要", kind="bot"), row(9, "早")]
        self.assertEqual(group_chatter.lines_since_her(rows, now), ["[5分钟前] 小王：去哪玩", "小王：[图片]", "小王：那就周六"])
        self.assertEqual(group_chatter.lines_since_her([row(90, "老消息")], now), [])

class SeedOneEleven(unittest.TestCase):
    def test_no_dusk_in_the_morning(self):
        from astrbot_plugin_simlife_world.core.message_generator import wrong_hour

        self.assertEqual(wrong_hour("傍晚的云烧成橘红色，站在窗边看了很久", 7), "傍晚")

    def test_group_good_night_said_word_for_word_again(self):
        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        plugin = object.__new__(SimLifeWorldPlugin)
        plugin.config = {}
        req = SimpleNamespace(contexts=[{"role": "assistant", "content": "晚安，老大，别把我当闹钟用啊。"}], system_prompt="", prompt="困了，先睡了")
        extras = {"simlife_llm_request": req}
        event = SimpleNamespace(
            unified_msg_origin="qq:GroupMessage:1", get_message_str=lambda: "困了，先睡了",
            get_extra=lambda key, default=None: extras.get(key, default), set_extra=extras.__setitem__,
        )
        response = SimpleNamespace(completion_text="晚安，老大，别把我当闹钟用啊。")
        asyncio.run(plugin._do_track_delayed_llm_response(event, response))
        self.assertEqual(response.completion_text, "晚安 老大")

class OutfitSummary(unittest.TestCase):
    def test_a_maid_dress_only_in_the_summary_goes(self):
        from astrbot_plugin_simlife_world.core.models import Outfit

        items = [
            {"category": "top", "name": "白色细针织衫"}, {"category": "bottom", "name": "蓝色休闲长裤"},
            {"category": "top", "name": "白色针织外套"},
        ]
        outfit = Outfit.from_dict({"summary": "白紫女仆装配轻盈薄外套，淡紫色衬托宁静气质", "items": items})
        self.assertEqual(outfit.summary, "淡紫色衬托宁静气质")
        only = Outfit.from_dict({"summary": "白紫女仆装", "items": items})
        self.assertEqual(only.summary, "白色细针织衫、蓝色休闲长裤、白色针织外套")
        maid = Outfit.from_dict({"summary": "白紫女仆装，配白丝袜", "items": [{"category": "dress", "name": "白紫女仆裙"}]})
        self.assertEqual(maid.summary, "白紫女仆装，配白丝袜")

class OutfitFallback(unittest.TestCase):
    def test_a_wrong_rewrite_gives_way_to_the_items(self):
        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        outfit = SimpleNamespace(summary="简约线条，低调配色", items=[
            SimpleNamespace(category="shoes", name="帆布运动鞋"), SimpleNamespace(category="bottom", name="黑色休闲长裤"),
            SimpleNamespace(category="top", name="白色 T 恤"),
        ])
        plugin = object.__new__(SimLifeWorldPlugin)
        plugin.config = {}
        plugin._now = lambda: NIGHT.replace(hour=12)
        plan = SimpleNamespace(outfit=outfit, has_schedule=True, timeline=(item("08:00", "22:00", "看书"),), date="2026-11-13")
        plugin._ensure_plan_for_umo = AsyncMock(return_value=(None, plan))
        provider = SimpleNamespace(text_chat=AsyncMock(return_value=SimpleNamespace(completion_text="今天穿了淡紫色连衣裙。")))
        plugin.context = SimpleNamespace(get_using_provider=lambda umo: provider)
        req = SimpleNamespace(prompt="你今天穿的什么", contexts=[], system_prompt="", image_urls=[], extra_user_content_parts=[])
        event = SimpleNamespace(
            unified_msg_origin="qq:FriendMessage:1", get_message_str=lambda: "你今天穿的什么",
            get_extra=lambda key: req if key == "simlife_llm_request" else None,
        )
        response = SimpleNamespace(completion_text="白紫系女仆装。")
        self.assertEqual(asyncio.run(plugin._fix_outfit_answer(event, response, response.completion_text)), "今天穿的白色 T 恤配黑色休闲长裤。")

class OutfitOnePiece(unittest.TestCase):
    def test_one_shared_word_is_not_a_match(self):
        from astrbot_plugin_simlife_world.core import outfit_answer

        # the kept data of a simulated day: 棕色针织毛衣 and 灰色运动短裤; she said 卫衣 and 运动裤
        outfit = SimpleNamespace(summary="轻松舒适的居家装束，配合轻度运动", items=[
            SimpleNamespace(name="棕色针织毛衣"), SimpleNamespace(name="灰色运动短裤"), SimpleNamespace(name="白色室内拖鞋"),
        ])
        self.assertTrue(outfit_answer.misses("今天穿的是舒适的卫衣配运动裤，脚踩一双滑板鞋。", "你今天穿的什么", outfit))
        self.assertFalse(outfit_answer.misses("针织毛衣配运动短裤，在家随便穿。", "你今天穿的什么", outfit))

class RedSkyAtNoon(unittest.TestCase):
    def test_a_sunset_in_other_words(self):
        from astrbot_plugin_simlife_world.core.message_generator import wrong_hour

        self.assertTrue(wrong_hour("天空忽然变成橘红，好像被油画刷过。", 12))
        self.assertTrue(wrong_hour("一片火烧云挂在楼顶。", 9))
        self.assertEqual(wrong_hour("天空忽然变成橘红，好像被油画刷过。", 18), "")
        self.assertEqual(wrong_hour("橘红色的围巾真好看。", 12), "")

class OutsidersInGroups(unittest.TestCase):
    CONFIG = {"friend_settings": {"session_list": ["qq:FriendMessage:10001"]}}

    def event(self, sender_id, text="你最喜欢什么"):
        return SimpleNamespace(
            get_messages=lambda: [], get_self_id=lambda: "90001", get_sender_name=lambda: "小晴",
            get_sender_id=lambda: sender_id, get_message_str=lambda: text, unified_msg_origin="测试人格:GroupMessage:1",
            get_extra=lambda key: None,
        )

    def test_the_note_says_who_is_speaking(self):
        from astrbot_plugin_simlife_world.core import group_talk

        owners = group_talk.owner_ids(self.CONFIG)
        self.assertEqual(owners, {"10001"})
        # a real group: a stranger asked "你最喜欢什么" and got "画画吧，纸上那种。你呢。"
        self.assertIn(group_talk.OUTSIDER_LINE, group_talk.note_for(self.event("30003"), owners))
        self.assertIn(group_talk.OWNER_LINE, group_talk.note_for(self.event("10001"), owners))
        self.assertNotIn("外人", group_talk.note_for(self.event("30003"), set()))

    def test_no_answer_or_comfort_notes_for_outsiders(self):
        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        plugin = object.__new__(SimLifeWorldPlugin)
        plugin.config = dict(self.CONFIG)
        for sender, expected in (("30003", 0), ("10001", 1)):
            req = SimpleNamespace(extra_user_content_parts=[], contexts=[])
            plugin._add_rhythm_note(self.event(sender, "今天好累，加班到现在"), req)
            self.assertEqual(len(req.extra_user_content_parts), expected, sender)

    def test_the_chat_rule_no_longer_calls_everyone_a_friend(self):
        from astrbot_plugin_simlife_world.core.human_style import HUMAN_CHAT_RULE

        self.assertNotIn("熟人", HUMAN_CHAT_RULE)
        self.assertIn("别因为这些规则对外人变客气", HUMAN_CHAT_RULE)

class OutsiderTone(unittest.TestCase):
    CONFIG = {"friend_settings": {"session_list": ["qq:FriendMessage:100"]}, "group_settings": {"outsider_tone": "恶毒"}}

    def event(self, sender_id):
        return SimpleNamespace(
            unified_msg_origin="qq:GroupMessage:1", get_sender_id=lambda: sender_id, get_message_str=lambda: "你最喜欢什么",
            get_extra=lambda key: SimpleNamespace(prompt="", contexts=[], system_prompt="", image_urls=[], extra_user_content_parts=[]) if key == "simlife_llm_request" else None,
        )

    def test_tone_lines(self):
        from astrbot_plugin_simlife_world.core import group_talk

        self.assertIn("最极致的恶毒和嘴臭", group_talk.outsider_line("恶毒"))
        self.assertIn("爱答不理", group_talk.outsider_line("冷淡"))
        self.assertEqual(group_talk.outsider_line("照人格"), group_talk.OUTSIDER_LINE)
        # real replies to strangers
        for friendly in ("画画吧，纸上那种。你呢。", "好呀～", "宝宝晚安", "行吧，那你去喜欢点别的。", "别555了，我就是随口一句。"):
            self.assertTrue(group_talk.sounds_friendly(friendly), friendly)
        self.assertFalse(group_talk.sounds_friendly("问这种屁话，你脑子是借来的吧。"))

    def test_a_friendly_reply_to_an_outsider_is_rewritten(self):
        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        plugin = object.__new__(SimLifeWorldPlugin)
        plugin.config = self.CONFIG
        provider = SimpleNamespace(text_chat=AsyncMock(return_value=SimpleNamespace(completion_text="问这种屁话，你脑子是借来的吧。")))
        plugin.context = SimpleNamespace(get_using_provider=lambda umo: provider)
        response = SimpleNamespace(completion_text="画画吧，纸上那种。你呢。")
        self.assertEqual(asyncio.run(plugin._harsher_for_outsiders(self.event("555"), response, response.completion_text)), "问这种屁话，你脑子是借来的吧。")
        # the owner and other tones are left alone
        self.assertEqual(asyncio.run(plugin._harsher_for_outsiders(self.event("100"), response, "好呀～")), "好呀～")
        plugin.config = {**self.CONFIG, "group_settings": {"outsider_tone": "照人格"}}
        self.assertEqual(asyncio.run(plugin._harsher_for_outsiders(self.event("555"), response, "好呀～")), "好呀～")

class RewriteUsage(unittest.TestCase):
    def test_rewrites_are_counted_and_capped(self):
        import tempfile
        from pathlib import Path

        from astrbot_plugin_simlife_world.core import model_usage
        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        with tempfile.TemporaryDirectory() as tmp:
            plugin = object.__new__(SimLifeWorldPlugin)
            plugin.data_dir = Path(tmp)
            plugin.config = {"cost_settings": {"daily_call_limit": 1}}
            provider = SimpleNamespace(text_chat=AsyncMock(return_value=SimpleNamespace(completion_text="换个说法")))
            plugin.context = SimpleNamespace(get_using_provider=lambda umo: provider)
            req = SimpleNamespace(prompt="在干嘛", contexts=[], system_prompt="", image_urls=[], extra_user_content_parts=[])
            event = SimpleNamespace(unified_msg_origin="qq:FriendMessage:1", get_extra=lambda key: req)
            self.assertEqual(asyncio.run(plugin._rewrite_reply(event, "说明")), "换个说法")
            purposes = model_usage.summary(Path(tmp), datetime.now())["purposes"]
            self.assertEqual([(item["purpose"], item["calls"]) for item in purposes], [("回复重写", 1)])
            # the day's cap is used up: no second call, the original reply stays
            self.assertEqual(asyncio.run(plugin._rewrite_reply(event, "说明")), "")
            self.assertEqual(provider.text_chat.await_count, 1)

if __name__ == "__main__":
    unittest.main()
