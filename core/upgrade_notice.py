"""One-time "what changed" notes after an upgrade that changes how users talk to the plugin.

On startup the version recorded by the previous run (``data_manifest.json``) is
compared with the current one. Notes introduced in between are sent once to every
subscribed chat and shown on the panel until dismissed. Fresh installs see nothing.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .jsonio import atomic_write_json

FILE_NAME = "upgrade_notice.json"

# (first version that has the change, what to tell the user)
NOTICES: tuple[tuple[str, str], ...] = (
    (
        "3.0.0",
        "插件更新到 3.0 啦，指令名改了：\n"
        "· /虚拟人生 → /模拟人生（例如 /模拟人生 自检）\n"
        "· /虚拟日程 → /日程（例如 /日程 查看）\n"
        "/大时间表、/主动消息、/回复延迟 不变，子命令也都不变。\n"
        "这一版还新加了：一键预设（/模拟人生 预设）、每天自动备份、"
        "记着你说过的事到时候问一句、纪念日和节气、模型用量统计与上限。"
        "打开观察窗「⚙️ 系统」可以看到备份和用量。",
    ),
)


def version_tuple(text: str) -> tuple[int, ...]:
    numbers = [int(part) for part in re.findall(r"\d+", str(text or ""))[:3]]
    return tuple(numbers + [0] * (3 - len(numbers)))


def notes_between(previous: str, current: str) -> list[str]:
    """Notes for changes after ``previous`` up to and including ``current``."""
    before, now = version_tuple(previous), version_tuple(current)
    return [text for since, text in NOTICES if before < version_tuple(since) <= now]


def _path(data_dir: Path) -> Path:
    return Path(data_dir) / FILE_NAME


def load(data_dir: Path) -> dict[str, Any]:
    try:
        payload = json.loads(_path(data_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        payload = {}
    payload = payload if isinstance(payload, dict) else {}
    return {
        "notes": [str(note) for note in payload.get("notes", []) if str(note).strip()],
        "sent_to": [str(umo) for umo in payload.get("sent_to", [])],
        "dismissed": bool(payload.get("dismissed", False)),
    }


def save(data_dir: Path, state: dict[str, Any]) -> None:
    atomic_write_json(_path(data_dir), {"schema_version": 1, **state})


def prepare(data_dir: Path, previous_version: str, current_version: str, *, had_data: bool) -> list[str]:
    """Called on startup before the manifest is rewritten; returns the notes still to deliver."""
    state = load(data_dir)
    if had_data:
        fresh = [note for note in notes_between(previous_version or "0", current_version) if note not in state["notes"]]
        if fresh:
            state = {"notes": state["notes"] + fresh, "sent_to": [], "dismissed": False}
            save(data_dir, state)
    return state["notes"]


def unsent_sessions(data_dir: Path, sessions: list[str]) -> list[str]:
    state = load(data_dir)
    return [umo for umo in sessions if umo not in state["sent_to"]] if state["notes"] else []


def mark_sent(data_dir: Path, umo: str) -> None:
    state = load(data_dir)
    if umo not in state["sent_to"]:
        state["sent_to"].append(umo)
        save(data_dir, state)


def panel_notes(data_dir: Path) -> list[str]:
    state = load(data_dir)
    return [] if state["dismissed"] else state["notes"]


def dismiss(data_dir: Path) -> None:
    state = load(data_dir)
    state["dismissed"] = True
    save(data_dir, state)
