"""Rewriting keeps the original request evidence and does not enable tool replay."""

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from astrbot_plugin_simlife_world.core.mixins.hooks import HooksMixin


class ReplyRewrite(unittest.IsolatedAsyncioTestCase):
    def host(self, **request):
        plugin = HooksMixin()
        plugin.config = {}
        plugin.data_dir = None
        provider = SimpleNamespace(text_chat=AsyncMock(return_value=SimpleNamespace(completion_text="修正后的话")))
        plugin.context = SimpleNamespace(get_using_provider=lambda _umo: provider)
        req = SimpleNamespace(**request)
        event = SimpleNamespace(unified_msg_origin="qq:FriendMessage:1",
                                get_extra=lambda key: req if key == "simlife_llm_request" else None)
        return plugin, provider, req, event

    async def test_rewrite_preserves_model_audio_images_and_tool_results(self):
        plugin, provider, req, event = self.host(
            prompt="照片拍好了没", contexts=[{"role": "user", "content": "帮我拍照"}],
            system_prompt="你叫小雨。", image_urls=["photo.png"], audio_urls=["voice.wav"],
            model="chosen-model", tool_calls_result=[{"result": "照片已发送"}],
            extra_user_content_parts=[], func_tool=object(),
        )
        self.assertEqual(await plugin._rewrite_reply(event, "按已经发送照片的结果来回答"), "修正后的话")
        call = provider.text_chat.await_args.kwargs
        for key in ("prompt", "contexts", "system_prompt", "image_urls", "audio_urls", "model", "tool_calls_result"):
            self.assertEqual(call[key], getattr(req, key), key)
        self.assertNotIn("func_tool", call, "a text correction must not repeat side-effecting tools")
        self.assertEqual(req.extra_user_content_parts, [])

    async def test_context_only_request_still_delivers_the_correction_note(self):
        plugin, provider, req, event = self.host(prompt=None, contexts=[{"role": "user", "content": "晚安"}])
        await plugin._rewrite_reply(event, "不要追问")
        call = provider.text_chat.await_args.kwargs
        self.assertEqual(call["prompt"], "", "AstrBot ignores extra content when prompt is None")
        self.assertEqual(call["extra_user_content_parts"][-1].text, "不要追问")
        self.assertIsNone(req.prompt)

    async def test_provider_failure_leaves_original_reply_available(self):
        plugin, provider, _req, event = self.host(prompt="你好")
        provider.text_chat.side_effect = RuntimeError("provider unavailable")
        self.assertEqual(await plugin._rewrite_reply(event, "换个说法"), "")

    async def test_cancellation_is_not_hidden_as_an_empty_reply(self):
        import asyncio

        plugin, provider, _req, event = self.host(prompt="你好")
        provider.text_chat.side_effect = asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            await plugin._rewrite_reply(event, "换个说法")
