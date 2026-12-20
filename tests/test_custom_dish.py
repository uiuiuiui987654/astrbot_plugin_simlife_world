"""自制菜品: pick ingredients, seasonings and a method; AI writes the dish; it is saved and cooked."""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from astrbot_plugin_simlife_world.core import cooking, custom_dish
from astrbot_plugin_simlife_world.core.interaction import InteractionService

CATALOG = {
    "cuisines": ["家常菜", "川菜", "自制"],
    "meals": {"晚餐": [{"name": "番茄炒蛋", "ingredients": ["番茄", "鸡蛋"], "method": "炒"}]},
}
STOCK = [
    {"name": "番茄", "quantity": 3, "unit": "个", "category": "蔬菜"},
    {"name": "鸡蛋", "quantity": 6, "unit": "个", "category": "肉蛋水产"},
    {"name": "豆腐", "quantity": 1, "unit": "盒", "category": "乳品豆制品"},
    {"name": "酱油", "quantity": 1, "unit": "瓶", "category": "调味杂货"},
    {"name": "豆瓣酱", "quantity": 1, "unit": "罐", "category": "调味杂货"},
]
GOOD = json.dumps({
    "name": "「豆瓣酱炒番茄蛋」",
    "description": "酱香带一点辣，番茄出汁，鸡蛋嫩。",
    "steps": ["1. 番茄切块，鸡蛋打散", "2、热油炒蛋盛出", "-豆瓣酱炒香，下番茄，倒回鸡蛋，淋酱油"],
    "cuisine": "川菜",
    "meals": ["午餐", "晚餐", "夜宵"],
}, ensure_ascii=False)
PICK = {"ingredients": ["番茄", "鸡蛋"], "seasonings": ["豆瓣酱", "酱油"], "method": "炒"}


class Fridge:
    """Stands in for FoodSystem: a pantry on disk and a small catalog."""

    def __init__(self, root: Path, stock=STOCK):
        self.data_dir = root
        self.stock = {item["name"]: dict(item) for item in stock}

    def load_inventory(self):
        return self.stock

    def load_catalog(self):
        return CATALOG


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.food = Fridge(self.root)


class Picking(Base):
    def test_pantry_keeps_seasonings_apart(self):
        data = custom_dish.pantry(self.food)
        self.assertEqual([item["name"] for item in data["ingredients"]], ["番茄", "鸡蛋", "豆腐"])
        self.assertEqual([item["name"] for item in data["seasonings"]], ["酱油", "豆瓣酱"])
        self.assertIn("炒", data["methods"])

    def test_a_good_pick(self):
        selection, problem = custom_dish.check(self.food, {**PICK, "note": "  想吃辣一点 "})
        self.assertEqual(problem, "")
        self.assertEqual((selection["ingredients"], selection["seasonings"], selection["method"]), (["番茄", "鸡蛋"], ["豆瓣酱", "酱油"], "炒"))
        self.assertEqual(selection["note"], "想吃辣一点")

    def test_what_is_not_in_the_fridge_or_in_the_wrong_place_is_refused(self):
        cases = [
            ({**PICK, "ingredients": ["番茄", "龙虾"]}, "「龙虾」冰箱里没有了"),
            ({**PICK, "ingredients": ["酱油"]}, "放错了地方"),
            ({**PICK, "seasonings": ["番茄"]}, "放错了地方"),
            ({**PICK, "ingredients": []}, "至少选一样食材"),
            ({**PICK, "method": "魔法"}, "先选一个烹饪方式"),
            ({**PICK, "seasonings": ["酱油", "豆瓣酱", "醋", "辣椒", "黄油"]}, "「醋」冰箱里没有了"),
        ]
        for payload, expected in cases:
            with self.subTest(payload=payload):
                selection, problem = custom_dish.check(self.food, payload)
                self.assertIsNone(selection)
                self.assertIn(expected, problem)

    def test_at_most_four_seasonings(self):
        for name in ("醋", "辣椒", "黄油"):
            self.food.stock[name] = {"name": name, "quantity": 1, "unit": "瓶", "category": "调味杂货"}
        selection, problem = custom_dish.check(self.food, {**PICK, "seasonings": ["酱油", "豆瓣酱", "醋", "辣椒", "黄油"]})
        self.assertIsNone(selection)
        self.assertIn("调料最多选 4 样", problem)

    def test_names_become_the_fridge_s_own(self):
        selection, _ = custom_dish.check(self.food, {**PICK, "ingredients": ["番茄", "番茄", " 鸡蛋 "]})
        self.assertEqual(selection["ingredients"], ["番茄", "鸡蛋"])


