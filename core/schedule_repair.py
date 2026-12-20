"""Small slips in a generated schedule, fixed in place instead of asking for the whole day again.

Every validation error costs a full regeneration. Simulated runs kept failing on things a
person would just correct: availability "busy" (a state, not an availability), a 30-minute
gap between two blocks, a proactive window at 18:40 attached to the 17:00-18:30 block, or the
whole answer wrapped in {"schedule": {...}}. One day failed three times and had no schedule.
Anything bigger (no sleep, half the day missing) is left to the validators as before.
"""

from __future__ import annotations

from typing import Any

from astrbot.api import logger

from .models import AVAILABILITIES, STATES, minute_of_day

LATEST_WAKE = 11 * 60  # a day may start this late and still only lack the night before it
MAX_SEAM = 30  # minutes of gap or overlap closed between neighbours, or at the day's ends

STATE_ALIASES = {
    "work": "busy", "working": "busy", "study": "focus", "studying": "focus", "rest": "available",
    "free": "available", "idle": "available", "relax": "available", "eat": "available", "meal": "available",
    "commute": "transit", "travel": "transit", "commuting": "transit", "asleep": "sleep", "sleeping": "sleep",
    "nap": "sleep", "friends": "social", "party": "social",
}
AVAILABILITY_ALIASES = {
    "busy": "low", "focus": "low", "free": "high", "available": "normal", "open": "high",
    "sleep": "blocked", "unavailable": "blocked", "none": "blocked", "medium": "normal", "mid": "normal",
}
AVAILABILITY_FOR_STATE = {
    "sleep": "blocked", "busy": "low", "focus": "low", "transit": "low", "social": "low", "available": "normal",
}


def _hhmm(minutes: int) -> str:
    return "24:00" if minutes >= 24 * 60 else f"{minutes // 60:02d}:{minutes % 60:02d}"


def _minutes(value: Any) -> int | None:
    try:
        return minute_of_day(str(value or "").strip())
    except (TypeError, ValueError):
        return None


def unwrap(payload: Any, fields: tuple[str, ...]) -> Any:
    """The object holding the schedule fields, one level down when the model wrapped it."""
    if not isinstance(payload, dict) or "timeline" in payload:
        return payload
    for value in payload.values():
        if isinstance(value, dict) and "timeline" in value:
            logger.info("[模拟人生] 日程被包了一层，已拆开")
            merged = {key: val for key, val in payload.items() if key in fields and key not in value}
            return {**value, **merged}
    return payload


def fill_missing(payload: dict) -> None:
    """Empty windows / bonus when only those are missing (a timeline alone is a usable day)."""
    if "timeline" not in payload:
        return
    if "proactive_windows" not in payload:
        payload["proactive_windows"] = []
    if "budget_bonus" not in payload:
        payload["budget_bonus"] = {}


def fix_labels(timeline: list[dict]) -> list[str]:
    fixed = []
    for item in timeline:
        original_state = item.get("state", "available")
        state = str(original_state).strip().lower()
        if state not in STATES:
            new = STATE_ALIASES.get(state, "available")
            fixed.append(f"state {state}→{new}")
            item["state"] = new
        elif original_state != state:
            item["state"] = state  # "Sleep" 只是大小写不对，写回小写
        original_availability = item.get("availability", "")
        availability = str(original_availability).strip().lower()
        if availability not in AVAILABILITIES:
            new = AVAILABILITY_ALIASES.get(availability) or AVAILABILITY_FOR_STATE.get(item["state"], "normal")
            fixed.append(f"availability {availability or '空'}→{new}")
            item["availability"] = new
        elif original_availability != availability:
            item["availability"] = availability
    return fixed


