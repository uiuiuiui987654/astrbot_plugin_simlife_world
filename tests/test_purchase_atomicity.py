"""An immediate purchase must never persist a debit without its items."""

import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from astrbot_plugin_simlife_world.core import goods, money


class ImmediatePurchaseAtomicity(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        money.add(self.root, "p", 100, "初始")

    def test_every_persisted_purchase_state_contains_all_items(self):
        saved = []
        real_write = money.atomic_write_json
        def record(path, payload):
            saved.append(deepcopy(payload["wallets"]["p"]))
            real_write(path, payload)
        with patch.object(money, "atomic_write_json", side_effect=record):
            result = goods.purchase(self.root, "p", "milk_tea", 3)
        self.assertTrue(result["ok"])
        self.assertTrue(saved)
        for wallet in saved:
            self.assertEqual(wallet["balance"], 55)
            self.assertEqual(len(wallet["possessions"]), 3)
            self.assertEqual(wallet["transactions"][-1]["amount"], -45)

    def test_storage_error_leaves_existing_wallet_unchanged(self):
        before = (self.root / "money.json").read_bytes()
        with patch.object(money, "atomic_write_json", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                goods.purchase(self.root, "p", "milk_tea", 2)
        self.assertEqual((self.root / "money.json").read_bytes(), before)

    def test_invalid_item_metadata_cannot_leave_a_committed_debit(self):
        class BrokenName:
            def __str__(self):
                raise ValueError("invalid book metadata")
        item = dict(goods.find_goods("milk_tea"), book_id=BrokenName())
        before = (self.root / "money.json").read_bytes()
        with patch.object(goods, "find_goods", return_value=item):
            with self.assertRaises(ValueError):
                goods.purchase(self.root, "p", "milk_tea", 2)
        self.assertEqual((self.root / "money.json").read_bytes(), before)

    def test_insufficient_balance_leaves_wallet_byte_identical(self):
        before = (self.root / "money.json").read_bytes()
        result = goods.purchase(self.root, "p", "headphones", 5)
        self.assertFalse(result["ok"])
        self.assertEqual((self.root / "money.json").read_bytes(), before)
