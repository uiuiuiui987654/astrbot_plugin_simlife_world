"""First-run wizard: pick an intensity preset, see subscribed chats, send a test message."""

from __future__ import annotations

import json

from astrbot.api import logger

from .. import presets
from ..jsonio import atomic_write_json
from ..proactive import session_kind
from .context import RouteContext

SETUP_FILE = "setup_state.json"


class SetupRoutes:
    """Mixin for LifeViewAPI; expects ``self.plugin`` and ``self.plans_path``."""

    def _setup_path(self):
        return self.plans_path.parent / SETUP_FILE

    def _onboarded(self) -> bool:
        try:
            return bool(json.loads(self._setup_path().read_text(encoding="utf-8")).get("onboarded"))
        except (OSError, ValueError, AttributeError):
            return False

    def _subscribed_sessions(self) -> list[dict]:
        policy = getattr(self.plugin, "policy", None)
        sessions = list(policy.enabled_sessions()) if policy is not None else []
        return [{"umo": umo, "kind": "群聊" if session_kind(umo) == "group" else "私聊"} for umo in sessions]

    def _get_setup(self, ctx: RouteContext) -> dict:
        """GET setup"""
        config = getattr(self.plugin, "config", {}) or {}
        return {
            "ok": True,
            "onboarded": self._onboarded(),
            "preset": presets.matching(config),
            "presets": presets.describe(),
            "sessions": self._subscribed_sessions(),
        }

    def _post_setup_preset(self, ctx: RouteContext) -> dict:
        """POST setup/preset"""
        config = getattr(self.plugin, "config", None)
        if config is None:
            return {"ok": False, "error": "读不到插件配置"}
        try:
            changed = presets.apply(config, str(ctx.payload.get("name") or ""))
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        save = getattr(config, "save_config", None)
        if callable(save) and changed:
            save()
        return {"ok": True, "changed": len(changed), "preset": presets.matching(config)}

    def _post_setup_done(self, ctx: RouteContext) -> dict:
        """POST setup/done"""
        atomic_write_json(self._setup_path(), {"onboarded": True})
        return {"ok": True}

    async def _setup_test_message(self, payload: dict) -> dict:
        """POST setup/test (async: talks to the chat platform)"""
        umo = str(payload.get("umo") or "")
        if umo not in {session["umo"] for session in self._subscribed_sessions()}:
            return {"ok": False, "error": "这个聊天还没订阅主动消息"}
        try:
            persona, plan = await self.plugin._ensure_plan_for_umo(umo)
            if not plan.has_schedule:
                return {"ok": False, "error": "今天还没有日程，排好日程后再试"}
            sent = await self.plugin._deliver(umo, persona, plan, "管理员在面板里试发一条，随便打个招呼", 0, self.plugin._conversation_generation(umo))
        except Exception as exc:
            logger.warning("[模拟人生] 面板试发失败 umo=%s: %s", umo, exc)
            return {"ok": False, "error": f"没发出去：{exc}"}
        return {"ok": True, "sent": bool(sent)} if sent else {"ok": False, "error": "刚好有新消息进来，这条取消了"}
