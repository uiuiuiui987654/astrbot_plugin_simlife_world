"""What the character "knows" about her own day, injected into LLM requests.

``SmartContextInjector`` picks sections by keyword: the current state is always
available (when the base module is on), the schedule / long-term plan / outfit
only when the user's message asks about them. ``build_state_snapshot`` is a
side-effect-free summary for other plugins.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, timedelta
from typing import Any

from . import life_state
from .environment import environment_context
from .models import OUTFIT_CATEGORY_LABELS, DailyPlan, TimelineItem, minute_of_day, state_words
from .outfit_answer import asks_doing
from .reply_rhythm import asks_outfit
from .utils import timeline_item_at
from .wardrobe import appearance_context, appearance_for

INTIMATES = frozenset({"underwear", "underpants"})
FULL_QUERY_HINT = "对方想看完整的内容：先调用 {tool} 取数据，别拿这里的摘要去补没查到的部分。"
# 「你现在在哪呢」「你人在哪儿？」；不含「你在哪买的」
_ASKS_WHERE = re.compile(r"你(?:现在|这会儿|今天)?人?在哪(?:儿|里)?(?:呢|啊|呀|[？?\s]|$)")
# 随口推后或说他自己的事里碰巧有日程关键词：「之后再说吧」「有空再聊」「我明天安排了面试」
_NOT_HER_PLAN = re.compile(r"(?:之后|有空|改天|回头|以后|到时候|晚点)再(?:说|聊|约|看|讲)|^我(?!们)")
# 「精力 62/100（有点累）」
_METER = re.compile(r"([一-鿿]+) \d+/100（([^）]+)）")
# 清洁/水分不取标签：后面的细节已经说「有点口渴」「想洗澡」，标签反而对不上（「很渴；有点口渴」）
_BODY_KINDS = ("精力", "饱腹", "心情", "健康", "意愿")
_UNREMARKABLE = frozenset({"正常", "平静", "状态不错"})


def _plain_body(summary: str) -> str:
    """The body summary without its /100 meters: labels worth noticing, then the felt details."""
    text = str(summary or "")
    head, _, rest = text.partition("；")
    if not _METER.search(head):
        head, rest = "", text
    found = dict(_METER.findall(head))
    labels = [found[kind] for kind in _BODY_KINDS if found.get(kind) and found[kind] not in _UNREMARKABLE]
    details = [part.strip() for part in rest.split("；") if part.strip()]
    if found.get("水分") == "有点口渴" and not any("口渴" in line for line in details):
        details.append("有点口渴")
    return "；".join(dict.fromkeys([*labels, *details]))


def _minute(now: datetime) -> int:
    return now.hour * 60 + now.minute


def _segment_at(plan: DailyPlan, now: datetime) -> TimelineItem | None:
    """Same-day lookup (start <= now < end); unlike ``timeline_item_at`` it ignores overnight wrap."""
    minute = _minute(now)
    return next((item for item in plan.timeline if minute_of_day(item.start) <= minute < minute_of_day(item.end)), None)


def _segment_after(plan: DailyPlan, now: datetime) -> TimelineItem | None:
    return next((item for item in plan.timeline if minute_of_day(item.start) > _minute(now)), None)


def _segment_before(plan: DailyPlan, current: TimelineItem) -> TimelineItem | None:
    position = next((index for index, item in enumerate(plan.timeline) if item == current), None)
    return plan.timeline[position - 1] if position else None


def _simplify(text: str) -> str:
    """Case-folded text without whitespace or punctuation, for keyword matching."""
    folded = unicodedata.normalize("NFKC", text).casefold()
    return "".join(char for char in folded if not char.isspace() and not unicodedata.category(char).startswith("P"))


def _clamped_int(value: Any, low: int, high: int, default: int) -> int:
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return default


# what survives when the injection is over its character limit (higher stays):
# whatever the message asked about, then who she is with, then the basics
MODULE_PRIORITY = {
    "schedule": 3, "long_term": 3, "outfit": 3, "underwear": 3,
    "full_schedule_query": 3, "full_long_term_query": 3,
    "participants": 2,
    "base": 1,
    "environment": 0,
}


class SmartContextInjector:
    def __init__(self, settings: dict[str, Any] | None = None) -> None:
        self.settings = settings or {}

    @property
    def enabled(self) -> bool:
        return bool(self.settings.get("enable", False))

    # ------------------------------------------------------------------ settings

    def _max_chars(self) -> int:
        return _clamped_int(self.settings.get("max_chars", 1600), 400, 8000, 1600)

    def _milestone_days(self) -> int:
        return _clamped_int(self.settings.get("long_term_milestone_days", 7), 0, 90, 7)

    def _matches(self, normalized_text: str, values: Any) -> bool:
        if not isinstance(values, list):
            return False
        keywords = (_simplify(str(value)) for value in values)
        return any(keyword and keyword in normalized_text for keyword in keywords)

    @staticmethod
    def _normalize(value: str) -> str:
        return _simplify(value)

    @staticmethod
    def _current_item(plan: DailyPlan, now: datetime) -> TimelineItem | None:
        return _segment_at(plan, now)

    @staticmethod
    def _next_item(plan: DailyPlan, now: datetime) -> TimelineItem | None:
        return _segment_after(plan, now)

    @staticmethod
    def _previous_item(plan: DailyPlan, current: TimelineItem) -> TimelineItem | None:
        return _segment_before(plan, current)

    # ------------------------------------------------------------------ sections

    def _body_line(self, plan, now, furniture_states, history_plans, health_summary) -> str:
        summary = health_summary
        if not summary:
            try:
                needs = life_state.compute(plan, now, furniture_states=furniture_states, history_plans=history_plans)
            except (TypeError, ValueError):
                return ""
            summary = str(needs.get("summary") or "")
        plain = _plain_body(summary)  # 数值只给面板；她说身体只说感觉，不报数
        return f"\n身体：{plain}" if plain else ""

    def _base_section(
        self,
        plan: DailyPlan,
        now: datetime,
        current: TimelineItem,
        *,
        furniture_context: str = "",
        furniture_states: dict[str, Any] | None = None,
        history_plans: list[Any] | None = None,
        health_summary: str = "",
        compact: bool = False,
    ) -> str:
        surroundings = environment_context(
            current.location, now, plan.weather, current.activity, current.state, timeline=plan.timeline, outfit=plan.outfit,
            compact=compact,
        )
        return "".join(
            [
                f"时间：{now.strftime('%Y-%m-%d %H:%M')}\n",
                f"天气：{plan.weather.prompt_text if plan.weather else '未记录'}\n",
                f"当前活动：{current.activity}\n",
                f"地点：{current.location or '未说明'}\n",
                surroundings + "\n",
                f"状态：{state_words(current.state, current.availability)}\n",
                self._body_line(plan, now, furniture_states, history_plans, health_summary),
                f"\n家具状态：{furniture_context}" if furniture_context else "",
                # 主动消息本来就是没被问才说的，不加「没被问到就不用提」
                "\n说到自己时和这些对得上" + ("；没被问到就不用主动提。" if compact else "。"),
            ]
        )

    def _schedule_section(self, plan: DailyPlan, now: datetime, current: TimelineItem, **context: Any) -> str:
        lines = [
            self._base_section(plan, now, current, **context),
            f"今日主题：{plan.theme}；心情：{plan.mood}。",
            f"当前时段：{current.start}-{current.end}。",
        ]
        for label, item in (("上个时段", _segment_before(plan, current)), ("下个时段", _segment_after(plan, now))):
            if item:
                lines.append(f"{label}：{item.start}-{item.end} {item.activity}。")
        return "\n".join(lines)

    def _outfit_section(
        self, plan: DailyPlan, *, include_underwear: bool, underwear_only: bool = False, current=None, now=None
    ) -> str:
        if plan.outfit is None:
            return ""
        shown = [
            piece
            for piece in plan.outfit.items
            if not (underwear_only and piece.category not in INTIMATES)
            and not (not include_underwear and piece.category in INTIMATES)
        ]
        if not shown:
            return ""
        listing = "；".join(
            f"{OUTFIT_CATEGORY_LABELS[piece.category]}：{piece.name}" + (f"（{piece.details}）" if piece.details else "")
            for piece in shown
        )
        if underwear_only:
            return "贴身穿搭信息：" + listing
        heading = f"今日穿搭：{plan.outfit.summary}（当前就按这套穿，睡衣/就寝时段除外）。"
        if current and now:
            worn = appearance_context(
                current.location, current.activity, current.state, now, timeline=plan.timeline, outfit=plan.outfit
            )
            heading = worn + "\n" + heading
        return heading + listing

    def _long_term_sections(self, long_term, persona_id: str, target: date) -> list[str]:
        try:
            day = long_term.expand_day(persona_id, target)
        except ValueError:
            # 固定事件时间撞了（旧数据/导入的阶段）：别让整段注入失败
            return ["长期安排：今天的固定安排有冲突，先别提具体的课程或会议时间。"]
        if not day:
            return self._no_stage_sections(long_term, persona_id, target)
        stage = day["stage"]
        header = f"所处长期阶段：{stage['name']}（{stage['kind']}，{stage['start_date']} 至 {stage['end_date']}）。"
        if stage.get("summary"):
            header += f"摘要：{stage['summary']}。"
        if day["constraints"]:
            header += f"约束：{'；'.join(day['constraints'])}。"
        sections = [header]
        if day["fixed_events"]:
            events = "；".join(f"{event['start']}-{event['end']} {event['title']}" for event in day["fixed_events"])
            sections.append(f"今日固定事件：{events}。")
        if day["active_periods"]:
            sections.append("当前特殊时期：" + "；".join(period["name"] for period in day["active_periods"]) + "。")
        horizon = target + timedelta(days=self._milestone_days())
        upcoming = [item for item in stage.get("milestones", []) if target <= date.fromisoformat(item["date"]) <= horizon]
        if upcoming:
            sections.append("近期里程碑：" + "；".join(f"{item['date']} {item['title']}" for item in upcoming) + "。")
        return sections

    @staticmethod
    def _no_stage_sections(long_term, persona_id: str, target: date) -> list[str]:
        """今天不在任何阶段里：只把真正结束了的阶段说成「已结束」，还没开始的说成「下一个」。"""
        finished, upcoming = [], []
        for stage in long_term.list_for_persona(persona_id):
            try:
                if date.fromisoformat(stage["end_date"]) < target:
                    finished.append(stage)
                elif date.fromisoformat(stage["start_date"]) > target:
                    upcoming.append(stage)
            except (KeyError, TypeError, ValueError):
                continue
        past = max(finished, key=lambda stage: (stage["end_date"], stage.get("priority", 0)), default=None)
        nxt = min(upcoming, key=lambda stage: (stage["start_date"], stage["end_date"]), default=None)
        if not past and not nxt:
            return ["长期安排：还没有确定的阶段。"]
        lines = []
        if past:
            lines.append(f"上一个阶段「{past['name']}」已在 {past['end_date']} 结束")
        if nxt:
            lines.append(f"下一个阶段「{nxt['name']}」{nxt['start_date']} 才开始，在那之前没有固定安排")
        else:
            lines.append("新的阶段还在安排中")
        text = "，".join(lines) + "；"
        if past:
            text += "别再提已经过去的固定课程、会议或截止日期。"
        else:
            text += "还没开始的课程、会议别说成已经在进行或已经结束。"
        return [text]

    @staticmethod
    def _join_with_limit(sections: list, limit: int) -> str:
        """Wrap the sections in <character_state>, keeping within ``limit`` characters.

        A section is a string or ``(priority, text)``. When everything does not fit, whole
        sections are dropped lowest priority first (the later one of equal priority
        first), so what the user asked about survives; only a single section that is too
        long by itself gets cut.
        """
        items = [(0, item) if isinstance(item, str) else item for item in sections]
        items = [(priority, text) for priority, text in items if text]
        if not items:
            return ""
        opening, closing = "<character_state>\n", "\n</character_state>"

        def size(kept) -> int:
            return len(opening) + len(closing) + sum(len(text) for _, text in kept) + max(0, len(kept) - 1)

        kept = list(items)
        while len(kept) > 1 and size(kept) > limit:
            lowest = min(priority for priority, _ in kept)
            drop = max(index for index, (priority, _) in enumerate(kept) if priority == lowest)
            kept.pop(drop)
        text = opening + "\n".join(text for _, text in kept)
        if len(text) + len(closing) > limit:
            text = text[: max(0, limit - len(closing) - 1)] + "…"
        return text + closing

    # ------------------------------------------------------------------ public

    def build(
        self,
        plan: DailyPlan,
        now: datetime,
        long_term,
        user_text: str,
        *,
        furniture_context: str = "",
        furniture_states: dict[str, Any] | None = None,
        history_plans: list[Any] | None = None,
        health_summary: str = "",
    ) -> str:
        return self.build_details(
            plan,
            now,
            long_term,
            user_text,
            furniture_context=furniture_context,
            furniture_states=furniture_states,
            history_plans=history_plans,
            health_summary=health_summary,
        )[0]

    def build_proactive_context(
        self,
        plan: DailyPlan,
        now: datetime,
        long_term,
        *,
        furniture_context: str = "",
        furniture_states: dict[str, Any] | None = None,
        history_plans: list[Any] | None = None,
        health_summary: str = "",
    ) -> str:
        """State block for proactive messages: always the schedule plus the long-term plan."""
        current = _segment_at(plan, now)
        if not current:
            return ""
        schedule = self._schedule_section(
            plan,
            now,
            current,
            furniture_context=furniture_context,
            furniture_states=furniture_states,
            history_plans=history_plans,
            health_summary=health_summary,
        )
        return self._join_with_limit([schedule, *self._long_term_sections(long_term, plan.persona_id, now.date())], self._max_chars())

    def build_details(
        self,
        plan: DailyPlan,
        now: datetime,
        long_term,
        user_text: str,
        participant_context: str = "",
        *,
        furniture_context: str = "",
        furniture_states: dict[str, Any] | None = None,
        history_plans: list[Any] | None = None,
        health_summary: str = "",
    ) -> tuple[str, tuple[str, ...], int]:
        """``(injection, modules used, character limit)`` for one chat message."""
        limit = self._max_chars()
        current = _segment_at(plan, now)
        text = _simplify(user_text)
        asked = {
            topic: self._matches(text, self.settings.get(f"{topic}_keywords"))
            for topic in ("outfit", "underwear", "schedule", "long_term", "full_schedule", "full_long_term")
        }
        raw = str(user_text or "")
        # 和 reply_rhythm / outfit_answer 认同一批问句；关键词列表清空时仍然不带这一块
        if self.settings.get("schedule_keywords"):
            # 合并的几条消息逐条看：「我下班了」不能盖掉后面那句「几点睡」
            lines = [line.strip() for line in raw.splitlines() if line.strip()]
            asked["schedule"] = asked["schedule"] and any(
                self._matches(_simplify(line), self.settings.get("schedule_keywords"))
                and ("你" in line or not _NOT_HER_PLAN.search(line))
                for line in lines
            )
            asked["schedule"] = asked["schedule"] or any(asks_doing(line) or _ASKS_WHERE.search(line) for line in lines)
        if self.settings.get("outfit_keywords"):
            asked["outfit"] = asked["outfit"] or asks_outfit(raw)
        context = dict(
            furniture_context=furniture_context,
            furniture_states=furniture_states,
            history_plans=history_plans,
            health_summary=health_summary,
            compact=True,
        )
        sections: list[tuple[int, str]] = []
        modules: list[str] = []

        def add(module: str, *content: str) -> None:
            modules.append(module)
            priority = MODULE_PRIORITY.get(module, 0)
            sections.extend((priority, text) for text in content)

        if participant_context:
            add("participants", participant_context)
        base_on = bool(self.settings.get("base_module_enable", False))
        if base_on and current:
            add("base", *([] if asked["schedule"] else [self._base_section(plan, now, current, **context)]))
        if asked["full_schedule"] and plan.has_schedule:
            add("full_schedule_query", FULL_QUERY_HINT.format(tool="get_daily_schedule"))
        if asked["full_long_term"]:
            add("full_long_term_query", FULL_QUERY_HINT.format(tool="get_long_term_timeline"))
        if asked["schedule"] and current:
            add("schedule", self._schedule_section(plan, now, current, **context))
        if asked["long_term"]:
            add("long_term", *self._long_term_sections(long_term, plan.persona_id, now.date()))
        if plan.has_outfit and (asked["outfit"] or asked["underwear"]):
            if asked["outfit"]:
                add("outfit")
                if asked["underwear"]:
                    modules.append("underwear")
                sections.append((MODULE_PRIORITY["outfit"], self._outfit_section(plan, include_underwear=asked["underwear"], current=current, now=now)))
            else:
                add("underwear", self._outfit_section(plan, include_underwear=True, underwear_only=True, current=current, now=now))
        if current and not base_on and not asked["schedule"] and self.settings.get("environment_enable", False):
            surroundings = environment_context(
                current.location, now, plan.weather, current.activity, current.state, timeline=plan.timeline, outfit=plan.outfit,
                compact=True,
            )
            add("environment", surroundings + self._body_line(plan, now, furniture_states, history_plans, health_summary)
                + (f"\n家具状态：{furniture_context}" if furniture_context else ""))
        return self._join_with_limit(sections, limit), tuple(modules), limit


# ------------------------------------------------------------------ snapshot for other plugins


def _segment_view(item: TimelineItem, *, full: bool = False) -> dict[str, Any]:
    view = {"start": item.start, "end": item.end, "activity": item.activity, "location": item.location}
    if full:
        view = {"id": item.id, **view, "state": item.state, "availability": item.availability}
    return view


def _finished_before(plan: DailyPlan, now: datetime, current: TimelineItem | None) -> TimelineItem | None:
    if current is not None:
        position = next((index for index, item in enumerate(plan.timeline) if item is current), None)
        return plan.timeline[position - 1] if position else None
    return next((item for item in reversed(plan.timeline) if minute_of_day(item.end) <= _minute(now)), None)


def build_state_snapshot(plan: DailyPlan, now: datetime) -> dict[str, Any]:
    """JSON-safe summary of what she is doing now, for other plugins (never raises on a partial plan)."""
    current = timeline_item_at(plan, now)
    upcoming = _segment_after(plan, now)
    earlier = _finished_before(plan, now, current)
    outfit = plan.outfit
    return {
        "date": plan.date,
        "theme": plan.theme,
        "mood": plan.mood,
        "weather": plan.weather.to_dict() if plan.weather is not None else None,
        "current": _segment_view(current, full=True) if current is not None else None,
        "next": _segment_view(upcoming) if upcoming is not None else None,
        "previous": _segment_view(earlier) if earlier is not None else None,
        "outfit": None
        if outfit is None
        else {
            "style": outfit.style,
            "summary": outfit.summary,
            "items": [{"category": piece.category, "name": piece.name, "details": piece.details} for piece in outfit.items],
        },
        "appearance": appearance_for(
            current.location, current.activity, current.state, now, timeline=plan.timeline, outfit=outfit
        )
        if current
        else None,
        "timeline_count": len(plan.timeline),
    }
