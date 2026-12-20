"""Plain facts about what she is doing, for chat replies, so the model doesn't invent physics.

A real chat: her schedule said she was drawing on a pen display; she told him to keep his hands
off because the tail she just inked was "还湿着", had to "等它干透", and when he asked how a
screen could be wet she insisted "数位屏上也得晾啊". The model mixed up digital and paper drawing.
Rule-based; only activities that are easy to get wrong.
"""

from __future__ import annotations

from typing import Any

FACTS = (
    (
        ("数位屏", "数位板", "板绘", "绘画板", "iPad画", "平板画", "电脑上画", "用电脑画"),
        "你用的是数位屏/电子设备画画：没有颜料、不会湿、不用等干、不用洗笔，画错了能撤销；"
        "累的是眼睛、手腕和肩颈。",
    ),
    (
        ("水彩", "油画", "丙烯", "国画", "颜料"),
        "你在用真颜料画画：要等干、要洗笔，手上可能沾颜料。",
    ),
    (
        ("跑步机",),
        "你在家里的跑步机上跑，不在外面；喘、出汗，不方便长时间打字。",
    ),
    (
        ("泡澡", "泡浴"),
        "你在浴缸里泡着，手机放在旁边，手是湿的，回消息慢。",
    ),
    (
        ("热剩菜", "剩菜"),
        "你吃的是之前剩下的菜热了一下，不是刚做的。",
    ),
)


# 同组的常识互斥，只取先匹配上的那条：「数位屏画水彩风插画」是电子画，不是真颜料
GROUPS = {0: "paint", 1: "paint"}


def facts_for(activity: Any) -> str:
    text = str(activity or "")
    found, groups = [], set()
    for index, (words, fact) in enumerate(FACTS):
        if not any(word in text for word in words):
            continue
        group = GROUPS.get(index)
        if group is not None:
            if group in groups:
                continue
            groups.add(group)
        found.append(fact)
    return "".join(found[:2])


def chat_note(item: Any) -> str:
    """``""`` when nothing about the current activity is worth spelling out."""
    if item is None:
        return ""
    facts = facts_for(getattr(item, "activity", ""))
    if not facts:
        return ""
    return "【你此刻在做的事，常识别说错】" + facts + "聊到这件事时按这些常识说，别编和它矛盾的细节。"
