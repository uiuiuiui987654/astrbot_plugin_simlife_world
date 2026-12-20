"""Wave 2 (proactive2): proactive-message naturalness and the cross-batch follow-ups.

nat-proactive#P1-P7, nat-postprocess#P5 and the message_generator / reply_delay / schema requests.
"""

import asyncio
import json
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from zoneinfo import ZoneInfo

from astrbot.api.message_components import Plain

from astrbot_plugin_simlife_world.core import followups
from astrbot_plugin_simlife_world.core.interaction import DATETIME_RE, REMINDER_RE
from astrbot_plugin_simlife_world.core.message_generator import (
    PROACTIVE_MARK,
    ProactiveMessageGenerator,
    _history_reason,
    at_home,
)
from astrbot_plugin_simlife_world.core.message_segmenter import ProactiveMessageSegmenter
from astrbot_plugin_simlife_world.core.mixins.proactive import MEAL_TOLD_NOTE
from astrbot_plugin_simlife_world.core.mixins.reply_delay import NOTIFY_MIN_SECONDS, ReplyDelayMixin
from astrbot_plugin_simlife_world.core.models import TimelineItem
from astrbot_plugin_simlife_world.core.persona import PersonaContext
from astrbot_plugin_simlife_world.core.reply_delay import DelayDecision, ReplyDelayCoordinator, QueuedMessage
from astrbot_plugin_simlife_world.core.state_hints import proactive_hints, state_hints
from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

from tests.test_message_generator import Context, Conversations, Provider
from tests import test_policy, test_segment_delivery
from tests.test_policy import FRIEND as POLICY_FRIEND
from tests.test_policy import NOW as POLICY_NOW
from tests.test_policy import whole_day

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
TZ = ZoneInfo("Asia/Shanghai")
NOON = datetime(2026, 7, 14, 12, 0, tzinfo=TZ)
FRIEND = "aiocqhttp:FriendMessage:42"


def defaults(section):
    return {
        key: ({inner: spec["default"] for inner, spec in item["items"].items()} if item.get("type") == "object" else item["default"])
        for key, item in SCHEMA[section]["items"].items()
        if item.get("type") == "object" or "default" in item
    }


SEGMENTS = {key: item["default"] for key, item in SCHEMA["delivery_settings"]["items"]["segmented_reply_settings"]["items"].items()}


def split(text):
    return ProactiveMessageSegmenter({**SEGMENTS, "enable": True}).split(text)


# ---------------------------------------------------------------- nat-postprocess#P5 / nat-proactive#P6


