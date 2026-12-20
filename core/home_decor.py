from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from . import home_art, home_finish
from .jsonio import STATE_LOCK, atomic_write_json

LOCK = STATE_LOCK  # shared re-entrant lock for all state files (see jsonio)

# the parts of a room that are not furniture; their looks are kept under ``@<room>/<part>``
SURFACES = {"wall": "墙面", "floor": "地板", "rug": "地毯", "curtain": "窗帘"}
LOG_LIMIT = 40


def surface_key(room: str, part: str) -> str:
    return f"@{str(room).strip()}/{part}"


def surface_of(key: str) -> tuple[str, str]:
    """``(room, part)`` of a surface key, or ``("", "")`` for a piece of furniture."""
    text = str(key or "")
    if not text.startswith("@") or "/" not in text:
        return "", ""
    room, part = text[1:].rsplit("/", 1)
    return (room, part) if part in SURFACES and room else ("", "")


def _path(data_dir: Path) -> Path:
    return Path(data_dir) / "home_decor.json"


def _load(data_dir: Path) -> dict[str, Any]:
    path = _path(data_dir)
    if not path.exists():
        return {"schema_version": 1, "personas": {}}
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"schema_version": 1, "personas": {}}
    if not isinstance(content, dict):
        return {"schema_version": 1, "personas": {}}
    content.setdefault("personas", {})
    return content


def _save(data_dir: Path, content: dict[str, Any]) -> None:
    path = _path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    # the panel re-reads the house when this number moves (see ``revision``)
    try:
        content["revision"] = int(content.get("revision") or 0) + 1
    except (TypeError, ValueError):
        content["revision"] = 1
    atomic_write_json(path, content)


def _moment(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value)).replace(tzinfo=None)
    except (TypeError, ValueError):
        return None


def _wall_clock(now: datetime | None) -> datetime:
    return (now or datetime.now()).replace(tzinfo=None)


def _hung(art: Any, now: datetime | None = None) -> bool:
    """Whether the changed picture is up already (she may have promised it for when she gets home)."""
    if not isinstance(art, dict) or not str(art.get("content") or "").strip():
        return False
    due = _moment(art.get("effective_at")) if art.get("effective_at") else None
    return due is None or due <= _wall_clock(now)


def _entries(content: dict[str, Any], persona: str) -> dict[str, Any]:
    personas = content.setdefault("personas", {})
    entries = personas.setdefault(str(persona), {})
    if not isinstance(entries, dict):
        entries = {}
        personas[str(persona)] = entries
    return entries


def overrides(data_dir: Path, persona: str) -> dict[str, dict[str, Any]]:
    with LOCK:
        return dict(_entries(_load(data_dir), persona))


def place(
    data_dir: Path,
    persona: str,
    item_id: str,
    room: str,
    x: Any,
    y: Any,
    *,
    facing: str = "S",
) -> dict[str, Any]:
    item_key = str(item_id or "").strip()
    room_name = str(room or "").strip()[:10]
    if not item_key or not room_name:
        return {"ok": False, "error": "要指定家具和房间"}
    try:
        nx = round(max(0.05, min(0.95, float(x))), 3)
        ny = round(max(0.05, min(0.95, float(y))), 3)
    except (TypeError, ValueError):
        return {"ok": False, "error": "摆放位置无效"}
    with LOCK:
        content = _load(data_dir)
        entries = _entries(content, persona)
        kept = entries.get(item_key) if isinstance(entries.get(item_key), dict) else {}
        entries[item_key] = {
            # what the frame shows stays when the frame moves
            **{key: kept[key] for key in ("art", "note") if key in kept},
            "item_id": item_key,
            "room": room_name,
            "place": {
                "x": nx,
                "y": ny,
                "facing": str(facing or "S")[:1],
            },
            "stored": False,
            "updated_at": datetime.now().isoformat(timespec="seconds"),
        }
        _save(data_dir, content)
    return {"ok": True, "item_id": item_key, "room": room_name, "place": entries[item_key]["place"]}


def store(data_dir: Path, persona: str, item_id: str) -> dict[str, Any]:
    item_key = str(item_id or "").strip()
    if not item_key:
        return {"ok": False, "error": "没有选中家具"}
    with LOCK:
        content = _load(data_dir)
        entries = _entries(content, persona)
        current = dict(entries.get(item_key) or {})
        current["item_id"] = item_key
        current["stored"] = True
        current["updated_at"] = datetime.now().isoformat(timespec="seconds")
        entries[item_key] = current
        _save(data_dir, content)
    return {"ok": True, "item_id": item_key, "stored": True}


