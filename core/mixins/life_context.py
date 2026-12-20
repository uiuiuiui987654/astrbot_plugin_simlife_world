"""Life-state context for LLM requests and chat recall.

Mixin for SimLifeWorldPlugin; split out of main.py without behaviour changes.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta
import re
from typing import Any

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent
from astrbot.core.agent.message import TextPart
from astrbot.core.provider.entities import ProviderRequest

from .. import (
    camera_photo,
    furniture_state,
    health_journal,
    home_change,
    home_decor,
    item_effects,
    life_memory,
    life_state,
    mood_history,
)
from ..context_injection import build_state_snapshot
from ..life_state.base import _label as _need_label
from ..interaction import HISTORY_LIMIT
from ..proactive import session_kind
from ..reply_rhythm import recent_replies


# 摘要里每项数值的中文名（与 life_state.compute 的 summary 一致）
_NEED_TITLES = {
    "energy": "精力",
    "satiety": "饱腹",
    "hygiene": "清洁",
    "hydration": "水分",
    "mood": "心情",
    "willingness": "意愿",
    "health": "健康",
}


def sync_need_summary(before: dict, after: dict) -> dict:
    """物品效果改了数值后，把 summary / labels 里对应的那一段也改成新值。

    由 item_effects.apply 在改完数值后调用；聊天和主动消息注入的是 summary，
    不同步的话模型看到的还是吃东西之前的「饱腹 36/100（有点饿）」。
    """
    if not isinstance(after, dict) or after is before:
        return after
    labels = after.get("labels")
    summary = after.get("summary")
    new_labels = dict(labels) if isinstance(labels, dict) else None
    for key, title in _NEED_TITLES.items():
        new = after.get(key)
        if not isinstance(new, (int, float)) or new == (before or {}).get(key):
            continue
        try:
            label = _need_label(key, float(new))
        except (KeyError, TypeError, ValueError):
            continue
        if new_labels is not None and key in new_labels:
            new_labels[key] = label
        if isinstance(summary, str):
            summary = re.sub(
                rf"{title} \d+(?:\.\d+)?/100（[^）]*）",
                f"{title} {int(round(float(new)))}/100（{label}）",
                summary,
                count=1,
            )
    if new_labels is not None:
        after["labels"] = new_labels
    if isinstance(summary, str):
        after["summary"] = summary
    return after


class LifeContextMixin:
    def _furniture_activity_context(self, now) -> tuple[dict, str]:
        """Read live furniture state for normal chat and proactive context."""
        try:
            plans_path = self.data_dir / "plans.json"
            states = furniture_state.live_states(plans_path, now=now)
            context = furniture_state.furniture_context(plans_path, "", now=now)
        except (OSError, ValueError, TypeError):
            return {}, ""
        return states, context

    def _home_changes_note(self, persona_id: str, now) -> str:
        """What she changed at home (a picture swapped, a piece put away), for chat and proactive prompts."""
        try:
            from .. import view_state

            base, _ = view_state.load_home_items(self.data_dir / "plans.json", persona_id, apply_overrides=False)
            lines = home_decor.changes(base, self.data_dir, persona_id, now)
        except Exception:
            logger.debug("[模拟人生] 读取家里的改动失败", exc_info=True)
            return ""
        if not lines:
            return ""
        return (
            "【家里现在和原来不一样的地方】（这是现在的家，按这个说；换掉、收起的旧东西已经不在了）\n"
            + "\n".join(f"- {line}" for line in lines[:8])
        )

    async def _follow_home_words(self, persona, text: str, now=None) -> None:
        """She just said a picture has been swapped without doing it through the tool: do it for her.

        Messages she starts are written without tools, so the house would not match her words.
        """
        if not text or not home_change.said_swap(text):
            return
        try:
            from .. import view_state

            moment = now or self._now()
            items, _ = await asyncio.to_thread(
                view_state.load_home_items, self.data_dir / "plans.json", persona.id, apply_overrides=False
            )
            result = await asyncio.to_thread(
                home_change.follow_words, self.data_dir, persona.id, items, text, now=moment
            )
        except Exception:
            logger.debug("[模拟人生] 按她说的话改家里失败", exc_info=True)
            return
        if not result:
            return
        logger.info("[模拟人生] 她说换了画，家里跟着换 persona=%s 「%s」 → %s", persona.id, text[:60], result.get("message"))
        drawer = getattr(self, "_draw_home_art_later", None)
        if callable(drawer) and result.get("picture"):
            drawer(persona, str(result.get("item_id") or ""), result.get("look") or {})

    async def _home_changes_note_for(self, umo: str) -> str:
        try:
            persona = await self.personas.resolve(umo)
        except Exception:
            logger.debug("[模拟人生] 读取家里的改动时没有解析出人格", exc_info=True)
            return ""
        return self._home_changes_note(persona.id, self._now())

    def _life_needs(self, plan, now, *, update_journal: bool = True) -> dict:
        """Current physiological snapshot including recent furniture effects."""
        furniture_states, _context = self._furniture_activity_context(now)
        try:
            journal_state = health_journal.persona_state(
                self.data_dir,
                str(getattr(plan, "persona_id", "") or "角色"),
                today=now.date(),
            )
            needs = life_state.compute(
                plan,
                now,
                furniture_states=furniture_states,
                history_plans=self._life_history_plans(plan),
                weak_constitution=bool(journal_state.get("weak_constitution")),
                recent_illness_days=int(journal_state.get("recent_illness_days") or 0),
            )
            if not update_journal:
                status = str(journal_state.get("status") or "healthy")
                needs["health_status"] = status
                needs["sick"] = status == "sick" or bool(needs.get("sick"))
                needs["recovering"] = status == "recovering" or bool(
                    needs.get("recovering")
                )
                if status == "sick":
                    needs["illness_label"] = "正在生病"
                elif status == "recovering":
                    needs["illness_label"] = "病后恢复中"
                return needs
            needs = health_journal.update(
                self.data_dir,
                str(getattr(plan, "persona_id", "") or "角色"),
                needs,
                now,
            )
            adjusted = item_effects.apply(
                self.data_dir,
                str(getattr(plan, "persona_id", "") or "角色"),
                needs,
                now,
            )
            try:
                mood_history.record(
                    self.data_dir,
                    str(getattr(plan, "persona_id", "") or "角色"),
                    adjusted,
                    now=now,
                )
            except Exception:
                logger.debug("[模拟人生] _life_needs 出错，已忽略", exc_info=True)
            return adjusted
        except (OSError, TypeError, ValueError):
            return {}

    # 用户问到这些词时，再带上前几天的记忆
    MEMORY_RECALL_WORDS = ("昨天", "前天", "最近", "上次", "那天", "之前", "前几天", "记得", "还记得", "这几天", "上周")

    def _sync_life_memory(self, persona_id: str, now: datetime, *, days_back: int = 1) -> None:
        """Remember what happened today so far, and finish the previous days."""
        data_dir = getattr(self, "data_dir", None)
        if data_dir is None or not persona_id:
            return
        for offset in range(days_back, -1, -1):
            day = now.date() - timedelta(days=offset)
            plan = self.storage.get_plan(day.isoformat(), persona_id)
            try:
                life_memory.sync_day(
                    data_dir, persona_id, day, plan, now=now if offset == 0 else None
                )
            except Exception:
                logger.debug("[模拟人生] 生活记忆同步失败 %s", day, exc_info=True)

    def _life_memory_context(self, persona_id: str, now: datetime, user_text: str = "", *, chat: bool = False) -> str:
        """Today's real happenings, plus earlier days when the user asks about them.

        ``chat``: for a reply to his message (don't report unasked); proactive keeps the default.
        """
        data_dir = getattr(self, "data_dir", None)
        if data_dir is None or not persona_id:
            return ""
        self._sync_life_memory(persona_id, now)
        parts = [life_memory.today_context(data_dir, persona_id, now.date(), chat=chat)]
        if any(word in str(user_text or "") for word in self.MEMORY_RECALL_WORDS):
            parts.append(life_memory.recent_context(data_dir, persona_id, now.date()))
        return "\n".join(part for part in parts if part)

    # life_state.compute 里有 7 天/14 天的窗口（规律饮食、过劳恢复等），给够 14 天
    LIFE_HISTORY_DAYS = 14

    def _life_history_plans(self, plan) -> list:
        """Plans from the 14 days before ``plan`` (sleep debt, weekly and 14-day windows)."""
        try:
            current = str(getattr(plan, "date", "") or "")
            try:
                earliest = (
                    datetime.fromisoformat(current).date()
                    - timedelta(days=self.LIFE_HISTORY_DAYS)
                ).isoformat()
            except ValueError:
                earliest = ""
            return sorted(
                (
                    value
                    for value in self.storage.plans.values()
                    if getattr(value, "persona_id", "")
                    == getattr(plan, "persona_id", "")
                    and earliest <= getattr(value, "date", "") < current
                ),
                key=lambda value: value.date,
            )[-self.LIFE_HISTORY_DAYS:]
        except (AttributeError, TypeError, ValueError):
            return []

    def _chat_recall_settings(self) -> dict:
        return self.config.get("chat_recall_settings", {}) or {}

    async def _inject_recent_chat(
        self, event: AstrMessageEvent, req: ProviderRequest
    ) -> None:
        """普通聊天回复前，把最近一段时间的对话塞回上下文。

        AstrBot 自己会带历史，但长对话里早期消息会被截断；这里补一段
        时间窗内的短回顾，避免「聊到一半像失忆」。
        """
        if session_kind(event.unified_msg_origin) == "group":
            return
        settings = self._chat_recall_settings()
        if not bool(settings.get("enable", True)):
            return
        try:
            minutes = int(settings.get("minutes", 60))
            messages = int(settings.get("messages", 6))
            chars = int(settings.get("chars", 400))
        except (TypeError, ValueError):
            return
        if minutes <= 0 or messages <= 0:
            return
        existing = getattr(req, "contexts", None)
        recap = await self._recent_chat_lines(
            event.unified_msg_origin, minutes, messages, chars,
            existing=existing,
        )
        replies = recent_replies(existing, limit=HISTORY_LIMIT)
        for line in recap.splitlines():
            speaker, _, speech = line.partition("：")
            if speaker in {"你", "你（主动发起）"}:
                replies.append(speech)
        interaction_recap = await self._recent_interaction_lines(event.unified_msg_origin, replies)
        if not recap and not interaction_recap:
            return
        sections = [
            "先回答当前消息。下方回顾只在对方明确接续相关话题时用于理解指代，"
            "例如提到刚才吃的那道菜。标成「你（主动发起）」的是你之前发出的消息。"
            "对方换话题时，停在新话题上。"
        ]
        if recap:
            sections.append(f"【补充聊天回顾（近 {minutes} 分钟）】\n{recap}")
        if interaction_recap:
            sections.append(f"【刚才的互动】\n{interaction_recap}")
        text = "\n\n".join(sections)
        req.extra_user_content_parts.append(TextPart(text=text).mark_as_temp())
        logger.info(
            "[模拟人生] 对话回顾注入 umo=%s 行数=%s 字数=%s 互动=%s",
            event.unified_msg_origin,
            len(recap.splitlines()),
            len(text),
            bool(interaction_recap),
        )

    async def _recent_interaction_lines(self, umo: str, replies: list[str]) -> str:
        """补充当前角色近 45 分钟内未出现在聊天中的观察窗回复。"""
        try:
            persona = await self.personas.resolve(umo)
            if not persona.id:
                return ""
            items = self.interactions.recent(HISTORY_LIMIT, persona=persona.id)
            now = self._now()
        except Exception:
            logger.debug("[模拟人生] _recent_interaction_lines 出错，已忽略", exc_info=True)
            return ""
        cutoff = now - timedelta(minutes=45)
        seen = {" ".join(reply.split()) for reply in replies}
        lines = []
        for item in reversed(items):
            speech = " ".join(str(item.get("speech") or "").split())
            if not speech or speech in seen:
                continue
            try:
                at_time = datetime.fromisoformat(str(item.get("at") or "")).astimezone(now.tzinfo)
            except (ValueError, OverflowError, OSError):
                continue
            if now.tzinfo is None:
                at_time = at_time.replace(tzinfo=None)
            if not cutoff <= at_time <= now:
                continue
            item_name = str(item.get("item_name") or "").strip()
            action = str(item.get("action") or "").strip()
            where = "·".join(part for part in (item_name, action) if part)
            lines.append(f"{at_time:%H:%M} {where + '，' if where else ''}你回：{speech}")
            seen.add(speech)
            if len(lines) == 3:
                break
        return "\n".join(reversed(lines))

    async def _recent_chat_lines(
        self, umo: str, minutes: int, messages: int, chars: int,
        *, existing: list[dict] | None = None,
    ) -> str:
        if not umo:
            return ""
        try:
            manager = self.context.conversation_manager
            conversation_id = await manager.get_curr_conversation_id(umo)
            if not conversation_id:
                return ""
            conversation = await manager.get_conversation(umo, conversation_id)
            raw = getattr(conversation, "history", "[]")
            history = json.loads(raw) if isinstance(raw, str) else raw
            if not isinstance(history, list):
                return ""
            return self.interactions.format_history(
                history,
                now=self._now(),
                existing=existing,
                settings={
                    "history_minutes": minutes,
                    "history_messages": messages,
                    "history_chars": chars,
                },
            )
        except Exception as exc:
            logger.debug("[模拟人生] 读取对话回顾失败 umo=%s: %s", umo, exc)
            return ""

    async def get_simlife_snapshot(self, umo: str) -> dict[str, Any]:
        """供其他插件读取她当前的生活状态（只读，不触发日程生成）。

        This is a stable, read-only interface for other plugins (for example the
        image plugin that renders chat selfies). It only reads the in-memory
        plan cache: it never calls ``_ensure_plan_for_umo`` and therefore never
        triggers an LLM schedule generation or a plan file write.

        Args:
            umo: Unified message origin of the conversation to inspect.

        Returns:
            A JSON-serializable snapshot. ``ok`` is False with a ``reason`` when
            the persona cannot be resolved or today's plan is missing/failed.
        """
        now = self._now()
        time_text = now.strftime("%Y-%m-%d %H:%M")
        date_text = now.date().isoformat()
        try:
            persona = await self.personas.resolve(umo)
        except Exception as exc:
            logger.warning("[模拟人生] 状态快照人格解析失败 umo=%s: %s", umo, exc)
            return {
                "ok": False,
                "reason": "persona_unavailable",
                "persona_id": "",
                "persona_name": "",
                "date": date_text,
                "time": time_text,
            }
        persona_name = str(getattr(persona, "name", "") or persona.id)
        plan = self.storage.get_plan(date_text, persona.id)
        if plan is None or plan.status != "ok":
            return {
                "ok": False,
                "reason": "no_plan",
                "persona_id": persona.id,
                "persona_name": persona_name,
                "date": date_text,
                "time": time_text,
                "timeline_count": len(plan.timeline) if plan is not None else 0,
            }
        snapshot = build_state_snapshot(plan, now)
        snapshot.update(
            {
                "ok": True,
                "persona_id": persona.id,
                "persona_name": persona_name,
                "time": time_text,
            }
        )
        # 姿势按完整的快照算（带上 ok），和别的插件拿到的是同一份
        try:
            pose_hint = camera_photo.pose_hint_for_snapshot(snapshot)
            if pose_hint:
                snapshot["pose_hint"] = pose_hint
        except Exception:
            logger.debug("[模拟人生] get_simlife_snapshot 出错，已忽略", exc_info=True)
        return snapshot
