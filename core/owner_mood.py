"""How the owner seems to feel, from what he says in private chat.

"今天好累，加班到现在" makes him *tired* for the next hours, "烦死了" *stressed*,
"有点难过" *down*, "面试过了！" *happy*. The latest feeling that has not worn
off is told to the chat model (the reply to that message meets it first; later
replies only keep the tone) and, once,
to the proactive-message writer (so the next message she starts cares about
it). "好多了" / "没事了" clears it.

Rule-based on purpose: it runs on every incoming message and costs nothing.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from astrbot.api import logger

from .jsonio import STATE_LOCK, atomic_write_json

FILE = "owner_mood.json"
KEEP = 10
SNIPPET_CHARS = 30

# kind -> (label, words, how long it lasts, how to meet it in a reply, how to care in a proactive message)
KINDS: dict[str, tuple[str, tuple[str, ...], timedelta, str, str]] = {
    "tired": (
        "很累",
        ("好累", "累死", "累了", "累瘫", "加班到", "熬夜", "通宵", "没睡好", "好困", "困死"),
        timedelta(hours=10),
        "回复先体贴一句，语气放软，别拉着他聊太久或给他派任务",
        "可以顺带问一句休息了没有，或者说点轻松的让他放松，别再提要求",
    ),
    "stressed": (
        "有点烦、压力大",
        ("烦死", "好烦", "烦躁", "压力好大", "压力大", "崩溃", "焦虑", "气死", "好气", "无语死"),
        timedelta(hours=8),
        "先站在他这边接住情绪，别急着讲道理或给建议",
        "可以说点让他分心的小事，或者简单问一句现在好点没",
    ),
    "down": (
        "情绪低落",
        ("难过", "伤心", "想哭", "哭了", "心情不好", "好丧", "emo", "郁闷", "不开心", "失落"),
        timedelta(hours=24),
        "温柔一点，先陪着，不要说教，也不要硬逗他开心",
        "可以简单问一句今天心情好点没有，像惦记着他，不要追问细节",
    ),
    "happy": (
        "心情很好",
        ("好开心", "太开心", "开心死", "好耶", "太棒了", "成功了", "通过了", "过了！", "拿到offer", "升职", "加薪", "中奖"),
        timedelta(hours=8),
        "跟着他一起高兴，可以接着问问细节",
        "可以接着他的好心情聊，或者再为他高兴一下",
    ),
}
# later turns while the feeling lasts: she has already met it once, so only the tone stays
LATER: dict[str, str] = {
    "tired": "语气软一点，别拉着他聊太久或给他派任务；已经关心过就别每条再提休息，接他现在这句",
    "stressed": "别跟他讲道理；已经接住过情绪就别每条再提，接他现在这句",
    "down": "温柔一点，别硬逗他；已经安慰过就别每条再提，接他现在这句",
    "happy": "可以带着他的好心情聊；已经为他高兴过就别每条再提，接他现在这句",
}
NEGATIONS = ("不累", "不烦", "不难过", "没那么", "不是很", "不太", "没有很", "一点也不")
CLEARING = ("好多了", "没事了", "缓过来了", "不难受了", "好些了", "心情好了")
# 「你今天累了吧」「你别哭了」「我看你好累」说的是她，不是他自己
ABOUT_HER = re.compile(r"你[^，。！？我]{0,4}$")


def detect(text: str) -> tuple[str, str] | None:
    """``(kind, snippet)`` for the feeling a message shows, or ``None``. ``("clear", "")`` when it says he is fine now."""
    message = str(text or "").strip()
    if not message or message.startswith("/") or len(message) > 300:
        return None
    if any(word in message for word in CLEARING):
        return "clear", ""
    lowered = message.lower()
    for kind, (_label, words, _ttl, _reply, _care) in KINDS.items():
        word = next((item for item in words if item in lowered), "")
        if not word:
            continue
        clause = next((part for part in re.split(r"[。！？!?\n，,；;]", message) if word in part.lower()), message)
        if any(negation in clause for negation in NEGATIONS):
            continue
        index = clause.lower().find(word)
        if index >= 0 and ABOUT_HER.search(clause[:index]) and not clause[index + len(word):].startswith("我"):
            continue  # "你烦死我了" is still his own feeling
        clause = clause.strip()
        return kind, clause if len(clause) <= SNIPPET_CHARS else clause[: SNIPPET_CHARS - 1] + "…"
    return None


def _load(data_dir: Path) -> dict[str, Any]:
    try:
        payload = json.loads((Path(data_dir) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"schema_version": 1, "sessions": {}}
    if not isinstance(payload, dict) or not isinstance(payload.get("sessions"), dict):
        return {"schema_version": 1, "sessions": {}}
    return payload


def note_message(data_dir: Path, umo: str, text: str, now: datetime) -> str:
    """Record the feeling in one private message; returns its kind ("" when none, "clear" when cleared)."""
    found = detect(text)
    if found is None:
        return ""
    kind, snippet = found
    with STATE_LOCK:
        payload = _load(data_dir)
        entries = payload["sessions"].setdefault(umo, [])
        if kind == "clear":
            if not any(not entry.get("cleared") for entry in entries):
                return ""
            for entry in entries:
                entry["cleared"] = True
        else:
            entries.append({"kind": kind, "text": snippet, "at": now.isoformat(timespec="minutes")})
            payload["sessions"][umo] = entries[-KEEP:]
        atomic_write_json(Path(data_dir) / FILE, payload)
    if kind != "clear":
        logger.info("[模拟人生] 主人看起来%s：%s", KINDS[kind][0], snippet)
    return kind


def current(data_dir: Path, umo: str, now: datetime) -> dict[str, Any] | None:
    """The latest feeling that has not worn off or been cleared."""
    with STATE_LOCK:
        entries = list(_load(data_dir)["sessions"].get(umo, []))
    for entry in reversed(entries):
        if entry.get("cleared") or entry.get("kind") not in KINDS:
            continue
        try:
            at = datetime.fromisoformat(str(entry.get("at")))
        except ValueError:
            continue
        if at.tzinfo is None and now.tzinfo is not None:
            at = at.replace(tzinfo=now.tzinfo)
        if now - at < KINDS[entry["kind"]][2]:
            return {**entry, "since": at}
        return None  # the latest one wore off; older ones are older still
    return None


def _when(since: datetime, now: datetime) -> str:
    minutes = int((now - since).total_seconds() // 60)
    if minutes < 60:
        return "刚才"
    if since.date() == now.date():
        return f"今天 {since:%H:%M}"
    return "昨天"


def chat_note(data_dir: Path, umo: str, now: datetime, message: str | None = None) -> str:
    """The note for this reply. ``message`` is what he just sent: only the message that says
    the feeling is met first; later replies keep the tone. ``None`` (caller without the message)
    keeps the full instruction."""
    mood = current(data_dir, umo, now)
    if mood is None:
        return ""
    label, _words, _ttl, reply, _care = KINDS[mood["kind"]]
    when = _when(mood["since"], now)
    found = detect(message) if message is not None else (mood["kind"], "")
    if found and found[0] == mood["kind"]:
        # this message is the one that says it: meet it first
        return f"【主人此刻】主人{when}说「{mood['text']}」，看起来{label}。{reply}。"
    # a real chat opened 3–6 replies in a row with 先吃口东西/早点歇着 off one 「今天好累」
    return f"【主人此刻】主人{when}说过「{mood['text']}」，可能还{label}。{LATER[mood['kind']]}。"


def proactive_note(data_dir: Path, umo: str, now: datetime) -> str:
    """Care for the next proactive message — once per feeling, and not while they are still talking about it."""
    mood = current(data_dir, umo, now)
    if mood is None or mood.get("cared") or now - mood["since"] < timedelta(minutes=45):
        return ""
    label, _words, _ttl, _reply, care = KINDS[mood["kind"]]
    # "听说你昨晚没睡好" is what a real model wrote from "主人…说过"; he told her himself
    return (
        f"主人{_when(mood['since'], now)}亲口跟你说过「{mood['text']}」，看起来{label}。{care}；只是顺带，别整条都围着这件事。"
        "这是他直接跟你说的，别写成「听说」。"
    )


def mark_cared(data_dir: Path, umo: str, now: datetime) -> None:
    mood = current(data_dir, umo, now)
    if mood is None:
        return
    with STATE_LOCK:
        payload = _load(data_dir)
        for entry in payload["sessions"].get(umo, []):
            if entry.get("at") == mood["at"] and entry.get("text") == mood["text"]:
                entry["cared"] = True
        atomic_write_json(Path(data_dir) / FILE, payload)
