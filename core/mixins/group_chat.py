"""Group-chat privacy filtering and reply humanizing.

Mixin for SimLifeWorldPlugin; split out of main.py without behaviour changes.
"""

from __future__ import annotations

import re
from datetime import datetime

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent
from astrbot.core.agent.message import TextPart
from astrbot.core.provider.entities import ProviderRequest

from .. import (
    camera_events,
    camera_photo,
    garage,
    group_talk,
    life_memory,
    world_events,
)
from ..models import (
    DailyPlan,
)
from ..proactive import session_kind
from .common import (
    GROUP_OUTPUT_TERMS,
    GROUP_SELF_TERMS,
    GROUP_PRIVACY_RULE,
    GROUP_PRIVACY_TERMS,
    _group_message_text,
    _group_plan_terms,
)


# Greetings and affection people say back word for word; replying "嗯。" to them is cold.
_MIRRORABLE = re.compile(
    r"(?:早安|早上好|早|午安|晚安|晚上好|你好|好梦|晚安好梦|"
    r"新年快乐|生日快乐|节日快乐|圣诞快乐|中秋快乐|元旦快乐|"
    r"我?也?想你了?|我?也?爱你|抱抱|亲亲|么么哒?|嗯+|哈+|嘿嘿+|呜+)"
    r"(?:老大|主人|宝贝|亲爱的)?"
)

# 群里问她有没有车：她不知道自己有车，就照字面说「没有 自行车也算车吧」，被主人当面纠正也改不过来
_ASKS_HER_CAR = re.compile(r"你[^，。！？!?\s]{0,3}(?:有|开|的)[^，。！？!?\s]{0,2}车|车[^，。！？!?\s]{0,4}你")
# 主人在群里问「你有……吗」：她这里没写的东西，别一口说没有
_ASKS_IF_SHE_HAS = re.compile(r"你(?:有没有|有)[^，。！？!?\s]{1,8}(?:吗|没|么|嘛|[?？])")
# 「我看你们公司」「我觉得你下班就该…」: the place or the commute belongs to whoever is named last before it
_NAMED = re.compile(r"[我你他她]")
# 「出门记得带伞」「回家路上小心点」: advice to the other person, not her day
_ADVICE = re.compile(r"记得|小心|注意|别忘|早点|慢点|多穿|带伞|别淋")

# 他请她帮忙：答案可以分几点说，不按闲聊的三句收
_ASKS_HELP = re.compile(
    r"帮我(?:看|想|查|改|写|列|算|选|挑|翻|分析|检查|出)|教(?:教|一下)?我|怎么(?:做|弄|办|写|用|煮|炒|搞|选|改)|"
    r"步骤|有哪些|列(?:一下|个|出)|解释|区别|给我讲|跟我讲"
)


