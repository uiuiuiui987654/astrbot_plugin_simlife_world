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

# The old group-chat plugin's lines: "[2026-11-10 周二 15:44:56] 小雪(ID:30004): …"
LINE = re.compile(r"^\[(\d{4}-\d{2}-\d{2})[^\]]*?(\d{2}:\d{2})(?::\d{2})?\]\s*(.+?)\(ID:(\d+)\)(?:\[[^\]]*\])?:\s*(.*)$")
NOISE = re.compile(r"(?:这是来自普通群友的消息，请按照你的人格回复|\[追加消息上下文\].*$|<system_reminder>.*?</system_reminder>)", re.S)
AT = re.compile(r"\[At:\d+\|([^\]]*)\]")
# AstrBot's own group turns (since 12 月 the only format in the history — the old parser found none of
# his lines, so 「群里最近」 never showed up): the message, then
# "<system_reminder>User ID: 2330549597, Nickname: 阿杰\nCurrent datetime: 2026-12-09 11:06 (CST)…"
# and, on the first turn after her last reply, the group's talk since: "[小雪/20:54:51]:  这钱确实该她挣"
HEADER = re.compile(r"User ID:\s*(\d+),\s*Nickname:\s*([^\n<]*)")
NOW_LINE = re.compile(r"Current datetime:\s*(\d{4}-\d{2}-\d{2})[ T](\d{1,2}):(\d{2})")
CONTEXT_LINE = re.compile(r"^\[([^\n]+)/(\d{1,2}):(\d{2}):(\d{2})\]:\s*(.*)$")
QUOTED = re.compile(r"<Quoted Message>.*?</Quoted Message>", re.S)
REMINDER = re.compile(r"<system_reminder>.*?</system_reminder>", re.S)
QUOTE_MARK = re.compile(r"\[Quote\((?:[^()]|\([^()]*\))*\)\]\s*")
AT_NAME = re.compile(r"\[At:\s*([^\]]*)\]")
MARKS = {"[Image]": "[图片]", "[Face]": "[表情]", "[Video]": "[视频]", "[File]": "[文件]", "[Record]": "[语音]"}
ASKS_ABOUT_GROUP = ("群", "艾特", "@你", "他们", "那帮", "群友")
WINDOW = timedelta(hours=24)
OWNER_RECENT = timedelta(hours=2)
MAX_LINES = 12
MAX_HER_LINES = 3  # her own chime-ins would otherwise fill the whole recap (12/12 「你回」 on 12-14)
MAX_CHARS = 700


def _text(content: Any) -> str:
    if isinstance(content, list):
        return "\n".join(str(part.get("text") or "") for part in content if isinstance(part, dict) and part.get("type") == "text")
    return str(content or "")


def _clean(text: str) -> str:
    text = AT_NAME.sub(lambda match: "@" + match.group(1).strip(), QUOTE_MARK.sub("", str(text or "")))
    for mark, shown in MARKS.items():
        text = text.replace(mark, shown)
    return " ".join(text.split())


def _astrbot_turn(raw: str, names: dict[str, str]) -> tuple[list[dict], datetime | None]:
    """Entries from one of AstrBot's group turns: the group's talk before it, then his message."""
    header, when = HEADER.search(raw), NOW_LINE.search(raw)
    if not header or not when:
        return [], None
    try:
        at = datetime.fromisoformat(f"{when.group(1)}T{int(when.group(2)):02d}:{when.group(3)}")
    except ValueError:
        return [], None
    uid, nickname = header.group(1), header.group(2).strip()
    if nickname:
        names[nickname] = uid
    context: list[dict] = []
    moment = at
    lines = [found for line in raw.splitlines() if (found := CONTEXT_LINE.match(line.strip()))]
    for found in reversed(lines):  # the lines carry a clock only: walk back from his message
        who, hour, minute, second, text = found.groups()
        try:
            stamp = moment.replace(hour=int(hour), minute=int(minute), second=int(second))
        except ValueError:
            continue
        while stamp > moment:
            stamp -= timedelta(days=1)
        moment = stamp
        text = _clean(text)
        if text and text not in ("[图片]", "[表情]"):
            context.append({"at": stamp, "who": who.strip(), "id": names.get(who.strip(), ""), "text": text, "her": False, "exact": True})
    context.reverse()
    said = _clean(REMINDER.sub("", QUOTED.sub("", raw)))
    if said:
        context.append({"at": at, "who": nickname or uid, "id": uid, "text": said, "her": False, "exact": True})
    return context, at


