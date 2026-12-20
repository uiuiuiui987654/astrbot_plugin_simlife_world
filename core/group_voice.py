"""群里接话的样子：群友打字短，不复述前文，也不下评语。

对照 12 月 3 日到 4 日两个群的记录（她接了 20 多句）：几乎每句都是「先把群友刚说的事复述一遍，
逗号，再下一句评语」——「一晚上两个国士，运气全让一个人占了」「多付十几块外卖费买个玩偶，
这账怎么算都亏啊」「2-1把tm干下去，这不叫比赛，这叫剧本」，还会编自己的经历
（「我上次看类似的玩意儿差点被吓一跳」）。群友的消息中位数七八个字，她的二十多个字。
提示词里写了别这样，模型照旧，所以发出去之前在这里再看一遍：

- 开头那半句只是在复述群友刚说的事时，直接删掉，留下她的反应（``drop_echo_lead``）；
- 还剩点评腔、编出来的经历、脏话、太长时，交给调用方带着说明重写一次，仍然这样就不说了（``problems``）；
- 整句几乎是群里某一句的翻版（跟着群里另一个机器人说同一句评语）时直接不说（``echoes``）。
"""

from __future__ import annotations

import re
from typing import Iterable

_PIECE = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]+")
_CJK = re.compile(r"[\u4e00-\u9fff]")
# the first clause, up to the first comma or space (typing style turns a line break into a space)
_LEAD = re.compile(r"^([^，,。！？!?\s]{1,16})[，,\s]+(?=\S)")
_PARTICLES = "啊呀吧呢嘛哦啦呐哈"
# a question or a guess is her reaction, not their words read back ("馒头带馅不就是包子吗，…")
_ASKING = re.compile(r"[?？]|[吗吧呢么嘛]$|谁|啥|什么|哪|怎么|咋|为啥|是不是|真的假的")
# too common to say she is reading their words back
_FUNCTION = set("的了是不我你他她它这那就也都还在有个一么吗呢吧啊说看要会能")
# "[20分钟前] 名字：内容" / "名字：内容"
_AGE = re.compile(r"^\[[^\]]*\]\s*")

STOCK = (
    (re.compile(r"这不叫[^，,。！？!?\s]{1,10}[，,\s]+(?:这|那)?(?:才)?叫"), "「这不叫……，这叫……」"),
    (re.compile(r"这东西|这事儿?(?:就|真|吧)|这操作"), "「X这东西……」"),
    (re.compile(r"说白了|说到底|归根结底|本质上"), "「说白了」"),
    (re.compile(r"怕(?:是|也)"), "「怕是」「怕也」"),
    (re.compile(r"(?:跟|像|好比)[^，,。！？!?\s]{1,12}(?:一样|似的)"), "「跟……一样」的比喻"),
    (re.compile(r"比[^，,。！？!?\s]{1,8}还(?:快|慢|难|贵|多|少|狠|离谱|夸张|香)"), "「比……还……」的比喻"),
    (re.compile(r"也就[^，,。！？!?\s]{0,10}(?:的事|而已|罢了)"), "「也就……的事」"),
    (re.compile(r"才是(?:王道|硬道理|关键|真的|正经)"), "「……才是……」"),
    (re.compile(r"越[^，,。！？!?\s越]{1,6}越"), "「越……越……」"),
    # 12 月 6–14 日照样发出去、没人接的评语
    (re.compile(r"够(?:狠|绝|拼|野|离谱)的?[啊呀吧]?$"), "「……，够狠」"),
    (re.compile(r"运气(?:不错|真好|挺好|太好)"), "「运气不错」"),
    (re.compile(r"这梗(?:接|玩|用)得"), "「这梗接得……」"),
    (re.compile(r"就别老?[^，,。！？!?\s]{1,6}了"), "「就别……了」的说教"),
    (re.compile(r"([\u4e00-\u9fff])不算\1"), "「输不算输」的说法"),
    (re.compile(r"那画面"), "「那画面……」"),
)
# she has no game account, no office, no last time: chiming in on their topic she makes one up.
# Real ones that slipped through: 「我家那台当年可不便宜」「我光给车胎打过气」「ow我也删过」「至少我没被卡过」
# 「我还真没见过实装和预览一样的」. 「我没玩过」 is honest and stays allowed.
_GAP = r"[^，,。！？!?\s没不别你他她觉猜想说听]"
MADE_UP = re.compile(
    r"我(?:家|们家)?" + _GAP + r"{0,4}?(?:上次|上回|之前|以前|当年|小时候|那会儿?)|"
    r"我(?:家|们家)(?:那|这)(?:台|个|只|辆|套|位)|"
    r"我(?:也|都|还|光|就|只|早)*(?:给|帮|替|跟)?" + _GAP + r"{0,4}?"
    r"(?:玩|试|看|打|用|买|刷|追|抽|遇到|碰到|删|卸|下|装|氪|肝|练|充|修|换)过(?![来去])|"
    r"我(?:从来|一直)?没被[^，,。！？!?\s]{1,4}过|我(?:还真|从来|就)没见过|"
    r"我(?:们)?(?:公司|单位|厂里|隔壁)|隔壁(?:厂|公司|部门)"
)
# 「什么叫傻逼ai作业」: the group swearing is not hers to repeat
SWEAR = re.compile(r"傻逼|煞笔|沙比|傻b|(?<![a-z])sb(?![a-z])|他妈(?!妈)|特么|(?<![她我妈])妈的|tmd|nmsl|草泥马|尼玛|狗日|操你|弱智|脑残", re.I)
LONGEST = 24  # characters (Chinese, letters, digits); the group's own lines are mostly under ten
MOST_PIECES = 2


