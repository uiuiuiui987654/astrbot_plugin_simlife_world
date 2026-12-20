"""Out with the owner: he is beside her, so she doesn't text him and knows he is there.

2026-12-18 the owner drove her to the mall from the panel (13:00–15:30 in her timeline). At 13:35
she texted him 「等红灯时收音机放的那首歌，到现在还挂在脑子里……找个能坐的地方缓一会儿吧」 as if he
were somewhere else, the last of the day's messages went on a moment they were spending together,
and the timeline itself only said 「和主人在商场玩」.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, Iterable

from astrbot.api import logger

from . import affection

# the timeline lines the panel writes (schedule_edit / view_api) and what the schedule model writes for a day out together
_WITH = re.compile(
    r"主人(?:开车|开着车|骑车)?(?:载|带|送|接)着?她|^(?:开车)?载着?他(?:去|从|回)|载着?主人(?:去|从|回)|"
    r"(?:和|跟|陪)主人(?:一起|一块儿?|在)|陪着?主人|主人陪着?她"
)
# 「给主人发消息」「和主人视频」「等主人来接」: thinking of him, not next to him
_APART = re.compile(r"消息|电话|视频|语音|微信|聊天|发给|回复|等主人|等着主人|想起主人|想到主人|梦")

REFUSAL = "with the owner right now"


def _get(item: Any, key: str) -> str:
    if isinstance(item, dict):
        return str(item.get(key) or "")
    return str(getattr(item, key, "") or "")


def names(data_dir: Any, persona: str) -> tuple[str, ...]:
    """What the timeline may call him besides 「主人」: the address set for this persona (「老大」)."""
    if not data_dir:
        return ()
    try:
        nickname = str(affection.snapshot(Path(data_dir), persona).get("custom_nickname") or "").strip()
    except (OSError, ValueError, TypeError):
        logger.debug("[模拟人生] 读取对主人的称呼失败", exc_info=True)
        return ()
    return (nickname,) if nickname and nickname != "主人" else ()


def _activity(item: Any, names: Iterable[str] = ()) -> str:
    text = _get(item, "activity")
    for name in names or ():
        if name:
            text = text.replace(str(name), "主人")
    return text


def with_owner(item: Any, names: Iterable[str] = ()) -> bool:
    """Whether this timeline block has her and the owner in the same place.

    ``names``: other words for him in the timeline (see :func:`names`); 「和老大在书店挑手账本」 counts too.
    """
    if item is None:
        return False
    text = _activity(item, names)
    return bool(text) and bool(_WITH.search(text)) and not _APART.search(text)


def _minute(clock: str) -> int:
    hour, minute = str(clock).split(":")[:2]
    return int(hour) * 60 + int(minute)


def shared_today(timeline: Iterable[Any], now: Any, names: Iterable[str] = ()) -> str:
    """What they already did together today, once it is over; ``""`` when nothing or still out.

    Back home she told him about the mall as if he had not been there: the memory of the day says
    「去了商场」, not that he was the one walking next to her.
    """
    minute = now.hour * 60 + now.minute
    done = []
    for item in timeline or ():
        if not with_owner(item, names):
            continue
        try:
            start, end = _minute(_get(item, "start")), _minute(_get(item, "end"))
        except (TypeError, ValueError):
            continue
        if start <= minute < end:
            return ""  # still together: chat_note covers it
        if end <= minute and _get(item, "state") != "transit" and _get(item, "location") != "路上":
            done.append(f"{_get(item, 'start')}–{_get(item, 'end')} {_get(item, 'activity')}")
    if not done:
        return ""
    return (
        "【今天你们一起做过的事】" + "；".join(done[-2:]) + "。这段他全程都在你旁边："
        "聊起来是两个人一起的回忆（「下午那家店」「你抓的那个娃娃」），别当成他不知道的事从头讲给他听。"
    )


def chat_note(item: Any, names: Iterable[str] = ()) -> str:
    """What the chat model is told while they are out together; ``""`` when they are not."""
    if not with_owner(item, names):
        return ""
    activity, place = _get(item, "activity"), _get(item, "location")
    if _get(item, "state") == "transit" or place == "路上":
        where = f"你这会儿正和主人在车上（{activity}），他就坐在你旁边"
    else:
        where = f"你这会儿正和主人在{place or '外面'}（{activity}），他就在你身边"
    return (
        f"【你们现在在一起】{where}。他这时发来的话，当成人就在旁边、顺手发给你的：照常短短地回，"
        "可以提你们眼前一起看到的、正在做的事；别问他在哪、在干嘛、吃了没，"
        "也别说「等你」「回头见」「到了喊你」这类两个人分开时才说的话。"
    )


# What they do there. Every line reads with and without 「和主人」 in front, and none of them
# says 吃/买 outside the places meant for it (meals and shopping are counted from the timeline).
OUTINGS: dict[str, tuple[str, ...]] = {
    "海边": ("沿着沙滩走了一段，捡了几个贝壳", "坐在防波堤上吹风，看了会儿浪"),
    "公园": ("绕着湖走了两圈，在长椅上晒了会儿太阳", "看人放风筝，又去看了池子里的鱼"),
    "咖啡馆": ("点了杯热的，靠窗坐了很久", "点了咖啡和一块蛋糕，窝在角落的沙发位里"),
    "书店": ("翻了会儿新书，又去看了文具", "在推荐台前挑了半天，坐在小凳上翻了几页"),
    "美术馆": ("慢慢看完一个展，在喜欢的那幅前站了很久", "逛了常设展，出来在纪念品店挑了明信片"),
    "电影院": ("看了一场电影，出来还在想结局", "看了场电影，抱着一桶爆米花看完的"),
    "商场": ("逛了几家店，试了两件外套，又去喝了杯热奶茶", "从一楼逛到顶楼，抓了会儿娃娃，看了看新出的冬装"),
    "办公室": ("处理了点事，顺手把桌面收拾了一下",),
    "老街": ("钻了几家小店，看人现场捏糖人", "慢慢逛了一圈，在老茶馆里坐了会儿"),
    "食堂": ("坐下来吃了点东西，找的是靠里的位置",),
    "植物园": ("在温室里看了一圈热带植物，拍了不少照片", "沿着步道慢慢走，认了几种叫不上名的花"),
    "河岸步道": ("沿着河慢慢走，看了会儿水鸟", "走到桥头又折回来，在栏杆边站了会儿"),
    "湖畔": ("绕湖走了半圈，坐在栈道边看水面", "在湖边的长椅上坐着，看了会儿野鸭"),
    "露营地": ("支起椅子煮了一壶热茶，围着炉子坐了很久", "搭了天幕，躺在椅子上看了会儿云"),
    "游乐园": ("坐了摩天轮和旋转木马，举着一支棉花糖走了半个园子", "排队坐了过山车，下来腿还有点软"),
    "花店": ("挑了一束花，让店员包了起来", "把店里的花挨个看了一遍，问了几种的名字"),
    "面包店": ("挑了几个刚出炉的面包，在店里坐着歇了会儿",),
    "图书馆": ("找了个靠窗的位置看书", "在书架间转了很久，借了两本带走"),
    "超市": ("推着车逛了一圈，把这周要用的东西挑齐了",),
    "山上": ("爬到观景台，看了会儿远处的城市", "沿着石阶慢慢往上走，半路歇了两回"),
    "江边": ("沿着江堤走了一段，看船慢慢开过去", "在江边的台阶上坐着吹风"),
    "夜市": ("从头逛到尾，看了套圈和捏面人的摊子", "挤在人堆里慢慢逛，手里捧着一杯热饮"),
}


def outing(destination: str, key: str = "", *, owner: bool = True) -> str:
    """The timeline line for the time spent at ``destination`` (the same one for the same ``key``)."""
    destination = str(destination or "").strip()
    lead = f"和主人在{destination}" if owner else f"在{destination}"
    options = OUTINGS.get(destination)
    if not options:
        return lead + "玩"
    digest = hashlib.sha256(f"{key}:{destination}".encode("utf-8")).digest()
    return lead + options[digest[0] % len(options)]
