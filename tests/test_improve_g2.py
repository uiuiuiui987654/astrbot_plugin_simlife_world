"""G2: proactive messages in groups (windows, the decision loop, the night message, chime-ins) and the
private proactive checks found in the 12-04 … 12-14 chat logs."""

import asyncio
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from zoneinfo import ZoneInfo

from astrbot_plugin_simlife_world.core import group_reply, owner_rhythm
from astrbot_plugin_simlife_world.core.mixins import scheduling
from astrbot_plugin_simlife_world.core.mixins.proactive import (
    GROUP_CHIME_RECORD,
    GROUP_QUIET,
    REPEAT_NOTE,
    _echoes_reply,
    _fresh_talk,
    _said_part,
)
from astrbot_plugin_simlife_world.core.models import DailyPlan, SessionState, TimelineItem
from astrbot_plugin_simlife_world.core.proactive import ProactivePolicy
from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

from tests.test_proactive_concurrency import FRIEND as PRIVATE
from tests.test_proactive_concurrency import PERSONA, PLAN, host as private_host, writer

TZ = ZoneInfo("Asia/Shanghai")
NOW = datetime(2026, 12, 12, 19, 0, tzinfo=TZ)
GROUP = "大肥鱼:GroupMessage:616114052"
FRIEND = "大肥鱼:FriendMessage:2330549597"


def item(state="available", start="00:00", end="24:00"):
    return TimelineItem(id=f"{start}", start=start, end=end, activity="看书", location="二楼·书房", state=state, availability="normal")


def day(*items):
    return DailyPlan(date=NOW.date().isoformat(), persona_id="alice", theme="", mood="", outfit=None, timeline=items or (item(),))


def event(text, sender="7", name="小王"):
    return SimpleNamespace(
        unified_msg_origin=GROUP,
        is_at_or_wake_command=False,
        get_message_str=lambda: text,
        get_sender_id=lambda: sender,
        get_sender_name=lambda: name,
        get_self_id=lambda: "999",
    )


def group_host(share=False, chime=True, **reply):
    plugin = object.__new__(SimLifeWorldPlugin)
    plugin.config = {
        "group_settings": {"enable": True, "session_list": [GROUP], "share_life_enable": share},
        "friend_settings": {"enable": True, "session_list": [FRIEND]},
        "group_reply_settings": {"enable": chime, "min_gap_seconds": 50, **reply},
        "delivery_settings": {"minimum_idle_for_window_minutes": 20},
    }
    plugin.now = NOW
    plugin._now = lambda: plugin.now
    plugin.timezone = TZ
    plugin.delivery_locks = {}
    plugin._conversation_generations = {}
    plugin._conversation_activity_at = {}
    plugin._active_agent_counts = {}
    plugin._quiet_decisions = {}
    plugin.user_states = SimpleNamespace(is_sleeping=lambda _now: False)
    plugin.storage = SimpleNamespace(sessions={}, save_sessions=AsyncMock())
    plugin.policy = ProactivePolicy(plugin.config, plugin.storage, TZ)
    plugin._life_needs = lambda *_: {}
    return plugin


def someone_says(plugin, minutes_ago, text="有人看昨晚的球赛吗", name="小王"):
    """What _handle_incoming does with a group message."""
    at = NOW - timedelta(minutes=minutes_ago)
    plugin._note_group_line(event(text, name=name), at)
    plugin._mark_conversation_activity(GROUP, at)
    plugin.policy.record_incoming(GROUP, at)


