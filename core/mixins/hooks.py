"""Bodies of the event hooks (LLM request / response, decorating, after-send, agent done).

The decorated handlers stay in ``main.py`` (AstrBot reads their signatures and
docstrings); they forward here.
"""

from __future__ import annotations

import asyncio
from typing import Any
from datetime import timedelta

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent
from astrbot.api.message_components import Plain
from astrbot.core.agent.message import TextPart
from astrbot.core.provider.entities import LLMResponse, ProviderRequest

from ..human_style import (
    CURRENT_STATE_RULE,
    DIALOGUE_FLOW_RULE,
    FUTURE_OUTFIT_RULE,
    HUMAN_CHAT_RULE,
    IMAGE_FACT_RULE,
    REMOTE_CHAT_RULE,
    SELFIE_CHAT_RULE,
)
from .. import chat_schedule as chat_schedule_events
from .. import (
    activity_facts,
    affection,
    books,
    delivery,
    diary,
    followups,
    garage,
    her_promises,
    group_recall,
    example_copy,
    outfit_answer,
    group_talk,
    her_circle,
    her_ailments,
    life_memory,
    model_usage,
    money,
    reply_history,
    reply_rhythm,
    shared_links,
    sleep_talk,
    view_state,
    world_events,
)
from ..proactive import session_kind
from ..utils import timeline_item_at
from .common import pending_gift_note

_PICTURE_MARKS = ("[图片", "[Image", "[附件", "图片序号", "[表情", "[Face", "<image")


def _has_picture(event: Any, req: Any) -> bool:
    """A picture is part of this message (attached, quoted or named in the text)."""
    if getattr(req, "image_urls", None):
        return True
    texts = [str(getattr(req, "prompt", "") or "")]
    getter = getattr(event, "get_message_str", None)
    if callable(getter):
        texts.append(str(getter() or ""))
    return any(mark in text for text in texts for mark in _PICTURE_MARKS)


