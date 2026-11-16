"""What a group has been saying since she last spoke, from AstrBot's own group message history.

With 群里分享自己的见闻 switched off she only chimes in on the group's talk. The LLM conversation
holds just the messages that reached her, so the group's own chatter comes from AstrBot's
platform message history (kept when AstrBot's group chat history is on). No chatter there
means she says nothing: in a simulated run she otherwise posted "口渴得像海底，谁来倒杯水？"
into a quiet group.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

WINDOW = timedelta(minutes=40)
MAX_LINES = 12


def _text(content: Any) -> str:
    parts = content.get("message") if isinstance(content, dict) else content
    if not isinstance(parts, list):
        return ""
    texts = []
    for part in parts:
        if not isinstance(part, dict):
            continue
        if part.get("type") == "plain":
            texts.append(str(part.get("text") or ""))
        elif part.get("type") == "at" and part.get("name"):
            texts.append("@" + str(part["name"]))
    return " ".join(" ".join(texts).split())


def _is_hers(row: Any) -> bool:
    content = getattr(row, "content", None)
    kind = content.get("type") if isinstance(content, dict) else ""
    return kind == "bot" or str(getattr(row, "sender_id", "") or "") == "bot"


def _when(row: Any) -> datetime | None:
    value = getattr(row, "created_at", None)
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)  # AstrBot stores UTC


def lines_since_her(rows: list[Any], now: datetime) -> list[str]:
    """``name: text`` of the others' recent messages after her last one, oldest first.

    ``rows`` come newest first, the way AstrBot returns them.
    """
    since = now.astimezone(timezone.utc) - WINDOW
    found: list[str] = []
    for row in rows or ():
        if _is_hers(row):
            break
        moment = _when(row)
        if moment is None or moment < since:
            break
        text = _text(getattr(row, "content", None))
        if not text or text in ("[Image]", "[Face]", "[Video]"):
            continue
        name = str(getattr(row, "sender_name", "") or "群友").strip()[:16]
        found.append(f"{name}：{text[:80]}")
        if len(found) >= MAX_LINES:
            break
    return list(reversed(found))


async def recent(context: Any, umo: str, now: datetime) -> list[str]:
    """The group's recent talk for ``umo``; ``[]`` when AstrBot keeps none or nobody spoke."""
    manager = getattr(context, "message_history_manager", None)
    if manager is None:
        return []
    platform_id = str(umo).split(":", 1)[0]
    rows = await manager.get(platform_id=platform_id, user_id=str(umo), page=1, page_size=40)
    return lines_since_her(list(rows or ()), now)