class GroupWindows(unittest.IsolatedAsyncioTestCase):
    """group-window-never-sends-when-sharing-off: 0 of 10 group windows went out in 10 days."""

    async def attempt(self, plugin, trigger="window"):
        plugin._deliver = AsyncMock(return_value=True)
        result = await plugin._attempt_unsolicited(GROUP, PERSONA, day(), "在群里冒一句雨又下了", trigger)
        return result, plugin._deliver

    async def test_a_window_answers_fresh_talk_without_waiting_for_silence(self):
        plugin = group_host()
        someone_says(plugin, 2)
        (sent, reason), deliver = await self.attempt(plugin)
        self.assertEqual((sent, reason), (True, "sent"))
        self.assertTrue(deliver.await_args.kwargs["chime"])
        # counted by the chime-in limits like any other chime-in
        self.assertEqual(plugin._chime_limiter().sent_today(GROUP, NOW), 1)

    async def test_a_quiet_group_is_tried_again_later_without_a_model_call(self):
        plugin = group_host()
        someone_says(plugin, 21)
        (sent, reason), deliver = await self.attempt(plugin)
        self.assertEqual((sent, reason), (False, GROUP_QUIET))
        deliver.assert_not_awaited()
        self.assertTrue(plugin._should_retry_window(GROUP, GROUP_QUIET))

    async def test_the_chime_in_limits_apply(self):
        plugin = group_host()
        someone_says(plugin, 2)
        plugin._chime_limiter().mute(GROUP, NOW, 90)
        (sent, reason), deliver = await self.attempt(plugin)
        self.assertEqual((sent, reason), (False, "told to be quiet"))
        deliver.assert_not_awaited()

    async def test_with_sharing_on_the_window_still_waits_for_quiet(self):
        plugin = group_host(share=True)
        someone_says(plugin, 5)
        (sent, reason), deliver = await self.attempt(plugin)
        self.assertEqual((sent, reason), (False, "chat not quiet yet"))
        deliver.assert_not_awaited()

    def test_the_policy_gate(self):
        plugin = group_host()
        state = SessionState(date=NOW.date().isoformat(), daily_budget=1,
                             last_user_message_at=(NOW - timedelta(minutes=2)).isoformat())
        self.assertEqual(plugin.policy._gate(GROUP, state, item(), NOW, "window"), "")
        sharing = ProactivePolicy({**plugin.config, "group_settings": {**plugin.config["group_settings"], "share_life_enable": True}},
                                  plugin.storage, TZ)
        self.assertEqual(sharing._gate(GROUP, state, item(), NOW, "window"), "chat not quiet yet")
        self.assertEqual(plugin.policy._gate(FRIEND, state, item(), NOW, "window"), "chat not quiet yet")

    def test_retry_timing_and_idle(self):
        plugin = group_host()
        plugin._window_retry_counts = {}
        run_at = plugin._window_retry_run_at(GROUP, day(), GROUP_QUIET)
        self.assertTrue(timedelta(minutes=20) <= run_at - NOW <= timedelta(minutes=40))
        self.assertIn(GROUP_QUIET, scheduling.IDLE_STOP_REASONS)


class DecisionLoop(unittest.TestCase):
    """group-decision-loop-answers-stale-talk (+ dups): it only ever answered talk 8–12 minutes old."""

    def run_loop(self, plugin):
        plugin._ensure_plan_for_umo = AsyncMock(return_value=(SimpleNamespace(id="alice"), day()))
        plugin._due_followup = Mock(return_value=None)
        plugin._attempt_unsolicited = AsyncMock(return_value=(False, "decided to stay quiet"))
        asyncio.run(plugin._run_decision_opportunities())
        return [call.args[0] for call in plugin._attempt_unsolicited.await_args_list]

    def test_left_to_the_chime_in_when_it_is_on(self):
        plugin = group_host()
        someone_says(plugin, 9)
        self.assertEqual(self.run_loop(plugin), [FRIEND])

    def test_without_chime_in_it_answers_talk_that_is_still_going(self):
        plugin = group_host(chime=False)
        someone_says(plugin, 2)
        self.assertEqual(self.run_loop(plugin), [FRIEND, GROUP])

    def test_sharing_on_and_private_chats_unchanged(self):
        plugin = group_host(share=True)
        someone_says(plugin, 2)
        self.assertEqual(self.run_loop(plugin), [FRIEND])  # the group is talking: don't butt in
        plugin = group_host(share=True)
        someone_says(plugin, 9)
        self.assertEqual(self.run_loop(plugin), [FRIEND, GROUP])

    def test_a_decision_in_a_quiet_group_costs_no_model_call(self):
        plugin = group_host(chime=False)
        someone_says(plugin, 10)
        plugin._deliver = AsyncMock(return_value=True)
        result = asyncio.run(plugin._attempt_unsolicited(GROUP, PERSONA, day(), "忽然想说点什么", "decision"))
        self.assertEqual(result, (False, GROUP_QUIET))
        plugin._deliver.assert_not_awaited()


