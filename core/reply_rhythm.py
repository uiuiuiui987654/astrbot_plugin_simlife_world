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

from . import her_name

WINDOW = 4
TIC_WINDOW = 6  # a tic with a new noun each time can be spread over more replies
SHORT_MESSAGE = 8  # Chinese characters in what he wrote
LONG_REPLY = 15  # ...and in each of her last three replies, for the "keep it as short as his" note
ACKS = frozenset("行 好 嗯 嗯嗯 哦 噢 好的 知道了 ok OK 收到 行吧 好吧 没啥 没事 哈哈 哈哈哈".split())
_GOODNIGHT = re.compile(r"晚安|先睡了|睡了啊|我睡了|去睡了|困了.{0,3}睡")
# "我睡了一下午，现在才醒" / "昨晚我先睡了，没看到你消息" / "他早就去睡了" — sleep already over,
# not him going to bed now
_SLEPT_BEFORE = re.compile(
    r"昨[晚天夜]|刚醒|才醒|睡醒|早就|没看[到见]|"
    r"睡了(?:一|好|半|整|几|两|十|[0-9]|很|太|个|觉|这么|那么|下午|上午|中午)"
)


class _GoodNight:
    """``GOODNIGHT.search(text)``: he is going to sleep now (晚安 always counts)."""

    pattern = _GOODNIGHT.pattern

    def search(self, text):
        raw = str(text or "")
        found = re.search(r"晚安", raw)
        if found:
            return found
        if _SLEPT_BEFORE.search(raw):
            return None
        return _GOODNIGHT.search(raw)


GOODNIGHT = _GoodNight()


def says_good_night(text: str) -> bool:
    return bool(GOODNIGHT.search(text))
# "中午吃什么好呢" — he wants her pick; a real model with her persona answered "想吃啥？"
_ASKS_TO_CHOOSE = re.compile(r"(?:吃|喝|穿|看|买|选|点|玩|听|去)点?(?:什么|啥|哪个|哪家|哪儿|哪里)(?:好|比较好|合适)")
# "在干嘛" / "你今天穿的什么" — a question about her; the same model answered "先把自己收拾好再来打扰我"
_ASKS_DOING = re.compile(r"(?:在|又在)(?:干嘛|干啥|干什么|做什么|做啥|忙什么|忙啥)|干嘛呢|干啥呢")
# 「猜猜我在干嘛」「他在干嘛啊」「我在做什么好吃的你知道吗」：问的不是她
_OTHER_SUBJECT = re.compile(
    r"(?:我|他|她|它|咱|猫|狗)们?(?:现在|这会儿|刚才|刚刚|都|也|还|正|又)?$"
)
_GUESS_ME = re.compile(r"^\s*你?猜猜?")


def asks_her_doing(text: str) -> bool:
    """He asks what *she* is doing ("在干嘛", "你现在在干啥呢"), not "猜猜我在干嘛" or "他在干嘛"."""
    raw = str(text or "")
    if _GUESS_ME.match(raw):
        return False
    return any(not _OTHER_SUBJECT.search(raw[max(0, found.start() - 6):found.start()]) for found in _ASKS_DOING.finditer(raw))


_ASKS_ABOUT_HER = re.compile(
    r"你(?:在哪|人呢|吃了(?:吗|没|什么|啥)|睡了(?:吗|没)|(?:今天|现在|刚才|昨天|早上|中午|晚上)(?!说的?(?:什么|啥)|.{0,3}知道错).{0,5}(?:什么|啥|怎么样|咋样|吗))"
)
_ASKS_OUTFIT = re.compile(r"(?:你|今天|现在|这会儿).{0,6}穿(?:的|了)?(?:什么|啥|哪件|哪套|啥样|什么样)|穿搭是|穿的(?:是)?(?:什么|啥)")


def asks_about_her(text: str) -> bool:
    """A question about her: what she is doing, where she is, whether she ate…"""
    return asks_her_doing(text) or bool(_ASKS_ABOUT_HER.search(str(text or "")))


def asks_outfit(text: str) -> bool:
    return bool(_ASKS_OUTFIT.search(str(text or "")))


# her sentences stand on lines of their own now (typing_style); older replies used a blank line
_PARAGRAPHS = re.compile(r"\n\s*")
# typed the way people chat, a space between two Chinese words ends a clause too:
# "那可巧了 我这细纹也不知道什么时候磕的" (typing_style turns 「嗯，」 into 「嗯 」 and the model copies it)
_SPACE_BREAK = r"(?<=[\u4e00-\u9fff] )(?=[\u4e00-\u9fff])|(?<=[\u4e00-\u9fff]\u3000)(?=[\u4e00-\u9fff])"
# a sentence ends at its mark or, typed the way people chat, at the end of its line (or at a space)
_SENTENCE_END = re.compile(rf"(?<=[。！？!?~～\n])|{_SPACE_BREAK}")
_CLAUSE_END = re.compile(rf"(?<=[，,。！？!?；;~～\n])|{_SPACE_BREAK}")


def split_clauses(text: str) -> list[str]:
    """Clauses of ``text`` (joined back they give the text): at punctuation, line ends and spaces between words."""
    return _CLAUSE_END.split(str(text or ""))
