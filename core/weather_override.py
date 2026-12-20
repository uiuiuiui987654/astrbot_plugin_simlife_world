"""Weather the owner sets by hand for today or a coming day (the panel's 日程控制台).

The plugin's weather is simulated per date (``models.weather_for_date``) and read from there by
the schedule generator, the calendar note, the panel and every new plan. A day set here simply
takes the place of the simulated one, so all of them agree without knowing about the console.
A plan that already exists keeps its own copy of the weather: ``apply_to_plans`` brings it in line.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, timedelta
from typing import Any
from pathlib import Path

from . import models
from .jsonio import atomic_write_json, synchronized
from .models import Weather

FILE = "weather_overrides.json"
SCHEMA_VERSION = 1
# yesterday's weather is still quoted in today's trend note
KEEP_PAST_DAYS = 3


def _read(data_dir: Path) -> dict[str, Weather]:
    try:
        stored = json.loads((Path(data_dir) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    days = stored.get("days") if isinstance(stored, dict) else None
    result: dict[str, Weather] = {}
    for day, value in (days or {}).items() if isinstance(days, dict) else ():
        try:
            date.fromisoformat(str(day))
            result[str(day)] = Weather.from_dict(value)
        except (TypeError, ValueError):
            continue  # one broken entry does not take the other days with it
    return result


def _write(data_dir: Path, days: dict[str, Weather]) -> None:
    atomic_write_json(
        Path(data_dir) / FILE,
        {"schema_version": SCHEMA_VERSION, "days": {day: days[day].to_dict() for day in sorted(days)}},
    )


@synchronized
def install(data_dir: Path, today: date | None = None) -> int:
    """Load the stored days (dropping those long past) and put them in force; returns how many."""
    days = _read(data_dir)
    if today is not None:
        oldest = (today - timedelta(days=KEEP_PAST_DAYS)).isoformat()
        kept = {day: weather for day, weather in days.items() if day >= oldest}
        if len(kept) != len(days):
            _write(data_dir, kept)
            days = kept
    models.set_weather_overrides(days)
    return len(days)


@synchronized
def set_day(data_dir: Path, day: date, weather: Weather) -> None:
    days = _read(data_dir)
    days[day.isoformat()] = weather
    _write(data_dir, days)
    models.set_weather_overrides(days)


@synchronized
def clear_day(data_dir: Path, day: date) -> bool:
    """Back to the simulated weather for ``day``; False when nothing was set."""
    days = _read(data_dir)
    if days.pop(day.isoformat(), None) is None:
        return False
    _write(data_dir, days)
    models.set_weather_overrides(days)
    return True


def apply_to_plans(storage: Any, day: date, was: Weather | None = None) -> int:
    """Give the plans that already exist for ``day`` the day's weather; returns how many changed.

    A plan keeps the weather it was made with, and that is the weather she talks about. With a
    weather set by hand every plan of the day takes it; after it is taken back (``was`` is what
    had been set) only the plans still carrying it return to the simulated weather. In memory
    only: the caller saves the plans.
    """
    target = models.weather_for_date(day)
    by_hand = models.weather_set_by_hand(day) is not None
    changed = 0
    for key, plan in list(storage.plans.items()):
        if plan.date != day.isoformat() or plan.weather == target:
            continue
        if not by_hand and (was is None or plan.weather != was):
            continue
        storage.plans[key] = replace(plan, weather=target)
        changed += 1
    return changed


def preset(day: date, condition: str) -> Weather:
    """What ``condition`` would look like on ``day``: the season's temperatures shifted the usual way."""
    simulated = models.simulated_weather_for_date(day)
    if condition == simulated.condition:
        return simulated
    old_low, old_high, _ = models.WEATHER_KINDS.get(simulated.condition, (0, 0, ""))
    new_low, new_high, note = models.WEATHER_KINDS.get(condition, (0, 0, ""))
    high = max(-30, min(45, simulated.temperature_high - old_high + new_high))
    low = max(-30, min(high, simulated.temperature_low - old_low + new_low))
    return Weather(condition, low, high, note)
