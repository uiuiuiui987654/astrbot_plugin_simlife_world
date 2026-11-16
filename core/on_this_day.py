"""'This day a week / a month / a year ago' — small memories she can bring up.

Every day the previous day is boiled down to a line or two in
``day_archive.json`` (kept for 400 days, much longer than the diary): what she
wrote in her diary or the day's small event, and what the owner mentioned
("明天面试"). A private proactive message may then start from one of them, at
most once a day per chat: "去年今天你在准备面试，紧张得一晚上没睡".
"""

from __future__ import annotations

import json
import random
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from astrbot.api import logger

from . import diary, followups, our_timeline
from .jsonio import STATE_LOCK, atomic_write_json

FILE = "day_archive.json"
KEEP_DAYS = 400
LINE_CHARS = 60
CHANCE = 0.35  # of a private proactive message starting from a memory, when one exists
SMALL_EVENT = re.compile(r"今天的小事：(.+)")
# (days back, how she says it); the longest ago that has something wins
ANCHORS = ((365, "去年今天"), (30, "一个月前的今天"), (7, "上周的今天"))
DIARY_SOURCES = ("ai", "outing")  # what she wrote herself, or went out to do


def _load(data_dir: Path) -> dict[str, Any]:
    try:
        payload = json.loads((Path(data_dir) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"schema_version": 1, "personas": {}, "used": {}}
    if not isinstance(payload, dict) or not isinstance(payload.get("personas"), dict):
        return {"schema_version": 1, "personas": {}, "used": {}}
    payload.setdefault("used", {})
    return payload


def _clip(text: str) -> str:
    text = " ".join(str(text or "").split()).rstrip("。.！!～~ ")
    return text if len(text) <= LINE_CHARS else text[: LINE_CHARS - 1] + "…"


def _hers(data_dir: Path, persona: str, day: str) -> list[str]:
    entries = [entry for entry in diary.list_entries(data_dir, persona, limit=diary.MAX_ENTRIES) if entry.get("date") == day]
    lines = [_clip(entry.get("summary")) for entry in entries if entry.get("source") in DIARY_SOURCES and entry.get("summary")]
    for entry in entries:
        found = SMALL_EVENT.search(str(entry.get("summary") or ""))
        if found:
            lines.append(_clip(found.group(1)))
    return lines[:2]


def archive_day(data_dir: Path, persona: str, day: date) -> bool:
    """Remember ``day`` in a line or two; returns whether anything was written."""
    key = day.isoformat()
    hers = _hers(data_dir, persona, key)
    owner = [_clip(item.get("text")) for item in followups.mentioned_on(data_dir, key)][:2]
    ours = [_clip(text) for text in our_timeline.on_day(data_dir, persona, key)][:2]
    if not hers and not owner and not ours:
        return False
    record = {"hers": hers, "owner": owner, "ours": ours}
    with STATE_LOCK:
        payload = _load(data_dir)
        days = payload["personas"].setdefault(str(persona), {})
        if days.get(key) == record:
            return False
        days[key] = record
        oldest = (day - timedelta(days=KEEP_DAYS)).isoformat()
        payload["personas"][str(persona)] = {name: value for name, value in sorted(days.items()) if name > oldest}
        atomic_write_json(Path(data_dir) / FILE, payload)
    return True


def owner_lines_between(data_dir: Path, persona: str, start: str, end: str) -> list[str]:
    """What the owner mentioned from ``start`` to ``end`` (ISO dates, inclusive), as archived."""
    with STATE_LOCK:
        days = _load(data_dir)["personas"].get(str(persona), {})
    return [line for day, entry in sorted(days.items()) if start <= day <= end for line in entry.get("owner", [])]


def _same_day_back(today: date, days: int) -> date:
    if days == 365:
        try:
            return today.replace(year=today.year - 1)
        except ValueError:  # 29 Feb
            return today.replace(year=today.year - 1, day=28)
    if days == 30:
        month, year = (today.month - 1, today.year) if today.month > 1 else (12, today.year - 1)
        try:
            return today.replace(year=year, month=month)
        except ValueError:
            return today - timedelta(days=30)
    return today - timedelta(days=days)


def pick(data_dir: Path, persona: str, today: date) -> dict[str, str] | None:
    """The memory to bring up today, or ``None``: ``{"ago", "date", "text", "who"}``."""
    with STATE_LOCK:
        days = _load(data_dir)["personas"].get(str(persona), {})
    for back, label in ANCHORS:
        then = _same_day_back(today, back).isoformat()
        entry = days.get(then)
        if not entry:
            continue
        if entry.get("ours"):
            return {"ago": label, "date": then, "text": entry["ours"][0], "who": "us"}
        if entry.get("owner"):
            return {"ago": label, "date": then, "text": entry["owner"][0], "who": "owner"}
        if entry.get("hers"):
            return {"ago": label, "date": then, "text": entry["hers"][0], "who": "her"}
    return None


def reason_for(data_dir: Path, umo: str, persona: str, now: datetime, rng: random.Random | None = None) -> dict[str, str] | None:
    """A memory to start today's message from, at most once a day per chat and only sometimes."""
    today = now.date().isoformat()
    with STATE_LOCK:
        if _load(data_dir)["used"].get(umo) == today:
            return None
    memory = pick(data_dir, persona, now.date())
    if memory is None or (rng or random).random() >= CHANCE:
        return None
    return memory


def intent_for(memory: dict[str, str]) -> str:
    if memory["who"] == "us":
        return (
            f"突然想起{memory['ago']}（{memory['date'][5:]}）你们之间的事：{memory['text']}。"
            "可以带点怀念地提一句，像翻到旧照片，不要煽情过头。"
        )
    if memory["who"] == "owner":
        return (
            f"突然想起{memory['ago']}（{memory['date'][5:]}），主人说过「{memory['text']}」。"
            "可以随口提一句，像翻到旧聊天记录那样自然；不知道后来怎样就问问，别像在念备忘录。"
        )
    return (
        f"突然想起{memory['ago']}（{memory['date'][5:]}）自己的事：{memory['text']}。"
        "可以当作一个小回忆随口分享，不用硬和现在联系起来。"
    )


def mark_used(data_dir: Path, umo: str, now: datetime) -> None:
    with STATE_LOCK:
        payload = _load(data_dir)
        payload["used"][umo] = now.date().isoformat()
        atomic_write_json(Path(data_dir) / FILE, payload)
    logger.info("[模拟人生] %s 今天提起了一段往日回忆", umo)