_ECHO_OPENER = re.compile(r"^([^，。,.!！?？\s]{1,8})[?？]")
_ENDS_ASKING = ("？", "?", "吗", "呢", "吧", "没")

ONE_LINE = ("这次只回一句，别分两段。", "这次几个字就够，像随手回的。", "这次一句话说完，后面不用再补一句。")


def text_of(content: Any) -> str:
    return _text_of(content)


NOT_SPEAKERS = frozenset(
    "注意 提醒 备注 答案 结论 重点 ps 提示 错误 名称 姓名 时间 日期 地点 地址 网址 链接 "
    "邮箱 电话 余额 金额 价格 数量 状态 早餐 午餐 晚餐 早饭 午饭 中饭 晚饭 夜宵 宵夜 加餐 下午茶 url email time date name utc gmt".split()
)
# Colons in addresses and local paths are syntax, not speaker separators.
# Mask these spans before checking meta prose so a URL such as /availability
# or ?state=blocked cannot trigger removal of an otherwise ordinary reply.
_LITERAL = re.compile(
    r"(?:[A-Za-z][A-Za-z0-9+.-]*://|(?:mailto|tel|data|urn):|[A-Za-z]:[\\/])"
    r"[^\s<>\"'“”‘’，。！？；（）()\[\]{}]+",
    re.I,
)
META = re.compile(
    r"以下是|如下[:：]|设计的回复|的回复[:：]|回应会根据|根据(?:她|角色|人设)的?(?:性格|设定)|作为(?:一个)?(?:AI|人工智能|语言模型|助手)|"
    # bare 人设 / 角色扮演 is something she can say in character ("什么人设不人设的"); only the
    # narration about playing her counts
    r"扮演(?:月月|角色|她)|(?:她|角色|月月)的人设|(?:按|按照|符合|依据)(?:她的|角色的?)?人设|"
    r"人设(?:中|里)(?:写|设定|提到)|(?:进行|继续|这段|本次)角色扮演|角色扮演(?:中|里|的(?:设定|规则))|"
    r"系统提示|（?旁白）?[:：]|分析(?:一下)?(?:月月|她对|角色)|(?:月月|角色)的(?:回应|回复|反应)|"
    # her raw status read out: "可打扰度是 blocked", "日程上写着是厨房那段"
    r"打扰度|日程(?:上|表上?|里)(?:写|排|标)|\b(?:blocked|availability)\b"
)


def drop_meta(text: str) -> str:
    """Remove sentences where the model talks *about* playing her instead of being her.

    A real reply from a local model: "「月月」的回应会根据她对主人和外来者的不同态度来调整。
    以下是根据她性格特点设计的回复：…". Returns ``""`` when nothing in character is left.
    """
    raw = str(text or "")
    if not META.search(_LITERAL.sub("", raw)):
        # nothing to cut: the line breaks between her sentences stay too
        return raw.strip()
    prefix = "\x00LITERAL"
    while prefix in raw:
        prefix += "_"
    literals = {}

    def mask(match):
        token = f"{prefix}{len(literals)}\x00"
        literals[token] = match.group(0)
        return token

    protected = _LITERAL.sub(mask, raw)
    parts = re.split(r"(?<=[。！？!?\n])", protected)
    kept = []
    for part in parts:
        if not part.strip():
            if kept and "\n" in part:
                kept.append(part)
            continue
        if not META.search(part):
            kept.append(part)
            continue
        # "以下是…设计的回复：面试而已，你慌什么。" — what follows the colon is what she says
        tail = re.split(r"[:：]", part)[-1].strip()
        if tail and tail != part.strip() and not META.search(tail):
            kept.append(tail)
    result = "".join(kept).strip()
    for token, literal in literals.items():
        result = result.replace(token, literal)
    return result


# "嗯……行，睡吧。（迷迷糊糊把手机往枕头边一塞）" — a stage direction standing between or after
# sentences; QQ shows it as if she typed it. A clarifying aside inside a sentence stays.
_STAGE = re.compile(r"(^|(?<=[。！？!?…~～\n]))\s*[（(]([^（）()\d\nA-Za-z]{1,40})[）)]\s*(?=$|[\n]|[^，,、])")


def drop_stage_directions(text: str) -> str:
    """Remove bracketed actions written between sentences; keeps the text when nothing else is left."""
    raw = str(text or "")
    cleaned = _STAGE.sub(lambda match: match.group(1), raw).strip()
    return cleaned if cleaned else raw


# "三个字：不可能。" / "说实话：…" / "链接我看了：…" — a lead-in, not a name
_NOT_NAME_CHARS = re.compile(r"[我你他她的了是说讲个字话事看这那吗呢吧啊就觉得点实么怎什]")
_COUNT_PHRASE = re.compile(r"^[一二三四五六七八九十两几]个?(?:字|句话?)$")


_LABEL = re.compile(r"(?:^|(?<=[。！？!?～~…\s]))([\u4e00-\u9fffA-Za-z]{1,6})[：:]")