class NightMessage(unittest.TestCase):
    """sleep-exception-scheduled-for-groups: 「半夜醒了，忽然想到对方」 became a group chime-in during her sleep."""

    def schedule(self, umo):
        plugin = group_host()
        plugin.config["delivery_settings"]["sleep_exception_probability"] = 1.0
        plugin.runtime = Mock()
        plugin.now = NOW.replace(hour=0, minute=10)
        state = SessionState(date=NOW.date().isoformat())
        plan = day(item("sleep", "00:00", "09:40"), item("available", "09:40", "24:00"))
        asyncio.run(plugin._schedule_sleep_exception(umo, PERSONA, plan, state))
        return [call.args[0] for call in plugin.runtime.add_date_job.call_args_list]

    def test_only_private_chats_get_one(self):
        self.assertEqual(self.schedule(GROUP), [])
        self.assertTrue(any(job.endswith("plan:sleep") for job in self.schedule(FRIEND)))

    def test_a_group_never_takes_the_night_trigger(self):
        self.assertEqual(group_host()._quick_refusal(GROUP, "sleep", NOW), "sleeping")
        self.assertEqual(group_host(share=True)._quick_refusal(GROUP, "sleep", NOW), "sleeping")


class ChimeRace(unittest.IsolatedAsyncioTestCase):
    """chime-after-other-proactive-race: a chime-in waiting for the lock went out right after her other message."""

    async def test_she_spoke_while_the_chime_in_waited(self):
        plugin = group_host()
        someone_says(plugin, 0.2)
        plugin._deliver = AsyncMock(return_value=True)
        lock = plugin.delivery_locks.setdefault(GROUP, asyncio.Lock())
        async with lock:
            task = asyncio.create_task(plugin._attempt_unsolicited(GROUP, PERSONA, day(), "看到群里在聊，想接一句", "chime"))
            await asyncio.sleep(0)
            plugin._group_spoke_at = {GROUP: NOW}  # the window message holding the lock went out
        self.assertEqual(await task, (False, "chat not quiet yet"))
        plugin._deliver.assert_not_awaited()

    async def test_an_older_line_of_hers_does_not_block_it(self):
        plugin = group_host()
        plugin._group_spoke_at = {GROUP: NOW - timedelta(minutes=3)}
        someone_says(plugin, 0.2)
        plugin._deliver = AsyncMock(return_value=True)
        self.assertEqual(await plugin._attempt_unsolicited(GROUP, PERSONA, day(), "看到群里在聊，想接一句", "chime"), (True, "sent"))


