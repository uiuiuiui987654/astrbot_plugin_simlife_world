"""群里即时接话：插件自己看群消息、自己决定接不接，不靠别的群聊插件。"""

import asyncio
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

from astrbot_plugin_simlife_world.core import group_reply
from astrbot_plugin_simlife_world.core.models import DailyPlan, SessionState, TimelineItem
from astrbot_plugin_simlife_world.core.proactive import ProactivePolicy
from astrbot_plugin_simlife_world.core.send_result import SendResult
from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

TZ = ZoneInfo("Asia/Shanghai")
NOW = datetime(2026, 11, 26, 15, 0, tzinfo=TZ)
GROUP = "qq:GroupMessage:1"


def item(state="available"):
    return TimelineItem(id="a", start="00:00", end="24:00", activity="看书", location="二楼·书房", state=state, availability="normal")


def plan(state="available"):
    return DailyPlan(date="2026-11-26", persona_id="alice", theme="", mood="", outfit=None, timeline=(item(state),))


def event(text, sender="7", name="小王", wake=False, umo=GROUP, self_id="999"):
    return SimpleNamespace(
        unified_msg_origin=umo,
        is_at_or_wake_command=wake,
        get_message_str=lambda: text,
        get_sender_id=lambda: sender,
        get_sender_name=lambda: name,
        get_self_id=lambda: self_id,
    )


def host(**reply):
    plugin = object.__new__(SimLifeWorldPlugin)
    plugin.config = {
        "group_settings": {"enable": True, "session_list": [GROUP], "share_life_enable": True},
        "group_reply_settings": {"enable": True, **reply},
        "delivery_settings": {},
        "character_settings": {"display_name": "月月"},
    }
    plugin.now = NOW
    plugin._now = lambda: plugin.now
    plugin._conversation_generations = {}
    plugin._conversation_activity_at = {}
    plugin._active_agent_counts = {}
    return plugin


class Settings(unittest.TestCase):
    def test_defaults_and_clamping(self):
        cfg = group_reply.settings({"group_reply_settings": {"base_probability": 3, "pause_seconds": 30, "max_wait_seconds": 5,
                                                              "nicknames": "小月，月宝 ", "daily_max": "x"}})
        self.assertFalse(cfg["enable"])
        self.assertEqual(cfg["base_probability"], 1.0)
        self.assertEqual(cfg["max_wait_seconds"], 30)  # never shorter than the pause it waits for
        self.assertEqual(cfg["nicknames"], ["小月", "月宝"])
        self.assertEqual(cfg["daily_max"], group_reply.DEFAULTS["daily_max"])
        self.assertEqual(group_reply.settings({}), {**group_reply.DEFAULTS, "nicknames": []})

    def test_chance(self):
        cfg = group_reply.settings({})
        self.assertEqual(group_reply.chance("今天好冷", cfg, named=True, following=False), cfg["name_probability"])
        self.assertEqual(group_reply.chance("今天好冷", cfg, named=False, following=False), cfg["base_probability"])
        self.assertEqual(group_reply.chance("今天好冷", cfg, named=False, following=True), cfg["follow_probability"])
        self.assertAlmostEqual(group_reply.chance("有人去吗？", cfg, named=False, following=False),
                               cfg["base_probability"] + cfg["question_bonus"])

    def test_noise_and_names(self):
        self.assertTrue(group_reply.is_noise("[Image][Face] "))
        self.assertFalse(group_reply.is_noise("[Image] 好看"))
        self.assertTrue(group_reply.mentions("月月今天在干嘛", ["月月"]))
        self.assertFalse(group_reply.mentions("她今天在干嘛", ["她"]))


