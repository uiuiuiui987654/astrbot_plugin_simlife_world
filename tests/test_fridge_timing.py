"""Groceries reach the fridge when she is back from the shop; cooked dishes leave it at dinner."""

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from astrbot_plugin_simlife_world.core import chat_schedule, food, kitchen_store

CATALOG = Path(food.__file__).with_name("food_catalog.json")


def item(start, end, activity, location):
    return SimpleNamespace(start=start, end=end, activity=activity, location=location, state="available")


PLAN = SimpleNamespace(
    date="2026-11-11",
    revision="r1",
    has_schedule=True,
    timeline=(
        item("17:05", "17:25", "步行去超市补点腊肠和玉米", "路上"),
        item("17:25", "17:50", "在超市挑腊肠和玉米", "超市"),
        item("18:10", "18:40", "做番茄豆腐汤配米饭", "一楼·厨房"),
    ),
)
MENU = {"meals": [{"meal": "晚餐", "dish": "番茄豆腐汤配米饭", "source": "home", "ingredients": ["番茄", "豆腐"]}]}


class FridgeTiming(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        stock = [
            {"name": "番茄", "quantity": 3, "unit": "个", "category": "蔬菜"},
            {"name": "豆腐", "quantity": 2, "unit": "块", "category": "豆制品"},
        ]
        (self.dir / "fridge_inventory.json").write_text(json.dumps({"schema_version": 2, "ingredients": stock}, ensure_ascii=False), encoding="utf-8")
        self.system = food.FoodSystem(self.dir, CATALOG)

    def stock(self):
        return {name: entry["quantity"] for name, entry in self.system.load_inventory().items()}

    def save_plan(self, plan, persona="p"):
        timeline = [
            {**vars(segment), "id": getattr(segment, "id", f"slot-{index}")}
            for index, segment in enumerate(plan.timeline)
        ]
        (self.dir / "plans.json").write_text(json.dumps({"plans": {
            f"{plan.date}::{persona}": {"date": plan.date, "persona_id": persona,
                                        "revision": plan.revision, "timeline": timeline},
        }}, ensure_ascii=False), encoding="utf-8")

    def test_changes_wait_for_their_time(self):
        before = self.stock()
        self.system.apply_plan(PLAN, "p", MENU)
        self.assertEqual(self.stock(), before)  # planning at midnight changes nothing yet
        self.assertEqual(food.settle_due(self.dir, datetime(2026, 11, 11, 14, 30)), 0)
        self.assertNotIn("腊肠", self.stock())
        self.assertEqual(food.settle_due(self.dir, datetime(2026, 11, 11, 17, 30)), 0)  # still in the shop
        self.assertEqual(food.settle_due(self.dir, datetime(2026, 11, 11, 18, 0)), 1)
        after_shop = self.stock()
        self.assertGreater(after_shop.get("腊肠", 0), 0)
        self.assertEqual(after_shop["番茄"], before["番茄"])
        self.assertEqual(food.settle_due(self.dir, datetime(2026, 11, 11, 19, 0)), 1)
        self.assertLess(self.stock()["番茄"], before["番茄"])
        self.assertEqual(food.settle_due(self.dir, datetime(2026, 11, 12, 0, 0)), 0)  # nothing applied twice

    def change_to_eggs(self, at, *, legacy=False):
        self.system.apply_plan(PLAN, "p", MENU, {"restock_from_shopping": False})
        state = self.system.load_state(strict=True)
        event, = state["pending_stock"]
        if legacy:
            event.pop("persona_id")
            event.pop("meal_slot")
        fridge = kitchen_store.load_fridge(self.dir)
        fridge["ingredients"].append({"name": "鸡蛋", "quantity": 6, "unit": "个", "category": "蛋奶"})
        self.system.inventory_path().write_text(json.dumps(fridge, ensure_ascii=False), encoding="utf-8")
        _, changed = chat_schedule.update_menu_state(
            state, menu_key=f"{PLAN.date}::p", date_str=PLAN.date, persona_id="p", meal="晚餐",
            dish="蒸鸡蛋", ingredients=["鸡蛋"], method="蒸", now=at,
        )
        self.assertTrue(changed)
        self.system.save_state(state)
        return event["id"]

    def test_modified_meal_uses_new_stock_and_same_receipt_on_retry(self):
        identifier = self.change_to_eggs(datetime(2026, 11, 11, 18, 30))
        self.assertEqual(self.system.settle(datetime(2026, 11, 11, 18, 39)), 0)
        self.assertEqual(self.stock()["鸡蛋"], 6)
        closed = datetime(2026, 11, 11, 18, 40)
        with patch.object(self.system, "save_state", side_effect=OSError("cleanup failed")):
            with self.assertRaises(OSError):
                self.system.settle(closed)
        self.assertEqual(self.stock(), {"番茄": 3, "豆腐": 2, "鸡蛋": 4})
        self.assertIn(identifier, kitchen_store.load_fridge(self.dir)["stock_receipts"])
        self.assertEqual(self.system.settle(closed), 0)
        self.assertEqual(self.stock()["鸡蛋"], 4)

    def test_unambiguous_legacy_meal_follows_an_edit_before_meal_end(self):
        self.change_to_eggs(datetime(2026, 11, 11, 18, 30), legacy=True)
        self.assertEqual(self.system.settle(datetime(2026, 11, 11, 19)), 1)
        self.assertEqual(self.stock(), {"番茄": 3, "豆腐": 2, "鸡蛋": 4})

    def test_late_edit_to_legacy_menu_does_not_rewrite_an_ended_meal(self):
        self.change_to_eggs(datetime(2026, 11, 11, 18, 45), legacy=True)
        self.assertEqual(self.system.settle(datetime(2026, 11, 11, 19)), 1)
        self.assertEqual(self.stock(), {"番茄": 2, "豆腐": 1, "鸡蛋": 6})

    def test_ambiguous_legacy_meal_keeps_its_own_saved_ingredients(self):
        self.change_to_eggs(datetime(2026, 11, 11, 18, 30), legacy=True)
        state = self.system.load_state(strict=True)
        planned = next(row for row in state["log"] if row["source"] == "home")
        state["log"].append({**planned, "persona_id": "other"})
        self.system.save_state(state)
        self.assertEqual(self.system.settle(datetime(2026, 11, 11, 19)), 1)
        self.assertEqual(self.stock(), {"番茄": 2, "豆腐": 1, "鸡蛋": 6})

    def tracked_dinner(self):
        segment = item("18:10", "18:40", "做番茄豆腐汤配米饭", "厨房")
        segment.id = "dinner"
        plan = SimpleNamespace(date=PLAN.date, revision="meal-r1", has_schedule=True, timeline=(segment,))
        self.system.apply_plan(plan, "p", MENU, {"restock_from_shopping": False})
        return plan, segment

    def test_moved_dinner_waits_for_its_updated_end(self):
        plan, segment = self.tracked_dinner()
        self.save_plan(plan)
        self.assertEqual(self.system.settle(datetime(2026, 11, 11, 17)), 0)
        identifier = self.system.load_state()["pending_stock"][0]["id"]
        segment.start, segment.end, segment.id = "19:00", "19:30", "edited-dinner"
        plan.revision = "meal-r2"
        self.save_plan(plan)
        self.assertEqual(self.system.settle(datetime(2026, 11, 11, 18, 45)), 0)
        remaining, = self.system.load_state()["pending_stock"]
        self.assertEqual((remaining["id"], remaining["at"]), (identifier, "2026-11-11T19:30"))
        self.assertEqual(self.stock()["番茄"], 3)
        self.assertEqual(self.system.settle(datetime(2026, 11, 11, 19, 30)), 1)
        self.assertEqual(self.stock()["番茄"], 2)

    def test_moved_earlier_dinner_settles_before_its_old_end(self):
        plan, segment = self.tracked_dinner()
        segment.start, segment.end = "17:10", "17:40"
        self.save_plan(plan)
        self.assertEqual(self.system.settle(datetime(2026, 11, 11, 17, 40)), 1)
        self.assertEqual(self.stock()["豆腐"], 1)
        self.assertEqual(self.system.settle(datetime(2026, 11, 11, 18, 40)), 0)

    def test_original_meal_segment_wins_over_another_mention_of_its_dish(self):
        plan, segment = self.tracked_dinner()
        note = item("17:00", "17:10", "记下番茄豆腐汤配米饭的做法", "书房")
        note.id = "note"
        segment.start, segment.end = "19:00", "19:30"
        plan.timeline = (note, segment)
        self.save_plan(plan)
        self.assertEqual(self.system.settle(datetime(2026, 11, 11, 18, 40)), 0)
        self.assertEqual(self.stock()["番茄"], 3)
        self.assertEqual(self.system.settle(datetime(2026, 11, 11, 19, 30)), 1)

    def test_replacing_a_dinner_segment_with_another_activity_does_not_charge_stock(self):
        plan, segment = self.tracked_dinner()
        self.save_plan(plan)
        self.assertEqual(self.system.settle(datetime(2026, 11, 11, 17)), 0)
        segment.activity, segment.location = "在客厅看电影", "客厅"
        self.save_plan(plan)
        self.assertEqual(self.system.settle(datetime(2026, 11, 11, 19)), 0)
        self.assertEqual(self.system.load_state()["pending_stock"], [])
        self.assertEqual(self.stock(), {"番茄": 3, "豆腐": 2})

    def test_queued_dinner_waits_for_its_plan_before_settling(self):
        plan, segment = self.tracked_dinner()
        previous_segment = SimpleNamespace(**{**vars(segment), "id": "old-dinner"})
        previous = SimpleNamespace(date=plan.date, revision="previous", timeline=(previous_segment,))
        self.save_plan(previous)
        now = datetime(2026, 11, 11, 19)
        self.assertEqual(self.system.settle(now), 0)
        self.assertEqual(self.stock()["番茄"], 3)
        broken = self.dir / "plans.json"
        broken.write_bytes(b"{broken")
        with self.assertRaises(kitchen_store.KitchenDataError):
            self.system.settle(now)
        self.assertEqual(self.stock()["番茄"], 3)
        self.save_plan(plan)
        self.assertEqual(self.system.settle(now), 1)
        self.assertEqual(self.stock()["番茄"], 2)

    def test_retry_after_fridge_commit_neither_adds_nor_consumes_twice(self):
        self.system.apply_plan(PLAN, "p", MENU)
        now = datetime(2026, 11, 11, 19)
        pending = self.system.load_state()["pending_stock"]
        self.assertEqual(len({event["id"] for event in pending}), 2)
        with patch.object(self.system, "save_state", side_effect=OSError("cannot clear pending events")):
            with self.assertRaises(OSError):
                self.system.settle(now)
        self.assertEqual(self.stock()["番茄"], 2)
        committed = self.system.inventory_path().read_bytes()
        self.assertEqual(self.system.load_state()["pending_stock"], pending)
        reloaded = food.FoodSystem(self.dir, CATALOG)
        self.assertEqual(reloaded.settle(now), 0)
        self.assertEqual(self.system.inventory_path().read_bytes(), committed)
        self.assertEqual(reloaded.load_state()["pending_stock"], [])

    def test_failed_fridge_write_leaves_due_and_future_events_for_retry(self):
        self.system.apply_plan(PLAN, "p", MENU)
        before = self.system.inventory_path().read_bytes()
        pending = self.system.load_state()["pending_stock"]
        after_shop = datetime(2026, 11, 11, 18)
        with patch.object(self.system, "_write_inventory", side_effect=OSError("cannot write fridge")):
            with self.assertRaises(OSError):
                self.system.settle(after_shop)
        self.assertEqual(self.system.inventory_path().read_bytes(), before)
        self.assertEqual(self.system.load_state()["pending_stock"], pending)
        self.assertEqual(self.system.settle(after_shop), 1)
        self.assertEqual(self.system.load_state()["pending_stock"], [pending[1]])
        self.assertEqual(self.system.settle(datetime(2026, 11, 11, 19)), 1)

    def test_legacy_events_get_persistent_distinct_ids_before_commit(self):
        old = {"kind": "add", "at": "2026-11-11T17:50", "names": ["鸡蛋"]}
        self.system.save_state({"pending_stock": [dict(old), dict(old)]})
        now = datetime(2026, 11, 11, 19)
        save_state = self.system.save_state

        def fail_cleanup(state):
            if not state["pending_stock"]:
                raise OSError("cannot remove completed events")
            save_state(state)

        with patch.object(self.system, "save_state", side_effect=fail_cleanup):
            with self.assertRaises(OSError):
                self.system.settle(now)
        pending = self.system.load_state()["pending_stock"]
        self.assertEqual(len({event["id"] for event in pending}), 2)
        self.assertEqual(self.stock()["鸡蛋"], 12)
        self.assertEqual(self.system.settle(now), 0)
        self.assertEqual(self.stock()["鸡蛋"], 12)

    def test_unreadable_plan_stock_state_is_never_replaced(self):
        corrupted = b'{"pending_stock": [null]}'
        self.system.state_path().write_bytes(corrupted)
        before = self.system.inventory_path().read_bytes()
        with self.assertRaises(kitchen_store.KitchenDataError):
            self.system.settle(datetime(2026, 11, 11, 19))
        with self.assertRaises(kitchen_store.KitchenDataError):
            self.system.apply_plan(PLAN, "p", MENU)
        self.assertEqual(self.system.state_path().read_bytes(), corrupted)
        self.assertEqual(self.system.inventory_path().read_bytes(), before)

    def test_shopping_requests_wait_for_the_selected_personas_trip(self):
        before_shop = datetime(2026, 11, 11, 12)
        names = self.system.change_shopping_requests("p", before_shop, add=["河粉", "河粉", "椰浆", "腊肠"])
        self.assertEqual(names, ["河粉", "椰浆", "腊肠"])
        self.system.change_shopping_requests("p", before_shop, remove="椰浆")
        other = SimpleNamespace(
            date=PLAN.date, revision="r2", has_schedule=True,
            timeline=(item("13:00", "13:30", "去超市买菜", "超市"),),
        )
        self.system.apply_plan(other, "other", MENU)
        self.system.apply_plan(PLAN, "p", MENU)
        self.assertEqual(self.system.settle(datetime(2026, 11, 11, 14)), 0)
        self.assertEqual(self.system.shopping_requests("p"), ["河粉", "腊肠"])
        self.assertNotIn("河粉", self.stock())
        self.assertEqual(self.system.settle(datetime(2026, 11, 11, 18)), 1)
        self.assertEqual(self.system.shopping_requests("p"), [])
        self.assertGreater(self.stock()["河粉"], 0)
        self.assertEqual(self.stock()["腊肠"], 300)
        self.assertNotIn("椰浆", self.stock())
        purchase, = self.system.load_state()["shopping"]
        self.assertEqual(purchase["persona_id"], "p")
        self.assertEqual(purchase["items"].count("腊肠"), 1)
        self.assertIn("河粉", purchase["items"])

    def test_shopping_assignment_survives_fridge_write_failure(self):
        now = datetime(2026, 11, 11, 18)
        self.system.change_shopping_requests("p", datetime(2026, 11, 11, 12), add=["鱼露"])
        self.system.apply_plan(PLAN, "p", MENU)
        with patch.object(self.system, "_write_inventory", side_effect=OSError("fridge unavailable")):
            with self.assertRaises(OSError):
                self.system.settle(now)
        self.assertNotIn("鱼露", self.stock())
        self.assertEqual(self.system.load_state()["shopping"], [])
        self.assertIn("鱼露", self.system.load_state()["pending_stock"][0]["names"])
        with patch.object(self.system, "save_state", side_effect=OSError("cannot clear events")):
            with self.assertRaises(OSError):
                self.system.settle(now)
        self.assertEqual(self.stock()["鱼露"], 1)
        self.assertEqual(self.system.load_state()["shopping"], [])
        self.assertEqual(self.system.settle(now), 0)
        self.assertEqual(self.stock()["鱼露"], 1)
        self.assertEqual(len(self.system.load_state()["shopping"]), 1)

    def test_request_cannot_attach_to_a_trip_that_already_ended(self):
        requested_at = datetime(2026, 11, 11, 18)
        self.system.change_shopping_requests("p", requested_at, add=["青柠"])
        self.system.apply_plan(PLAN, "p", MENU)
        self.system.settle(requested_at)
        self.assertEqual(self.system.shopping_requests("p"), ["青柠"])
        self.assertNotIn("青柠", self.stock())
        self.assertEqual(self.system.settle(datetime(2026, 11, 11, 19)), 1)  # 晚餐结算
        future = SimpleNamespace(
            date="2026-11-12", revision="r3", has_schedule=True,
            timeline=(item("13:00", "13:30", "去超市买菜", "超市"),),
        )
        self.system.apply_plan(future, "p", MENU)
        self.assertEqual(self.system.settle(datetime(2026, 11, 12, 14)), 1)
        self.assertGreater(self.stock()["青柠"], 0)

    def test_rescheduled_purchase_waits_for_new_end_and_uses_new_ingredients(self):
        trip = item("17:00", "18:00", "在超市买腊肠", "超市")
        trip.id = "groceries"
        plan = SimpleNamespace(**{**vars(PLAN), "timeline": (trip,)})
        self.save_plan(plan)
        self.system.apply_plan(plan, "p", MENU)
        self.system.change_shopping_requests("p", datetime(2026, 11, 11, 12), add=["青柠"])
        trip.start, trip.end, trip.activity = "19:00", "19:30", "在超市买玉米"
        self.save_plan(plan)

        self.assertEqual(self.system.settle(datetime(2026, 11, 11, 18, 5)), 0)
        pending, = self.system.load_state()["pending_stock"]
        self.assertEqual(pending["at"], "2026-11-11T19:30")
        self.assertEqual(self.system.shopping_requests("p"), ["青柠"])
        self.assertNotIn("腊肠", self.stock())
        self.assertEqual(self.system.settle(datetime(2026, 11, 11, 19, 30)), 1)
        self.assertIn("玉米", self.stock())
        self.assertIn("青柠", self.stock())
        self.assertNotIn("腊肠", self.stock())

    def test_cancelled_store_stop_returns_already_assigned_requests_to_list(self):
        plan = SimpleNamespace(**{**vars(PLAN), "timeline": PLAN.timeline[:2]})
        self.save_plan(plan)
        self.system.apply_plan(plan, "p", MENU)
        self.system.change_shopping_requests("p", datetime(2026, 11, 11, 12), add=["鱼露"])
        now = datetime(2026, 11, 11, 18)
        before = self.system.inventory_path().read_bytes()
        with patch.object(self.system, "_write_inventory", side_effect=OSError("fridge unavailable")):
            with self.assertRaises(OSError):
                self.system.settle(now)
        event, = self.system.load_state()["pending_stock"]
        self.assertIn("鱼露", event["requested_items"])
        plan.timeline = (PLAN.timeline[0], item("17:25", "17:50", "回家休息", "客厅"))
        self.save_plan(plan)
        self.assertEqual(self.system.settle(now), 0)
        self.assertEqual(self.system.shopping_requests("p"), ["鱼露"])
        self.assertEqual(self.system.load_state()["pending_stock"], [])
        self.assertEqual(self.system.inventory_path().read_bytes(), before)

    def test_plan_read_error_defers_purchase_until_it_can_be_checked(self):
        self.save_plan(PLAN)
        self.system.apply_plan(PLAN, "p", MENU)
        before = self.system.state_path().read_bytes()
        (self.dir / "plans.json").write_bytes(b"{broken")
        with self.assertRaises(kitchen_store.KitchenDataError):
            self.system.settle(datetime(2026, 11, 11, 18))
        self.assertEqual(self.system.state_path().read_bytes(), before)
        self.assertNotIn("腊肠", self.stock())
        self.save_plan(PLAN)
        self.assertEqual(self.system.settle(datetime(2026, 11, 11, 18)), 1)

    def test_queued_trip_waits_for_publication_when_previous_revision_is_still_saved(self):
        previous = SimpleNamespace(**{**vars(PLAN), "timeline": (), "revision": "previous"})
        self.save_plan(previous)
        trip = item("17:00", "18:00", "在超市买腊肠", "超市")
        trip.id = "groceries"
        plan = SimpleNamespace(**{**vars(PLAN), "timeline": (trip,)})
        self.system.apply_plan(plan, "p", MENU)
        now = datetime(2026, 11, 11, 18)
        self.assertEqual(self.system.settle(now), 0)
        self.assertNotIn("腊肠", self.stock())
        self.assertEqual(len(self.system.load_state()["pending_stock"]), 1)
        self.save_plan(plan)
        self.assertEqual(self.system.settle(now), 1)
        self.assertIn("腊肠", self.stock())

    def test_edit_after_fridge_commit_keeps_purchases_when_retrying_cleanup(self):
        plan = SimpleNamespace(**{**vars(PLAN), "timeline": PLAN.timeline[:2]})
        self.save_plan(plan)
        self.system.apply_plan(plan, "p", MENU)
        self.system.change_shopping_requests("p", datetime(2026, 11, 11, 12), add=["鱼露"])
        now = datetime(2026, 11, 11, 18)
        save_state = self.system.save_state

        def fail_cleanup(state):
            if not state["pending_stock"]:
                raise OSError("cannot clear completed trip")
            save_state(state)

        with patch.object(self.system, "save_state", side_effect=fail_cleanup):
            with self.assertRaises(OSError):
                self.system.settle(now)
        self.assertEqual(self.stock()["鱼露"], 1)
        plan.timeline = ()
        self.save_plan(plan)
        self.assertEqual(self.system.settle(now), 0)
        self.assertEqual(self.stock()["鱼露"], 1)
        self.assertEqual(self.system.shopping_requests("p"), [])
        self.assertEqual(len(self.system.load_state()["shopping"]), 1)

    def test_shopping_forecast_checks_saved_future_plans_without_writing_stock_or_state(self):
        now = datetime(2026, 11, 11, 12)
        self.system.change_shopping_requests("p", now, add=["青柠"])
        self.assertEqual(self.system.shopping_status("p", now), (["青柠"], ""))
        trip = item("15:00", "15:30", "去超市买菜", "超市")
        trip.id = "groceries"
        plan = SimpleNamespace(date="2026-11-12", revision="r2", has_schedule=True, timeline=(trip,))
        self.system.apply_plan(plan, "p", MENU)
        self.assertEqual(self.system.shopping_status("p", now), (["青柠"], ""))
        self.save_plan(plan)
        self.assertEqual(self.system.shopping_status("p", now), (["青柠"], "2026-11-12T15:30"))
        self.assertEqual(self.system.shopping_status("other", now), ([], ""))
        before = self.system.state_path().read_bytes()
        trip.start, trip.end = "17:30", "18:00"
        self.save_plan(plan)
        self.assertEqual(self.system.shopping_status("p", now), (["青柠"], "2026-11-12T18:00"))
        (self.dir / "plans.json").write_bytes(b"{broken")
        self.assertEqual(self.system.shopping_status("p", now), (["青柠"], None))
        plan.timeline = ()
        self.save_plan(plan)
        self.assertEqual(self.system.shopping_status("p", now), (["青柠"], ""))
        self.assertEqual(self.system.state_path().read_bytes(), before)
        self.assertNotIn("青柠", self.stock())

    def test_forecast_still_shows_requests_if_a_staged_trip_moves_later(self):
        trip = item("17:00", "18:00", "去超市买菜", "超市")
        trip.id = "groceries"
        plan = SimpleNamespace(**{**vars(PLAN), "timeline": (trip,)})
        self.save_plan(plan)
        self.system.apply_plan(plan, "p", MENU)
        self.system.change_shopping_requests("p", datetime(2026, 11, 11, 12), add=["鱼露"])
        now = datetime(2026, 11, 11, 18)
        with patch.object(self.system, "_write_inventory", side_effect=OSError("fridge unavailable")):
            with self.assertRaises(OSError):
                self.system.settle(now)
        trip.start, trip.end = "19:00", "19:30"
        self.save_plan(plan)
        self.assertEqual(self.system.settle(now), 0)
        self.assertEqual(self.system.shopping_status("p", now), (["鱼露"], "2026-11-11T19:30"))
        self.assertNotIn("鱼露", self.stock())


if __name__ == "__main__":
    unittest.main()
