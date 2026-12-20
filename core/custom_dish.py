"""自制菜品：挑食材、调料和烹饪方式，让 AI 当场想出一道菜，存成菜谱，再像别的菜一样下厨。

只让模型写菜名、卖点、步骤、菜系和适合的餐次；用哪些食材、调料、怎么做是玩家选的，
服务端按冰箱库存逐样核对，模型改不了。做出来的菜存进 ``custom_dishes.json``，
之后和目录里的菜一起出现在「由我下厨」里（食材够就能再做）。
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

from . import cooking
from .food import CONDIMENT_CATEGORY
from .jsonio import atomic_write_json, synchronized
from .utils import extract_json_object

logger = logging.getLogger("astrbot")

FILE = cooking.CUSTOM_DISHES_FILE
MAX_SAVED = 30
MAX_INGREDIENTS = 8
MAX_SEASONINGS = 4
METHODS = ("炒", "煮", "煎", "炸", "蒸", "烤", "炖", "焖", "烧", "爆", "拌", "焯", "熬")
MEALS = ("早餐", "午餐", "晚餐", "加餐")
DEFAULT_MEALS = ["午餐", "晚餐"]
CUSTOM_CUISINE = "自制"
SEASONING_PORTION = cooking.SEASONING_PORTION
NOTE_LIMIT = 40

SYSTEM_PROMPT = "你是一位爱琢磨家常菜的厨师，只输出一个 JSON 对象，不要多余文字。"

PROMPT_TEMPLATE = """用下面这些东西，想一道真的能做出来的菜：
- 食材（必须全部用上，不能再加别的食材）：{ingredients}
- 调料（只能用这些，再加盐、水、油这三样基础的）：{seasonings}
- 烹饪方式：{method}
{note}
输出 JSON：
{{
  "name": "菜名，2 到 12 个字，像真的菜名（例如「豆瓣酱炒番茄蛋」），不要带引号和标点",
  "description": "一句话说这道菜的味道和特点，30 字以内",
  "steps": ["步骤 1", "步骤 2", "步骤 3"],
  "cuisine": "从这几个里选一个：{cuisines}",
  "meals": ["适合的餐次，从 早餐 午餐 晚餐 加餐 里选一到三个"]
}}
要求：steps 写 3 到 5 步，每步一句、40 字以内，按「{method}」来写，用到的每样食材和调料都要出现；
这几样搭在一起实在不合理时，也要给出一道能吃的做法，不要拒绝，不要写警告。"""


def _clean(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def pantry(food: Any) -> dict[str, Any]:
    """What can be picked: fridge ingredients, seasonings (``调味杂货``) and the methods."""
    ingredients: list[dict[str, Any]] = []
    seasonings: list[dict[str, Any]] = []
    for item in cooking._inventory_by_name(food).values():
        entry = {
            "name": _clean(item.get("name"), 16),
            "quantity": item.get("quantity"),
            "unit": _clean(item.get("unit"), 4),
            "category": _clean(item.get("category"), 8),
        }
        if not entry["name"]:
            continue
        (seasonings if entry["category"] == CONDIMENT_CATEGORY else ingredients).append(entry)
    return {"ingredients": ingredients, "seasonings": seasonings, "methods": list(METHODS)}


def check(food: Any, payload: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """``(selection, "")`` for a valid pick, ``(None, reason)`` otherwise; names become the fridge's own."""
    inventory = cooking._inventory_by_name(food)

    def resolve(names: Any, *, seasoning: bool, limit: int, label: str) -> tuple[list[str], str]:
        found: list[str] = []
        for raw in names if isinstance(names, list) else []:
            name = _clean(raw, 16)
            if not name:
                continue
            canonical = cooking._match_ingredient(inventory, name)
            if not canonical:
                return [], f"「{name}」冰箱里没有了，刷新一下再选"
            item = inventory.get(cooking._normalize(canonical)) or {}
            if (item.get("category") == CONDIMENT_CATEGORY) != seasoning:
                return [], f"「{canonical}」放错了地方：{label}只能选{'调料' if seasoning else '食材'}"
            if canonical not in found:
                found.append(canonical)
        if len(found) > limit:
            return [], f"{label}最多选 {limit} 样"
        return found, ""

    ingredients, problem = resolve(payload.get("ingredients"), seasoning=False, limit=MAX_INGREDIENTS, label="食材")
    if problem:
        return None, problem
    if not ingredients:
        return None, "至少选一样食材"
    seasonings, problem = resolve(payload.get("seasonings"), seasoning=True, limit=MAX_SEASONINGS, label="调料")
    if problem:
        return None, problem
    method = _clean(payload.get("method"), 4)
    if method not in METHODS:
        return None, "先选一个烹饪方式"
    return {
        "ingredients": ingredients,
        "seasonings": seasonings,
        "method": method,
        "note": _clean(payload.get("note"), NOTE_LIMIT),
    }, ""