class Log(unittest.TestCase):
    def test_only_what_came_after_her(self):
        log = group_reply.GroupLog()
        add = lambda minutes, text, hers=False: log.add(GROUP, group_reply.Line(NOW - timedelta(minutes=minutes), "7", "小王", text, hers))
        add(9, "早")
        add(8, "我也要", hers=True)
        add(5, "去哪玩")
        add(3, "[Image]")
        add(1, "那就周六")
        # a picture stays as a mark: she must know there is something she cannot see
        self.assertEqual(log.lines(GROUP, NOW), ["[5分钟前] 小王：去哪玩", "小王：[图片]", "小王：那就周六"])
        self.assertEqual(log.last_at(GROUP), NOW - timedelta(minutes=1))

    def test_grave_talk_is_not_chimed_into(self):
        log = group_reply.GroupLog()
        log.add(GROUP, group_reply.Line(NOW - timedelta(minutes=1), "7", "小王", "我外婆昨晚走了"))
        self.assertEqual(log.lines(GROUP, NOW), [])


class Limits(unittest.TestCase):
    def test_gap_hour_and_day(self):
        cfg = group_reply.settings({"group_reply_settings": {"attempts_per_hour": 2, "daily_max": 1, "min_gap_seconds": 120}})
        limiter = group_reply.ChimeLimiter()
        self.assertEqual(limiter.refusal(GROUP, NOW, cfg, NOW - timedelta(seconds=30)), "just said something in the group")
        self.assertEqual(limiter.refusal(GROUP, NOW, cfg, NOW - timedelta(minutes=5)), "")
        limiter.note_attempt(GROUP, NOW)
        limiter.note_attempt(GROUP, NOW)
        self.assertEqual(limiter.refusal(GROUP, NOW, cfg, None), "thought about it enough this hour")
        self.assertEqual(limiter.refusal(GROUP, NOW + timedelta(hours=1), cfg, None), "")
        limiter.note_sent(GROUP, NOW)
        self.assertEqual(limiter.refusal(GROUP, NOW + timedelta(hours=2), cfg, None), "chimed in enough today")
        self.assertEqual(limiter.refusal(GROUP, NOW + timedelta(days=1), cfg, None), "")


class Planning(unittest.TestCase):
    def plan_for(self, plugin, ev, roll=0.0):
        async def go():
            with patch("astrbot_plugin_simlife_world.core.mixins.group_reply.random.random", return_value=roll):
                plugin._maybe_plan_chime(ev, NOW)
            return dict(plugin._chime_task_map())

        plugin._chime_after_pause = AsyncMock()
        return asyncio.run(go())

    def test_a_lucky_message_waits_for_a_pause(self):
        plugin = host()
        tasks = self.plan_for(plugin, event("有人看昨晚的球赛吗"))
        self.assertIn(GROUP, tasks)
        plugin._chime_after_pause.assert_called_once_with(GROUP, NOW)

    def test_what_she_does_not_think_about(self):
        cases = {
            "switched off": (host(enable=False), event("有人看球赛吗")),
            "@her": (host(), event("月月在吗", wake=True)),
            "her own line": (host(), event("我在", sender="999")),
            "a picture": (host(), event("[Image]")),
            "grave news": (host(), event("我外婆昨晚走了")),
            "private chat": (host(), event("在吗", umo="qq:FriendMessage:1")),
        }
        for name, (plugin, ev) in cases.items():
            with self.subTest(name):
                self.assertEqual(self.plan_for(plugin, ev), {})

    def test_an_unlucky_roll_and_her_name(self):
        plugin = host(base_probability=0.1, name_probability=0.9)
        self.assertEqual(self.plan_for(plugin, event("今天好冷"), roll=0.5), {})
        self.assertIn(GROUP, self.plan_for(host(base_probability=0.1), event("月月今天好冷"), roll=0.5))
        self.assertIn(GROUP, self.plan_for(host(base_probability=0.1, nicknames=["小月"]), event("小月今天好冷"), roll=0.5))

    def test_one_burst_one_thought(self):
        plugin = host()

        async def go():
            pending = asyncio.get_running_loop().create_future()
            plugin._chime_tasks = {GROUP: asyncio.ensure_future(pending)}
            plugin._chime_after_pause = AsyncMock()
            with patch("astrbot_plugin_simlife_world.core.mixins.group_reply.random.random", return_value=0.0):
                plugin._maybe_plan_chime(event("再来一句"), NOW)
            plugin._chime_after_pause.assert_not_called()
            pending.cancel()

        asyncio.run(go())

    def test_her_own_log_is_read_before_astrbot_history(self):
        plugin = host()
        plugin._note_group_line(event("有人看昨晚的球赛吗"), NOW - timedelta(minutes=1))
        plugin.context = SimpleNamespace(message_history_manager=SimpleNamespace(get=AsyncMock(return_value=[])))
        self.assertEqual(asyncio.run(plugin._group_chatter_lines(GROUP, NOW)), ["小王：有人看昨晚的球赛吗"])
        plugin.context.message_history_manager.get.assert_not_awaited()


