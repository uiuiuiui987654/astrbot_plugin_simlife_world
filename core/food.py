from __future__ import annotations

import json
import random
import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from .jsonio import atomic_write_json, STATE_LOCK, synchronized
from . import kitchen_store
from .models import TimelineItem
from .timeutil import parse as parse_saved_time


MEAL_ORDER = ("早餐", "午餐", "晚餐", "加餐")
MAIN_MEALS = ("早餐", "午餐", "晚餐")
CONDIMENT_CATEGORY = "调味杂货"
DEFAULT_SHOPPING_SCENES = ("超市", "杂货铺", "菜市场")
BUY_WORDS = ("买", "采购", "购物", "补货", "采买", "补", "添", "囤")
# 认一趟买菜时用的购买字眼：单字「补」会把「把菜市场的事补完」也算成买菜
TRIP_BUY_WORDS = (
    "买", "采购", "购物", "补货", "采买", "补了", "补上", "补点", "补些", "补一", "补齐", "添了", "添置", "囤",
)
# 人就在店里时，「挑了一把青菜」「结账」也是买
PICK_WORDS = ("挑", "拿了", "拎了", "结账", "选了", "称了")
# 日程自己写的家常菜：「做鱼头豆腐汤（食材：鱼头、豆腐、姜、青菜；做法：…）」
COOKED_DISH_RE = re.compile(r"做(?P<dish>[^（(，,。；;\s]{1,12})[（(]食材[:：](?P<ingredients>[^；;）)]+)")
# 按开始时间归到哪一顿（HH:MM 字符串比较）
SLOT_BY_START = (("早餐", "10:30"), ("午餐", "16:00"), ("晚餐", "24:01"))
# 段里自己写了是哪一顿时以它为准：「10:30 做燕麦牛奶碗…当早餐」不是午饭
SLOT_WORDS = (("早餐", ("早餐", "早饭", "早点", "早午餐")), ("午餐", ("午餐", "午饭", "中饭")), ("晚餐", ("晚餐", "晚饭", "宵夜", "夜宵")))
# 自己家里的房间（「二楼·书房」里写手账提到菜市场，不是去买菜）
_HOME_PLACE_RE = re.compile(r"^(?:家里|家中|自家|家|一楼|二楼|三楼|1楼|2楼|3楼|1F|2F|3F|楼上|楼下)(?:[·・•\s-]|$)")
OUT_LOCATION_WORDS = ("食堂", "外卖", "餐厅", "馆子", "咖啡", "公司", "学校", "单位")
COOKING_WORDS = (
    "做",
    "煮",
    "煎",
    "炒",
    "烤",
    "蒸",
    "炖",
    "拌",
    "熬",
    "焖",
    "包",
    "炸",
    "焯",
    "捏",
    "爆",
    "打",
)

# Ingredients that can stand in for one another when checking stock. The first
# name is what the recipe calls for; the rest are pantry names that satisfy it.
INGREDIENT_ALIASES: dict[str, tuple[str, ...]] = {
    "肉末": ("猪肉", "牛肉"),
    "肉片": ("猪肉", "牛肉"),
    "鸡肉": ("鸡腿", "鸡胸"),
    "玉米粒": ("玉米",),
    "面包": ("吐司",),
    "鱼片": ("鲈鱼", "三文鱼"),
    "青菜": ("青菜", "生菜", "菠菜"),
    "辣椒": ("辣椒", "韩式辣酱", "豆瓣酱"),
}

# These catalog ingredients share part of a name but are used differently.
DISTINCT_INGREDIENTS = {
    frozenset(("糯米", "糯米粉")), frozenset(("咖喱", "绿咖喱酱")),
    frozenset(("红薯", "红薯粉")), frozenset(("芝麻", "芝麻酱")),
}

# Common shopping-list spellings that map back to catalog ingredient names.
INGREDIENT_SYNONYMS: dict[str, str] = {
    "西红柿": "番茄",
    "马铃薯": "土豆",
    "洋芋": "土豆",
    "红椒": "青椒",
    "彩椒": "青椒",
    "鸡翅": "鸡腿",
    "鸡胸肉": "鸡胸",
    "牛里脊": "牛肉",
    "猪里脊": "猪肉",
    "五花肉片": "五花肉",
    "葱段": "葱",
    "香葱": "葱",
    "蒜瓣": "蒜",
    "姜片": "姜",
}

PROTEIN_GROUPS: dict[str, str] = {
    "鸡腿": "鸡肉",
    "鸡胸": "鸡肉",
    "鸡肉": "鸡肉",
    "猪肉": "猪肉",
    "肉末": "猪肉",
    "五花肉": "猪肉",
    "排骨": "猪肉",
    "腊肠": "猪肉",
    "午餐肉": "猪肉",
    "火腿": "猪肉",
    "瘦肉": "猪肉",
    "牛肉": "牛肉",
    "牛腩": "牛肉",
    "虾仁": "虾",
    "鲈鱼": "鱼虾",
    "三文鱼": "鱼虾",
    "鱼头": "鱼虾",
    "鱼片": "鱼虾",
    "扇贝": "鱼虾",
    "鸡蛋": "鸡蛋",
    "皮蛋": "鸡蛋",
    "咸鸭蛋": "鸡蛋",
    "豆腐": "豆腐",
}

STAPLE_GROUPS: dict[str, str] = {
    "米饭": "米饭",
    "大米": "米饭",
    "糯米": "米饭",
    "面条": "面食",
    "河粉": "面食",
    "意面": "面食",
    "面粉": "面食",
    "吐司": "面包",
    "面包": "面包",
    "可颂": "面包",
    "燕麦": "燕麦",
    "麦片": "燕麦",
    "小米": "杂粮",
    "红薯": "杂粮",
    "紫薯": "杂粮",
    "玉米": "杂粮",
    "玉米粒": "杂粮",
}

SPICY_INGREDIENTS = {"辣椒", "豆瓣酱", "韩式辣酱", "绿咖喱酱"}
SEAFOOD_INGREDIENTS = {
    "虾仁",
    "鲈鱼",
    "三文鱼",
    "鱼头",
    "鱼片",
    "扇贝",
    "海参",
    "蟹",
    "蛤蜊",
    "蚝油",
    "鱼露",
}
DAIRY_INGREDIENTS = {"牛奶", "酸奶", "芝士", "黄油", "奶油", "淡奶油"}
PORK_INGREDIENTS = {"猪肉", "瘦肉", "肉末", "五花肉", "排骨", "腊肠", "午餐肉", "火腿"}
BEEF_INGREDIENTS = {"牛肉", "牛腩", "牛高汤"}
EGG_INGREDIENTS = {"鸡蛋", "皮蛋", "咸鸭蛋", "咖椰酱"}
AROMATIC_INGREDIENTS = {"葱", "姜", "蒜", "辣椒"}

MEAT_CATEGORIES = ("肉蛋水产",)
BULK_UNITS = {"袋", "瓶", "罐"}


