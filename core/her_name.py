"""The character's name in panel buttons, toasts and the plugin's own prompts.

Many labels said "月月" — the name of the developer's own character — so with any other
persona the panel still read "把东西递给月月". The name now comes from the setting
「🧑 角色立绘替换 → 她的名字」, else from the persona prompt ("你叫小雨"), else plain "她".
"""

from __future__ import annotations

import re
from typing import Any

FALLBACK = "她"
# "你叫我主人" / "你叫他老公" is how she addresses someone, not her name; the name also ends
# where the sentence goes on ("你叫小雨是一个大学生", "你叫小雨今年20岁").
_NAME = re.compile(
    r"你(?:叫(?![我他她你])(?:做|作)?|的名字(?:是|叫))\s*[「“\"『]?([一-鿿A-Za-z0-9_·]{1,10}?)"
    r"(?=[」”\"』，,。.！!？?\s、；;：:]|是|今年|住|来自|$)"
)

_config: dict | None = None
_from_persona = ""


def configure(config: Any) -> None:
    """Remember the plugin config so ``get()`` sees the 她的名字 setting."""
    global _config
    _config = config if isinstance(config, dict) else None


def from_prompt(prompt: str) -> str:
    found = _NAME.search(str(prompt or "") + "。")
    return found.group(1) if found else ""


def note_prompt(prompt: str) -> None:
    """Called whenever a persona is resolved: the name written in it is used when none is set."""
    global _from_persona
    name = from_prompt(prompt)
    if name:
        _from_persona = name


def configured(config: Any = None) -> str:
    settings = ((config if config is not None else _config) or {}).get("character_settings", {}) or {}
    return str(settings.get("display_name") or "").strip()[:12]


def get(config: Any = None) -> str:
    return configured(config) or _from_persona or FALLBACK
