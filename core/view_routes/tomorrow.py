"""日程控制台: set a day's weather and what that day must contain — today's or tomorrow's.

Tomorrow has no plan yet: what is set here is read when the nightly refresh plans the day, and
once that plan exists the console says so and stops taking changes. Today already has a plan:
its weather changes at once (the plan carries the weather she talks about), and the entries are
worked in when the owner asks for the rest of today to be planned again — one model call.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import date, datetime, timedelta

from astrbot.api import logger

from .. import garage, models, must_do, schedule_edit, view_state, weather_override
from ..mixins.planning import MAX_REQUIREMENTS_PER_DAY
from ..models import ScheduleRequirement, Weather

WEEKDAYS = "一二三四五六日"
MAX_CONDITION_CHARS = 8
ENDPOINTS = frozenset({"tomorrow", "tomorrow/weather", "tomorrow/must/add", "tomorrow/must/remove", "tomorrow/drive"})
STAY_MINUTES = (60, 90, 120, 180, 240)
# plans the rest of today again with a model call: runs without holding the panel's lock
REWRITE_ENDPOINT = "tomorrow/rewrite"
TODAY, TOMORROW = "today", "tomorrow"


def _weather_view(weather: Weather) -> dict:
    return {**weather.to_dict(), "label": weather.label}


class TomorrowRoutes:
    """Mixin for LifeViewAPI; expects ``self.plugin`` and ``self.plans_path``. Runs on the event loop."""

    async def _tomorrow_target(self, params: dict, payload: dict) -> tuple[str, date, datetime, str]:
        now = datetime.now(self.plugin.timezone)
        which = TODAY if str(params.get("day") or payload.get("day") or "") == TODAY else TOMORROW
        day = now.date() if which == TODAY else now.date() + timedelta(days=1)
        persona = str(params.get("persona") or payload.get("persona") or "").strip()
        if not persona:
            persona = await asyncio.to_thread(view_state.active_persona, self.plans_path)
        return which, day, now, persona

    async def _tomorrow(self, endpoint: str, method: str, params: dict, payload: dict) -> dict:
        which, day, now, persona = await self._tomorrow_target(params, payload)
        if not persona:
            return {"ok": False, "error": "还没有角色，先让她排出第一天的日程"}
        if method == "POST":
            if which == TOMORROW and self._tomorrow_planned(day, persona):
                return {"ok": False, "error": f"{day.isoformat()} 的日程已经排好了，现在改来不及用上"}
            if endpoint == "tomorrow/drive":
                return await self._tomorrow_drive(which, day, persona, payload, now)
            if endpoint == "tomorrow/weather":
                error = await self._tomorrow_set_weather(day, payload)
            elif endpoint == "tomorrow/must/add":
                error = await self._tomorrow_add_must(day, persona, payload, now)
            else:
                error = await self._tomorrow_remove(day, persona, payload)
            if error:
                return {"ok": False, "error": error}
        return self._tomorrow_view(which, day, persona)

    def _tomorrow_planned(self, day: date, persona: str) -> bool:
        plan = self.plugin.storage.get_plan(day.isoformat(), persona)
        return bool(plan is not None and plan.has_schedule)

    def _tomorrow_view(self, which: str, day: date, persona: str) -> dict:
        storage = self.plugin.storage
        plan = storage.get_plan(day.isoformat(), persona)
        planned = self._tomorrow_planned(day, persona)
        # today's plan carries the weather she lives in; a day without a plan gets the day's own
        weather = plan.weather if which == TODAY and plan is not None and plan.weather else models.weather_for_date(day)
        simulated = models.simulated_weather_for_date(day)
        entries = []
        for requirement in storage.active_schedule_requirements(persona, day):
            item = must_do.parse(requirement.requirement)
            entries.append({
                "id": requirement.id,
                "must": item is not None,
                "text": item.text if item else requirement.requirement,
                "start": item.start if item else "",
                "end": item.end if item else "",
                # a wish for a range of days is used on each of them: removing it here removes all
                "days": 1 + (date.fromisoformat(requirement.end_date) - date.fromisoformat(requirement.start_date)).days,
            })
        return {
            "ok": True,
            "persona": persona,
            "day": which,
            "date": day.isoformat(),
            "weekday": "周" + WEEKDAYS[day.weekday()],
            "planned": planned,
            # tomorrow's settings are for a day not planned yet; today's can always change
            "locked": planned and which == TOMORROW,
            "can_rewrite": which == TODAY and callable(getattr(self.plugin, "_replan_timeline", None)),
            "weather": {**_weather_view(weather), "set_by_hand": models.weather_set_by_hand(day) is not None},
            "simulated": _weather_view(simulated),
            "presets": [_weather_view(weather_override.preset(day, name)) for name in models.WEATHER_KINDS],
            "entries": entries,
            # a drive is put straight into a day that has its plan: the same trip the garage offers
            "can_drive": which == TODAY and planned,
            "destinations": list(garage.DESTINATIONS),
            "stays": list(STAY_MINUTES),
            "limits": {"entries": MAX_REQUIREMENTS_PER_DAY, "text": must_do.MAX_TEXT, "condition": MAX_CONDITION_CHARS},
        }

    async def _tomorrow_drive(self, which: str, day: date, persona: str, payload: dict, now: datetime) -> dict:
        """POST tomorrow/drive {destination, driver, start, stay}: a drive out, written into today's plan."""
        storage = self.plugin.storage
        plan = storage.get_plan(day.isoformat(), persona)
        if which != TODAY or plan is None or not plan.has_schedule:
            return {"ok": False, "error": "只有今天已经排好的日程能直接排进开车出门"}
        destination = str(payload.get("destination") or "").strip()
        if destination not in garage.DESTINATIONS:
            return {"ok": False, "error": "从列表里选一个目的地"}
        driver = "self" if str(payload.get("driver") or "") == "self" else "master"
        start = str(payload.get("start") or "").strip()
        try:
            leave = now.replace(hour=int(start[:2]), minute=int(start[3:5]), second=0, microsecond=0)
            if len(start) != 5 or start[2] != ":":
                raise ValueError
        except (ValueError, IndexError):
            return {"ok": False, "error": "出发时间写成 14:00 这样"}
        if leave < now.replace(second=0, microsecond=0):
            return {"ok": False, "error": f"{start} 已经过去了，选一个还没到的时间"}
        try:
            stay = int(payload.get("stay") or 120)
        except (TypeError, ValueError):
            stay = 120
        try:
            updated = schedule_edit.insert_drive_outing(plan, leave, destination, driver=driver, stay_minutes=stay)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        key = storage.plan_key(day.isoformat(), persona)
        storage.plans[key] = updated
        try:
            await storage.save_plans()
        except Exception as exc:
            storage.plans[key] = plan
            logger.warning("[模拟人生] 日程控制台：开车出门没存上 persona=%s: %s", persona, exc)
            return {"ok": False, "error": "没存上，稍后再试"}
        try:
            # the proactive windows moved with the timeline: her reminders follow the new day
            reschedule = getattr(self.plugin, "_reschedule_plan_sessions", None)
            if callable(reschedule):
                await reschedule(await self.plugin.personas.resolve_id(persona), updated)
        except Exception:
            logger.warning("[模拟人生] 日程控制台：开车出门排进去了，但主动消息没跟着重排", exc_info=True)
        logger.info("[模拟人生] 日程控制台：%s %s 开车去%s（%s）persona=%s", day.isoformat(), start, destination, driver, persona)
        view = self._tomorrow_view(which, day, persona)
        view["rewritten"] = True
        view["left_out"] = []
        view["timeline"] = [
            {"start": item.start, "end": item.end, "activity": item.activity, "location": item.location}
            for item in updated.timeline
        ]
        return view

    async def _tomorrow_set_weather(self, day: date, payload: dict) -> str:
        """Returns an error message, or ``""`` when the weather was set (or cleared)."""
        data_dir = self.plans_path.parent
        storage = self.plugin.storage
        if payload.get("clear"):
            before = models.weather_set_by_hand(day)
            await asyncio.to_thread(weather_override.clear_day, data_dir, day)
            if before is not None and weather_override.apply_to_plans(storage, day, was=before):
                await storage.save_plans()
            logger.info("[模拟人生] 日程控制台：%s 的天气改回模拟天气", day.isoformat())
            return ""
        condition = str(payload.get("condition") or "").strip()
        if not condition:
            return "选一种天气"
        if len(condition) > MAX_CONDITION_CHARS:
            return f"天气名称 {MAX_CONDITION_CHARS} 个字以内"
        usual = weather_override.preset(day, condition)
        try:
            low = int(payload.get("temperature_low", usual.temperature_low))
            high = int(payload.get("temperature_high", usual.temperature_high))
        except (TypeError, ValueError):
            return "气温要填整数"
        if low > high:
            return "最低气温不能高于最高气温"
        description = str(payload.get("description") or "").strip() or usual.description
        try:
            weather = Weather(condition, low, high, description)
        except ValueError:
            return "气温要在 -30 到 45 度之间，说明 160 字以内"
        await asyncio.to_thread(weather_override.set_day, data_dir, day, weather)
        # a day that already has its plan (today): the plan shows the new weather at once
        if weather_override.apply_to_plans(storage, day):
            await storage.save_plans()
        logger.info("[模拟人生] 日程控制台：%s 的天气设为 %s", day.isoformat(), weather.label)
        return ""

    async def _tomorrow_add_must(self, day: date, persona: str, payload: dict, now: datetime) -> str:
        storage = self.plugin.storage
        try:
            item = must_do.build(payload.get("text"), payload.get("start"), payload.get("end"))
        except ValueError as exc:
            return str(exc)
        if day == now.date() and item.end and must_do.minute_of_day(item.end) <= now.hour * 60 + now.minute:
            return f"{item.start}-{item.end} 已经过去了，选一个还没到的时间"
        if len(storage.active_schedule_requirements(persona, day)) >= MAX_REQUIREMENTS_PER_DAY:
            return f"这一天已经有 {MAX_REQUIREMENTS_PER_DAY} 条了，先删掉几条"
        requirement = ScheduleRequirement(
            id=uuid.uuid4().hex[:12],
            persona_id=persona,
            start_date=day.isoformat(),
            end_date=day.isoformat(),
            requirement=must_do.requirement_text(item),
            created_at=now.isoformat(),
        )
        storage.schedule_requirements[requirement.id] = requirement
        try:
            await storage.save_plans()
        except Exception as exc:
            storage.schedule_requirements.pop(requirement.id, None)
            logger.warning("[模拟人生] 日程控制台：必须安排的行程没存上 persona=%s: %s", persona, exc)
            return "没存上，稍后再试"
        logger.info("[模拟人生] 日程控制台：%s 必须安排 %s persona=%s", day.isoformat(), item.label, persona)
        return ""

    async def _tomorrow_remove(self, day: date, persona: str, payload: dict) -> str:
        storage = self.plugin.storage
        wanted = str(payload.get("id") or "")
        current = {item.id: item for item in storage.active_schedule_requirements(persona, day)}
        removed = current.get(wanted)
        if removed is None:
            return "这条已经不在了"
        storage.schedule_requirements.pop(wanted, None)
        try:
            await storage.save_plans()
        except Exception as exc:
            storage.schedule_requirements[wanted] = removed
            logger.warning("[模拟人生] 日程控制台：删除日程要求失败 persona=%s: %s", persona, exc)
            return "没删掉，稍后再试"
        return ""

    async def _tomorrow_rewrite(self, params: dict, payload: dict) -> dict:
        """POST tomorrow/rewrite: plan the rest of today again with today's weather and entries."""
        _which, day, now, persona_id = await self._tomorrow_target({"day": TODAY, **params}, {**payload, "day": TODAY})
        plugin = self.plugin
        replan = getattr(plugin, "_replan_timeline", None)
        if not persona_id or not callable(replan):
            return {"ok": False, "error": "这里排不了日程，在聊天里用「/日程 重写」"}
        if getattr(self, "_tomorrow_rewriting", False):
            return {"ok": False, "error": "正在重排，等这一次排完"}
        self._tomorrow_rewriting = True
        try:
            persona = await plugin.personas.resolve_id(persona_id)
            before = plugin.storage.get_plan(day.isoformat(), persona.id)
            note = ""
            if before is not None and before.has_schedule:
                note = (
                    f"现在是 {now:%H:%M}，主人改了今天的安排（今天的天气：{models.weather_for_date(day).prompt_text}）："
                    f"{now:%H:%M} 之前已经过去的时段照原日程保留，从现在往后按新的天气和要求重排。"
                )
            plan, wanted = await replan(persona, day, note=note)
            if plan.status != "ok" or not plan.has_schedule:
                return {"ok": False, "error": "这次没排成，原来的日程保持不变；详情看日志"}
            left = must_do.missing(wanted, plan.timeline)
            if left:
                # planning used every entry up; the ones it left out stay on the list for another try
                for item in left:
                    kept = ScheduleRequirement(
                        id=uuid.uuid4().hex[:12], persona_id=persona.id, start_date=day.isoformat(),
                        end_date=day.isoformat(), requirement=must_do.requirement_text(item), created_at=now.isoformat(),
                    )
                    plugin.storage.schedule_requirements[kept.id] = kept
                await plugin.storage.save_plans()
            logger.info("[模拟人生] 日程控制台：已重排 %s 的日程 persona=%s", day.isoformat(), persona.id)
        except Exception as exc:
            logger.warning("[模拟人生] 日程控制台：重排今天的日程失败 persona=%s: %s", persona_id, exc, exc_info=True)
            return {"ok": False, "error": "重排时出错，原来的日程保持不变；详情看日志"}
        finally:
            self._tomorrow_rewriting = False
        view = self._tomorrow_view(TODAY, day, persona.id)
        view["rewritten"] = True
        view["timeline"] = [
            {"start": item.start, "end": item.end, "activity": item.activity, "location": item.location}
            for item in plan.timeline
        ]
        view["left_out"] = [item.label for item in left]
        return view
