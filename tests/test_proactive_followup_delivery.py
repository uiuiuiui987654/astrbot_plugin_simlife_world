"""Follow-up reminders use the current saved record and the platform receipt."""

import asyncio
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from astrbot_plugin_simlife_world.core import followups
from astrbot_plugin_simlife_world.core.send_result import SendCancelled
from tests import test_segment_delivery as segment_tests
from tests.test_proactive_concurrency import FRIEND, NOW, PERSONA, PLAN


class FollowupDelivery(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        segment_tests.SegmentDelivery.setUp(self)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        plugin = self.plugin
        plugin.data_dir = Path(temporary.name)
        plugin._quick_refusal = lambda *_: ""
        plugin._life_needs = lambda *_: {}
        plugin._on_this_day = lambda *_: None
        plugin._owner_mood_care = lambda *_: ""
        plugin._routines_on = lambda *_: False
        plugin.policy.ensure_state.return_value = SimpleNamespace(unanswered_count=0)
        plugin.policy.evaluate.return_value = SimpleNamespace(allowed=True)
        plugin.policy.record_delivery = Mock()
        plugin.storage = SimpleNamespace(save_sessions=AsyncMock())
        (self.entry,) = followups.note_message(plugin.data_dir, FRIEND, "今天10点面试", NOW - timedelta(hours=8))

    async def attempt(self):
        return await self.plugin._attempt_unsolicited(FRIEND, PERSONA, PLAN, "intent", "decision")

    def close_in_panel(self):
        followups.mark_done(self.plugin.data_dir, FRIEND, self.entry["id"], reason="closed_in_panel")

    def replace_time(self):
        followups.note_message(self.plugin.data_dir, FRIEND, "面试改到明天上午10点", NOW)

    async def test_panel_close_while_writing_discards_the_draft(self):
        async def write(**_):
            self.close_in_panel()
            return "面试怎么样了？"

        self.plugin.message_generator.generate = write
        sent, _ = await self.attempt()
        self.assertFalse(sent)
        self.plugin.context.send_message.assert_not_awaited()
        self.plugin.message_generator.record_conversation.assert_not_awaited()
        self.plugin.policy.record_delivery.assert_not_called()

    async def test_reschedule_while_writing_keeps_the_new_reminder(self):
        async def write(**_):
            self.replace_time()
            return "面试怎么样了？"

        self.plugin.message_generator.generate = write
        sent, _ = await self.attempt()
        self.assertFalse(sent)
        self.plugin.context.send_message.assert_not_awaited()
        (new_entry,) = followups.pending(self.plugin.data_dir, FRIEND, NOW)
        self.assertEqual(new_entry["text"], "面试改到明天上午10点")

    async def test_close_between_bubbles_stops_unsent_text(self):
        async def send(*_):
            self.close_in_panel()
            return True

        self.plugin.context.send_message.side_effect = send
        self.assertEqual(await self.attempt(), (True, "partially delivered"))
        self.plugin.context.send_message.assert_awaited_once()
        self.assertEqual(self.plugin.message_generator.record_conversation.await_args.kwargs["assistant_text"], "第一句")
        self.plugin.policy.record_delivery.assert_called_once()

    async def test_full_delivery_retires_reminder_when_history_is_unavailable(self):
        self.plugin.message_generator.record_conversation.return_value = False
        self.assertEqual(await self.attempt(), (True, "history not saved"))
        self.assertIsNone(followups.due(self.plugin.data_dir, FRIEND, NOW))
        self.assertIn("你已经问过", followups.chat_timeline_note(self.plugin.data_dir, FRIEND, NOW))
        self.plugin.policy.record_delivery.assert_called_once()

    async def test_final_acknowledgement_does_not_overwrite_panel_close(self):
        self.plugin.message_segmenter.split = lambda _: SimpleNamespace(
            segments=["面试怎么样了？"], mode="test", source_length=8, threshold=100, skipped_reason="",
        )

        async def send(*_):
            self.close_in_panel()
            return True

        self.plugin.context.send_message.side_effect = send
        self.assertEqual(await self.attempt(), (True, "sent"))
        self.assertIn("跟进提醒已关闭", followups.chat_timeline_note(self.plugin.data_dir, FRIEND, NOW))

    async def test_cancellation_after_full_acknowledgement_does_not_reopen_reminder(self):
        saving_history = asyncio.Event()

        async def record(**_):
            saving_history.set()
            await asyncio.Event().wait()

        self.plugin.message_generator.record_conversation.side_effect = record
        task = asyncio.create_task(self.attempt())
        await asyncio.wait_for(saving_history.wait(), 2)
        task.cancel()
        with self.assertRaises(SendCancelled):
            await task
        self.assertIsNone(followups.due(self.plugin.data_dir, FRIEND, NOW))
        self.plugin.policy.record_delivery.assert_called_once()
