"""Unreadable wallets must not turn into zero balances or replacement files."""

import asyncio
import json
from datetime import timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from astrbot_plugin_simlife_world.core import money, view_api


OPERATIONS = [
    lambda path: money.snapshot(path, "p"),
    lambda path: money.add(path, "p", 20, "零花钱"),
    lambda path: money.spend(path, "p", 1, "购买"),
    lambda path: money.add_possession(path, "p", {"id": "book", "name": "书"}),
    lambda path: money.receive_delivery(path, "p", "order-1", {"id": "book"}, 2),
    lambda path: money.backfill_placements(path),
]


@pytest.mark.parametrize("raw", [
    b"{broken", b"\xff", b"[]", b"null", b"{}",
    b'{"wallets": []}', b'{"wallets": {"p": null}}',
])
def test_invalid_data_blocks_reads_and_writes_without_replacing_file(tmp_path, raw):
    path = tmp_path / "money.json"
    path.write_bytes(raw)
    with patch.object(money, "_save") as save:
        for operation in OPERATIONS:
            with pytest.raises(money.WalletDataError):
                operation(tmp_path)
        save.assert_not_called()
    assert path.read_bytes() == raw


@pytest.mark.parametrize("failure", [PermissionError("private path"), OSError("disk error")])
def test_temporary_read_failure_preserves_assets_orders_and_other_personas(tmp_path, failure):
    path = tmp_path / "money.json"
    content = {"wallets": {
        "p": {"balance": 123, "possessions": [{"id": "old-item"}],
              "delivery_orders": [{"id": "pending"}],
              "received_deliveries": {"order-1": "2026-11-18T08:00:00"}},
        "other": {"balance": 456},
    }}
    original = json.dumps(content).encode("utf-8")
    path.write_bytes(original)
    with patch.object(Path, "read_text", side_effect=failure), patch.object(money, "_save") as save:
        for operation in OPERATIONS:
            with pytest.raises(money.WalletDataError):
                operation(tmp_path)
        save.assert_not_called()
    assert path.read_bytes() == original
    assert money.balance(tmp_path, "p") == 123
    assert money.balance(tmp_path, "other") == 456


def test_missing_file_initializes_and_legacy_optional_fields_still_work(tmp_path):
    assert money.balance(tmp_path, "p") == 0
    assert not (tmp_path / "money.json").exists()
    money.add(tmp_path, "p", 10, "零花钱")
    assert money.balance(tmp_path, "p") == 10
    (tmp_path / "money.json").write_text('{"wallets": {"p": {"balance": 12}}}', encoding="utf-8")
    money.add(tmp_path, "p", 3, "零花钱")
    assert money.snapshot(tmp_path, "p")["balance"] == 15


def test_wallet_api_reports_data_failure_without_exposing_paths(tmp_path):
    path = tmp_path / "money.json"
    path.write_bytes(b"{broken")
    plugin = SimpleNamespace(data_dir=tmp_path, timezone=timezone.utc)
    api = view_api.LifeViewAPI(plugin)
    request = SimpleNamespace(query={"persona": "p"}, method="GET")
    with patch.object(view_api, "request", request):
        result = asyncio.run(api.handle("wallet"))
    assert result["ok"] is False
    assert "钱包数据读取失败" in result["error"]
    assert str(tmp_path) not in result["error"]
    assert "wallet" not in result
    assert path.read_bytes() == b"{broken"
