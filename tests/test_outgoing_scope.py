"""Result decoration must not rewrite commands, errors or image spacers."""

import asyncio
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from astrbot.api.message_components import Image, Plain, Reply

from astrbot_plugin_simlife_world.core.mixins.group_chat import GroupChatMixin
from astrbot_plugin_simlife_world.core.mixins.hooks import HooksMixin


class Plugin(HooksMixin, GroupChatMixin):
    pass


class OutgoingScope(unittest.IsolatedAsyncioTestCase):
    async def decorate(self, chain, *, llm=None):
        result = SimpleNamespace(chain=chain)
        if llm is not None:
            result.is_llm_result = lambda: llm
        event = SimpleNamespace(get_result=lambda: result, get_message_str=lambda: "你好")
        await Plugin()._do_humanize_outgoing(event)
        return result

    async def test_commands_and_errors_keep_labels_and_formatting(self):
        for text in ("余额：100元", "错误：请配置模型。", "名称：小屋\n\n  床位：2"):
            with self.subTest(text=text):
                component = Plain(text)
                result = await self.decorate([component], llm=False)
                self.assertEqual(component.text, text)
                self.assertIs(result.chain[0], component)

    async def test_untyped_results_are_not_assumed_to_be_model_replies(self):
        result = await self.decorate([Plain("名称：小屋")])
        self.assertEqual(result.chain[0].text, "名称：小屋")

    async def test_model_reply_is_cleaned_and_nontext_parts_survive(self):
        picture = Image.fromURL("https://example.invalid/image.png")
        result = await self.decorate([Plain("小雨：早安。"), picture], llm=True)
        self.assertEqual(result.chain[0].text, "早安")
        self.assertIs(result.chain[1], picture)

    async def test_empty_model_parts_do_not_turn_into_extra_dialogue(self):
        picture = Image.fromURL("https://example.invalid/image.png")
        result = await self.decorate([Plain(""), picture, Plain(" \n")], llm=True)
        self.assertEqual(result.chain[0].text, "")
        self.assertIs(result.chain[1], picture)
        self.assertEqual(result.chain[2].text, " \n")

    async def test_missing_result_is_allowed(self):
        await Plugin()._do_humanize_outgoing(SimpleNamespace(get_result=lambda: None))

    async def test_life_records_use_delivered_text_once(self):
        origin = "qq:FriendMessage:1"
        said = "今天晚饭吃什么？"
        original = "晚饭吃番茄炒蛋，我晚点发你照片。"
        delivered = "晚饭吃的是番茄面。"
        now = datetime(2026, 11, 23, 19)
        for status in ("send_failed", "error_result", "partial_text", "sent"):
            with self.subTest(status=status):
                plugin = Plugin()
                plugin.config = {}
                plugin._now = lambda: now
                plugin._is_conversation_event = lambda _event: True
                plugin._schedule_available_for_umo = lambda _origin: True
                plugin._chat_schedule_settings = lambda: {"keywords": ["晚饭"]}
                plugin._chat_schedule_tasks = set()
                plugin._detect_chat_activity = AsyncMock()
                plugin._note_her_promises = AsyncMock()
                plugin._note_her_body = AsyncMock()
                plugin._note_meals_told = AsyncMock()
                plugin._maybe_queue_give_request = Mock()
                plugin.personas = SimpleNamespace(resolve=AsyncMock(return_value=SimpleNamespace(id="a")))
                extras = {"simlife_llm_request": SimpleNamespace(system_prompt="")}
                result = SimpleNamespace(chain=[Plain(original)], is_llm_result=lambda: status != "error_result")
                event = SimpleNamespace(
                    unified_msg_origin=origin, get_message_str=lambda: said, get_result=lambda: result,
                    get_extra=extras.get, set_extra=extras.__setitem__, _has_send_oper=False,
                )
                response = SimpleNamespace(completion_text=original)
                await plugin._do_track_delayed_llm_response(event, response)
                plugin._note_her_promises.assert_not_awaited()
                plugin._note_meals_told.assert_not_awaited()
                await plugin._do_humanize_outgoing(event)
                result.chain[0].text = delivered
                if status == "sent":
                    result.chain.insert(0, Reply(id="quoted"))
                elif status == "partial_text":
                    result.chain.append(Plain("这是第二段。"))
                event._has_send_oper = status != "send_failed"
                await plugin._do_maybe_schedule_chat_activity(event)
                await plugin._do_maybe_schedule_chat_activity(event)
                await asyncio.gather(*plugin._chat_schedule_tasks)

                if status == "sent":
                    plugin._note_her_promises.assert_awaited_once_with(origin, delivered)
                    plugin._note_her_body.assert_awaited_once_with(origin, delivered)
                    plugin._note_meals_told.assert_awaited_once_with(origin, delivered)
                    plugin._maybe_queue_give_request.assert_called_once_with(delivered, "a", now)
                    plugin._detect_chat_activity.assert_awaited_once_with(origin, said, delivered)
                else:
                    plugin._note_her_promises.assert_not_awaited()
                    plugin._note_her_body.assert_not_awaited()
                    plugin._note_meals_told.assert_not_awaited()
                    plugin._maybe_queue_give_request.assert_not_called()
                    plugin._detect_chat_activity.assert_not_awaited()
