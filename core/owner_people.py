"""People in the owner's life, and what he last said about them.

"我妈感冒了", "我同事小王又甩锅给我", "我室友今天搬走了": the person (by how he
calls them) and the sentence are kept, the last three per person. When he
mentions someone again, the chat model is told what he said before, so she can
pick it up ("你妈妈感冒好点没"). Listed and deletable in the memory panel.
Rule-based; runs on his private messages only.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from astrbot.api import logger

from .jsonio import STATE_LOCK, atomic_write_json

FILE = "owner_people.json"
MAX_PEOPLE = 30
FACTS_PER_PERSON = 3
SNIPPET_CHARS = 36

# how he may call them -> the key they are filed under
RELATIONS = {
    "妈妈": "妈妈", "老妈": "妈妈", "妈": "妈妈",
    "爸爸": "爸爸", "老爸": "爸爸", "爸": "爸爸",
    "老婆": "老婆", "老公": "老公",
    "女朋友": "女朋友", "女友": "女朋友", "男朋友": "男朋友", "男友": "男朋友",
    "室友": "室友", "舍友": "室友", "同事": "同事", "朋友": "朋友", "同学": "同学",
    "老板": "老板", "领导": "领导", "上司": "领导",
    "哥哥": "哥哥", "哥": "哥哥", "姐姐": "姐姐", "姐": "姐姐", "弟弟": "弟弟", "妹妹": "妹妹",
    "奶奶": "奶奶", "爷爷": "爷爷", "外婆": "外婆", "姥姥": "外婆", "外公": "外公", "姥爷": "外公",
    "儿子": "儿子", "女儿": "女儿",
    "爸妈": "爸妈", "父母": "爸妈",
    "猫": "家里的猫", "狗": "家里的狗", "猫咪": "家里的猫", "狗狗": "家里的狗",
}
# colleagues and friends are often named: 同事小王, 朋友阿杰
NAMED = ("同事", "朋友", "同学", "室友", "舍友")
_RELATION = "|".join(sorted(RELATIONS, key=len, reverse=True))
PATTERN = re.compile(rf"我(?:的|家)?(?P<rel>{_RELATION})(?P<name>(?:小|阿|老)[一-鿿]|[一-鿿]{{0}})?")
NEEDS_PREDICATE = 3  # characters after the person, so "我妈" alone is not a fact


def _key(relation: str, name: str) -> str:
    base = RELATIONS[relation]
    return f"{base}{name}" if name and relation in NAMED else base


def extract(text: str) -> list[dict[str, str]]:
    """``[{"key", "text"}]``: each person he talks about in a message, with the clause."""
    message = str(text or "").strip()
    if not message or message.startswith("/") or len(message) > 300:
        return []
    found: dict[str, dict[str, str]] = {}
    for clause in re.split(r"[。！!？?\n；;，,]", message):
        for match in PATTERN.finditer(clause):
            relation, name = match.group("rel"), match.group("name") or ""
            # "妈" / "哥" / "姐" alone are also everyday interjections ("我哥们", "我姐妹")
            following = clause[match.end():]
            if relation in ("妈", "爸", "哥", "姐") and following[:1] in ("们", "妹", "的"):
                continue
            if len(following.strip()) < NEEDS_PREDICATE:
                continue
            key = _key(relation, name)
            snippet = clause.strip()
            found.setdefault(key, {"key": key, "text": snippet if len(snippet) <= SNIPPET_CHARS else snippet[: SNIPPET_CHARS - 1] + "…"})
    return list(found.values())


def _load(data_dir: Path) -> dict[str, Any]:
    try:
        payload = json.loads((Path(data_dir) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"schema_version": 1, "people": {}}
    if not isinstance(payload, dict) or not isinstance(payload.get("people"), dict):
        return {"schema_version": 1, "people": {}}
    return payload


def note_message(data_dir: Path, text: str, now: datetime) -> list[str]:
    """Remember who he talked about; returns their keys."""
    found = extract(text)
    if not found:
        return []
    with STATE_LOCK:
        payload = _load(data_dir)
        people = payload["people"]
        for entry in found:
            person = people.setdefault(entry["key"], {"facts": [], "mentions": 0})
            person["mentions"] = int(person.get("mentions") or 0) + 1
            person["last_at"] = now.isoformat(timespec="minutes")
            facts = [fact for fact in person.get("facts", []) if fact.get("text") != entry["text"]]
            facts.append({"at": now.isoformat(timespec="minutes"), "text": entry["text"]})
            person["facts"] = facts[-FACTS_PER_PERSON:]
        if len(people) > MAX_PEOPLE:
            keep = sorted(people, key=lambda key: str(people[key].get("last_at")), reverse=True)[:MAX_PEOPLE]
            payload["people"] = {key: people[key] for key in keep}
        atomic_write_json(Path(data_dir) / FILE, payload)
    logger.info("[模拟人生] 记下主人提到的人：%s", "、".join(entry["key"] for entry in found))
    return [entry["key"] for entry in found]


def people(data_dir: Path) -> list[dict[str, Any]]:
    """Everyone, most recently mentioned first: ``{"key", "mentions", "last_at", "facts"}``."""
    with STATE_LOCK:
        stored = _load(data_dir)["people"]
    listed = [{"key": key, **value} for key, value in stored.items()]
    return sorted(listed, key=lambda person: str(person.get("last_at")), reverse=True)


def remove(data_dir: Path, key: str) -> bool:
    with STATE_LOCK:
        payload = _load(data_dir)
        if key not in payload["people"]:
            return False
        del payload["people"][key]
        atomic_write_json(Path(data_dir) / FILE, payload)
    return True


def chat_note(data_dir: Path, text: str, now: datetime) -> str:
    """What he said before about the people he mentions in ``text`` (not counting this message)."""
    keys = {entry["key"] for entry in extract(text)}
    if not keys:
        return ""
    lines = []
    for person in people(data_dir):
        if person["key"] not in keys:
            continue
        earlier = [fact for fact in person.get("facts", []) if fact.get("text") not in text]
        if not earlier:
            continue
        said = "；".join(f"{str(fact['at'])[5:10]}「{fact['text']}」" for fact in earlier[-2:])
        lines.append(f"{person['key']}：之前说过 {said}")
    if not lines:
        return ""
    return "【他说到的人】" + "。".join(lines) + "。记得这些就好，能接上就自然接上（比如问一句后来怎样），别像在翻档案。"
