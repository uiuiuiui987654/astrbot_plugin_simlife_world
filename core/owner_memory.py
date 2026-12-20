"""Everything she has picked up about the owner, in one place: read it, take it home, or have it forgotten.

These files hold what he said about himself and the people around him. They
stay out of the "safe" backup meant for bug reports, can be exported as plain
text, and can be wiped in one go (her own life — diary, habits, money — is not
touched).
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from astrbot.api import logger

from .jsonio import STATE_LOCK, synchronized

# file -> what it holds, as he would call it
FILES = {
    "owner_profile.json": "喜好与忌口",
    "owner_people.json": "你身边的人",
    "owner_mood.json": "你的情绪",
    "owner_rhythm.json": "你的作息",
    "owner_routines.json": "你的固定安排",
    "followups.json": "记着要问你的事",
    "chat_digest.json": "聊天回顾",
    "day_archive.json": "往日今天",
    "our_timeline.json": "我们的时间线",
    "owner_gifts.json": "送你的礼物",
    "her_feelings.json": "她被你说重话的时候",
}


def _read(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def export_text(data_dir: Path, now: datetime) -> str:
    """A readable dump of everything she knows about him."""
    from . import chat_digest, followups, owner_people, owner_profile, owner_routines

    lines = [f"她记得的关于你的事（导出于 {now:%Y-%m-%d %H:%M}）", ""]
    profile = owner_profile.items(data_dir)
    if profile:
        lines += ["【喜好与忌口】"] + [f"- {item.get('text')}（{str(item.get('at'))[:10]}）" for item in profile] + [""]
    people = owner_people.people(data_dir)
    if people:
        lines.append("【你身边的人】")
        for person in people:
            lines.append(f"- {person['key']}：" + "；".join(f"{str(fact.get('at'))[5:10]} {fact.get('text')}" for fact in person.get("facts", [])))
        lines.append("")
    routines = owner_routines.routines(data_dir)
    if routines:
        lines += ["【你的固定安排】"] + [f"- {item.get('text')}" for item in routines] + [""]
    pending = followups.all_pending(data_dir, now)
    if pending:
        lines += ["【记着要问你的事】"] + [f"- {followups.label(item)}（{str(item.get('due'))[:16].replace('T', ' ')}）" for item in pending] + [""]
    digests = _read(Path(data_dir) / chat_digest.FILE) or {}
    for umo, session in (digests.get("sessions") or {}).items():
        days = session.get("days") or {}
        if days:
            lines.append("【聊天回顾】")
            lines += [f"- {day}：" + "；".join(entries) for day, entries in sorted(days.items())]
            lines.append("")
    stored = [name for name in FILES if (Path(data_dir) / name).exists()]
    lines.append("存放这些内容的文件：" + ("、".join(stored) if stored else "无"))
    return "\n".join(lines)


def summary(data_dir: Path) -> list[dict[str, Any]]:
    """Which of the files exist and how big they are."""
    found = []
    for name, label in FILES.items():
        path = Path(data_dir) / name
        if path.exists():
            found.append({"file": name, "label": label, "size": path.stat().st_size})
    return found


def forget_all(data_dir: Path) -> list[str]:
    """Delete every file about him; returns the names removed."""
    removed = []
    with STATE_LOCK:
        for name in FILES:
            path = Path(data_dir) / name
            try:
                path.unlink()
                removed.append(name)
            except FileNotFoundError:
                continue
            except OSError as exc:
                logger.warning("[模拟人生] 删除 %s 失败：%s", name, exc)
        removed += _strip_backups(data_dir)
    if removed:
        logger.info("[模拟人生] 按主人的要求忘掉了关于他的记忆：%s", "、".join(removed))
    return removed


@synchronized
def _strip_backups(data_dir: Path) -> list[str]:
    """The daily snapshots hold copies too; take these files out of them."""
    from . import auto_backup
    from .jsonio import atomic_write_json

    cleaned = []
    for path in sorted(auto_backup.folder(data_dir).glob("*.json")):
        content = _read(path)
        files = content.get("files") if isinstance(content, dict) else None
        if not isinstance(files, dict) or not any(name in files for name in FILES):
            continue
        content["files"] = {name: value for name, value in files.items() if name not in FILES}
        try:
            atomic_write_json(path, content)
            cleaned.append(f"backups/daily/{path.name}")
        except OSError as exc:
            logger.warning("[模拟人生] 清理备份 %s 失败：%s", path.name, exc)
    return cleaned
