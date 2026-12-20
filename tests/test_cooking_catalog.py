"""Expanded recipes remain selectable and consume real temporary fridge stock."""

import json
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from astrbot_plugin_simlife_world.core import cooking, kitchen_store
from astrbot_plugin_simlife_world.core.food import FoodSystem
from astrbot_plugin_simlife_world.core.interaction import InteractionService
from astrbot_plugin_simlife_world.core.view_api import LifeViewAPI


CATALOG = Path(cooking.__file__).with_name("food_catalog.json")


class CookingCatalogTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.food = FoodSystem(self.root, CATALOG)
        self.catalog = self.food.load_catalog()
        self.recipes = [dish for dishes in self.catalog["meals"].values() for dish in dishes]
        self.stock = {
            name: {"name": name, "quantity": 10, "unit": "份", "category": category}
            for category, names in self.catalog["ingredients"].items() for name in names
        }
        self.plugin = SimpleNamespace(
            data_dir=self.root, config={}, interactions=InteractionService(self.root)
        )

    def fill_fridge(self):
        self.food.save_inventory(self.stock, date(2026, 11, 17))

    def make_api(self):
        self.plugin.timezone = timezone.utc
        self.plugin.plan_generator = SimpleNamespace(food=self.food)
        api = LifeViewAPI(self.plugin)
        today = datetime.now(timezone.utc).date().isoformat()
        api.plans_path.write_text(json.dumps({"plans": {"today": {
            "date": today, "persona_id": "p", "mood": "平静",
            "timeline": [{"start": "00:00", "end": "24:00", "activity": "做饭", "location": "厨房"}],
        }}}), encoding="utf-8")
        self.fill_fridge()
        return api

    def test_catalog_ingredients_and_cuisines_are_complete(self):
        names = [dish["name"] for dish in self.recipes]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(set(self.catalog["cuisines"]), {dish["cuisine"] for dish in self.recipes})
        for dish in self.recipes:
            with self.subTest(dish=dish["name"]):
                self.assertTrue(dish["ingredients"] and dish["method"])
                self.assertEqual(len(dish["ingredients"]), len(set(dish["ingredients"])))
                self.assertFalse(set(dish["ingredients"]) - self.stock.keys())
        by_name = {dish["name"]: dish for dish in self.recipes}
        self.assertEqual(by_name["宫保鸡丁"]["cuisine"], "川菜")
        self.assertEqual(by_name["番茄肉酱意面"]["cuisine"], "西餐")
        self.assertEqual(by_name["麻婆豆腐配米饭"]["cuisine"], "川菜")
        self.assertEqual(by_name["冬阴功虾汤"]["cuisine"], "东南亚料理")
        self.assertEqual(by_name["四川担担面"]["cuisine"], "川菜")
        self.assertEqual(by_name["奶油蘑菇意面"]["cuisine"], "西餐")
        self.assertEqual(sum(dish["cuisine"] == "东南亚料理" for dish in self.recipes), 12)

    def test_starter_fridge_can_make_new_everyday_dishes(self):
        names = {dish["name"] for dish in cooking.makeable_dishes(self.food)}
        self.assertTrue({"番茄炒蛋", "葱花鸡蛋饼", "土豆丝鸡蛋饼", "法式煎吐司", "香煎豆腐"} <= names)
        self.assertTrue({"南洋咖椰吐司", "越式鸡丝粥", "芝士吐司烤蛋杯", "烤鸡芝士三明治"} <= names)

    def test_new_ingredients_restock_under_their_catalog_names(self):
        names = self.food._extract_ingredients(
            "去超市买糯米粉、绿咖喱酱、青柠", self.catalog, {},
        )
        self.assertEqual(set(names), {"糯米粉", "绿咖喱酱", "青柠"})
        self.food.save_state({"pending_stock": [
            {"at": "2026-11-20T10:00", "kind": "add", "names": names},
        ]})
        self.assertEqual(self.food.settle(datetime(2026, 11, 20, 10)), 1)
        inventory = self.food.load_inventory()
        self.assertEqual(inventory["绿咖喱酱"]["category"], "调味杂货")
        self.assertEqual(inventory["青柠"]["category"], "水果")
        self.assertNotIn("糯米", inventory)
        self.assertNotIn("咖喱", inventory)

    def test_similar_names_do_not_replace_recipe_ingredients(self):
        api = self.make_api()
        self.stock.pop("糯米")
        self.stock.pop("绿咖喱酱")
        self.fill_fridge()
        menu = api.dispatch("cooking/dishes", "GET", {}, {})
        missing = {dish["name"]: dish["missing_ingredients"] for dish in menu["unavailable"]}
        self.assertEqual(missing["芒果糯米饭"], ["糯米"])
        self.assertEqual(missing["泰式绿咖喱鸡"], ["绿咖喱酱"])

    def test_full_fridge_lists_all_recipes_and_preserves_optional_limit(self):
        self.fill_fridge()
        all_dishes = cooking.makeable_dishes(self.food)
        self.assertGreater(len(all_dishes), 40)
        self.assertEqual({dish["name"] for dish in all_dishes}, {dish["name"] for dish in self.recipes})
        self.assertEqual(cooking.makeable_dishes(self.food, limit=3), all_dishes[:3])
        self.assertEqual(cooking.makeable_dishes(self.food, limit=0), [])

    def test_every_recipe_consumes_each_ingredient_without_touching_other_stock(self):
        self.fill_fridge()
        for dish in cooking.makeable_dishes(self.food):
            with self.subTest(dish=dish["name"]):
                self.fill_fridge()
                usage = cooking.consume_ingredients(self.plugin, dish)
                self.assertEqual(usage["missing"], [])
                required = set(dish["ingredients"])
                self.assertEqual({item["name"] for item in usage["used"]}, required)
                stored = self.food.load_inventory()
                for name, entry in self.stock.items():
                    # 调味杂货每道菜只用四分之一份（audit2 food-cooking#1）
                    used = 0.25 if entry["category"] == "调味杂货" else 1
                    self.assertEqual(stored[name]["quantity"], 10 - used if name in required else 10)

    def test_api_can_finish_a_dish_beyond_the_old_40_dish_cutoff(self):
        api = self.make_api()
        response = api.dispatch("cooking/dishes", "GET", {}, {})
        self.assertTrue(response["ok"])
        self.assertEqual(response["count"], len(self.recipes))
        self.assertEqual(response["unavailable"], [])
        self.assertEqual(response["cuisines"], self.catalog["cuisines"])
        dish = response["dishes"][-1]
        result = api.dispatch("cooking/cook", "POST", {}, {"dish": dish["name"], "score": 88})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["missing"], [])
        self.assertEqual(result["dish"]["cuisine"], dish["cuisine"])
        self.assertEqual(result["taste"]["grade"], "A")
        history = cooking.history(self.root)
        self.assertEqual(history[-1]["dish"], dish["name"])
        self.assertEqual(history[-1]["cuisine"], dish["cuisine"])

    def test_missing_ingredient_prevents_cooking_without_consuming_other_food(self):
        api = self.make_api()
        self.stock.pop("花生")
        self.fill_fridge()
        before = self.food.inventory_path().read_bytes()
        menu = api.dispatch("cooking/dishes", "GET", {}, {})
        self.assertNotIn("宫保鸡丁", {dish["name"] for dish in menu["dishes"]})
        recipe = next(dish for dish in menu["unavailable"] if dish["name"] == "宫保鸡丁")
        self.assertEqual(recipe["missing_ingredients"], ["花生"])
        self.assertEqual(recipe["cuisine"], "川菜")
        result = api.dispatch("cooking/cook", "POST", {}, {"dish": "宫保鸡丁", "score": 90})
        self.assertFalse(result["ok"])
        self.assertEqual(self.food.inventory_path().read_bytes(), before)
        self.assertFalse((self.root / cooking.COOK_HISTORY_FILE).exists())

    def test_custom_recipes_without_cuisine_keep_working(self):
        self.fill_fridge()
        food = SimpleNamespace(
            load_inventory=self.food.load_inventory,
            load_catalog=lambda: {"meals": {"晚餐": [{"name": "旧菜谱", "ingredients": ["鸡蛋"]}]}},
        )
        self.assertEqual(cooking.makeable_dishes(food)[0]["cuisine"], "家常菜")

    def test_catalog_rejects_unreadable_fridge_instead_of_marking_everything_missing(self):
        api = self.make_api()
        self.food.inventory_path().write_bytes(b"{broken")
        with self.assertRaises(kitchen_store.KitchenDataError):
            api.dispatch("cooking/dishes", "GET", {}, {})
        self.assertEqual(self.food.inventory_path().read_bytes(), b"{broken")

    def test_chat_recipe_lookup_matches_panel_stock_and_does_not_cook(self):
        self.stock.pop("花生")
        self.fill_fridge()
        before = self.food.inventory_path().read_bytes()
        now = datetime(2026, 11, 21, 12)
        missing = cooking.cookbook_reply(self.food, "宫保鸡丁", now)
        self.assertIn("宫保鸡丁（川菜 · 午餐）", missing)
        self.assertIn("缺食材：花生", missing)
        self.assertNotIn("现在可以制作", missing)
        ready = cooking.cookbook_reply(self.food, "  法式煎吐司  ", now)
        self.assertIn("现在可以制作", ready)
        self.assertIn("做法：煎", ready)
        filtered = cooking.cookbook_reply(self.food, "午餐，东南亚料理 河粉", now)
        self.assertIn("越式牛肉河粉", filtered)
        self.assertIn("泰式鸡肉炒河粉", filtered)
        self.assertNotIn("晚餐", filtered)
        self.assertIn("没有找到", cooking.cookbook_reply(self.food, "牛肉汤面饼不存在", now))
        self.assertEqual(self.food.inventory_path().read_bytes(), before)
        self.assertEqual(cooking.history(self.root), [])

    def test_opening_cooking_menu_settles_a_due_purchase(self):
        api = self.make_api()
        self.stock.pop("花生")
        self.fill_fridge()
        self.food.save_state({"pending_stock": [
            {"at": "2026-11-17T12:00", "kind": "add", "names": ["花生"]},
        ]})
        menu = api.dispatch("cooking/dishes", "GET", {}, {})
        self.assertTrue(menu["ok"])
        self.assertIn("宫保鸡丁", {dish["name"] for dish in menu["dishes"]})
        self.assertEqual(self.food.load_state()["pending_stock"], [])

    def test_missing_recipe_can_be_added_and_removed_from_shopping_list(self):
        api = self.make_api()
        self.stock.pop("花生")
        self.fill_fridge()
        def submit(**payload):
            return api.dispatch("cooking/shopping", "POST", {"persona": "p"}, payload)

        self.assertTrue(submit(dish="番茄炒蛋")["ready"])
        self.assertEqual(submit(dish="宫保鸡丁", names=["鱼露"])["shopping_requests"], ["花生"])
        self.assertEqual(submit(dish="宫保鸡丁")["shopping_requests"], ["花生"])
        status = api.dispatch("cooking/dishes", "GET", {"persona": "p"}, {})
        self.assertEqual(status["shopping_requests"], ["花生"])
        self.assertEqual(status["shopping_next_at"], "")
        self.assertEqual(api.dispatch("cooking/dishes", "GET", {"persona": "another"}, {})["shopping_requests"], [])
        self.assertNotIn("花生", self.food.load_inventory())
        api.plugin.config["food_settings"] = {"restock_from_shopping": False}
        self.assertFalse(submit(dish="宫保鸡丁")["ok"])
        self.assertEqual(submit(remove="花生")["shopping_requests"], [])