def strip_speaker_label(text: str, names=()) -> str:
    """Drop a speaker label the model wrote in front of her words ("月月：早安…", again mid-reply).

    Models pick the "名字: 内容" shape up from the chat history; QQ would show it verbatim.
    ``names`` (her name and aliases) make the check exact; without them an ordinary lead-in
    such as "说实话：" is told apart from a name by its wording. A one-character label ("你：",
    as in the chat recap) and her configured name ("了了：") are always speakers.
    """
    raw = str(text or "")
    if _LITERAL.match(raw.lstrip()):
        return text
    found = re.match(r"^\s*([\u4e00-\u9fffA-Za-z]{1,6})[：:]\s*", raw)
    if not found or found.group(1).casefold() in NOT_SPEAKERS:
        return text
    word = found.group(1)
    known = {str(name).strip().casefold() for name in names or () if str(name or "").strip()}
    if known:
        if word.casefold() not in known:
            return text
    elif (
        len(word) > 1 and (_NOT_NAME_CHARS.search(word) or _COUNT_PHRASE.match(word))
        and word != her_name.get()
    ):
        return text
    elif len(word) > 1 and word != her_name.get() and len(set(_LABEL.findall(raw))) >= 2:
        return text  # "红色：显白。蓝色：耐脏。" is a list, not a chat transcript
    label = re.escape(word)
    # [ \t]* rather than \s*: the newline between two labelled lines stays
    stripped = re.sub(rf"(^|(?<=[。！？!?～~…\s，,]))[ \t]*{label}[：:][ \t]*", "", text)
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
        and not item.get("tool_calls")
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


# "倒是你，一大早就惦记着问我这个。" / "你倒像专门掐着点来盯我。" / "说得像我在轮班等你点名。" — the same
# swing back at him closed most replies in a real chat, whatever he had said.
_TURNABOUT = re.compile(r"倒是你|你倒(?:是|像)|你那句|说得像|你这(?:是|话)|你还(?:真|挺)|怕是只|专门掐着点")


def _turns_on_him(reply: str) -> bool:
    return bool(_TURNABOUT.search(str(reply or "")))


def drop_turnabout(reply: str, earlier: list[str]) -> str:
    """Cut a closing jab back at him when her last few replies already ended that way."""
    recent = [text for text in earlier[-3:] if text.strip()]
    if sum(1 for text in recent if _turns_on_him(text)) < 2:
        return reply
    sentences = [part for part in _SENTENCE_END.split(str(reply or "").strip()) if part.strip()]
    if len(sentences) < 2 or not _turns_on_him(sentences[-1]):
        return reply
    rest = "".join(sentences[:-1]).strip()
    return rest if len("".join(_CJK_RUN.findall(rest))) >= 3 else reply


# "别让自己熬成烤鸡腿" / "别把自己煮成烤鸡腿" / "别让自己变成灰姑娘": one joke with a new noun each
# time, which the repeated-phrase check can't see.
_SELF_AS = re.compile(r"别(?:让|把)自己(?:变成|熬成|煮成|当成|憋成|累成|搞成|熬得像|折腾成)")


def drop_self_as(reply: str, earlier: list[str]) -> str:
    """Cut the clause with that joke when two of her last three replies already made it."""
    recent = [text for text in earlier[-3:] if text.strip()]
    if sum(1 for text in recent if _SELF_AS.search(text)) < 2:
        return reply
    clauses = split_clauses(reply)
    kept = [part for part in clauses if part.strip() and not _SELF_AS.search(part)]
    rest = "".join(kept).strip().rstrip("，,")
    if len(kept) == len([part for part in clauses if part.strip()]) or len("".join(_CJK_RUN.findall(rest))) < 3:
        return reply
    return rest if rest[-1] in "。！？!?~～" else rest + "。"


# "一般就一般，…" / "烧就烧了，…" / "想起就想起，…": his word doubled back as her opening. Once is
# how people talk; in a real fortnight one reply in ten opened that way.
_CONCESSION = re.compile(r"^([一-鿿]{1,5})就\1了?[，,。\s]\s*")


def _concession_opener(reply: str) -> str:
    found = _CONCESSION.match(str(reply or "").strip())
    return found.group(0).strip("，,。 \n") if found else ""


# the same first word reply after reply: "哪有那么夸张" / "哪有这么容易被摸到" / "哪有厉害" in one evening
_FIRST_WORD = re.compile(r"^([\u4e00-\u9fff]{1,2})")
# one-character acks start half of anyone's replies; only a run of them is a habit
_ACK_OPENERS = frozenset("嗯 好 行 哦 噢 啊 哈".split())


def _first_word(reply: str) -> str:
    found = _FIRST_WORD.match(str(reply or "").strip())
    return found.group(1) if found else ""


def _same_opener(recent: list[str]) -> str:
    """A first word she has opened with again and again lately, or ``""``."""
    words = [_first_word(reply) for reply in recent]
    for word in dict.fromkeys(words[::-1]):
        if not word:
            continue
        if words.count(word) >= (3 if word[0] in _ACK_OPENERS else 2):
            return word
    return ""


# a reminder tacked on the end: "…你自己在家也别空着肚子" / "…你记得自己弄点吃的" an hour apart
_CARE_TAIL = re.compile(
    r"(?:^|[，,。！!？?\s])(?:你(?:也|自己)?(?:在家)?(?:也)?(?:记得|别忘了?|早点|多穿|多喝|别)|记得|别忘了?)"
    r"[^，,。！!？?\n]{1,14}[。！!~～]?$"
)


