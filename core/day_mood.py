"""Today's mood follows from yesterday and from what happens, instead of a random word.

The mood used to be drawn from a list of vibes ("浪漫", "清新", "知性"…) that the body-state
model doesn't even read as emotions, so every day landed at the same neutral score and she
was "心情不错" all week. Now it starts from last night's recorded mood, drifts back toward
her usual level, is pushed by the day's small event, and wobbles a little: on roughly one
day in eight or nine she gets up in a bad mood, and a bad day takes a while to wear off.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterable

USUAL = 65.0
SPREAD = 10.0
TIERS = (
    (80, ("开心", "雀跃", "期待")),
    (66, ("平静", "放松", "悠闲")),
    (58, ("慵懒", "有点懒", "心不在焉")),
    (48, ("烦躁", "疲惫", "低落")),
    (0, ("难过", "失落", "低落")),
)


def level(yesterday: float | None, event_mood: int, rng: random.Random, usual: float | None = None) -> float:
    """Today's mood score. ``usual`` is her own recent average: only a night clearly worse
    (or better) than what is normal for her carries over, so a dull week can't spiral down."""
    carried = 0.0 if yesterday is None or usual is None else (float(yesterday) - float(usual)) * 0.5
    return max(20.0, min(95.0, USUAL + 6 + carried + int(event_mood or 0) * 3 + rng.gauss(0, SPREAD)))


def word_for(value: float, pool: Iterable[Any], rng: random.Random) -> str:
    """An emotion word for ``value``; one from the configured pool when it names that feeling."""
    for floor, words in TIERS:
        if value >= floor:
            configured = [str(item) for item in pool or [] if str(item) in words]
            return rng.choice(configured or list(words))
    return "平静"


def recent_moods(data_dir: Path | None, persona_id: str, target: date, days: int = 7) -> list[float]:
    """Recorded evening moods before ``target``, oldest first."""
    if data_dir is None:
        return []
    from . import mood_history

    start, end = (target - timedelta(days=days)).isoformat(), (target - timedelta(days=1)).isoformat()
    by_day: dict[str, float] = {}
    for entry in mood_history.between(data_dir, persona_id, start, end) or []:
        if isinstance(entry.get("mood"), (int, float)):
            by_day[str(entry.get("date"))] = float(entry["mood"])
    return [by_day[day] for day in sorted(by_day)]


def yesterday_mood(data_dir: Path | None, persona_id: str, target: date) -> float | None:
    moods = recent_moods(data_dir, persona_id, target, days=1)
    return moods[-1] if moods else None


def event_mood(data_dir: Path | None, persona_id: str, target: date) -> int:
    if data_dir is None:
        return 0
    from . import world_events

    event = world_events.recent(data_dir, persona_id, target.isoformat()) or {}
    try:
        return int(event.get("mood") or 0)
    except (TypeError, ValueError):
        return 0


def pick(data_dir: Path | None, persona_id: str, target: date, pool: Iterable[Any]) -> str:
    rng = random.Random(f"{persona_id}:{target.isoformat()}:mood")
    moods = recent_moods(data_dir, persona_id, target)
    yesterday = yesterday_mood(data_dir, persona_id, target)
    usual = sum(moods) / len(moods) if len(moods) >= 3 else None
    value = level(yesterday, event_mood(data_dir, persona_id, target), rng, usual)
    return word_for(value, pool, rng)
