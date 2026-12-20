"""Audit 2 regressions: proactive gate, pacing, idle re-arm, decision loop toggle, schedule dedupe."""

import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call, patch
from zoneinfo import ZoneInfo

from astrbot_plugin_simlife_world.core.chat_schedule import schedule_has_similar
from astrbot_plugin_simlife_world.core.interaction import InteractionService
from astrbot_plugin_simlife_world.core.mixins.proactive import NOTHING_TO_SAY, ProactiveMixin
from astrbot_plugin_simlife_world.core.models import DailyPlan
from astrbot_plugin_simlife_world.core.proactive import ProactivePolicy, _need_factor
from astrbot_plugin_simlife_world.core.reply_delay import DelayDecision, QueuedMessage, ReplyDelayCoordinator
from astrbot_plugin_simlife_world.core.user_state import UserStateStore
from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

from tests.fixtures import outfit_payload
from tests.test_proactive_concurrency import FRIEND, NOW, PERSONA, PLAN, host, writer

TZ = ZoneInfo("Asia/Shanghai")


def whole_day(availability="high"):
    return DailyPlan.from_dict(
        {
            "date": NOW.date().isoformat(),
            "persona_id": "alice",
            "theme": "日常",
            "mood": "平静",
            "outfit": outfit_payload(),
            "timeline": [{"id": "all", "start": "00:00", "end": "24:00", "activity": "休息", "availability": availability}],
            "budget_bonus": {"private": 0, "group": 0},
        }
    )


def policy_config():
    return {
        "friend_settings": {"enable": True, "session_list": [FRIEND], "daily_budget_min": 1, "daily_budget_max": 1,
                            "daily_hard_max": 1, "cooldown_minutes": 0},
        "group_settings": {"enable": False, "session_list": []},
        "delivery_settings": {"max_unanswered": 3, "proactive_min_gap_minutes": 20,
                              "availability_probabilities": {"high": 1.0}},
    }


class FollowupHardLimits(unittest.IsolatedAsyncioTestCase):
    """proactive#1: a due follow-up may skip the quota / reply-wait rules, nothing else."""

    def setUp(self):
        self.plan = whole_day()
        self.policy = ProactivePolicy(policy_config(), SimpleNamespace(sessions={}), TZ)

    def state(self, minutes_ago, **changes):
        state = self.policy.ensure_state(FRIEND, "alice", self.plan, NOW)
        state.sent_count = state.daily_budget
        state.last_proactive_at = (NOW - timedelta(minutes=minutes_ago)).isoformat()
        for key, value in changes.items():
            setattr(state, key, value)
        return state

    def verdict(self, state, trigger="idle", needs=None, followup=True):
        return self.policy.evaluate(umo=FRIEND, state=state, current_item=self.plan.timeline[0], now=NOW,
                                    trigger=trigger, needs=needs or {}, followup=followup)

    def test_policy_keeps_hard_limits_for_followups(self):
        self.assertEqual(self.verdict(self.state(2)).reason, "just said something")
        self.assertEqual(self.verdict(self.state(60), needs={"sleeping": True}).reason, "sleeping")
        self.assertEqual(self.verdict(self.state(60), needs={"sick": True}).reason, "feeling sick")
        self.assertTrue(self.verdict(self.state(60)).allowed)
        self.assertTrue(self.verdict(self.state(60, unanswered_count=1), trigger="decision").allowed)
        self.assertEqual(self.verdict(self.state(60), followup=False).reason, "daily quota used up")
        self.assertEqual(self.verdict(self.state(60, unanswered_count=1), trigger="decision", followup=False).reason,
                         "waiting for a reply before another proactive message")
        self.assertEqual(self.verdict(self.state(60, unanswered_count=3)).reason, "too many unanswered")

    async def test_attempt_with_due_followup_still_respects_min_gap(self):
        plugin = host()
        plugin.timezone = TZ
        plugin.config = policy_config()
        plugin.storage = SimpleNamespace(sessions={})
        plugin.policy = self.policy = ProactivePolicy(plugin.config, plugin.storage, TZ)
        self.state(2)
        plugin._quick_refusal = lambda *_: ""
        plugin._life_needs = lambda *_: {}
        plugin._due_followup = lambda *_: {"id": "f1", "topic": "面试", "text": "面试"}
        plugin._deliver = AsyncMock(return_value=True)
        self.assertEqual(await plugin._attempt_unsolicited(FRIEND, PERSONA, self.plan, "intent", "decision"),
                         (False, "just said something"))
        plugin._deliver.assert_not_awaited()