def _care_tail(reply: str) -> bool:
    return bool(_CARE_TAIL.search(str(reply or "").strip()))


def drop_concession_echo(reply: str, earlier: list[str]) -> str:
    """Cut an opening "X就X，" when one of her last few replies already opened that way."""
    text = str(reply or "").strip()
    found = _CONCESSION.match(text)
    if not found or not any(_concession_opener(line) for line in earlier[-WINDOW:]):
        return text
    rest = text[found.end():].strip()
    return rest if len("".join(_CJK_RUN.findall(rest))) >= 4 else text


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


def drop_tic(
    reply: str, replies: list[str], length: int = 5, *,
    bare_ok: bool = False, keep_first: bool = False, greeted: bool = False,
) -> str:
    """Remove the clause of ``reply`` that repeats a phrase she already used in two earlier replies.

    The note asks the model not to; this catches the times it does anyway. A reply that
    would end up empty is left as it is.
    """
    earlier = [text for text in replies[-TIC_WINDOW:] if text.strip()]
    runs = [_runs(text) for text in earlier]
    clauses = split_clauses(reply)
    kept = []
    for index, clause in enumerate(clauses):
        plain = "".join(_CJK_RUN.findall(clause))
        if keep_first and index == 0:
            # he asked something and this is the answer: "想吃点海鲜饭" two days after "想吃点海鲜汤"
            # is not a tic (a real run cut it and sent only "别再拖沓。")
            kept.append(clause)
            continue
        if greeted and _greeting_only(clause):
            # he said 早 / 晚安: "老大早安，" back is the answer, however many mornings she said it
            kept.append(clause)
            continue
        # a phrase from two earlier replies is a tic; one earlier use is usually the topic going on:
        # he answered her "屏上多了一道细纹" and "那可巧了，我这细纹也不知道什么时候磕的" lost its
        # second half. He said good night: once before is enough ("晚安，老大" is the whole answer).
        if bare_ok:
            tic = any(
                _is_tic(plain[start:start + size], runs + [plain])
                for size in (4, length)
                for start in range(max(0, len(plain) - size + 1))
            ) if len(earlier) >= 1 else False
        else:
            tic = any(
                _shared(plain[start:start + size], runs) >= 2
                for size in (4, length)
                for start in range(max(0, len(plain) - size + 1))
            ) if len(earlier) >= 2 else False
        if not tic:
            kept.append(clause)
    if len(kept) == len(clauses):
        return reply
    result = "".join(kept).strip().strip("，,；; ").strip()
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
# answering 晚安 with "晚安呀，" is not reading his words back
_GREETING = re.compile(r"晚安|早安|午安|早上好|晚上好|好梦|你好")
# a whole greeting said back ("中午好呀，" to his "中午好") is an answer, not his words read back or a tic
_GREETING_WORD = re.compile(r"^(?:早安|早上好|早|午安|中午好|下午好|晚上好|晚安|好梦)+$")
_AFFECTION = re.compile(r"^我?也?(?:好|很|超|最)?(?:想|爱|喜欢)(?:死)?你")  # said back, it is the answer
_SHORT_ECHO = re.compile(r"^([\u4e00-\u9fff]{2,4}?)[呀啊哦嘛啦]+[，,！!]\s*")
# "谁？前任？高中同学？" — guessing back, not reading his words back
_GUESSING = frozenset("谁 啥 什么 哪 哪儿 哪里 怎么 咋 为啥 为什么 几点 多少".split())
_YES_NO = re.compile(r"(?:[？?]|[吗么嘛没]|([\u4e00-\u9fff])[不没]\1[\u4e00-\u9fff]{0,4})$")
_THIRD_PERSON = re.compile(r"^他(?:发|说|要|又|刚)[^，。！？,.!?]{0,12}[，,。！？!?]\s*")


def _greeting_only(text: str) -> bool:
    """Nothing but a greeting and a form of address ("老大早安，", "下午好呀")."""
    core = "".join(_CJK_RUN.findall(_ADDRESS.sub("", str(text or "")))).rstrip(_PARTICLES)
    return not core or bool(_GREETING_WORD.match(core))


def greets(text: str) -> bool:
    """He opened with a greeting or said good night ("早呀", "下午好，今天好困", "困了，先睡了")."""
    said = str(text or "")
    return bool(GOODNIGHT.search(said)) or any(
        _GREETING_WORD.match(run.rstrip(_PARTICLES)) for run in _CJK_RUN.findall(said)
    )


