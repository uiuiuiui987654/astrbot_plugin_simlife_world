"""Owned assets are durable; recent-item summaries cannot be inventory indexes."""

import asyncio
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from astrbot_plugin_simlife_world.core import books, delivery, goods, money
from astrbot_plugin_simlife_world.core.mixins.user_commands import UserCommandsMixin

NOW = datetime(2026, 11, 17, 12)


class InventoryRetention(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.book = books.load_books()[0]
        self.old = [{"id": f"old-{i}", "name": f"旧物{i}", "category": "居家", "price": 1} for i in range(100)]
        self.old[0].update(room="书房", place={"x": 0.3, "y": 0.5}, custom="keep")
        self.old[1] = {"id": "milk_tea", "name": "奶茶", "category": "饮品", "price": 15}
        self.old[2] = {"id": "old-book", "name": self.book["title"], "book_id": self.book["id"], "category": "书籍", "price": 20}
        self.seed("p")

    def seed(self, persona):
        money.add(self.root, persona, 1000, "初始", at=NOW)
        path = self.root / "money.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["wallets"][persona]["possessions"] = self.old
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    def assert_kept(self, added):
        items = money.possessions(self.root, "p")
        self.assertEqual(items[:100], self.old)
        self.assertEqual(len(items), 100 + added)

    def test_direct_add_keeps_older_placed_items(self):
        money.add_possession(self.root, "p", {"id": "new", "name": "新物品"}, at=NOW)
        self.assert_kept(1)

    def test_immediate_purchase_keeps_all_existing_assets(self):
        result = goods.purchase(self.root, "p", "milk_tea", 5, at=NOW)
        self.assertTrue(result["ok"])
        self.assertEqual(result["balance"], 925)
        self.assert_kept(5)

    def test_wish_fulfillment_keeps_existing_assets(self):
        money.set_goal(self.root, "p", "新相机", 50, at=NOW)
        self.assertTrue(money.fulfill_goal(self.root, "p", at=NOW)["ok"])
        self.assert_kept(1)

    def test_delivery_arrival_keeps_existing_assets(self):
        goods.purchase(self.root, "p", "milk_tea", 2, at=NOW, delivery_minutes=3)
        self.assertEqual(len(delivery.deliver_due(self.root, "p", NOW + timedelta(minutes=4))), 1)
        self.assert_kept(2)

    def test_snapshot_can_request_all_items_without_expanding_chat_summary(self):
        self.assertEqual(len(money.snapshot(self.root, "p")["possessions"]), 10)
        self.assertEqual(len(money.snapshot(self.root, "p", possession_limit=None)["possessions"]), 100)
        self.assertEqual(money.snapshot(self.root, "p", possession_limit=0)["possessions"], [])
        self.assert_kept(0)

    def test_old_consumable_is_found_and_consumed_once(self):
        result = goods.use_item(self.root, "p", "milk_tea", at=NOW)
        self.assertTrue(result["ok"])
        self.assertTrue(result["consumed"])
        self.assertEqual(money.possessions(self.root, "p"), self.old[:1] + self.old[2:])

    def test_panel_state_and_wallet_include_old_items_and_books(self):
        # Construct the route dispatcher directly; no server or browser starts.
        from tests.test_view_routes import panel_server
        api = panel_server.make_api(self.root)
        self.seed(panel_server.PERSONA)
        params = {"persona": panel_server.PERSONA}
        state = api.dispatch("state", "GET", params, {})
        self.assertEqual(len(state["money"]["possessions"]), 100)
        self.assertTrue(any(book["id"] == self.book["id"] for book in state["bookshelf"]))
        wallet = api.dispatch("wallet", "GET", params, {})["wallet"]
        self.assertEqual(len(wallet["possessions"]), 100)

    def test_commands_find_old_books_and_explain_item_summary(self):
        plugin = UserCommandsMixin()
        plugin.data_dir = self.root
        plugin.personas = SimpleNamespace(resolve=AsyncMock(return_value=SimpleNamespace(id="p")))
        plugin._money_settings = lambda: {}
        event = SimpleNamespace(unified_msg_origin="test", plain_result=lambda text: text)
        books.add_note(self.root, "p", self.book["id"], "旧书笔记仍在")
        async def collect(method):
            return "\n".join([reply async for reply in method(event)])
        shelf = asyncio.run(collect(plugin._do_show_bookshelf))
        notes = asyncio.run(collect(plugin._do_show_reading_notes))
        inventory = asyncio.run(collect(plugin._do_show_possessions))
        self.assertIn(self.book["title"], shelf)
        self.assertIn("旧书笔记仍在", notes)
        self.assertIn("100", inventory)
        self.assertIn("背包", inventory)
