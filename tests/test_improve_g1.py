"""群里接话：12 月 6–14 日两个群的真实问题（名字子串误判、没人理还在说、看不见图片、跟着别的机器人说……）。

句子都来自真实记录（群友昵称、QQ 号换成了虚构的）。
"""

import asyncio
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

from astrbot_plugin_simlife_world.core import group_chatter, group_recall, group_reply, group_talk, group_voice
from astrbot_plugin_simlife_world.core.message_generator import FOLLOW_UP_RULE, GROUP_CHIME_RULE, ProactiveMessageGenerator
from astrbot_plugin_simlife_world.core.models import DailyPlan, TimelineItem
from astrbot_plugin_simlife_world.core.persona import PersonaContext
from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

TZ = ZoneInfo("Asia/Shanghai")
NOW = datetime(2026, 12, 14, 19, 46, tzinfo=TZ)
GROUP = "qq:GroupMessage:1"
OWNER = "42"
PATCH_RANDOM = "astrbot_plugin_simlife_world.core.mixins.group_reply.random.random"


# message chain parts are told apart by their class name, like AstrBot's components
class Image:
    pass


class Video:
    pass


class At:
    def __init__(self, qq, name=""):
        self.qq, self.name = qq, name


class Reply:
    def __init__(self, sender_id, text="", nickname=""):
        self.sender_id, self.message_str, self.sender_nickname = sender_id, text, nickname


def event(text, sender="7", name="小王", wake=False, chain=(), self_id="999"):
    return SimpleNamespace(
        unified_msg_origin=GROUP,
        is_at_or_wake_command=wake,
        get_message_str=lambda: text,
        get_messages=lambda: list(chain),
        get_sender_id=lambda: sender,
        get_sender_name=lambda: name,
        get_self_id=lambda: self_id,
    )


def host(data_dir=None, **reply):
    plugin = object.__new__(SimLifeWorldPlugin)
    plugin.config = {
        "group_settings": {"enable": True, "session_list": [GROUP]},
        "group_reply_settings": {"enable": True, **reply},
        "delivery_settings": {},
        "character_settings": {"display_name": "月月"},
        "friend_settings": {"session_list": [f"qq:FriendMessage:{OWNER}"]},
    }
    if data_dir is not None:
        plugin.data_dir = Path(data_dir)
    plugin.now = NOW
    plugin._now = lambda: plugin.now
    plugin._conversation_generations = {}
    plugin._conversation_activity_at = {}
    plugin._active_agent_counts = {}
    return plugin


def plan_for(plugin, ev, roll=0.0):
    async def go():
        with patch(PATCH_RANDOM, return_value=roll):
            plugin._maybe_plan_chime(ev, plugin.now)
        return dict(plugin._chime_task_map())

    plugin._chime_after_pause = AsyncMock()
    return asyncio.run(go())


class NameAndBotWords(unittest.TestCase):
    def test_a_date_is_not_her_name(self):
        for text in ("理论上12月月底是领明年1月工资，压一个月只是正常按时发了而已（）", "这个月月薪又没涨", "每月月初还房贷"):
            self.assertFalse(group_reply.mentions(text, ["月月"]), text)
        for text in ("月月在吗", "@月月 你好", "月月今天干嘛了", "叫上月月一起", "那月月呢"):
            self.assertTrue(group_reply.mentions(text, ["月月"]), text)

    def test_a_date_does_not_raise_the_odds_or_reset_the_streak(self):
        plugin = host(base_probability=0.1, name_probability=0.9)
        limiter = plugin._chime_limiter()
        limiter.note_sent(GROUP, NOW - timedelta(hours=3))
        limiter.note_sent(GROUP, NOW - timedelta(hours=2))
        self.assertEqual(plan_for(plugin, event("理论上12月月底是领明年1月工资"), roll=0.5), {})
        self.assertEqual(limiter._count(GROUP, NOW).ignored, 2)

    def test_drones_and_bot_matches_are_not_about_her(self):
        for text in ("北京持无人机犯法了解下", "打人机都输", "扫地机器人好用吗"):
            self.assertFalse(group_reply.calls_her_a_bot(text), text)
        for text in ("你是人机吧", "人机", "你是机器人吧", "人工智障"):
            self.assertTrue(group_reply.calls_her_a_bot(text), text)


