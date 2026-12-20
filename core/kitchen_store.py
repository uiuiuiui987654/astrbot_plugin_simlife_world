"""The fridge and completed cooking share one atomic save."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

FRIDGE_FILE = "fridge_inventory.json"
HISTORY_FILE = "cooking_history.json"
MAX_HISTORY = 50

# Portions used by the cooking menu and the actual fridge deduction.
_PORTIONS_BY_UNIT = {"克": 150.0, "g": 150.0, "毫升": 100.0, "ml": 100.0, "片": 2.0, "朵": 3.0}


def use_amount(quantity: float, unit: str, share: float = 1.0) -> float:
    return round(min(quantity, _PORTIONS_BY_UNIT.get(unit, 1.0) * share), 2)


class KitchenDataError(OSError):
    """Existing kitchen data cannot safely be replaced."""


def _read(path: Path, fallback: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return fallback
    except (OSError, ValueError, UnicodeError) as exc:
        raise KitchenDataError("厨房数据读取失败，操作已停止，请检查数据文件或恢复备份") from exc


def _records(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, dict) for item in value)


def _receipt(value: Any) -> bool:
    return (
        isinstance(value, dict) and value.get("ok") is True
        and isinstance(value.get("dish"), dict) and isinstance(value["dish"].get("name"), str)
        and isinstance(value.get("taste"), dict) and isinstance(value["taste"].get("score"), int)
        and isinstance(value.get("consumed"), list) and isinstance(value.get("missing"), list)
    )


def load_fridge(data_dir: Path, *, starter: list[dict] | None = None) -> dict[str, Any]:
    payload = _read(Path(data_dir) / FRIDGE_FILE, {"ingredients": starter or []})
    if (
        not isinstance(payload, dict) or not isinstance(payload.get("ingredients"), list)
        or ("cooking_history" in payload and not _records(payload["cooking_history"]))
        or not isinstance(payload.get("cooking_receipts", {}), dict)
        or any(not _receipt(item) for item in payload.get("cooking_receipts", {}).values())
        or not isinstance(payload.get("stock_receipts", []), list)
        or any(not isinstance(item, str) or not item for item in payload.get("stock_receipts", []))
    ):
        raise KitchenDataError("厨房数据结构异常，操作已停止，请检查数据文件或恢复备份")
    return payload


def load_food_state(data_dir: Path) -> dict[str, Any]:
    payload = _read(Path(data_dir) / "food_state.json", {})
    if not isinstance(payload, dict) or any(
        not isinstance(payload.get(key, {}), dict) for key in ("menus", "applied", "shopping_requests")
    ) or any(
        not _records(payload.get(key, [])) for key in ("log", "shopping", "pending_stock")
    ):
        raise KitchenDataError("餐饮日程记录格式异常，请检查数据文件或恢复备份")
    for requests in payload.get("shopping_requests", {}).values():
        if not isinstance(requests, dict) or any(
            not name or not isinstance(stamp, str) for name, stamp in requests.items()
        ):
            raise KitchenDataError("食材采购清单格式异常，请检查数据文件或恢复备份")
    return payload


def history_from(data_dir: Path, fridge: dict[str, Any]) -> list[dict[str, Any]]:
    if "cooking_history" in fridge:
        return fridge["cooking_history"]
    records = _read(Path(data_dir) / HISTORY_FILE, [])
    if not _records(records):
        raise KitchenDataError("做饭记录结构异常，操作已停止，请检查数据文件或恢复备份")
    return records


def history(data_dir: Path) -> list[dict[str, Any]]:
    return history_from(data_dir, load_fridge(data_dir))[-MAX_HISTORY:]


def append_cook(
    payload: dict[str, Any], history: list[dict[str, Any]], record: dict[str, Any], usage: dict[str, Any],
) -> None:
    completed = {key: value for key, value in record.items() if key != "result"}
    completed.update({"used": usage["used"], "missing": usage["missing"]})
    payload["cooking_history"] = [*history, completed][-MAX_HISTORY:]
    if usage["used"] and record.get("scheduled_meal"):
        payload.setdefault("stock_receipts", []).append(record["scheduled_meal"]["id"])
    identifier = record.get("request_id")
    if identifier:
        result = {**record["result"], "consumed": usage["used"], "missing": usage["missing"]}
        # Retain receipts beyond the short history: an old request must never cook twice.
        payload.setdefault("cooking_receipts", {})[identifier] = result
