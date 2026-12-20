"""How often, and how heavily, the plugin calls models — and an optional daily cap.

Every call made through the schedule generator or the proactive-message writer
is counted per day and per purpose (schedule, proactive message, panel
interaction …): calls, failures, characters in and out, tokens when the
provider reports them, and seconds. ``model_usage.json`` keeps 30 days.

``cost_settings.daily_call_limit`` caps the calls of a day. Schedules and the
long-term plan are always allowed — without them nothing works — while the
optional extras (proactive messages, panel interactions, detecting plans in
chat, new acquaintances) stop until the next day.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, tzinfo
from pathlib import Path
from typing import Any

from astrbot.api import logger

from .jsonio import STATE_LOCK, atomic_write_json

FILE = "model_usage.json"
KEEP_DAYS = 30

# session-id prefix -> purpose
PURPOSES: tuple[tuple[str, str], ...] = (
    ("daily_", "日程"),
    ("long_term_", "长期安排"),
    ("new_character_", "新角色"),
    ("chat_schedule_", "聊天约定识别"),
    ("interaction_", "面板互动"),
    ("schedule_decision_", "面板互动"),
    ("proactive_message::", "主动消息"),
    ("chat_digest_", "聊天回顾"),
    ("diary_", "日记"),
    ("chat_rewrite::", "回复重写"),
    ("persona_builder::", "人格生成"),
    ("cook_custom::", "自制菜品"),
    # 群里看不懂的词上网查到后压成两三句话（以前落在「其他」里，面板上看不出是什么）
    ("knowledge::", "查资料"),
)
ESSENTIAL = frozenset({"日程", "长期安排"})
OTHER = "其他"

# The plugin's timezone (AstrBot config). Without it, a call made with no ``now`` would be
# counted under the host's local date, which on a UTC host differs from the panel's "today".
_TZ: tzinfo | None = None


def set_timezone(timezone: tzinfo | None) -> None:
    """Count calls made without ``now`` by the date in ``timezone`` (the plugin's, set at start)."""
    global _TZ
    _TZ = timezone


def _now(now: datetime | None) -> datetime:
    if now is not None:
        return now
    return datetime.now(_TZ) if _TZ is not None else datetime.now()


class DailyLimitReached(RuntimeError):
    """Raised instead of calling the model once the day's cap is used up."""


def purpose_of(session_id: str) -> str:
    for prefix, purpose in PURPOSES:
        if str(session_id).startswith(prefix):
            return purpose
    return OTHER


def _tokens(response: Any) -> tuple[int | None, int | None]:
    """(prompt, completion) tokens when the provider reports them."""
    for holder in (getattr(response, "raw_completion", None), response):
        usage = getattr(holder, "usage", None)
        if usage is None:
            continue
        prompt = getattr(usage, "prompt_tokens", None) or getattr(usage, "input_tokens", None)
        output = getattr(usage, "completion_tokens", None) or getattr(usage, "output_tokens", None)
        if isinstance(prompt, int) or isinstance(output, int):
            return (prompt if isinstance(prompt, int) else None, output if isinstance(output, int) else None)
    return None, None


def _load(data_dir: Path) -> dict[str, Any]:
    try:
        payload = json.loads((Path(data_dir) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"schema_version": 1, "days": {}}
    if not isinstance(payload, dict) or not isinstance(payload.get("days"), dict):
        return {"schema_version": 1, "days": {}}
    return payload


def record(
    data_dir: Path | None,
    session_id: str,
    *,
    prompt_chars: int,
    output_chars: int,
    seconds: float,
    ok: bool,
    response: Any = None,
    now: datetime | None = None,
) -> None:
    if data_dir is None:
        return
    moment = _now(now)
    day = moment.date().isoformat()
    purpose = purpose_of(session_id)
    tokens_in, tokens_out = _tokens(response)
    with STATE_LOCK:
        payload = _load(data_dir)
        days = payload["days"]
        entry = days.setdefault(day, {}).setdefault(
            purpose,
            {"calls": 0, "failures": 0, "prompt_chars": 0, "output_chars": 0, "tokens_in": 0, "tokens_out": 0, "seconds": 0.0},
        )
        entry["calls"] += 1
        entry["failures"] += 0 if ok else 1
        entry["prompt_chars"] += int(prompt_chars)
        entry["output_chars"] += int(output_chars)
        entry["tokens_in"] += tokens_in or 0
        entry["tokens_out"] += tokens_out or 0
        entry["seconds"] = round(entry["seconds"] + seconds, 1)
        oldest = (moment.date() - timedelta(days=KEEP_DAYS)).isoformat()
        payload["days"] = {key: value for key, value in days.items() if key > oldest}
        try:
            atomic_write_json(Path(data_dir) / FILE, payload)
        except OSError as exc:
            logger.debug("[模拟人生] 保存模型调用统计失败：%s", exc)


def calls_on(data_dir: Path, day: str) -> int:
    with STATE_LOCK:
        purposes = _load(data_dir)["days"].get(day, {})
    return sum(int(entry.get("calls") or 0) for entry in purposes.values())


def check(data_dir: Path | None, session_id: str, limit: int, now: datetime | None = None) -> None:
    """Raise :class:`DailyLimitReached` when an optional call would go over today's cap."""
    if data_dir is None or limit <= 0:
        return
    purpose = purpose_of(session_id)
    if purpose in ESSENTIAL:
        return
    day = _now(now).date().isoformat()
    used = calls_on(data_dir, day)
    if used >= limit:
        logger.info("[模拟人生] 今天已调用模型 %s 次（上限 %s），跳过%s", used, limit, purpose)
        raise DailyLimitReached(f"今天的模型调用已达上限（{limit} 次），{purpose}先暂停到明天")


def summary(data_dir: Path, now: datetime, days: int = 7) -> dict[str, Any]:
    """Totals of the last ``days`` days, by purpose (most calls first) and by day."""
    start = (now.date() - timedelta(days=days - 1)).isoformat()
    with STATE_LOCK:
        stored = _load(data_dir)["days"]
    by_purpose: dict[str, dict[str, float]] = {}
    by_day = []
    for day in sorted(stored):
        if day < start:
            continue
        total = 0
        for purpose, entry in stored[day].items():
            bucket = by_purpose.setdefault(
                purpose, {"calls": 0, "failures": 0, "prompt_chars": 0, "output_chars": 0, "tokens_in": 0, "tokens_out": 0, "seconds": 0.0}
            )
            for key in bucket:
                bucket[key] += entry.get(key) or 0
            total += int(entry.get("calls") or 0)
        by_day.append({"date": day, "calls": total})
    purposes = [
        {"purpose": name, **{key: round(value, 1) if key == "seconds" else int(value) for key, value in values.items()}}
        for name, values in sorted(by_purpose.items(), key=lambda item: -item[1]["calls"])
    ]
    today = now.date().isoformat()
    return {
        "days": days,
        "calls": sum(item["calls"] for item in purposes),
        "today": next((item["calls"] for item in by_day if item["date"] == today), 0),
        "purposes": purposes,
        "by_day": by_day,
    }


def daily_limit(config: dict) -> int:
    try:
        return max(0, int((config.get("cost_settings", {}) or {}).get("daily_call_limit", 0) or 0))
    except (TypeError, ValueError):
        return 0


async def text_chat(provider: Any, *, data_dir: Path | None, config: dict, session_id: str, now: datetime | None = None, **kwargs) -> Any:
    """``provider.text_chat`` with the daily cap checked first and the call counted."""
    check(data_dir, session_id, daily_limit(config), now)
    prompt = str(kwargs.get("prompt") or "") + str(kwargs.get("system_prompt") or "")
    started = time.monotonic()
    response = None
    ok = False
    try:
        response = await provider.text_chat(session_id=session_id, **kwargs)
        ok = True
        return response
    finally:
        output = next(
            (getattr(response, name) for name in ("completion_text", "completion", "text", "content")
             if isinstance(getattr(response, name, None), str)),
            "",
        )
        try:
            record(
                data_dir, session_id, prompt_chars=len(prompt), output_chars=len(output),
                seconds=time.monotonic() - started, ok=ok and bool(output.strip()), response=response, now=now,
            )
        except Exception as exc:
            logger.debug("[模拟人生] 记录模型调用失败：%s", exc)
