"""Run the real plugin for several simulated days with a fake model.

Every hook the plugin has is driven the way AstrBot would drive it — start-up,
the daily refresh, private and group messages, the LLM-request injection,
decision and window opportunities, proactive sends, panel endpoints, commands —
on a simulated clock. Any warning or error the plugin logs is collected; the
run fails if there is one, so integration bugs show up without a real bot.

    python3 tools/simulate.py --days 5 -t            # fake model, print the chats
    SIMLIFE_EVAL_API_KEY=sk-... python3 tools/simulate.py --real --base-url https://... --model ... --days 2 -t

With ``--real`` every schedule, proactive message and interaction goes to your
model, so a day costs a few dozen calls; warnings caused by the model's own
answers (a schedule it had to retry) are listed but do not mean a plugin bug.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import random
import shutil
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import panel_server  # noqa: E402
import prompt_eval  # noqa: E402

TZ = ZoneInfo("Asia/Taipei")
FRIEND = "aiocqhttp:FriendMessage:10001"
GROUP = "aiocqhttp:GroupMessage:20002"
# what the owner says, by time of day; each slot goes through its list in turn
CHATS = {
    7: ("早上好呀", "起床了，今天好冷", "早，昨晚没睡好", "你昨天几点睡的"),
    9: ("到公司了", "早上的会好无聊", "在干嘛", "你刚才不是说在画画吗"),
    12: ("中午吃什么好呢", "你今天穿的什么", "周五体检", "你还记得我周五要干嘛吗"),
    15: ("明天下午3点面试，有点紧张", "下午好困", "在干嘛", "感冒好多了"),
    18: ("今天好累，加班到现在", "面试结束啦，感觉还行", "下班了", "今天被老板骂了，好烦"),
    20: ("晚上吃什么好呢", "我有点感冒", "在看剧", "你最近在画什么"),
    22: ("晚安", "困了，先睡了", "晚安啦", "睡了，明天还要早起"),
}
# what a decent model writes from the reasons; the fake picks one at random
LINES = (
    "邻居家那只橘猫又来我窗台晒太阳了，胖得窗台都快放不下",
    "跑完步下楼梯腿在抖，明天大概要扶着墙走了",
    "天一下子黑了，像要下大雨，你今天带伞了没",
    "番茄炒蛋盐放多了，咸得我连喝了两杯水",
    "甲方说要「高级感」又要「接地气」，我对着屏幕笑出了声",
    "新到的颜料比网图淡一个色号，有点想退",
    "翻到一本高中很喜欢的书，书签还夹在第 42 页",
    "泡的茶忘了喝，凉透了，像在提醒我今天有多忙",
    "楼下桂花开了，香得我在楼梯口站了好一会儿",
    "终于把那张画的背景画完了，眼睛都要看花了",
    "外卖小哥把我的奶茶送去了隔壁单元，我们俩在楼下面面相觑",
    "今天地铁上有个小孩一直冲我做鬼脸，我也冲他做回去了",
)
REPLIES = (
    "嗯嗯，我在呢",
    "哈哈你也太惨了，先歇会儿",
    "晚点发你那家店的名字，我得先翻翻聊天记录",
    "明天告诉你结果，现在还没出来",
    "好呀，那你早点休息",
    "回头给你推荐几部我最近在看的剧",
)
CHAT_CHANCE = 0.45  # share of the day's checkpoints with a message from the owner
PANEL_GETS = (
    "state", "diagnostics", "backup/auto", "setup", "weekly", "memory", "diary",
    "wallet", "inventory", "relationship", "books", "garage", "wardrobe", "fridge",
)


class RealModel:
    """A real OpenAI-compatible model, counted the same way as the fake one."""

    def __init__(self, base_url: str, model: str, api_key: str, num_ctx: int = 0):
        self.model = OllamaChat(base_url, model, num_ctx) if num_ctx else prompt_eval.OpenAICompatible(base_url, model, api_key)
        self.by_purpose: dict[str, int] = {}

    async def text_chat(self, prompt: str = "", session_id: str = "", system_prompt: str | None = None, **kwargs):
        purpose = (session_id or "chat_rewrite").split("_")[0].split("::")[0]
        self.by_purpose[purpose] = self.by_purpose.get(purpose, 0) + 1
        # the plugin's own rewrites pass the chat as contexts and the notes as extra parts, the way
        # AstrBot's providers take them; fold both into the one prompt this model gets
        extras = "\n\n".join(str(getattr(part, "text", "") or "") for part in kwargs.get("extra_user_content_parts") or ())
        lines = [
            f"{'他' if item.get('role') == 'user' else '你'}：{item.get('content')}"
            for item in kwargs.get("contexts") or () if isinstance(item, dict)
        ]
        if extras or lines:
            prompt = (
                ("最近的聊天：\n" + "\n".join(lines[-8:]) + "\n\n" if lines else "")
                + f"他刚发来：{prompt}" + ("\n\n" + extras if extras else "") + "\n\n直接写你回他的话。"
            )
        return await self.model.text_chat(prompt, session_id or "", system_prompt)


class OllamaChat:
    """Ollama's own /api/chat, so the context length can be set per request.

    Through the OpenAI-compatible endpoint a model is loaded with Ollama's default context
    (131072 on this machine), which pushed deepseek-r1:14b past 24 GB of VRAM onto the CPU.
    Thinking is turned off; only the answer comes back.
    """

    def __init__(self, base_url: str, model: str, num_ctx: int, timeout: float = 300.0):
        root = base_url.rstrip("/")
        root = root[: -len("/v1")] if root.endswith("/v1") else root
        self.url, self.model, self.num_ctx, self.timeout = root + "/api/chat", model, num_ctx, timeout

    def _post(self, body: dict) -> dict:
        import urllib.error
        import urllib.request

        request = urllib.request.Request(self.url, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"HTTP {exc.code}: {exc.read().decode('utf-8', 'replace')[:300]}") from exc

    async def text_chat(self, prompt: str, session_id: str = "", system_prompt: str | None = None, **_):
        import re

        messages = ([{"role": "system", "content": system_prompt}] if system_prompt else []) + [{"role": "user", "content": prompt}]
        body = {"model": self.model, "messages": messages, "stream": False, "think": False,
                "options": {"num_ctx": self.num_ctx, "temperature": 0.9}}
        reply = await asyncio.to_thread(self._post, body)
        text = str((reply.get("message") or {}).get("content") or "")
        return SimpleNamespace(completion_text=re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip())


async def real_reply(model: "RealModel", umo: str, text: str, request, history: list[dict]) -> str | None:
    """Her chat reply from the real model: system prompt and extra parts as the plugin left them."""
    lines = [f"{'他' if item['role'] == 'user' else '你'}：{item['content']}" for item in history[-12:]]
    extras = "\n\n".join(str(getattr(part, "text", "") or "") for part in request.extra_user_content_parts)
    prompt = (
        ("最近的聊天：\n" + "\n".join(lines) + "\n\n" if lines else "")
        + f"他刚发来：{request.prompt or text}"
        + ("\n\n" + extras if extras else "")
        + "\n\n直接写你回他的话。"
    )
    try:
        response = await model.text_chat(prompt=prompt, session_id=f"chat_reply::{umo}", system_prompt=request.system_prompt or None)
    except Exception as exc:  # pragma: no cover - network
        # Keep endpoint error bodies (which can contain prompts or credentials)
        # out of the report, but make the run fail instead of faking a reply.
        logging.getLogger("astrbot").error("[模拟评测] 聊天模型调用失败 umo=%s type=%s", umo, type(exc).__name__)
        return None
    reply = str(getattr(response, "completion_text", "") or "").strip()
    if not reply:
        logging.getLogger("astrbot").error("[模拟评测] 聊天模型返回空文本 umo=%s", umo)
        return None
    return reply


class Collector(logging.Handler):
    """Warnings and errors fail the run; INFO lines are kept to explain what happened."""

    def __init__(self):
        super().__init__(logging.INFO)
        self.records: list[logging.LogRecord] = []
        self.info: list[str] = []

    def emit(self, record):
        if record.levelno >= logging.WARNING:
            self.records.append(record)
        else:
            self.info.append(record.getMessage())


class FakeModel(prompt_eval.FakeModel):
    """Answers each kind of request the plugin makes in the shape it expects."""

    def __init__(self, seed: int):
        super().__init__(seed=seed, broken_rate=0.0)
        self.by_purpose: dict[str, int] = {}

    def _line(self) -> str:
        """A fresh everyday line, so the repeat guard sees real variety."""
        return self.rng.choice(LINES)

    async def text_chat(self, prompt: str = "", session_id: str = "", system_prompt: str | None = None, **kwargs):
        purpose = session_id.split("_")[0].split("::")[0]
        self.by_purpose[purpose] = self.by_purpose.get(purpose, 0) + 1
        if session_id.startswith("daily_"):
            return await super().text_chat(prompt, session_id, system_prompt)
        if session_id.startswith("proactive_message::"):
            line = self._line()
            if "只输出 JSON" not in prompt:
                return SimpleNamespace(completion_text=line)
            if self.rng.random() < 0.6:
                return SimpleNamespace(completion_text='{"decision":"silent","reason":"她在忙","text":""}')
            return SimpleNamespace(completion_text=json.dumps({"decision": "send", "reason": "想说", "text": line}, ensure_ascii=False))
        if session_id.startswith("long_term_"):
            return SimpleNamespace(completion_text='{"phases": []}')
        if session_id.startswith("chat_digest_"):
            return SimpleNamespace(completion_text="- 他说明天下午要面试\n- 聊了晚饭吃什么")
        if session_id.startswith("diary_"):
            return SimpleNamespace(completion_text=f"{self._line()}。晚上窝在沙发上想了想，今天也算没白过。")
        if session_id.startswith("chat_schedule_"):
            return SimpleNamespace(completion_text='{"events": []}')
        return SimpleNamespace(completion_text="好呀。")


class FakeScheduler:
    """Enough of APScheduler for the plugin; date jobs run when the simulation reaches them."""

    def __init__(self):
        self.jobs: dict[str, SimpleNamespace] = {}
        self.running = False
        self.fired = 0

    def add_job(self, callback, trigger, *, id, run_date=None, args=(), **_kwargs):
        job = SimpleNamespace(id=id, next_run_time=run_date if trigger == "date" else None, callback=callback, args=list(args))
        job.remove = lambda job_id=id: self.jobs.pop(job_id, None)
        self.jobs[id] = job

    def get_jobs(self):
        return list(self.jobs.values())

    def get_job(self, job_id):
        return self.jobs.get(job_id)

    def start(self):
        self.running = True

    def shutdown(self, wait=False):
        self.running = False

    async def run_due(self, now):
        due = sorted(
            (job for job in self.jobs.values() if job.next_run_time is not None and job.next_run_time <= now),
            key=lambda job: job.next_run_time,
        )
        for job in due:
            self.jobs.pop(job.id, None)
            self.fired += 1
            result = job.callback(*job.args)
            if asyncio.iscoroutine(result):
                await result


class Conversations:
    def __init__(self):
        self.history: dict[str, list] = {}

    async def get_curr_conversation_id(self, umo):
        return f"conv-{umo}"

    async def get_conversation(self, umo, conversation_id):
        return SimpleNamespace(history=json.dumps(self.history.get(umo, []), ensure_ascii=False), persona_id=None)

    async def add_message_pair(self, cid, user_message, assistant_message):
        # AstrBot takes message segments or plain dicts
        def plain(message):
            if isinstance(message, dict):
                return message
            parts = getattr(message, "content", []) or []
            return {"role": getattr(message, "role", ""), "content": "".join(str(getattr(part, "text", "")) for part in parts)}

        self.history.setdefault(cid.removeprefix("conv-"), []).extend([plain(user_message), plain(assistant_message)])


class Personas:
    """The persona the plugin sees; ``--persona-file`` replaces the built-in test one."""

    prompt = "你是小雨，二十四岁，在城里做插画师，喜欢跑步和看书。"

    async def get_persona(self, persona_id):
        return SimpleNamespace(system_prompt=Personas.prompt)

    async def get_default_persona_v3(self, umo=None):
        return {"name": "小雨", "prompt": Personas.prompt}

    def get_persona_v3_by_id(self, persona_id):
        return {"name": persona_id, "prompt": Personas.prompt}


# other people talking in the group, so "群里分享见闻" switched off has something to chime in on
GROUP_CHATTER = (
    ("小王", "有人看昨晚的球赛吗"), ("阿杰", "这周末好像又要降温"), ("小王", "公司楼下新开了家奶茶店"),
    ("lily", "求推荐一部不烧脑的剧"), ("阿杰", "我家猫又把杯子推下去了"), ("lily", "今天地铁挤死了"),
)


class GroupHistory:
    """AstrBot's platform message history for the group: the newest page, oldest first, UTC times."""

    def __init__(self):
        self.rows: list[SimpleNamespace] = []

    def add(self, when: datetime, sender: str, text: str, bot: bool = False) -> None:
        self.rows.append(SimpleNamespace(
            created_at=when.astimezone(timezone.utc).replace(tzinfo=None), sender_id="bot" if bot else sender,
            sender_name="bot" if bot else sender, content={"type": "bot" if bot else "user", "message": [{"type": "plain", "text": text}]},
        ))

    async def get(self, platform_id, user_id, page=1, page_size=20):
        if user_id != GROUP:
            return []
        rows = sorted(self.rows, key=lambda row: row.created_at, reverse=True)
        # the real manager reverses what its database returns; newest first here hid a bug for weeks
        return rows[(page - 1) * page_size:page * page_size][::-1]

