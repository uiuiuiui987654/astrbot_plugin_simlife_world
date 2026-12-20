"""Speaking first: the decision loop, the policy gate, writing and sending proactive messages."""

from __future__ import annotations

import asyncio
import inspect
import json
import random
import re
from datetime import date, timedelta

from astrbot.api import logger
from astrbot.api.event import MessageChain
from astrbot.core.utils.session_lock import session_lock_manager

from .. import camera_photo, continuity, followups, group_chatter, her_circle, her_feelings, interaction, life_memory, on_this_day, owner_mood, owner_rhythm, owner_routines, together, typing_style, view_state
from ..message_generator import home_for_a_while
from ..models import DailyPlan
from ..persona import PersonaContext
from ..proactive import session_kind
from ..send_result import SendCancelled, SendResult, finished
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


# what a group message that answered the group's talk is filed under in the chat history (not the
# window's 「在群里冒一句雨又下了」 or the night's 「想到对方」, which she didn't talk about)
GROUP_CHIME_RECORD = "看到群里在聊，想接一句"
# a scheduled group message with sharing off found no fresh talk to answer (the window tries again later)
GROUP_QUIET = "group is quiet"
# 「[12分钟前] 小王：…」: a line older than group_chatter.AGE_MARK
_AGED_LINE = re.compile(r"^\[\d+分钟前\] ")
# with this many fresh lines the older ones are left out: she answered 「仨号都稳着」 from 10 minutes
# back right under 「你打pvp还是pve？」
FRESH_ENOUGH = 3
# a habit kept this many days counts as 「天天在做」 in her messages
HABIT_MIN_DAYS = 3

# 「昨天聊到的那个事我后来琢磨了一下」 about a thing that never had any content: he asked 「啥事情」
# and she couldn't say. Pointing at an unnamed thing is only fine when the thing is named.
VAGUE_CALLBACK = re.compile(
    r"(?:昨天|昨晚|前天|上次|上回|之前|前几天|前两天|那天)[^，。！？!?\n]{0,4}?(?:聊|说|提|讲|问)(?:到|起|过)?的?"
    r"那(?:个|件)(?:事情?|事儿)?(?=[，。！？!?、\s…~～我你他她就也还又后]|$)"
)
VAGUE_NOTE = (
    "你刚才写了「{phrase}」，可他看不出指的是哪件事。要提就直接说出那件事具体是什么；"
    "记录里那件事本来就没有细节、你说不出具体内容，就别提它，换一件你眼前的事说。"
)
# an on-this-day memory told as if it happened this morning: 「上午翻手机才发现屏上多了一道细纹」
# was last week's (12-05) crack in the screen
MEMORY_TIME_WORDS = re.compile(
    r"上周|上礼拜|上星期|上个?月|去年|前年|一年前|个月前|周前|礼拜前|星期前|那天|那时|那会|那阵|当时|那次|上回|"
    r"以前|之前|前阵子|那周|\d{1,2}月\d{1,2}|\d{1,2}[-/]\d{1,2}"
)
MEMORY_TIME_NOTE = (
    "你写的是{ago}（{date}）的事，可读起来像今天刚发生的。重写这一句：让他听得出这是{ago}的事"
    "（比如「{example}……」），别说成今天、上午、刚才发生的。"
)


def _cjk_bigrams(text: str) -> set[str]:
    chars = "".join(re.findall(r"[一-鿿]", str(text or "")))
    return {chars[i : i + 2] for i in range(len(chars) - 1)}


def _tells_memory(text: str, memory: dict) -> bool:
    """The message is about the remembered thing (shares a few two-character pieces with it)."""
    return len(_cjk_bigrams(text) & _cjk_bigrams(memory.get("text", ""))) >= 3


def _memory_example(ago: str) -> str:
    when = str(ago or "").replace("的今天", "").replace("今天", "").strip()
    return f"{when or '那'}这时候"


def _echoes_reply(text: str, replies: list[str]) -> bool:
    """She is about to say again what she just said in a reply (「不熟的时候是真话少」 half an hour after
    「哪有装，就是不熟的时候话少」). Stricter than the proactive repeat check: replies are many."""
    current = interaction._normalized_chars(text)
    if len(current) < 6:
        return False
    for reply in replies:
        other = interaction._normalized_chars(reply)
        if len(other) < 6:
            continue
        if interaction._longest_common_substring(current, other) >= 5 or interaction._bigram_overlap(current, other) >= 0.45:
            return True
    return False