class MadeUpAndVerdicts(unittest.TestCase):
    def test_made_up_experiences_are_caught(self):
        for text in ("我家那台当年可不便宜", "我光给车胎打过气", "ow我也删过，后来下回来一半", "至少我没被卡过",
                     "我还真没见过实装和预览一样的"):
            self.assertTrue(any("经历" in found for found in group_voice.problems(text)), text)

    def test_honest_or_plain_lines_pass(self):
        for text in ("我咋没看懂", "换谁都得跑", "我没玩过这个", "我过两天再看", "我觉得他打过", "这不算啥", "玩得来吗",
                     "笑死", "真的假的"):
            self.assertEqual(group_voice.problems(text), [], text)

    def test_one_line_verdicts_that_got_through(self):
        for text in ("举报完还去看战绩，够狠", "仨号都稳着，运气不错啊", "胜率正的就别老喊输了，心里输不算输",
                     "这梗接得，我直接噎住", "铁拳锤妹缝一起，那画面有点怪"):
            self.assertTrue(any("点评腔" in found for found in group_voice.problems(text)), text)

    def test_swearing_is_not_repeated(self):
        self.assertTrue(any("脏话" in found for found in group_voice.problems("什么叫傻逼ai作业")))
        self.assertEqual(group_voice.problems("什么ai作业"), [])

    def test_a_short_read_back_opening_is_cut(self):
        self.assertEqual(group_voice.drop_echo_lead("加班到这点，那碗粉不算白吃", ["豆豆：加班越多真的减肥难度越大呀"]), "那碗粉不算白吃")
        self.assertEqual(group_voice.drop_echo_lead("额度送得多，缺点也能忍嘛", ["阿杰：但他送了500额度("]), "缺点也能忍嘛")
        # her own opening still stays
        self.assertEqual(group_voice.drop_echo_lead("同名同姓撞上热搜，这误会够离谱的", ["凭栏：这个雷军不是小米的雷军"]),
                         "同名同姓撞上热搜，这误会够离谱的")


class Scripted:
    def __init__(self, answers):
        self.answers, self.prompts = list(answers), []

    async def text_chat(self, prompt, session_id):
        self.prompts.append(prompt)
        return SimpleNamespace(completion_text=self.answers.pop(0))


def verdict(text, unknown=(), decision="send"):
    return json.dumps({"decision": decision, "reason": "想接", "text": text, "unknown": list(unknown)}, ensure_ascii=False)


def chime(chatter, *answers):
    provider = Scripted(answers)
    context = SimpleNamespace(get_provider_by_id=lambda _: None, get_using_provider=lambda: provider)
    generator = ProactiveMessageGenerator(context, {"delivery_settings": {"recent_chat_messages": 0}})
    text = asyncio.run(generator.generate(
        umo=GROUP, persona=PersonaContext("alice", "persona"), current_time=NOW, current_state="在群里",
        intent="看到群里在聊\n" + "\n".join(f"- {line}" for line in chatter), unanswered_count=0, decide=True,
        include_history=False, group_mode=True, chiming=True, chatter=list(chatter),
    ))
    return text, provider.prompts, generator


class ChimeWriting(unittest.TestCase):
    def test_she_said_she_does_not_get_it_and_still_guessed(self):
        text, prompts, generator = chime(["Nix：没事 玩机械教 一切都会好起来的"], verdict("机械教听着就不太轻松", ["机械教"]))
        self.assertEqual(text, "")
        self.assertEqual(len(prompts), 1)
        self.assertEqual(generator.take_unknown_terms(GROUP), ["机械教"])  # still looked up in the background

    def test_asking_what_it_is_is_fine(self):
        text, _, _ = chime(["Nix：没事 玩机械教 一切都会好起来的"], verdict("机械教是啥", ["机械教"]))
        self.assertEqual(text, "机械教是啥")

    def test_saying_another_bots_line_again_is_dropped(self):
        text, prompts, _ = chime(["GPT白曜：好赢就少说话，多截战绩。"], verdict("好赢就多截点"))
        self.assertEqual(text, "")
        self.assertEqual(len(prompts), 1)  # not worth a rewrite
        self.assertEqual(group_voice.echoes("玩得来吗", ["GPT白曜：好赢就少说话，多截战绩。"]), "")

    def test_the_rule_names_what_she_cannot_see_and_what_is_not_hers(self):
        for needle in ("[图片]", "@某人", "时政", "地狱梗", "昵称", "decision 就选 silent", "脏话"):
            self.assertIn(needle, GROUP_CHIME_RULE)


