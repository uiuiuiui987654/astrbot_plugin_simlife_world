"""She changes something at home from the chat, and the house really changes.

12-16 he said 「丢了 换我俩合照」 about the moon picture in the bedroom and she agreed. For two
days she kept saying 「回去就把旧的换下来」 while the picture stayed on the wall, and the next
evening she straightened the same moon picture again. Agreeing was all she could do: nothing let
her touch the house. ``apply`` is that hand: it finds the piece she means (「卧室那幅画」), does one
thing to it (swap what it shows, move it, put it away, take it out, back to how it was) and
writes it where the panel and her own prompts read the house from (``home_decor``).

When she is out, a swap is written down for the moment she is back home, so 「回去就换」 is true
and the picture changes when she walks in.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from . import home_art, home_decor, home_finish

RESTYLE, MOVE, STORE, RESTORE, RESET = "restyle", "move", "store", "restore", "reset"

# checked in this order: 「换回原来的」 is a reset, 「拿出来放回客厅」 a restore
ACTION_WORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (RESET, ("恢复", "原样", "换回", "还原", "reset")),
    (RESTORE, ("放回", "拿出来", "摆回", "取出来", "restore")),
    (STORE, ("收起", "收纳", "收走", "拿走", "撤掉", "撤走", "取下来不挂", "丢", "扔", "store")),
    (MOVE, ("挪", "搬", "移", "摆到", "放到", "move")),
    (RESTYLE, ("换", "挂", "改", "贴", "铺", "change", "replace", "restyle")),
)

PICTURE_WORDS = ("画", "照片", "合照", "相框", "海报", "挂画", "相片", "照片墙")
# what she calls the soft parts of a piece: 「床单」 is the bed, 「沙发套」 the sofa
ALIASES: dict[str, tuple[str, ...]] = {
    "bed": ("床单", "被套", "被子", "被罩", "床品", "四件套", "枕套", "枕头", "床笠"),
    "sofa": ("沙发套", "沙发垫", "沙发罩", "沙发巾"),
    "cinema_sofa": ("沙发套", "沙发垫"),
    "dining_room_table": ("桌布", "餐桌布"),
    "dining_table": ("桌布", "餐桌布"),
    "coffee_table": ("桌布",),
    "plush": ("抱枕", "玩偶", "靠枕"),
    "blanket": ("毯子", "盖毯"),
    "bath_towel": ("毛巾",),
    "yoga_mat": ("垫子",),
}
# the parts of a room that are not furniture (kept by ``home_decor`` under ``@<room>/<part>``)
SURFACE_WORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("curtain", ("窗帘", "帘子", "纱帘")),
    ("rug", ("地毯", "地垫")),
    ("floor", ("木地板", "地板", "地面", "地砖")),
    ("wall", ("墙面", "墙壁", "墙纸", "壁纸", "墙漆", "墙布", "墙")),
)
ROOM_ALIASES = {"房间": "卧室", "睡房": "卧室", "卧房": "卧室", "饭厅": "餐厅", "洗手间": "浴室", "卫生间": "浴室"}


def action_of(action: str, content: str = "", room: str = "") -> str:
    text = str(action or "").strip().lower()
    for name, words in ACTION_WORDS:
        if any(word in text for word in words):
            return name
    if str(content or "").strip():
        return RESTYLE
    if str(room or "").strip():
        return MOVE
    return ""


def _rooms(items: list[dict[str, Any]]) -> list[str]:
    seen: list[str] = []
    for item in items:
        room = str(item.get("room") or "").strip()
        if room and room not in seen:
            seen.append(room)
    return seen


def room_in(text: str, rooms: list[str]) -> str:
    """The room of the house ``text`` names (「卧室那幅画」「房间里的画」), or ``""``."""
    raw = str(text or "")
    for room in sorted(rooms, key=len, reverse=True):
        if room in raw:
            return room
    for alias, room in ROOM_ALIASES.items():
        if alias in raw and room in rooms:
            return room
    return ""


_FILLER = re.compile(r"[的那这幅张副个面里上中墙边旁\s]|一下|那个|这个")


def _core(target: str, rooms: list[str]) -> str:
    text = str(target or "")
    for word in list(rooms) + list(ROOM_ALIASES):
        text = text.replace(word, "")
    return _FILLER.sub("", text)


def find_item(
    items: list[dict[str, Any]],
    target: str,
    *,
    entries: dict[str, dict[str, Any]] | None = None,
    room_hint: str = "",
    here: str = "",
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """The piece ``target`` means and, when it is not clear, the ones it could be.

    ``items`` is the house as built; ``entries`` her changes (a frame also answers to the name of
    the picture it shows now). ``here`` is the room she is in, which settles 「这幅画」.
    """
    wanted = str(target or "").strip()
    if not wanted:
        return None, []
    entries = entries or {}
    rooms = _rooms(items)
    room = room_in(wanted, rooms) or room_in(room_hint, rooms)
    core = _core(wanted, rooms)
    about_picture = any(word in wanted for word in PICTURE_WORDS)
    scored: list[tuple[int, int, dict[str, Any]]] = []
    for index, item in enumerate(items):
        item_id = str(item.get("id") or "")
        entry = entries.get(item_id) if isinstance(entries.get(item_id), dict) else {}
        art = entry.get("art") if isinstance(entry.get("art"), dict) else {}
        names = [str(item.get("name") or ""), *ALIASES.get(item_id, ())]
        names += [str(art.get(key) or "") for key in ("title", "previous", "content")]
        names = [_FILLER.sub("", name) for name in names if name]
        item_room = str(entry.get("room") or item.get("room") or "")
        score = 0
        if wanted == item_id:
            score = 100
        elif core and core in names:
            score = 90
        elif core and len(core) >= 2 and any(core in name or name in core for name in names if len(name) >= 2):
            score = 70
        elif about_picture and item_id in home_art.ART_ITEMS:
            score = 50
        if not score:
            continue
        if room:
            score += 20 if item_room == room else -45
        elif here and item_room == here:
            score += 10
        if score > 0:
            scored.append((score, -index, item))
    if not scored:
        return None, []
    scored.sort(key=lambda entry: (entry[0], entry[1]), reverse=True)
    best = scored[0][0]
    top = [item for score, _index, item in scored if score == best]
    same_place = {(str(item.get("room") or ""), str(item.get("name") or "")) for item in top}
    if len(same_place) == 1:
        return top[0], top  # three canvases in the studio are one answer to 「画室的画」
    top.sort(key=lambda item: items.index(item))
    return None, top


def surface_in(target: str, items: list[dict[str, Any]], room: str = "") -> str:
    """``wall`` / ``floor`` / ``rug`` / ``curtain`` when ``target`` means that part of a room, else ``""``.

    「照片墙」「墙上的画」 are pictures, and 「衣帽间的地毯」 is the round rug that stands there as a piece.
    """
    text = str(target or "")
    if any(word in text for word in PICTURE_WORDS):
        return ""
    for part, words in SURFACE_WORDS:
        word = next((word for word in words if word in text), "")
        if not word:
            continue
        if part == "rug" and any(
            word in str(item.get("name") or "") and (not room or str(item.get("room") or "") == room)
            for item in items
        ):
            return ""
        return part
    return ""


def _alias_in(target: str, item_id: str, name: str) -> str:
    """The part of the piece she named (「床单」) when it is not the piece's own name."""
    text = str(target or "")
    return next((word for word in ALIASES.get(item_id, ()) if word in text and word not in name), "")


