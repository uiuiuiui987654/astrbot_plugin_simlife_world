"""Audit 2 regressions: panel backend (interactions, view API, view state, view routes)."""

import asyncio
import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from astrbot_plugin_simlife_world.core import (
    affection,
    delivery,
    furniture_state,
    garage,
    interaction,
    view_state,
)
from astrbot_plugin_simlife_world.core.chat_schedule import ChatScheduleState
from astrbot_plugin_simlife_world.core.interaction import InteractionService
from astrbot_plugin_simlife_world.core.mixins.interactions import InteractionsMixin
from astrbot_plugin_simlife_world.core.models import DailyPlan
from astrbot_plugin_simlife_world.core.storage import PluginStorage
from astrbot_plugin_simlife_world.core.travel import Trip, TravelService
from astrbot_plugin_simlife_world.core.user_state import UserStateStore
from astrbot_plugin_simlife_world.core.view_api import LifeViewAPI
from astrbot_plugin_simlife_world.core.view_routes.context import RouteContext
from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin
from tests.fixtures import life_timeline

AFTERNOON = datetime(2026, 11, 11, 15, 0)
NIGHT = datetime(2026, 11, 11, 23, 40)
TZ = timezone(timedelta(hours=8))
CATALOG = Path(__file__).resolve().parents[1] / "core" / "travel_destinations.json"


# ------------------------------------------------------------ interaction#1 / #2


def sleeper(tmp_path):
    plugin = object.__new__(SimLifeWorldPlugin)
    plugin.user_states = UserStateStore(tmp_path)
    return plugin


def say(plugin, text, at):
    plugin._update_user_state_from_message(text, at)
    return plugin.user_states.is_sleeping(at)


@pytest.mark.parametrize("text", [
    "你困了吗？", "我不困了", "我睡不着", "我睡了一下午", "今晚安排点什么好？", "昨晚安排的事",
    "你困了就去睡吧", "我睡眠不太好", "我睡前看了会书", "他说晚安了",
])
def test_daytime_messages_do_not_mean_he_is_asleep(tmp_path, text):
    assert say(sleeper(tmp_path), text, AFTERNOON) is False


@pytest.mark.parametrize("text", [
    "晚安", "困了，先睡了", "我去睡了", "我先睡啦", "睡觉了", "我要睡觉了", "困了，晚安", "我困了，先睡了，你呢？",
])
def test_real_good_nights_still_count(tmp_path, text):
    assert say(sleeper(tmp_path), text, NIGHT) is True


@pytest.mark.parametrize("text", ["晚安，明天起床再找你", "晚安啦，醒了跟你说", "我去睡了，明早醒了找你", "困了，早安见"])
def test_good_night_that_mentions_tomorrow_is_still_sleep(tmp_path, text):
    assert say(sleeper(tmp_path), text, NIGHT) is True


def test_follow_up_about_tomorrow_does_not_wake_him(tmp_path):
    plugin = sleeper(tmp_path)
    assert say(plugin, "晚安", NIGHT)
    assert say(plugin, "明天起床再找你", NIGHT + timedelta(minutes=2))
    assert not say(plugin, "早上好呀", NIGHT + timedelta(hours=8))


def test_bed_click_with_tomorrow_wake_word_records_sleep(tmp_path):
    plugin = sleeper(tmp_path)
    request = {"text": "我上床睡了，明天起床见", "item_id": "bed", "item_name": "床"}
    assert plugin._detect_user_sleep(request, NIGHT) is True
    assert plugin.user_states.is_sleeping(NIGHT)
    assert plugin._detect_user_sleep({"text": "我醒了", "item_id": "sofa", "item_name": "沙发"}, NIGHT + timedelta(hours=8)) is False
    assert not plugin.user_states.is_sleeping(NIGHT + timedelta(hours=8))


# ----------------------------------------------------------------- interaction#3


