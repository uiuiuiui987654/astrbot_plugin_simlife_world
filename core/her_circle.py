"""A few people in her life who stay the same from day to day.

Without the personal-network plugin she had no one: a "和朋友吃饭" in the schedule was a
stranger invented on the spot, never seen again. This keeps three people (picked once from
a small cast, the same for a persona every time), tells the schedule who they are and when
she last saw them, records each day she meets one, and lets her private chats know them.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any, Iterable

from .jsonio import STATE_LOCK, atomic_write_json

FILE = "her_circle.json"
CAST = (
    ("林小满", "大学室友", "在广告公司做设计，常加班，嘴上抱怨但其实很拼"),
    ("阿杰", "高中同学", "在老街开了家小咖啡店，总拿新豆子让她试"),
    ("周老师", "楼下邻居", "退休的语文老师，阳台种满了花，见面总塞点吃的"),
    ("苏苏", "画画认识的朋友", "自由插画师，作息比她还乱，常一起赶稿"),
    ("小葵", "健身房认识的朋友", "瑜伽教练，元气满满，老拉她去上课"),
    ("陈默", "表哥", "在外地读研，偶尔视频，过年才见得到"),
    ("阿宁", "初中同桌", "在医院当护士，三班倒，约饭总要提前一周"),
)
SIZE = 3
NOTES_PER_PERSON = 4


def enabled(config: dict) -> bool:
    """Her built-in circle, unless switched off or the personal-network plugin supplies the people."""
    if (config.get("personal_network_integration", {}) or {}).get("enable", False):
        return False
    return bool((config.get("delivery_settings", {}) or {}).get("her_circle_enable", True))


def _load(data_dir: Path) -> dict[str, Any]:
    try:
        payload = json.loads((Path(data_dir) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"schema_version": 1, "personas": {}}
    if not isinstance(payload, dict) or not isinstance(payload.get("personas"), dict):
        return {"schema_version": 1, "personas": {}}
    return payload


def people(data_dir: Path, persona: str) -> list[dict]:
    """Her circle, created the first time it is asked for."""
    with STATE_LOCK:
        payload = _load(data_dir)
        found = payload["personas"].get(str(persona))
        if isinstance(found, list) and found:
            return found
        start = int(hashlib.md5(str(persona).encode("utf-8")).hexdigest(), 16)
        picked = [CAST[(start + step * 3) % len(CAST)] for step in range(SIZE)]
        circle = [
            {"id": f"circle_{index}", "name": name, "relation": relation, "detail": detail, "seen": []}
            for index, (name, relation, detail) in enumerate(dict.fromkeys(picked))
        ]
        payload["personas"][str(persona)] = circle
        atomic_write_json(Path(data_dir) / FILE, payload)
        return circle


def _items(plan: Any) -> list[Any]:
    timeline = plan.get("timeline") if isinstance(plan, dict) else getattr(plan, "timeline", ())
    return list(timeline or ())


def _activity(item: Any) -> str:
    return str(item.get("activity") if isinstance(item, dict) else getattr(item, "activity", "") or "")


def met_in(plan: Any, circle: Iterable[dict]) -> dict[str, str]:
    """``{name: activity}`` for people from her circle named in the plan."""
    found: dict[str, str] = {}
    for item in _items(plan):
        text = _activity(item)
        for person in circle:
            name = str(person.get("name") or "")
            if name and name in text and name not in found:
                found[name] = text[:40]
    return found


def note_plan(data_dir: Path, persona: str, plan: Any) -> list[str]:
    """Remember whom she sees on the plan's day; returns their names."""
    day = str(plan.get("date") if isinstance(plan, dict) else getattr(plan, "date", ""))[:10]
    circle = people(data_dir, persona)
    met = met_in(plan, circle)
    if not met or not day:
        return []
    with STATE_LOCK:
        payload = _load(data_dir)
        stored = payload["personas"].get(str(persona)) or circle
        for person in stored:
            what = met.get(str(person.get("name") or ""))
            if not what:
                continue
            seen = [entry for entry in person.get("seen") or [] if entry.get("date") != day]
            seen.append({"date": day, "text": what})
            person["seen"] = seen[-NOTES_PER_PERSON:]
        payload["personas"][str(persona)] = stored
        atomic_write_json(Path(data_dir) / FILE, payload)
    return list(met)


def _line(person: dict, before: date) -> str:
    seen = [entry for entry in person.get("seen") or [] if str(entry.get("date") or "") < before.isoformat()]
    last = f"；上次 {seen[-1]['date'][5:]}：{seen[-1]['text']}" if seen else "；最近没见"
    return f"- {person['name']}（{person['relation']}）：{person['detail']}{last}"


def schedule_block(data_dir: Path, persona: str, target: date) -> str:
    circle = people(data_dir, persona)
    return (
        "【她身边的人】这几个人一直在她生活里，不要每天编新名字；人设里如果已经写了她的朋友，以人设为准。\n"
        + "\n".join(_line(person, target) for person in circle)
        + "\n有社交、约饭、视频通话这类时段时优先和他们，activity 里写上名字；一周见一两次就好，不必每天，"
        "最近见过的人这次可以换一个，也可以接着上次的事。"
        "proactive_windows 是她发给主人（或群里）的消息，不是发给这些朋友的："
        "intent 写成「跟主人说说和苏苏喝咖啡的事」这样，不要写「邀请苏苏……」「给苏苏发消息……」。"
    )


ADDRESSING = ("邀请", "约", "提醒", "给", "问", "叫", "喊")


def addressed_friend(intent: str, circle: Iterable[dict]) -> str:
    """The friend a proactive intent is written *to* ("邀请林小满一起…"), or ``""``."""
    text = str(intent or "")
    for person in circle:
        name = str(person.get("name") or "")
        index = text.find(name) if name else -1
        if index >= 0 and any(word in text[max(0, index - 3):index] for word in ADDRESSING):
            return name
    return ""


ASKS = ("朋友", "闺蜜", "同学", "邻居", "室友", "和谁", "跟谁")


def chat_note(data_dir: Path, persona: str, today: date, said: str, plan: Any = None) -> str:
    """For a private chat: her circle when he asks about it or she sees one of them today."""
    circle = people(data_dir, persona)
    named = [person for person in circle if str(person.get("name")) in str(said or "")]
    today_met = met_in(plan, circle) if plan is not None else {}
    if not (named or today_met or any(word in str(said or "") for word in ASKS)):
        return ""
    lines = [_line(person, today) for person in circle]
    if today_met:
        lines.append("今天的安排里有：" + "；".join(f"{name}（{what}）" for name, what in today_met.items()))
    return "【你身边的人】说到朋友时就是这几个，别编别的名字：\n" + "\n".join(lines)
