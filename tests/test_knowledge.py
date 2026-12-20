"""她的资料库，和群里接话不那么像人机：被叫闭嘴就闭嘴、没人理就少说、看不懂的词回头去查。"""

import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

from astrbot_plugin_simlife_world.core import group_reply, knowledge
from astrbot_plugin_simlife_world.core.knowledge import Hit, KnowledgeBase
from astrbot_plugin_simlife_world.core.message_generator import (
    GROUP_CHIME_RULE,
    ProactiveMessageGenerator,
    style_habits,
)
from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

TZ = ZoneInfo("Asia/Shanghai")
NOW = datetime(2026, 12, 3, 17, 35, tzinfo=TZ)
GROUP = "qq:GroupMessage:1"


def run(coro):
    return asyncio.run(coro)


class Notebook(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.kb = KnowledgeBase(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_put_get_and_find_in_a_message(self):
        self.kb.put("战雷", "《战争雷霆》的简称，一款开坦克飞机的军事对战网游。", source="https://x", now=NOW, aliases=["War Thunder"])
        self.assertEqual(self.kb.get("  战雷 ").term, "战雷")
        self.assertEqual(self.kb.get("war thunder").term, "战雷")
        found = self.kb.find_in("你们战雷今天又封号了？")
        self.assertEqual([entry.term for entry in found], ["战雷"])
        self.assertEqual(self.kb.find_in("今天吃什么"), [])

    def test_learning_again_replaces_and_keeps_aliases(self):
        self.kb.put("战雷", "旧的", now=NOW, aliases=["WT"])
        self.kb.put("战雷", "新的说明", now=NOW)
        entries = self.kb.entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].note, "新的说明")
        self.assertIn("WT", entries[0].aliases)

    def test_too_short_or_bare_numbers_are_not_kept(self):
        self.assertIsNone(self.kb.put("90", "游戏等级", now=NOW))
        self.assertIsNone(self.kb.put("游", "x", now=NOW))
        self.assertIsNone(self.kb.put("什么", "x", now=NOW))
        self.assertIsNone(self.kb.put("原神", "", now=NOW))

    def test_full_notebook_forgets_the_least_used(self):
        self.kb.put("词一", "一", now=NOW, max_entries=2)
        self.kb.put("词二", "二", now=NOW, max_entries=2)
        self.kb.mark_used(self.kb.find_in("词二"))
        self.kb.put("词三", "三", now=NOW, max_entries=2)
        self.assertEqual(sorted(e.term for e in self.kb.entries()), ["词三", "词二"])

    def test_forget(self):
        self.kb.put("原神", "米哈游的开放世界游戏", now=NOW)
        self.assertTrue(self.kb.forget("原神"))
        self.assertFalse(self.kb.forget("原神"))

    def test_daily_web_budget(self):
        self.assertTrue(self.kb.take_web_lookup(NOW, 2))
        self.assertTrue(self.kb.take_web_lookup(NOW, 2))
        self.assertFalse(self.kb.take_web_lookup(NOW, 2))
        self.assertTrue(self.kb.take_web_lookup(NOW + timedelta(days=1), 2))
        self.assertFalse(self.kb.take_web_lookup(NOW, 0))

    def test_broken_file_reads_as_empty(self):
        self.kb.path.write_text("{not json", encoding="utf-8")
        self.assertEqual(self.kb.entries(), [])
        self.assertIsNotNone(self.kb.put("原神", "游戏", now=NOW))

    def test_notes_block(self):
        self.assertEqual(knowledge.notes_block([]), "")
        self.kb.put("战雷", "军事对战网游", now=NOW)
        block = knowledge.notes_block(self.kb.entries())
        self.assertIn("战雷：军事对战网游", block)
        self.assertIn("别照着念", block)


