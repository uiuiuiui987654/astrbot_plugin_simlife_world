"""Her reply as it leaves the plugin: echo openings go before the nag trimming, not after."""

import asyncio
import unittest
from types import SimpleNamespace


def send(reply, said, earlier=()):
    from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

    plugin = object.__new__(SimLifeWorldPlugin)
    plugin.config = {}
    plugin.data_dir = None

    async def nothing(*_args, **_kwargs):
        return None

    plugin._note_her_promises = nothing
    plugin._note_her_body = nothing
    extras = {"simlife_recent_replies": list(earlier)}
    event = SimpleNamespace(
        unified_msg_origin="qq:FriendMessage:1", get_message_str=lambda: said,
        get_extra=lambda key, default=None: extras.get(key, default), set_extra=extras.__setitem__,
    )
    response = SimpleNamespace(completion_text=reply)
    asyncio.run(plugin._do_track_delayed_llm_response(event, response))
    return response.completion_text


class Hook(unittest.TestCase):
    def test_not_left_with_only_the_echo(self):
        # a real reply: the nag sentences get trimmed, the echo must not be all that is left
        sent = send("到公司？别忘了把你那堆代码跟老板的想法一起递上。要不我帮你写个请假条？", "到公司了")
        self.assertFalse(sent.startswith("到公司？"), sent)
        self.assertTrue(sent)

    def test_plain_reply_untouched(self):
        self.assertEqual(send("晚安，明天见。", "晚安"), "晚安，明天见。")

    def test_speaker_labels_are_dropped(self):
        from astrbot_plugin_simlife_world.core.reply_rhythm import drop_meta

        leaked = "「月月」的回应会根据她对主人和外来者的不同态度来调整。以下是根据她性格特点设计的回复：面试而已，你慌什么。"
        self.assertEqual(drop_meta(leaked), "面试而已，你慌什么。")
        self.assertEqual(drop_meta("以下是根据她性格特点设计的回复："), "")
        self.assertEqual(drop_meta("「月月」的回应会根据她的态度调整。\n面试而已，你慌什么。"), "面试而已，你慌什么。")
        self.assertEqual(drop_meta("面试而已，你慌什么。"), "面试而已，你慌什么。")
        self.assertEqual(send(leaked, "明天面试，有点紧张"), "面试而已，你慌什么。")
        from astrbot_plugin_simlife_world.core.mixins.group_chat import GroupChatMixin

        # what deepseek-r1:14b wrote with her persona
        self.assertEqual(GroupChatMixin._strip_speaker_label("月月：早安，今天阳光不错，适合躺着的人。"), "早安，今天阳光不错，适合躺着的人。")
        self.assertEqual(
            GroupChatMixin._strip_speaker_label("月月：困就睡呗，别在床上发呆太久。月月：省得老大浪费时间。"),
            "困就睡呗，别在床上发呆太久。省得老大浪费时间。",
        )
        self.assertEqual(GroupChatMixin._strip_speaker_label("注意：明天要下雨"), "注意：明天要下雨")
        self.assertEqual(GroupChatMixin._strip_speaker_label("时间不早了"), "时间不早了")
        self.assertEqual(send("月月：晚安，明天见。", "晚安"), "晚安，明天见。")


if __name__ == "__main__":
    unittest.main()
