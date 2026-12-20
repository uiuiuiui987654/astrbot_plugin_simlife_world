import asyncio
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from astrbot_plugin_simlife_world.core import affection, life_memory
from astrbot_plugin_simlife_world.core.mixins.interactions import InteractionsMixin
from astrbot_plugin_simlife_world.core.models import DailyPlan, TimelineItem
from astrbot_plugin_simlife_world.core.storage import PluginStorage
from tests.test_interaction_outcomes import harness, request


def queued_panel(root, location):
    plugin = harness(root, AsyncMock(return_value="好啊。"))
    plugin._now = lambda: datetime(2026, 11, 18, 12)
    plugin.personas.resolve_id = AsyncMock(return_value=SimpleNamespace(id="b", prompt="你叫小雨"))
    plugin.storage = PluginStorage(root)
    plan = DailyPlan("2026-11-18", "b", "", "平静", None, (
        TimelineItem("all", "00:00", "24:00", "整理书架", state="available", availability="normal", location=location),
    ))
    plugin.storage.plans[plugin.storage.plan_key(plan.date, "b")] = plan
    del plugin._insert_interaction_activity
    return plugin


def test_queued_role_controls_reply_schedule_affection_and_gifts(tmp_path):
    plugin = queued_panel(tmp_path, "客厅")
    config = plugin.interactions.settings({"insert_activity_ai_decide": False})
    req = request(persona="b", action="give", item_name="诗集", item_id="sofa",
                  current={"kind": "outside", "location": "旧地点"}, next=[{"activity": "旧活动"}])
    asyncio.run(plugin._handle_interaction(req, config))
    plugin.personas.resolve.assert_not_awaited()
    prompt, system, _ = plugin.plan_generator.complete.await_args.args
    assert "你叫小雨" in system and "整理书架" in prompt
    assert "旧地点" not in prompt and "旧活动" not in prompt
    assert any(item.activity == "接过主人递来的诗集" for item in plugin.storage.get_plan("2026-11-18", "b").timeline)
    assert plugin.storage.get_plan("2026-11-18", "p") is None
    assert affection.snapshot(tmp_path, "b")["score"] == 4
    assert affection.snapshot(tmp_path, "p")["score"] == 0
    assert plugin.interactions.recent_gifts(persona="b")[0]["item_name"] == "诗集"
    assert plugin.interactions.recent_gifts(persona="p") == []
    day = plugin.interactions.recent()[0]["at"][:10]
    assert any("诗集" in i["text"] for i in life_memory._store_items(tmp_path, "b", day))
    assert all("诗集" not in i["text"] for i in life_memory._store_items(tmp_path, "p", day))


def test_queue_snapshot_at_home_but_current_role_is_outside(tmp_path):
    plugin = queued_panel(tmp_path, "公司")
    req = request(persona="b", item_id="sofa", current={"kind": "home", "location": "客厅"})
    asyncio.run(plugin._handle_interaction(req, plugin.interactions.settings({})))
    assert "公司" in plugin.interactions.recent()[0]["speech"]
    plugin.plan_generator.complete.assert_not_awaited()
    assert affection.snapshot(tmp_path, "b")["score"] == 0


def test_deleted_persona_cannot_act_as_default(tmp_path):
    plugin = queued_panel(tmp_path, "客厅")
    plugin.personas.resolve_id.side_effect = RuntimeError("找不到人格")
    with pytest.raises(RuntimeError):
        asyncio.run(plugin._handle_interaction(request(persona="deleted"), plugin.interactions.settings({})))
    plugin.plan_generator.complete.assert_not_awaited()
    plugin.personas.resolve.assert_not_awaited()


@pytest.mark.parametrize("selected,default,expected", [
    ("b", "a", True), ("a", "b", False), (None, "b", True), (None, "a", False), ("[%None]", "b", False),
])
def test_conversation_scope_for_history_sync_and_record(tmp_path, selected, default, expected):
    plugin = queued_panel(tmp_path, "客厅")
    conv = SimpleNamespace(persona_id=selected, history=[{"role": "assistant", "content": "私下提过的书"}])
    manager = SimpleNamespace(get_curr_conversation_id=AsyncMock(return_value="cid"),
                              get_conversation=AsyncMock(return_value=conv), add_message_pair=AsyncMock())
    plugin.context = SimpleNamespace(conversation_manager=manager, send_message=AsyncMock(return_value=True),
                                     persona_manager=SimpleNamespace(get_default_persona_v3=AsyncMock(return_value={"name": default})))
    config = plugin.interactions.settings({"sync_to_qq": True, "sync_umo": "fake:FriendMessage:1", "record_to_conversation": True})
    config["history_messages"] = 4
    req, reply = request(persona="b"), {"speech": "我记得。"}
    _, items = asyncio.run(InteractionsMixin._interaction_history(plugin, config, "b"))
    assert bool(items) == expected
    sync = asyncio.run(InteractionsMixin._sync_interaction_qq(plugin, req, reply, config))
    asyncio.run(InteractionsMixin._record_interaction_turn(plugin, req, reply, config))
    assert sync["sent"] == expected
    assert plugin.context.send_message.await_count == int(expected)
    assert manager.add_message_pair.await_count == int(expected)