class Context:
    def __init__(self, model):
        self.model = model
        self.message_history_manager = GroupHistory()
        self.sent: list[tuple[str, str]] = []
        self.conversation_manager = Conversations()
        self.persona_manager = Personas()
        self.registered_web_apis: list = []
        self.transcript: list | None = None
        self.clock = lambda: None

    def get_config(self):
        return {"timezone": "Asia/Taipei"}

    def get_using_provider(self, *_args, **_kwargs):
        return self.model

    def get_provider_by_id(self, _provider_id):
        return self.model

    def get_all_stars(self):
        return []

    def register_web_api(self, *args, **_kwargs):
        self.registered_web_apis.append(args)

    async def send_message(self, umo, chain):
        text = "".join(str(getattr(part, "text", "") or "") for part in (chain or []))
        self.sent.append((umo, text))
        if umo == GROUP and self.clock() is not None:
            self.message_history_manager.add(self.clock(), "bot", text, bot=True)
        if self.transcript is not None:
            self.transcript.append((self.clock(), umo, "她", text))
        return True


def event_for(umo: str, text: str):
    extras = {"handlers_parsed_params": None, "activated_handlers": []}
    return SimpleNamespace(
        unified_msg_origin=umo,
        message_str=text,
        message_obj=SimpleNamespace(message_str=text, raw_message=None),
        get_message_str=lambda: text,
        get_sender_id=lambda: "10001",
        get_sender_name=lambda: "主人",
        get_self_id=lambda: "bot",
        get_platform_name=lambda: "aiocqhttp",
        get_extra=lambda key, default=None: extras.get(key, default),
        set_extra=lambda key, value: extras.__setitem__(key, value),
        is_private_chat=lambda: "FriendMessage" in umo,
        get_result=lambda: None,
        stop_event=lambda: None,
        plain_result=lambda text: text,
    )


