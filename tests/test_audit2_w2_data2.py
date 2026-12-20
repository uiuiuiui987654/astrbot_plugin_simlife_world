"""Audit 2 wave 2: money ledger, garage, body-state history, long-term gaps and panel follow-ups."""

import asyncio
import json
import re
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from astrbot_plugin_simlife_world.core import (
    chat_schedule,
    diary,
    garage,
    generator as generator_module,
    item_effects,
    life_state,
    money,
    persona_builder,
    travel,
    view_api,
    view_state,
    weekly,
)
from astrbot_plugin_simlife_world.core.food import CONDIMENT_CATEGORY
from astrbot_plugin_simlife_world.core.generator import DailyPlanGenerator
from astrbot_plugin_simlife_world.core.interaction import InteractionService
from astrbot_plugin_simlife_world.core.long_term import LongTermTimelineStore, validate_stage
from astrbot_plugin_simlife_world.core.travel import TravelService
from astrbot_plugin_simlife_world.core.view_routes.context import RouteContext

NOW = datetime(2026, 11, 24, 15, 0)


class TmpCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)


# ---------------------------------------------------------------- memory-world#4


class MoneyLedger(TmpCase):
    def fill(self, days, per_day=(9, 11, 14, 16), month=3):
        for day in range(1, days + 1):
            for hour in per_day:
                money.add(self.dir, "p", 100, "工作", kind="work", at=datetime(2026, month, day, hour))
            money.spend(self.dir, "p", 30, "奶茶", at=datetime(2026, month, day, 18))

    def test_month_report_covers_the_whole_month(self):
        self.fill(30)
        report = weekly.build(self.dir, "p", now=datetime(2026, 3, 30, 23), days=30)
        self.assertEqual((report["income"], report["expense"]), (12000.0, 900.0))
        self.assertEqual(report["money_from"], "")
        self.assertIn({"label": "工作", "amount": 12000.0}, report["income_categories"])
        self.assertIn({"label": "消费", "amount": 900.0}, report["expense_categories"])
        self.assertNotIn("只含", weekly.format_report(report))

    def test_transactions_stay_trimmed(self):
        self.fill(30)
        self.assertEqual(len(money.snapshot(self.dir, "p", limit=100)["transactions"]), money.MAX_TRANSACTIONS)

    def test_settlements_and_wishes_are_recorded(self):
        plan = {"timeline": [
            {"id": "w", "start": "09:00", "end": "11:00", "activity": "写代码"},
            {"id": "l", "start": "12:00", "end": "12:30", "activity": "吃午饭"},
        ]}
        money.settle_work_segments(self.dir, "p", "2026-11-24", plan, hourly_rate=30, at=NOW)
        money.settle_expense_segments(self.dir, "p", "2026-11-24", plan, lunch=18, at=NOW)
        money.add(self.dir, "p", 200, "零花钱", kind="master", at=NOW)
        money.set_goal(self.dir, "p", "耳机", 150, wish="想要", at=NOW)
        self.assertTrue(money.fulfill_goal(self.dir, "p", at=NOW)["ok"])
        totals = money.totals_between(self.dir, "p", "2026-11-24", "2026-11-24")
        self.assertEqual(totals["income"], 260.0)
        self.assertEqual(totals["expense"], 168.0)
        self.assertEqual(totals["income_by_kind"], {"work": 60.0, "master": 200.0})
        self.assertEqual(totals["expense_by_kind"], {"living": 18.0, "wish": 150.0})

    def test_old_wallet_is_backfilled_from_kept_transactions(self):
        self.fill(10, per_day=(9,))
        path = self.dir / "money.json"
        content = json.loads(path.read_text(encoding="utf-8"))
        wallet = content["wallets"]["p"]
        wallet.pop("daily_totals")
        path.write_text(json.dumps(content), encoding="utf-8")
        totals = money.totals_between(self.dir, "p", "2026-03-01", "2026-03-31")
        self.assertEqual((totals["income"], totals["expense"], totals["since"]), (1000.0, 300.0, ""))
        money.add(self.dir, "p", 50, "补", kind="work", at=datetime(2026, 3, 11, 9))
        self.assertEqual(money.totals_between(self.dir, "p", "2026-03-01", "2026-03-31")["income"], 1050.0)

    def test_old_trimmed_wallet_reports_where_it_starts(self):
        self.fill(30)
        path = self.dir / "money.json"
        content = json.loads(path.read_text(encoding="utf-8"))
        content["wallets"]["p"].pop("daily_totals")
        content["wallets"]["p"].pop("daily_totals_since", None)
        path.write_text(json.dumps(content), encoding="utf-8")
        report = weekly.build(self.dir, "p", now=datetime(2026, 3, 30, 23), days=30)
        self.assertEqual(report["money_from"], "2026-03-19")
        self.assertIn("只含 2026-03-19 起的记录", weekly.format_report(report))
        # later transactions keep the starting point instead of losing it
        money.add(self.dir, "p", 100, "工作", kind="work", at=datetime(2026, 3, 30, 20))
        self.assertEqual(weekly.build(self.dir, "p", now=datetime(2026, 3, 30, 23), days=30)["money_from"], "2026-03-19")

    def test_ledger_is_pruned(self):
        with patch.object(money, "DAILY_TOTALS_DAYS", 5):
            for day in range(1, 11):
                money.add(self.dir, "p", 10, "x", at=datetime(2026, 3, day, 9))
        wallet = json.loads((self.dir / "money.json").read_text(encoding="utf-8"))["wallets"]["p"]
        self.assertEqual(sorted(wallet["daily_totals"]), [f"2026-03-{day:02d}" for day in range(6, 11)])
        self.assertEqual(money.totals_between(self.dir, "p", "2026-03-01", "2026-03-31")["since"], "2026-03-06")

    def test_categories_add_up_when_a_kind_goes_both_ways(self):
        money.add(self.dir, "p", 500, "x", kind="master", at=NOW)
        money.add(self.dir, "p", -200, "收回", kind="master", at=NOW)
        money.spend(self.dir, "p", 60, "给车加油", kind="car", at=NOW)
        money.add(self.dir, "p", 60, "加油未完成，退回油费", kind="car", at=NOW)
        report = weekly.build(self.dir, "p", now=NOW)
        self.assertEqual((report["income"], report["expense"]), (560.0, 260.0))
        self.assertEqual(sum(item["amount"] for item in report["income_categories"]), report["income"])
        self.assertEqual(sum(item["amount"] for item in report["expense_categories"]), report["expense"])


