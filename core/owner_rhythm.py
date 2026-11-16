"""When the owner is usually up and when he usually goes quiet for the night.

The first and last private message of each of his days (a day runs from 05:00
to 05:00, so a 1 a.m. message still belongs to the evening before) are kept for
three weeks. With five days or more, the medians give his usual waking and
sleeping time:

* inside his usual night she does not start conversations (her own good-night
  message and an explicit wake-up are not affected);
* shortly after he usually wakes, a morning message is scheduled in private chats.
"""

from __future__ import annotations

import json
import statistics
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any

from .jsonio import STATE_LOCK, atomic_write_json

FILE = "owner_rhythm.json"
KEEP_DAYS = 21
MIN_DAYS = 5
DAY_STARTS = 5 * 60  # minutes; before this a message belongs to the previous day
MARGIN = 30  # minutes kept clear after his usual last message and before his usual first
MORNING_DELAY = 15  # minutes after he usually wakes


def _day_and_minute(now: datetime) -> tuple[str, int]:
    minute = now.hour * 60 + now.minute
    if minute < DAY_STARTS:
        return (now.date() - timedelta(days=1)).isoformat(), minute + 24 * 60
    return now.date().isoformat(), minute


def _load(data_dir: Path) -> dict[str, Any]:
    try:
        payload = json.loads((Path(data_dir) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"schema_version": 1, "sessions": {}}
    if not isinstance(payload, dict) or not isinstance(payload.get("sessions"), dict):
        return {"schema_version": 1, "sessions": {}}
    return payload


def record(data_dir: Path, umo: str, now: datetime) -> timedelta | None:
    """Note one message from the owner; returns how long he had been away (``None`` the first time)."""
    day, minute = _day_and_minute(now)
    with STATE_LOCK:
        payload = _load(data_dir)
        last_seen = payload.setdefault("last_seen", {})
        previous = last_seen.get(umo)
        last_seen[umo] = now.isoformat(timespec="minutes")
        days = payload["sessions"].setdefault(umo, {})
        entry = days.get(day)
        if entry is None:
            days[day] = {"first": minute, "last": minute}
        else:
            entry["first"], entry["last"] = min(entry["first"], minute), max(entry["last"], minute)
        oldest = (now.date() - timedelta(days=KEEP_DAYS)).isoformat()
        payload["sessions"][umo] = {key: value for key, value in sorted(days.items()) if key >= oldest}
        atomic_write_json(Path(data_dir) / FILE, payload)
    away = _since(previous, now)
    return away


def _since(stamp: Any, now: datetime) -> timedelta | None:
    try:
        then = datetime.fromisoformat(str(stamp))
    except ValueError:
        return None
    if then.tzinfo is None and now.tzinfo is not None:
        then = then.replace(tzinfo=now.tzinfo)
    return now - then


def last_seen(data_dir: Path, umo: str) -> str:
    with STATE_LOCK:
        return str(_load(data_dir).get("last_seen", {}).get(umo) or "")


def away_for(data_dir: Path, umo: str, now: datetime) -> timedelta | None:
    """How long since his last private message here (``None`` if never seen)."""
    return _since(last_seen(data_dir, umo), now)


def spoke_today(data_dir: Path, umo: str, now: datetime) -> bool:
    """Whether he has written anything since this morning's 05:00."""
    day, _ = _day_and_minute(now)
    with STATE_LOCK:
        return day in _load(data_dir)["sessions"].get(umo, {}) and day == now.date().isoformat()


def estimate(data_dir: Path, umo: str, now: datetime) -> dict[str, Any] | None:
    """``{"wake", "sleep", "days"}`` in minutes after midnight (sleep may be past 24:00), or ``None``."""
    today, _ = _day_and_minute(now)
    with STATE_LOCK:
        days = _load(data_dir)["sessions"].get(umo, {})
    # today is unfinished: its "last" is not his bedtime yet
    finished = [entry for day, entry in days.items() if day < today]
    if len(finished) < MIN_DAYS:
        return None
    return {
        "wake": int(statistics.median(entry["first"] for entry in finished)),
        "sleep": int(statistics.median(entry["last"] for entry in finished)),
        "days": len(finished),
    }


def clock(minutes: int) -> str:
    minutes %= 24 * 60
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def usually_asleep(data_dir: Path, umo: str, now: datetime) -> bool:
    """Whether ``now`` falls in his usual night (with a margin on both sides)."""
    rhythm = estimate(data_dir, umo, now)
    if rhythm is None:
        return False
    quiet_from = rhythm["sleep"] + MARGIN
    quiet_until = rhythm["wake"] - MARGIN
    _, minute = _day_and_minute(now)
    # minutes on the "5:00 to 29:00" scale; his night is [quiet_from, 24h + quiet_until)
    return minute >= quiet_from or minute < quiet_until


def morning_time(data_dir: Path, umo: str, now: datetime) -> datetime | None:
    """Today's moment for a good-morning message, if his rhythm is known and it is still ahead."""
    rhythm = estimate(data_dir, umo, now)
    if rhythm is None:
        return None
    minute = rhythm["wake"] + MORNING_DELAY
    if minute >= 24 * 60:
        return None
    moment = datetime.combine(now.date(), time(minute // 60, minute % 60), tzinfo=now.tzinfo)
    return moment if moment > now else None


def sessions(data_dir: Path) -> list[str]:
    with STATE_LOCK:
        return list(_load(data_dir)["sessions"])


def describe(data_dir: Path, umo: str, now: datetime) -> str:
    rhythm = estimate(data_dir, umo, now)
    if rhythm is None:
        return ""
    return f"通常 {clock(rhythm['wake'])} 左右开始说话，{clock(rhythm['sleep'])} 左右没动静（近 {rhythm['days']} 天）"
