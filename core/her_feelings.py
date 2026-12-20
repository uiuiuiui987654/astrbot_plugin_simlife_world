"""She is a little hurt when he is harsh, and lets it go when he makes up.

"烦不烦" / "闭嘴" / "别烦我" in a private chat (not in a laughing tone) leave
her a bit hurt for a few hours: replies are shorter and cooler, and she does
not start conversations. "对不起" / "别生气" / "抱抱" ends it at once, and the
next reply is told she has already forgiven him.

Kept deliberately mild: no silent treatment, no bringing it up later, no making
him feel guilty. Rule-based.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from astrbot.api import logger

from .jsonio import STATE_LOCK, atomic_write_json

FILE = "her_feelings.json"
HURT_FOR = timedelta(hours=3)
SOOTHED_NOTE_FOR = timedelta(minutes=30)
# 「别吵架」「别吵醒我」「我们别吵了」是和好/让安静，不是凶她
HARSH = re.compile(r"烦不烦|你好烦|你真烦|烦死你|闭嘴|别烦我|(?<!我们)(?<!咱们)(?<!咱)别吵(?!架|醒|到|着)|吵死了|你有病|滚开|滚吧|懒得理你|别说话了|你很蠢|笨死了")
JOKING = re.compile(r"哈哈|hhh|嘿嘿|嘻嘻|😂|🤣|狗头|开玩笑|逗你")
SOOTHING = re.compile(r"对不起|抱歉|我错了|不是故意|别生气|不生气|抱抱|摸摸头|哄哄|乖啦|是我不好|原谅我|别吵架|不吵了|不吵架")
SNIPPET_CHARS = 20


def _load(data_dir: Path) -> dict[str, Any]:
    try:
        payload = json.loads((Path(data_dir) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"schema_version": 1, "sessions": {}}
    if not isinstance(payload, dict) or not isinstance(payload.get("sessions"), dict):
        return {"schema_version": 1, "sessions": {}}
    return payload


def _save(data_dir: Path, payload: dict[str, Any]) -> None:
    atomic_write_json(Path(data_dir) / FILE, payload)


def note_message(data_dir: Path, umo: str, text: str, now: datetime) -> str:
    """``"hurt"``, ``"soothed"`` or ``""`` for one of his private messages."""
    message = str(text or "").strip()
    if not message or message.startswith("/"):
        return ""
    with STATE_LOCK:
        payload = _load(data_dir)
        state = payload["sessions"].get(umo) or {}
        if SOOTHING.search(message) and _active(state, now):
            payload["sessions"][umo] = {"soothed_at": now.isoformat(timespec="minutes"), "text": state.get("text", "")}
            _save(data_dir, payload)
            logger.info("[模拟人生] %s 被哄好了", umo)
            return "soothed"
        found = HARSH.search(message)
        if not found or JOKING.search(message):
            return ""
        clause = next((part for part in re.split(r"[。！!？?\n，,]", message) if found.group(0) in part), message).strip()
        payload["sessions"][umo] = {"hurt_at": now.isoformat(timespec="minutes"), "text": clause[:SNIPPET_CHARS]}
        _save(data_dir, payload)
    logger.info("[模拟人生] %s 她有点受伤：%s", umo, clause[:SNIPPET_CHARS])
    return "hurt"


def _at(value: Any, now: datetime) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return moment.replace(tzinfo=now.tzinfo) if moment.tzinfo is None and now.tzinfo is not None else moment


def _active(state: dict[str, Any], now: datetime) -> bool:
    hurt = _at(state.get("hurt_at"), now)
    return hurt is not None and now - hurt < HURT_FOR


def is_hurt(data_dir: Path, umo: str, now: datetime) -> bool:
    with STATE_LOCK:
        return _active(_load(data_dir)["sessions"].get(umo) or {}, now)


def chat_note(data_dir: Path, umo: str, now: datetime) -> str:
    with STATE_LOCK:
        state = dict(_load(data_dir)["sessions"].get(umo) or {})
    if _active(state, now):
        return (
            f"【你此刻】主人刚才说了「{state.get('text')}」，你有点受伤。回复可以短一点、语气淡一点；"
            "但不冷战、不翻旧账、不阴阳怪气，也别让他内疚。他一道歉或哄你，就很快好起来。"
        )
    soothed = _at(state.get("soothed_at"), now)
    if soothed is not None and now - soothed < SOOTHED_NOTE_FOR:
        return "【你此刻】刚才他说重话让你有点难过，但他已经哄你/道歉了，你不在意了：可以撒个娇然后翻篇，别再提。"
    return ""
