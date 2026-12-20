"""Daily automatic snapshots of the data directory and restoring from them.

Once a day (the first refresh of the day, or start-up) every top-level ``*.json``
state file is copied into ``backups/daily/<date>.json``; the newest
:data:`KEEP_DAYS` snapshots are kept. Restoring writes the files back and keeps
the replaced versions next to them as ``*.before_restore``.

Snapshots taken right before a restore are stored as ``<date>-before-restore.json``
so an accidental restore can itself be undone; they share the same retention.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from astrbot.api import logger

from .jsonio import STATE_LOCK, atomic_write_json

FOLDER = Path("backups") / "daily"
# rewritten on every start from the files themselves; restoring an old copy would
# make the plugin believe it was downgraded
NOT_RESTORED = frozenset({"data_manifest.json"})
# state files kept in sub-folders, saved and restored under these exact relative paths
EXTRA_FILES = ("interactions/history.json",)
KEEP_DAYS = 7
_NAME = re.compile(r"^\d{4}-\d{2}-\d{2}(?:-before-restore(?:-\d{6})?)?\.json$")


def folder(data_dir: Path) -> Path:
    return Path(data_dir) / FOLDER


def collect(data_dir: Path) -> dict[str, Any]:
    """Every readable top-level JSON state file by file name, plus :data:`EXTRA_FILES` by relative path."""
    files: dict[str, Any] = {}
    paths = [(path.name, path) for path in sorted(Path(data_dir).glob("*.json"))]
    paths += [(name, Path(data_dir) / name) for name in EXTRA_FILES if (Path(data_dir) / name).is_file()]
    for name, path in paths:
        try:
            files[name] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.debug("[模拟人生] 自动备份跳过 %s：%s", name, exc)
    return files


def _write(data_dir: Path, name: str, now: datetime, files: dict[str, Any]) -> Path:
    target = folder(data_dir) / name
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(target, {"taken_at": now.isoformat(timespec="seconds"), "files": files})
    prune(data_dir)
    return target


def take_daily(data_dir: Path, now: datetime) -> Path | None:
    """Write today's snapshot unless it already exists; return its path when written."""
    name = f"{now.date().isoformat()}.json"
    if (folder(data_dir) / name).exists():
        return None
    with STATE_LOCK:
        files = collect(data_dir)
    if not files:
        return None
    path = _write(data_dir, name, now, files)
    logger.info("[模拟人生] 已自动备份 %s 个数据文件", len(files))
    return path


def prune(data_dir: Path, keep: int = KEEP_DAYS) -> None:
    """Keep the newest ``keep`` daily snapshots and the newest ``keep`` pre-restore ones."""
    daily, before = [], []
    for path in folder(data_dir).glob("*.json"):
        if _NAME.match(path.name):
            (before if "before-restore" in path.name else daily).append(path)
    for group in (daily, before):
        group.sort(key=lambda path: path.name)
        for path in group[: max(0, len(group) - keep)]:
            try:
                path.unlink()
            except OSError:
                logger.debug("[模拟人生] 清理旧的自动备份失败 %s", path, exc_info=True)


def snapshots(data_dir: Path) -> list[dict[str, Any]]:
    """Newest first: ``name``, ``date``, ``taken_at``, ``files`` (count), ``size`` and ``kind``."""
    result = []
    for path in folder(data_dir).glob("*.json"):
        if not _NAME.match(path.name):
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            size = path.stat().st_size
        except (OSError, ValueError) as exc:
            logger.debug("[模拟人生] 读取自动备份 %s 失败：%s", path.name, exc)
            continue
        files = raw.get("files") if isinstance(raw, dict) else None
        result.append(
            {
                "name": path.name,
                "date": path.name[:10],
                "taken_at": str(raw.get("taken_at") or "") if isinstance(raw, dict) else "",
                "files": len(files) if isinstance(files, dict) else 0,
                "size": size,
                "kind": "before_restore" if "before-restore" in path.name else "daily",
            }
        )
    result.sort(key=lambda item: (item["taken_at"], item["name"]), reverse=True)
    return result


def load(data_dir: Path, name: str) -> dict[str, Any]:
    """The ``files`` of one snapshot; ``ValueError`` for an unknown or damaged one."""
    clean = str(name or "").strip()
    if not _NAME.match(clean):
        raise ValueError("没有这个备份")
    try:
        raw = json.loads((folder(data_dir) / clean).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("备份文件读不出来") from exc
    files = raw.get("files") if isinstance(raw, dict) else None
    if not isinstance(files, dict) or not files:
        raise ValueError("备份里没有数据")
    return files


# letters (any language), digits, "_" and "-", dots between parts, ending in .json. The old check only
# refused "/", "\\" and "..": on Windows "C:evil.json" kept its drive when joined to the data folder and
# wrote outside it, and "NUL.json" / "evil.json:stream.json" are a device and an alternate data stream.
_FILE_NAME = re.compile(r"[\w\-]+(?:\.[\w\-]+)*\.json")
_RESERVED = frozenset({"con", "prn", "aux", "nul", *(f"com{i}" for i in range(10)), *(f"lpt{i}" for i in range(10))})


def _safe_name(name: str) -> bool:
    if not isinstance(name, str) or len(name) > 80 or ".." in name or not _FILE_NAME.fullmatch(name):
        return False
    return name.split(".", 1)[0].lower() not in _RESERVED


def restore_files(data_dir: Path, files: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Write ``files`` into ``data_dir``; returns ``(restored, skipped)`` file names."""
    data_dir = Path(data_dir)
    restored: list[str] = []
    skipped: list[str] = []
    with STATE_LOCK:
        for name, content in files.items():
            clean = str(name or "").strip()
            if clean in NOT_RESTORED:
                continue
            extra = clean in EXTRA_FILES
            if not (extra or _safe_name(clean)) or not isinstance(content, (dict, list)):
                skipped.append(clean)
                continue
            target = data_dir / clean
            expected = (data_dir / clean).parent if extra else data_dir
            if target.resolve(strict=False).parent != expected.resolve(strict=False):
                skipped.append(clean)  # never write anywhere but where the file belongs in the data folder
                continue
            try:
                if extra:
                    target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    target.with_name(target.name + ".before_restore").write_bytes(target.read_bytes())
                atomic_write_json(target, content)
            except OSError as exc:
                logger.warning("[模拟人生] 恢复 %s 失败：%s", clean, exc)
                skipped.append(clean)
                continue
            restored.append(clean)
    return restored, skipped


def snapshot_before_restore(data_dir: Path, now: datetime) -> Path | None:
    """Save the current files so a restore can be undone."""
    with STATE_LOCK:
        files = collect(data_dir)
    if not files:
        return None
    name = f"{now.date().isoformat()}-before-restore-{now.strftime('%H%M%S')}.json"
    return _write(data_dir, name, now, files)
