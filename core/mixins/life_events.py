"""Money, deliveries, diaries, anniversaries and garage returns.

Mixin for SimLifeWorldPlugin; split out of main.py without behaviour changes.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, time, timedelta

from astrbot.api import logger

from .. import (
    affection,
    books,
    delivery,
    diary,
    diary_voice,
    garage,
    item_effects,
    life_memory,
    money,
    self_care,
    together,
    view_state,
    weekly,
    world_events,
)


# 今日小事的心情一直管到当天晚上：小事在零点就选好了，以前从零点算 12 小时，
# 她 09:40 才起床、12:00 后才坐的公交，心情效果却已经过期了
WORLD_EVENT_MOOD_UNTIL = time(22, 0)
WORLD_EVENT_MIN_TTL = 60


class LifeEventsMixin:
    def _plan_self_care(self, plan, now):
        persona = plan.persona_id
        needs = self._life_needs(plan, now, update_journal=False)
        needs = item_effects.apply(self.data_dir, persona, needs, now)
        return self_care.plan_break(
            plan, now, needs, names=together.names(self.data_dir, persona),
            allow_tea=bool(needs) and 11 <= now.hour < 17
            and self_care.can_order(self.data_dir, persona, plan.date, self.config),
        )

    async def _check_needs(self) -> None:
        """One hourly opportunity per character. Never catch up missed breaks."""
        def paused():
            settings = self.config.get("schedule_settings") or {}
            return (not settings.get("daily_schedule_generation_enable", True)
                    or not settings.get("self_care_enable", True)
                    or self.refresh_lock.locked() or self._interaction_lock.locked()
                    or self._chat_schedule_lock.locked())

        if paused():
            return
        now = self._now().replace(second=0, microsecond=0)
        for key, plan in list(self.storage.plans.items()):
            try:
                if not self_care.free_slot(plan, now) or self._plan_lock(key).locked():
                    continue
                updated = await asyncio.to_thread(self._plan_self_care, plan, now)
                if updated is plan or self._plan_lock(key).locked():
                    continue
                async with self._plan_lock(key):
                    if (paused() or self.storage.plans.get(key) is not plan
                            or self._now().replace(second=0, microsecond=0) != now):
                        continue
                    self.storage.plans[key] = updated
                    try:
                        await self.storage.save_plans()
                    except Exception:
                        if self.storage.plans.get(key) is updated:
                            self.storage.plans[key] = plan
                        raise
                    order = next((p for p in updated.timeline if p.id.startswith("care-order-")
                                  and p.start == now.strftime("%H:%M")), None)
                    if order:
                        await asyncio.to_thread(
                            money.settle_expense_segments, self.data_dir, plan.persona_id,
                            plan.date, {"timeline": [order]}, at=now,
                        )
            except Exception as exc:
                logger.warning("[模拟人生] 按状态安排休息失败 persona=%s: %s", plan.persona_id, exc)

    def _world_event_ttl(self, day) -> tuple[datetime, int]:
        """``(now, minutes)`` for a small event's mood effect: from now until 22:00 that day."""
        now = self._now()
        until = datetime.combine(day, WORLD_EVENT_MOOD_UNTIL, tzinfo=now.tzinfo)
        return now, max(WORLD_EVENT_MIN_TTL, int((until - now).total_seconds() // 60))

    async def _record_garage_returns(self, persona, now) -> None:
        """Auto-returned trips become a diary entry and a little affection."""
        try:
            trips = garage.recent_returns(self.data_dir, persona.id, now=now, hours=36)
        except Exception as exc:
            logger.warning("[模拟人生] 检查回车记录失败: %s", exc)
            return
        for trip in trips:
            try:
                returned_at = str(trip.get("returned_at") or "")[:10]
                destination = trip.get("destination") or "兜风"
                # 自己开车不能写成「她自己开车带她去了…」
                trip_text = (
                    f"主人开车带她去了{destination}"
                    if trip.get("driver") == "master"
                    else f"她自己开车去了{destination}"
                )
                day = returned_at or now.date().isoformat()
                if not diary.has_entry(self.data_dir, persona.id, day, "outing"):
                    diary.add_entry(
                        self.data_dir,
                        persona.id,
                        day,
                        "兜风回来",
                        f"{trip_text}，回来的时候心情很好。",
                        source="outing",
                        now=now,
                    )
                    affection.add(
                        self.data_dir,
                        persona.id,
                        1,
                        "兜风回来",
                        now=now,
                    )
                garage.mark_noted(self.data_dir, persona.id, str(trip.get("id") or ""))
            except Exception as exc:
                logger.warning("[模拟人生] 记录回车失败: %s", exc)

    async def _ensure_world_event(self, persona, day) -> dict | None:
        try:
            event = world_events.get_or_create(
                self.data_dir, persona.id, day.isoformat()
            )
        except Exception as exc:
            logger.warning("[模拟人生] 生成今日小事失败: %s", exc)
            return None
        if event.get("created") and int(event.get("mood") or 0) != 0:
            try:
                now, ttl = self._world_event_ttl(day)
                item_effects.add(
                    self.data_dir,
                    persona.id,
                    {"mood": int(event.get("mood") or 0)},
                    label=f"今天的小事：{event.get('title')}",
                    now=now,
                    ttl_minutes=ttl,
                )
            except Exception:
                logger.debug("[模拟人生] _ensure_world_event 出错，已忽略", exc_info=True)
            logger.info(
                "[模拟人生] 今日小事 persona=%s title=%s mood=%s",
                persona.id,
                event.get("title"),
                event.get("mood"),
            )
        return event

    def _fit_world_event(self, persona, day, plan) -> None:
        """Once the day's schedule exists, make sure its small event could happen on it."""
        if plan is None or not getattr(plan, "has_schedule", False):
            return
        try:
            swapped = world_events.fit_to_plan(self.data_dir, persona.id, day.isoformat(), plan)
        except Exception:
            logger.debug("[模拟人生] 调整今日小事失败", exc_info=True)
            return
        if swapped:
            logger.info("[模拟人生] 今日小事和日程对不上，%s → %s", swapped.get("fitted_from"), swapped.get("title"))
            try:
                mood = int(swapped.get("mood") or 0)
                matched = item_effects.relabel(
                    self.data_dir,
                    persona.id,
                    f"今天的小事：{swapped.get('fitted_from')}",
                    f"今天的小事：{swapped.get('title')}",
                    {"mood": mood},
                )
                # 原来的小事心情是 0 时没有记过效果，换上来的这件要补一条
                if not matched and mood != 0:
                    now, ttl = self._world_event_ttl(day)
                    item_effects.add(
                        self.data_dir,
                        persona.id,
                        {"mood": mood},
                        label=f"今天的小事：{swapped.get('title')}",
                        now=now,
                        ttl_minutes=ttl,
                    )
            except Exception:
                logger.debug("[模拟人生] 更新今日小事的心情效果失败", exc_info=True)

    async def _process_deliveries(self, persona, now=None) -> list[dict]:
        try:
            delivered = await asyncio.to_thread(
                delivery.deliver_due,
                self.data_dir,
                persona.id,
                now or self._now(),
            )
        except Exception as exc:
            logger.warning("[模拟人生] 处理送货失败: %s", exc)
            return []
        if delivered:
            names = "、".join(
                str((order.get("goods") or {}).get("name") or "商品")
                for order in delivered
            )
            logger.info(
                "[模拟人生] 送货到达 persona=%s items=%s",
                persona.id,
                names,
            )
        return delivered

    def _money_settings(self) -> dict:
        return self.config.get("money_settings", {}) or {}

    def _living_settings(self) -> dict:
        return self.config.get("living_cost_settings", {}) or {}

    async def _settle_work_income(self, persona, day, *, before=None) -> None:
        settings = self._money_settings()
        if not bool(settings.get("enable", True)):
            return
        try:
            plan = self.storage.get_plan(day.isoformat(), persona.id)
            if plan is None or not plan.has_schedule:
                return
            result = await asyncio.to_thread(
                money.settle_work_segments,
                self.data_dir,
                persona.id,
                day.isoformat(),
                plan,
                before=before,
                hourly_rate=float(settings.get("hourly_rate", 20)),
                at=self._now(),
            )
            if float(result.get("amount") or 0) > 0:
                logger.info(
                    "[模拟人生] 工作收入结算 persona=%s date=%s minutes=%s amount=%s",
                    persona.id,
                    day.isoformat(),
                    result.get("minutes"),
                    result.get("amount"),
                )
            await self._settle_living_costs(persona, day, plan=plan, before=before)
            await self._maybe_queue_goal_wish(persona)
        except Exception as exc:
            logger.warning(
                "[模拟人生] 工作收入结算失败 persona=%s: %s", persona.id, exc
            )

    async def _settle_living_costs(
        self, persona, day, *, plan=None, before=None
    ) -> None:
        settings = self._living_settings()
        if not bool(settings.get("enable", True)):
            return
        try:
            if plan is None:
                plan = self.storage.get_plan(day.isoformat(), persona.id)
            if plan is None or not plan.has_schedule:
                return
            result = await asyncio.to_thread(
                money.settle_expense_segments,
                self.data_dir,
                persona.id,
                day.isoformat(),
                plan,
                before=before,
                breakfast=float(settings.get("breakfast", 8)),
                lunch=float(settings.get("lunch", 18)),
                dinner=float(settings.get("dinner", 22)),
                transport=float(settings.get("transport", 4)),
                at=self._now(),
            )
            if float(result.get("amount") or 0) > 0:
                logger.info(
                    "[模拟人生] 生活开销结算 persona=%s date=%s amount=%s balance=%s",
                    persona.id,
                    day.isoformat(),
                    result.get("amount"),
                    result.get("balance"),
                )
        except Exception as exc:
            logger.warning(
                "[模拟人生] 生活开销结算失败 persona=%s: %s", persona.id, exc
            )

    async def _write_yearly_diary(self, persona, now) -> None:
        if now.month != 1 or now.day != 1:
            return
        try:
            end_day = now.date() - timedelta(days=1)
            if diary.has_entry(
                self.data_dir,
                persona.id,
                end_day.isoformat(),
                "yearly",
            ):
                return
            report = weekly.build(
                self.data_dir,
                persona.id,
                now=now - timedelta(days=1),
                # 按日历算整年（闰年 366 天）
                days=(end_day - end_day.replace(month=1, day=1)).days + 1,
            )
            diary.add_entry(
                self.data_dir,
                persona.id,
                end_day.isoformat(),
                "这一年",
                weekly.format_report(report)[:1200],
                source="yearly",
                now=now,
            )
            logger.info(
                "[模拟人生] 已生成年记 persona=%s end=%s",
                persona.id,
                end_day.isoformat(),
            )
        except Exception as exc:
            logger.warning("[模拟人生] 生成年记失败: %s", exc)

    async def _write_monthly_diary(self, persona, now) -> None:
        if now.day != 1:
            return
        try:
            end_day = now.date() - timedelta(days=1)
            if diary.has_entry(
                self.data_dir,
                persona.id,
                end_day.isoformat(),
                "monthly",
            ):
                return
            report = weekly.build(
                self.data_dir,
                persona.id,
                now=now - timedelta(days=1),
                # 按日历算上个月的整月（28~31 天）
                days=end_day.day,
            )
            diary.add_entry(
                self.data_dir,
                persona.id,
                end_day.isoformat(),
                "这个月",
                weekly.format_report(report)[:1200],
                source="monthly",
                now=now,
            )
            logger.info(
                "[模拟人生] 已生成月记 persona=%s end=%s",
                persona.id,
                end_day.isoformat(),
            )
        except Exception as exc:
            logger.warning("[模拟人生] 生成月记失败: %s", exc)

    async def _write_weekly_diary(self, persona, now) -> None:
        if now.weekday() != 0:
            return
        try:
            end_day = now.date() - timedelta(days=1)
            if diary.has_entry(
                self.data_dir,
                persona.id,
                end_day.isoformat(),
                "weekly",
            ):
                return
            report = weekly.build(
                self.data_dir,
                persona.id,
                now=now - timedelta(days=1),
                days=7,
            )
            summary = weekly.format_report(report)
            diary.add_entry(
                self.data_dir,
                persona.id,
                end_day.isoformat(),
                "这一周",
                summary[:1200],
                source="weekly",
                now=now,
            )
            logger.info(
                "[模拟人生] 已生成周记 persona=%s end=%s",
                persona.id,
                end_day.isoformat(),
            )
        except Exception as exc:
            logger.warning("[模拟人生] 生成周记失败: %s", exc)

    async def _record_anniversary(self, persona, now) -> None:
        try:
            info = affection.snapshot(self.data_dir, persona.id, now=now)
            if not info.get("is_anniversary"):
                return
            day_text = now.date().isoformat()
            if diary.has_entry(self.data_dir, persona.id, day_text, "anniversary"):
                return
            days = int(info.get("days_known") or 1)
            diary.add_entry(
                self.data_dir,
                persona.id,
                day_text,
                f"认识第 {days} 天",
                (
                    f"今天是我们认识第 {days} 天。"
                    f"当前关系：{info.get('level')}，"
                    f"好感 {info.get('score')} / 1000。"
                ),
                source="anniversary",
                now=now,
            )
            logger.info(
                "[模拟人生] 关系纪念日 persona=%s days=%s",
                persona.id,
                days,
            )
        except Exception as exc:
            logger.warning("[模拟人生] 记录关系纪念日失败: %s", exc)

    @staticmethod
    def _diary_weather_text(plan) -> str:
        """Render plan.weather as readable text instead of a dataclass repr."""
        weather = getattr(plan, "weather", None)
        if weather is None:
            return "未知"
        if isinstance(weather, dict):
            condition = str(weather.get("condition") or "").strip()
            description = str(weather.get("description") or "").strip()
            try:
                low = int(weather.get("temperature_low"))
                high = int(weather.get("temperature_high"))
                label = f"{condition} {low}~{high}°C".strip()
            except (TypeError, ValueError):
                label = condition
            if description:
                return (label + "，" + description).strip("，")
            return label or "未知"
        label = str(getattr(weather, "label", "") or "").strip()
        description = str(getattr(weather, "description", "") or "").strip()
        if label:
            return (label + "，" + description).strip("，") if description else label
        if description:
            return description
        return str(weather)

    async def _write_daily_diary(self, persona, day) -> None:
        """Create a small factual diary entry for a finished day."""
        try:
            if diary.has_entry(self.data_dir, persona.id, day.isoformat(), "auto"):
                return
            plan = self.storage.get_plan(day.isoformat(), persona.id)
            if plan is None or not plan.has_schedule:
                return
            snapshot = money.snapshot(self.data_dir, persona.id, limit=60)
            day_text = day.isoformat()
            day_transactions = [
                item
                for item in snapshot.get("transactions") or []
                if str(item.get("at") or "")[:10] == day_text
            ]
            income = sum(
                float(item.get("amount") or 0)
                for item in day_transactions
                if float(item.get("amount") or 0) > 0
            )
            expense = sum(
                -float(item.get("amount") or 0)
                for item in day_transactions
                if float(item.get("amount") or 0) < 0
            )
            work_minutes = money.work_minutes(plan)
            books_read = []
            purchases = []
            # snapshot() 只带最近 10 件物品，书早就买了的话会掉出去；这里要完整列表
            possessions = money.possessions(self.data_dir, persona.id)
            owned_books = [
                book
                for item in possessions
                for book in [books.find_book(str(item.get("book_id") or item.get("name") or ""))]
                if book is not None
            ]
            try:
                read = books.advance_from_schedule(self.data_dir, persona.id, plan, owned_books)
                if read:
                    logger.info("[模拟人生] 按日程读书 《%s》 %s → %s 章", read["title"], read["from"], read["to"])
                    # 只写这一天真读了的书：以前把她有的每本书都列上，一本 11-18 就读完的书在之后 28 篇日记里都写着「读完」
                    books_read.append(
                        f"《{read['title']}》读完了" if read.get("finished") else f"《{read['title']}》读到第 {read['to']} 章"
                    )
            except Exception:
                logger.debug("[模拟人生] 按日程推进读书失败", exc_info=True)
            for item in possessions:
                if str(item.get("at") or "")[:10] == day_text:
                    purchases.append(str(item.get("name") or ""))
            lines = [
                f"主题：{getattr(plan, 'theme', '日常')}，"
                f"天气：{self._diary_weather_text(plan)}。",
            ]
            world_event = world_events.recent(self.data_dir, persona.id, day_text)
            if world_event:
                lines.append(f"今天的小事：{world_event.get('summary')}")
            if work_minutes:
                lines.append(f"工作 {work_minutes} 分钟。")
            if income or expense:
                lines.append(
                    f"收支：收入 {money.format_money(income)} 元，"
                    f"支出 {money.format_money(expense)} 元，"
                    f"余额 {money.format_money(snapshot.get('balance') or 0)} 元。"
                )
            if books_read:
                lines.append("书：" + "、".join(books_read[-4:]) + "。")
            if purchases:
                lines.append("新东西：" + "、".join(purchases[:5]) + "。")
            goal = snapshot.get("goal")
            if goal:
                lines.append(
                    f"存款目标：{goal.get('name')} "
                    f"{money.format_money(goal.get('progress') or 0)}/"
                    f"{money.format_money(goal.get('target') or 0)} 元。"
                )
            diary.add_entry(
                self.data_dir,
                persona.id,
                day_text,
                f"{day.month} 月 {day.day} 日",
                await self._diary_in_her_words(persona, day, plan, lines, world_event),
                source="auto",
                now=self._now(),
            )
            logger.info(
                "[模拟人生] 已生成日记 persona=%s date=%s",
                persona.id,
                day_text,
            )
        except Exception as exc:
            logger.warning("[模拟人生] 生成日记失败 persona=%s: %s", persona.id, exc)

    async def _diary_in_her_words(self, persona, day, plan, facts: list[str], world_event) -> str:
        """Her few sentences about the day above the facts; just the facts when that's off or fails."""
        factual = "\n".join(facts)
        if not (self.config.get("delivery_settings", {}) or {}).get("diary_voice_enable", True):
            return factual
        generator = getattr(self, "plan_generator", None)
        if generator is None or not callable(getattr(generator, "complete", None)):
            return factual
        try:
            # 带上时间：「主人在床那儿睡觉」是 01:07 的事，不带时间会被写成傍晚
            memories = [
                f"{item.get('time')} {item.get('text')}" if item.get("time") else str(item.get("text") or "")
                for item in life_memory.sync_day(self.data_dir, persona.id, day, plan)
                if item.get("text") and item.get("kind") != "meal"
            ]
            meals = [str(item.get("text") or "") for item in life_memory.day_items(self.data_dir, persona.id, day) if item.get("kind") == "meal"]
            his_names = together.names(self.data_dir, persona.id)
            earlier = [
                str(entry.get("summary") or "")
                for entry in diary.list_entries(self.data_dir, persona.id, limit=10)
                if str(entry.get("source") or "") == "auto" and str(entry.get("date") or "") < day.isoformat()
            ]
            prompt = diary_voice.prompt(
                persona.prompt,
                day,
                plan,
                memories + meals[:2],
                str((world_event or {}).get("summary") or ""),
                self._diary_weather_text(plan),
                recent=earlier,
                names=his_names,
            )
            text = diary_voice.clean(
                await generator.complete(prompt, diary_voice.SYSTEM_PROMPT, f"{diary_voice.SESSION_PREFIX}{persona.id}_{day.isoformat()}")
            )
            if text and diary_voice.closing_tic(earlier, his_names):
                text = diary_voice.drop_closing(text, his_names)
        except Exception as exc:
            logger.info("[模拟人生] 日记没能用她的口吻写，先记事实：%s", exc)
            return factual
        if not text:
            return factual
        kept = [line for line in facts[1:] if not line.startswith("今天的小事")]
        return text + ("\n\n" + "\n".join(kept) if kept else "")

    async def _maybe_queue_goal_wish(self, persona) -> None:
        """When a savings goal is reached, queue a wish request for the master."""
        try:
            result = await asyncio.to_thread(
                view_state.queue_goal_wish,
                self.data_dir / "plans.json",
                persona.id,
                now=self._now(),
                automatic=True,
            )
            if not result.get("queued"):
                return
            logger.info(
                "[模拟人生] 已生成愿望请求 persona=%s goal=%s",
                persona.id,
                result["name"],
            )
        except Exception as exc:
            logger.warning("[模拟人生] 生成愿望请求失败: %s", exc)

    def _wallet_text(self, persona_id: str, limit: int = 3) -> str:
        settings = self._money_settings()
        currency = str(settings.get("currency") or "元")
        snapshot = money.snapshot(self.data_dir, persona_id, limit=limit)
        balance_value = float(snapshot["balance"])
        if balance_value < 0:
            lines = [
                f"钱包余额：欠款 {money.format_money(abs(balance_value))} {currency}"
            ]
        else:
            lines = [f"钱包余额：{money.format_money(balance_value)} {currency}"]
        goal = snapshot.get("goal")
        if goal:
            state_text = (
                "，已实现。"
                if goal.get("fulfilled")
                else (
                    "，已达成，可以向主人提愿望。"
                    if goal.get("achieved")
                    else f"，还差 {money.format_money(goal['remaining'])} {currency}。"
                )
            )
            wish = str(goal.get("wish") or "").strip()
            lines.append(
                f"存款目标：{goal['name']} "
                f"{money.format_money(goal['progress'])}/"
                f"{money.format_money(goal['target'])} {currency}"
                + state_text
                + (f" 愿望：{wish}" if wish else "")
            )
        possessions = snapshot.get("possessions") or []
        if possessions:
            lines.append(
                "已有物品："
                + "、".join(str(item.get("name") or "") for item in possessions[-8:])
            )
        transactions = snapshot.get("transactions") or []
        for item in transactions:
            amount = float(item.get("amount") or 0)
            sign = "+" if amount >= 0 else ""
            lines.append(
                f"{sign}{money.format_money(amount)} {currency} · "
                f"{item.get('reason') or ''}"
            )
        if not transactions:
            lines.append("还没有收支记录。")
        return "\n".join(lines)