class SearchSetup(unittest.TestCase):
    def test_astrbot_choice_first_then_any_with_a_key(self):
        order = knowledge.search_providers({
            "websearch_provider": "tavily",
            "websearch_tavily_key": [],
            "websearch_deepseek_key": ["sk-1"],
            "websearch_bocha_key": "b-1",
        })
        self.assertEqual(order, [("deepseek", "sk-1"), ("bocha", "b-1")])
        order = knowledge.search_providers({"websearch_provider": "bocha", "websearch_deepseek_key": ["sk"], "websearch_bocha_key": ["b"]})
        self.assertEqual(order[0][0], "bocha")

    def test_no_keys(self):
        hits, error = run(knowledge.web_search({}, "战雷"))
        self.assertEqual(hits, [])
        self.assertIn("key", error)

    def test_summary_must_be_sure(self):
        self.assertEqual(knowledge.usable_summary("不确定"), "")
        self.assertEqual(knowledge.usable_summary("  《战争雷霆》，开坦克的网游。 "), "《战争雷霆》，开坦克的网游。")
        prompt = knowledge.summary_prompt("战雷", [Hit("战争雷霆", "u", "军事网游")], "战雷啊，我手残玩不来")
        self.assertIn("战雷啊，我手残玩不来", prompt)
        self.assertIn("军事网游", prompt)

    def test_settings_clamp(self):
        cfg = knowledge.settings({"knowledge_settings": {"daily_web_lookups": "x", "max_entries": -3, "enable": 0}})
        self.assertEqual(cfg["daily_web_lookups"], 30)
        self.assertEqual(cfg["max_entries"], 0)
        self.assertFalse(cfg["enable"])


class ChimeVoice(unittest.TestCase):
    def test_rule_leans_quiet_and_varies_the_shape(self):
        self.assertIn("潜水", GROUP_CHIME_RULE)
        self.assertIn("人机", GROUP_CHIME_RULE)
        self.assertIn('"unknown"', GROUP_CHIME_RULE)

    def test_unknown_words_are_read_from_the_decision(self):
        verdict = ProactiveMessageGenerator.parse_decision(
            '{"decision":"silent","reason":"看不懂","text":"","unknown":["战雷","斟茶"]}'
        )
        self.assertEqual(verdict["unknown"], ["战雷", "斟茶"])
        self.assertEqual(ProactiveMessageGenerator.parse_decision('{"decision":"send","text":"笑死"}')["unknown"], [])
        self.assertEqual(
            ProactiveMessageGenerator.parse_decision('{"decision":"silent","unknown":"战雷，斟茶"}')["unknown"], ["战雷", "斟茶"]
        )

    def test_unknown_words_wait_for_the_mixin(self):
        generator = ProactiveMessageGenerator(SimpleNamespace(), {}, None)
        generator._ask = AsyncMock(return_value='{"decision":"silent","reason":"没看懂","text":"","unknown":["战雷"]}')
        self.assertEqual(run(generator._answer(GROUP, "p", True)), "")
        self.assertEqual(generator.take_unknown_terms(GROUP), ["战雷"])
        self.assertEqual(generator.take_unknown_terms(GROUP), [])

    def test_a_row_of_verdicts_is_named(self):
        real = [
            "防空这东西不都是靠人堆出来的，指望老外怕是想多了",
            "等级下调也算作弊的话，那这游戏一半人都得算",
            "这游戏能撑过这个挂的零头就算赢",
            "调休这套最磨人，明明是自己的周末",
            "十一天听着多，摊到一年里也就眨眼的事",
        ]
        self.assertIn("点评", style_habits(real))
        self.assertEqual(style_habits(["笑死", "真的假的", "那张图谁发的？"]), "")


