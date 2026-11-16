"""Speaking first: the decision loop, the policy gate, writing and sending proactive messages."""

from __future__ import annotations

import asyncio
import random
import re

from astrbot.api import logger
from astrbot.api.event import MessageChain
from astrbot.core.utils.session_lock import session_lock_manager

from .. import camera_photo, followups, group_chatter, food, her_circle, her_feelings, life_memory, on_this_day, owner_mood, owner_rhythm, owner_routines, view_state
from ..message_generator import home_for_a_while
from ..models import DailyPlan
from ..persona import PersonaContext
from ..proactive import session_kind
from ..utils import parse_datetime, timeline_item_at
from .common import _group_plan_terms, pending_gift_note

DECISION_INTENT = "忽然想说点什么，也可能只是想想"
GROUP_INTENT = "想自然地在群里说句话，和群友互动一下"
GROUP_STATE = "正在过自己的日常"
BREAK_SILENCE_NOTE = (
    "群里现在有点安静，别再沉默。自然地说一句短话打破冷场，"
    "可以分享此刻的一件小事或一个轻吐槽；不要汇报日程、"
    "不要像公告，也不要硬开一个空泛的话题。"
    "别去评论群里安静、没人说话、掉线、憋大招这件事本身，直接说你的事。"
)
# "群里安静得跟断网了似的" said every time the group goes quiet is a bot tic, not a person
QUIET_TALK = re.compile(
    r"(?:群里|这群|群|大家|你们).{0,10}(?:安静|静得|冷清|没人说话|没人出来|没个活人|没动静|没声|掉线|断网|停电|憋大招|"
    r"都去哪了|都去哪儿了|人呢|潜水|没词|装死|装深沉|哑巴|没睡醒|集体午休|开麦)"
)
GROUP_TOPIC_INTENT = (
    "想在群里随口说一件你今天真遇到的小事：{topic}。用你自己的话一句说完，像随手吐槽或分享，"
    "不要提地点、日程和穿搭，也不要评论群里安不安静、有没有人说话。"
)
QUIET_NOTE = "不要再说群里安静、没人说话、掉线这类话。换成一件你此刻的具体小事或一句吐槽，直接说。"
REPEAT_NOTE = "你刚才写的那句和最近说过的话太像了（同一场景/动作/数字）。这次必须换一个完全不同的话题或角度，别再提刚才那件事。"
EMPTY_GROUP_REPLY = "……"
# group sharing switched off: no stories of her own day, only a word on what the group is saying
GROUP_CHIME_INTENT = (
    "看看下面群里最近在聊什么，想接就随口接一句，像群友插句嘴；只接别人正在聊的话题，"
    "不要讲你自己今天遇到的事、去了哪、吃了什么。群里最近没人说话、或者没什么好接的，就选择不说。"
)
# a meal is told once a day: nobody reports the same lunch at 12 and again at 3
MEAL_TOLD_NOTE = (
    "「{meal}」你今天已经跟他讲过了，这次别再讲这顿饭（吃了什么、味道、怎么做的都不要提）。"
    "换一件和吃的无关、你这边别的事；没有别的可说就不说。"
)


OTHER_AUDIENCE = re.compile(r"(给|跟|和|向|问|约)(朋友们?|同事|群友|大家|闺蜜|室友|同学|邻居|家人|妈妈|爸爸)(?:打招呼|说|聊|分享|问|发|道)")


def _told_text(items: list[dict]) -> str:
    return "；".join(str(item.get("text") or "").split("（")[0] for item in items)


# a due follow-up about him ("面试怎么样了", his birthday) is worth one message more than the
# day's quota, and is asked even if her last chit-chat is still unanswered; the hard limits
# still apply. Her own promises wait their turn like any other message.
FOLLOW_UP_MAY_PASS = frozenset({"daily quota used up", "waiting for a reply before another proactive message"})