def test_window_turn_is_stamped_and_stays_in_history(tmp_path):
    plugin = InteractionsMixin()
    plugin.config = {}
    plugin._now = lambda: datetime(2026, 11, 24, 11, 28)
    manager = SimpleNamespace(get_curr_conversation_id=AsyncMock(return_value="cid"),
                              get_conversation=AsyncMock(return_value=SimpleNamespace(persona_id="p")),
                              add_message_pair=AsyncMock())
    plugin.context = SimpleNamespace(conversation_manager=manager)
    config = InteractionService.settings({"sync_umo": "fake:FriendMessage:1"})
    asyncio.run(plugin._record_interaction_turn({"persona": "p", "kind": "chat", "text": "你在干嘛"},
                                                {"speech": "在给阳台的花浇水呢"}, config))
    user, assistant = manager.add_message_pair.await_args.args[1:]
    raw = json.dumps(user, ensure_ascii=False)
    assert interaction.DATETIME_RE.search(raw).groups() == ("2026-11-24", "11:28")
    stamped = lambda text, at: {"role": "user", "content": [  # noqa: E731
        {"type": "text", "text": text},
        {"type": "text", "text": f"<system_reminder>Current datetime: {at}</system_reminder>"}]}
    history = [stamped("早上好", "2026-11-24 09:00"), {"role": "assistant", "content": "早呀"}, user, assistant]
    text = InteractionService(None).format_history(history, now=datetime(2026, 11, 24, 11, 30), settings={})
    assert "在给阳台的花浇水呢" in text and "你在干嘛" in text
    assert "早上好" not in text and "Current datetime" not in text


# ------------------------------------------------------------ interaction#4 / #6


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
    plugin._record_interaction_turn = AsyncMock()
    return plugin


def queue(root, **extra):
    request = {"id": "panel-a2-1", "kind": "chat", "text": "摸摸头", "current": {"kind": "home"},
               "created_at": datetime.now().isoformat(timespec="seconds"), **extra}
    view_state.write_interaction_request(root / "plans.json", request)


def test_reply_reaches_panel_before_qq_sync_and_schedule_decision(tmp_path):
    plugin = harness(tmp_path, AsyncMock(return_value='{"speech": "嗯，在呢。"}'))
    seen = {}

    def peek(name):
        async def inner(*_args, **_kwargs):
            seen[name] = view_state.load_interaction_response(tmp_path / "plans.json", "panel-a2-1")
            return {"sent": True, "umo": "x", "error": ""} if name == "qq" else None
        return inner

    plugin._sync_interaction_qq = AsyncMock(side_effect=peek("qq"))
    plugin._insert_interaction_activity = AsyncMock(side_effect=peek("insert"))
    queue(tmp_path)
    asyncio.run(plugin._process_interactions())
    for name in ("qq", "insert"):
        assert seen[name] and seen[name]["ok"] is True and seen[name]["speech"] == "嗯，在呢。"
    final = view_state.load_interaction_response(tmp_path / "plans.json", "panel-a2-1")
    assert final["qq"]["sent"] is True
    assert plugin.interactions.recent()[-1]["qq"] is True


@pytest.mark.parametrize("seeded,action,expected", [(20, "headpat", 0), (19, "hug", 1), (0, "hug", 4)])
def test_affection_points_shown_are_the_points_applied(tmp_path, seeded, action, expected):
    moment = datetime.now()
    state = {"personas": {"p": {"score": 600, "added_today": seeded, "date": moment.date().isoformat(),
                                "first_seen": moment.date().isoformat(), "events": [], "milestones": []}}}
    (tmp_path / "affection.json").write_text(json.dumps(state), encoding="utf-8")
    assert affection.snapshot(tmp_path, "p", now=moment)["score"] == 600, "fixture must match affection's file"
    plugin = harness(tmp_path, AsyncMock(return_value='{"speech": "嘿嘿。"}'))
    plugin._sync_interaction_qq = AsyncMock(return_value={"sent": False, "umo": "", "error": "disabled"})
    plugin._insert_interaction_activity = AsyncMock()
    queue(tmp_path, affection_action=action)
    asyncio.run(plugin._process_interactions())
    response = view_state.load_interaction_response(tmp_path / "plans.json", "panel-a2-1")
    assert response["affection_points"] == expected
    assert affection.snapshot(tmp_path, "p")["score"] == 600 + expected


