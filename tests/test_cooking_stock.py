"""Cooking commits the selected stock only when every ingredient is available."""
import json
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from astrbot_plugin_simlife_world.core import cooking, interaction
from astrbot_plugin_simlife_world.core.interaction import InteractionService


class CookingStockTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.service = InteractionService(self.root)
        self.plugin = SimpleNamespace(config={}, interactions=self.service)

    def seed(self, **stock):
        self.service.fridge_path().write_text(json.dumps({"ingredients": [
            {"name": name, "quantity": quantity, "unit": "份"}
            for name, quantity in stock.items()
        ]}, ensure_ascii=False), encoding="utf-8")

    def test_cooking_uses_the_resolved_stock_not_a_different_alias(self):
        self.seed(猪肉=5, 五花肉片=2)
        usage = cooking.consume_ingredients(self.plugin, {
            "ingredients": ["五花肉"], "resolved_ingredients": ["五花肉片"]
        })
        self.assertEqual([item["name"] for item in usage["used"]], ["五花肉片"])

    def test_missing_last_ingredient_leaves_all_stock_unchanged(self):
        self.seed(鸡蛋=2)
        before = self.service.fridge_path().read_bytes()
        usage = self.service.consume_dish({"ingredients": ["鸡蛋", "番茄"]}, require_all=True)
        self.assertEqual(usage, {"used": [], "missing": ["番茄"]})
        self.assertEqual(self.service.fridge_path().read_bytes(), before)

    def test_resolved_stock_is_not_silently_substituted_after_it_disappears(self):
        self.seed(猪肉=5)
        usage = cooking.consume_ingredients(self.plugin, {
            "ingredients": ["五花肉"], "resolved_ingredients": ["五花肉片"]
        })
        self.assertEqual(usage["used"], [])
        self.assertEqual(usage["missing"], ["五花肉片"])

    def test_missing_or_corrupt_fridge_is_a_failure(self):
        for content in (None, "{broken", "{}"):
            with self.subTest(content=content):
                if content is not None:
                    self.service.fridge_path().write_text(content, encoding="utf-8")
                result = self.service.consume_dish({"ingredients": ["鸡蛋"]}, require_all=True)
                self.assertEqual(result, {"used": [], "missing": ["鸡蛋"]})

    def test_concurrent_cooks_cannot_both_consume_the_last_egg(self):
        self.seed(鸡蛋=1)
        write = interaction._write_json
        def slow_write(*args):
            time.sleep(0.02)  # Let another worker attempt a read during the first commit.
            write(*args)
        with patch.object(interaction, "_write_json", side_effect=slow_write), ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.service.consume_dish(
                {"ingredients": ["鸡蛋"]}, require_all=True), range(2)))
        self.assertEqual(sum(bool(result["used"]) for result in results), 1)
        self.assertEqual(sum(bool(result["missing"]) for result in results), 1)

    def test_one_stock_entry_cannot_pay_for_two_ingredients(self):
        self.seed(鸡蛋=1)
        before = self.service.fridge_path().read_bytes()
        result = self.service.consume_dish({"ingredients": ["鸡蛋", "鸡蛋"]}, require_all=True)
        self.assertEqual(result, {"used": [], "missing": ["鸡蛋"]})
        self.assertEqual(self.service.fridge_path().read_bytes(), before)

    def test_disabled_consumption_preserves_the_existing_setting(self):
        self.seed(鸡蛋=2)
        before = self.service.fridge_path().read_bytes()
        self.plugin.config = {"interaction_settings": {"consume_ingredients": False}}
        result = cooking.consume_ingredients(self.plugin, {"ingredients": ["鸡蛋"]})
        self.assertEqual(result, {"used": [], "missing": []})
        self.assertEqual(self.service.fridge_path().read_bytes(), before)

    def test_save_failure_is_reported_without_partial_stock_changes(self):
        self.seed(鸡蛋=2)
        before = self.service.fridge_path().read_bytes()
        with patch.object(interaction, "_write_json", side_effect=OSError("disk unavailable")):
            result = cooking.consume_ingredients(self.plugin, {"ingredients": ["鸡蛋"]})
        self.assertEqual(result, {"used": [], "missing": ["鸡蛋"]})
        self.assertEqual(self.service.fridge_path().read_bytes(), before)

    def test_failed_consumption_does_not_create_a_finished_dish(self):
        from tests.test_view_routes import panel_server
        api = panel_server.make_api(self.root)
        api.plugin.interactions = self.service
        dish = api.dispatch("cooking/dishes", "GET", {}, {})["dishes"][0]
        with patch.object(self.service, "consume_dish", return_value={"used": [], "missing": [dish["ingredients"][-1]]}):
            result = api.dispatch("cooking/cook", "POST", {}, {"dish": dish["name"], "score": 90})
        self.assertFalse(result["ok"])
        self.assertFalse((self.root / cooking.COOK_HISTORY_FILE).exists())
