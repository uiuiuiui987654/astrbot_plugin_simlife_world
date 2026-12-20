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
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from . import timeutil
from .jsonio import STATE_LOCK, atomic_write_json

FILE = "her_ailments.json"
LASTS = timedelta(days=3)
KINDS = {
    "胃": (r"胃(?:还有点|还|又|有点|还在|还是)?(?:疼|痛|不舒服|难受|胀|里[^，。！？]{0,4}烧|在烧|烧|绞)", "胃不舒服", "辣的、冰的、酒和油炸", "清淡的粥面、温水"),
    "头": (r"(?<![回枕上镜开码])头(?:还|又|有点|还是)?(?:疼|痛|晕)|偏头痛", "头疼", "熬夜、喝酒和长时间盯屏幕", "早点睡、少用眼"),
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


# 「回头」「枕头」「上头」「镜头」里的头不是脑袋
NOT_HEAD = re.compile(r"(?<![回枕上镜开码])头")


def _part_index(text: str, kind: str) -> int:
    """Where the body part of ``kind`` first appears in ``text`` (-1 when it does not)."""
    hits = []
    for word in PARTS[kind]:
        if word == "头":
            found = NOT_HEAD.search(text)
            index = found.start() if found else -1
        else:
            index = text.find(word)
        if index >= 0:
            hits.append(index)
    return min(hits) if hits else -1


def found_in(text: str) -> dict[str, str]:
    """``{kind: clause}`` for complaints about her own body in ``text``; ``{kind: ""}`` when it's better."""
    found: dict[str, str] = {}
    for clause in re.split(r"[。！!？?\n；;]", str(text or "")):
        # 按逗号分成小句：「头还疼，胃好多了」「胃疼，回头好了告诉你」里别处的「好了」不算好转
        pieces, offset = [], 0
        for piece in re.split(r"([，,、])", clause):
            if piece not in ("，", ",", "、"):
                pieces.append((offset, piece))
            offset += len(piece)
        for kind, (pattern, *_rest) in KINDS.items():
            for start, piece in pieces:
                part = _part_index(piece, kind)
                if part >= 0 and BETTER.search(piece[part:]) and not ABOUT_HIM.search(clause[: start + part]):
                    found[kind] = ""
                    continue
                match = re.search(pattern, piece)
                if not match or ABOUT_HIM.search(clause[: start + match.start()]):
                    continue
                # 从命中的那个小句记起（太短就带上前一个小句）：整句的前 30 字可能全是别的事，
                # 「胃」那条存成过「在客厅瑜伽垫上做一段舒缓拉伸，把昨天发僵的腰和腿一点点拉开，」
                first = start
                if len(piece.strip()) < 8:
                    earlier = [offset for offset, _piece in pieces if offset < start]
                    first = earlier[-1] if earlier else start
                first = max(first, start + match.end() - 30)
                found[kind] = clause[first:first + 30].strip(" ，,、")
    return found


SAY_GAP = timedelta(hours=5)  # she mentions the same complaint at most this often
QUIET_AFTER = timedelta(days=2)  # after it ran out, her own words don't start it again right away
# he asks about her body: only then does she answer about it
ASKED = re.compile(r"胃|肚子|嗓子|喉咙|身体|头疼|头痛|腰|好点|好些|好多了|舒服|难受|不疼|还疼|还痛|缓过|吃药|看医生|医院|养")


def asked_about(text: str) -> bool:
    return bool(ASKED.search(str(text or "")))


def note(
    data_dir: Path, persona: str, text: str, day: date, *, renew: bool = True, at: datetime | None = None
) -> list[str]:
    """Remember (or clear) what ``text`` says about her body on ``day``; returns the kinds touched.

    ``renew=False`` is for her own replies: she saying "胃还有点烧" again must not extend the
    complaint, or it never ends (a real chat ran for days with a stomach line on every reply).
    Her words still stamp when she last said it, so the chat note can stay quiet for a while.
    """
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
            entry = state.get(kind)
            if entry is not None and not renew:
                try:
                    last = date.fromisoformat(str(entry.get("last")))
                except ValueError:
                    last = day
                if timedelta(0) <= day - last < LASTS + QUIET_AFTER:
                    if at is not None:
                        entry["said_at"] = at.isoformat()
                    continue
            entry = {"since": day.isoformat(), **(entry or {})}
            entry.update(last=day.isoformat(), text=clause)
            if at is not None:
                entry["said_at"] = at.isoformat()
            state[kind] = entry
        atomic_write_json(Path(data_dir) / FILE, payload)
    return list(found)


def _said_recently(entry: dict, now: datetime | None) -> bool:
    if now is None or not entry.get("said_at"):
        return False
    said = timeutil.parse(entry["said_at"], now)
    return said is not None and timedelta(0) <= now - said < SAY_GAP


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


def chat_note(data_dir: Path, persona: str, today: date, now: datetime | None = None, said: str = "") -> str:
    found = active(data_dir, persona, today)
    asked = asked_about(said)
    if not asked:
        # she already said it a few hours ago: no reminder, so it doesn't end up on every reply
        found = [entry for entry in found if not _said_recently(entry, now)]
    if not found:
        return ""
    return (
        "【你身上】这两天你" + "、".join(_describe(entry) for entry in found)
        + ("。他在问你身体：照实说一两句好些了没有。" if asked else "。他没问就别提这件事，一个字都不要带；")
        + "别说自己刚吃了让它更糟的东西。"
    )
