"""Recover arrival retries without duplicating already credited assets."""
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from astrbot_plugin_simlife_world.core import delivery, goods, money

NOW = datetime(2026, 11, 17, 12)


class DeliveryRecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        money.add(self.root, "p", 100, "初始", at=NOW)
        self.item = goods.find_goods("milk_tea")

    def order(self, quantity=2, persona="p"):
        return delivery.place_order(self.root, persona, self.item, quantity, 15 * quantity, now=NOW, minutes=0)

    def test_order_save_failure_can_retry_without_duplicate_assets(self):
        order = self.order()
        with patch.object(delivery, "_save", side_effect=OSError("queue save failed")):
            with self.assertRaises(OSError):
                delivery.deliver_due(self.root, "p", NOW)
        self.assertEqual(len(money.possessions(self.root, "p")), 2)
        self.assertEqual([o["id"] for o in delivery.list_orders(self.root, "p")], [order["id"]])
        arrived = delivery.deliver_due(self.root, "p", NOW)
        self.assertEqual(len(arrived), 1)
        self.assertEqual(len(money.possessions(self.root, "p")), 2)
        self.assertEqual(delivery.list_orders(self.root, "p"), [])
        self.assertEqual(len(delivery.recent_delivered(self.root, "p", now=NOW)), 1)
        self.assertEqual(delivery.deliver_due(self.root, "p", NOW), [])

    def test_receipt_survives_consuming_all_items_before_retry(self):
        self.order(1)
        with patch.object(delivery, "_save", side_effect=OSError("queue save failed")):
            with self.assertRaises(OSError):
                delivery.deliver_due(self.root, "p", NOW)
        self.assertTrue(goods.use_item(self.root, "p", "milk_tea", at=NOW)["consumed"])
        delivery.deliver_due(self.root, "p", NOW)
        self.assertEqual(money.possessions(self.root, "p"), [])

    def test_second_item_conversion_failure_keeps_the_entire_batch_pending(self):
        self.order(3)
        before = (self.root / "money.json").read_bytes()
        make_entry = money._possession_entry
        calls = 0
        def fail_second(*args):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise ValueError("invalid item")
            return make_entry(*args)
        with patch.object(money, "_possession_entry", side_effect=fail_second):
            with self.assertRaises(ValueError):
                delivery.deliver_due(self.root, "p", NOW)
        self.assertEqual((self.root / "money.json").read_bytes(), before)
        self.assertEqual(len(delivery.list_orders(self.root, "p")), 1)
        delivery.deliver_due(self.root, "p", NOW)
        self.assertEqual(len(money.possessions(self.root, "p")), 3)

    def test_wallet_save_failure_does_not_remove_order_or_credit_items(self):
        self.order()
        before = (self.root / "money.json").read_bytes()
        with patch.object(money, "_save", side_effect=OSError("wallet save failed")):
            with self.assertRaises(OSError):
                delivery.deliver_due(self.root, "p", NOW)
        self.assertEqual((self.root / "money.json").read_bytes(), before)
        self.assertEqual(len(delivery.list_orders(self.root, "p")), 1)
        delivery.deliver_due(self.root, "p", NOW)
        self.assertEqual(len(money.possessions(self.root, "p")), 2)

    def test_failure_on_later_order_does_not_replay_the_earlier_order(self):
        self.order(1)
        self.order(2)
        write = money._save
        calls = 0
        def fail_second(*args):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("second order failed")
            write(*args)
        with patch.object(money, "_save", side_effect=fail_second):
            with self.assertRaises(OSError):
                delivery.deliver_due(self.root, "p", NOW)
        self.assertEqual(len(money.possessions(self.root, "p")), 1)
        delivery.deliver_due(self.root, "p", NOW)
        self.assertEqual(len(money.possessions(self.root, "p")), 3)
        self.assertEqual(len(delivery.recent_delivered(self.root, "p", now=NOW)), 2)

    def test_retry_keeps_original_arrival_time(self):
        self.order(1)
        with patch.object(delivery, "_save", side_effect=OSError("queue save failed")):
            with self.assertRaises(OSError):
                delivery.deliver_due(self.root, "p", NOW)
        later = NOW + timedelta(hours=1)
        delivery.deliver_due(self.root, "p", later)
        entry = delivery.recent_delivered(self.root, "p", now=later)[0]
        self.assertEqual(entry["delivered_at"], NOW.isoformat(timespec="seconds"))

    def test_receipts_are_scoped_to_the_persona(self):
        for persona in ("p", "other"):
            money.receive_delivery(self.root, persona, "shared-id", self.item, 2, at=NOW)
            money.receive_delivery(self.root, persona, "shared-id", self.item, 2, at=NOW)
            self.assertEqual(len(money.possessions(self.root, persona)), 2)
        self.assertEqual(money.balance(self.root, "p"), 100)

    def test_simultaneous_arrival_checks_only_grant_one_batch(self):
        self.order(3)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: delivery.deliver_due(self.root, "p", NOW), range(2)))
        self.assertEqual(sum(len(result) for result in results), 1)
        self.assertEqual(len(money.possessions(self.root, "p")), 3)