# ---------------------------------------------------------------- garage (frontend-b#2, memory-world#11)


class Garage(TmpCase):
    def api(self):
        plugin = SimpleNamespace(data_dir=self.dir, config={}, _now=lambda: NOW)
        api = object.__new__(view_api.LifeViewAPI)
        api.plugin = plugin
        api.plans_path = self.dir / "plans.json"
        return api

    def route(self, api, handler, payload):
        ctx = RouteContext(endpoint="garage", method="POST", now=NOW, persona="p", params={}, payload={"persona": "p", **payload})
        return getattr(api, handler)(ctx)

    def test_full_tank_is_refused_before_paying(self):
        money.add(self.dir, "p", 300, "x", at=NOW)
        garage.snapshot(self.dir, "p", now=NOW)
        for car in json.loads((self.dir / "garage.json").read_text(encoding="utf-8"))["personas"]["p"]["vehicles"]:
            garage.refuel(self.dir, "p", now=NOW, vehicle_id=car["id"])
        self.assertIn("满", garage.refuel(self.dir, "p", now=NOW)["error"])
        self.assertIn("满", garage.refuel(self.dir, "p", now=NOW, dry_run=True)["error"])
        result = self.route(self.api(), "_post_garage_refuel", {})
        self.assertFalse(result["ok"])
        self.assertIn("满", result["error"])
        self.assertEqual(money.balance(self.dir, "p"), 300.0)

    def test_context_wording(self):
        garage.start(self.dir, "p", "海边", "self", now=NOW)
        text = garage.context(self.dir, "p", now=NOW)
        self.assertIn("她自己开车去了海边，预计", text)
        self.assertNotIn("带她去了", text)

    def test_manual_return_diary_wording(self):
        garage.start(self.dir, "p", "书店", "self", now=NOW)
        result = self.route(self.api(), "_post_garage_return", {})
        self.assertTrue(result["ok"], result)
        self.assertEqual(diary.list_entries(self.dir, "p")[-1]["summary"], "她自己开车去了书店，回来的时候心情很好。")
        garage.start(self.dir, "p", "书店", "master", now=NOW + timedelta(hours=1))
        self.route(self.api(), "_post_garage_return", {})
        self.assertEqual(diary.list_entries(self.dir, "p")[-1]["summary"], "主人开车带她去了书店，回来的时候心情很好。")