# ----------------------------------------------------------------- interaction#5


def round_trip(service, plans_path, request_id):
    view_state.write_interaction_request(plans_path, {"id": request_id, "kind": "chat",
                                                      "created_at": datetime.now().isoformat(timespec="seconds")})
    request = next(item for item in service.pending() if item["id"] == request_id)
    assert service.claim(request)
    service.write_response(request, {"speech": "好"})
    assert service.claim_sent(request_id)


def test_old_interaction_markers_are_pruned(tmp_path):
    service = InteractionService(tmp_path)
    plans_path = tmp_path / "plans.json"
    round_trip(service, plans_path, "old")
    round_trip(service, plans_path, "fresh")
    root = service.root()
    old_files = [root / "responses" / "old.json", root / "handled" / "old.done", root / "sent" / "old.sent"]
    stamp = time.time() - interaction.HANDLED_TTL_MINUTES * 60 - 60
    for path in old_files:
        os.utime(path, (stamp, stamp))
    service._last_prune = 0.0
    service.pending()
    assert not any(path.exists() for path in old_files)
    for path in (root / "responses" / "fresh.json", root / "handled" / "fresh.done", root / "sent" / "fresh.sent"):
        assert path.exists()
    assert view_state.load_interaction_response(plans_path, "fresh")["speech"] == "好"
    view_state.write_interaction_request(plans_path, {"id": "fresh", "kind": "chat",
                                                      "created_at": datetime.now().isoformat(timespec="seconds")})
    assert service.pending() == []


# ----------------------------------------------------------------- interaction#7


def test_long_reply_is_stored_as_sent(tmp_path):
    service = InteractionService(tmp_path)
    config = service.settings({"max_reply_chars": 300})
    parsed = service.parse_reply("啊" * 250, config)
    request = {"id": "r1", "kind": "chat", "persona": "p"}
    payload = service.write_response(request, parsed)
    assert len(parsed["speech"]) == 250
    assert payload["speech"] == parsed["speech"] == service.qq_text(request, parsed)
    assert service.recent()[-1]["speech"] == parsed["speech"]


# ---------------------------------------------------------------- view-api#1


def plan_file(plans_path, day, persona="p"):
    plan = {"date": day, "persona_id": persona, "theme": "日常", "mood": "平静",
            "timeline": life_timeline()}
    plans_path.write_text(json.dumps({"schema_version": 3, "plans": {f"{day}::{persona}": plan}}), encoding="utf-8")


def test_state_preview_does_not_settle_future_events(tmp_path):
    real_now = datetime(2026, 11, 24, 9, 0, tzinfo=TZ)
    plans_path = tmp_path / "plans.json"
    plan_file(plans_path, real_now.date().isoformat())
    delivery.place_order(tmp_path, "p", {"id": "g1", "name": "台灯", "price": 30}, 1, 30, now=real_now, minutes=180)
    assert garage.start(tmp_path, "p", "海边", "self", now=real_now, minutes=90)["ok"]
    device = next(iter(furniture_state.DEVICE_SPECS))
    furniture_state.save_states(plans_path, {device: {
        "on": True, "auto_off_at": (real_now + timedelta(hours=1)).isoformat(), "updated_at": real_now.isoformat()}})
    state = view_state.build_state(plans_path, "p", datetime.strptime("22:00", "%H:%M").time(), now=real_now)
    assert state["preview"] is True and state["now_time"] == "22:00:00"
    assert len(delivery.list_orders(tmp_path, "p")) == 1
    assert garage.snapshot(tmp_path, "p", now=real_now)["vehicle"]["status"] == "out"
    assert furniture_state.load_states(plans_path)[device]["on"] is True


# ---------------------------------------------------------------- view-api#3


def make_trip(trip_id, depart, back, status):
    return Trip(id=trip_id, persona_id="p", destination_key="kyoto", city="京都", country="日本", region="关西",
                transport="飞机", depart=depart.isoformat(), back=back.isoformat(), lodging="酒店", status=status)


