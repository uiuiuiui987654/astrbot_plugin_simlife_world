import tempfile
import json
import unittest
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from astrbot_plugin_simlife_world.core import delivery, goods, life_memory, money

NOW = datetime(2026, 11, 17, 12)
LATER = NOW + timedelta(minutes=5)


class DeliveryPurchaseAtomicity(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        money.add(self.root, "p", 100, "初始", at=NOW)

    def buy(self):
        return goods.purchase(self.root, "p", "milk_tea", 2, at=NOW, delivery_minutes=3)

    def test_every_committed_debit_contains_its_pending_order(self):
        saved = []
        write = money._save
        def capture(path, payload):
            saved.append(deepcopy(payload["wallets"]["p"]))
            write(path, payload)
        with patch.object(money, "_save", side_effect=capture):
            result = self.buy()
        self.assertTrue(result["ok"])
        self.assertTrue(saved)
        for wallet in saved:
            self.assertEqual(wallet["balance"], 70)
            self.assertEqual(wallet["delivery_orders"][0]["id"], result["order"]["id"])
            self.assertEqual(wallet["possessions"], [])

    def test_invalid_order_metadata_never_commits_payment(self):
        class BrokenName:
            def __str__(self):
                raise ValueError("bad metadata")
        before = (self.root / "money.json").read_bytes()
        item = dict(goods.find_goods("milk_tea"), book_id=BrokenName())
        with patch.object(goods, "find_goods", return_value=item):
            with self.assertRaises(ValueError):
                self.buy()
        self.assertEqual((self.root / "money.json").read_bytes(), before)
        self.assertEqual(delivery.list_orders(self.root, "p"), [])

    def test_wallet_failure_leaves_no_charge_or_order(self):
        before = (self.root / "money.json").read_bytes()
        with patch.object(money, "_save", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.buy()
        self.assertEqual((self.root / "money.json").read_bytes(), before)
        self.assertEqual(delivery.list_orders(self.root, "p"), [])

    def test_new_order_lifecycle_does_not_require_legacy_queue_writes(self):
        with patch.object(delivery, "_save", side_effect=OSError("legacy queue unavailable")):
            result = self.buy()
            self.assertEqual(delivery.list_orders(self.root, "p")[0]["id"], result["order"]["id"])
            self.assertEqual(delivery.deliver_due(self.root, "p", NOW), [])
            self.assertEqual(len(delivery.deliver_due(self.root, "p", LATER)), 1)
        self.assertEqual(len(money.possessions(self.root, "p")), 2)
        self.assertEqual(delivery.list_orders(self.root, "p"), [])
        self.assertEqual(len(delivery.recent_delivered(self.root, "p", now=LATER)), 1)
        self.assertEqual(delivery.deliver_due(self.root, "p", LATER), [])

    def test_new_delivery_failure_preserves_pending_order(self):
        self.buy()
        before = (self.root / "money.json").read_bytes()
        with patch.object(money, "_save", side_effect=OSError("wallet full")):
            with self.assertRaises(OSError):
                delivery.deliver_due(self.root, "p", LATER)
        self.assertEqual((self.root / "money.json").read_bytes(), before)
        self.assertEqual(len(delivery.list_orders(self.root, "p")), 1)
        self.assertEqual(delivery.recent_delivered(self.root, "p", now=LATER), [])
        delivery.deliver_due(self.root, "p", LATER)
        self.assertEqual(len(money.possessions(self.root, "p")), 2)

    def test_legacy_and_new_orders_arrive_and_enter_life_memory(self):
        legacy = delivery.place_order(self.root, "p", goods.find_goods("chips"), 1, 10, now=NOW, minutes=0)
        new = self.buy()["order"]
        self.assertEqual({o["id"] for o in delivery.list_orders(self.root, "p")}, {legacy["id"], new["id"]})
        delivery.deliver_due(self.root, "p", LATER)
        self.assertEqual(len(delivery.recent_delivered(self.root, "p", now=LATER)), 2)
        memories = life_memory._store_items(self.root, "p", NOW.date().isoformat())
        self.assertEqual(sum(item["kind"] == "delivery" for item in memories), 2)
        self.assertEqual(len(money.possessions(self.root, "p")), 3)
        self.assertEqual(delivery.list_orders(self.root, "other"), [])

    def test_history_limit_keeps_latest_arrival_and_all_pending_orders(self):
        arriving = self.buy()["order"]
        pending = goods.purchase(self.root, "p", "milk_tea", at=NOW, delivery_minutes=1440)["order"]
        path = self.root / "money.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["wallets"]["p"]["delivery_orders"].extend(
            {**arriving, "id": f"old-{i}", "delivered_at": NOW.isoformat(timespec="seconds")}
            for i in range(60)
        )
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        delivery.deliver_due(self.root, "p", LATER)
        completed = money.delivery_orders(self.root, "p", delivered=True)
        self.assertEqual(len(completed), 60)
        self.assertEqual(completed[-1]["id"], arriving["id"])
        self.assertEqual([o["id"] for o in delivery.list_orders(self.root, "p")], [pending["id"]])

    def test_insufficient_balance_creates_neither_order_nor_debit(self):
        money.spend(self.root, "p", 95, "其他消费", at=NOW)
        before = (self.root / "money.json").read_bytes()
        self.assertFalse(self.buy()["ok"])
        self.assertEqual((self.root / "money.json").read_bytes(), before)
        self.assertEqual(delivery.list_orders(self.root, "p"), [])
