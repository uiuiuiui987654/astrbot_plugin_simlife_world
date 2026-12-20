"""Glue between the fix batches: her recent replies for the proactive repeat check, and the
owner being seen in a group (no 'good morning' as if he just woke)."""

import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from astrbot_plugin_simlife_world.core import owner_rhythm
from astrbot_plugin_simlife_world.core.message_generator import PROACTIVE_MARK, ProactiveMessageGenerator
from astrbot_plugin_simlife_world.core.mixins.incoming import IncomingMixin

CST = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 14, 10, 55, tzinfo=CST)
OWNER = "大肥鱼:FriendMessage:2330549597"


class RecentReplies(unittest.IsolatedAsyncioTestCase):
    async def test_only_answers_to_him_newest_first(self):
        generator = ProactiveMessageGenerator(context=None, config={})
        generator._load_history = AsyncMock(return_value=[
            {"role": "user", "content": "是啊 那时候你还是个高冷女孩"},
            {"role": "assistant", "content": "哪有装，就是不熟的时候话少"},
            {"role": "user", "content": f"{PROACTIVE_MARK}\n背景：忽然想说点什么"},
            {"role": "assistant", "content": "不熟的时候是真话少"},
            {"role": "user", "content": "还以为你不喜欢我"},
            {"role": "assistant", "content": "没有不喜欢，就是话憋着说不出来"},
        ])
        self.assertEqual(
            await generator.recent_reply_texts(OWNER),
            ["没有不喜欢，就是话憋着说不出来", "哪有装，就是不熟的时候话少"],
        )
        self.assertEqual(await generator.recent_reply_texts(OWNER, 0), [])

    async def test_unreadable_history_is_empty(self):
        generator = ProactiveMessageGenerator(context=None, config={})
        generator._load_history = AsyncMock(side_effect=RuntimeError("db locked"))
        self.assertEqual(await generator.recent_reply_texts(OWNER), [])


class OwnerSeenInGroup(unittest.TestCase):
    def _host(self, data_dir, **delivery):
        host = SimpleNamespace(
            config={"delivery_settings": delivery, "friend_settings": {"session_list": [OWNER, "大肥鱼:GroupMessage:1"]}},
            data_dir=data_dir,
        )
        host._note_owner_seen_in_group = IncomingMixin._note_owner_seen_in_group.__get__(host)
        return host

    def _event(self, sender):
        return SimpleNamespace(get_sender_id=lambda: sender)

    def test_owner_line_in_a_group_is_noted(self):
        with tempfile.TemporaryDirectory() as tmp:
            host = self._host(Path(tmp))
            asyncio.run(host._note_owner_seen_in_group(self._event("2330549597"), NOW))
            self.assertTrue(owner_rhythm.seen_elsewhere_today(Path(tmp), OWNER, NOW + timedelta(hours=1)))

    def test_someone_else_or_switched_off_is_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            asyncio.run(self._host(Path(tmp))._note_owner_seen_in_group(self._event("1822085671"), NOW))
            asyncio.run(self._host(Path(tmp), owner_rhythm_enable=False)._note_owner_seen_in_group(self._event("2330549597"), NOW))
            self.assertFalse(owner_rhythm.seen_elsewhere_today(Path(tmp), OWNER, NOW + timedelta(hours=1)))



class SolarTermIsNotWeather(unittest.TestCase):
    def test_snow_term_says_it_is_only_a_name(self):
        from datetime import date

        from astrbot_plugin_simlife_world.core import calendar_notes

        note = calendar_notes.context({}, date(2026, 12, 7))
        self.assertIn("今天是大雪", note)
        self.assertIn("只是节气名", note)
        self.assertNotIn("只是节气名", calendar_notes.context({}, date(2026, 11, 7)))  # 立冬 is not weather


class EatingOutVaries(unittest.TestCase):
    def test_menu_rules_do_not_pin_eating_out_to_the_canteen(self):
        import inspect

        from astrbot_plugin_simlife_world.core import food, generator

        self.assertIn("别天天都在食堂", inspect.getsource(food))
        self.assertIn("在外面吃也换着地方", inspect.getsource(generator))



class SharingGroupStillQuiet(unittest.TestCase):
    """Groups with 群里分享见闻 on: her own messages keep their budget, but not after 「闭嘴」 or a run of being ignored."""

    def test_limiter_quiet_refusal(self):
        from astrbot_plugin_simlife_world.core import group_reply

        group = "大肥鱼:GroupMessage:616114052"
        cfg = {"ignored_backoff": True, "min_gap_seconds": 50, "daily_max": 1, "hourly_max": 1, "attempts_per_hour": 0}
        limiter = group_reply.ChimeLimiter()
        limiter.note_sent(group, NOW)
        # the chime-in caps (daily_max=1 reached) do not apply to her own sharing ...
        self.assertEqual(limiter.quiet_refusal(group, NOW + timedelta(minutes=5), cfg, None), "")
        limiter.note_sent(group, NOW + timedelta(minutes=5))
        # ... but two ignored lines do
        self.assertIn("nobody answered", limiter.quiet_refusal(group, NOW + timedelta(minutes=10), cfg, None))
        self.assertEqual(limiter.quiet_refusal(group, NOW + timedelta(hours=7), cfg, None), "")

    def test_shared_group_message_waits_out_a_mute(self):
        from tests.test_improve_g2 import GROUP, NOW as G_NOW, group_host

        plugin = group_host(share=True)
        self.assertEqual(plugin._quick_refusal(GROUP, "window", G_NOW), "")
        plugin._chime_limiter().mute(GROUP, G_NOW, 90)
        self.assertEqual(plugin._quick_refusal(GROUP, "window", G_NOW + timedelta(minutes=10)), "told to be quiet")


if __name__ == "__main__":
    unittest.main()