class MorningAfterGoodNight(unittest.TestCase):
    """proactive#2: last night's 晚安 doesn't block the good-morning."""

    def test_good_morning_not_blocked_by_last_nights_sleep(self):
        with tempfile.TemporaryDirectory() as tmp:
            plugin = object.__new__(SimLifeWorldPlugin)
            plugin.data_dir = Path(tmp)
            plugin.config = {"delivery_settings": {}, "decision_settings": {}}
            plugin.user_states = UserStateStore(Path(tmp))
            plugin._agent_is_active = lambda _umo: False
            today = datetime(2026, 11, 8, tzinfo=TZ)
            plugin.user_states.set_sleeping(today.replace(hour=0, minute=40), source="chat")
            at = today.replace(hour=8, minute=25)
            self.assertEqual(plugin._quick_refusal(FRIEND, "morning", at), "")
            self.assertEqual(plugin._quick_refusal(FRIEND, "window", at), "user sleeping")
            plugin.user_states.set_sleeping(today.replace(hour=8), source="chat")  # a nap announced just now
            self.assertEqual(plugin._quick_refusal(FRIEND, "morning", at), "user sleeping")


class RepeatRewrite(unittest.IsolatedAsyncioTestCase):
    """proactive#3: an empty repeat-guard rewrite is not sent."""

    async def test_empty_rewrite_is_dropped(self):
        recent = "我刚把阳台上的花浇完了水，好累"
        plugin = writer(host(), AsyncMock(side_effect=[recent, ""]))
        plugin.data_dir = Path(tempfile.mkdtemp())
        plugin.message_generator.recent_proactive_texts = AsyncMock(return_value=[recent])
        plugin.interactions = SimpleNamespace(is_repetitive=InteractionService.is_repetitive)
        self.assertFalse(await plugin._deliver(FRIEND, PERSONA, PLAN, "intent", 0, generation=0))
        plugin._send_text.assert_not_awaited()
        plugin.message_generator.record_conversation.assert_not_awaited()


def attempt_host(deliver):
    plugin = host()
    plugin._quick_refusal = lambda *_: ""
    plugin._life_needs = lambda *_: {}
    plugin._due_followup = lambda *_: None
    plugin._on_this_day = lambda *_: None
    plugin._owner_mood_care = lambda *_: ""
    plugin._routines_on = lambda *_: False
    plugin.policy.ensure_state.return_value = SimpleNamespace(unanswered_count=0)
    plugin.policy.evaluate.return_value = SimpleNamespace(allowed=True, reason="allowed")
    plugin._deliver = deliver
    return plugin


class WriterDecline(unittest.IsolatedAsyncioTestCase):
    """proactive#4: a writer decline in a quiet chat is not "chat not quiet yet"."""

    async def test_reason_depends_on_whether_the_chat_moved(self):
        plugin = attempt_host(AsyncMock(return_value=False))
        self.assertEqual(await plugin._attempt_unsolicited(FRIEND, PERSONA, PLAN, "intent", "idle"),
                         (False, NOTHING_TO_SAY))

        async def moved(*_args, **_kwargs):
            plugin._mark_conversation_activity(FRIEND, NOW)
            return False

        plugin = attempt_host(moved)
        self.assertEqual(await plugin._attempt_unsolicited(FRIEND, PERSONA, PLAN, "intent", "idle"),
                         (False, "chat not quiet yet"))
        plugin = attempt_host(AsyncMock(return_value=False))
        self.assertEqual(await plugin._attempt_unsolicited(FRIEND, PERSONA, PLAN, "intent", "decision"),
                         (False, "decided to stay quiet"))


