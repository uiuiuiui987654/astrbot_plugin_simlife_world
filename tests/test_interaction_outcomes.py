"""Panel failures are system errors, not invented character speech or completed meals."""

import asyncio
import json
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest

from astrbot_plugin_simlife_world.core import cooking, life_memory, view_state
from astrbot_plugin_simlife_world.core.interaction import InteractionService
from astrbot_plugin_simlife_world.core.mixins.interactions import InteractionsMixin
from astrbot_plugin_simlife_world.core.view_routes.context import RouteContext


def request(**extra):
    return {"id": "panel-test-1", "kind": "chat", "text": "来吃饭吧", "current": {"kind": "home"},
            "created_at": datetime.now().isoformat(timespec="seconds"), **extra}


def harness(root, completion):
    plugin = InteractionsMixin()
    plugin.data_dir, plugin.config = root, {}
    plugin.interactions = InteractionService(root)
    plugin._interaction_lock = asyncio.Lock()
    plugin._now = datetime.now
    plugin.personas = SimpleNamespace(resolve=AsyncMock(return_value=SimpleNamespace(id="p", prompt="角色")))
    plugin.storage = SimpleNamespace(get_plan=Mock(return_value=None))
    plugin.user_states = SimpleNamespace(is_sleeping=Mock(return_value=False))
    plugin._detect_user_sleep = Mock(return_value=False)
    plugin._interaction_history = AsyncMock(return_value=("", []))
    plugin._interaction_ingredients = Mock(return_value=[])
    plugin.plan_generator = SimpleNamespace(complete=completion)
    plugin._maybe_queue_give_request = Mock()
    plugin._insert_interaction_activity = AsyncMock()
    plugin._sync_interaction_qq = AsyncMock(return_value={"sent": False, "umo": "", "error": ""})
    plugin._record_interaction_turn = AsyncMock()
    return plugin


@pytest.mark.parametrize("answer", ["", "  ", "（接过盘子）", "{}", '{"speech": ""}',
    '{"speech": null}', '{"speech": ["你好"]}', '{"mood": "开心"}', '{"speech":', "null", "[]"])
def test_unusable_output_is_not_fabricated_or_used_as_raw_json(answer):
    with pytest.raises(ValueError):
        InteractionService(None).parse_reply(answer)


def test_actual_plain_text_with_braces_is_preserved():
    text = "我给这个小屋起名叫{小太阳}。"
    assert InteractionService(None).parse_reply(text)["speech"] == text


@pytest.mark.parametrize("answer", ["", '{"speech": ""}', '{"speech":'])
def test_model_failure_never_becomes_character_reply_or_history(tmp_path, answer):
    plugin = harness(tmp_path, AsyncMock(return_value=answer))
    view_state.write_interaction_request(tmp_path / "plans.json", request())
    asyncio.run(plugin._process_interactions())
    result = view_state.load_interaction_response(tmp_path / "plans.json", "panel-test-1")
    assert result["ok"] is False and result["speech"] == ""
    assert "失败" in result["error"]
    assert plugin.interactions.recent() == []
    plugin._insert_interaction_activity.assert_not_awaited()
    plugin._sync_interaction_qq.assert_not_awaited()
    plugin._record_interaction_turn.assert_not_awaited()


def test_provider_error_is_private_and_does_not_replace_an_already_saved_reply(tmp_path):
    plugin = harness(tmp_path, AsyncMock(side_effect=RuntimeError("private path and credential")))
    view_state.write_interaction_request(tmp_path / "plans.json", request())
    asyncio.run(plugin._process_interactions())
    result = view_state.load_interaction_response(tmp_path / "plans.json", "panel-test-1")
    assert result["ok"] is False and "private" not in result["error"]
    assert plugin.interactions.recent() == []
    valid = plugin.interactions.write_response(request(id="saved-reply"), {"speech": "我还不饿，等会儿吃。"})
    assert plugin.interactions.write_failure(request(id="saved-reply")) == valid


def test_response_remains_successful_when_later_history_bookkeeping_fails(tmp_path):
    plugin = harness(tmp_path, AsyncMock(return_value='{"speech": "我还不饿，等会儿吃。"}'))
    view_state.write_interaction_request(tmp_path / "plans.json", request())
    with patch.object(plugin.interactions, "record", side_effect=OSError("history unavailable")):
        asyncio.run(plugin._process_interactions())
    result = view_state.load_interaction_response(tmp_path / "plans.json", "panel-test-1")
    assert result["ok"] is True
    assert result["speech"] == "我还不饿，等会儿吃。"