class ChimeTalk(unittest.TestCase):
    """chime-window-stale-topic / chime-stale-topic-window-and-notes: 12-13 「丁真那时候是真没包装」 22 minutes on."""

    def deliver(self, plugin, chime=True, intent="看到群里在聊，想接一句"):
        plugin._decision_settings = lambda: {}
        plugin._record_completed_personal_network_events = AsyncMock()
        plugin._group_life_context = lambda plan, now: ""
        plugin._knowledge_notes = AsyncMock(return_value="")
        plugin.message_generator = SimpleNamespace(generate=AsyncMock(return_value="6.3降智是真的"),
                                                   recent_proactive_texts=AsyncMock(return_value=[]))
        plugin.interactions = SimpleNamespace(is_repetitive=lambda *_: False)
        plugin._commit_proactive = AsyncMock(return_value=True)
        asyncio.run(plugin._deliver(GROUP, PERSONA, day(), intent, 0, 1, decide=True, chime=chime))
        return plugin

    def test_talk_from_twenty_minutes_ago_is_left_out(self):
        plugin = group_host()
        someone_says(plugin, 22, "丁真相比之下显得真是纯了", "自娱自乐")
        someone_says(plugin, 22, "没有自带资本运作", "自娱自乐")
        someone_says(plugin, 2, "没有钢铁侠不看", "群友A")
        someone_says(plugin, 0.2, "6.3已经开始降智了吗", "Monika_怡红公子")
        plugin = self.deliver(plugin)
        kwargs = plugin.message_generator.generate.await_args.kwargs
        self.assertEqual(kwargs["chatter"], ["群友A：没有钢铁侠不看", "Monika_怡红公子：6.3已经开始降智了吗"])
        # only the fresh lines go to the knowledge base, as a transcript: find_in matches what was
        # said and leaves the senders' nicknames (and the other members') out
        call = plugin._knowledge_notes.await_args
        self.assertEqual(call.args[0], "群友A：没有钢铁侠不看\nMonika_怡红公子：6.3已经开始降智了吗")
        self.assertIn("speakers", call.kwargs)

    def test_old_lines_stay_as_background_only_when_there_is_little_new_talk(self):
        rows = ["[10分钟前] Nix：我现在手上仨克劳德号了", "[9分钟前] Nix：都没封", "Joker：你打pvp还是pve？"]
        self.assertEqual(_fresh_talk(rows), rows)
        busy = rows + ["Nix：pve", "Joker：那还行"]
        self.assertEqual(_fresh_talk(busy), ["Joker：你打pvp还是pve？", "Nix：pve", "Joker：那还行"])
        self.assertEqual(_fresh_talk(["[6分钟前] 小王：后天来，这两天回家了，没电脑"]), [])
        self.assertEqual(_said_part("[6分钟前] BIAO（人活着就是为了上吊）：可以不吃饭"), "可以不吃饭")

    def test_a_chime_in_on_talk_that_died_down_is_not_written(self):
        plugin = group_host()
        someone_says(plugin, 9, "报纸上都登出来了，比我知道的还清楚", "Monika")
        plugin = self.deliver(plugin)
        plugin.message_generator.generate.assert_not_awaited()

    def test_a_window_is_filed_as_a_chime_in(self):
        plugin = group_host()
        someone_says(plugin, 1)
        plugin = self.deliver(plugin, intent="在群里冒一句雨又下了，问有没有人也在")
        self.assertEqual(plugin._commit_proactive.await_args.args[2], GROUP_CHIME_RECORD)


