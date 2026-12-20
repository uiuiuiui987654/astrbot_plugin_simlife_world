"""日程时间线的结构规则。"""

from __future__ import annotations

import re
from dataclasses import asdict, replace
from typing import Any

from astrbot.api import logger

from .models import DailyPlan, ProactiveWindow, TimelineItem, minute_of_day
from .schedule_repair import fix_windows

MULTISTOP_MARKERS = ("顺路", "途中", "路过")
MIN_MULTISTOP_SPLIT_MINUTES = 12
# 「途中/路过」后面要真有个停留点（店、买东西、取快递…）才拆；「途中刷手机」「路过海边回家」只是在路上
NEEDS_STOP_MARKERS = ("途中", "路过")
STOP_RE = re.compile(r"买|取|拿|寄|逛|吃|店|铺|超市|快递|驿站|菜市场|药房|面包|咖啡|摊|市场|银行|邮局")
# 拆出来的停留段要落在一个真的地方：先找常见店名，再找「在/去 XX店」这样的说法
STOP_PLACES = (
    "菜鸟驿站", "快递驿站", "快递柜", "快递站", "快递点", "便利店", "杂货铺", "杂货店", "小卖部", "超市", "菜市场",
    "水果店", "水果摊", "面包店", "咖啡店", "奶茶店", "花店", "书店", "文具店", "五金店", "药店", "药房",
    "报刊亭", "银行", "邮局", "驿站", "市场",
)
_PLACE_RE = re.compile(r"(?:在|去|进|到)([一-鿿]{1,5}?(?:店|铺|站|摊|亭|馆))")
# 路上 / 家里的说法：这些地点不是一个可以停下来买东西的地方
_ON_THE_WAY = ("路上", "途中", "")
_HOME_WORDS = ("家", "卧室", "客厅", "厨房", "书房", "阳台", "玄关")


def _stop_place(text: str) -> str:
    """The shop or station named in ``text`` ("顺路在杂货铺买酱油" → 杂货铺); "" when none is named."""
    for place in STOP_PLACES:
        if place in text:
            return place
    found = _PLACE_RE.search(text)
    return found.group(1) if found else ""


def _is_own_stop(item: Any) -> bool:
    """Whether ``item`` is already a stop of its own (a shop, not the road and not home)."""
    if not isinstance(item, dict) or str(item.get("state") or "").strip() == "transit":
        return False
    location = str(item.get("location") or "").strip()
    if location in _ON_THE_WAY or "路上" in location:
        return False
    return not any(word in location for word in _HOME_WORDS)


def _clock(minutes: int) -> str:
    minutes = max(0, min(24 * 60, int(minutes)))
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _unique_id(base: str, used: set[str], suffix: str) -> str:
    candidate = f"{base}~{suffix}"
    extra = 1
    while candidate in used:
        extra += 1
        candidate = f"{base}~{suffix}{extra}"
    used.add(candidate)
    return candidate