def _answers_question(core: str, said: str) -> bool:
    """Her words come from something he asked: "喜欢啊，…" to "你喜欢我吗" is the answer, not an echo."""
    pieces = re.findall(r"[^。！!？?\n]+[？?]?", str(said or ""))
    return any(core in piece and _YES_NO.search(piece.strip().rstrip("～~ ")) for piece in pieces)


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
    said = str(user_text or "")
    # his whole message copied out as her first line ("怎么感觉你变冷漠了\n也许是我刚读完…")
    head, broke, rest = text.partition("\n")
    his_words = "".join(_CJK_RUN.findall(said))
    if (
        broke and len(his_words) >= 4 and "".join(_CJK_RUN.findall(head)) == his_words
        and not _GREETING_WORD.match(his_words) and len("".join(_CJK_RUN.findall(rest))) >= 2
    ):
        return rest.strip()
    found = _ECHO.match(text)
    if found:
        words = found.group(2).strip("啊呀吗呢")
        # the whole word must be his: "感冒严重吗？" after "我感冒了" is a real question
        if (
            words and words not in _GUESSING and words.rstrip(_PARTICLES + "吗") in said
            and len(text) > found.end() + 1
        ):
            # keep a leading "老大，" — it's how she talks to him
            text = found.group(1) + text[found.end():]
            return text
    found = _FIRST_QUESTION.match(text)
    if found and len(text) > found.end() + 1:
        # "起床了，老大？…" — his words with a form of address and a question mark
        core = "".join(_CJK_RUN.findall(_ADDRESS.sub("", found.group(1))))
        his_whole = "".join(_CJK_RUN.findall(said)).rstrip(_PARTICLES + "吗")
        if (2 <= len(core) <= 6 and core.rstrip(_PARTICLES + "吗") in said) or (
            len(core) > 6 and core.rstrip(_PARTICLES + "吗") == his_whole  # "晚上吃什么好呢？饺子怎么样？"
        ):
            text = text[found.end():]
            return text
    # "到公司了啊，今天都忙什么呢？" — his own sentence read back to him before the reply starts
    # "下午好困" → "好困呀，先补个睡": two of his characters and a sigh read back
    found = _SHORT_ECHO.match(text)
    if (
        found and not _GREETING.search(found.group(1)) and not _GREETING_WORD.match(found.group(1))
        and len("".join(_CJK_RUN.findall(text[found.end():]))) >= 4 and found.group(1) in said
        and not _answers_question(found.group(1), said)
    ):
        return text[found.end():]
    # clause after clause: "今天好累，加班到现在，别把自己逼得太彻底。" read both of his clauses back
    his = "".join(_CJK_RUN.findall(said)).rstrip(_PARTICLES)
    for _ in range(3):
        found = _FIRST_CLAUSE.match(text)
        if not found or len("".join(_CJK_RUN.findall(text[found.end():]))) < 2:
            break
        core = "".join(_CJK_RUN.findall(_ADDRESS.sub("", found.group(1)))).rstrip(_PARTICLES)
        if _GREETING_WORD.match(core) or _AFFECTION.match(core):
            # "下午好呀，在忙吗？" to his "下午好": the greeting back is her answer
            break
        if _answers_question(core, said):
            break  # "到公司了，刚坐下。" to "你到公司了吗"
        his_clauses = {part.rstrip(_PARTICLES) for part in _CJK_RUN.findall(said)}  # "起床了" of "起床了，今天好冷"
        if not (len(core) >= 3 and (core == his or core in his_clauses or (len(core) >= 4 and core in his))):
            break
        text = text[found.end():]
    return text


_QUOTE_PAIRS = (("「", "」"), ("“", "”"), ("『", "』"))


def unwrap_quotes(text: str) -> str:
    """Drop quote marks around (or left dangling at one end of) the whole reply.

    A real model answered 「今天穿的是白色连衣裙… with the closing mark missing; another time the
    whole reply stood in 「」. Quotes inside a sentence stay.
    """
    result = str(text or "").strip()
    for opening, closing in _QUOTE_PAIRS:
        opened, closed = result.count(opening), result.count(closing)
        if opened == closed == 1 and result.startswith(opening) and result.endswith(closing):
            result = result[1:-1].strip()
        elif opened == 1 and not closed and result.startswith(opening):
            result = result[1:].strip()
        elif closed == 1 and not opened and result.endswith(closing):
            result = result[:-1].strip()
    return result or str(text or "")


def drop_repeats(text: str) -> str:
    """Drop a clause that says again, word for word, what this same reply already said.

    "我这儿前台呢，刚泡了杯咖啡提神。老大到公司啦，我这儿前台呢，刚泡了杯咖啡提神。" was one real reply.
    """
    raw = str(text or "")
    if _LITERAL.search(raw):
        return raw
    seen: set[str] = set()
    kept: list[str] = []
    dropped = False
    for clause in re.split(r"(?<=[，,。！？!?；;\n])", raw):
        core = "".join(_CJK_RUN.findall(clause))
        if len(core) >= 5 and core in seen:
            dropped = True
            # the sentence ends here: "老大到公司啦，" + (cut) + "。"
            if kept and kept[-1].rstrip().endswith(("，", ",")) and clause.rstrip()[-1:] in "。！？!?":
                kept[-1] = kept[-1].rstrip()[:-1] + clause.rstrip()[-1]
            continue
        seen.add(core)
        kept.append(clause)
    if not dropped:
        return raw
    result = "".join(kept).strip().rstrip("，,；;")
    return result if result and result[-1] in "。！？!?～~…" else result + "。"


_ADDRESS_OPENER = re.compile(r"^(?:老大|主人|亲爱的|宝贝|哥哥|姐姐|老公|少爷|先生|大人)[，,]\s*")


def drop_address_opener(reply: str, earlier: list[str]) -> str:
    """Two of her last three replies opened with 「老大，」: this one starts without it.

    A real model put it in front of every single reply; nobody texts like that.
    """
    text = str(reply or "").strip()
    found = _ADDRESS_OPENER.match(text)
    if not found or sum(1 for line in earlier[-3:] if _ADDRESS_OPENER.match(line.strip())) < 2:
        return text
    rest = text[found.end():].strip()
    return rest if len("".join(_CJK_RUN.findall(rest))) >= 2 else text


