"""A few lines a day about what they talked about, so it outlives the chat context.

Once a day (at the daily refresh) each private chat's messages since the last
digest are summarised by the model into two or three short lines ("聊了他面试
的事；周末想去爬山；他吐槽同事小王"). The last few days' lines are added to the
chat prompt, so after the conversation history has scrolled out of the model's
window she still knows what was said this week. One model call per chat per day,
and none on days without new messages.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from astrbot.api import logger

from .jsonio import STATE_LOCK, atomic_write_json

FILE = "chat_digest.json"
KEEP_DAYS = 30
SHOWN_DAYS = 3
MAX_MESSAGES = 60
MIN_MESSAGES = 4
MAX_LINE_CHARS = 120
SESSION_PREFIX = "chat_digest_"
PROMPT = (
    "下面是你和主人最近的一段私聊记录。用 2-3 条很短的要点记下聊了什么，方便以后想起来："
    "他说了自己的什么事、你们约了什么、有什么没说完的话题。只写事实，用第三人称「他」称呼主人，"
    "每条不超过 25 个字；没有值得记的就只回「无」。\n\n{history}\n\n只输出要点，每行一条，不要编号以外的任何解释。"
)


def _load(data_dir: Path) -> dict[str, Any]:
    try:
        payload = json.loads((Path(data_dir) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"schema_version": 1, "sessions": {}}
    if not isinstance(payload, dict) or not isinstance(payload.get("sessions"), dict):
        return {"schema_version": 1, "sessions": {}}
    return payload


def _fingerprint(message: dict) -> str:
    return hashlib.sha1(json.dumps(message, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()[:16]


def new_messages(data_dir: Path, umo: str, history: list[dict]) -> list[dict]:
    """The messages after the one the last digest ended with (all of them if it is gone)."""
    with STATE_LOCK:
        last = _load(data_dir)["sessions"].get(umo, {}).get("last_message")
    messages = [item for item in history if isinstance(item, dict) and item.get("role") in ("user", "assistant")]
    if last:
        for index in range(len(messages) - 1, -1, -1):
            if _fingerprint(messages[index]) == last:
                return messages[index + 1:][-MAX_MESSAGES:]
    return messages[-MAX_MESSAGES:]


def parse(reply: str) -> list[str]:
    lines = []
    for raw in str(reply or "").splitlines():
        line = re.sub(r"^\s*(?:[-*•·]|\d+[.、)）])\s*", "", raw).strip()
        if not line or line in ("无", "没有") or line.startswith(("以下", "要点")):
            continue
        lines.append(line[:MAX_LINE_CHARS])
    return lines[:3]


def store(data_dir: Path, umo: str, day: date, lines: list[str], last_message: dict | None) -> None:
    with STATE_LOCK:
        payload = _load(data_dir)
        session = payload["sessions"].setdefault(umo, {"days": {}})
        if lines:
            session["days"][day.isoformat()] = lines
        if last_message is not None:
            session["last_message"] = _fingerprint(last_message)
        oldest = (day - timedelta(days=KEEP_DAYS)).isoformat()
        session["days"] = {key: value for key, value in sorted(session["days"].items()) if key > oldest}
        atomic_write_json(Path(data_dir) / FILE, payload)


def days(data_dir: Path, umo: str) -> dict[str, list[str]]:
    with STATE_LOCK:
        return dict(_load(data_dir)["sessions"].get(umo, {}).get("days", {}))


def chat_note(data_dir: Path, umo: str, today: date) -> str:
    recent = [(day, lines) for day, lines in sorted(days(data_dir, umo).items()) if day < today.isoformat()][-SHOWN_DAYS:]
    if not recent:
        return ""
    body = "；".join(f"{day[5:]}：" + "，".join(lines) for day, lines in recent)
    return f"【最近聊过】{body}。这些是你记得的，聊到相关的自然接上；聊天记录里看不到的也别说自己忘了。"


async def digest(data_dir: Path, umo: str, history: list[dict], complete, day: date) -> list[str]:
    """Summarise what is new in ``history`` with ``complete(prompt, session_id) -> str``; stores and returns the lines."""
    fresh = new_messages(data_dir, umo, history)
    user_turns = sum(1 for item in fresh if item.get("role") == "user")
    if len(fresh) < MIN_MESSAGES or user_turns < 2:
        return []
    text = "\n".join(
        f"{'主人' if item.get('role') == 'user' else '你'}：{str(_plain(item.get('content')))[:200]}" for item in fresh
    )
    reply = await complete(PROMPT.format(history=text), f"{SESSION_PREFIX}{umo}_{day.isoformat()}")
    lines = parse(reply)
    store(data_dir, umo, day, lines, fresh[-1])
    if lines:
        logger.info("[模拟人生] %s 的聊天回顾：%s", umo, "；".join(lines))
    return lines


def _plain(content: Any) -> str:
    if isinstance(content, list):
        return " ".join(str(part.get("text", "")) for part in content if isinstance(part, dict) and part.get("type") == "text")
    return str(content or "")
