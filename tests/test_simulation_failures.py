"""Evaluation failures cannot become apparently valid assistant messages."""

import asyncio
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from tests.test_simulation import simulate


class RealReplyFailures(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.request = SimpleNamespace(prompt="你好", system_prompt="虚构测试人格", extra_user_content_parts=[])

    async def reply(self, model):
        return await simulate.real_reply(model, simulate.FRIEND, "你好", self.request, [])

    async def test_provider_failure_is_reported_without_its_error_body(self):
        model = SimpleNamespace(text_chat=AsyncMock(side_effect=RuntimeError("secret-in-provider-body")))
        with self.assertLogs("astrbot", level="ERROR") as logs:
            self.assertIsNone(await self.reply(model))
        self.assertIn("RuntimeError", "".join(logs.output))
        self.assertNotIn("secret-in-provider-body", "".join(logs.output))

    async def test_empty_reply_is_a_failure_instead_of_a_fabricated_acknowledgement(self):
        model = SimpleNamespace(text_chat=AsyncMock(return_value=SimpleNamespace(completion_text=" \n")))
        with self.assertLogs("astrbot", level="ERROR"):
            self.assertIsNone(await self.reply(model))

    async def test_valid_reply_is_preserved(self):
        model = SimpleNamespace(text_chat=AsyncMock(return_value=SimpleNamespace(completion_text="  早安。 ")))
        self.assertEqual(await self.reply(model), "早安。")

    async def test_cancellation_is_not_a_model_error(self):
        model = SimpleNamespace(text_chat=AsyncMock(side_effect=asyncio.CancelledError()))
        with self.assertRaises(asyncio.CancelledError):
            await self.reply(model)


class BrokenChatModel(simulate.RealModel):
    def __init__(self):
        self.fake = simulate.FakeModel(5)
        self.by_purpose = self.fake.by_purpose

    async def text_chat(self, prompt="", session_id="", system_prompt=None, **kwargs):
        if session_id.startswith("chat_reply::"):
            raise RuntimeError("offline fixture")
        return await self.fake.text_chat(prompt, session_id, system_prompt, **kwargs)


class SimulationFailures(unittest.IsolatedAsyncioTestCase):
    async def test_failed_chat_is_in_report_and_never_in_assistant_transcript(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = await simulate.simulate(1, date(2026, 11, 11), Path(tmp), seed=5, model=BrokenChatModel())
        self.assertGreater(report["chat_failures"], 0)
        self.assertEqual(report["chat_failures"], report["owner_messages"])
        self.assertTrue(any("聊天模型调用失败" in problem for problem in report["problems"]))
        self.assertFalse(any(row["who"] == "她回" for row in report["transcript"]))
        self.assertEqual(sum(row["who"] == "调用失败" for row in report["transcript"]), report["chat_failures"])

    async def test_simulation_leaves_callers_background_task_running(self):
        done = asyncio.Event()
        unrelated = asyncio.create_task(done.wait())
        try:
            with tempfile.TemporaryDirectory() as tmp:
                report = await simulate.simulate(1, date(2026, 11, 11), Path(tmp), seed=5)
            self.assertFalse(unrelated.done())
            self.assertEqual(report["chat_failures"], 0)
        finally:
            done.set()
            await unrelated
