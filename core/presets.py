"""Three ready-made intensity levels for the settings most people want to tune together.

A preset only touches how often and how "present" she is — message frequency,
late replies, how much state reaches the chat. Subscriptions, prompts, models
and everything else stay as configured.
"""

from __future__ import annotations

from typing import Any

PRESETS: dict[str, dict[str, Any]] = {
    "轻度": {
        "description": "偶尔想起你：每天最多一两条主动消息，回复不刻意拖延，聊天时只在被问到时带上她的状态。",
        "settings": {
            "friend_settings": {"daily_budget_min": 0, "daily_budget_max": 1, "daily_hard_max": 2, "cooldown_minutes": 240, "idle_min_minutes": 180, "idle_max_minutes": 360},
            "group_settings": {"daily_budget_min": 0, "daily_budget_max": 1, "daily_hard_max": 1},
            "delivery_settings": {"decision_loop_enable": False, "sleep_exception_probability": 0.0, "group_break_silence_probability": 0.1},
            "reply_delay_settings": {"enable": False},
            "smart_context_injection": {"base_module_enable": False},
        },
    },
    "标准": {
        "description": "像普通朋友：每天一到三条主动消息，忙的时候会晚点回，状态按关键词带上。",
        "settings": {
            "friend_settings": {"daily_budget_min": 1, "daily_budget_max": 3, "daily_hard_max": 5, "cooldown_minutes": 120, "idle_min_minutes": 90, "idle_max_minutes": 240},
            "group_settings": {"daily_budget_min": 1, "daily_budget_max": 2, "daily_hard_max": 2},
            "delivery_settings": {"decision_loop_enable": True, "decision_interval_minutes": 20, "sleep_exception_probability": 0.08, "group_break_silence_probability": 0.4},
            "reply_delay_settings": {"enable": True, "max_delay_seconds": 600},
            "smart_context_injection": {"base_module_enable": False},
        },
    },
    "沉浸": {
        "description": "一直在身边：主动消息更多、更随性，半夜偶尔也会冒出来；回复节奏完全跟着她的日程走，每次聊天都带上她此刻的状态。",
        "settings": {
            "friend_settings": {"daily_budget_min": 2, "daily_budget_max": 5, "daily_hard_max": 7, "cooldown_minutes": 60, "idle_min_minutes": 45, "idle_max_minutes": 150},
            "group_settings": {"daily_budget_min": 1, "daily_budget_max": 3, "daily_hard_max": 3},
            "delivery_settings": {"decision_loop_enable": True, "decision_interval_minutes": 15, "sleep_exception_probability": 0.15, "group_break_silence_probability": 0.5},
            "reply_delay_settings": {"enable": True, "max_delay_seconds": 1800},
            "smart_context_injection": {"base_module_enable": True},
        },
    },
}


def names() -> list[str]:
    return list(PRESETS)


def describe() -> list[dict[str, str]]:
    return [{"name": name, "description": preset["description"]} for name, preset in PRESETS.items()]


def apply(config, name: str) -> list[str]:
    """Write the preset into ``config`` (in place); returns the ``section.key`` names that changed."""
    if name not in PRESETS:
        raise ValueError(f"没有叫「{name}」的预设，可选：{'、'.join(PRESETS)}")
    changed = []
    for section, values in PRESETS[name]["settings"].items():
        current = config.get(section)
        if not isinstance(current, dict):
            current = config[section] = {}
        for key, value in values.items():  # in place: policies keep references to these dicts
            if current.get(key) != value:
                current[key] = value
                changed.append(f"{section}.{key}")
    return changed


def matching(config) -> str:
    """The preset the current settings equal, or "" when they were tuned by hand."""
    for name, preset in PRESETS.items():
        if all((config.get(section, {}) or {}).get(key) == value for section, values in preset["settings"].items() for key, value in values.items()):
            return name
    return ""