class Running(unittest.TestCase):
    def test_it_goes_through_the_proactive_path_and_counts(self):
        plugin = host(daily_max=1)
        plugin._ensure_plan_for_umo = AsyncMock(return_value=(SimpleNamespace(id="alice"), SimpleNamespace(status="ok")))
        plugin._attempt_unsolicited = AsyncMock(return_value=(True, "sent"))
        self.assertEqual(asyncio.run(plugin._run_chime(GROUP)), (True, "sent"))
        args = plugin._attempt_unsolicited.await_args.args
        self.assertEqual(args[-1], "chime")
        plugin.now = NOW + timedelta(minutes=10)
        self.assertEqual(asyncio.run(plugin._run_chime(GROUP)), (False, "chimed in enough today"))

    def test_his_sleep_and_her_last_line_are_not_the_policy_gates(self):
        plugin = host()
        plugin._agent_is_active = lambda umo: False
        plugin._reply_batch_open = lambda umo: False
        plugin._owner_still_asleep = lambda *_: True
        plugin._group_spoke_at = {GROUP: NOW - timedelta(minutes=1)}
        self.assertEqual(plugin._quick_refusal(GROUP, "chime", NOW), "")
        self.assertNotEqual(plugin._quick_refusal(GROUP, "decision", NOW), "")


class Policy(unittest.TestCase):
    def policy(self):
        config = {"group_settings": {"enable": True, "session_list": [GROUP]}, "delivery_settings": {}}
        return ProactivePolicy(config, SimpleNamespace(sessions={}), TZ)

    def test_quota_and_gaps_do_not_apply(self):
        state = SessionState(date="2026-11-26", daily_budget=1, sent_count=5, unanswered_count=3,
                             last_proactive_at=(NOW - timedelta(minutes=1)).isoformat())
        verdict = self.policy().evaluate(umo=GROUP, state=state, current_item=item(), now=NOW, trigger="chime")
        self.assertTrue(verdict.allowed, verdict.reason)
        verdict = self.policy().evaluate(umo=GROUP, state=state, current_item=item(), now=NOW, trigger="decision")
        self.assertFalse(verdict.allowed)

    def test_asleep_or_unsubscribed(self):
        state = SessionState(date="2026-11-26")
        policy = self.policy()
        self.assertEqual(policy.evaluate(umo=GROUP, state=state, current_item=item("sleep"), now=NOW, trigger="chime").reason, "sleeping")
        self.assertEqual(policy.evaluate(umo="qq:GroupMessage:2", state=state, current_item=item(), now=NOW, trigger="chime").reason,
                         "chat not subscribed")


