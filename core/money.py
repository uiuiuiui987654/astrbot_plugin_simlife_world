from __future__ import annotations

import json
import re
import uuid
from datetime import datetime
from math import isfinite
from pathlib import Path
from typing import Any

from . import transport as transport_modes
from .jsonio import STATE_LOCK, atomic_write_json
from .timeutil import parse as parse_saved_time

DEFAULT_HOURLY_RATE = 20.0
MAX_TRANSACTIONS = 60
DAILY_TOTALS_DAYS = 400  # 每日收支合计保留的天数（年报要 365 天）

WORK_KEYWORDS = (
    "工作",
    "上班",
    "开会",
    "会议",
    "写代码",
    "加班",
    "项目",
    "拍摄",
    "演出",
    "上课",
    "备课",
    "值班",
    "客户",
    "报告",
    "画图",
    "做方案",
    "剪辑",
    "修图",
    "直播",
    "接单",
    "兼职",
    "跑腿",
)

BREAKFAST_WORDS = ("早餐", "早饭", "吃早")
LUNCH_WORDS = ("午餐", "午饭", "吃午", "中饭")
DINNER_WORDS = ("晚餐", "晚饭", "吃晚")
MEAL_WORDS = ("吃饭", "用餐", "就餐", "下馆子", "外卖")
TRANSPORT_WORDS = (
    "通勤",
    "出门",
    "外出",
    "地铁",
    "公交",
    "打车",
    "路上",
    "赶路",
    "去公司",
    "回家",
)
# 只说明「她在路上」的字眼：日程写了地点和状态时，单凭这些（「出门装」「把出门沾的冷气冲掉」
# 「结账出门」）不算一趟车；真在路上（transit / 地点「路上」）才收车费
WEAK_TRANSPORT_WORDS = ("出门", "外出", "路上", "赶路", "去公司", "回家")
# 字面带餐名但不是在吃这顿饭（「补上午餐肉」）
NOT_MEAL_PHRASES = ("午餐肉", "早餐奶", "早餐饼", "早餐面包", "早餐店", "早饭钱")
# 「吃」在这些词里不是吃饭
NOT_EATING_PHRASES = ("吃力", "吃惊", "吃亏", "吃醋", "吃瓜", "好吃", "吃不消", "吃药", "吃了药")
EATING_RE = re.compile(r"吃|用餐|就餐|垫肚子|喝(?:粥|汤)|解决(?:早|午|晚)?[餐饭]")
# 零食、水果、饮料不是一顿饭
SNACK_WORDS = (
    "零食", "零嘴", "水果", "甜点", "点心", "下午茶", "奶茶", "咖啡", "饮料", "糖果",
    "蛋糕", "冰淇淋", "雪糕", "草莓", "苹果", "香蕉", "橘子", "酸奶", "瓜子", "坚果",
)
# 写手账、回想时提到吃过什么（「把今天出门吃的寿司补完」）不是又吃了一顿
RECALL_WORDS = ("手账", "日记", "回想", "想起", "记下", "写下", "补完", "照片")
# 在店里买东西的一段（「在杂货铺补上午餐肉」）：没说吃就不是一顿饭
SHOPPING_PLACES = ("超市", "杂货铺", "菜市场", "便利店", "商场", "市场")
SHOPPING_VERBS = ("买", "采购", "补了", "补上", "补点", "挑", "结账", "囤")
# 自己家里的房间：「一楼·餐厅」是家里的餐厅，「餐厅」「食堂」是外面
HOME_ROOM_WORDS = (
    "卧室", "浴室", "书房", "客厅", "厨房", "阳台", "玄关", "车库", "走廊",
    "衣帽间", "健身室", "画室", "影音室", "露台", "楼梯厅",
)
_HOME_PREFIX_RE = re.compile(r"^(?:家里|家中|自家|家|一楼|二楼|三楼|1楼|2楼|3楼|1F|2F|3F|楼上|楼下)(?:[·・•\s-]|$)")
MEAL_SLOTS = (("breakfast", 10 * 60 + 30), ("lunch", 16 * 60), ("dinner", 24 * 60))
LATE_BREAKFAST_UNTIL = 11 * 60 + 30  # 当天还没吃早饭时，这之前开始、没写是哪顿的饭算早饭
_MEAL_AS_TIME_RE = re.compile(r"(?:早餐|早饭|午餐|午饭|中饭|晚餐|晚饭)[前后]")

_LOCK = STATE_LOCK  # shared re-entrant lock for all state files (see jsonio)


def _money_path(data_dir: Path) -> Path:
    return Path(data_dir) / "money.json"


class WalletDataError(OSError):
    """Existing wallet data could not be read safely; never replace it with defaults."""


def _load(data_dir: Path) -> dict[str, Any]:
    path = _money_path(data_dir)
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"schema_version": 1, "wallets": {}}
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise WalletDataError("钱包数据读取失败，操作已停止，请检查数据文件或恢复备份") from exc
    if (
        not isinstance(content, dict)
        or not isinstance(content.get("wallets"), dict)
        or any(not isinstance(wallet, dict) for wallet in content["wallets"].values())
    ):
        raise WalletDataError("钱包数据结构异常，操作已停止，请检查数据文件或恢复备份")
    return content


def _save(data_dir: Path, content: dict[str, Any]) -> None:
    path = _money_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(path, content)


def _wallet(content: dict[str, Any], persona: str) -> dict[str, Any]:
    wallets = content.setdefault("wallets", {})
    wallet = wallets.setdefault(
        str(persona),
        {
            "balance": 0.0,
            "settled_work_dates": [],
            "settled_work_segments": [],
            "settled_expense_segments": [],
            "goal": None,
            "possessions": [],
            "transactions": [],
        },
    )
    wallet.setdefault("balance", 0.0)
    wallet.setdefault("settled_work_dates", [])
    wallet.setdefault("settled_work_segments", [])
    wallet.setdefault("settled_expense_segments", [])
    wallet.setdefault("goal", None)
    wallet.setdefault("possessions", [])
    wallet.setdefault("transactions", [])
    return wallet


