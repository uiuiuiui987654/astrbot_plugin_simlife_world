"""Notices when her chat replies have fallen into one shape, and asks for a different one.

Real people don't answer every message the same way. Looking only at her last few
replies, this spots habits a model slips into over a long chat: always two paragraphs,
always opening by throwing his word back as a question ("早睡？…", "生气？…"), always
ending on a jab or a question. The note is empty when nothing repeats, so most turns
get no extra prompt at all.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

WINDOW = 4
TIC_WINDOW = 6  # a tic with a new noun each time can be spread over more replies
ACKS = frozenset("行 好 嗯 嗯嗯 哦 噢 好的 知道了 ok OK 收到 行吧 好吧 没啥 没事 哈哈 哈哈哈".split())
GOODNIGHT = re.compile(r"晚安|先睡了|睡了啊|我睡了|去睡了|困了.{0,3}睡")
# "中午吃什么好呢" — he wants her pick; a real model with her persona answered "想吃啥？"
_ASKS_TO_CHOOSE = re.compile(r"(?:吃|喝|穿|看|买|选|点|玩|听|去)点?(?:什么|啥|哪个|哪家|哪儿|哪里)(?:好|比较好|合适)")
# "在干嘛" / "你今天穿的什么" — a question about her; the same model answered "先把自己收拾好再来打扰我"
_ASKS_ABOUT_HER = re.compile(
    r"(?:在|又在)(?:干嘛|干啥|干什么|做什么|做啥|忙什么|忙啥)|干嘛呢|干啥呢|"
    r"你(?:在哪|人呢|吃了(?:吗|没|什么|啥)|睡了(?:吗|没)|(?:今天|现在|刚才|昨天|早上|中午|晚上).{0,5}(?:什么|啥|怎么样|咋样|吗))"
)
_ASKS_OUTFIT = re.compile(r"(?:你|今天|现在|这会儿).{0,6}穿(?:的|了)?(?:什么|啥|哪件|哪套|啥样|什么样)|穿搭是|穿的(?:是)?(?:什么|啥)")


def asks_outfit(text: str) -> bool:
    return bool(_ASKS_OUTFIT.search(str(text or "")))


_PARAGRAPHS = re.compile(r"\n\s*\n")
_ECHO_OPENER = re.compile(r"^([^，。,.!！?？\s]{1,8})[?？]")
_ENDS_ASKING = ("？", "?", "吗", "呢", "吧", "没")

ONE_LINE = ("这次只回一句，别分两段。", "这次几个字就够，像随手回的。", "这次一句话说完，后面不用再补一句。")


def text_of(content: Any) -> str:
    return _text_of(content)


NOT_SPEAKERS = ("注意", "提醒", "备注", "答案", "结论", "重点", "PS", "ps")
META = re.compile(
    r"以下是|如下[:：]|设计的回复|的回复[:：]|回应会根据|根据(?:她|角色|人设)的?(?:性格|设定)|作为(?:一个)?(?:AI|人工智能|语言模型|助手)|"
    r"角色扮演|扮演(?:月月|角色|她)|人设|系统提示|（?旁白）?[:：]|"
    # her raw status read out: "可打扰度是 blocked", "日程上写着是厨房那段"
    r"打扰度|日程(?:上|表上?|里)(?:写|排|标)|\b(?:blocked|availability)\b"
)


def drop_meta(text: str) -> str:
    """Remove sentences where the model talks *about* playing her instead of being her.

    A real reply from a local model: "「月月」的回应会根据她对主人和外来者的不同态度来调整。
    以下是根据她性格特点设计的回复：…". Returns ``""`` when nothing in character is left.
    """
    parts = re.split(r"(?<=[。！？!?\n])", str(text or ""))
    kept = []
    for part in parts:
        if not part.strip():
            continue
        if not META.search(part):
            kept.append(part)
            continue
        # "以下是…设计的回复：面试而已，你慌什么。" — what follows the colon is what she says
        tail = re.split(r"[:：]", part)[-1].strip()
        if tail and tail != part.strip() and not META.search(tail):
            kept.append(tail)
    return "".join(kept).strip()


# "嗯……行，睡吧。（迷迷糊糊把手机往枕头边一塞）" — a stage direction standing between or after
# sentences; QQ shows it as if she typed it. A clarifying aside inside a sentence stays.
_STAGE = re.compile(r"(^|(?<=[。！？!?…~～\n]))\s*[（(]([^（）()\d\nA-Za-z]{1,40})[）)]\s*(?=$|[\n]|[^，,、])")


def drop_stage_directions(text: str) -> str:
    """Remove bracketed actions written between sentences; keeps the text when nothing else is left."""
    raw = str(text or "")
    cleaned = _STAGE.sub(lambda match: match.group(1), raw).strip()
    return cleaned if cleaned else raw

def strip_speaker_label(text: str) -> str:
    """Drop a speaker label the model wrote in front of her words ("月月：早安…", again mid-reply).

    Models pick the "名字: 内容" shape up from the chat history; QQ would show it verbatim.
    """
    found = re.match(r"^\s*([\u4e00-\u9fffA-Za-z]{1,6})[：:]\s*", str(text or ""))
    if not found or found.group(1) in NOT_SPEAKERS:
        return text
    label = re.escape(found.group(1))
    stripped = re.sub(rf"(^|(?<=[。！？!?～~…\s，,]))\s*{label}[：:]\s*", "", text)
    return stripped.strip() or text


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(
            str(part.get("text", "")) for part in content if isinstance(part, dict) and part.get("type") == "text"
        )
    return ""


def recent_replies(contexts: list[dict] | None, limit: int = TIC_WINDOW) -> list[str]:
    """Her last few chat replies, oldest first (tool calls and empty turns skipped)."""
    replies = [
        text_of(item.get("content")).strip()
        for item in contexts or []
        if isinstance(item, dict) and item.get("role") == "assistant"
    ]
    return [reply for reply in replies if reply][-limit:]


def _paragraphs(reply: str) -> int:
    return len([part for part in _PARAGRAPHS.split(reply.strip()) if part.strip()])


def _echo_opener(reply: str) -> str:
    found = _ECHO_OPENER.match(reply.strip())
    return found.group(1) if found else ""


def _ends_asking(reply: str) -> bool:
    return reply.strip().rstrip("～~。.… ").endswith(_ENDS_ASKING)


_BOSSY = re.compile(r"(?:^|[，,。！!？?\s])(?:别|赶紧|快去|快点|快起|快睡|快吃|快喝|你先|你给我|给我去|记得|必须)")


def _bossy(reply: str) -> bool:
    """Two or more orders in one reply ("别装弱，…赶紧穿好衣服")."""
    return len(_BOSSY.findall(str(reply or ""))) >= 2


_CJK_RUN = re.compile(r"[\u4e00-\u9fff]+")


def _runs(text: str) -> str:
    """The Chinese text of ``text``, with a separator wherever punctuation broke it."""
    return "|".join(_CJK_RUN.findall(str(text or "")))


def _shared(piece: str, runs: list[str]) -> int:
    return sum(1 for other in runs if piece in other)


def _is_tic(piece: str, runs: list[str]) -> bool:
    """Five characters in two replies, or four in three ("别把我当" + a different noun each time)."""
    count = _shared(piece, runs)
    return (len(piece) >= 5 and count >= 2) or (len(piece) >= 4 and count >= 3)


def repeated_phrase(replies: list[str], length: int = 5) -> str:
    """A phrase she keeps using across recent replies (her verbal tic), or ``""``."""
    recent = [reply for reply in replies[-TIC_WINDOW:] if reply.strip()]
    if len(recent) < 2:
        return ""
    runs = [_runs(reply) for reply in recent]
    best = ""
    shortest = min(length, 4)
    for text in runs:
        for start in range(len(text) - shortest + 1):
            piece = text[start:start + shortest]
            if "|" in piece or piece in best:
                continue
            end = start + shortest
            while end < len(text) and text[end] != "|" and _shared(text[start:end + 1], runs) >= 2:
                end += 1
            found = text[start:end]
            if len(found) < length and not _is_tic(found, runs):
                found = piece if _is_tic(piece, runs) else ""
            if found and _is_tic(found, runs) and len(found) > len(best):
                best = found
    return best


def rhythm_note(replies: list[str], user_text: str = "", seed: str = "") -> str:
    return _rhythm_note(replies, user_text, seed)


def drop_tic(reply: str, replies: list[str], length: int = 5, *, bare_ok: bool = False, keep_first: bool = False) -> str:
    """Remove the clause of ``reply`` that repeats a phrase she already used in two earlier replies.

    The note asks the model not to; this catches the times it does anyway. A reply that
    would end up empty is left as it is.
    """
    earlier = [text for text in replies[-TIC_WINDOW:] if text.strip()]
    runs = [_runs(text) for text in earlier]
    clauses = re.split(r"(?<=[，,。！？!?；;\n])", str(reply or ""))
    kept = []
    for index, clause in enumerate(clauses):
        plain = "".join(_CJK_RUN.findall(clause))
        if keep_first and index == 0:
            # he asked something and this is the answer: "想吃点海鲜饭" two days after "想吃点海鲜汤"
            # is not a tic (a real run cut it and sent only "别再拖沓。")
            kept.append(clause)
            continue
        # this reply counts as one more use of the phrase
        tic = any(
            _is_tic(plain[start:start + size], runs + [plain])
            for size in (4, length)
            for start in range(max(0, len(plain) - size + 1))
        ) if len(earlier) >= 1 else False
        if not tic:
            kept.append(clause)
    if len(kept) == len(clauses):
        return reply
    result = "".join(kept).strip().strip("，,；;").strip()
    # cutting the tic must leave something said, not just "早安，老大"
    left = len("".join(_CJK_RUN.findall(_ADDRESS.sub("", result))))
    # ...unless he said good night: "晚安，老大" is the whole answer then (a real run repeated
    # "别把自己累成熬夜机器" from three hours earlier after it)
    if bare_ok and result:
        return result if result[-1] in "。！!～~…" else result + "。"
    return result if left >= 3 else reply


_ECHO = re.compile(r"^((?:[^，。,.!！?？\s]{1,3}[，,]\s*)?)([^，。,.!！?？\s]{1,6})[?？]+\s*")
_ADDRESS = re.compile(r"老大|主人|亲爱的|宝贝|早安|晚安|早上好|你好")
_FIRST_QUESTION = re.compile(r"^([^？?。！!\n]{1,12})[？?]+\s*")
_FIRST_CLAUSE = re.compile(r"^([^，,。！!？?\n]{3,12})[，,]\s*")
_PARTICLES = "啊呀啦哦噢呢嘛吧哈嗯"
_SHORT_ECHO = re.compile(r"^([\u4e00-\u9fff]{2,4}?)[呀啊哦嘛啦]+[，,！!]\s*")
_THIRD_PERSON = re.compile(r"^他(?:发|说|要|又|刚)[^，。！？,.!?]{0,12}[，,。！？!?]\s*")


def tidy_opening(reply: str, user_text: str) -> str:
    """Drop openings that read his words back, one after another ("面试结束啊，感觉还行？…")."""
    text = str(reply or "").strip()
    for _ in range(4):
        tidied = _tidy_opening_once(text, user_text)
        if tidied == text:
            break
        text = tidied
    return text


def _tidy_opening_once(reply: str, user_text: str) -> str:
    """Drop an opening that throws his words back ("困？…") or talks about him in the third person.

    Both kept coming back despite the notes ("面试？", "好困？", "他发晚安，…").
    """
    text = str(reply or "").strip()
    found = _THIRD_PERSON.match(text)
    if found and len(text) > found.end() + 1:
        text = text[found.end():]
    found = _ECHO.match(text)
    said = str(user_text or "")
    if found:
        words = found.group(2).strip("啊呀吗呢")
        if words and words[:2] in said and len(text) > found.end() + 1:
            # keep a leading "老大，" — it's how she talks to him
            text = found.group(1) + text[found.end():]
            return text
    found = _FIRST_QUESTION.match(text)
    if found and len(text) > found.end() + 1:
        # "起床了，老大？…" — his words with a form of address and a question mark
        core = "".join(_CJK_RUN.findall(_ADDRESS.sub("", found.group(1))))
        if 2 <= len(core) <= 6 and core[:2] in said:
            text = text[found.end():]
            return text
    # "到公司了啊，今天都忙什么呢？" — his own sentence read back to him before the reply starts
    # "下午好困" → "好困呀，先补个睡": two of his characters and a sigh read back
    found = _SHORT_ECHO.match(text)
    if found and len("".join(_CJK_RUN.findall(text[found.end():]))) >= 4 and found.group(1) in said:
        return text[found.end():]
    # clause after clause: "今天好累，加班到现在，别把自己逼得太彻底。" read both of his clauses back
    his = "".join(_CJK_RUN.findall(said)).rstrip(_PARTICLES)
    for _ in range(3):
        found = _FIRST_CLAUSE.match(text)
        if not found or len("".join(_CJK_RUN.findall(text[found.end():]))) < 2:
            break
        core = "".join(_CJK_RUN.findall(_ADDRESS.sub("", found.group(1)))).rstrip(_PARTICLES)
        his_clauses = {part.rstrip(_PARTICLES) for part in _CJK_RUN.findall(said)}  # "起床了" of "起床了，今天好冷"
        if not (len(core) >= 3 and (core == his or core in his_clauses or (len(core) >= 4 and core in his))):
            break
        text = text[found.end():]
    return text


# He points out that what she said doesn't add up. Real chat: she said a drawing on her pen
# display had to "等它干透"; he asked "你不是用数位屏吗 怎么要等干", "？电子绘画呢" and she
# defended it with made-up reasons twice ("数位屏上也得晾啊", "谁告诉你像素就干得快").
_CALLED_OUT = re.compile(
    r"你不是.{1,14}[吗嘛么]|不是说.{1,12}[吗嘛么]|刚才不是|前面不是|你自己(?:问|说)|怎么会|怎么可能|哪有|不对吧|"
    r"说胡话|睡蒙了|睡糊涂|前后矛盾|自相矛盾|你记错|搞错了|^[？?]{1,3}$"
)


def _called_out_note(said: str) -> str:
    if not _CALLED_OUT.search(said):
        return ""
    return (
        "对方在指出你刚才的话说不通或说错了。先想想他说得对不对：对的话就自然认了、改口"
        "（嘴硬可以，比如「行行行，是我说岔了」），别编更离谱的理由硬圆，也别反过来说他找茬；"
        "他误会了才解释清楚。"
    )


def _question_note(said: str) -> str:
    called_out = _called_out_note(said)
    if called_out:
        return called_out
    if _ASKS_OUTFIT.search(said):
        # a real run: "你今天穿的什么" → "白紫系女仆装，耳鳍尾巴都在。", the persona's signature look
        return (
            "对方在问你此刻穿的衣服：照给你的「当前实际服装」/今日穿搭说一两样具体单品（颜色+款式），"
            "别答人设里的经典造型或固定形象，也别列整套清单。"
        )
    if _ASKS_TO_CHOOSE.search(said):
        return (
            "对方拿不定主意，想听你的：直接给一个具体的答案（说出你会选的那一样，可以带半句理由），"
            "别把问题原样问回去，也别只说「随便」「都行」。"
        )
    if _ASKS_ABOUT_HER.search(said):
        return (
            "对方在问你自己的事：先照实回答问题本身（按给你的真实状态和今天发生的事，一句话就够），"
            "再说别的；别反问回去，也别岔开话题。"
        )
    return ""


def question_note(user_text: str) -> str:
    """The note for a direct question alone (group chats get this and nothing about rhythm)."""
    said = str(user_text or "").strip().rstrip("。.!！~～")
    if GOODNIGHT.search(said) or said in ACKS:
        return ""
    asked = _question_note(said) or _feeling_note(said)
    return "【这一条怎么回】" + asked if asked else ""


def _feeling_note(said: str) -> str:
    """In a group: someone says how they feel. A real reply to "今天好累，加班到现在" ended "我也忙着画稿呢"."""
    from . import owner_mood

    found = owner_mood.detect(said)
    if not found or found[0] == "clear":
        return ""
    label, _words, _ttl, reply, _care = owner_mood.KINDS[found[0]]
    return f"对方说「{found[1]}」，看起来{label}：{reply}。这条只回应对方，别顺带讲你自己在忙什么、你也怎样。"


_NIGHT_WORDS = re.compile(r"晚安|好梦|早点睡|睡吧|去睡|安心睡|睡个好觉")


# Real replies that end on her own work, unasked: "试试那家新开的麻辣烫，味道不错。最近在画海报呢。",
# "别担心……。我正画一幅新稿呢。" The activity is in her context; she keeps announcing it.
_STATUS_TAIL = re.compile(
    r"^(?:我)?(?:也)?(?:最近|这会儿|现在|刚刚?|正|还|一直)?(?:在|正在)?"
    r"(?:画|忙着|赶|勾|弄|写|做|整理|研究)[^，,]{0,12}(?:呢|中|着呢)?[。！!~～]*$"
)


def drop_status_tail(reply: str, user_text: str) -> str:
    """Remove a last sentence that only announces what she is doing, when he didn't ask about her."""
    text = str(reply or "").strip()
    said = str(user_text or "")
    if _ASKS_ABOUT_HER.search(said) or _called_out_note(said):
        return text
    sentences = [part for part in re.split(r"(?<=[。！？!?~～])", text) if part.strip()]
    if len(sentences) < 2 or not _STATUS_TAIL.match(sentences[-1].strip()):
        return text
    rest = "".join(sentences[:-1]).strip()
    return rest if len("".join(_CJK_RUN.findall(rest))) >= 4 else text


