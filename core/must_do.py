"""Things the owner says a day must contain (the panel's 日程控制台).

They are stored as ordinary schedule requirements whose text starts with 【必须安排】, so the
existing storage, pruning and "used once when the day is first planned" rules apply unchanged.
Two things set them apart from a wish: the prompt lists them as fixed points of the day, and the
generated timeline is checked for them — a day without one is sent back to the model with the
missing entry named. The last attempt only logs it: a day that misses one beats no day at all.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable

from .models import minute_of_day

PREFIX = "【必须安排】"
MAX_TEXT = 120
_TIMED = re.compile(r"^(\d{2}:\d{2})-(\d{2}:\d{2})\s+(.+)$", re.S)
_CLOCK = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$|^24:00$")
_CJK = re.compile(r"[一-鿿]+")
_WORD = re.compile(r"[A-Za-z0-9]{2,}")
# words that say *that* something happens, not *what*: "去书店" and "在书店挑手账" share 书店
_FILLER = re.compile(r"必须|一定|记得|安排|主人|老大|一起|一下|[去到在要和跟把给让陪带个的了吧呢啊得]")


@dataclass(frozen=True)
class MustItem:
    text: str
    start: str = ""
    end: str = ""

    @property
    def label(self) -> str:
        return f"{self.start}-{self.end} {self.text}" if self.start else self.text


def build(text: str, start: str = "", end: str = "") -> MustItem:
    """A validated entry; raises ``ValueError`` with a message the owner can read."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    start, end = str(start or "").strip(), str(end or "").strip()
    if not text:
        raise ValueError("要安排的事是空的")
    if len(text) > MAX_TEXT:
        raise ValueError(f"太长了，{MAX_TEXT} 字以内")
    if text.startswith(PREFIX):
        text = text[len(PREFIX):].strip()
    if bool(start) != bool(end):
        raise ValueError("开始和结束时间要么都填，要么都不填")
    if start:
        if not (_CLOCK.match(start) and _CLOCK.match(end)):
            raise ValueError("时间写成 14:00 这样")
        if minute_of_day(start) >= minute_of_day(end):
            raise ValueError("结束时间要晚于开始时间")
    return MustItem(text, start, end)


def requirement_text(item: MustItem) -> str:
    return PREFIX + item.label


def parse(requirement: str) -> MustItem | None:
    """The entry a stored requirement stands for; ``None`` for an ordinary wish."""
    raw = str(requirement or "").strip()
    if not raw.startswith(PREFIX):
        return None
    body = raw[len(PREFIX):].strip()
    found = _TIMED.match(body)
    if found and _CLOCK.match(found.group(1)) and _CLOCK.match(found.group(2)):
        return MustItem(found.group(3).strip(), found.group(1), found.group(2))
    return MustItem(body) if body else None


def split(requirements: Iterable[Any]) -> tuple[list[MustItem], list[Any]]:
    """``(must items, the other requirements)`` of a day's stored requirements."""
    must, wishes = [], []
    for requirement in requirements:
        item = parse(getattr(requirement, "requirement", requirement))
        if item is None:
            wishes.append(requirement)
        else:
            must.append(item)
    return must, wishes


def prompt_section(items: Iterable[MustItem]) -> str:
    lines = [f"- {item.label}" for item in items]
    if not lines:
        return ""
    return (
        "主人指定这一天必须安排的行程（每一条都要作为时间线里单独的一段出现，不能省略、不能并进别的活动、"
        "不能挪到别的日子；写了时间的就排在那个时间，活动或地点里要写明这件事；"
        "其余安排围着它们排，和天气、体力冲突时调整别的活动）：\n" + "\n".join(lines)
    )


# The same thing said another way. The schedule prompt asks for concrete wording, so the day
# says 「窝在沙发上小睡一会儿」「冲个热水澡」「简单做个炒饭当晚餐」 where the owner wrote 午睡、洗澡、晚饭
# (2026-12-15: all three were reported missing although the day had them).
_SAME = (
    (re.compile(r"小睡|小憩|打盹|眯一?会儿?|眯一下|午觉"), "午睡"),
    (re.compile(r"(?:冲|泡|洗)?(?:个|了|一个)?(?:热水|热)?澡|淋浴|沐浴"), "洗澡"),
    (re.compile(r"早餐"), "早饭"),
    (re.compile(r"午餐|中饭|中午饭"), "午饭"),
    (re.compile(r"晚餐"), "晚饭"),
    (re.compile(r"用餐|就餐"), "吃饭"),
)


def _same_words(text: str) -> str:
    for pattern, word in _SAME:
        text = pattern.sub(word, text)
    return text


