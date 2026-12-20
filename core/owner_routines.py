"""The owner's regular commitments: "我每周三晚上打球", "我每天早上 8 点通勤".

Kept from his private messages. While one is on she does not start a
conversation (he is busy), and once a week, after one has finished, the next
message she starts may ask how it went ("打完球了吗"). Rule-based.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any

from astrbot.api import logger

from .jsonio import STATE_LOCK, atomic_write_json

FILE = "owner_routines.json"
MAX_ROUTINES = 12
WEEKDAYS = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}
# part of day -> (start hour, hours it usually lasts)
PARTS = {"早上": (7, 2), "上午": (9, 3), "中午": (12, 1.5), "下午": (14, 3), "傍晚": (17, 2), "晚上": (19, 2.5), "夜里": (22, 2)}
DEFAULT_PART = "晚上"
DEFAULT_LENGTH = 2.0
ACTIVITY = r"(?P<what>[^，,。！!？?\n]{2,14})"
WEEKLY = re.compile(
    r"我(?:一般|通常|基本)?每(?:周|个?星期|个?礼拜)(?P<days>[一二三四五六日天](?:[、和跟到至](?:周|星期|礼拜)?[一二三四五六日天])*)"
    r"(?P<part>早上|上午|中午|下午|傍晚|晚上|夜里)?(?:(?P<hour>\d{1,2})\s*点(?:半)?)?(?:都|要|会|固定)*" + ACTIVITY
)
DAILY = re.compile(
    r"我(?:一般|通常|基本)?每天(?P<part>早上|上午|中午|下午|傍晚|晚上|夜里)?(?:(?P<hour>\d{1,2})\s*点(?:半)?)?(?:都|要|会|固定)*" + ACTIVITY
)
FOLLOW_UP_GAP = timedelta(days=6)  # ask about the same routine at most once a week
ASK_WITHIN = timedelta(hours=3)  # after it ends


def _days(text: str) -> list[int]:
    if "到" in text or "至" in text:
        first, last = WEEKDAYS[text[0]], WEEKDAYS[text[-1]]
        return list(range(first, last + 1)) if first <= last else []
    return sorted({WEEKDAYS[char] for char in text if char in WEEKDAYS})


def _start(part: str | None, hour: str | None) -> tuple[float, float, bool]:
    """``(开始钟点, 时长, 是否已过了午夜)``：「夜里1点」「晚上12点」是第二天凌晨。"""
    start, length = PARTS.get(part or "", PARTS[DEFAULT_PART])
    after_midnight = False
    if hour:
        value = int(hour)
        if part in ("晚上", "夜里") and value == 12:
            value, after_midnight = 0, True
        elif part == "夜里" and value <= 5:
            after_midnight = True
        elif part in ("下午", "傍晚", "晚上", "夜里") and value < 12:
            value += 12
        if 0 <= value < 24:
            start = value
            length = min(length, DEFAULT_LENGTH) if part else DEFAULT_LENGTH
    return float(start), float(length), after_midnight


def _clean(what: str) -> str:
    return what.strip().rstrip("了啊呀的吧哦呢嘛啦～~")


def extract(text: str) -> list[dict[str, Any]]:
    """Regular commitments stated in a message."""
    message = str(text or "").strip()
    if not message or message.startswith("/") or len(message) > 200 or "吗" in message or "?" in message or "？" in message:
        return []
    found = []
    for pattern, weekly in ((WEEKLY, True), (DAILY, False)):
        for match in pattern.finditer(message):
            what = _clean(match.group("what"))
            if len(what) < 2 or what.startswith(("你", "都", "很", "好", "特别", "挺", "超", "比较", "有点", "太")):
                continue  # "我每天都很累" is a feeling, not a commitment
            if not weekly and not (match.group("part") or match.group("hour")):
                continue  # "我每天跑步" says nothing about when
            days = _days(match.group("days")) if weekly else list(range(7))
            if not days:
                continue
            start, length, after_midnight = _start(match.group("part"), match.group("hour"))
            if after_midnight and weekly:
                days = sorted({(day + 1) % 7 for day in days})  # 「周三夜里1点」其实是周四凌晨
            found.append({"days": days, "start": start, "hours": length, "what": what, "text": _clean(match.group(0)[1:])})
    return found


def _load(data_dir: Path) -> dict[str, Any]:
    try:
        payload = json.loads((Path(data_dir) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"schema_version": 1, "routines": []}
    if not isinstance(payload, dict) or not isinstance(payload.get("routines"), list):
        return {"schema_version": 1, "routines": []}
    return payload


def routines(data_dir: Path) -> list[dict[str, Any]]:
    with STATE_LOCK:
        return list(_load(data_dir)["routines"])


def note_message(data_dir: Path, text: str, now: datetime) -> list[dict[str, Any]]:
    found = extract(text)
    if not found:
        return []
    with STATE_LOCK:
        payload = _load(data_dir)
        stored = payload["routines"]
        for routine in found:
            routine["id"] = hashlib.sha1(f"{routine['what']}|{routine['days']}".encode()).hexdigest()[:10]
            routine["at"] = now.isoformat(timespec="minutes")
            # the same activity said again (maybe moved to another day) replaces the old one
            stored = [item for item in stored if item.get("what") != routine["what"]]
            stored.append(routine)
        payload["routines"] = stored[-MAX_ROUTINES:]
        atomic_write_json(Path(data_dir) / FILE, payload)
    for routine in found:
        logger.info("[模拟人生] 记下主人的固定安排：%s", routine["text"])
    return found


def remove(data_dir: Path, routine_id: str) -> bool:
    with STATE_LOCK:
        payload = _load(data_dir)
        kept = [item for item in payload["routines"] if item.get("id") != routine_id]
        if len(kept) == len(payload["routines"]):
            return False
        payload["routines"] = kept
        atomic_write_json(Path(data_dir) / FILE, payload)
    return True


def _span(routine: dict[str, Any], day: datetime) -> tuple[datetime, datetime]:
    start = datetime.combine(day.date(), time(0), tzinfo=day.tzinfo) + timedelta(hours=float(routine["start"]))
    return start, start + timedelta(hours=float(routine["hours"]))


def _spans(routine: dict[str, Any], now: datetime):
    """今天和昨天开始的那一次：跨过午夜的安排（晚上11点打游戏）零点以后还在进行。"""
    for day in (now, now - timedelta(days=1)):
        if day.weekday() in routine.get("days", []):
            yield _span(routine, day)


def busy_with(data_dir: Path, now: datetime) -> dict[str, Any] | None:
    """The routine he is in the middle of, if any."""
    for routine in routines(data_dir):
        if any(start <= now < end for start, end in _spans(routine, now)):
            return routine
    return None


def just_finished(data_dir: Path, now: datetime) -> dict[str, Any] | None:
    """A routine that ended within the last few hours and was not asked about this week."""
    for routine in routines(data_dir):
        if not any(end <= now < end + ASK_WITHIN for _start_at, end in _spans(routine, now)):
            continue
        asked = routine.get("asked_at")
        try:
            if asked and now - datetime.fromisoformat(asked).replace(tzinfo=now.tzinfo) < FOLLOW_UP_GAP:
                continue
        except ValueError:
            pass
        return routine
    return None


def mark_asked(data_dir: Path, routine_id: str, now: datetime) -> None:
    with STATE_LOCK:
        payload = _load(data_dir)
        for item in payload["routines"]:
            if item.get("id") == routine_id:
                item["asked_at"] = now.replace(tzinfo=None).isoformat(timespec="minutes")
        atomic_write_json(Path(data_dir) / FILE, payload)


def care_note(routine: dict[str, Any]) -> str:
    return f"主人每次这个时候{routine['what']}，现在应该刚结束。可以顺带问一句怎么样（累不累、顺不顺利），一句就好。"


def chat_note(data_dir: Path, now: datetime) -> str:
    routine = busy_with(data_dir, now)
    if routine is None:
        return ""
    return f"【主人此刻】按他平时的安排，这会儿他应该在{routine['what']}，回复简短些，不用拉着他聊。"
