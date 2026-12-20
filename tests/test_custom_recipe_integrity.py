"""Generated recipes survive concurrent responses and storage failures."""

import asyncio
import json
from datetime import timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from astrbot_plugin_simlife_world.core import cooking, custom_dish, view_api
from tests.test_custom_dish import CATALOG, GOOD, PICK, Fridge


def api_for(root):
    plugin = SimpleNamespace(
        data_dir=root, config={}, timezone=timezone.utc,
        plan_generator=SimpleNamespace(food=Fridge(root)),
        context=SimpleNamespace(get_using_provider=lambda: object()),
    )
    return view_api.LifeViewAPI(plugin)


def recipe(root):
    selection, _ = custom_dish.check(Fridge(root), PICK)
    return custom_dish.parse(GOOD, selection, CATALOG["cuisines"], set())


def test_concurrent_generation_preserves_both_recipes_and_returns_saved_names(tmp_path):
    existing = recipe(tmp_path)
    custom_dish.save(tmp_path, existing)
    original_pick = {**PICK, "ingredients": list(PICK["ingredients"])}
    tofu_pick = {**PICK, "ingredients": ["豆腐"]}

    async def run():
        both_started = asyncio.Event()
        calls = 0

        async def generate(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                both_started.set()
            await asyncio.wait_for(both_started.wait(), timeout=2)
            return SimpleNamespace(completion_text=GOOD)

        with patch.object(view_api.model_usage, "text_chat", side_effect=generate):
            return await asyncio.gather(
                api_for(tmp_path)._cooking_custom(original_pick),
                api_for(tmp_path)._cooking_custom(tofu_pick),
            )

    results = asyncio.run(run())
    assert all(result["ok"] for result in results)
    assert {result["dish"]["name"] for result in results} == {
        "豆瓣酱炒番茄蛋（自制）", "豆瓣酱炒番茄蛋（自制3）",
    }
    saved = {dish["name"]: dish for dish in custom_dish.saved(tmp_path)}
    assert len(saved) == 3
    assert saved[existing["name"]]["ingredients"] == original_pick["ingredients"]
    for result, picked in zip(results, (original_pick, tofu_pick)):
        assert result["dish"] == saved[result["dish"]["name"]]
        assert result["dish"]["ingredients"] == picked["ingredients"]


def test_catalog_names_are_reserved_during_commit(tmp_path):
    dish = {**recipe(tmp_path), "name": "番茄炒蛋"}
    stored = custom_dish.save(tmp_path, dish, unique=True, reserved_names={"番茄炒蛋"})
    assert stored["name"] == "番茄炒蛋（自制）"
    assert dish["name"] == "番茄炒蛋"


@pytest.mark.parametrize("raw", [b"{broken", b"\xff", b"{}", b"[null]", b'[{"name": ""}]'])
def test_corrupt_recipes_are_never_replaced_or_silently_hidden(tmp_path, raw):
    path = tmp_path / custom_dish.FILE
    dish = recipe(tmp_path)
    path.write_bytes(raw)
    operations = [
        lambda: custom_dish.saved(tmp_path),
        lambda: cooking.makeable_dishes(Fridge(tmp_path)),
        lambda: custom_dish.save(tmp_path, dish),
        lambda: custom_dish.save(tmp_path, dish, unique=True),
        lambda: custom_dish.remove(tmp_path, dish["name"]),
    ]
    with patch.object(custom_dish, "atomic_write_json") as write:
        for operation in operations:
            with pytest.raises(cooking.RecipeDataError):
                operation()
        write.assert_not_called()
    assert path.read_bytes() == raw


def test_failed_read_or_write_preserves_saved_recipes(tmp_path):
    custom_dish.save(tmp_path, recipe(tmp_path))
    path = tmp_path / custom_dish.FILE
    original = path.read_bytes()
    with patch.object(type(path), "read_text", side_effect=PermissionError("private file")):
        with pytest.raises(cooking.RecipeDataError):
            custom_dish.save(tmp_path, {"name": "新菜"}, unique=True)
    with patch.object(custom_dish, "atomic_write_json", side_effect=OSError("disk error")):
        with pytest.raises(OSError):
            custom_dish.save(tmp_path, {"name": "新菜"}, unique=True)
    assert path.read_bytes() == original


def test_corrupt_storage_stops_generation_before_model_call_and_reports_failure(tmp_path):
    path = tmp_path / custom_dish.FILE
    path.write_bytes(b"{broken")
    request = SimpleNamespace(method="POST", query={}, body=AsyncMock(return_value=json.dumps(PICK).encode()))
    with patch.object(view_api, "request", request), patch.object(view_api.model_usage, "text_chat") as generate:
        result = asyncio.run(api_for(tmp_path).handle("cooking/custom"))
        generate.assert_not_called()
    assert result["ok"] is False
    assert "自制菜谱读取失败" in result["error"]
    assert str(tmp_path) not in result["error"]
    assert path.read_bytes() == b"{broken"


def test_storage_corrupted_while_generating_never_reports_success(tmp_path):
    custom_dish.save(tmp_path, recipe(tmp_path))
    path = tmp_path / custom_dish.FILE

    async def generate(*args, **kwargs):
        path.write_bytes(b"{interrupted")
        return SimpleNamespace(completion_text=GOOD)

    request = SimpleNamespace(method="POST", query={}, body=AsyncMock(return_value=json.dumps(PICK).encode()))
    with patch.object(view_api, "request", request), patch.object(view_api.model_usage, "text_chat", side_effect=generate):
        result = asyncio.run(api_for(tmp_path).handle("cooking/custom"))
    assert result["ok"] is False
    assert "自制菜谱读取失败" in result["error"]
    assert "dish" not in result
    assert path.read_bytes() == b"{interrupted"