def _fresh_talk(chatter: list[str]) -> list[str]:
    """The group's talk worth answering: nothing when even the newest line is old; old lines only as
    background when there is little new talk."""
    if not chatter or _AGED_LINE.match(chatter[-1]):
        return []
    fresh = [line for line in chatter if not _AGED_LINE.match(line)]
    return fresh if len(fresh) >= FRESH_ENOUGH else chatter


def _said_part(line: str) -> str:
    """「[3分钟前] 小王：有人看球吗」 → 「有人看球吗」: nicknames are not words to look up."""
    return _AGED_LINE.sub("", line).split("：", 1)[-1]


OTHER_AUDIENCE = re.compile(r"(给|跟|和|向|问|约)(朋友们?|同事|群友|大家|闺蜜|室友|同学|邻居|家人|妈妈|爸爸)(?:打招呼|说|聊|分享|问|发|道)")


def _told_text(items: list[dict]) -> str:
    return "；".join(str(item.get("text") or "").split("（")[0] for item in items)


# a due follow-up about him ("面试怎么样了", his birthday) is worth one message more than the
# day's quota, and is asked even if her last chit-chat is still unanswered; the hard limits
# (min gap, cooldown, her sleep, feeling sick…) still apply: ProactivePolicy._gate(followup=True).
# Her own promises wait their turn like any other message.

# the writer had nothing to send although the chat stayed quiet (not the same as "chat not quiet yet")
NOTHING_TO_SAY = "nothing worth saying"
# the model call itself failed while the message was being written (nothing was sent)
MODEL_FAILED = "model call failed"


_DANGLING_START = re.compile(r"(?:像|好像|仿佛|就像|是|就|也|还|连|它|那|这|整|都|让|于是|所以|但|不过|结果|然后|而且|顺手|害得)")


class ModelCallFailed(RuntimeError):
    """The chat model failed before anything was sent: trying again later cannot send twice."""


# a good night older than this doesn't block the good-morning timed to his usual wake
MORNING_SLEEP_GRACE = timedelta(hours=4)