def balance(data_dir: Path, persona: str) -> float:
    with _LOCK:
        wallet = _wallet(_load(data_dir), persona)
        return round(float(wallet.get("balance") or 0.0), 2)


def budget_note(balance_value: float, daily_cost: float, currency: str = "元") -> str:
    """How money should shape the day being planned; ``""`` when she has enough.

    The schedule never saw her wallet, so with 0 or less she still ate out and went shopping.
    """
    daily = max(1.0, float(daily_cost or 0))
    if balance_value >= daily * 5:
        return ""
    if balance_value < 0:
        return (
            f"【手头很紧】她现在欠着 {format_money(abs(balance_value))} {currency}。今天三餐尽量在家用冰箱里的东西做，"
            "不下馆子、不点外卖、不买非必需的东西，出门能走路就走路；心情可能因为钱有点发愁，可以想办法赚点（接单、兼职）。"
        )
    return (
        f"【钱不多了】她手里只剩 {format_money(balance_value)} {currency}，大概只够几天的饭钱。今天尽量在家做饭、"
        "少外食，不买可有可无的东西。"
    )


def possessions(data_dir: Path, persona: str) -> list[dict[str, Any]]:
    """Return every stored possession (including placed ones)."""
    with _LOCK:
        wallet = _wallet(_load(data_dir), persona)
        return [
            item
            for item in (wallet.get("possessions") or [])
            if isinstance(item, dict)
        ]


def snapshot(data_dir: Path, persona: str, limit: int = 5, *, possession_limit: int | None = 10) -> dict[str, Any]:
    """Wallet view; None requests all possessions, while chat summaries stay bounded."""
    with _LOCK:
        wallet = _wallet(_load(data_dir), persona)
        transactions = wallet.get("transactions") or []
        balance_value = round(float(wallet.get("balance") or 0.0), 2)
        return {
            "persona": str(persona),
            "balance": balance_value,
            "goal": _goal_info(wallet.get("goal"), balance_value),
            "possessions": _enrich_possessions(wallet, limit=possession_limit),
            "transactions": transactions[-max(1, limit) :],
        }


def _add_to_ledger(ledger: dict[str, Any], entry: dict[str, Any]) -> None:
    day = str(entry.get("at") or "")[:10]
    if len(day) != 10:
        return
    try:
        amount = round(float(entry.get("amount") or 0.0), 2)
    except (TypeError, ValueError):
        return
    if not amount:
        return
    kind = str(entry.get("kind") or "other")[:20] or "other"
    totals = ledger.get(day)
    if not isinstance(totals, dict):
        totals = ledger[day] = {"income": 0.0, "expense": 0.0}
    # 收入和支出分开记：同一类既有进又有出（扣油费又退回）时，分类合计才和总数对得上
    side = "income" if amount > 0 else "expense"
    totals[side] = round(float(totals.get(side) or 0.0) + abs(amount), 2)
    by_kind = totals.setdefault(f"{side}_by_kind", {})
    by_kind[kind] = round(float(by_kind.get(kind) or 0.0) + abs(amount), 2)


def _daily_ledger(wallet: dict[str, Any]) -> dict[str, Any]:
    """每天的收支合计，不随流水裁剪；旧钱包第一次用时从还留着的流水补出来。"""
    ledger = wallet.get("daily_totals")
    if isinstance(ledger, dict):
        return ledger
    ledger = {}
    transactions = [item for item in wallet.get("transactions") or [] if isinstance(item, dict)]
    for item in transactions:
        _add_to_ledger(ledger, item)
    wallet["daily_totals"] = ledger
    # 流水已经被裁过时，最旧那天之前（以及那天本身）可能不全
    if len(transactions) >= MAX_TRANSACTIONS and ledger:
        wallet["daily_totals_since"] = min(ledger)
    return ledger


def _append_transaction(wallet: dict[str, Any], entry: dict[str, Any]) -> None:
    """记一条流水（只留最近 MAX_TRANSACTIONS 条），同时记进每日合计。"""
    ledger = _daily_ledger(wallet)
    transactions = wallet.get("transactions") or []
    transactions.append(entry)
    wallet["transactions"] = transactions[-MAX_TRANSACTIONS:]
    _add_to_ledger(ledger, entry)
    if len(ledger) > DAILY_TOTALS_DAYS:
        kept = sorted(ledger)[-DAILY_TOTALS_DAYS:]
        wallet["daily_totals"] = {day: ledger[day] for day in kept}
        wallet["daily_totals_since"] = max(str(wallet.get("daily_totals_since") or ""), kept[0])


def totals_between(data_dir: Path, persona: str, start: str, end: str) -> dict[str, Any]:
    """Income/expense for days in [start, end] from the untrimmed daily ledger.

    ``since`` is set when the ledger only starts after ``start`` (older days unknown).
    """
    with _LOCK:
        wallet = _wallet(_load(data_dir), persona)
        ledger = _daily_ledger(wallet)
        since = str(wallet.get("daily_totals_since") or "")
    result: dict[str, Any] = {
        "income": 0.0, "expense": 0.0, "income_by_kind": {}, "expense_by_kind": {},
        "since": since if since > start else "",
    }
    for day, totals in ledger.items():
        if not (start <= day <= end) or not isinstance(totals, dict):
            continue
        for side in ("income", "expense"):
            result[side] = round(result[side] + float(totals.get(side) or 0.0), 2)
            kinds = result[f"{side}_by_kind"]
            for kind, amount in (totals.get(f"{side}_by_kind") or {}).items():
                kinds[kind] = round(kinds.get(kind, 0.0) + float(amount or 0.0), 2)
    return result


def _goal_info(goal: Any, balance_value: float) -> dict[str, Any] | None:
    if not isinstance(goal, dict):
        return None
    target = round(float(goal.get("target") or 0.0), 2)
    return {
        "id": str(goal.get("id") or ""),
        "name": str(goal.get("name") or "").strip()[:40],
        "wish": str(goal.get("wish") or "").strip()[:120],
        "target": target,
        "progress": balance_value,
        "remaining": round(max(0.0, target - balance_value), 2),
        "achieved": target > 0 and balance_value >= target,
        "fulfilled": bool(goal.get("fulfilled")),
        "requested_at": str(goal.get("requested_at") or ""),
        "created_at": str(goal.get("created_at") or ""),
    }