def close_seams(timeline: list[dict]) -> list[str]:
    """Close small gaps and overlaps between neighbours and at 00:00 / 24:00."""
    rows = [(item, _minutes(item.get("start")), _minutes(item.get("end"))) for item in timeline]
    if not rows or any(start is None or end is None for _, start, end in rows):
        return []
    rows.sort(key=lambda row: (row[1], row[2]))
    timeline[:] = [item for item, _, _ in rows]
    fixed = []
    first, first_start, _ = rows[0]
    if 0 < first_start <= MAX_SEAM:
        first["start"] = "00:00"
        fixed.append(f"开头补到 00:00（原 {_hhmm(first_start)}）")
    last, last_start, last_end = rows[-1]
    if last_end == 0 and last_start > 0:
        last["end"] = "24:00"  # 最后一段写成 23:00-00:00，指的就是到午夜
        fixed.append("结尾 00:00 改记为 24:00")
    elif 24 * 60 - MAX_SEAM <= last_end < 24 * 60:
        last["end"] = "24:00"
        fixed.append(f"结尾补到 24:00（原 {_hhmm(last_end)}）")
    for before, after in zip(timeline, timeline[1:]):
        end, start = _minutes(before.get("end")), _minutes(after.get("start"))
        if end is None or start is None or end == start or abs(start - end) > MAX_SEAM:
            continue
        if start > end:
            before["end"] = after["start"]  # a gap: the earlier block runs on
            fixed.append(f"{_hhmm(end)}-{_hhmm(start)} 空档接上")
        elif (_minutes(before.get("start")) or 0) < start:
            before["end"] = after["start"]  # an overlap: the earlier block stops when the next begins
            fixed.append(f"{_hhmm(start)}-{_hhmm(end)} 重叠截掉")
    return fixed


def fill_night(timeline: list[dict]) -> list[str]:
    """The small hours are missing: the day starts at her wake-up although it ends with her in bed.

    Local models start the list at 07:00 almost every time ("timeline 在 00:00-07:00 之间留有空档"),
    or write the night once as 22:30-07:00. Both mean she slept until the first block.
    """
    if len(timeline) < 2:
        return []
    first, last = timeline[0], timeline[-1]
    start, last_start, last_end = _minutes(first.get("start")), _minutes(last.get("start")), _minutes(last.get("end"))
    if start is None or last_start is None or last_end is None:
        return []
    if not MAX_SEAM < start <= LATEST_WAKE or first.get("state") == "sleep" or last.get("state") != "sleep":
        return []
    if last_end < last_start and abs(last_end - start) <= MAX_SEAM:
        last["end"] = "24:00"  # 22:30-07:00 written as one block
    elif last_end != 24 * 60:
        return []
    ids = {str(item.get("id", "")) for item in timeline}
    name = next(name for name in ("night", *(f"night{n}" for n in range(2, 99))) if name not in ids)
    night = {key: value for key, value in last.items() if key in ("location", "room", "kind")}
    night.update(id=name, start="00:00", end=_hhmm(start), activity="睡觉", state="sleep", availability="blocked")
    timeline.insert(0, night)
    return [f"补上 00:00-{_hhmm(start)} 的睡眠"]


def fix_windows(timeline: list[dict], windows: list[dict]) -> list[str]:
    """A window outside its block moves to the block that holds its time, or to its block's start."""
    spans = [(str(item.get("id", "")), _minutes(item.get("start")), _minutes(item.get("end"))) for item in timeline]
    fixed = []
    for window in windows:
        at = _minutes(window.get("at"))
        source = next((span for span in spans if span[0] == str(window.get("source_item_id", ""))), None)
        if at is None or source is None or source[1] is None or source[2] is None:
            continue
        if source[1] <= at < source[2]:
            continue
        holder = next((span for span in spans if span[1] is not None and span[2] is not None and span[1] <= at < span[2]), None)
        if holder is not None:
            window["source_item_id"] = holder[0]
            fixed.append(f"{_hhmm(at)} 的窗口改挂到 {holder[0]}")
        else:
            window["at"] = _hhmm(source[1])
            fixed.append(f"{_hhmm(at)} 的窗口挪到 {_hhmm(source[1])}")
    return fixed


def repair(timeline: list[dict], windows: list[dict]) -> None:
    """Fix the small slips in place; logs what changed."""
    changes = fix_labels(timeline) + close_seams(timeline) + fill_night(timeline) + fix_windows(timeline, windows)
    if changes:
        logger.info("[模拟人生] 日程小问题已自动修正：%s", "；".join(changes))