class ProactiveMixin:
    def _decision_settings(self) -> dict:
        return self.config.get("delivery_settings", {}) or {}

    # ------------------------------------------------------------------ the decision loop

    def _decision_interval_minutes(self) -> int:
        try:
            return max(5, int(self._decision_settings().get("decision_interval_minutes", 20)))
        except (TypeError, ValueError):
            return 20

    async def _decision_loop(self) -> None:
        """Every few minutes give her the chance to say something; the model decides whether to.

        Runs for the plugin's whole life and re-reads the settings every round, so switching
        the loop on (a preset from the panel or the command) or changing the interval takes
        effect without a reload.
        """
        enabled = None
        while True:
            now_enabled = bool(self._decision_settings().get("decision_loop_enable", True))
            if now_enabled != enabled:
                if now_enabled:
                    logger.info("[模拟人生] 发言决策循环已启动，间隔=%s 分钟", self._decision_interval_minutes())
                else:
                    logger.info("[模拟人生] 发言决策循环未启用")
                enabled = now_enabled
            if now_enabled:
                try:
                    await self._run_decision_opportunities()
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # pragma: no cover - defensive
                    logger.warning("[模拟人生] 发言决策失败: %s", exc)
            # while switched off, look again every minute so turning it on takes effect soon.
            # Not on the dot: with a fixed 20 minutes her messages went out at :14 / :34 / :54 all day
            pause = self._decision_interval_minutes() * random.uniform(0.75, 1.25) if now_enabled else 1
            await asyncio.sleep(pause * 60)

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
                chimes_only = self._group_chimes_only(umo)
                if chimes_only and self._group_reply_settings()["enable"]:
                    # 群里即时接话 already answers the talk within seconds; the loop only ever got to it
                    # 8–12 minutes later (「报纸登了也未必靠谱吧」 to a joke from 11 minutes back)
                    continue
                state = self.storage.sessions.get(umo)
                last = (
                    parse_datetime(state.last_user_message_at, self.timezone)
                    if state and state.last_user_message_at
                    else None
                )
                seen = [last] if last is not None else []
                if activity := self._conversation_activity_at.get(umo):
                    seen.append(activity)  # her reply went out later than his message
                # a group she can only answer: waiting for silence first left her nothing but talk that had died down
                if not chimes_only and seen and (now - max(seen)).total_seconds() / 60 < quiet_minutes:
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
        # with 群里分享见闻 off, a window / decision / idle message in a group is a chime-in on a timer:
        # it answers the group's fresh talk and counts against the chime-in limits
        scheduled_chime = trigger != "chime" and self._group_chimes_only(umo)
        spoke_before_lock = self._spoke_in_group_at(umo) if trigger == "chime" else None
        async with self.delivery_locks.setdefault(umo, asyncio.Lock()):
            if not plan.has_schedule:
                return False, "no schedule today"
            now = self._now()
            if trigger == "chime" and self._spoke_while_waiting(umo, spoke_before_lock, now):
                # another message of hers went out while this chime-in waited for the lock
                logger.info("[模拟人生] %s 等发送时她刚在群里说过话，这句接话不发了", umo)
                return False, "chat not quiet yet"
            refusal = self._quick_refusal(umo, trigger, now)
            if refusal:
                return False, refusal
            if (
                session_kind(umo) == "friend"
                and (self.config.get("delivery_settings", {}) or {}).get("together_enable", True)
                and together.with_owner(timeline_item_at(plan, now), together.names(getattr(self, "data_dir", None), persona.id))
            ):
                # he is right next to her (he drove her out): nothing to text him about
                logger.info("[模拟人生] %s 她这会儿正和主人在一起，不发消息", umo)
                return False, together.REFUSAL
            if scheduled_chime and not await self._group_talk_is_fresh(umo, now):
                logger.info("[模拟人生] %s 群里这会儿没人在聊，不分享见闻时先不开口", umo)
                return False, GROUP_QUIET
            state = self.policy.ensure_state(umo, persona.id, plan, now)
            followup = self._due_followup(umo, trigger, now)
            pressing = followup is not None and followup.get("topic") != followups.HER_PROMISE
            verdict = self.policy.evaluate(
                umo=umo,
                state=state,
                current_item=timeline_item_at(plan, now),
                now=now,
                trigger=trigger,
                attempt_key=attempt_key,
                needs=self._life_needs(plan, now),
                followup=pressing,
            )
            if not verdict.allowed:
                logger.info("[模拟人生] %s 这次不发：%s", umo, verdict.reason)
                return False, verdict.reason
            if followup is not None:
                logger.info("[模拟人生] %s 这次想问问：%s", umo, followup.get("text"))
                intent = followups.intent_for(followup, now) + f"\n（本来的由头，用不上可以不提：{intent}）"
            memory = None if followup is not None else self._on_this_day(umo, persona.id, trigger, now)
            if memory is not None:
                intent = on_this_day.intent_for(memory) + f"\n（本来的由头，用不上可以不提：{intent}）"
            if (
                session_kind(umo) == "friend"
                and (self.config.get("delivery_settings", {}) or {}).get("together_enable", True)
            ):
                shared = together.shared_today(plan.timeline, now, together.names(getattr(self, "data_dir", None), persona.id))
                if shared:
                    intent = f"{intent}\n{shared}"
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
            generation = self._conversation_generation(umo)
            chime = trigger == "chime" or scheduled_chime
            try:
                sent = await self._deliver(
                    umo,
                    persona,
                    plan,
                    intent,
                    state.unanswered_count,
                    generation,
                    # a due follow-up is already a concrete reason to speak: no need to ask whether to
                    decide=trigger in ("decision", "chime") and followup is None,
                    followup=followup,
                    **({"chime": True} if chime else {}),
                    **({"memory": memory} if memory is not None else {}),
                )
            except SendCancelled as exc:
                try:
                    await asyncio.wait_for(self._account_proactive(umo, state, now, trigger, exc.result), timeout=5)
                except Exception:
                    logger.warning("[模拟人生] 取消后保存发送计数失败 umo=%s", umo, exc_info=True)
                raise
            except ModelCallFailed as exc:
                logger.warning("[模拟人生] %s 主动消息没写成，模型调用失败：%s", umo, exc)
                if memory is not None:
                    self._memory_tried_today(umo, now)
                return False, MODEL_FAILED
            if memory is not None and not finished(sent):
                # one try a day: a rewrite that keeps failing would cost two model calls every window
                # (the memory itself stays unused, for another day)
                self._memory_tried_today(umo, now)
            if finished(sent) and care:
                owner_mood.mark_cared(self.data_dir, umo, now)
            if finished(sent) and memory is not None:
                on_this_day.mark_used(self.data_dir, umo, now, memory=memory, persona=persona.id)
            if finished(sent) and routine is not None:
                owner_routines.mark_asked(self.data_dir, str(routine.get("id")), now)
            if not sent:
                if trigger in ("decision", "chime"):
                    return False, "decided to stay quiet"
                if self._agent_is_active(umo):
                    return False, "agent running"
                if scheduled_chime:
                    # more group talk is not a reason to try the window again later
                    return False, NOTHING_TO_SAY
                if not self._proactive_context_is_current(umo, generation):
                    return False, "chat not quiet yet"
                # the chat stayed quiet; the writer just had nothing worth sending
                logger.info("[模拟人生] %s 这次没写出能发的话，不按“还在聊”重试", umo)
                return False, NOTHING_TO_SAY
            await self._account_proactive(umo, state, now, trigger, sent)
            follow = getattr(self, "_follow_home_words", None)
            if callable(follow) and session_kind(umo) == "friend":
                # 「把卧室那幅画换成了向日葵」 in a message of her own: the house follows her words
                await follow(persona, str(getattr(sent, "text", "") or ""), now)
            if scheduled_chime:
                # hourly_max, daily_max and the backoff when nobody answers see it too
                self._chime_limiter().note_sent(umo, self._now())
            reason = "sent" if finished(sent) else (
                "partially delivered" if isinstance(sent, SendResult) and not sent.complete else "history not saved"
            )
            return True, reason

    async def _account_proactive(self, umo, state, now, trigger, sent) -> None:
        if not sent:
            return
        # Group windows are scheduled chatter and don't spend the daily budget; chiming in
        # on the group's talk is counted by its own limiter.
        unanswered = state.unanswered_count
        self.policy.record_delivery(
            state,
            now,
            count_budget=not (session_kind(umo) == "group" and trigger in ("window", "chime")),
        )
        if isinstance(sent, SendResult) and sent.interrupted:
            # Incoming activity may already have reset this counter.
            state.unanswered_count = unanswered
        await self.storage.save_sessions()

    def _memory_tried_today(self, umo: str, now) -> None:
        try:
            on_this_day.mark_used(self.data_dir, umo, now)
        except Exception:
            logger.debug("[模拟人生] 记录今天试过往日回忆失败", exc_info=True)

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

    def _followup_is_current(self, umo: str, followup: dict) -> bool:
        return self._decision_settings().get("follow_up_enable", True) and followups.still_due(
            self.data_dir, umo, self._now(), followup,
        )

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

    def _reply_batch_open(self, umo: str) -> bool:
        """His message is still waiting in a reply-delay batch (her answer hasn't gone out yet)."""
        coordinator = getattr(self, "reply_delay_coordinator", None)
        if coordinator is None:
            return False
        probe = getattr(coordinator, "has_open_batch", None)
        if callable(probe):
            return bool(probe(umo))
        batches = getattr(coordinator, "_batches", None)
        return isinstance(batches, dict) and umo in batches

    def _owner_still_asleep(self, trigger: str, now) -> bool:
        reader = getattr(self.user_states, "sleeping_since", None)
        if trigger != "morning" or reader is None:
            return bool(self.user_states.is_sleeping(now))
        # the good-morning is timed to his usual wake: last night's 晚安 doesn't block it,
        # only a nap / 困了 announced shortly before does
        since = reader(now)
        if since is None:
            return False
        current = now
        if (since.tzinfo is None) != (current.tzinfo is None):
            since, current = since.replace(tzinfo=None), current.replace(tzinfo=None)
        return current - since < MORNING_SLEEP_GRACE

    def _quick_refusal(self, umo: str, trigger: str, now) -> str:
        """Reasons to stay quiet that don't need the policy at all."""
        if self._agent_is_active(umo):
            logger.info("[模拟人生] %s 正在跑 Agent 任务，先不打扰", umo)
            return "agent running"
        if self._reply_batch_open(umo):
            logger.info("[模拟人生] %s 他的消息还在等她回，先不主动开口", umo)
            return "chat not quiet yet"
        if trigger == "chime":
            # answering the group's talk: his sleep and routines are about messages to him, and
            # the gap after her last group line is the chime limiter's (group_reply_settings.min_gap_seconds)
            return ""
        group = session_kind(umo) == "group"
        if trigger == "sleep" and group:
            # 「半夜醒了，忽然想到对方」 is a reason to text him; asleep, she doesn't chat in groups
            # (12-07 09:16 she answered 「像铁拳又像锤妹」 in the middle of her sleep)
            return "sleeping"
        if self._owner_still_asleep(trigger, now):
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
        if self._just_spoke_in_group(umo, now):
            logger.info("[模拟人生] %s 刚在群里说过话（回复或复读），先不主动开口", umo)
            return "chat not quiet yet"
        chimes_only = group and self._group_chimes_only(umo)
        if trigger == "window" and not chimes_only and not self._window_is_idle_enough(umo, now):
            logger.info("[模拟人生] %s 刚刚还在聊，窗口先不发", umo)
            return "chat not quiet yet"
        if chimes_only:
            # a chime-in on a timer obeys the chime-in limits: told to be quiet, hourly / daily caps,
            # the gap after her last line and the backoff when nobody answered her
            refusal = self._chime_limiter().refusal(umo, now, self._group_reply_settings(), self._spoke_in_group_at(umo))
            if refusal:
                logger.info("[模拟人生] %s 群里先不开口：%s", umo, refusal)
                return refusal
        elif group and trigger != "chime":
            # sharing on: her own group messages keep their budget, but not after 「闭嘴」 or a run of being ignored
            refusal = self._chime_limiter().quiet_refusal(umo, now, self._group_reply_settings(), self._spoke_in_group_at(umo))
            if refusal:
                logger.info("[模拟人生] %s 群里先不开口：%s", umo, refusal)
                return refusal
        return ""

    def _group_chimes_only(self, umo: str) -> bool:
        """A group where she only answers the group's talk (群里分享见闻 off)."""
        return session_kind(umo) == "group" and not self._group_sharing_enabled()

    def _spoke_while_waiting(self, umo: str, before, now) -> bool:
        """She said something in the group since ``before`` and that was less than the chime-in gap ago."""
        spoke = self._spoke_in_group_at(umo)
        if spoke is None or spoke == before:
            return False
        gap = int(self._group_reply_settings().get("min_gap_seconds") or 0)
        try:
            return timedelta(0) <= now - spoke < timedelta(seconds=gap)
        except TypeError:  # naive vs aware after a timezone change
            return False

    @staticmethod
    def _memory_is_dated(text: str, memory: dict) -> bool:
        """The message says the memory is from back then (上周、一个月前、那天、12-05…)."""
        ago = str(memory.get("ago") or "")
        return bool(MEMORY_TIME_WORDS.search(text)) or bool(ago and ago in text)

    async def _recent_replies(self, umo: str) -> list[str]:
        """Her last few ordinary replies in this chat (not her own proactive messages), newest first."""
        reader = getattr(self.message_generator, "recent_reply_texts", None)
        if not callable(reader):
            return []
        try:
            found = reader(umo, 3)
            if inspect.isawaitable(found):
                found = await found
        except Exception:
            logger.debug("[模拟人生] 读取最近的回复失败", exc_info=True)
            return []
        return [str(text) for text in found if text] if isinstance(found, (list, tuple)) else []

    def _habits_note(self, persona_id: str, now) -> str:
        """Habits she keeps up every day, so a message doesn't invent 「上次抄书还是三天前」."""
        try:
            payload = json.loads((self.data_dir / continuity.HABITS_FILE).read_text(encoding="utf-8"))
            known = (payload.get("personas") or {}).get(str(persona_id)) or {}
        except (OSError, ValueError, AttributeError, TypeError):
            return ""
        today = now.date()
        names = []
        for name, entry in known.items() if isinstance(known, dict) else ():
            try:
                since = date.fromisoformat(str(entry.get("since"))[:10])
                seen = date.fromisoformat(str(entry.get("seen"))[:10])
            except (AttributeError, TypeError, ValueError):
                continue
            # still kept up (assessed in the last couple of days) and for a while now
            if seen >= today - timedelta(days=1) and since <= today - timedelta(days=HABIT_MIN_DAYS):
                names.append(str(name))
        if not names:
            return ""
        return (
            f"【这些天一直在做的事】{'、'.join(names)}：这些天差不多天天都做。"
            "说起来别编「上次做还是几天前」「好久没做了」这种间隔。"
        )

    async def _group_talk_is_fresh(self, umo: str, now) -> bool:
        chatter = await self._group_chatter_lines(umo, now, window=group_chatter.FRESH_WINDOW)
        return bool(_fresh_talk(chatter))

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

    async def _private_extras(self, persona: PersonaContext, now, plan: DailyPlan | None = None) -> tuple[str, str]:
        """Little things worth mentioning in a private message: pending gifts, memories, a street encounter."""
        extras = ""
        encounter_key = ""
        try:
            pending = view_state.load_pending_actions(self.data_dir / "plans.json", persona.id)
        except view_state.PendingActionDataError:
            pending = []
        try:
            gift_note = pending_gift_note(pending)
            if gift_note:
                extras += "\n\n" + gift_note
            memory = self._life_memory_context(persona.id, now)
            if memory:
                extras += "\n\n" + memory
            try:
                meals = await asyncio.to_thread(self.plan_generator.food.chat_note, persona.id, now, plan)
            except Exception:
                logger.debug("[模拟人生] 读取今天的菜单失败", exc_info=True)
                meals = ""
            if meals:
                extras += "\n\n" + meals
            habits = self._habits_note(persona.id, now)
            if habits:
                extras += "\n\n" + habits
            home_noter = getattr(self, "_home_changes_note", None)
            home_note = home_noter(persona.id, now) if callable(home_noter) else ""
            if home_note:
                extras += "\n\n" + home_note
            encounter = life_memory.unshared_encounter(
                self.data_dir, persona.id, now.date()
            )
            if encounter:
                extras += f"\n\n【刚才路上遇到的小事】{encounter['text']}。如果和这条主动消息搭得上，可以像随口分享一样提一句；搭不上就别硬说。"
                # Preparing a prompt is not a delivery. Keep the selected key
                # local to this attempt until generation and sending succeed.
                encounter_key = str(encounter["key"])
            gifts = self.interactions.recent_gifts(2, hours=48, persona=persona.id)
            if gifts:
                names = "、".join(
                    str(item.get("item_name") or "").strip() for item in gifts
                )
                extras += f"\n\n【最近收到的东西】{names}。如果和当前主动消息自然相关，可以顺口提一句；不要每条都提，也不要像在报清单。"
        except Exception:
            logger.debug("[模拟人生] 主动消息附加信息读取失败", exc_info=True)
        return extras, encounter_key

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
        *,
        followup: dict | None = None,
        chime: bool = False,
        memory: dict | None = None,
    ) -> bool | SendResult:
        """Write the message (with consistency / repetition rewrites) and send it if the chat hasn't moved on.

        ``chime``: she is answering what the group is saying right now (群里即时接话), so she only
        talks about their topic and more group messages arriving meanwhile don't void the draft.
        ``memory``: the on-this-day memory the intent starts from (it must not come out as today's news).
        """
        now = self._now()
        spoke_before = self._spoke_in_group_at(umo) if chime else None
        asking = followup is not None
        group = session_kind(umo) == "group"
        if group and self._group_muted(umo):
            logger.info("[模拟人生] %s 群友刚让她安静，这次不开口", umo)
            return False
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
        encounter_key = ""
        if not group:
            extras, encounter_key = await self._private_extras(persona, now, plan)
            context += extras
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
        sharing = group and not chime and self._group_sharing_enabled()
        if sharing:
            topic = self._group_topic(persona.id, now, said_lately)
            if not topic:
                logger.info("[模拟人生] %s 群里没什么想说的，这次不开口", umo)
                return False
        elif group:
            # sharing her own day is switched off (or she is answering the group's talk right now):
            # she only chimes in on what the group is talking about, and only on talk that is still going.
            # Reading 40 minutes back she answered talk that had died half an hour earlier ("bot开着不维护…"
            # 37 minutes after the last word on it; 「丁真那时候是真没包装」 22 minutes after 丁真)
            chatter = _fresh_talk(await self._group_chatter_lines(umo, now, window=group_chatter.FRESH_WINDOW))
            if not chatter:
                logger.info("[模拟人生] %s 群里这会儿没人在聊，不分享见闻时这次不开口", umo)
                return False
            decide = True
            intent = GROUP_CHIME_RECORD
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

        if chatter:
            base["chiming"] = True  # the group is talking: that is the point, not a reason to keep quiet
            base["chatter"] = chatter
            # only what was said just now, matched without the nicknames of anyone in the group:
            # 「Monika_怡红公子」 is not 怡红院, and 「biao 副业都赚 3w 了？」 is about the member BIAO
            fresh = [line for line in chatter if not _AGED_LINE.match(line)]
            notes = await self._knowledge_notes("\n".join(fresh), speakers=self._group_speakers(umo)) if fresh else ""
            if notes:
                base["intent"] += "\n" + "\n" + notes

        async def write(**changes) -> str:
            try:
                return await self.message_generator.generate(**{**base, **changes})
            except Exception as exc:
                raise ModelCallFailed(str(exc) or type(exc).__name__) from exc

        def tidy_for_group(candidate: str) -> str:
            tidied = self._filter_group_reply(
                candidate, extra_terms=_group_plan_terms(plan)
            )
            # a message of her own that lost its point to the privacy filter is not worth sending
            # (a simulated group got just "我就踩着走了一段")
            if tidied != str(candidate or "").strip() and len(re.findall(r"[\u4e00-\u9fff]", tidied)) < 10:
                logger.info("[模拟人生] 群聊主动消息删掉私事后不成句，这次不发 umo=%s %s", umo, candidate)
                return EMPTY_GROUP_REPLY
            # the opening went and what is left hangs in the air ("像极了刚醒的可爱小宝宝。")
            if _DANGLING_START.match(tidied) and not str(candidate or "").strip().startswith(tidied[:4]):
                logger.info("[模拟人生] 群聊主动消息开头被删掉，剩下的接不上，这次不发 umo=%s %s", umo, candidate)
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
        if not group:
            vague = VAGUE_CALLBACK.search(text)
            if vague:
                logger.info("[模拟人生] 主动消息指着一件没说是什么的事，重写一次 umo=%s text=%s", umo, text)
                rewrite = await write(include_history=True, retry_note=VAGUE_NOTE.format(phrase=vague.group(0)))
                if rewrite and not VAGUE_CALLBACK.search(rewrite):
                    text = rewrite
                elif not asking:
                    logger.info("[模拟人生] 重写后还是说不出是哪件事，这次不发 umo=%s", umo)
                    return False
            if memory is not None and _tells_memory(text, memory) and not self._memory_is_dated(text, memory):
                logger.info("[模拟人生] 往日回忆说得像今天的事，重写一次 umo=%s text=%s", umo, text)
                note = MEMORY_TIME_NOTE.format(
                    ago=memory.get("ago", "以前"), date=str(memory.get("date", ""))[5:], example=_memory_example(memory.get("ago", "")),
                )
                rewrite = await write(include_history=True, retry_note=note)
                if not rewrite or (_tells_memory(rewrite, memory) and not self._memory_is_dated(rewrite, memory)):
                    logger.info("[模拟人生] 重写后还是像今天的事，这次不发 umo=%s", umo)
                    return False
                text = rewrite
        replies = await self._recent_replies(umo) if not group and settings.get("proactive_repeat_guard", True) else []

        def repeats(candidate: str) -> bool:
            return bool(said_lately and self.interactions.is_repetitive(candidate, said_lately)) or _echoes_reply(candidate, replies)

        if repeats(text):
            logger.info(
                "[模拟人生] 主动消息与最近内容重复，重写一次 umo=%s text=%s", umo, text
            )
            rewrite = await write(
                recent_sent=said_lately + [text],
                include_history=not group,
                retry_note=REPEAT_NOTE,
            )
            if not rewrite:
                logger.info("[模拟人生] 重写后没有可发的内容，放弃本次主动消息 umo=%s", umo)
                return False
            if repeats(rewrite):
                logger.info("[模拟人生] 重写后仍然重复，放弃本次主动消息 umo=%s", umo)
                return False
            if group:
                rewrite = tidy_for_group(rewrite)
                if not rewrite or rewrite == EMPTY_GROUP_REPLY:
                    return False
            text = rewrite
        sent = await self._commit_proactive(
            umo, persona, intent, text, generation, followup=followup,
            **({"chime_since": spoke_before, "chime": True} if chime else {}),
        )
        if finished(sent) and encounter_key:
            try:
                life_memory.mark_shared(self.data_dir, persona.id, now.date(), encounter_key)
            except Exception:
                logger.debug("[模拟人生] 记录主动消息候选见闻失败", exc_info=True)
        if finished(sent) and not group:
            try:
                told = life_memory.note_meals_told(self.data_dir, persona.id, now.date(), text, now=now)
                if told:
                    logger.info("[模拟人生] 这顿饭讲过了，今天不再主动重讲 umo=%s %s", umo, "；".join(told))
            except Exception:
                logger.debug("[模拟人生] 记录讲过的三餐失败", exc_info=True)
        if finished(sent) and topic:
            try:
                life_memory.mark_shared(self.data_dir, persona.id, now.date(), self.group_topic_key(topic))
            except Exception:
                logger.debug("[模拟人生] 记录群聊话题失败", exc_info=True)
        return sent

    async def _commit_proactive(
        self, umo: str, persona: PersonaContext, intent: str, text: str, generation: int,
        *, followup: dict | None = None, chime: bool = False, chime_since=None,
    ) -> bool | SendResult:
        """Send unless the user spoke while we were writing (checked again under the session lock).

        A chime-in answers the group's talk, so more group messages don't make it stale; it is
        dropped only when she already said something there meanwhile (an @-reply, an echo) or
        AstrBot is answering someone in that group right now.
        """
        sending = False  # once her own bubbles go out, her "last group line" is this message

        def current() -> bool:
            if chime:
                return self._chime_is_current(umo, None if sending else chime_since, ignore_own=sending)
            return self._proactive_context_is_current(umo, generation)

        if not current():
            logger.info("[模拟人生] %s 写消息时对方说话了，这条作废", umo)
            return False
        async with session_lock_manager.acquire_lock(umo):
            if not current():
                logger.info("[模拟人生] %s 发送前对方说话了，这条作废", umo)
                return False
            if followup is not None and not self._followup_is_current(umo, followup):
                logger.info("[模拟人生] %s 跟进事项已变更，这条作废", umo)
                return False
            cancellation = None
            sending = True
            try:
                if chime:
                    result = await self._send_text(umo, text, chime=True)
                elif followup is None:
                    result = await self._send_text(umo, text)
                else:
                    result = await self._send_text(umo, text, followup=followup)
            except SendCancelled as exc:
                cancellation = exc
                result = exc.result
            # Preserve None-returning sender overrides used by older extensions.
            if result is None:
                result = SendResult(text, True)
            if not result:
                if cancellation is not None:
                    raise cancellation
                return False
            if followup is not None and result.complete:
                try:
                    followups.mark_done(self.data_dir, umo, str(followup["id"]), expected=followup)
                except Exception:
                    logger.warning("[模拟人生] 保存已送达的跟进状态失败 umo=%s", umo, exc_info=True)
            saved = False
            try:
                recording = self.message_generator.record_conversation(
                    umo=umo, persona_id=persona.id, intent=intent, assistant_text=result.text, now=self._now()
                )
                saved = await asyncio.wait_for(recording, timeout=5) if cancellation else await recording
            except asyncio.CancelledError as exc:
                receipt = SendResult(result.text, result.complete,
                                     result.interrupted or not current(), False)
                raise SendCancelled(receipt) from exc
            except Exception:
                logger.warning("[模拟人生] 保存已发送片段的历史失败 umo=%s", umo, exc_info=True)
            receipt = SendResult(result.text, result.complete,
                                 result.interrupted or not current(),
                                 saved is not False)
            if cancellation is not None:
                raise SendCancelled(receipt) from cancellation
            return receipt

    async def _send_text(
        self, umo: str, text: str, *, followup: dict | None = None, chime: bool = False,
    ) -> SendResult:
        """Stop obsolete messages between bubbles; report only acknowledged text.

        ``chime``: the group keeps talking while she answers it, so only AstrBot answering
        someone there (an agent run) stops the next bubble.
        """
        generation = self._conversation_generation(umo)

        def still_current() -> bool:
            if chime:
                return self._chime_is_current(umo, None, ignore_own=True)
            return self._proactive_context_is_current(umo, generation)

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
        segments = list(split.segments)
        if typing_style.enabled(getattr(self, "config", None)):
            # each bubble typed the way she types her replies: no full stop at the end
            segments = [typed for piece in segments if (typed := typing_style.casual(piece).strip())] or segments
        sent = []
        try:
            for number, piece in enumerate(segments, start=1):
                if not still_current():
                    return SendResult("\n".join(sent), False, interrupted=True)
                if number > 1 and followup is not None and not self._followup_is_current(umo, followup):
                    return SendResult("\n".join(sent), False)
                try:
                    if not await self.context.send_message(umo, MessageChain().message(piece)):
                        raise RuntimeError(f"could not send to {umo}")
                except Exception:
                    if not sent:
                        raise
                    logger.warning("[模拟人生] 后续片段发送失败，保留已发内容 umo=%s 条数=%s", umo, len(sent), exc_info=True)
                    return SendResult("\n".join(sent), False)
                sent.append(piece)
                self._note_group_speech(umo)
                if number < len(segments):
                    # the pause before a bubble is the time it takes to "type" that next bubble
                    await asyncio.sleep(self.message_segmenter.interval_for(segments[number]))
        except asyncio.CancelledError as exc:
            if not sent:
                raise
            receipt = SendResult("\n".join(sent), False,
                                 interrupted=not still_current(),
                                 history_saved=False)
            raise SendCancelled(receipt) from exc
        return SendResult("\n".join(sent), True)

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
