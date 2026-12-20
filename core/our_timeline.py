"""The two of them over time: the day they met, getting closer, days celebrated, gifts, his good news.

Some moments are recorded when they happen (``our_timeline.json``: a special
day celebrated, a gift she gave, good news he shared); the rest is read from
where it already lives (the day they met and each relationship level, from
the affection record). The memory panel shows the merged list, and
"this day a year ago" can draw on it.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from astrbot.api import logger

from . import affection
from .jsonio import STATE_LOCK, atomic_write_json

FILE = "our_timeline.json"
MAX_ENTRIES = 200
ICONS = {"met": "🌱", "closer": "💞", "special": "🎂", "gift": "🎁", "news": "🎉"}


def _load(data_dir: Path) -> dict[str, Any]:
    try:
        payload = json.loads((Path(data_dir) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"schema_version": 1, "personas": {}}
    if not isinstance(payload, dict) or not isinstance(payload.get("personas"), dict):
        return {"schema_version": 1, "personas": {}}
    return payload


def add(data_dir: Path, persona: str, kind: str, text: str, now: datetime) -> bool:
    """Record a moment once (the same kind and text on the same day is not repeated)."""
    day = now.date().isoformat()
    clean = " ".join(str(text or "").split())[:80]
    if not clean or kind not in ICONS:
        return False
    with STATE_LOCK:
        payload = _load(data_dir)
        entries = payload["personas"].setdefault(str(persona), [])
        if any(entry.get("date") == day and entry.get("kind") == kind and entry.get("text") == clean for entry in entries):
            return False
        entries.append({"date": day, "kind": kind, "text": clean, "at": now.isoformat(timespec="minutes")})
        payload["personas"][str(persona)] = entries[-MAX_ENTRIES:]
        atomic_write_json(Path(data_dir) / FILE, payload)
    return True


def entries(data_dir: Path, persona: str, now: datetime | None = None) -> list[dict[str, Any]]:
    """Everything, oldest first: ``{"date", "kind", "icon", "text"}``."""
    with STATE_LOCK:
        stored = list(_load(data_dir)["personas"].get(str(persona), []))
    merged = [dict(entry) for entry in stored]
    try:
        info = affection.snapshot(data_dir, persona, now=now)
    except Exception:
        logger.debug("[模拟人生] 读取认识记录失败", exc_info=True)
        info = {}
    if info.get("first_seen") and info.get("score"):
        merged.append({"date": str(info["first_seen"])[:10], "kind": "met", "text": "第一次聊天"})
    for milestone in info.get("milestones") or []:
        merged.append({"date": str(milestone.get("at") or "")[:10], "kind": "closer", "text": f"关系变成了「{milestone.get('level')}」"})
    merged = [entry for entry in merged if entry.get("date")]
    merged.sort(key=lambda entry: (entry["date"], entry.get("at") or ""))
    return [{**entry, "icon": ICONS.get(entry["kind"], "•")} for entry in merged]


def on_day(data_dir: Path, persona: str, day: str) -> list[str]:
    """The moments of one day, as short lines."""
    return [entry["text"] for entry in entries(data_dir, persona) if entry["date"] == day]
