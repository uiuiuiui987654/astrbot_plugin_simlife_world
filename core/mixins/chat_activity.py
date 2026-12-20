"""Detecting activities mentioned in chat and writing them into the schedule.

Mixin for SimLifeWorldPlugin; split out of main.py without behaviour changes.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from astrbot.api import logger

from .. import chat_schedule as chat_schedule_events
from .. import kitchen_store
from ..food import FoodSystem
from ..jsonio import synchronized
from ..models import DailyPlan
from ..schedule_edit import insert_activity
from ..utils import (
    timeline_item_at,
)


@dataclass(frozen=True)
class ChatMenuChange:
    updated: dict
    log_entry: dict
    pending_stock_ids: frozenset[str]


class ChatActivityMixin:
    # ------------------------------------------------ 聊天日程自动补写（内部）
    def _chat_schedule_settings(self) -> dict[str, Any]:
        return chat_schedule_events.settings(
            self.config.get("chat_schedule_settings", {}) or {}
        )

    async def _detect_chat_activity(
        self, umo: str, user_text: str, reply_text: str
    ) -> None:
        if not self._schedule_available_for_umo(umo):
            return
        settings = self._chat_schedule_settings()
        if not bool(settings.get("enable", True)):
            return
        async with self._chat_schedule_lock:
            try:
                await self._run_chat_activity_detection(
                    umo, user_text, reply_text, settings
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("[模拟人生] 聊天日程判定失败 umo=%s: %s", umo, exc)

    async def _run_chat_activity_detection(
        self,
        umo: str,
        user_text: str,
        reply_text: str,
        settings: dict[str, Any],
    ) -> None:
        now = self._now()
        date_str = now.date().isoformat()
        persona = await self.personas.resolve(umo)
        plan = self.storage.get_plan(date_str, persona.id)
        if plan is None or not plan.has_schedule:
            return
        current = timeline_item_at(plan, now)
        if (
            bool(settings.get("skip_when_sleeping", True))
            and current is not None
            and current.state == "sleep"
        ):
            return
        state = self.chat_schedule_state.load()
        if not chat_schedule_events.allow_check(state, umo, now, settings):
            return
        chat_schedule_events.mark_checked(state, umo, now)
        food = self.plan_generator.food
        menu = food.latest_menu(now.date(), persona.id)
        history_text = await self._recent_chat_lines(
            umo,
            int(settings.get("history_minutes") or 0),
            int(settings.get("history_messages") or 0),
            900,
        )
        system, prompt = chat_schedule_events.build_detection_prompt(
            persona_prompt=persona.prompt,
            now=now,
            current_activity=str(getattr(current, "activity", "") or ""),
            current_location=str(getattr(current, "location", "") or ""),
            schedule_text=chat_schedule_events.format_schedule_text(plan, now),
            menu_text=chat_schedule_events.format_menu_text(menu),
            history_text=history_text,
            user_text=user_text,
            reply_text=reply_text,
        )
        raw = await self.plan_generator.complete(
            prompt,
            system,
            f"chat_schedule_{self._umo_hash(umo)}_{int(now.timestamp())}",
        )
        decision = chat_schedule_events.parse_detection(
            raw,
            default_minutes=int(settings.get("default_minutes") or 30),
            max_minutes=int(settings.get("max_minutes") or 120),
        )
        schedule_decision = decision.get("schedule") or {}
        food_decision = decision.get("food") or {}
        if not schedule_decision.get("insert") and not food_decision.get("update"):
            self.chat_schedule_state.save(state)
            return
        active_persona = await self.personas.resolve(umo)
        commit_at = self._now()
        if (active_persona.id != persona.id or commit_at.date() != now.date()
                or self.storage.get_plan(date_str, persona.id) is not plan):
            self.chat_schedule_state.save(state)
            logger.info("[模拟人生] 聊天补写期间角色、日期或日程已变更，保留当前状态 umo=%s", umo)
            return
        previous_plan = plan
        plan_changed = False
        menu_change = None
        new_dish = str(food_decision.get("dish") or "").strip()
        if (
            bool(food_decision.get("update"))
            and bool(settings.get("update_menu", True))
            and menu
            and new_dish
        ):
            old_dish, menu_change = self._save_chat_menu_if_current(
                food, plan, commit_at, menu, food_decision, new_dish,
            )
            if menu_change and settings.get("update_plan_text", True):
                plan, plan_changed = chat_schedule_events.replace_dish_in_timeline(plan, old_dish, new_dish)
        schedule_inserted = False
        if bool(schedule_decision.get("insert")) and bool(
            settings.get("insert_activity", True)
        ):
            activity = str(schedule_decision.get("activity") or "").strip()
            minutes = int(
                schedule_decision.get("minutes")
                or settings.get("default_minutes")
                or 30
            )
            location = str(schedule_decision.get("location") or "").strip()
            max_inserts = int(settings.get("max_inserts_per_day") or 0)
            if (
                activity
                and max_inserts > 0
                and (
                    chat_schedule_events.count_schedule_inserts_today(state, date_str)
                    >= max_inserts
                )
            ):
                logger.info(
                    "[模拟人生] 聊天日程：今日插入已达上限 %s，跳过 activity=%s",
                    max_inserts,
                    activity,
                )
            elif activity and chat_schedule_events.recently_inserted(
                state, umo, activity, now
            ):
                logger.info(
                    "[模拟人生] 聊天日程：近期已插入过相近活动，跳过 activity=%s",
                    activity,
                )
            elif activity:
                moment = chat_schedule_events.resolve_start(
                    now, schedule_decision.get("start")
                )
                if chat_schedule_events.schedule_has_similar(
                    plan, activity, moment, minutes
                ):
                    logger.info(
                        "[模拟人生] 聊天日程：当前日程已有相近活动，跳过 activity=%s",
                        activity,
                    )
                else:
                    try:
                        plan = insert_activity(
                            plan,
                            moment,
                            minutes,
                            activity,
                            location or str(getattr(current, "location", "") or ""),
                        )
                    except Exception as exc:
                        logger.warning(
                            "[模拟人生] 聊天日程写入失败 activity=%s: %s",
                            activity,
                            exc,
                        )
                    else:
                        plan_changed = True
                        schedule_inserted = True
        if plan_changed:
            key = self.storage.plan_key(date_str, persona.id)
            self.storage.plans[key] = plan
            try:
                await self.storage.save_plans()
            except Exception:
                if self.storage.plans.get(key) is plan:
                    self.storage.plans[key] = previous_plan
                    if menu_change:
                        try:
                            self._restore_chat_menu(food, key, menu, menu_change)
                        except Exception:
                            logger.warning("[模拟人生] 聊天菜单恢复失败 persona=%s", persona.id, exc_info=True)
                raise
        if schedule_inserted:
            chat_schedule_events.record_insert(state, umo=umo, activity=activity, kind="schedule", now=now)
        self.chat_schedule_state.save(state)
        logger.info(
            "[模拟人生] 聊天日程判定 umo=%s insert=%s food=%s activity=%s "
            "start=%s meal=%s dish=%s reason=%s",
            umo,
            schedule_inserted,
            bool(menu_change),
            str(schedule_decision.get("activity") or "")[:40],
            str(schedule_decision.get("start") or ""),
            str(food_decision.get("meal") or ""),
            new_dish,
            str(schedule_decision.get("reason") or food_decision.get("reason") or "")[
                :60
            ],
        )

    @staticmethod
    @synchronized
    def _save_chat_menu_if_current(
        food: FoodSystem, plan: DailyPlan, now: datetime, menu: dict, decision: dict, dish: str,
    ) -> tuple[str, ChatMenuChange | None]:
        day, persona_id = plan.date, plan.persona_id
        key = f"{day}::{persona_id}"
        state = food.load_state(strict=True)
        if state["menus"].get(key) != menu:
            logger.info("[模拟人生] 聊天补写期间菜单已变更，保留当前菜单 persona=%s", persona_id)
            return "", None
        meal = str(decision.get("meal") or "")
        target = chat_schedule_events.find_menu_meal(menu, meal)
        if target is None:
            return "", None
        food.settle(now)
        if food.meal_has_ended(plan, menu, target["meal"], now):
            return "", None
        state = food.load_state(strict=True)
        old_dish, changed = chat_schedule_events.update_menu_state(
            state, menu_key=key, date_str=day, persona_id=persona_id, now=now,
            meal=meal, dish=dish,
            ingredients=list(decision.get("ingredients") or []), method=str(decision.get("method") or ""),
        )
        if not changed:
            return old_dish, None
        log_entry = state["log"][-1]
        pending_ids = frozenset(
            food.ensure_stock_id(event) for event in state["pending_stock"]
            if event.get("kind") == "consume"
            and str(event.get("at") or "")[:10] == day
            and food.meal_stock_owner(state, event) == (persona_id, log_entry["meal"])
        )
        food.save_state(state)
        return old_dish, ChatMenuChange(state["menus"][key], log_entry, pending_ids)

    @staticmethod
    @synchronized
    def _restore_chat_menu(food: FoodSystem, key: str, before: dict, change: ChatMenuChange) -> None:
        state = food.load_state(strict=True)
        if state["menus"].get(key) != change.updated:
            return
        if change.pending_stock_ids:
            receipts = kitchen_store.load_fridge(food.data_dir).get("stock_receipts", [])
            if not change.pending_stock_ids.isdisjoint(receipts):
                return
        state["menus"][key] = before
        log = state["log"]
        for index in range(len(log) - 1, -1, -1):
            if log[index] == change.log_entry:
                del log[index]
                break
        food.save_state(state)
