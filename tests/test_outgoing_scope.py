"""Result decoration must not rewrite commands, errors or image spacers."""

import unittest
from types import SimpleNamespace

from astrbot.api.message_components import Image, Plain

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
        self.assertEqual(result.chain[0].text, "早安。")
        self.assertIs(result.chain[1], picture)

    async def test_empty_model_parts_do_not_turn_into_extra_dialogue(self):
        picture = Image.fromURL("https://example.invalid/image.png")
        result = await self.decorate([Plain(""), picture, Plain(" \n")], llm=True)
        self.assertEqual(result.chain[0].text, "")
        self.assertIs(result.chain[1], picture)
        self.assertEqual(result.chain[2].text, " \n")

    async def test_missing_result_is_allowed(self):
        await Plugin()._do_humanize_outgoing(SimpleNamespace(get_result=lambda: None))