class ProactiveMixin:
    def _decision_settings(self) -> dict:
        return self.config.get("delivery_settings", {}) or {}

    # ------------------------------------------------------------------ the decision loop

    async def _decision_loop(self) -> None:
        """Every few minutes give her the chance to say something; the model decides whether to."""
        settings = self._decision_settings()
        if not settings.get("decision_loop_enable", True):
            logger.info("[模拟人生] 发言决策循环未启用")
            return
        minutes = max(5, int(settings.get("decision_interval_minutes", 20)))
        logger.info("[模拟人生] 发言决策循环已启动，间隔=%s 分钟", minutes)
        while True:
            try:
                await self._run_decision_opportunities()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # pragma: no cover - defensive
                logger.warning("[模拟人生] 发言决策失败: %s", exc)
            await asyncio.sleep(minutes * 60)

    def _decision_signature(self, umo: str, plan: DailyPlan, current, state, now) -> tuple | None:
        """What the last "stay quiet" decision was based on; ``None`` when caching is off.

        While nothing in it changes — same plan and segment, no new message, nothing
        newly due to follow up — asking the model again would most likely get the
        same answer, so the call is skipped (cost_settings.decision_skip_unchanged).
        """
        if not (self.config.get("cost_settings", {}) or {}).get("decision_skip_unchanged", True):
            return None
        followup = self._due_followup(umo, "decision", now)
        return (
            now.date().isoformat(),
            plan.revision,
            getattr(current, "id", ""),
            getattr(state, "last_user_message_at", "") if state else "",
            getattr(state, "last_proactive_at", "") if state else "",
            str(followup.get("id")) if followup else "",
        )

    async def _run_decision_opportunities(self) -> None:
        settings = self._decision_settings()
        if not settings.get("decision_loop_enable", True):
            return
        now = self._now()
        quiet_minutes = max(0, int(settings.get("decision_min_silence_minutes", 8)))
        for umo in self.policy.enabled_sessions():
            try:
                state = self.storage.sessions.get(umo)
                last = (
                    parse_datetime(state.last_user_message_at, self.timezone)
                    if state and state.last_user_message_at
                    else None
                )
                if (
                    last is not None
                    and (now - last).total_seconds() / 60 < quiet_minutes
                ):
                    continue  # they're talking; don't butt in
                persona, plan = await self._ensure_plan_for_umo(umo)
                current = timeline_item_at(plan, now) if plan.status == "ok" else None
                if plan.status != "ok" or (
                    current is not None and current.state == "sleep"
                ):
                    continue
                signature = self._decision_signature(umo, plan, current, state, now)
                quiet = self._quiet_decisions
                if signature is not None and quiet.get(umo) == signature:
                    logger.debug("[模拟人生] %s 自上次决定不说话后没有变化，这次不问模型", umo)
                    continue
                _sent, reason = await self._attempt_unsolicited(
                    umo, persona, plan, DECISION_INTENT, "decision"
                )
                if reason == "decided to stay quiet" and signature is not None:
                    quiet[umo] = signature
                else:
                    quiet.pop(umo, None)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # pragma: no cover - defensive
                logger.warning("[模拟人生] 发言决策异常 umo=%s: %s", umo, exc)

    # ------------------------------------------------------------------ gate

    async def _attempt_unsolicited(
        self,
        umo: str,
        persona: PersonaContext,
        plan: DailyPlan,
        intent: str,
        trigger: str,
        *,
        attempt_key: str = "",
    ) -> tuple[bool, str]:
        """``(sent, reason)``; the reason feeds the retry logic in the scheduling mixin."""
        async with self.delivery_locks.setdefault(umo, asyncio.Lock()):
            if not plan.has_schedule:
                return False, "no schedule today"
            now = self._now()
            refusal = self._quick_refusal(umo, trigger, now)
            if refusal:
                return False, refusal
            state = self.policy.ensure_state(umo, persona.id, plan, now)
            verdict = self.policy.evaluate(
                umo=umo,
                state=state,
                current_item=timeline_item_at(plan, now),
                now=now,
                trigger=trigger,
                attempt_key=attempt_key,
                needs=self._life_needs(plan, now),
            )
            followup = self._due_followup(umo, trigger, now)
            pressing = followup is not None and followup.get("topic") != followups.HER_PROMISE
            if not verdict.allowed and not (pressing and verdict.reason in FOLLOW_UP_MAY_PASS):
                logger.info("[模拟人生] %s 这次不发：%s", umo, verdict.reason)
                return False, verdict.reason
            if followup is not None:
                logger.info("[模拟人生] %s 这次想问问：%s", umo, followup.get("text"))
                intent = followups.intent_for(followup, now) + f"\n（本来的由头，用不上可以不提：{intent}）"
            memory = None if followup is not None else self._on_this_day(umo, persona.id, trigger, now)
            if memory is not None:
                intent = on_this_day.intent_for(memory) + f"\n（本来的由头，用不上可以不提：{intent}）"
            care = "" if followup is not None else self._owner_mood_care(umo, trigger, now)
            if care:
                intent = f"{intent}\n{care}"
            routine = None
            if followup is None and memory is None and self._routines_on(umo, trigger):
                try:
                    routine = owner_routines.just_finished(self.data_dir, now)
                except Exception:
                    logger.debug("[模拟人生] 读取主人的固定安排失败", exc_info=True)
                if routine is not None:
                    intent = f"{intent}\n{owner_routines.care_note(routine)}"
            sent = await self._deliver(
                umo,
                persona,
                plan,
                intent,
                state.unanswered_count,
                self._conversation_generation(umo),
                # a due follow-up is already a concrete reason to speak: no need to ask whether to
                decide=trigger == "decision" and followup is None,
                asking=followup is not None,
            )
            if sent and followup is not None:
                followups.mark_done(self.data_dir, umo, str(followup.get("id")))
            if sent and care:
                owner_mood.mark_cared(self.data_dir, umo, now)
            if sent and memory is not None:
                on_this_day.mark_used(self.data_dir, umo, now)
            if sent and routine is not None:
                owner_routines.mark_asked(self.data_dir, str(routine.get("id")), now)
            if not sent:
                if trigger == "decision":
                    return False, "decided to stay quiet"
                return False, "agent running" if self._agent_is_active(
                    umo
                ) else "chat not quiet yet"
            # Group windows are scheduled chatter and don't spend the daily budget.
            self.policy.record_delivery(
                state,
                now,
                count_budget=not (session_kind(umo) == "group" and trigger == "window"),
            )
            await self.storage.save_sessions()
            return True, "sent"

    def _on_this_day(self, umo: str, persona_id: str, trigger: str, now) -> dict | None:
        if trigger not in ("decision", "window", "idle") or session_kind(umo) == "group":
            return None
        if not self._decision_settings().get("on_this_day_enable", True):
            return None
        try:
            return on_this_day.reason_for(self.data_dir, umo, persona_id, now)
        except Exception:
            logger.debug("[模拟人生] 读取往日回忆失败", exc_info=True)
            return None

    def _owner_mood_care(self, umo: str, trigger: str, now) -> str:
        """How the owner seemed to feel, for the next message she starts (private chats, once)."""
        if trigger == "sleep" or session_kind(umo) == "group":
            return ""
        if not self._decision_settings().get("owner_mood_enable", True):
            return ""
        try:
            return owner_mood.proactive_note(self.data_dir, umo, now)
        except Exception:
            logger.debug("[模拟人生] 读取主人情绪失败", exc_info=True)
            return ""

    def _due_followup(self, umo: str, trigger: str, now) -> dict | None:
        """Something the owner mentioned that is due to be asked about (private chats only)."""
        if trigger == "sleep" or session_kind(umo) == "group":
            return None
        if not self._decision_settings().get("follow_up_enable", True):
            return None
        try:
            return followups.due(self.data_dir, umo, now)
        except Exception:
            logger.debug("[模拟人生] 读取待跟进事项失败", exc_info=True)
            return None

    def _she_is_hurt(self, umo: str, trigger: str, now) -> bool:
        if trigger == "sleep" or session_kind(umo) == "group" or not self._decision_settings().get("her_feelings_enable", True):
            return False
        try:
            return her_feelings.is_hurt(self.data_dir, umo, now)
        except Exception:
            logger.debug("[模拟人生] 读取她的情绪失败", exc_info=True)
            return False

    def _routines_on(self, umo: str, trigger: str) -> bool:
        return (
            trigger != "sleep"
            and session_kind(umo) != "group"
            and self._decision_settings().get("owner_routines_enable", True)
        )

    def _owner_routine_now(self, umo: str, trigger: str, now) -> str:
        """What he is busy with by his own schedule ("" when nothing)."""
        if not self._routines_on(umo, trigger):
            return ""
        try:
            routine = owner_routines.busy_with(self.data_dir, now)
        except Exception:
            logger.debug("[模拟人生] 读取主人的固定安排失败", exc_info=True)
            return ""
        return str(routine.get("what")) if routine else ""

    def _owner_usually_asleep(self, umo: str, now) -> bool:
        if session_kind(umo) == "group" or not self._decision_settings().get("owner_rhythm_enable", True):
            return False
        try:
            return owner_rhythm.usually_asleep(self.data_dir, umo, now)
        except Exception:
            logger.debug("[模拟人生] 读取主人作息失败", exc_info=True)
            return False

    def _quick_refusal(self, umo: str, trigger: str, now) -> str:
        """Reasons to stay quiet that don't need the policy at all."""
        if self._agent_is_active(umo):
            logger.info("[模拟人生] %s 正在跑 Agent 任务，先不打扰", umo)
            return "agent running"
        if self.user_states.is_sleeping(now):
            logger.info("[模拟人生] 跳过 %s: 主人在睡觉", umo)
            return "user sleeping"
        if self._she_is_hurt(umo, trigger, now):
            logger.info("[模拟人生] %s 她还有点受伤，先不主动找他", umo)
            return "she is a little hurt"
        busy = self._owner_routine_now(umo, trigger, now)
        if busy:
            logger.info("[模拟人生] %s 主人这会儿在%s，先不打扰", umo, busy)
            return "owner busy with a routine"
        if trigger != "sleep" and self._owner_usually_asleep(umo, now):
            logger.info("[模拟人生] %s 主人平时这个点已经睡了，先不打扰", umo)
            return "owner usually asleep"
        if trigger == "window" and not self._window_is_idle_enough(umo, now):
            logger.info("[模拟人生] %s 刚刚还在聊，窗口先不发", umo)
            return "chat not quiet yet"
        return ""

    # ------------------------------------------------------------------ writing the message

    def _current_room_conflict(self, text: str, current) -> str:
        """A room the text mentions although she is somewhere else ("" when consistent)."""
        location = (
            str(getattr(current, "location", "") or "") if current is not None else ""
        )
        if not location:
            return ""
        here = {word for word in self.HOME_PLACE_WORDS if word in location}
        text = str(text or "")
        return next(
            (
                word
                for word in self.HOME_PLACE_WORDS
                if word != "家" and word in text and word not in here
            ),
            "",
        )

    async def _private_extras(self, persona: PersonaContext, now) -> str:
        """Little things worth mentioning in a private message: pending gifts, memories, a street encounter."""
        extras = ""
        try:
            pending = view_state.load_pending_actions(
                self.data_dir / "plans.json", persona.id
            )
            if pending:
                extras += "\n\n" + pending_gift_note(pending)
            memory = self._life_memory_context(persona.id, now)
            if memory:
                extras += "\n\n" + memory
            try:
                meals = food.meals_note(self.plan_generator.food.latest_menu(now.date(), persona.id), now)
            except Exception:
                logger.debug("[模拟人生] 读取今天的菜单失败", exc_info=True)
                meals = ""
            if meals:
                extras += "\n\n" + meals
            encounter = life_memory.unshared_encounter(
                self.data_dir, persona.id, now.date()
            )
            if encounter:
                extras += f"\n\n【刚才路上遇到的小事】{encounter['text']}。如果和这条主动消息搭得上，可以像随口分享一样提一句；搭不上就别硬说。"
                life_memory.mark_shared(
                    self.data_dir, persona.id, now.date(), encounter["key"]
                )
            gifts = self.interactions.recent_gifts(2, hours=48)
            if gifts:
                names = "、".join(
                    str(item.get("item_name") or "").strip() for item in gifts
                )
                extras += f"\n\n【最近收到的东西】{names}。如果和当前主动消息自然相关，可以顺口提一句；不要每条都提，也不要像在报清单。"
        except Exception:
            logger.debug("[模拟人生] 主动消息附加信息读取失败", exc_info=True)
        return extras

    def _group_break_chance(self) -> float:
        try:
            chance = float(
                self._decision_settings().get("group_break_silence_probability", 0.4)
            )
        except (TypeError, ValueError):
            chance = 0.4
        return max(0.0, min(1.0, chance))

    def _group_sharing_enabled(self) -> bool:
        """Whether she tells the group about things from her own day (群里分享见闻)."""
        return bool((self.config.get("group_settings", {}) or {}).get("share_life_enable", True))

    async def _deliver(
        self,
        umo: str,
        persona: PersonaContext,
        plan: DailyPlan,
        intent: str,
        unanswered_count: int,
        generation: int,
        decide: bool = False,
        asking: bool = False,
    ) -> bool:
        """Write the message (with consistency / repetition rewrites) and send it if the chat hasn't moved on."""
        now = self._now()
        group = session_kind(umo) == "group"
        current = timeline_item_at(plan, now)
        doing = (
            GROUP_STATE
            if group
            else (current.activity if current else "今天的安排还没定")
        )
        settings = self._decision_settings()
        await self._record_completed_personal_network_events(persona.id, now)
        relationships = (
            "" if group else await self._personal_network_context(persona.id)
        )
        if group:
            context = self._group_life_context(plan, now)
        elif settings.get("proactive_timeline_context", True):
            furniture_states, furniture_context = self._furniture_activity_context(now)
            context = self.smart_context_injector.build_proactive_context(
                plan,
                now,
                self.long_term,
                furniture_context=furniture_context,
                furniture_states=furniture_states,
                history_plans=self._life_history_plans(plan),
                health_summary=str(self._life_needs(plan, now).get("summary") or ""),
            )
        else:
            context = ""
        if not group:
            context += await self._private_extras(persona, now)
        reader = getattr(self.message_generator, "recent_proactive_texts", None)
        said_lately: list[str] = (
            await reader(umo, 8)
            if settings.get("proactive_repeat_guard", True)
            and callable(reader)
            else []
        )
        meals_told: list[dict] = []
        if not group and settings.get("proactive_repeat_guard", True):
            try:
                meals_told = life_memory.meals_told(self.data_dir, persona.id, now.date())
            except Exception:
                logger.debug("[模拟人生] 读取已讲过的三餐失败", exc_info=True)
            again = life_memory.meals_mentioned(intent, meals_told)
            if again and not asking:
                intent = f"{intent}\n（{MEAL_TOLD_NOTE.format(meal=_told_text(again))}）"
        topic = ""
        chatter: list[str] = []
        sharing = group and self._group_sharing_enabled()
        if sharing:
            topic = self._group_topic(persona.id, now, said_lately)
            if not topic:
                logger.info("[模拟人生] %s 群里没什么想说的，这次不开口", umo)
                return False
        elif group:
            # sharing her own day is switched off: she only chimes in on what the group is talking about
            try:
                chatter = await group_chatter.recent(self.context, umo, now)
            except Exception:
                logger.debug("[模拟人生] 读取群里最近的聊天失败", exc_info=True)
                chatter = []
            if not chatter:
                logger.info("[模拟人生] %s 群里最近没人聊天，不分享见闻时这次不开口", umo)
                return False
            decide = True
        elif her_circle.enabled(self.config):
            try:
                friend = her_circle.addressed_friend(intent, her_circle.people(self.data_dir, persona.id))
            except Exception:
                logger.debug("[模拟人生] 读取她身边的人失败", exc_info=True)
                friend = ""
            if friend:
                intent = (
                    f"{intent}\n（注意：这条是发给主人的，不是发给{friend}的。可以跟主人说说你和{friend}的这件事，"
                    f"别把主人当成{friend}来约。）"
                )
        if not group and "这条是发给主人的" not in intent:
            other = OTHER_AUDIENCE.search(intent)
            if other:
                # the schedule wrote "给朋友打招呼，聊最近的插画进展" for a message that goes to him
                intent = f"{intent}\n（注意：这条是发给主人的，不是发给{other.group(2)}的。可以跟主人聊这件事，别把主人当成{other.group(2)}。）"
        base = dict(
            umo=umo,
            persona=persona,
            current_time=now,
            current_state=doing,
            intent=(GROUP_TOPIC_INTENT.format(topic=topic) if sharing else GROUP_CHIME_INTENT + "\n群里最近的聊天：\n" + "\n".join(f"- {line}" for line in chatter)) if group else intent,
            unanswered_count=unanswered_count,
            relationship_context=relationships,
            timeline_context=context,
            recent_sent=said_lately,
            asking=asking,
            home=home_for_a_while(plan.timeline if plan is not None and plan.has_schedule else (), now),
        )

        async def write(**changes) -> str:
            return await self.message_generator.generate(**{**base, **changes})

        def tidy_for_group(candidate: str) -> str:
            tidied = self._filter_group_reply(
                candidate, extra_terms=_group_plan_terms(plan)
            )
            # a message of her own that lost its point to the privacy filter is not worth sending
            # (a simulated group got just "我就踩着走了一段")
            if tidied != str(candidate or "").strip() and len(re.findall(r"[\u4e00-\u9fff]", tidied)) < 10:
                logger.info("[模拟人生] 群聊主动消息删掉私事后不成句，这次不发 umo=%s %s", umo, candidate)
                return EMPTY_GROUP_REPLY
            return tidied

        text = await write(decide=decide, include_history=not group, group_mode=group)
        if decide and not text:
            chance = self._group_break_chance() if sharing else 0.0
            if chance > 0 and random.random() < chance:
                logger.info(
                    "[模拟人生] 群聊冷场，按概率 %s 改口主动发言 umo=%s", chance, umo
                )
                text = await write(
                    relationship_context="",
                    decide=False,
                    include_history=False,
                    group_mode=True,
                    retry_note=BREAK_SILENCE_NOTE,
                )
            if not text:
                logger.info("[模拟人生] %s 这一次决定不开口", umo)
                return False
        if not text:
            return False
        if group:
            text = tidy_for_group(text)
            if not text or text == EMPTY_GROUP_REPLY:
                return False
            if QUIET_TALK.search(text):
                logger.info("[模拟人生] 群聊主动消息在说群里安静，重写一次 umo=%s text=%s", umo, text)
                text = tidy_for_group(
                    await write(include_history=False, group_mode=True, retry_note=QUIET_NOTE)
                )
                if not text or text == EMPTY_GROUP_REPLY or QUIET_TALK.search(text):
                    return False
        else:
            wrong_room = self._current_room_conflict(text, current)
            if wrong_room:
                logger.info(
                    "[模拟人生] 主动消息场景不一致，重写一次 umo=%s wrong=%s text=%s",
                    umo,
                    wrong_room,
                    text,
                )
                where = getattr(current, "location", "") or "当前地点"
                what = getattr(current, "activity", "") or doing
                text = (
                    await write(
                        include_history=True,
                        retry_note=f"你刚才提到了「{wrong_room}」，但你此刻实际在{where}，正在{what}。"
                        "重写这一句，不要提到其他房间、地点或旧场景，只按当前状态说。",
                    )
                    or text
                )
                if self._current_room_conflict(text, current):
                    logger.info(
                        "[模拟人生] 重写后场景仍不一致，放弃本次主动消息 umo=%s", umo
                    )
                    return False
        again = life_memory.meals_mentioned(text, meals_told) if meals_told else []
        if again:
            logger.info("[模拟人生] 这顿饭今天已经讲过，重写一次 umo=%s meal=%s text=%s", umo, _told_text(again), text)
            rewrite = await write(include_history=True, retry_note=MEAL_TOLD_NOTE.format(meal=_told_text(again)))
            if rewrite and not life_memory.meals_mentioned(rewrite, meals_told):
                text = rewrite
            elif not asking:
                logger.info("[模拟人生] 重写后还在讲同一顿饭，这次不发 umo=%s", umo)
                return False
        if said_lately and self.interactions.is_repetitive(text, said_lately):
            logger.info(
                "[模拟人生] 主动消息与最近内容重复，重写一次 umo=%s text=%s", umo, text
            )
            rewrite = await write(
                recent_sent=said_lately + [text],
                include_history=not group,
                retry_note=REPEAT_NOTE,
            )
            if self.interactions.is_repetitive(rewrite, said_lately):
                logger.info("[模拟人生] 重写后仍然重复，放弃本次主动消息 umo=%s", umo)
                return False
            if group:
                rewrite = tidy_for_group(rewrite)
                if not rewrite or rewrite == EMPTY_GROUP_REPLY:
                    return False
            text = rewrite
        sent = await self._commit_proactive(umo, persona, intent, text, generation)
        if sent and not group:
            try:
                told = life_memory.note_meals_told(self.data_dir, persona.id, now.date(), text)
                if told:
                    logger.info("[模拟人生] 这顿饭讲过了，今天不再主动重讲 umo=%s %s", umo, "；".join(told))
            except Exception:
                logger.debug("[模拟人生] 记录讲过的三餐失败", exc_info=True)
        if sent and topic:
            try:
                life_memory.mark_shared(self.data_dir, persona.id, now.date(), self.group_topic_key(topic))
            except Exception:
                logger.debug("[模拟人生] 记录群聊话题失败", exc_info=True)
        return sent

    async def _commit_proactive(
        self, umo: str, persona: PersonaContext, intent: str, text: str, generation: int
    ) -> bool:
        """Send unless the user spoke while we were writing (checked again under the session lock)."""
        if not self._proactive_context_is_current(umo, generation):
            logger.info("[模拟人生] %s 写消息时对方说话了，这条作废", umo)
            return False
        async with session_lock_manager.acquire_lock(umo):
            if not self._proactive_context_is_current(umo, generation):
                logger.info("[模拟人生] %s 发送前对方说话了，这条作废", umo)
                return False
            await self._send_text(umo, text)
            await self.message_generator.record_conversation(
                umo=umo, persona_id=persona.id, intent=intent, assistant_text=text
            )
        return True

    async def _send_text(self, umo: str, text: str) -> None:
        """Send in human-sized pieces with typing pauses; raises when the platform refuses."""
        split = self.message_segmenter.split(text)
        logger.info(
            "[模拟人生] 拆分发送 umo=%s 方式=%s 字数=%s 条数=%s 阈值=%s 说明=%s",
            umo,
            split.mode,
            split.source_length,
            len(split.segments),
            split.threshold,
            split.skipped_reason or "segmented",
        )
        for number, piece in enumerate(split.segments, start=1):
            if not await self.context.send_message(umo, MessageChain().message(piece)):
                raise RuntimeError(f"could not send to {umo}")
            if number < len(split.segments):
                await asyncio.sleep(self.message_segmenter.interval_for(piece))

    # ------------------------------------------------------------------ camera reactions

    async def react_to_camera(self, persona_id: str, camera_event: dict) -> bool:
        """Let her decide whether to comment right after the owner took a photo."""
        try:
            now = self._now()
            umo, persona = "", None
            for candidate_umo in self.policy.enabled_sessions():
                if session_kind(candidate_umo) == "group":
                    continue
                candidate = await self.personas.resolve(candidate_umo)
                if candidate.id == persona_id:
                    umo, persona = candidate_umo, candidate
                    break
            if not umo or persona is None:
                return False
            plan = self.storage.get_plan(now.date().isoformat(), persona.id)
            if plan is None or plan.status != "ok" or not plan.has_schedule:
                return False
            current = timeline_item_at(plan, now)
            if current is not None and current.state == "sleep":
                # a real night: a photo of her asleep at 00:15 got "脚脖子凉得睡不着…你半夜还醒着没",
                # and when he answered she asked why he woke her. Asleep, she doesn't see the camera.
                logger.info("[模拟人生] 她在睡觉，看不到这张照片，不做反应 persona=%s", persona_id)
                return False
            target = str(camera_event.get("target") or "")
            if target == camera_photo.TARGET_CHARACTER:
                subject = "主人刚刚用相机拍了你本人"
            elif target == camera_photo.TARGET_ITEM:
                subject = f"主人刚刚用相机拍了家里的「{camera_event.get('item_name') or '家具'}」"
            else:
                subject = "主人刚刚用相机拍了你此刻所在的房间"
            caption = str(camera_event.get("caption") or "").strip()
            intent = (
                f"{subject}{f'（{caption}）' if caption else ''}。你可以自然地评价这张照片、害羞、吐槽、"
                "反问一句，或者什么都不说；不要像系统提示，也不要复述拍照功能。"
            )
            sent = await self._deliver(
                umo,
                persona,
                plan,
                intent,
                0,
                self._conversation_generations.get(umo, 0),
                decide=True,
            )
            logger.info(
                "[模拟人生] 拍照后主动反应 persona=%s sent=%s", persona_id, sent
            )
            return bool(sent)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("[模拟人生] 拍照后主动反应失败: %s", exc)
            return False