class Bubbles(unittest.TestCase):
    def test_punctuation_runs_and_closing_quotes_stay_attached(self):
        cases = {
            "哈？？你认真的？？": ["哈？？", "你认真的？？"],
            "嗯……行吧。那你路上小心～": ["嗯……", "行吧。", "那你路上小心～"],
            "真的假的！！！好厉害": ["真的假的！！！", "好厉害"],
            "好吧?!那算了": ["好吧?!", "那算了"],
            "明天见！！\n晚安~": ["明天见！！", "晚安~"],
            "刚把背景画完……眼睛都要看花了。": ["刚把背景画完……", "眼睛都要看花了。"],
            "今天好冷!!!手都冻僵了。": ["今天好冷!!!", "手都冻僵了。"],
            "你猜怎么着？！我中奖了！！": ["你猜怎么着？！", "我中奖了！！"],
            "甲方回我「真的吗？」我当场愣住": ["甲方回我「真的吗？」", "我当场愣住"],
            "他说“好的。”然后就走了。": ["他说“好的。”", "然后就走了。"],
            "嗯……\n\n算了，没事。": ["嗯……", "算了，没事。"],
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(split(text).segments, expected)

    def test_link_is_not_split(self):
        result = split("看这个 https://x.com/~abc/status?id=1 笑死")
        self.assertEqual(
            (result.segments, result.skipped_reason), (["看这个 https://x.com/~abc/status?id=1 笑死"], "has link")
        )


class NextBubblePause(unittest.IsolatedAsyncioTestCase):
    setUp = test_segment_delivery.SegmentDelivery.setUp
    commit = test_segment_delivery.SegmentDelivery.commit

    async def test_pause_is_sized_for_the_next_bubble(self):
        seen = []
        self.plugin.message_segmenter.interval_for = lambda segment: seen.append(segment) or 0
        await self.commit()
        self.assertEqual(seen, ["第二句"])

    async def test_history_turn_is_dated_when_she_sent_it(self):
        await self.commit()
        self.assertEqual(self.plugin.message_generator.record_conversation.await_args.kwargs["now"], self.plugin._now())


# ---------------------------------------------------------------- nat-proactive#P1

LONELY = "已经 3 天没怎么和人说话了，有点闷；晚上温度不太舒服，睡得不沉；最近一周都没怎么运动，身体有点发懒"
LINGERING_HEADERS = ("【孤独状态】", "【夜间温度】", "【久坐状态】")


class Hints(unittest.TestCase):
    def test_lingering_states_rotate_one_at_a_time(self):
        counts = dict.fromkeys(LINGERING_HEADERS, 0)
        for day in range(10):
            for hour in (9, 12, 15, 18, 20):
                hints = proactive_hints(LONELY, datetime(2026, 11, 10 + day, hour))
                self.assertEqual(len(hints), 1)
                counts[hints[0][: hints[0].index("】") + 1]] += 1
        self.assertTrue(all(counts.values()), counts)
        self.assertTrue(all(count <= 30 for count in counts.values()), counts)

    def test_acute_states_come_first_and_are_capped(self):
        when = datetime(2026, 11, 10, 9)
        sick = proactive_hints("生病中，发烧；" + LONELY, when)
        self.assertEqual(len(sick), 2)
        self.assertTrue(sick[0].startswith("【发烧状态】"))
        many = proactive_hints("生病中，发烧；宿醉；没什么胃口；" + LONELY, when)
        self.assertEqual(len(many), 3)
        self.assertTrue(many[0].startswith("【发烧状态】"))

    def test_follow_up_keeps_only_illness(self):
        when = datetime(2026, 11, 10, 9)
        only = proactive_hints("生病中，发烧；" + LONELY, when, asking=True)
        self.assertEqual(len(only), 1)
        self.assertTrue(only[0].startswith("【发烧状态】"))
        self.assertEqual(proactive_hints(LONELY, when, asking=True), [])

    def test_rainy_mood_is_not_loneliness(self):
        rainy = "已经连着 3 天坏天气，心情有点闷"
        for hints in (state_hints(rainy), proactive_hints(rainy, datetime(2026, 11, 10, 9))):
            self.assertFalse(any(hint.startswith("【孤独状态】") for hint in hints))
        self.assertEqual(len(state_hints(LONELY)), 3)  # the full list is unchanged

    def test_loneliness_hint_no_longer_suggests_asking_what_he_is_doing(self):
        hint = next(hint for hint in state_hints(LONELY) if hint.startswith("【孤独状态】"))
        self.assertNotIn("问对方在做什么", hint)

    def prompt(self, **kwargs):
        context = Context()
        config = {"delivery_settings": {"recent_chat_messages": 0, "proactive_prompt": "{intent}"}}
        asyncio.run(
            ProactiveMessageGenerator(context, config).generate(
                umo=FRIEND, persona=PersonaContext("alice", "persona"), current_time=NOON, current_state="在家",
                intent="想说话", timeline_context=LONELY, **kwargs,
            )
        )
        return context.default.prompts[0]

    def test_generate_uses_the_selection(self):
        asking = self.prompt(unanswered_count=1, asking=True)
        self.assertNotIn("【孤独状态】", asking)
        plain = self.prompt(unanswered_count=0)
        self.assertEqual(sum(header in plain for header in LINGERING_HEADERS), 1)


# ---------------------------------------------------------------- nat-proactive#P7

DELIVERY = defaults("delivery_settings")


def write(unanswered=0, group=False, **delivery):
    context = Context()
    config = {"delivery_settings": {**DELIVERY, "recent_chat_messages": 0, **delivery}}
    asyncio.run(
        ProactiveMessageGenerator(context, config).generate(
            umo="aiocqhttp:GroupMessage:1" if group else FRIEND, persona=PersonaContext("alice", "persona"),
            current_time=NOON, current_state="吃午饭", intent="分享午饭", unanswered_count=unanswered,
            group_mode=group, include_history=not group,
        )
    )
    return context.default.prompts[0]


class UnansweredClause(unittest.TestCase):
    def test_no_pending_reply_has_no_count_or_tone_push(self):
        prompt = write(0)
        self.assertNotIn("次没回你了", prompt)
        self.assertNotIn("热情", prompt)
        self.assertIn("分享午饭。参考之前的聊天", prompt)
        self.assertNotIn("；。", prompt)
        self.assertNotIn("。。", prompt)

    def test_group_prompt_has_no_unanswered_clause(self):
        self.assertNotIn("次没回你了", write(3, group=True))

    def test_private_unanswered_keeps_hint_once(self):
        prompt = write(2)
        self.assertIn("对方已经 2 次没回你了，对方有一阵子没回了，说话收一点，别催。参考", prompt)
        self.assertNotIn("。。", prompt)

    def test_old_saved_zero_hint_is_stripped(self):
        prompt = write(0, unanswered_hint_template="0: 最近聊得挺好，可以放松、热情一点。\n2: 收敛")
        self.assertNotIn("热情", prompt)

    def test_custom_prompt_untouched(self):
        prompt = write(0, proactive_prompt="hint=[{unanswered_hint}]", unanswered_hint_template="0: 正常")
        self.assertIn("hint=[正常]", prompt)

    def test_schema_zero_line_has_no_push(self):
        self.assertNotIn("热情", DELIVERY["unanswered_hint_template"].splitlines()[0])


# ---------------------------------------------------------------- nat-proactive#P4 + record_conversation reminder


def record(intent, delivery=None, now=None):
    conversations = Conversations(current="c1")
    generator = ProactiveMessageGenerator(Context(conversations=conversations), {"delivery_settings": delivery or {}})
    asyncio.run(
        generator.record_conversation(umo=FRIEND, persona_id="alice", intent=intent, assistant_text="嗯嗯", now=now)
    )
    return [part["text"] for part in conversations.pairs[0]["user_message"].model_dump()["content"]]


class HistoryNote(unittest.TestCase):
    def test_note_keeps_only_the_reason(self):
        item = {"topic": "事件", "text": "明天下午3点面试", "mentioned_at": (NOON - timedelta(days=1)).isoformat()}
        intent = (
            followups.intent_for(item, NOON)
            + "\n（本来的由头，用不上可以不提：忽然想说点什么，也可能只是想想）"
            + "\n（" + MEAL_TOLD_NOTE.format(meal="午饭：番茄炒蛋") + "）"
        )
        note = record(intent)[0]
        self.assertEqual(note, PROACTIVE_MARK + "\n起因：" + _history_reason(intent))
        self.assertIn("明天下午3点面试", note)
        for word in ("听说", "别", "\n（"):
            self.assertNotIn(word, note)

    def test_quoted_full_stop_is_not_a_sentence_end(self):
        note = record("主人昨天提到「周五答辩。好紧张」，现在应该已经有结果了，想问问怎么样。自然地问一句")[0]
        self.assertIn("「周五答辩。好紧张」", note)
        self.assertNotIn("自然地问一句", note)

    def test_custom_template_gets_only_the_reason(self):
        note = record("分享午饭。别再提早饭", {"proactive_history_note_template": "（你想起{intent}）"})[0]
        self.assertIn("你想起分享午饭", note)
        self.assertNotIn("早饭", note)

    def test_long_reason_is_cut_with_an_ellipsis(self):
        reason = _history_reason("想" * 200)
        self.assertEqual(len(reason), 81)
        self.assertTrue(reason.endswith("…"))

    def test_reminder_dates_the_turn(self):
        parts = record("分享午饭", now=NOON)
        self.assertEqual(len(parts), 2)
        self.assertTrue(REMINDER_RE.fullmatch(parts[1]))
        self.assertEqual(DATETIME_RE.search(parts[1]).groups(), ("2026-07-14", "12:00"))
        self.assertEqual(len(record("分享午饭")), 1)  # no time given: the note alone, as before

    def test_reminder_keeps_her_message_recognisable(self):
        conversations = Conversations(current="c1")
        history = []

        async def add_message_pair(**pair):
            history.extend(pair[key].model_dump() for key in ("user_message", "assistant_message"))

        conversations.add_message_pair = add_message_pair

        async def get_conversation(_umo, _cid):
            return SimpleNamespace(history=history)

        conversations.get_conversation = get_conversation
        generator = ProactiveMessageGenerator(Context(conversations=conversations), {"delivery_settings": {}})
        asyncio.run(generator.record_conversation(umo=FRIEND, persona_id="a", intent="分享午饭", assistant_text="吃饱了", now=NOON))
        self.assertEqual(asyncio.run(generator.unanswered_texts(FRIEND)), ["吃饱了"])


# ---------------------------------------------------------------- speaker label + at_home


class Cleanup(unittest.TestCase):
    def reply(self, text, persona_prompt="你叫月月。", config=None):
        class Said(Provider):
            async def text_chat(self, prompt, session_id):
                return SimpleNamespace(completion_text=text)

        context = Context(default=Said())
        delivery = {"recent_chat_messages": 0, "proactive_prompt": "{intent}"}
        return asyncio.run(
            ProactiveMessageGenerator(context, {"delivery_settings": delivery, **(config or {})}).generate(
                umo=FRIEND, persona=PersonaContext("alice", persona_prompt), current_time=NOON,
                current_state="在家", intent="想说话", unanswered_count=0,
            )
        )

    def test_her_name_label_is_stripped(self):
        self.assertEqual(self.reply("月月：刚睡醒"), "刚睡醒")
        self.assertEqual(self.reply("小雨：刚睡醒", config={"character_settings": {"display_name": "小雨"}}), "刚睡醒")

    def test_given_name_persona_id_and_unnamed_persona(self):
        self.assertEqual(self.reply("小雨：刚睡醒", "你叫林小雨。"), "刚睡醒")
        self.assertEqual(self.reply("alice：刚睡醒"), "刚睡醒")
        self.assertEqual(self.reply("月月：刚睡醒", "一个画画的女孩"), "刚睡醒")  # no name known: judged by its wording

    def test_other_lead_ins_stay(self):
        self.assertEqual(self.reply("说实话：有点困"), "说实话：有点困")
        self.assertEqual(self.reply("阿紫：刚睡醒"), "阿紫：刚睡醒")  # not her name

    def test_restaurant_is_not_home(self):
        for place in ("西餐厅", "商场画室", "露台酒吧"):
            with self.subTest(place=place):
                self.assertFalse(at_home(place))
        for place in ("一楼·客厅", "卧室", "家里", "二楼·画室", "二楼·走廊"):
            with self.subTest(place=place):
                self.assertTrue(at_home(place))


# ---------------------------------------------------------------- nat-proactive#P2 + has_open_batch

STUDY = TimelineItem(id="s", start="09:00", end="18:00", activity="自习", location="图书馆", state="focus", availability="low")
NINE = datetime(2026, 7, 28, 9, 0)


def decision(seconds, active=False):
    return DelayDecision(
        delay_seconds=seconds, remaining_seconds=3600, availability="low", formula=str(seconds),
        public_reason="手头正忙，晚点回", active_conversation=active,
    )


class WaitNotice(unittest.IsolatedAsyncioTestCase):
    async def notices(self, made, notify=True):
        plugin = ReplyDelayMixin()
        plugin._schedule_available_for_umo = lambda _umo: True
        plugin._now = lambda: NINE
        plugin._arrival_time = lambda _event: NINE
        plugin._life_needs = lambda *_: {}
        plugin.personas = SimpleNamespace(resolve=AsyncMock(return_value=SimpleNamespace(id="alice")))
        queue = ReplyDelayCoordinator()
        plugin.reply_delay_coordinator = queue
        plugin.reply_delay_policy = SimpleNamespace(
            enabled=True, notify_user=notify, decide=lambda *a, **k: made, notification=lambda _d: "手头正忙，晚点回",
            merge_extend=False, merge_window_seconds=6, max_merge_seconds=30,
        )
        plugin.storage = SimpleNamespace(get_plan=lambda *_: SimpleNamespace(has_schedule=True))
        plugin.context = SimpleNamespace(send_message=AsyncMock())
        extras = {}
        event = SimpleNamespace(
            unified_msg_origin=FRIEND, get_message_str=lambda: "在干嘛", get_messages=lambda: [Plain("在干嘛")],
            get_sender_id=lambda: "42", get_sender_name=lambda: "用户", get_extra=extras.get,
            set_extra=extras.__setitem__, stop_event=Mock(),
        )
        with patch.object(queue, "settle", AsyncMock(return_value=())), \
             patch("astrbot_plugin_simlife_world.core.mixins.reply_delay.timeline_item_at", return_value=STUDY):
            await plugin._prepare_reply_delay(event)
        return plugin.context.send_message

    async def test_wait_notice_only_for_long_first_waits(self):
        self.assertEqual(NOTIFY_MIN_SECONDS, 120)
        for seconds, active in ((6, False), (6, True), (300, True)):
            with self.subTest(seconds=seconds, active=active):
                (await self.notices(decision(seconds, active))).assert_not_awaited()
        sent = await self.notices(decision(300))
        sent.assert_awaited_once()
        self.assertEqual(sent.await_args.args[1].chain[0].text, "手头正忙，晚点回")
        (await self.notices(decision(300), notify=False)).assert_not_awaited()

    def test_shipped_notice_has_no_seconds_count(self):
        settings = defaults("reply_delay_settings")
        self.assertEqual(settings["notification_template"], "{public_reason}")
        self.assertEqual(settings["public_reasons"]["high"], "")
        self.assertNotIn("没法看消息", settings["public_reasons"]["blocked"])

    def test_formula_hint_describes_the_merge_wait(self):
        hint = SCHEMA["reply_delay_settings"]["items"]["delay_formulas"]["hint"]
        self.assertIn("消息合并等待", hint)
        self.assertNotIn("算出 0 就直接回复", hint)

    def test_has_open_batch(self):
        queue = ReplyDelayCoordinator()
        self.assertFalse(queue.has_open_batch(FRIEND))
        message = QueuedMessage(NINE, "42", "用户", "在吗", (), ())
        coroutine = queue.enqueue(FRIEND, message, decision(30), STUDY)
        with self.assertRaises(StopIteration):
            coroutine.send(None)
        self.assertTrue(queue.has_open_batch(FRIEND))
        queue.clear()
        self.assertFalse(queue.has_open_batch(FRIEND))


# ---------------------------------------------------------------- nat-proactive#P3


class QuietAfterHerReply(unittest.TestCase):
    NOW = datetime(2026, 7, 14, 14, 9, tzinfo=TZ)

    def run_loop(self, last_user, activity=None):
        plugin = object.__new__(SimLifeWorldPlugin)
        plugin.config = {"delivery_settings": {}}
        plugin._quiet_decisions = {}
        plugin._conversation_activity_at = {FRIEND: activity} if activity else {}
        plugin._now = lambda: self.NOW
        plugin.timezone = TZ
        plan = SimpleNamespace(status="ok", revision="r1", timeline=())
        plugin.policy = SimpleNamespace(enabled_sessions=lambda: [FRIEND])
        plugin.storage = SimpleNamespace(
            sessions={FRIEND: SimpleNamespace(last_user_message_at=last_user.isoformat(), last_proactive_at="")}
        )
        plugin._ensure_plan_for_umo = AsyncMock(return_value=(SimpleNamespace(id="p"), plan))
        plugin._due_followup = Mock(return_value=None)
        plugin._attempt_unsolicited = AsyncMock(return_value=(False, "policy"))
        asyncio.run(plugin._run_decision_opportunities())
        return plugin._attempt_unsolicited.await_count

    def test_silence_counts_from_her_reply(self):
        nine_ago, four_ago = self.NOW - timedelta(minutes=9), self.NOW - timedelta(minutes=4)
        self.assertEqual(self.run_loop(nine_ago, four_ago), 0)
        self.assertEqual(self.run_loop(nine_ago, nine_ago), 1)
        self.assertEqual(self.run_loop(nine_ago), 1)  # after a restart: his message only
        self.assertEqual(self.run_loop(self.NOW - timedelta(minutes=3)), 0)

    def test_schema_wording(self):
        item = SCHEMA["delivery_settings"]["items"]["decision_min_silence_minutes"]
        self.assertIn("刚聊完", item["description"])


# ---------------------------------------------------------------- nat-proactive#P5


class BlockedSegment(unittest.TestCase):
    setUp = test_policy.Gate.setUp
    state = test_policy.Gate.state

    def decide(self, availability, **needs):
        plan = whole_day(availability)
        state = self.state(plan, daily_budget=10, last_user_message_at=(POLICY_NOW - timedelta(hours=1)).isoformat())
        return [
            self.policy.evaluate(
                umo=POLICY_FRIEND, state=state, current_item=plan.timeline[0], now=POLICY_NOW,
                trigger="decision", attempt_key=f"k{i}", needs=needs or None,
            )
            for i in range(30)
        ]

    def test_she_does_not_start_a_chat_from_a_blocked_segment(self):
        first = self.decide("blocked")[0]
        self.assertEqual((first.allowed, first.reason), (False, "not a good moment"))
        self.assertTrue(self.decide("low")[0].allowed)
        self.assertFalse(any(result.allowed for result in self.decide("blocked", sick=True)))
        self.assertTrue(any(result.allowed for result in self.decide("low", sick=True)))
        self.config["delivery_settings"]["availability_probabilities"]["blocked"] = 0.3
        self.assertTrue(self.decide("blocked")[0].allowed)


if __name__ == "__main__":
    unittest.main()