class Writing(Base):
    def selection(self):
        return custom_dish.check(self.food, PICK)[0]

    def test_the_model_answer_becomes_a_dish(self):
        dish = custom_dish.parse(GOOD, self.selection(), CATALOG["cuisines"], set())
        self.assertEqual(dish["name"], "豆瓣酱炒番茄蛋")
        self.assertEqual(dish["steps"][0], "番茄切块，鸡蛋打散")  # list numbering is stripped
        self.assertEqual(dish["steps"][2][:4], "豆瓣酱炒")
        self.assertEqual(dish["meals"], ["午餐", "晚餐"])  # an invented meal is dropped
        self.assertEqual(dish["cuisine"], "川菜")
        # what she cooks with is what the player picked, not what the model says
        self.assertEqual((dish["ingredients"], dish["seasonings"], dish["method"]), (["番茄", "鸡蛋"], ["豆瓣酱", "酱油"], "炒"))
        self.assertTrue(dish["custom"])

    def test_defaults_when_the_model_leaves_things_out(self):
        raw = json.dumps({"name": "怪味蛋", "steps": ["先炒", "后煮"], "cuisine": "火星菜", "meals": []}, ensure_ascii=False)
        dish = custom_dish.parse(raw, self.selection(), CATALOG["cuisines"], set())
        self.assertEqual((dish["cuisine"], dish["meals"]), ("自制", ["午餐", "晚餐"]))

    def test_a_name_already_taken_gets_a_suffix(self):
        taken = {"豆瓣酱炒番茄蛋", "豆瓣酱炒番茄蛋（自制）"}
        dish = custom_dish.parse(GOOD, self.selection(), CATALOG["cuisines"], taken)
        self.assertEqual(dish["name"], "豆瓣酱炒番茄蛋（自制3）")

    def test_unusable_answers_raise(self):
        for raw in ("好的，给你一道菜", json.dumps({"name": "蛋", "steps": ["a", "b"]}),
                    json.dumps({"name": "番茄炒蛋饭", "steps": ["只有一步"]})):
            with self.subTest(raw=raw[:20]):
                with self.assertRaises(ValueError):
                    custom_dish.parse(raw, self.selection(), CATALOG["cuisines"], set())

    def test_the_prompt_lists_the_pick_and_the_retry_reason(self):
        text = custom_dish.prompt({**self.selection(), "note": "想吃辣"}, CATALOG["cuisines"], retry="步骤太少")
        for part in ("番茄、鸡蛋", "豆瓣酱、酱油", "炒", "玩家的想法：想吃辣", "上次的输出不能用（步骤太少）"):
            self.assertIn(part, text)
        self.assertIn("只用盐、水、油", custom_dish.prompt({**self.selection(), "seasonings": []}, ["自制"]))


class Saving(Base):
    def dish(self, name):
        return {**custom_dish.parse(GOOD, custom_dish.check(self.food, PICK)[0], CATALOG["cuisines"], set()), "name": name}

    def test_saved_newest_first_capped_and_removable(self):
        for number in range(custom_dish.MAX_SAVED + 3):
            custom_dish.save(self.root, self.dish(f"菜{number}"))
        names = [dish["name"] for dish in custom_dish.saved(self.root)]
        self.assertEqual(len(names), custom_dish.MAX_SAVED)
        self.assertEqual(names[0], f"菜{custom_dish.MAX_SAVED + 2}")
        self.assertNotIn("菜0", names)
        self.assertTrue(custom_dish.remove(self.root, names[0]))
        self.assertFalse(custom_dish.remove(self.root, "没有这道菜"))
        custom_dish.save(self.root, self.dish("菜5"))  # the same name replaces, not duplicates
        self.assertEqual([dish["name"] for dish in custom_dish.saved(self.root)].count("菜5"), 1)

    def test_taken_names_cover_the_catalog_and_the_saved(self):
        custom_dish.save(self.root, self.dish("我的菜"))
        self.assertEqual(custom_dish.taken_names(self.food, self.root), {"番茄炒蛋", "我的菜"})