def prompt(selection: dict[str, Any], cuisines: list[str], *, retry: str = "") -> str:
    note = f"- 玩家的想法：{selection['note']}\n" if selection.get("note") else ""
    text = PROMPT_TEMPLATE.format(
        ingredients="、".join(selection["ingredients"]),
        seasonings="、".join(selection["seasonings"]) or "没有选，只用盐、水、油",
        method=selection["method"],
        note=note,
        cuisines=" ".join(cuisines or [CUSTOM_CUISINE]),
    )
    return text + (f"\n\n上次的输出不能用（{retry}），这次只输出那个 JSON 对象。" if retry else "")


def parse(raw: str, selection: dict[str, Any], cuisines: list[str], taken: set[str]) -> dict[str, Any]:
    """The dish from the model's answer; raises ``ValueError`` naming what is wrong."""
    data = extract_json_object(raw)
    if not isinstance(data, dict):
        raise ValueError("没有返回 JSON")
    name = re.sub(r"[「」『』\"'“”‘’《》\[\]（）()，,。.！!？?：:；;\s]", "", _clean(data.get("name"), 30))
    if not 2 <= len(name) <= 16:
        raise ValueError("菜名不合适")
    steps = [
        re.sub(r"^\s*(?:第?\d+[.、)步]|[-*•])\s*", "", _clean(step, 60))
        for step in (data.get("steps") if isinstance(data.get("steps"), list) else [])
    ]
    steps = [step for step in steps if step][:6]
    if len(steps) < 2:
        raise ValueError("步骤太少")
    cuisine = _clean(data.get("cuisine"), 8)
    if cuisine not in cuisines:
        cuisine = CUSTOM_CUISINE
    meals = [meal for meal in (data.get("meals") if isinstance(data.get("meals"), list) else []) if meal in MEALS]
    # a name the catalog or an earlier custom dish already has would hide that dish in the list
    final = _unique_name(name, taken)
    return {
        "name": final,
        "ingredients": list(selection["ingredients"]),
        "resolved_ingredients": list(selection["ingredients"]),
        "seasonings": list(selection["seasonings"]),
        "resolved_seasonings": list(selection["seasonings"]),
        "method": selection["method"],
        "cuisine": cuisine,
        "meals": list(dict.fromkeys(meals))[:3] or list(DEFAULT_MEALS),
        "description": _clean(data.get("description"), 60),
        "steps": steps,
        "custom": True,
    }


def _unique_name(name: str, taken: set[str]) -> str:
    final, number = name, 2
    while final in taken:
        final = f"{name}（自制）" if number == 2 else f"{name}（自制{number}）"
        number += 1
    return final


def _read(data_dir: Path | None) -> list[dict[str, Any]]:
    return cooking.read_custom_dishes(data_dir)


def saved(data_dir: Path | None) -> list[dict[str, Any]]:
    """The custom recipes, newest first."""
    return list(reversed(_read(data_dir)))


@synchronized
def save(
    data_dir: Path | None, dish: dict[str, Any], *, created_at: str = "",
    unique: bool = False, reserved_names: set[str] | None = None,
) -> dict[str, Any]:
    """Save under the state lock; generated recipes reserve a fresh name at commit time."""
    if data_dir is None:
        raise ValueError("没有可用的菜谱保存目录")
    recipes = _read(data_dir)
    stored = {**dish, "created_at": created_at}
    if unique:
        stored["name"] = _unique_name(dish["name"], (reserved_names or set()) | {item["name"] for item in recipes})
    recipes = [item for item in recipes if item.get("name") != stored.get("name")]
    recipes.append(stored)
    atomic_write_json(Path(data_dir) / FILE, recipes[-MAX_SAVED:])
    return stored


@synchronized
def remove(data_dir: Path | None, name: str) -> bool:
    recipes = _read(data_dir)
    kept = [item for item in recipes if item.get("name") != name]
    if data_dir is None or len(kept) == len(recipes):
        return False
    atomic_write_json(Path(data_dir) / FILE, kept)
    return True


def taken_names(food: Any, data_dir: Path | None) -> set[str]:
    """Dish names already in use: the catalog's and the saved custom ones."""
    names = {item["name"] for item in _read(data_dir)}
    catalog = food.load_catalog()
    for dishes in (catalog.get("meals") or {}).values():
        names.update(str(dish.get("name") or "") for dish in dishes if isinstance(dish, dict))
    return names