def home_arrival(timeline: Any, now: datetime, at_home) -> datetime | None:
    """When she is next at home, or ``None`` when she is there now (or nothing says she is out)."""
    from .models import minute_of_day

    minute = now.hour * 60 + now.minute
    current = None
    later: list[tuple[int, Any]] = []
    for item in timeline or ():
        try:
            start, end = minute_of_day(item.start), minute_of_day(item.end)
        except (AttributeError, TypeError, ValueError):
            continue
        if start <= minute < end:
            current = item
        elif start > minute:
            later.append((start, item))
    if current is None or at_home(str(getattr(current, "location", "") or "")):
        return None
    for start, item in sorted(later, key=lambda entry: entry[0]):
        if at_home(str(getattr(item, "location", "") or "")):
            return now.replace(hour=start // 60, minute=start % 60, second=0, microsecond=0)
    # nothing today brings her home: the last thing of the day ends there
    return (now + timedelta(days=1)).replace(hour=7, minute=30, second=0, microsecond=0)


_SAID_SWAP = re.compile(
    r"(?:把|将)?(?P<target>[^，,。！？!?\s把将]{0,14}?(?:挂画|照片墙|合照|照片|相框|海报|画作|画))"
    r"(?:给|都|已经|也)?(?:换成|换上|改成|换了张|换了幅)了?"
    r"(?P<content>[^，,。！？!?\s]{2,20})"
)
# a plan, a wish or a question is not a change: 「要不把画换成合照」「回去就把画换成…」「换成合照了吗」
_NOT_DONE = (
    "吗", "？", "?", "要不", "想把", "想换", "打算", "准备", "明天", "后天", "回头", "改天", "下次", "等会",
    "待会", "一会", "回去", "到家", "如果", "要是", "应该", "该把", "还没", "没换", "能不能", "可以把",
    "不如", "帮我", "你把", "你那", "让我", "要把", "得把", "再把", "就把", "会把", "想着", "说好", "记得",
)
_TAIL = re.compile(r"[了啦呢哦呀喔嘛吧～~]+$")
# 「把床单换成了浅蓝色的」「卧室的墙刷成了奶白色」: counted only when the words name a colour or a pattern
_SAID_RECOLOR = re.compile(
    r"(?:把|将)?(?P<target>[^，,。！？!?\s把将]{0,10}?(?:床单|被套|被子|四件套|沙发套|桌布|窗帘|地毯|地板|墙面|墙纸|壁纸|墙))"
    r"(?:给|都|已经|也)?(?:换成|换上|改成|刷成|涂成|漆成|铺成|换了套|换了条|换了张)了?"
    r"(?P<content>[^，,。！？!?\s]{2,16})"
)


def said_swap(text: str) -> tuple[str, str] | None:
    """``(target, content)`` when she says a picture *has been* swapped, else ``None``.

    Her proactive messages are written without tools, so 「把卧室那幅画换成了向日葵」 would be
    words only; the caller makes the house follow what she said.
    """
    for sentence in re.split(r"(?<=[。！？!?\n])", str(text or "")):
        if not sentence.strip() or sentence.rstrip().endswith(("？", "?", "吗", "么")):
            continue
        # clause by clause: 「刚到家，顺手把画换成了鲸鱼」 is done, 「到家就把画换成鲸鱼」 is a plan
        for clause in re.split(r"[，,；;。！!\n]", sentence):
            match = _SAID_SWAP.search(clause)
            recolor = None if match else _SAID_RECOLOR.search(clause)
            match = match or recolor
            if not match or any(word in clause for word in _NOT_DONE) or "了" not in clause[match.start():]:
                continue
            content = _TAIL.sub("", match.group("content"))
            target = match.group("target")
            if recolor and not home_finish.visible(home_finish.describe(content, floor=True)):
                continue
            if len(content) >= 2 and target and content not in target:
                return target, content
    return None


def follow_words(
    data_dir: Path,
    persona: str,
    items: list[dict[str, Any]],
    text: str,
    *,
    here: str = "",
    now: datetime | None = None,
) -> dict[str, Any] | None:
    """Make the house match a swap she just said she did; ``None`` when she said no such thing."""
    said = said_swap(text)
    if not said:
        return None
    target, content = said
    entries = home_decor.overrides(data_dir, persona)
    rooms = _rooms(items)
    part = surface_in(target, items, room_in(target, rooms) or here)
    if part:
        room = room_in(target, rooms) or here
        if not room:
            return None
        key = home_decor.surface_key(room, part)
    else:
        item, _candidates = find_item(items, target, entries=entries, here=here)
        if item is None:
            return None
        key = str(item.get("id") or "")
        if key not in home_art.ART_ITEMS and not home_finish.visible(home_finish.describe(content)):
            return None
    for look in ((entries.get(key) or {}).get("art"), (entries.get(key) or {}).get("note")):
        if isinstance(look, dict) and content in str(look.get("content") or ""):
            return None  # already how it is (she is only mentioning it)
    result = apply(
        data_dir, persona, items,
        target=target if part or key not in home_art.ART_ITEMS else key,
        action="换内容", content=content, here=here, now=now, by="她",
    )
    return result if result.get("ok") else None


def _options(candidates: list[dict[str, Any]]) -> str:
    names: list[str] = []
    for item in candidates:
        name = f"{item.get('room')}的{item.get('name')}"
        if name not in names:
            names.append(name)
    return "、".join(names[:8])


def apply(
    data_dir: Path,
    persona: str,
    items: list[dict[str, Any]],
    *,
    target: str,
    action: str = "",
    content: str = "",
    room: str = "",
    here: str = "",
    now: datetime | None = None,
    back_home_at: datetime | None = None,
    by: str = "",
) -> dict[str, Any]:
    """Do one change. ``items`` is the house as built (no overrides applied).

    Returns ``ok``, ``message`` (what happened, for her to put in her own words), ``summary`` (one
    line for the panel and the change log) and, for a swapped picture, ``item_id`` and ``look`` so
    a real picture can be drawn afterwards.
    """
    moment = (now or datetime.now()).replace(tzinfo=None)
    result = _apply(
        data_dir, persona, items, target=target, action=action, content=content, room=room,
        here=here, moment=moment, back_home_at=back_home_at, by=by,
    )
    if result.get("ok") and result.get("summary"):
        home_decor.log_change(data_dir, persona, str(result["summary"]), by=by, now=moment)
    return result


def _apply_surface(
    data_dir: Path, persona: str, part: str, room: str, what: str, content: str,
    *, moment: datetime, back_home_at: datetime | None, by: str,
) -> dict[str, Any]:
    """Repaint a wall, change a floor or a rug: the parts of a room that are not furniture."""
    name = home_decor.SURFACES[part]
    key = home_decor.surface_key(room, part)
    if what == RESET:
        if not home_decor.clear_look(data_dir, persona, key).get("ok"):
            return {"ok": False, "message": f"{room}的{name}本来就是原样。"}
        return {"ok": True, "message": f"改回去了：{room}的{name}又是原来的样子。", "summary": f"{room}的{name}恢复原样", "room": room}
    if what != RESTYLE:
        return {"ok": False, "message": f"{name}搬不走也收不起来，只能换个样子（说颜色、花色{'或材质' if part == 'floor' else ''}）或者恢复原样。"}
    text = " ".join(str(content or "").split())
    if not text:
        return {"ok": False, "message": f"要把{room}的{name}改成什么样？说出颜色或花色再改。"}
    finish = home_finish.describe(text, floor=part == "floor")
    away = back_home_at is not None and back_home_at.replace(tzinfo=None) > moment
    result = home_decor.restyle(
        data_dir, persona, key, text, previous=name, picture=False, by=by, now=moment,
        effective_at=back_home_at if away else None, finish=finish,
    )
    if not result.get("ok"):
        return {"ok": False, "message": str(result.get("error") or "没改成。")}
    if away:
        when = back_home_at.strftime("%H:%M")
        return {
            "ok": True, "pending": True, "room": room,
            "message": f"记下了：你现在不在家，{when} 左右到家后{room}的{name}会改成「{text}」。现在还没动，别说已经弄好了；可以说回去就弄。",
            "summary": f"{room}的{name}到家后改成「{text}」",
        }
    seen = "家里看得到。" if home_finish.visible(finish) else "不过面板里画不出这个样子，只记了下来（说颜色或花色才看得出来）。"
    return {
        "ok": True, "room": room, "pending": False,
        "message": f"改好了：{room}的{name}现在是「{text}」，{seen}用你自己的话说一句就行，别复述这段。",
        "summary": f"{room}的{name}改成了「{text}」",
    }


def _apply(
    data_dir: Path,
    persona: str,
    items: list[dict[str, Any]],
    *,
    target: str,
    action: str,
    content: str,
    room: str,
    here: str,
    moment: datetime,
    back_home_at: datetime | None,
    by: str,
) -> dict[str, Any]:
    entries = home_decor.overrides(data_dir, persona)
    rooms = _rooms(items)
    what = action_of(action, content, room)
    if not what:
        return {"ok": False, "message": "没看懂要怎么改：换内容、挪动、收起、放回、恢复原样，选一个。"}
    surface_room = room_in(target, rooms) or room_in(room, rooms) or here
    part = surface_in(target, items, surface_room)
    if part:
        if not surface_room:
            return {"ok": False, "message": f"是哪个房间的{home_decor.SURFACES[part]}？家里有：" + "、".join(rooms) + "。"}
        return _apply_surface(
            data_dir, persona, part, surface_room, what, content, moment=moment, back_home_at=back_home_at, by=by,
        )
    item, candidates = find_item(items, target, entries=entries, room_hint="" if what == MOVE else room, here=here)
    if item is None:
        if candidates:
            return {"ok": False, "message": f"家里对得上的有：{_options(candidates)}。说清楚是哪一个再改。"}
        return {"ok": False, "message": f"家里没有「{str(target)[:20]}」这件东西，没法改。别说已经改了。"}
    item_id = str(item.get("id") or "")
    name = str(item.get("name") or item_id)
    entry = entries.get(item_id) if isinstance(entries.get(item_id), dict) else {}
    item_room = str(entry.get("room") or item.get("room") or "")
    stored = bool(entry.get("stored"))
    away = back_home_at is not None and back_home_at.replace(tzinfo=None) > moment
    when = back_home_at.strftime("%H:%M") if away else ""

    if what == RESTYLE:
        text = " ".join(str(content or "").split())
        if not text:
            return {"ok": False, "message": f"要把{item_room}的{name}换成什么？说出新的内容再改。"}
        if stored:
            home_decor.restore(data_dir, persona, item_id)
        picture = item_id in home_art.ART_ITEMS
        finish = {} if picture else home_finish.describe(text)
        alias = "" if picture else _alias_in(target, item_id, name)
        if alias and alias not in text:
            text = f"{text.rstrip('的')}的{alias}"  # 「床单」+「浅蓝色条纹」: what is on the bed now
        result = home_decor.restyle(
            data_dir, persona, item_id, text,
            previous=name, picture=picture, by=by, now=moment,
            effective_at=back_home_at if away else None, finish=finish,
        )
        if not result.get("ok"):
            return {"ok": False, "message": str(result.get("error") or "没换成。")}
        look = result.get("look") or {}
        old = str(look.get("previous") or name)
        if away:
            message = (
                f"记下了：你现在不在家，{when} 左右到家后{item_room}的{old}会换成「{text}」。"
                "现在还没换，别说已经换好了；可以说回去就换。"
            )
            summary = f"{item_room}的{old}到家后换成「{text}」"
        elif picture:
            message = (
                f"换好了：{item_room}的{old}已经取下来，现在挂的是「{text}」，家里看得到。"
                "用你自己的话说一句换好了就行，别复述这段。"
            )
            summary = f"{item_room}的{old}换成了「{text}」"
        else:
            seen = "家里看得到。" if home_finish.visible(finish) else "样子记下了（说了颜色或花色，面板里才看得出来）。"
            message = f"改好了：{item_room}的{name}现在是「{text}」，{seen}用你自己的话说一句就行，别复述这段。"
            summary = f"{item_room}的{name}改成了「{text}」"
        return {
            "ok": True, "message": message, "summary": summary, "item_id": item_id, "look": look,
            "picture": picture, "pending": bool(result.get("pending")), "room": item_room,
        }

    if away and what in (MOVE, STORE, RESTORE, RESET):
        return {
            "ok": False,
            "message": f"你现在不在家，{when} 左右才到家，这会儿动不了{name}。等到家了再改，现在别说已经弄好了。",
        }

    if what == MOVE:
        wanted_room = room_in(room, rooms)
        if not wanted_room:
            return {"ok": False, "message": "要挪到哪个房间？家里有：" + "、".join(rooms) + "。"}
        if wanted_room == item_room and not stored:
            return {"ok": False, "message": f"{name}本来就在{wanted_room}。"}
        try:
            x = float(item.get("x") if item.get("x") is not None else 50) / 100
            y = float(item.get("y") if item.get("y") is not None else 50) / 100
        except (TypeError, ValueError):
            x, y = 0.5, 0.5
        result = home_decor.place(data_dir, persona, item_id, wanted_room, x, y)
        if not result.get("ok"):
            return {"ok": False, "message": str(result.get("error") or "没挪成。")}
        return {
            "ok": True, "message": f"挪好了：{name}从{item_room}搬到了{wanted_room}，家里看得到。",
            "summary": f"{name}从{item_room}搬到了{wanted_room}", "item_id": item_id,
        }

    if what == STORE:
        if stored:
            return {"ok": False, "message": f"{name}已经收起来了。"}
        home_decor.store(data_dir, persona, item_id)
        return {
            "ok": True, "message": f"收好了：{item_room}的{name}收起来了，屋里现在没有它。想再摆出来可以放回。",
            "summary": f"{item_room}的{name}收起来了", "item_id": item_id,
        }

    if what == RESTORE:
        result = home_decor.restore(data_dir, persona, item_id)
        if not result.get("ok"):
            return {"ok": False, "message": f"{name}没有收起来，就在{item_room}。"}
        return {"ok": True, "message": f"放回去了：{name}重新摆在{item_room}。", "summary": f"{name}放回了{item_room}", "item_id": item_id}

    result = home_decor.clear_look(data_dir, persona, item_id)
    if not result.get("ok"):
        return {"ok": False, "message": f"{item_room}的{name}本来就是原样。"}
    return {"ok": True, "message": f"换回去了：{item_room}这里又是原来的{name}。", "summary": f"{item_room}的{name}恢复原样", "item_id": item_id}
