"""The long-term timeline ("大时间表"): semesters, projects and other multi-week stages.

A stage carries weekly fixed events, one-off special dates, special periods with
extra constraints and milestones. Stages are generated as a draft, approved by an
admin, then expanded day by day to steer the daily schedule.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

from astrbot.api import logger

from .holiday_calendar import ChinaHolidayCalendar
from .models import minute_of_day
from .storage import JsonRepository

STAGE_KINDS = {"academic", "project", "custom"}
DRAFT_MODES = {"append", "replace_all"}
SCHEMA_VERSION = 1
UPCOMING_HOLIDAY_DAYS = 7


# ---------------------------------------------------------------------------- validation


def normalize_priority(value: object) -> int:
    if isinstance(value, bool):
        raise ValueError("priority is a whole number 0-100 (true/false is not accepted)")
    if isinstance(value, str):
        try:
            value = int(value.strip())
        except ValueError as exc:
            raise ValueError("priority should be a whole number from 0 to 100") from exc
    if not isinstance(value, int):
        raise ValueError("priority should be a whole number from 0 to 100")
    if not 0 <= value <= 100:
        raise ValueError("priority is outside 0-100")
    return value


def _text(raw: dict, key: str, default: str = "") -> str:
    return str(raw.get(key, default)).strip()


def _strings(values: object) -> list[str]:
    if not isinstance(values, list):
        return []
    return [str(item).strip() for item in values if str(item).strip()]


def _items(values: object) -> list:
    return values if isinstance(values, list) else []


def _day(raw: dict, key: str) -> date:
    return date.fromisoformat(str(raw.get(key, "")))


def _days_of(stage: dict, start_key: str = "start_date", end_key: str = "end_date") -> tuple[date, date]:
    return date.fromisoformat(stage[start_key]), date.fromisoformat(stage[end_key])


def _fixed_event(raw: dict[str, Any]) -> dict[str, Any]:
    raw = dict(raw)
    event = {
        **raw,
        "title": _text(raw, "title"),
        "start": _text(raw, "start"),
        "end": _text(raw, "end"),
        "location": _text(raw, "location"),
        "participants": _strings(raw.get("participants", [])),
    }
    if not event["title"]:
        raise ValueError("固定事件缺少 title")
    try:
        begins, ends = minute_of_day(event["start"]), minute_of_day(event["end"])
    except ValueError as exc:
        raise ValueError(f"event {event['title']!r}: start and end both need an HH:MM time") from exc
    if begins >= ends:
        raise ValueError(f"「{event['title']}」的结束时间要晚于开始时间")
    event["required"] = bool(raw.get("required", True))
    return event


def _weekly_rule(raw: dict[str, Any]) -> dict[str, Any]:
    event = _fixed_event(raw)
    weekdays = sorted({int(day) for day in raw.get("weekdays", [])})
    if not weekdays or not all(1 <= day <= 7 for day in weekdays):
        raise ValueError(f"「{event['title']}」的 weekdays 要是 1-7 的整数")
    return {**event, "weekdays": weekdays}


def _special_date(raw: dict[str, Any], start: date, end: date) -> dict[str, Any]:
    event = _fixed_event(raw)
    on = _day(raw, "date")
    if not start <= on <= end:
        raise ValueError(f"特殊日期 {on} 不在这个阶段里")
    return {**event, "date": on.isoformat()}


def _special_period(raw: dict[str, Any], start: date, end: date) -> dict[str, Any]:
    first, last = _day(raw, "start_date"), _day(raw, "end_date")
    if not start <= first <= last <= end:
        raise ValueError("特殊时期的起止日期不对（要在阶段范围内，且开始不晚于结束）")
    return {
        "name": _text(raw, "name", "特殊时期"),
        "start_date": first.isoformat(),
        "end_date": last.isoformat(),
        "constraints": _strings(raw.get("constraints", [])),
    }


def _milestone(raw: dict[str, Any], start: date, end: date) -> dict[str, Any]:
    on = _day(raw, "date")
    if not start <= on <= end:
        raise ValueError(f"里程碑 {on} 不在这个阶段里")
    title = _text(raw, "title")
    if not title:
        raise ValueError("里程碑缺少 title")
    return {"date": on.isoformat(), "title": title, "lead_days": max(0, int(raw.get("lead_days", 0)))}


def validate_stage(value: dict[str, Any], persona_id: str, *, stage_id: str | None = None) -> dict[str, Any]:
    """Normalised copy of one stage; raises ``ValueError`` describing the first problem."""
    value = dict(value)
    stage = {
        **value,
        "id": str(stage_id or value.get("id", "")).strip(),
        "persona_id": persona_id,
        "name": _text(value, "name"),
        "kind": _text(value, "kind", "custom"),
        "summary": _text(value, "summary"),
    }
    if not stage["id"] or not stage["name"]:
        raise ValueError("每个阶段都要有 id 和 name")
    if stage["kind"] not in STAGE_KINDS:
        raise ValueError("kind 只能填 academic、project、custom 之一")
    start, end = _day(value, "start_date"), _day(value, "end_date")
    if start > end:
        raise ValueError("start_date 在 end_date 之后了")
    stage["start_date"], stage["end_date"] = start.isoformat(), end.isoformat()
    stage["priority"] = normalize_priority(value.get("priority", 0))
    stage["constraints"] = _strings(value.get("constraints", []))
    stage["weekly_rules"] = [_weekly_rule(raw) for raw in _items(value.get("weekly_rules", []))]
    stage["special_dates"] = [_special_date(raw, start, end) for raw in _items(value.get("special_dates", []))]
    stage["special_periods"] = [_special_period(raw, start, end) for raw in _items(value.get("special_periods", []))]
    stage["milestones"] = [_milestone(raw, start, end) for raw in _items(value.get("milestones", []))]
    _check_no_clashes(stage)
    return stage


def _check_no_clashes(stage: dict[str, Any]) -> None:
    """同一天的必做固定事件不能撞时间（某天的特殊日期盖过每周固定事件是允许的）。"""
    rules = [rule for rule in stage["weekly_rules"] if rule.get("required", True)]
    for index, one in enumerate(rules):
        for other in rules[index + 1 :]:
            shared = sorted(set(one["weekdays"]) & set(other["weekdays"]))
            if shared and _clash(one, other):
                raise ValueError(
                    f"固定事件时间撞了：每周的「{one['title']}」和「{other['title']}」"
                    f"在周{WEEKDAY_NAMES[shared[0] - 1]}时间重叠"
                )
    dated = [event for event in stage["special_dates"] if event.get("required", True)]
    for index, one in enumerate(dated):
        for other in dated[index + 1 :]:
            if one["date"] == other["date"] and _clash(one, other):
                raise ValueError(f"固定事件时间撞了：{one['date']} 的「{one['title']}」和「{other['title']}」时间重叠")


def validate_stage_bundle(value: dict[str, Any], persona_id: str, *, required_start: date | None = None) -> list[dict[str, Any]]:
    """A generated batch: non-empty, unique ids, back to back with no gaps or overlaps."""
    raw_stages = value.get("stages") if isinstance(value, dict) else None
    if not isinstance(raw_stages, list) or not raw_stages:
        raise ValueError("需要一个非空的 stages 列表")
    stages = sorted(
        (validate_stage(raw, persona_id) for raw in raw_stages),
        key=lambda stage: (stage["start_date"], stage["end_date"], stage["id"]),
    )
    if len({stage["id"] for stage in stages}) != len(stages):
        raise ValueError("阶段 id 有重复")
    if required_start and date.fromisoformat(stages[0]["start_date"]) != required_start:
        raise ValueError(f"第一个阶段应该从 {required_start.isoformat()} 开始")
    for earlier, later in zip(stages, stages[1:]):
        if date.fromisoformat(later["start_date"]) != date.fromisoformat(earlier["end_date"]) + timedelta(days=1):
            raise ValueError("这一批阶段要一个接一个：前一个结束的第二天就是下一个开始，不能重叠也不能空出日子")
    return stages


WEEKDAY_NAMES = "一二三四五六日"


def _clash(one: dict[str, Any], other: dict[str, Any]) -> bool:
    return minute_of_day(one["start"]) < minute_of_day(other["end"]) and minute_of_day(other["start"]) < minute_of_day(one["end"])


# ---------------------------------------------------------------------------- store


class LongTermTimelineStore:
    def __init__(self, data_dir: Path):
        self.repo = JsonRepository(data_dir / "long_term_timelines.json", {"schema_version": SCHEMA_VERSION, "stages": []})
        self.holidays = ChinaHolidayCalendar()
        self.stages: list[dict[str, Any]] = []
        self.drafts: dict[str, dict[str, Any]] = {}
        self.notification_targets: dict[str, str] = {}

    # ---- persistence

    async def load(self) -> None:
        data = await self.repo.load()
        self.stages = [dict(stage) for stage in data.get("stages", []) if isinstance(stage, dict)]
        self.drafts = {str(pid): dict(draft) for pid, draft in data.get("drafts", {}).items() if isinstance(draft, dict)}
        self.notification_targets = {
            str(pid): str(umo) for pid, umo in data.get("notification_targets", {}).items() if str(umo).strip()
        }

    async def save(self) -> None:
        await self.repo.save(
            {
                "schema_version": SCHEMA_VERSION,
                "stages": self.stages,
                "drafts": self.drafts,
                "notification_targets": self.notification_targets,
            }
        )

    # ---- drafts

    async def set_draft(
        self,
        persona_id: str,
        stages: list[dict[str, Any]],
        *,
        source: str,
        admin_umo: str,
        created_at: str,
        requirements: str = "",
        mode: str = "append",
    ) -> dict[str, Any]:
        if mode not in DRAFT_MODES:
            raise ValueError("草稿的 mode 只能是 append 或 replace_all")
        if mode == "append":
            stages = self._unique_ids(persona_id, stages)  # 草稿里就显示最终的 id
        self.drafts[persona_id] = dict(
            persona_id=persona_id,
            stages=stages,
            source=source,
            admin_umo=admin_umo,
            created_at=created_at,
            requirements=requirements,
            mode=mode,
        )
        await self.save()
        return dict(self.drafts[persona_id])

    def get_draft(self, persona_id: str) -> dict[str, Any] | None:
        draft = self.drafts.get(persona_id)
        return dict(draft) if draft else None

    async def reject_draft(self, persona_id: str) -> bool:
        if self.drafts.pop(persona_id, None) is None:
            return False
        await self.save()
        return True

    async def approve_draft(self, persona_id: str, admin_umo: str) -> list[dict[str, Any]]:
        """Adopt the pending draft: ``replace_all`` drops the persona's old stages, append only adds.

        Append drafts are written by the model, which never sees the stored ids, so an id it
        happens to reuse (stage_1…) is renamed instead of deleting the stage that already has it.
        """
        draft = self.drafts.get(persona_id)
        if not draft:
            raise ValueError("没有待批准的草稿")
        replace_all = draft.get("mode") == "replace_all"
        approved = [dict(stage) for stage in draft["stages"]]
        if not replace_all:
            approved = self._unique_ids(persona_id, approved)
        self.stages = [
            stage for stage in self.stages if stage.get("persona_id") != persona_id or not replace_all
        ] + approved
        del self.drafts[persona_id]
        self.notification_targets[persona_id] = admin_umo
        await self.save()
        return approved

    async def add_auto_renewal(self, persona_id: str, stages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Append renewed stages (ids that are already taken get renamed); returns what was stored."""
        added = self._unique_ids(persona_id, stages)
        self.stages += added
        await self.save()
        return [dict(stage) for stage in added]

    def _unique_ids(self, persona_id: str, stages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Copies of ``stages`` whose ids clash with none of the persona's stored ones (nor each other)."""
        taken = {str(stage.get("id")) for stage in self._own(persona_id)}
        result = []
        for stage in stages:
            stage = dict(stage)
            base = str(stage.get("id") or "stage")
            candidate = base
            if candidate in taken:
                candidate = f"{base}-{stage.get('start_date')}" if stage.get("start_date") else f"{base}-2"
                extra = 2
                while candidate in taken:
                    candidate = f"{base}-{extra}"
                    extra += 1
                logger.info("[模拟人生] 大时间表阶段 id %s 已被占用，改记为 %s", base, candidate)
            stage["id"] = candidate
            taken.add(candidate)
            result.append(stage)
        return result

    def notification_target(self, persona_id: str) -> str | None:
        return self.notification_targets.get(persona_id)

    # ---- queries

    def _own(self, persona_id: str) -> list[dict[str, Any]]:
        return [stage for stage in self.stages if stage.get("persona_id") == persona_id]

    def list_for_persona(self, persona_id: str) -> list[dict[str, Any]]:
        return sorted(
            (dict(stage) for stage in self._own(persona_id)),
            key=lambda stage: (stage["start_date"], -int(stage.get("priority", 0)), stage["id"]),
        )

    def latest_stage(self, persona_id: str) -> dict[str, Any] | None:
        stages = self.list_for_persona(persona_id)
        return dict(max(stages, key=lambda stage: (stage["end_date"], stage["priority"]))) if stages else None

    def last_finished_stage(self, persona_id: str, target: date) -> dict[str, Any] | None:
        """The most recent stage whose end_date is before ``target``."""
        finished = [
            stage for stage in self.list_for_persona(persona_id)
            if date.fromisoformat(stage["end_date"]) < target
        ]
        return max(finished, key=lambda stage: (stage["end_date"], stage["priority"])) if finished else None

    def next_stage(self, persona_id: str, target: date) -> dict[str, Any] | None:
        """The first stage that starts after ``target``."""
        upcoming = [
            stage for stage in self.list_for_persona(persona_id)
            if date.fromisoformat(stage["start_date"]) > target
        ]
        return min(upcoming, key=lambda stage: (stage["start_date"], stage["end_date"])) if upcoming else None

    def has_stage_starting_after(self, persona_id: str, target: date) -> bool:
        return any(date.fromisoformat(stage["start_date"]) > target for stage in self._own(persona_id))

    def find(self, persona_id: str, stage_id: str) -> dict[str, Any] | None:
        return next((dict(stage) for stage in self._own(persona_id) if stage.get("id") == stage_id), None)

    def active_stage(self, persona_id: str, target: date) -> dict[str, Any] | None:
        """The stage covering ``target``: highest priority, then the shortest, then the oldest."""
        covering = []
        for position, stage in enumerate(self.stages):
            if stage.get("persona_id") != persona_id:
                continue
            start, end = _days_of(stage)
            if start <= target <= end:
                covering.append((-int(stage.get("priority", 0)), (end - start).days, position, stage))
        return dict(min(covering, key=lambda entry: entry[:3])[3]) if covering else None

    def resolve_stage(
        self, persona_id: str, target: date, query: str = ""
    ) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        """``(stage, [])`` when one stage is meant, ``(None, candidates)`` when ambiguous or unknown."""
        stages = self.list_for_persona(persona_id)
        wanted = query.strip().strip("\"'").casefold()
        if not wanted:
            return self._default_stage(persona_id, target, stages), []

        def field(stage: dict, key: str) -> str:
            return str(stage.get(key, "")).casefold()

        by_id = [stage for stage in stages if field(stage, "id") == wanted]
        if by_id:
            return by_id[0], []
        by_name = [stage for stage in stages if field(stage, "name") == wanted]
        if by_name:
            return (by_name[0], []) if len(by_name) == 1 else (None, by_name)
        partial = [stage for stage in stages if wanted in field(stage, "id") or wanted in field(stage, "name")]
        return (partial[0], []) if len(partial) == 1 else (None, partial)

    def _default_stage(self, persona_id: str, target: date, stages: list[dict[str, Any]]) -> dict[str, Any] | None:
        """Current stage, else the next one, else the most recent past one."""
        current = self.active_stage(persona_id, target)
        if current:
            return current
        upcoming = [stage for stage in stages if date.fromisoformat(stage["start_date"]) > target]
        if upcoming:
            return min(upcoming, key=lambda stage: (stage["start_date"], stage["end_date"]))
        finished = [stage for stage in stages if date.fromisoformat(stage["end_date"]) < target]
        return max(finished, key=lambda stage: (stage["end_date"], stage["start_date"])) if finished else None

    # ---- one day

    def expand_day(self, persona_id: str, target: date) -> dict[str, Any] | None:
        """What the active stage means for ``target``: fixed events, periods, constraints, milestones."""
        stage = self.active_stage(persona_id, target)
        if not stage:
            return None
        special = [
            dict(event)
            for event in stage.get("special_dates", [])
            if event.get("date") == target.isoformat() and event.get("required", True)
        ]
        weekly = [
            dict(rule)
            for rule in stage.get("weekly_rules", [])
            if target.isoweekday() in rule.get("weekdays", []) and rule.get("required", True)
        ]
        # A one-off event on this date overrides any weekly event it overlaps.
        weekly = [rule for rule in weekly if not any(_clash(rule, event) for event in special)]
        events: list[dict[str, Any]] = []
        for event in sorted(weekly + special, key=lambda event: event["start"]):
            clashing = next((kept for kept in events if _clash(event, kept)), None)
            if clashing is not None:
                # 早先存下的阶段可能没查过重叠：留先开始的那个，不让整天的日程生成跟着失败
                logger.warning(
                    "[模拟人生] 固定事件时间撞了：「%s」和「%s」，%s 先只保留前者",
                    clashing["title"], event["title"], target.isoformat(),
                )
                continue
            events.append(event)

        periods = [dict(period) for period in stage.get("special_periods", []) if _days_of(period)[0] <= target <= _days_of(period)[1]]
        constraints = list(stage.get("constraints", []))
        for period in periods:
            constraints += period.get("constraints", [])
        milestones = [
            dict(milestone)
            for milestone in stage.get("milestones", [])
            if date.fromisoformat(milestone["date"]) - timedelta(days=int(milestone.get("lead_days", 0)))
            <= target
            <= date.fromisoformat(milestone["date"])
        ]
        return {
            "stage": stage,
            "fixed_events": events,
            "active_periods": periods,
            "constraints": list(dict.fromkeys(constraints)),
            "milestones": milestones,
            "holidays": self.holidays.on(target),
        }

    def with_holidays(self, stage: dict[str, Any]) -> dict[str, Any]:
        return {**stage, "holidays": self.holidays.between(*_days_of(stage))}

    def format_day_context(self, persona_id: str, target: date, *, fallback_to_latest: bool = False) -> str:
        """Prompt block for daily planning."""
        day = self.expand_day(persona_id, target)
        if not day:
            if fallback_to_latest:
                # 结束日最大的阶段可能还没开始：只把真正结束了的当「已结束」，还没开始的单独说
                finished = self.last_finished_stage(persona_id, target)
                upcoming = self.next_stage(persona_id, target)
                if finished or upcoming:
                    return self._ended_context(finished, upcoming)
            return "长期安排：今天不在任何阶段里。"
        stage = day["stage"]
        upcoming = self.holidays.upcoming(target, UPCOMING_HOLIDAY_DAYS)

        def bullets(lines: list[str]) -> list[str]:
            return lines or ["- 无"]

        return "\n".join(
            [
                "<long_term_timeline>",
                f"阶段：{stage['name']}（{stage['kind']}，{stage['start_date']} 至 {stage['end_date']}）",
                f"说明：{stage.get('summary') or '无'}",
                f"今日节日：{'、'.join(item['name'] for item in day['holidays']) or '无'}",
                "接下来一周的节日：" + ("；".join(f"{item['date']} {item['name']}" for item in upcoming) or "无"),
                "今天固定要做的事：",
                *bullets(
                    [
                        f"- {event['start']}-{event['end']} {event['title']}"
                        + (f" @ {event['location']}" if event.get("location") else "")
                        for event in day["fixed_events"]
                    ]
                ),
                "阶段约束：" + ("；".join(day["constraints"]) if day["constraints"] else "无"),
                "临近里程碑：",
                *bullets([f"- {item['date']} {item['title']}" for item in day["milestones"]]),
                "排今天的日程时，上面的固定事件一个都不能少，其余时间结合阶段约束和临近的里程碑来安排。",
                "</long_term_timeline>",
            ]
        )

    @staticmethod
    def _ended_context(latest: dict[str, Any] | None, upcoming: dict[str, Any] | None = None) -> str:
        lines = ["<long_term_timeline>"]
        if latest:
            lines += [
                f"最近阶段已于 {latest['end_date']} 结束：{latest['name']}（{latest['kind']}）。",
                f"阶段说明：{latest.get('summary') or '无'}",
            ]
        if upcoming:
            lines.append(
                f"下一个阶段「{upcoming['name']}」（{upcoming['kind']}）{upcoming['start_date']} 才开始；"
                "在那之前没有固定安排，不要提前按那个阶段的课程、会议或截止日期来排。"
            )
        elif latest:
            lines.append(
                "后续阶段正在自动生成中；在生成成功前，可延续该阶段的人物背景和一般约束，"
                "但不要虚构已经过期的固定课程、会议或截止日期。"
            )
        if latest:
            lines.append("一般约束：" + ("；".join(latest.get("constraints", [])) or "无"))
        lines.append("</long_term_timeline>")
        return "\n".join(lines)