class GroupChatMixin:
    def _group_topic(self, persona_id: str, now: datetime, said: list[str]) -> str:
        """Something that really happened to her today, small enough to toss into a group chat.

        Without one the model had nothing to say and wrote "群里安静得跟断网了似的" again and
        again. Locations are cut off ("骑单车去美术馆时，" goes), and anything she already said
        in this group is skipped. ``""`` means she has nothing to share.
        """
        from ..message_generator import wrong_hour

        candidates: list[str] = []
        try:
            event = world_events.recent(self.data_dir, persona_id, now.date().isoformat())
            summary = str((event or {}).get("summary") or "")
            # 当天事件没有时间：「傍晚的云烧成橘红色」别在上午九点半讲
            later = (
                (any(word in summary for word in ("傍晚", "黄昏")) and now.hour < 16)
                or (any(word in summary for word in ("晚上", "夜里", "睡前")) and now.hour < 18)
            )
            if summary and not later:
                candidates.append(summary)
            for item in life_memory.day_items(self.data_dir, persona_id, now.date()):
                if item.get("kind") != "encounter" or str(item.get("time") or "99:99") > now.strftime("%H:%M"):
                    continue
                candidates.append(str(item.get("text") or "").split("时，", 1)[-1])
        except Exception:
            logger.debug("[模拟人生] 读取群聊话题失败", exc_info=True)
            return ""
        told = life_memory.shared_keys(self.data_dir, persona_id, now.date())
        fresh = [
            text for text in candidates
            # 下午晒太阳的事到晚上再讲，会被当成时间错乱整条丢掉
            if text and not wrong_hour(text, now.hour)
            and self.group_topic_key(text) not in told and not self.interactions.is_repetitive(text, said)
        ]
        if not fresh:
            return ""
        return fresh[(now.hour + now.toordinal()) % len(fresh)]

    @staticmethod
    def group_topic_key(topic: str) -> str:
        return "group:" + str(topic)[:40]

    def _group_life_context(self, plan: DailyPlan, now: datetime) -> str:
        """群聊只暴露生理与心情，不带日程、地点、穿搭和家具。"""
        needs = self._life_needs(plan, now)
        labels = needs.get("labels") if isinstance(needs, dict) else {}
        if not isinstance(labels, dict):
            return ""
        parts = []
        for key, title in (
            ("energy", "精力"),
            ("satiety", "饱腹"),
            ("hygiene", "清洁"),
            ("hydration", "水分"),
            ("mood", "心情"),
            ("willingness", "意愿"),
            ("health", "健康"),
        ):
            value = str(labels.get(key) or "").strip()
            if value:
                # "水分充足" / "心情不错" 已经带了标题，别写成"水分水分充足"
                parts.append(value if value.startswith(title) else f"{title}{value}")
        if not parts:
            return ""
        text = "【当前生理与心情】" + "；".join(parts)
        illness = str(needs.get("illness_label") or "").strip()
        # 没病时 illness_label 是"健康"，不再追加
        if needs.get("sick"):
            text += f"；{illness or '正在生病'}"
        elif needs.get("recovering"):
            text += f"；{illness or '病后恢复中'}"
        states = []
        if needs.get("morning_grogginess") and not needs.get(
            "morning_grogginess_relief"
        ):
            states.append("昨晚没睡够，早上有点懵")
        if needs.get("afternoon_dip") and not needs.get("afternoon_dip_relief"):
            states.append("午后有点犯困")
        if needs.get("evening_sleepiness"):
            states.append("这个点有点困了")
        if states:
            text += "；" + "、".join(states)
        try:
            discomfort = int(needs.get("discomfort_count") or 0)
        except (TypeError, ValueError):
            discomfort = 0
        if discomfort > 0:
            text += f"；身体有 {discomfort} 处小不适"
        return (
            text + "\n（这是群聊：不要主动提自己的日程、地点、穿搭或家具，"
            "只按当前生理和心情自然说话。）"
        )

    def _sanitize_group_request(
        self, req: ProviderRequest, plan=None, event=None
    ) -> None:
        """群聊请求的硬隔离：去日程工具、去旧日程上下文、加隐私规则。"""
        try:
            terms = set(GROUP_PRIVACY_TERMS)
            if plan is not None:
                terms.update(_group_plan_terms(plan))
            if event is not None:
                event.set_extra("simlife_group_terms", terms)
            prompt = str(getattr(req, "system_prompt", "") or "")
            if GROUP_PRIVACY_RULE not in prompt:
                req.system_prompt = (prompt + "\n\n" + GROUP_PRIVACY_RULE).strip()
            tool_set = getattr(req, "func_tool", None)
            if tool_set is not None:
                for name in (
                    "get_daily_schedule",
                    "get_long_term_timeline",
                    "add_schedule_requirement",
                    "request_money",
                    "spend_money",
                    "set_savings_goal",
                    "request_goal_reward",
                    "browse_goods",
                    "buy_goods",
                    "use_item",
                    "place_item",
                    "read_book",
                    "add_reading_note",
                    "write_diary",
                    "recall_life",
                    "drive_self",
                    "take_selfie",
                ):
                    try:
                        tool_set.remove_tool(name)
                    except Exception:
                        logger.debug("[模拟人生] _sanitize_group_request 出错，已忽略", exc_info=True)
            contexts = getattr(req, "contexts", None)
            if isinstance(contexts, list):
                for message in contexts:
                    if not isinstance(message, dict):
                        continue
                    if message.get("role") not in ("assistant", "tool"):
                        continue
                    text = _group_message_text(message.get("content"))
                    if any(term in text for term in terms):
                        message["content"] = "（群聊中已省略旧内容）"
        except Exception as exc:
            logger.debug("[模拟人生] 群聊请求隔离失败: %s", exc)

    @staticmethod
    def _filter_group_recap(text: str) -> str:
        lines = [
            line
            for line in str(text or "").splitlines()
            if not any(term in line for term in GROUP_PRIVACY_TERMS)
        ]
        return "\n".join(lines).strip()

    @staticmethod
    def _filter_group_reply(text: str, extra_terms=None, user_text: str = "") -> str:
        terms = set(GROUP_OUTPUT_TERMS) - GROUP_SELF_TERMS
        if extra_terms:
            terms.update(str(term) for term in extra_terms if str(term).strip())
        said = str(user_text or "")
        said_self = any(term in said for term in GROUP_SELF_TERMS)

        def private(part: str) -> bool:
            if any(term in part for term in terms):
                return True
            found = [term for term in GROUP_SELF_TERMS if term in part]
            if not found:
                return False
            # rooms, work and coming home are only private when they are hers: "你到公司了？先喝口水"
            # and an answer to "下班了" ("下班了就赶紧回家吃饭") are about the other person.
            # The person named closest before the word owns it: 「我看你们公司挺能折腾的」 is about theirs
            # (that used to become 「这个就不在群里说了」)
            owners = []
            for term in found:
                named = _NAMED.findall(part[:part.find(term)])
                if named:
                    owners.append("her" if named[-1] == "我" else "them")
            if "her" in owners:
                return True
            if owners:
                return False
            if "我" in part:
                return True
            if any(word in part for word in ("你", "他", "她", "你们")):
                return False
            # advice to the other person: 「出门记得带伞」 to 「要下雨了」
            if _ADVICE.search(part):
                return False
            # no one named: private unless the other person brought up their own commute or home
            # ("我下班了" → "回家路上小心点")
            return not said_self

        # clause by clause: dropping whole sentences once turned an answer to "你最近在画什么"
        # into a bare "你问？"
        parts = re.split(r"(?<=[，,。！？!?；;\n])", str(text or ""))
        kept = [part for part in parts if part.strip() and not private(part)]
        cleaned = "".join(kept).strip().rstrip("，,；;")
        left = len(re.findall(r"[\u4e00-\u9fff]", cleaned))
        before = len(re.findall(r"[\u4e00-\u9fff]", str(text or "")))
        if left < before and left < 10 and left * 2 < before:
            # what's left no longer answers anything: "你今天穿的什么" → "耳鳍和尾巴都跟着。"
            return "这个就不在群里说了。"
        if cleaned and cleaned[-1] not in "。！？!?…~～" and cleaned != str(text or "").strip():
            cleaned += "。"
        return cleaned if cleaned else "……"

    @staticmethod
    def _plain_for_compare(text: str) -> str:
        return re.sub(r"[\s\W_]+", "", str(text or ""), flags=re.UNICODE).lower()

    @classmethod
    def _humanize_reply(
        cls, text: str, user_text: str = "", *, guard_echo: bool = True
    ) -> str:
        """去掉系统事件残留和 AI 腔格式，让回复更像真人打字。"""
        cleaned = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
        cleaned = re.sub(
            r"<system_reminder>.*?</system_reminder>",
            "",
            cleaned,
            flags=re.S,
        )
        # 整行删除带事件元数据的原始转写，例如：
        # [2026-11-04 周三 18:52:24] AI(ID:...): [戳一戳事件]你戳了...
        cleaned = re.sub(
            r"^.*?(?:AI\(ID:\d+\)|\[戳一戳事件\]|\[At:\d+\]|\[引用消息\(|\[CQ:).*$",
            "",
            cleaned,
            flags=re.M,
        )
        cleaned = re.sub(r"\[?\d{4}-\d{2}-\d{2}(?:\s+[^\]\n]*?)?\]\s*", "", cleaned)
        cleaned = re.sub(r"AI\(ID:\d+\):\s*", "", cleaned)
        cleaned = re.sub(r"\[戳一戳事件\]", "", cleaned)
        cleaned = re.sub(r"\[At:\d+\]", "", cleaned)
        cleaned = re.sub(r"\[引用消息\([^\]\n]*\)\]", "", cleaned)
        cleaned = re.sub(r"\[CQ:[^\]\n]+\]", "", cleaned)
        # 只删转写残留"你戳了戳我(ID:123)"；"你戳了我好几下了"是她自己的话
        cleaned = re.sub(r"你戳了[^\n，。！？!?；;]*?[(（]ID[:：]\d+[)）]", "", cleaned)
        cleaned = re.sub(r"[ \t]+", " ", cleaned)
        cleaned = re.sub(r"[ \t]+(?=[。！？!?，,；;：:])", "", cleaned)
        cleaned = re.sub(r"(?<=[。！？!?，,；;：:])[ \t]+", "", cleaned)
        cleaned = re.sub(r"\n{2,}", "\n", cleaned)
        cleaned = re.sub(r"\*\*([^*\n]+)\*\*", r"\1", cleaned)  # QQ 里粗体会原样显示成星号
        cleaned = cls._strip_speaker_label(cleaned)
        from ..reply_rhythm import drop_repeats, drop_stage_directions, greets, unwrap_quotes

        cleaned = drop_repeats(unwrap_quotes(drop_stage_directions(cleaned)))
        cleaned = "\n".join(
            line.strip() for line in cleaned.splitlines() if line.strip()
        ).strip()
        plain = cls._plain_for_compare(cleaned)
        if (
            guard_echo
            and user_text
            and plain == cls._plain_for_compare(user_text)
            # 晚安→晚安～、爱你→爱你：照着回是正常的，不算复读
            and not _MIRRORABLE.fullmatch(plain)
            # 他说「早呀」「中午好」，她回一样的问候也是正常回应
            and not greets(user_text)
        ):
            return "嗯。"
        return cleaned if cleaned else "嗯？"

    @classmethod
    def _trim_chat_flow(cls, text: str, user_text: str = "", earlier: list[str] | tuple = ()) -> str:
        return cls._trim_chat_flow_impl(text, user_text, earlier)

    @staticmethod
    def _strip_speaker_label(text: str) -> str:
        from ..reply_rhythm import strip_speaker_label

        return strip_speaker_label(text)

    @classmethod
    def _trim_chat_flow_impl(cls, text: str, user_text: str = "", earlier: list[str] | tuple = ()) -> str:
        """Cap private-chat replies (3 sentences, as the chat rule says) without cutting commitments or key facts.

        ``earlier`` is her last few replies: a single caring order in second place stays unless
        she has been ordering him about already.
        """
        cleaned = str(text or "").strip()
        if not cleaned:
            return cleaned
        # 每行单独切句并记住在第几行，拼回去时保留换行；"？？"这样的连写标点不拆开
        parts: list[str] = []
        line_of: list[int] = []
        for number, line in enumerate(cleaned.split("\n")):
            for piece in re.split(r"(?<=[。！？!?])(?![。！？!?」”’）)])", line):
                if piece.strip():
                    parts.append(piece.strip())
                    line_of.append(number)
        if not parts:
            return cleaned

        protected = re.compile(
            r"(明天|后天|今天|今晚|明早|下周|周[一二三四五六日天]|"
            r"穿|戴|搭配|配饰|裙|裤|开衫|外套|鞋|袜子|"
            r"耳坠|耳环|项链|发夹|发型|颜色|银色|金色|银|金|"
            r"日程|安排|地点|几点|时间|约会|见面|回家|出门|"
            r"吃药|医院|生病|身体|安全|钱|付款|买|"
            r"定了|定好|我会|答应|记得|提醒|取消|推迟|改到)"
        )
        def join(pieces: list[tuple[str, int]]) -> str:
            return "".join(
                ("\n" if index and number != pieces[index - 1][1] else "") + part
                for index, (part, number) in enumerate(pieces)
            )

        # 叮嘱开头：放在第二句是一句关心（"辛苦了。先去吃点东西吧。"），第三句起或者她最近一直在指挥他时才删
        # 光一个「去/把/先/不是」不算：「去年我们还一起去过」「把伞落公司了」「先是主角死了」「不是很合我胃口」是在讲事
        nag = re.compile(
            r"^(你(?:倒是|赶紧|可别|给我|先)|先(?![是前后])|别|记得|赶紧|去(?![年过了的])|"
            r"把(?![^。！？!?]*[我了过])|要不|不是(?:说|让|叫))"
        )
        # 「对了/还有/顺便」接的新话头，第一句之后都不要
        addon = re.compile(r"^(还有|顺便|对了|另外|下次)")
        # "你倒是先去睡？" "你给我…"：在哪个位置都是训人
        harsh = re.compile(r"^你(?:倒是|给我|可别)")
        ack_words = {"行", "好", "嗯", "知道了", "行吧", "可以", "没事"}
        short_ack = re.sub(r"\s+", "", str(user_text or ""))
        from ..reply_rhythm import _bossy, accepts_offer

        if short_ack in ack_words and not accepts_offer(short_ack, earlier):
            first = parts[0]
            match = re.match(r"^(行|好|嗯|知道了|可以|没事)[，,。！!\s]+(.+)$", first)
            if match:
                # 只删以命令开头的分句；"好，再聊。""嗯，我也想你。""好，那我先去洗澡啦。"是自然的收尾
                ack_order = re.compile(
                    r"^那?(?:你(?:倒是|赶紧|可别|给我|先(?!忙)|记得|别|去(?!忙)|把|快|早点|少|多)|"
                    r"先(?!这样|睡|走|撤|忙)|别|记得|下次|赶紧|去(?!吧|忙)|把|要不|不是|"
                    r"还有|顺便|对了|另外|再(?!聊|见|说吧))"
                )
                tail = match.group(2).strip()
                if tail and protected.search(tail):
                    return first
                if not tail or any(
                    ack_order.match(clause.strip())
                    for clause in re.split(r"[，,、；;]", tail) if clause.strip()
                ):
                    return match.group(1) + "。"
                # 他只回了一个字：留第一句，后面只留约定、时间这类正事
                later = [
                    (part, number) for part, number in zip(parts[1:], line_of[1:]) if protected.search(part)
                ]
                return join([(first, line_of[0])] + later[:2])
            if len(first) <= 6:
                return first

        # 他让她帮忙看、想、教、列：答案有几点说几点，「还有」是下一点而不是新话头
        helping = bool(_ASKS_HELP.search(str(user_text or "")))
        limit = 6 if helping else 3
        # 这一条自己就有两句以上叮嘱，或者最近几条已经在指挥他了：第二句的叮嘱也删
        bossy_now = (
            sum(1 for part in parts if nag.match(part)) >= 2
            or sum(1 for reply in list(earlier or ())[-3:] if _bossy(reply)) >= 2
        )
        # 她自己的追问（"去哪家吃？""对了，你吃饭没？"）不算叮嘱；"你倒是先去睡？"这种还是
        bossy = re.compile(r"^(你(?:倒是|赶紧|给我|可别)|赶紧|别|记得)")
        kept: list[tuple[str, int]] = []
        seen: set[str] = set()
        for part, number in zip(parts, line_of):
            key = part.rstrip("。！!").strip().replace("？", "?")
            if key in seen:
                continue
            asks = part.rstrip().endswith(("？", "?", "吗", "呢")) and not bossy.match(part)
            nagging = not asks and bool(
                (addon.match(part) and not helping) or harsh.match(part)
                or (nag.match(part) and not helping and (bossy_now or len(kept) >= 2))
            )
            # "谁？""哈？"这样一两个字的反问不占名额
            told = sum(
                1 for item, _line in kept
                if len(re.findall(r"[\u4e00-\u9fff]", item)) > 2 or not item.endswith(("？", "?"))
            )
            if not kept or protected.search(part) or (told < limit and not nagging):
                kept.append((part, number))
                seen.add(key)
        return join(kept[:max(5, limit)]).strip() or cleaned

    async def _inject_group_life_state(
        self, event: AstrMessageEvent, req: ProviderRequest
    ) -> None:
        self._sanitize_group_request(req, event=event)
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
        except Exception:
            logger.debug("[模拟人生] _inject_group_life_state 出错，已忽略", exc_info=True)
            return
        now = self._now()
        plan = self.storage.get_plan(now.date().isoformat(), persona.id)
        if plan is None or not plan.has_schedule:
            return
        self._sanitize_group_request(req, plan=plan, event=event)
        text = self._group_life_context(plan, now)
        owned = self._group_owner_question_note(event, persona.id, now)
        if owned:
            text = (text + "\n" + owned) if text else owned
        if not text:
            return
        req.extra_user_content_parts.append(TextPart(text=text).mark_as_temp())
        logger.info("[模拟人生] 群聊仅注入生理心情 umo=%s", event.unified_msg_origin)

    def _group_owner_question_note(self, event: AstrMessageEvent, persona_id: str, now: datetime) -> str:
        """Her owner asks in the group whether she has something: the plain fact (no plates, no places)."""
        try:
            said = str(event.get_message_str() or "")
        except Exception:
            logger.debug("[模拟人生] 读取群消息文字失败", exc_info=True)
            return ""
        owners = group_talk.owner_ids(self.config)
        if not said or not group_talk.is_owner(event, owners):
            return ""
        notes = []
        if _ASKS_HER_CAR.search(said):
            try:
                vehicles = garage.snapshot(self.data_dir, persona_id, now=now).get("vehicles") or []
            except Exception:
                logger.debug("[模拟人生] 读取车库失败", exc_info=True)
                vehicles = []
            names = [str(item.get("name") or "车") for item in vehicles if isinstance(item, dict)]
            if names:
                notes.append(f"【你的车】你有 {len(names)} 辆车（{'、'.join(names)}）。车牌、停在哪别在群里说。")
        if _ASKS_IF_SHE_HAS.search(said):
            notes.append("（他问你有没有什么东西：上面没写到的别一口说没有，含糊带过就行。）")
        return "\n".join(notes)

    async def _camera_awareness_context(self, event: AstrMessageEvent) -> str:
        """Tell the character about recent observer-window photos on the next turn."""
        # 群聊既不该看到照片内容，也不能把事件消耗掉（调用方也会挡，这里再兜一层）
        if session_kind(str(getattr(event, "unified_msg_origin", "") or "")) != "friend":
            return ""
        try:
            message_text = str(event.get_message_str() or "").strip()
        except Exception:
            logger.debug("[模拟人生] _camera_awareness_context 出错，已忽略", exc_info=True)
            message_text = ""
        if not message_text or message_text.startswith(("/", "／")):
            return ""
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            events = camera_events.take_pending(
                self.data_dir, persona.id, now=self._now(), limit=2
            )
        except Exception:
            logger.debug("[模拟人生] _camera_awareness_context 出错，已忽略", exc_info=True)
            return ""
        if not events:
            return ""
        ages = []
        for item in events:
            try:
                ages.append(max(0, int(item.get("ago_minutes") or 0)))
            except (TypeError, ValueError):
                ages.append(0)
        newest = min(ages) if ages else 0
        if newest > 45:
            # 隔了大半个钟头以上才聊天，就别说成「刚刚」
            hours = max(1, round(newest / 60))
            lines = [f"【拍照】主人之前用观察窗相机拍过照片（约{hours}小时前），你是知情者："]
        else:
            lines = ["【刚刚拍照】主人刚刚用观察窗相机拍了照片，你是知情者："]
        for item in events:
            target = str(item.get("target") or "")
            caption = str(item.get("caption") or "").strip()
            if target == camera_photo.TARGET_CHARACTER:
                what = "拍的是你本人"
            elif target == camera_photo.TARGET_ITEM:
                name = str(item.get("item_name") or "家具")
                what = f"拍的是家里的「{name}」"
            else:
                what = "拍的是当前房间"
            lines.append(f"- {what}" + (f"：{caption}" if caption else "。"))
        lines.append(
            "你已经知道这些照片存在。主人提到照片、相机或"
            + ("之前" if newest > 45 else "刚才")
            + "拍摄时，"
            "要能自然接上；不要说自己没看见、不知道被拍，也不要主动复述这段提示。"
        )
        logger.info(
            "[模拟人生] 注入拍照感知 persona=%s 数量=%s",
            persona.id,
            len(events),
        )
        return "\n".join(lines)