def split_multistop_transit(timeline: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """把「步行回家，顺路在杂货铺买东西」拆成 在路上/店铺/在路上。

    只处理 state=transit 且 activity 含「顺路/途中/路过」，并保留原来的 id 给
    中间停留段，避免已有主动窗口失去引用。下一段已经是那家店（不在路上、不在家）时不拆；
    原地点是「路上」或家里时，中间段的地点取活动里写的店名，写不出店名就不拆。
    """
    if not isinstance(timeline, list):
        return timeline
    used = {
        str(item.get("id") or "")
        for item in timeline
        if isinstance(item, dict) and str(item.get("id") or "").strip()
    }
    result: list[dict[str, Any]] = []
    for index, raw in enumerate(timeline):
        if not isinstance(raw, dict):
            result.append(raw)
            continue
        activity = str(raw.get("activity") or "").strip()
        state = str(raw.get("state") or "").strip()
        if state != "transit":
            result.append(raw)
            continue
        marker = next((item for item in MULTISTOP_MARKERS if item in activity), "")
        if not marker:
            result.append(raw)
            continue
        before, _, after = activity.partition(marker)
        before = before.strip(" ，,。;；")
        after = after.strip(" ，,。;；")
        if not before or not after:
            result.append(raw)
            continue
        if marker in NEEDS_STOP_MARKERS and not STOP_RE.search(after):
            result.append(raw)
            continue
        following = timeline[index + 1] if index + 1 < len(timeline) else None
        # the stop: the shop named after 顺路 (「顺路在便利店买早餐」), else the place the trip heads to
        # (「去超市，顺路补了香蕉」 stops at that 超市)
        named = _stop_place(after) or _stop_place(before)
        if _is_own_stop(following) and named and named in (
            f"{following.get('location') or ''}{following.get('activity') or ''}"
        ):
            # 2026-12-12「撑着伞步行去超市，顺路补了香蕉」后面就是「超市」那一段：停留点已经单独写了，
            # 再拆会多出一段「在路上买东西」和一段一模一样的路
            result.append(raw)
            continue
        location = str(raw.get("location") or "").strip()
        stop_location = location
        if location in _ON_THE_WAY or "路上" in location or any(word in location for word in _HOME_WORDS):
            stop_location = _stop_place(after)
            if not stop_location:
                result.append(raw)  # 说不出停在哪儿，就不拆出一段「在路上买东西」
                continue
        try:
            start = minute_of_day(str(raw.get("start") or ""))
            end = minute_of_day(str(raw.get("end") or ""))
        except ValueError:
            result.append(raw)
            continue
        total = end - start
        if total < MIN_MULTISTOP_SPLIT_MINUTES:
            result.append(raw)
            continue
        leg = max(3, min(8, total // 4))
        if total - leg * 2 < 4:
            leg = max(2, (total - 4) // 2)
        stop = total - leg * 2
        if stop < 2:
            result.append(raw)
            continue

        base_id = str(raw.get("id") or "item").strip() or "item"
        first_id = _unique_id(base_id, used, "a")
        last_id = _unique_id(base_id, used, "b")

        first = dict(raw)
        first.update(
            id=first_id,
            start=_clock(start),
            end=_clock(start + leg),
            activity=before,
            location="路上",
            state="transit",
            availability="low",
        )
        middle = dict(raw)
        middle.update(
            start=_clock(start + leg),
            end=_clock(start + leg + stop),
            activity=f"{marker}{after}",
            location=stop_location,
            state="available",
            availability="normal",
        )
        last = dict(raw)
        last.update(
            id=last_id,
            start=_clock(start + leg + stop),
            end=_clock(end),
            activity=before,
            location="路上",
            state="transit",
            availability="low",
        )
        result.extend([first, middle, last])
    return result


def split_plan_timeline(
    timeline: tuple[TimelineItem, ...],
) -> tuple[TimelineItem, ...]:
    """对已加载的 DailyPlan 时间线做多站行程规范化。"""
    raw: list[dict[str, Any]] = []
    for item in timeline:
        value = asdict(item)
        value["participant_ids"] = list(item.participant_ids)
        raw.append(value)
    parts = split_multistop_transit(raw)
    if len(parts) == len(raw):
        return timeline
    return tuple(TimelineItem.from_dict(item) for item in parts)


def split_plan(plan: DailyPlan) -> DailyPlan:
    """对已加载的整份 DailyPlan 做多站行程规范化，主动窗口跟着改挂到拆出来的段上。

    拆不动或拆完不合法时原样返回，启动时一条坏数据不能拖垮整个插件。
    """
    try:
        updated = split_plan_timeline(plan.timeline)
    except (ValueError, TypeError):
        logger.warning("[模拟人生] 历史日程多站拆分失败，保留原样 date=%s persona=%s", plan.date, plan.persona_id, exc_info=True)
        return plan
    if updated == plan.timeline:
        return plan
    spans = [{"id": item.id, "start": item.start, "end": item.end} for item in updated]
    windows = [asdict(window) for window in plan.proactive_windows]
    fix_windows(spans, windows)
    try:
        return replace(
            plan,
            timeline=updated,
            proactive_windows=tuple(ProactiveWindow.from_dict(window) for window in windows),
        )
    except (ValueError, TypeError):
        logger.warning("[模拟人生] 历史日程拆分后不合法，保留原样 date=%s persona=%s", plan.date, plan.persona_id, exc_info=True)
        return plan
