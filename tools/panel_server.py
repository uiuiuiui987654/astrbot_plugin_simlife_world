"""Run the life panel locally without AstrBot.

Serves ``views/life`` together with a fake ``bridge-sdk.js`` that forwards the
panel's API calls to the plugin's real ``LifeViewAPI.dispatch`` running
on a throw-away data directory seeded with a demo day.

    python tools/panel_server.py                # http://127.0.0.1:8770/
    python tools/panel_server.py --port 9000 --data-dir /tmp/life-demo

Used by ``tests/test_panel_smoke.py`` and handy for checking UI changes.
AstrBot itself is replaced by ``tests/astrbot_stub.py``.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import mimetypes
import sys
import tempfile
import threading
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qsl, urlsplit

ROOT = Path(__file__).resolve().parents[1]
VIEW_DIR = ROOT / "views" / "life"
PACKAGE = "astrbot_plugin_simlife_world"
PERSONA = "demo"

BRIDGE_SDK = """
(function () {
  'use strict';
  async function call(method, endpoint, payload) {
    var url = '/__view/' + String(endpoint).replace(/^view\\//, '');
    var options = {method: method, headers: {'Content-Type': 'application/json'}};
    if (method === 'GET') {
      var query = new URLSearchParams(payload || {}).toString();
      if (query) url += '?' + query;
    } else {
      options.body = JSON.stringify(payload || {});
    }
    var response = await fetch(url, options);
    return response.json();
  }
  window.AstrBotPluginView = {
    ready: function () { return Promise.resolve(); },
    apiGet: function (endpoint, params) { return call('GET', endpoint, params); },
    apiPost: function (endpoint, body) { return call('POST', endpoint, body); }
  };
})();
"""

# A full, realistic day that passes DailyPlan validation and visits many rooms.
DEMO_DAY = [
    ("00:00", "07:00", "睡觉", "卧室", "sleep", "blocked"),
    ("07:00", "07:30", "洗漱换日常装", "浴室", "available", "normal"),
    ("07:30", "08:00", "吃早饭", "餐厅", "available", "normal"),
    ("08:00", "11:30", "在书房写代码", "书房", "focus", "low"),
    ("11:30", "12:30", "做午饭吃午饭", "厨房", "available", "normal"),
    ("12:30", "13:30", "午睡", "卧室", "sleep", "low"),
    ("13:30", "16:00", "窝在沙发看书", "客厅", "available", "normal"),
    ("16:00", "16:20", "步行去公园", "路上", "transit", "normal"),
    ("16:20", "17:00", "在公园散步", "公园", "available", "normal"),
    ("17:00", "18:00", "泡澡", "浴室", "available", "normal"),
    ("18:00", "19:00", "吃晚饭", "餐厅", "available", "normal"),
    ("19:00", "21:30", "看电影", "影音室", "available", "high"),
    ("21:30", "22:30", "换上睡衣准备睡觉", "卧室", "available", "normal"),
    ("22:30", "24:00", "睡觉", "卧室", "sleep", "blocked"),
]

OUTFIT = {
    "style": "日常休闲风",
    "summary": "白色衬衫配深蓝百褶裙",
    "items": [
        {"category": "hairstyle", "name": "自然披肩发"},
        {"category": "underwear", "name": "浅色无痕内衣"},
        {"category": "underpants", "name": "浅色无痕内裤"},
        {"category": "top", "name": "白色短袖衬衫"},
        {"category": "bottom", "name": "深蓝百褶裙"},
        {"category": "shoes", "name": "黑色乐福鞋"},
    ],
}


def load_plugin_package():
    """Import the plugin as a package with AstrBot stubbed out."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from tests import astrbot_stub

    astrbot_stub.install()
    if PACKAGE not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            PACKAGE, ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[PACKAGE] = module
        spec.loader.exec_module(module)
    return sys.modules[PACKAGE]


def _demo_plan(day):
    from astrbot_plugin_simlife_world.core.models import DailyPlan

    timeline = [
        {
            "id": f"demo-{index}",
            "start": start,
            "end": end,
            "activity": activity,
            "location": location,
            "state": state,
            "availability": availability,
        }
        for index, (start, end, activity, location, state, availability) in enumerate(DEMO_DAY)
    ]
    return DailyPlan.from_dict(
        {
            "date": day.isoformat(),
            "persona_id": PERSONA,
            "theme": "慢悠悠的居家日",
            "mood": "平静",
            "outfit": OUTFIT,
            "timeline": timeline,
        }
    )


def seed_demo_day(data_dir: Path, day: datetime) -> None:
    """Today's plan plus a remembered yesterday (meals and a drive with the owner)."""
    from datetime import timedelta

    from astrbot_plugin_simlife_world.core import garage
    from astrbot_plugin_simlife_world.core.food import FoodSystem

    today = day.date()
    yesterday = today - timedelta(days=1)
    plans = {f"{d.isoformat()}::{PERSONA}": _demo_plan(d) for d in (yesterday, today)}
    (data_dir / "plans.json").write_text(
        json.dumps(
            {"schema_version": 3, "plans": {key: plan.to_dict() for key, plan in plans.items()}, "schedule_requirements": {}},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    food = FoodSystem(data_dir, ROOT / "core" / "food_catalog.json")
    for plan in plans.values():
        target = datetime.fromisoformat(plan.date).date()
        food.apply_plan(plan, PERSONA, food.plan_day(target, PERSONA, ""), {})
    start = datetime.combine(yesterday, datetime.min.time()).replace(hour=15)
    garage.start(data_dir, PERSONA, "海边", "master", now=start, minutes=90)
    garage.return_home(data_dir, PERSONA, now=start + timedelta(minutes=90))
    _seed_generation_log(data_dir, day)
    _seed_auto_backups(data_dir, day)
    _seed_model_usage(data_dir, day)
    _seed_followups(data_dir, day)
    (data_dir / "setup_state.json").write_text('{"onboarded": true}', encoding="utf-8")  # no wizard pop-up in the demo


def _seed_generation_log(data_dir: Path, day: datetime) -> None:
    """A few days of generation records so the system page has something to show."""
    from datetime import timedelta

    from astrbot_plugin_simlife_world.core.generation_log import GenerationLog, classify_error

    log = GenerationLog(data_dir)
    history = [(6, True, []), (5, True, ["no JSON object found in the model output"]), (4, True, []), (3, True, []),
               (2, False, ["给好友的主动窗口有 3 个，超过了额度 2"] * 3), (1, True, []), (0, True, [])]
    for days_ago, ok, errors in history:
        at = (day - timedelta(days=days_ago)).replace(hour=0, minute=5).astimezone()
        log.record({"at": at.isoformat(timespec="seconds"), "date": at.date().isoformat(), "persona_id": PERSONA, "mode": "完整生成",
                    "ok": ok, "attempts": len(errors) + (1 if ok else 0), "seconds": 21.5, "errors": errors,
                    "error_kinds": [classify_error(error) for error in errors]})


def _seed_followups(data_dir: Path, day: datetime) -> None:
    """Two things the owner mentioned, for the memory panel."""
    from astrbot_plugin_simlife_world.core import followups

    moment = day.astimezone().replace(hour=9, minute=0, second=0, microsecond=0)
    for text in ("明天下午3点面试，有点紧张", "我有点感冒"):
        followups.note_message(data_dir, "demo:FriendMessage:1", text, moment)
    from astrbot_plugin_simlife_world.core import owner_profile

    for text in ("我最爱喝冰美式", "我喜欢吃辣，但不吃香菜", "我怕冷"):
        owner_profile.note_message(data_dir, text, moment)
    from astrbot_plugin_simlife_world.core import owner_people

    for text in ("我妈感冒了", "我同事小王又甩锅给我"):
        owner_people.note_message(data_dir, text, moment)
    from astrbot_plugin_simlife_world.core import owner_routines

    for text in ("我每周三晚上打球", "我每周六下午3点去上钢琴课"):
        owner_routines.note_message(data_dir, text, moment)
    from datetime import timedelta

    from astrbot_plugin_simlife_world.core import our_timeline, owner_rhythm

    our_timeline.add(data_dir, PERSONA, "special", "一起过了主人生日", moment - timedelta(days=40))
    our_timeline.add(data_dir, PERSONA, "gift", "主人生日，她送了一份冰美式", moment - timedelta(days=40))
    our_timeline.add(data_dir, PERSONA, "news", "主人说：面试通过了", moment - timedelta(days=12))

    for back in range(1, 8):
        day = moment - timedelta(days=back)
        owner_rhythm.record(data_dir, "demo:FriendMessage:1", day.replace(hour=8, minute=10))
        owner_rhythm.record(data_dir, "demo:FriendMessage:1", (day + timedelta(days=1)).replace(hour=0, minute=40))


def _seed_model_usage(data_dir: Path, day: datetime) -> None:
    """A few days of model calls for the system page."""
    from datetime import timedelta

    from astrbot_plugin_simlife_world.core import model_usage

    for back in range(4):
        moment = day - timedelta(days=back)
        for session, count, chars in (("daily_x", 1, 9000), ("proactive_message::x", 6, 2500), ("interaction_x", 3, 1200)):
            for _ in range(count):
                model_usage.record(data_dir, session, prompt_chars=chars, output_chars=300, seconds=4.0, ok=True, now=moment)


def _seed_auto_backups(data_dir: Path, day: datetime) -> None:
    """Three earlier daily snapshots so the system page has something to restore."""
    from datetime import timedelta

    from astrbot_plugin_simlife_world.core import auto_backup

    for back in (3, 2, 1):
        moment = (day - timedelta(days=back)).replace(hour=7, minute=0, second=0, microsecond=0)
        auto_backup.take_daily(data_dir, moment)


class DemoConfig(dict):
    """The plugin config as AstrBot hands it over: a dict that can save itself."""

    def save_config(self):
        pass


def make_plugin(data_dir: Path):
    load_plugin_package()
    from astrbot_plugin_simlife_world.core.food import FoodSystem
    from astrbot_plugin_simlife_world.core.interaction import InteractionService
    from astrbot_plugin_simlife_world.core.storage import PluginStorage
    from astrbot_plugin_simlife_world.core.user_state import UserStateStore

    timezone = datetime.now().astimezone().tzinfo
    storage = PluginStorage(data_dir)
    asyncio.run(storage.load())

    async def resolve(_value=None):
        return SimpleNamespace(id=PERSONA, prompt=DEMO_PERSONA_PROMPT)

    return SimpleNamespace(
        data_dir=data_dir,
        timezone=timezone,
        config=DemoConfig({"calendar_settings": {"special_days": [f"{(datetime.now() + timedelta(days=9)):%m-%d} 主人生日"]}}),
        context=None,
        plan_generator=SimpleNamespace(
            food=FoodSystem(data_dir, ROOT / "core" / "food_catalog.json")
        ),
        storage=storage,
        interactions=InteractionService(data_dir),  # cooking takes its stock off the fridge through this
        user_states=UserStateStore(data_dir),
        personas=SimpleNamespace(resolve=resolve),
        _now=lambda: datetime.now(timezone),
    )


def make_api(data_dir: Path):
    load_plugin_package()
    from astrbot_plugin_simlife_world.core.view_api import LifeViewAPI

    data_dir.mkdir(parents=True, exist_ok=True)
    if not (data_dir / "plans.json").exists():
        seed_demo_day(data_dir, datetime.now())
    return LifeViewAPI(make_plugin(data_dir))


class DemoPersonas:
    """AstrBot's persona manager, in memory: only creates, like the real one refuses duplicates."""

    def __init__(self):
        self.saved: dict[str, str] = {}

    async def create_persona(self, persona_id, system_prompt, begin_dialogs=None, **_kwargs):
        if persona_id in self.saved:
            raise ValueError(f"Persona with ID {persona_id} already exists.")
        self.saved[persona_id] = system_prompt


class DemoWriter:
    """A stand-in model for 生成人格: answers with a fixed, valid character."""

    async def text_chat(self, **kwargs):
        if "想一道真的能做出来的菜" in str(kwargs.get("prompt") or ""):
            # 自制菜品: the dish the demo "AI" thinks up
            return SimpleNamespace(completion_text=json.dumps({
                "name": "酱香番茄蛋", "description": "酱香里带点酸甜，蛋嫩汁多。", "cuisine": "家常菜", "meals": ["午餐", "晚餐"],
                "steps": ["食材洗净切好，鸡蛋打散", "热油先把蛋炒到刚凝固盛出", "下调料炒香，倒回蛋翻匀出锅"],
            }, ensure_ascii=False))
        if "必须删掉的句子" in str(kwargs.get("prompt") or ""):
            # 改写现有人格（保留原文）: name the one sentence that clashes with the plugin
            return SimpleNamespace(completion_text=json.dumps({"remove": ["你住在主人的电脑里。"]}, ensure_ascii=False))
        examples = [
            {"who": "主人", "say": "在吗", "reply": "在。又想起我了？"},
            {"who": "主人", "say": "今天好累", "reply": "先吃口热的，别饿着躺平。"},
            {"who": "主人", "say": "晚安", "reply": "睡吧，手机放远点。"},
            {"who": "主人", "say": "帮我看看这个报错", "reply": "贴出来，别只说坏了。"},
            {"who": "群友", "say": "你是 AI 吗", "reply": "关你什么事。"},
            {"who": "群友", "say": "你好呀", "reply": "嗯。"},
            {"who": "群友", "say": "你怎么这么冷", "reply": "对你够热了。"},
            {"who": "群友", "say": "这个怎么用", "reply": "看说明书，别问我。"},
        ]
        text = json.dumps({
            "intro": "你是一个嘴硬心软的插画师，怕麻烦但很护短。",
            "to_owner": "嘴上嫌弃，事情一定认真办\n记得他的作息，到点会催他睡",
            "to_outsiders": "冷淡，爱答不理\n有人挑衅就毒舌回去",
            "looks": "黑色短发，琥珀色眼睛。",
            "examples": examples,
            "final": "冷着脸，心里有数。",
        }, ensure_ascii=False)
        return SimpleNamespace(completion_text=text)


DEMO_PERSONA_PROMPT = "你叫小雨，称呼你的主人为「主人」。你住在主人的电脑里。你是一个爱画画、嘴硬心软的女孩，说话短，不爱撒娇。"

DEMO_CONTEXT = SimpleNamespace(
    get_using_provider=lambda *_args, **_kwargs: DemoWriter(),
    get_provider_by_id=lambda *_args, **_kwargs: None,
    persona_manager=DemoPersonas(),
)

def make_handler(api):
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        # Reuse connections for the panel's parallel asset requests on Windows.
        protocol_version = "HTTP/1.1"

        def handle(self):
            try:
                super().handle()
            except (ConnectionResetError, BrokenPipeError):
                # Closing a browser tab cancels pending loads and keep-alive connections.
                self.close_connection = True

        def log_message(self, *_args):  # keep test output quiet
            pass

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _api(self, method: str) -> None:
            url = urlsplit(self.path)
            endpoint = url.path[len("/__view/"):].strip("/")
            params = dict(parse_qsl(url.query))
            payload = {}
            if method == "POST":
                length = int(self.headers.get("Content-Length") or 0)
                try:
                    payload = json.loads(self.rfile.read(length) or b"{}")
                except ValueError:
                    payload = {}
            with lock:
                try:
                    if endpoint == "persona/current":
                        result = asyncio.run(api._persona_current())
                    elif endpoint in ("tomorrow", "tomorrow/weather", "tomorrow/must/add", "tomorrow/must/remove", "tomorrow/drive"):
                        # 明日控制台: async, saves through the plugin's storage
                        result = asyncio.run(api._tomorrow(endpoint, method, params, payload))
                    elif endpoint == "tomorrow/rewrite" and method == "POST":
                        result = asyncio.run(api._tomorrow_rewrite(params, payload))
                    elif method == "POST" and endpoint in ("persona/generate", "persona/save", "cooking/custom"):
                        # the async 生成人格 endpoints, with a stand-in model and persona manager
                        before, api.plugin.context = api.plugin.context, DEMO_CONTEXT
                        call = {"persona/generate": api._persona_generate, "persona/save": api._persona_save,
                                "cooking/custom": api._cooking_custom}[endpoint]
                        try:
                            result = asyncio.run(call(payload))
                        finally:
                            api.plugin.context = before
                    else:
                        result = api.dispatch(endpoint, method, params, payload)
                except (OSError, ValueError, TypeError) as exc:
                    result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
            body = json.dumps(result, ensure_ascii=False, default=str).encode("utf-8")
            self._send(200, body, "application/json; charset=utf-8")

        def do_POST(self):  # noqa: N802
            if self.path.startswith("/__view/"):
                return self._api("POST")
            self._send(404, b"", "text/plain")

        def do_GET(self):  # noqa: N802
            path = urlsplit(self.path).path
            if path.startswith("/__view/"):
                return self._api("GET")
            if path == "/api/plugin/page/bridge-sdk.js":
                return self._send(200, BRIDGE_SDK.encode("utf-8"), "application/javascript")
            if path == "/favicon.ico":
                return self._send(204, b"", "image/x-icon")
            if path in ("", "/"):
                path = "/index.html"
            target = (VIEW_DIR / path.lstrip("/")).resolve()
            if VIEW_DIR not in target.parents or not target.is_file():
                return self._send(404, b"not found", "text/plain")
            content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            if target.suffix == ".js":
                content_type = "application/javascript"
            self._send(200, target.read_bytes(), content_type)

    return Handler


def start(data_dir: Path, port: int = 0) -> tuple[ThreadingHTTPServer, str]:
    """Start the server in a daemon thread and return it with its base URL."""
    api = make_api(data_dir)
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(api))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8770)
    parser.add_argument("--data-dir", type=Path, default=None, help="defaults to a fresh temp dir")
    args = parser.parse_args()
    data_dir = args.data_dir or Path(tempfile.mkdtemp(prefix="simlife-panel-"))
    server, url = start(data_dir, args.port)
    print(f"panel: {url}/   data: {data_dir}")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    main()
