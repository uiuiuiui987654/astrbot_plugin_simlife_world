"""Loop bookkeeping, conversation activity and agent-busy tracking.

Mixin for SimLifeWorldPlugin; split out of main.py without behaviour changes.
"""

from __future__ import annotations

import asyncio
import hashlib
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

from astrbot.api import logger
from astrbot.core.utils.session_lock import session_lock_manager

from .. import (
    money,
    timeline_rules,
    wardrobe,
)
from ..proactive import session_kind
from ..utils import (
    now_in,
)


# an agent run that has not finished after this long is treated as gone (its end was never reported)
AGENT_STALE_SECONDS = 15 * 60
# after she said anything in a group (a reply, an echo) she doesn't start something new right away
GROUP_SPEECH_GAP = timedelta(minutes=5)
_PLUGIN_ROOT = Path(__file__).resolve().parents[2]
_LOOP_QUALNAMES = frozenset({"ProactiveMixin._decision_loop", "InteractionsMixin._interaction_loop"})


class RuntimeStateMixin:
    async def _cancel_stale_loops(self) -> None:
        """热重载可能留下旧实例的后台循环，启动时按协程归属清理。"""
        current = asyncio.current_task()
        stale: list[asyncio.Task] = []
        for task in asyncio.all_tasks():
            if task is current or task.done():
                continue
            coro = task.get_coro()
            if getattr(coro, "__qualname__", "") not in _LOOP_QUALNAMES:
                continue
            # 只清理本插件代码里的循环，别的插件同名方法不动
            code = getattr(coro, "cr_code", None)
            try:
                if code is None or not Path(code.co_filename).resolve().is_relative_to(_PLUGIN_ROOT):
                    continue
            except (OSError, ValueError):
                continue
            task.cancel()
            stale.append(task)
        if stale:
            await asyncio.gather(*stale, return_exceptions=True)
            logger.info("[模拟人生] 清理旧实例遗留循环 %s 个", len(stale))

    async def _normalize_loaded_timelines(self) -> None:
        """启动时修正历史数据：多站行程、旧版强制女仆装、旧摆位坐标。"""
        changed = 0
        if money.backfill_placements(self.data_dir):
            changed += 1
        for key, plan in list(self.storage.plans.items()):
            # split_plan 会把主动窗口改挂到拆出来的段上；拆不动时原样返回，不拖垮启动
            split = timeline_rules.split_plan(plan)
            migrated_outfit = wardrobe.migrate_legacy_forced_outfit(plan.outfit)
            if split is plan and migrated_outfit is plan.outfit:
                continue
            self.storage.plans[key] = replace(split, outfit=migrated_outfit)
            changed += 1
        if changed:
            await self.storage.save_plans()
            logger.info("[模拟人生] 启动时规范化历史日程/穿搭 %s 条", changed)

    @staticmethod
    def _umo_hash(umo: str) -> str:
        return hashlib.sha1(umo.encode("utf-8")).hexdigest()[:12]

    def _now(self) -> datetime:
        return now_in(self.timezone)

    def _daily_generation_flags(self) -> tuple[bool, bool]:
        settings = self.config.get("schedule_settings", {}) or {}
        return (
            bool(settings.get("daily_schedule_generation_enable", True)),
            bool(settings.get("daily_outfit_generation_enable", True)),
        )

    def _mark_conversation_activity(
        self, umo: str, moment: datetime | None = None
    ) -> int:
        generation = self._conversation_generations.get(umo, 0) + 1
        self._conversation_generations[umo] = generation
        self._conversation_activity_at[umo] = moment or self._now()
        return generation

    def _note_group_speech(self, umo: str) -> None:
        """She said something in this group: a reply, a message of her own, or an echo by a repeater plugin."""
        if session_kind(umo) != "group":
            return
        spoken = getattr(self, "_group_spoke_at", None)
        if spoken is None:
            spoken = self._group_spoke_at = {}
        spoken[umo] = self._now()

    def _spoke_in_group_at(self, umo: str) -> datetime | None:
        return (getattr(self, "_group_spoke_at", None) or {}).get(umo)

    def _just_spoke_in_group(self, umo: str, now: datetime) -> bool:
        spoke_at = self._spoke_in_group_at(umo)
        try:
            return spoke_at is not None and timedelta(0) <= now - spoke_at < GROUP_SPEECH_GAP
        except TypeError:  # naive vs aware after a timezone change
            return False

    def _conversation_generation(self, umo: str) -> int:
        return self._conversation_generations.get(umo, 0)

    def _agent_is_active(self, umo: str) -> bool:
        if self._active_agent_counts.get(umo, 0) <= 0:
            return False
        since = (getattr(self, "_agent_active_since", None) or {}).get(umo)
        if since is not None:
            try:
                stale = (self._now() - since).total_seconds() > AGENT_STALE_SECONDS
            except (TypeError, ValueError):
                stale = False
            if stale:
                # 兜底：没有持锁的运行（定时任务等）出错时也收不到 on_agent_done
                logger.warning("[模拟人生] agent 运行计数长时间未释放，视为已结束 umo=%s", umo)
                self._active_agent_counts.pop(umo, None)
                self._agent_active_since.pop(umo, None)
                (getattr(self, "_pending_agent_runs", None) or {}).pop(umo, None)
                return False
        return True

    def _proactive_context_is_current(self, umo: str, generation: int) -> bool:
        return (
            not self._agent_is_active(umo)
            and self._conversation_generation(umo) == generation
        )

    def _chime_is_current(self, umo: str, spoke_before: datetime | None, *, ignore_own: bool = False) -> bool:
        """A chime-in is still worth sending: nobody is being answered there right now and she
        hasn't said anything in the group since she started writing it (``ignore_own`` once
        her own bubbles are going out)."""
        if self._agent_is_active(umo):
            return False
        return ignore_own or self._spoke_in_group_at(umo) == spoke_before

    def _window_is_idle_enough(self, umo: str, now: datetime) -> bool:
        activity_at = self._conversation_activity_at.get(umo)
        if activity_at is None:
            return True
        delivery = self.config.get("delivery_settings", {}) or {}
        minimum = max(0, int(delivery.get("minimum_idle_for_window_minutes", 20)))
        return (now - activity_at).total_seconds() >= minimum * 60

    async def _release_agent_after_history_save(self, umo: str) -> None:
        history_saved = False
        try:
            async with session_lock_manager.acquire_lock(umo):
                history_saved = True
        finally:
            count = self._active_agent_counts.get(umo, 0)
            if count <= 1:
                self._active_agent_counts.pop(umo, None)
                (getattr(self, "_agent_active_since", None) or {}).pop(umo, None)
                if history_saved:
                    self._mark_conversation_activity(umo)
                    self._schedule_idle(umo)
            else:
                self._active_agent_counts[umo] = count - 1
