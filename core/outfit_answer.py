"""Answers to "what are you wearing / doing" that ignore what she is really wearing / doing.

Two simulated days in a row: "你今天穿的什么" → "白紫系女仆装，银白长发，淡紫眼睛，鲸鱼尾巴和耳鳍。"
while the day's outfit was something else entirely. The note asking her to use today's outfit
was not enough, so a reply that names nothing of today's outfit is rewritten once.
"""

from __future__ import annotations

import re
from typing import Any

from .reply_rhythm import asks_her_doing, asks_outfit

_CJK = re.compile(r"[一-鿿]")
# pairs every outfit text and every answer share; they say nothing about the clothes
_GENERIC = frozenset("今天 穿的 穿着 一件 一条 一双 搭配 配饰 颜色 衣服 这套 的是".split())

RETRY_NOTE = (
    "（他问的是你今天实际穿的衣服，你刚才答成了固定形象。今天实际穿的是：{outfit}。"
    "照这套说一两样单品，口语、一句话，别列清单，也别报发色、眼睛、耳鳍、尾巴。）"
)


# wording both sides use around the clothes: "今天穿着…" / "今天穿的是…" once matched on "天穿"
_FILLER = re.compile(r"今天|现在|穿着|穿的是|穿的|穿了|穿上|整体|风格|搭配|配以|配上|一身|一套")


def _pairs(text: str) -> set[str]:
    chars = _CJK.findall(_FILLER.sub("|", str(text or "")))
    return {a + b for a, b in zip(chars, chars[1:])} - _GENERIC


# her body, not her clothes: "鲸鱼耳鳍和尾巴" once matched a whale hair clip in the outfit
_BODY = re.compile(r"长发|短发|头发|发色|卷发|眼睛|眼眸|瞳|耳鳍|鱼鳍|尾巴")


def _clothes_only(reply: str) -> str:
    return "".join(part for part in re.split(r"[，,。！？!?、；;\s]", str(reply or "")) if not _BODY.search(part))


def outfit_texts(outfit: Any) -> list[str]:
    if outfit is None:
        return []
    texts = [str(getattr(outfit, "summary", "") or "")]
    for item in getattr(outfit, "items", None) or ():
        texts.append(str(getattr(item, "name", "") or ""))
    return [text for text in texts if text.strip()]


def misses(reply: str, user_text: str, outfit: Any) -> str:
    """Today's outfit summary when he asked about her clothes and the reply names none of it, else ``""``."""
    if not asks_outfit(user_text):
        return ""
    texts = outfit_texts(outfit)
    if not texts:
        return ""
    # match on the items, not the summary's mood words ("舒适", "居家"), and on two pieces at
    # least: "卫衣配运动裤" shares only "运动" with 灰色运动短裤 and was still wrong
    names = texts[1:] or texts
    wanted = set().union(*(_pairs(text) for text in names))
    if len(_pairs(_clothes_only(reply)) & wanted) >= 2:
        return ""
    return texts[0]


# "在干嘛" → "在等你呢，老大。" while she was painting (a simulated day); the pattern and the
# subject check ("猜猜我在干嘛" / "他在干嘛" are not about her) are reply_rhythm.asks_her_doing
DOING_NOTE = (
    "（他问你在干嘛，你刚才没说你此刻在做的事。你此刻在：{activity}。"
    "照这个用自己的话说一句，口语、短，别说「在等你」这种空话。）"
)


def doing_misses(reply: str, user_text: str, activity: str) -> bool:
    """He asked what she is doing and the reply shares nothing with her current activity."""
    if not asks_her_doing(user_text) or not str(activity or "").strip():
        return False
    return not (_pairs(reply) & _pairs(activity))

def asks_doing(text: str) -> bool:
    return asks_her_doing(text)


_MAIN = ("dress", "top", "bottom", "other")


def plain_answer(outfit: Any) -> str:
    """"今天穿的白色 T 恤配黑色休闲长裤。" from the items, for when the model keeps getting it wrong."""
    items = [item for item in getattr(outfit, "items", None) or () if getattr(item, "category", "") in _MAIN]
    items.sort(key=lambda item: _MAIN.index(item.category))
    names = [str(item.name) for item in items[:2] if getattr(item, "name", "")]
    return f"今天穿的{'配'.join(names)}。" if names else ""