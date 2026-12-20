"""她查资料、记资料：``look_up`` 工具、聊天时带上记得的词条、群里看不懂时自己去学。

Mixin for SimLifeWorldPlugin. 数据和联网在 ``core/knowledge.py``。
"""

from __future__ import annotations

import asyncio
from typing import Iterable

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent

from .. import knowledge, model_usage
from ..knowledge import Entry, KnowledgeBase

RESPONSE_TEXT_FIELDS = ("completion_text", "completion", "text", "content")
MAX_BACKGROUND = 3  # words looked up after one chime-in


class KnowledgeMixin:
    def _knowledge_settings(self) -> dict:
        return knowledge.settings(self.config)

    def _knowledge(self) -> KnowledgeBase:
        kb = getattr(self, "_knowledge_base", None)
        if kb is None:
            kb = self._knowledge_base = KnowledgeBase(self.data_dir)
        return kb

    # ------------------------------------------------------------------ remembering while chatting

    async def _knowledge_notes(self, text: str, *, transcript: bool = True, speakers: Iterable[str] = ()) -> str:
        """The block of what she knows about the words in ``text``; ``""`` when nothing matches.

        ``text`` may be group chatter (「[3分钟前] 昵称：说的话」 per line): only what was said is
        matched, never the speakers' nicknames. Pass ``transcript=False`` for a plain message.
        """
        cfg = self._knowledge_settings()
        if not cfg["enable"] or not str(text or "").strip():
            return ""
        try:
            kb = self._knowledge()
            found = await asyncio.to_thread(
                kb.find_in, text, cfg["notes_per_message"], transcript=transcript, speakers=tuple(speakers or ()),
            )
            if found:
                await asyncio.to_thread(kb.mark_used, found)
        except Exception:
            logger.debug("[模拟人生] 读取资料库失败", exc_info=True)
            return ""
        return knowledge.notes_block(found)

    # ------------------------------------------------------------------ learning

    def _knowledge_provider(self):
        provider_id = str((self.config.get("schedule_settings", {}) or {}).get("proactive_llm_provider") or "").strip()
        return (self.context.get_provider_by_id(provider_id) if provider_id else None) or self.context.get_using_provider()

    def _web_search_settings(self) -> dict:
        try:
            core = self.context.get_config()
        except Exception:
            logger.debug("[模拟人生] 读取 AstrBot 配置失败", exc_info=True)
            return {}
        return dict((core or {}).get("provider_settings", {}) or {})

    async def _summarize_hits(self, term: str, hits: list, context: str, umo: str) -> str:
        provider = self._knowledge_provider()
        if not provider:
            return ""
        response = await model_usage.text_chat(
            provider, data_dir=self.data_dir, config=self.config,
            prompt=knowledge.summary_prompt(term, hits, context), session_id=f"knowledge::{umo or 'global'}",
        )
        for name in RESPONSE_TEXT_FIELDS:
            value = getattr(response, name, None)
            if isinstance(value, str) and value.strip():
                return knowledge.usable_summary(value)
        return ""

    async def _learn_term(
        self, term: str, *, context: str = "", umo: str = "", background: bool = False,
    ) -> tuple[Entry | None, str]:
        """Her note on ``term``: from her notebook, else from the web. ``(entry, why not)``.

        ``background``: she is learning on her own. Only then a recent miss stops her and a miss is
        recorded: 「拼车」 not fitting one group's 拼团 talk says nothing about him asking her what it is.
        """
        cfg = self._knowledge_settings()
        term = knowledge.clean_term(term)
        if not cfg["enable"]:
            return None, "资料库没开"
        if not knowledge.usable_term(term):
            return None, "这个词太短或太泛，查不出东西"
        kb = self._knowledge()
        known = await asyncio.to_thread(kb.get, term)
        if known:
            return known, ""
        if not cfg["web_search"]:
            return None, "没开联网查资料"
        if background and await asyncio.to_thread(kb.missed_recently, term, self._now()):
            return None, "前几天查过，没查到对得上的意思"
        if not await asyncio.to_thread(kb.take_web_lookup, self._now(), cfg["daily_web_lookups"]):
            return None, "今天查资料的次数用完了"
        hits, error = await knowledge.web_search(self._web_search_settings(), term)
        if not hits:
            logger.info("[模拟人生] 查资料「%s」没查到：%s", term, error)
            if background and error and all(part.endswith("没有结果") for part in error.split("；")):
                await asyncio.to_thread(kb.note_miss, term, self._now())
            return None, error or "没查到"
        try:
            note = await self._summarize_hits(term, hits, context, umo)
        except Exception as exc:
            logger.info("[模拟人生] 整理资料「%s」失败：%s", term, exc)
            return None, "整理资料失败"
        if not note:
            logger.info("[模拟人生] 查了「%s」但搜到的对不上，不记", term)
            if background:
                await asyncio.to_thread(kb.note_miss, term, self._now())
            return None, "搜到的东西对不上"
        entry = await asyncio.to_thread(
            kb.put, term, note, source=hits[0].url, now=self._now(), max_entries=cfg["max_entries"]
        )
        logger.info("[模拟人生] 记住了「%s」：%s", term, note)
        return entry, ""

    def _learn_in_background(
        self, terms: list[str], *, context: str = "", umo: str = "", speakers: Iterable[str] = (),
    ) -> None:
        """Look words up after the chat moved on (a chime-in she skipped because she didn't get it).

        Group members' nicknames are never looked up: the speakers in ``context``
        (「昵称：说的话」 lines, joined by `` / ``) and ``speakers`` are left out, so 「怡红」 from
        「Monika_怡红公子」 does not become a note that is pushed into every later chime-in.
        """
        cfg = self._knowledge_settings()
        if not (cfg["enable"] and cfg["auto_learn"] and cfg["web_search"]):
            return
        busy = getattr(self, "_learning", None)
        if busy is None:
            busy = self._learning = set()
        names = [*knowledge.split_speakers(str(context or "").replace(" / ", "\n"))[1], *(speakers or ())]
        kb = self._knowledge()
        wanted = []
        for term in terms:
            key = knowledge.normalize(term)
            if not knowledge.auto_learnable(term) or key in busy or key in {knowledge.normalize(t) for t in wanted}:
                continue
            if knowledge.is_speaker_name(term, names):
                logger.info("[模拟人生] 「%s」是群友昵称里的字，不去查", term)
                continue
            try:
                if kb.overlapping(term) is not None:
                    continue  # 「柔情猫娘」已经记过「柔情猫娘升级版TPE」，不再拆开查一遍
            except Exception:
                logger.debug("[模拟人生] 读取资料库失败", exc_info=True)
            wanted.append(term)
        wanted = wanted[:MAX_BACKGROUND]
        if not wanted:
            return

        async def run():
            for term in wanted:
                key = knowledge.normalize(term)
                busy.add(key)
                try:
                    await self._learn_term(term, context=context, umo=umo, background=True)
                except Exception as exc:
                    logger.info("[模拟人生] 后台查资料「%s」失败：%s", term, exc)
                finally:
                    busy.discard(key)

        task = asyncio.create_task(run())
        tasks = getattr(self, "_learning_tasks", None)
        if tasks is None:
            tasks = self._learning_tasks = set()
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    # ------------------------------------------------------------------ the tool

    async def _do_look_up(self, event: AstrMessageEvent, query: str, context: str = "") -> str:
        query = str(query or "").strip()
        if not query:
            return "要查什么？给一个词或短语。"
        if len(query) > 40:
            return "查的东西精简到一个词或短语（40 字以内）。"
        entry, why = await self._learn_term(
            query, context=str(context or "")[:200], umo=getattr(event, "unified_msg_origin", "")
        )
        if entry is None:
            return (
                f"没查到「{query}」（{why}）。别装懂：直接说不知道、或者问对方一句这是啥。"
            )
        return (
            f"「{entry.term}」：{entry.note}\n"
            "（这是你查到的资料，用自己的话说，一两句带过就行，别照念、别说「我查了一下」。）"
        )