class Limiter(unittest.TestCase):
    cfg = group_reply.settings({"group_reply_settings": {"enable": True, "min_gap_seconds": 50}})

    def test_mute(self):
        limiter = group_reply.ChimeLimiter()
        limiter.mute(GROUP, NOW, 90)
        self.assertEqual(limiter.refusal(GROUP, NOW + timedelta(minutes=30), self.cfg, None), "told to be quiet")
        self.assertEqual(limiter.refusal(GROUP, NOW + timedelta(minutes=91), self.cfg, None), "")

    def test_hourly_cap(self):
        limiter = group_reply.ChimeLimiter()
        for minute in range(4):
            limiter.note_sent(GROUP, NOW + timedelta(minutes=minute))
            limiter.note_answered(GROUP, NOW)
        self.assertEqual(limiter.refusal(GROUP, NOW + timedelta(minutes=10), self.cfg, None), "said enough this hour")
        self.assertEqual(limiter.refusal(GROUP, NOW + timedelta(minutes=70), self.cfg, None), "")

    def test_ignored_lines_space_out_and_an_answer_resets(self):
        limiter = group_reply.ChimeLimiter()
        limiter.note_sent(GROUP, NOW)
        limiter.note_sent(GROUP, NOW + timedelta(minutes=2))
        spoke = NOW + timedelta(minutes=2)
        self.assertEqual(limiter.backoff_seconds(GROUP, spoke, self.cfg), 900)
        self.assertIn("nobody answered", limiter.refusal(GROUP, spoke + timedelta(seconds=120), self.cfg, spoke))
        self.assertEqual(limiter.refusal(GROUP, spoke + timedelta(seconds=901), self.cfg, spoke), "")
        limiter.note_sent(GROUP, spoke)
        self.assertEqual(limiter.backoff_seconds(GROUP, spoke, self.cfg), 1800)
        limiter.note_answered(GROUP, spoke)
        self.assertEqual(limiter.backoff_seconds(GROUP, spoke, self.cfg), 0)
        off = {**self.cfg, "ignored_backoff": False}
        limiter.note_doubted(GROUP, spoke)
        self.assertEqual(limiter.backoff_seconds(GROUP, spoke, off), 0)
        self.assertEqual(limiter.backoff_seconds(GROUP, spoke, self.cfg), 900)

    def test_what_counts_as_shut_up(self):
        for text in ("闭嘴", "你先安静", "月月别说了", "话真多", "shut up"):
            self.assertTrue(group_reply.tells_her_to_stop(text), text)
        for text in ("安静的图书馆真好", "这里好安静", "好吵啊楼下装修"):
            self.assertFalse(group_reply.tells_her_to_stop(text), text)
        self.assertTrue(group_reply.calls_her_a_bot("这是我听你说过最正确的话，人工智障"))
        self.assertTrue(group_reply.calls_her_a_bot("你到底是谁"))


def event(text, *, wake=False, sender="7"):
    return SimpleNamespace(
        unified_msg_origin=GROUP,
        is_at_or_wake_command=wake,
        get_message_str=lambda: text,
        get_sender_id=lambda: sender,
        get_sender_name=lambda: "群友",
        get_self_id=lambda: "999",
    )


def host(tmp, spoke_at=None):
    plugin = object.__new__(SimLifeWorldPlugin)
    plugin.config = {
        "group_settings": {"enable": True, "session_list": [GROUP]},
        "group_reply_settings": {"enable": True, "base_probability": 1.0},
        "knowledge_settings": {"daily_web_lookups": 5},
        "character_settings": {"display_name": "月月"},
    }
    plugin.data_dir = Path(tmp)
    plugin.now = NOW
    plugin._now = lambda: plugin.now
    plugin._spoke_in_group_at = lambda umo: spoke_at
    return plugin


