"""Incoming message routing and hand-over (gift) requests.

Mixin for SimLifeWorldPlugin; split out of main.py without behaviour changes.
"""

from __future__ import annotations

import asyncio
from datetime import datetime

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent
from astrbot.core.star.filter.command import CommandFilter
from astrbot.core.star.filter.command_group import CommandGroupFilter
from astrbot.core.star.filter.regex import RegexFilter

from .. import her_name
from .. import (
    absence,
    affection,
    calendar_notes,
    followups,
    her_feelings,
    owner_mood,
    owner_people,
    owner_profile,
    our_timeline,
    owner_rhythm,
    owner_routines,
    money,
    view_state,
)
from ..proactive import session_kind
from .common import (
    _clean_gift_item,
    _inside_narration,
    _requested_gift_label,
    give_intent_patterns,
)


def not_a_message(event) -> str:
    """Why this event is not something he said, or ``""`` when it is (or nothing says otherwise).

    The QQ adapter files notices as private messages with no text: 「对方正在输入」 when he opens
    the chat or types and deletes, a recalled message, a profile like. Each one used to count as
    a reply: on 12-17 he read her messages without answering and she sent six more in a row,
    every 20 minutes, because 「没回的条数」 went back to 0 each time he looked. A poke at her
    is him reaching out and still counts.
    """
    message = getattr(event, "message_obj", None)
    raw = getattr(message, "raw_message", None)
    kind = ""
    try:
        if raw is not None and callable(getattr(raw, "get", None)):
            kind = str(raw.get("post_type") or "")
    except (AttributeError, TypeError, KeyError):
        kind = ""
    try:
        components = list(event.get_messages() or []) if callable(getattr(event, "get_messages", None)) else None
    except (AttributeError, TypeError):
        components = None
    if kind == "message_sent":
        return "her own message"
    try:
        sender = str(event.get_sender_id() or "") if callable(getattr(event, "get_sender_id", None)) else ""
        own = str(event.get_self_id() or "") if callable(getattr(event, "get_self_id", None)) else ""
    except (AttributeError, TypeError):
        sender = own = ""
    if kind == "notice":
        poked = [part for part in components or [] if type(part).__name__ == "Poke"]
        if not poked:
            return "a platform notice"
        if sender and own and sender == own:
            return "her own poke"
        return ""
    if sender and own and sender == own:
        return "her own message"
    if components is not None and not components:
        try:
            text = str(event.get_message_str() or "") if callable(getattr(event, "get_message_str", None)) else ""
        except (AttributeError, TypeError):
            text = ""
        if not text.strip() and kind:
            return "an empty event"
    return ""


