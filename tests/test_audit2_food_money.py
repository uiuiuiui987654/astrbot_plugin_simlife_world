"""Regression tests for the audit2 food/money batch."""

import dataclasses
import json
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from astrbot_plugin_simlife_world.core import (
    cooking, food, garage, goods, kitchen_store, money, schedule_edit, transport, travel, view_api,
)
from astrbot_plugin_simlife_world.core.food import FoodSystem, detect_diet
from astrbot_plugin_simlife_world.core.interaction import InteractionService
from astrbot_plugin_simlife_world.core.models import DailyPlan, TimelineItem
from astrbot_plugin_simlife_world.core.view_routes.context import RouteContext

REAL_CATALOG = Path(food.__file__).with_name("food_catalog.json")
NOW = datetime(2026, 11, 18, 12, tzinfo=timezone.utc)


# ---------------------------------------------------------------- cooking

def _cooking_api(tmp_path, meals, stock):
    catalog = tmp_path / "catalog.json"
    catalog.write_text(json.dumps({"meals": meals}, ensure_ascii=False), encoding="utf-8")
    pantry = FoodSystem(tmp_path, catalog)
    pantry.save_inventory({entry["name"]: entry for entry in stock}, NOW.date())
    plugin = SimpleNamespace(
        data_dir=tmp_path, config={}, timezone=timezone.utc,
        plan_generator=SimpleNamespace(food=pantry), interactions=InteractionService(tmp_path),
    )
    return view_api.LifeViewAPI(plugin), pantry


def _cook(api, dish, request_id):
    payload = {"dish": dish, "score": 80, "request_id": request_id}
    ctx = RouteContext(endpoint="cooking/cook", method="POST", now=NOW, persona="p", params={}, payload=payload)
    return api._post_cooking_cook(ctx)


def _stock(pantry):
    return {name: entry["quantity"] for name, entry in pantry.load_inventory().items()}


def test_catalog_dish_uses_a_quarter_of_each_condiment(tmp_path):
    meals = {"午餐": [
        {"name": "麻酱凉面", "ingredients": ["面条", "黄瓜", "芝麻酱", "醋"], "method": "拌"},
        {"name": "醋溜白菜", "ingredients": ["白菜", "醋"], "method": "炒"},
    ]}
    stock = [
        {"name": "面条", "quantity": 4, "unit": "份", "category": "主食"},
        {"name": "黄瓜", "quantity": 4, "unit": "根", "category": "蔬菜"},
        {"name": "白菜", "quantity": 4, "unit": "颗", "category": "蔬菜"},
        {"name": "芝麻酱", "quantity": 1, "unit": "瓶", "category": "调味杂货"},
        {"name": "醋", "quantity": 1, "unit": "瓶", "category": "调味杂货"},
    ]
    api, pantry = _cooking_api(tmp_path, meals, stock)
    result = _cook(api, "麻酱凉面", "cook-condiment01")
    assert result["ok"], result
    used = {item["name"]: item["amount"] for item in result["consumed"]}
    assert used == {"面条": 1, "黄瓜": 1, "芝麻酱": 0.25, "醋": 0.25}
    assert _stock(pantry) == {"面条": 3, "黄瓜": 3, "白菜": 4, "芝麻酱": 0.75, "醋": 0.75}
    # the bottle is still there, so other vinegar dishes stay available
    assert "醋溜白菜" in {dish["name"] for dish in cooking.cooking_menu(pantry)["dishes"]}
    for number in range(2, 5):
        assert _cook(api, "麻酱凉面", f"cook-condiment0{number}")["ok"]
    assert "醋" not in _stock(pantry)


def test_condiment_reserve_check_uses_quarter_share(tmp_path):
    inventory = {"醋": {"name": "醋", "quantity": 0.5, "unit": "瓶", "category": "调味杂货"}}
    # two uses of the same bottle fit into half a bottle
    assert cooking._missing_stock(inventory, ["醋", "醋"], reserve=True) == []


def test_similar_processed_ingredients_are_not_substituted():
    def entry(name):
        return {"name": name, "quantity": 1, "unit": "份"}

    assert cooking._match_ingredient({"红薯粉": entry("红薯粉")}, "红薯") == ""
    assert cooking._match_ingredient({"红薯": entry("红薯")}, "红薯粉") == ""
    assert cooking._match_ingredient({"芝麻酱": entry("芝麻酱")}, "芝麻") == ""
    assert cooking._match_ingredient({"芝麻": entry("芝麻")}, "芝麻酱") == ""


