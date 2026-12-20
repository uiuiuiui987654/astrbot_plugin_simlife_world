"""Pending actions remain retryable across transient reads and legacy files."""

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from astrbot_plugin_simlife_world.core import money, view_state
from astrbot_plugin_simlife_world.core.interaction import InteractionService
from astrbot_plugin_simlife_world.core.mixins.user_commands import UserCommandsMixin
from astrbot_plugin_simlife_world.core.view_api import LifeViewAPI


def queue(plans, kind, persona="a"):
    return view_state.queue_pending_action(
        plans, persona=persona, kind=kind, label=f"待处理 {kind}", source=f"{kind} 请求",
    )


@pytest.mark.parametrize("raw", [
    b"{broken", b"\xff", b"[]", b"{}", b'{"actions": {}}', b'{"actions": [null]}',
])
def test_malformed_pending_file_is_never_replaced(tmp_path, raw):
    plans = tmp_path / "plans.json"
    store = view_state.pending_actions_path(plans)
    store.write_bytes(raw)
    for operation in (
        lambda: view_state.load_pending_actions(plans),
        lambda: queue(plans, "gift"),
        lambda: view_state.pop_pending_action(plans, "pa-old001"),
        lambda: view_state.clear_pending_actions(plans, "a"),
    ):
        with pytest.raises(view_state.PendingActionDataError, match="待处理记录"):
            operation()
        assert store.read_bytes() == raw


def test_transient_read_failure_preserves_pending_actions_for_all_roles(tmp_path, monkeypatch):
    plans = tmp_path / "plans.json"
    store = view_state.pending_actions_path(plans)
    a = queue(plans, "money")
    b = queue(plans, "gift", persona="b")
    money.add(tmp_path, "a", 100, "测试收入")
    money.set_goal(tmp_path, "a", "台灯", 10)
    original = store.read_bytes()
    read_text = Path.read_text

    def fail_read(path, *args, **kwargs):
        if path == store:
            raise PermissionError(path)
        return read_text(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_text", fail_read)
        with pytest.raises(view_state.PendingActionDataError) as raised:
            view_state.queue_goal_wish(plans, "a", now=datetime.now())
        assert str(tmp_path) not in str(raised.value)
        with pytest.raises(view_state.PendingActionDataError):
            queue(plans, "gift")
        assert store.read_bytes() == original
    assert view_state.load_pending_actions(plans, "a") == [a]
    assert view_state.load_pending_actions(plans, "b") == [b]
    assert money.snapshot(tmp_path, "a")["goal"]["requested_at"] == ""
    assert view_state.queue_goal_wish(plans, "a", now=datetime.now())["queued"]


@pytest.fixture
def api(tmp_path):
    plugin = SimpleNamespace(
        data_dir=tmp_path, config={}, timezone=timezone.utc,
        user_states=SimpleNamespace(snapshot=lambda now: {"sleeping": False}),
    )
    endpoint = LifeViewAPI(plugin)
    today = datetime.now(timezone.utc).date().isoformat()
    endpoint.plans_path.write_text(json.dumps({"plans": {"today": {
        "date": today, "persona_id": "a", "mood": "平静",
        "timeline": [{"start": "00:00", "end": "24:00", "activity": "读书", "location": "客厅"}],
    }}}), encoding="utf-8")
    return endpoint


def test_panel_keeps_schedule_and_recovers_after_pending_file_is_readable(api):
    plans = api.plans_path
    store = view_state.pending_actions_path(plans)
    gift = queue(plans, "gift")
    raw = store.read_bytes()
    store.write_bytes(b"{broken")
    failed = api.dispatch("state", "GET", {"persona": "a"}, {})
    assert failed["ok"] and failed["now"]["activity"] == "读书"
    assert failed["pending_actions"] == []
    assert "待处理记录" in failed["pending_actions_error"]
    with pytest.raises(view_state.PendingActionDataError):
        api.dispatch("gift/dismiss", "POST", {"persona": "a"}, {"id": gift["id"]})
    assert store.read_bytes() == b"{broken"

    store.write_bytes(b"\xef\xbb\xbf" + raw)
    restored = api.dispatch("state", "GET", {"persona": "a"}, {})
    assert restored["pending_actions"] == [gift]
    assert "pending_actions_error" not in restored


def test_gift_command_leaves_money_and_wish_and_uses_panel_service(api, monkeypatch):
    plans = api.plans_path
    finance = [queue(plans, kind) for kind in ("money", "wish")]
    view_state.queue_pending_action(
        plans, persona="a", label="把书递给她", source="给你一本书",
    )

    async def immediate(function, *args, **kwargs):
        return function(*args, **kwargs)

    async def resolve(_umo):
        return SimpleNamespace(id="a")

    monkeypatch.setattr(asyncio, "to_thread", immediate)
    commands = UserCommandsMixin()
    commands.data_dir = plans.parent
    commands.view_api = api
    commands.personas = SimpleNamespace(resolve=resolve)
    commands._interaction_settings = lambda: {"enable": True}
    event = SimpleNamespace(unified_msg_origin="private:a", plain_result=str)

    async def accept():
        return [text async for text in commands._do_accept_pending_gift(event)]

    with pytest.raises(StopIteration) as first:
        accept().send(None)
    assert "已把书递给她" in first.value.value[0]
    assert view_state.load_pending_actions(plans, "a") == finance
    request, = InteractionService(plans.parent).pending()
    assert request["id"].startswith("it-gift-")
    assert (request["persona"], request["action"], request["item_name"]) == ("a", "give", "书")
    with pytest.raises(StopIteration) as second:
        accept().send(None)
    assert "观察窗确认" in second.value.value[0]
    assert view_state.load_pending_actions(plans, "a") == finance
