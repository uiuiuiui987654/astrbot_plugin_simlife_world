"""复读插件（或任何别的插件）在群里发了话，主动发言要知道。"""

import asyncio
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

from astrbot_plugin_simlife_world.core import group_chatter
from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

TZ = ZoneInfo("Asia/Taipei")
NOW = datetime(2026, 11, 24, 15, 0, tzinfo=TZ)
GROUP, FRIEND = "qq:GroupMessage:1", "qq:FriendMessage:1"


def host():
    plugin = object.__new__(SimLifeWorldPlugin)
    plugin.config = {"delivery_settings": {}}
    plugin.now = NOW
    plugin._now = lambda: plugin.now
    plugin._conversation_generations = {}
    plugin._conversation_activity_at = {}
    plugin._active_agent_counts = {}
    plugin._schedule_available_for_umo = lambda _umo: True
    plugin._owner_still_asleep = plugin._she_is_hurt = plugin._owner_usually_asleep = lambda *_: False
    plugin._owner_routine_now = lambda *_: ""
    return plugin


def sent(umo=GROUP, llm=False, delivered=True):
    result = SimpleNamespace(is_llm_result=lambda: llm, chain=[])
    return SimpleNamespace(
        unified_msg_origin=umo, _has_send_oper=delivered, get_result=lambda: result, get_extra=lambda *_: None, set_extra=lambda *_: None,
    )


def row(minutes_ago, name, text):
    utc = (NOW - timedelta(minutes=minutes_ago)).astimezone(timezone.utc).replace(tzinfo=None)
    return SimpleNamespace(created_at=utc, sender_id=name, sender_name=name,
                           content={"type": "user", "message": [{"type": "plain", "text": text}]})


class AfterAnEcho(unittest.TestCase):
    def test_an_echo_makes_the_draft_she_is_writing_out_of_date(self):
        plugin = host()
        generation = plugin._conversation_generation(GROUP)
        asyncio.run(plugin._do_mark_active_conversation(sent()))
        self.assertFalse(plugin._proactive_context_is_current(GROUP, generation))

    def test_she_does_not_start_something_new_right_after(self):
        for llm in (False, True):
            with self.subTest(llm=llm):
                plugin = host()
                asyncio.run(plugin._do_mark_active_conversation(sent(llm=llm)))
                plugin.now = NOW + timedelta(minutes=2)
                self.assertEqual(plugin._quick_refusal(GROUP, "decision", plugin.now), "chat not quiet yet")
                self.assertTrue(plugin._just_spoke_in_group(GROUP, plugin.now))
                self.assertFalse(plugin._just_spoke_in_group(GROUP, NOW + timedelta(minutes=6)))
                self.assertFalse(plugin._just_spoke_in_group("qq:GroupMessage:2", plugin.now))

    def test_private_chats_and_failed_sends_do_not_count(self):
        for event in (sent(FRIEND), sent(delivered=False)):
            plugin = host()
            asyncio.run(plugin._do_mark_active_conversation(event))
            self.assertEqual(plugin._conversation_generations, {})
            self.assertIsNone(plugin._spoke_in_group_at(event.unified_msg_origin))

    def test_a_clock_change_does_not_break_the_check(self):
        plugin = host()
        plugin._group_spoke_at = {GROUP: NOW.replace(tzinfo=None)}
        self.assertFalse(plugin._just_spoke_in_group(GROUP, NOW))


class OwnMessages(unittest.TestCase):
    def test_every_bubble_of_her_own_counts(self):
        plugin = host()
        plugin.message_segmenter = SimpleNamespace(
            split=lambda text: SimpleNamespace(mode="words", source_length=len(text), segments=["一", "二"], threshold=1, skipped_reason=""),
            interval_for=lambda _text: 0,
        )
        plugin.context = SimpleNamespace(send_message=AsyncMock(return_value=True))
        asyncio.run(plugin._send_text(GROUP, "一二"))
        self.assertEqual(plugin._spoke_in_group_at(GROUP), NOW)
        asyncio.run(plugin._send_text(FRIEND, "一二"))
        self.assertIsNone(plugin._spoke_in_group_at(FRIEND))


class ChimingIn(unittest.TestCase):
    ROWS = [row(300, "a", "很久以前的话"), row(12, "小王", "有人看球吗"), row(9, "小李", "加时绝杀")]

    def test_astrbots_order_is_oldest_first(self):
        # the live plugin saw 1 of 34 chances to join in: the oldest of 40 rows ended the search
        expected = ["[12分钟前] 小王：有人看球吗", "[9分钟前] 小李：加时绝杀"]
        self.assertEqual(group_chatter.lines_since_her(self.ROWS, NOW), expected)
        self.assertEqual(group_chatter.lines_since_her(self.ROWS[::-1], NOW), expected)

    def test_everything_up_to_her_own_line_is_old_in_either_order(self):
        hers = row(10, "bot", "我也在看")
        hers.content["type"] = "bot"
        rows = [self.ROWS[0], self.ROWS[1], hers, self.ROWS[2]]
        for order in (rows, rows[::-1]):
            self.assertEqual(group_chatter.lines_since_her(order, NOW), ["[9分钟前] 小李：加时绝杀"])

    def test_the_latest_lines_are_kept_when_there_are_many(self):
        rows = [row(30 - n, "a", f"第{n}句") for n in range(20)]
        self.assertEqual(group_chatter.lines_since_her(rows, NOW)[-1], "[11分钟前] a：第19句")
        self.assertEqual(len(group_chatter.lines_since_her(rows, NOW)), group_chatter.MAX_LINES)

    def test_she_keeps_out_of_grief_and_emergencies(self):
        for text in ("我外婆昨晚走了", "节哀", "我爸出车祸了", "真的不想活了", "医生说病危"):
            self.assertEqual(group_chatter.lines_since_her([row(2, "a", "早"), row(1, "b", text)], NOW), [], text)
        for text in ("我先走了", "笑死我了", "外婆做的饭真好吃", "妈呀好冷"):
            self.assertTrue(group_chatter.lines_since_her([row(1, "b", text)], NOW), text)

    def test_people_talking_is_not_a_reason_to_keep_quiet(self):
        from astrbot_plugin_simlife_world.core import message_generator

        self.assertIn("正在聊天", message_generator.DECIDE_RULE)
        self.assertNotIn("正在聊天", message_generator.GROUP_CHIME_RULE)
        self.assertIn('"decision":"send"', message_generator.GROUP_CHIME_RULE)

    def test_not_on_the_line_she_has_just_echoed(self):
        rows = [row(1, "小李", "周末爬山去不去"), row(5, "小王", "绷不住了"), row(6, "小张", "绷不住了")]
        self.assertEqual(
            group_chatter.lines_since_her(rows, NOW, NOW - timedelta(minutes=4)), ["小李：周末爬山去不去"]
        )
        self.assertEqual(group_chatter.lines_since_her(rows, NOW, NOW), [])

    def test_not_on_a_repeat_chain(self):
        chain = [row(1, name, "哈哈哈") for name in "abc"]
        self.assertEqual(group_chatter.lines_since_her(chain, NOW), [])
        self.assertEqual(
            group_chatter.lines_since_her(chain + [row(3, "d", "明天开会吗")], NOW), ["d：明天开会吗"]
        )
        self.assertEqual(len(group_chatter.lines_since_her(chain[:2], NOW)), 2)


if __name__ == "__main__":
    unittest.main()