def test_cooking_panel_uses_the_planner_aliases(tmp_path):
    meals = {"午餐": [
        {"name": "亲子丼", "ingredients": ["鸡肉", "鸡蛋", "米饭"], "method": "煮"},
        {"name": "肉末茄子", "ingredients": ["肉末", "茄子"], "method": "炒"},
    ]}
    stock = [
        {"name": "鸡腿", "quantity": 2, "unit": "个", "category": "肉类"},
        {"name": "鸡蛋", "quantity": 4, "unit": "个", "category": "蛋奶"},
        {"name": "米饭", "quantity": 2, "unit": "份", "category": "主食"},
        {"name": "猪肉", "quantity": 300, "unit": "克", "category": "肉类"},
        {"name": "茄子", "quantity": 2, "unit": "根", "category": "蔬菜"},
    ]
    _, pantry = _cooking_api(tmp_path, meals, stock)
    ready = {dish["name"]: dish for dish in cooking.cooking_menu(pantry)["dishes"]}
    assert ready["亲子丼"]["resolved_ingredients"] == ["鸡腿", "鸡蛋", "米饭"]
    assert ready["肉末茄子"]["resolved_ingredients"] == ["猪肉", "茄子"]


@pytest.mark.parametrize("score", ["1e999", "-1e999", float("inf"), float("-inf"), float("nan")])
def test_rate_taste_never_raises_for_non_finite_scores(score):
    assert 0 <= cooking.rate_taste(score)["score"] <= 100


# ---------------------------------------------------------------- diet

@pytest.mark.parametrize("text", ["她一点都不怕辣", "她无辣不欢，不怕辣"])
def test_not_afraid_of_spice_is_not_no_spicy(text):
    rules = detect_diet(text)
    assert rules.no_spicy is False
    assert rules.notes == ()


@pytest.mark.parametrize("text", ["她从来不吃素，无肉不欢", "她不是素食主义者", "她不吃肉松"])
def test_negated_vegetarian_is_not_vegetarian(text):
    rules = detect_diet(text)
    assert rules.vegetarian is False
    assert rules.notes == ()


@pytest.mark.parametrize("text", ["她不吃蛋糕", "她不吃蛋挞"])
def test_cake_is_not_an_egg_restriction(text):
    rules = detect_diet(text)
    assert rules.no_egg is False
    assert rules.notes == ()


def test_diet_positive_controls_still_match():
    assert detect_diet("她怕辣").no_spicy
    assert detect_diet("她吃素").vegetarian
    assert detect_diet("她是素食主义者").vegetarian
    assert detect_diet("她不吃蛋").no_egg
    assert detect_diet("她不吃鸡蛋").no_egg


# ---------------------------------------------------------------- shopping / meals

def _item(start, end, activity, location, ident=None):
    segment = SimpleNamespace(start=start, end=end, activity=activity, location=location, state="available")
    if ident:
        segment.id = ident
    return segment


def _pantry(tmp_path):
    stock = [
        {"name": "番茄", "quantity": 3, "unit": "个", "category": "蔬菜"},
        {"name": "豆腐", "quantity": 2, "unit": "块", "category": "豆制品"},
    ]
    (tmp_path / "fridge_inventory.json").write_text(
        json.dumps({"schema_version": 2, "ingredients": stock}, ensure_ascii=False), encoding="utf-8")
    return FoodSystem(tmp_path, REAL_CATALOG)


def _save_plan(tmp_path, plan, persona="p"):
    timeline = [
        {**vars(segment), "id": getattr(segment, "id", f"slot-{index}")}
        for index, segment in enumerate(plan.timeline)
    ]
    (tmp_path / "plans.json").write_text(json.dumps({"plans": {
        f"{plan.date}::{persona}": {"date": plan.date, "persona_id": persona,
                                    "revision": plan.revision, "timeline": timeline},
    }}, ensure_ascii=False), encoding="utf-8")


DINNER = {"meals": [{"meal": "晚餐", "dish": "番茄豆腐汤配米饭", "source": "home", "ingredients": ["番茄", "豆腐"]}]}


