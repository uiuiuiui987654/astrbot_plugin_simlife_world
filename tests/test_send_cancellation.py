"""Cancellation must propagate after preserving already acknowledged bubbles."""

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from astrbot_plugin_simlife_world.core.send_result import SendCancelled
from tests.test_proactive_concurrency import FRIEND, PERSONA, PLAN
from tests import test_segment_delivery as segment_tests


async def expect_send_cancelled(awaitable):
    """Require a delivery cancellation and return its acknowledgement receipt."""
    try:
        await awaitable
    except asyncio.CancelledError as exc:
        # Python 3.10 wraps the original cancellation at the task boundary.
        # wait_for may add another layer. A bare CancelledError must still fail.
        cause = exc
        while isinstance(cause, asyncio.CancelledError):
            if isinstance(cause, SendCancelled):
                return cause.result
            cause = cause.__context__
        raise AssertionError("Cancellation lost its SendCancelled receipt") from exc
    raise AssertionError("Delivery was not cancelled")


class SendCancellation(unittest.IsolatedAsyncioTestCase):
    commit = segment_tests.SegmentDelivery.commit

    def setUp(self):
        segment_tests.SegmentDelivery.setUp(self)
        self.acknowledged = asyncio.Event()
        async def send(*_):
            self.acknowledged.set()
            return True
        self.plugin.context.send_message.side_effect = send
        self.plugin.message_segmenter.interval_for = lambda _: 60

    async def cancel_after_first(self, coroutine):
        task = asyncio.create_task(coroutine)
        await asyncio.wait_for(self.acknowledged.wait(), 2)
        task.cancel()
        return task

    async def test_between_bubbles_records_prefix_and_remains_cancelled(self):
        task = await self.cancel_after_first(self.commit())
        receipt = await expect_send_cancelled(task)
        self.assertTrue(task.cancelled())
        self.assertEqual(receipt.text, "第一句")
        self.assertTrue(receipt.history_saved)
        self.plugin.context.send_message.assert_awaited_once()
        self.assertEqual(self.plugin.message_generator.record_conversation.await_args.kwargs["assistant_text"], "第一句")

    async def test_cancel_before_first_acknowledgement_has_no_history(self):
        started = asyncio.Event()
        async def pending_send(*_):
            started.set()
            await asyncio.Event().wait()
        self.plugin.context.send_message.side_effect = pending_send
        task = asyncio.create_task(self.commit())
        await asyncio.wait_for(started.wait(), 2)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.plugin.message_generator.record_conversation.assert_not_awaited()

    async def test_cancellation_during_history_keeps_full_send_receipt(self):
        started = asyncio.Event()
        async def recording(**_):
            started.set()
            await asyncio.Event().wait()
        self.plugin.message_segmenter.interval_for = lambda _: 0
        self.plugin.message_generator.record_conversation.side_effect = recording
        task = asyncio.create_task(self.commit())
        await asyncio.wait_for(started.wait(), 2)
        task.cancel()
        receipt = await expect_send_cancelled(task)
        self.assertTrue(receipt.complete)
        self.assertFalse(receipt.history_saved)
        self.assertEqual(receipt.text, "第一句\n第二句")
        self.plugin.message_generator.record_conversation.assert_awaited_once()

    async def test_history_failure_does_not_replace_cancellation_with_error(self):
        self.plugin.message_generator.record_conversation.side_effect = OSError("storage unavailable")
        task = await self.cancel_after_first(self.commit())
        receipt = await expect_send_cancelled(task)
        self.assertFalse(receipt.history_saved)
        self.assertTrue(task.cancelled())

    async def test_second_cancellation_keeps_receipt_without_detached_work(self):
        started = asyncio.Event()
        async def recording(**_):
            started.set()
            await asyncio.Event().wait()
        self.plugin.message_generator.record_conversation.side_effect = recording
        task = await self.cancel_after_first(self.commit())
        await asyncio.wait_for(started.wait(), 2)
        task.cancel()
        receipt = await expect_send_cancelled(task)
        self.assertEqual(receipt.text, "第一句")
        self.assertFalse(receipt.history_saved)
        self.assertTrue(task.cancelled())

    async def test_attempt_accounts_for_cancelled_partial_send_once(self):
        plugin = self.plugin
        plugin._quick_refusal = lambda *_: ""
        plugin._life_needs = lambda *_: {}
        plugin._due_followup = lambda *_: None
        plugin._on_this_day = lambda *_: None
        plugin._owner_mood_care = lambda *_: "问候"
        plugin._routines_on = lambda *_: False
        state = SimpleNamespace(unanswered_count=0, sent_count=0)
        plugin.policy.ensure_state.return_value = state
        plugin.policy.evaluate.return_value = SimpleNamespace(allowed=True)
        def record(state, now, **_):
            state.sent_count += 1
            state.unanswered_count += 1
        plugin.policy.record_delivery = Mock(side_effect=record)
        plugin.storage = SimpleNamespace(save_sessions=AsyncMock())
        with patch("astrbot_plugin_simlife_world.core.mixins.proactive.owner_mood.mark_cared") as cared:
            task = await self.cancel_after_first(plugin._attempt_unsolicited(FRIEND, PERSONA, PLAN, "intent", "window"))
            await expect_send_cancelled(task)
            cared.assert_not_called()
        self.assertEqual(state.sent_count, 1)
        self.assertEqual(state.unanswered_count, 1)
        plugin.policy.record_delivery.assert_called_once()
        plugin.storage.save_sessions.assert_awaited_once()

    async def test_cancel_cleanup_times_out_and_finishes_recording_task(self):
        stopped = asyncio.Event()
        async def recording(**_):
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()
        self.plugin.message_generator.record_conversation.side_effect = recording
        task = await self.cancel_after_first(self.commit())
        receipt = await expect_send_cancelled(asyncio.wait_for(task, timeout=7))
        self.assertFalse(receipt.history_saved)
        self.assertTrue(stopped.is_set())
        self.assertTrue(task.cancelled())