class MidnightRollover(unittest.TestCase):
    """proactive#5: a new day resets only the per-day counters."""

    def test_unanswered_streak_survives_midnight(self):
        plan = whole_day()
        policy = ProactivePolicy(policy_config(), SimpleNamespace(sessions={}), TZ)
        state = policy.ensure_state(FRIEND, "alice", plan, NOW)
        state.sent_count, state.unanswered_count = 1, 3
        state.last_proactive_at = (NOW - timedelta(hours=1)).isoformat()
        state.last_user_message_at = (NOW - timedelta(days=2)).isoformat()
        rolled = policy.ensure_state(FRIEND, "alice", plan, (NOW + timedelta(days=1)).replace(hour=0, minute=5))
        self.assertEqual(rolled.date, (NOW + timedelta(days=1)).date().isoformat())
        self.assertEqual((rolled.sent_count, rolled.unanswered_count), (0, 3))
        self.assertEqual(rolled.last_proactive_at, state.last_proactive_at)
        self.assertEqual(rolled.last_user_message_at, state.last_user_message_at)
        later = (NOW + timedelta(days=1)).replace(hour=9)
        verdict = policy.evaluate(umo=FRIEND, state=rolled, current_item=plan.timeline[0], now=later, trigger="idle")
        self.assertEqual(verdict.reason, "too many unanswered")
        policy.record_incoming(FRIEND, later)
        self.assertTrue(policy.evaluate(umo=FRIEND, state=rolled, current_item=plan.timeline[0],
                                        now=later + timedelta(hours=1), trigger="decision").allowed)

    def test_brand_new_session_still_starts_quiet(self):
        policy = ProactivePolicy(policy_config(), SimpleNamespace(sessions={}), TZ)
        state = policy.ensure_state(FRIEND, "alice", whole_day(), NOW)
        self.assertEqual((state.unanswered_count, state.last_proactive_at, state.last_user_message_at),
                         (0, "", NOW.isoformat()))


class IdleRearm(unittest.IsolatedAsyncioTestCase):
    """proactive#6: passing refusals re-arm the idle ping for later."""

    def idle_host(self, reason):
        plugin = object.__new__(SimLifeWorldPlugin)
        plugin._now = lambda: NOW
        plugin._ensure_plan_for_umo = AsyncMock(return_value=(PERSONA, PLAN))
        plugin._attempt_unsolicited = AsyncMock(return_value=(False, reason))
        plugin._schedule_idle = Mock()
        return plugin

    async def test_rearm_rules(self):
        for reason in ("owner busy with a routine", "user sleeping", "owner usually asleep", "she is a little hurt",
                       "feeling sick", "too exhausted to reach out", "daily quota used up"):
            with self.subTest(reason):
                plugin = self.idle_host(reason)
                await plugin._run_idle(FRIEND)
                plugin._schedule_idle.assert_called_once()
                self.assertGreaterEqual(plugin._schedule_idle.call_args.kwargs["run_at"], NOW + timedelta(minutes=60))
        for reason in ("cooling down", "just said something", "chat not quiet yet"):
            with self.subTest(reason):
                plugin = self.idle_host(reason)
                await plugin._run_idle(FRIEND)
                plugin._schedule_idle.assert_called_once_with(FRIEND, run_at=NOW + timedelta(minutes=30))
        for reason in ("too many unanswered", "chat not subscribed", "no schedule today", NOTHING_TO_SAY):
            with self.subTest(reason):
                plugin = self.idle_host(reason)
                await plugin._run_idle(FRIEND)
                plugin._schedule_idle.assert_not_called()


class ShortActivityDedupe(unittest.TestCase):
    """proactive#7: 2–3 character activities are still deduplicated."""

    def test_short_names(self):
        plan = SimpleNamespace(timeline=[
            SimpleNamespace(start="07:00", end="07:30", activity="跑步"),
            SimpleNamespace(start="18:00", end="19:00", activity="做饭"),
            SimpleNamespace(start="19:00", end="24:00", activity="看书"),
        ])
        at = datetime(2026, 7, 14, 18, 10, tzinfo=TZ)
        self.assertTrue(schedule_has_similar(plan, "做饭", at, 30))
        self.assertFalse(schedule_has_similar(plan, "洗澡", at, 30))
        self.assertFalse(schedule_has_similar(plan, "跑步", at, 30))
        self.assertTrue(schedule_has_similar(plan, "在家做饭", at, 30))


