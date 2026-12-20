"""The character's memory of what actually happened, day by day.

The schedule says what she *planned*; this module remembers what *happened*:
what she ate, the small things she saw on the way, what the owner did with
her in the panel, what she bought, where they drove, what the owner cooked,
photos, gifts, the world event, relationship milestones.

``sync_day`` gathers these from the plugin's stores for one date and merges
them into ``life_memory.json`` (so a day stays remembered after the source
stores roll over). The formatting helpers turn them into short context for

* chat replies (``today_context`` / ``recent_context``),
* proactive messages (``unshared_encounter`` + ``mark_shared``),
* the next day's schedule generation (``recent_context``),
* the panel's 「动态」 timeline (``day_items``).
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

from . import encounters, kitchen_store
from .jsonio import atomic_write_json, synchronized

logger = logging.getLogger("astrbot")

FILE = "life_memory.json"
SCHEMA_VERSION = 1
KEEP_DAYS = 45

MEAL_WORDS = {
    "早餐": ("早餐", "早饭", "吃早"),
    "午餐": ("午餐", "午饭", "吃午", "中饭"),
    "晚餐": ("晚餐", "晚饭", "吃晚"),
}
SOURCE_TEXT = {"home": "在家做的", "out": "在外面吃的", "simple": "简单对付了一下", "delivery": "点的外卖"}
KIND_ICON = {
    "meal": "🍚",
    "encounter": "👀",
    "outing": "🚶",
    "interaction": "💬",
    "purchase": "🛍️",
    "money": "💰",
    "drive": "🚗",
    "delivery": "📦",
    "cooked": "🍳",
    "photo": "📷",
    "world": "🌤️",
    "milestone": "💗",
    "diary": "📔",
    "shopping": "🧺",
}


# --------------------------------------------------------------------- storage


def _path(data_dir: Path) -> Path:
    return Path(data_dir) / FILE


def _load(data_dir: Path) -> dict[str, Any]:
    try:
        payload = json.loads(_path(data_dir).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"schema_version": SCHEMA_VERSION, "personas": {}}
    if not isinstance(payload, dict) or not isinstance(payload.get("personas"), dict):
        return {"schema_version": SCHEMA_VERSION, "personas": {}}
    return payload


def _day_entry(payload: dict[str, Any], persona: str, day: str) -> dict[str, Any]:
    days = payload["personas"].setdefault(str(persona), {})
    entry = days.setdefault(day, {"items": [], "shared": []})
    entry.setdefault("items", [])
    entry.setdefault("shared", [])
    return entry


def _trim(payload: dict[str, Any], today: date) -> None:
    cutoff = (today - timedelta(days=KEEP_DAYS)).isoformat()
    for days in payload["personas"].values():
        for key in [key for key in days if key < cutoff]:
            del days[key]


def _item(day: str, time: str, kind: str, text: str, importance: int, key: str) -> dict[str, Any]:
    return {
        "key": key,
        "date": day,
        "time": str(time or "")[:5],
        "kind": kind,
        "icon": KIND_ICON.get(kind, "·"),
        "text": str(text or "").strip()[:160],
        "importance": max(1, min(3, int(importance))),
    }


# --------------------------------------------------------------------- sources


def _hhmm(value: Any) -> str:
    text = str(value or "")
    if len(text) >= 16 and text[10] in "T ":
        return text[11:16]
    return text[:5] if len(text) >= 5 and text[2:3] == ":" else ""


def _on_day(value: Any, day: str) -> bool:
    return str(value or "")[:10] == day


def _timeline(plan: Any) -> list[Any]:
    return sorted(getattr(plan, "timeline", ()) or (), key=lambda item: str(getattr(item, "start", "")))


def _temperature(weather: Any, name: str) -> float | None:
    try:
        return float(getattr(weather, name, None))
    except (TypeError, ValueError):
        return None


def _weather(plan: Any) -> tuple[str, float | None]:
    weather = getattr(plan, "weather", None)
    condition = str(getattr(weather, "condition", "") or "")
    return condition, _temperature(weather, "temperature_high")


def _minutes(text: str) -> int:
    try:
        hour, minute = str(text).split(":")[:2]
        return int(hour) * 60 + int(minute)
    except (TypeError, ValueError):
        return 0


MEAL_PREP_STARTS = ("做", "煮", "准备", "买", "订", "点")
MEAL_PREP_WORDS = ("做饭", "下厨")
EATING_WORDS = ("吃", "用餐", "就餐")


def _is_meal_block(activity: str, words: Iterable[str]) -> bool:
    """Whether a schedule block is eating this meal (「在公司食堂吃午饭」「午饭：牛肉饭」), not cooking it or doing something after it."""
    text = activity.strip()
    words = tuple(words)
    if text in words:
        return True
    found = [word for word in words if word in text]
    if not found:
        return False
    # 做饭、买菜这类不是在吃；「午饭后散步」「饭前」也不是
    if text.startswith(MEAL_PREP_STARTS) or any(word in text for word in MEAL_PREP_WORDS):
        return False
    for word in found:
        at = text.find(word)
        while at >= 0:
            if text[at + len(word) : at + len(word) + 1] in ("后", "前"):
                return False
            at = text.find(word, at + 1)
    return (
        any(word in text for word in EATING_WORDS)
        or any(text.startswith(word) or f"当{word}" in text for word in found)
    )


def _meals(data_dir: Path, persona: str, day: str, plan: Any) -> list[dict[str, Any]]:
    try:
        state = json.loads((Path(data_dir) / "food_state.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    times: dict[str, tuple[str, str]] = {}
    for item in _timeline(plan):
        activity = str(item.activity)
        for meal, words in MEAL_WORDS.items():
            if meal not in times and _is_meal_block(activity, words):
                times[meal] = (str(item.start), str(item.end))
    eaten: dict[str, dict[str, Any]] = {}
    for entry in state.get("log") or []:
        if isinstance(entry, dict) and str(entry.get("date")) == day and str(entry.get("persona_id")) == str(persona):
            if entry.get("meal"):
                eaten.setdefault(str(entry["meal"]), entry)
    # 日程里写的是「吃早饭」而没写菜名时，菜单记录对不上；这时按当天菜单补上
    menu = (state.get("menus") or {}).get(f"{day}::{persona}") or {}
    for entry in menu.get("meals") or [] if isinstance(menu, dict) else []:
        if isinstance(entry, dict) and str(entry.get("meal") or "") in times:
            eaten.setdefault(str(entry["meal"]), entry)
    result = []
    for meal, entry in eaten.items():
        dish = str(entry.get("dish") or "").strip()
        source = str(entry.get("source") or "")
        if not dish:
            continue
        how = SOURCE_TEXT.get(source, "")
        text = f"{meal}吃了{dish}" + (f"（{how}）" if how else "")
        window = times.get(meal) or _eating_window(plan, dish)
        if not window:
            continue
        start, end = window
        result.append({**_item(day, start, "meal", text, 1, f"meal:{meal}"), "completed_at": end})
    for entry in state.get("shopping") or []:
        if not isinstance(entry, dict) or str(entry.get("date")) != day or str(entry.get("persona_id")) != str(persona):
            continue
        stock_at = entry.get("stock_at")
        time = _hhmm(stock_at) if _on_day(stock_at, day) else ""
        if not time:
            continue
        names = [str(name) for name in (entry.get("items") or [])[:5]]
        items = "、".join(names)
        if items:
            scene = _shopping_scene(plan, names, str(entry.get("scene") or ""), str(entry.get("activity") or ""))
            key = f"shopping:{entry.get('scene') or '超市'}:{items}"
            result.append(_item(day, time, "shopping", f"去{scene}买了{items}", 1, key))
    return result


SHOPPING_WORDS = ("买", "挑", "采购", "补", "逛")


def _shopping_scene(plan: Any, names: list[str], scene: str, activity: str) -> str:
    """Find the shop when the purchase started on the way there."""
    if scene and scene != "路上":
        return scene
    location = ""
    for item in _timeline(plan):
        text = str(getattr(item, "activity", "") or "")
        if any(word in text for word in SHOPPING_WORDS) and (any(name in text for name in names) or (activity and text == activity)):
            place = str(getattr(item, "location", "") or "")
            if place and place != "路上":
                location = place
    if location:
        return location
    found = re.search(r"去(\S{2,4}?)(?:补|买|采购|挑|逛)", activity or "")
    return found.group(1) if found else "超市"


_RECIPE_NOTE = re.compile(r"（[^）]*）|\([^)]*\)")
# 「做X（…），留着晚上再吃」：做好了但这段时间没吃
_EAT_LATER = re.compile(r"留着|待会|晚点|晚上再|明天|再吃|再喝")


def _eating_window(plan: Any, dish: str) -> tuple[str, str] | None:
    """The schedule's eating block for this dish."""
    head = dish[:4]
    if not head:
        return None
    blocks = _timeline(plan)
    for item in blocks:
        activity = str(getattr(item, "activity", "") or "")
        eat, named = activity.find("吃"), activity.find(head)
        # "吃小米粥…" is eating it; "做小米粥…（…配着吃）" is still cooking
        if 0 <= eat < named:
            return str(item.start), str(item.end)
    # 日程常把做和吃写在同一段：「做燕麦牛奶碗（食材…），坐在早餐桌前热热地吃/喝完」
    for item in blocks:
        activity = str(getattr(item, "activity", "") or "")
        named = activity.find(head)
        if named < 0:
            continue
        after = _RECIPE_NOTE.sub("", activity[named + len(head):])
        if ("吃" in after or "喝" in after) and not _EAT_LATER.search(after):
            return str(item.start), str(item.end)
    return None