def test_transit_and_store_segment_are_one_shopping_trip(tmp_path):
    pantry = _pantry(tmp_path)
    plan = SimpleNamespace(date="2026-11-11", revision="r1", has_schedule=True, timeline=(
        _item("17:05", "17:25", "步行去超市买腊肠", "路上", "walk"),
        _item("17:25", "17:50", "在超市采购（买：腊肠）", "超市", "shop"),
    ))
    _save_plan(tmp_path, plan)
    pantry.apply_plan(plan, "p", DINNER)
    adds = [entry for entry in pantry.load_state()["pending_stock"] if entry["kind"] == "add"]
    assert len(adds) == 1
    assert adds[0]["at"] == "2026-11-11T17:50"
    assert pantry.settle(datetime(2026, 11, 11, 18, 0)) == 1
    assert _stock(pantry)["腊肠"] == 300
    assert len(pantry.load_state()["shopping"]) == 1


def test_store_segment_items_join_the_borrowing_trip(tmp_path):
    pantry = _pantry(tmp_path)
    plan = SimpleNamespace(date="2026-11-11", revision="r1", has_schedule=True, timeline=(
        _item("17:05", "17:25", "步行去超市采购", "路上", "walk"),
        _item("17:25", "17:50", "在超市买玉米", "超市", "shop"),
    ))
    _save_plan(tmp_path, plan)
    pantry.apply_plan(plan, "p", DINNER)
    assert pantry.settle(datetime(2026, 11, 11, 18, 0)) == 1
    assert "玉米" in _stock(pantry)


def test_rewritten_plan_queues_its_new_shopping_trip_once(tmp_path):
    pantry = _pantry(tmp_path)
    dinner = _item("18:10", "18:40", "做番茄豆腐汤配米饭", "厨房", "dinner")
    first = SimpleNamespace(date="2026-11-11", revision="r1", has_schedule=True, timeline=(dinner,))
    _save_plan(tmp_path, first)
    assert pantry.apply_plan(first, "p", DINNER)["status"] == "applied"
    pantry.change_shopping_requests("p", datetime(2026, 11, 11, 9), add=["青柠"])
    second = SimpleNamespace(date="2026-11-11", revision="r2", has_schedule=True, timeline=(
        _item("15:00", "16:00", "去超市采购食材", "超市", "shop"), dinner,
    ))
    _save_plan(tmp_path, second)
    assert pantry.apply_plan(second, "p", DINNER)["status"] == "applied"
    assert pantry.apply_plan(second, "p", DINNER) == {"status": "skipped", "reason": "already_applied"}
    pending = pantry.load_state()["pending_stock"]
    assert [entry["source_id"] for entry in pending if entry["kind"] == "add"] == ["shop"]
    assert len([entry for entry in pending if entry["kind"] == "consume"]) == 1
    assert pantry.settle(datetime(2026, 11, 11, 16, 0)) == 1
    assert "青柠" in _stock(pantry)
    assert pantry.shopping_requests("p") == []
    # a third revision that keeps the settled trip does not buy it again
    third = SimpleNamespace(**{**vars(second), "revision": "r3"})
    _save_plan(tmp_path, third)
    pantry.apply_plan(third, "p", DINNER)
    assert not [entry for entry in pantry.load_state()["pending_stock"] if entry["kind"] == "add"]


def test_meal_slot_used_as_time_reference_does_not_claim_the_meal():
    menu = {"meals": [{"meal": "晚餐", "dish": "番茄炒蛋", "source": "home"}]}
    before = [_item("16:00", "17:00", "晚餐前打扫房间", "客厅"), _item("18:00", "19:00", "做晚餐番茄炒蛋", "厨房")]
    after = [_item("18:00", "19:00", "在厨房做晚餐", "厨房"), _item("20:00", "21:00", "晚餐后打会儿游戏", "客厅")]
    only_after = [_item("18:00", "19:00", "在厨房忙活", "厨房"), _item("20:00", "21:00", "晚餐后打会儿游戏", "客厅")]
    scenes = food.DEFAULT_SHOPPING_SCENES
    assert [i.start for i, _ in FoodSystem._scheduled_menu_meals(before, menu, scenes)] == ["18:00"]
    assert [i.start for i, _ in FoodSystem._scheduled_menu_meals(after, menu, scenes)] == ["18:00"]
    assert list(FoodSystem._scheduled_menu_meals(only_after, menu, scenes)) == []


# ---------------------------------------------------------------- money

DAY = datetime(2026, 11, 10, 9, 0)