class PrivateChecks(unittest.IsolatedAsyncioTestCase):
    def plugin(self, *answers, replies=None):
        plugin = writer(private_host(), AsyncMock(side_effect=list(answers)))
        if replies is not None:
            plugin.message_generator.recent_reply_texts = AsyncMock(return_value=replies)
        plugin.interactions = SimpleNamespace(is_repetitive=lambda *_: False)
        return plugin

    def notes(self, plugin):
        return [call.kwargs.get("retry_note", "") for call in plugin.message_generator.generate.await_args_list]

    # vague-callback-chain: 12-11 「昨天聊到的那个事我后来琢磨了一下」, he asked 「啥事情」
    async def test_a_vague_callback_is_rewritten_once(self):
        plugin = self.plugin("昨天聊到的那个事我后来琢磨了一下，想到个办法", "周末的手账我想画成一张地图")
        self.assertTrue(await plugin._deliver(PRIVATE, PERSONA, PLAN, "intent", 0, generation=0))
        self.assertIn("昨天聊到的那个事", self.notes(plugin)[1])
        plugin._send_text.assert_awaited_once_with(PRIVATE, "周末的手账我想画成一张地图")

    async def test_still_vague_is_not_sent(self):
        plugin = self.plugin("昨天聊到的那个事我后来琢磨了一下", "就是昨天随口提的那个，小事")
        self.assertFalse(await plugin._deliver(PRIVATE, PERSONA, PLAN, "intent", 0, generation=0))
        plugin._send_text.assert_not_awaited()

    async def test_a_named_thing_is_fine(self):
        plugin = self.plugin("昨天说的那个店我今天路过了，排了好长的队")
        self.assertTrue(await plugin._deliver(PRIVATE, PERSONA, PLAN, "intent", 0, generation=0))
        self.assertEqual(plugin.message_generator.generate.await_count, 1)

    # on-this-day-retold-as-today: 12-12 last week's crack in the screen came out as 「上午翻手机才发现…」
    MEMORY = {"who": "hers", "ago": "上周的今天", "date": "2026-12-05", "text": "手机屏幕不知道什么时候多了一道细纹"}

    async def test_a_memory_told_as_today_is_rewritten(self):
        plugin = self.plugin("上午翻手机才发现屏上多了一道细纹，什么时候磕的都想不起来",
                             "上周这时候手机屏上多了一道细纹，到现在也没想起来是哪儿磕的")
        self.assertTrue(await plugin._deliver(PRIVATE, PERSONA, PLAN, "intent", 0, generation=0, memory=self.MEMORY))
        note = self.notes(plugin)[1]
        self.assertIn("上周的今天", note)
        self.assertIn("上周这时候", note)

    async def test_still_told_as_today_is_not_sent(self):
        plugin = self.plugin("上午翻手机才发现屏上多了一道细纹", "刚翻手机发现屏上多了一道细纹")
        self.assertFalse(await plugin._deliver(PRIVATE, PERSONA, PLAN, "intent", 0, generation=0, memory=self.MEMORY))

    async def test_a_dated_memory_goes_out_as_written(self):
        plugin = self.plugin("上周手机屏上多了一道细纹，现在还在")
        self.assertTrue(await plugin._deliver(PRIVATE, PERSONA, PLAN, "intent", 0, generation=0, memory=self.MEMORY))
        self.assertEqual(plugin.message_generator.generate.await_count, 1)

    # proactive-guard-ignores-replies: 12-13 11:14 reply, the same point again at 11:47
    REPLY = "哪有装，就是不熟的时候话少"
    AGAIN = "拉腿后侧的时候酸得直吸气\n不过你说装酷那事我认一半，不熟的时候是真话少，不是硬撑"

    async def test_saying_her_reply_again_is_rewritten(self):
        plugin = self.plugin(self.AGAIN, "楼下的猫今天又蹲在窗台上了", replies=[self.REPLY])
        self.assertTrue(await plugin._deliver(PRIVATE, PERSONA, PLAN, "intent", 0, generation=0))
        self.assertEqual(self.notes(plugin)[1], REPEAT_NOTE)
        plugin._send_text.assert_awaited_once_with(PRIVATE, "楼下的猫今天又蹲在窗台上了")
        # the replies are only compared, not put in the prompt as her proactive messages
        self.assertNotIn(self.REPLY, plugin.message_generator.generate.await_args.kwargs["recent_sent"])

    async def test_still_repeating_her_reply_is_not_sent(self):
        plugin = self.plugin(self.AGAIN, "不熟的时候是真话少，这我认", replies=[self.REPLY])
        self.assertFalse(await plugin._deliver(PRIVATE, PERSONA, PLAN, "intent", 0, generation=0))

    def test_echo_needs_more_than_a_common_word(self):
        self.assertTrue(_echoes_reply(self.AGAIN, [self.REPLY]))
        self.assertFalse(_echoes_reply("今天晚上吃面，汤有点咸", ["今天晚上我也不知道吃啥"]))


