"""Hourly breaks must stay inside free time and only affect elapsed activities."""

import asyncio
from dataclasses import replace
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest

from astrbot_plugin_simlife_world.core import money, self_care, life_state
from astrbot_plugin_simlife_world.core.life_state.meals import _hydration_at
from astrbot_plugin_simlife_world.core.models import DailyPlan, ProactiveWindow, TimelineItem
from astrbot_plugin_simlife_world.core.storage import PluginStorage
from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

NOW = datetime(2026, 12, 20, 14)
FREE = TimelineItem("free", "00:00", "24:00", "在沙发上看书", "客厅")
DAY = DailyPlan("2026-12-20", "p", "", "平静", None, (FREE,))
DRY = {"hydration": 40}


def test_drink_then_resume():
    window = ProactiveWindow("w", "14:30", "聊聊", source_item_id="free")
    day = replace(DAY, proactive_windows=(window,))
    result = self_care.plan_break(day, NOW, DRY)
    assert result.timeline[1].id == "care-water-0840"
    assert result.timeline[2].start == "14:05"
    assert result.timeline[2].activity == FREE.activity
    assert result.proactive_windows[0].source_item_id == result.timeline[2].id
    assert _hydration_at(result, 845) - _hydration_at(day, 845) == pytest.approx(20)
    assert not money.expense_segments(result)
    reloaded = DailyPlan.from_dict(result.to_dict())
    assert self_care.plan_break(reloaded, NOW + timedelta(hours=1), DRY) is reloaded
    assert self_care.plan_break(day, NOW, {"hydration": 50}) is day


@pytest.mark.parametrize("change", [
    {"state": "sleep"}, {"state": "busy"}, {"state": "focus"}, {"state": "transit"},
    {"activity": "和朋友一起看书"}, {"activity": "开会间隙休息"}, {"location": "回家路上"},
    {"participant_ids": ("friend",)}, {"id": "it-123"}, {"availability": "blocked"},
    {"activity": "看书喝茶"}, {"activity": "工作"}, {"activity": "午休"},
])
def test_protected(change):
    day = replace(DAY, timeline=(replace(FREE, **change),))
    assert self_care.plan_break(day, NOW, DRY) is day


def test_buying_is_not_drinking():
    def value(activity):
        day = replace(DAY, timeline=(replace(FREE, activity=activity),))
        return _hydration_at(day, 30)
    assert value("在超市补了米，又拿了一瓶牛奶") == value("逛超市")
    assert value("点一杯奶茶外卖") == value("点外卖")
    assert value("买了牛奶，当场喝完") > value("买了牛奶")


def test_no_collision():
    window = ProactiveWindow("w", "14:04", "聊聊", source_item_id="free")
    day = replace(DAY, proactive_windows=(window,))
    assert self_care.plan_break(day, NOW, DRY) is day
    assert self_care.plan_break(DAY, NOW.replace(hour=23, minute=55), DRY) is DAY
    assert self_care.plan_break(DAY, NOW + timedelta(days=1), DRY) is DAY


@pytest.mark.parametrize("need,kind", [
    ("satiety", "snack"), ("energy", "rest"), ("mood", "relax"), ("hygiene", "wash"),
])
def test_other_breaks(need, kind):
    day = self_care.plan_break(DAY, NOW, {need: 25})
    assert day.timeline[1].id.startswith("care-" + kind)
    assert not money.expense_segments(day)
    later = NOW + timedelta(minutes=15)
    assert life_state.compute(day, later)[need] > life_state.compute(DAY, later)[need]


def test_delivery_timing_and_guardrails():
    with patch.object(self_care, "deterministic_probability", return_value=0.1):
        result = self_care.plan_break(DAY, NOW, DRY, allow_tea=True)
        assert [i.start for i in result.timeline] == ["00:00", "14:00", "14:05", "14:20", "14:25"]
        assert result.timeline[2].activity == result.timeline[4].activity == FREE.activity
        for minute, gain in [(844, 0), (860, 0), (862, 6.4), (865, 16)]:
            assert _hydration_at(result, minute) - _hydration_at(DAY, minute) == pytest.approx(gain)
        assert [s["cost"] for s in money.expense_segments(result.to_dict())] == [15]
        outside = replace(DAY, timeline=(replace(FREE, location="公园"),))
        for day, now, needs in [(outside, NOW, DRY), (DAY, NOW.replace(hour=20), DRY),
                                (DAY, NOW, {"hydration": 20}), (DAY, NOW, dict(DRY, sick=True))]:
            assert self_care.plan_break(day, now, needs, allow_tea=True).timeline[1].id.startswith("care-water-")


def test_hourly_handler(tmp_path):
    async def run():
        plugin = object.__new__(SimLifeWorldPlugin)
        plugin.config = {"schedule_settings": {"self_care_enable": False}}
        plugin.data_dir = tmp_path
        plugin.refresh_lock = asyncio.Lock()
        plugin._interaction_lock = asyncio.Lock()
        plugin._chat_schedule_lock = asyncio.Lock()
        plugin._now = lambda: NOW
        plugin._life_needs = lambda *a, **kw: DRY
        storage = plugin.storage = PluginStorage(tmp_path)
        key = storage.plan_key(DAY.date, "p")
        storage.plans[key] = DAY
        money.add(tmp_path, "p", 50 - money.balance(tmp_path, "p"), "试用", at=NOW)
        assert not self_care.can_order(tmp_path, "p", DAY.date, {})
        money.add(tmp_path, "p", 50, "试用", at=NOW)
        await plugin._check_needs()
        assert storage.plans[key] is DAY
        plugin.config = {}
        async with plugin._interaction_lock:
            await plugin._check_needs()
            assert storage.plans[key] is DAY
        with patch.object(storage, "save_plans", AsyncMock(side_effect=OSError("模拟写入失败"))):
            await plugin._check_needs()
            assert storage.plans[key] is DAY
            assert money.balance(tmp_path, "p") == 100
        await plugin._check_needs()
        await storage.load()
        await plugin._check_needs()
        assert len(storage.plans[key].timeline) == 5
        assert money.balance(tmp_path, "p") == 85
        assert not self_care.can_order(tmp_path, "p", DAY.date, {})
        assert money.settle_expense_segments(tmp_path, "p", DAY.date, storage.plans[key], at=NOW)["skipped"]
        assert money.balance(tmp_path, "p") == 85

    with patch.object(self_care, "deterministic_probability", return_value=0.1):
        asyncio.run(run())
