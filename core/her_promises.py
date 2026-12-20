"""Things she said she would do later in a private chat — and then does.

"晚点发你那家店的名字", "明天告诉你结果", "回头给你推荐几部电影": when her own
reply promises something for later, it becomes a follow-up (topic
:data:`followups.HER_PROMISE`) that falls due at the time she named, so a
proactive message then keeps her word. Rule-based, run on her finished reply.
"""

from __future__ import annotations

import re
from datetime import datetime, time, timedelta
from pathlib import Path

from astrbot.api import logger

from . import followups

WHEN = r"(?P<when>晚点|晚些|待会儿?|等会儿?|一会儿|回头|改天|下次|明天|明早|后天|今晚|晚上|周末)"
ACT = r"(?:再)?(?:给你|跟你|和你|帮你|替你|陪你)?(?P<act>告诉你|跟你说|和你说|发你|发给你|推荐|讲|分享|拍给你|带你|帮你|给你)"
PROMISE = re.compile(WHEN + r"[^，,。！!？?\n]{0,4}?" + ACT + r"(?P<rest>[^，,。！!？?\n]{0,20})")
NOT_A_PROMISE = ("不", "没法", "不能", "别", "吗", "要不要", "你")
TTL = timedelta(days=2)
MAX_OPEN = 2  # per chat; models say "回头给你…" a lot and she should not owe ten things
SHORT_TTL = timedelta(hours=12)  # "晚点发你" not kept by tomorrow evening is better left
SOON = ("晚点", "晚些", "待会", "待会儿", "等会", "等会儿", "一会儿")
SNIPPET_CHARS = 30


def due_for(word: str, now: datetime) -> datetime:
    """When a promise made with ``word`` is due."""
    at = lambda day, hour, minute=0: datetime.combine(day, time(hour, minute), tzinfo=now.tzinfo)  # noqa: E731
    today = now.date()
    if word in ("晚点", "晚些", "待会", "待会儿", "等会", "等会儿", "一会儿"):
        return now + timedelta(hours=2)
    if word in ("今晚", "晚上"):
        return max(at(today, 20, 30), now + timedelta(hours=1))
    if word in ("明天", "明早"):
        return at(today + timedelta(days=1), 10 if word == "明早" else 12)
    if word == "后天":
        return at(today + timedelta(days=2), 12)
    if word == "周末":
        return at(today + timedelta(days=(5 - today.weekday()) % 7 or 7), 14)
    return at(today + timedelta(days=1), 15)  # 回头 / 改天 / 下次


def extract(reply: str, now: datetime, busy_until: datetime | None = None) -> list[dict]:
    """``[{"text", "due"}]`` for each promise in her reply."""
    text = str(reply or "")
    if not text or len(text) > 400:
        return []
    found = []
    for clause in re.split(r"[。！!？?\n；;～~]", text):
        match = PROMISE.search(clause)
        if not match:
            continue
        lead = clause[: match.start()]
        if any(word in lead[-3:] for word in NOT_A_PROMISE) or "吗" in clause:
            continue
        if any(word in match.group(0) for word in ("不", "没法", "要不要")):
            continue  # "明天要不要告诉你" / "今晚不能陪你" are not promises
        snippet = match.group(0).strip(" ，,")
        snippet = snippet if len(snippet) <= SNIPPET_CHARS else snippet[: SNIPPET_CHARS - 1] + "…"
        word = match.group("when")
        due = due_for(word, now)
        if word in SOON and busy_until is not None and now < busy_until < now + timedelta(hours=4):
            # "等会儿跟你说" while on the way: she comes back once that's done
            due = busy_until + timedelta(minutes=10)
        found.append({"text": snippet, "due": due, "soon": word in SOON})
    return found[:2]


def note_reply(data_dir: Path, umo: str, reply: str, now: datetime, busy_until: datetime | None = None) -> int:
    """Remember the promises in one of her replies; returns how many were added."""
    added = 0
    open_now = sum(1 for item in followups.pending(data_dir, umo, now) if item.get("topic") == followups.HER_PROMISE)
    for promise in extract(reply, now, busy_until)[: max(0, MAX_OPEN - open_now)]:
        if followups.add(
            data_dir,
            umo,
            topic=followups.HER_PROMISE,
            text=promise["text"],
            due=promise["due"],
            expires=promise["due"] + (SHORT_TTL if promise["soon"] else TTL),
            now=now,
        ):
            added += 1
            logger.info("[模拟人生] 记下她答应的事：%s（%s 兑现）", promise["text"], promise["due"].strftime("%m-%d %H:%M"))
    return added


def intent_for(text: str) -> str:
    return (
        f"你之前答应过主人「{text}」，现在去兑现：直接把答应的给他（推荐、结果、名字、照片的描述……），"
        "像想起来了顺手发；实在给不了就自然地说一声，别装作没说过，也别道歉个没完。"
    )