# 见闻池子小（公交那几句一周就轮完），三周内说过的不再用；池子用完那天就少一件见闻
RECENT_ENCOUNTER_DAYS = 21


def _recent_encounters(payload: dict[str, Any], persona: str, day: str) -> set[str]:
    """Encounter texts from the days just before ``day`` (so the same little scene doesn't come back tomorrow)."""
    try:
        current = date.fromisoformat(day)
    except ValueError:
        return set()
    texts: set[str] = set()
    for key, entry in (payload.get("personas", {}).get(str(persona)) or {}).items():
        try:
            gap = (current - date.fromisoformat(key)).days
        except ValueError:
            continue
        if 0 < gap <= RECENT_ENCOUNTER_DAYS:
            for item in entry.get("items") or []:
                if isinstance(item, dict) and item.get("kind") == "encounter":
                    texts.add(str(item.get("text") or "").split("时，", 1)[-1])
    return texts


def _timeline_items(
    persona: str, day: str, plan: Any, now: datetime | None, recent: set[str] | None = None,
    kept: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """``kept``: encounters already remembered for this day (key → text). They stay word for word —
    she may have told him about one already — as long as the segment they belong to is still the same."""
    condition, high = _weather(plan)
    low = _temperature(getattr(plan, "weather", None), "temperature_low")
    result: list[dict[str, Any]] = []
    used: set[str] = set(recent or ())
    limit = now.hour * 60 + now.minute if now is not None and now.date().isoformat() == day else 24 * 60
    for item in _timeline(plan):
        activity = str(getattr(item, "activity", "") or "")
        location = str(getattr(item, "location", "") or "")
        state = str(getattr(item, "state", "") or "")
        end = _minutes(str(getattr(item, "end", "")))
        if end > limit:
            continue
        if str(getattr(item, "id", "")).startswith("care-tea-"):
            result.append(_item(day, str(item.end), "delivery", "喝了一杯自己点的少糖奶茶", 1, "care:tea"))
            continue
        if encounters.is_on_the_way(activity, location, state):
            tags = encounters.context_tags(activity, location, condition, _minutes(str(item.start)) // 60, high, low)
            key = f"encounter:{item.start}"
            before = str((kept or {}).get(key) or "")
            if before.startswith(f"{activity}时，"):
                text = before[len(activity) + 2:]
            else:
                text = encounters.pick(f"{persona}|{day}|{item.start}|{activity}", tags, exclude=used)
            if text:
                used.add(text)
                result.append(_item(day, str(item.end), "encounter", f"{activity}时，{text}", 1, key))
    return result


def _read(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _store_items(data_dir: Path, persona: str, day: str) -> list[dict[str, Any]]:
    data_dir = Path(data_dir)
    result: list[dict[str, Any]] = []
    # wallet: purchases, money from / to the owner, wishes
    wallet = ((_read(data_dir / "money.json") or {}).get("wallets") or {}).get(str(persona)) or {}
    for entry in wallet.get("transactions") or []:
        if not isinstance(entry, dict) or not _on_day(entry.get("at"), day):
            continue
        kind = str(entry.get("kind") or "")
        amount = float(entry.get("amount") or 0)
        reason = str(entry.get("reason") or "").strip()
        key = f"money:{entry.get('at')}:{reason}"
        if kind == "purchase":
            result.append(_item(day, _hhmm(entry.get("at")), "purchase", reason or "买了点东西", 2 if -amount >= 50 else 1, key))
        elif kind == "master":
            result.append(_item(day, _hhmm(entry.get("at")), "money", f"主人给了 {amount:g} 元" + (f"（{reason}）" if reason else ""), 2, key))
        elif kind == "wish":
            result.append(_item(day, _hhmm(entry.get("at")), "milestone", reason or "实现了一个愿望", 3, key))
    # garage trips
    garage = (((_read(data_dir / "garage.json") or {}).get("personas") or {}).get(str(persona)) or {})
    for trip in garage.get("trips") or []:
        if not isinstance(trip, dict) or not _on_day(trip.get("started_at"), day):
            continue
        destination = str(trip.get("destination") or "外面")
        car = str(trip.get("vehicle_name") or "车")
        with_owner = trip.get("driver") == "master"
        text = f"主人开着{car}带她去了{destination}" if with_owner else f"她自己开着{car}去了{destination}"
        result.append(_item(day, _hhmm(trip.get("started_at")), "drive", text, 3 if with_owner else 2, f"drive:{trip.get('id')}"))
    # panel interactions with the owner
    history = (_read(data_dir / "interactions" / "history.json") or {}).get("items") or []
    for entry in history:
        if not isinstance(entry, dict) or not _on_day(entry.get("at"), day):
            continue
        if entry.get("persona") and entry["persona"] != persona:
            continue
        kind = str(entry.get("kind") or "")
        item_name = str(entry.get("item_name") or "").strip()
        action = str(entry.get("action") or "").strip()
        dish = entry.get("dish") if isinstance(entry.get("dish"), dict) else {}
        if kind == "dish" and dish.get("name"):
            text = f"给主人做了{dish['name']}"
        elif action == "give" and item_name:
            text = f"主人递来了{item_name}"
        elif item_name and action:
            # 面板里是他人在她家、站在那件家具旁边（「我在画室的画作，想扶正」）。原来记成
            # 「主人在画作那儿扶正」，日记照抄成了病句，第二天她还问「你那边画都扶正了没」
            room = str(entry.get("room") or "").strip()
            text = f"主人过来了，在{room + '的' if room else ''}{item_name}那儿，想{action}"
        elif kind == "game":
            text = "和主人玩了一会儿小游戏"
        else:
            text = "和主人在观察窗里说了几句话"
        result.append(_item(day, _hhmm(entry.get("at")), "interaction", text, 2, f"interaction:{entry.get('id')}"))
    # deliveries
    delivered = list((_read(data_dir / "deliveries.json") or {}).get("delivered") or [])
    delivered.extend(entry for entry in wallet.get("delivery_orders") or []
                     if isinstance(entry, dict) and entry.get("delivered_at"))
    for entry in delivered:
        if not isinstance(entry, dict) or str(entry.get("persona")) != str(persona) or not _on_day(entry.get("delivered_at"), day):
            continue
        goods = entry.get("goods") or {}
        result.append(_item(day, _hhmm(entry.get("delivered_at")), "delivery", f"快递送到了：{goods.get('name') or '包裹'}", 1, f"delivery:{entry.get('id')}"))
    # the owner cooked for her
    try:
        cooked = kitchen_store.history(data_dir)
    except kitchen_store.KitchenDataError:
        logger.warning("[模拟人生] 无法读取做饭历史，暂不更新下厨记忆", exc_info=True)
        cooked = []
    for entry in cooked:
        if not isinstance(entry, dict):
            continue
        answered = entry.get("invitation_answered_at")
        if answered and entry.get("invitation_persona") and entry["invitation_persona"] != persona:
            continue
        moment = answered or entry.get("served_at") or entry.get("at")
        if not _on_day(moment, day) or not (answered or entry.get("eaten_by_ai")):
            continue
        label = str(entry.get("label") or "")
        text = (f"主人邀她一起吃{entry.get('dish')}，她已回复邀请" if answered
                else f"主人下厨做了{entry.get('dish')}" + (f"，味道「{label}」" if label else ""))
        result.append(_item(day, _hhmm(moment), "cooked", text, 2,
                            f"cooked:{entry.get('request_id') or entry.get('at')}"))
    # photos
    camera = (((_read(data_dir / "camera_events.json") or {}).get("personas") or {}).get(str(persona))) or []
    for entry in camera if isinstance(camera, list) else []:
        if isinstance(entry, dict) and _on_day(entry.get("at"), day):
            subject = str(entry.get("item_name") or "") or {"character": "她", "room": "房间"}.get(str(entry.get("target")), "")
            result.append(_item(day, _hhmm(entry.get("at")), "photo", f"主人给{subject}拍了照片", 2, f"photo:{entry.get('id')}"))
    # the world event of the day
    world = ((((_read(data_dir / "world_events.json") or {}).get("personas") or {}).get(str(persona))) or {}).get(day)
    if isinstance(world, dict) and world.get("title"):
        result.append(_item(day, "", "world", f"{world['title']}：{world.get('summary') or ''}", 1, "world"))
    # relationship milestones
    relation = (((_read(data_dir / "affection.json") or {}).get("personas") or {}).get(str(persona))) or {}
    for entry in relation.get("milestones") or []:
        if isinstance(entry, dict) and _on_day(entry.get("at"), day):
            result.append(_item(day, _hhmm(entry.get("at")), "milestone", f"和主人的关系变成了「{entry.get('level')}」", 3, f"milestone:{entry.get('level')}"))
    # diary
    diary = ((((_read(data_dir / "diary.json") or {}).get("personas") or {}).get(str(persona))) or {}).get("entries") or []
    for entry in diary:
        if isinstance(entry, dict) and str(entry.get("date")) == day:
            result.append(_item(day, "", "diary", f"写了日记《{entry.get('title') or '这天'}》", 1, f"diary:{entry.get('source')}"))
    return result


# --------------------------------------------------------------------- public API


@synchronized
def sync_day(
    data_dir: Path,
    persona: str,
    day: date,
    plan: Any = None,
    *,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Collect what happened on ``day`` (up to ``now`` for today) and remember it."""
    if not persona:
        return []
    day_text = day.isoformat()
    collected: list[dict[str, Any]] = []
    payload = _load(data_dir)
    recent = _recent_encounters(payload, persona, day_text)
    kept = {
        str(item.get("key")): str(item.get("text") or "")
        for item in ((payload.get("personas", {}).get(str(persona)) or {}).get(day_text) or {}).get("items") or []
        if isinstance(item, dict) and item.get("kind") == "encounter"
    }
    sources: list[tuple[str, Any]] = [("stores", lambda: _store_items(data_dir, persona, day_text))]
    if plan is not None:
        sources.append(("meals", lambda: _meals(data_dir, persona, day_text, plan)))
        sources.append(("timeline", lambda: _timeline_items(persona, day_text, plan, now, recent, kept)))
    for name, source in sources:
        try:
            collected.extend(source())
        except Exception:
            logger.debug("[模拟人生] 生活记忆 %s 读取失败", name, exc_info=True)
    future: set[str] = set()
    if now is not None and now.date() == day:
        limit = now.strftime("%H:%M")
        future = {item["key"] for item in collected if (item.get("completed_at") or item["time"]) > limit}
        collected = [item for item in collected if (item.get("completed_at") or item["time"]) <= limit]
    entry = _day_entry(payload, persona, day_text)
    known = {item.get("key"): item for item in entry["items"] if isinstance(item, dict)}
    changed = False
    for key in future & set(known):
        del known[key]  # written earlier today before it had a time; it hasn't happened yet
        changed = True
    for item in collected:
        if known.get(item["key"]) != item:
            known[item["key"]] = item
            changed = True
    if changed:
        entry["items"] = sorted(known.values(), key=lambda item: (item.get("time") or "99:99", item.get("key") or ""))
        _trim(payload, now.date() if now else day)
        payload["schema_version"] = SCHEMA_VERSION
        atomic_write_json(_path(data_dir), payload)
    return list(entry["items"])


@synchronized
def remember(data_dir: Path, persona: str, day: date, time: str, kind: str, text: str, *, importance: int = 1, key: str) -> bool:
    """Add one thing that happened (``key`` keeps it from being added twice); returns whether it was new."""
    payload = _load(data_dir)
    entry = _day_entry(payload, persona, day.isoformat())
    if any(isinstance(item, dict) and item.get("key") == key for item in entry["items"]):
        return False
    entry["items"].append(_item(day.isoformat(), time, kind, text, importance, key))
    entry["items"].sort(key=lambda item: (item.get("time") or "99:99", item.get("key") or ""))
    payload["schema_version"] = SCHEMA_VERSION
    atomic_write_json(_path(data_dir), payload)
    return True


def day_items(data_dir: Path, persona: str, day: date) -> list[dict[str, Any]]:
    payload = _load(data_dir)
    entry = (payload["personas"].get(str(persona)) or {}).get(day.isoformat()) or {}
    return [item for item in entry.get("items") or [] if isinstance(item, dict)]


def remembered_days(data_dir: Path, persona: str) -> list[str]:
    return sorted((_load(data_dir)["personas"].get(str(persona)) or {}).keys(), reverse=True)


def _join(items: Iterable[dict[str, Any]], limit: int) -> str:
    texts = [str(item.get("text") or "") for item in items if item.get("text")]
    return "；".join(texts[:limit])


def today_context(data_dir: Path, persona: str, today: date, *, limit: int = 8, chat: bool = False) -> str:
    """What already happened today, for chat replies (meals, way, owner).

    ``chat``: a reply to his message, where the chat rules say not to report unasked;
    the proactive writer keeps "可以自然提起".
    """
    items = day_items(data_dir, persona, today)
    if not items:
        return ""
    meals = [item for item in items if item["kind"] == "meal"]
    others = [item for item in items if item["kind"] not in {"meal", "world", "diary"}]
    parts = []
    if meals:
        parts.append(_join(meals, 3))
    if others:
        parts.append(_join(sorted(others, key=lambda item: -int(item.get("importance") or 1))[:limit], limit))
    text = "；".join(part for part in parts if part)
    if not text:
        return ""
    return (
        f"【今天已经发生的事】{text}。"
        "这些是真实经历：被问到（比如早餐吃了什么、路上怎么样）时按这里回答，"
        + (
            "对方没问就不用主动汇报，和他这条消息有关时再顺口带一句。"
            if chat
            else "聊天中可以自然提起，但不要一次全说出来。"
        )
    )


def recent_context(data_dir: Path, persona: str, today: date, *, days: int = 4, per_day: int = 4) -> str:
    """Important things from the previous days (excluding today)."""
    lines = []
    for offset in range(1, days + 1):
        day = today - timedelta(days=offset)
        items = [item for item in day_items(data_dir, persona, day) if int(item.get("importance") or 1) >= 2]
        meals = [item for item in day_items(data_dir, persona, day) if item["kind"] == "meal"] if offset == 1 else []
        if not items and not meals:
            continue
        label = {1: "昨天", 2: "前天"}.get(offset, f"{offset} 天前")
        chosen = sorted(items, key=lambda item: -int(item.get("importance") or 1))[:per_day]
        text = _join(chosen + meals[:1], per_day + 1)
        lines.append(f"- {label}（{day.isoformat()}）：{text}")
    if not lines:
        return ""
    return "【前几天发生的重要事】\n" + "\n".join(lines)


def unshared_encounter(data_dir: Path, persona: str, today: date) -> dict[str, Any] | None:
    payload = _load(data_dir)
    entry = (payload["personas"].get(str(persona)) or {}).get(today.isoformat()) or {}
    shared = set(entry.get("shared") or [])
    candidates = [item for item in entry.get("items") or [] if item.get("kind") == "encounter" and item.get("key") not in shared]
    return candidates[-1] if candidates else None


@synchronized
def mark_shared(data_dir: Path, persona: str, today: date, key: str) -> None:
    payload = _load(data_dir)
    entry = _day_entry(payload, persona, today.isoformat())
    if key not in entry["shared"]:
        entry["shared"].append(key)
        atomic_write_json(_path(data_dir), payload)


def shared_keys(data_dir: Path, persona: str, today: date) -> set[str]:
    entry = (_load(data_dir)["personas"].get(str(persona)) or {}).get(today.isoformat()) or {}
    return set(entry.get("shared") or [])


# --------------------------------------------------------------------- a meal is told once
#
# From a real run: at 12:10 she wrote about the ramen in front of her, at 15:00 the schedule's
# own reason was "跟主人说我午餐吃兰州拉面" and she reported the same lunch again. The wording
# differed, so the repeat guard (shared phrases) let it through.

_MEAL_TEXT = re.compile(r"^(早餐|午餐|晚餐)吃了?(.+?)(?:（[^）]*）)?$")
_DISH_JOINTS = re.compile(r"[配和加与、，,+]")
_PLAIN_FOOD = frozenset({"米饭", "馒头", "青菜", "白粥"})  # says nothing about which meal
# 「番茄意面」嘴上说成「吃面」「面吃一半」；「饭」太泛（「一起吃饭」），不算
_STAPLE_TAILS = {"面": ("吃面", "面吃"), "粥": ("喝粥", "粥喝", "吃粥"), "粉": ("吃粉", "粉吃")}


def told_key(item: dict[str, Any]) -> str:
    return f"told:{item.get('key')}"


def _dish_pieces(dish: str) -> set[str]:
    """Pieces of a dish name that identify it: every three characters, and each part's last two."""
    pieces: set[str] = set()
    for part in _DISH_JOINTS.split(str(dish or "")):
        part = part.strip()
        if len(part) < 2:
            continue
        pieces.update(part[start:start + 3] for start in range(len(part) - 2))
        if part[-2:] not in _PLAIN_FOOD:
            pieces.add(part[-2:])
            pieces.update(_STAPLE_TAILS.get(part[-1], ()))
    return pieces


def meals_mentioned(text: str, items: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """The meal items ``text`` talks about: by the meal's name ("午饭") or a piece of the dish ("拉面")."""
    raw = str(text or "")
    found = []
    for item in items or []:
        if not isinstance(item, dict) or item.get("kind") != "meal":
            continue
        match = _MEAL_TEXT.match(str(item.get("text") or ""))
        if not match:
            continue
        meal, dish = match.group(1), match.group(2)
        # a meal not eaten yet is told only by its dish: 「你午饭打算吃啥」 at 10:30 says nothing about hers
        named = not item.get("planned") and any(word in raw for word in MEAL_WORDS.get(meal, ()))
        if named or any(piece in raw for piece in _dish_pieces(dish)):
            found.append(item)
    return found


# 菜单里这一餐的大概时间（菜单没写 windows 时）；离开饭还早的餐（早上说「晚饭打算做…」）不算讲过
MEAL_START = {"早餐": "06:00", "午餐": "11:00", "晚餐": "17:00"}
MENU_LEAD_MINUTES = 120


def _menu_meals(data_dir: Path, persona: str, today: date, now: datetime | None = None) -> list[dict[str, Any]]:
    """Today's menu meals as meal items (「午餐吃番茄意面」), eaten yet or not.

    The life memory writes a meal only after its block is over, but she talks about lunch
    before and while eating it ("等会儿去食堂吃碗番茄意面", "刚坐下吃面"): those count as told too.
    """
    state = _read(Path(data_dir) / "food_state.json") or {}
    menu = (state.get("menus") or {}).get(f"{today.isoformat()}::{persona}") if isinstance(state, dict) else None
    if not isinstance(menu, dict):
        return []
    windows = menu.get("windows") if isinstance(menu.get("windows"), dict) else {}
    result = []
    for entry in menu.get("meals") or []:
        if not isinstance(entry, dict):
            continue
        meal, dish = str(entry.get("meal") or ""), str(entry.get("dish") or "").strip()
        if meal not in MEAL_WORDS or not dish:
            continue
        if now is not None and now.date() == today:
            start = str(windows.get(meal) or MEAL_START[meal]).split("-")[0].strip()
            if now.hour * 60 + now.minute < _minutes(start) - MENU_LEAD_MINUTES:
                continue
        result.append({"kind": "meal", "key": f"meal:{meal}", "date": today.isoformat(), "text": f"{meal}吃{dish}", "planned": True})
    return result


def _meal_candidates(data_dir: Path, persona: str, today: date, now: datetime | None = None) -> list[dict[str, Any]]:
    items = [item for item in day_items(data_dir, persona, today) if item.get("kind") == "meal"]
    known = {item.get("key") for item in items}
    try:
        planned = _menu_meals(data_dir, persona, today, now)
    except Exception:
        logger.debug("[模拟人生] 读取今天的菜单失败", exc_info=True)
        planned = []
    return items + [item for item in planned if item["key"] not in known]


def meals_told(data_dir: Path, persona: str, today: date) -> list[dict[str, Any]]:
    """Today's meals she has already told him about (eaten, or on today's menu)."""
    shared = shared_keys(data_dir, persona, today)
    return [item for item in _meal_candidates(data_dir, persona, today) if told_key(item) in shared]


def note_meals_told(data_dir: Path, persona: str, today: date, text: str, *, now: datetime | None = None) -> list[str]:
    """Remember which of today's meals ``text`` (something she just sent him) was about.

    ``now``: a menu meal still more than two hours off isn't counted (only when given).
    """
    told = meals_mentioned(text, _meal_candidates(data_dir, persona, today, now))
    for item in told:
        mark_shared(data_dir, persona, today, told_key(item))
    return [str(item.get("text") or "") for item in told]