# ---------------------------------------------------------------- frontend-a#2


class Wishes(TmpCase):
    def test_wishes_load_without_a_persona(self):
        plans = self.dir / "plans.json"
        view_state.save_wishes(plans, [{"id": "1", "persona": "p", "text": "落地灯"}, {"id": "2", "persona": "q", "text": "猫爬架"}])
        api = object.__new__(view_api.LifeViewAPI)
        api.plugin = SimpleNamespace(data_dir=self.dir, config={})
        api.plans_path = plans
        ctx = RouteContext(endpoint="item_wishes", method="GET", now=NOW, persona=None, params={}, payload={})
        with patch.object(view_state, "active_persona", return_value="p"):
            result = api._get_item_wishes(ctx)
        self.assertEqual([wish["text"] for wish in result["wishes"]], ["落地灯"])
        ctx = RouteContext(endpoint="item_wishes", method="GET", now=NOW, persona="q", params={}, payload={})
        self.assertEqual([wish["text"] for wish in api._get_item_wishes(ctx)["wishes"]], ["猫爬架"])


# ---------------------------------------------------------------- context-injection#1


class EffectSummary(TmpCase):
    NEEDS = {
        "satiety": 36, "energy": 58, "mood": 50,
        "labels": {"satiety": "有点饿", "energy": "一般", "mood": "有点低落"},
        "summary": "精力 58/100（一般），饱腹 36/100（有点饿），心情 50/100（有点低落）；病后恢复中",
    }

    def test_summary_follows_the_numbers(self):
        item_effects.add(self.dir, "p", {"satiety": 30, "mood": 4}, label="零食", now=NOW)
        needs = dict(self.NEEDS)
        out = item_effects.apply(self.dir, "p", needs, NOW)
        self.assertEqual((out["satiety"], out["mood"]), (66.0, 54.0))
        self.assertIn("饱腹 66/100", out["summary"])
        self.assertNotIn("有点饿", out["summary"])
        self.assertIn("精力 58/100（一般）", out["summary"])
        self.assertTrue(out["summary"].endswith("；病后恢复中"))
        self.assertNotEqual(out["labels"]["satiety"], "有点饿")
        # the input stays untouched
        self.assertEqual(needs["labels"], self.NEEDS["labels"])
        self.assertEqual(needs["summary"], self.NEEDS["summary"])

    def test_plain_needs_are_unchanged(self):
        item_effects.add(self.dir, "p", {"energy": 8}, now=NOW)
        out = item_effects.apply(self.dir, "p", {"energy": 0}, NOW)
        self.assertEqual(out, {"energy": 8.0})


# ---------------------------------------------------------------- life-state-compute#1


def plan_on(day, persona="p"):
    return {"date": day.isoformat(), "persona_id": persona, "timeline": [], "outfit": {}, "weather": {}}


