"""Call statistics, the daily cap, the light model, skipping unchanged decisions and injection priority."""

import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from astrbot_plugin_simlife_world.core import model_usage
from astrbot_plugin_simlife_world.core.context_injection import SmartContextInjector

NOW = datetime(2026, 11, 11, 12, 0)


class Provider:
    def __init__(self, text="好", usage=None):
        self.text, self.usage, self.calls = text, usage, []

    async def text_chat(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(completion_text=self.text, raw_completion=SimpleNamespace(usage=self.usage))


class Usage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, session, config=None, provider=None, now=NOW):
        return asyncio.run(model_usage.text_chat(
            provider or Provider(), data_dir=self.dir, config=config or {}, session_id=session, prompt="四个字", now=now
        ))

    def test_counts_by_purpose_with_tokens(self):
        usage = SimpleNamespace(prompt_tokens=120, completion_tokens=30)
        self.call("daily_a_p_2026-11-11", provider=Provider(usage=usage))
        self.call("proactive_message::qq:FriendMessage:1")
        self.call("proactive_message::qq:FriendMessage:1", provider=Provider(text=""))
        self.call("something_else", now=NOW - timedelta(days=40))
        report = model_usage.summary(self.dir, NOW)
        self.assertEqual((report["calls"], report["today"]), (3, 3))
        first, second = report["purposes"]
        self.assertEqual((first["purpose"], first["calls"], first["failures"]), ("主动消息", 2, 1))
        self.assertEqual((second["purpose"], second["tokens_in"], second["tokens_out"]), ("日程", 120, 30))

    def test_daily_cap_spares_schedules(self):
        config = {"cost_settings": {"daily_call_limit": 2}}
        self.call("interaction_1", config)
        self.call("proactive_message::x", config)
        with self.assertRaises(model_usage.DailyLimitReached):
            self.call("proactive_message::x", config)
        self.call("daily_x", config)  # schedules always go through
        self.call("proactive_message::x", config, now=NOW + timedelta(days=1))  # a new day

    def test_failures_are_counted_and_raised(self):
        class Broken:
            async def text_chat(self, **_):
                raise RuntimeError("down")

        with self.assertRaises(RuntimeError):
            self.call("interaction_1", provider=Broken())
        self.assertEqual(model_usage.summary(self.dir, NOW)["purposes"][0]["failures"], 1)


class LightModel(unittest.TestCase):
    def test_interactions_prefer_the_light_model(self):
        from astrbot_plugin_simlife_world.core.generator import DailyPlanGenerator

        light, heavy = Provider("轻"), Provider("重")
        context = SimpleNamespace(
            get_provider_by_id=lambda pid: {"light": light, "heavy": heavy}.get(pid),
            get_using_provider=lambda: None,
        )
        config = {"schedule_settings": {"interaction_llm_provider": "light", "schedule_llm_provider": "heavy"}}
        generator = DailyPlanGenerator(context, config, None)
        self.assertEqual(asyncio.run(generator.complete("p", "s", "interaction_1")), "轻")
        self.assertEqual(asyncio.run(generator._call_llm_with_system("p", "daily_1", "s")), "重")
        config["schedule_settings"]["interaction_llm_provider"] = "missing"
        self.assertEqual(asyncio.run(generator.complete("p", "s", "interaction_1")), "重")


class QuietDecisions(unittest.TestCase):
    def test_unchanged_quiet_decision_is_not_asked_again(self):
        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        plugin = object.__new__(SimLifeWorldPlugin)
        plugin.config = {"delivery_settings": {}}
        plugin._quiet_decisions = {}
        plugin._conversation_activity_at = {}
        plugin._now = lambda: NOW
        plugin.timezone = None
        plan = SimpleNamespace(status="ok", revision="r1", timeline=())
        plugin.policy = SimpleNamespace(enabled_sessions=lambda: ["qq:FriendMessage:1"])
        plugin.storage = SimpleNamespace(sessions={})
        plugin._ensure_plan_for_umo = AsyncMock(return_value=(SimpleNamespace(id="p"), plan))
        plugin._due_followup = Mock(return_value=None)
        plugin._attempt_unsolicited = AsyncMock(return_value=(False, "decided to stay quiet"))
        for _ in range(3):
            asyncio.run(plugin._run_decision_opportunities())
        self.assertEqual(plugin._attempt_unsolicited.await_count, 1)
        plan.revision = "r2"  # the day was re-planned
        asyncio.run(plugin._run_decision_opportunities())
        self.assertEqual(plugin._attempt_unsolicited.await_count, 2)
        plugin.config["cost_settings"] = {"decision_skip_unchanged": False}
        asyncio.run(plugin._run_decision_opportunities())
        self.assertEqual(plugin._attempt_unsolicited.await_count, 3)


class Priority(unittest.TestCase):
    def test_low_priority_sections_go_first(self):
        join = SmartContextInjector._join_with_limit
        asked, basics, room = (3, "问到的日程" * 10), (1, "基础" * 30), (0, "环境" * 30)
        full = join([asked, basics, room], 2000)
        self.assertIn("环境", full)
        trimmed = join([asked, basics, room], 200)
        self.assertIn("问到的日程", trimmed)
        self.assertNotIn("环境", trimmed)
        self.assertNotIn("…", trimmed)
        self.assertTrue(join(["x" * 500], 100).endswith("…\n</character_state>"))


if __name__ == "__main__":
    unittest.main()