# 「好 那明天一起去」「行 那你自己慢慢弄」「嗯 那我回去就把旧的换下来」「嗯 到了小馆就回你」: four
# replies in a row (12-17/18) that first nod and then talk. Each word differs, so the same-first-word
# check never saw it. A nod that *is* the answer (「吃了吗」→「嗯 吃了」) stays.
_ACK_OPENER = re.compile(r"^(?:嗯+|好的?|行|哦|噢|嗯好|好吧|行吧)(?:[，,、\s]+)(?=\S)")


def _ack_opened(reply: str) -> bool:
    return bool(_ACK_OPENER.match(str(reply or "").strip()))


def drop_ack_opener(reply: str, earlier: list[str], *, asked: bool = False) -> str:
    """Two of her last four replies already opened with a nod (嗯/好/行 …): this one goes straight to it."""
    text = str(reply or "").strip()
    found = _ACK_OPENER.match(text)
    if asked or not found or sum(1 for line in earlier[-4:] if _ack_opened(line)) < 2:
        return text
    rest = text[found.end():].strip()
    return rest if len("".join(_CJK_RUN.findall(rest))) >= 4 else text


# he is laughing or joking: 「哈哈哈哈 笑死」「草」「绷不住了」
_LAUGHING = re.compile(r"哈{2,}|笑死|笑[哭疯喷]|乐死|绷不住|蚌埠住|草$|^草|hhh+|233+|xswl", re.IGNORECASE)
# he is telling something of his own: a place to be curious once in a while
_HIS_NEWS = re.compile(r"我(?:今天|刚|刚刚|昨天|昨晚|明天|下午|上午|晚上|这边|们|在|去|买|吃|看|玩|打|做|拿|被|要|想)")


def _fact_core(text: str) -> str:
    core = "".join(_CJK_RUN.findall(_ADDRESS.sub("", str(text or ""))))
    return core.lstrip("我你您").rstrip(_PARTICLES + "了吗")


def drop_echo_question(reply: str, user_text: str) -> str:
    """Drop a later question that only asks him what he has just told her.

    He wrote "下班了"; a real model ended its reply with "你下班啦？". The opening is tidy_opening's.
    """
    text = str(reply or "").strip()
    said = str(user_text or "")
    told = {
        core for piece in re.findall(r"[^，,。！!？?\n]+[？?]?", said)
        if not _YES_NO.search(piece.strip()) and len(core := _fact_core(piece)) >= 2
    }
    whole = _fact_core(said)
    if len(whole) >= 2 and not _YES_NO.search(said.strip()):
        told.add(whole)
    if not told:
        return text
    clauses = split_clauses(text)
    kept = [
        clause for index, clause in enumerate(clauses)
        if not (index and clause.rstrip().endswith(("？", "?")) and _fact_core(clause) in told)
    ]
    if len(kept) == len(clauses):
        return text
    result = "".join(kept).strip().rstrip("，,")
    if len("".join(_CJK_RUN.findall(result))) < 3:
        return text
    return result if result[-1] in "。！？!?～~…" else result + "。"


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
        "（可以嘴硬一句再认，用你自己的话，别套现成的认错句），别编更离谱的理由硬圆，也别反过来说他找茬；"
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
    if asks_about_her(said):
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
# It must say it is hers and ongoing (我… / 在… / …呢): "赶紧回家！", "画得真好！", "做个好梦。" are not.
# "我也在做饭呢" after his "我在做饭" is her joining in, not an announcement.
_STATUS_VERB = r"(?:画|忙着|赶|勾|弄|写|做|整理|研究)(?![得紧快])"
_STATUS_TAIL = re.compile(
    r"^(?:"
    r"(?:我(?:也)?(?:最近|这会儿|现在|刚刚?|正|还|一直)?(?:在|正在)?"
    r"|(?:也)?(?:最近|这会儿|现在|刚刚?|还|一直)?(?:在|正在|正))"
    rf"({_STATUS_VERB}[^，,]{{0,12}}?)(?:呢|中|着呢)?"
    rf"|(?:最近|这会儿|现在|还|一直)?({_STATUS_VERB}[^，,]{{0,12}}?)(?:呢|中|着呢)"
    r")[。！!~～]*$"
)


def _mirrors_him(tail: str, said: str) -> bool:
    """The tail does what he just said he is doing ("我在做饭" → "我也在做饭呢")."""
    match = _STATUS_TAIL.match(tail.strip())
    activity = (match.group(1) or match.group(2) or "") if match else ""
    doing = re.sub(r"^忙着", "", "".join(_CJK_RUN.findall(activity)))
    return any(doing[i:i + 2] in said for i in range(len(doing) - 1))


def drop_status_tail(reply: str, user_text: str) -> str:
    """Remove a last sentence that only announces what she is doing, when he didn't ask about her."""
    text = str(reply or "").strip()
    said = str(user_text or "")
    if asks_about_her(said) or _called_out_note(said):
        return text
    sentences = [part for part in _SENTENCE_END.split(text) if part.strip()]
    if len(sentences) < 2:
        return text
    last = sentences[-1].strip()
    if _STATUS_TAIL.match(last):
        if _mirrors_him(last, said):
            return text
    elif not _my_side_tail(last, said):
        return text
    rest = "".join(sentences[:-1]).strip()
    return rest if len("".join(_CJK_RUN.findall(rest))) >= 4 else text


