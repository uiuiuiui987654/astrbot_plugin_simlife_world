"""Both chat entry points see the correct private context with no model calls."""

import asyncio
import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from astrbot_plugin_simlife_world.core import food, kitchen_store
from astrbot_plugin_simlife_world.core.mixins import hooks, llm_tools, proactive, user_commands
from astrbot_plugin_simlife_world.core.models import DailyPlan

NOW = datetime(2026, 11, 20, 18)
PERSONA = SimpleNamespace(id="p")
PLAN = DailyPlan(date=NOW.date().isoformat(), persona_id="p", theme="", mood="", outfit=None, timeline=())


class TemporaryText(SimpleNamespace):
    def mark_as_temp(self):
        return self


def result_of(coroutine):
    with pytest.raises(StopIteration) as done:
        coroutine.send(None)
    return done.value.value


@pytest.fixture
def pantry(tmp_path, monkeypatch):
    async def immediate(function, *args, **kwargs):
        return function(*args, **kwargs)

    monkeypatch.setattr(asyncio, "to_thread", immediate)
    system = food.FoodSystem(tmp_path, Path(food.__file__).with_name("food_catalog.json"))
    system.change_shopping_requests("p", NOW, add=["青柠"])
    system.change_shopping_requests("other", NOW, add=["鱼露"])
    return system


@pytest.mark.parametrize("origin,text,adds_context", [
    ("qq:FriendMessage:1", "青柠买到了吗？", True),
    ("qq:FriendMessage:1", "今天心情怎么样？", False),
    ("qq:GroupMessage:1", "青柠买到了吗？", False),
])
def test_chat_only_exposes_shopping_for_matching_private_topic(pantry, monkeypatch, origin, text, adds_context):
    async def plan_for(_origin):
        return PERSONA, PLAN

    monkeypatch.setattr(hooks, "TextPart", TemporaryText)
    plugin = hooks.HooksMixin()
    plugin._ensure_plan_for_umo = plan_for
    plugin._now = lambda: NOW
    plugin.plan_generator = SimpleNamespace(food=pantry)
    plugin.long_term = None
    plugin._life_memory_context = lambda *args, **kwargs: ""
    plugin._furniture_activity_context = lambda now: ({}, "")
    plugin._life_needs = lambda plan, now: {}
    plugin._life_history_plans = lambda plan: []
    plugin.smart_context_injector = SimpleNamespace(enabled=True, build_details=lambda *args, **kwargs: ("", (), 0))
    req = SimpleNamespace(extra_user_content_parts=[])
    event = SimpleNamespace(unified_msg_origin=origin, get_message_str=lambda: text)

    result_of(plugin._inject_plan_context(event, req))
    if adds_context:
        note, = req.extra_user_content_parts
        assert "采购清单待处理：青柠" in note.text
        assert "鱼露" not in note.text
    else:
        assert req.extra_user_content_parts == []


def test_private_proactive_message_uses_the_same_food_note(pantry):
    plugin = proactive.ProactiveMixin()
    plugin.data_dir = pantry.data_dir
    plugin.plan_generator = SimpleNamespace(food=pantry)
    plugin._life_memory_context = lambda *_, **__: ""
    plugin.interactions = SimpleNamespace(recent_gifts=lambda *args, **kwargs: [])
    text, _ = result_of(plugin._private_extras(PERSONA, NOW, PLAN))
    assert "采购清单待处理：青柠" in text
    assert "鱼露" not in text


def test_prepared_meals_require_a_matching_persona_receipt_and_time(pantry):
    day = NOW.date().isoformat()
    entries = []
    for persona, dish, slot, clock, identifier in (
        ("p", "番茄炒蛋", "晚餐", "17:30", "dinner"),
        ("other", "青椒肉丝", "晚餐", "17:40", "other-dinner"),
        ("p", "牛奶布丁", "加餐", "19:00", "future"),
        ("p", "煎蛋", "午餐", "12:00", "missing"),
    ):
        entries.append({
            "scheduled_meal": {"persona": persona, "id": identifier, "meal": slot, "end_at": f"{day}T20:00"},
            "at": f"{day}T{clock}", "dish": dish, "used": [{"name": "鸡蛋"}],
            "invitation_answered_at": f"{day}T17:45",
        })
    fridge = {"ingredients": [], "stock_receipts": ["dinner", "other-dinner", "future"], "cooking_history": entries}
    pantry.inventory_path().write_text(json.dumps(fridge, ensure_ascii=False), encoding="utf-8")

    result = pantry.chat_note("p", NOW, PLAN)
    assert "晚餐：玩家已于 17:30 做好番茄炒蛋" in result
    assert "是否吃过要看实际用餐记录" in result
    assert "采购清单待处理：青柠" in result
    assert all(dish not in result for dish in ("青椒肉丝", "牛奶布丁", "煎蛋"))

    async def plan_for(_origin):
        return PERSONA, PLAN

    plugin = user_commands.UserCommandsMixin()
    plugin._schedule_available_for_umo = lambda _origin: True
    plugin._ensure_plan_for_umo = plan_for
    plugin._now = lambda: NOW
    plugin.plan_generator = SimpleNamespace(food=pantry)
    plugin.config = {}

    async def menu(origin):
        event = SimpleNamespace(unified_msg_origin=origin, plain_result=lambda text: text)
        return [part async for part in plugin._do_show_food_menu(event)]

    assert "做好番茄炒蛋" in result_of(menu("qq:FriendMessage:1"))[0]
    assert "番茄炒蛋" not in result_of(menu("qq:GroupMessage:1"))[0]