def wish_matches_goal(action: dict, goal: dict | None) -> bool:
    if goal is None:
        return False
    action_goal_id = str(action.get("goal_id") or "")
    goal_id = str(goal.get("id") or "")
    if action_goal_id or goal_id:
        return bool(action_goal_id) and action_goal_id == goal_id

    # Older builds saved the displayed wish, its price and when it was queued.
    # Match those fields only for goals that also predate the goal ID field.
    prefix, separator, displayed_name = str(action.get("label") or "").partition("的愿望：")
    goal_name = goal["name"]
    if not separator or not displayed_name or displayed_name != goal_name[:40 - len(prefix + separator)]:
        return False
    if action.get("amount") != goal["target"]:
        return False
    if action.get("reason") != (goal["wish"] or f"攒钱买{goal_name}")[:200]:
        return False
    try:
        queued = datetime.fromisoformat(str(action.get("created_at") or ""))
    except ValueError:
        return False
    created = parse_saved_time(goal["created_at"], queued)
    return created is not None and created <= queued


def pending_action_receipt(data_dir: Path, persona: str, action_id: str) -> dict | None:
    """A receipt is committed in the same wallet write as its transaction."""
    with _LOCK:
        wallet = _wallet(_load(data_dir), persona)
        return _pending_action_receipts(wallet).get(action_id)


def _pending_action_receipts(wallet: dict[str, Any]) -> dict[str, dict]:
    receipts = wallet.setdefault("pending_action_receipts", {})
    if not isinstance(receipts, dict):
        raise WalletDataError("钱包操作凭据异常，请检查数据文件或恢复备份")
    return receipts


def _enrich_possessions(wallet: dict[str, Any], *, limit: int | None = 10) -> list[dict[str, Any]]:
    """Attach catalog placement flags for the inventory UI."""
    from . import goods

    entries = wallet.get("possessions") or []
    if limit is not None:
        count = max(0, limit)
        entries = entries[-count:] if count else []
    if not entries:
        return []
    catalog_items = goods.load_goods()
    matches = {}
    result: list[dict[str, Any]] = []
    for raw in entries:
        if not isinstance(raw, dict):
            continue
        item = dict(raw)
        query = str(item.get("id") or item.get("name") or "").strip().casefold()
        if query not in matches:
            matches[query] = goods.find_goods(query, catalog=catalog_items) or {}
        catalog = matches[query]
        item["installable"] = bool(catalog.get("installable"))
        if catalog.get("actions"):
            item["actions"] = [
                str(action) for action in (catalog.get("actions") or [])
            ][:4]
        if catalog.get("interact_label"):
            item["interact_label"] = str(catalog.get("interact_label"))
        result.append(item)
    return result


def add(
    data_dir: Path,
    persona: str,
    amount: float,
    reason: str,
    *,
    kind: str = "income",
    at: datetime | None = None,
    pending_action_id: str = "",
) -> dict[str, Any]:
    value = round(float(amount), 2)
    if value == 0 or not isfinite(value):
        # NaN/inf would poison the balance (every later balance check passes against NaN)
        return snapshot(data_dir, persona)
    now = at or datetime.now()
    with _LOCK:
        content = _load(data_dir)
        wallet = _wallet(content, persona)
        receipts = _pending_action_receipts(wallet) if pending_action_id else {}
        if pending_action_id in receipts:
            return receipts[pending_action_id]
        wallet["balance"] = round(
            float(wallet.get("balance") or 0.0) + value, 2
        )
        _append_transaction(
            wallet,
            {
                "at": now.isoformat(timespec="seconds"),
                "amount": value,
                "reason": str(reason or "")[:120],
                "kind": str(kind or "income")[:20],
            }
        )
        result = {
            "persona": str(persona),
            "balance": wallet["balance"],
            "amount": value,
        }
        if pending_action_id:
            receipts[pending_action_id] = {**result, "ok": True, "kind": "money"}
        _save(data_dir, content)
        return result


def backfill_placements(data_dir: Path) -> bool:
    """给旧数据里「只写了房间、没有坐标」的物品补上稳定摆位。"""
    changed = False
    with _LOCK:
        content = _load(data_dir)
        wallets = content.get("wallets")
        if not isinstance(wallets, dict):
            return False
        for wallet in wallets.values():
            if not isinstance(wallet, dict):
                continue
            items = [
                item
                for item in (wallet.get("possessions") or [])
                if isinstance(item, dict)
            ]
            for item in items:
                room = str(item.get("room") or "").strip()
                if not room or _normalize_place(item.get("place")) is not None:
                    continue
                item["place"] = _next_placement(items, room)
                item["placed_at"] = datetime.now().isoformat(timespec="seconds")
                changed = True
            if changed:
                wallet["possessions"] = items
        if changed:
            _save(data_dir, content)
    return changed


def remove_possession(
    data_dir: Path,
    persona: str,
    query: str,
) -> dict[str, Any]:
    text = str(query or "").strip().casefold()
    if not text:
        return {"ok": False, "error": "没有指定物品"}
    with _LOCK:
        content = _load(data_dir)
        wallet = _wallet(content, persona)
        possessions = list(wallet.get("possessions") or [])
        index = None
        for position, item in enumerate(possessions):
            keys = (
                str(item.get("id") or "").casefold(),
                str(item.get("name") or "").casefold(),
            )
            if text in keys:
                index = position
                break
        if index is None:
            return {"ok": False, "error": "她没有这件东西"}
        removed = possessions.pop(index)
        wallet["possessions"] = possessions
        _save(data_dir, content)
        return {"ok": True, "item": removed}