# 「嗯，那明天一起去。我这拼盘慢慢吃也快见底了。」 — the answer, then a report from her side nobody asked for.
# 「我这就去」「我这么说」 are answers; 「我这边也下雨了」 after his 「下雨了」 is joining in.
_MY_SIDE = re.compile(r"^我这(?!就|么|样|个人|人|不是|是|叫)(?:儿|边|里|会儿)?[^，,。！？!?\n]{3,18}[。！!~～]*$")


def _my_side_tail(tail: str, said: str) -> bool:
    if not _MY_SIDE.match(tail):
        return False
    words = "".join(_CJK_RUN.findall(tail))[2:]
    return not any(words[i:i + 2] in said for i in range(len(words) - 1))


# Real replies ended on her stomach again and again, unasked: "我这胃这两天缓得差不多，晚上就煮了点清淡的。",
# "胃比前两天顺了，昨晚那点咸也没折腾我。", "我这腰躺着僵了半天，正一点点拉开呢。"
# 背景 / 回头 / 镜头 / 头像 are not her body
_BODY_PART = (
    r"(?:胃|肚子|嗓子|喉咙|腰(?!包)|(?<!靠)背(?![景包影后着面书诵叛锅心])|脖子|"
    r"(?<![回里外上镜念老两码枕源开派石浪街山年过])头(?![像发绪脑条儿]))"
)
_BODY_TAIL = re.compile(
    rf"(?<!你)(?<!你的)(?<!你那边的){_BODY_PART}[^。！？!?~～你]{{0,16}}"
    r"(?:缓|顺|烧|疼|痛|酸|僵|难受|不舒服|消停|老实|折腾|闹|好些|好多|差不多|没事|还行)"
)


def drop_body_tail(reply: str, user_text: str) -> str:
    """Remove a last sentence that reports her own stomach / back, when he didn't ask about her body."""
    from .her_ailments import asked_about

    text = str(reply or "").strip()
    if asked_about(user_text):
        return text
    sentences = [part for part in _SENTENCE_END.split(text) if part.strip()]
    if len(sentences) < 2:
        return text
    last = sentences[-1].strip()
    if not _BODY_TAIL.search(last) or re.search(rf"你[^。！？!?，,]{{0,6}}{_BODY_PART}", last):
        return text
    rest = "".join(sentences[:-1]).strip()
    return rest if len("".join(_CJK_RUN.findall(rest))) >= 3 else text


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


_FOLLOW_UP = re.compile(
    r"^(?:那|所以|嗯)?(?:然后呢|后来呢|接着呢|还有呢|(?:好[，, ]*)?你说吧|为什么(?:呢|呀|啊)?|为啥(?:呢|呀|啊)?|"
    r"怎么说|什么意思|啥意思|具体(?:呢|点|说说)|展开说说|接着说|继续(?:说)?|比如呢|哪一个|哪个|那你呢|你呢)[？?！，,~～]*$"
)
_INVITATION = re.compile(r"(?:要不要|想不想|想听|要听|想知道|要我|给你讲|跟你说|告诉你).{0,24}(?:[?？]|吗|嘛|么|不|要不要)$")
_LISTEN = re.compile(r"(?:只想(?:说说|吐槽|倾诉)|听我说(?:完|就好)|别(?:给我)?(?:讲道理|出主意|给建议|分析)|不(?:用|要)(?:给我)?(?:建议|安慰|分析))")


def accepts_offer(user_text: str, replies: list[str] | tuple) -> bool:
    said = str(user_text or "").strip().rstrip("。.!！~～")
    return bool(replies and said in {"好", "好的", "好啊", "好呀", "行", "嗯", "嗯嗯", "要", "想", "想听", "可以"}
                and _INVITATION.search(replies[-1].strip().rstrip("。！!~～")))


def _continuation_note(said: str, replies: list[str]) -> str:
    if _LISTEN.search(said):
        return "对方想让你听他说。回应他提到的具体感受或遭遇，留点空间让他继续，别急着分析、劝解或出主意。"
    if _FOLLOW_UP.fullmatch(said):
        return (
            "这是追问。接着上句话里他在问的那一点，补一个原因、细节或后续，不要把原话再说一遍。"
            "「你呢」沿用刚聊的主题。找不到指代再简短问清楚，别编前情。"
        )
    if accepts_offer(said, replies):
        return "他在答应你上一句的提议。接着做出回应，答应听你讲就直接往下讲，不要再问一遍或只回一个好。"
    if re.search(r"^(?:不对(?:[，, ]|$)|我说的是|我的意思是|不是这个意思|不是.{1,20}[，, ]?是)", said):
        return "对方在纠正你。以他刚澄清的内容为准，简短改口并接着聊，不要替误解找理由。"
    if len(re.findall(r"[^？?\s][？?]+|[吗呢](?=\s*$)", said, re.M)) >= 2:
        return "他问了几件事。第一句直接答，按顺序把每个问题都简短答到，改口的地方以最后的说法为准。"
    return ""


