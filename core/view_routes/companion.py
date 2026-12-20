"""The panel's companion settings: what she notices, remembers and does on her own, in one place."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from .context import RouteContext

SCHEMA = Path(__file__).resolve().parents[2] / "_conf_schema.json"
FOLLOW_UPS = "delivery_settings.follow_up_enable"
# (group title, [(section.key, setting it needs or "")])
GROUPS = (
    ("记住", (("delivery_settings.owner_profile_enable", ""), ("delivery_settings.owner_people_enable", ""), ("delivery_settings.chat_digest_enable", ""), ("delivery_settings.owner_rhythm_enable", ""), ("delivery_settings.owner_routines_enable", ""), ("delivery_settings.owner_mood_enable", ""))),
    ("主动", (
        ("schedule_settings.self_care_enable", ""),
        (FOLLOW_UPS, ""),
        ("delivery_settings.her_promises_enable", FOLLOW_UPS),
        ("delivery_settings.weekly_note_enable", FOLLOW_UPS),
        ("delivery_settings.on_this_day_enable", ""),
        ("delivery_settings.absence_enable", FOLLOW_UPS),
        ("delivery_settings.her_feelings_enable", ""),
    )),
    ("日历", (("calendar_settings.detect_birthday", ""), ("calendar_settings.prepare_gifts", ""), ("calendar_settings.solar_terms", ""), ("calendar_settings.weather_trend", ""))),
    ("说话", (("interaction_settings.reply_rhythm_enable", ""), ("interaction_settings.typing_style_enable", ""), ("interaction_settings.group_recall_enable", ""), ("delivery_settings.diary_voice_enable", ""), ("delivery_settings.her_circle_enable", ""), ("interaction_settings.example_copy_guard", ""), ("group_settings.share_life_enable", ""), ("group_reply_settings.enable", ""))),
)
KEYS = {key for _, items in GROUPS for key, _ in items}


@lru_cache(maxsize=1)
def _schema() -> dict:
    return json.loads(SCHEMA.read_text(encoding="utf-8"))


def _field(key: str) -> dict:
    section, name = key.split(".", 1)
    return _schema()[section]["items"][name]


class CompanionRoutes:
    """Mixin for LifeViewAPI; expects ``self.plugin``."""

    def _companion_value(self, key: str) -> bool:
        section, name = key.split(".", 1)
        config = getattr(self.plugin, "config", {}) or {}
        return bool((config.get(section, {}) or {}).get(name, _field(key).get("default", True)))

    def _get_companion(self, ctx: RouteContext) -> dict:
        """GET companion"""
        groups = []
        for title, items in GROUPS:
            rows = []
            for key, needs in items:
                field = _field(key)
                rows.append(
                    {
                        "key": key,
                        "label": field.get("description", key),
                        "hint": field.get("hint", ""),
                        "value": self._companion_value(key),
                        "needs": needs,
                        "needs_on": self._companion_value(needs) if needs else True,
                        "needs_label": _field(needs).get("description", "") if needs else "",
                    }
                )
            groups.append({"title": title, "items": rows})
        return {"ok": True, "groups": groups}

    def _post_companion(self, ctx: RouteContext) -> dict:
        """POST companion {key, value}"""
        key = str(ctx.payload.get("key") or "")
        if key not in KEYS:
            return {"ok": False, "error": "没有这个设置"}
        config = getattr(self.plugin, "config", None)
        if config is None:
            return {"ok": False, "error": "读不到插件配置"}
        section, name = key.split(".", 1)
        config.setdefault(section, {})[name] = bool(ctx.payload.get("value"))
        save = getattr(config, "save_config", None)
        if callable(save):
            save()
        return {"ok": True, "key": key, "value": config[section][name]}
