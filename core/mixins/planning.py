"""Daily plans: the nightly refresh, generating a day, admin schedule requirements, travel commands."""

from __future__ import annotations

import asyncio
import re
import uuid
from datetime import date, datetime, time, timedelta

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent

from .. import absence, affection, auto_backup, chat_digest, calendar_notes, continuity, followups, food, her_ailments, her_circle, life_memory, must_do, on_this_day, our_timeline, owner_gifts, owner_profile, weather_override, weekly_note
from ..models import DailyPlan, ScheduleRequirement
from ..persona import PersonaContext
from ..proactive import session_kind
from ..utils import parse_schedule_date_range, prune_date_keys

MAX_REQUIREMENT_CHARS = 500
SPECIAL_DAY_FROM_HOUR = 9
GIFT_FROM_DAYS_KNOWN = 100
DIGEST_SYSTEM_PROMPT = "你在给自己记备忘，只记事实，简短。"  # '认识第 30 天' gets a message, '认识第 100 天' also a gift
MAX_REQUIREMENTS_PER_DAY = 10
# a day whose schedule could not be generated is tried again later instead of staying empty
# 2026-11-28 补排只到凌晨 4 点就停了，那天到 17:17 才有日程：之后每 3-4 小时再试，直到这一天结束
PLAN_RETRY_MINUTES = (20, 40, 60, 120, 180, 240, 240, 240)
PLAN_RETRY_JOB = "pvd:plan-retry:"
MAX_REQUIREMENT_SPAN_DAYS = 366
MEMORY_CONTINUITY_NOTE = (
    "\n以上是真实发生过的事。新日程可以自然延续（比如接着读买来的书、"
    "再去路过的那家店、继续和主人约好的事），但不要照搬同样的安排。"
)


