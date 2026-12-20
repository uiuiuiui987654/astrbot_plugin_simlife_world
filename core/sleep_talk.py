"""When a private message reaches her while her schedule says she is asleep.

With no reply delay configured she answers at once, so the reply has to sound like
it came from bed: still on the phone just after lying down, woken by the notification
in the middle of the night, or half awake shortly before getting up. Rule-based.
"""

from __future__ import annotations

import re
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
        "他说的是生病、难受、害怕、出了事，先接住他这句，哪怕只有几个字，不能只顾着说自己被吵醒。"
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
    # he wrote again a few minutes after her last reply from bed: this message didn't wake her
    "still_up": (
        "【还醒着】几分钟前你就在回他消息，手机还在手边，人迷迷糊糊的。"
        "别再说被他吵醒，也别重新问他「啥事」，短短接他这句；困了就说要接着睡。"
    ),
}
WROTE_FIRST_MINUTES = 30
STILL_UP_MINUTES = 30  # he wrote again before she put the phone down


def she_wrote_first(last_proactive_at: Any, now: datetime, tz: Any = None) -> bool:
    """She sent him a message herself within the last half hour."""
    from .utils import parse_datetime

    try:
        sent = parse_datetime(str(last_proactive_at or ""), tz) if last_proactive_at else None
    except (TypeError, ValueError):
        return False
    return sent is not None and timedelta(0) <= now - sent <= timedelta(minutes=WROTE_FIRST_MINUTES)


def still_up(last_note_at: Any, now: datetime) -> bool:
    """She answered him from bed a few minutes ago, so this message didn't wake her."""
    try:
        return isinstance(last_note_at, datetime) and timedelta(0) <= now - last_note_at <= timedelta(minutes=STILL_UP_MINUTES)
    except TypeError:  # naive vs aware after a timezone change
        return False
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


# "等我收完碗盘再聊" / "忙完找你" / "晚点说"
_LATER = re.compile(r"(?:再|慢慢)(?:聊|说)|等会儿?(?:说|聊)|[一待]会儿?(?:说|聊)|晚点(?:说|聊|找)|忙完|回头(?:说|聊)")


def put_off(replies: list[str] | tuple) -> bool:
    """One of her last three replies already said she'd talk later."""
    return any(_LATER.search(str(text or "")) for text in list(replies or ())[-3:])


def busy_note(item: Any, asked: bool = False, put_off_before: bool = False) -> str:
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
    head = f"【抽空回他】你此刻{doing}，是抽空看了一眼手机。（这段是给你参考的，别照抄里面的词。）"
    if asked:
        # he asked "在干嘛": "不用解释在忙什么" + "等会儿说" contradicted the question note and the persona,
        # and an answer that skips the activity is rewritten (outfit_answer.doing_misses)
        return head + "他问你在干嘛：就用一句口语照实说你手上这件事是什么（别只说「在忙」），几个字就够，说完收住，别展开聊。" + OVERRIDE
    # no quoted canned line: the model copied 「等会儿说」「忙完找你」 into every busy-time reply; asked to
    # say it every time, a real model ended five replies in a row with 「等我收完碗盘再聊」
    later = (
        "你最近已经说过忙完再聊了，这条别再说，也别提手上的事，直接接他的话。" if put_off_before
        else "闲聊可以简单接一句，想先搁着就说一声，不必每次都说。"
    )
    return (
        head + "只回很短的一句；正事可以简单答。" + later
        + "他在说累、难受、紧张这类心情时，先好好接住那一句，别拿忙挡回去。不用解释自己在忙什么细节。" + OVERRIDE
    )
