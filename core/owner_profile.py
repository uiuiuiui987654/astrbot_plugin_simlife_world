"""What she knows the owner likes, dislikes, cannot eat or is afraid of.

Picked up from his private messages ("我不吃香菜", "我最爱喝冰美式", "我怕冷",
"我对芒果过敏"), or added in the panel. The list is told to the chat model in a
line, so replies use it naturally (no coriander in what she recommends), and to
the schedule generator, so she may buy his favourite drink on the way home.

A new statement about the same thing replaces the old one ("我现在不喝咖啡了"
after "我爱喝咖啡"). Rule-based: it runs on every message and costs nothing.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from astrbot.api import logger

from .jsonio import STATE_LOCK, atomic_write_json

FILE = "owner_profile.json"
MAX_ITEMS = 40
MAX_IN_PROMPT = 10
OBJECT_CHARS = (1, 12)

# kind -> label used when listing
KINDS = {"like": "喜欢", "dislike": "不喜欢", "avoid": "不吃", "allergy": "过敏", "afraid": "怕"}
# (kind, pattern); the object is the named group "x"; the verb (吃/喝/看…) is kept in the text
_I = r"我(?:现在|其实|一直|从小|真的|还是|本来就|就)?"
_X = r"(?P<x>[^，,。！!？?\s]{1,12})"
PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("allergy", re.compile(_I + r"(?:对)?(?P<x>[^，,。！!？?\s]{1,12}?)过敏")),
    ("avoid", re.compile(_I + r"(?:从来)?(?:不吃|不能吃|吃不了|不碰|忌口)" + _X)),
    ("avoid", re.compile(_I + r"(?:从来)?(?:不喝|不能喝|喝不了)" + _X)),
    ("afraid", re.compile(_I + r"(?:特别|很|超|有点)?(?:怕|害怕)" + _X)),
    ("dislike", re.compile(_I + r"(?:特别|很|超|最)?(?:讨厌|受不了|不喜欢|不太喜欢|不怎么喜欢|不再喜欢|不再爱|不爱|烦)(?P<v>吃|喝|看|听|玩)?" + _X)),
    ("like", re.compile(_I + r"(?:特别|很|超|最|超级)?(?:喜欢|爱|最爱|超爱)死?(?P<v>吃|喝|看|听|玩)?" + _X)),
)
TEXT = {"allergy": "对{x}过敏", "avoid": "不{v}{x}", "afraid": "怕{x}", "dislike": "不喜欢{v}{x}", "like": "喜欢{v}{x}"}
NOT_AN_OBJECT = re.compile(r"^(你|您|他|她|它|这|那|什么|怎么|一下|了|的|啊|呀|吧|吗|呢)|你|您")
TRAILING = "了啊呀的吧哦呢嘛啦～~"
QUESTION = re.compile(r"[？?]|吗$|吗[，,。！!]")
# 「我烦死了」「我讨厌死了」「我烦得要命」「我怕来不及」：发泄情绪的程度补语，不是喜好的对象
DEGREE = re.compile(r"^(?:死|透|坏|躁|疯|炸|爆|惨|毙|极|死了|来不及|要命|不行)$|^得")


# "我不怕冷了", "我现在能吃辣了", "我对芒果不过敏": the thing he named is no longer true.
# Each correction only takes back the kinds it contradicts: "我能吃火锅了" / "我也能喝奶茶"
# retract 不吃/过敏, never a stored 喜欢.
CORRECTION_KINDS: tuple[tuple[tuple[str, ...], re.Pattern[str]], ...] = (
    (("afraid",), re.compile(_I + r"(?:已经|也)?不(?:怕|害怕)" + _X)),
    (("avoid", "allergy"), re.compile(_I + r"(?:现在|其实)?也?(?:可以|能)(?:吃|喝)" + _X)),
    (("allergy",), re.compile(_I + r"(?:对)?(?P<x>[^，,。！!？?\s]{1,12}?)(?:不|没)过敏")),
    (("allergy",), re.compile(_I + r"(?:不|没)(?:对)?(?P<x>[^，,。！!？?\s]{1,12}?)过敏")),
)
CORRECTIONS = tuple(pattern for _kinds, pattern in CORRECTION_KINDS)
NEVER_SAID = re.compile(r"(?:没说过|记错了|不是这样)")


def _statements(text: str) -> list[str]:
    message = str(text or "").strip()
    if not message or message.startswith("/") or len(message) > 200:
        return []
    return [clause for clause in re.split(r"[。！!\n；;]", message)
            if clause.strip() and not QUESTION.search(clause)]


def correction_kinds(text: str, known: list[str]) -> list[tuple[str, tuple[str, ...] | None]]:
    """``(object, kinds)`` this message takes back; ``kinds`` is ``None`` for "我没说过…" (any kind)."""
    taken: list[tuple[str, tuple[str, ...] | None]] = []
    for clause in _statements(text):
        for kinds, pattern in CORRECTION_KINDS:
            for match in pattern.finditer(clause):
                thing = _clean(match.group("x"))
                if thing and (thing, kinds) not in taken:
                    taken.append((thing, kinds))
        if NEVER_SAID.search(clause):
            # "你记错了，我没说过怕冷": anything known that is named here
            taken += [(thing, None) for thing in known if thing and thing in clause and (thing, None) not in taken]
    return taken


def corrections(text: str, known: list[str]) -> list[str]:
    """Objects whose stored preference this message takes back."""
    return list(dict.fromkeys(thing for thing, _kinds in correction_kinds(text, known)))


def _clean(text: str) -> str:
    return text.strip().rstrip(TRAILING).strip()


def extract(text: str) -> list[dict[str, str]]:
    """Preferences stated in one message: ``[{"kind", "object", "text"}]``."""
    found: list[dict[str, str]] = []
    for clause in _statements(text):
        if NEVER_SAID.search(clause):
            found = [item for item in found if item["object"] not in clause]
        if "我" in clause:
            # "我喜欢吃辣，但不吃香菜": the second half is about him too
            clause = re.sub(r"([，,]\s*(?:但是?|也|还|而且|就是|可是))(?!我)", r"\1我", clause)
        matches = [(match.start(), kind, match) for kind, pattern in PATTERNS
                   for match in pattern.finditer(clause)]
        matches.extend((match.start(), None, match) for pattern in CORRECTIONS
                       for match in pattern.finditer(clause))
        for _, kind, match in sorted(matches, key=lambda entry: entry[0]):
            prefix = re.split(r"[，,]", clause[:match.start()])[-1]
            if "没说过" in prefix:
                continue  # A statement he denies making is not a new assertion.
            thing = _clean(match.group("x"))
            if kind is None:
                found = [item for item in found if item["object"] != thing]
                continue
            if not OBJECT_CHARS[0] <= len(thing) <= OBJECT_CHARS[1] or NOT_AN_OBJECT.search(thing):
                continue
            if thing.endswith(("不", "没")):
                continue  # "我对芒果不过敏" retracts, rather than adds, a preference.
            if kind in ("dislike", "afraid") and DEGREE.search(thing):
                continue  # "我烦死了" is venting, not "不喜欢死"
            verb = match.groupdict().get("v") or ""
            if kind == "avoid":
                verb = "喝" if "喝" in match.group(0) else "吃"
            found = [item for item in found if item["object"] != thing]
            found.append({"kind": kind, "object": thing, "text": TEXT[kind].format(v=verb, x=thing)})
    return found


def _load(data_dir: Path) -> dict[str, Any]:
    try:
        payload = json.loads((Path(data_dir) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"schema_version": 1, "items": []}
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        return {"schema_version": 1, "items": []}
    return payload


def items(data_dir: Path) -> list[dict[str, Any]]:
    with STATE_LOCK:
        return list(_load(data_dir)["items"])


def _add(data_dir: Path, found: list[dict[str, str]], now: datetime, source: str,
         *, retract: list[str] | None = None) -> list[dict[str, Any]]:
    if not found and not retract:
        return []
    added = []
    with STATE_LOCK:
        payload = _load(data_dir)
        stored = [item for item in payload["items"] if item.get("object") not in (retract or [])]
        if not found and stored == payload["items"]:
            return []
        for entry in found:
            # the newest statement about a thing wins, whatever it said before
            stored = [item for item in stored if item.get("object") != entry["object"]]
            item = {
                "id": hashlib.sha1(f"{entry['kind']}|{entry['object']}".encode()).hexdigest()[:10],
                **entry,
                "at": now.isoformat(timespec="minutes"),
                "source": source,
            }
            stored.append(item)
            added.append(item)
        payload["items"] = stored[-MAX_ITEMS:]
        atomic_write_json(Path(data_dir) / FILE, payload)
    return added


def note_message(data_dir: Path, text: str, now: datetime) -> list[dict[str, Any]]:
    with STATE_LOCK:
        stored = items(data_dir)
        known = [str(item.get("object") or "") for item in stored]
        retracted = []
        for thing, kinds in correction_kinds(text, known):
            hit = any(
                item.get("object") == thing and (kinds is None or item.get("kind") in kinds)
                for item in stored
            )
            if hit and thing not in retracted:
                retracted.append(thing)
        added = _add(data_dir, extract(text), now, "chat", retract=retracted)
    for thing in retracted:
        logger.info("[模拟人生] 主人纠正了：不再记「%s」", thing)
    for item in added:
        logger.info("[模拟人生] 记住了主人的喜好：%s", item["text"])
    return added


def add_text(data_dir: Path, text: str, now: datetime) -> dict[str, Any] | None:
    """Add one written in the panel ("不吃香菜", "喜欢猫", or anything else as a plain note)."""
    clean = " ".join(str(text or "").split())[:30]
    if not clean:
        return None
    found = extract("我" + clean) or [{"kind": "like" if not clean.startswith(("不", "怕", "讨厌")) else "dislike", "object": clean, "text": clean}]
    found[0]["text"] = clean  # keep his own wording
    return _add(data_dir, found[:1], now, "panel")[0]


def forget(data_dir: Path, thing: str) -> bool:
    """Drop whatever is stored about ``thing``."""
    with STATE_LOCK:
        payload = _load(data_dir)
        kept = [item for item in payload["items"] if item.get("object") != thing]
        if len(kept) == len(payload["items"]):
            return False
        payload["items"] = kept
        atomic_write_json(Path(data_dir) / FILE, payload)
    return True


def remove(data_dir: Path, item_id: str) -> bool:
    with STATE_LOCK:
        payload = _load(data_dir)
        kept = [item for item in payload["items"] if item.get("id") != item_id]
        if len(kept) == len(payload["items"]):
            return False
        payload["items"] = kept
        atomic_write_json(Path(data_dir) / FILE, payload)
    return True


def _listing(data_dir: Path, kinds: tuple[str, ...] | None = None) -> str:
    chosen = [item for item in items(data_dir) if kinds is None or item.get("kind") in kinds]
    # what he cannot have matters most, then the newest
    chosen.sort(key=lambda item: (item.get("kind") not in ("allergy", "avoid"), str(item.get("at"))), reverse=False)
    safety = [item for item in chosen if item.get("kind") in ("allergy", "avoid")]
    rest = sorted((item for item in chosen if item.get("kind") not in ("allergy", "avoid")), key=lambda item: str(item.get("at")), reverse=True)
    return "；".join(str(item.get("text")) for item in (safety + rest)[:MAX_IN_PROMPT])


def chat_note(data_dir: Path) -> str:
    listing = _listing(data_dir)
    if not listing:
        return ""
    return (
        f"【主人的喜好】{listing}。你记得这些：聊到相关的事时自然用上"
        "（推荐吃的避开他不吃的、过敏的绝对不碰），但不要无缘无故把清单念出来。"
    )


def schedule_note(data_dir: Path) -> str:
    listing = _listing(data_dir, ("like", "avoid", "allergy"))
    if not listing:
        return ""
    return (
        f"主人的喜好（她记得）：{listing}。买东西、做饭、出门时偶尔可以想到他"
        "（比如顺路带一杯他爱喝的），一周一两次就好，别天天围着他转。"
    )