# A meal entry is met by cooking or eating at that time, not only by the word 晚饭:
# 「给主人做晚饭 17:00-18:30」 is 「17:20 做鱼头豆腐汤」 in the day itself.
_MEAL = re.compile(r"饭|餐|吃|宵夜|夜宵")
_COOK = re.compile(r"做|煮|下厨|烧|炖|炒|掌勺|备菜")
_FOOD = re.compile(r"饭|餐|吃|粥|面|汤|菜|饺|馄饨|包子|炒|煮|炖|煎|烤|饼|粉|宵夜|夜宵")
_NOT_FOOD = re.compile(r"菜市场|买菜|菜单|菜谱|面试|见面|外面|里面|对面|面对|面前|表面|会面|当面|面膜|面料|吃药")
# when a meal entry gives no time, the meal itself says roughly when
_MEAL_HOURS = (("早饭", 5 * 60, 10 * 60 + 30), ("午饭", 10 * 60 + 30, 14 * 60 + 30), ("晚饭", 16 * 60, 21 * 60 + 30),
               ("宵夜", 21 * 60, 24 * 60), ("夜宵", 21 * 60, 24 * 60))


def _meal_window(item: MustItem) -> tuple[int, int, int] | None:
    """``(begin, end, minutes needed)`` for a meal entry, from its time or the meal it names."""
    if item.start:
        begin, finish = minute_of_day(item.start), minute_of_day(item.end)
        return begin, finish, min(30, (finish - begin + 1) // 2)
    text = _same_words(item.text)
    for word, begin, finish in _MEAL_HOURS:
        if word in text:
            return begin, finish, 1
    return None


# what a meal entry says beyond "a meal": 「和主人去海底捞吃火锅」 needs 海底捞 / 火锅 in the day,
# 「给主人做晚饭」 any dinner she cooks
_MEAL_WORDS = re.compile(
    r"早饭|午饭|晚饭|宵夜|夜宵|吃饭|饭|餐|吃|顿|简单|一点|点|今天|明天|早上|上午|中午|下午|傍晚|晚上|夜里|[0-9:：\-~～—]+"
)


def _meal_specifics(text: str) -> set[str]:
    return _keys(_COOK.sub(" ", _MEAL_WORDS.sub(" ", _same_words(text))))


def _meal_met(item: MustItem, timeline: list[Any]) -> bool:
    """A meal entry met by a cooking (「做晚饭」) or eating block in its window.

    Only a plain meal entry: one naming a place, a dish or a kind of meal (海底捞、寿司、烛光晚餐) is met
    by a block that says so too, not by any dinner at that time.
    """
    text = _same_words(item.text)
    if not _MEAL.search(_NOT_FOOD.sub("", text)):
        return False
    window = _meal_window(item)
    if window is None:
        return False
    begin, finish, needed = window
    cooking = bool(_COOK.search(text))
    specifics = _meal_specifics(item.text)
    for entry in timeline:
        said = _NOT_FOOD.sub("", _said(entry))
        if not _FOOD.search(said) or (cooking and not _COOK.search(said)):
            continue
        if specifics and not any(key in _same_words(said).lower() for key in specifics):
            continue
        first, last = _span(entry)
        if min(last, finish) - max(first, begin) >= needed:
            return True
    return False


def _keys(text: str) -> set[str]:
    text = _same_words(text)
    keys = {word.lower() for word in _WORD.findall(text)}
    for run in _CJK.findall(_FILLER.sub(" ", text)):
        if len(run) == 1:
            continue
        keys.update(run[index:index + 2] for index in range(len(run) - 1))
    return keys


def _said(entry: Any) -> str:
    if isinstance(entry, dict):
        return f"{entry.get('activity', '')}{entry.get('location', '')}"
    return f"{getattr(entry, 'activity', '')}{getattr(entry, 'location', '')}"


def _span(entry: Any) -> tuple[int, int]:
    start = entry.get("start") if isinstance(entry, dict) else getattr(entry, "start", "")
    end = entry.get("end") if isinstance(entry, dict) else getattr(entry, "end", "")
    return minute_of_day(str(start)), minute_of_day(str(end))


def _is_met(item: MustItem, timeline: Iterable[Any]) -> bool:
    timeline = list(timeline)
    keys = _keys(item.text)
    if item.start:
        begin, finish = minute_of_day(item.start), minute_of_day(item.end)
        needed = min(30, (finish - begin + 1) // 2)
    if _meal_met(item, timeline):
        return True
    for entry in timeline:
        said = _same_words(_said(entry)).lower()
        if keys and not any(key in said for key in keys):
            continue
        if not keys and _same_words(item.text).lower() not in said:
            continue
        if not item.start:
            return True
        first, last = _span(entry)
        if min(last, finish) - max(first, begin) >= needed:
            return True
    return False


def missing(items: Iterable[MustItem], timeline: Iterable[Any]) -> list[MustItem]:
    """The entries the timeline does not carry (by its own words, and at the stated time)."""
    entries = list(timeline)
    return [item for item in items if not _is_met(item, entries)]


def check(items: Iterable[MustItem], timeline: Iterable[Any]) -> None:
    """Raise ``ValueError`` naming the entries the timeline leaves out."""
    left = missing(items, timeline)
    if left:
        raise ValueError(
            "主人指定必须安排的行程没排进时间线：" + "；".join(item.label for item in left)
            + "。每一条都要有单独的一段，时间按写的来，活动或地点里写明这件事"
        )
