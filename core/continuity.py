"""Carry mood and habits from one day to the next.

Two short notes for the schedule generator, both built from what really happened:

* **mood** — the recorded mood values and the plans' mood words of the last few
  days, with the direction they are moving in, so a new day does not jump from
  low to elated without a reason;
* **habits** — activities that keep showing up in the timelines (running,
  reading, practising an instrument …). One that appears on most recent days is
  *kept up*; one that just started showing up is *new*; one that used to be
  regular and stopped is *slipping*. ``habits.json`` remembers since when a habit
  has been kept, so the note can say "for three weeks" rather than "lately".
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from astrbot.api import logger

from . import mood_history
from .jsonio import STATE_LOCK, atomic_write_json

HABITS_FILE = "habits.json"

# name -> words that count as doing it (matched against the timeline activity)
HABITS: dict[str, tuple[str, ...]] = {
    "跑步": ("跑步", "晨跑", "夜跑", "慢跑"),
    "健身": ("健身", "撸铁", "力量训练", "平板支撑", "核心训练", "深蹲", "HIIT", "跳操"),
    "瑜伽拉伸": ("瑜伽", "拉伸", "普拉提"),
    "看书": ("看书", "读书", "阅读", "看小说", "读物", "书摘", "翻几页", "翻两页"),
    "做饭": ("做饭", "下厨", "烘焙", "做早饭", "做午饭", "做晚饭", "煲汤"),
    "画画": ("画画", "素描", "水彩", "板绘", "线稿", "数位屏", "数位板", "画稿", "上色", "插画", "速写"),
    "练琴": ("练琴", "弹琴", "钢琴", "吉他", "尤克里里"),
    "学外语": ("背单词", "学日语", "学英语", "学外语", "口语练习"),
    "写日记": ("写日记", "手账"),
    "散步": ("散步", "遛弯"),
    "冥想": ("冥想",),
}

RECENT_DAYS = 7
EARLIER_DAYS = 7
KEPT_MIN = 4  # of the last 7 days
NEW_MIN = 2
SLIPPING_EARLIER_MIN = 4
SLIPPING_RECENT_MAX = 1


# ---------------------------------------------------------------- habits


def _activities(plan: Any) -> Iterable[str]:
    for item in getattr(plan, "timeline", ()) or ():
        yield f"{getattr(item, 'activity', '')} {getattr(item, 'location', '')}"


def habits_on(plan: Any) -> set[str]:
    """Habit names done in a plan."""
    # room and furniture names are not things she does: "在健身室对着健身镜做拉伸" is stretching, not a workout
    text = re.sub(r"健身(?:室|房|镜|垫|区)|画室|书房|书店|书架|琴凳|琴房", "", " ".join(_activities(plan)))
    return {name for name, words in HABITS.items() if any(word in text for word in words)}


def _days_with(by_day: dict[date, set[str]], name: str, start: date, end: date) -> int:
    """Days in ``[start, end)`` on which ``name`` was done."""
    return sum(1 for day, done in by_day.items() if start <= day < end and name in done)


def _load(data_dir: Path) -> dict[str, Any]:
    try:
        payload = json.loads((Path(data_dir) / HABITS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"schema_version": 1, "personas": {}}
    if not isinstance(payload, dict) or not isinstance(payload.get("personas"), dict):
        return {"schema_version": 1, "personas": {}}
    return payload


def assess_habits(data_dir: Path, persona_id: str, plans: Iterable[Any], target: date) -> dict[str, list[dict]]:
    """Classify habits from the plans before ``target`` and remember since when each is kept.

    Returns ``{"kept": [...], "new": [...], "slipping": [...]}``; every item has
    ``name``, ``recent`` (days of the last 7), ``earlier`` (days of the 7 before)
    and, for kept ones, ``since`` (ISO date).
    """
    by_day: dict[date, set[str]] = {}
    for plan in plans:
        try:
            day = date.fromisoformat(str(getattr(plan, "date", ""))[:10])
        except ValueError:
            continue
        if day < target:
            by_day[day] = habits_on(plan)
    recent_start = target - timedelta(days=RECENT_DAYS)
    earlier_start = recent_start - timedelta(days=EARLIER_DAYS)
    result: dict[str, list[dict]] = {"kept": [], "new": [], "slipping": []}
    with STATE_LOCK:
        payload = _load(data_dir)
        known: dict[str, Any] = payload["personas"].setdefault(str(persona_id), {})
        for name in HABITS:
            recent = _days_with(by_day, name, recent_start, target)
            earlier = _days_with(by_day, name, earlier_start, recent_start)
            entry = {"name": name, "recent": recent, "earlier": earlier}
            record = known.get(name) if isinstance(known.get(name), dict) else {}
            if recent >= KEPT_MIN:
                since = str(record.get("since") or "")
                if not since:
                    first = min(day for day, done in by_day.items() if name in done and day >= earlier_start)
                    since = first.isoformat()
                known[name] = {"since": since, "seen": target.isoformat()}
                result["kept"].append({**entry, "since": since})
            elif earlier >= SLIPPING_EARLIER_MIN and recent <= SLIPPING_RECENT_MAX:
                known.pop(name, None)
                result["slipping"].append(entry)
            elif recent >= NEW_MIN and earlier == 0:
                result["new"].append(entry)
            elif recent == 0 and earlier == 0:
                known.pop(name, None)
        try:
            atomic_write_json(Path(data_dir) / HABITS_FILE, payload)
        except OSError as exc:
            logger.debug("[模拟人生] 保存习惯记录失败：%s", exc)
    return result


def _span(since: str, target: date) -> str:
    try:
        days = (target - date.fromisoformat(since)).days
    except ValueError:
        return ""
    if days >= 28:
        return f"坚持了 {days // 7} 周"
    if days >= 10:
        return f"坚持了 {days} 天"
    return ""


def habits_note(assessment: dict[str, list[dict]], target: date) -> str:
    lines = []
    if assessment.get("kept"):
        parts = []
        for item in assessment["kept"]:
            span = _span(item.get("since", ""), target)
            parts.append(f"{item['name']}（近 7 天有 {item['recent']} 天{'，' + span if span else ''}）")
        lines.append("一直在坚持：" + "、".join(parts))
    if assessment.get("new"):
        lines.append("最近刚开始：" + "、".join(f"{item['name']}（这周 {item['recent']} 天）" for item in assessment["new"]))
    if assessment.get("slipping"):
        lines.append(
            "快要放下了："
            + "、".join(f"{item['name']}（上周 {item['earlier']} 天，这周 {item['recent']} 天）" for item in assessment["slipping"])
        )
    if not lines:
        return ""
    return (
        "她的生活习惯：\n"
        + "\n".join(f"- {line}" for line in lines)
        + "\n坚持中的习惯大多照常安排（偶尔偷懒一天也正常）；刚开始的可以继续也可以三分钟热度；"
        "快放下的可以重新捡起，也可以继续搁着，但别当作从来没有过。"
    )


# ------------------------------------------------------------------ mood


def _mood_word(value: float) -> str:
    if value >= 75:
        return "很好"
    if value >= 60:
        return "不错"
    if value >= 45:
        return "一般"
    if value >= 30:
        return "有点低落"
    return "很低落"


def mood_note(data_dir: Path, persona_id: str, plans: Iterable[Any], target: date, *, days: int = 3) -> str:
    """The last ``days`` days' mood and its direction, or "" when nothing is known."""
    start = target - timedelta(days=days)
    recorded = {
        str(entry.get("date")): float(entry["mood"])
        for entry in mood_history.between(data_dir, persona_id, start.isoformat(), (target - timedelta(days=1)).isoformat())
        if isinstance(entry.get("mood"), (int, float))
    }
    words = {}
    for plan in plans:
        day = str(getattr(plan, "date", ""))[:10]
        if start.isoformat() <= day < target.isoformat() and getattr(plan, "mood", ""):
            words[day] = str(plan.mood)
    days_known = sorted(set(recorded) | set(words))
    if not days_known:
        return ""
    parts = []
    for day in days_known:
        bits = [words.get(day, "")]
        if day in recorded:
            bits.append(f"{_mood_word(recorded[day])} {round(recorded[day])}")
        parts.append(f"{day[5:]} " + "，".join(bit for bit in bits if bit))
    trend = ""
    values = [recorded[day] for day in days_known if day in recorded]
    if len(values) >= 2:
        change = values[-1] - values[0]
        trend = "在慢慢变好" if change >= 8 else "在往下走" if change <= -8 else "比较平稳"
    note = "这几天的心情：" + "；".join(parts) + (f"（{trend}）" if trend else "") + "。"
    last = values[-1] if values else None
    if last is not None and last < 40:
        note += "昨天心情不太好，今天可以慢慢缓过来，但不会一觉醒来就完全没事。"
    else:
        note += "今天的心情从这里自然延续，有起伏要有原因。"
    return note


def context(data_dir: Path, persona_id: str, plans: list[Any], target: date) -> str:
    """Both notes joined, for the generator's extra context."""
    sections = []
    try:
        mood = mood_note(data_dir, persona_id, plans, target)
        if mood:
            sections.append(mood)
        habits = habits_note(assess_habits(data_dir, persona_id, plans, target), target)
        if habits:
            sections.append(habits)
    except Exception as exc:
        logger.warning("[模拟人生] 整理心情和习惯失败：%s", exc)
    return "\n\n".join(sections)