def parse(history: list[dict]) -> list[dict]:
    """``[{"at": datetime | None, "who", "id", "text", "her": bool}]`` in order."""
    entries: list[dict] = []
    last_at = None
    proactive = False
    timed = False  # her own message's turn says when she sent it
    # nicknames → QQ numbers from every header, so the group's talk shows which lines are his
    names: dict[str, str] = {}
    for item in history or []:
        if isinstance(item, dict) and item.get("role") == "user":
            for uid, nickname in HEADER.findall(_text(item.get("content"))):
                if nickname.strip():
                    names[nickname.strip()] = uid
    for item in history or []:
        if not isinstance(item, dict):
            continue
        raw = _text(item.get("content"))
        if item.get("role") == "user" and HEADER.search(raw):
            found, at = _astrbot_turn(raw, names)
            if at is not None:
                entries += found
                last_at = at
                proactive = False
                continue
        content = NOISE.sub("", raw)
        if item.get("role") == "assistant":
            text = content.strip()
            if text:
                # her self-initiated lines were sent some time later than the message before them
                entries.append({"at": last_at, "who": "你", "id": "", "text": text, "her": True, "exact": not proactive or timed})
            proactive = timed = False
            continue
        if item.get("role") != "user":
            continue
        if content.lstrip().startswith(("（你主动发起的消息）", "（这条是你自己主动发的）")):
            proactive = True
            when = NOW_LINE.search(raw)
            if when:
                try:
                    last_at = datetime.fromisoformat(f"{when.group(1)}T{int(when.group(2)):02d}:{when.group(3)}")
                    timed = True
                except ValueError:
                    pass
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
    # entries from several groups arrive group after group; the newest lines must win
    # (stable sort: her untimed replies stay right after the message they follow)
    recent.sort(key=lambda entry: entry["at"])
    asked = any(word in str(said or "") for word in ASKS_ABOUT_GROUP)
    owner_lately = any(
        entry["id"] == owner_id and entry["at"] is not None and naive_now - entry["at"] <= OWNER_RECENT for entry in recent
    )
    if not (asked or owner_lately):
        return ""
    lines: list[str] = []
    shown: list[dict] = []
    hers = 0
    for entry in reversed(recent):
        if entry["her"]:
            hers += 1
            if hers > MAX_HER_LINES:
                continue
        shown.append(entry)
        if len(shown) >= MAX_LINES:
            break
    shown.reverse()
    # lines from several groups side by side: say which is which, or two chats read as one
    numbers = {number: name for name, number in zip("ABC", dict.fromkeys(entry.get("group", 0) for entry in shown))}
    for entry in shown:
        when = entry["at"].strftime("%m-%d %H:%M") + " " if entry.get("exact", True) else ""
        who = "你回" if entry["her"] else ("他（主人）" if entry["id"] == owner_id else entry["who"])
        where = f"{numbers.get(entry.get('group', 0), '')}群 " if len(numbers) > 1 else ""
        lines.append(f"- {when}{where}{who}：{entry['text'][:80]}")
    body = "\n".join(lines)
    if len(body) > MAX_CHARS:
        body = body[-MAX_CHARS:].split("\n", 1)[-1]
    return (
        ("【群里最近】你在这几个群里（用 A群、B群 区分，说的时候别提这个代号）" if len(numbers) > 1 else "【群里最近】你也在那个群里")
        + "，下面是你在群里看到的（标「他（主人）」的是正在和你私聊的他）：\n"
        + body
        + "\n他问起群里的事时照这些说，可以提具体是谁说了什么；没发生的别编。他没问就别主动复述群聊。"
    )
