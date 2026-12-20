"""群里即时接话：记下群消息，按概率想一想，停顿后交给主动消息流程决定说不说。

Mixin for SimLifeWorldPlugin. The rules live in ``core/group_reply.py``.
"""

from __future__ import annotations

import asyncio
import random
from datetime import datetime
from pathlib import Path

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent

from .. import group_chatter, group_reply, group_talk, her_name
from ..proactive import session_kind

CHIME_INTENT = "看到群里在聊，想接一句"


class GroupReplyMixin:
    # ------------------------------------------------------------------ state

    def _group_reply_settings(self) -> dict:
        return group_reply.settings(self.config)

    def _group_reply_log(self) -> group_reply.GroupLog:
        log = getattr(self, "_group_log", None)
        if log is None:
            log = self._group_log = group_reply.GroupLog()
        return log

    def _chime_limiter(self) -> group_reply.ChimeLimiter:
        limiter = getattr(self, "_chime_limits", None)
        if limiter is None:
            data_dir = getattr(self, "data_dir", None)
            path = Path(data_dir) / group_reply.STATE_FILE if data_dir else None
            limiter = self._chime_limits = group_reply.ChimeLimiter(path)
        return limiter

    def _chime_task_map(self) -> dict[str, asyncio.Task]:
        tasks = getattr(self, "_chime_tasks", None)
        if tasks is None:
            tasks = self._chime_tasks = {}
        return tasks

    def _her_names(self) -> list[str]:
        names = [her_name.get(self.config)]
        names += self._group_reply_settings()["nicknames"]
        return [name for name in dict.fromkeys(names) if name and name != her_name.FALLBACK]

    # ------------------------------------------------------------------ reading the group

    @staticmethod
    def _event_text(event: AstrMessageEvent) -> str:
        """The words, with a mark for what she cannot see: 「[图片] 大卡」, not 「大卡」 (AstrBot's
        message_str leaves pictures, videos and files out, so a picture alone was never logged)."""
        text = " ".join(str(event.get_message_str() or "").split())
        try:
            chain = list(event.get_messages() or ())
        except Exception:
            logger.debug("[模拟人生] 读取群消息组成失败", exc_info=True)
            chain = []
        marks = []
        for part in chain:
            shown = group_chatter.PLACEHOLDERS.get(type(part).__name__.lower())
            if shown and shown not in marks:
                marks.append(shown)
        return " ".join([*marks, text]).strip() if marks else text

    @staticmethod
    def _addressed_elsewhere(event: AstrMessageEvent) -> bool:
        """The message @s or replies to someone else: it is between them, not a question to the group.

        She answered 「杂牌和正牌有什么差别吗」 put to another member's AI, and 「什么时候上架steam」 put
        to the one who posted the video.
        """
        try:
            chain = list(event.get_messages() or ())
            own = str(event.get_self_id() or "")
        except Exception:
            logger.debug("[模拟人生] 读取群消息的@对象失败", exc_info=True)
            return False
        for part in chain:
            if type(part).__name__ == "At":
                target = str(getattr(part, "qq", "") or "")
                if target and target != own and target.lower() != "all":
                    return True
        quote = group_talk.quoted(event)
        return bool(quote) and not quote[2]

    def _other_bot(self, event: AstrMessageEvent) -> bool:
        try:
            sender_id, sender_name = event.get_sender_id(), event.get_sender_name()
        except Exception:
            logger.debug("[模拟人生] 读取群消息发送人失败", exc_info=True)
            return False
        return group_chatter.is_other_bot(sender_id, sender_name, self._group_reply_settings()["other_bots"])

    @staticmethod
    def _is_self(event: AstrMessageEvent) -> bool:
        try:
            own = str(event.get_self_id() or "")
        except Exception:
            logger.debug("[模拟人生] 读取机器人自己的 ID 失败", exc_info=True)
            own = ""
        return bool(own) and str(event.get_sender_id() or "") == own

    def _note_group_line(self, event: AstrMessageEvent, now: datetime) -> None:
        umo = event.unified_msg_origin
        if session_kind(umo) != "group":
            return
        text = self._event_text(event)
        if not text:
            return
        hers = self._is_self(event)
        self._group_reply_log().add(
            umo,
            group_reply.Line(
                at=now,
                sender_id=str(event.get_sender_id() or ""),
                sender_name=str(event.get_sender_name() or "群友"),
                text=text[:200],
                hers=hers,
                bot=not hers and self._other_bot(event),
            ),
        )

    async def _group_chatter_lines(self, umo: str, now: datetime, window=None) -> list[str]:
        """What the group said since she last spoke: the plugin's own log first, AstrBot's history after a restart.

        ``window`` (a timedelta) narrows how far back to read; the default is ``group_chatter.WINDOW``.
        """
        spoke_at = self._spoke_in_group_at(umo)
        owners = group_talk.owner_ids(getattr(self, "config", None))
        log = getattr(self, "_group_log", None)
        if log is not None and log.has_any(umo):
            return log.lines(umo, now, spoke_at, window, owners=owners)
        try:
            return await group_chatter.recent(
                self.context, umo, now, spoke_at, window,
                bots=self._group_reply_settings()["other_bots"], owners=owners,
            )
        except Exception:
            logger.debug("[模拟人生] 读取群里最近的聊天失败", exc_info=True)
            return []

    # ------------------------------------------------------------------ deciding to think about it

    def _maybe_plan_chime(self, event: AstrMessageEvent, now: datetime) -> None:
        """Roll whether this message makes her think about chiming in; if so, wait for a pause."""
        cfg = self._group_reply_settings()
        umo = event.unified_msg_origin
        if not cfg["enable"] or session_kind(umo) != "group":
            return
        if self._is_self(event) or self._other_bot(event):
            return  # another bot's comment is not the group talking (she repeated GPT白曜 nine seconds later)
        text = self._event_text(event)
        if self._read_how_the_group_takes_her(event, text, now, cfg) or self._group_muted(umo):
            return
        if getattr(event, "is_at_or_wake_command", False):
            return  # @她 / 回复她：AstrBot 自己会回
        if group_reply.is_noise(text) or group_chatter.GRAVE.search(text) or group_chatter.OFF_LIMITS.search(text):
            return
        named = group_reply.mentions(text, self._her_names())
        if not named and self._addressed_elsewhere(event):
            return  # said to someone else: not hers to answer
        tasks = self._chime_task_map()
        if umo in tasks and not tasks[umo].done():
            return  # already waiting for this burst to settle
        spoke_at = self._spoke_in_group_at(umo)
        following = False
        if spoke_at is not None:
            try:
                following = 0 <= (now - spoke_at).total_seconds() < cfg["follow_seconds"]
            except TypeError:
                following = False
        odds = group_reply.chance(text, cfg, named=named, following=following)
        if random.random() >= odds:
            return
        logger.info(
            "[模拟人生] %s 群里这句想接一下（概率 %.2f%s%s），等群里停一下", umo, odds,
            "，叫到她了" if named else "", "，刚聊过" if following else "",
        )
        tasks[umo] = asyncio.create_task(self._chime_after_pause(umo, now))

    def _read_how_the_group_takes_her(self, event: AstrMessageEvent, text: str, now: datetime, cfg: dict) -> bool:
        """「闭嘴」mutes her for a while, being talked to resets the ignored count, 「人机」makes her talk less.

        True when this message muted her: it then starts no chime-in of its own.
        """
        umo = event.unified_msg_origin
        limiter = self._chime_limiter()
        addressed = bool(getattr(event, "is_at_or_wake_command", False)) or group_reply.mentions(text, self._her_names())
        spoke_at = self._spoke_in_group_at(umo)
        just_spoke = False
        if spoke_at is not None:
            try:
                just_spoke = 0 <= (now - spoke_at).total_seconds() < 90
            except TypeError:
                just_spoke = False
        # a bare 「闭嘴」 right after her line is meant for her even without an @
        if group_reply.tells_her_to_stop(text) and (addressed or (just_spoke and len(text) <= 10)):
            until = limiter.mute(umo, now, cfg["mute_minutes"])
            task = self._chime_task_map().pop(umo, None)
            if task is not None and not task.done():
                task.cancel()
            logger.info("[模拟人生] %s 群友让她安静，%s 前不主动接话", umo, until.strftime("%H:%M"))
            return True
        if group_reply.calls_her_a_bot(text) and (addressed or just_spoke):
            limiter.note_doubted(umo, now)
            logger.info("[模拟人生] %s 群友觉得她像机器人，先少说点", umo)
            return False
        if group_reply.rebukes_her(text) and (addressed or just_spoke):
            limiter.note_doubted(umo, now)
            logger.info("[模拟人生] %s 群友嫌她插嘴，先少说点", umo)
            return False
        if addressed:
            limiter.note_answered(umo, now)
        return False

    def _group_muted(self, umo: str) -> bool:
        # the limiter reads the saved mute on first use: a restart inside 「闭嘴」 keeps her quiet
        return self._chime_limiter().muted(umo, self._now())

    async def _chime_after_pause(self, umo: str, first: datetime) -> None:
        try:
            cfg = self._group_reply_settings()
            pause, longest = cfg["pause_seconds"], cfg["max_wait_seconds"]
            while True:
                now = self._now()
                last = self._group_reply_log().last_at(umo) or first
                quiet = (now - last).total_seconds()
                waited = (now - first).total_seconds()
                if quiet >= pause or waited >= longest:
                    break
                await asyncio.sleep(max(0.5, min(pause - quiet, longest - waited)))
            await self._run_chime(umo)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("[模拟人生] 群里接话失败 umo=%s: %s", umo, exc)
        finally:
            tasks = self._chime_task_map()
            if tasks.get(umo) is asyncio.current_task():
                tasks.pop(umo, None)

    async def _run_chime(self, umo: str) -> tuple[bool, str]:
        cfg = self._group_reply_settings()
        now = self._now()
        limiter = self._chime_limiter()
        refusal = limiter.refusal(umo, now, cfg, self._spoke_in_group_at(umo))
        if refusal:
            logger.info("[模拟人生] %s 群里先不接话：%s", umo, refusal)
            return False, refusal
        persona, plan = await self._ensure_plan_for_umo(umo)
        if plan.status != "ok":
            return False, "no plan"
        limiter.note_attempt(umo, now)
        sent, reason = await self._attempt_unsolicited(umo, persona, plan, CHIME_INTENT, "chime")
        taker = getattr(getattr(self, "message_generator", None), "take_unknown_terms", None)
        unknown = taker(umo) if callable(taker) else []
        if unknown:
            logger.info("[模拟人生] %s 群里有她看不懂的词：%s，回头查一下", umo, "、".join(unknown))
            recent = self._group_reply_log().recent_texts(umo, 40)
            context = " / ".join(recent[-5:])
            speakers = self._group_speakers(umo)
            self._learn_in_background(unknown, context=context, umo=umo, speakers=speakers)
        if sent:
            limiter.note_sent(umo, self._now())
            logger.info("[模拟人生] %s 群里接了一句（今天第 %s 句）", umo, limiter.sent_today(umo, self._now()))
        else:
            logger.info("[模拟人生] %s 这次没接话：%s", umo, reason)
        return sent, reason

    def _group_speakers(self, umo: str) -> set[str]:
        """Nicknames of who spoke in this group lately: words in their names are not slang to look up."""
        try:
            recent = self._group_reply_log().recent_texts(umo, 40)
        except Exception:
            logger.debug("[模拟人生] 读取群友昵称失败", exc_info=True)
            return set()
        return {line.split("：", 1)[0].strip() for line in recent if "：" in line} - {""}

    # ------------------------------------------------------------------ other speakers

    def _warn_group_reply_conflicts(self) -> None:
        """Say so once at startup when something else also talks in groups unasked."""
        if not self._group_reply_settings()["enable"]:
            return
        try:
            others = group_reply.other_speakers(self.context.get_all_stars(), self.context.get_config())
        except Exception:
            logger.debug("[模拟人生] 检查其他群聊发言插件失败", exc_info=True)
            return
        if others:
            logger.warning(
                "[模拟人生] 已开启「群里即时接话」，但 %s 也会在群里没被@时说话，两边同时开会抢着回、重复回。"
                "建议关掉它们的群聊主动回复，或关掉这里的「群里即时接话」。",
                "、".join(others),
            )
