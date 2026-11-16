"""What she keeps in mind: follow-ups from chat and the owner's special days."""

from __future__ import annotations

from datetime import timedelta

from .. import calendar_notes, followups, our_timeline, owner_memory, owner_people, owner_profile, owner_rhythm, owner_routines
from ..proactive import session_kind
from .context import RouteContext

MAX_SPECIAL_DAYS = 30
UPCOMING_DAYS = 60
TIMELINE_SHOWN = 15


class ReminderRoutes:
    """Mixin for LifeViewAPI; expects ``self.plugin`` and ``self.plans_path``."""

    def _calendar_settings(self) -> dict:
        config = getattr(self.plugin, "config", {}) or {}
        return config.get("calendar_settings", {}) or {}

    def _get_reminders(self, ctx: RouteContext) -> dict:
        """GET reminders"""
        data_dir = self.plans_path.parent
        items = [
            {
                "id": item.get("id"),
                "umo": item.get("umo"),
                "private": session_kind(str(item.get("umo") or "")) != "group",
                "topic": item.get("topic"),
                "text": followups.label(item),
                "due": item.get("due"),
                "due_now": str(item.get("due") or "") <= ctx.now.isoformat(timespec="minutes"),
            }
            for item in followups.all_pending(data_dir, ctx.now)
        ]
        lines = [str(line) for line in self._calendar_settings().get("special_days", []) or [] if str(line).strip()]
        parsed = calendar_notes.parse_special_days(lines)
        upcoming = []
        today = ctx.now.date()
        for ahead in range(UPCOMING_DAYS + 1):
            day = today + timedelta(days=ahead)
            upcoming += [{"date": day.isoformat(), "in_days": ahead, "name": name} for name in calendar_notes.special_days_on(parsed, day)]
        return {
            "ok": True,
            "followups": items,
            "follow_up_enabled": bool(
                ((getattr(self.plugin, "config", {}) or {}).get("delivery_settings", {}) or {}).get("follow_up_enable", True)
            ),
            "special_days": lines,
            "upcoming": upcoming[:8],
            "profile": [
                {"id": item.get("id"), "kind": item.get("kind"), "text": item.get("text"), "source": item.get("source")}
                for item in reversed(owner_profile.items(data_dir))
            ],
            "people": [
                {"key": person["key"], "facts": [fact.get("text") for fact in person.get("facts", [])], "last_at": person.get("last_at")}
                for person in owner_people.people(data_dir)
            ],
            "routines": [
                {"id": item.get("id"), "text": item.get("text")} for item in owner_routines.routines(data_dir)
            ],
            "memory_files": owner_memory.summary(data_dir),
            "timeline": self._timeline(str(ctx.params.get("persona") or ""), ctx.now),
            "rhythm": [
                text
                for umo in owner_rhythm.sessions(data_dir)
                if session_kind(umo) != "group" and (text := owner_rhythm.describe(data_dir, umo, ctx.now))
            ],
            "profile_enabled": bool(
                ((getattr(self.plugin, "config", {}) or {}).get("delivery_settings", {}) or {}).get("owner_profile_enable", True)
            ),
        }

    def _timeline(self, persona: str, now) -> list[dict]:
        if not persona:
            return []
        latest = our_timeline.entries(self.plans_path.parent, persona, now)[-TIMELINE_SHOWN:]
        return list(reversed(latest))

    def _post_reminders_profile_add(self, ctx: RouteContext) -> dict:
        """POST reminders/profile/add"""
        item = owner_profile.add_text(self.plans_path.parent, str(ctx.payload.get("text") or ""), ctx.now)
        if item is None:
            return {"ok": False, "error": "写点什么再保存"}
        return {"ok": True, "item": item}

    def _post_reminders_routine_remove(self, ctx: RouteContext) -> dict:
        """POST reminders/routine/remove"""
        if not owner_routines.remove(self.plans_path.parent, str(ctx.payload.get("id") or "")):
            return {"ok": False, "error": "没有这一条"}
        return {"ok": True}

    def _get_reminders_export(self, ctx: RouteContext) -> dict:
        """GET reminders/export"""
        return {"ok": True, "text": owner_memory.export_text(self.plans_path.parent, ctx.now)}

    def _post_reminders_forget_all(self, ctx: RouteContext) -> dict:
        """POST reminders/forget_all {confirm: "忘掉"}"""
        if ctx.payload.get("confirm") != "忘掉":
            return {"ok": False, "error": "需要确认"}
        return {"ok": True, "removed": owner_memory.forget_all(self.plans_path.parent)}

    def _post_reminders_people_remove(self, ctx: RouteContext) -> dict:
        """POST reminders/people/remove"""
        if not owner_people.remove(self.plans_path.parent, str(ctx.payload.get("key") or "")):
            return {"ok": False, "error": "没有这个人"}
        return {"ok": True}

    def _post_reminders_profile_remove(self, ctx: RouteContext) -> dict:
        """POST reminders/profile/remove"""
        if not owner_profile.remove(self.plans_path.parent, str(ctx.payload.get("id") or "")):
            return {"ok": False, "error": "没有这一条"}
        return {"ok": True}

    def _post_reminders_close(self, ctx: RouteContext) -> dict:
        """POST reminders/close"""
        umo, item_id = str(ctx.payload.get("umo") or ""), str(ctx.payload.get("id") or "")
        if not umo or not item_id:
            return {"ok": False, "error": "缺少要关掉的事项"}
        followups.mark_done(self.plans_path.parent, umo, item_id, reason="closed_in_panel")
        return {"ok": True}

    def _post_reminders_special_days(self, ctx: RouteContext) -> dict:
        """POST reminders/special_days — replace the whole list."""
        config = getattr(self.plugin, "config", None)
        if config is None:
            return {"ok": False, "error": "读不到插件配置"}
        raw = ctx.payload.get("lines")
        if not isinstance(raw, list):
            return {"ok": False, "error": "格式不对"}
        lines = [" ".join(str(line).split()) for line in raw if str(line).strip()][:MAX_SPECIAL_DAYS]
        bad = [line for line in lines if not calendar_notes.parse_special_days([line])]
        if bad:
            return {"ok": False, "error": f"看不懂「{bad[0]}」，写成 11-20 主人生日 或 2025-05-20 认识纪念日"}
        config.setdefault("calendar_settings", {})["special_days"] = lines
        save = getattr(config, "save_config", None)
        if callable(save):
            save()
        return {"ok": True, "special_days": lines}
