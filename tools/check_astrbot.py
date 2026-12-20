"""Exercise the plugin against a local AstrBot checkout without live accounts.

Run with AstrBot's Python environment:
    python tools/check_astrbot.py --astrbot-source /path/to/AstrBot

The worker uses a fresh temporary ASTRBOT_ROOT. Real framework types, handler
registration, scheduler and final-reply processing are used; no model or platform
is contacted. The parent removes all temporary data after the worker exits.
"""

from __future__ import annotations

import argparse
import asyncio
import ast
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "astrbot_plugin_simlife_world"


async def check_group_chatter() -> None:
    """AstrBot's own history manager decides the row order; a fake one once hid that it is oldest first."""
    from datetime import datetime, timedelta, timezone

    from astrbot.core.platform_message_history_mgr import PlatformMessageHistoryManager

    module = importlib.import_module(f"{PACKAGE}.core.group_chatter")
    now = datetime.now(timezone.utc)
    rows = [
        SimpleNamespace(
            id=number, sender_id="7", sender_name="小王", created_at=(now - timedelta(minutes=minutes)).replace(tzinfo=None),
            content={"type": "user", "message": [{"type": "plain", "text": text}]},
        )
        for number, (minutes, text) in enumerate(((300, "很久以前"), (12, "有人看球吗"), (9, "加时绝杀")))
    ]
    database = SimpleNamespace(get_platform_message_history=AsyncMock(return_value=rows[::-1]))
    context = SimpleNamespace(message_history_manager=PlatformMessageHistoryManager(database))
    heard = await module.recent(context, "qq:GroupMessage:1", now)
    # oldest first; lines past five minutes carry their age (group_chatter.AGE_MARK)
    assert heard == ["[12分钟前] 小王：有人看球吗", "[9分钟前] 小王：加时绝杀"], heard