def test_spent_on_counts_shop_purchases(tmp_path):
    money.add(tmp_path, "p", 1000, "x", at=DAY)
    bought = goods.purchase(tmp_path, "p", "hoodie", 1, at=DAY)
    assert bought["ok"], bought
    money.spend(tmp_path, "p", 10, "a", at=DAY)
    money.spend(tmp_path, "p", 50, "礼物", kind="gift", at=DAY)
    price = goods.find_goods("hoodie")["price"]
    assert money.spent_on(tmp_path, "p", "2026-11-10") == round(price + 10, 2)


def _full_day_plan():
    return DailyPlan(
        date="2026-11-10", persona_id="p", theme="", mood="", outfit=None, timeline=(
            TimelineItem("a", "00:00", "12:00", "睡觉休息", "卧室"),
            TimelineItem("lunch", "12:00", "13:00", "吃午饭", "餐厅"),
            TimelineItem("c", "13:00", "24:00", "看书", "客厅"),
        ),
    )


def test_split_lunch_is_charged_once(tmp_path):
    base = _full_day_plan()
    split = schedule_edit.insert_activity(base, datetime(2026, 11, 10, 12, 20), 15, "接主人电话")
    ids = [item.id for item in split.timeline]
    assert "lunch~b" in ids
    lunches = [seg for seg in money.expense_segments(split) if seg["kind"] == "lunch"]
    assert [(seg["key"], seg["cost"]) for seg in lunches] == [("lunch", 18.0)]
    # prefix settled before the split; the suffix later must not charge again
    first = money.settle_expense_segments(tmp_path, "p", "2026-11-10", split, before=datetime(2026, 11, 10, 12, 25))
    assert first["amount"] == 18.0
    again = money.settle_expense_segments(tmp_path, "p", "2026-11-10", split, before=datetime(2026, 11, 10, 14, 0))
    assert again["amount"] == 0.0
    twice = schedule_edit.insert_activity(split, datetime(2026, 11, 10, 12, 40), 10, "回消息")
    lunches = [seg for seg in money.expense_segments(twice) if seg["kind"] == "lunch"]
    assert len(lunches) == 1


@pytest.mark.parametrize("activity, cost", [
    ("步行到地铁站坐地铁去公司", 4.0),
    ("走路去公交站坐公交通勤", 2.0),
    ("骑车到地铁站换乘地铁", 4.0),
    ("走路去地铁站", 0.0),
    ("坐公交回出租屋", 2.0),
    ("走路回出租屋", 0.0),
    ("地铁通勤", 4.0),
    ("走路去公司", 0.0),
])
def test_multi_leg_transport_charges_the_paid_leg(activity, cost):
    assert transport.cost_for(activity) == cost


def test_multi_leg_commute_is_not_dropped_from_expenses():
    plan = {"timeline": [{"id": "a", "start": "08:00", "end": "09:00", "activity": "步行到地铁站坐地铁去公司"}]}
    assert [seg["cost"] for seg in money.expense_segments(plan)] == [4.0]


# ---------------------------------------------------------------- travel

def _travel_service(tmp_path):
    service = travel.TravelService(tmp_path, Path(travel.__file__).resolve().parent / "travel_destinations.json")
    today = date(2026, 11, 10)
    trip, _ = service.plan("p", "杭州", depart=today + timedelta(days=1), days=2, today=today)
    return service, trip


@dataclasses.dataclass(frozen=True)
class _Plan:
    timeline: tuple


def test_return_day_local_transit_after_home_keeps_home_rooms(tmp_path):
    service, trip = _travel_service(tmp_path)
    plan = _Plan((
        TimelineItem("s1", "00:00", "08:00", "睡觉", "杭州·住处"),
        TimelineItem("s2", "08:00", "09:00", "退房", "杭州·民宿"),
        TimelineItem("s3", "09:00", "11:00", "坐高铁回家", "高铁"),
        TimelineItem("s4", "11:00", "12:00", "吃午饭", "餐厅"),
        TimelineItem("s5", "12:00", "15:00", "补觉", "卧室"),
        TimelineItem("s6", "15:00", "17:00", "整理照片", "客厅"),
        TimelineItem("s7", "17:00", "17:30", "坐地铁去超市", "地铁"),
        TimelineItem("s8", "17:30", "24:00", "逛超市", "超市"),
    ))
    fixed, _ = service.apply(plan, trip, "return")
    locations = [item.location for item in fixed.timeline]
    assert locations[2] == "杭州·高铁"
    assert locations[3:7] == ["餐厅", "卧室", "客厅", "地铁"]