def _rhythm_note(replies: list[str], user_text: str = "", seed: str = "") -> str:
    """One short instruction about this reply's shape; ``""`` when her replies already vary."""
    notes = []
    said = str(user_text or "").strip().rstrip("。.!！~～")
    continuation = _continuation_note(said, replies)
    if continuation:
        notes.append(continuation)
    elif GOODNIGHT.search(said):
        notes.append("对方要去睡了：回一两句晚安类的话就好，可以带点情绪，但不要叮嘱、不要派任务、不要开新话题。")
    elif said in ACKS:
        notes.append("对方只是随口应了一声：回几个字或者一句短话就收住，别起新话头，也别叮嘱。")
    else:
        asked = _question_note(said)
        if asked:
            notes.append(asked)
        elif said.endswith(("？", "?", "吗", "么")):
            notes.append("对方问了你一句：第一句直接答，拿不准就照实说，别编；答完就停，不用再补一句解释。")
    recent = [reply for reply in replies[-WINDOW:] if reply.strip()]
    # he writes a handful of characters, she answers with a paragraph every time: in the real
    # chats his median was 7 characters and hers 21
    his = len("".join(_CJK_RUN.findall(said)))
    if (
        not notes and len(recent) >= 3 and 0 < his <= SHORT_MESSAGE and not _feeling_note(said)
        and all(len("".join(_CJK_RUN.findall(reply))) >= LONG_REPLY for reply in recent[-3:])
    ):
        notes.append("对方这条只有几个字，你最近每条都比他长好几倍。这次跟他差不多长：十个字上下，一句就停，不用补细节。")
    if len(recent) >= 3:
        doubled = [word for word in (_concession_opener(reply) for reply in recent) if word]
        if len(doubled) >= 2:
            sample = "」「".join(doubled[-2:])
            notes.append(f"最近几条都把对方的词叠一遍当开头（「{sample}」），这次换个说法，直接说你的反应。")
        if not notes and sum(1 for reply in recent if _paragraphs(reply) >= 2) >= 3:
            pick = int(hashlib.md5(f"{seed}{len(recent)}{recent[-1]}".encode()).hexdigest(), 16)
            notes.append(ONE_LINE[pick % len(ONE_LINE)])
        echoes = [word for word in (_echo_opener(reply) for reply in recent) if word]
        if len(echoes) >= 2:
            sample = "」「".join(f"{word}？" for word in echoes[-2:])
            notes.append(f"最近几条都先拿对方的话反问开头（「{sample}」），这次直接说你的反应，别这样开头。")
        opener = _same_opener(recent)
        if opener and not doubled and not echoes:
            notes.append(f"最近几条都用「{opener}」开头，像口头禅，这次换个开头，或者直接说事。")
        elif not doubled and not echoes and sum(1 for reply in recent if _ack_opened(reply)) >= 2 and said not in ACKS:
            notes.append("最近几条都是先「嗯」「行」「好」应一声再说话，像在走流程。这次别先应声，直接说你的反应。")
        if sum(1 for reply in recent if _ends_asking(reply)) >= 3:
            notes.append("最近几条都用反问或叮嘱收尾，这次说完就停。")
        elif sum(1 for reply in recent if _care_tail(reply)) >= 2:
            notes.append("最近几条都在句尾顺手叮嘱他一句（「你记得……」「你也别……」），这次说完就停，别再加叮嘱。")
        if sum(1 for reply in recent if _SELF_AS.search(reply)) >= 2:
            notes.append("最近几条都用了「别让自己变成……」这种比喻，这次别再用，直接说事。")
        if sum(1 for reply in recent if _turns_on_him(reply)) >= 3:
            notes.append("最近几条都在回头损对方（「倒是你……」「你那句……说得像……」）。这次只说你自己的反应，别反过来挑他的话。")
        if sum(1 for reply in recent if _bossy(reply)) >= 3:
            notes.append("最近几条都在指挥对方（「别……」「赶紧……」），像在训人。这次先接住对方说的事或情绪，嘴硬可以，但别命令对方做什么。")
    if not notes and _LAUGHING.search(said):
        # in the December chats she answered his jokes like questions; nobody laughed back once
        notes.append("他在笑、在开玩笑：先跟着乐一下或者顺着梗接一句，别一本正经地回答，也别讲道理。")
    elif (
        not notes and len(recent) >= 4 and _HIS_NEWS.search(said) and his > SHORT_MESSAGE
        and not any(re.search(r"[？?]|吗|呢$|什么|怎么|多久|几点|哪", reply) for reply in recent)
    ):
        # ...and she never once asked him anything about what he told her
        notes.append("他在说他自己的事，你最近几条一句都没问过他。要是好奇，可以顺口问一句具体的（不是「你呢」「然后呢」）；不好奇就照常接。")
    tic = repeated_phrase(recent)
    # he said 早: "老大早安" back is the answer, not a tic to avoid
    if tic and not (greets(said) and _greeting_only(tic)):
        notes.append(f"「{tic}」最近已经说过好几次了，像口头禅，这次别再用，也别换个说法再说一遍。")
    if not notes:
        return ""
    return "【这一条的说话节奏】" + "".join(notes)