# --set section.key=value, applied last (value read as JSON when it parses: true, 3, "x")
OVERRIDES: list[str] = []


def _apply_overrides(config: dict) -> None:
    for item in OVERRIDES:
        path, _, raw = item.partition("=")
        section, _, key = path.partition(".")
        try:
            value = json.loads(raw)
        except ValueError:
            value = raw
        config.setdefault(section, {})[key] = value


def config_for() -> dict:
    schema = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
    config = prompt_eval.schema_defaults(schema)
    config["friend_settings"].update({"enable": True, "session_list": [FRIEND]})
    config["group_settings"].update({"enable": True, "session_list": [GROUP]})
    config.setdefault("personal_network_integration", {})["enable"] = False
    config.setdefault("calendar_settings", {})["special_days"] = ["11-13 主人生日"]
    config.setdefault("reply_delay_settings", {})["enable"] = False
    _apply_overrides(config)
    return config


class SavingConfig(dict):
    def save_config(self):
        pass


async def simulate(
    days: int,
    start: date,
    data_root: Path,
    seed: int = 7,
    verbose: bool = False,
    from_data: Path | None = None,
    model=None,
) -> dict:
    """Run ``days`` days from ``start``; ``from_data`` is copied in first (e.g. an older version's data)."""
    if from_data is not None:
        shutil.copytree(from_data, data_root / "astrbot_plugin_simlife_world", dirs_exist_ok=True)
    panel_server.load_plugin_package()
    from astrbot.api.star import StarTools

    from astrbot_plugin_simlife_world import main as plugin_main

    # also runs against older versions of the plugin (used to produce upgrade fixtures)
    plugin_class = getattr(plugin_main, "SimLifeWorldPlugin", None) or plugin_main.ProactiveVirtualDailyPlugin

    previous_root, StarTools._root = StarTools._root, data_root
    rng = random.Random(seed)
    random.seed(seed)  # the plugin rolls its own dice with the module-level generator
    model = model or FakeModel(seed)
    context = Context(model)
    plugin = plugin_class(context, SavingConfig(config_for()))
    inject = getattr(plugin, "inject_life_state", None) or plugin.inject_virtual_state
    clock = {"now": datetime.combine(start, datetime.min.time(), tzinfo=TZ).replace(hour=7)}
    plugin._now = lambda: clock["now"]
    context.transcript = []
    context.clock = lambda: clock["now"]
    scheduler = FakeScheduler()
    plugin.runtime.scheduler = scheduler
    deliver = plugin._deliver

    async def recording_deliver(umo, persona, plan, intent, *args, **kwargs):
        # the reason the plugin gives the model; the fake model ignores it, a real one writes from it
        context.transcript.append((clock["now"], umo, "由头", " ".join(str(intent).split())[:90]))
        return await deliver(umo, persona, plan, intent, *args, **kwargs)

    plugin._deliver = recording_deliver
    chat_failures = 0
    collector = Collector()
    astrbot_logger = logging.getLogger("astrbot")
    previous_level = astrbot_logger.level
    astrbot_logger.setLevel(logging.INFO)
    astrbot_logger.addHandler(collector)
    steps = 0
    messages = 0
    injected: list[int] = []
    said: dict[int, int] = {}
    chat_history: dict[str, list[dict]] = {}
    try:
        try:
            from astrbot_plugin_simlife_world.core.mixins import admin_commands

            admin_commands.UPGRADE_NOTICE_DELAY_SECONDS = 0
        except (ImportError, AttributeError):
            pass  # older versions have no upgrade notice
        await plugin.initialize()
        notice = getattr(plugin, "_upgrade_notice_task", None)
        if notice is not None:
            await notice
        # Only stop this plugin's real-time loops. Other tasks may belong to
        # the caller running several checks in the same event loop.
        loops = [task for task in (getattr(plugin, "_interaction_task", None),
                                   getattr(plugin, "_decision_task", None)) if task is not None]
        for task in loops:
            task.cancel()
        await asyncio.gather(*loops, return_exceptions=True)
        for offset in range(days):
            day = start + timedelta(days=offset)
            for hour, minute in ((7, 20), (9, 30), (12, 10), (15, 0), (18, 40), (20, 30), (22, 50)):
                clock["now"] = datetime.combine(day, datetime.min.time(), tzinfo=TZ).replace(hour=hour, minute=minute)
                steps += 1
                if hour == 7:
                    clock["now"] = clock["now"].replace(minute=0)
                    await plugin._refresh_all(force=False)
                    clock["now"] = clock["now"].replace(minute=minute)
                if rng.random() < 0.5:
                    for back in sorted(rng.sample(range(2, 30), rng.randint(1, 3)), reverse=True):
                        name, line = rng.choice(GROUP_CHATTER)
                        context.message_history_manager.add(clock["now"] - timedelta(minutes=back), name, line)
                await scheduler.run_due(clock["now"])  # jobs due since the last checkpoint happened before now
                if rng.random() < CHAT_CHANCE:
                    umo = FRIEND if rng.random() < 0.75 else GROUP
                    slot = CHATS[hour]
                    text = slot[said.get(hour, 0) % len(slot)]
                    said[hour] = said.get(hour, 0) + 1
                    messages += 1
                    event = event_for(umo, text)
                    context.transcript.append((clock["now"], umo, "主人", text))
                    if umo == GROUP:
                        context.message_history_manager.add(clock["now"], "主人", text)
                    if umo == FRIEND:
                        await plugin.on_friend_message(event)
                    else:
                        await plugin.on_group_message(event)
                    real = isinstance(model, RealModel)
                    history = chat_history.setdefault(umo, [])
                    persona_prompt = ""
                    if real:
                        try:
                            persona_prompt = str((await plugin.personas.resolve(umo)).prompt or "")
                        except Exception:
                            persona_prompt = ""
                    request = SimpleNamespace(
                        prompt=text, system_prompt=persona_prompt, contexts=list(history[-16:]),
                        extra_user_content_parts=[], func_tool=None,
                    )
                    await inject(event, request)
                    injected.append(sum(len(str(getattr(part, "text", ""))) for part in request.extra_user_content_parts))
                    if real:
                        # her reply from the real model, with everything the plugin added, as AstrBot would send it
                        reply = await real_reply(model, umo, text, request, history)
                    else:
                        # her reply, as AstrBot's own chat model would give it
                        reply = rng.choice(REPLIES)
                    if reply is None:
                        chat_failures += 1
                        history.append({"role": "user", "content": text})
                        context.transcript.append((clock["now"], umo, "调用失败", "聊天模型未返回有效回复"))
                    else:
                        respond = getattr(plugin, "track_delayed_llm_response", None)
                        response = SimpleNamespace(completion_text=reply)
                        if respond is not None:
                            await respond(event, response)
                        reply = str(response.completion_text or "")  # what she actually sends after the plugin's last touches
                        history += [{"role": "user", "content": text}, {"role": "assistant", "content": reply}]
                        context.transcript.append((clock["now"], umo, "她回", reply))
                        if umo == GROUP:
                            context.message_history_manager.add(clock["now"], "bot", reply, bot=True)
                await plugin._run_decision_opportunities()
                await scheduler.run_due(clock["now"])
                for endpoint in PANEL_GETS:
                    plugin.view_api.dispatch(endpoint, "GET", {"persona": "小雨"}, {})
            if hasattr(plugin, "_cmd_followups"):
                plugin._cmd_followups(FRIEND)
    finally:
        await plugin.terminate()
        astrbot_logger.removeHandler(collector)
        astrbot_logger.setLevel(previous_level)
        StarTools._root = previous_root
    problems = [f"{record.levelname} {record.getMessage()}" for record in collector.records]
    report = {
        "days": days,
        "steps": steps,
        "sent": len(context.sent),
        "sent_by_chat": {chat: sum(1 for umo, _ in context.sent if umo == chat) for chat in (FRIEND, GROUP)},
        "model_calls": model.by_purpose,
        "jobs_fired": scheduler.fired,
        "owner_messages": messages,
        "chat_failures": chat_failures,
        "injected_chars_max": max(injected, default=0),
        "injected_chars_avg": round(sum(injected) / len(injected)) if injected else 0,
        "problems": problems,
        "transcript": [
            {"at": at.strftime("%m-%d %H:%M"), "chat": "私聊" if "Friend" in umo else "群聊", "who": who, "text": text}
            for at, umo, who, text in context.transcript
        ],
    }
    if verbose:
        for line in collector.info:
            print("  ·", line)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--days", type=int, default=5)
    parser.add_argument("--start", default="2026-11-10")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--real", action="store_true", help="use a real model (OpenAI-compatible) instead of the fake one")
    parser.add_argument("--base-url", default=os.environ.get("SIMLIFE_EVAL_BASE_URL", "https://api.openai.com/v1"))
    parser.add_argument("--model", default=os.environ.get("SIMLIFE_EVAL_MODEL", "gpt-4o-mini"))
    parser.add_argument("--api-key-env", default="SIMLIFE_EVAL_API_KEY", help="environment variable holding the API key")
    parser.add_argument("--from-data", type=Path, help="start from a copy of this data directory (e.g. an older version's)")
    parser.add_argument("--keep", action="store_true", help="keep the data directory and print where it is")
    parser.add_argument("-v", "--verbose", action="store_true", help="print the plugin's info log")
    parser.add_argument("-t", "--transcript", action="store_true", help="print the chats: what the owner said and what she sent")
    parser.add_argument("--persona-file", type=Path, help="a text file with the persona prompt to use (e.g. your real character)")
    parser.add_argument("--num-ctx", type=int, default=0, help="Ollama only: context length per request (uses /api/chat), e.g. 16384; the schedule prompt alone is about 12k tokens")
    parser.add_argument("--set", action="append", default=[], metavar="SECTION.KEY=VALUE", help="override a setting, e.g. group_settings.share_life_enable=false")
    args = parser.parse_args()
    OVERRIDES.extend(args.set)
    if args.persona_file:
        Personas.prompt = args.persona_file.read_text(encoding="utf-8").strip() or Personas.prompt
    model = None
    if args.real:
        key = os.environ.get(args.api_key_env, "")
        if not key and not args.num_ctx:
            parser.error(f"set the API key in the environment variable {args.api_key_env} first")
        model = RealModel(args.base_url, args.model, key, args.num_ctx)
    root = Path(tempfile.mkdtemp(prefix="simlife-sim-"))
    try:
        report = asyncio.run(simulate(
            args.days, date.fromisoformat(args.start), root, args.seed, args.verbose, args.from_data, model
        ))
    finally:
        if args.keep:
            print("data:", root / "astrbot_plugin_simlife_world")
        else:
            shutil.rmtree(root, ignore_errors=True)
    if args.transcript:
        day = ""
        for line in report["transcript"]:
            if line["at"][:5] != day:
                day = line["at"][:5]
                print(f"\n== {day}")
            print(f"{line['at'][6:]} [{line['chat']}] {line['who']}：{line['text']}")
        print()
    print(json.dumps({key: value for key, value in report.items() if key not in ("problems", "transcript")}, ensure_ascii=False, indent=2))
    for problem in report["problems"]:
        print(" !", problem)
    return 1 if report["problems"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