def settle_good_night(reply: str, user_text: str) -> str:
    """He said good night: drop the questions she tacked on.

    A real model answered "晚安" with "晚安，今天的画稿完成了吗？祝你有个好梦。" — a question he
    would have to stay up to answer. The good-night words in front of the question are kept.
    """
    text = str(reply or "")
    if not GOODNIGHT.search(str(user_text or "")) or not re.search(r"[？?]", text):
        return text
    kept = []
    for sentence in re.split(r"(?<=[。！？!?～~\n])", text):
        if not sentence.strip():
            continue
        if not sentence.rstrip().endswith(("？", "?")):
            kept.append(sentence)
            continue
        lead = []
        for clause in re.split(r"(?<=[，,])", sentence):
            if not _NIGHT_WORDS.search(clause) or clause.rstrip().endswith(("？", "?")):
                break
            lead.append(clause)
        kept.append("".join(lead))
    result = "".join(kept).strip()
    if not result:
        return text
    return result if result[-1] not in "，," else result[:-1] + "。"


def _rhythm_note(replies: list[str], user_text: str = "", seed: str = "") -> str:
    """One short instruction about this reply's shape; ``""`` when her replies already vary."""
    notes = []
    said = str(user_text or "").strip().rstrip("。.!！~～")
    if GOODNIGHT.search(said):
        notes.append("对方要去睡了：回一两句晚安类的话就好，可以带点情绪，但不要叮嘱、不要派任务、不要开新话题。")
    elif said in ACKS:
        notes.append("对方只是随口应了一声：回几个字或者一句短话就收住，别起新话头，也别叮嘱。")
    else:
        asked = _question_note(said)
        if asked:
            notes.append(asked)
    recent = [reply for reply in replies[-WINDOW:] if reply.strip()]
    if len(recent) >= 3:
        if not notes and sum(1 for reply in recent if _paragraphs(reply) >= 2) >= 3:
            pick = int(hashlib.md5(f"{seed}{len(recent)}{recent[-1]}".encode()).hexdigest(), 16)
            notes.append(ONE_LINE[pick % len(ONE_LINE)])
        echoes = [word for word in (_echo_opener(reply) for reply in recent) if word]
        if len(echoes) >= 2:
            sample = "」「".join(f"{word}？" for word in echoes[-2:])
            notes.append(f"最近几条都先拿对方的话反问开头（「{sample}」），这次直接说你的反应，别这样开头。")
        if sum(1 for reply in recent if _ends_asking(reply)) >= 3:
            notes.append("最近几条都用反问或叮嘱收尾，这次说完就停。")
        if sum(1 for reply in recent if _bossy(reply)) >= 3:
            notes.append("最近几条都在指挥对方（「别……」「赶紧……」），像在训人。这次先接住对方说的事或情绪，嘴硬可以，但别命令对方做什么。")
    tic = repeated_phrase(recent)
    if tic:
        notes.append(f"「{tic}」最近已经说过好几次了，像口头禅，这次别再用，也别换个说法再说一遍。")
    if not notes:
        return ""
    return "【这一条的说话节奏】" + "".join(notes)
