"""Character menu restrictions apply to ingredients, including condiments."""
import random
import tempfile
import unittest
from datetime import date
from pathlib import Path

from astrbot_plugin_simlife_world.core import food


class DietIngredientTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.system = food.FoodSystem(Path(tmp.name), Path(food.__file__).with_name("food_catalog.json"))
        self.catalog = self.system.load_catalog()
        self.categories = self.system._category_map(self.catalog)

    def test_dairy_word_does_not_prohibit_beef(self):
        for text in ("她不吃牛奶", "她不吃牛油果", "她不吃牛蛙", "她不吃牛角包"):
            with self.subTest(text=text):
                self.assertFalse(food.detect_diet(text).no_beef)
        for text in ("她不吃牛肉", "她不吃牛腩", "她不吃牛排", "她不吃牛，喜欢鸡肉", "她不吃牛", "NO BEEF"):
            with self.subTest(text=text):
                self.assertTrue(food.detect_diet(text).no_beef)
        self.assertTrue(food.detect_diet("她不吃牛奶").no_dairy)
        self.assertTrue(food.detect_diet("她不吃乳制品").no_dairy)
        dairy_only = food.detect_diet("她不吃牛奶")
        self.assertTrue(dairy_only.allows({"ingredients": ["牛肉", "土豆"]}, self.categories))
        self.assertFalse(dairy_only.allows({"ingredients": ["牛奶", "燕麦"]}, self.categories))

    def test_pork_restriction_excludes_lean_pork_in_home_and_takeout(self):
        diet = food.detect_diet("她不吃猪肉")
        dishes = self.catalog["meals"]["早餐"] + self.catalog["takeout"]
        for dish in dishes:
            if dish["name"] == "皮蛋瘦肉粥":
                with self.subTest(dish=dish):
                    self.assertFalse(diet.allows(dish, self.categories))

    def test_oyster_sauce_is_filtered_even_on_a_vegetable_dish(self):
        dish = next(d for d in self.catalog["meals"]["晚餐"] if d["name"] == "蚝油生菜配米饭")
        for diet in (food.DietRules(no_seafood=True), food.DietRules(vegetarian=True), food.DietRules(vegan=True)):
            with self.subTest(diet=diet):
                self.assertFalse(diet.allows(dish, self.categories))

    def test_vegan_excludes_honey_but_vegetarian_can_keep_it(self):
        dish = {"name": "蜂蜜烤香蕉", "ingredients": ["香蕉", "蜂蜜"], "tags": ["素"]}
        self.assertFalse(food.DietRules(vegan=True).allows(dish, self.categories))
        self.assertTrue(food.DietRules(vegetarian=True).allows(dish, self.categories))
        self.assertTrue(food.DietRules(vegan=True).allows({"ingredients": ["黄豆", "豆腐", "芝麻"]}, self.categories))

    def test_diet_rules_cover_added_recipe_ingredients(self):
        dishes = {dish["name"]: dish for group in self.catalog["meals"].values() for dish in group}
        restrictions = [
            ("越式鸡丝粥", food.DietRules(no_seafood=True)),
            ("泰式绿咖喱鸡", food.DietRules(no_spicy=True)),
            ("奶油蘑菇意面", food.DietRules(no_dairy=True)),
            ("法式洋葱芝士汤", food.DietRules(no_beef=True)),
            ("法式洋葱芝士汤", food.DietRules(vegetarian=True)),
            ("南洋咖椰吐司", food.DietRules(no_egg=True)),
        ]
        for dish, diet in restrictions:
            with self.subTest(dish=dish, diet=diet):
                self.assertFalse(diet.allows(dishes[dish], self.categories))
        self.assertTrue(food.DietRules(vegan=True).allows(dishes["芒果糯米饭"], self.categories))

    def test_main_and_alternative_dishes_both_filter_condiments(self):
        banned = {"name": "蚝油蔬菜", "ingredients": ["生菜", "蚝油"]}
        safe = {"name": "清蒸南瓜", "ingredients": ["南瓜"]}
        inventory = {name: {"name": name, "quantity": 10} for name in ("生菜", "蚝油", "南瓜")}
        for seed in range(8):
            with self.subTest(seed=seed):
                picked, alternatives = self.system._pick_dish(
                    [banned, safe], inventory, set(), food.DietRules(no_seafood=True),
                    self.categories, random.Random(seed), set(), set(), 0, 4, date(2026, 11, 17),
                )
                self.assertEqual(picked["name"], safe["name"])
                self.assertEqual(alternatives, [])

    def test_takeout_rejects_pork_and_uses_a_compatible_option(self):
        catalog = {**self.catalog, "takeout": [
            {"name": "皮蛋瘦肉粥", "ingredients": ["皮蛋", "瘦肉", "大米"]},
            {"name": "清粥", "ingredients": ["大米"]},
        ]}
        for seed in range(8):
            with self.subTest(seed=seed):
                picked = self.system._pick_takeout(catalog, "早餐", food.DietRules(no_pork=True), random.Random(seed), set())
                self.assertEqual(picked["name"], "清粥")
