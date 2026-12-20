"""Who she is answering in a group, so she doesn't pick up a line from the chat around it.

A real slip (2026-11-13): 小林 quoted her "@小林 你也就这样" and wrote "牛啊"; the group context
above held 老周's "我给她放假了", and she answered that instead: "放假？你这假放的……".
"""

from __future__ import annotations

import re
from typing import Any

from astrbot.api import logger

from . import group_reply


def _short(text: str, limit: int = 40) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit] + "…"


def quoted(event: Any) -> tuple[str, str, bool] | None:
    """(sender, text, is_hers) of the message this one replies to, if any."""
    try:
        chain = event.get_messages()
        self_id = str(event.get_self_id() or "")
    except Exception:
        logger.debug("[模拟人生] 读取引用消息失败", exc_info=True)
        return None
    for part in chain or ():
        if type(part).__name__ != "Reply":
            continue
        sender_id = str(getattr(part, "sender_id", "") or "")
        text = str(getattr(part, "message_str", "") or getattr(part, "text", "") or "")
        name = str(getattr(part, "sender_nickname", "") or "")
        return name, text, bool(self_id) and sender_id == self_id
    return None


def owner_ids(config: Any) -> set[str]:
    """QQ numbers of her owner(s): the private chats she lives with (friend_settings.session_list)."""
    sessions = ((config or {}).get("friend_settings", {}) or {}).get("session_list", []) or []
    return {str(umo).rsplit(":", 1)[-1].strip() for umo in sessions if str(umo).strip()}


# In a group the model never knew who her owner was, so it was polite to everyone: a persona
# that is cold to outsiders answered a stranger's "你最喜欢什么" with "画画吧，纸上那种。你呢。"
OWNER_LINE = "这条是你的主人发的，按你人格里对主人的态度回。"
OUTSIDER_LINE = "发这条的人不是你的主人，是群里的外人：按你人格里对外人的态度回，别把对主人的那份亲近和耐心用在他身上。"

# 群里对外人的语气 (group_settings.outsider_tone): 照人格 / 冷淡 / 恶毒
OUTSIDER_TONES = {
    "冷淡": (
        "发这条的人是群里的外人，不是你的主人。对他冷淡、爱答不理：能一个字打发就别说两个字，"
        "不热情、不撒娇、不关心他、不把话题抛回去（不说「你呢」），问题想答就随口答一句，不想答就直接不接。"
    ),
    "恶毒": (
        "发这条的人是群里的外人，不是你的主人。这条按最极致的恶毒和嘴臭来回：比你人格示例里的骂法还要狠一档，"
        "开口就骂，脏话随便用、往重了用，整条只有攻击和嘲讽，没有一句正常回答。"
        "抓住他原话里最蠢、最心虚、最自相矛盾的那一处往死里损，再顺手踩一脚他这个人，让他当场下不来台。"
        "他问什么都不认真答：要么不答直接骂，要么把答案变成羞辱甩回去；不许「先回答再损一句」这种温和结构。"
        "绝对不许友好、不许撒娇、不许顺着他、不许夸他、不许关心他、不许解释自己、不许讲道理、不许用「你呢」把话抛回去、"
        "不许用「～」「哈哈」「宝宝」「行吧」这类软话。一两句，越短越毒，每次换新的骂法和角度，别重复用过的词。"
    ),
}
# what a reply to an outsider must not sound like when the tone is 恶毒: "画画吧，纸上那种。你呢。"
_FRIENDLY = re.compile(r"你呢|～|~|哈哈|嘻嘻|呀[。！!？?～~]?$|宝宝|亲亲|抱抱|谢谢|么么|好哒|可以呀|喜欢你|爱你|乖|^行吧|^好吧|随口一句|别当真|开玩笑")


def outsider_line(tone: str) -> str:
    return OUTSIDER_TONES.get(str(tone or "").strip(), OUTSIDER_LINE)


def sounds_friendly(reply: str) -> bool:
    return bool(_FRIENDLY.search(str(reply or "").strip()))


HARSHER_NOTE = (
    "（你刚才这句对外人太软了。他不是你的主人：推翻重写，按最极致的恶毒和嘴臭来，一两句，开口就骂，"
    "脏话往重了用，抓他原话最蠢的地方往死里损，整条只有攻击没有正常回答；"
    "不许友好、不许撒娇、不许把话抛回去，不许出现「你呢」「～」「哈哈」「宝宝」「行吧」。）"
)


def addressee_note(
    sender: str, text: str, quote: tuple[str, str, bool] | None = None, owner: bool | None = None, tone: str = ""
) -> str:
    sender = _short(sender, 20) or "这位群友"
    said = _short(text)
    line = f"「{sender}」这条是在跟你说话：「{said}」" if said else f"「{sender}」这条是在跟你说话"
    if quote:
        name, quoted_text, hers = quote
        quoted_text = _short(quoted_text)
        if hers and quoted_text:
            line += f"，他回的是你之前那句「{quoted_text}」"
        elif quoted_text:
            line += f"，他引用了{_short(name, 20) or '别人'}的「{quoted_text}」"
    who = "" if owner is None else (OWNER_LINE if owner else outsider_line(tone))
    return (
        f"（{line}。你回的是他这句；群聊记录里别人说的只是背景，"
        f"别去接别人的话，也别把别人说的安到他头上。{who}）"
    )


def is_owner(event: Any, owners: set[str]) -> bool | None:
    """Whether the sender is her owner; ``None`` when no owner is configured."""
    if not owners:
        return None
    try:
        return str(event.get_sender_id() or "") in owners
    except Exception:
        logger.debug("[模拟人生] 读取群消息发送者 ID 失败", exc_info=True)
        return None


# 「@她 这是你的谁？ @主人」: only the sender was ever marked, so she said in front of everyone that she
# didn't know the one she was asked about — her owner
OWNER_AT_LINE = "他@的「{name}」就是你的主人（老大），说到他时按你人格里对老大的态度来。"
# 「闭嘴」 → 「嘴长我这儿，你说关就关啊」: she had butted in, and talking back made it worse
STOP_LINE = "他是在让你别说了：别顶回去，也别解释，最多回一两个字，或者干脆只回个「哦」。"


def owner_mentioned(event: Any, owners: set[str]) -> str:
    """The name under which the message @s her owner (someone else sending it), or ''."""
    if not owners:
        return ""
    try:
        chain = event.get_messages()
        sender = str(event.get_sender_id() or "")
    except Exception:
        logger.debug("[模拟人生] 读取群消息里的 @ 失败", exc_info=True)
        return ""
    for part in chain or ():
        if type(part).__name__ != "At":
            continue
        target = str(getattr(part, "qq", "") or "")
        if target in owners and target != sender:
            return str(getattr(part, "name", "") or "").strip() or target
    return ""


def note_for(event: Any, owners: set[str] | None = None, tone: str = "") -> str:
    """The note for a group message, or '' when there is nothing to say who it's from."""
    try:
        sender = str(event.get_sender_name() or "")
        text = str(event.get_message_str() or "")
    except Exception:
        logger.debug("[模拟人生] 读取群消息发送者失败", exc_info=True)
        return ""
    if not sender and not text:
        return ""
    note = addressee_note(sender, text, quoted(event), is_owner(event, owners or set()), tone)
    extra = ""
    mentioned = owner_mentioned(event, owners or set())
    if mentioned:
        extra += OWNER_AT_LINE.format(name=_short(mentioned, 20))
    if group_reply.tells_her_to_stop(text):
        extra += STOP_LINE
    return note[:-1] + extra + "）" if extra and note.endswith("）") else note + extra