class PlanningMixin:
    async def _daily_refresh(self) -> None:
        await self._refresh_all(force=True)

    async def _refresh_all(self, *, force: bool) -> None:
        """Settle yesterday, write diaries, (re)plan today and reschedule every enabled session."""
        async with self.refresh_lock:
            now = self._now()
            try:
                food.settle_due(self.data_dir, now)
            except Exception:
                logger.debug("[模拟人生] 冰箱结算失败", exc_info=True)
            try:
                # 每天第一次刷新前给数据拍个快照，保留最近 7 天
                await asyncio.to_thread(auto_backup.take_daily, self.data_dir, now)
            except Exception as exc:
                logger.warning("[模拟人生] 自动备份失败：%s", exc)
            today, yesterday = now.date(), now.date() - timedelta(days=1)
            self.storage.prune_schedule_requirements(today)
            try:
                await asyncio.to_thread(weather_override.install, self.data_dir, today)
            except Exception:
                logger.debug("[模拟人生] 整理手动设定的天气失败", exc_info=True)
            await self._check_long_term_renewals(today)
            by_persona: dict[str, tuple[PersonaContext, list[str]]] = {}
            for umo in self.policy.enabled_sessions():
                persona = await self.personas.resolve(umo)
                by_persona.setdefault(persona.id, (persona, []))[1].append(umo)

            for persona, sessions in by_persona.values():
                await self._record_completed_personal_network_events(persona.id, now)
                await self._process_deliveries(persona, now)
                await self._ensure_world_event(persona, today)
                await self._record_garage_returns(persona, now)
                await self._settle_work_income(persona, yesterday)
                await self._settle_work_income(persona, today, before=now)
                await self._write_daily_diary(persona, yesterday)
                try:
                    before = self.storage.get_plan(yesterday.isoformat(), persona.id)
                    if before is not None and before.has_schedule:
                        her_ailments.note(self.data_dir, persona.id, "\n".join(item.activity for item in before.timeline), yesterday)
                except Exception:
                    logger.debug("[模拟人生] 读取昨天的小毛病失败", exc_info=True)
                for write in (
                    self._write_weekly_diary,
                    self._write_monthly_diary,
                    self._write_yearly_diary,
                    self._record_anniversary,
                ):
                    await write(persona, now)
                # 今天的日程已经被按需生成过（聊天、决策循环、面板）就保留：强制重排会丢掉已用掉的预留要求
                # 和聊天里插进去的安排；只有缺失或失败的才重新生成
                current = self.storage.get_plan(today.isoformat(), persona.id)
                regenerate = force and (current is None or current.status == "failed")
                plan = await self._ensure_plan(persona, today, force=regenerate)
                if plan is not None and plan.status == "failed":
                    self._queue_plan_retry(persona.id, today, 1)
                self._fit_world_event(persona, today, plan)
                if plan is not None and getattr(plan, "has_schedule", False) and her_circle.enabled(self.config):
                    try:
                        her_circle.note_plan(self.data_dir, persona.id, plan)
                    except Exception:
                        logger.debug("[模拟人生] 记录她见了谁失败", exc_info=True)
                for umo in sessions:
                    await self._schedule_session(umo, persona, plan)
                await self._queue_special_days(persona, sessions, now)
                await self._archive_yesterday(persona, now)
                await self._queue_weekly_note(persona, sessions, now)
                await self._queue_absence_check_ins(sessions, now)
                await self._digest_chats(sessions, now)

            history_days = int(
                (self.config.get("schedule_settings", {}) or {}).get("history_days", 14)
            )
            self.storage.plans = prune_date_keys(
                self.storage.plans, history_days, today
            )
            await self.storage.save_plans()
            await self.storage.save_sessions()

    def _queue_plan_retry(self, persona_id: str, target: date, attempt: int) -> None:
        """Try today's schedule again in a while (20 minutes after the first failure, then longer, up to every 4 hours).

        Without this one bad minute at the model's end — a timeout at midnight, a rate limit —
        left her with no schedule, no state and nothing to say for the whole day.
        """
        if attempt > len(PLAN_RETRY_MINUTES):
            logger.warning("[模拟人生] 今天的日程补排了 %s 次都没成功，不再重试 persona=%s", attempt - 1, persona_id)
            return
        run_at = self._now() + timedelta(minutes=PLAN_RETRY_MINUTES[attempt - 1])
        if run_at.date() != target:
            return  # tomorrow's refresh plans the next day anyway
        try:
            self.runtime.add_date_job(
                PLAN_RETRY_JOB + persona_id, run_at, self._retry_failed_plan,
                persona_id, target.isoformat(), attempt, misfire_grace_time=900,
            )
            logger.info("[模拟人生] 今天的日程没排出来，%s 再试一次 persona=%s", run_at.strftime("%H:%M"), persona_id)
        except Exception:
            logger.debug("[模拟人生] 安排日程补排失败", exc_info=True)

    async def _retry_failed_plan(self, persona_id: str, day: str, attempt: int) -> None:
        """Generate the day that failed earlier and put its windows on the scheduler."""
        async with self.refresh_lock:
            now = self._now()
            if now.date().isoformat() != day:
                return
            existing = self.storage.get_plan(day, persona_id)
            sessions, persona = [], None
            for umo in self.policy.enabled_sessions():
                resolved = await self.personas.resolve(umo)
                if resolved.id == persona_id:
                    sessions.append(umo)
                    persona = resolved
            if persona is None:
                return
            if existing is not None and existing.status != "failed":
                # generated meanwhile (a command, the panel, a chat hook): 那条路径不一定排过调度，这里补排上
                for umo in sessions:
                    await self._schedule_session(umo, persona, existing)
                await self.storage.save_sessions()
                return
            plan = await self._ensure_plan(persona, now.date(), force=True)
            if plan.status == "failed":
                self._queue_plan_retry(persona_id, now.date(), attempt + 1)
                return
            logger.info("[模拟人生] 今天的日程补排成功（第 %s 次） persona=%s", attempt, persona_id)
            self._fit_world_event(persona, now.date(), plan)
            if plan.has_schedule and her_circle.enabled(self.config):
                try:
                    her_circle.note_plan(self.data_dir, persona.id, plan)
                except Exception:
                    logger.debug("[模拟人生] 记录她见了谁失败", exc_info=True)
            for umo in sessions:
                await self._schedule_session(umo, persona, plan)
            await self.storage.save_sessions()

    async def _ensure_plan_for_umo(
        self,
        umo: str,
        *,
        force: bool = False,
        extra: str = "",
        preserve_disabled: bool = False,
    ) -> tuple[PersonaContext, DailyPlan]:
        persona = await self.personas.resolve(umo)
        return persona, await self._ensure_plan(
            persona,
            self._now().date(),
            force=force,
            extra=extra,
            preserve_disabled=preserve_disabled,
        )

    async def _ensure_plan(
        self,
        persona: PersonaContext,
        target: date,
        *,
        force: bool = False,
        extra: str = "",
        preserve_disabled: bool = False,
    ) -> DailyPlan:
        """The stored plan for ``target``, generating (and saving) a new one when missing or forced.

        ``preserve_disabled`` keeps the parts whose daily generation is switched off.
        Callers for the same day and persona wait for each other, so a day is generated once
        and nobody gets the generator's "already being generated" failure placeholder.
        """
        day = target.isoformat()
        snapshot = self.storage.get_plan(day, persona.id)
        if snapshot and not force:
            return snapshot
        lock = self._plan_lock(self.storage.plan_key(day, persona.id))
        async with lock:
            existing = self.storage.get_plan(day, persona.id)
            if existing and not force:
                return existing
            if (
                force
                and existing is not None
                and existing is not snapshot
                and existing.status == "ok"
                and not extra.strip()
            ):
                return existing  # 等锁的时候别人刚生成好，不必再生成一遍
            plan = await self._generate_and_store_plan(
                persona, target, existing, extra=extra, preserve_disabled=preserve_disabled
            )
            if not force and plan.status == "failed" and target == self._now().date():
                # 聊天、面板按需生成的那一次没成功：和零点刷新一样排上补排，别让今天一直空着
                self._queue_plan_retry(persona.id, target, 1)
            return plan

    def _plan_lock(self, key: str) -> asyncio.Lock:
        locks = getattr(self, "_plan_locks", None)
        if locks is None:
            locks = {}
            self._plan_locks = locks
        if len(locks) > 64:
            for stale in [name for name, held in locks.items() if name != key and not held.locked()]:
                locks.pop(stale, None)
        return locks.setdefault(key, asyncio.Lock())

    async def _generate_and_store_plan(
        self,
        persona: PersonaContext,
        target: date,
        existing: DailyPlan | None,
        *,
        extra: str,
        preserve_disabled: bool,
    ) -> DailyPlan:
        day = target.isoformat()
        with_schedule, with_outfit = self._daily_generation_flags()
        history, long_term_context, requirements, relationships, newcomer = (
            [],
            "",
            [],
            "",
            "",
        )
        if with_schedule:
            lookback = max(
                0,
                int(
                    (self.config.get("schedule_settings", {}) or {}).get(
                        "reference_history_days", 3
                    )
                ),
            )
            # one read serves both the generator's history and the mood/habit notes
            recent = self.storage.get_recent_plans(
                persona.id, target, max(lookback, continuity.RECENT_DAYS + continuity.EARLIER_DAYS)
            )
            oldest = (target - timedelta(days=lookback)).isoformat()
            history = [plan for plan in recent if plan.date >= oldest] if lookback else []
            if (self.config.get("long_term_settings", {}) or {}).get("enable", True):
                try:
                    long_term_context = self.long_term.format_day_context(
                        persona.id, target, fallback_to_latest=True
                    )
                except Exception:
                    # 一条坏的大时间表不能拖垮整天的日程生成
                    logger.warning("[模拟人生] 读取大时间表失败，今天的日程先不带它 persona=%s", persona.id, exc_info=True)
                    long_term_context = ""
            relationships = await self._personal_network_context(persona.id)
            newcomer = await self._generate_new_character(persona)

        if with_schedule or with_outfit:
            # 预留的要求里也有「那天穿红裙子」：只生成穿搭时同样要带上
            requirements = self.storage.active_schedule_requirements(persona.id, target)
        sections = []
        if extra.strip():
            sections.append("这次额外的要求：\n" + extra.strip())
        # 控制台里定下的「必须安排」单独列出来，生成后还要核对时间线里真的有
        must, wishes = must_do.split(requirements)
        if must and with_schedule:
            sections.append(must_do.prompt_section(must))
        if wishes:
            sections.append(
                "之前预留的要求：\n"
                + "\n".join(f"- {item.requirement}" for item in wishes)
            )
        if newcomer:
            sections.append("今天会遇到的新朋友：\n" + newcomer)
        if with_schedule:
            memory = self._recent_life_memory(persona.id, target)
            if memory:
                sections.append(memory + MEMORY_CONTINUITY_NOTE)
            carried = await self._continuity_context(persona.id, recent, target)
            if carried:
                sections.append(carried)
            calendar = self._calendar_context(target)
            if calendar:
                sections.append(calendar)
            if (self.config.get("delivery_settings", {}) or {}).get("owner_profile_enable", True):
                try:
                    likes = owner_profile.schedule_note(self.data_dir)
                except Exception:
                    logger.debug("[模拟人生] 读取主人喜好失败", exc_info=True)
                    likes = ""
                if likes:
                    sections.append(likes)

        plan = await self.plan_generator.generate(
            target,
            persona,
            extra="\n\n".join(sections),
            history_plans=history,
            long_term_context=long_term_context,
            relationship_context=relationships,
            include_schedule=with_schedule,
            include_outfit=with_outfit,
            base_plan=existing if preserve_disabled else None,
            must=tuple(must) if with_schedule else (),
        )
        if plan.status == "failed" and existing is not None and existing.status == "ok":
            # 「/日程 重写」、换大时间表时重排没成功：原来好好的日程不能被「生成失败」的占位盖掉，
            # 要求也没用上，留着下次再用
            logger.warning("[模拟人生] 重新生成没成功，原来的日程保持不变 persona=%s day=%s", persona.id, day)
            return existing
        key = self.storage.plan_key(day, persona.id)
        before = self.storage.plans.get(key)
        self.storage.plans[key] = plan
        if (with_schedule and plan.has_schedule) or (with_outfit and plan.has_outfit):
            left = must_do.missing(must, plan.timeline) if with_schedule and plan.has_schedule else []
            if left:
                # 最后一次尝试没排进去的必须安排留在单子上（控制台里还看得到），下次重排再用
                logger.info(
                    "[模拟人生] 必须安排的行程没排进 %s 的日程，先留着 persona=%s 缺=%s",
                    day, persona.id, "；".join(item.label for item in left),
                )
            self.storage.consume_schedule_requirements(
                [item.id for item in requirements if must_do.parse(item.requirement) not in left], target
            )
        try:
            await self.storage.save_plans()
        except Exception:
            # Put memory back the way it was so a later retry sees the same state.
            if before is None:
                self.storage.plans.pop(key, None)
            else:
                self.storage.plans[key] = before
            for item in requirements:
                self.storage.schedule_requirements[item.id] = item
            raise
        return plan

    async def _replan_timeline(self, persona: PersonaContext, day: date, *, note: str = "") -> tuple[DailyPlan, list]:
        """日程控制台：把 ``day`` 的时间线按控制台里的天气和必须安排的行程重排一遍。

        穿搭、主题和心情不动（那天还没有日程时才整天生成）。返回 ``(新日程, 这次要求排进去的行程)``；
        排不成时抛 ``RuntimeError``，原日程保持不变。排成后那天的要求算用过了。
        """
        key = self.storage.plan_key(day.isoformat(), persona.id)
        async with self._plan_lock(key):
            current = self.storage.get_plan(day.isoformat(), persona.id)
            requirements = self.storage.active_schedule_requirements(persona.id, day)
            must, wishes = must_do.split(requirements)
            if current is None or current.status != "ok":
                plan = await self._generate_and_store_plan(persona, day, current, extra=note, preserve_disabled=True)
                if plan.status != "ok":
                    raise RuntimeError("the day could not be planned")
            else:
                sections = [note.strip(), must_do.prompt_section(must)]
                if wishes:
                    sections.append("之前预留的要求：\n" + "\n".join(f"- {item.requirement}" for item in wishes))
                plan = await self.plan_generator.rewrite_schedule(
                    current,
                    persona,
                    extra="\n\n".join(section for section in sections if section),
                    long_term_context=self._day_long_term_context(persona.id, day),
                    relationship_context=await self._personal_network_context(persona.id),
                    must=tuple(must),
                )
                if self.storage.get_plan(day.isoformat(), persona.id) is not current:
                    # 模型排的时候日程被聊天、互动或车库改过：新时间线是照旧的排的，不能盖上去
                    raise RuntimeError("the day changed while it was being planned again")
                self.storage.plans[key] = plan
                used = {item.id: item for item in requirements}
                self.storage.consume_schedule_requirements(list(used), day)
                try:
                    await self.storage.save_plans()
                except Exception:
                    self.storage.plans[key] = current
                    self.storage.schedule_requirements.update(used)
                    raise
        await self._reschedule_plan_sessions(persona, plan)
        return plan, must

    def _special_days_today(self, persona_id: str, now: datetime) -> list[str]:
        items = calendar_notes.parse_special_days(
            (self.config.get("calendar_settings", {}) or {}).get("special_days", [])
        )
        names = calendar_notes.special_days_on(items, now.date())
        try:
            info = affection.snapshot(self.data_dir, persona_id, now=now)
            if info.get("is_anniversary"):
                names.append(f"认识第 {int(info.get('days_known') or 1)} 天")
        except Exception:
            logger.debug("[模拟人生] 读取认识天数失败", exc_info=True)
        return names

    async def _queue_special_days(self, persona: PersonaContext, sessions: list[str], now: datetime) -> None:
        """Make today's special days the reason of the first proactive message in each private chat."""
        if not (self.config.get("delivery_settings", {}) or {}).get("follow_up_enable", True):
            return
        names = self._special_days_today(persona.id, now)
        if not names:
            return
        day_start = datetime.combine(now.date(), time(SPECIAL_DAY_FROM_HOUR), tzinfo=now.tzinfo)
        expires = datetime.combine(now.date(), time(23, 0), tzinfo=now.tzinfo)
        private = [umo for umo in sessions if session_kind(umo) != "group"]
        if not private:
            return
        for name in names:
            gift = await self._special_day_gift(persona.id, name, now)
            try:
                await asyncio.to_thread(our_timeline.add, self.data_dir, persona.id, "special", f"一起过了{name}", now)
            except Exception:
                logger.debug("[模拟人生] 记录时间线失败", exc_info=True)
            for umo in private:
                try:
                    await asyncio.to_thread(
                        followups.add,
                        self.data_dir,
                        umo,
                        topic=followups.SPECIAL_DAY,
                        text=name,
                        due=max(day_start, now),
                        expires=expires,
                        now=now,
                        extra={"gift": gift} if gift else None,
                    )
                except Exception as exc:
                    logger.warning("[模拟人生] 记录纪念日提醒失败：%s", exc)

    async def _special_day_gift(self, persona_id: str, name: str, now: datetime) -> dict:
        """A small gift for his birthday or one of their days (not for every 7th-day count)."""
        if not (self.config.get("calendar_settings", {}) or {}).get("prepare_gifts", True):
            return {}
        counted = re.fullmatch(r"认识第 (\d+) 天", name)
        if counted and int(counted.group(1)) < GIFT_FROM_DAYS_KNOWN:
            return {}
        try:
            return await asyncio.to_thread(owner_gifts.prepare, self.data_dir, persona_id, name, now)
        except Exception as exc:
            logger.warning("[模拟人生] 准备礼物失败：%s", exc)
            return {}

    async def _digest_chats(self, sessions: list[str], now: datetime) -> None:
        """Yesterday's private chats in a few lines each (one model call per chat with something new)."""
        if not (self.config.get("delivery_settings", {}) or {}).get("chat_digest_enable", True):
            return

        async def complete(prompt: str, session_id: str) -> str:
            return await self.plan_generator.complete(prompt, DIGEST_SYSTEM_PROMPT, session_id)

        for umo in sessions:
            if session_kind(umo) == "group":
                continue
            try:
                history = await self.message_generator._load_history(umo) or []
                await chat_digest.digest(self.data_dir, umo, history, complete, now.date() - timedelta(days=1))
            except Exception as exc:
                logger.warning("[模拟人生] 整理聊天回顾失败 umo=%s：%s", umo, exc)

    async def _queue_absence_check_ins(self, sessions: list[str], now: datetime) -> None:
        delivery = self.config.get("delivery_settings", {}) or {}
        if not delivery.get("absence_enable", True) or not delivery.get("follow_up_enable", True):
            return
        for umo in sessions:
            if session_kind(umo) == "group":
                continue
            try:
                await absence.queue_check_in(self.data_dir, umo, now)
            except Exception as exc:
                logger.warning("[模拟人生] 排「想你了」失败：%s", exc)

    async def _queue_weekly_note(self, persona: PersonaContext, sessions: list[str], now: datetime) -> None:
        delivery = self.config.get("delivery_settings", {}) or {}
        if not delivery.get("weekly_note_enable", True) or not delivery.get("follow_up_enable", True):
            return
        private = [umo for umo in sessions if session_kind(umo) != "group"]
        if not private:
            return
        try:
            plans = self.storage.get_recent_plans(persona.id, now.date() + timedelta(days=1), 14)
            await weekly_note.queue(self.data_dir, persona.id, private, now, plans)
        except Exception as exc:
            logger.warning("[模拟人生] 排周记失败：%s", exc)

    async def _archive_yesterday(self, persona: PersonaContext, now: datetime) -> None:
        """Keep a line about the last two days for 'this day a year ago' (the diary does not last that long)."""
        for back in (1, 2):
            try:
                await asyncio.to_thread(on_this_day.archive_day, self.data_dir, persona.id, now.date() - timedelta(days=back))
            except Exception as exc:
                logger.warning("[模拟人生] 整理往日回忆失败：%s", exc)

    async def _continuity_context(self, persona_id: str, recent: list[DailyPlan], target: date) -> str:
        try:
            return await asyncio.to_thread(continuity.context, self.data_dir, persona_id, recent, target)
        except Exception:
            logger.debug("[模拟人生] 整理心情和习惯失败", exc_info=True)
            return ""

    def _calendar_context(self, target: date) -> str:
        try:
            return calendar_notes.context(self.config, target)
        except Exception:
            logger.debug("[模拟人生] 整理日历提示失败", exc_info=True)
            return ""

    def _recent_life_memory(self, persona_id: str, target: date) -> str:
        try:
            self._sync_life_memory(persona_id, self._now(), days_back=3)
            return life_memory.recent_context(self.data_dir, persona_id, target)
        except Exception:
            logger.debug("[模拟人生] 读取生活记忆失败", exc_info=True)
            return ""

    async def _add_schedule_requirement(
        self, event: AstrMessageEvent, date_range: str, requirement: str
    ) -> str:
        """Admin command: a wish for future days, used once when those days are first planned."""
        if not event.is_admin():
            return "只有管理员能预留日程要求。"
        today = self._now().date()
        requirement = str(requirement).strip()
        try:
            start, end = parse_schedule_date_range(date_range, today)
            persona = await self._requirement_target(
                event, start, end, today, requirement
            )
        except ValueError as exc:
            return f"没加上：{exc}。"

        item = ScheduleRequirement(
            id=uuid.uuid4().hex[:12],
            persona_id=persona.id,
            start_date=start.isoformat(),
            end_date=end.isoformat(),
            requirement=requirement,
            created_at=self._now().isoformat(),
        )
        self.storage.schedule_requirements[item.id] = item
        try:
            await self.storage.save_plans()
        except Exception as exc:
            self.storage.schedule_requirements.pop(item.id, None)
            logger.warning(
                "[模拟人生] 日程要求保存失败 persona=%s: %s", persona.id, exc
            )
            return "要求没存上，看看日志再试一次。"
        span = (
            item.start_date
            if item.start_date == item.end_date
            else f"{item.start_date}..{item.end_date}"
        )
        return f"记下了，{persona.id} 在 {span} 排日程时会照顾这条要求。"

    async def _requirement_target(
        self,
        event: AstrMessageEvent,
        start: date,
        end: date,
        today: date,
        requirement: str,
    ) -> PersonaContext:
        """Validate a new requirement; returns the persona it is for or raises ``ValueError``."""
        span = (end - start).days + 1
        if start <= today:
            raise ValueError("只能给明天及以后的日子留要求")
        if span > MAX_REQUIREMENT_SPAN_DAYS:
            raise ValueError(f"一次最多覆盖 {MAX_REQUIREMENT_SPAN_DAYS} 天")
        if not requirement:
            raise ValueError("要求是空的")
        if len(requirement) > MAX_REQUIREMENT_CHARS:
            raise ValueError(f"要求太长了，{MAX_REQUIREMENT_CHARS} 字以内")
        persona = await self.personas.resolve(event.unified_msg_origin)
        for day in (start + timedelta(days=offset) for offset in range(span)):
            planned = self.storage.get_plan(day.isoformat(), persona.id)
            if planned and planned.has_schedule:
                raise ValueError(
                    f"{day.isoformat()} 的日程已经排好了，要求来不及用上"
                )
            if (
                len(self.storage.active_schedule_requirements(persona.id, day))
                >= MAX_REQUIREMENTS_PER_DAY
            ):
                raise ValueError(
                    f"{day.isoformat()} 已经攒了 {MAX_REQUIREMENTS_PER_DAY} 条要求，满了"
                )
        return persona

    def _parse_travel_plan_args(
        self, text: str, today: date
    ) -> tuple[str, date | None, int | None]:
        """Split "<destination> [YYYY-MM-DD|MM-DD] [days]" into its parts."""
        tokens = [token for token in str(text or "").split() if token]
        depart: date | None = None
        days: int | None = None
        name_parts: list[str] = []
        for token in tokens:
            parts = token.split("-")
            if (
                depart is None
                and len(parts) in (2, 3)
                and all(part.isdigit() for part in parts)
            ):
                try:
                    depart = parse_schedule_date_range(token, today)[0]
                    continue
                except ValueError:
                    pass
            if days is None and token.isdigit() and 1 <= int(token) <= 30:
                days = int(token)
                continue
            name_parts.append(token)
        name = "".join(name_parts).strip()
        if not name:
            raise ValueError(
                "格式：/日程 旅行 规划 <目的地> [出发日期] [天数]，"
                "例如「/日程 旅行 规划 京都 2026-11-20 5」。"
            )
        return name, depart, days

    async def _handle_travel_command(
        self, event: AstrMessageEvent, action: str, argument: str
    ) -> str:
        persona = await self.personas.resolve(event.unified_msg_origin)
        today = self._now().date()
        settings = self.config.get("travel_settings", {}) or {}
        action = str(action or "").strip()
        argument = str(argument or "").strip()
        if action in {"目的地", "列表", "清单"}:
            return self.travel.destination_list_text()
        if action in {"规划", "安排", "计划"}:
            if not event.is_admin():
                return "无权限：只有管理员可以规划旅行。"
            try:
                name, depart, days = self._parse_travel_plan_args(argument, today)
            except ValueError as exc:
                return str(exc)
            trip, error = self.travel.plan(
                persona.id,
                name,
                depart=depart,
                days=days,
                persona_prompt=persona.prompt,
                today=today,
                settings=settings,
            )
            if trip is None:
                return error
            return (
                f"已为人格 {persona.id} 安排旅行：\n"
                + self.travel.describe(trip, today)
                + "\n\n之后生成日程时会按这趟行程写；想改时间就先取消再重新规划。"
            )
        if action in {"取消", "删除"}:
            if not event.is_admin():
                return "无权限：只有管理员可以取消旅行。"
            trip = self.travel.cancel(persona.id, today)
            if trip is None:
                return "现在没有可以取消的旅行。"
            return f"已取消：{trip.city}（{trip.depart} → {trip.back}）。"
        trip = self.travel.current(persona.id, today) or self.travel.upcoming(
            persona.id, today
        )
        if trip is None:
            return (
                "现在没有安排旅行。\n"
                + self.travel.destination_list_text()
                + "\n\n用法：/日程 旅行 规划 <目的地> [出发日期] [天数]"
            )
        return self.travel.describe(trip, today)
