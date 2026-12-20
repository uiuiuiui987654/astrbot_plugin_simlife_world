from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from .jsonio import STATE_LOCK, atomic_write_json

LOCK = STATE_LOCK  # shared re-entrant lock for all state files (see jsonio)
MAX_SCORE = 1000
DAILY_CAP = 20
LEVELS = (
    (0, "陌生"),
    (100, "眼熟"),
    (250, "熟悉"),
    (450, "亲近"),
    (650, "依赖"),
    (850, "很重要"),
)
ANNIVERSARY_DAYS = (7, 30, 100, 180, 365, 730)
LEDGER_KEEP_DAYS = 400  # 每天的净变化，给周报/月报/年报算「本期 +N」（事件列表只留 60 条）


def next_anniversary(days: int) -> int | None:
    for value in ANNIVERSARY_DAYS:
        if days < value:
            return value
    return None


def _path(data_dir: Path) -> Path:
    return Path(data_dir) / "affection.json"


def _load(data_dir: Path) -> dict[str, Any]:
    path = _path(data_dir)
    if not path.exists():
        return {"schema_version": 1, "personas": {}}
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"schema_version": 1, "personas": {}}
    if not isinstance(content, dict):
        return {"schema_version": 1, "personas": {}}
    content.setdefault("personas", {})
    return content


def _save(data_dir: Path, content: dict[str, Any]) -> None:
    path = _path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(path, content)


def _level(score: int) -> tuple[str, int | None]:
    current = LEVELS[0][1]
    next_score = None
    for threshold, label in LEVELS:
        if score >= threshold:
            current = label
        elif next_score is None:
            next_score = threshold
    return current, next_score


def _event_day(event: Any) -> str:
    return str(event.get("at") or "")[:10] if isinstance(event, dict) else ""


def _note_daily(state: dict[str, Any], moment: datetime, delta: int) -> None:
    """Add ``delta`` to the day's net change; the first time, seed the ledger from the stored events."""
    ledger = state.get("daily_net")
    if not isinstance(ledger, dict):
        ledger = {}
        for event in state.get("events") or []:
            day = _event_day(event)
            if day:
                ledger[day] = ledger.get(day, 0) + int(event.get("points") or 0)
    day = moment.date().isoformat()
    ledger[day] = int(ledger.get(day) or 0) + int(delta)
    oldest = (moment.date() - timedelta(days=LEDGER_KEEP_DAYS)).isoformat()
    state["daily_net"] = {key: value for key, value in sorted(ledger.items()) if key > oldest}


def gained_between(data_dir: Path, persona: str, start: str, end: str) -> int:
    """Net points from ``start`` to ``end`` (ISO dates, inclusive)."""
    with LOCK:
        state = _load(data_dir).get("personas", {}).get(str(persona), {})
    ledger = state.get("daily_net") if isinstance(state.get("daily_net"), dict) else {}
    total = sum(int(value or 0) for day, value in ledger.items() if start <= str(day) <= end)
    # 账本出现之前的日子，退回用存着的事件（最多 60 条）
    for event in state.get("events") or []:
        day = _event_day(event)
        if day and start <= day <= end and day not in ledger:
            total += int(event.get("points") or 0)
    return total


def snapshot(
    data_dir: Path, persona: str, *, now: datetime | None = None
) -> dict[str, Any]:
    moment = now or datetime.now()
    with LOCK:
        content = _load(data_dir)
        state = content.get("personas", {}).get(str(persona), {})
    score = max(0, min(MAX_SCORE, int(state.get("score") or 0)))
    level, next_score = _level(score)
    first_seen = str(state.get("first_seen") or moment.date().isoformat())
    try:
        days_known = (
            moment.date() - datetime.fromisoformat(first_seen).date()
        ).days + 1
    except ValueError:
        days_known = 1
    daily_used = (
        int(state.get("added_today") or 0)
        if str(state.get("date") or "") == moment.date().isoformat()
        else 0
    )
    return {
        "persona": str(persona),
        "score": score,
        "level": level,
        "next_score": next_score,
        "days_known": max(1, days_known),
        "first_seen": first_seen,
        "is_anniversary": days_known in ANNIVERSARY_DAYS,
        "next_anniversary": next_anniversary(days_known),
        "nickname": str(state.get("nickname") or "主人"),
        # what was actually set (panel / command); "" means the persona's own address applies
        "custom_nickname": str(state.get("nickname") or "").strip(),
        "daily_points": max(0, daily_used),
        "daily_cap": DAILY_CAP,
        "daily_remaining": max(0, DAILY_CAP - daily_used),
        "milestones": list(state.get("milestones") or [])[-20:],
        "events": list(state.get("events") or [])[-20:],
    }


