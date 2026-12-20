import json
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from astrbot_plugin_simlife_world.core import food

CATALOG = Path(food.__file__).resolve().parent / "food_catalog.json"
DAY = date(2026, 11, 10)


class FoodTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)
        self.system = food.FoodSystem(self.data_dir, CATALOG)
        self.catalog = self.system.load_catalog()
        self.category_of = self.system._category_map(self.catalog)

    def tearDown(self):
        self._tmp.cleanup()

    def all_dishes(self):
        for dishes in self.catalog["meals"].values():
            yield from dishes


class CatalogTests(FoodTestCase):
    def test_catalog_has_meals_and_starter_pantry(self):
        self.assertTrue({"早餐", "午餐", "晚餐"} <= set(self.catalog["meals"]))
        self.assertTrue(self.catalog.get("starter_inventory"))
        for dish in self.all_dishes():
            with self.subTest(dish=dish.get("name")):
                self.assertTrue(dish.get("name") and dish.get("ingredients"))

    def test_first_load_seeds_starter_inventory(self):
        inventory = self.system.load_inventory()
        self.assertEqual(len(inventory), len({item["name"] for item in self.catalog["starter_inventory"]}))
        self.assertTrue(self.system.inventory_path().exists())


class DietTests(FoodTestCase):
    def test_detect_diet_keywords(self):
        rules = food.detect_diet("她是素食主义者，不吃辣")
        self.assertTrue(rules.vegetarian and rules.no_spicy)
        self.assertFalse(rules.vegan)
        self.assertTrue(food.detect_diet("严格素食 vegan").vegan)
        self.assertEqual(food.detect_diet(""), food.DietRules())

    def test_rules_filter_dishes(self):
        vegetarian = food.DietRules(vegetarian=True)
        no_spicy = food.DietRules(no_spicy=True)
        for dish in self.all_dishes():
            ingredients = set(dish.get("ingredients") or [])
            if vegetarian.allows(dish, self.category_of):
                for ingredient in ingredients - food.EGG_INGREDIENTS:
                    self.assertNotIn(self.category_of.get(ingredient), food.MEAT_CATEGORIES, (dish["name"], ingredient))
            if no_spicy.allows(dish, self.category_of):
                self.assertNotIn("辣", set(dish.get("tags") or []), dish["name"])
                self.assertFalse(food.SPICY_INGREDIENTS & ingredients, dish["name"])


class MenuTests(FoodTestCase):
    def test_vegetarian_menu_contains_no_meat(self):
        for offset in range(10):
            menu = self.system.plan_day(DAY + timedelta(days=offset), "p", "她吃素")
            for meal in menu["meals"]:
                for ingredient in meal["ingredients"]:
                    if ingredient in food.EGG_INGREDIENTS:
                        continue
                    self.assertNotIn(self.category_of.get(ingredient), food.MEAT_CATEGORIES, (meal, ingredient))

    def test_menu_shape(self):
        menu = self.system.plan_day(DAY, "p", "")
        self.assertEqual((menu["date"], menu["persona_id"]), ("2026-11-10", "p"))
        self.assertEqual([meal["meal"] for meal in menu["meals"]], ["早餐", "午餐", "晚餐"])
        for meal in menu["meals"]:
            self.assertIn(meal["source"], {"home", "out", "simple", "delivery", "skip"})
        self.assertIn("早餐", self.system.format_menu_text(menu))

    def test_state_is_trimmed(self):
        state = self.system._empty_state()
        state["menus"] = {f"2026-01-{day:02d}|p": {} for day in range(1, 32)} | {f"2026-02-{day:02d}|p": {} for day in range(1, 10)}
        state["log"] = [{"i": index} for index in range(600)]
        self.system.save_state(state)
        stored = json.loads(self.system.state_path().read_text(encoding="utf-8"))
        self.assertEqual(len(stored["menus"]), 30)
        self.assertEqual(len(stored["log"]), 500)
        self.assertIn("2026-02-09|p", stored["menus"])

    def test_inventory_normalisation(self):
        self.system.inventory_path().write_text(
            json.dumps({"ingredients": [{"name": " 鸡蛋 ", "quantity": "6"}, {"name": ""}, "坏数据", {"name": "盐", "quantity": None, "category": ""}]}, ensure_ascii=False),
            encoding="utf-8",
        )
        inventory = self.system.load_inventory()
        self.assertEqual(set(inventory), {"鸡蛋", "盐"})
        self.assertEqual(inventory["鸡蛋"]["quantity"], 6)
        self.assertEqual(inventory["盐"]["category"], "其他")