class FollowUpOnlyWhileWarm(unittest.TestCase):
    def generate(self, now):
        history = [
            {"role": "user", "content": [{"type": "text", "text": "洗完澡想到个点子"},
                                         {"type": "text", "text": "<system_reminder>Current datetime: 2026-12-10 12:00</system_reminder>"}]},
            {"role": "assistant", "content": "什么点子"},
        ]
        manager = SimpleNamespace(
            get_curr_conversation_id=AsyncMock(return_value="c1"),
            get_conversation=AsyncMock(return_value=SimpleNamespace(history=json.dumps(history, ensure_ascii=False))),
        )
        provider = Scripted(["在路上了"])
        context = SimpleNamespace(get_provider_by_id=lambda _: None, get_using_provider=lambda: provider,
                                  conversation_manager=manager)
        generator = ProactiveMessageGenerator(context, {"delivery_settings": {}})
        asyncio.run(generator.generate(
            umo="qq:FriendMessage:42", persona=PersonaContext("alice", "persona"), current_time=now,
            current_state="", intent="忽然想说点什么", unanswered_count=0,
        ))
        return provider.prompts[0]

    def test_a_talk_from_yesterday_is_not_carried_on(self):
        self.assertNotIn("【衔接要求】", self.generate(datetime(2026, 12, 11, 11, 7, tzinfo=TZ)))
        self.assertIn("【衔接要求】", self.generate(datetime(2026, 12, 10, 13, 0, tzinfo=TZ)))
        self.assertIn("具体是什么", FOLLOW_UP_RULE)