def test_cancelled_trips_have_no_phase(tmp_path):
    today = datetime(2026, 11, 24, 10, 0)
    service = TravelService(tmp_path, CATALOG)
    service.save([
        make_trip("gone", today.date() - timedelta(days=1), today.date() + timedelta(days=2), "cancelled"),
        make_trip("later", today.date() + timedelta(days=6), today.date() + timedelta(days=8), "cancelled"),
        make_trip("live", today.date() - timedelta(days=1), today.date() + timedelta(days=2), "planned"),
    ])
    api = object.__new__(LifeViewAPI)
    api.plans_path = tmp_path / "plans.json"
    ctx = RouteContext(endpoint="trips", method="GET", now=today, persona="p", params={"persona": "p"}, payload={})
    phases = {item["id"]: item["phase"] for item in api._get_trips(ctx)["trips"]}
    assert phases == {"gone": "none", "later": "none", "live": "away"}


# ---------------------------------------------------------------- view-api#4


@pytest.mark.parametrize("location", ["西餐厅", "港式茶餐厅", "公司附近的餐厅", "日料餐厅", "商场里的餐厅",
                                      "露台酒吧", "车库咖啡", "商场洗手间", "屋顶露台", "学校门口"])
def test_outside_places_with_room_words_are_outside(location):
    item = {"location": location, "activity": "吃午饭"}
    assert view_state.room_for_item(item) is None
    assert view_state.event_kind(item) == "outside"


@pytest.mark.parametrize("location,room", [
    ("餐厅", "餐厅"), ("一楼·餐厅", "餐厅"), ("二楼书房", "书房"), ("家里", "客厅"), ("卧室床上", "卧室"),
    ("客厅沙发", "客厅"), ("家里的厨房", "厨房"), ("一楼·客厅", "客厅"), ("二楼·露台", "露台"), ("车库", "车库"),
])
def test_home_rooms_are_still_home(location, room):
    item = {"location": location, "activity": "休息"}
    assert view_state.event_kind(item) == "home"
    assert view_state.room_for_item(item) == room


# ---------------------------------------------------------------- view-api#5


@pytest.mark.parametrize("location,expected", [
    ("中山公园", "park"), ("山姆超市", "supermarket"), ("中山路的咖啡馆", "cafe"),
    ("京都·清水寺", "temple"), ("黄山·山顶", "mountain"), ("火车站", "station"), ("箱根·富士山", "mountain"),
])
def test_scene_keys_for_local_and_travel_places(location, expected):
    assert view_state.scene_key_for({"location": location}) == expected


@pytest.mark.parametrize("location", ["加油站", "佛山", "高峰期的公交上", "塔斯汀汉堡店"])
def test_single_character_travel_words_do_not_fire_locally(location):
    assert view_state.scene_key_for({"location": location}) not in ("station", "temple", "mountain", "harbor")


# ----------------------------------------------------- money-goods-travel#3


def garage_api(tmp_path, now):
    plan = DailyPlan.from_dict({"date": now.date().isoformat(), "persona_id": "p", "theme": "日常", "mood": "平静",
                                "timeline": life_timeline()})
    storage = SimpleNamespace(plans={f"{plan.date}::p": plan}, save_plans=AsyncMock())
    storage.get_plan = lambda day, persona: storage.plans.get(f"{day}::{persona}")
    storage.plan_key = PluginStorage.plan_key
    plugin = SimpleNamespace(data_dir=tmp_path, _now=lambda: now, storage=storage)
    return LifeViewAPI(plugin), storage


def drive(api, now, **payload):
    ctx = RouteContext(endpoint="garage/drive", method="POST", now=now, persona="p", params={},
                       payload={"persona": "p", **payload})
    result = api._post_garage_drive(ctx)
    assert result["ok"], result
    asyncio.run(api._apply_garage_schedule("garage/drive", ctx.payload, result))
    return result


def activities(storage, now):
    return [item.activity for item in storage.get_plan(now.date().isoformat(), "p").timeline]