class IncomingMixin:
    def _is_conversation_event(self, event: AstrMessageEvent) -> bool:
        if event.get_extra("handlers_parsed_params", None):
            return False
        reason = not_a_message(event)
        if reason:
            logger.debug("[模拟人生] 不是他发来的话（%s），不算回复", reason)
            return False
        handlers = event.get_extra("activated_handlers", None) or []
        for handler in handlers:
            for event_filter in getattr(handler, "event_filters", None) or []:
                if isinstance(
                    event_filter, (CommandFilter, CommandGroupFilter, RegexFilter)
                ):
                    return False
        return True

    def _schedule_private_only(self) -> bool:
        settings = self.config.get("schedule_settings", {}) or {}
        return bool(settings.get("private_only", True))

    def _schedule_available_for_umo(self, umo: str) -> bool:
        """日程、日程注入、回复延迟和主动消息只对私聊会话生效。"""
        if not umo:
            return False
        return not self._schedule_private_only() or session_kind(umo) == "friend"

    @staticmethod
    def _give_action_label(text: str) -> str | None:
        raw = str(text or "").strip()
        if not raw:
            return None
        for pattern in give_intent_patterns(her_name.get()):
            for match in pattern.finditer(raw):
                # 「她」只在动作描写里才是她（"我妈送了条围巾给她"说的是别人）
                if match.group("to") == "她" and not _inside_narration(raw, match.start("to")):
                    continue
                item = _clean_gift_item(str(match.group("item") or ""))
                if not item or item in ("东西", "礼物"):
                    return f"把东西递给{her_name.get()}"
                return f"把{item}递给{her_name.get()}"
        return None

    def _known_gift_item_names(self, persona_id: str | None = None) -> list[str]:
        """收集家具名和持有物名，用于识别月月请求里要递的东西。"""
        names: set[str] = set()
        try:
            items, _ = view_state.load_home_items(self.data_dir / "plans.json")
            names.update(
                str(item.get("name") or "").strip()
                for item in items
                if str(item.get("name") or "").strip()
            )
        except Exception:
            logger.debug("[模拟人生] _known_gift_item_names 出错，已忽略", exc_info=True)
        if persona_id:
            try:
                snapshot = money.snapshot(self.data_dir, persona_id)
                names.update(
                    str(item.get("name") or "").strip()
                    for item in snapshot.get("possessions") or []
                    if str(item.get("name") or "").strip()
                )
            except Exception:
                logger.debug("[模拟人生] _known_gift_item_names 出错，已忽略", exc_info=True)
        return sorted(names, key=len, reverse=True)

    def _maybe_queue_give_request(
        self,
        text: str,
        persona_id: str,
        now: datetime,
    ) -> dict | None:
        """月月主动请主人递东西时，给观察窗补一个待处理按钮。"""
        label = _requested_gift_label(text, self._known_gift_item_names(persona_id))
        if not label:
            return None
        try:
            action = view_state.queue_pending_action(
                self.data_dir / "plans.json",
                persona=persona_id,
                label=label,
                source=f"{her_name.get()}请求：{text[:120]}",
                now=now,
            )
            logger.info("[模拟人生] 她请求递东西，已准备观察窗按钮 label=%s", label)
            return action
        except Exception as exc:
            logger.warning("[模拟人生] 准备她的请求按钮失败: %s", exc)
            return None

    async def _maybe_queue_give_action(
        self, event: AstrMessageEvent, now: datetime
    ) -> None:
        """私聊出现「拿东西给他/她/月月」时，给观察窗准备一个按钮。"""
        if session_kind(event.unified_msg_origin) != "friend":
            return
        if not (self._interaction_settings().get("enable", True)):
            return
        text = str(event.get_message_str() or "").strip()
        label = self._give_action_label(text)
        if not label:
            return
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            view_state.queue_pending_action(
                self.data_dir / "plans.json",
                persona=persona.id,
                label=label,
                source=text,
                now=now,
            )
            logger.info(
                "[模拟人生] 已准备观察窗递东西按钮 umo=%s label=%s",
                event.unified_msg_origin,
                label,
            )
        except Exception as exc:
            logger.warning("[模拟人生] 准备递东西按钮失败: %s", exc)

    async def _note_birthday(self, umo: str, text: str, now: datetime) -> None:
        """'我生日是3月5号' goes into the special days; '今天是我生日' also gets today's wishes."""
        found = calendar_notes.birthday_in(text, now.date())
        if found is None:
            return
        month_day, today = found
        try:
            # 随口一句「今天是我生日」不覆盖已记下的另一个生日；只有明确说日期才改
            if calendar_notes.add_birthday(self.config, month_day, replace=not today):
                logger.info("[模拟人生] 记下了主人的生日：%s", month_day)
            if today:
                persona = await self.personas.resolve(umo)
                await self._queue_special_days(persona, [umo], now)
        except Exception as exc:
            logger.warning("[模拟人生] 记录主人生日失败：%s", exc)

    async def _note_followups(self, umo: str, text: str, now: datetime, *, event=None) -> None:
        """Things to ask about later, and how the owner seems to feel (private chats)."""
        delivery = self.config.get("delivery_settings", {}) or {}
        if delivery.get("follow_up_enable", True):
            try:
                await asyncio.to_thread(followups.note_message, self.data_dir, umo, text, now)
            except Exception as exc:
                logger.warning("[模拟人生] 记录待跟进事项失败：%s", exc)
        if delivery.get("owner_rhythm_enable", True) or delivery.get("absence_enable", True):
            try:
                away = await asyncio.to_thread(owner_rhythm.record, self.data_dir, umo, now)
            except Exception as exc:
                logger.warning("[模拟人生] 记录主人作息失败：%s", exc)
                away = None
            if delivery.get("absence_enable", True) and away is not None and away >= absence.WELCOME_AFTER:
                days = absence.days_away(away)
                logger.info("[模拟人生] %s 主人隔了 %s 天回来了", umo, days)
                if event is not None:
                    event.set_extra("simlife_welcome_back_days", days)
            if away is not None:
                await asyncio.to_thread(followups.close_topic, self.data_dir, umo, followups.MISSING_HIM, "he came back")
        if (self.config.get("calendar_settings", {}) or {}).get("detect_birthday", True):
            await self._note_birthday(umo, text, now)
        feeling = ""
        if delivery.get("her_feelings_enable", True):
            try:
                feeling = await asyncio.to_thread(her_feelings.note_message, self.data_dir, umo, text, now)
            except Exception as exc:
                logger.warning("[模拟人生] 记录她的情绪失败：%s", exc)
        try:
            persona = await self.personas.resolve(umo)
            await asyncio.to_thread(affection.note_chat, self.data_dir, persona.id, text, hurt=feeling == "hurt", now=now)
        except Exception as exc:
            logger.warning("[模拟人生] 记录聊天好感失败：%s", exc)
        if delivery.get("owner_routines_enable", True):
            try:
                await asyncio.to_thread(owner_routines.note_message, self.data_dir, text, now)
            except Exception as exc:
                logger.warning("[模拟人生] 记录主人的固定安排失败：%s", exc)
        if delivery.get("owner_people_enable", True):
            try:
                await asyncio.to_thread(owner_people.note_message, self.data_dir, text, now)
            except Exception as exc:
                logger.warning("[模拟人生] 记录主人提到的人失败：%s", exc)
        if delivery.get("owner_profile_enable", True):
            try:
                await asyncio.to_thread(owner_profile.note_message, self.data_dir, text, now)
            except Exception as exc:
                logger.warning("[模拟人生] 记录主人喜好失败：%s", exc)
        if delivery.get("owner_mood_enable", True):
            try:
                kind = await asyncio.to_thread(owner_mood.note_message, self.data_dir, umo, text, now)
                if kind == "happy":
                    # his good news belongs on their timeline
                    persona = await self.personas.resolve(umo)
                    news = owner_mood.current(self.data_dir, umo, now) or {}
                    await asyncio.to_thread(
                        our_timeline.add, self.data_dir, persona.id, "news", f"主人说：{news.get('text') or text}", now
                    )
            except Exception as exc:
                logger.warning("[模拟人生] 记录主人情绪失败：%s", exc)

    async def _note_owner_seen_in_group(self, event: AstrMessageEvent, now: datetime) -> None:
        """The owner said something in a group: he is up, so no 'good morning' as if he just woke."""
        if not (self.config.get("delivery_settings", {}) or {}).get("owner_rhythm_enable", True):
            return
        sender = str(event.get_sender_id() or "").strip()
        if not sender:
            return
        for friend in (self.config.get("friend_settings", {}) or {}).get("session_list", []) or []:
            friend = str(friend).strip()
            if session_kind(friend) == "friend" and friend.rsplit(":", 1)[-1].strip() == sender:
                try:
                    await asyncio.to_thread(owner_rhythm.note_seen_elsewhere, self.data_dir, friend, now)
                except Exception:
                    logger.debug("[模拟人生] 记录主人在群里说话失败", exc_info=True)

    async def _handle_incoming(self, event: AstrMessageEvent) -> None:
        umo = event.unified_msg_origin
        if not self.policy.is_enabled(umo):
            return
        if not self._is_conversation_event(event):
            logger.debug("[模拟人生] 指令不算聊天，不重置安静计时 umo=%s", umo)
            return
        now = self._now()
        if session_kind(umo) == "friend":
            # 群聊消息不能改写主人的睡眠状态，否则会影响私聊和日程。
            self._update_user_state_from_message(
                str(event.get_message_str() or ""), now
            )
            await self._maybe_queue_give_action(event, now)
            await self._note_followups(umo, str(event.get_message_str() or ""), now, event=event)
        else:
            # her own log of the group's talk: chiming in (and the group's proactive messages) read it
            self._note_group_line(event, now)
            await self._note_owner_seen_in_group(event, now)
        self._mark_conversation_activity(umo, now)
        self.policy.record_incoming(umo, now)
        await self.storage.save_sessions()
        self._schedule_idle(umo)
        if session_kind(umo) == "group":
            self._maybe_plan_chime(event, now)
