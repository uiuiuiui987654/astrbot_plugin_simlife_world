"""Chat context must describe the active segment, not tonight's plans."""

import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from astrbot_plugin_simlife_world.core.mixins.hooks import HooksMixin
from astrbot_plugin_simlife_world.core.models import DailyPlan, TimelineItem


class TemporaryText(SimpleNamespace):
    def mark_as_temp(self):
        return self


class PlanContext(unittest.IsolatedAsyncioTestCase):
    async def inject(self, hour, minute=0, *, reading_with_company=False, empty=False):
        plan = DailyPlan(
            date="2026-11-16", persona_id="alice", theme="", mood="", outfit=None,
            timeline=() if empty else (
                TimelineItem(id="day", start="00:00", end="22:00", activity="画画"),
                TimelineItem(id="night", start="22:00", end="24:00", activity="读书",
                             participant_ids=("friend",) if reading_with_company else ()),
            ),
        )
        plugin = HooksMixin()
        plugin.data_dir = None
        plugin.long_term = None
        plugin._now = lambda: datetime(2026, 11, 16, hour, minute)
        plugin._ensure_plan_for_umo = AsyncMock(return_value=(SimpleNamespace(id="alice"), plan))
        plugin._personal_network_participants_context = AsyncMock(return_value="和朋友一起")
        plugin._life_memory_context = Mock(return_value="")
        plugin._furniture_activity_context = Mock(return_value=({}, ""))
        plugin._life_needs = Mock(return_value={})
        plugin._life_history_plans = Mock(return_value=[])
        plugin.smart_context_injector = SimpleNamespace(enabled=True, build_details=Mock(return_value=("", (), 1600)))
        req = SimpleNamespace(extra_user_content_parts=[])
        event = SimpleNamespace(unified_msg_origin="qq:FriendMessage:1", get_message_str=lambda: "在干嘛")
        with patch("astrbot_plugin_simlife_world.core.mixins.hooks.TextPart", TemporaryText), \
             patch("astrbot_plugin_simlife_world.core.mixins.hooks.money.possessions", return_value=[]), \
             patch("astrbot_plugin_simlife_world.core.mixins.hooks.books.reading_context", return_value="正在读小王子") as reading:
            await plugin._inject_plan_context(event, req)
        return plugin, req, reading

    async def test_evening_company_and_book_do_not_leak_into_daytime(self):
        plugin, req, reading = await self.inject(10, reading_with_company=True)
        plugin._personal_network_participants_context.assert_not_awaited()
        reading.assert_not_called()
        self.assertEqual(req.extra_user_content_parts, [])

    async def test_reading_at_night_with_and_without_company(self):
        for company in (False, True):
            for hour, minute in ((22, 0), (23, 59)):
                with self.subTest(company=company, hour=hour, minute=minute):
                    plugin, req, reading = await self.inject(hour, minute, reading_with_company=company)
                    reading.assert_called_once()
                    self.assertEqual([part.text for part in req.extra_user_content_parts], ["正在读小王子"])
                    supplied = plugin.smart_context_injector.build_details.call_args.kwargs["participant_context"]
                    self.assertEqual(supplied, "和朋友一起" if company else "")

    async def test_before_reading_starts_has_no_current_book_or_company(self):
        for hour, minute in ((0, 0), (7, 59), (21, 59)):
            with self.subTest(hour=hour, minute=minute):
                plugin, req, reading = await self.inject(hour, minute, reading_with_company=True)
                plugin._personal_network_participants_context.assert_not_awaited()
                reading.assert_not_called()
                self.assertEqual(req.extra_user_content_parts, [])

    async def test_empty_schedule_has_no_current_book_or_company(self):
        plugin, req, reading = await self.inject(23, empty=True)
        plugin._personal_network_participants_context.assert_not_awaited()
        reading.assert_not_called()
        self.assertEqual(req.extra_user_content_parts, [])
