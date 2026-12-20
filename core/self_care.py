"""Small, interruptible breaks driven by the current day's simulated needs."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path

from . import money, together, view_state
from .life_state.base import _activity_kind
from .life_state.meals import _drinks_in
from .models import DailyPlan, TimelineItem, minute_of_day
from .schedule_edit import insert_activity
from .utils import deterministic_probability, timeline_item_at

# Only pause leisure. An "available" trip, appointment or meal still has a purpose.
_LEISURE = re.compile(
    r"休息|休闲|放松|自由|空闲|发呆|闲坐|随便|消磨|看书|读书|翻书|阅读|小说|漫画|"
    r"绿植|浇花|看风景|看窗外|黑胶|唱片|听播客|听电台|听歌|手账|日记|拼图|看视频|刷手机|玩手机|刷视频|刷短视频|追剧|看剧|看电视|看电影|听歌|听音乐|玩游戏|打游戏|晒太阳|窝在|闲逛|散步"
)
_BUSY = re.compile(
    r"约会|见面|赴约|陪|一起|朋友|家人|等人|接人|预约|看病|医院|排队|赶路|候车|等车|骑车|开车|"
    r"电话|视频通话|接待|睡衣|躺下|购物|买菜|采购|取快递|外卖|下厨|做菜|煮饭|烘焙|上课|自习|开会|会议|工作|加班|接单|上班|午休|睡前|准备睡"
)
_COOLDOWN = {"water": 75, "tea": 75, "snack": 150, "wash": 240, "rest": 150, "relax": 180}


def _kind(item: TimelineItem) -> str:
    return _activity_kind(item.activity, item.state)


def free_slot(plan: DailyPlan, now: datetime) -> TimelineItem | None:
    if not plan.has_schedule or plan.date != now.date().isoformat():
        return None
    item = timeline_item_at(plan, now)
    if (not item or item.state != "available" or item.availability not in ("normal", "high")
            or item.participant_ids or item.id.startswith(("it-", "care-"))
            or _kind(item) not in ("rest", "awake") or _BUSY.search(item.activity)
            or (_kind(item) != "rest" and not _LEISURE.search(item.activity))
            or _drinks_in(item.activity, _kind(item))
            or view_state.event_kind({"location": item.location, "state": item.state}) == "transit"):
        return None
    return item


def plan_break(plan: DailyPlan, now: datetime, needs: dict, *, names=(), allow_tea=False) -> DailyPlan:
    """Only spend time inside the current free slot. The original activity resumes afterwards."""
    item = free_slot(plan, now)
    if not item or not needs or together.with_owner(item, names):
        return plan
    start = now.hour * 60 + now.minute
    end = minute_of_day(item.end)
    home = view_state.event_kind({"location": item.location, "activity": item.activity}) == "home"
    recent = {}
    for part in plan.timeline:
        if part.id.startswith("care-"):
            action = part.id.split("-")[1]
            # Includes a tea delivery that is still on the way.
            ago = start - minute_of_day(part.end)
            if ago < 30:
                return plan
            recent[action] = ago
    if sum(p.id.startswith("care-") and not p.id.startswith("care-order-") for p in plan.timeline) >= 6:
        return plan

    def fits(minutes: int) -> bool:
        return (start + minutes <= end - 5
                and not any(start <= minute_of_day(w.at) < start + minutes for w in plan.proactive_windows))

    def nearby(kind: str, past: int, future: int) -> bool:
        for part in plan.timeline:
            if minute_of_day(part.end) < start - past or minute_of_day(part.start) > start + future:
                continue
            if kind == "drink":
                if _drinks_in(part.activity, _kind(part)):
                    return True
            elif _kind(part) == kind:
                return True
        return False

    def below(key: str, threshold: int) -> bool:
        value = needs.get(key)
        return isinstance(value, (int, float)) and value < threshold

    def add(target, name, minutes, text, location, offset=0):
        return insert_activity(
            target, now + timedelta(minutes=offset), minutes, text, location,
            defer_transit=False, segment_id=f"care-{name}-{start + offset:04}",
        )

    unwell = any(needs.get(k) for k in ("sick", "fever", "recovering", "heat_illness", "hangover")) or below("health", 55)
    if (below("hydration", 50) and fits(5) and not nearby("drink", 40, 15)
            and all(recent.get(k, 999) >= _COOLDOWN[k] for k in ("water", "tea"))):
        # A stable draw per day: polling more often should not make ordering inevitable.
        if (allow_tea and home and not unwell and not below("hydration", 35)
                and 11 <= now.hour < 17 and fits(25) and "order" not in recent
                and not nearby("eat", 0, 40) and not any("奶茶" in p.activity for p in plan.timeline)
                and deterministic_probability(f"{plan.persona_id}:{plan.date}:milk-tea") < .35):
            ordered = add(plan, "order", 5, "有点口渴，用手机点一杯少糖奶茶外卖", item.location)
            return add(ordered, "tea", 5, "取到送来的奶茶，坐下来慢慢喝", item.location, 20)
        return add(plan, "water", 5, "倒一杯温水，慢慢喝完" if home else "停下来喝水，歇一会儿",
                   "厨房" if home else item.location)

    choices = (
        ("snack", home and below("satiety", 45) and not nearby("eat", 75, 45),
         10, "去厨房拿两块小点心垫垫肚子", "厨房"),
        ("rest", (unwell or below("energy", 40) or below("willingness", 30)) and not nearby("sleep", 35, 30),
         15, "放下手里的事，闭目休息一会儿", item.location),
        ("wash", home and below("hygiene", 45) and not nearby("bath", 150, 45),
         15, "去浴室洗澡，换身干净衣服", "浴室"),
        ("relax", below("mood", 45) and not unwell and "听歌" not in item.activity and "听音乐" not in item.activity,
         10, "听两首喜欢的歌，放松一下", item.location),
    )
    for name, wanted, duration, text, location in choices:
        if wanted and fits(duration) and recent.get(name, 999) >= _COOLDOWN[name]:
            return add(plan, name, duration, text, location)
    return plan


def can_order(data_dir: Path, persona: str, day: str, config: dict) -> bool:
    costs = config.get("living_cost_settings") or {}
    if not (costs.get("enable", True) and (config.get("money_settings") or {}).get("enable", True)):
        return False
    reserve = sum(max(0, float(costs.get(k, default)))
                  for k, default in (("breakfast", 8), ("lunch", 18), ("dinner", 22)))
    return money.can_buy_milk_tea(data_dir, persona, day, reserve)