def test_driving_a_second_car_writes_its_own_trip(tmp_path):
    now = datetime(2026, 11, 24, 9, 40)
    api, storage = garage_api(tmp_path, now)
    result = drive(api, now, destination="海边", vehicle_id="car_jeep")
    assert result["trip"]["vehicle_id"] == "car_jeep"
    assert any("海边" in text for text in activities(storage, now))


def test_second_car_trip_does_not_rewrite_the_first_cars_trip(tmp_path):
    now = datetime(2026, 11, 24, 9, 40)
    api, storage = garage_api(tmp_path, now)
    assert garage.start(tmp_path, "p", "超市", "master", now=now - timedelta(minutes=20))["ok"]
    drive(api, now, destination="海边", vehicle_id="car_jeep")
    texts = activities(storage, now)
    assert any("海边" in text for text in texts)
    assert not any("超市" in text for text in texts)


# ------------------------------------------------------------ x-concurrency#6


def test_restore_drops_travel_and_chat_schedule_caches(tmp_path):
    travel = TravelService(tmp_path, CATALOG)
    day = datetime(2026, 12, 1).date()
    travel.save([make_trip("OLD", day, day + timedelta(days=2), "planned")])
    schedule_state = ChatScheduleState(tmp_path / "chat_schedule_state.json")
    schedule_state.save({"schema_version": 1, "checks": {"old": 1}, "recent": []})
    storage = PluginStorage(tmp_path)
    plugin = SimpleNamespace(data_dir=tmp_path, storage=storage, travel=travel,
                             plan_generator=SimpleNamespace(travel=travel), chat_schedule_state=schedule_state)
    api = LifeViewAPI(plugin)
    restored = make_trip("RESTORED", day, day + timedelta(days=2), "planned")
    (tmp_path / "trips.json").write_text(json.dumps({"schema_version": 1, "trips": [restored.to_dict()]}), encoding="utf-8")
    (tmp_path / "chat_schedule_state.json").write_text(
        json.dumps({"schema_version": 1, "checks": {"new": 1}, "recent": []}), encoding="utf-8")
    asyncio.run(api._reload_after_restore())
    assert [trip.id for trip in travel.load()] == ["RESTORED"]
    travel.save()
    assert [item["id"] for item in json.loads((tmp_path / "trips.json").read_text(encoding="utf-8"))["trips"]] == ["RESTORED"]
    assert schedule_state.load()["checks"] == {"new": 1}


def test_restore_wins_over_a_save_racing_with_it(tmp_path):
    plans_path = tmp_path / "plans.json"
    plans_path.write_text(json.dumps({"schema_version": 3, "plans": {}, "schedule_requirements": {}}), encoding="utf-8")
    storage = PluginStorage(tmp_path)
    asyncio.run(storage.load())
    plugin = SimpleNamespace(data_dir=tmp_path, storage=storage, timezone=TZ)
    api = LifeViewAPI(plugin)
    day = datetime.now(TZ).date().isoformat()
    restored_plan = {"date": day, "persona_id": "p", "theme": "恢复的一天", "mood": "平静", "timeline": life_timeline()}

    def fake_dispatch(endpoint, method, params, payload):
        plans_path.write_text(json.dumps({"schema_version": 3, "plans": {f"{day}::p": restored_plan},
                                          "schedule_requirements": {}}), encoding="utf-8")
        time.sleep(0.2)  # the event loop is free here: a chat handler saves its (old) plans
        return {"ok": True}

    api.dispatch = fake_dispatch

    async def scenario():
        async def chatter():
            await asyncio.sleep(0.05)
            await storage.save_plans()
        racer = asyncio.create_task(chatter())
        result = await api._restore_holding_storage("backup/restore", "POST", {}, {})
        await racer
        return result

    assert asyncio.run(scenario())["ok"]
    assert storage.get_plan(day, "p") is not None and storage.get_plan(day, "p").theme == "恢复的一天"
    on_disk = json.loads(plans_path.read_text(encoding="utf-8"))["plans"]
    assert f"{day}::p" in on_disk
