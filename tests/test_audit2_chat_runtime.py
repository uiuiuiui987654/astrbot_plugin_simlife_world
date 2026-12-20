"""Audit 2, chat runtime: agent-busy release, after-send records, gift labels, reply delay, segmenting."""

import ast
import asyncio
import json
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from zoneinfo import ZoneInfo

from astrbot.api.message_components import Plain, Reply
from astrbot.core.utils.session_lock import session_lock_manager

from astrbot_plugin_simlife_world.core import her_name
from astrbot_plugin_simlife_world.core.message_segmenter import ProactiveMessageSegmenter
from astrbot_plugin_simlife_world.core.mixins import hooks as hooks_module
from astrbot_plugin_simlife_world.core.mixins.common import _requested_gift_label
from astrbot_plugin_simlife_world.core.mixins.group_chat import GroupChatMixin
from astrbot_plugin_simlife_world.core.mixins.hooks import HooksMixin
from astrbot_plugin_simlife_world.core.mixins.incoming import IncomingMixin
from astrbot_plugin_simlife_world.core.mixins.reply_delay import ReplyDelayMixin
from astrbot_plugin_simlife_world.core.mixins.runtime_state import RuntimeStateMixin
from astrbot_plugin_simlife_world.core.models import TimelineItem
from astrbot_plugin_simlife_world.core.reply_delay import (
    ReplyDelayCoordinator,
    ReplyDelayPolicy,
    need_delay_seconds,
)
from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads(ROOT.joinpath("_conf_schema.json").read_text(encoding="utf-8"))
NOW = datetime(2026, 8, 3, 16, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
FRIEND = "aiocqhttp:FriendMessage:42"


def _defaults(items):
    return {
        key: ({inner: spec["default"] for inner, spec in item["items"].items()} if item.get("type") == "object" else item["default"])
        for key, item in items.items()
        if item.get("type") == "object" or "default" in item
    }


DELAY_SHIPPED = _defaults(SCHEMA["reply_delay_settings"]["items"])
SEGMENT_SHIPPED = {
    key: value["default"]
    for key, value in SCHEMA["delivery_settings"]["items"]["segmented_reply_settings"]["items"].items()
    if "default" in value
}


def agent_host():
    plugin = object.__new__(SimLifeWorldPlugin)
    plugin.config = {"delivery_settings": {}}
    plugin._now = lambda: NOW
    plugin._conversation_generations = {}
    plugin._conversation_activity_at = {}
    plugin._active_agent_counts = {}
    plugin._agent_release_tasks = set()
    plugin._pending_agent_runs = {}
    plugin._agent_active_since = {}
    plugin._schedule_idle = Mock()
    return plugin


def extras_event(umo=FRIEND):
    extras = {}
    return SimpleNamespace(unified_msg_origin=umo, get_extra=extras.get, set_extra=extras.__setitem__)


async def drain(plugin):
    while plugin._agent_release_tasks:
        await asyncio.gather(*tuple(plugin._agent_release_tasks))


class AgentRelease(unittest.IsolatedAsyncioTestCase):
    """chat-entry#1 / reply-delay-segment#1: a model error (no on_agent_done) must not leave the chat busy."""

    async def test_llm_error_without_agent_done_still_releases(self):
        plugin = agent_host()
        event = extras_event()
        with patch.object(hooks_module, "_session_lock_held", return_value=True):
            async with session_lock_manager.acquire_lock(FRIEND):
                await plugin.mark_agent_active(event, None)
                await asyncio.sleep(0)
                self.assertTrue(plugin._agent_is_active(FRIEND))
            await drain(plugin)
        self.assertFalse(plugin._agent_is_active(FRIEND))
        self.assertEqual(plugin._active_agent_counts, {})
        plugin._schedule_idle.assert_called_once_with(FRIEND)

    async def test_normal_run_is_released_once(self):
        plugin = agent_host()
        first, second = extras_event(), extras_event()
        with patch.object(hooks_module, "_session_lock_held", return_value=True):
            async with session_lock_manager.acquire_lock(FRIEND):
                await plugin.mark_agent_active(first, None)
                await plugin.mark_agent_active(second, None)
                await plugin.defer_agent_release(first, None, None)
                await plugin.defer_agent_release(first, None, None)  # a repeated done changes nothing
                await asyncio.sleep(0)
            # only after the lock: wait for the first release, the second run is still counted
            self.assertEqual(plugin._active_agent_counts[FRIEND], 2)
            await drain(plugin)
        # the watchdog of the run that never reported done released it; no count went below zero
        self.assertEqual(plugin._active_agent_counts, {})
        plugin._schedule_idle.assert_called_once_with(FRIEND)

    async def test_overlapping_run_keeps_the_chat_busy(self):
        plugin = agent_host()
        first, second = extras_event(), extras_event()
        await plugin.mark_agent_active(first, None)
        await plugin.mark_agent_active(second, None)
        await plugin.defer_agent_release(first, None, None)
        await drain(plugin)
        self.assertTrue(plugin._agent_is_active(FRIEND))
        await plugin.defer_agent_release(second, None, None)
        await drain(plugin)
        self.assertFalse(plugin._agent_is_active(FRIEND))

    def test_stale_count_is_dropped(self):
        plugin = agent_host()
        plugin._active_agent_counts[FRIEND] = 1
        plugin._agent_active_since[FRIEND] = NOW - timedelta(minutes=20)
        self.assertFalse(plugin._agent_is_active(FRIEND))
        self.assertNotIn(FRIEND, plugin._active_agent_counts)
        plugin._active_agent_counts[FRIEND] = 1
        plugin._agent_active_since[FRIEND] = NOW - timedelta(minutes=2)
        self.assertTrue(plugin._agent_is_active(FRIEND))


class Plugin(HooksMixin, GroupChatMixin):
    pass


class SegmentedReply(unittest.IsolatedAsyncioTestCase):
    """chat-entry#2: AstrBot's segmented reply splits the text after the decorating hook."""

    async def run_case(self, after):
        origin = "qq:FriendMessage:1"
        text = "晚饭吃的番茄面。我晚点发你照片！"
        plugin = Plugin()
        plugin.config = {}
        plugin._now = lambda: datetime(2026, 11, 23, 19)
        plugin._is_conversation_event = lambda _event: True
        plugin._schedule_available_for_umo = lambda _origin: True
        plugin._chat_schedule_settings = lambda: {"keywords": ["晚饭"]}
        plugin._chat_schedule_tasks = set()
        plugin._detect_chat_activity = AsyncMock()
        plugin._note_her_promises = AsyncMock()
        plugin._note_her_body = AsyncMock()
        plugin._note_meals_told = AsyncMock()
        plugin._maybe_queue_give_request = Mock()
        plugin.personas = SimpleNamespace(resolve=AsyncMock(return_value=SimpleNamespace(id="a")))
        extras = {"simlife_llm_request": SimpleNamespace(system_prompt="")}
        result = SimpleNamespace(chain=[Plain(text)], is_llm_result=lambda: True)
        event = SimpleNamespace(
            unified_msg_origin=origin, get_message_str=lambda: "晚饭吃了啥", get_result=lambda: result,
            get_extra=extras.get, set_extra=extras.__setitem__, _has_send_oper=False,
        )
        await plugin._do_humanize_outgoing(event)
        # typed without full stops, a line per sentence: this is what goes out and what is recorded
        text = result.chain[0].text
        self.assertEqual(text, "晚饭吃的番茄面\n我晚点发你照片！")
        result.chain = after(text)
        event._has_send_oper = True
        await plugin._do_maybe_schedule_chat_activity(event)
        await asyncio.gather(*plugin._chat_schedule_tasks)
        return plugin, text

    async def test_segmented_text_still_counts(self):
        plugin, text = await self.run_case(lambda sent: [Plain("晚饭吃的番茄面"), Plain("我晚点发你照片！")])
        plugin._note_her_promises.assert_awaited_once_with("qq:FriendMessage:1", text)
        plugin._note_meals_told.assert_awaited_once_with("qq:FriendMessage:1", text)

    async def test_reasoning_prefix_is_ignored(self):
        plugin, text = await self.run_case(
            lambda sent: [Plain("🤔 思考: 想想\n\n────\n"), Reply(id="q"), Plain(sent)]
        )
        plugin._note_her_promises.assert_awaited_once_with("qq:FriendMessage:1", text)

    async def test_other_text_is_still_refused(self):
        plugin, _ = await self.run_case(lambda sent: [Plain("晚饭吃的番茄面"), Plain("别的话。")])
        plugin._note_her_promises.assert_not_awaited()


class CameraInGroups(unittest.IsolatedAsyncioTestCase):
    """chat-entry#5: a group request neither sees nor uses up the panel photo events."""

    async def rules(self, umo):
        plugin = Plugin()
        plugin.config = {}
        plugin._camera_awareness_context = AsyncMock(return_value="【刚刚拍照】沙发")
        req = SimpleNamespace(system_prompt="", extra_user_content_parts=[], image_urls=[], prompt="")
        event = SimpleNamespace(unified_msg_origin=umo, get_message_str=lambda: "刚拍的照片看到没", get_extra=lambda *_: None)
        await plugin._add_chat_rules(event, req, schedule_allowed=False)
        return plugin, req

    async def test_group_skips_camera(self):
        plugin, req = await self.rules("qq:GroupMessage:555")
        plugin._camera_awareness_context.assert_not_awaited()
        self.assertFalse(any("刚刚拍照" in str(getattr(part, "text", "")) for part in req.extra_user_content_parts))

    async def test_private_gets_camera(self):
        plugin, req = await self.rules("qq:FriendMessage:1")
        plugin._camera_awareness_context.assert_awaited_once()
        self.assertTrue(any("刚刚拍照" in str(getattr(part, "text", "")) for part in req.extra_user_content_parts))


class GiftLabels(unittest.TestCase):
    """chat-entry#3 / #4: invitations and talk about other people are not hand-overs."""

    def setUp(self):
        her_name.configure({"character_settings": {"display_name": "小雨"}})

    def tearDown(self):
        her_name.configure(None)

    def test_her_invitations_are_not_requests(self):
        for text in (
            "下次带我去看海嘛", "你什么时候带我去吃火锅", "那你周末送我回家吧", "哈哈你拿我开涮",
            "你带我走吧", "今天你送我的花好香", "好呀，周末带我出去玩", "今天送我到楼下就好", "你来带我嘛",
        ):
            with self.subTest(text=text):
                self.assertIsNone(_requested_gift_label(text, ["浴巾", "花"]))

    def test_her_real_requests(self):
        self.assertEqual(_requested_gift_label("帮我拿条浴巾", ["浴巾"]), "把浴巾递给小雨")
        self.assertEqual(_requested_gift_label("浴巾在床上，顺手递我一下"), "把浴巾递给小雨")
        self.assertEqual(_requested_gift_label("把水拿给我嘛"), "把水递给小雨")
        self.assertEqual(_requested_gift_label("帮我把手机拿给我一下", ["手机"]), "把手机递给小雨")
        self.assertEqual(_requested_gift_label("麻烦你把杯子递我一下"), "把杯子递给小雨")

    def test_owner_talk_about_others(self):
        for text in (
            "我妈送了条围巾给他", "我刚给他带了杯咖啡", "同事拿了盒月饼给他", "我待会拿手机给你看照片",
            "我拿给你看", "给他送过去了", "我带个朋友给你认识", "我妈送了条围巾给她",
        ):
            with self.subTest(text=text):
                self.assertIsNone(IncomingMixin._give_action_label(text))

    def test_owner_gifts(self):
        self.assertEqual(IncomingMixin._give_action_label("给你带了杯奶茶"), "把奶茶递给小雨")
        self.assertEqual(IncomingMixin._give_action_label("送条围巾给你"), "把围巾递给小雨")
        self.assertEqual(IncomingMixin._give_action_label("（拿了杯奶茶给她）"), "把奶茶递给小雨")
        self.assertEqual(IncomingMixin._give_action_label("给小雨带了束花"), "把花递给小雨")


class HerNameParsing(unittest.TestCase):
    """followups-owner#11."""

    def test_name_stops_at_the_sentence(self):
        cases = {
            "你叫小雨是一个大学生。": "小雨",
            "你叫小雨今年20岁": "小雨",
            "你叫做小雨，": "小雨",
            "你叫我主人，你叫小雨。": "小雨",
            "你叫我主人。": "",
            "你叫他老公。": "",
            "你叫小雨，是一个画画的女孩。": "小雨",
            "你叫「阿紫」，住在海边": "阿紫",
            "你的名字是 Lily。": "Lily",
        }
        for prompt, name in cases.items():
            with self.subTest(prompt=prompt):
                self.assertEqual(her_name.from_prompt(prompt), name)


HIGH = TimelineItem(id="h", start="11:00", end="14:00", activity="看剧", location="家", state="available", availability="high")
NORMAL = TimelineItem(id="n", start="11:00", end="14:00", activity="整理", location="家", state="available", availability="normal")
LOW = TimelineItem(id="l", start="11:00", end="14:00", activity="自习", location="图书馆", state="focus", availability="low")
NOON = datetime(2026, 7, 28, 12, 0)


class MergeOnlyNotice(unittest.IsolatedAsyncioTestCase):
    """reply-delay-segment#2 / nat-proactive#B5: a merge-window-only wait sends no 'please wait' notice."""

    def test_policy_marks_merge_only(self):
        policy = ReplyDelayPolicy({**DELAY_SHIPPED, "enable": True})
        active = policy.decide(NORMAL, NOON, 4, active_conversation=True)
        self.assertEqual((active.delay_seconds, active.merge_only), (6, True))
        zero = policy.decide(HIGH, NOON, 4)
        self.assertEqual((zero.delay_seconds, zero.merge_only), (6, True))
        broken = ReplyDelayPolicy({"merge_window_seconds": 6, "max_delay_seconds": 1800,
                                   "delay_formulas": {"low": "__import__('os')"}}).decide(LOW, NOON, 4)
        self.assertEqual((broken.delay_seconds, broken.merge_only), (6, True))
        thirsty = policy.decide(HIGH, NOON, 4, needs={"hydration": 0})
        self.assertFalse(thirsty.merge_only)

    async def notices(self, item, *, active=False):
        plugin = ReplyDelayMixin()
        plugin._schedule_available_for_umo = lambda _umo: True
        plugin._now = lambda: NOON
        plugin._arrival_time = lambda _event: NOON
        plugin._life_needs = lambda *_: {}
        plugin.personas = SimpleNamespace(resolve=AsyncMock(return_value=SimpleNamespace(id="alice")))
        queue = ReplyDelayCoordinator()
        if active:
            queue.mark_replied(FRIEND, NOON - timedelta(seconds=10), 300)
        plugin.reply_delay_coordinator = queue
        plugin.reply_delay_policy = ReplyDelayPolicy({**DELAY_SHIPPED, "enable": True})
        plugin.storage = SimpleNamespace(get_plan=lambda *_: SimpleNamespace(has_schedule=True))
        plugin.context = SimpleNamespace(send_message=AsyncMock())
        extras = {}
        event = SimpleNamespace(
            unified_msg_origin=FRIEND, get_message_str=lambda: "在吗", get_messages=lambda: [Plain("在吗")],
            get_sender_id=lambda: "42", get_sender_name=lambda: "用户", get_extra=extras.get,
            set_extra=extras.__setitem__, stop_event=Mock(),
        )
        with patch.object(queue, "settle", AsyncMock(return_value=())), \
             patch("astrbot_plugin_simlife_world.core.mixins.reply_delay.timeline_item_at", return_value=item):
            await plugin._prepare_reply_delay(event)
        return plugin.context.send_message

    async def test_no_notice_for_merge_only_waits(self):
        (await self.notices(NORMAL, active=True)).assert_not_awaited()
        (await self.notices(HIGH, active=True)).assert_not_awaited()
        (await self.notices(HIGH)).assert_not_awaited()

    async def test_real_delay_still_notifies(self):
        # nat-proactive#P2: only a wait of 2 minutes or more gets the notice, so pin random(60, 300) at 300
        with patch("random.uniform", return_value=300):
            (await self.notices(LOW)).assert_awaited_once()


class Hydration(unittest.TestCase):
    """reply-delay-segment#5."""

    def test_zero_hydration_is_thirsty(self):
        self.assertEqual(need_delay_seconds({"hydration": 0}), need_delay_seconds({"hydration": 1}))
        self.assertEqual(need_delay_seconds({"hydration": 0}), 10)
        self.assertEqual(need_delay_seconds({}), 0)
        self.assertEqual(need_delay_seconds({"hydration": "bad"}), 0)


class SegmentRuns(unittest.TestCase):
    """reply-delay-segment#3."""

    def split(self, text, **settings):
        return ProactiveMessageSegmenter({**SEGMENT_SHIPPED, **settings}).split(text).segments

    def test_runs_stay_together(self):
        self.assertEqual(self.split("嗯……今天好累啊"), ["嗯……", "今天好累啊"])
        self.assertEqual(self.split("真的吗？！你也去了"), ["真的吗？！", "你也去了"])
        self.assertEqual(self.split("哈哈哈~~等你回来"), ["哈哈哈~~", "等你回来"])
        self.assertEqual(self.split("啊？？？"), ["啊？？？"])
        self.assertEqual(self.split("好呀！\n\n等你"), ["好呀！", "等你"])
        self.assertEqual(self.split("下班啦！Want tea?\n我请客。"), ["下班啦！", "Want tea?", "我请客。"])


class StaleLoops(unittest.IsolatedAsyncioTestCase):
    """reply-delay-segment#6: only this plugin's own loops are cancelled."""

    @staticmethod
    def loop_class(name, filename):
        source = f"import asyncio\nclass {name}:\n    async def _decision_loop(self):\n        await asyncio.sleep(3600)\n"
        namespace = {}
        exec(compile(source, filename, "exec"), namespace)
        return namespace[name]

    async def test_foreign_loops_survive(self):
        own = self.loop_class("ProactiveMixin", str(ROOT / "core" / "mixins" / "proactive.py"))
        foreign_same_name = self.loop_class("ProactiveMixin", str(ROOT.parent / "other_plugin" / "main.py"))
        foreign = self.loop_class("OtherPlugin", str(ROOT.parent / "other_plugin" / "main.py"))

        async def poll_interaction_loop():
            await asyncio.sleep(3600)

        tasks = [asyncio.create_task(coro) for coro in (
            own()._decision_loop(), foreign_same_name()._decision_loop(), foreign()._decision_loop(), poll_interaction_loop(),
        )]
        await asyncio.sleep(0)
        try:
            await RuntimeStateMixin()._cancel_stale_loops()
            self.assertEqual([task.cancelled() for task in tasks], [True, False, False, False])
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


def _main_functions():
    tree = ast.parse(ROOT.joinpath("main.py").read_text(encoding="utf-8"))
    return {node.name: node for node in ast.walk(tree) if isinstance(node, ast.AsyncFunctionDef)}


class CommandArgs(unittest.TestCase):
    """commands-tools#8: free-text arguments take the rest of the line."""

    def test_free_text_params_are_greedy(self):
        functions = _main_functions()
        for name in ("long_term_import", "long_term_generate", "long_term_regenerate", "long_term_reject",
                     "rewrite_schedule", "rewrite_daily_timeline", "rewrite_daily_outfit"):
            with self.subTest(name=name):
                default = functions[name].args.defaults[-1]
                self.assertIsInstance(default, ast.Name)
                self.assertEqual(default.id, "GreedyStr")

    async def _import(self, content):
        plugin = object.__new__(SimLifeWorldPlugin)
        plugin._cmd_long_term_import = AsyncMock(return_value="ok")
        event = SimpleNamespace(plain_result=lambda text: text)
        return [item async for item in plugin.long_term_import(event, content)], plugin._cmd_long_term_import

    def test_import_keeps_the_whole_json_and_explains_empty(self):
        out, cmd = asyncio.run(self._import(' {"stages": [{"name": "秋季学期"}]} '))
        cmd.assert_awaited_once()
        self.assertEqual(json.loads(cmd.await_args.args[1]), {"stages": [{"name": "秋季学期"}]})
        out, cmd = asyncio.run(self._import(""))
        cmd.assert_not_awaited()
        self.assertIn("用法", out[0])


class ToolSchemas(unittest.TestCase):
    """x-llm-io#1: every llm_tool parameter is described in an Args section AstrBot can read."""

    def test_every_tool_parameter_has_a_typed_arg(self):
        import docstring_parser

        json_types = {"string", "number", "object", "array", "boolean"}
        aliases = {"int": "number", "float": "number", "str": "string", "bool": "boolean"}
        checked = 0
        for node in _main_functions().values():
            if not any(
                isinstance(dec, ast.Call) and getattr(dec.func, "attr", "") == "llm_tool" for dec in node.decorator_list
            ):
                continue
            checked += 1
            wanted = {arg.arg for arg in node.args.args[2:]}
            params = docstring_parser.parse(ast.get_docstring(node) or "").params
            with self.subTest(tool=node.name):
                self.assertEqual({param.arg_name for param in params}, wanted)
                for param in params:
                    self.assertIn(aliases.get(param.type_name, param.type_name), json_types)
        self.assertGreater(checked, 15)


if __name__ == "__main__":
    unittest.main()