PLACEMENT_SLOTS = (
    (0.22, 0.30),
    (0.72, 0.30),
    (0.38, 0.56),
    (0.62, 0.70),
    (0.24, 0.72),
    (0.78, 0.56),
    (0.50, 0.40),
    (0.18, 0.50),
)


def _normalize_place(value: Any) -> dict[str, float] | None:
    if not isinstance(value, dict):
        return None
    try:
        x = float(value.get("x"))
        y = float(value.get("y"))
    except (TypeError, ValueError):
        return None
    return {
        "x": round(max(0.05, min(0.95, x)), 3),
        "y": round(max(0.05, min(0.95, y)), 3),
    }


def _next_placement(
    possessions: list[dict[str, Any]],
    room: str,
    *,
    x: Any = None,
    y: Any = None,
) -> dict[str, float]:
    explicit = _normalize_place({"x": x, "y": y})
    if explicit is not None:
        return explicit
    used = [
        place
        for item in possessions
        if str(item.get("room") or "") == room
        for place in (_normalize_place(item.get("place")),)
        if place is not None
    ]
    for index, slot in enumerate(PLACEMENT_SLOTS):
        while index < len(PLACEMENT_SLOTS):
            candidate = PLACEMENT_SLOTS[index]
            if not any(
                abs(candidate[0] - place["x"]) < 0.08
                and abs(candidate[1] - place["y"]) < 0.08
                for place in used
            ):
                return {"x": round(candidate[0], 3), "y": round(candidate[1], 3)}
            index += 1
    count = len(used)
    return {
        "x": round(min(0.9, 0.18 + (count % 5) * 0.16), 3),
        "y": round(min(0.9, 0.22 + (count // 5) * 0.13), 3),
    }


def place_possession(
    data_dir: Path,
    persona: str,
    query: str,
    room: str,
    *,
    x: Any = None,
    y: Any = None,
    slot_id: str = "",
    auto_slot: bool = False,
    z_cm: Any = None,
    surface_id: str = "",
) -> dict[str, Any]:
    text = str(query or "").strip().casefold()
    room_name = str(room or "").strip()[:10]
    slot_key = str(slot_id or "").strip()
    if not text or (not room_name and not slot_key and not auto_slot):
        return {"ok": False, "error": "要指定物品和房间"}
    with _LOCK:
        content = _load(data_dir)
        wallet = _wallet(content, persona)
        possessions = list(wallet.get("possessions") or [])
        for item in possessions:
            if text in (
                str(item.get("id") or "").casefold(),
                str(item.get("name") or "").casefold(),
            ):
                if slot_key or auto_slot:
                    from . import furniture_slots, goods

                    catalog_item = goods.find_goods(
                        str(item.get("id") or item.get("name") or "")
                    )
                    if not catalog_item or not catalog_item.get("installable"):
                        return {"ok": False, "error": "这件东西不能安装到家具点位"}
                    slot = (
                        furniture_slots.find_slot(slot_key)
                        if slot_key
                        else furniture_slots.first_free_slot(
                            data_dir, persona, catalog_item, room_name
                        )
                    )
                    if not slot:
                        return {"ok": False, "error": "没有匹配的空闲预留点位"}
                    if not furniture_slots.slot_fits(slot, catalog_item):
                        return {"ok": False, "error": "这个点位放不下这件东西"}
                    for other in possessions:
                        if other is item:
                            continue
                        if str(other.get("slot_id") or "") == str(slot.get("id")):
                            return {"ok": False, "error": "这个点位已经被占用了"}
                    item["room"] = str(slot.get("room") or room_name)
                    item["slot_id"] = str(slot.get("id") or "")
                    item["slot_label"] = str(slot.get("label") or "")
                    item["place"] = {
                        "x": float(slot.get("x") or 0.5),
                        "y": float(slot.get("y") or 0.5),
                        "facing": str(slot.get("facing") or "S"),
                        "z_cm": float(slot.get("z_cm") or 0),
                    }
                    item["placed_at"] = datetime.now().isoformat(timespec="seconds")
                    wallet["possessions"] = possessions
                    _save(data_dir, content)
                    return {
                        "ok": True,
                        "item": item,
                        "room": item["room"],
                        "slot": slot,
                    }
                moved_room = str(item.get("room") or "") != room_name
                has_explicit = x is not None and y is not None
                item["room"] = room_name
                item.pop("slot_id", None)
                item.pop("slot_label", None)
                if (
                    moved_room
                    or has_explicit
                    or _normalize_place(item.get("place")) is None
                ):
                    item["place"] = _next_placement(
                        possessions,
                        room_name,
                        x=x,
                        y=y,
                    )
                if isinstance(item.get("place"), dict):
                    try:
                        item["place"]["z_cm"] = round(
                            max(0.0, min(200.0, float(z_cm or 0))), 1
                        )
                    except (TypeError, ValueError):
                        item["place"]["z_cm"] = 0
                    item["place"]["surface_id"] = str(surface_id or "")[:40]
                item["placed_at"] = datetime.now().isoformat(timespec="seconds")
                wallet["possessions"] = possessions
                _save(data_dir, content)
                return {"ok": True, "item": item, "room": room_name}
        return {"ok": False, "error": "她没有这件东西"}


def _possession_entry(goods: dict[str, Any], source: str, now: datetime) -> dict[str, Any]:
    return {
        "id": str(goods.get("id") or "")[:40],
        "name": str(goods.get("name") or "物品")[:40],
        "wish": str(goods.get("wish") or "")[:120],
        "category": str(goods.get("category") or "")[:20],
        "price": round(float(goods.get("price") or 0.0), 2),
        "book_id": str(goods.get("book_id") or "")[:40],
        "installable": bool(goods.get("installable")),
        "slot_tags": [str(tag)[:24] for tag in (goods.get("slot_tags") or [])],
        "source": str(source or "purchase")[:20],
        "at": now.isoformat(timespec="seconds"),
    }


def add_possession(
    data_dir: Path,
    persona: str,
    goods: dict[str, Any],
    *,
    source: str = "purchase",
    at: datetime | None = None,
) -> dict[str, Any]:
    now = at or datetime.now()
    with _LOCK:
        content = _load(data_dir)
        wallet = _wallet(content, persona)
        possessions = wallet.get("possessions") or []
        possessions.append(_possession_entry(goods, source, now))
        wallet["possessions"] = possessions
        _save(data_dir, content)
        return {
            "ok": True,
            "possessions": wallet["possessions"][-10:],
        }


def receive_delivery(
    data_dir: Path,
    persona: str,
    order_id: str,
    goods: dict[str, Any],
    quantity: int,
    *,
    at: datetime | None = None,
) -> str:
    """Credit a whole order once and return its original arrival timestamp.

    The receipt lives beside the assets in the same atomic wallet save. It is
    retained after consumption and independently of the short delivery history,
    so retrying a failed queue update cannot grant the items again.
    """
    identifier = str(order_id or "").strip()
    if not identifier:
        raise ValueError("delivery order needs an id")
    now = at or datetime.now()
    with _LOCK:
        content = _load(data_dir)
        wallet = _wallet(content, persona)
        receipts = wallet.setdefault("received_deliveries", {})
        if not isinstance(receipts, dict):
            raise ValueError("invalid delivery receipts")
        if identifier in receipts:
            stamp = receipts[identifier]
            if not isinstance(stamp, str) or not stamp:
                raise ValueError("invalid delivery receipt")
            return stamp
        items = [_possession_entry(goods, "delivery", now)
                 for _ in range(max(1, int(quantity or 1)))]
        wallet["possessions"] = list(wallet.get("possessions") or []) + items
        stamp = now.isoformat(timespec="seconds")
        receipts[identifier] = stamp
        orders = wallet.get("delivery_orders") or []
        for order in orders:
            if order.get("id") == identifier:
                order["delivered_at"] = stamp
        # Pending paid orders are never pruned; only completed history is bounded.
        if orders:
            completed = [order for order in orders if order.get("delivered_at") and order.get("id") != identifier]
            completed.extend(order for order in orders if order.get("id") == identifier)
            wallet["delivery_orders"] = (
                [order for order in orders if not order.get("delivered_at")]
                + completed[-60:]
            )
        _save(data_dir, content)
        return stamp


def delivery_orders(data_dir: Path, persona: str, *, delivered: bool = False) -> list[dict[str, Any]]:
    """Read pending or completed wallet-backed orders for one persona."""
    with _LOCK:
        wallet = _wallet(_load(data_dir), persona)
        return [order for order in wallet.get("delivery_orders") or []
                if isinstance(order, dict) and bool(order.get("delivered_at")) == delivered]


def set_goal(
    data_dir: Path,
    persona: str,
    name: str,
    target: float,
    *,
    wish: str = "",
    at: datetime | None = None,
) -> dict[str, Any]:
    goal_name = str(name or "").strip()[:40]
    target_value = round(float(target or 0.0), 2)
    if not goal_name:
        return {"ok": False, "error": "目标名称不能为空"}
    if not isfinite(target_value) or target_value <= 0:
        return {"ok": False, "error": "目标金额必须大于 0"}
    now = at or datetime.now()
    with _LOCK:
        content = _load(data_dir)
        wallet = _wallet(content, persona)
        goal = {
            "id": uuid.uuid4().hex,
            "name": goal_name,
            "wish": str(wish or "").strip()[:120],
            "target": target_value,
            "created_at": now.isoformat(timespec="seconds"),
            "fulfilled": False,
            "requested_at": "",
        }
        wallet["goal"] = goal
        result = _goal_info(goal, round(float(wallet.get("balance") or 0.0), 2))
        _save(data_dir, content)
    return {"ok": True, "goal": result}


def clear_goal(data_dir: Path, persona: str) -> dict[str, Any]:
    with _LOCK:
        content = _load(data_dir)
        wallet = _wallet(content, persona)
        cleared = isinstance(wallet.get("goal"), dict)
        wallet["goal"] = None
        _save(data_dir, content)
    return {"ok": True, "cleared": cleared}


def mark_goal_requested(
    data_dir: Path, persona: str, *, at: datetime | None = None
) -> dict[str, Any]:
    now = at or datetime.now()
    with _LOCK:
        content = _load(data_dir)
        wallet = _wallet(content, persona)
        goal = wallet.get("goal")
        if not isinstance(goal, dict):
            return {"ok": False, "error": "没有存款目标"}
        goal["requested_at"] = now.isoformat(timespec="seconds")
        result = _goal_info(goal, round(float(wallet.get("balance") or 0.0), 2))
        _save(data_dir, content)
    return {"ok": True, "goal": result}


def fulfill_goal(
    data_dir: Path, persona: str, *, at: datetime | None = None,
    pending_action_id: str = "",
    pending_wish: dict | None = None,
) -> dict[str, Any]:
    """Spend the saved target amount and mark the goal fulfilled."""
    now = at or datetime.now()
    with _LOCK:
        content = _load(data_dir)
        wallet = _wallet(content, persona)
        receipts = _pending_action_receipts(wallet) if pending_action_id else {}
        if pending_action_id in receipts:
            return receipts[pending_action_id]
        goal = wallet.get("goal")
        balance_value = round(float(wallet.get("balance") or 0.0), 2)
        if pending_wish is not None and not wish_matches_goal(pending_wish, _goal_info(goal, balance_value)):
            return {"ok": False, "stale": True, "error": "存款目标已变更，这个愿望入口已失效"}
        if not isinstance(goal, dict):
            return {"ok": False, "error": "没有存款目标"}
        if bool(goal.get("fulfilled")):
            return {"ok": False, "error": "这个愿望已经实现过了"}
        target = round(float(goal.get("target") or 0.0), 2)
        if not isfinite(target) or target <= 0 or balance_value < target:
            return {
                "ok": False,
                "error": "她还没攒够钱",
                "balance": balance_value,
                "target": target,
            }
        wallet["balance"] = round(balance_value - target, 2)
        _append_transaction(
            wallet,
            {
                "at": now.isoformat(timespec="seconds"),
                "amount": -target,
                "reason": f"实现愿望：{goal.get('name') or ''}",
                "kind": "wish",
            }
        )
        goal["fulfilled"] = True
        goal["fulfilled_at"] = now.isoformat(timespec="seconds")
        wallet["goal"] = goal
        possessions = wallet.get("possessions") or []
        possessions.append(
            {
                "id": str(goal.get("name") or "wish"),
                "name": str(goal.get("name") or "愿望"),
                "wish": str(goal.get("wish") or ""),
                "category": "愿望",
                "price": target,
                "source": "wish",
                "at": now.isoformat(timespec="seconds"),
            }
        )
        wallet["possessions"] = possessions
        result = {
            "ok": True,
            "amount": target,
            "balance": wallet["balance"],
            "goal": _goal_info(goal, wallet["balance"]),
        }
        if pending_action_id:
            receipts[pending_action_id] = {**result, "kind": "wish"}
        _save(data_dir, content)
        return result


def _minutes(value: Any) -> int | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        hour, minute = text.split(":", 1)
        return int(hour) * 60 + int(minute)
    except (TypeError, ValueError):
        return None


def _timeline_items(plan: Any) -> list[Any]:
    timeline = getattr(plan, "timeline", None)
    if timeline is None and isinstance(plan, dict):
        timeline = plan.get("timeline")
    return list(timeline or [])


def _segment_fields(item: Any) -> tuple[str, Any, Any]:
    if isinstance(item, dict):
        return (
            str(item.get("activity") or ""),
            item.get("start"),
            item.get("end"),
        )
    return (
        str(getattr(item, "activity", "") or ""),
        getattr(item, "start", ""),
        getattr(item, "end", ""),
    )


def _place_fields(item: Any) -> tuple[str, str]:
    """``(location, state)`` of a timeline segment; ``""`` when the plan does not say."""
    if isinstance(item, dict):
        return str(item.get("location") or "").strip(), str(item.get("state") or "").strip()
    return str(getattr(item, "location", "") or "").strip(), str(getattr(item, "state", "") or "").strip()


def _at_home(location: str) -> bool:
    """A room of her own home (「一楼·浴室」「家里」「卧室」); restaurants and canteens are not."""
    if not location:
        return False
    if _HOME_PREFIX_RE.match(location):
        return True
    return location in HOME_ROOM_WORDS


def _meal_kind(activity: str, location: str, start: int, state: str = "") -> str:
    """``breakfast``/``lunch``/``dinner`` when this segment is (making or eating) a meal, else ``""``."""
    if state == "transit":
        return ""  # 「坐公交去市区，中午想出门吃一顿」是路上，饭在下一段
    text = _MEAL_AS_TIME_RE.sub("", activity)  # 「午饭后散步」只是拿饭点当时间
    for phrase in NOT_MEAL_PHRASES + NOT_EATING_PHRASES:
        text = text.replace(phrase, "")
    named = ""
    if any(word in text for word in BREAKFAST_WORDS):
        named = "breakfast"
    elif any(word in text for word in LUNCH_WORDS):
        named = "lunch"
    elif any(word in text for word in DINNER_WORDS):
        named = "dinner"
    eating = bool(EATING_RE.search(text)) or any(word in text for word in MEAL_WORDS)
    if not (named or eating):
        return ""
    shopping = any(place in location for place in SHOPPING_PLACES) or any(verb in text for verb in SHOPPING_VERBS)
    if shopping and "吃" not in text:
        return ""  # 「在超市买早餐面包」「去菜市场买晚饭的菜」
    if not named and any(word in text for word in SNACK_WORDS) and not any(word in text for word in MEAL_WORDS):
        return ""  # 「窝在沙发上吃草莓」是零嘴，不是一顿饭
    if not named and any(word in text for word in RECALL_WORDS):
        return ""
    if named:
        return named
    for kind, until in MEAL_SLOTS:
        if start < until:
            return kind
    return "dinner"


def _is_transport(activity: str, location: str, state: str) -> bool:
    if not any(word in activity for word in TRANSPORT_WORDS):
        return False
    if not location:
        return True  # 旧日程没写地点：照字面算
    if _at_home(location):
        return False  # 在玄关换鞋出门、在浴室冲掉出门沾的冷气
    if state == "transit":
        return True
    # 路上顺手买东西、在店里「结账出门」：只有写明坐了车（地铁、公交、打车）才算
    return any(word in activity for word in TRANSPORT_WORDS if word not in WEAK_TRANSPORT_WORDS)


def work_segments(plan: Any, *, before: datetime | None = None) -> list[dict[str, Any]]:
    """Return completed work segments, optionally only those ending before ``before``."""
    before_minutes = None
    if before is not None:
        before_minutes = before.hour * 60 + before.minute
    segments: list[dict[str, Any]] = []
    for item in _timeline_items(plan):
        activity, start_text, end_text = _segment_fields(item)
        if not any(word in activity for word in WORK_KEYWORDS):
            continue
        start = _minutes(start_text)
        end = _minutes(end_text)
        if start is None or end is None or end <= start:
            continue
        if before_minutes is not None and end > before_minutes:
            continue
        item_id = (
            str(item.get("id") or "")
            if isinstance(item, dict)
            else str(getattr(item, "id", "") or "")
        )
        key = item_id or f"{start_text}-{end_text}-{activity}"
        segments.append(
            {
                "key": key,
                "activity": activity,
                "start": start,
                "end": end,
                "minutes": min(end - start, 16 * 60),
            }
        )
    return segments


_SPLIT_SUFFIX_RE = re.compile(r"(?:~b\d*)+$")
# 她自己花的钱：日常消费和商店购物都计入每日花费上限，送主人的礼物不算
SELF_SPEND_KINDS = frozenset({"spend", "purchase"})


MILK_TEA_PRICE = 15.0


def can_buy_milk_tea(data_dir: Path, persona: str, day: str, reserve: float) -> bool:
    with _LOCK:
        wallet = _wallet(_load(data_dir), persona)
        return (
            float(wallet.get("balance") or 0) >= reserve + MILK_TEA_PRICE
            and f"{day}::care-order" not in (wallet.get("settled_expense_segments") or [])
        )


def expense_segments(
    plan: Any,
    *,
    before: datetime | None = None,
    breakfast: float = 8.0,
    lunch: float = 18.0,
    dinner: float = 22.0,
    transport: float = 4.0,
) -> list[dict[str, Any]]:
    """Return completed meal/transport expense segments for a plan."""
    before_minutes = None
    if before is not None:
        before_minutes = before.hour * 60 + before.minute
    costs = {
        "breakfast": max(0.0, float(breakfast)),
        "lunch": max(0.0, float(lunch)),
        "dinner": max(0.0, float(dinner)),
        "transport": max(0.0, float(transport)),
    }
    labels = {
        "breakfast": "早餐",
        "lunch": "午餐",
        "dinner": "晚餐",
        "transport": "出行",
    }
    segments: list[dict[str, Any]] = []
    seen: set[str] = set()
    meals: dict[str, dict[str, Any]] = {}
    for item in _timeline_items(plan):
        activity, start_text, end_text = _segment_fields(item)
        location, state = _place_fields(item)
        start = _minutes(start_text)
        end = _minutes(end_text)
        if start is None or end is None or end <= start:
            continue
        if before_minutes is not None and end > before_minutes:
            continue
        item_id = (
            str(item.get("id") or "")
            if isinstance(item, dict)
            else str(getattr(item, "id", "") or "")
        )
        if item_id.startswith("care-"):
            # Daily id survives both a split order and a later rewrite of today's plan.
            if item_id.startswith("care-order-") and "care-order" not in seen:
                seen.add("care-order")
                segments.append({
                    "key": "care-order", "kind": "milk_tea", "label": "奶茶外卖",
                    "activity": activity, "cost": MILK_TEA_PRICE, "ids": ["care-order"],
                })
            continue
        kind = _meal_kind(activity, location, start, state)
        if (
            kind == "lunch" and "breakfast" not in meals and start < LATE_BREAKFAST_UNTIL
            and _meal_kind(activity, location, 0, state) == "breakfast"
        ):
            # 一顿没写是哪顿的饭，十点半后才吃、当天又还没吃早饭：是晚起的早饭（12-05「10:50 做小米粥配咸鸭蛋」），
            # 不然真正的午饭（日料店寿司）会被并进这一顿不收钱
            kind = "breakfast"
        if not kind and _is_transport(activity, location, state):
            kind = "transport"
        if not kind:
            continue
        if kind == "transport":
            cost = transport_modes.cost_for(activity, costs["transport"])
        else:
            cost = costs[kind]
        if cost <= 0:
            continue
        # 插入活动会把一段饭/出行切成 id 与 id~b 两截，按原 id 只收一次钱
        base_id = _SPLIT_SUFFIX_RE.sub("", item_id)
        key = base_id or f"{start_text}-{end_text}-{activity}"
        if kind in meals:
            # 同一顿饭的「做」和「吃」两段（「把剩菜热一热，简单解决晚餐」+「在餐厅吃完晚饭」）只收一次；
            # 记下这些段，旧版按段结算过的那一段也能认出来
            meals[kind]["ids"].append(key)
            continue
        if key in seen:
            continue
        seen.add(key)
        segment = {
            "key": key,
            "kind": kind,
            "label": labels[kind],
            "activity": activity,
            "cost": round(cost, 2),
            "ids": [key],
        }
        if kind != "transport":
            meals[kind] = segment
        segments.append(segment)
    return segments


def settle_expense_segments(
    data_dir: Path,
    persona: str,
    day: str,
    plan: Any,
    *,
    before: datetime | None = None,
    breakfast: float = 8.0,
    lunch: float = 18.0,
    dinner: float = 22.0,
    transport: float = 4.0,
    at: datetime | None = None,
) -> dict[str, Any]:
    """Charge completed living-cost segments; balance may go negative (debt)."""
    day_text = str(day or "").strip()
    if not day_text:
        return {
            "amount": 0.0,
            "settled_count": 0,
            "skipped": True,
        }
    segments = expense_segments(
        plan,
        before=before,
        breakfast=breakfast,
        lunch=lunch,
        dinner=dinner,
        transport=transport,
    )
    if not segments:
        return {
            "amount": 0.0,
            "settled_count": 0,
            "skipped": True,
        }
    with _LOCK:
        content = _load(data_dir)
        wallet = _wallet(content, persona)
        settled = {
            str(value)
            for value in wallet.get("settled_expense_segments") or []
        }
        # 2026-12 起按地点和「每顿一次」结算；之前按关键词结算过的日子不按新规则补扣
        # （部署当天会重算昨天：漏收的食堂午饭、家里晚饭不追溯）
        since = str(wallet.get("expense_rules_since") or "")
        if not since:
            since = wallet["expense_rules_since"] = (at.date().isoformat() if at else day_text)
            if settled:
                _save(data_dir, content)
        if day_text < since and settled:
            return {
                "amount": 0.0,
                "settled_count": 0,
                "skipped": True,
                "balance": round(float(wallet.get("balance") or 0.0), 2),
            }
        fresh = [
            segment
            for segment in segments
            if not any(f"{day_text}::{key}" in settled for key in segment.get("ids") or (segment["key"],))
        ]
        if not fresh:
            return {
                "amount": 0.0,
                "settled_count": 0,
                "skipped": True,
                "balance": round(float(wallet.get("balance") or 0.0), 2),
            }
        amount = round(sum(segment["cost"] for segment in fresh), 2)
        wallet["balance"] = round(
            float(wallet.get("balance") or 0.0) - amount, 2
        )
        labels = "、".join(segment["label"] for segment in fresh)
        _append_transaction(
            wallet,
            {
                "at": (at or datetime.now()).isoformat(timespec="seconds"),
                "amount": -amount,
                "reason": f"{day_text} 生活开销（{labels}）",
                "kind": "living",
            }
        )
        wallet["settled_expense_segments"] = sorted(
            [
                *settled,
                *(f"{day_text}::{segment['key']}" for segment in fresh),
            ]
        )
        _save(data_dir, content)
        return {
            "amount": amount,
            "settled_count": len(fresh),
            "skipped": False,
            "balance": wallet["balance"],
        }


def work_minutes(plan: Any, *, before: datetime | None = None) -> int:
    return sum(segment["minutes"] for segment in work_segments(plan, before=before))


def settle_work_segments(
    data_dir: Path,
    persona: str,
    day: str,
    plan: Any,
    *,
    before: datetime | None = None,
    hourly_rate: float = DEFAULT_HOURLY_RATE,
    at: datetime | None = None,
) -> dict[str, Any]:
    """Credit newly completed work segments, idempotent per segment."""
    day_text = str(day or "").strip()
    if not day_text:
        return {
            "amount": 0.0,
            "minutes": 0,
            "settled_count": 0,
            "skipped": True,
        }
    segments = work_segments(plan, before=before)
    if not segments:
        return {
            "amount": 0.0,
            "minutes": 0,
            "settled_count": 0,
            "skipped": True,
        }
    with _LOCK:
        content = _load(data_dir)
        wallet = _wallet(content, persona)
        legacy = {
            str(value) for value in wallet.get("settled_work_dates") or []
        }
        if day_text in legacy:
            return {
                "amount": 0.0,
                "minutes": 0,
                "settled_count": 0,
                "skipped": True,
                "balance": round(float(wallet.get("balance") or 0.0), 2),
            }
        settled = {
            str(value) for value in wallet.get("settled_work_segments") or []
        }
        fresh = [
            segment
            for segment in segments
            if f"{day_text}::{segment['key']}" not in settled
        ]
        if not fresh:
            return {
                "amount": 0.0,
                "minutes": 0,
                "settled_count": 0,
                "skipped": True,
                "balance": round(float(wallet.get("balance") or 0.0), 2),
            }
        minutes = sum(segment["minutes"] for segment in fresh)
        amount = round(
            (minutes / 60.0) * max(0.0, float(hourly_rate)), 2
        )
        if amount > 0:
            wallet["balance"] = round(
                float(wallet.get("balance") or 0.0) + amount, 2
            )
            _append_transaction(
                wallet,
                {
                    "at": (at or datetime.now()).isoformat(timespec="seconds"),
                    "amount": amount,
                    "reason": (
                        f"{day_text} 工作 {minutes} 分钟"
                        f"（{len(fresh)} 段）"
                    ),
                    "kind": "work",
                }
            )
        wallet["settled_work_segments"] = sorted(
            [
                *settled,
                *(f"{day_text}::{segment['key']}" for segment in fresh),
            ]
        )
        _save(data_dir, content)
        return {
            "amount": amount,
            "minutes": minutes,
            "settled_count": len(fresh),
            "skipped": False,
            "balance": round(float(wallet.get("balance") or 0.0), 2),
        }


def settle_work_income(
    data_dir: Path,
    persona: str,
    day: str,
    plan: Any,
    *,
    hourly_rate: float = DEFAULT_HOURLY_RATE,
    at: datetime | None = None,
) -> dict[str, Any]:
    """Backward-compatible full-day settlement wrapper."""
    return settle_work_segments(
        data_dir,
        persona,
        day,
        plan,
        hourly_rate=hourly_rate,
        at=at,
    )


def spent_on(data_dir: Path, persona: str, day: str) -> float:
    """Sum of self-initiated spending (spend + shop purchase) on a given day."""
    prefix = str(day or "").strip()
    if not prefix:
        return 0.0
    with _LOCK:
        wallet = _wallet(_load(data_dir), persona)
    total = 0.0
    for item in wallet.get("transactions") or []:
        if str(item.get("kind") or "") not in SELF_SPEND_KINDS:
            continue
        if str(item.get("at") or "")[:10] != prefix:
            continue
        total += max(0.0, -float(item.get("amount") or 0.0))
    return round(total, 2)


def spend(
    data_dir: Path,
    persona: str,
    amount: float,
    reason: str,
    *,
    kind: str = "spend",
    at: datetime | None = None,
    items: list[dict[str, Any]] | None = None,
    delivery_order: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Commit payment together with immediate assets or a pending delivery."""
    value = round(abs(float(amount or 0.0)), 2)
    if not isfinite(value) or value <= 0:
        return {"ok": False, "error": "金额必须大于 0"}
    now = at or datetime.now()
    with _LOCK:
        content = _load(data_dir)
        wallet = _wallet(content, persona)
        balance_value = round(float(wallet.get("balance") or 0.0), 2)
        if balance_value < value:
            return {
                "ok": False,
                "error": "余额不足",
                "balance": balance_value,
            }
        wallet["balance"] = round(balance_value - value, 2)
        _append_transaction(
            wallet,
            {
                "at": now.isoformat(timespec="seconds"),
                "amount": -value,
                "reason": str(reason or "").strip()[:120] or "日常开销",
                "kind": str(kind or "spend")[:20],
            }
        )
        if items:
            entries = [_possession_entry(item, "purchase", now) for item in items]
            wallet["possessions"] = [*(wallet.get("possessions") or []), *entries]
        if delivery_order is not None:
            order = json.loads(json.dumps(delivery_order, allow_nan=False))
            if (items or not order.get("id") or order.get("persona") != str(persona)
                    or order.get("delivered_at") or order.get("amount") != value):
                raise ValueError("delivery order does not match payment")
            orders = wallet.setdefault("delivery_orders", [])
            if (any(entry.get("id") == order["id"] for entry in orders)
                    or order["id"] in (wallet.get("received_deliveries") or {})):
                raise ValueError("delivery order already exists")
            orders.append(order)
        _save(data_dir, content)
        return {
            "ok": True,
            "amount": value,
            "balance": wallet["balance"],
        }


def format_money(value: float) -> str:
    number = round(float(value or 0.0), 2)
    if number == int(number):
        return f"{int(number)}"
    return f"{number:.2f}"