class Hydration(unittest.TestCase):
    """proactive#8: hydration 0 is dehydrated, not missing."""

    def test_zero_counts(self):
        self.assertAlmostEqual(_need_factor({"hydration": 0}), 0.85)
        self.assertEqual(_need_factor({"hydration": 0}), _need_factor({"hydration": 1}))
        self.assertEqual(_need_factor({}), 1.0)
        self.assertEqual(_need_factor({"hydration": None}), 1.0)


class SegmentPacing(unittest.IsolatedAsyncioTestCase):
    """reply-delay-segment#4: the pause before a bubble is computed from that bubble."""

    async def test_interval_uses_next_bubble(self):
        plugin = writer(host(), AsyncMock())
        plugin._send_text = ProactiveMixin._send_text.__get__(plugin)
        interval = Mock(return_value=0)
        segments = ["嗯。", "我刚到家，鞋子全湿了。", "好冷"]
        plugin.message_segmenter = SimpleNamespace(
            split=lambda _: SimpleNamespace(segments=segments, mode="test", source_length=20, threshold=1,
                                             skipped_reason=""),
            interval_for=interval,
        )
        plugin.context = SimpleNamespace(send_message=AsyncMock(return_value=True))
        result = await plugin._send_text(FRIEND, "".join(segments))
        self.assertTrue(result.complete)
        self.assertEqual(interval.call_args_list, [call("我刚到家，鞋子全湿了"), call("好冷")])


class DecisionLoopToggle(unittest.IsolatedAsyncioTestCase):
    """x-concurrency#5: the loop survives being off at start and follows the live interval."""

    async def test_turning_it_on_later_works(self):
        plugin = object.__new__(SimLifeWorldPlugin)
        plugin.config = {"delivery_settings": {"decision_loop_enable": False, "decision_interval_minutes": 20}}
        runs = []

        async def opportunities():
            runs.append(1)

        plugin._run_decision_opportunities = opportunities
        real_sleep, sleeps = asyncio.sleep, []

        async def fake_sleep(seconds):
            sleeps.append(seconds)
            await real_sleep(0)

        with patch("astrbot_plugin_simlife_world.core.mixins.proactive.asyncio.sleep", fake_sleep):
            task = asyncio.create_task(plugin._decision_loop())
            try:
                for _ in range(3):
                    await real_sleep(0)
                self.assertFalse(task.done())
                self.assertEqual(runs, [])
                plugin.config["delivery_settings"].update(decision_loop_enable=True, decision_interval_minutes=15)
                for _ in range(5):
                    await real_sleep(0)
                self.assertTrue(runs)
                # a quarter either way, so her messages don't go out at the same minutes all day
                self.assertTrue(15 * 60 * 0.75 <= sleeps[-1] <= 15 * 60 * 1.25, sleeps[-1])
            finally:
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task


class OpenReplyBatch(unittest.IsolatedAsyncioTestCase):
    """nat-proactive#B1: she doesn't speak first while his message waits in a reply-delay batch."""

    async def test_refused_while_batch_open(self):
        plugin = host()
        coordinator = plugin.reply_delay_coordinator = ReplyDelayCoordinator()
        message = QueuedMessage(received_at=NOW - timedelta(minutes=9), sender_id="42", sender_name="他", prompt="你在干嘛")
        decision = DelayDecision(delay_seconds=600, remaining_seconds=600, availability="blocked", formula="",
                                 public_reason="")
        await coordinator.enqueue(FRIEND, message, decision)
        for trigger in ("decision", "sleep", "morning"):
            with self.subTest(trigger):
                plugin._deliver = AsyncMock()
                self.assertEqual(await plugin._attempt_unsolicited(FRIEND, PERSONA, PLAN, "intent", trigger),
                                 (False, "chat not quiet yet"))
                plugin.policy.evaluate.assert_not_called()
                plugin._deliver.assert_not_awaited()
        await coordinator.settle_now(FRIEND)
        self.assertEqual(plugin._quick_refusal(FRIEND, "decision", NOW), "")


if __name__ == "__main__":
    unittest.main()
