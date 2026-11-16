"""Groceries reach the fridge when she is back from the shop; cooked dishes leave it at dinner."""

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from astrbot_plugin_simlife_world.core import food

CATALOG = Path(food.__file__).with_name("food_catalog.json")


def item(start, end, activity, location):
    return SimpleNamespace(start=start, end=end, activity=activity, location=location, state="available")


PLAN = SimpleNamespace(
    date="2026-11-11",
    revision="r1",
    has_schedule=True,
    timeline=(
        item("17:05", "17:25", "步行去超市补点腊肠和玉米", "路上"),
        item("17:25", "17:50", "在超市挑腊肠和玉米", "超市"),
        item("18:10", "18:40", "做番茄豆腐汤配米饭", "一楼·厨房"),
    ),
)
MENU = {"meals": [{"meal": "晚餐", "dish": "番茄豆腐汤配米饭", "source": "home", "ingredients": ["番茄", "豆腐"]}]}


class FridgeTiming(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        stock = [
            {"name": "番茄", "quantity": 3, "unit": "个", "category": "蔬菜"},
            {"name": "豆腐", "quantity": 2, "unit": "块", "category": "豆制品"},
        ]
        (self.dir / "fridge_inventory.json").write_text(json.dumps({"schema_version": 2, "ingredients": stock}, ensure_ascii=False), encoding="utf-8")
        self.system = food.FoodSystem(self.dir, CATALOG)

    def stock(self):
        return {name: entry["quantity"] for name, entry in self.system.load_inventory().items()}

    def test_changes_wait_for_their_time(self):
        before = self.stock()
        self.system.apply_plan(PLAN, "p", MENU)
        self.assertEqual(self.stock(), before)  # planning at midnight changes nothing yet
        self.assertEqual(food.settle_due(self.dir, datetime(2026, 11, 11, 14, 30)), 0)
        self.assertNotIn("腊肠", self.stock())
        self.assertEqual(food.settle_due(self.dir, datetime(2026, 11, 11, 17, 30)), 0)  # still in the shop
        self.assertEqual(food.settle_due(self.dir, datetime(2026, 11, 11, 18, 0)), 1)
        after_shop = self.stock()
        self.assertGreater(after_shop.get("腊肠", 0), 0)
        self.assertEqual(after_shop["番茄"], before["番茄"])
        self.assertEqual(food.settle_due(self.dir, datetime(2026, 11, 11, 19, 0)), 1)
        self.assertLess(self.stock()["番茄"], before["番茄"])
        self.assertEqual(food.settle_due(self.dir, datetime(2026, 11, 12, 0, 0)), 0)  # nothing applied twice


if __name__ == "__main__":
    unittest.main()
