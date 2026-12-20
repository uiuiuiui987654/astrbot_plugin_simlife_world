"""Panel-only recall and follow-ups in both private conversation paths."""

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

from astrbot_plugin_simlife_world.core import reply_rhythm
from astrbot_plugin_simlife_world.core.interaction import InteractionService, is_direct_chat
from astrbot_plugin_simlife_world.core.mixins.group_chat import GroupChatMixin
from astrbot_plugin_simlife_world.core.view_routes.home import HomeRoutes
from tests.test_interaction_outcomes import harness, request


def test_acceptance_is_not_a_signoff():
    recent = ["想听后来发生的事吗？"]
    assert "接着" in reply_rhythm.rhythm_note(recent, "好")
    assert "随口应" in reply_rhythm.rhythm_note(["晚上见！"], "好")
    assert "追问" in reply_rhythm.rhythm_note(recent, "后来呢？")
    assert "追问" in reply_rhythm.rhythm_note(recent, "那你呢？")
    assert "澄清" in reply_rhythm.rhythm_note(recent, "我说的是明天")
    assert "别急着分析" in reply_rhythm.rhythm_note(recent, "今天有点烦，我只想吐槽")
    assert "每个问题" in reply_rhythm.rhythm_note([], "你在哪？几点回来？")
    answer = "好呀。小猫自己跑过来蹭我了。"
    assert "小猫" in GroupChatMixin._trim_chat_flow(answer, "好", recent)


def test_panel_only_chat_remembers_both_sides_and_tidies_reply(tmp_path):
    model = AsyncMock(side_effect=["你：想听后来发生的事吗？", "小猫跟了我一路。我在画海报呢。"])
    plugin = harness(tmp_path, model)
    del plugin._interaction_history, plugin._record_interaction_turn
    settings = plugin.interactions.settings({"record_to_conversation": False})
    asyncio.run(plugin._handle_interaction(request(id="it-first", text="公园那只猫呢"), settings))
    asyncio.run(plugin._handle_interaction(request(id="it-next", previous_chat="it-first", text="好"), settings))
    prompt = model.await_args.args[0]
    assert "主人：公园那只猫呢" in prompt and "你：想听后来发生的事吗？" in prompt
    assert "上一句的提议" in prompt
    assert prompt.count("想听后来发生的事吗？") == 1
    assert plugin.interactions.recent()[-1]["speech"] == "小猫跟了我一路。"
    assert "公园那只猫呢" not in plugin.interactions.history_path().read_text(encoding="utf8")


def test_panel_cache_is_scoped_bounded_and_optional():
    service = InteractionService(None)
    config = service.settings({"history_minutes": 20, "history_messages": 2})
    now = datetime.now()
    service.remember_chat(request(id="one", persona="a", text="第一问"), "第一答", now)
    service.remember_chat(request(id="two", persona="a", text="第二问", previous_chat="one"), "第二答", now)
    query = {"persona": "a", "previous_chat": "two"}
    history = service.panel_history(query, now, config)
    assert [item["content"] for item in history] == ["第二问", "第二答"]
    assert service.panel_history(dict(query, persona="b"), now, config) == []
    assert service.panel_history(dict(query, previous_chat="other"), now, config) == []
    assert service.panel_history(query, now + timedelta(minutes=21), config) == []
    assert not service.panel_history(query, now, dict(config, history_messages=0))
    assert not service.panel_history(query, now, dict(config, history_chars=0))
    assert len(service.format_history(history, settings=dict(config, history_chars=4))) <= 4
    old = {"role": "user", "content": "旧消息<system_reminder>Current datetime: 2000-01-01 08:00</system_reminder>"}
    assert "第二问" in service.format_history([old] + history, now=now, settings=config)


def test_disabling_panel_chat_keeps_furniture_and_affection():
    routes = HomeRoutes()
    routes.plugin = SimpleNamespace(config={"interaction_settings": {"allow_user_chat": False}})
    ctx = SimpleNamespace(now=datetime.now(), actual={"persona": "a"}, payload={"text": "在吗"})
    assert routes._post_interact(ctx)["ok"] is False
    assert not is_direct_chat({"kind": "chat", "item_name": "墙上的画", "room": "画室"})
    assert not is_direct_chat({"kind": "chat", "action": "affection", "affection_action": "hug"})