class Delivering(unittest.TestCase):
    def deliver(self, plugin, minutes_ago=1, chime=True):
        plugin._group_topic = lambda *_: "邻居家飘来炖肉味"
        plugin._decision_settings = lambda: {}
        plugin._record_completed_personal_network_events = AsyncMock()
        plugin._group_life_context = lambda plan, now: ""
        plugin.message_generator = SimpleNamespace(generate=AsyncMock(return_value="我也看了，最后那球太离谱"),
                                                   recent_proactive_texts=AsyncMock(return_value=[]))
        plugin.interactions = SimpleNamespace(is_repetitive=lambda *_: False)
        plugin._commit_proactive = AsyncMock(return_value=True)
        plugin._note_group_line(event("有人看昨晚的球赛吗"), NOW - timedelta(minutes=minutes_ago))
        asyncio.run(plugin._deliver(GROUP, SimpleNamespace(id="alice"), plan(), "想接一句", 0, 1, decide=True, chime=chime))
        return plugin

    def test_answers_the_group_even_with_sharing_on(self):
        from astrbot_plugin_simlife_world.core.mixins.proactive import GROUP_CHIME_INTENT

        plugin = self.deliver(host())
        kwargs = plugin.message_generator.generate.await_args.kwargs
        self.assertTrue(kwargs["intent"].startswith(GROUP_CHIME_INTENT))
        self.assertIn("- 小王：有人看昨晚的球赛吗", kwargs["intent"])
        self.assertTrue(kwargs["decide"] and kwargs["chiming"])
        self.assertEqual(kwargs["chatter"], ["小王：有人看昨晚的球赛吗"])
        self.assertTrue(plugin._commit_proactive.await_args.kwargs["chime"])

    def test_a_scheduled_group_message_leaves_talk_that_died_down(self):
        # 12-04: 「反正我bot也不常开」 at 16:00, her 「bot开着不维护…」 at 16:37 with nothing said in between
        plugin = host()
        plugin.config["group_settings"]["share_life_enable"] = False
        plugin = self.deliver(plugin, minutes_ago=30, chime=False)
        plugin.message_generator.generate.assert_not_awaited()
        # a chime-in doesn't dig up talk from half an hour ago either (12-13: 「丁真那时候是真没包装」 22 minutes on)
        plugin = self.deliver(host(), minutes_ago=30)
        plugin.message_generator.generate.assert_not_awaited()

    def test_more_group_talk_does_not_void_it_but_her_own_reply_does(self):
        plugin = host()
        plugin.message_segmenter = SimpleNamespace(
            split=lambda text: SimpleNamespace(mode="none", source_length=len(text), segments=[text], threshold=1, skipped_reason=""),
            interval_for=lambda piece: 0,
        )
        plugin.context = SimpleNamespace(send_message=AsyncMock(return_value=True))
        plugin.message_generator = SimpleNamespace(record_conversation=AsyncMock(return_value=True))
        persona = SimpleNamespace(id="alice")

        plugin._mark_conversation_activity(GROUP)  # someone else said something while she wrote
        sent = asyncio.run(plugin._commit_proactive(GROUP, persona, "想接一句", "哈哈真的", 0, chime=True, chime_since=None))
        self.assertIsInstance(sent, SendResult)
        self.assertTrue(sent.complete and not sent.interrupted)

        plugin.context.send_message.reset_mock()
        before = plugin._spoke_in_group_at(GROUP)
        plugin._group_spoke_at[GROUP] = NOW + timedelta(seconds=5)  # she answered an @ meanwhile
        self.assertFalse(asyncio.run(plugin._commit_proactive(GROUP, persona, "想接一句", "哈哈", 0, chime=True, chime_since=before)))
        plugin.context.send_message.assert_not_awaited()


class OtherSpeakers(unittest.TestCase):
    def test_finds_the_plugins_that_also_talk_in_groups(self):
        stars = [SimpleNamespace(name="astrbot_plugin_group_chat_plus", activated=True),
                 SimpleNamespace(name="astrbot_plugin_proactive_chat", activated=False),
                 SimpleNamespace(name="meme_manager", activated=True)]
        core = {"provider_ltm_settings": {"active_reply": {"enable": True}}}
        found = group_reply.other_speakers(stars, core)
        self.assertEqual(len(found), 2)
        self.assertIn("group_chat_plus", found[0])
        self.assertEqual(group_reply.other_speakers([], {}), [])


if __name__ == "__main__":
    unittest.main()