class MealsNote(unittest.TestCase):
    def test_each_ingredient_stays_with_its_meal(self):
        menu = {
            "date": "2026-11-13",
            "meals": [
                {"meal": "早餐", "dish": "紫薯粥", "source": "home"},
                {"meal": "午餐", "dish": "麻婆豆腐配米饭", "source": "home"},
                {"meal": "晚餐", "dish": "蒸南瓜", "source": "home", "ingredients": ["南瓜"]},
            ],
            "shopping": ["南瓜"],
        }
        # a real message fused the pumpkin she bought with the lunch menu: "拿它炖个麻婆豆腐"
        note = food.meals_note(menu, datetime(2026, 11, 13, 12, 30))
        self.assertIn("早餐紫薯粥（在家做）", note)
        self.assertIn("午餐麻婆豆腐配米饭（在家做）；", note)
        self.assertIn("晚餐蒸南瓜（在家做）（食材：南瓜）", note)
        self.assertNotIn("今天要买的", note)
        self.assertNotIn("已经吃过", note)
        self.assertIn("别把一样东西说成另一道菜的材料", note)
        self.assertEqual(food.meals_note({}, datetime(2026, 11, 13, 12, 30)), "")
        simple = food.meals_note({"meals": [{"meal": "午餐", "dish": "", "source": "simple"}]}, datetime(2026, 11, 13, 9))
        self.assertIn("午餐随便对付", simple)

    def test_uses_the_plan_time_instead_of_implying_an_early_dinner(self):
        menu = {"meals": [{"meal": "晚餐", "dish": "番茄炒蛋", "source": "home"}]}
        timeline = (
            SimpleNamespace(start="20:45", end="21:25", activity="吃晚餐番茄炒蛋", location="餐厅"),
        )
        for hour, minute, status in ((20, 30, "20:45安排"), (21, 0, "日程进行中"), (21, 25, "日程已结束")):
            with self.subTest(status=status):
                note = food.meals_note(menu, datetime(2026, 11, 13, hour, minute), timeline=timeline)
                self.assertIn(status, note)
                self.assertNotIn("已经吃过", note)


class ChatFoodNote(FoodTestCase):
    def test_requested_planned_and_stocked_are_separate_and_persona_scoped(self):
        self.system.save_state({
            "menus": {f"{DAY}::p": {"shopping": ["鱼露", "香茅"], "meals": [
                {"meal": "晚餐", "dish": "冬阴功虾汤", "source": "home"},
            ]}},
            "shopping_requests": {"p": {"青柠": f"{DAY}T10:00"}, "other": {"咖椰酱": f"{DAY}T10:00"}},
            "shopping": [
                {"persona_id": "p", "stock_at": f"{DAY}T16:00", "items": ["鱼露"]},
                {"persona_id": "p", "stock_at": f"{DAY}T19:00", "items": ["椰浆"]},
                {"persona_id": "p", "date": str(DAY), "items": ["牛高汤"]},
                {"persona_id": "other", "stock_at": f"{DAY}T16:00", "items": ["米纸"]},
            ],
        })
        note = self.system.chat_note("p", datetime(2026, 11, 10, 18))
        self.assertIn("今天已入库：鱼露", note)
        self.assertIn("当前采购清单待处理：青柠", note)
        self.assertIn("菜单建议采购：香茅", note)
        for absent in ("椰浆", "咖椰酱", "牛高汤", "米纸"):
            self.assertNotIn(absent, note)
        self.assertNotIn("青柠", self.system.chat_note("other", datetime(2026, 11, 10, 18)))

    def test_buying_only_appears_after_successful_stock_settlement(self):
        self.system.change_shopping_requests("p", datetime(2026, 11, 10, 10), add=["青柠"])
        at = f"{DAY}T11:30"
        state = self.system.load_state(strict=True)
        state["pending_stock"].append({"id": "groceries", "persona_id": "p", "kind": "add", "names": [], "at": at})
        self.system.save_state(state)
        after_trip = datetime(2026, 11, 10, 12)
        unconfirmed = self.system.chat_note("p", after_trip)
        self.assertIn("待处理：青柠", unconfirmed)
        self.assertNotIn("已入库：青柠", unconfirmed)
        self.assertEqual(self.system.settle(after_trip), 1)
        self.assertIn("已入库：青柠", self.system.chat_note("p", after_trip))

if __name__ == "__main__":
    unittest.main()
