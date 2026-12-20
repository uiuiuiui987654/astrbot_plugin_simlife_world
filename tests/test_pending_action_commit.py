"""Pending gifts and wallet actions survive failures without applying twice."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from astrbot_plugin_simlife_world.core import affection, money, view_state
from astrbot_plugin_simlife_world.core.interaction import InteractionService
from astrbot_plugin_simlife_world.core.view_routes.context import RouteContext
from astrbot_plugin_simlife_world.core.view_routes.home import HomeRoutes


@pytest.fixture
def panel(tmp_path):
    routes = HomeRoutes()
    routes.plans_path = tmp_path / "plans.json"
    routes.plugin = SimpleNamespace(config={})
    return routes


def prepare(panel, kind):
    return view_state.queue_pending_action(
        panel.plans_path, persona="a", label="把书递给月月", source="test",
        kind=kind, amount=10,
    )["id"]


def accept(panel, action_id, *, persona="a", **payload):
    return panel._post_gift_accept(RouteContext(
        "gift/accept", "POST", datetime.now(), persona, {},
        {"id": action_id, **payload}, actual={"persona": persona, "now": {"kind": "home"}},
    ))


@pytest.mark.parametrize("amount", [0, -3, 100001, "abc", "nan", "inf", 10 ** 400])
def test_invalid_amount_does_not_consume_action(panel, tmp_path, amount):
    action_id = prepare(panel, "money")
    assert accept(panel, action_id, amount=amount)["ok"] is False
    assert view_state.load_pending_actions(panel.plans_path, "a")[0]["id"] == action_id
    assert money.balance(tmp_path, "a") == 0
    assert accept(panel, action_id, amount=9)["amount"] == 9


def test_duplicate_money_requests_share_one_transaction(panel, tmp_path, monkeypatch):
    action_id = prepare(panel, "money")
    with monkeypatch.context() as patch:
        def fail(*args, **kwargs):
            raise OSError("pending file unavailable")

        patch.setattr(view_state, "pop_pending_action", fail)
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: accept(panel, action_id, amount=35), range(4)))
    assert all(result["ok"] and result["amount"] == 35 for result in results)
    assert view_state.load_pending_actions(panel.plans_path, "a")
    assert accept(panel, action_id, persona="b")["ok"] is False
    assert accept(panel, action_id, amount=99)["amount"] == 35
    assert accept(panel, action_id)["amount"] == 35
    assert view_state.load_pending_actions(panel.plans_path, "a") == []
    assert [entry["amount"] for entry in money.snapshot(tmp_path, "a")["transactions"]] == [35]
    assert affection.snapshot(tmp_path, "a")["score"] == 2


def test_wish_survives_insufficient_funds_and_wallet_write_failure(panel, tmp_path, monkeypatch):
    goal = money.set_goal(tmp_path, "a", "台灯", 100)["goal"]
    action_id = view_state.queue_pending_action(
        panel.plans_path, persona="a", label="实现月月的愿望：台灯",
        source="已经攒够了", kind="wish", amount=100, goal_id=goal["id"],
    )["id"]
    assert "还没攒够" in accept(panel, action_id)["error"]
    money.add(tmp_path, "a", 120, "测试收入")
    with monkeypatch.context() as patch:
        def fail(*args, **kwargs):
            raise OSError("wallet write failed")

        patch.setattr(money, "_save", fail)
        with pytest.raises(OSError):
            accept(panel, action_id)
    assert view_state.load_pending_actions(panel.plans_path, "a")[0]["id"] == action_id
    assert money.balance(tmp_path, "a") == 120
    assert accept(panel, action_id)["goal"]["fulfilled"] is True
    assert accept(panel, action_id)["amount"] == 100
    assert money.balance(tmp_path, "a") == 20
    assert len(money.possessions(tmp_path, "a")) == 1
    assert affection.snapshot(tmp_path, "a")["score"] == 6


@pytest.mark.parametrize("remove_goal", [False, True])
def test_old_wish_cannot_spend_after_goal_was_replaced_or_cleared(panel, tmp_path, remove_goal):
    now = datetime.now()
    money.add(tmp_path, "a", 120, "测试收入")
    original = money.set_goal(tmp_path, "a", "台灯", 100, at=now)["goal"]
    assert view_state.queue_goal_wish(panel.plans_path, "a", now=now)["queued"]
    old, = view_state.load_pending_actions(panel.plans_path, "a")
    if remove_goal:
        money.clear_goal(tmp_path, "a")
    else:
        replacement = money.set_goal(tmp_path, "a", "台灯", 100, at=now)["goal"]
        assert replacement["id"] != original["id"]
    result = accept(panel, old["id"])
    assert result["ok"] is False and result["stale"]
    assert money.balance(tmp_path, "a") == 120
    assert view_state.load_pending_actions(panel.plans_path, "a") == []
    assert affection.snapshot(tmp_path, "a")["score"] == 0


def test_current_wish_replaces_stale_button_and_keeps_other_pending_actions(panel, tmp_path):
    now = datetime.now()
    money.add(tmp_path, "a", 120, "测试收入")
    money.set_goal(tmp_path, "a", "台灯", 10, at=now)
    assert view_state.queue_goal_wish(panel.plans_path, "a", now=now, automatic=True)["queued"]
    old, = view_state.load_pending_actions(panel.plans_path, "a")
    gift_id = prepare(panel, "gift")
    goal = money.set_goal(tmp_path, "a", "书架", 20, at=now)["goal"]
    assert view_state.queue_goal_wish(panel.plans_path, "a", now=now)["queued"]
    assert not view_state.queue_goal_wish(panel.plans_path, "a", now=now, automatic=True)["queued"]
    gift, wish = view_state.load_pending_actions(panel.plans_path, "a")
    assert gift["id"] == gift_id
    assert wish["goal_id"] == goal["id"]
    assert accept(panel, old["id"])["ok"] is False
    assert accept(panel, wish["id"])["amount"] == 20
    assert money.balance(tmp_path, "a") == 100


@pytest.mark.parametrize("created_after_button", [False, True])
def test_old_data_uses_caption_price_and_timestamps(panel, tmp_path, created_after_button):
    now = datetime.now() - timedelta(seconds=5)
    created = now + timedelta(seconds=1 if created_after_button else -1)
    name = "一盏用来看书和写日记的长臂阅读台灯"
    (tmp_path / "money.json").write_text(json.dumps({"wallets": {"a": {
        "balance": 120,
        "goal": {"name": name, "target": 100, "created_at": created.isoformat()},
    }}}), encoding="utf-8")
    action = view_state.queue_pending_action(
        panel.plans_path, persona="a", label=f"实现一位名字较长的角色的愿望：{name}",
        source="已经攒够了", kind="wish", amount=100, reason=f"攒钱买{name}", now=now,
    )
    result = accept(panel, action["id"])
    assert result["ok"] is not created_after_button
    assert money.balance(tmp_path, "a") == (120 if created_after_button else 20)


def test_gift_queue_failure_and_retry_during_processing(panel, tmp_path, monkeypatch):
    action_id = prepare(panel, "gift")
    monkeypatch.setattr(view_state, "build_interaction_request", lambda path, payload, **kwargs: dict(payload))
    with monkeypatch.context() as patch:
        def fail(*args, **kwargs):
            raise OSError("request write failed")

        patch.setattr(view_state, "write_interaction_request", fail)
        with pytest.raises(OSError):
            accept(panel, action_id)
    assert view_state.load_pending_actions(panel.plans_path, "a")[0]["id"] == action_id

    service = InteractionService(tmp_path)
    with monkeypatch.context() as patch:
        patch.setattr(view_state, "pop_pending_action", fail)
        result = accept(panel, action_id)
        queued, = service.pending()
        assert queued["id"] == result["id"]
        assert queued["persona"] == "a"
        assert service.claim(queued)
        assert accept(panel, action_id) == result
        assert service.pending() == []
        service.write_failure(queued)
    assert accept(panel, action_id) == result
    assert view_state.load_pending_actions(panel.plans_path, "a") == []
    assert affection.snapshot(tmp_path, "a")["score"] == 0