class GroupTakesHer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_told_to_be_quiet_in_a_reply_mutes_her(self):
        plugin = host(self.tmp.name)
        with patch("astrbot_plugin_simlife_world.core.mixins.group_reply.asyncio.create_task") as start:
            plugin._maybe_plan_chime(event("你先安静", wake=True), NOW)
            self.assertTrue(plugin._group_muted(GROUP))
            plugin.now = NOW + timedelta(minutes=5)
            plugin._maybe_plan_chime(event("突击步枪锁得太死了吧"), plugin.now)
            start.assert_not_called()  # muted: no chime-in is planned at all
        refusal = plugin._chime_limiter().refusal(GROUP, plugin.now, plugin._group_reply_settings(), None)
        self.assertEqual(refusal, "told to be quiet")

    def test_bare_shut_up_right_after_her_line(self):
        plugin = host(self.tmp.name, spoke_at=NOW - timedelta(seconds=30))
        with patch("astrbot_plugin_simlife_world.core.mixins.group_reply.asyncio.create_task"):
            plugin._maybe_plan_chime(event("闭嘴"), NOW)
        self.assertTrue(plugin._group_muted(GROUP))

    def test_bare_shut_up_long_after_is_someone_else(self):
        plugin = host(self.tmp.name, spoke_at=NOW - timedelta(minutes=30))
        plugin.config["group_reply_settings"]["base_probability"] = 0.0
        plugin._maybe_plan_chime(event("闭嘴"), NOW)
        self.assertFalse(plugin._group_muted(GROUP))

    def test_called_a_bot_backs_her_off(self):
        plugin = host(self.tmp.name)
        plugin._maybe_plan_chime(event("你到底是谁", wake=True), NOW)
        limiter = plugin._chime_limiter()
        self.assertEqual(limiter.backoff_seconds(GROUP, NOW, plugin._group_reply_settings()), 900)


class LookUp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def plugin(self):
        plugin = host(self.tmp.name)
        plugin.context = SimpleNamespace(
            get_config=lambda: {"provider_settings": {"websearch_deepseek_key": ["sk"]}},
            get_provider_by_id=lambda _id: None,
            get_using_provider=lambda: object(),
        )
        return plugin

    def test_web_then_notebook(self):
        plugin = self.plugin()
        hits = [Hit("战争雷霆", "https://wt", "军事载具对战网游")]
        reply = SimpleNamespace(completion_text="《战争雷霆》的简称，开坦克飞机的对战网游，修车要花游戏币。")
        with patch.object(knowledge, "web_search", AsyncMock(return_value=(hits, ""))) as search, \
             patch("astrbot_plugin_simlife_world.core.mixins.knowledge.model_usage.text_chat", AsyncMock(return_value=reply)):
            answer = run(plugin._do_look_up(event(""), "战雷", "战雷啊我手残玩不来"))
            again = run(plugin._do_look_up(event(""), "战雷"))
        self.assertIn("开坦克飞机", answer)
        self.assertIn("开坦克飞机", again)
        search.assert_awaited_once()  # the second time it was in her notebook
        notes = run(plugin._knowledge_notes("今晚战雷三个人凑得齐吗"))
        self.assertIn("战雷", notes)

    def test_unsure_summary_is_not_kept(self):
        plugin = self.plugin()
        with patch.object(knowledge, "web_search", AsyncMock(return_value=([Hit("x", "u", "y")], ""))), \
             patch("astrbot_plugin_simlife_world.core.mixins.knowledge.model_usage.text_chat",
                   AsyncMock(return_value=SimpleNamespace(completion_text="不确定"))):
            answer = run(plugin._do_look_up(event(""), "斟茶"))
        self.assertIn("别装懂", answer)
        self.assertEqual(KnowledgeBase(Path(self.tmp.name)).entries(), [])

    def test_switched_off(self):
        plugin = self.plugin()
        plugin.config["knowledge_settings"] = {"web_search": False}
        with patch.object(knowledge, "web_search", AsyncMock()) as search:
            answer = run(plugin._do_look_up(event(""), "战雷"))
        search.assert_not_called()
        self.assertIn("没开联网", answer)

    def test_background_learning_after_a_chime(self):
        plugin = self.plugin()
        learned = []

        async def fake(term, **_):
            learned.append(term)
            return None, ""

        plugin._learn_term = fake

        async def go():
            plugin._learn_in_background(["战雷", "战雷", "90", "斟茶"], context="…", umo=GROUP)
            await asyncio.gather(*plugin._learning_tasks)

        run(go())
        self.assertEqual(learned, ["战雷", "斟茶"])


if __name__ == "__main__":
    unittest.main()
