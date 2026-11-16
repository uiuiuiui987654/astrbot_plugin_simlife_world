"""A small gift she prepares for the owner on his special days.

Picked from what she knows he likes (a cup of his favourite drink, a scarf
because he feels the cold …), paid for from her own wallet when she can
afford it, otherwise something handmade. Bought once per special day; the
day's message then mentions it, and it goes into her diary and their timeline.
"""

from __future__ import annotations

import json
import random
from datetime import datetime
from pathlib import Path
from typing import Any

from astrbot.api import logger

from . import diary, money, our_timeline, owner_profile
from .jsonio import STATE_LOCK, atomic_write_json

FILE = "owner_gifts.json"
MAX_SHARE_OF_WALLET = 0.4  # she does not spend more than this of what she has on one gift
HANDMADE = ({"name": "一张手写的卡片", "price": 0.0}, {"name": "一张自己画的小画", "price": 0.0})
GENERIC = (
    {"name": "一个小蛋糕", "price": 58.0},
    {"name": "一束花", "price": 88.0},
    {"name": "一盒巧克力", "price": 66.0},
)


def ideas(likes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Gift ideas from his likes, most personal first."""
    found: list[dict[str, Any]] = []
    for item in likes:
        thing, text = str(item.get("object") or ""), str(item.get("text") or "")
        if item.get("kind") == "like":
            if "喝" in text:
                found.append({"name": f"一份{thing}", "price": 35.0, "because": text})
            elif "吃" in text:
                found.append({"name": f"一份{thing}", "price": 45.0, "because": text})
            elif "听" in text or "看" in text:
                found.append({"name": f"和{thing}有关的小周边", "price": 60.0, "because": text})
            elif len(thing) <= 4:
                found.append({"name": f"一个{thing}图案的小摆件", "price": 49.0, "because": text})
        elif item.get("kind") == "afraid" and thing in ("冷", "冬天"):
            found.append({"name": "一条厚围巾", "price": 89.0, "because": text})
    return found


def _avoid(gift: dict[str, Any], avoid: list[str]) -> bool:
    return any(word and word in gift["name"] for word in avoid)


def choose(data_dir: Path, persona: str, rng: random.Random | None = None) -> dict[str, Any]:
    roll = rng or random
    known = owner_profile.items(data_dir)
    avoid = [str(item.get("object") or "") for item in known if item.get("kind") in ("avoid", "allergy", "dislike")]
    candidates = [gift for gift in ideas(known) if not _avoid(gift, avoid)]
    if not candidates:
        candidates = [gift for gift in GENERIC if not _avoid(gift, avoid)]
    budget = money.balance(data_dir, persona) * MAX_SHARE_OF_WALLET
    affordable = [gift for gift in candidates if gift["price"] <= budget]
    if affordable:
        return dict(affordable[0] if affordable[0].get("because") else roll.choice(affordable))
    return dict(roll.choice(HANDMADE))


def _load(data_dir: Path) -> dict[str, Any]:
    try:
        payload = json.loads((Path(data_dir) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"schema_version": 1, "personas": {}}
    if not isinstance(payload, dict) or not isinstance(payload.get("personas"), dict):
        return {"schema_version": 1, "personas": {}}
    return payload


def prepare(data_dir: Path, persona: str, occasion: str, now: datetime, rng: random.Random | None = None) -> dict[str, Any]:
    """The gift for today's ``occasion``; bought (and recorded) the first time it is asked for."""
    day = now.date().isoformat()
    with STATE_LOCK:
        done = _load(data_dir)["personas"].get(str(persona), {}).get(day)
    if done:
        return done
    gift = choose(data_dir, persona, rng)
    if gift["price"] > 0:
        paid = money.spend(data_dir, persona, gift["price"], f"给主人的礼物：{gift['name']}", kind="gift", at=now)
        if not paid.get("ok"):
            gift = dict(HANDMADE[0])
    gift["occasion"] = occasion
    with STATE_LOCK:
        payload = _load(data_dir)
        payload["personas"].setdefault(str(persona), {})[day] = gift
        atomic_write_json(Path(data_dir) / FILE, payload)
    diary.add_entry(
        data_dir, persona, day, "给主人的礼物",
        f"今天是{occasion}，给主人准备了{gift['name']}" + (f"（他{gift['because']}）" if gift.get("because") else "") + "。",
        source="gift", now=now,
    )
    our_timeline.add(data_dir, persona, "gift", f"{occasion}，她送了{gift['name']}", now)
    logger.info("[模拟人生] 为「%s」准备了礼物：%s", occasion, gift["name"])
    return gift


def mention(gift: dict[str, Any]) -> str:
    """What the special-day message may say about the gift."""
    if not gift:
        return ""
    why = f"（因为他{gift['because']}）" if gift.get("because") else ""
    return f"你给他准备了{gift['name']}{why}，可以提一下或者卖个关子，别报价格、别像在邀功。"