def reset(data_dir: Path, persona: str, item_id: str = "") -> dict[str, Any]:
    with LOCK:
        content = _load(data_dir)
        entries = _entries(content, persona)
        dropped = [str(item_id).strip()] if item_id else list(entries)
        if item_id:
            entries.pop(str(item_id).strip(), None)
        else:
            entries.clear()
        _save(data_dir, content)
    for key in dropped:
        home_art.drop_image(data_dir, str(persona), key)
    return {"ok": True}


def restore(data_dir: Path, persona: str, item_id: str) -> dict[str, Any]:
    """Take a stored piece out again; it goes back where it stood."""
    item_key = str(item_id or "").strip()
    if not item_key:
        return {"ok": False, "error": "没有选中家具"}
    with LOCK:
        content = _load(data_dir)
        entries = _entries(content, persona)
        current = entries.get(item_key)
        if not isinstance(current, dict) or not current.get("stored"):
            return {"ok": False, "error": "这件东西没有收起来"}
        current["stored"] = False
        current["updated_at"] = datetime.now().isoformat(timespec="seconds")
        _save(data_dir, content)
    return {"ok": True, "item_id": item_key, "stored": False}


def restyle(
    data_dir: Path,
    persona: str,
    item_id: str,
    content_text: str,
    *,
    previous: str = "",
    picture: bool = True,
    by: str = "",
    now: datetime | None = None,
    effective_at: datetime | None = None,
    finish: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Change what a piece shows or looks like: the picture in a frame, the sheets on the bed.

    ``picture`` marks a frame or canvas (the panel then draws the new content); anything else
    keeps its shape; ``finish`` (see ``home_finish.describe``) is the colour and pattern the panel
    gives it, and without one the change is only a note. ``effective_at`` is when the change
    happens when it is not now (she is out and does it when she is back).
    """
    item_key = str(item_id or "").strip()
    text = " ".join(str(content_text or "").split())[: home_art.MAX_CONTENT]
    if not item_key or not text:
        return {"ok": False, "error": "要说清楚换哪件、换成什么"}
    moment = _wall_clock(now)
    due = _wall_clock(effective_at) if effective_at is not None else None
    with LOCK:
        content = _load(data_dir)
        entries = _entries(content, persona)
        current = dict(entries.get(item_key) or {})
        current["item_id"] = item_key
        look: dict[str, Any] = home_art.describe(text) if picture else {
            **{key: value for key, value in (finish or {}).items() if value},
            "content": text,
            "title": text[: home_art.MAX_NAME],
        }
        old = current.get("art") if picture else current.get("note")
        look["previous"] = str(
            (old.get("title") if isinstance(old, dict) and _hung(old, moment) else "") or previous or ""
        )[: home_art.MAX_NAME]
        look["changed_at"] = moment.isoformat(timespec="seconds")
        if by:
            look["by"] = str(by)[:20]
        if due is not None and due > moment:
            look["effective_at"] = due.isoformat(timespec="seconds")
            if isinstance(old, dict) and _hung(old, moment):
                look["until_then"] = {key: old[key] for key in old if key != "until_then"}
        current["art" if picture else "note"] = look
        current["updated_at"] = moment.isoformat(timespec="seconds")
        entries[item_key] = current
        _save(data_dir, content)
    if picture:
        home_art.drop_image(data_dir, str(persona), item_key)  # the old picture is not the new one
    return {"ok": True, "item_id": item_key, "look": dict(look), "pending": "effective_at" in look}


def clear_look(data_dir: Path, persona: str, item_id: str) -> dict[str, Any]:
    """Back to how the piece looked at first (the old picture is hung again)."""
    item_key = str(item_id or "").strip()
    with LOCK:
        content = _load(data_dir)
        entries = _entries(content, persona)
        current = entries.get(item_key)
        if not isinstance(current, dict) or not (current.get("art") or current.get("note")):
            return {"ok": False, "error": "这件东西本来就是原样"}
        current.pop("art", None)
        current.pop("note", None)
        if set(current) <= {"item_id", "updated_at"}:
            entries.pop(item_key, None)
        else:
            current["updated_at"] = datetime.now().isoformat(timespec="seconds")
        _save(data_dir, content)
    home_art.drop_image(data_dir, str(persona), item_key)
    return {"ok": True, "item_id": item_key}


def mark_picture(data_dir: Path, persona: str, item_id: str, changed_at: str) -> bool:
    """Note that a real picture now exists for this frame (only while it still shows that content)."""
    item_key = str(item_id or "").strip()
    with LOCK:
        content = _load(data_dir)
        art = (_entries(content, persona).get(item_key) or {}).get("art")
        if not isinstance(art, dict) or str(art.get("changed_at") or "") != str(changed_at or ""):
            return False
        art["image"] = datetime.now().strftime("%Y%m%d%H%M%S")
        _save(data_dir, content)
    return True


def revision(data_dir: Path, persona: str, now: datetime | None = None) -> str:
    """Changes whenever what the panel should draw of the house changed."""
    with LOCK:
        content = _load(data_dir)
        entries = _entries(content, persona) if persona else {}
    waiting = sum(
        1
        for entry in entries.values()
        if isinstance(entry, dict)
        for look in (entry.get("art"), entry.get("note"))
        if isinstance(look, dict) and look.get("effective_at") and not _hung(look, now)
    )
    return f"{content.get('revision') or 0}.{waiting}"


def _current_look(look: Any, now: datetime | None) -> dict[str, Any] | None:
    """The look that applies right now: the new one, or the one it replaces until she gets to it."""
    if not isinstance(look, dict):
        return None
    if _hung(look, now):
        return look
    earlier = look.get("until_then")
    return earlier if isinstance(earlier, dict) and str(earlier.get("content") or "").strip() else None


def apply_items(
    items: list[dict[str, Any]],
    data_dir: Path,
    persona: str,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Apply custom positions and looks, and hide stored base furniture."""
    if not persona:
        return items
    entries = overrides(data_dir, persona)
    result: list[dict[str, Any]] = []
    for raw in items:
        item = dict(raw)
        item_id = str(item.get("id") or "")
        entry = entries.get(item_id)
        if isinstance(entry, dict):
            if entry.get("stored"):
                continue
            room = str(entry.get("room") or "").strip()
            place = entry.get("place")
            if room:
                item["room"] = room
            if isinstance(place, dict):
                item["custom_place"] = True
                item["place"] = {
                    "x": place.get("x"),
                    "y": place.get("y"),
                    "facing": place.get("facing") or "S",
                }
            art = _current_look(entry.get("art"), now)
            if art:
                original = str(item.get("name") or "")
                title = str(art.get("title") or art.get("content") or original)
                item["original_name"] = original
                item["name"] = title
                item["description"] = (
                    f"{item.get('room') or '家里'}这里现在挂的是{art.get('content')}"
                    + (f"，原来是{art.get('previous') or original}。" if (art.get("previous") or original) else "。")
                )
                item["interact_label"] = "看看" + title
                item["art"] = {
                    key: art[key]
                    for key in ("title", "content", "motif", "kind", "palette", "seed", "changed_at", "image")
                    if key in art
                }
            note = _current_look(entry.get("note"), now)
            if note:
                item["look_note"] = str(note.get("content") or "")
                if home_finish.visible(note):
                    item["finish"] = {
                        key: note[key] for key in ("color", "color_name", "pattern", "changed_at") if note.get(key)
                    }
                item["description"] = (
                    str(item.get("description") or "").rstrip("。") + f"。现在的样子：{note.get('content')}。"
                ).lstrip("。")
        result.append(item)
    return result


def changes(
    items: list[dict[str, Any]],
    data_dir: Path,
    persona: str,
    now: datetime | None = None,
) -> list[str]:
    """What is different at home from how it was at first, one line each (for her prompt).

    ``items`` is the house as it was built (``load_home_items(..., apply_overrides=False)``).
    """
    if not persona:
        return []
    entries = overrides(data_dir, persona)
    lines: list[str] = []
    for raw in items:
        item_id = str(raw.get("id") or "")
        entry = entries.get(item_id)
        if not isinstance(entry, dict):
            continue
        name = str(raw.get("name") or item_id)
        home_room = str(raw.get("room") or "")
        room = str(entry.get("room") or "").strip() or home_room
        if entry.get("stored"):
            lines.append(f"{home_room}的{name}收起来了，现在不在屋里")
            continue
        for key in ("art", "note"):
            look = entry.get(key)
            if not isinstance(look, dict) or not str(look.get("content") or "").strip():
                continue
            day = _when(look)
            what = str(look.get("content"))
            if _hung(look, now):
                if key == "art":
                    lines.append(f"{room}原来的{look.get('previous') or name}已经换成了「{what}」（{day}换的，{name}不在了）")
                else:
                    lines.append(f"{room}的{name}：{what}（{day}改的）")
            else:
                due = _moment(look.get("effective_at"))
                when = due.strftime("%m-%d %H:%M") if due else "回家"
                lines.append(
                    f"{room}的{look.get('previous') or name}说好了要换成「{what}」，现在人不在家还没动手，{when} 到家就换"
                )
        if room != home_room:
            lines.append(f"{name}从{home_room}挪到了{room}")
    for key, entry in entries.items():
        room, part = surface_of(key)
        look = entry.get("note") if room and isinstance(entry, dict) else None
        if not isinstance(look, dict) or not str(look.get("content") or "").strip():
            continue
        if _hung(look, now):
            lines.append(f"{room}的{SURFACES[part]}：{look.get('content')}（{_when(look)}改的）")
        else:
            due = _moment(look.get("effective_at"))
            lines.append(
                f"{room}的{SURFACES[part]}说好了要改成「{look.get('content')}」，现在人不在家还没动手，"
                f"{due.strftime('%m-%d %H:%M') if due else '回家'} 到家就改"
            )
    return lines


def _when(look: dict[str, Any]) -> str:
    """「12-18 」 or 「12-18 主人在面板里」: when a look was changed, and by whom when it was not her."""
    day = str(look.get("changed_at") or "")[5:10]
    return f"{day} 主人在面板里" if str(look.get("by") or "") == "主人" else f"{day} "


def surfaces(data_dir: Path, persona: str, now: datetime | None = None) -> dict[str, dict[str, Any]]:
    """How the walls, floors and rugs look where they were changed: ``{room: {part: look}}``."""
    if not persona:
        return {}
    result: dict[str, dict[str, Any]] = {}
    for key, entry in overrides(data_dir, persona).items():
        room, part = surface_of(key)
        look = _current_look(entry.get("note"), now) if room and isinstance(entry, dict) else None
        if not look:
            continue
        shown = {
            name: look[name]
            for name in ("color", "color_name", "pattern", "kind", "kind_name", "content", "changed_at")
            if look.get(name)
        }
        result.setdefault(room, {})[part] = shown
    return result


def log_change(data_dir: Path, persona: str, text: str, *, by: str = "", now: datetime | None = None) -> None:
    """Keep one line of what was changed at home (the panel lists the last ones)."""
    line = " ".join(str(text or "").split())[:80]
    if not persona or not line:
        return
    with LOCK:
        content = _load(data_dir)
        logs = content.setdefault("log", {})
        if not isinstance(logs, dict):
            logs = content["log"] = {}
        entries = logs.get(str(persona))
        if not isinstance(entries, list):
            entries = []
        entries.append({"at": _wall_clock(now).isoformat(timespec="seconds"), "by": str(by or "")[:20], "text": line})
        logs[str(persona)] = entries[-LOG_LIMIT:]
        _save(data_dir, content)


def history(data_dir: Path, persona: str, limit: int = 12) -> list[dict[str, Any]]:
    """The last changes, newest first."""
    with LOCK:
        logs = _load(data_dir).get("log")
    entries = logs.get(str(persona)) if isinstance(logs, dict) else None
    if not isinstance(entries, list):
        return []
    return [dict(entry) for entry in reversed(entries[-max(1, int(limit)):]) if isinstance(entry, dict)]


def describe(
    items: list[dict[str, Any]],
    data_dir: Path,
    persona: str,
) -> list[dict[str, Any]]:
    entries = overrides(data_dir, persona)
    result: list[dict[str, Any]] = []
    for raw in items:
        item = dict(raw)
        item_id = str(item.get("id") or "")
        entry = entries.get(item_id) if item_id else None
        item["stored"] = bool(entry and entry.get("stored"))
        item["custom_place"] = bool(entry and entry.get("place"))
        if entry:
            item["override_room"] = str(entry.get("room") or "")
            item["override_place"] = entry.get("place")
            for key in ("art", "note"):
                look = entry.get(key)
                if isinstance(look, dict) and str(look.get("content") or "").strip():
                    item["look"] = str(look.get("content"))
        item["is_picture"] = item_id in home_art.ART_ITEMS
        result.append(item)
    return result