def test_optional_rewrite_failure_preserves_the_first_valid_reply(tmp_path):
    speech = "我还不饿，等会儿吃。"
    plugin = harness(tmp_path, AsyncMock(side_effect=[json.dumps({"speech": speech}), ""]))
    plugin._interaction_history.return_value = (speech, [{"role": "assistant", "content": speech}])
    view_state.write_interaction_request(tmp_path / "plans.json", request())
    asyncio.run(plugin._process_interactions())
    result = view_state.load_interaction_response(tmp_path / "plans.json", "panel-test-1")
    assert plugin.plan_generator.complete.await_count == 2
    assert result["ok"] is True and result["speech"] == speech
    plugin._record_interaction_turn.assert_awaited_once()


def test_rejection_and_affection_metadata_reaches_the_panel(tmp_path):
    service = InteractionService(tmp_path)
    result = service.write_response(request(), {
        "speech": "现在还不太熟呢。", "rejected": True, "affection_action": "hug", "score": 10, "required": 450,
    })
    assert result["rejected"] is True
    assert (result["affection_action"], result["score"], result["required"]) == ("hug", 10, 450)


def test_http_response_keeps_failure_and_rejection_information(tmp_path):
    from tests.test_view_routes import panel_server

    api = panel_server.make_api(tmp_path)
    service = api.plugin.interactions
    for identifier, outcome in (
        ("it-failure0001", {"ok": False, "error": "互动处理失败，请稍后重试"}),
        ("it-rejected0001", {"speech": "现在还不太熟呢。", "rejected": True, "affection_points": 0}),
    ):
        service.write_response(request(id=identifier), outcome)
        ctx = RouteContext(endpoint="interact", method="GET", now=datetime.now(), persona="p", params={"id": identifier}, payload={})
        result = api._get_interact(ctx)
        assert result["ok"] and not result["pending"]
        if outcome.get("ok") is False:
            assert result["response"]["ok"] is False and result["response"]["error"] == outcome["error"]
        else:
            assert result["response"]["rejected"] is True and result["response"]["affection_points"] == 0


def seed_cooks(root):
    moment = datetime.now().isoformat(timespec="seconds")
    records = [{"dish": "煎蛋", "at": moment, "request_id": identifier, "label": label, "eaten_by_ai": False}
               for identifier, label in (("cook-older0001", "意外好吃"), ("cook-newer0001", "像样的一餐"))]
    (root / cooking.COOK_HISTORY_FILE).write_text(json.dumps(records), encoding="utf-8")
    return records


def test_queued_invitation_and_failed_reply_do_not_mark_a_meal_complete(tmp_path):
    seed_cooks(tmp_path)
    invitation = {"dish": "煎蛋", "request_id": "cook-older0001"}
    plugin = harness(tmp_path, AsyncMock(return_value=""))
    view_state.write_interaction_request(tmp_path / "plans.json", request(cooking_invitation=invitation))
    asyncio.run(plugin._process_interactions())
    assert all(not entry["eaten_by_ai"] and not entry.get("invitation_answered_at") for entry in cooking.history(tmp_path))
    assert not any(item["kind"] == "cooked" for item in life_memory._store_items(tmp_path, "p", datetime.now().date().isoformat()))


def test_saved_refusal_marks_the_matching_invitation_answered_without_claiming_she_ate(tmp_path):
    seed_cooks(tmp_path)
    service = InteractionService(tmp_path)
    service.write_response(request(cooking_invitation={"dish": "煎蛋", "request_id": "cook-older0001"}), {
        "speech": "我还不饿，等会儿再吃。",
    })
    older, newer = cooking.history(tmp_path)
    assert older["invitation_response_id"] == "panel-test-1" and older["invitation_answered_at"]
    assert not older["eaten_by_ai"] and not older.get("served_at")
    assert not newer.get("invitation_answered_at")
    items = [item for item in life_memory._store_items(tmp_path, "p", datetime.now().date().isoformat()) if item["kind"] == "cooked"]
    assert len(items) == 1 and "邀请" in items[0]["text"] and "回复" in items[0]["text"]


def test_serve_endpoint_uses_saved_cook_and_never_marks_it_eaten(tmp_path):
    from tests.test_view_routes import panel_server

    api = panel_server.make_api(tmp_path)
    seed_cooks(tmp_path)
    ctx = RouteContext(endpoint="cooking/serve", method="POST", now=datetime.now(), persona="p", params={},
                       payload={"dish": "煎蛋", "cooking_request_id": "cook-older0001", "taste": {"label": "伪造评价"}},
                       actual={"persona": "p"})
    result = api._post_cooking_serve(ctx)
    assert result["ok"]
    pending = api.plugin.interactions.pending()[0]
    assert pending["cooking_invitation"]["request_id"] == "cook-older0001"
    assert "意外好吃" in pending["text"] and "伪造" not in pending["text"]
    assert all(not entry["eaten_by_ai"] and not entry.get("invitation_answered_at") for entry in cooking.history(tmp_path))
    ctx.payload["cooking_request_id"] = "cook-missing0001"
    assert api._post_cooking_serve(ctx)["ok"] is False
    assert len(api.plugin.interactions.pending()) == 1