class Limits(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_nobody_answering_backs_her_off_for_hours(self):
        cfg = group_reply.settings({"group_reply_settings": {"enable": True, "min_gap_seconds": 50}})
        limiter = group_reply.ChimeLimiter()
        morning = NOW.replace(hour=8)  # all in one day: a new day halves the count
        for hours in range(4):
            limiter.note_sent(GROUP, morning + timedelta(hours=hours))
        last = morning + timedelta(hours=3)
        self.assertIn("nobody answered", limiter.refusal(GROUP, last + timedelta(minutes=50), cfg, last))
        self.assertEqual(limiter.refusal(GROUP, last + timedelta(minutes=61), cfg, last), "")
        for hours in range(4, 8):
            limiter.note_sent(GROUP, morning + timedelta(hours=hours))
        self.assertEqual(limiter.backoff_seconds(GROUP, morning, cfg), group_reply.BACKOFF_CAP_SECONDS)
        limiter.note_answered(GROUP, morning)
        self.assertEqual(limiter.backoff_seconds(GROUP, morning, cfg), 0)

    def test_mute_count_and_streak_survive_a_restart(self):
        path = Path(self.tmp.name) / group_reply.STATE_FILE
        cfg = group_reply.settings({"group_reply_settings": {"enable": True, "daily_max": 2}})
        limiter = group_reply.ChimeLimiter(path)
        limiter.note_sent(GROUP, NOW - timedelta(hours=2))
        limiter.note_sent(GROUP, NOW - timedelta(minutes=10))
        again = group_reply.ChimeLimiter(path)
        self.assertEqual(again.sent_today(GROUP, NOW), 2)
        self.assertEqual(again._count(GROUP, NOW).ignored, 2)
        self.assertEqual(again.refusal(GROUP, NOW, cfg, None), "chimed in enough today")
        # her last chime-in counts even though the plugin forgot when she last spoke
        cfg = {**cfg, "daily_max": 0}
        self.assertIn("nobody answered", again.refusal(GROUP, NOW, cfg, None))
        again.mute(GROUP, NOW, 90)
        self.assertTrue(group_reply.ChimeLimiter(path).muted(GROUP, NOW + timedelta(minutes=30)))
        self.assertFalse(group_reply.ChimeLimiter(path).muted(GROUP, NOW + timedelta(minutes=91)))

    def test_shut_up_holds_after_a_reload_and_plans_nothing(self):
        plugin = host(self.tmp.name)
        with patch("astrbot_plugin_simlife_world.core.mixins.group_reply.asyncio.create_task") as start:
            plugin._maybe_plan_chime(event("你先安静", wake=True), NOW)
            plugin._group_spoke_at = {GROUP: NOW - timedelta(seconds=20)}
            plugin._maybe_plan_chime(event("闭嘴"), NOW)
            start.assert_not_called()
        reloaded = host(self.tmp.name)
        self.assertTrue(reloaded._group_muted(GROUP))
        reloaded.now = NOW + timedelta(minutes=91)
        self.assertFalse(reloaded._group_muted(GROUP))

    def test_told_she_butts_in_counts_like_being_ignored(self):
        plugin = host()
        plugin._group_spoke_at = {GROUP: NOW - timedelta(seconds=30)}
        plan_for(plugin, event("你教我做事，"), roll=1.0)
        self.assertEqual(plugin._chime_limiter()._count(GROUP, NOW).ignored, 2)


class WhatShePlansAround(unittest.TestCase):
    def test_another_bot_is_not_a_reason_to_chime_in(self):
        self.assertEqual(plan_for(host(), event("好赢就少说话，多截战绩。", sender="3906", name="GPT白曜")), {})
        self.assertEqual(plan_for(host(other_bots=["3906"]), event("好赢就少说话，多截战绩。", sender="3906", name="白曜")), {})
        plugin = host(other_bots=["3906"])
        plugin._note_group_line(event("好赢就少说话，多截战绩。", sender="3906", name="白曜"), NOW - timedelta(seconds=30))
        plugin._note_group_line(event("64.8%胜率还说自己一直输"), NOW - timedelta(seconds=20))
        self.assertEqual(asyncio.run(plugin._group_chatter_lines(GROUP, NOW)), ["小王：64.8%胜率还说自己一直输"])

    def test_off_limits_talk(self):
        for text in ("什么，13岁，介绍给我（不是）", "太地狱了——", "【人民日报：唱空中国经济者终会落空】"):
            self.assertEqual(plan_for(host(), event(text)), {}, text)
        now = datetime(2026, 12, 13, 13, 50, tzinfo=timezone.utc)
        row = lambda minutes, text: SimpleNamespace(
            id=100 - minutes, created_at=(now - timedelta(minutes=minutes)).replace(tzinfo=None), sender_id="7",
            sender_name="晴酱", content={"type": "user", "message": [{"type": "plain", "text": text}]})
        self.assertEqual(group_chatter.lines_since_her([row(3, "【人民日报：唱空中国经济者终会落空】"), row(1, "美✌️不要发这种话")], now), [])

    def test_said_to_someone_else(self):
        cases = [
            event("@晴酱(3641) 你有男朋友吗", chain=[At("3641", "晴酱")]),
            event("那你想回养猪场吗", chain=[Reply("825", "一年工资和养猪场年终奖六四开", "豆豆")]),
        ]
        for ev in cases:
            self.assertEqual(plan_for(host(), ev), {})
        self.assertIn(GROUP, plan_for(host(), event("月月 你有男朋友吗", chain=[At("3641", "晴酱")])))
        self.assertIn(GROUP, plan_for(host(), event("有人看昨晚的球赛吗")))

    def test_pictures_stay_in_the_log_as_marks(self):
        plugin = host()
        plugin._note_group_line(event("大卡", chain=[Image()]), NOW - timedelta(seconds=40))
        plugin._note_group_line(event("", chain=[Video()]), NOW - timedelta(seconds=30))
        self.assertEqual(asyncio.run(plugin._group_chatter_lines(GROUP, NOW)), ["小王：[图片] 大卡", "小王：[视频]"])
        self.assertEqual(plan_for(plugin, event("", chain=[Image()])), {})  # a picture alone starts nothing

    def test_her_owners_lines_say_so(self):
        plugin = host()
        plugin._note_group_line(event("你明明就有车", sender=OWNER, name="阿杰"), NOW - timedelta(seconds=30))
        self.assertEqual(asyncio.run(plugin._group_chatter_lines(GROUP, NOW)), ["阿杰（你的主人）：你明明就有车"])


class RepliesWhenAddressed(unittest.TestCase):
    def test_a_stranger_asks_about_her_owner(self):
        ev = event("这是你的谁？", sender="17", name="力曼", wake=True, chain=[At("999"), At(OWNER, "猫喵")])
        note = group_talk.note_for(ev, {OWNER})
        self.assertIn("「猫喵」就是你的主人", note)
        self.assertTrue(note.endswith("）"))
        self.assertNotIn("就是你的主人", group_talk.note_for(event("这是谁", sender="17", chain=[At("55", "路人")]), {OWNER}))

    def test_told_to_shut_up_she_does_not_talk_back(self):
        self.assertIn("别顶回去", group_talk.note_for(event("闭嘴", wake=True), {OWNER}))
        self.assertNotIn("别顶回去", group_talk.note_for(event("你在干嘛", wake=True), {OWNER}))

    def test_her_owner_asks_about_her_car(self):
        with tempfile.TemporaryDirectory() as tmp:
            plugin = host(tmp)
            note = plugin._group_owner_question_note(event("你有车吗", sender=OWNER), "alice", NOW)
            self.assertIn("你有 3 辆车", note)
            self.assertNotIn("沪A", note)
            self.assertEqual(plugin._group_owner_question_note(event("你有车吗", sender="17"), "alice", NOW), "")
            self.assertEqual(plugin._group_owner_question_note(event("今天好冷", sender=OWNER), "alice", NOW), "")


class PrivacyAndTrim(unittest.TestCase):
    def test_their_company_and_advice_are_not_her_private_life(self):
        flt = SimLifeWorldPlugin._filter_group_reply
        self.assertEqual(flt("我看你们公司挺能折腾的", user_text="我们公司又要加班了"), "我看你们公司挺能折腾的")
        self.assertEqual(flt("我觉得你下班就该关手机", user_text="下班了还在回消息"), "我觉得你下班就该关手机")
        self.assertEqual(flt("出门记得带伞", user_text="要下雨了"), "出门记得带伞")
        self.assertEqual(flt("我今天下班早，回家路上看到猫"), "这个就不在群里说了。")
        self.assertEqual(flt("你看我家里乱的"), "这个就不在群里说了。")

    def test_a_third_line_telling_something_is_not_nagging(self):
        trim = SimLifeWorldPlugin._trim_chat_flow
        for text, said in (("嗯\n今天下雨\n把伞落公司了", "你那边下雨没"), ("记得\n那家店还开着\n去年我们还一起去过", "还记得那家店吗"),
                           ("还行\n就是有点咸\n不是很合我胃口", "好吃吗"), ("看完了\n结局挺意外的\n先是主角死了，后来又活了", "看完没")):
            self.assertEqual(trim(text, said, []), text)
        self.assertEqual(trim("吃完了\n有点撑\n去把碗洗了", "吃完没", []), "吃完了\n有点撑")


class GroupRecallReadsAstrBotTurns(unittest.TestCase):
    HISTORY = [
        {"role": "user", "content": [
            {"type": "text", "text": "你有车吗"},
            {"type": "text", "text": "<Quoted Message>\n(月月): 我光给车胎打过气\n</Quoted Message>"},
            {"type": "text", "text": f"<system_reminder>User ID: {OWNER}, Nickname: 阿杰\nCurrent datetime: 2026-12-09 11:06 (CST), Weekday: Wednesday</system_reminder>"},
            {"type": "text", "text": "<system_reminder>You are in a group chat. Belows are group chat context after your last reply:\n"
                                     "--- BEGIN CONTEXT---\n[小雪/23:54:51]:  这钱确实该她挣\n[阿杰/10:58:02]:  [Quote(小雪: 这钱)] [At: 小雪] 那是\n"
                                     "[小雪/11:01:00]:  [Image]\n--- END CONTEXT---</system_reminder>"},
        ]},
        {"role": "assistant", "content": "没有 自行车也算车吧"},
        {"role": "user", "content": "（这条是你自己主动发的）\n起因：看到群里在聊 <system_reminder>Current datetime: 2026-12-09 12:29</system_reminder>"},
        {"role": "assistant", "content": "玩得来吗"},
    ]

    def test_his_lines_are_found(self):
        entries = group_recall.parse(self.HISTORY)
        self.assertEqual([(entry["who"], entry["text"]) for entry in entries], [
            ("小雪", "这钱确实该她挣"), ("阿杰", "@小雪 那是"), ("阿杰", "你有车吗"), ("你", "没有 自行车也算车吧"), ("你", "玩得来吗"),
        ])
        self.assertEqual(entries[0]["at"], datetime(2026, 12, 8, 23, 54, 51))  # the night before
        self.assertEqual([entry["id"] for entry in entries[:3]], ["", OWNER, OWNER])
        self.assertEqual(entries[-1]["at"], datetime(2026, 12, 9, 12, 29))
        note = group_recall.note(entries, OWNER, datetime(2026, 12, 9, 12, 40), "在干嘛")
        self.assertIn("他（主人）：你有车吗", note)
        self.assertIn("12:29 你回：玩得来吗", note)


if __name__ == "__main__":
    unittest.main()
