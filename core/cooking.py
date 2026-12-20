"""玩家下厨：用当前冰箱库存匹配可做的料理、评分并消耗食材。

观察窗的「由我下厨」按钮走这里：列出食材齐全的菜 -> 前端小游戏 ->
按分数评定味道 -> 把做好的菜写入记录 -> 点击菜呼叫角色来吃饭。
"""

from __future__ import annotations

import logging
import json
import math
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any
from .jsonio import atomic_write_json, synchronized
from . import kitchen_store
from .food import CONDIMENT_CATEGORY, DISTINCT_INGREDIENTS, INGREDIENT_ALIASES, FoodSystem

logger = logging.getLogger("astrbot")

COOK_HISTORY_FILE = kitchen_store.HISTORY_FILE
CUSTOM_DISHES_FILE = "custom_dishes.json"  # 自制菜品存下的菜谱，见 custom_dish.py
SEASONING_PORTION = 0.25  # 一道菜只用掉一份调料的四分之一
MAX_HISTORY = kitchen_store.MAX_HISTORY
KITCHEN_TABLE_ID = "dining_table"


class RecipeDataError(OSError):
    """Saved recipes are unavailable; do not silently replace them with defaults."""


def read_custom_dishes(data_dir: Path | None) -> list[dict[str, Any]]:
    if data_dir is None:
        return []
    try:
        payload = json.loads((Path(data_dir) / CUSTOM_DISHES_FILE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RecipeDataError("自制菜谱读取失败，操作已停止，请检查数据文件或恢复备份") from exc
    if not isinstance(payload, list) or any(
        not isinstance(item, dict) or not isinstance(item.get("name"), str) or not item["name"].strip()
        for item in payload
    ):
        raise RecipeDataError("自制菜谱结构异常，操作已停止，请检查数据文件或恢复备份")
    return payload


def _read_json(path: Path, fallback: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return fallback


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(path, payload)


def _normalize(name: Any) -> str:
    return re.sub(r"[\s\W_]+", "", str(name or ""))


def _clean(value: Any, limit: int = 80) -> str:
    return str(value or "").strip()[:limit]


def _inventory_by_name(food: Any, *, strict: bool = False) -> dict[str, dict[str, Any]]:
    """返回库存里数量足够的食材，按规范化名称建索引。"""
    try:
        inventory = food.load_inventory(strict=True) if strict and isinstance(food, FoodSystem) else food.load_inventory()
    except Exception:
        if strict:
            raise
        logger.debug("[模拟人生] _inventory_by_name 出错，已忽略", exc_info=True)
        return {}
    result: dict[str, dict[str, Any]] = {}
    for name, item in (inventory or {}).items():
        if not isinstance(item, dict):
            continue
        try:
            quantity = float(item.get("quantity") or 0)
        except (TypeError, ValueError):
            quantity = 0.0
        if not math.isfinite(quantity) or quantity <= 0.05:
            continue
        key = _normalize(item.get("name") or name)
        if key:
            result[key] = item
    return result


def _match_ingredient(inventory: dict[str, dict[str, Any]], name: str) -> str:
    """在库存里找食材，返回库存里的正式名称；找不到返回空串。"""
    target = _normalize(name)
    if not target:
        return ""
    for key, item in inventory.items():
        if _normalize(item.get("name") or key) == target:
            return str(item.get("name") or key)
    # 与菜单规划一致：肉末可用猪肉、鸡肉可用鸡腿等（见 food.INGREDIENT_ALIASES）
    for alias in INGREDIENT_ALIASES.get(_clean(name, 20), ()):
        key = _normalize(alias)
        if key in inventory:
            return str(inventory[key].get("name") or key)
    for key, item in inventory.items():
        stored = _normalize(item.get("name") or key)
        if not stored:
            continue
        if frozenset((target, stored)) in DISTINCT_INGREDIENTS:
            continue
        if len(stored) >= 2 and len(target) >= 2 and (
            stored in target or target in stored
        ):
            return str(item.get("name") or key)
    return ""


def _is_condiment(item: Any) -> bool:
    return isinstance(item, dict) and str(item.get("category") or "").strip() == CONDIMENT_CATEGORY


def _condiments(inventory: dict, resolved: list[str]) -> list[str]:
    """菜谱食材里属于调味杂货的库存名（醋、酱油等每次只用四分之一份）。"""
    return list(dict.fromkeys(
        name for name in resolved if name and _is_condiment(inventory.get(_normalize(name)))
    ))


def _missing_stock(
    inventory: dict, resolved: list[str], *,
    seasonings: list[str] | None = None, reserve: bool,
) -> list[int]:
    """Check each use in order if two recipe entries resolve to the same stock."""
    if not reserve or len(set(resolved)) == len(resolved):
        return [index for index, name in enumerate(resolved) if not name]
    remaining = {}
    missing = []
    for index, name in enumerate(resolved):
        if not name:
            missing.append(index)
            continue
        item = inventory[_normalize(name)]
        quantity = remaining.get(name, float(item["quantity"]))
        if quantity <= 0.05:
            missing.append(index)
            continue
        share = SEASONING_PORTION if (seasonings and name in seasonings) or _is_condiment(item) else 1.0
        used = kitchen_store.use_amount(quantity, str(item.get("unit") or "").strip(), share)
        remaining[name] = round(quantity - used, 2)
    return missing


def makeable_dishes(food: Any, limit: int | None = None, *, reserve: bool = True) -> list[dict[str, Any]]:
    """列出食材齐全的菜；默认完整返回，避免筛选时遗漏后面的菜系。"""
    try:
        catalog = food.load_catalog()
    except Exception:
        logger.debug("[模拟人生] makeable_dishes 出错，已忽略", exc_info=True)
        catalog = {}
    inventory = _inventory_by_name(food)
    if not inventory:
        return []
    result, _ = _dish_availability(food, catalog, inventory, reserve=reserve)
    return result if limit is None else result[: max(0, int(limit))]


def cooking_menu(food: Any, *, reserve: bool = True) -> dict[str, Any]:
    """List stocked and missing recipes from one fridge snapshot."""
    catalog = food.load_catalog()
    dishes, unavailable = _dish_availability(food, catalog, _inventory_by_name(food, strict=True), reserve=reserve)
    cuisines = list(dict.fromkeys(
        name.strip() for name in catalog.get("cuisines", [])
        if isinstance(name, str) and name.strip()
    ))
    for dish in dishes + unavailable:
        if dish["cuisine"] not in cuisines:
            cuisines.append(dish["cuisine"])
    return {"dishes": dishes, "unavailable": unavailable, "count": len(dishes), "cuisines": cuisines}


def _search_text(value: str) -> str:
    return unicodedata.normalize("NFKC", str(value or "")).strip().casefold()


def _recipe_line(dish: dict, *, missing: bool, detail: bool = False) -> str:
    title = dish["name"]
    labels = [dish.get("cuisine") or "家常菜", *(dish.get("meals") or [])]
    text = title + "（" + " · ".join(labels) + "）"
    if missing:
        ingredients = "、".join(dish.get("missing_ingredients") or [])
        seasonings = "、".join(dish.get("missing_seasonings") or [])
        gaps = [label + values for label, values in (("缺食材：", ingredients), ("缺调料：", seasonings)) if values]
        return text + " · " + "；".join(gaps)
    if not detail:
        return text
    parts = [text + "现在可以制作"]
    ingredients = "、".join(dish.get("ingredients") or [])
    seasonings = "、".join(dish.get("seasonings") or [])
    if ingredients:
        parts.append("食材：" + ingredients)
    if seasonings:
        parts.append("调料：" + seasonings)
    if dish.get("method"):
        parts.append("做法：" + dish["method"])
    return "\n".join(parts)


def cookbook_reply(food: Any, query: str, now: datetime, *, reserve: bool = True) -> str:
    """Look up today's availability using the same stock checks as the cooking panel."""
    food.settle(now)
    menu = cooking_menu(food, reserve=reserve)
    query_text = _search_text(query)
    terms = [term for term in re.split(r"[\s,、;]+", query_text) if term]

    def matches(dish):
        names = [dish["name"], dish.get("cuisine") or "家常菜"]
        for key in ("meals", "ingredients", "seasonings", "resolved_ingredients", "resolved_seasonings",
                    "missing_ingredients", "missing_seasonings"):
            names.extend(dish.get(key) or [])
        text = _search_text("\n".join(names))
        return all(term in text for term in terms)

    for state, missing in (("dishes", False), ("unavailable", True)):
        exact = next((dish for dish in menu[state] if _search_text(dish["name"]) == query_text), None)
        if exact:
            return _recipe_line(exact, missing=missing, detail=True)

    ready = [dish for dish in menu["dishes"] if not terms or matches(dish)]
    blocked = [dish for dish in menu["unavailable"] if not terms or matches(dish)]
    if not ready and not blocked:
        return "没有找到匹配的菜谱。可以试试菜名、食材或菜系。"
    lines = [f"按当前冰箱库存，可制作 {len(ready)} 道，缺料 {len(blocked)} 道。"]
    if ready:
        lines.append("可制作")
        lines.extend("- " + _recipe_line(dish, missing=False) for dish in ready[:6])
    if blocked and (terms or not ready):
        lines.append("缺料")
        lines.extend("- " + _recipe_line(dish, missing=True) for dish in blocked[:4])
    if len(ready) > 6 or len(blocked) > 4:
        lines.append("可用更具体的菜名、食材或菜系缩小范围。")
    return "\n".join(lines)


def shopping_requests_enabled(settings: dict) -> bool:
    return bool(settings.get("enable", True) and settings.get("restock_from_shopping", True))


@synchronized
def change_recipe_shopping(
    food: Any, persona: str, now: datetime, *,
    dish: str = "", remove: str = "", allow_add: bool = True, reserve: bool = True,
) -> dict[str, Any]:
    """Apply a specific recipe or ingredient change for both chat and panel."""
    if not persona or bool(dish) == bool(remove):
        return {"ok": False, "error": "请选择一道缺料菜谱或一个要移除的食材"}
    if dish and not allow_add:
        return {"ok": False, "error": "日程采购已关闭"}
    food.settle(now)
    before = food.shopping_requests(persona)
    if remove:
        after = food.change_shopping_requests(persona, now, remove=remove)
        return {"ok": True, "shopping_requests": after, "removed": [name for name in before if name not in after]}
    menu = cooking_menu(food, reserve=reserve)
    wanted = _search_text(dish)
    if any(_search_text(entry["name"]) == wanted for entry in menu["dishes"]):
        return {"ok": True, "shopping_requests": before, "ready": True}
    recipe = next((entry for entry in menu["unavailable"] if _search_text(entry["name"]) == wanted), None)
    if recipe is None:
        return {"ok": False, "error": "没有找到同名菜谱，请核对完整菜名"}
    names = recipe["missing_ingredients"] + recipe.get("missing_seasonings", [])
    after = food.change_shopping_requests(persona, now, add=names)
    return {"ok": True, "shopping_requests": after, "added": [name for name in after if name not in before]}


def _dish_availability(food: Any, catalog: dict, inventory: dict, *, reserve: bool) -> tuple[list[dict], list[dict]]:
    meals = catalog.get("meals") if isinstance(catalog, dict) else {}
    if not isinstance(meals, dict):
        meals = {}
    dishes: dict[str, dict[str, Any]] = {}
    blocked: dict[tuple, dict[str, Any]] = {}
    for meal_name, meal_dishes in meals.items():
        if not isinstance(meal_dishes, list):
            continue
        for raw in meal_dishes:
            if not isinstance(raw, dict):
                continue
            name = _clean(raw.get("name"), 40)
            if not name:
                continue
            ingredients = [
                _clean(item, 20)
                for item in raw.get("ingredients") or []
                if _clean(item, 20)
            ]
            if not ingredients:
                continue
            resolved = [_match_ingredient(inventory, item) for item in ingredients]
            missing = [ingredients[index] for index in _missing_stock(inventory, resolved, reserve=reserve)]
            cuisine = _clean(raw.get("cuisine"), 20) or "家常菜"
            recipe = {
                "name": name,
                "ingredients": ingredients,
                "method": _clean(raw.get("method"), 40),
                "cuisine": cuisine,
                "meals": [],
            }
            if missing:
                recipe["missing_ingredients"] = missing
                entry = blocked.setdefault((name, cuisine, tuple(ingredients)), recipe)
            else:
                recipe["resolved_ingredients"] = resolved
                condiments = _condiments(inventory, resolved)
                if condiments:
                    recipe["resolved_condiments"] = condiments
                entry = dishes.setdefault(name, recipe)
            meal_text = _clean(meal_name, 10)
            if meal_text and meal_text not in entry["meals"]:
                entry["meals"].append(meal_text)
    result = list(dishes.values())
    result.sort(
        key=lambda item: (
            -len(item.get("ingredients") or []),
            -len(item.get("meals") or []),
            str(item.get("name") or ""),
        )
    )
    custom, blocked_custom = _custom_availability(food, inventory, set(dishes), reserve=reserve)
    unavailable = blocked_custom + list(blocked.values())
    unavailable.sort(key=lambda dish: (
        len(dish.get("missing_ingredients", [])) + len(dish.get("missing_seasonings", [])),
        dish["name"],
    ))
    return custom + result, unavailable


def _custom_availability(
    food: Any, inventory: dict[str, dict[str, Any]], taken: set[str], *, reserve: bool,
) -> tuple[list[dict], list[dict]]:
    data_dir = getattr(food, "data_dir", None)
    if data_dir is None:
        return [], []
    payload = read_custom_dishes(data_dir)
    found: list[dict[str, Any]] = []
    blocked: list[dict[str, Any]] = []
    for raw in reversed(payload if isinstance(payload, list) else []):
        if not isinstance(raw, dict):
            continue
        name = _clean(raw.get("name"), 40)
        ingredients = [_clean(item, 20) for item in raw.get("ingredients") or [] if _clean(item, 20)]
        seasonings = [_clean(item, 20) for item in raw.get("seasonings") or [] if _clean(item, 20)]
        if not name or not ingredients or name in taken:
            continue
        resolved = [_match_ingredient(inventory, item) for item in ingredients]
        resolved_seasonings = [_match_ingredient(inventory, item) for item in seasonings]
        missing_stock = _missing_stock(
            inventory, resolved + resolved_seasonings,
            seasonings=resolved_seasonings, reserve=reserve,
        )
        missing = [ingredients[index] for index in missing_stock if index < len(ingredients)]
        missing_seasonings = [seasonings[index - len(ingredients)] for index in missing_stock if index >= len(ingredients)]
        meals = [meal for meal in raw.get("meals") or [] if isinstance(meal, str)]
        recipe = {
            "name": name,
            "ingredients": ingredients,
            "seasonings": seasonings,
            "method": _clean(raw.get("method"), 40),
            "cuisine": _clean(raw.get("cuisine"), 20) or "自制",
            "meals": meals or ["午餐", "晚餐"],
            "description": _clean(raw.get("description"), 80),
            "steps": [_clean(step, 80) for step in raw.get("steps") or [] if _clean(step, 80)][:6],
            "custom": True,
        }
        if missing or missing_seasonings:
            blocked.append({**recipe, "missing_ingredients": missing, "missing_seasonings": missing_seasonings})
        else:
            condiments = [name for name in _condiments(inventory, resolved) if name not in resolved_seasonings]
            found.append({
                **recipe, "resolved_ingredients": resolved, "resolved_seasonings": resolved_seasonings,
                **({"resolved_condiments": condiments} if condiments else {}),
            })
            taken.add(name)
    return found, blocked


def rate_taste(score: Any, ingredient_count: int = 0) -> dict[str, Any]:
    """按小游戏分数评定味道（后端统一，前端只展示）。"""
    try:
        value = max(0, min(100, int(round(float(score)))))
    except (TypeError, ValueError, OverflowError):
        value = 0
    if value >= 92:
        grade, label, comment = (
            "S",
            "封神之作",
            "火候、咸淡和卖相都在线，她嘴上挑刺，筷子倒很诚实。",
        )
    elif value >= 80:
        grade, label, comment = (
            "A",
            "意外好吃",
            "本来没抱多大希望，结果一口下去挺像回事。",
        )
    elif value >= 65:
        grade, label, comment = (
            "B",
            "像样的一餐",
            "不惊艳，但热乎、能吃饱，配一句毒舌刚好。",
        )
    elif value >= 45:
        grade, label, comment = (
            "C",
            "勉强能咽",
            "味道有点飘，胜在没把厨房点着。",
        )
    elif value >= 25:
        grade, label, comment = (
            "D",
            "有点糊",
            "边缘焦了，中间还生着，属于勇气可嘉型料理。",
        )
    else:
        grade, label, comment = (
            "E",
            "黑暗料理",
            "建议端上桌之前先给厨房和自己道个歉。",
        )
    if ingredient_count >= 5 and value >= 80:
        comment += " 食材给得够实在。"
    return {
        "score": value,
        "grade": grade,
        "label": label,
        "comment": comment,
    }


def consume_ingredients(
    plugin: Any, dish: dict[str, Any], *, cooking_record: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """复用即时互动的食材扣减逻辑，扣掉这道菜用到的库存。"""
    service = getattr(plugin, "interactions", None)
    settings = {}
    try:
        settings = plugin.config.get("interaction_settings", {}) or {}
    except Exception:
        logger.debug("[模拟人生] consume_ingredients 出错，已忽略", exc_info=True)
        settings = {}
    if service is None:
        return {"used": [], "missing": list(dish.get("ingredients") or [])}
    try:
        names = list(dish.get("resolved_ingredients") or dish.get("ingredients") or [])
        seasonings = list(dish.get("resolved_seasonings") or [])
        # 菜谱食材里的调味杂货（醋、芝麻酱等）同样只扣四分之一份
        condiments = list(dish.get("resolved_condiments") or [])
        return service.consume_dish(
            {"name": dish.get("name"), "ingredients": names + seasonings},
            settings,
            require_all=True,
            exact_names=bool(dish.get("resolved_ingredients")),
            # 酱油、豆瓣酱这类调料只用一点，不会一道菜用掉一整瓶
            portions={name: SEASONING_PORTION for name in seasonings + condiments},
            **({"cooking_record": cooking_record} if cooking_record is not None else {}),
        )
    except Exception:
        logger.debug("[模拟人生] consume_ingredients 出错，已忽略", exc_info=True)
        return {"used": [], "missing": list(dish.get("ingredients") or [])}


def _cook_record(
    dish: dict[str, Any],
    taste: dict[str, Any],
    usage: dict[str, Any],
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Build the history entry before committing any stock change."""
    moment = now or datetime.now()
    record = {
        "at": moment.isoformat(timespec="seconds"),
        "dish": _clean(dish.get("name"), 40),
        "ingredients": list(dish.get("ingredients") or []),
        "seasonings": list(dish.get("seasonings") or []),
        "custom": bool(dish.get("custom")),
        "method": _clean(dish.get("method"), 40),
        "cuisine": _clean(dish.get("cuisine"), 20) or "家常菜",
        "score": int(taste.get("score") or 0),
        "grade": str(taste.get("grade") or ""),
        "label": str(taste.get("label") or ""),
        "used": usage.get("used") or [],
        "missing": usage.get("missing") or [],
        "eaten_by_ai": False,
    }
    return record


def history(data_dir: Path) -> list[dict[str, Any]]:
    return kitchen_store.history(data_dir)


def previous_result(data_dir: Path, request_id: str) -> dict[str, Any] | None:
    if not request_id:
        return None
    return kitchen_store.load_fridge(data_dir).get("cooking_receipts", {}).get(request_id)


def find_cook(data_dir: Path, dish_name: str, *, request_id: str = "", cooked_at: str = "") -> dict[str, Any] | None:
    return next((entry for entry in reversed(history(data_dir))
                 if entry.get("dish") == _clean(dish_name, 40)
                 and (not request_id or entry.get("request_id") == request_id)
                 and (not cooked_at or entry.get("at") == cooked_at)), None)


@synchronized
def mark_invitation_answered(
    data_dir: Path, invitation: dict[str, Any], interaction_id: str, *, now: datetime | None = None, persona: str = "",
) -> bool:
    """A persisted reply acknowledges an invitation; it does not prove she ate."""
    fridge = kitchen_store.load_fridge(data_dir)
    records = kitchen_store.history_from(data_dir, fridge)
    for item in reversed(records):
        if (item.get("dish") != invitation.get("dish")
                or (invitation.get("request_id") and item.get("request_id") != invitation["request_id"])
                or (invitation.get("cooked_at") and item.get("at") != invitation["cooked_at"])):
            continue
        if item.get("invitation_response_id") == interaction_id:
            return True
        item["invitation_response_id"] = interaction_id
        item["invitation_persona"] = persona
        item["invitation_answered_at"] = (now or datetime.now()).isoformat(timespec="seconds")
        if "cooking_history" in fridge:
            fridge["cooking_history"] = records[-MAX_HISTORY:]
            _write_json(Path(data_dir) / kitchen_store.FRIDGE_FILE, fridge)
        else:
            _write_json(Path(data_dir) / COOK_HISTORY_FILE, records[-MAX_HISTORY:])
        return True
    return False


@synchronized
def finish_cook(
    plugin: Any, dish: dict[str, Any], taste: dict[str, Any], *,
    now: datetime | None = None, request_id: str = "", scheduled_meal: dict | None = None,
) -> dict[str, Any]:
    """Commit deduction, history and retry receipt in a single fridge replacement."""
    record = _cook_record(dish, taste, {"used": [], "missing": []}, now=now)
    result = {"ok": True, "dish": dish, "taste": taste, "consumed": [], "missing": []}
    if scheduled_meal:
        result["scheduled_meal"] = record["scheduled_meal"] = scheduled_meal
    record.update({"request_id": request_id, "result": result})
    usage = consume_ingredients(plugin, dish, cooking_record=record)
    if usage.get("missing"):
        return {"ok": False, "error": "做饭未完成，食材或记录无法保存，请刷新冰箱后重试。", "missing": usage["missing"]}
    return {**result, "consumed": usage.get("used") or [], "missing": []}


@synchronized
def record_cook(
    plugin: Any, dish: dict[str, Any], taste: dict[str, Any], usage: dict[str, Any], *, now: datetime | None = None,
) -> dict[str, Any]:
    """Legacy record-only entry; keep new fridge-backed history when already present."""
    record = _cook_record(dish, taste, usage, now=now)
    data_dir = getattr(plugin, "data_dir", None)
    if data_dir is None:
        return record
    payload = kitchen_store.load_fridge(data_dir)
    records = [*kitchen_store.history_from(data_dir, payload), record][-MAX_HISTORY:]
    if "cooking_history" in payload:
        payload["cooking_history"] = records
        _write_json(Path(data_dir) / kitchen_store.FRIDGE_FILE, payload)
    else:
        _write_json(Path(data_dir) / COOK_HISTORY_FILE, records)
    return record


@synchronized
def mark_served(plugin: Any, dish_name: str, *, now: datetime | None = None) -> None:
    """标记最近一次同菜名记录已被端给角色（供后续查询/调试）。"""
    data_dir = getattr(plugin, "data_dir", None)
    if data_dir is None:
        return
    fridge = kitchen_store.load_fridge(data_dir)
    payload = kitchen_store.history_from(data_dir, fridge)
    target = _clean(dish_name, 40)
    for item in reversed(payload):
        if not isinstance(item, dict) or item.get("dish") != target:
            continue
        item["eaten_by_ai"] = True
        item["served_at"] = (now or datetime.now()).isoformat(timespec="seconds")
        break
    if "cooking_history" in fridge:
        fridge["cooking_history"] = payload[-MAX_HISTORY:]
        _write_json(Path(data_dir) / kitchen_store.FRIDGE_FILE, fridge)
    else:
        _write_json(Path(data_dir) / COOK_HISTORY_FILE, payload[-MAX_HISTORY:])


def serve_interaction_payload(
    dish_name: str, taste_label: str, *, persona: str = ""
) -> dict[str, Any]:
    """构造点击菜品后发给角色的即时互动 payload。"""
    label = _clean(taste_label, 20) or "还行"
    text = f"我下厨做了{_clean(dish_name, 40)}（{label}），来吃饭吧。"
    return {
        "kind": "chat",
        "item_id": KITCHEN_TABLE_ID,
        "action": "吃饭",
        "text": text[:200],
        "persona": persona,
    }