def _number(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _integer(value: Any, default: int, low: int, high: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = default
    return max(low, min(high, parsed))


def _read_json(path: Path, fallback: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return fallback


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(path, payload)


def _round_quantity(value: float) -> float:
    return round(max(0.0, value), 2)


def _label(item: dict) -> str:
    name = str(item.get("name") or "")
    quantity = _number(item.get("quantity"))
    unit = str(item.get("unit") or "")
    if quantity <= 0:
        return name + "（已用完）"
    if quantity == int(quantity):
        quantity_text = str(int(quantity))
    else:
        quantity_text = f"{quantity:g}"
    return f"{name}×{quantity_text}{unit}"


@dataclass(frozen=True)
class DietRules:
    vegetarian: bool = False
    vegan: bool = False
    no_spicy: bool = False
    no_seafood: bool = False
    no_dairy: bool = False
    no_pork: bool = False
    no_beef: bool = False
    no_egg: bool = False
    notes: tuple[str, ...] = ()

    def allows(self, dish: dict, category_of: dict[str, str]) -> bool:
        ingredients = [str(item) for item in dish.get("ingredients", [])]
        tags = {str(item) for item in dish.get("tags", [])}
        if self.no_spicy and ("辣" in tags or SPICY_INGREDIENTS & set(ingredients)):
            return False
        if self.no_seafood and SEAFOOD_INGREDIENTS & set(ingredients):
            return False
        if self.no_dairy and DAIRY_INGREDIENTS & set(ingredients):
            return False
        if self.no_pork and PORK_INGREDIENTS & set(ingredients):
            return False
        if self.no_beef and BEEF_INGREDIENTS & set(ingredients):
            return False
        if self.no_egg and EGG_INGREDIENTS & set(ingredients):
            return False
        if self.vegan and self._has_animal_product(ingredients, category_of):
            return False
        if self.vegetarian and self._has_meat_or_fish(ingredients, category_of):
            return False
        return True

    @staticmethod
    def _has_meat_or_fish(ingredients: list[str], category_of: dict[str, str]) -> bool:
        # Animal-derived condiments are not in the meat aisle of the catalog.
        if (SEAFOOD_INGREDIENTS | BEEF_INGREDIENTS) & set(ingredients):
            return True
        for ingredient in ingredients:
            if category_of.get(ingredient) in MEAT_CATEGORIES:
                if ingredient in EGG_INGREDIENTS:
                    continue
                return True
        return False

    @classmethod
    def _has_animal_product(cls, ingredients: list[str], category_of: dict[str, str]) -> bool:
        if cls._has_meat_or_fish(ingredients, category_of):
            return True
        return bool((EGG_INGREDIENTS | DAIRY_INGREDIENTS | {"蜂蜜"}) & set(ingredients))


_NEGATED_DIET_RE = re.compile(
    r"[不没]怕辣"
    r"|(?:不|很少|极少)吃素"
    r"|(?:不是|非|不算)(?:一个|严格的?|严格意义上的)?(?:素食|吃素)"
    r"|不吃蛋(?:糕|挞|卷|黄酥)"
    r"|不吃肉(?:松|桂|夹馍)"
)


def detect_diet(persona_prompt: str) -> DietRules:
    text = str(persona_prompt or "").casefold()
    notes: list[str] = []
    # 先抹掉否定或复合说法，避免“不怕辣”“不吃素”“不吃蛋糕”被当成忌口
    masked = _NEGATED_DIET_RE.sub(" ", text)

    def hit(*keywords: str) -> bool:
        return any(keyword in masked for keyword in keywords)

    vegetarian = hit(
        "素食", "吃素", "全素", "纯素", "不吃肉", "不吃荤", "vegetarian", "no meat"
    )
    vegan = hit("纯素", "全素", "严格素食", "vegan")
    no_spicy = hit(
        "不吃辣",
        "不喜欢辣",
        "不爱吃辣",
        "忌辣",
        "不能吃辣",
        "怕辣",
        "no spicy",
        "not spicy",
        "can't eat spicy",
    )
    no_seafood = hit(
        "海鲜过敏",
        "不吃海鲜",
        "贝类过敏",
        "对海鲜过敏",
        "不吃鱼虾",
        "seafood allergy",
        "no seafood",
    )
    no_dairy = hit(
        "乳糖不耐",
        "不喝牛奶",
        "不喝奶",
        "不吃奶制品",
        "不吃乳制品",
        "不吃牛奶",
        "牛奶过敏",
        "lactose",
        "no dairy",
    )
    no_pork = hit("不吃猪肉", "清真", "穆斯林", "不碰猪肉", "no pork", "halal")
    no_beef = hit("不吃牛肉", "不吃牛腩", "不吃牛排", "no beef") or bool(
        re.search(r"不吃牛(?=$|[\s，。！？、；：,.!?;:])", text)
    )
    no_egg = hit("不吃鸡蛋", "不吃蛋", "鸡蛋过敏", "no egg") or vegan

    labels = []
    if vegan:
        labels.append("纯素")
    elif vegetarian:
        labels.append("素食")
    if no_spicy:
        labels.append("不吃辣")
    if no_seafood:
        labels.append("不吃海鲜")
    if no_dairy:
        labels.append("不吃乳制品")
    if no_pork:
        labels.append("不吃猪肉")
    if no_beef:
        labels.append("不吃牛肉")
    if no_egg and not vegan:
        labels.append("不吃蛋")
    if labels:
        notes.append("、".join(labels))

    return DietRules(
        vegetarian=vegetarian or vegan,
        vegan=vegan,
        no_spicy=no_spicy,
        no_seafood=no_seafood,
        no_dairy=no_dairy,
        no_pork=no_pork,
        no_beef=no_beef,
        no_egg=no_egg,
        notes=tuple(notes),
    )


# when the dishes she can make from the fridge are all ones she just had, look further until this many others turn up
FRESH_CHOICES = 2


def recent_dishes(state: dict, target: date, days: int) -> set[str]:
    if days <= 0:
        return set()
    cutoff = target - timedelta(days=days)
    names: set[str] = set()
    for entry in state.get("log", []):
        if not isinstance(entry, dict):
            continue
        dish = str(entry.get("dish") or "").strip()
        raw_date = str(entry.get("date") or "").strip()
        if not dish or not raw_date:
            continue
        try:
            entry_date = date.fromisoformat(raw_date)
        except ValueError:
            continue
        if cutoff <= entry_date < target:
            names.add(dish)
    return names


class FoodSystem:
    """Menu planning and a pantry that changes with cooking and shopping."""

    _lock = STATE_LOCK

    def __init__(self, data_dir: Path | None, catalog_path: Path):
        self.data_dir = Path(data_dir) if data_dir is not None else None
        self.catalog_path = Path(catalog_path)

    def load_catalog(self) -> dict:
        payload = _read_json(self.catalog_path, {})
        return payload if isinstance(payload, dict) else {}

    def inventory_path(self) -> Path | None:
        if self.data_dir is None:
            return None
        return self.data_dir / "fridge_inventory.json"

    def state_path(self) -> Path | None:
        if self.data_dir is None:
            return None
        return self.data_dir / "food_state.json"

    def load_inventory(self, *, strict: bool = False) -> dict[str, dict]:
        path = self.inventory_path()
        if path is None:
            return {}
        with self._lock:
            if not path.exists():
                starter = self.load_catalog().get("starter_inventory")
                if isinstance(starter, list) and starter:
                    inventory = self._normalize_inventory({"ingredients": starter})
                    self.save_inventory(inventory, date.today())
                    return inventory
            payload = kitchen_store.load_fridge(self.data_dir) if strict else _read_json(path, {})
        return self._normalize_inventory(payload)

    def save_inventory(self, inventory: dict[str, dict], target: date) -> None:
        path = self.inventory_path()
        if path is None:
            return
        with self._lock:
            fridge = kitchen_store.load_fridge(self.data_dir)
            self._write_inventory(path, fridge, inventory, target)

    @staticmethod
    def _write_inventory(path: Path, fridge: dict, inventory: dict[str, dict], target: date) -> None:
        fridge.update({
            "schema_version": 2,
            "updated_at": target.isoformat(),
            "ingredients": list(inventory.values()),
        })
        _write_json(path, fridge)

    def settle(self, now: datetime) -> int:
        """Apply the day's fridge changes whose time has come (groceries in, cooked dishes out).

        Planning a day queues them with the end time of the shopping trip or the meal;
        before, the whole day's groceries were in the fridge from midnight on. Returns how
        many changes were applied.
        """
        path = self.inventory_path()
        if path is None:
            return 0
        stamp = now.strftime("%Y-%m-%dT%H:%M")
        with self._lock:
            state = self.load_state(strict=True)
            pending = state["pending_stock"]
            due = [entry for entry in pending if str(entry.get("at") or "") <= stamp]
            planned = [
                entry for entry in pending
                if entry.get("kind") == "add" and entry.get("persona_id")
                and str(entry.get("at") or "")[:10] <= stamp[:10]
            ]
            meals = [
                entry for entry in pending
                if entry.get("kind") == "consume" and entry.get("source_id")
                and entry.get("persona_id") and entry.get("meal_slot")
                and str(entry.get("at") or "")[:10] <= stamp[:10]
            ]
            if not due and not planned and not meals:
                return 0
            catalog = self.load_catalog()
            starter = catalog.get("starter_inventory")
            fridge = kitchen_store.load_fridge(self.data_dir, starter=starter if isinstance(starter, list) else None)
            inventory = self._normalize_inventory(fridge)
            receipts = set(fridge.get("stock_receipts", []))
            reconciled, awaiting_plan = self._reconcile_shopping(
                state, planned, receipts, catalog, inventory, now.date().isoformat(),
            )
            meals_changed, awaiting_meals = self._reconcile_meal_stock(
                state, meals, receipts, catalog, now.date().isoformat(),
            )
            awaiting_plan.update(awaiting_meals)
            due = sorted(
                (entry for entry in state["pending_stock"]
                 if id(entry) not in awaiting_plan and str(entry.get("at") or "") <= stamp),
                key=lambda item: str(item.get("at") or ""),
            )

            # Persist IDs for older due events before touching the fridge.
            legacy = [entry for entry in due if not isinstance(entry.get("id"), str) or not entry["id"]]
            for entry in legacy:
                self.ensure_stock_id(entry)
            assigned = self._assign_shopping_requests(state, due, receipts)
            if reconciled or meals_changed or legacy or assigned:
                self.save_state(state)
            if not due:
                return 0

            category_of = self._category_map(catalog)
            applied_ids = []
            for entry in due:
                identifier = entry["id"]
                if identifier in receipts:
                    continue
                if entry.get("kind") == "add":
                    names = entry.get("names") or []
                    if not names:
                        continue
                    for name in names:
                        self._add_stock(inventory, str(name), category_of)
                elif entry.get("kind") == "consume":
                    meal = self._meal_for_stock_event(state, entry)
                    if meal is not None:
                        self._consume_dish(inventory, meal)
                applied_ids.append(identifier)
                receipts.add(identifier)

            if applied_ids:
                fridge["stock_receipts"] = fridge.get("stock_receipts", []) + applied_ids
                self._write_inventory(path, fridge, inventory, now.date())
            for entry in due:
                if entry.get("kind") == "add" and entry.get("persona_id") and entry.get("names"):
                    state["shopping"].append({
                        "date": entry["at"][:10], "persona_id": entry["persona_id"],
                        "scene": entry.get("scene", ""), "activity": entry.get("activity", ""),
                        "items": entry["names"], "stock_at": entry["at"],
                        **({"source_id": entry["source_id"]} if entry.get("source_id") else {}),
                    })
            done = {entry["id"] for entry in due}
            state["pending_stock"] = [entry for entry in state["pending_stock"] if entry.get("id") not in done]
            self.save_state(state)
        return len(applied_ids)

    @staticmethod
    def ensure_stock_id(event: dict) -> str:
        identifier = event.get("id")
        if not isinstance(identifier, str) or not identifier:
            identifier = event["id"] = uuid.uuid4().hex
        return identifier

    @staticmethod
    def meal_stock_owner(state: dict, event: dict) -> tuple[str, str] | None:
        """Identify the persona and meal slot of a pending consumption event."""
        persona = event.get("persona_id")
        slot = event.get("meal_slot")
        if persona and slot:
            return persona, slot
        # Older entries carried only the recipe. Match the original plan's log
        # when it identifies one meal and there are no competing legacy entries.
        original = event.get("meal") or {}
        if not isinstance(original, dict) or not original.get("dish"):
            return None
        day = str(event.get("at") or "")[:10]
        if any(item is not event and item.get("kind") == "consume"
               and not item.get("persona_id") and str(item.get("at") or "")[:10] == day
               and item.get("meal") == original for item in state["pending_stock"]):
            return None
        owners = {
            (row["persona_id"], row["meal"])
            for row in state["log"] if row.get("date") == day and row.get("source") == "home"
            and row.get("dish") == original["dish"] and row.get("ingredients") == original.get("ingredients")
            and isinstance(row.get("persona_id"), str) and row["persona_id"]
            and isinstance(row.get("meal"), str) and row["meal"]
        }
        return next(iter(owners)) if len(owners) == 1 else None

    @classmethod
    def _meal_for_stock_event(cls, state: dict, event: dict) -> dict | None:
        """Use the current recipe for the scheduled meal, retaining its stock receipt ID."""
        original = event.get("meal") or {}
        owner = cls.meal_stock_owner(state, event)
        if owner is None:
            return original
        persona, slot = owner
        day = str(event.get("at") or "")[:10]
        menu = state["menus"].get(f"{day}::{persona}")
        meals = menu.get("meals") if isinstance(menu, dict) else None
        if isinstance(meals, list):
            for meal in meals:
                if isinstance(meal, dict) and meal.get("meal") == slot:
                    edit_at = next(
                        (str(row.get("at") or "")[:16] for row in reversed(state["log"])
                         if row.get("source") == "chat" and row.get("date") == day
                         and row.get("persona_id") == persona and row.get("meal") == slot
                         and row.get("dish") == meal.get("dish")),
                        "",
                    )
                    if edit_at and edit_at >= str(event.get("at") or "")[:16]:
                        return original  # A pre-upgrade edit may have been saved after this meal ended.
                    if (meal.get("source") or "home") != "home":
                        return None
                    return meal if isinstance(meal.get("ingredients"), list) else original
        return original

    @staticmethod
    def _assign_shopping_requests(state: dict, due: list[dict], receipts: set[str]) -> bool:
        requests = state["shopping_requests"]
        assigned = False
        for entry in due:
            if entry["id"] in receipts or entry.get("kind") != "add":
                continue
            persona = entry.get("persona_id")
            items = requests.get(persona, {})
            trip_end = str(entry.get("at") or "")
            names = [name for name, requested in items.items() if requested < trip_end]
            if not names:
                continue
            entry["names"] = list(dict.fromkeys([*(entry.get("names") or []), *names]))
            entry.setdefault("requested_items", {}).update({name: items[name] for name in names})
            for name in names:
                del items[name]
            if not items:
                del requests[persona]
            assigned = True
        return assigned

    def _reconcile_shopping(
        self, state: dict, planned: list[dict], receipts: set[str], catalog: dict, inventory: dict, today: str,
    ) -> tuple[bool, set[int]]:
        """Recheck pending trips against the saved schedule before changing stock."""
        trips_to_check = [entry for entry in planned if entry.get("id") not in receipts]
        if not trips_to_check:
            return False, set()
        plans = self._saved_stock_plans("采购")
        if plans is None:
            # Standalone and pre-upgrade events may not have source segments.
            trips_to_check = [entry for entry in trips_to_check if entry.get("source_id")]
            plans = {}
        trips_by_plan = {}
        cancelled = []
        awaiting_plan = set()
        changed = False
        scenes = self._shopping_scenes(catalog)
        for entry in trips_to_check:
            day = entry["at"][:10]
            persona = entry["persona_id"]
            key = (day, persona)
            plan = plans.get(key, {})
            if key not in trips_by_plan:
                trips_by_plan[key] = self._shopping_trips(day, self._stock_timeline(plan, "采购"), scenes)
            candidates = trips_by_plan[key]
            source_id = entry.get("source_id")
            index = next((i for i, trip in enumerate(candidates) if source_id and trip["source_id"] == source_id), None)
            if index is None:
                matching = [
                    i for i, trip in enumerate(candidates)
                    if trip["activity"] == entry.get("activity") and trip["scene"] == entry.get("scene")
                ]
                index = next((i for i in matching if candidates[i]["at"] == entry["at"]), None)
                if index is None and len(matching) == 1:
                    index = matching[0]
            if index is None:
                if self._stock_awaits_plan(entry, day, today, plan):
                    awaiting_plan.add(id(entry))
                    continue
                self._return_shopping_requests(state, persona, entry.get("requested_items") or {})
                cancelled.append(entry)
                changed = True
                continue
            trip = candidates.pop(index)
            if not entry.get("plan_seen"):
                entry["plan_seen"] = True
                changed = True
            if (any(entry.get(field) != value for field, value in trip.items())
                    or entry.get("detail", "") != trip.get("detail", "")):
                self._return_shopping_requests(state, persona, entry.pop("requested_items", {}))
                entry["names"] = self._extract_ingredients(self._trip_text(trip), catalog, inventory)
                entry.pop("detail", None)
                entry.update(trip)
                changed = True
        if cancelled:
            state["pending_stock"] = [entry for entry in state["pending_stock"] if entry not in cancelled]
        return changed, awaiting_plan

    def _saved_stock_plans(self, subject: str) -> dict[tuple[str, str], dict] | None:
        try:
            saved = json.loads((self.data_dir / "plans.json").read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            return None
        except (OSError, UnicodeError, ValueError) as exc:
            raise kitchen_store.KitchenDataError(f"暂时无法核对{subject}日程，请稍后重试") from exc
        raw_plans = saved.get("plans") if isinstance(saved, dict) else None
        if not isinstance(raw_plans, dict):
            raise kitchen_store.KitchenDataError(f"日程格式异常，暂时无法核对{subject}")
        return {
            (row.get("date"), row.get("persona_id")): row
            for row in raw_plans.values() if isinstance(row, dict)
        }

    @staticmethod
    def _stock_timeline(plan: dict, subject: str) -> list[TimelineItem]:
        try:
            rows = plan.get("timeline", []) if plan.get("status", "ok") == "ok" else []
            return [TimelineItem.from_dict(row) for row in rows]
        except (AttributeError, ValueError, TypeError) as exc:
            raise kitchen_store.KitchenDataError(f"日程格式异常，暂时无法核对{subject}") from exc

    @staticmethod
    def _stock_awaits_plan(entry: dict, day: str, today: str, plan: dict) -> bool:
        # Food events can be queued before their plan is saved.
        expected = entry.get("plan_revision")
        unpublished = not plan or (expected and plan.get("revision") != expected)
        return bool(day == today and entry.get("source_id") and not entry.get("plan_seen") and unpublished)

    def _reconcile_meal_stock(
        self, state: dict, pending: list[dict], receipts: set[str], catalog: dict, today: str,
    ) -> tuple[bool, set[int]]:
        meals = [entry for entry in pending if entry.get("id") not in receipts]
        if not meals:
            return False, set()
        plans = self._saved_stock_plans("用餐") or {}
        scenes = self._shopping_scenes(catalog)
        timelines = {}
        cancelled = set()
        awaiting_plan = set()
        changed = False
        for entry in meals:
            day = entry["at"][:10]
            persona = entry["persona_id"]
            key = (day, persona)
            plan = plans.get(key, {})
            if key not in timelines:
                timelines[key] = self._stock_timeline(plan, "用餐")
            menu = state["menus"].get(f"{day}::{persona}")
            item = self._find_stock_meal_item(timelines[key], menu, entry, scenes)
            if self._stock_awaits_plan(entry, day, today, plan) and (item is None or item.id != entry["source_id"]):
                awaiting_plan.add(id(entry))
                continue
            if item is None:
                cancelled.add(id(entry))
                changed = True
                continue
            end = "23:59" if item.end == "24:00" else item.end
            values = {"at": f"{day}T{end}", "source_id": item.id, "plan_seen": True}
            if any(entry.get(field) != value for field, value in values.items()):
                entry.update(values)
                changed = True
        if cancelled:
            state["pending_stock"] = [entry for entry in state["pending_stock"] if id(entry) not in cancelled]
        return changed, awaiting_plan

    @classmethod
    def _find_stock_meal_item(cls, timeline: list[TimelineItem], menu: Any, entry: dict, scenes: list[str]) -> TimelineItem | None:
        slot = entry["meal_slot"]
        current = menu.get("meals") if isinstance(menu, dict) else None
        meals = [meal for meal in current if isinstance(meal, dict)] if isinstance(current, list) else []
        target = next((meal for meal in meals if meal.get("meal") == slot), None)
        if target is not None and (target.get("source") or "home") != "home":
            return None
        # If menu edits did not rewrite the timeline, the original dish may
        # still be the text that identifies the same scheduled meal.
        original = {**(entry.get("meal") or {}), "meal": slot, "source": "home"}
        source = next((item for item in timeline if item.id == entry["source_id"]), None)
        if source is not None:
            text = f"{source.activity} {source.location}"
            recipes = {"meals": [meal for meal in (target, original) if meal is not None]}
            if not cls._is_shopping(text, scenes) and cls._match_menu_meal(text, recipes, set()):
                return source
        for chosen in (target, original):
            if chosen is None:
                continue
            candidates = [chosen if meal.get("meal") == slot else meal for meal in meals] if target else [*meals, chosen]
            candidate_menu = {"meals": candidates}
            for item, matched in cls._scheduled_menu_meals(timeline, candidate_menu, scenes):
                if matched.get("meal") == slot:
                    return item
        return None

    @staticmethod
    def _return_shopping_requests(state: dict, persona: str, items: dict) -> None:
        if not items:
            return
        requests = state["shopping_requests"].setdefault(persona, {})
        for name, requested in items.items():
            requests.setdefault(name, requested)

    def shopping_requests(self, persona: str) -> list[str]:
        return list(self.load_state(strict=True)["shopping_requests"].get(persona, {}))

    @synchronized
    def cooking_meal_options(self, persona: str, now: datetime) -> list[dict]:
        """Saved meal deductions this persona can explicitly fulfill by cooking."""
        if not persona or self.data_dir is None:
            return []
        state = self.load_state(strict=True)
        stamp = now.strftime("%Y-%m-%dT%H:%M")
        pending = [event for event in state["pending_stock"]
                   if event.get("kind") == "consume" and event.get("persona_id") == persona
                   and event.get("plan_seen") and event.get("meal_slot") and event.get("id")
                   and stamp < str(event.get("at") or "") and str(event["at"])[:10] == stamp[:10]]
        if not pending:
            return []
        receipts = set(kitchen_store.load_fridge(self.data_dir).get("stock_receipts", []))
        options = []
        for event in sorted(pending, key=lambda row: row["at"]):
            if event["id"] in receipts:
                continue
            meal = self._meal_for_stock_event(state, event)
            if meal and meal.get("dish"):
                options.append({"id": event["id"], "dish": meal["dish"], "meal": event["meal_slot"],
                                "end_at": event["at"], "persona": persona})
        return options

    def shopping_status(self, persona: str, now: datetime) -> tuple[list[str], str | None]:
        """Project the next saved trip from a copy of the shopping state."""
        if not persona:
            return [], ""
        with self._lock:
            state = self.load_state(strict=True)
            requested = state["shopping_requests"].get(persona, {})
            if not requested:
                return [], ""
            today = now.date().isoformat()
            trips = [
                entry for entry in state["pending_stock"]
                if entry.get("kind") == "add" and entry.get("persona_id") == persona
                and str(entry.get("at") or "")[:10] >= today
            ]
            if not trips:
                return list(requested), ""
            fridge = kitchen_store.load_fridge(self.data_dir)
            receipts = set(fridge.get("stock_receipts", []))
            try:
                _, awaiting_plan = self._reconcile_shopping(
                    state, trips, receipts, self.load_catalog(), self._normalize_inventory(fridge), today,
                )
            except kitchen_store.KitchenDataError:
                return list(requested), None
            cutoff = max(now.strftime("%Y-%m-%dT%H:%M"), *requested.values())
            active = {id(entry) for entry in state["pending_stock"]}
            next_at = min(
                (
                    entry["at"] for entry in trips if id(entry) in active
                    and id(entry) not in awaiting_plan and entry.get("plan_seen")
                    and entry.get("id") not in receipts and entry["at"] > cutoff
                ),
                default="",
            )
            return list(requested), next_at

    def shopping_prompt(self, target: date, persona: str, settings: dict) -> str:
        """Carry the active player's list into the schedule generator for this persona."""
        if not settings.get("enable", True) or not settings.get("restock_from_shopping", True):
            return ""
        requested = self.load_state(strict=True)["shopping_requests"].get(persona, {})
        day = target.isoformat()
        eligible = {name: stamp for name, stamp in requested.items() if stamp[:10] <= day}
        if not eligible:
            return ""
        _, next_at = self.shopping_status(persona, datetime.fromisoformat(min(eligible.values())))
        if next_at and next_at[:10] < day:
            return ""
        scene = self._shopping_scenes(self.load_catalog())[0]
        note = (
            "【玩家的待采购清单】请从当天日程找一个合适的买菜时段，"
            f"用「去{scene}采购食材」之类的活动，地点填「{scene}」。"
            "如果当天已有食材采购，把清单合并进那一趟。当天安排不下可以顺延。"
        )
        if settings.get("include_shopping_list", True):
            note += "采购清单里的食材包括：" + "、".join(list(eligible)[:12]) + "。"
        return note

    def change_shopping_requests(
        self, persona: str, now: datetime, *, add: list[str] | None = None, remove: str = "",
    ) -> list[str]:
        """Change only one persona's list; their next completed trip can pick it up."""
        with self._lock:
            self.settle(now)
            state = self.load_state(strict=True)
            requests = state["shopping_requests"]
            items = requests.get(persona, {})
            before = items.copy()
            stamp = now.strftime("%Y-%m-%dT%H:%M")
            for name in add or []:
                items.setdefault(name, stamp)
            items.pop(remove, None)
            if items != before:
                if items:
                    requests[persona] = items
                else:
                    requests.pop(persona, None)
                self.save_state(state)
            return list(items)

    def load_state(self, *, strict: bool = False) -> dict:
        path = self.state_path()
        if path is None:
            return self._empty_state()
        payload = kitchen_store.load_food_state(self.data_dir) if strict else _read_json(path, {})
        if not isinstance(payload, dict):
            return self._empty_state()
        state = self._empty_state()
        for key in ("menus", "applied", "shopping_requests"):
            value = payload.get(key)
            if isinstance(value, dict):
                state[key] = value
        for key in ("log", "shopping", "pending_stock"):
            value = payload.get(key)
            if isinstance(value, list):
                state[key] = [item for item in value if isinstance(item, dict)]
        state["updated_at"] = str(payload.get("updated_at") or "")
        return state

    def save_state(self, state: dict) -> None:
        path = self.state_path()
        if path is None:
            return
        self._trim_state(state)
        payload = {
            "schema_version": 1,
            "updated_at": state.get("updated_at", ""),
            "menus": state.get("menus", {}),
            "applied": state.get("applied", {}),
            "log": state.get("log", []),
            "shopping": state.get("shopping", []),
            "pending_stock": state.get("pending_stock", []),
            "shopping_requests": state.get("shopping_requests", {}),
        }
        _write_json(path, payload)

    @staticmethod
    def _empty_state() -> dict:
        return {
            "schema_version": 1,
            "updated_at": "",
            "menus": {},
            "applied": {},
            "log": [],
            "shopping": [],
            "pending_stock": [],
            "shopping_requests": {},
        }

    @staticmethod
    def _normalize_inventory(payload: Any) -> dict[str, dict]:
        raw = payload.get("ingredients", []) if isinstance(payload, dict) else []
        inventory: dict[str, dict] = {}
        for item in raw:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            inventory[name] = {
                "name": name,
                "quantity": _round_quantity(_number(item.get("quantity"))),
                "unit": str(item.get("unit") or "").strip(),
                "category": str(item.get("category") or "其他").strip() or "其他",
            }
        return inventory

    @staticmethod
    def _trim_state(state: dict) -> None:
        menus = state.get("menus")
        if isinstance(menus, dict) and len(menus) > 30:
            keep = sorted(menus)[-30:]
            state["menus"] = {key: menus[key] for key in keep}
        applied = state.get("applied")
        if isinstance(applied, dict) and len(applied) > 60:
            keep = sorted(applied)[-60:]
            state["applied"] = {key: applied[key] for key in keep}
        log = state.get("log")
        if isinstance(log, list) and len(log) > 500:
            state["log"] = log[-500:]
        shopping = state.get("shopping")
        if isinstance(shopping, list) and len(shopping) > 160:
            state["shopping"] = shopping[-160:]

    def plan_day(
        self,
        target: date,
        persona_id: str,
        persona_prompt: str,
        settings: dict | None = None,
        rhythm: dict | None = None,
    ) -> dict:
        settings = settings or {}
        rhythm = rhythm or {}
        catalog = self.load_catalog()
        meals_catalog = catalog.get("meals") or {}
        if not isinstance(meals_catalog, dict) or not meals_catalog:
            return {}

        inventory = self.load_inventory()
        state = self.load_state()
        category_of = self._category_map(catalog)
        diet = detect_diet(persona_prompt)
        variety_days = _integer(settings.get("dish_variety_days"), 3, 0, 30)
        recent = recent_dishes(state, target, variety_days)
        max_missing = _integer(settings.get("max_missing_ingredients"), 1, 0, 4)
        alternatives_count = _integer(settings.get("menu_alternatives"), 2, 0, 4)
        rng = random.Random(f"{target.isoformat()}::{persona_id}::menu-v2")
        sources = self._meal_sources(settings, rng)
        scenes = catalog.get("shopping_scenes")
        if not isinstance(scenes, list) or not scenes:
            scenes = list(DEFAULT_SHOPPING_SCENES)
        scene = rng.choice([str(item) for item in scenes])

        planned_meals: list[dict] = []
        used_proteins: set[str] = set()
        used_staples: set[str] = set()
        used_dishes: set[str] = set()

        for meal_name in MAIN_MEALS:
            source = sources.get(meal_name, "simple")
            if source == "simple":
                planned_meals.append(
                    {
                        "meal": meal_name,
                        "source": "simple",
                        "dish": "",
                        "ingredients": [],
                        "method": "",
                        "missing": [],
                        "alternatives": [],
                    }
                )
                continue
            if source == "out":
                dish = self._pick_takeout(catalog, meal_name, diet, rng, used_dishes, avoid=recent)
                if dish is None:
                    planned_meals.append(
                        {
                            "meal": meal_name,
                            "source": "simple",
                            "dish": "",
                            "ingredients": [],
                            "method": "",
                            "missing": [],
                            "alternatives": [],
                        }
                    )
                    continue
                used_dishes.add(str(dish.get("name") or ""))
                planned_meals.append(
                    {
                        "meal": meal_name,
                        "source": "out",
                        "dish": str(dish.get("name") or ""),
                        "ingredients": [],
                        "method": "",
                        "missing": [],
                        "alternatives": [],
                    }
                )
                continue

            dishes = meals_catalog.get(meal_name)
            if not isinstance(dishes, list):
                dishes = self._all_dishes(meals_catalog)
            dish, alternatives = self._pick_dish(
                dishes,
                inventory,
                recent | used_dishes,
                diet,
                category_of,
                rng,
                used_proteins,
                used_staples,
                max_missing,
                alternatives_count,
                target,
            )
            if dish is None:
                planned_meals.append(
                    {
                        "meal": meal_name,
                        "source": "simple",
                        "dish": "",
                        "ingredients": [],
                        "method": "",
                        "missing": [],
                        "alternatives": [],
                    }
                )
                continue
            ingredients = [str(item) for item in dish.get("ingredients", [])]
            missing = self._missing_ingredients(dish, inventory)
            used_dishes.add(str(dish.get("name") or ""))
            protein = self._main_protein(ingredients)
            staple = self._main_staple(ingredients)
            if protein:
                used_proteins.add(protein)
            if staple:
                used_staples.add(staple)
            planned_meals.append(
                {
                    "meal": meal_name,
                    "source": "home",
                    "dish": str(dish.get("name") or ""),
                    "ingredients": ingredients,
                    "method": str(dish.get("method") or ""),
                    "missing": missing,
                    "alternatives": [
                        {
                            "name": str(item.get("name") or ""),
                            "missing": self._missing_ingredients(item, inventory),
                        }
                        for item in alternatives
                    ],
                }
            )

        shopping = sorted(
            {
                ingredient
                for meal in planned_meals
                for ingredient in meal.get("missing", [])
            }
        )
        low_stock = self._low_stock(inventory)
        return {
            "date": target.isoformat(),
            "persona_id": persona_id,
            "generated_at": date.today().isoformat(),
            "meals": planned_meals,
            "shopping": shopping,
            "recent": sorted(recent),
            "shopping_scene": scene,
            "low_stock": low_stock,
            "diet": list(diet.notes),
            "windows": {
                "早餐": str(rhythm.get("breakfast_window") or "").strip(),
                "午餐": str(rhythm.get("lunch_window") or "").strip(),
                "晚餐": str(rhythm.get("dinner_window") or "").strip(),
            },
        }

    def _meal_sources(self, settings: dict, rng: random.Random) -> dict[str, str]:
        home_min = _integer(settings.get("home_cooked_min_per_day"), 1, 0, 3)
        home_max = _integer(settings.get("home_cooked_max_per_day"), 2, 0, 3)
        if home_max < home_min:
            home_min, home_max = home_max, home_min
        takeout_max = _integer(settings.get("takeout_max_per_day"), 1, 0, 3)
        home_count = rng.randint(home_min, home_max)
        sources = {meal: "simple" for meal in MAIN_MEALS}

        # Breakfast and dinner are the most natural home-cooked meals.
        for meal in ("早餐", "晚餐", "午餐"):
            if home_count <= 0:
                break
            sources[meal] = "home"
            home_count -= 1

        out_count = 0
        remaining = sum(1 for value in sources.values() if value == "simple")
        if takeout_max > 0 and remaining > 0:
            out_count = 1 if rng.random() < 0.7 else 0
            if not any(value != "simple" for value in sources.values()):
                out_count = min(takeout_max, 1)
        concrete = sum(1 for value in sources.values() if value != "simple")
        if concrete < 2 and takeout_max > 0 and not any(
            value == "out" for value in sources.values()
        ):
            out_count = max(out_count, 1)
        elif concrete < 2 and sum(
            1 for value in sources.values() if value == "home"
        ) < home_max:
            for meal in ("晚餐", "午餐", "早餐"):
                if sources[meal] == "simple":
                    sources[meal] = "home"
                    break
        for meal in ("午餐", "早餐", "晚餐"):
            if out_count <= 0:
                break
            if sources[meal] == "simple":
                sources[meal] = "out"
                out_count -= 1
        return sources

    def _pick_dish(
        self,
        dishes: list,
        inventory: dict[str, dict],
        recent: set[str],
        diet: DietRules,
        category_of: dict[str, str],
        rng: random.Random,
        used_proteins: set[str],
        used_staples: set[str],
        max_missing: int,
        alternatives_count: int,
        target: date,
    ) -> tuple[dict | None, list[dict]]:
        evaluated: list[tuple[list[str], dict]] = []
        for dish in dishes:
            if not isinstance(dish, dict):
                continue
            name = str(dish.get("name") or "").strip()
            if not name or not diet.allows(dish, category_of):
                continue
            evaluated.append((self._missing_ingredients(dish, inventory), dish))
        if not evaluated:
            return None, []

        pool: list[tuple[list[str], dict]] = []
        for limit in range(max_missing, 5):
            pool = [item for item in evaluated if len(item[0]) <= limit]
            if pool:
                break
        if not pool:
            pool = sorted(evaluated, key=lambda item: len(item[0]))[:8]
        if recent:
            # A narrow fridge left only what she had just eaten: 鱼头豆腐汤 on 12-12, 12-16 and 12-18,
            # with 「鱼头」 bought again each time. Buying two or three things for another dish beats that.
            reach = max(len(item[0]) for item in pool)
            while reach < 4 and sum(1 for _missing, dish in pool if str(dish.get("name") or "") not in recent) < FRESH_CHOICES:
                reach += 1
                pool = [item for item in evaluated if len(item[0]) <= reach]

        scored: list[tuple[float, list[str], dict]] = []
        for missing, dish in pool:
            name = str(dish.get("name") or "")
            ingredients = [str(item) for item in dish.get("ingredients", [])]
            score = 6.0 - 3.0 * len(missing) + rng.random() * 2.0
            if name in recent:
                score -= 8.0
            protein = self._main_protein(ingredients)
            staple = self._main_staple(ingredients)
            if protein and protein in used_proteins:
                score -= 4.0
            if staple and staple in used_staples:
                score -= 2.0
            score += self._season_bonus(dish, target)
            scored.append((score, missing, dish))
        # what she had in the last few days comes after everything else, however well stocked
        scored.sort(key=lambda item: (str(item[2].get("name") or "") not in recent, item[0]), reverse=True)
        best = scored[0]
        alternatives = [item[2] for item in scored[1 : 1 + alternatives_count]]
        return best[2], alternatives

    def _pick_takeout(
        self,
        catalog: dict,
        meal_name: str,
        diet: DietRules,
        rng: random.Random,
        used_dishes: set[str],
        avoid: set[str] | None = None,
    ) -> dict | None:
        """One takeout dish; dishes in ``avoid`` (eaten the last few days) only when nothing else is left."""
        raw = catalog.get("takeout")
        if not isinstance(raw, list):
            return None
        category_of = self._category_map(catalog)
        choices = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            if not name or name in used_dishes:
                continue
            meals = item.get("meals")
            if isinstance(meals, list) and meals and meal_name not in meals:
                continue
            if diet.allows(item, category_of):
                choices.append(item)
        if not choices:
            return None
        # 外面吃的那顿也换着吃：番茄意面不再 13 天里吃 5 次
        fresh = [item for item in choices if str(item.get("name") or "").strip() not in (avoid or ())]
        return rng.choice(fresh or choices)

    @staticmethod
    def _all_dishes(meals: dict) -> list:
        dishes: list = []
        for value in meals.values():
            if isinstance(value, list):
                dishes.extend(value)
        return dishes

    # ------------------------------------------------------------------
    # Stock helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _category_map(catalog: dict) -> dict[str, str]:
        mapping: dict[str, str] = {}
        raw = catalog.get("ingredients")
        if not isinstance(raw, dict):
            return mapping
        for category, names in raw.items():
            if not isinstance(names, list):
                continue
            for name in names:
                text = str(name).strip()
                if text:
                    mapping[text] = str(category)
        return mapping

    @staticmethod
    def _stock_for(ingredient: str, inventory: dict[str, dict]) -> dict | None:
        direct = inventory.get(ingredient)
        if direct and _number(direct.get("quantity")) > 0:
            return direct
        for alias in INGREDIENT_ALIASES.get(ingredient, ()):
            item = inventory.get(alias)
            if item and _number(item.get("quantity")) > 0:
                return item
        return None

    def _missing_ingredients(self, dish: dict, inventory: dict[str, dict]) -> list[str]:
        missing: list[str] = []
        for ingredient in dish.get("ingredients", []):
            name = str(ingredient).strip()
            if name and self._stock_for(name, inventory) is None:
                missing.append(name)
        return missing

    @staticmethod
    def _main_protein(ingredients: list[str]) -> str:
        for ingredient in ingredients:
            group = PROTEIN_GROUPS.get(ingredient)
            if group:
                return group
        return ""

    @staticmethod
    def _main_staple(ingredients: list[str]) -> str:
        for ingredient in ingredients:
            group = STAPLE_GROUPS.get(ingredient)
            if group:
                return group
        return ""

    @staticmethod
    def _season_bonus(dish: dict, target: date) -> float:
        text = " ".join(
            [str(dish.get("name") or ""), str(dish.get("method") or "")]
            + [str(item) for item in dish.get("tags", [])]
        )
        month = target.month
        if month in (11, 12, 1, 2) and any(
            word in text for word in ("暖胃", "炖", "汤", "粥", "锅", "焖")
        ):
            return 1.2
        if month in (6, 7, 8) and any(
            word in text for word in ("清爽", "凉", "拌", "沙拉", "水果")
        ):
            return 1.2
        return 0.0

    def _low_stock(self, inventory: dict[str, dict]) -> list[str]:
        low: list[str] = []
        for item in inventory.values():
            name = str(item.get("name") or "")
            category = str(item.get("category") or "")
            unit = str(item.get("unit") or "")
            quantity = _number(item.get("quantity"))
            if not name or category == CONDIMENT_CATEGORY:
                continue
            if name in AROMATIC_INGREDIENTS:
                continue
            if category == "主食" and unit in BULK_UNITS:
                continue
            if quantity <= 0:
                low.append(name)
                continue
            if unit == "克":
                if quantity <= 150 and category in MEAT_CATEGORIES:
                    low.append(name)
                continue
            if quantity <= 1 and category in (
                "肉蛋水产",
                "主食",
                "乳品豆制品",
                "水果",
            ):
                low.append(name)
        return low

    # ------------------------------------------------------------------
    # Prompt formatting
    # ------------------------------------------------------------------
    def format_day_prompt(self, menu: dict, settings: dict | None = None) -> str:
        if not menu:
            return ""
        settings = settings or {}
        include_ingredients = bool(settings.get("include_ingredients", True))
        include_method = bool(settings.get("include_cooking_method", True))
        include_shopping = bool(settings.get("include_shopping_list", True))
        windows = menu.get("windows") or {}

        lines = ["【今日菜单（生活系统已按冰箱库存排好）】"]
        for meal in menu.get("meals", []):
            name = str(meal.get("meal") or "")
            source = str(meal.get("source") or "simple")
            dish = str(meal.get("dish") or "")
            window = str(windows.get(name) or "").strip()
            prefix = f"- {name}" + (f"（{window}）" if window else "") + "："
            if source == "home" and dish:
                details = []
                if include_ingredients:
                    ingredients = [
                        str(item)
                        for item in meal.get("ingredients", [])
                        if str(item).strip()
                    ]
                    if ingredients:
                        details.append("食材：" + "、".join(ingredients))
                if include_method and meal.get("method"):
                    details.append("做法：" + str(meal.get("method")))
                suffix = "（" + "；".join(details) + "）" if details else ""
                lines.append(prefix + "在家做：" + dish + suffix)
            elif source == "out" and dish:
                lines.append(prefix + "外食：" + dish)
            else:
                lines.append(prefix + "简单解决（剩菜、加餐或自行安排）")

        if include_shopping and menu.get("shopping"):
            scene = str(menu.get("shopping_scene") or "超市")
            items = "、".join(str(item) for item in menu["shopping"])
            lines.append(
                f"- 采购：去{scene}买{items}；采购活动写成“去{scene}采购（买：{items}）”。"
            )
        elif include_shopping and menu.get("low_stock"):
            items = "、".join(str(item) for item in menu["low_stock"][:8])
            scene = str(menu.get("shopping_scene") or "超市")
            lines.append(f"- 库存偏低：{items}；可顺路去{scene}补一点。")

        alternatives = []
        for meal in menu.get("meals", []):
            names = [
                str(item.get("name") or "")
                for item in meal.get("alternatives", [])
                if str(item.get("name") or "").strip()
            ]
            if names:
                alternatives.append(f"{meal.get('meal')} → " + "、".join(names))
        if alternatives:
            lines.append("- 可替换：" + "；".join(alternatives))

        if menu.get("recent"):
            # the meals left to her (「简单解决」) came back as the dish of two days ago: 12-15 鱼头豆腐汤 again
            lines.append(
                "- 最近几天吃过："
                + "、".join(str(item) for item in menu["recent"][:12])
                + "。「简单解决」的那顿和你自己添的菜别再是这几样。"
            )
        if menu.get("diet"):
            lines.append(
                "- 饮食限制："
                + "、".join(str(item) for item in menu["diet"])
                + "（菜单已避开）"
            )

        lines.extend(
            [
                "【今日菜单规则】",
                "- 上面的菜名、食材和做法由生活系统按现有库存排好，请直接写进时间线，不要改成别的菜。",
                "- 在家做饭写成“做菜名（食材：…；做法：…）”，吃饭写成“吃菜名”；外食写成“在某处吃菜名”。",
                "- 外食的地方跟着当天的行程换：食堂、老街或夜市的小吃摊、面包店、咖啡馆、路过的小馆子都可以，别天天都在食堂。",
                "- 在家做的菜会消耗冰箱库存；外食和“简单解决”不消耗。",
                "- 不要凭空补满冰箱；缺的食材写进采购清单，采购后库存才会增加。",
            ]
        )
        pantry = self._pantry_lines()
        if pantry:
            lines.append("")
            lines.extend(pantry)
        return "\n".join(lines)

    def _pantry_lines(self) -> list[str]:
        inventory = self.load_inventory()
        if not inventory:
            return ["【冰箱库存】", "- 冰箱里暂时没有食材；今天适合安排一次采购。"]
        grouped: dict[str, list[str]] = {}
        for item in inventory.values():
            category = str(item.get("category") or "其他")
            grouped.setdefault(category, []).append(_label(item))
        lines = ["【冰箱库存（会随做饭和采购变化）】"]
        for category, labels in grouped.items():
            if category == CONDIMENT_CATEGORY:
                names = [
                    str(item.get("name") or "")
                    for item in inventory.values()
                    if item.get("category") == category
                ]
                lines.append(
                    f"- {category}："
                    + "、".join(name for name in names if name)
                    + "（常备）"
                )
                continue
            lines.append(f"- {category}：" + "、".join(labels))
        return lines

    def latest_menu(self, target: date, persona_id: str) -> dict:
        state = self.load_state()
        menus = state.get("menus")
        if not isinstance(menus, dict):
            return {}
        menu = menus.get(f"{target.isoformat()}::{persona_id}")
        return menu if isinstance(menu, dict) else {}

    def chat_note(self, persona_id: str, now: datetime, plan: Any = None) -> str:
        """Private dialogue facts from today's menu, cooking and confirmed purchases."""
        if not persona_id:
            return ""
        state = self.load_state(strict=True)
        today = now.date().isoformat()
        stamp = now.strftime("%Y-%m-%dT%H:%M")
        menu = state["menus"].get(f"{today}::{persona_id}") or {}
        if not isinstance(menu, dict):
            menu = {}
        matching_plan = getattr(plan, "date", "") == today and getattr(plan, "persona_id", "") == persona_id
        timeline = getattr(plan, "timeline", ()) if matching_plan else ()
        notes = [meals_note(menu, now, timeline=timeline), self.prepared_meals_note(persona_id, now)]

        stocked = list(dict.fromkeys(
            str(name) for purchase in state["shopping"]
            if purchase.get("persona_id") == persona_id
            and today + "T" <= str(purchase.get("stock_at") or "") <= stamp
            for name in purchase.get("items") or [] if name
        ))
        queued = list(state["shopping_requests"].get(persona_id, {}))
        planned = [str(name) for name in menu.get("shopping") or [] if name and str(name) not in stocked]
        shopping = []
        if stocked:
            shopping.append("今天已入库：" + "、".join(stocked[:6]))
        if queued:
            shopping.append("当前采购清单待处理：" + "、".join(queued[:6]))
        if planned:
            shopping.append("菜单建议采购：" + "、".join(planned[:6]))
        if shopping:
            notes.append(
                "【食材采购】" + "；".join(shopping) + "。"
                "聊到买菜时按实际入库记录说。待处理或建议采购的食材还不能说成买回来了，"
                "也别把它们编进没用这些食材的菜。只在话题相关时自然提一下。"
            )
        return "\n".join(part for part in notes if part)

    def prepared_meals_note(self, persona_id: str, now: datetime) -> str:
        """Show completed, receipt-backed cooking for this persona's scheduled meals."""
        if not persona_id or self.data_dir is None:
            return ""
        try:
            fridge = kitchen_store.load_fridge(self.data_dir)
        except kitchen_store.KitchenDataError:
            return "【已下厨的日程餐次】目前无法核对下厨记录。"
        receipts = set(fridge.get("stock_receipts", []))
        today = now.date()
        prepared: dict[str, str] = {}
        for record in reversed(fridge.get("cooking_history", [])):
            meal = record.get("scheduled_meal")
            if not isinstance(meal, dict) or meal.get("persona") != persona_id:
                continue
            event_id = meal.get("id")
            if not isinstance(event_id, str) or event_id not in receipts or not record.get("used"):
                continue
            slot, dish = str(meal.get("meal") or ""), str(record.get("dish") or "")
            if not slot or not dish or slot in prepared or str(meal.get("end_at") or "")[:10] != today.isoformat():
                continue
            cooked_at = parse_saved_time(record.get("at"), now)
            if cooked_at is None or cooked_at > now:
                continue
            if now.tzinfo is not None:
                cooked_at = cooked_at.astimezone(now.tzinfo)
            if cooked_at.date() == today:
                prepared[slot] = f"{slot}：玩家已于 {cooked_at:%H:%M} 做好{dish}，食材已结算。"
        if not prepared:
            return ""
        return ("【已下厨的日程餐次】" + "".join(reversed(list(prepared.values())))
                + "这份记录确认菜已做好。是否吃过要看实际用餐记录。")

    def format_menu_text(self, menu: dict) -> str:
        if not menu:
            return ""
        labels = {"home": "在家做", "out": "外食", "simple": "简单解决"}
        lines = [f"【{menu.get('date', '')} 菜单】"]
        for meal in menu.get("meals", []):
            dish = str(meal.get("dish") or "")
            source = str(meal.get("source") or "simple")
            if source == "simple" or not dish:
                lines.append(f"- {meal.get('meal')}：剩菜、加餐或自行安排")
                continue
            detail_parts = [labels.get(source, source)]
            if source == "home":
                ingredients = [
                    str(item)
                    for item in meal.get("ingredients", [])
                    if str(item).strip()
                ]
                if ingredients:
                    detail_parts.append("食材：" + "、".join(ingredients))
                if meal.get("method"):
                    detail_parts.append("做法：" + str(meal.get("method")))
            lines.append(
                f"- {meal.get('meal')}：{dish}（" + "；".join(detail_parts) + "）"
            )
        if menu.get("shopping"):
            lines.append(
                "- 待采购：" + "、".join(str(item) for item in menu["shopping"])
            )
        if menu.get("low_stock"):
            lines.append(
                "- 库存偏低："
                + "、".join(str(item) for item in menu["low_stock"][:8])
            )
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Applying a generated plan
    # ------------------------------------------------------------------
    def apply_plan(
        self,
        plan: Any,
        persona_id: str,
        menu: dict,
        settings: dict | None = None,
    ) -> dict:
        settings = settings or {}
        if self.data_dir is None or not menu:
            return {"status": "skipped", "reason": "no_data_dir"}
        consume_enabled = bool(settings.get("consume_inventory", True))
        restock_enabled = bool(settings.get("restock_from_shopping", True))
        if not consume_enabled and not restock_enabled:
            return {"status": "skipped", "reason": "disabled"}
        if not getattr(plan, "has_schedule", False):
            return {"status": "skipped", "reason": "no_schedule"}

        target = date.fromisoformat(str(plan.date))
        key = f"{plan.date}::{persona_id}"
        with self._lock:
            state = self.load_state(strict=True)
            applied = state.setdefault("applied", {})
            revision = str(getattr(plan, "revision", "") or "")
            # 同一天重新生成/重写日程时（修订号变了），只补登新日程里还没排上的采购和用餐，
            # 已排队或已结算的部分交给 settle 的核对逻辑处理，避免重复入库或重复扣减。
            requeue = key in applied and str(applied[key] or "") != revision
            if key in applied and not requeue:
                return {"status": "skipped", "reason": "already_applied"}
            log = state.setdefault("log", [])
            if not requeue and any(
                str(entry.get("date")) == plan.date
                and str(entry.get("persona_id")) == persona_id
                for entry in log
            ):
                applied[key] = str(getattr(plan, "revision", ""))
                state["updated_at"] = target.isoformat()
                self.save_state(state)
                return {"status": "skipped", "reason": "already_logged_today"}

            inventory = self.load_inventory(strict=True)
            catalog = self.load_catalog()
            scene_names = self._shopping_scenes(catalog)

            consumed: list[str] = []
            purchased: list[str] = []
            eaten_out: list[str] = []
            timeline = sorted(
                getattr(plan, "timeline", ()), key=lambda item: item.start
            )
            if not requeue:
                # 菜单这顿是「简单解决」，日程却写了「做鱼头豆腐汤（食材：…）」：按在家做算，照样扣冰箱
                menu = self._adopt_cooked_dishes(menu, timeline, inventory)
            trips = self._shopping_trips(plan.date, timeline, scene_names) if restock_enabled else []
            if not trips and not menu.get("meals"):
                return {"status": "skipped", "reason": "no_shopping_schedule"}
            known_trips: set = set()
            known_slots: set[str] = set()
            if requeue:
                known_trips, known_slots = self._queued_for_day(state, plan.date, persona_id)
                trips = [
                    trip for trip in trips
                    if not ({("id", trip["source_id"]), ("text", trip["activity"], trip["scene"])} & known_trips)
                ]
            for trip in trips:
                names = self._extract_ingredients(self._trip_text(trip), catalog, inventory)
                state["pending_stock"].append({
                    **trip, "id": uuid.uuid4().hex, "kind": "add", "names": names, "persona_id": persona_id,
                    "plan_revision": str(getattr(plan, "revision", "") or ""),
                })
                purchased.extend(names)
            new_meals: list[dict] = []
            for item, meal in self._scheduled_menu_meals(timeline, menu, scene_names):
                happens = f"{plan.date}T{'23:59' if item.end == '24:00' else item.end}"
                meal_name = str(meal.get("meal") or "")
                if requeue:
                    if meal_name in known_slots:
                        continue
                    new_meals.append(meal)
                dish = str(meal.get("dish") or "")
                source = str(meal.get("source") or "home")
                log.append(
                    {
                        "date": plan.date,
                        "persona_id": persona_id,
                        "meal": meal_name,
                        "dish": dish,
                        "method": str(meal.get("method") or ""),
                        "source": source,
                        "ingredients": list(meal.get("ingredients", [])),
                    }
                )
                if source == "home" and consume_enabled:
                    state["pending_stock"].append({
                        "id": uuid.uuid4().hex, "at": happens, "kind": "consume",
                        "persona_id": persona_id, "meal_slot": meal_name,
                        "source_id": str(getattr(item, "id", "") or ""),
                        "plan_revision": str(getattr(plan, "revision", "") or ""),
                        "meal": {"dish": dish, "ingredients": list(meal.get("ingredients", []))},
                    })
                    consumed.append(dish)
                elif source == "out":
                    eaten_out.append(dish)

            applied[key] = revision
            state["updated_at"] = target.isoformat()
            stored_menu = state["menus"].get(key)
            if requeue and isinstance(stored_menu, dict) and isinstance(stored_menu.get("meals"), list):
                # 保留已有菜单（含聊天里改过的菜），只补上新排进来的餐
                stored_menu["meals"].extend(new_meals)
            elif menu.get("meals"):
                state["menus"][key] = menu
            self.save_state(state)
        return {
            "status": "applied",
            "consumed": consumed,
            "purchased": sorted(set(purchased)),
            "eaten_out": eaten_out,
        }

    @staticmethod
    def _queued_for_day(state: dict, day: str, persona_id: str) -> tuple[set, set[str]]:
        """Trips and meal slots of this day that are already queued or settled."""
        trips: set = set()
        slots: set[str] = set()
        for entry in state.get("pending_stock", []):
            if (not isinstance(entry, dict) or entry.get("persona_id") != persona_id
                    or str(entry.get("at") or "")[:10] != day):
                continue
            if entry.get("kind") == "add":
                if entry.get("source_id"):
                    trips.add(("id", entry["source_id"]))
                trips.add(("text", entry.get("activity"), entry.get("scene")))
            elif entry.get("kind") == "consume" and entry.get("meal_slot"):
                slots.add(str(entry["meal_slot"]))
        for row in state.get("shopping", []):
            if isinstance(row, dict) and row.get("persona_id") == persona_id and row.get("date") == day:
                if row.get("source_id"):
                    trips.add(("id", row["source_id"]))
                trips.add(("text", row.get("activity"), row.get("scene")))
        for row in state.get("log", []):
            if isinstance(row, dict) and row.get("persona_id") == persona_id and str(row.get("date")) == day:
                slots.add(str(row.get("meal") or ""))
        trips.discard(("id", ""))
        return trips, slots

    @classmethod
    def _scheduled_menu_meals(cls, timeline: Any, menu: dict, scenes: Any):
        recorded: set[str] = set()
        for item in sorted(timeline, key=lambda entry: entry.start):
            text = f"{item.activity} {item.location}"
            if cls._is_shopping(text, scenes):
                continue
            meal = cls._match_menu_meal(text, menu, recorded)
            if meal is None:
                continue
            slot = str(meal.get("meal") or "")
            if slot not in recorded:
                recorded.add(slot)
                yield item, meal

    def meal_has_ended(self, plan: Any, menu: dict, slot: str, now: datetime) -> bool:
        scenes = self._shopping_scenes(self.load_catalog())
        for item, meal in self._scheduled_menu_meals(plan.timeline, menu, scenes):
            if meal.get("meal") == slot:
                end = "23:59" if item.end == "24:00" else item.end
                return end <= now.strftime("%H:%M")
        return False

    @staticmethod
    def _shopping_scenes(catalog: dict) -> list[str]:
        scenes = catalog.get("shopping_scenes")
        names = [str(scene).strip() for scene in scenes if str(scene or "").strip()] if isinstance(scenes, list) else []
        return names or list(DEFAULT_SHOPPING_SCENES)

    @classmethod
    def _shopping_trips(cls, day: str, timeline: list, scenes: list[str]) -> list[dict]:
        trips = []
        borrowed: set[int] = set()
        for index, item in enumerate(timeline):
            if index in borrowed:
                continue  # 已并入前面路上那段的同一次采购，不再单独算一趟
            if not cls._is_shopping_trip(item, scenes):
                continue
            end = item.end
            detail = ""
            if getattr(item, "state", "") == "transit" or "路上" in item.location:
                following = timeline[index + 1] if index + 1 < len(timeline) else None
                if following is None or getattr(following, "state", "") == "transit" or "路上" in following.location:
                    continue
                shop_text = f"{following.activity} {following.location}"
                if not any(scene in shop_text for scene in scenes):
                    continue
                end = following.end
                borrowed.add(index + 1)
                if cls._is_shopping_trip(following, scenes):
                    detail = following.activity
            trip = {
                "source_id": str(getattr(item, "id", "") or ""),
                "at": f"{day}T{'23:59' if end == '24:00' else end}",
                "scene": item.location or "", "activity": item.activity,
            }
            if detail:
                trip["detail"] = detail
            trips.append(trip)
        return trips

    @classmethod
    def _adopt_cooked_dishes(cls, menu: dict, timeline: list, inventory: dict[str, dict]) -> dict:
        """Turn a 'simple' meal into the home-cooked dish the schedule actually wrote, with its stocked ingredients."""
        meals = menu.get("meals") if isinstance(menu, dict) else None
        if not isinstance(meals, list):
            return menu
        simple = {str(meal.get("meal") or "") for meal in meals if isinstance(meal, dict) and meal.get("source") == "simple"}
        if not simple:
            return menu
        planned = {
            str(meal.get("dish") or "").strip()
            for meal in meals
            if isinstance(meal, dict) and meal.get("source") != "simple" and meal.get("dish")
        }
        adopted: dict[str, dict] = {}
        for item in timeline:
            activity = str(getattr(item, "activity", "") or "")
            match = COOKED_DISH_RE.search(activity)
            if not match:
                continue
            if match.group("dish").strip() in planned:
                continue  # 菜单上另一顿的菜（10:30 才吃的早饭），不是这顿简单解决的饭
            start = str(getattr(item, "start", "") or "")
            slot = next((name for name, words in SLOT_WORDS if any(word in activity for word in words)), "")
            slot = slot or next((name for name, until in SLOT_BY_START if start < until), "")
            if slot not in simple or slot in adopted:
                continue
            names = [name.strip() for name in re.split(r"[、,，/]", match.group("ingredients")) if name.strip()]
            stocked = list(dict.fromkeys(name for name in names if cls._stock_for(name, inventory) is not None))
            if not stocked:
                continue  # 冰箱里一样都没有：不知道从哪来的，不扣
            adopted[slot] = {
                "meal": slot, "source": "home", "dish": match.group("dish").strip(), "ingredients": stocked,
                "method": "", "missing": [], "alternatives": [],
            }
        if not adopted:
            return menu
        return {
            **menu,
            "meals": [
                adopted.get(str(meal.get("meal") or ""), meal)
                if isinstance(meal, dict) and meal.get("source") == "simple" else meal
                for meal in meals
            ],
        }

    @staticmethod
    def _trip_text(trip: dict) -> str:
        return " ".join(str(part) for part in (trip.get("activity"), trip.get("scene"), trip.get("detail")) if part)

    @staticmethod
    def _is_shopping_trip(item: Any, scenes: list[str]) -> bool:
        """This timeline segment is her buying groceries: at (or on the way to) a shop, buying.

        Segments at home never are (「在书房把今天去菜市场的事补完」); at the shop itself
        「挑了一把青菜」「结账」count as buying too.
        """
        location = str(getattr(item, "location", "") or "").strip()
        if _HOME_PLACE_RE.match(location):
            return False
        activity = str(getattr(item, "activity", "") or "")
        if not any(scene in f"{activity} {location}" for scene in scenes):
            return False
        if any(word in activity for word in TRIP_BUY_WORDS):
            return True
        if any(scene in location for scene in scenes):
            # 人在店里：「顺路去杂货铺补牛奶和草莓」的单字「补」、「挑了一把青菜」「结账」都是买
            return any(word in activity for word in (*BUY_WORDS, *PICK_WORDS))
        # 在路上：「去超市补鲈鱼、午餐肉和豆腐」，店名后面紧跟着「补」也是去买
        return any(re.search(re.escape(scene) + r".{0,2}补(?!完)", activity) for scene in scenes)

    @staticmethod
    def _is_shopping(text: str, scenes: list[str]) -> bool:
        if not any(scene in text for scene in scenes):
            return False
        return any(word in text for word in BUY_WORDS)

    @staticmethod
    def _match_menu_meal(text: str, menu: dict, recorded: set[str]) -> dict | None:
        meals = [
            item
            for item in menu.get("meals", [])
            if isinstance(item, dict) and item.get("meal") not in recorded
        ]
        looks_out = any(word in text for word in OUT_LOCATION_WORDS)
        # Exact dish names are the strongest signal. Prefer the meal whose
        # source matches the activity, since some dishes exist both at home
        # and as takeout options.
        for meal in meals:
            dish = str(meal.get("dish") or "")
            if dish and dish in text:
                source = str(meal.get("source") or "")
                if (looks_out and source == "out") or (
                    not looks_out and source == "home"
                ):
                    return meal
        for meal in meals:
            dish = str(meal.get("dish") or "")
            if dish and dish in text:
                return meal
        # A meal slot with cooking or eating wording is enough when the model
        # paraphrased the dish name but kept the activity at home.
        for meal in meals:
            if str(meal.get("source")) != "home":
                continue
            meal_name = str(meal.get("meal") or "")
            if FoodSystem._names_meal_slot(text, meal_name) and not looks_out and any(
                word in text for word in COOKING_WORDS + ("吃",)
            ):
                return meal
        for meal in meals:
            if str(meal.get("source")) != "out":
                continue
            meal_name = str(meal.get("meal") or "")
            if FoodSystem._names_meal_slot(text, meal_name) and looks_out:
                return meal
        return None

    @staticmethod
    def _names_meal_slot(text: str, meal_name: str) -> bool:
        """“晚餐前打扫”“晚餐后打游戏”只是拿餐点当时间参照，不算这顿饭本身。"""
        if not meal_name:
            return False
        return any(
            not re.match(r"\s*[前后]", text[match.end():])
            for match in re.finditer(re.escape(meal_name), text)
        )

    def _consume_dish(self, inventory: dict[str, dict], meal: dict) -> bool:
        changed = False
        for ingredient in meal.get("ingredients", []):
            name = str(ingredient).strip()
            if not name:
                continue
            item = self._stock_for(name, inventory)
            if item is None or not self._should_consume(item):
                continue
            amount = self._consume_amount(item, name)
            current = _number(item.get("quantity"))
            item["quantity"] = _round_quantity(current - amount)
            changed = True
        return changed

    @staticmethod
    def _should_consume(item: dict) -> bool:
        category = str(item.get("category") or "")
        unit = str(item.get("unit") or "")
        if category == CONDIMENT_CATEGORY:
            return False
        if category == "主食" and unit in BULK_UNITS:
            return False
        return True

    @staticmethod
    def _consume_amount(item: dict, ingredient: str) -> float:
        name = str(item.get("name") or ingredient)
        unit = str(item.get("unit") or "")
        category = str(item.get("category") or "")
        if unit == "克":
            return 150.0 if category in MEAT_CATEGORIES else 100.0
        if unit == "毫升":
            return 200.0
        if name == "鸡蛋":
            return 2.0
        return 1.0

    def _add_stock(
        self, inventory: dict[str, dict], name: str, category_of: dict[str, str]
    ) -> None:
        if not name:
            return
        item = inventory.get(name)
        if item is None:
            category = category_of.get(name, "其他")
            item = {
                "name": name,
                "quantity": 0.0,
                "unit": self._guess_unit(name, category),
                "category": category,
            }
            inventory[name] = item
        amount = self._restock_amount(item)
        item["quantity"] = _round_quantity(
            min(999.0, _number(item.get("quantity")) + amount)
        )

    @staticmethod
    def _guess_unit(name: str, category: str) -> str:
        if name in {"鸡蛋", "皮蛋", "咸鸭蛋"}:
            return "个"
        if name in {"牛奶", "酸奶", "豆腐", "午餐肉", "泡菜", "豆瓣酱", "咖喱"}:
            return "盒"
        if category == "肉蛋水产":
            return "克"
        if category == "蔬菜":
            return "把" if name in {"青菜", "菠菜", "韭菜", "葱", "香菜"} else "个"
        if category == "主食":
            if name in {"大米", "面粉", "燕麦", "小米", "意面", "粉丝", "红薯粉"}:
                return "袋"
            return "份"
        if category == "乳品豆制品":
            return "盒"
        if category == "水果":
            return "个"
        if category == CONDIMENT_CATEGORY:
            return "瓶"
        return "份"

    @staticmethod
    def _restock_amount(item: dict) -> float:
        unit = str(item.get("unit") or "")
        category = str(item.get("category") or "")
        name = str(item.get("name") or "")
        if unit == "克":
            return 300.0 if category in MEAT_CATEGORIES else 200.0
        if unit == "毫升":
            return 500.0
        if name == "鸡蛋":
            return 6.0
        if category == "乳品豆制品" and unit in {"盒", "杯"}:
            return 3.0
        if unit in BULK_UNITS:
            return 1.0
        return 2.0

    @staticmethod
    def _extract_ingredients(
        text: str, catalog: dict, inventory: dict[str, dict]
    ) -> list[str]:
        names: set[str] = set()
        raw = catalog.get("ingredients")
        if isinstance(raw, dict):
            for values in raw.values():
                if not isinstance(values, list):
                    continue
                for value in values:
                    name = str(value).strip()
                    if name:
                        names.add(name)
        names.update(inventory.keys())
        for synonym, canonical in INGREDIENT_SYNONYMS.items():
            if synonym in text and canonical not in text:
                text = text.replace(synonym, canonical)
        ordered = sorted(filter(None, names), key=lambda name: (-len(name), name))
        if not ordered:
            return []
        # Match the longest name at each position, so 糯米粉 does not add 糯米 too.
        pattern = "|".join(map(re.escape, ordered))
        found = set(re.findall(pattern, text))
        return [name for name in ordered if name in found][:12]


FOOD_CHAT_WORDS = ("吃饭", "吃了", "吃过", "吃啥", "吃什么", "早餐", "早饭", "午餐", "午饭", "晚餐", "晚饭",
                   "夜宵", "做饭", "做菜", "下厨", "开饭", "饭做好", "菜做好", "买菜", "买到", "买回", "采购",
                   "食材", "调料", "冰箱", "菜单", "菜谱")


def meals_note(menu: dict, now: datetime, *, timeline: Any = ()) -> str:
    """Describe menu intent using the matching schedule, without assuming consumption."""
    if not isinstance(menu, dict) or not menu.get("meals"):
        return ""
    slots = {
        meal["meal"]: (item.start, item.end)
        for item, meal in FoodSystem._scheduled_menu_meals(timeline, menu, DEFAULT_SHOPPING_SCENES)
        if meal.get("meal")
    }
    clock = now.strftime("%H:%M")
    how = {"home": "在家做", "out": "在外面吃", "delivery": "点外卖"}
    parts = []
    for meal in menu.get("meals") or []:
        if not isinstance(meal, dict):
            continue
        name, dish = str(meal.get("meal") or ""), str(meal.get("dish") or "").strip()
        if not name:
            continue
        source = str(meal.get("source") or "simple")
        if source == "simple" or not dish:
            text = f"{name}随便对付"
        else:
            text = f"{name}{dish}（{how.get(source, source)}）"
            ingredients = [str(item) for item in (meal.get("ingredients") or [])[:8] if item]
            if source == "home" and ingredients:
                text += "（食材：" + "、".join(ingredients) + "）"
        if name in slots:
            start, end = slots[name]
            if clock < start:
                text += f"（{start}安排）"
            elif clock < end:
                text += "（对应日程进行中）"
            else:
                text += "（对应日程已结束）"
        parts.append(text)
    if not parts:
        return ""
    return (
        "【今天的菜单计划】" + "；".join(parts) + "。"
        "仅凭菜单或日程结束不能确认吃过。别把一样东西说成另一道菜的材料。"
    )


def settle_due(data_dir: Path, now: datetime) -> int:
    """``FoodSystem.settle`` for callers that only have the data directory."""
    return FoodSystem(data_dir, Path(__file__).with_name("food_catalog.json")).settle(now)
