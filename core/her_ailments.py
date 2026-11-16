"""Small things wrong with her body that last a couple of days: a sore stomach, a headache.

On 11-08 her schedule said "胃不舒服就吃清淡点", on 11-11 she told him "胃里还在烧" after a
麻辣烫 — and she had 麻辣烫 again in between. Illness proper (fever, cold) has its own
journal; these minor complaints were forgotten as soon as they were said. Now what she says
about her own body, or what yesterday's schedule says, is kept for a few days: the schedule
avoids what makes it worse and her chats know about it. Rule-based.
"""

from __future__ import annotations

import json
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from .jsonio import STATE_LOCK, atomic_write_json

FILE = "her_ailments.json"
LASTS = timedelta(days=3)
KINDS = {
    "胃": (r"胃(?:疼|痛|不舒服|难受|胀|里[^，。！？]{0,4}烧|在烧|有点烧|绞)", "胃不舒服", "辣的、冰的、酒和油炸", "清淡的粥面、温水"),
    "头": (r"头(?:疼|痛|晕)|偏头痛", "头疼", "熬夜、喝酒和长时间盯屏幕", "早点睡、少用眼"),
    "嗓子": (r"嗓子(?:疼|痛|哑|干)|喉咙(?:疼|痛|哑)", "嗓子不舒服", "辣的、冰的和油炸", "多喝温水"),
    "肚子": (r"拉肚子|闹肚子|肚子(?:疼|痛|不舒服)", "闹肚子", "生冷、辣的和外卖", "清淡、喝粥"),
    "经期": (r"痛经|生理期|来例假|大姨妈来", "生理期不舒服", "冰的和剧烈运动", "热水袋、热饮、多休息"),
    "腰背": (r"腰(?:疼|酸|痛)|背(?:疼|痛)|落枕|脖子(?:疼|僵)", "腰背酸疼", "久坐和搬重东西", "热敷、拉伸、早点躺平"),
}
BETTER = re.compile(r"(?:不疼了|不痛了|好多了|好了|没事了|舒服多了|缓过来了)")
ABOUT_HIM = re.compile(r"你[^，。！？]{0,4}$")
PARTS = {"胃": ("胃",), "头": ("头",), "嗓子": ("嗓子", "喉咙"), "肚子": ("肚子",), "经期": ("痛经", "例假", "生理期", "大姨妈"), "腰背": ("腰", "背", "脖子")}


def _load(data_dir: Path) -> dict[str, Any]:
    try:
        payload = json.loads((Path(data_dir) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"schema_version": 1, "personas": {}}
    if not isinstance(payload, dict) or not isinstance(payload.get("personas"), dict):
        return {"schema_version": 1, "personas": {}}
    return payload


def found_in(text: str) -> dict[str, str]:
    """``{kind: clause}`` for complaints about her own body in ``text``; ``{kind: ""}`` when it's better."""
    found: dict[str, str] = {}
    for clause in re.split(r"[。！!？?\n；;]", str(text or "")):
        for kind, (pattern, *_rest) in KINDS.items():
            part = next((word for word in PARTS[kind] if word in clause), "")
            if part and BETTER.search(clause[clause.find(part):]) and not ABOUT_HIM.search(clause[: clause.find(part)]):
                found[kind] = ""
                continue
            match = re.search(pattern, clause)
            if not match or ABOUT_HIM.search(clause[: match.start()]):
                continue
            found[kind] = clause.strip()[:30]
    return found


def note(data_dir: Path, persona: str, text: str, day: date) -> list[str]:
    """Remember (or clear) what ``text`` says about her body on ``day``; returns the kinds touched."""
    found = found_in(text)
    if not found:
        return []
    with STATE_LOCK:
        payload = _load(data_dir)
        state = payload["personas"].setdefault(str(persona), {})
        for kind, clause in found.items():
            if not clause:
                state.pop(kind, None)
                continue
            entry = state.get(kind) or {"since": day.isoformat()}
            entry.update(last=day.isoformat(), text=clause)
            state[kind] = entry
        atomic_write_json(Path(data_dir) / FILE, payload)
    return list(found)


def active(data_dir: Path, persona: str, today: date) -> list[dict]:
    state = _load(data_dir)["personas"].get(str(persona)) or {}
    result = []
    for kind, entry in state.items():
        try:
            last = date.fromisoformat(str(entry.get("last")))
        except ValueError:
            continue
        if kind in KINDS and timedelta(0) <= today - last < LASTS:
            result.append({"kind": kind, **entry})
    return result


def _describe(entry: dict) -> str:
    _pattern, label, _avoid, _care = KINDS[entry["kind"]]
    return f"{label}（{entry['last'][5:]}：{entry.get('text') or label}）"


def schedule_block(data_dir: Path, persona: str, target: date) -> str:
    found = active(data_dir, persona, target)
    if not found:
        return ""
    lines = []
    for entry in found:
        _pattern, label, avoid, care = KINDS[entry["kind"]]
        lines.append(f"- {_describe(entry)}：今天避开{avoid}，多安排{care}；可能还有一点不舒服，也可能已经好些了。")
    return "【身上的小毛病】这几天她：\n" + "\n".join(lines)


def chat_note(data_dir: Path, persona: str, today: date) -> str:
    found = active(data_dir, persona, today)
    if not found:
        return ""
    return (
        "【你身上】这两天你" + "、".join(_describe(entry) for entry in found)
        + "。被问起照实说好些了没有；别说自己刚吃了让它更糟的东西，也别每句都提。"
        "（不舒服得明显时可以顺口带半句，这优先于「不主动提自己身体状态」的规则。）"
    )
