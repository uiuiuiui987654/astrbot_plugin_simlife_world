"""When a private message reaches her while her schedule says she is asleep.

With no reply delay configured she answers at once, so the reply has to sound like
it came from bed: still on the phone just after lying down, woken by the notification
in the middle of the night, or half awake shortly before getting up. Rule-based.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from .models import minute_of_day

JUST_LAY_DOWN = 45  # minutes after going to bed she may still be on her phone
ABOUT_TO_WAKE = 40  # minutes before getting up


def _is_sleep(item: Any) -> bool:
    return str(getattr(item, "state", "") or "") == "sleep" or "睡觉" in str(getattr(item, "activity", "") or "")[:6]


def _night_sleep(plan: Any, minute: int) -> tuple[int, int] | None:
    """``(minutes since she lay down, minutes until she gets up)`` when ``minute`` is in a night's sleep."""
    items = list(getattr(plan, "timeline", ()) or ())
    for index, item in enumerate(items):
        start, end = minute_of_day(item.start), minute_of_day(item.end)
        if not (start <= minute < end) or not _is_sleep(item):
            continue
        if start == 0:
            # the night started yesterday; the evening sleep block tonight tells roughly when she lies down
            # with no sleep block before 24:00 (bedtime at midnight or later) she went to bed at 24:00 at the earliest
            bedtime = next((minute_of_day(other.start) for other in reversed(items) if _is_sleep(other) and minute_of_day(other.end) == 24 * 60), 24 * 60)
            since = minute + (24 * 60 - bedtime)
            return since, end - minute
        if end == 24 * 60:
            following = next((minute_of_day(other.end) for other in items if _is_sleep(other) and minute_of_day(other.start) == 0), 7 * 60)
            return minute - start, (24 * 60 - minute) + following
        if end - start >= 3 * 60:
            return minute - start, end - minute
        return None  # a nap
    return None


def phase(plan: Any, now: datetime) -> str:
    """``"in_bed"``, ``"woken"``, ``"waking"`` or ``""`` when she isn't in a night's sleep."""
    found = _night_sleep(plan, now.hour * 60 + now.minute)
    if found is None:
        return ""
    since, until = found
    if since <= JUST_LAY_DOWN:
        return "in_bed"
    if until <= ABOUT_TO_WAKE:
        return "waking"
    return "woken"


NOTES = {
    "in_bed": (
        "【刚躺下】你已经关灯躺下了，还在被窝里看手机。回复短一点、懒一点，带点困意；"
        "聊两句就会想睡，可以自然地说要睡了。不要说自己在做别的事。"
    ),
    "woken": (
        "【被吵醒】你本来睡着了，被他的消息提示音吵醒，迷迷糊糊摸到手机。"
        "只回很短的一句，口齿不清、反应慢都正常；可以嘟囔一句被吵醒了，但别发火，也别清醒地长篇聊天。"
        "如果他接着聊，你会说要接着睡。"
    ),
    "waking": (
        "【快醒了】你还在赖床，半睡半醒地看了眼手机。回复短，带点刚醒的懵，可以说再睡五分钟。"
    ),
    # a real night: she messaged him at 00:15 ("你半夜还醒着没"), he answered "醒着呢，啥事",
    # and she replied "嗯……吵醒我了。大半夜的，啥事啊"
    "awake": (
        "【半夜还醒着】你本该在睡，但还醒着，而且刚才是你先给他发的消息，他现在是在回你。"
        "别说被他吵醒，也别问他「啥事」——接着你自己刚才说的话聊，回复短一点、带点困意。"
    ),
}
WROTE_FIRST_MINUTES = 30


def she_wrote_first(last_proactive_at: Any, now: datetime, tz: Any = None) -> bool:
    """She sent him a message herself within the last half hour."""
    from .utils import parse_datetime

    try:
        sent = parse_datetime(str(last_proactive_at or ""), tz) if last_proactive_at else None
    except (TypeError, ValueError):
        return False
    return sent is not None and timedelta(0) <= now - sent <= timedelta(minutes=WROTE_FIRST_MINUTES)
# The chat rules say not to mention what she is doing unless asked; these notes are the
# exception and must say so, or the model is caught between the two.
OVERRIDE = "（这一条可以带半句自己的状态，优先于「不主动提自己在干嘛」的规则。）"
NOTES = {phase: text + OVERRIDE for phase, text in NOTES.items()}


def note(plan: Any, now: datetime) -> str:
    return NOTES.get(phase(plan, now), "")


def woken_memory(now: datetime) -> str:
    hour = now.hour
    when = "半夜" if hour < 5 or hour >= 23 else "睡着后"
    return f"{when}被主人的消息吵醒，迷迷糊糊回了一句"


BUSY_STATES = {
    "transit": "在路上（{what}），手上不方便打字",
    "busy": "正在{what}，手头有事",
    "focus": "正在专心{what}",
}


def busy_note(item: Any) -> str:
    """For a reply she sends straight away while busy or on the way somewhere; ``""`` otherwise.

    With no reply delay she answers at once even while cycling across town, and wrote whole
    chatty paragraphs. A person in that moment sends one short line, maybe "等会儿说".
    """
    if item is None or _is_sleep(item):
        return ""
    state = str(getattr(item, "state", "") or "")
    availability = str(getattr(item, "availability", "") or "")
    if state not in BUSY_STATES and availability not in ("low", "blocked"):
        return ""
    what = str(getattr(item, "activity", "") or "忙别的")[:20]
    doing = BUSY_STATES.get(state, "正在{what}，不太方便聊").format(what=what)
    return (
        f"【手上正忙】你此刻{doing}，是抽空看了一眼手机。只回很短的一句；"
        "正事可以简单答，闲聊可以说「等会儿说」「忙完找你」，不用解释自己在忙什么细节。"
        + OVERRIDE
    )
