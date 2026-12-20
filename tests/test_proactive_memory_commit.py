"""Selecting a memory for a prompt must not consume it before delivery."""

import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from tests.test_proactive_concurrency import FRIEND, NOW, PERSONA, PLAN, host, writer

MODULE = "astrbot_plugin_simlife_world.core.mixins.proactive"
STORY = {"key": "encounter:cat", "text": "楼下橘猫躺在纸箱里晒太阳"}


class ProactiveMemoryCommit(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.plugin = writer(host(), AsyncMock(return_value=STORY["text"]), stub_private_extras=False)
        self.plugin.data_dir = Path(temporary.name)
        self.plugin._life_memory_context = lambda *_: ""
        self.plugin.plan_generator = SimpleNamespace(food=SimpleNamespace(latest_menu=lambda *_: None))
        self.plugin.interactions = SimpleNamespace(recent_gifts=lambda *_args, **_kwargs: [])
        for name, value in (("unshared_encounter", STORY), ("mark_shared", None)):
            patcher = patch(f"{MODULE}.life_memory.{name}", return_value=value)
            mock = patcher.start()
            self.addCleanup(patcher.stop)
            if name == "mark_shared":
                self.mark = mock

    async def deliver(self, **kwargs):
        return await self.plugin._deliver(FRIEND, PERSONA, PLAN, "想分享路上遇到的小事", 0, generation=0, **kwargs)

    async def test_prompt_preparation_does_not_consume_the_memory(self):
        await self.plugin._private_extras(PERSONA, NOW)
        self.mark.assert_not_called()

    async def test_success_marks_only_after_send_and_history_finish(self):
        self.plugin._send_text.side_effect = lambda *_: self.mark.assert_not_called()
        self.plugin.message_generator.record_conversation.side_effect = lambda **_: self.mark.assert_not_called()
        self.assertTrue(await self.deliver())
        self.mark.assert_called_once_with(self.plugin.data_dir, PERSONA.id, NOW.date(), STORY["key"])

    async def test_deciding_to_stay_quiet_keeps_the_memory(self):
        self.plugin.message_generator.generate.return_value = ""
        self.assertFalse(await self.deliver(decide=True))
        self.mark.assert_not_called()

    async def test_history_failure_keeps_the_memory_without_retrying_sent_text(self):
        self.plugin.message_generator.record_conversation.return_value = False
        result = await self.deliver()
        self.assertTrue(result)
        self.assertFalse(result.history_saved)
        self.mark.assert_not_called()

    async def test_partial_send_does_not_consume_the_candidate(self):
        from astrbot_plugin_simlife_world.core.send_result import SendResult
        self.plugin._send_text.side_effect = None
        self.plugin._send_text.return_value = SendResult("开头", False)
        self.assertTrue(await self.deliver())
        self.mark.assert_not_called()

    async def test_generation_failure_keeps_the_memory(self):
        self.plugin.message_generator.generate.side_effect = RuntimeError("model unavailable")
        with self.assertRaisesRegex(RuntimeError, "model unavailable"):
            await self.deliver()
        self.mark.assert_not_called()

    async def test_send_failure_keeps_the_memory(self):
        self.plugin._send_text.side_effect = RuntimeError("platform unavailable")
        with self.assertRaisesRegex(RuntimeError, "platform unavailable"):
            await self.deliver()
        self.mark.assert_not_called()

    async def test_cancellation_keeps_the_memory_and_propagates(self):
        self.plugin.message_generator.generate.side_effect = asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            await self.deliver()
        self.mark.assert_not_called()
        self.plugin._send_text.assert_not_awaited()

    async def test_new_user_message_invalidates_generation_without_consuming_memory(self):
        async def generate(**_):
            self.plugin._mark_conversation_activity(FRIEND, NOW)
            return STORY["text"]
        self.plugin.message_generator.generate = generate
        self.assertFalse(await self.deliver())
        self.plugin._send_text.assert_not_awaited()
        self.mark.assert_not_called()

    async def test_failed_memory_write_does_not_turn_a_delivery_into_failure(self):
        self.mark.side_effect = OSError("disk unavailable")
        self.assertTrue(await self.deliver())
        self.plugin._send_text.assert_awaited_once()

    async def test_no_selected_encounter_does_not_mark_an_empty_key(self):
        with patch(f"{MODULE}.life_memory.unshared_encounter", return_value=None):
            self.assertTrue(await self.deliver())
        self.mark.assert_not_called()
