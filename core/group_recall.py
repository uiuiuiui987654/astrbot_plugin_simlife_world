"""What she saw in a group she is in, for private chats with someone from that group.

In a private chat he asked "话说你为啥不理群里的人", "有好几个人@你 你都没回是为啥",
"群里你最讨厌谁" — and she could only answer in generalities, although that afternoon
someone in the group had called her 臭月月. She is in the group; a person would remember.
Only group → private: nothing from a private chat ever goes into a group.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

LINE = re.compile(r"^\[(\d{4}-\d{2}-\d{2})[^\]]*?(\d{2}:\d{2})(?::\d{2})?\]\s*(.+?)\(ID:(\d+)\)(?:\[[^\]]*\])?:\s*(.*)$")
NOISE = re.compile(r"(?:这是来自普通群友的消息，请按照你的人格回复|\[追加消息上下文\].*$|<system_reminder>.*?</system_reminder>)", re.S)
AT = re.compile(r"\[At:\d+\|([^\]]*)\]")
ASKS_ABOUT_GROUP = ("群", "艾特", "@你", "他们", "那帮", "群友")
WINDOW = timedelta(hours=24)
OWNER_RECENT = timedelta(hours=2)
MAX_LINES = 12
MAX_CHARS = 700


def _text(content: Any) -> str:
    if isinstance(content, list):
        return "\n".join(str(part.get("text") or "") for part in content if isinstance(part, dict) and part.get("type") == "text")
    return str(content or "")


def parse(history: list[dict]) -> list[dict]:
    """``[{"at": datetime | None, "who", "id", "text", "her": bool}]`` in order."""
    entries: list[dict] = []
    last_at = None
    proactive = False
    for item in history or []:
        if not isinstance(item, dict):
            continue
        content = NOISE.sub("", _text(item.get("content")))
        if item.get("role") == "assistant":
            text = content.strip()
            if text:
                # her self-initiated lines were sent some time later than the message before them
                entries.append({"at": last_at, "who": "你", "id": "", "text": text, "her": True, "exact": not proactive})
            proactive = False
            continue
        if item.get("role") != "user":
            continue
        if content.lstrip().startswith(("（你主动发起的消息）", "（这条是你自己主动发的）")):
            proactive = True
            continue
        proactive = False
        for raw in content.splitlines():
            found = LINE.match(raw.strip())
            if not found:
                continue
            day, clock, who, uid, text = found.groups()
            text = AT.sub(lambda match: "@" + (match.group(1) or ""), text).strip()
            if not text:
                continue
            try:
                last_at = datetime.fromisoformat(f"{day}T{clock}")
            except ValueError:
                pass
            entries.append({"at": last_at, "who": who.strip(), "id": uid, "text": text, "her": False, "exact": True})
    return entries


def note(entries: list[dict], owner_id: str, now: datetime, said: str) -> str:
    """The group recap for this private message, or ``""`` when it isn't relevant."""
    naive_now = now.replace(tzinfo=None)
    recent = [entry for entry in entries if entry["at"] is not None and timedelta(0) <= naive_now - entry["at"] <= WINDOW]
    if not recent:
        return ""
    asked = any(word in str(said or "") for word in ASKS_ABOUT_GROUP)
    owner_lately = any(
        entry["id"] == owner_id and entry["at"] is not None and naive_now - entry["at"] <= OWNER_RECENT for entry in recent
    )
    if not (asked or owner_lately):
        return ""
    lines: list[str] = []
    for entry in recent[-MAX_LINES:]:
        when = entry["at"].strftime("%m-%d %H:%M") + " " if entry.get("exact", True) else ""
        who = "你回" if entry["her"] else ("他（主人）" if entry["id"] == owner_id else entry["who"])
        lines.append(f"- {when}{who}：{entry['text'][:80]}")
    body = "\n".join(lines)
    if len(body) > MAX_CHARS:
        body = body[-MAX_CHARS:].split("\n", 1)[-1]
    return (
        "【群里最近】你也在那个群里，下面是你在群里看到的（标「他（主人）」的是正在和你私聊的他）：\n"
        + body
        + "\n他问起群里的事时照这些说，可以提具体是谁说了什么；没发生的别编。他没问就别主动复述群聊。"
    )