def test_broken_cooking_record_keeps_confirmed_shopping_context(pantry):
    pantry.inventory_path().write_bytes(b"{broken")
    note = pantry.chat_note("p", NOW, PLAN)
    assert "无法核对下厨记录" in note
    assert "采购清单待处理：青柠" in note
    with pytest.raises(kitchen_store.KitchenDataError):
        kitchen_store.load_fridge(pantry.data_dir)


def test_cookbook_tool_uses_live_stock_in_private_only(pantry):
    tool = llm_tools.LLMToolsMixin()
    tool.plan_generator = SimpleNamespace(food=pantry)
    tool._interaction_settings = lambda: {}
    tool._now = lambda: NOW
    private = SimpleNamespace(unified_msg_origin="qq:FriendMessage:1")
    group = SimpleNamespace(unified_msg_origin="qq:GroupMessage:1")
    assert "现在可以制作" in result_of(tool._do_query_cookbook(private, "南洋咖椰吐司"))
    assert "私聊" in result_of(tool._do_query_cookbook(group, "南洋咖椰吐司"))
    broken = pantry.inventory_path()
    broken.write_bytes(b"{broken")
    message = result_of(tool._do_query_cookbook(private, "南洋咖椰吐司"))
    assert "读取失败" in message
    assert str(pantry.data_dir) not in message


@pytest.fixture
def shopping_chat(pantry):
    async def resolve(_origin):
        return PERSONA

    tool = llm_tools.LLMToolsMixin()
    tool.config = {}
    tool.plan_generator = SimpleNamespace(food=pantry)
    tool.personas = SimpleNamespace(resolve=resolve)
    tool._interaction_settings = lambda: {}
    tool._now = lambda: NOW
    return tool


def test_private_shopping_changes_use_live_recipe_shortages(shopping_chat, pantry):
    event = SimpleNamespace(unified_msg_origin="qq:FriendMessage:1", is_admin=lambda: True)

    def command(*args):
        return result_of(shopping_chat._do_manage_recipe_shopping(event, *args))

    assert "青柠" in command()
    assert "花生" in command("加入", "宫保鸡丁")
    assert "缺项已在采购清单里" in command("加入", "宫保鸡丁")
    assert "菜名" in command("加入", "不存在的菜")
    assert "移除花生" in command("移除", "花生")
    assert "清单里没有" in command("移除", "花生")
    assert "花生" not in command("查看")
    assert pantry.shopping_requests("other") == ["鱼露"]
    assert "菜名" in command("加入")

    shopping_chat.config["food_settings"] = {"restock_from_shopping": False}
    assert "已关闭" in command()
    assert "已关闭" in command("加入", "宫保鸡丁")
    assert "移除青柠" in command("移除", "青柠")


def test_private_shopping_query_shows_only_saved_trip_for_current_persona(shopping_chat, pantry):
    private = SimpleNamespace(unified_msg_origin="qq:FriendMessage:1", is_admin=lambda: False)
    group = SimpleNamespace(unified_msg_origin="qq:GroupMessage:1", is_admin=lambda: True)
    segment = dict(id="shop", start="15:00", end="15:30", activity="去超市买菜", location="超市", state="available")
    plan_data = dict(date="2026-11-21", persona_id="p", revision="r1", timeline=[segment])
    plan = SimpleNamespace(**{**plan_data, "timeline": (SimpleNamespace(**segment),)}, has_schedule=True)
    pantry.apply_plan(plan, "p", {"meals": []})
    query = shopping_chat._do_manage_recipe_shopping
    assert "暂无已安排" in result_of(query(private))
    plan_path = pantry.data_dir / "plans.json"
    plan_path.write_text(json.dumps({"plans": {"2026-11-21::p": plan_data}}, ensure_ascii=False), encoding="utf-8")
    assert "预计 2026-11-21 15:30 入库" in result_of(query(private))
    assert "鱼露" not in result_of(query(private))
    assert "管理员" in result_of(query(private, "移除", "青柠"))
    assert "私聊" in result_of(query(group))
    assert "私聊" in result_of(query(group, "移除", "青柠"))
    assert pantry.shopping_requests("p") == ["青柠"]


@pytest.mark.parametrize("origin,text,tools", [
    ("qq:FriendMessage:1", "宫保鸡丁现在能做吗？", ["query_cookbook"]),
    ("qq:FriendMessage:1", "采购清单里的菜什么时候入库？", ["query_shopping_list"]),
    ("qq:FriendMessage:1", "宫保鸡丁能做吗，采购清单里还有什么？", ["query_cookbook", "query_shopping_list"]),
    ("qq:FriendMessage:1", "离目标还缺多少钱？", []),
    ("qq:FriendMessage:1", "今天开心吗？", []),
    ("qq:GroupMessage:1", "宫保鸡丁现在能做吗？", []),
    ("qq:GroupMessage:1", "待采购清单还有什么？", []),
])
def test_chat_rules_route_private_food_questions_to_query_tools(monkeypatch, origin, text, tools):
    async def no_camera(_event):
        return ""

    monkeypatch.setattr(hooks, "TextPart", TemporaryText)
    plugin = hooks.HooksMixin()
    plugin._camera_awareness_context = no_camera
    plugin._schedule_available_for_umo = lambda _origin: True
    req = SimpleNamespace(system_prompt="", extra_user_content_parts=[])
    event = SimpleNamespace(unified_msg_origin=origin, get_message_str=lambda: text)
    result_of(plugin._add_chat_rules(event, req, schedule_allowed=True))
    assert [
        tool for tool in ("query_cookbook", "query_shopping_list")
        if any(tool in part.text for part in req.extra_user_content_parts)
    ] == tools
