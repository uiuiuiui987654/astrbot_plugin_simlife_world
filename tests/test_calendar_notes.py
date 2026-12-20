"""Weather spells, solar terms, the turn of the seasons and the owner's special days."""

import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from astrbot_plugin_simlife_world.core import calendar_notes, followups
from astrbot_plugin_simlife_world.core.models import weather_for_date
from astrbot_plugin_simlife_world.core.view_state import default_weather


class Weather(unittest.TestCase):
    def test_no_season_sized_jumps_and_spells_last(self):
        day = date(2026, 1, 1)
        previous = weather_for_date(day - timedelta(days=1))
        runs, run = [], 1
        for offset in range(730):
            today = weather_for_date(day + timedelta(days=offset))
            self.assertLessEqual(abs(today.temperature_high - previous.temperature_high), 9, today)
            if today.condition == previous.condition:
                run += 1
            else:
                runs.append(run)
                run = 1
            previous = today
        self.assertGreater(sum(runs) / len(runs), 1.5)  # conditions come in spells, not a daily cycle

    def test_seasons_feel_right_and_are_reproducible(self):
        self.assertLess(weather_for_date(date(2026, 1, 15)).temperature_high, 16)
        self.assertGreater(weather_for_date(date(2026, 7, 20)).temperature_high, 28)
        self.assertEqual(weather_for_date(date(2026, 5, 1)), weather_for_date(date(2026, 5, 1)))
        self.assertEqual(default_weather("2026-05-01"), weather_for_date(date(2026, 5, 1)).to_dict())


class Terms(unittest.TestCase):
    def test_solar_terms_and_season_turn(self):
        self.assertEqual(calendar_notes.solar_term(date(2025, 12, 21)), "冬至")
        self.assertEqual(calendar_notes.season_turn(date(2026, 11, 9)), ("冬", 2))
        self.assertIsNone(calendar_notes.season_turn(date(2026, 11, 10)))

    def test_context(self):
        note = calendar_notes.context({}, date(2026, 11, 7))
        self.assertIn("今天是立冬，可以应个景（比如吃饺子）", note)
        self.assertIn("今天冬天开始了", note)
        self.assertIn("天气走势：昨天", note)
        quiet = {"calendar_settings": {"solar_terms": False, "weather_trend": False}}
        self.assertEqual(calendar_notes.context(quiet, date(2026, 11, 7)), "")


class SpecialDays(unittest.TestCase):
    CONFIG = {"calendar_settings": {"special_days": ["11-20 主人生日", "2025-05-20 认识纪念日", "02-29 闰日", "13-01 坏", "随便写"]}}

    def test_parse_and_label(self):
        items = calendar_notes.parse_special_days(self.CONFIG["calendar_settings"]["special_days"])
        self.assertEqual([item["name"] for item in items], ["主人生日", "认识纪念日", "闰日"])
        self.assertEqual(calendar_notes.special_days_on(items, date(2026, 5, 20)), ["认识纪念日（第 1 年）"])
        self.assertEqual(calendar_notes.special_days_on(items, date(2027, 2, 28)), ["闰日"])
        self.assertEqual(calendar_notes.special_days_on(items, date(2028, 2, 28)), [])
        self.assertEqual(calendar_notes.special_days_ahead(items, date(2026, 11, 18)), [(2, "主人生日")])

    def test_context_on_and_before(self):
        self.assertIn("今天是「主人生日」", calendar_notes.context(self.CONFIG, date(2026, 11, 20)))
        self.assertIn("2 天后是「主人生日」：可以开始悄悄准备了", calendar_notes.context(self.CONFIG, date(2026, 11, 18)))

    def test_plugin_queues_a_morning_message_once(self):
        import asyncio
        from types import SimpleNamespace

        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        tz = timezone(timedelta(hours=8))
        now = datetime(2026, 11, 20, 7, 0, tzinfo=tz)
        with tempfile.TemporaryDirectory() as tmp:
            plugin = object.__new__(SimLifeWorldPlugin)
            plugin.data_dir = Path(tmp)
            plugin.config = self.CONFIG
            persona = SimpleNamespace(id="p")
            sessions = ["qq:FriendMessage:1", "qq:GroupMessage:2"]
            asyncio.run(plugin._queue_special_days(persona, sessions, now))
            asyncio.run(plugin._queue_special_days(persona, sessions, now))
            items = followups.pending(plugin.data_dir, sessions[0], now)
            self.assertEqual([(item["text"], item["due"][11:16]) for item in items], [("主人生日", "09:00")])
            self.assertEqual(followups.pending(plugin.data_dir, sessions[1], now), [])
            item = followups.due(plugin.data_dir, sessions[0], now.replace(hour=10))
            self.assertIn("今天是「主人生日」", followups.intent_for(item, now))
            self.assertIn("主人生日（11-20 09:00 以后会问）", plugin._cmd_followups.__func__(SimpleNamespace(
                data_dir=plugin.data_dir, _now=lambda: now), sessions[0]))


if __name__ == "__main__":
    unittest.main()
