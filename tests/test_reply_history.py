"""Only the final, matching assistant draft is changed; other context survives."""

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from astrbot_plugin_simlife_world.core.reply_history import sync_reply


class ReplyHistory(unittest.TestCase):
    def test_plain_history_matches_the_corrected_reply(self):
        earlier = {"role": "assistant", "content": "小雨：上一轮。"}
        message = {"role": "assistant", "content": "小雨：晚安。", "id": "final"}
        context = SimpleNamespace(messages=[earlier, message])
        self.assertTrue(sync_reply(context, "小雨：晚安。", "晚安。"))
        self.assertEqual(message, {"role": "assistant", "content": "晚安。", "id": "final"})
        self.assertEqual(earlier["content"], "小雨：上一轮。")

    def test_structured_content_keeps_reasoning_images_and_metadata(self):
        thinking = SimpleNamespace(type="think", think="private", encrypted="signature")
        first = SimpleNamespace(type="text", text="小雨：", custom="kept")
        image = SimpleNamespace(type="image_url", image_url={"url": "data:image/png;base64,AA=="})
        second = SimpleNamespace(type="text", text="晚安。")
        message = SimpleNamespace(role="assistant", content=[thinking, first, image, second])
        context = SimpleNamespace(messages=[message])
        self.assertTrue(sync_reply(context, "小雨：晚安。", "晚安。"))
        self.assertEqual(len(message.content), 3)
        self.assertIs(message.content[0], thinking)
        self.assertIs(message.content[2], image)
        self.assertEqual(message.content[1].text, "晚安。")
        self.assertEqual(message.content[1].custom, "kept")
        self.assertEqual(first.text, "小雨：", "other references to the draft must not change")

    def test_dictionary_parts_are_supported(self):
        original = {"type": "text", "text": "原句", "cache_control": {"type": "ephemeral"}}
        message = {"role": "assistant", "content": [original]}
        self.assertTrue(sync_reply(SimpleNamespace(messages=[message]), "原句", "改好"))
        self.assertEqual(message["content"][0]["cache_control"], original["cache_control"])
        self.assertEqual(original["text"], "原句")
        self.assertEqual(message["content"][0]["text"], "改好")

    def test_different_messages_and_tool_turns_are_untouched(self):
        for message in (
            {"role": "assistant", "content": "另一个插件的回复"},
            {"role": "user", "content": "原句"},
            {"role": "tool", "content": "原句"},
            {"role": "assistant", "content": "原句", "tool_calls": [{"id": "call-1"}]},
            {"role": "assistant", "content": [{"type": "think", "think": "原句"}]},
        ):
            with self.subTest(message=message):
                self.assertFalse(sync_reply(SimpleNamespace(messages=[message]), "原句", "改好"))

    def test_no_context_or_no_edit_is_a_noop(self):
        for context in (None, SimpleNamespace(), SimpleNamespace(messages=[])):
            self.assertFalse(sync_reply(context, "原句", "改好"))
        context = SimpleNamespace(messages=[{"role": "assistant", "content": "原句"}])
        self.assertFalse(sync_reply(context, "原句", "原句"))
        self.assertFalse(sync_reply(context, "", "新句"))

    def test_never_searches_backwards_to_replace_an_older_turn(self):
        old = {"role": "assistant", "content": "原句"}
        context = SimpleNamespace(messages=[old, {"role": "user", "content": "继续"}])
        self.assertFalse(sync_reply(context, "原句", "改好"))
        self.assertEqual(old["content"], "原句")

    def test_removed_text_does_not_restore_the_original(self):
        message = {"role": "assistant", "content": "应删除的原句"}
        self.assertTrue(sync_reply(SimpleNamespace(messages=[message]), "应删除的原句", ""))
        self.assertEqual(message["content"], "")


class HistoryHook(unittest.IsolatedAsyncioTestCase):
    async def finish(self, final, *, fail=False):
        import asyncio
        from astrbot_plugin_simlife_world.core.mixins.hooks import HooksMixin

        plugin = HooksMixin()
        plugin._agent_release_tasks = set()
        plugin._release_agent_after_history_save = AsyncMock()
        event = SimpleNamespace(unified_msg_origin="qq:GroupMessage:1",
                                get_extra=lambda key: ("原始草稿", "修正后的话"))
        message = {"role": "assistant", "content": "原始草稿"}
        context = SimpleNamespace(messages=[message])
        response = SimpleNamespace(completion_text=final)
        if fail:
            with patch("astrbot_plugin_simlife_world.core.mixins.hooks.reply_history.sync_reply", side_effect=ValueError("bad context")):
                await plugin._do_defer_agent_release(event, context, response)
        else:
            await plugin._do_defer_agent_release(event, context, response)
        await asyncio.gather(*tuple(plugin._agent_release_tasks))
        plugin._release_agent_after_history_save.assert_awaited_once_with(event.unified_msg_origin)
        return message["content"]

    async def test_sync_runs_before_agent_release(self):
        self.assertEqual(await self.finish("修正后的话"), "修正后的话")

    async def test_a_later_plugins_edit_is_not_overwritten(self):
        self.assertEqual(await self.finish("另一个插件的修改"), "原始草稿")

    async def test_bad_context_does_not_leave_agent_busy_forever(self):
        self.assertEqual(await self.finish("修正后的话", fail=True), "原始草稿")