class HistoryWindow(TmpCase):
    def write_plans(self, today, back=20, extra=()):
        plans = {}
        for offset in range(back):
            day = today - timedelta(days=offset)
            plans[f"p:{day}"] = plan_on(day)
        plans["q"] = plan_on(today - timedelta(days=1), "q")
        for plan in extra:
            plans[plan["date"] + plan["persona_id"]] = plan
        path = self.dir / "plans.json"
        path.write_text(json.dumps({"schema_version": 1, "plans": plans}), encoding="utf-8")
        return path

    def captured(self):
        seen = {}
        original = life_state.compute

        def spy(*args, **kwargs):
            seen["history"] = kwargs.get("history_plans")
            return original(*args, **kwargs)

        return seen, spy

    def test_panel_state_uses_fourteen_days(self):
        today = date.today()
        path = self.write_plans(today)
        seen, spy = self.captured()
        with patch.object(view_state.life_state, "compute", side_effect=spy):
            view_state.build_state(path, "p", now=datetime.combine(today, datetime.min.time()).replace(hour=15))
        dates = [plan["date"] for plan in seen["history"]]
        self.assertEqual(len(dates), 14)
        self.assertEqual(dates[0], (today - timedelta(days=14)).isoformat())
        self.assertEqual(dates[-1], (today - timedelta(days=1)).isoformat())
        self.assertTrue(all(plan["persona_id"] == "p" for plan in seen["history"]))

    def test_generator_uses_fourteen_days_by_date(self):
        target = date(2026, 11, 24)
        self.write_plans(target - timedelta(days=1), back=10)
        path = self.dir / "plans.json"
        content = json.loads(path.read_text(encoding="utf-8"))
        content["plans"]["old"] = plan_on(date(2026, 10, 1))
        path.write_text(json.dumps(content), encoding="utf-8")
        gen = object.__new__(DailyPlanGenerator)
        gen.data_dir = self.dir
        gen._health_journal_state = lambda *_a, **_k: {}
        seen, spy = self.captured()
        with patch.object(generator_module.life_state, "compute", side_effect=spy):
            gen._life_state_prompt(target, "p")
        prompt_dates = [plan["date"] for plan in seen["history"]]
        with patch.object(generator_module.life_state, "compute", side_effect=spy):
            gen._previous_life_needs(target, "p")
        self.assertEqual([plan["date"] for plan in seen["history"]], prompt_dates)
        self.assertEqual(len(prompt_dates), 9)  # ten plans minus the day being looked at
        self.assertNotIn("2026-10-01", prompt_dates)


# ---------------------------------------------------------------- context-injection#8


def stage(stage_id, name, start, end):
    return validate_stage(
        {"id": stage_id, "name": name, "kind": "academic", "start_date": start, "end_date": end, "constraints": ["早睡"]},
        "p",
    )


class LongTermGaps(unittest.TestCase):
    def text(self, *stages, target=date(2026, 11, 24)):
        store = LongTermTimelineStore(Path("unused"))
        store.stages = list(stages)
        return store.format_day_context("p", target, fallback_to_latest=True)

    def test_gap_names_the_finished_and_the_next_stage(self):
        text = self.text(stage("a", "秋季学期", "2026-09-01", "2026-11-20"), stage("b", "实习", "2026-12-01", "2027-03-01"))
        self.assertIn("最近阶段已于 2026-11-20 结束：秋季学期", text)
        self.assertIn("下一个阶段「实习」", text)
        self.assertIn("2026-12-01 才开始", text)
        self.assertNotIn("2027-03-01 结束", text)
        self.assertIn("一般约束：早睡", text)

    def test_only_a_future_stage(self):
        text = self.text(stage("b", "实习", "2026-12-01", "2027-03-01"))
        self.assertNotIn("结束：", text)
        self.assertIn("2026-12-01 才开始", text)

    def test_only_a_past_stage_keeps_the_wording(self):
        text = self.text(stage("a", "秋季学期", "2026-09-01", "2026-11-20"))
        self.assertIn("最近阶段已于 2026-11-20 结束：秋季学期", text)
        self.assertIn("后续阶段正在自动生成中", text)

    def test_nothing_at_all(self):
        self.assertEqual(self.text(), "长期安排：今天不在任何阶段里。")


# ---------------------------------------------------------------- food-cooking#1 (点餐桌 path)