def set_nickname(
    data_dir: Path,
    persona: str,
    nickname: str,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    value = str(nickname or "").strip()[:12]
    if not value:
        return {"ok": False, "error": "称呼不能为空"}
    moment = now or datetime.now()
    with LOCK:
        content = _load(data_dir)
        personas = content.setdefault("personas", {})
        state = personas.setdefault(
            str(persona),
            {
                "score": 0,
                "added_today": 0,
                "date": moment.date().isoformat(),
                "first_seen": moment.date().isoformat(),
                "events": [],
                "milestones": [],
            },
        )
        state["nickname"] = value
        _save(data_dir, content)
    return {"ok": True, "nickname": value}


def add(
    data_dir: Path,
    persona: str,
    points: int,
    reason: str,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    moment = now or datetime.now()
    day = moment.date().isoformat()
    value = int(points or 0)
    if value <= 0:
        return snapshot(data_dir, persona)
    with LOCK:
        content = _load(data_dir)
        personas = content.setdefault("personas", {})
        state = personas.setdefault(
            str(persona),
            {
                "score": 0,
                "added_today": 0,
                "date": day,
                "first_seen": day,
                "events": [],
                "milestones": [],
            },
        )
        state.setdefault("first_seen", day)
        state.setdefault("milestones", [])
        if str(state.get("date") or "") != day:
            state["date"] = day
            state["added_today"] = 0
        remaining = max(0, DAILY_CAP - int(state.get("added_today") or 0))
        applied = min(value, remaining)
        if applied > 0:
            old_score = int(state.get("score") or 0)
            old_level, _ = _level(old_score)
            state["score"] = max(
                0, min(MAX_SCORE, old_score + applied)
            )
            state["added_today"] = int(state.get("added_today") or 0) + applied
            new_level, _ = _level(int(state["score"]))
            milestones = state.get("milestones") or []
            # 掉下去又涨回来时，同一个阶段不再记一次
            if new_level != old_level and not any(
                isinstance(item, dict) and item.get("level") == new_level for item in milestones
            ):
                milestones.append(
                    {
                        "at": moment.isoformat(timespec="seconds"),
                        "level": new_level,
                        "score": int(state["score"]),
                    }
                )
                state["milestones"] = milestones[-20:]
            _note_daily(state, moment, applied)
            events = state.get("events") or []
            events.append(
                {
                    "at": moment.isoformat(timespec="seconds"),
                    "points": applied,
                    "reason": str(reason or "")[:80],
                }
            )
            state["events"] = events[-60:]
            _save(data_dir, content)
    return snapshot(data_dir, persona, now=moment)


CHAT_DAILY_CAP = 8
CHAT_REASON = "私聊聊天"
HURT_POINTS = 3
WARM = re.compile(r"谢谢|谢啦|辛苦了|想你|喜欢你|爱你|晚安|早安|抱抱|摸摸|乖|好厉害|真棒|好看|好可爱|陪你|别累着|早点休息")
IDLE = re.compile(r"^(?:嗯+|哦+|噢+|好+|行|ok|OK|收到|知道了|哈+|[。.！!？?~～…]+)$")


def note_chat(data_dir: Path, persona: str, text: str, *, hurt: bool = False, now: datetime | None = None) -> int:
    """Points for one of his private messages; returns the change.

    Chatting every day on QQ used to earn nothing — only panel taps did — so after nine days
    of daily chats the score was still 71 and every reply was told "你们还比较生疏". A real
    exchange is +1 (a warm one +2), at most ``CHAT_DAILY_CAP`` a day; a harsh one costs a little.
    """
    message = str(text or "").strip()
    if not message or message.startswith("/"):
        return 0
    moment = now or datetime.now()
    day = moment.date().isoformat()
    if hurt:
        with LOCK:
            content = _load(data_dir)
            state = content.setdefault("personas", {}).setdefault(str(persona), {"score": 0, "events": [], "milestones": [], "first_seen": day})
            before = int(state.get("score") or 0)
            state["score"] = max(0, before - HURT_POINTS)
            _note_daily(state, moment, state["score"] - before)
            events = state.get("events") or []
            events.append({"at": moment.isoformat(timespec="seconds"), "points": state["score"] - before, "reason": "被说了重话"})
            state["events"] = events[-60:]
            _save(data_dir, content)
        return int(state["score"]) - before
    if IDLE.match(message) or len(message) < 3:
        return 0
    with LOCK:
        content = _load(data_dir)
        state = content.get("personas", {}).get(str(persona), {})
        used = int(state.get("chat_today") or 0) if str(state.get("chat_date") or "") == day else 0
    if used >= CHAT_DAILY_CAP:
        return 0
    points = min(CHAT_DAILY_CAP - used, 2 if WARM.search(message) else 1)
    before = snapshot(data_dir, persona, now=moment)["score"]
    after = add(data_dir, persona, points, CHAT_REASON, now=moment)["score"]
    with LOCK:
        content = _load(data_dir)
        state = content.setdefault("personas", {}).setdefault(str(persona), {})
        state["chat_date"], state["chat_today"] = day, used + points
        _save(data_dir, content)
    return after - before


def format_status(data_dir: Path, persona: str) -> str:
    info = snapshot(data_dir, persona)
    lines = [
        f"好感度：{info['score']} / {MAX_SCORE} · {info['level']}",
        f"认识第 {info['days_known']} 天。",
        f"称呼：{info.get('nickname') or '主人'}。",
    ]
    if info.get("is_anniversary"):
        lines.append(f"今天是认识第 {info['days_known']} 天纪念日。")
    elif info.get("next_anniversary"):
        lines.append(
            f"下一个纪念日：认识第 {info['next_anniversary']} 天。"
        )
    if info.get("next_score"):
        lines.append(f"距离下一阶段：{max(0, info['next_score'] - info['score'])} 点")
    milestones = info.get("milestones") or []
    if milestones:
        latest = milestones[-1]
        lines.append(f"最近关系变化：进入「{latest.get('level')}」")
    events = info.get("events") or []
    for event in events[-3:]:
        lines.append(f"+{event.get('points')} · {event.get('reason')}")
    return "\n".join(lines)
