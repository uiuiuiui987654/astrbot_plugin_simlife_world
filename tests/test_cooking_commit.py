"""Inventory and completed cooking must either both commit or neither commit."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from astrbot_plugin_simlife_world.core import cooking, interaction, kitchen_store, life_memory, view_api
from astrbot_plugin_simlife_world.core.food import FoodSystem
from astrbot_plugin_simlife_world.core.interaction import InteractionService
from astrbot_plugin_simlife_world.core.models import TimelineItem
from astrbot_plugin_simlife_world.core.view_routes.context import RouteContext

NOW = datetime(2026, 11, 18, 12, tzinfo=timezone.utc)
REQUEST = {"dish": "煎蛋", "score": 88, "request_id": "cook-round00001"}


@pytest.fixture
def api(tmp_path):
    catalog = tmp_path / "catalog.json"
    catalog.write_text(json.dumps({"meals": {"午餐": [{"name": "煎蛋", "ingredients": ["鸡蛋"], "method": "煎"}]}}), encoding="utf-8")
    food = FoodSystem(tmp_path, catalog)
    food.save_inventory({"鸡蛋": {"name": "鸡蛋", "quantity": 3, "unit": "份"}}, NOW.date())
    plugin = SimpleNamespace(
        data_dir=tmp_path, config={}, timezone=timezone.utc,
        plan_generator=SimpleNamespace(food=food), interactions=InteractionService(tmp_path),
    )
    return view_api.LifeViewAPI(plugin)


def cook(api, *, persona="p", now=NOW, **overrides):
    ctx = RouteContext(endpoint="cooking/cook", method="POST", now=now, persona=persona, params={}, payload={**REQUEST, **overrides})
    return api._post_cooking_cook(ctx)


def stored(api):
    return kitchen_store.load_fridge(api.plugin.data_dir)


def schedule_lunch(api):
    food = api.plugin.plan_generator.food
    slot = TimelineItem("lunch", "12:05", "12:30", "在厨房做午餐煎蛋", "厨房")
    day = NOW.date().isoformat()
    plan = SimpleNamespace(date=day, has_schedule=True, timeline=(slot,), revision="lunch")
    menu = {"meals": [{"meal": "午餐", "dish": "煎蛋", "source": "home", "ingredients": ["鸡蛋"]}]}
    food.apply_plan(plan, "p", menu, {"restock_from_shopping": False})
    row = {"id": slot.id, "start": slot.start, "end": slot.end, "activity": slot.activity, "location": slot.location}
    (food.data_dir / "plans.json").write_text(json.dumps({"plans": {f"{day}::p": {
        "date": day, "persona_id": "p", "revision": "lunch", "timeline": [row],
    }}}), encoding="utf-8")
    ctx = RouteContext("cooking/dishes", "GET", NOW, "p", {}, {})
    option, = api._get_cooking_dishes(ctx)["scheduled_meals"]
    assert option["meal"] == "午餐"
    return option


def test_cooking_can_settle_the_chosen_meal_in_the_same_fridge_write(api):
    option = schedule_lunch(api)
    write = interaction._write_json
    with patch.object(interaction, "_write_json", wraps=write) as save:
        response = cook(api, meal_event_id=option["id"])
    assert response["scheduled_meal"] == option
    assert save.call_count == 1
    before = stored(api)
    assert before["ingredients"][0]["quantity"] == 2
    assert before["stock_receipts"] == [option["id"]]
    assert before["cooking_history"][-1]["scheduled_meal"] == option
    assert not before["cooking_history"][-1]["eaten_by_ai"]
    assert "午餐：玩家已于 12:00 做好煎蛋" in api.plugin.plan_generator.food.chat_note("p", NOW)
    assert cook(api, meal_event_id=option["id"]) == response
    assert cook(api)["ok"] is False
    assert api.plugin.plan_generator.food.settle(NOW.replace(minute=30)) == 0
    assert stored(api) == before


def test_unlinked_cooking_keeps_the_same_named_meal_separate(api):
    option = schedule_lunch(api)
    assert cook(api)["ok"]
    assert option["id"] not in stored(api).get("stock_receipts", [])
    assert api.plugin.plan_generator.food.settle(NOW.replace(minute=30)) == 1
    assert api.plugin.plan_generator.food.load_inventory().get("鸡蛋", {}).get("quantity", 0) == 0


def test_link_requires_current_persona_and_is_retryable_after_write_failure(api):
    option = schedule_lunch(api)
    before = stored(api)
    assert cook(api, persona="other", meal_event_id=option["id"])["code"] == "meal_unavailable"
    with patch.object(interaction, "_write_json", side_effect=OSError("disk unavailable")):
        assert cook(api, meal_event_id=option["id"])["ok"] is False
    assert stored(api) == before
    assert cook(api, meal_event_id=option["id"])["ok"]


def test_expired_link_can_be_saved_separately_with_the_same_request_id(api):
    option = schedule_lunch(api)
    end = NOW.replace(minute=30)
    assert cook(api, now=end, meal_event_id=option["id"])["code"] == "meal_unavailable"
    assert REQUEST["request_id"] not in stored(api).get("cooking_receipts", {})
    assert stored(api)["stock_receipts"] == [option["id"]]
    result = cook(api, now=end)
    assert result["ok"] and "scheduled_meal" not in result
    assert cook(api, now=end) == result


def test_one_save_contains_deduction_history_and_receipt(api):
    write = interaction._write_json
    with patch.object(interaction, "_write_json", wraps=write) as save:
        result = cook(api)
    assert result["ok"]
    assert save.call_count == 1
    saved = stored(api)
    assert saved["ingredients"][0]["quantity"] == 2
    assert saved["cooking_history"][-1]["used"] == result["consumed"]
    assert saved["cooking_receipts"][REQUEST["request_id"]] == result
    assert not (api.plugin.data_dir / cooking.COOK_HISTORY_FILE).exists()


def test_failed_save_leaves_inventory_and_history_unchanged_then_retry_works(api):
    path = api.plugin.data_dir / kitchen_store.FRIDGE_FILE
    original = path.read_bytes()
    with patch.object(interaction, "_write_json", side_effect=OSError("disk unavailable")):
        assert cook(api)["ok"] is False
    assert path.read_bytes() == original
    assert cooking.history(api.plugin.data_dir) == []
    assert cook(api)["ok"]
    assert stored(api)["ingredients"][0]["quantity"] == 2


def test_process_stops_after_commit_retry_returns_original_without_cooking_again(api):
    class Stopped(BaseException):
        pass

    write = interaction._write_json

    def commit_then_stop(*args):
        write(*args)
        raise Stopped()

    with patch.object(interaction, "_write_json", side_effect=commit_then_stop):
        with pytest.raises(Stopped):
            cook(api)
    reloaded = view_api.LifeViewAPI(api.plugin)
    before = (api.plugin.data_dir / kitchen_store.FRIDGE_FILE).read_bytes()
    result = cook(reloaded)
    assert result == stored(api)["cooking_receipts"][REQUEST["request_id"]]
    assert (api.plugin.data_dir / kitchen_store.FRIDGE_FILE).read_bytes() == before
    assert len(cooking.history(api.plugin.data_dir)) == 1


def test_concurrent_duplicate_requests_commit_once(api):
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: cook(api), range(2)))
    assert results[0] == results[1]
    assert results[0]["ok"]
    assert stored(api)["ingredients"][0]["quantity"] == 2
    assert len(cooking.history(api.plugin.data_dir)) == 1
    before = stored(api)
    assert cook(api, score=10)["ok"] is False
    assert cook(api, dish="另一道菜")["ok"] is False
    assert stored(api) == before


def test_two_different_requests_cannot_both_consume_the_last_egg(api):
    api.plugin.plan_generator.food.save_inventory({"鸡蛋": {"name": "鸡蛋", "quantity": 1, "unit": "份"}}, NOW.date())
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda number: cook(api, request_id=f"cook-different-{number}"), range(2)))
    assert sum(result["ok"] for result in results) == 1
    assert len(cooking.history(api.plugin.data_dir)) == 1
    assert len(stored(api)["cooking_receipts"]) == 1
    assert stored(api)["ingredients"] == []


def test_receipt_survives_history_limit_and_empty_fridge(api):
    food = api.plugin.plan_generator.food
    food.save_inventory({"鸡蛋": {"name": "鸡蛋", "quantity": cooking.MAX_HISTORY + 1, "unit": "份"}}, NOW.date())
    first = cook(api)
    for number in range(2, cooking.MAX_HISTORY + 2):
        assert cook(api, request_id=f"cook-round{number:05}")["ok"]
    assert len(cooking.history(api.plugin.data_dir)) == cooking.MAX_HISTORY
    assert stored(api)["ingredients"] == []
    assert cook(api) == first
    assert cook(api, request_id="cook-another-round")["ok"] is False


def test_old_history_migrates_once_and_is_visible_to_routes_and_memory(api):
    path = api.plugin.data_dir / cooking.COOK_HISTORY_FILE
    legacy = [{"at": "2026-11-17T12:00:00", "dish": "旧菜", "used": [], "eaten_by_ai": False}]
    path.write_text(json.dumps(legacy), encoding="utf-8")
    assert cook(api)["ok"]
    assert path.read_text(encoding="utf-8") == json.dumps(legacy)
    assert [item["dish"] for item in cooking.history(api.plugin.data_dir)] == ["旧菜", "煎蛋"]
    cooking.mark_served(api.plugin, "煎蛋", now=NOW)
    history = api._get_cooking_history(None)["items"]
    assert history[-1]["eaten_by_ai"]
    assert history[-1]["served_at"] == NOW.isoformat(timespec="seconds")
    items = life_memory._store_items(api.plugin.data_dir, "p", "2026-11-18")
    assert any(item["kind"] == "cooked" and "煎蛋" in item["text"] for item in items)
    assert [item["dish"] for item in cooking.history(api.plugin.data_dir)] == ["旧菜", "煎蛋"]


@pytest.mark.parametrize("file,raw", [
    (kitchen_store.FRIDGE_FILE, b"{broken"),
    (kitchen_store.FRIDGE_FILE, b'{"ingredients": [], "cooking_receipts": []}'),
    (cooking.COOK_HISTORY_FILE, b"{broken"),
    (cooking.COOK_HISTORY_FILE, b"{}"),
])
def test_corrupt_existing_data_blocks_cooking_without_replacement(api, file, raw):
    path = api.plugin.data_dir / file
    path.write_bytes(raw)
    fridge = api.plugin.data_dir / kitchen_store.FRIDGE_FILE
    before = fridge.read_bytes()
    try:
        result = cook(api)
    except kitchen_store.KitchenDataError:
        pass
    else:
        assert result["ok"] is False
    assert path.read_bytes() == raw
    assert fridge.read_bytes() == before


def test_scheduled_inventory_save_and_ordinary_consumption_keep_cooking_data(api):
    first = cook(api)
    food = api.plugin.plan_generator.food
    inventory = food.load_inventory()
    inventory["鸡蛋"]["quantity"] += 4
    food.save_inventory(inventory, date(2026, 11, 19))
    usage = api.plugin.interactions.consume_dish({"ingredients": ["鸡蛋"]})
    assert usage["used"]
    assert cook(api) == first
    assert len(cooking.history(api.plugin.data_dir)) == 1
    assert stored(api)["ingredients"][0]["quantity"] == 5


def test_consumption_disabled_still_records_completion_and_receipt(api):
    api.plugin.config = {"interaction_settings": {"consume_ingredients": False}}
    ingredients = stored(api)["ingredients"]
    result = cook(api)
    assert result["ok"] and result["consumed"] == []
    assert stored(api)["ingredients"] == ingredients
    assert len(cooking.history(api.plugin.data_dir)) == 1
    assert cook(api) == result


def test_old_clients_without_request_ids_can_still_cook(api):
    assert cook(api, request_id="")["ok"]
    assert cook(api, request_id="")["ok"]
    assert len(cooking.history(api.plugin.data_dir)) == 2
    assert stored(api)["ingredients"][0]["quantity"] == 1
    assert not stored(api).get("cooking_receipts")


def test_invalid_identifier_never_changes_stock(api):
    before = stored(api)
    assert cook(api, request_id="../../invalid")["ok"] is False
    assert stored(api) == before


def test_custom_recipe_quarter_seasoning_and_record_share_commit(api):
    from astrbot_plugin_simlife_world.core import custom_dish

    api.plugin.plan_generator.food.save_inventory({
        "鸡蛋": {"name": "鸡蛋", "quantity": 3, "unit": "份"},
        "酱油": {"name": "酱油", "quantity": 1, "unit": "瓶", "category": "调味杂货"},
    }, NOW.date())
    custom_dish.save(api.plugin.data_dir, {
        "name": "酱油煎蛋", "ingredients": ["鸡蛋"], "seasonings": ["酱油"], "method": "煎", "custom": True,
    })
    result = cook(api, dish="酱油煎蛋")
    assert result["ok"]
    stock = {entry["name"]: entry["quantity"] for entry in stored(api)["ingredients"]}
    assert stock == {"鸡蛋": 2, "酱油": 0.75}
    record = cooking.history(api.plugin.data_dir)[-1]
    assert record["custom"] and record["seasonings"] == ["酱油"]
    assert record["used"] == result["consumed"]
    assert cook(api, dish="酱油煎蛋") == result