async def check() -> dict:
    import astrbot
    from astrbot.api.event import AstrMessageEvent
    from astrbot.api.message_components import Image, Plain
    from astrbot.api.star import Context
    from astrbot.core.agent.message import TextPart, ThinkPart
    from astrbot.core.agent.response import AgentStats
    from astrbot.core.agent.run_context import ContextWrapper
    from astrbot.core.agent.runners.base import AgentState
    from astrbot.core.agent.runners.tool_loop_agent_runner import ToolLoopAgentRunner
    from astrbot.core.astr_agent_hooks import MAIN_AGENT_HOOKS
    from astrbot.core.message.message_event_result import MessageEventResult, ResultContentType
    from astrbot.core.platform.astrbot_message import AstrBotMessage, MessageMember
    from astrbot.core.platform.message_type import MessageType
    from astrbot.core.platform.platform_metadata import PlatformMetadata
    from astrbot.core.provider.entities import LLMResponse, ProviderRequest
    from astrbot.core.pipeline.process_stage.method.agent_sub_stages.internal import InternalAgentSubStage
    from astrbot.core.star.star import star_map
    from astrbot.core.star.star_handler import star_handlers_registry

    spec = importlib.util.spec_from_file_location(PACKAGE, ROOT / "__init__.py", submodule_search_locations=[str(ROOT)])
    package = importlib.util.module_from_spec(spec)
    sys.modules[PACKAGE] = package
    spec.loader.exec_module(package)
    module = importlib.import_module(f"{PACKAGE}.main")
    assert "tests.astrbot_stub" not in sys.modules, "real framework check must not use the stub"
    context = object.__new__(Context)
    context._config = {"timezone": "Asia/Taipei"}
    context.registered_web_apis = []
    plugin = module.SimLifeWorldPlugin(context, {"delivery_settings": {"decision_loop_enable": False}})
    assert plugin.data_dir.resolve().is_relative_to(Path(os.environ["ASTRBOT_ROOT"]).resolve())
    metadata = star_map[module.__name__]
    metadata.star_cls = plugin
    metadata.name = PACKAGE
    handlers = star_handlers_registry.get_handlers_by_module_name(module.__name__)
    tree = ast.parse((ROOT / "main.py").read_text(encoding="utf-8"))
    expected = {node.name for node in ast.walk(tree) if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef))
                and any(isinstance(decorator, ast.Call) for decorator in node.decorator_list)}
    registered = {handler.handler_name for handler in handlers}
    assert expected == registered, f"handler registration differs: missing={expected - registered}, extra={registered - expected}"
    for handler in handlers:
        handler.handler = getattr(plugin, handler.handler_name)
    try:
        await plugin.initialize()
        assert context.registered_web_apis, "panel API not registered"
        assert plugin.runtime.scheduler.running
        care_job = plugin.runtime.scheduler.get_job("pvd:self-care")
        assert care_job and care_job.trigger.interval.total_seconds() == 3600
        # State recording is tested separately; here no real persona/account exists.
        plugin._note_her_promises = AsyncMock()
        plugin._note_her_body = AsyncMock()
        plugin._note_meals_told = AsyncMock()
        plugin._maybe_queue_give_request = lambda *_args: None
        plugin.personas.resolve = AsyncMock(return_value=SimpleNamespace(id="integration"))
        plugin._schedule_idle = lambda *_args: None

        for message_type in (MessageType.FRIEND_MESSAGE, MessageType.GROUP_MESSAGE):
            message = AstrBotMessage()
            message.type = message_type
            message.self_id = "90001"
            message.sender = MessageMember(user_id="10001", nickname="测试用户")
            message.message = []
            event = AstrMessageEvent("晚安", message, PlatformMetadata("aiocqhttp", "test only", "offline"), "10001")
            for result_type in (ResultContentType.GENERAL_RESULT, ResultContentType.AGENT_RUNNER_ERROR,
                                ResultContentType.STREAMING_RESULT, ResultContentType.STREAMING_FINISH):
                original = "余额：100元\n\n  错误：请配置模型。"
                result = MessageEventResult().message(original).set_result_content_type(result_type)
                event.set_result(result)
                await plugin.humanize_outgoing(event)
                assert result.chain[0].text == original, f"non-dialogue result changed: {result_type}"
            picture = Image.fromURL("https://example.invalid/image.png")
            result = MessageEventResult(chain=[Plain("小雨：早安。"), picture, Plain("")])
            result.set_result_content_type(ResultContentType.LLM_RESULT)
            event.set_result(result)
            await plugin.humanize_outgoing(event)
            # typed the way people chat: no full stop at the end
            assert result.chain[0].text == "早安" and result.chain[1] is picture
            assert result.chain[2].text == "", "empty image spacer became extra dialogue"
            run_context = ContextWrapper(context=SimpleNamespace(event=event), messages=[])
            await MAIN_AGENT_HOOKS.on_agent_begin(run_context)
            response = LLMResponse(role="assistant", completion_text="小雨：晚安，明天见。", reasoning_content="private reasoning")
            runner = ToolLoopAgentRunner()
            runner._state = AgentState.RUNNING
            runner.stats = AgentStats()
            runner.run_context = run_context
            runner.agent_hooks = MAIN_AGENT_HOOKS
            runner._pending_follow_ups = []
            await runner._complete_with_assistant_response(response)
            assert response.completion_text == "晚安 明天见", response.completion_text
            final_message = run_context.messages[-1]
            stored = "".join(part.text for part in final_message.content if isinstance(part, TextPart))
            assert stored == response.completion_text, f"history still contains the discarded draft: {stored!r}"
            assert any(isinstance(part, ThinkPart) and part.think == "private reasoning" for part in final_message.content)
            stage = object.__new__(InternalAgentSubStage)
            stage.conv_manager = SimpleNamespace(update_conversation=AsyncMock())
            req = ProviderRequest(prompt="晚安", conversation=SimpleNamespace(cid="integration"))
            await stage._save_to_history(event, req, response, run_context.messages, runner.stats)
            saved = stage.conv_manager.update_conversation.await_args.kwargs["history"]
            self_text = saved[-1]["content"]
            if isinstance(self_text, list):
                self_text = "".join(part.get("text", "") for part in self_text if part.get("type") == "text")
            assert self_text == response.completion_text, "framework history serialization restored the draft"
            await asyncio.gather(*tuple(plugin._agent_release_tasks))
            assert not plugin._agent_is_active(event.unified_msg_origin)
    finally:
        await plugin.terminate()
        await asyncio.sleep(0)  # APScheduler completes its deferred shutdown.
    assert not context.registered_web_apis, "panel routes survived unload"
    assert not plugin.runtime.scheduler.running, "scheduler survived unload"
    assert plugin._interaction_task is None and plugin._decision_task is None
    await check_group_chatter()
    return {"astrbot": astrbot.__version__, "handlers": len(handlers), "lifecycle": "passed",
            "private_and_group_history": "passed", "history_serialization": "passed",
            "outgoing_result_scope": "passed", "group_chatter_history": "passed",
            "model_and_platform_calls": 0}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--astrbot-source", type=Path, required=True)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    source = args.astrbot_source.resolve()
    if not (source / "astrbot/__init__.py").is_file():
        parser.error("--astrbot-source must contain astrbot/__init__.py")
    if args.worker:
        sys.path.insert(0, str(source))
        print(json.dumps(asyncio.run(check()), ensure_ascii=False, indent=2))
        return 0
    with tempfile.TemporaryDirectory(prefix="simlife-framework-") as temporary:
        env = {**os.environ, "ASTRBOT_ROOT": temporary, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"}
        result = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--astrbot-source", str(source), "--worker"],
            cwd=temporary, env=env, check=False,
        )
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