def test_depart_day_early_local_errand_does_not_start_the_trip(tmp_path):
    service, trip = _travel_service(tmp_path)
    plan = _Plan((
        TimelineItem("d1", "00:00", "07:00", "睡觉", "卧室"),
        TimelineItem("d2", "07:00", "08:00", "打车去取快递", "打车"),
        TimelineItem("d3", "08:00", "10:00", "收拾行李", "卧室"),
        TimelineItem("d4", "10:00", "10:30", "去车站", "路上"),
        TimelineItem("d5", "10:30", "12:00", "坐高铁", "高铁"),
        TimelineItem("d6", "12:00", "24:00", "入住", "杭州·民宿"),
    ))
    fixed, _ = service.apply(plan, trip, "depart")
    locations = [item.location for item in fixed.timeline]
    assert locations[:4] == ["卧室", "打车", "卧室", "路上"]
    assert locations[4] == "杭州·高铁"


# ---------------------------------------------------------------- garage refuel

def _refuel_api(tmp_path):
    plugin = SimpleNamespace(
        data_dir=tmp_path, config={}, timezone=timezone.utc, _now=lambda: datetime(2026, 11, 10, 10, 0),
    )
    return view_api.LifeViewAPI(plugin)


def _refuel(api):
    ctx = RouteContext(endpoint="garage/refuel", method="POST", now=datetime(2026, 11, 10, 10, 0),
                       persona="p", params={}, payload={"persona": "p", "vehicle_id": "car_white"})
    return api._post_garage_refuel(ctx)


def _fuel(tmp_path):
    snap = garage.snapshot(tmp_path, "p", now=datetime(2026, 11, 10, 10, 0))
    return next(car["fuel"] for car in snap["vehicles"] if car["id"] == "car_white")


def test_refuel_cannot_overdraw_when_another_thread_spends(tmp_path):
    api = _refuel_api(tmp_path)
    money.add(tmp_path, "p", 60, "x", at=DAY)
    original = garage.refuel
    workers = []

    def racing_refuel(*args, **kwargs):
        if not kwargs.get("dry_run") and not workers:
            worker = threading.Thread(target=money.spend, args=(tmp_path, "p", 50, "奶茶"))
            workers.append(worker)
            worker.start()
            worker.join(timeout=0.2)
        return original(*args, **kwargs)

    with patch.object(garage, "refuel", side_effect=racing_refuel):
        result = _refuel(api)
    for worker in workers:
        worker.join()
    # the competing spend waited for the lock (or ran first); either way no overdraft
    assert money.balance(tmp_path, "p") >= 0
    if result["ok"]:
        assert _fuel(tmp_path) == garage.REFUEL_TO


def test_refuel_failure_refunds_the_payment(tmp_path):
    api = _refuel_api(tmp_path)
    money.add(tmp_path, "p", 100, "x", at=DAY)
    before = _fuel(tmp_path)
    original = garage.refuel

    def failing(*args, **kwargs):
        if kwargs.get("dry_run"):
            return original(*args, **kwargs)
        raise OSError("garage.json locked")

    with patch.object(garage, "refuel", side_effect=failing):
        with pytest.raises(OSError):
            _refuel(api)
    assert money.balance(tmp_path, "p") == 100
    assert _fuel(tmp_path) == before


def test_refuel_charges_once_and_fills_the_tank(tmp_path):
    api = _refuel_api(tmp_path)
    money.add(tmp_path, "p", 100, "x", at=DAY)
    result = _refuel(api)
    assert result["ok"], result
    assert money.balance(tmp_path, "p") == 100 - garage.REFUEL_COST
    assert _fuel(tmp_path) == garage.REFUEL_TO
    full = _refuel(api)  # 满油不再扣钱
    assert full["ok"] is False and "满" in full["error"]
    assert money.balance(tmp_path, "p") == 100 - garage.REFUEL_COST
    garage.start(tmp_path, "p", "海边", "self", now=datetime(2026, 11, 10, 10, 0), vehicle_id="car_white")
    garage.return_home(tmp_path, "p", now=datetime(2026, 11, 10, 10, 30), vehicle_id="car_white")
    poor = _refuel(api)
    assert poor["ok"] is False and "余额不够" in poor["error"]
    assert money.balance(tmp_path, "p") == 100 - garage.REFUEL_COST


def test_kitchen_store_quarter_share_math():
    assert kitchen_store.use_amount(1, "瓶", cooking.SEASONING_PORTION) == 0.25