class Habits(unittest.TestCase):
    """invented-habit-gap: 「上次抄书还是三天前」 although she copies passages every day."""

    def test_daily_habits_are_named(self):
        with tempfile.TemporaryDirectory() as folder:
            plugin = group_host()
            plugin.data_dir = Path(folder)
            (plugin.data_dir / "habits.json").write_text(json.dumps({"schema_version": 1, "personas": {"alice": {
                "看书": {"since": "2026-10-31", "seen": "2026-12-12"},
                "画画": {"since": "2026-11-06", "seen": "2026-11-30"},
                "练琴": {"since": "2026-12-11", "seen": "2026-12-12"},
            }}}), encoding="utf-8")
            note = plugin._habits_note("alice", NOW)
            self.assertIn("看书", note)
            self.assertIn("天天", note)
            self.assertNotIn("画画", note)  # stopped
            self.assertNotIn("练琴", note)  # only just started
            self.assertEqual(plugin._habits_note("bob", NOW), "")


class MorningAfterTheGroup(unittest.TestCase):
    """morning-ignores-group: he had been in the group for an hour when she asked if he was up."""

    def test_seen_in_a_group_counts_without_changing_his_rhythm(self):
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder)
            for back in range(1, 7):
                owner_rhythm.record(data, FRIEND, (NOW - timedelta(days=back)).replace(hour=9, minute=0))
            before = owner_rhythm.estimate(data, FRIEND, NOW)
            morning = NOW.replace(hour=10, minute=55)
            self.assertFalse(owner_rhythm.seen_elsewhere_today(data, FRIEND, morning))
            owner_rhythm.note_seen_elsewhere(data, FRIEND, morning)
            self.assertTrue(owner_rhythm.seen_elsewhere_today(data, FRIEND, morning.replace(hour=11, minute=51)))
            self.assertFalse(owner_rhythm.spoke_today(data, FRIEND, morning))
            self.assertEqual(owner_rhythm.estimate(data, FRIEND, NOW), before)
            self.assertFalse(owner_rhythm.seen_elsewhere_today(data, FRIEND, morning + timedelta(days=1)))

    def run_morning(self, plugin):
        plugin._current = AsyncMock(return_value=(PERSONA, day()))
        plugin._attempt_unsolicited = AsyncMock(return_value=(True, "sent"))
        asyncio.run(plugin._run_morning(FRIEND, "alice", "r"))
        return plugin._attempt_unsolicited.await_count

    def test_the_good_morning_is_skipped(self):
        with tempfile.TemporaryDirectory() as folder:
            plugin = group_host()
            plugin.data_dir = Path(folder)
            plugin.now = NOW.replace(hour=11, minute=51)
            self.assertEqual(self.run_morning(plugin), 1)
            # her own group log is enough (before the incoming hook stores it)
            plugin._note_group_line(event("我选择坐红色塑料凳", sender="2330549597", name="超级"), NOW.replace(hour=10, minute=55))
            self.assertEqual(self.run_morning(plugin), 0)
            # someone else's line, or his line from before this morning, doesn't count
            self.assertFalse(plugin._owner_talked_in_group_today("大肥鱼:FriendMessage:1", plugin.now))
            self.assertFalse(plugin._owner_talked_in_group_today(FRIEND, plugin.now + timedelta(days=1)))

    def test_skipped_with_the_stored_mark(self):
        with tempfile.TemporaryDirectory() as folder:
            plugin = group_host()
            plugin.data_dir = Path(folder)
            plugin.now = NOW.replace(hour=11, minute=51)
            owner_rhythm.note_seen_elsewhere(plugin.data_dir, FRIEND, NOW.replace(hour=10, minute=55))
            self.assertEqual(self.run_morning(plugin), 0)


if __name__ == "__main__":
    unittest.main()