class Cooking(Base):
    def setUp(self):
        super().setUp()
        self.service = InteractionService(self.root)
        self.plugin = SimpleNamespace(config={}, interactions=self.service, data_dir=self.root)
        self.service.fridge_path().write_text(json.dumps({"ingredients": STOCK}, ensure_ascii=False), encoding="utf-8")
        self.dish = custom_dish.parse(GOOD, custom_dish.check(self.food, PICK)[0], CATALOG["cuisines"], set())
        custom_dish.save(self.root, self.dish)

    def test_saved_dishes_come_first_and_need_everything_in_stock(self):
        dishes = cooking.makeable_dishes(self.food)
        self.assertEqual([dish["name"] for dish in dishes], ["豆瓣酱炒番茄蛋", "番茄炒蛋"])
        self.assertEqual(dishes[0]["resolved_seasonings"], ["豆瓣酱", "酱油"])
        self.assertTrue(dishes[0]["custom"])
        # out of 酱油 and the dish is gone from the list; the catalog dish stays
        self.food.stock["酱油"]["quantity"] = 0
        self.assertEqual([dish["name"] for dish in cooking.makeable_dishes(self.food)], ["番茄炒蛋"])
        recipe, = cooking.cooking_menu(self.food)["unavailable"]
        self.assertEqual(recipe["name"], "豆瓣酱炒番茄蛋")
        self.assertEqual(recipe["missing_ingredients"], [])
        self.assertEqual(recipe["missing_seasonings"], ["酱油"])

    def test_a_seasoning_costs_a_quarter_the_ingredients_cost_their_usual(self):
        usage = cooking.consume_ingredients(self.plugin, cooking.makeable_dishes(self.food)[0])
        self.assertEqual(usage["missing"], [])
        used = {item["name"]: (item["amount"], item["left"]) for item in usage["used"]}
        self.assertEqual(used["番茄"], (1.0, 2.0))
        self.assertEqual(used["酱油"], (0.25, 0.75))
        self.assertEqual(used["豆瓣酱"], (0.25, 0.75))
        stored = {item["name"]: item["quantity"] for item in json.loads(self.service.fridge_path().read_text(encoding="utf-8"))["ingredients"]}
        self.assertEqual((stored["番茄"], stored["酱油"]), (2, 0.75))

    def test_the_history_remembers_it_was_custom(self):
        cooking.record_cook(self.plugin, self.dish, {"score": 80, "grade": "A", "label": "意外好吃"}, {"used": [], "missing": []})
        record = json.loads((self.root / cooking.COOK_HISTORY_FILE).read_text(encoding="utf-8"))[-1]
        self.assertEqual((record["custom"], record["seasonings"]), (True, ["豆瓣酱", "酱油"]))


class Panel(Base):
    def api(self, answers):
        from astrbot_plugin_simlife_world.core.view_api import LifeViewAPI

        provider = SimpleNamespace(text_chat=AsyncMock(side_effect=[SimpleNamespace(completion_text=a) for a in answers]))
        plugin = SimpleNamespace(
            data_dir=self.root, config={}, timezone=None,
            plan_generator=SimpleNamespace(food=self.food),
            context=SimpleNamespace(get_using_provider=lambda: provider, get_provider_by_id=lambda _id: None),
        )
        api = object.__new__(LifeViewAPI)
        api.plugin, api.plans_path = plugin, self.root / "plans.json"
        return api, provider

    def test_generate_retries_once_then_saves(self):
        from datetime import timezone

        api, provider = self.api(["不是 JSON", GOOD])
        api.plugin.timezone = timezone.utc
        result = asyncio.run(api._cooking_custom(PICK))
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["dish"]["name"], "豆瓣酱炒番茄蛋")
        self.assertEqual(provider.text_chat.await_count, 2)
        self.assertIn("上次的输出不能用", provider.text_chat.await_args.kwargs["prompt"])
        self.assertEqual([dish["name"] for dish in custom_dish.saved(self.root)], ["豆瓣酱炒番茄蛋"])
        # asked again for the same pick: the name is already taken, so it gets a suffix instead of replacing
        api, _ = self.api([GOOD])
        api.plugin.timezone = timezone.utc
        again = asyncio.run(api._cooking_custom(PICK))
        self.assertEqual(again["dish"]["name"], "豆瓣酱炒番茄蛋（自制）")

    def test_a_bad_pick_never_reaches_the_model(self):
        api, provider = self.api([])
        result = asyncio.run(api._cooking_custom({**PICK, "ingredients": ["龙虾"]}))
        self.assertFalse(result["ok"])
        provider.text_chat.assert_not_awaited()

    def test_two_bad_answers_give_up_without_saving(self):
        api, provider = self.api(["x", "y"])
        result = asyncio.run(api._cooking_custom(PICK))
        self.assertFalse(result["ok"])
        self.assertIn("再点一次", result["error"])
        self.assertEqual(custom_dish.saved(self.root), [])

    def test_pantry_and_delete_routes(self):
        from astrbot_plugin_simlife_world.core.view_routes.context import RouteContext

        api, _ = self.api([])
        custom_dish.save(self.root, custom_dish.parse(GOOD, custom_dish.check(self.food, PICK)[0], CATALOG["cuisines"], set()))
        ctx = RouteContext(endpoint="cooking/pantry", method="GET", now=None, persona=None, params={}, payload={})
        data = api._get_cooking_pantry(ctx)
        self.assertEqual([item["name"] for item in data["seasonings"]], ["酱油", "豆瓣酱"])
        self.assertEqual(data["saved"][0]["name"], "豆瓣酱炒番茄蛋")
        self.assertEqual(data["limits"]["ingredients"], custom_dish.MAX_INGREDIENTS)
        gone = api._post_cooking_custom_delete(RouteContext(endpoint="x", method="POST", now=None, persona=None, params={}, payload={"name": "豆瓣酱炒番茄蛋"}))
        self.assertTrue(gone["ok"])
        self.assertFalse(api._post_cooking_custom_delete(RouteContext(endpoint="x", method="POST", now=None, persona=None, params={}, payload={"name": "豆瓣酱炒番茄蛋"}))["ok"])


if __name__ == "__main__":
    unittest.main()
