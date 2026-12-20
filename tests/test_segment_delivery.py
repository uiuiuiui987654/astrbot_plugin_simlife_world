"""Acknowledged bubbles survive interruptions; unsent text never enters history."""

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from astrbot_plugin_simlife_world.core.mixins.proactive import ProactiveMixin
from astrbot_plugin_simlife_world.core.send_result import SendResult
from tests.test_proactive_concurrency import FRIEND, NOW, PERSONA, PLAN, host, writer


class SegmentDelivery(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.plugin = writer(host(), AsyncMock(return_value="第一句。第二句。"))
        self.plugin._send_text = ProactiveMixin._send_text.__get__(self.plugin)
        self.plugin.message_segmenter = SimpleNamespace(
            split=lambda _: SimpleNamespace(segments=["第一句。", "第二句。"], mode="test", source_length=8,
                                             threshold=100, skipped_reason=""),
            interval_for=lambda _: 0,
        )
        self.plugin.context = SimpleNamespace(send_message=AsyncMock(return_value=True))

    async def commit(self):
        return await self.plugin._commit_proactive(FRIEND, PERSONA, "intent", "第一句。第二句。", 0)

    async def test_complete_history_uses_actual_bubbles(self):
        result = await self.commit()
        self.assertTrue(result.complete)
        self.assertEqual(result.text, "第一句\n第二句")
        self.assertEqual(self.plugin.message_generator.record_conversation.await_args.kwargs["assistant_text"], result.text)

    async def test_user_activity_between_bubbles_stops_the_rest(self):
        async def send(*_):
            self.plugin._mark_conversation_activity(FRIEND, NOW)
            return True
        self.plugin.context.send_message.side_effect = send
        result = await self.commit()
        self.assertTrue(result)
        self.assertTrue(result.interrupted)
        self.assertFalse(result.complete)
        self.plugin.context.send_message.assert_awaited_once()
        self.assertEqual(self.plugin.message_generator.record_conversation.await_args.kwargs["assistant_text"], "第一句")

    async def test_later_rejection_records_the_prefix_without_raising(self):
        self.plugin.context.send_message.side_effect = [True, False]
        result = await self.commit()
        self.assertEqual(result.text, "第一句")
        self.assertFalse(result.complete)
        self.assertFalse(result.interrupted)
        self.plugin.message_generator.record_conversation.assert_awaited_once()

    async def test_later_platform_exception_records_the_prefix(self):
        self.plugin.context.send_message.side_effect = [True, OSError("connection lost")]
        self.assertEqual((await self.commit()).text, "第一句")

    async def test_first_rejection_still_raises_and_has_no_history(self):
        self.plugin.context.send_message.return_value = False
        with self.assertRaises(RuntimeError):
            await self.commit()
        self.plugin.message_generator.record_conversation.assert_not_awaited()

    async def test_no_segments_means_no_delivery_or_history(self):
        original = self.plugin.message_segmenter.split("")
        original.segments = []
        self.plugin.message_segmenter.split = lambda _: original
        self.assertFalse(await self.commit())
        self.plugin.message_generator.record_conversation.assert_not_awaited()

    async def test_history_failure_does_not_discard_the_delivery_receipt(self):
        self.plugin.message_generator.record_conversation.return_value = False
        result = await self.commit()
        self.assertTrue(result)
        self.assertTrue(result.complete)
        self.assertFalse(result.history_saved)

    async def test_partial_attempt_counts_once_without_marking_care_done(self):
        plugin = self.plugin
        plugin._quick_refusal = lambda *_: ""
        plugin._life_needs = lambda *_: {}
        plugin._due_followup = lambda *_: None
        plugin._on_this_day = lambda *_: None
        plugin._owner_mood_care = lambda *_: "问问今天心情"
        plugin._routines_on = lambda *_: False
        state = SimpleNamespace(unanswered_count=0, sent_count=0)
        plugin.policy.ensure_state.return_value = state
        plugin.policy.evaluate.return_value = SimpleNamespace(allowed=True)
        def record(state, now, **_):
            state.sent_count += 1
            state.unanswered_count += 1
        plugin.policy.record_delivery = Mock(side_effect=record)
        plugin.storage = SimpleNamespace(save_sessions=AsyncMock())
        plugin._deliver = AsyncMock(return_value=SendResult("第一句。", False, interrupted=True))
        with patch("astrbot_plugin_simlife_world.core.mixins.proactive.owner_mood.mark_cared") as cared:
            self.assertEqual(await plugin._attempt_unsolicited(FRIEND, PERSONA, PLAN, "intent", "window"),
                             (True, "partially delivered"))
            cared.assert_not_called()
        self.assertEqual(state.sent_count, 1)
        self.assertEqual(state.unanswered_count, 0)
        plugin.storage.save_sessions.assert_awaited_once()