def _norm(text: str) -> str:
    return "|".join(_PIECE.findall(str(text or "").lower()))


def _said(chatter: Iterable[str]) -> str:
    """What the group wrote, without names and age marks."""
    texts = []
    for line in chatter or ():
        line = _AGE.sub("", str(line or ""))
        _, sep, said = line.partition("：")
        texts.append(said if sep else line)
    return _norm(" ".join(texts))


def _size(text: str) -> int:
    return len("".join(_PIECE.findall(str(text or ""))))


def _restates(lead: str, said: str, *, short: bool = False) -> bool:
    """The opening clause reads back what they said: it shares three characters in a row with it, or,
    for a short opening (``short``), two characters that are not function words (「加班到这点」 after
    「加班越多…」, 「额度送得多」 after 「送了500额度」)."""
    core = _norm(lead.strip().rstrip(_PARTICLES))
    if len(core) < 2 or "|" in core or not said:
        return False
    if core in said:
        return True
    for start in range(len(core) - 2):
        run = core[start:start + 3]
        if run in said and sum(1 for ch in run if ch in _FUNCTION) <= 1:
            return True
    if short and len(core) <= 8:
        for start in range(len(core) - 1):
            pair = core[start:start + 2]
            if _CJK.fullmatch(pair[0]) and _CJK.fullmatch(pair[1]) and pair in said and not any(
                ch in _FUNCTION or ch in _PARTICLES for ch in pair
            ):
                return True
    return False


def drop_echo_lead(text: str, chatter: Iterable[str]) -> str:
    """Cut an opening clause that only reads back what the group just said.

    「一晚上两个国士，运气全让一个人占了」 → 「运气全让一个人占了」. Kept when the opening is a
    question or a guess, or when too little would be left.
    """
    text = str(text or "").strip()
    found = _LEAD.match(text)
    if not found:
        return text
    lead, rest = found.group(1), text[found.end():].strip()
    if _ASKING.search(lead) or _size(rest) < 4 or not _CJK.search(rest):
        return text
    return rest if _restates(lead, _said(chatter), short=_size(rest) >= 5) else text


def _pieces(text: str) -> int:
    return len([part for part in re.split(r"[，,。！？!?；;\s]+", str(text or "")) if _size(part)])


def problems(text: str) -> list[str]:
    """What makes this chime-in read like a bot; ``[]`` when it reads like someone in the group."""
    text = str(text or "").strip()
    if not text:
        return []
    found = []
    stock = [label for pattern, label in STOCK if pattern.search(text)]
    if stock:
        found.append(f"用了{stock[0]}这种点评腔")
    if MADE_UP.search(text):
        found.append("编了一段你自己的经历（「我上次……」「我也删过」「我家那台」这种），你并没有")
    if SWEAR.search(text):
        found.append("带了脏话，群友骂的话别跟着说")
    if _size(text) > LONGEST or _pieces(text) > MOST_PIECES:
        found.append("太长了，群友一条就几个字到十来个字")
    return found


def _bigrams(text: str) -> set[str]:
    pieces: set[str] = set()
    for run in re.findall(r"[\u4e00-\u9fff]+", str(text or "")):
        pieces.update(run[index:index + 2] for index in range(len(run) - 1))
    return {pair for pair in pieces if not all(ch in _FUNCTION or ch in _PARTICLES for ch in pair)}


ECHO_SHARE = 0.6
ECHO_PAIRS = 3


def echoes(text: str, chatter: Iterable[str]) -> str:
    """The line of the group this draft says again (``""`` when none).

    「好赢就多截点」 nine seconds after another bot's 「好赢就少说话，多截战绩。」: three of its five
    character pairs are in that line. Short reactions (「笑死」) are too short to count.
    """
    mine = _bigrams(text)
    if len(mine) < ECHO_PAIRS:
        return ""
    for line in chatter or ():
        line = _AGE.sub("", str(line or ""))
        _, sep, said = line.partition("：")
        shared = mine & _bigrams(said if sep else line)
        if len(shared) >= ECHO_PAIRS and len(shared) >= ECHO_SHARE * len(mine):
            return line
    return ""


def retry_note(text: str, found: list[str]) -> str:
    return (
        f"你刚才想发「{text}」：{'；'.join(found)}。群友不会这么打字。"
        "换成随手的一句：几个字的反应、一个具体的问题、或者附和一句，15 个字以内，别下评语；"
        "想不出自然的就选 silent。"
    )
