"""Sunday evening: a few lines about her week, sent to private chats.

Built from what is recorded — the week's small events and her own diary, habits
kept or started, the mood trend, work hours, a purchase, and what the owner
mentioned during the week — and handed to the proactive writer as the reason
of one message (through :mod:`followups`, so quota and delivery work as for any
follow-up).
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from pathlib import Path

from astrbot.api import logger

from . import continuity, diary, followups, on_this_day, weekly, world_events

TOPIC = "周记"
WEEKDAY = 6  # Sunday
SEND_FROM = time(20, 0)
SEND_UNTIL = time(23, 0)
SMALL_EVENT = re.compile(r"今天的小事：(.+)")
MAX_FACTS = 9
MAX_WRITTEN = 2
MAX_SMALL = 3


def facts(data_dir: Path, persona: str, now: datetime, plans: list | None = None) -> list[str]:
    """Plain facts about the last seven days, most telling first."""
    report = weekly.build(data_dir, persona, now=now, days=7)
    start, end = report["start"], report["end"]
    written: list[str] = []
    small_by_day: dict[str, list[str]] = {}
    for entry in diary.list_entries(data_dir, persona, limit=diary.MAX_ENTRIES):
        if not start <= str(entry.get("date") or "") <= end:
            continue
        summary = str(entry.get("summary") or "")
        if entry.get("source") in ("ai", "outing"):
            written.append(f"{entry['date'][5:]} {'日记' if entry.get('source') == 'ai' else '出门'}：{summary[:50]}")
        found = SMALL_EVENT.search(summary)
        if found:
            small_by_day.setdefault(entry["date"], []).append(found.group(1)[:40])
    # 有声日记里没有「今天的小事：」那一行，按天从小事记录补上（已从日记里取到的不重复）
    small: list[str] = []
    day, last = date.fromisoformat(start), date.fromisoformat(end)
    while day <= last:
        key = day.isoformat()
        texts = small_by_day.get(key, [])
        event = world_events.recent(data_dir, persona, key)
        summary = str((event or {}).get("summary") or "").strip()[:40]
        if summary and summary not in texts:
            texts = [*texts, summary]
        small.extend(f"{key[5:]} {text}" for text in texts)
        day += timedelta(days=1)
    # what she wrote herself tells more than the generated small events; keep a few of each
    lines: list[str] = written[-MAX_WRITTEN:] + small[-MAX_SMALL:]
    if plans:
        habits = continuity.assess_habits(data_dir, persona, plans, now.date() + timedelta(days=1))
        if habits["kept"]:
            lines.append("坚持了：" + "、".join(f"{item['name']}（{item['recent']} 天）" for item in habits["kept"]))
        if habits["new"]:
            lines.append("新开始：" + "、".join(item["name"] for item in habits["new"]))
        if habits["slipping"]:
            lines.append("没怎么坚持：" + "、".join(item["name"] for item in habits["slipping"]))
    if report.get("work_minutes"):
        lines.append(f"工作了大约 {round(report['work_minutes'] / 60)} 小时")
    if report.get("top_goods"):
        lines.append("买了：" + "、".join(item["name"] for item in report["top_goods"][:2]))
    if report.get("mood_average"):
        mood = report["mood_average"]
        lines.append("这周心情" + ("不错" if mood >= 60 else "一般" if mood >= 45 else "有点低"))
    # archived days first (they outlast closed follow-ups), then what is still open today
    owner = on_this_day.owner_lines_between(data_dir, persona, start, end)
    owner += [item.get("text") for item in followups.mentioned_on_between(data_dir, start, end) if item.get("text") not in owner]
    if owner:
        lines.append("主人这周提过：" + "、".join(f"「{text}」" for text in owner[:3]))
    return lines[:MAX_FACTS]


def intent_for(text: str) -> str:
    return (
        "周日晚上了，想跟主人说说自己这一周。可以挑一两件印象最深的说，带上当时的感受，"
        "最后可以问问他这周过得怎么样；这次可以比平时长一点（3-4 句），但别写成流水账或汇报：\n"
        + text
    )


async def queue(data_dir: Path, persona: str, sessions: list[str], now: datetime, plans: list | None = None) -> int:
    """On Sunday, schedule the note for each private chat; returns how many were added."""
    if now.weekday() != WEEKDAY:
        return 0
    lines = facts(data_dir, persona, now, plans)
    if len(lines) < 2:
        return 0  # not enough happened to talk about
    text = "\n".join(f"- {line}" for line in lines)
    due = max(datetime.combine(now.date(), SEND_FROM, tzinfo=now.tzinfo), now)
    expires = datetime.combine(now.date(), SEND_UNTIL, tzinfo=now.tzinfo)
    added = 0
    for umo in sessions:
        if followups.add(data_dir, umo, topic=TOPIC, text=text, due=due, expires=expires, now=now):
            added += 1
    if added:
        logger.info("[模拟人生] 周日晚上的周记已排好（%s 个私聊）", added)
    return added
