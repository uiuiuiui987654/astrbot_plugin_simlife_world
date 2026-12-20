"""Comparing a stored timestamp with "now" without tripping over time zones.

Saved files hold ISO strings written both with a UTC offset (from the plugin's zoned clock) and
without one (older data, helpers that fell back to ``datetime.now()``). Python refuses to compare
the two kinds, so every comparison against a stored time goes through :func:`align`.
"""

from __future__ import annotations

from datetime import datetime


def align(moment: datetime, reference: datetime) -> datetime:
    """``moment`` expressed the way ``reference`` is: with its zone, or as plain local time."""
    if (moment.tzinfo is None) == (reference.tzinfo is None):
        return moment
    if reference.tzinfo is not None:
        return moment.replace(tzinfo=reference.tzinfo)  # a stored plain time is the plugin's local time
    return moment.astimezone().replace(tzinfo=None)


def parse(value: object, reference: datetime) -> datetime | None:
    """The stored ISO time aligned to ``reference``; ``None`` when it is empty or unreadable."""
    try:
        return align(datetime.fromisoformat(str(value or "")), reference)
    except (TypeError, ValueError):
        return None
