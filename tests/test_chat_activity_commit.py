"""Chat decisions must still match the plan and meal shown to the model."""

import asyncio
import json
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from astrbot_plugin_simlife_world.core import chat_schedule, food
from astrbot_plugin_simlife_world.core.mixins.chat_activity import ChatActivityMixin
from astrbot_plugin_simlife_world.core.models import DailyPlan, TimelineItem
from astrbot_plugin_simlife_world.core.storage import PluginStorage

NOW = datetime(2026, 11, 23, 18)
ORIGIN = "qq:FriendMessage:1"
KEY = "2026-11-23::a"
MENU = {"meals": [{"meal": "晚餐", "dish": "番茄炒蛋", "source": "home", "ingredients": ["番茄", "鸡蛋"]}]}
CHANGE = {"food": {"update": True, "meal": "晚餐", "dish": "蒜香意面", "ingredients": ["意面", "大蒜"]}}
DECISION = {**CHANGE, "schedule": {"insert": True, "activity": "练习拉伸", "minutes": 15}}


class ChatCommit(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.now = NOW
        self.persona = SimpleNamespace(id="a", prompt="小雨")
        self.plan = DailyPlan(NOW.date().isoformat(), "a", "日常", "平静", None, (
            TimelineItem("home", "00:00", "24:00", "准备番茄炒蛋", location="厨房"),
        ))
        plugin = self.plugin = ChatActivityMixin()
        plugin.config = {"chat_schedule_settings": {"cooldown_seconds": 0}}
        plugin._schedule_available_for_umo = lambda _origin: True
        plugin._now = lambda: self.now
        plugin._umo_hash = lambda _origin: "test"
        plugin._chat_schedule_lock = asyncio.Lock()
        plugin._recent_chat_lines = AsyncMock(return_value="")
        plugin.personas = SimpleNamespace(resolve=AsyncMock(side_effect=lambda _origin: self.persona))
        plugin.storage = PluginStorage(self.dir)
        plugin.storage.plans[KEY] = self.plan
        await plugin.storage.save_plans()
        plugin.chat_schedule_state = chat_schedule.ChatScheduleState(self.dir / "chat_schedule_state.json")
        self.food = food.FoodSystem(self.dir, Path(food.__file__).with_name("food_catalog.json"))
        self.food.save_state({"menus": {KEY: MENU}})
        plugin.plan_generator = SimpleNamespace(food=self.food)

    async def detect(self, payload=DECISION, change=None):
        async def complete(*_args):
            if change:
                await change()
            return json.dumps(payload, ensure_ascii=False)

        self.plugin.plan_generator.complete = complete
        await self.plugin._detect_chat_activity(ORIGIN, "晚餐做意面，先拉伸", "好，我现在去拉伸。")

    async def test_unchanged_context_commits_both_changes_and_keeps_purchases(self):
        async def buy():
            self.food.change_shopping_requests("a", NOW, add=["青柠"])

        await self.detect(change=buy)
        reloaded = PluginStorage(self.dir)
        await reloaded.load()
        self.assertIn("练习拉伸", [entry.activity for entry in reloaded.plans[KEY].timeline])
        self.assertIn("准备蒜香意面", [entry.activity for entry in reloaded.plans[KEY].timeline])
        self.assertEqual(self.food.latest_menu(NOW.date(), "a")["meals"][0]["dish"], "蒜香意面")
        self.assertEqual(self.food.shopping_requests("a"), ["青柠"])
        self.assertEqual(len(self.plugin.chat_schedule_state.load()["recent"]), 1)

    async def test_manual_plan_replacement_while_waiting_wins(self):
        edited = replace(self.plan, timeline=(replace(self.plan.timeline[0], activity="手动安排练琴"),))

        async def edit():
            self.plugin.storage.plans[KEY] = edited
            await self.plugin.storage.save_plans()

        await self.detect(change=edit)
        reloaded = PluginStorage(self.dir)
        await reloaded.load()
        self.assertIs(self.plugin.storage.plans[KEY], edited)
        self.assertEqual(reloaded.plans[KEY].timeline[0].activity, "手动安排练琴")
        self.assertEqual(self.food.latest_menu(NOW.date(), "a"), MENU)
        self.assertEqual(self.plugin.chat_schedule_state.load()["recent"], [])

    async def test_menu_replacement_while_waiting_wins(self):
        new_menu = {"meals": [{"meal": "晚餐", "dish": "蘑菇粥"}]}

        async def edit_menu():
            self.food.save_state({"menus": {KEY: new_menu}})

        await self.detect(CHANGE, change=edit_menu)
        self.assertEqual(self.food.latest_menu(NOW.date(), "a"), new_menu)
        self.assertIs(self.plugin.storage.plans[KEY], self.plan)

    async def test_switching_to_another_persona_invalidates_the_decision(self):
        async def switch():
            self.persona = SimpleNamespace(id="b", prompt="小夏")

        await self.detect(change=switch)
        self.assertIs(self.plugin.storage.plans[KEY], self.plan)
        self.assertEqual(self.food.latest_menu(NOW.date(), "a"), MENU)

    async def test_a_decision_from_yesterday_does_not_write_into_the_old_plan(self):
        async def advance_clock():
            self.now = NOW + timedelta(days=1)

        await self.detect(change=advance_clock)
        self.assertIs(self.plugin.storage.plans[KEY], self.plan)
        self.assertEqual(self.food.latest_menu(NOW.date(), "a"), MENU)

    async def test_failed_plan_save_rolls_back_only_the_tentative_changes(self):
        async def fail():
            self.food.change_shopping_requests("a", NOW, add=["青柠"])
            raise OSError("save failed")

        with patch.object(self.plugin.storage, "save_plans", side_effect=fail):
            await self.detect()
        self.assertIs(self.plugin.storage.plans[KEY], self.plan)
        self.assertEqual(self.food.latest_menu(NOW.date(), "a"), MENU)
        self.assertEqual(self.food.load_state(strict=True)["log"], [])
        self.assertEqual(self.food.shopping_requests("a"), ["青柠"])
        self.assertEqual(self.plugin.chat_schedule_state.load()["recent"], [])

    async def test_corrupted_food_state_is_preserved(self):
        async def corrupt():
            self.food.state_path().write_bytes(b"{broken")

        await self.detect(change=corrupt)
        self.assertEqual(self.food.state_path().read_bytes(), b"{broken")
        self.assertIs(self.plugin.storage.plans[KEY], self.plan)

    async def prepare_dinner_stock(self):
        self.plan = replace(self.plan, timeline=(
            replace(self.plan.timeline[0], end="18:40"),
            TimelineItem("after", "18:40", "24:00", "看书", location="书房"),
        ))
        self.plugin.storage.plans[KEY] = self.plan
        await self.plugin.storage.save_plans()
        stock = [
            {"name": name, "quantity": 6, "unit": "个", "category": "蔬菜"}
            for name in ("番茄", "鸡蛋", "大蒜")
        ]
        self.food.inventory_path().write_text(json.dumps({"ingredients": stock}), encoding="utf-8")
        self.food.apply_plan(self.plan, "a", MENU, {"restock_from_shopping": False})

    def quantities(self):
        return {name: item["quantity"] for name, item in self.food.load_inventory().items()}

    async def test_dinner_that_ended_during_inference_keeps_its_recipe(self):
        await self.prepare_dinner_stock()

        async def finish_dinner():
            self.now = NOW.replace(minute=45)

        await self.detect(CHANGE, change=finish_dinner)
        self.assertEqual(self.quantities(), {"番茄": 5, "鸡蛋": 4, "大蒜": 6})
        self.assertEqual(self.food.latest_menu(NOW.date(), "a"), MENU)
        self.assertIs(self.plugin.storage.plans[KEY], self.plan)

    async def test_plan_failure_keeps_a_recipe_that_already_settled(self):
        await self.prepare_dinner_stock()

        async def settle_then_fail():
            self.assertEqual(self.food.settle(NOW.replace(minute=45)), 1)
            raise OSError("plan save failed")

        with patch.object(self.plugin.storage, "save_plans", side_effect=settle_then_fail):
            await self.detect(CHANGE)
        self.assertEqual(self.quantities(), {"番茄": 6, "鸡蛋": 6, "大蒜": 5})
        self.assertEqual(self.food.latest_menu(NOW.date(), "a")["meals"][0]["dish"], "蒜香意面")
        self.assertIs(self.plugin.storage.plans[KEY], self.plan)