class HooksMixin:
    async def _do_block_group_commands(self, event: AstrMessageEvent):
        settings = self.config.get("group_settings", {}) or {}
        if bool(settings.get("allow_commands", False)):
            return
        text = str(getattr(event, "message_str", "") or "").strip()
        raw_text = str(
            getattr(getattr(event, "message_obj", None), "message_str", "") or ""
        ).strip()
        if text.startswith(("/", "／")) or raw_text.startswith(("/", "／")):
            logger.debug(
                "[模拟人生] 群聊指令已拦截 text=%s raw=%s",
                text[:40],
                raw_text[:40],
            )
            event.stop_event()

    async def _do_defer_agent_release(self, event: AstrMessageEvent, _run_context, _response: LLMResponse | None) -> None:
        umo = event.unified_msg_origin
        if _response is not None:
            reply_text = str(getattr(_response, "completion_text", "") or "").strip()
            getter = getattr(event, "get_extra", None)
            edit = getter("simlife_reply_history_edit") if callable(getter) else None
            if isinstance(edit, tuple) and len(edit) == 2 and edit[1] == reply_text:
                try:
                    reply_history.sync_reply(_run_context, edit[0], reply_text)
                except Exception:
                    logger.warning("[模拟人生] 同步修正后的聊天记录失败", exc_info=True)
            if reply_text and session_kind(umo) == "friend":
                try:
                    persona = await self.personas.resolve(umo)
                    self._maybe_queue_give_request(
                        reply_text, persona.id, self._now()
                    )
                except Exception as exc:
                    logger.debug(
                        "[模拟人生] 检查她递东西请求失败: %s", exc
                    )
        task = asyncio.create_task(self._release_agent_after_history_save(umo))
        self._agent_release_tasks.add(task)
        task.add_done_callback(self._agent_release_tasks.discard)

    async def _do_inject_life_state(self, event: AstrMessageEvent, req: ProviderRequest) -> None:
        setter = getattr(event, "set_extra", None)
        if callable(setter):
            setter("simlife_llm_request", req)  # to rewrite a reply that copies a persona example
        schedule_allowed = await self._add_chat_rules(event, req)
        link = shared_links.link_note(str(event.get_message_str() or ""))
        if link:
            req.extra_user_content_parts.append(TextPart(text=link).mark_as_temp())
        self._add_addressee_note(event, req)
        pending_hint = await self._pending_gift_hint(event) if schedule_allowed else ""
        if schedule_allowed:
            self._apply_reply_delay_batch(event, req)
            if self.reply_delay_policy.enabled and not event.get_extra(
                "simlife_reply_delay_excluded", False
            ):
                event.set_extra("simlife_ordinary_llm_request", True)
            if pending_hint:
                req.extra_user_content_parts.append(
                    TextPart(text=pending_hint).mark_as_temp()
                )
            self._add_rhythm_note(event, req)
            await self._add_sleep_note(event, req)
            await self._add_group_recall(event, req)
            await self._add_circle_note(event, req)
            await self._add_body_note(event, req)
            await self._add_timeline_note(event, req)
            await self._add_activity_facts(event, req)
            await self._inject_wallet_and_relations(event, req)
        await self._inject_recent_chat(event, req)
        if not schedule_allowed:
            await self._inject_group_life_state(event, req)
            return
        await self._inject_user_state(event, req)
        await self._inject_plan_context(event, req)

    def _add_addressee_note(self, event: AstrMessageEvent, req: ProviderRequest) -> None:
        """In a group: who this message is from and what it answers, so she doesn't reply to a bystander."""
        if session_kind(event.unified_msg_origin) != "group":
            return
        extra = getattr(event, "get_extra", None)
        if callable(extra) and extra("simlife_reply_delay_batch"):
            return  # the batch prompt already names every sender
        config = getattr(self, "config", {}) or {}
        tone = str((config.get("group_settings", {}) or {}).get("outsider_tone", "") or "")
        note = group_talk.note_for(event, group_talk.owner_ids(config), tone)
        if note:
            req.extra_user_content_parts.append(TextPart(text=note).mark_as_temp())

    async def _add_body_note(self, event: AstrMessageEvent, req: ProviderRequest) -> None:
        """Her sore stomach / headache of the last days, in private chats."""
        umo = event.unified_msg_origin
        if session_kind(umo) != "friend":
            return
        try:
            persona = await self.personas.resolve(umo)
            note = her_ailments.chat_note(self.data_dir, persona.id, self._now().date())
        except Exception:
            logger.debug("[模拟人生] 读取她的小毛病失败", exc_info=True)
            return
        if note:
            req.extra_user_content_parts.append(TextPart(text=note).mark_as_temp())

    async def _add_timeline_note(self, event: AstrMessageEvent, req: ProviderRequest) -> None:
        """When the things he mentioned happen, counted from today (private chats)."""
        umo = event.unified_msg_origin
        if session_kind(umo) != "friend":
            return
        if not (self.config.get("delivery_settings", {}) or {}).get("follow_up_enable", True):
            return
        try:
            note = await asyncio.to_thread(followups.chat_timeline_note, self.data_dir, umo, self._now())
        except Exception:
            logger.debug("[模拟人生] 读取他说过的事的时间失败", exc_info=True)
            return
        if note:
            req.extra_user_content_parts.append(TextPart(text=note).mark_as_temp())

    async def _add_activity_facts(self, event: AstrMessageEvent, req: ProviderRequest) -> None:
        """Plain facts about what she is doing right now (a pen display doesn't need to dry)."""
        try:
            _persona, plan = await self._ensure_plan_for_umo(event.unified_msg_origin)
            item = timeline_item_at(plan, self._now()) if plan is not None and plan.has_schedule else None
            note = activity_facts.chat_note(item)
        except Exception:
            logger.debug("[模拟人生] 读取当前活动常识失败", exc_info=True)
            return
        if note:
            req.extra_user_content_parts.append(TextPart(text=note).mark_as_temp())

    async def _note_her_body(self, umo: str, reply: str) -> None:
        """'胃里还在烧' in her private reply is remembered for a few days."""
        if session_kind(umo) != "friend":
            return
        try:
            persona = await self.personas.resolve(umo)
            touched = her_ailments.note(self.data_dir, persona.id, reply, self._now().date())
            if touched:
                logger.info("[模拟人生] 记下她身上的小毛病：%s", "、".join(touched))
        except Exception:
            logger.debug("[模拟人生] 记录她的小毛病失败", exc_info=True)

    async def _add_circle_note(self, event: AstrMessageEvent, req: ProviderRequest) -> None:
        """Her friends, when he asks about them or she sees one of them today (private chats)."""
        umo = event.unified_msg_origin
        if session_kind(umo) != "friend" or not her_circle.enabled(self.config):
            return
        try:
            persona, plan = await self._ensure_plan_for_umo(umo)
            note = her_circle.chat_note(self.data_dir, persona.id, self._now().date(), str(event.get_message_str() or ""), plan)
        except Exception:
            logger.debug("[模拟人生] 读取她身边的人失败", exc_info=True)
            return
        if note:
            req.extra_user_content_parts.append(TextPart(text=note).mark_as_temp())

    async def _add_group_recall(self, event: AstrMessageEvent, req: ProviderRequest) -> None:
        """In a private chat, what she saw in the groups she is in (when he asks, or was just there)."""
        umo = event.unified_msg_origin
        if session_kind(umo) != "friend" or not (self.config.get("interaction_settings", {}) or {}).get("group_recall_enable", True):
            return
        owner_id = str(umo).rsplit(":", 1)[-1]
        said = str(event.get_message_str() or "")
        try:
            groups = [other for other in self.policy.enabled_sessions() if session_kind(other) == "group"]
            entries: list[dict] = []
            for group in groups[:3]:
                history = await self.message_generator._load_history(group) or []
                parsed = group_recall.parse(history[-80:])
                if any(entry["id"] == owner_id for entry in parsed):
                    entries += parsed
            note = group_recall.note(entries, owner_id, self._now(), said)
        except Exception:
            logger.debug("[模拟人生] 读取群聊回顾失败", exc_info=True)
            return
        if note:
            logger.info("[模拟人生] 私聊带上群里最近 umo=%s 行数=%s", umo, note.count("\n- "))
            req.extra_user_content_parts.append(TextPart(text=note).mark_as_temp())

    async def _add_sleep_note(self, event: AstrMessageEvent, req: ProviderRequest) -> None:
        """A message that reaches her in bed gets a reply from bed (private chats)."""
        umo = event.unified_msg_origin
        if session_kind(umo) != "friend":
            return
        try:
            persona, plan = await self._ensure_plan_for_umo(umo)
        except Exception:
            logger.debug("[模拟人生] 读取日程失败，跳过睡眠状态", exc_info=True)
            return
        if getattr(plan, "status", "") != "ok":
            return
        now = self._now()
        phase = sleep_talk.phase(plan, now)
        if not phase:
            extra = getattr(event, "get_extra", None)
            if not (callable(extra) and extra("simlife_reply_delay_batch")):
                busy = sleep_talk.busy_note(timeline_item_at(plan, now))
                if busy:
                    req.extra_user_content_parts.append(TextPart(text=busy).mark_as_temp())
            return
        storage = getattr(self, "storage", None)
        state = getattr(storage, "sessions", {}).get(umo) if storage is not None else None
        if phase == "woken" and sleep_talk.she_wrote_first(
            getattr(state, "last_proactive_at", ""), now, getattr(self, "timezone", None) or now.tzinfo
        ):
            # she messaged him a minute ago: he didn't wake her, he's answering her
            phase = "awake"
        req.extra_user_content_parts.append(TextPart(text=sleep_talk.NOTES[phase]).mark_as_temp())
        logger.info("[模拟人生] 她在睡觉时收到消息 umo=%s phase=%s", umo, phase)
        if phase == "woken":
            night = (now - timedelta(hours=12)).date() if now.hour < 12 else now.date()
            try:
                life_memory.remember(
                    self.data_dir, persona.id, now.date(), now.strftime("%H:%M"), "interaction",
                    sleep_talk.woken_memory(now), importance=2, key=f"woken:{night.isoformat()}",
                )
            except Exception:
                logger.debug("[模拟人生] 记录被吵醒失败", exc_info=True)

    def _add_rhythm_note(self, event: AstrMessageEvent, req: ProviderRequest) -> None:
        """Ask for a different reply shape when her last few replies all look alike (private chats)."""
        if not (self.config.get("interaction_settings", {}) or {}).get("reply_rhythm_enable", True):
            return
        if session_kind(event.unified_msg_origin) != "friend":
            # in a group only a direct question gets a note: answer it instead of bouncing it back.
            # Only for her owner: "先照实回答" and "关心一下" made her polite to strangers too
            if group_talk.is_owner(event, group_talk.owner_ids(self.config)) is False:
                return
            asked = reply_rhythm.question_note(str(event.get_message_str() or ""))
            if asked:
                logger.info("[模拟人生] 回复提示 umo=%s %s", event.unified_msg_origin, asked)
                req.extra_user_content_parts.append(TextPart(text=asked).mark_as_temp())
            return
        try:
            recent = reply_rhythm.recent_replies(getattr(req, "contexts", None))
            setter = getattr(event, "set_extra", None)
            if callable(setter):
                setter("simlife_recent_replies", recent)
            note = reply_rhythm.rhythm_note(
                recent,
                str(event.get_message_str() or ""),
                seed=event.unified_msg_origin,
            )
        except Exception:
            logger.debug("[模拟人生] 读取回复节奏失败", exc_info=True)
            return
        if note:
            logger.info("[模拟人生] 回复节奏提示 umo=%s %s", event.unified_msg_origin, note)
            req.extra_user_content_parts.append(TextPart(text=note).mark_as_temp())

    async def _add_chat_rules(self, event: AstrMessageEvent, req: ProviderRequest) -> bool:
        """Append the chat-style rules and camera context; returns whether this chat has a schedule."""
        prompt = getattr(req, "system_prompt", "") or ""
        if isinstance(prompt, str) and HUMAN_CHAT_RULE.strip() not in prompt:
            req.system_prompt = prompt + HUMAN_CHAT_RULE
        if isinstance(req.system_prompt, str):
            # only with a picture in play: a rule about pictures on a plain "早上好呀" made a real
            # model answer "看到三张图挺可爱" about pictures nobody had sent
            if IMAGE_FACT_RULE.strip() not in req.system_prompt and _has_picture(event, req):
                req.system_prompt = req.system_prompt + IMAGE_FACT_RULE
            if SELFIE_CHAT_RULE.strip() not in req.system_prompt:
                req.system_prompt = req.system_prompt + SELFIE_CHAT_RULE
        camera_context = await self._camera_awareness_context(event)
        if camera_context:
            req.extra_user_content_parts.append(
                TextPart(text=camera_context).mark_as_temp()
            )
        schedule_allowed = self._schedule_available_for_umo(
            event.unified_msg_origin
        )
        if schedule_allowed and isinstance(req.system_prompt, str):
            if CURRENT_STATE_RULE.strip() not in req.system_prompt:
                req.system_prompt = req.system_prompt + CURRENT_STATE_RULE
        if isinstance(req.system_prompt, str):
            if REMOTE_CHAT_RULE.strip() not in req.system_prompt:
                req.system_prompt = req.system_prompt + REMOTE_CHAT_RULE
            if DIALOGUE_FLOW_RULE.strip() not in req.system_prompt:
                req.system_prompt = req.system_prompt + DIALOGUE_FLOW_RULE
            if FUTURE_OUTFIT_RULE.strip() not in req.system_prompt:
                req.system_prompt = req.system_prompt + FUTURE_OUTFIT_RULE
        return schedule_allowed

    async def _pending_gift_hint(self, event: AstrMessageEvent) -> str:
        """A nudge to press the gift button in the panel when one is waiting."""
        pending_hint = ""
        try:
            pending_persona = await self.personas.resolve(
                event.unified_msg_origin
            )
            pending_actions = view_state.load_pending_actions(
                self.data_dir / "plans.json", pending_persona.id
            )
            if pending_actions:
                pending_hint = pending_gift_note(pending_actions)
        except Exception:
            logger.debug("[模拟人生] inject_life_state 出错，已忽略", exc_info=True)
            return ""
        return pending_hint

    async def _inject_wallet_and_relations(self, event: AstrMessageEvent, req: ProviderRequest) -> None:
        """Money, belongings, deliveries, world events and the relationship."""
        try:
            wallet_persona = await self.personas.resolve(
                event.unified_msg_origin
            )
            await self._process_deliveries(wallet_persona, self._now())
            await self._settle_work_income(
                wallet_persona, self._now().date() - timedelta(days=1)
            )
            await self._settle_work_income(
                wallet_persona, self._now().date(), before=self._now()
            )
            wallet_balance = money.balance(
                self.data_dir, wallet_persona.id
            )
            wallet_currency = str(
                self._money_settings().get("currency") or "元"
            )
            wallet_snapshot = money.snapshot(
                self.data_dir, wallet_persona.id, limit=3
            )
            recent_money = "；".join(
                f"{'+' if float(item.get('amount') or 0) >= 0 else ''}"
                f"{money.format_money(float(item.get('amount') or 0))} "
                f"{wallet_currency} {item.get('reason') or ''}"
                for item in wallet_snapshot.get("transactions") or []
            )
            recent_money = (
                f"最近收支：{recent_money}。" if recent_money else ""
            )
            if float(wallet_balance) < 0:
                balance_text = (
                    "现在欠款 "
                    f"{money.format_money(abs(float(wallet_balance)))} "
                    f"{wallet_currency}"
                )
            else:
                balance_text = (
                    "现在有 "
                    f"{money.format_money(wallet_balance)} "
                    f"{wallet_currency}"
                )
            goal = wallet_snapshot.get("goal")
            goal_text = ""
            if goal:
                wish = str(goal.get("wish") or "").strip()
                if goal.get("fulfilled"):
                    state_text = "已经实现过了"
                elif goal.get("achieved"):
                    state_text = "已经攒够，可以在合适的时候向主人提这个愿望"
                else:
                    state_text = (
                        "还差 "
                        f"{money.format_money(goal['remaining'])} "
                        f"{wallet_currency}"
                    )
                goal_text = (
                    f"存款目标是「{goal['name']}」"
                    f"{money.format_money(goal['target'])} {wallet_currency}，"
                    f"当前进度 {money.format_money(goal['progress'])}，"
                    f"{state_text}。"
                    + (
                        f"攒够后想让主人实现的愿望：{wish}。"
                        if wish
                        else ""
                    )
                )
            possessions_text = ""
            owned = wallet_snapshot.get("possessions") or []
            if owned:
                names = "、".join(
                    str(item.get("name") or "")
                    for item in owned[-6:]
                )
                possessions_text = f"你已经拥有：{names}。"
            placed_by_room: dict[str, list[str]] = {}
            for item in owned:
                room = str(item.get("room") or "").strip()
                if not room:
                    continue
                placed_by_room.setdefault(room, []).append(
                    str(item.get("name") or "物品")
                )
            placed_text = ""
            if placed_by_room:
                placed_text = "家里摆放：" + "；".join(
                    f"{room} {'、'.join(names)}"
                    for room, names in list(placed_by_room.items())[:4]
                ) + "。"
            delivery_text = ""
            try:
                pending_delivery = delivery.pending_summary(
                    self.data_dir, wallet_persona.id
                )
                if pending_delivery:
                    delivery_text = f"快递在路上：{pending_delivery}。"
            except Exception:
                logger.debug("[模拟人生] inject_life_state 出错，已忽略", exc_info=True)
                delivery_text = ""
            recent_delivery_text = ""
            try:
                recent_orders = delivery.recent_delivered(
                    self.data_dir,
                    wallet_persona.id,
                    now=self._now(),
                    hours=6,
                )
                if recent_orders:
                    names = "、".join(
                        str((order.get("goods") or {}).get("name") or "商品")
                        for order in recent_orders[-4:]
                    )
                    recent_delivery_text = f"刚刚收到快递：{names}。"
            except Exception:
                logger.debug("[模拟人生] inject_life_state 出错，已忽略", exc_info=True)
                recent_delivery_text = ""
            world_event_text = ""
            try:
                garage_text = garage.context(
                    self.data_dir,
                    wallet_persona.id,
                    now=self._now(),
                )
            except Exception:
                logger.debug("[模拟人生] inject_life_state 出错，已忽略", exc_info=True)
                garage_text = ""
            try:
                current_event = world_events.recent(
                    self.data_dir,
                    wallet_persona.id,
                    self._now().date().isoformat(),
                )
                if current_event:
                    world_event_text = (
                        "【今天的小世界】"
                        f"{current_event.get('summary')} "
                        f"（心情 {int(current_event.get('mood') or 0):+d}）"
                    )
            except Exception:
                logger.debug("[模拟人生] inject_life_state 出错，已忽略", exc_info=True)
                world_event_text = ""
            req.extra_user_content_parts.append(
                TextPart(
                    text=(
                        f"【你的钱包】{balance_text}。"
                        f"{goal_text}{recent_money}{possessions_text}"
                        f"{placed_text}{delivery_text}{recent_delivery_text}"
                        f"{world_event_text}"
                        f"【车库】{garage_text}"
                        "你可以正常工作赚钱，也可以花自己的钱买想要的东西；"
                        "想买东西先用 browse_goods 看价格，再用 buy_goods；"
                        "想看书用 read_book 翻内容，想记感想用 add_reading_note。"
                        "想吃、喝或使用已有物品时用 use_item；"
                        "想把东西摆进房间时用 place_item；"
                        "想回忆过去几天时用 recall_life，"
                        "找某个主题时把 keyword 一起传进去；"
                        "想自己开车出门时用 drive_self；"
                        "买的商品会先送到家。"
                        "花钱要符合实际，"
                        "只有确实在消费时才调用，不要虚构消费。"
                        "需要向主人要钱时调用 request_money，"
                        "金额合理，不要频繁开口。"
                    )
                ).mark_as_temp()
            )
            try:
                diary_entries = diary.list_entries(
                    self.data_dir, wallet_persona.id, limit=40
                )
                if diary_entries:
                    recent_diary = diary_entries[-1]
                    req.extra_user_content_parts.append(
                        TextPart(
                            text=(
                                "【最近的日记】"
                                f"{recent_diary.get('date')}："
                                f"{recent_diary.get('summary')}"
                            )
                        ).mark_as_temp()
                    )
                    long_entries = [
                        entry
                        for entry in diary_entries
                        if str(entry.get("source") or "")
                        in ("weekly", "monthly", "yearly")
                    ][-3:]
                    if long_entries:
                        memory_text = "【长期记忆】"
                        for entry in long_entries:
                            memory_text += (
                                f"\n{entry.get('date')} "
                                f"{entry.get('title')}："
                                f"{str(entry.get('summary') or '')[:220]}"
                            )
                        req.extra_user_content_parts.append(
                            TextPart(text=memory_text).mark_as_temp()
                        )
                    daily_entries = [
                        entry
                        for entry in diary_entries
                        if str(entry.get("source") or "")
                        in ("auto", "ai", "anniversary")
                    ][-3:]
                    if daily_entries:
                        daily_text = "【最近几天】"
                        for entry in daily_entries:
                            daily_text += (
                                f"\n{entry.get('date')} "
                                f"{entry.get('title')}："
                                f"{str(entry.get('summary') or '')[:160]}"
                            )
                        req.extra_user_content_parts.append(
                            TextPart(text=daily_text).mark_as_temp()
                        )
            except Exception:
                logger.debug("[模拟人生] inject_life_state 出错，已忽略", exc_info=True)
            try:
                relation = affection.snapshot(
                    self.data_dir,
                    wallet_persona.id,
                    now=self._now(),
                )
                score = int(relation.get("score") or 0)
                if score < 100:
                    relation_hint = (
                        "你们还比较生疏，不要过度亲密，也别急着要钱要礼物。"
                    )
                elif score < 450:
                    relation_hint = (
                        "你们已经熟悉，可以自然开玩笑、聊日常。"
                    )
                else:
                    relation_hint = (
                        "你们关系亲近，可以更放松地撒娇、关心或开口要东西。"
                    )
                milestones = relation.get("milestones") or []
                milestone_text = (
                    f"最近一次关系变化：进入「{milestones[-1].get('level')}」。"
                    if milestones
                    else ""
                )
                anniversary_text = (
                    f"今天是你们认识第 {relation.get('days_known')} 天纪念日，"
                    "可以自然提一句。"
                    if relation.get("is_anniversary")
                    else ""
                )
                req.extra_user_content_parts.append(
                    TextPart(
                        text=(
                            "【你们的关系】好感度 "
                            f"{score} / 1000，"
                            f"当前阶段：{relation.get('level')}，"
                            f"认识第 {relation.get('days_known')} 天。"
                            f"你称呼主人为「{relation.get('nickname') or '主人'}」，不要叫错。"
                            f"{milestone_text}{anniversary_text}{relation_hint}"
                            "不要直接报好感度数字。"
                        )
                    ).mark_as_temp()
                )
            except Exception:
                logger.debug("[模拟人生] inject_life_state 出错，已忽略", exc_info=True)
        except Exception:
            logger.debug("[模拟人生] inject_life_state 出错，已忽略", exc_info=True)

    async def _inject_plan_context(self, event: AstrMessageEvent, req: ProviderRequest) -> None:
        """Today's plan: who she is with, what she reads, recent memories and the smart injection."""
        if not self.smart_context_injector.enabled:
            return
        try:
            persona, plan = await self._ensure_plan_for_umo(event.unified_msg_origin)
        except RuntimeError:
            return
        if plan.status != "ok":
            return
        now = self._now()
        current_item = timeline_item_at(plan, now)
        participant_context = ""
        if current_item and current_item.participant_ids:
            participant_context = await self._personal_network_participants_context(
                persona.id, current_item.participant_ids
            )
        if current_item and any(
            word in current_item.activity for word in ("看书", "读书", "阅读", "翻书")
        ):
            try:
                wallet = money.snapshot(
                    self.data_dir, persona.id, limit=1
                )
                reading = books.reading_context(
                    current_item.activity,
                    wallet.get("possessions") or [],
                    data_dir=self.data_dir,
                    persona=persona.id,
                )
                if reading:
                    req.extra_user_content_parts.append(
                        TextPart(text=reading).mark_as_temp()
                    )
            except Exception:
                logger.debug("[模拟人生] inject_life_state 出错，已忽略", exc_info=True)
        try:
            memory = self._life_memory_context(
                persona.id, now, event.get_message_str()
            )
            if memory:
                req.extra_user_content_parts.append(
                    TextPart(text=memory).mark_as_temp()
                )
        except Exception:
            logger.debug("[模拟人生] inject_life_state 出错，已忽略", exc_info=True)
        furniture_states, furniture_context = self._furniture_activity_context(now)
        health_summary = str(self._life_needs(plan, now).get("summary") or "")
        injection, modules, limit = self.smart_context_injector.build_details(
            plan,
            now,
            self.long_term,
            event.get_message_str(),
            participant_context=participant_context,
            furniture_context=furniture_context,
            furniture_states=furniture_states,
            history_plans=self._life_history_plans(plan),
            health_summary=health_summary,
        )
        if injection:
            req.extra_user_content_parts.append(TextPart(text=injection).mark_as_temp())
            logger.info(
                "[模拟人生] 附带状态 persona=%s 模块=%s 字数=%s/%s\n%s",
                plan.persona_id,
                ",".join(modules),
                len(injection),
                limit,
                injection,
            )

    async def _do_humanize_outgoing(self, event: AstrMessageEvent) -> None:
        result = event.get_result()
        # This is a global hook: commands, errors and stream control messages
        # also pass through it. Only completed model replies are conversation.
        is_llm_result = getattr(result, "is_llm_result", None)
        if not callable(is_llm_result) or not is_llm_result():
            return
        chain = getattr(result, "chain", None) if result is not None else None
        if not chain:
            return
        user_text = ""
        getter = getattr(event, "get_message_str", None)
        if callable(getter):
            user_text = str(getter() or "")
        else:
            user_text = str(getattr(event, "message_str", "") or "")
        changed = False
        new_chain = []
        for component in chain:
            if isinstance(component, Plain):
                text = str(component.text or "")
                if not text.strip():
                    new_chain.append(component)
                    continue
                cleaned = self._humanize_reply(
                    text, user_text, guard_echo=False
                )
                if cleaned != text:
                    component.text = cleaned
                    changed = True
                if not component.text:
                    continue
            new_chain.append(component)
        if changed:
            try:
                result.chain = new_chain
            except Exception:
                logger.debug("[模拟人生] humanize_outgoing 出错，已忽略", exc_info=True)

    async def _do_track_delayed_llm_response(self, event: AstrMessageEvent, response: LLMResponse | None) -> None:
        reply_text = ""
        event.set_extra("simlife_reply_history_edit", None)
        if response is not None:
            reply_text = str(response.completion_text or "").strip()
            original_reply_text = reply_text
            if reply_text:
                reply_text = await self._avoid_example_copy(event, response, reply_text)
                reply_text = await self._fix_outfit_answer(event, response, reply_text)
                reply_text = await self._harsher_for_outsiders(event, response, reply_text)
                if session_kind(event.unified_msg_origin) == "group":
                    said = event.get_message_str() if callable(getattr(event, "get_message_str", None)) else ""
                    filtered = self._filter_group_reply(
                        reply_text,
                        extra_terms=event.get_extra(
                            "simlife_group_terms", ()
                        ),
                        user_text=str(said or ""),
                    )
                    if filtered != reply_text:
                        logger.info("[模拟人生] 群聊回复去掉了私事 umo=%s %s → %s", event.unified_msg_origin, reply_text[:80], filtered[:80])
                        try:
                            response.completion_text = filtered
                        except Exception:
                            logger.debug("[模拟人生] track_delayed_llm_response 出错，已忽略", exc_info=True)
                        reply_text = filtered
                user_text = ""
                getter = getattr(event, "get_message_str", None)
                if callable(getter):
                    user_text = str(getter() or "")
                else:
                    user_text = str(getattr(event, "message_str", "") or "")
                humanized = self._humanize_reply(reply_text, user_text)
                if session_kind(event.unified_msg_origin) == "group":
                    # in a group too: "今天好累，加班到现在，别把自己逼得太彻底。" read his words back first
                    opened = reply_rhythm.tidy_opening(humanized, user_text)
                    if opened != humanized:
                        logger.info("[模拟人生] 群聊去掉复述开头 umo=%s %s → %s", event.unified_msg_origin, humanized, opened)
                        humanized = opened                    # her own recent group lines, from the request (a group chat may skip the rhythm note
                    # that collects them in private chats): "我这儿暖烘烘的，别着凉" three mornings running
                    req = event.get_extra("simlife_llm_request")
                    earlier = [
                        line for line in reply_rhythm.recent_replies(getattr(req, "contexts", None))
                        if "已省略" not in line
                    ] if req is not None else []
                    if earlier:
                        untic = reply_rhythm.drop_tic(humanized, earlier, bare_ok=bool(reply_rhythm.GOODNIGHT.search(user_text)))
                        if untic != humanized:
                            logger.info("[模拟人生] 群聊删掉重复的话 umo=%s %s → %s", event.unified_msg_origin, humanized, untic)
                            humanized = untic
                else:
                    in_character = reply_rhythm.drop_meta(humanized)
                    if in_character != humanized:
                        logger.info("[模拟人生] 回复里有出戏的幕后话，已删掉 umo=%s %s", event.unified_msg_origin, humanized[:80])
                        humanized = in_character or "嗯。"
                    # the opening and the tic go first: trimming drops nagging sentences and could
                    # otherwise leave nothing but "到公司？"
                    opened = reply_rhythm.tidy_opening(humanized, user_text)
                    if opened != humanized:
                        logger.info("[模拟人生] 去掉反问/第三人称开头 umo=%s %s → %s", event.unified_msg_origin, humanized, opened)
                        humanized = opened
                    earlier = event.get_extra("simlife_recent_replies") or []
                    if earlier:
                        asked = bool(reply_rhythm.question_note(user_text)) or user_text.rstrip().endswith(("？", "?", "吗", "呢"))
                        untic = reply_rhythm.drop_tic(
                            humanized, list(earlier),
                            bare_ok=bool(reply_rhythm.GOODNIGHT.search(user_text)), keep_first=asked,
                        )
                        if untic != humanized:
                            logger.info("[模拟人生] 删掉重复的口头禅 umo=%s %s → %s", event.unified_msg_origin, humanized, untic)
                            humanized = untic
                    untailed = reply_rhythm.drop_status_tail(humanized, user_text)
                    if untailed != humanized:
                        logger.info("[模拟人生] 去掉没人问的近况尾巴 umo=%s %s → %s", event.unified_msg_origin, humanized, untailed)
                        humanized = untailed
                    settled = reply_rhythm.settle_good_night(humanized, user_text)
                    if settled != humanized:
                        logger.info("[模拟人生] 对方说晚安，去掉追问 umo=%s %s → %s", event.unified_msg_origin, humanized, settled)
                        humanized = settled
                    humanized = self._trim_chat_flow(humanized, user_text)
                if humanized != reply_text:
                    try:
                        response.completion_text = humanized
                    except Exception:
                        logger.debug("[模拟人生] track_delayed_llm_response 出错，已忽略", exc_info=True)
                    reply_text = humanized
                event.set_extra("simlife_chat_reply_text", reply_text)
                if reply_text != original_reply_text:
                    event.set_extra("simlife_reply_history_edit", (original_reply_text, reply_text))
                await self._note_her_promises(event.unified_msg_origin, reply_text)
                await self._note_her_body(event.unified_msg_origin, reply_text)
                await self._note_meals_told(event.unified_msg_origin, reply_text)
        if not event.get_extra("simlife_ordinary_llm_request", False):
            return
        if reply_text:
            event.set_extra("simlife_ordinary_llm_succeeded", True)

    async def _harsher_for_outsiders(self, event: AstrMessageEvent, response: LLMResponse, reply_text: str) -> str:
        """With 对外人的语气 = 恶毒, a group reply to an outsider that still sounds friendly is rewritten once."""
        if session_kind(event.unified_msg_origin) != "group":
            return reply_text
        config = getattr(self, "config", {}) or {}
        if str((config.get("group_settings", {}) or {}).get("outsider_tone", "") or "") != "恶毒":
            return reply_text
        if group_talk.is_owner(event, group_talk.owner_ids(config)) is not False:
            return reply_text
        if not group_talk.sounds_friendly(reply_text):
            return reply_text
        logger.info("[模拟人生] 对外人回得太客气，重写一次 umo=%s %s", event.unified_msg_origin, reply_text[:60])
        fresh = await self._rewrite_reply(event, group_talk.HARSHER_NOTE)
        if not fresh or group_talk.sounds_friendly(fresh):
            return reply_text
        try:
            response.completion_text = fresh
        except Exception:
            logger.debug("[模拟人生] 替换对外人的回复失败", exc_info=True)
            return reply_text
        return fresh
    async def _rewrite_reply(self, event: AstrMessageEvent, note: str) -> str:
        """Ask the chat model once more with the same request plus ``note``; ``""`` when that fails."""
        getter = getattr(event, "get_extra", None)
        req = getter("simlife_llm_request") if callable(getter) else None
        if req is None:
            return ""
        try:
            provider = self.context.get_using_provider(event.unified_msg_origin)
            if provider is None:
                return ""
            parts = list(getattr(req, "extra_user_content_parts", None) or [])
            parts.append(TextPart(text=note))
            # counted like every other call of the plugin, and stopped by the daily cap
            again = await model_usage.text_chat(
                provider,
                data_dir=getattr(self, "data_dir", None),
                config=getattr(self, "config", {}) or {},
                session_id=f"chat_rewrite::{event.unified_msg_origin}",
                # AstrBot only assembles extra_user_content_parts when prompt is not None.
                prompt=getattr(req, "prompt", None) or "",
                contexts=getattr(req, "contexts", None),
                system_prompt=getattr(req, "system_prompt", None),
                image_urls=getattr(req, "image_urls", None),
                audio_urls=getattr(req, "audio_urls", None),
                model=getattr(req, "model", None),
                tool_calls_result=getattr(req, "tool_calls_result", None),
                extra_user_content_parts=parts,
            )
            return str(getattr(again, "completion_text", "") or "").strip()
        except Exception as exc:
            logger.warning("[模拟人生] 重写回复失败：%s", exc)
            return ""

    async def _fix_outfit_answer(self, event: AstrMessageEvent, response: LLMResponse, reply_text: str) -> str:
        """He asked what she wears and the reply names nothing of today's outfit: rewrite once."""
        umo = event.unified_msg_origin
        if session_kind(umo) != "friend":
            return reply_text
        getter = getattr(event, "get_message_str", None)
        user_text = str(getter() or "") if callable(getter) else ""
        if not (reply_rhythm.asks_outfit(user_text) or outfit_answer.asks_doing(user_text)):
            return reply_text
        try:
            _persona, plan = await self._ensure_plan_for_umo(umo)
            item = timeline_item_at(plan, self._now()) if plan is not None and plan.has_schedule else None
        except Exception:
            logger.debug("[模拟人生] 读取今日穿搭失败", exc_info=True)
            return reply_text
        if plan is None or (item is not None and item.state == "sleep"):
            return reply_text  # in bed she wears pajamas, not the day's outfit
        if item is not None and outfit_answer.doing_misses(reply_text, user_text, item.activity):
            logger.info("[模拟人生] 问在干嘛却没说在做的事，重写一次 umo=%s %s", umo, reply_text[:60])
            fresh = await self._rewrite_reply(event, outfit_answer.DOING_NOTE.format(activity=item.activity))
            # the rewrite saw her real activity; "在读书" for "阅读" shares no characters but is right
            if fresh:
                try:
                    response.completion_text = fresh
                except Exception:
                    logger.debug("[模拟人生] 替换在干嘛的回答失败", exc_info=True)
                    return reply_text
                return fresh
            logger.info("[模拟人生] 重写失败，保留原句 umo=%s", umo)
            return reply_text
        outfit = outfit_answer.misses(reply_text, user_text, getattr(plan, "outfit", None))
        if not outfit:
            return reply_text
        logger.info("[模拟人生] 问穿什么却没按今日穿搭答，重写一次 umo=%s %s", umo, reply_text[:60])
        fresh = await self._rewrite_reply(event, outfit_answer.RETRY_NOTE.format(outfit=outfit))
        if fresh and outfit_answer.misses(fresh, user_text, plan.outfit):
            # a simulated rewrite answered "淡紫色连衣裙" for a white T-shirt and black trousers
            fresh = outfit_answer.plain_answer(plan.outfit)
        if not fresh:
            logger.info("[模拟人生] 重写失败，保留原句 umo=%s", umo)
            return reply_text
        try:
            response.completion_text = fresh
        except Exception:
            logger.debug("[模拟人生] 替换穿搭回答失败", exc_info=True)
            return reply_text
        return fresh
    async def _avoid_example_copy(self, event: AstrMessageEvent, response: LLMResponse, reply_text: str) -> str:
        """Rewrite once a reply that repeats a line of the persona's example dialogue word for word."""
        if not (self.config.get("interaction_settings", {}) or {}).get("example_copy_guard", True):
            return reply_text
        getter = getattr(event, "get_extra", None)
        req = getter("simlife_llm_request") if callable(getter) else None
        if req is None:
            return reply_text
        examples = example_copy.example_lines(getattr(req, "system_prompt", "") or "")
        hits = example_copy.copied(reply_text, examples)
        if not hits:
            return reply_text
        logger.info("[模拟人生] 回复照抄了人格示例，重写一次 umo=%s 原句=%s", event.unified_msg_origin, hits[0])
        fresh = await self._rewrite_reply(event, example_copy.RETRY_NOTE.format(line=hits[0]))
        if fresh and not example_copy.copied(fresh, examples):
            result = fresh
        else:
            result = example_copy.without(reply_text, examples) or reply_text
        if result != reply_text:
            try:
                response.completion_text = result
            except Exception:
                logger.debug("[模拟人生] 替换照抄示例的回复失败", exc_info=True)
                return reply_text
        return result

    async def _note_meals_told(self, umo: str, reply: str) -> None:
        """A meal she told him about in a private reply isn't reported again in a proactive message."""
        if session_kind(umo) == "group":
            return
        try:
            persona = await self.personas.resolve(umo)
            await asyncio.to_thread(life_memory.note_meals_told, self.data_dir, persona.id, self._now().date(), reply)
        except Exception:
            logger.debug("[模拟人生] 记录讲过的三餐失败", exc_info=True)

    async def _note_her_promises(self, umo: str, reply: str) -> None:
        """'晚点发你' in her private reply becomes something to do later."""
        if session_kind(umo) == "group":
            return
        delivery = self.config.get("delivery_settings", {}) or {}
        if not delivery.get("follow_up_enable", True) or not delivery.get("her_promises_enable", True):
            return
        try:
            now = self._now()
            busy_until = None
            try:
                _persona, plan = await self._ensure_plan_for_umo(umo)
                item = timeline_item_at(plan, now) if plan is not None and plan.has_schedule else None
                if item is not None and sleep_talk.busy_note(item):
                    end = "23:59" if item.end == "24:00" else item.end
                    busy_until = now.replace(hour=int(end[:2]), minute=int(end[3:5]), second=0, microsecond=0)
            except Exception:
                logger.debug("[模拟人生] 读取她忙到几点失败", exc_info=True)
            await asyncio.to_thread(her_promises.note_reply, self.data_dir, umo, reply, now, busy_until)
        except Exception as exc:
            logger.warning("[模拟人生] 记录她答应的事失败：%s", exc)

    async def _do_maybe_schedule_chat_activity(self, event: AstrMessageEvent) -> None:
        try:
            settings = self._chat_schedule_settings()
        except Exception:
            logger.debug("[模拟人生] maybe_schedule_chat_activity 出错，已忽略", exc_info=True)
            return
        if not bool(settings.get("enable", True)):
            return
        if event.get_extra("simlife_chat_activity_scheduled", False):
            return
        event.set_extra("simlife_chat_activity_scheduled", True)
        if not self._is_conversation_event(event):
            return
        umo = event.unified_msg_origin
        if not umo:
            return
        if not self._schedule_available_for_umo(umo):
            return
        if bool(settings.get("private_only", True)) and session_kind(umo) != "friend":
            return
        user_text = str(event.get_message_str() or "").strip()
        reply_text = str(
            event.get_extra("simlife_chat_reply_text") or ""
        ).strip()
        if not user_text or not reply_text:
            return
        if not chat_schedule_events.looks_relevant(
            user_text + "\n" + reply_text, settings
        ):
            return
        task = asyncio.create_task(
            self._detect_chat_activity(umo, user_text, reply_text)
        )
        self._chat_schedule_tasks.add(task)
        task.add_done_callback(self._chat_schedule_tasks.discard)

    async def _do_mark_active_conversation(self, event: AstrMessageEvent) -> None:
        if not self._schedule_available_for_umo(event.unified_msg_origin):
            return
        if not event.get_extra("simlife_ordinary_llm_succeeded", False):
            return
        self.reply_delay_coordinator.mark_replied(
            event.unified_msg_origin,
            self._now(),
            self.reply_delay_policy.active_conversation_seconds,
        )