class CondimentShare(TmpCase):
    def setUp(self):
        super().setUp()
        self.service = InteractionService(self.dir)
        self.service.fridge_path().write_text(json.dumps({"ingredients": [
            {"name": "醋", "quantity": 1, "unit": "瓶", "category": CONDIMENT_CATEGORY},
            {"name": "西红柿", "quantity": 3, "unit": "个", "category": "蔬菜"},
        ]}, ensure_ascii=False), encoding="utf-8")

    def fridge(self):
        return {item["name"]: item["quantity"] for item in json.loads(self.service.fridge_path().read_text(encoding="utf-8"))["ingredients"]}

    def test_one_dish_uses_a_quarter_bottle(self):
        result = self.service.consume_dish({"name": "糖醋西红柿", "ingredients": ["醋", "西红柿"]})
        self.assertEqual([item["name"] for item in result["used"]], ["醋", "西红柿"])
        self.assertEqual(self.fridge()["醋"], 0.75)

    def test_explicit_portions_still_win(self):
        self.service.consume_dish({"ingredients": ["醋"]}, portions={"醋": 1.0})
        self.assertNotIn("醋", self.fridge())


# ---------------------------------------------------------------- view-api#4 / travel + caches


class HomeLocations(TmpCase):
    def test_room_words_outside_home(self):
        for location in ("西餐厅", "公司附近的餐厅", "露台酒吧", "车库咖啡"):
            self.assertFalse(travel.is_home_location(location), location)
        for location in ("餐厅", "二楼书房", "卧室床上", "家里的客厅", "家·卧室"):
            self.assertTrue(travel.is_home_location(location), location)

    def test_travel_reset_rereads_the_file(self):
        service = TravelService(self.dir, Path("unused"))
        service._trips = ["stale"]
        service.reset()
        self.assertIsNone(service._trips)

    def test_chat_schedule_reset(self):
        state = chat_schedule.ChatScheduleState(self.dir / "chat_schedule.json")
        state._data = {"checks": {"old": 1}, "recent": []}
        state.reset()
        self.assertEqual(state.load()["checks"], {})


# ---------------------------------------------------------------- slp#6


class PersonaLimits(TmpCase):
    def api(self, prompt, answers=()):
        provider = SimpleNamespace(text_chat=AsyncMock(side_effect=[SimpleNamespace(completion_text=a) for a in answers]))
        plugin = SimpleNamespace(
            data_dir=self.dir, config={}, personas=SimpleNamespace(resolve=AsyncMock(return_value=SimpleNamespace(id="p", prompt=prompt))),
            context=SimpleNamespace(get_using_provider=lambda: provider, get_provider_by_id=lambda _id: None),
        )
        api = object.__new__(view_api.LifeViewAPI)
        api.plugin = plugin
        return api

    def test_current_persona_is_not_cut_at_the_model_limit(self):
        long = "你叫阿紫。\n" + "说话慵懒，爱用省略号。" * 2000
        current = asyncio.run(self.api(long)._persona_current())
        self.assertGreater(len(current["text"]), persona_builder.EXISTING_LIMIT)
        self.assertLessEqual(len(current["text"]), persona_builder.EXISTING_KEEP_LIMIT)
        self.assertTrue(current["truncated"])
        self.assertFalse(asyncio.run(self.api("你叫阿紫。")._persona_current())["truncated"])

    def test_keeping_a_long_persona_says_what_was_checked(self):
        long = "你叫阿紫。\n" + "说话慵懒，爱用省略号。" * 1000
        answer = json.dumps({"remove": []})
        result = asyncio.run(self.api("", [answer])._persona_keep(persona_builder.clean_requirements({"existing": long})))
        self.assertTrue(result["ok"])
        self.assertIn("8000", result["note"])
        self.assertGreater(len(result["text"]), 8000)
        short = asyncio.run(self.api("", [answer])._persona_keep(persona_builder.clean_requirements({"existing": "你叫阿紫。"})))
        self.assertNotIn("note", short)

    def test_panel_textarea_accepts_the_full_persona(self):
        html = (Path(view_api.__file__).resolve().parent.parent / "views" / "life" / "index.html").read_text(encoding="utf-8")
        match = re.search(r'name="existing"[^>]*maxlength="(\d+)"', html)
        self.assertEqual(int(match.group(1)), persona_builder.EXISTING_KEEP_LIMIT)


if __name__ == "__main__":
    unittest.main()
