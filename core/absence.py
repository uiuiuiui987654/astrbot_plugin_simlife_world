"""When the owner has been away for days.

* After two quiet days, and again after five, a private chat gets one gentle
  "最近忙吗" — queued as a follow-up for the evening; nothing after that.
* The first message after two days or more is flagged, so her reply notices he
  is back (glad, relieved, maybe a little sulky) instead of carrying on as if
  he had written yesterday.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from pathlib import Path

from astrbot.api import logger

from . import followups, owner_rhythm

TOPIC = followups.MISSING_HIM
CHECK_IN_AFTER_DAYS = (2, 5)
CHECK_IN_AT = time(19, 30)
WELCOME_AFTER = timedelta(days=2)


def days_away(away: timedelta | None) -> int:
    return int(away.total_seconds() // 86400) if away is not None else 0


async def queue_check_in(data_dir: Path, umo: str, now: datetime) -> bool:
    """On the 2nd and 5th quiet day, one evening check-in; returns whether one was queued."""
    away = owner_rhythm.away_for(data_dir, umo, now)
    days = days_away(away)
    if days not in CHECK_IN_AFTER_DAYS:
        return False
    due = max(datetime.combine(now.date(), CHECK_IN_AT, tzinfo=now.tzinfo), now)
    added = followups.add(
        data_dir,
        umo,
        topic=TOPIC,
        text=f"已经 {days} 天没来了",
        due=due,
        expires=datetime.combine(now.date(), time(23, 0), tzinfo=now.tzinfo),
        now=now,
        extra={"days": days},
    )
    if added:
        logger.info("[模拟人生] %s 主人 %s 天没来了，今晚轻轻问一句", umo, days)
    return added


def check_in_intent(days: int) -> str:
    if days >= 5:
        return (
            f"主人已经 {days} 天没来找你了，你之前问过一次他也没回。再轻轻说一句就好："
            "说你有点想他，或者分享一件小事让他知道你在；不要抱怨、不要追问，说完就不再催。"
        )
    return (
        f"主人已经 {days} 天没来找你了。想轻轻问一句最近是不是很忙，"
        "像惦记一个人那样自然，不抱怨他不理你，也不连着问好几个问题。"
    )


def welcome_note(days: int) -> str:
    return (
        f"【主人回来了】主人已经 {days} 天没来找你了，这是他回来后说的话。"
        "回复里自然地表现出你注意到了（开心、松了口气，或者带一点点小委屈都行，看你们的关系和你的性格），"
        "然后接住他说的内容；别审问他去哪了，也别一直抱怨。"
    )
