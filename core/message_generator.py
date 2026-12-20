"""Writes proactive messages: assembles the prompt, asks the LLM, records the result."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Any

from astrbot.api import logger
from astrbot.core.agent.message import AssistantMessageSegment, TextPart, UserMessageSegment

from . import group_voice, her_name, model_usage
from .human_style import CURRENT_STATE_RULE, HUMAN_PROACTIVE_RULE
from .persona import PersonaContext
from .state_hints import proactive_hints
from .utils import extract_json_object

PROACTIVE_MARK = "（这条是你自己主动发的）"
OLDER_MARKS = ("（你主动发起的消息）",)  # written by earlier versions; still recognised in chat history

# the first sentence of an intent is why she spoke; the rest are writing instructions
# (别写「听说」, MEAL_TOLD_NOTE, 注意：这条是发给主人的…) that must not linger in the chat as his turn
REASON_RE = re.compile(r"(?:「[^」\n]*」|[^。！？；\n「])+")
REASON_LIMIT = 80


def _history_reason(intent: str) -> str:
    text = str(intent or "").strip()
    match = REASON_RE.match(text)
    reason = (match.group(0) if match else "").strip(" ，,") or text
    return reason if len(reason) <= REASON_LIMIT else reason[:REASON_LIMIT].rstrip() + "…"
NO_HISTORY = "无"
RESPONSE_TEXT_FIELDS = ("completion_text", "completion", "text", "content")

FOLLOW_UP_RULE = (
    "\n\n【衔接要求】上面是你们最近的对话：如果最后几轮里对方说了具体的事"
    "（在忙什么、刚聊到的话题、提到的东西），优先接着那件事说；"
    "接的时候直接说出那件事具体是什么，别用「那个事」「昨天聊的那个」代指；"
    "记录里那件事本来就没有细节的，就别去接它。"
    "不要凭空开一个和上文无关的新话题，也不要重复你上一次主动说过的状态。"
)
# 「昨天聊到的那个事我后来琢磨了一下，想到个办法」 23 hours after the last word, about a 「点子」 that was
# never said: the rule to carry on only fits a talk that is still warm
FOLLOW_UP_FRESH = timedelta(hours=6)
_REMINDER_TIME = re.compile(r"Current datetime:\s*(\d{4}-\d{2}-\d{2})[ T](\d{1,2}:\d{2})")
FRESH_ANGLE_RULE = (
    "这次必须换一个真正的角度：不要复述同一件家务、同一个动作、同一个数字、同一种比喻；"
    "如果上面最近几条都属于同一个主题或同一个场景（例如都在说起床、早饭、换衣服、天气、出门），"
    "这次不要再用同类问候、同一种开场和收尾，必须换成一个完全不同的主题或由头；"
    "可以聊对方的事、刚发生的小变化、一件具体的见闻，或者一件新进展；"
    "如果实在没有新的东西可说，就保持沉默。"
)
UNANSWERED_RULE = (
    "\n\n【他还没回你】你前面主动发的消息他还没回，可能在忙、在路上，或者只是没看手机。"
    "真人这时不会追着同一件事问："
    "\n- 不要再提你上一条说过的事，也不要再问他在干嘛、刷到什么、回没回、忙完没有；"
    "\n- 不要抱怨他不回，也不要说“又不理我”“人呢”；"
    "\n- 真要开口，就只说一件和上一条无关、你这边刚发生的小事，说完就停，不用问句结尾。"
)
UNANSWERED_AGAIN_RULE = (
    "\n- 已经连着 {count} 条没回了：这条最多一句，平平淡淡，像随手留言；"
    "没有真想说的就别说。"
)
CHASE_RETRY_NOTE = (
    "他还没回你上一条，你这次又在追问同一件事或接着问他。换成一件你这边和上一条无关的小事，"
    "一句话说完，不要问他。"
)
PLAIN_RETRY_NOTE = (
    "刚才那条太像散文：比喻和景物描写太多、太长。改成发微信那样的一两句大白话，"
    "只说一件事和你的反应，不要用「像……」「仿佛」这类比喻，不写光影、气味这类画面。"
)
LITERARY = ("仿佛", "宛如", "好似", "如同", "犹如")
MAX_PLAIN_CHARS = 70


# light, mist, smells and sounds made to dance: what a local model writes instead of a message
# ("窗外的光斑在桌面上跳舞", "水声跟窗外的鸟鸣合成了小曲", "添了层薄雾，感觉特别有层次")
PAINTED = ("光斑", "斜射", "薄雾", "跳舞", "慢舞", "起舞", "打旋", "鼓点", "小曲", "氤氲", "撞个满怀")
SCENERY = PAINTED + (
    "光线", "窗光", "洒进", "洒在", "透进", "透过", "闪闪发亮", "闪闪发光", "投下", "柔和的光", "点缀", "阳光", "暖意",
    "水汽", "雾气", "香气", "香味", "飘开", "四溢", "弥漫", "交织", "层次",
    "水声", "鸟鸣", "暖黄",
)


def too_literary(text: str) -> bool:
    """A self-initiated message written like prose rather than a text to a friend."""
    raw = str(text or "")
    if raw.count("像") >= 2 or any(word in raw for word in LITERARY) or len(raw) > MAX_PLAIN_CHARS:
        return True
    # one such word is everyday talk ("厨房一股香气"); two, or one next to a simile, is a painted scene
    return sum(1 for word in SCENERY if word in raw) + raw.count("像") >= 2


# "今天在画室继续画稿，下午想去跑步，然后翻翻新买的书。" — a real proactive message reading out
# her timetable. People mention one thing, not the plan for the day.
_ITINERARY_MARKS = ("然后", "接着", "之后", "再去", "上午", "中午", "下午", "傍晚", "晚上", "先去", "先把")
ITINERARY_RETRY_NOTE = (
    "刚才那条像在念今天的日程表（先……下午……然后……）。真人不会这样报行程："
    "只挑一件你此刻在做或刚发生的事，说它和你的反应，一两句就停。"
)


# "穿着粉色蝴蝶结发箍的我，像跑到终点那样爽" / "配上我今天的粉色帆布鞋和蝴蝶结发箍" — real proactive
# messages describing her own outfit, because the outfit is in her context. Nobody texts that.
_GARMENTS = (
    "鞋", "裙", "裤", "衬衫", "卫衣", "外套", "开衫", "针织", "毛衣", "发箍", "发夹", "发带", "帽", "围巾", "袜",
    "项链", "耳坠", "睡衣", "风衣", "大衣", "背心", "上衣",
)
_WEARING = re.compile(r"穿着|穿了|戴着|戴了|我今天的|今天这身|这身|配上我")
# "午饭吃了番茄意面，酱汁微微冒泡，配上今天的性感御姐装，胃口大开。"
_OUTFIT_NOUN = re.compile(r"(?:今天|今日)的[^，,。！？!?]{0,6}(?:装|穿搭)")
OUTFIT_TOPICS = ("衣服", "穿搭", "试穿", "试衣", "新买的", "换装", "搭配", "睡衣")


def drop_outfit_talk(text: str, intent: str = "") -> str:
    """Remove the clauses where she describes what she is wearing, unless the message is about clothes."""
    raw = str(text or "")
    if any(word in str(intent or "") for word in OUTFIT_TOPICS):
        return raw
    clauses = re.split(r"(?<=[，,。！？!?；;\n])", raw)
    kept = [
        clause for clause in clauses
        if not ((_WEARING.search(clause) and any(word in clause for word in _GARMENTS)) or _OUTFIT_NOUN.search(clause))
    ]
    if len(kept) == len(clauses):
        return raw
    result = "".join(kept).strip().lstrip("，,").rstrip("，,；;")
    if len(re.findall(r"[一-鿿]", result)) < 6:
        return raw  # nothing worth sending would be left
    return result if result[-1] in "。！？!?～~…" else result + "。"


# 12-17, every 20 minutes: 「游完蹲在池边的时候胃里忽然有点烧得慌，应该是中午麻辣烫吃重了，这会儿就想喝口
# 温水，等会儿回家煮点清淡的」「沙发上一眯眼差点睡沉，醒来翻手帐才发现本子快写满最后一页了 翻了翻，连今天
# 游得扒池边那会儿都记了」. What happened, why, what she wants now, what she will do later: a diary entry.
# In the group logs real people's messages have a median of 8 characters; one thing, then they stop.
MAX_TEXT_CHARS = 40
MAX_TEXT_CLAUSES = 3
BRIEF_RETRY_NOTE = (
    "刚才那条像在写日记：一口气交代了经过、原因和接下来的打算。真人发消息只说一件事："
    "挑最想说的那一点，一句话，二十个字上下，最多一个逗号；原因、经过、等会儿要干嘛都删掉。"
)
_BRIEF_CLAUSE = re.compile(r"[，,；;。！？!?\n]+|\s{1,}")
_TO_HIM = re.compile(r"你|老大|主人|晚安|早安|早点睡|好梦")


def rambling(text: str) -> bool:
    """A message of her own that tells a whole stretch of her day instead of one thing."""
    raw = str(text or "").strip()
    clauses = [part for part in _BRIEF_CLAUSE.split(raw) if _CJK.search(part)]
    return len(clauses) > MAX_TEXT_CLAUSES or len(_CJK.findall(raw)) > MAX_TEXT_CHARS


def brief(text: str) -> str:
    """The first thing she said, without the account that followed; a short word to him at the end stays."""
    raw = str(text or "").strip()
    if not rambling(raw):
        return raw
    sentences = [part.strip() for part in re.split(r"(?<=[。！？!?\n])|\s{1,}", raw) if part and part.strip()]
    if not sentences:
        return raw
    head = sentences[0]
    clauses = [part for part in re.split(r"(?<=[，,；;])", head) if part.strip()]
    kept = ""
    for clause in clauses[:2]:
        if kept and len(_CJK.findall(kept + clause)) > MAX_TEXT_CHARS:
            break
        kept += clause
    kept = kept.strip().rstrip("，,；;。")
    if len(_CJK.findall(kept)) < 6:
        return raw
    tail = sentences[-1] if len(sentences) > 1 else ""
    if tail and len(_CJK.findall(tail)) <= 10 and _TO_HIM.search(tail):
        kept = kept + "。" + tail
    return kept


def reads_like_itinerary(text: str) -> bool:
    """Two or more plan markers across three or more clauses: a timetable, not a message."""
    raw = str(text or "")
    clauses = [part for part in re.split(r"[，,。；;！!？?]", raw) if part.strip()]
    return len(clauses) >= 3 and sum(1 for word in _ITINERARY_MARKS if word in raw) >= 2


SUMMER_WORDS = ("夏日", "夏天", "盛夏", "酷暑", "三伏", "烈日")
WINTER_WORDS = ("寒冬", "冬日", "隆冬", "雪花", "下雪", "飘雪", "冰天雪地")
# everyday words that only contain a winter word: 雪花 beer, 雪花牛肉, 雪花酥
_NOT_SNOW = re.compile(r"雪花(?=啤|酒|牛|肉|酥|纹)|喝了?[^，,。！？!?\s]{0,4}雪花")


def wrong_season(text: str, month: int) -> str:
    """A season word that can't be right in ``month`` ("夏日街头" in November), or ``""``."""
    raw = str(text or "")
    if month in (11, 12, 1, 2, 3):
        return next((word for word in SUMMER_WORDS if word in raw), "")
    if month in (5, 6, 7, 8, 9):
        raw = _NOT_SNOW.sub("", raw)
        return next((word for word in WINTER_WORDS if word in raw), "")
    return ""


HOME_ROOMS = ("楼·", "家里", "家中", "卧室", "客厅", "厨房", "浴室", "画室", "书房", "餐厅", "衣帽间")
AWAY_WORDS = ("路上", "街", "店", "公园", "超市", "市场", "地铁", "公交", "学校", "公司", "外面", "广场", "站")
# things that only happen outside: a group message from her bath once read
# "刚才有阵风把前面那人的帽子直接卷到我脚边，我捡起来递回去……"
STREET_SCENES = ("街上", "街头", "马路", "斑马线", "路口", "人行道", "路边", "公交", "地铁", "前面那人", "路过的人", "过马路",
                 "路上问我", "路上碰到", "路上遇到", "路上看到", "路上有人", "路上有个", "问我怎么走", "问路")


def at_home(location: str) -> bool:
    place = str(location or "")
    if not any(room in place for room in HOME_ROOMS) or any(word in place for word in AWAY_WORDS):
        return False
    # 「西餐厅」「商场画室」只是带了房间字样，不是家里（和面板、出行同一规则）；「二楼·走廊」这类没列出的角落仍算
    from .travel import is_home_location

    return is_home_location(place) or place.find("楼·") in (1, 2)


def street_scene(text: str) -> str:
    """The first street-only scene in ``text`` ("斑马线", "前面那人"), or ``""``."""
    raw = str(text or "")
    return next((word for word in STREET_SCENES if word in raw), "")


def home_for_a_while(timeline, now, hours: int = 3) -> str:
    """The room she is in when every slot of the last ``hours`` was at home, else ``""``."""
    from .models import minute_of_day

    minute = now.hour * 60 + now.minute
    since = max(0, minute - hours * 60)
    recent = []
    for item in timeline or ():
        try:
            start, end = minute_of_day(item.start), minute_of_day(item.end)
        except Exception:
            logger.debug("[模拟人生] 日程时间无法解析 %s-%s", item.start, item.end, exc_info=True)
            return ""
        if start <= minute and end > since:
            recent.append(item)
    current = next((item for item in recent if minute_of_day(item.start) <= minute < minute_of_day(item.end)), None)
    if current is None or not all(at_home(item.location) for item in recent):
        return ""
    return current.location


SUN_WORDS = ("晒太阳", "阳光", "太阳", "日光", "晒着")
# everyday words that only contain a sun word: 太阳穴, 日光灯, a 阳光 personality
_NOT_SUN = re.compile(r"太阳穴|日光灯|阳光(?:开朗|的人|男孩|女孩|大男孩)|性格[^，,。！？!?\s]{0,3}阳光")
DUSK_WORDS = ("夕阳", "晚霞", "落日", "傍晚", "黄昏")
# "天空忽然变成橘红" at noon: a sunset without the word for it
_RED_SKY = re.compile(r"(?:天空?|云)[^，,。！？!?]{0,6}(?:橘红|橙红|火红|红透|烧红|烧成)|火烧云")


# a greeting opens the message ("早安，老大，听轻音乐的我正等你" was sent at 12:10); "他早上跟我说早安" doesn't
_OPENS_MORNING = re.compile(r"^(?:[^，,。！!？?～~\s]{1,4}[，,]\s*)?(早安|早上好|早呀|早啊)")
_OPENS_NIGHT = re.compile(r"^(?:[^，,。！!？?～~\s]{1,4}[，,]\s*)?(晚安|晚上好)")


def _wrong_greeting(text: str, hour: int) -> str:
    found = None
    if hour >= 11:
        found = _OPENS_MORNING.match(text)
    if found is None and 5 <= hour < 17:
        found = _OPENS_NIGHT.match(text)
    return found.group(1) if found else ""


def wrong_hour(text: str, hour: int) -> str:
    """Sunshine at night, a sunset in the morning ("窗外橘猫正晒太阳" at 20:30) or a greeting hours off, or ``""``."""
    raw = str(text or "")
    greeting = _wrong_greeting(raw.strip(), hour)
    if greeting:
        return greeting
    if hour >= 19 or hour < 5:
        raw = _NOT_SUN.sub("", raw)
        return next((word for word in SUN_WORDS if word in raw), "")
    if 5 <= hour < 15:
        found = _RED_SKY.search(raw)
        return next((word for word in DUSK_WORDS if word in raw), found.group(0) if found else "")
    return ""


def plainer(text: str) -> str:
    """Drop the clauses with similes; what's left is usually the plain part ("刚把烤鸡腿切开")."""
    clauses = re.split(r"(?<=[，,。！？!?；;])", str(text or ""))
    kept = [
        part for part in clauses
        if part.strip() and "像" not in part and not any(word in part for word in LITERARY + PAINTED)
    ]
    result = "".join(kept).strip().rstrip("，,；;")
    return result if len(result) >= 6 else str(text or "")
DECIDE_RULE = (
    "\n\n【先决定要不要开口】这次不是必须说话。先掂量此刻开口是否自然："
    "对方刚说完话/正在聊天、你正忙或专注、刚主动说过、没什么具体由头时，"
    "就应该选择不说；只有真的想说（有具体的事、确实想他、有明确由头）才开口。"
    "不要为了刷存在感而说话。"
    '只输出 JSON：{"decision":"send" 或 "silent",'
    '"reason":"一句话理由","text":"要说的话，silent 时留空"}'
)
# chiming in is about people talking: DECIDE_RULE tells her to stay quiet exactly then ("正在聊天 …就应该选择不说")
GROUP_CHIME_RULE = (
    "\n\n【先决定要不要接话】你是群里的一员，刚扫了一眼上面那几句。真人在群里多数时候是潜水看着，"
    "只有真有话说才冒一句；不用每个话题都发表看法。"
    "\n选 send：有人问了你答得上的事；正好戳到你笑点、或者你真有同感；这个话题你确实熟，有一句具体的话。"
    "\n选 silent：别人之间的私事或约定；有人在吵架或说难过的事；话题已经聊完（标着「N分钟前」的是早先的话，别再翻出来接）；"
    "你看不懂他们在说什么——游戏术语、梗、黑话、数字（等级？价格？体重？）拿不准的都算看不懂，别猜着接。"
    "\n真要说，就像群友随手打的，不像在点评："
    "\n- 群友一条消息通常就几个字到十来个字，你也一样：多数时候 15 个字以内，最多一个逗号；"
    "\n- 别先把群友说的事复述一遍再下评语（「一晚上两个国士，运气全让一个人占了」「多付十几块外卖费买个玩偶，这账怎么算都亏啊」）。"
    "大家都看得到前文，直接给反应（「运气全让他占了」「这也太亏了」）；"
    "\n- 别每次都落成一句总结评语，也别用写出来的腔调：「X这东西……」「……也就……的事」「……才是……」「这不叫X，这叫Y」"
    "「怕是……」「跟……一样」「比……还……」，都是人机的味道；"
    "\n- 形式换着来：一个反应（「笑死」「真的假的」「？？」「好家伙」）、一个具体的问题、一句附和、接个梗、半句吐槽都行，两三个字也可以；"
    "\n- 群友开玩笑就当玩笑接，别较真纠正、别解释梗；"
    "\n- 只说你真知道的：没玩过就别说玩过，别编「我上次……」「我之前……」「我也删过」「我家那台」的经历去凑话题，也别装内行；"
    "\n- 群友骂人的脏话别跟着说，也别把别人刚问过的话再问一遍。"
    "\n这些也选 silent："
    "\n- 话题在图片、视频、文件里（带「[图片]」「[视频]」「[文件]」的）：你看不到，别对里面的数字、东西、天气、做法下结论；"
    "\n- 带「@某人」或在回某人的话：那是在跟那个人说，不是问你，别替他答，也别插进两个人的你来我往；"
    "\n- 时政新闻、领导人、官媒；黄段子、地狱梗、拿小孩开玩笑的；也别拿群友的昵称开玩笑；"
    "\n- 群里别的机器人说的话不是群友在聊，别跟着它说同样的评语。"
    '\n只输出 JSON：{"decision":"send" 或 "silent",'
    '"reason":"一句话理由","text":"要说的话，silent 时留空",'
    '"unknown":["群里你没看懂、想回头查查的词（游戏名、梗、术语），一个词一项；不要列群友的昵称/网名、大家都懂的常用词或整句话，没有就留空数组。'
    '这里列了词，decision 就选 silent，除非你这句就是在问这个词是什么"]}'
)
GROUP_DECIDE_RULE = (
    "\n\n【群聊补充】这是群聊，不是一对一私聊。群聊安静、没人接话时，"
    "可以更主动地打破冷场：有具体见闻、想分享的小事、或一句自然的吐槽，"
    "就优先选择 send；不要因为怕打扰而习惯性沉默，也不要为了活跃而硬开话题。"
)

SEND_WORDS = frozenset({"send", "yes"})
DECISION_WORDS = SEND_WORDS | {"silent", "skip", "no"}
# a decision object, even a broken one (full-width quotes / colon)
_DECISION_KEY = re.compile(r'[“"]decision[”"]\s*[:：]')
_DECISION_FIELD = re.compile(r'[“"]decision[”"]\s*[:：]\s*[“"]\s*(\w+)')
_FIELD = r'[“"]{name}[”"]\s*[:：]\s*(?:"((?:[^"\\]|\\.)*)"|“([^”]*)”)'
HINT_LINE = re.compile(r"^\s*(\d+)\s*[:：]\s*(.+?)\s*$")


# a one-line verdict on whatever the group says: "X这东西就是…", "…也就…的事", "…才是…"
VERDICT = re.compile(
    r"这东西|这事(?:儿)?|这操作|这种事|这套|也就|才是|说白了|就看|听着(?:挺|就|还)|看着(?:挺|就|还)|真是|本来就|"
    r"不都是|就算赢|越.{1,6}越"
)
OPENERS = ("唔", "诶", "欸", "哈哈", "嘿", "嗯", "啊", "哇", "突然想到", "跟你说", "刚刚", "话说")
GENERIC_ASKS = ("你呢", "你那边怎么样", "你在干嘛", "你今天怎么样", "你吃饭了吗")

_CLAUSE_SPLIT = re.compile(r"[，,。.!！？?；;…~～\s]+")
_CJK = re.compile(r"[\u4e00-\u9fff]")
# two-character pieces too common to say two messages are about the same thing
_COMMON_PAIRS = frozenset(
    "你那 那边 你今 今天 你也 一下 你在 在干 干嘛 怎么 什么 没有 还在 这会 会儿 是不 不是 有没 一个 你这 你们 我们 现在 刚才".split()
)
_QUESTION_ENDS = ("？", "?", "吗", "呢", "没", "嘛", "不")


def _pairs(text: str) -> set[str]:
    chars = [ch for ch in str(text or "") if _CJK.match(ch)]
    return {a + b for a, b in zip(chars, chars[1:])} - _COMMON_PAIRS


def _about_you(text: str) -> list[str]:
    return [part for part in _CLAUSE_SPLIT.split(str(text or "")) if "你" in part]


def _asks_him(text: str) -> bool:
    raw = str(text or "").strip().rstrip("～~。.… ")
    clauses = [part for part in _CLAUSE_SPLIT.split(raw) if part]
    return bool(clauses) and "你" in clauses[-1] and raw.endswith(_QUESTION_ENDS)


def chases_unanswered(text: str, unanswered: list[str], count: int | None = None) -> bool:
    """True when a new self-initiated message keeps pressing a point he hasn't answered yet.

    ``unanswered`` are her messages since his last reply, newest first. A message chases
    when a clause about him shares two or more distinctive character pairs with one of
    those, or, with two or more unanswered, when it ends by asking him something.
    """
    if not str(text or "").strip() or not unanswered:
        return False
    count = len(unanswered) if count is None else count
    mine = [_pairs(part) for part in _about_you(text)]
    for earlier in unanswered:
        theirs = _pairs(earlier)
        if any(len(pairs & theirs) >= 2 for pairs in mine):
            return True
    return count >= 2 and _asks_him(text)


def style_habits(recent: list[str], window: int = 6) -> str:
    """Verbal tics in her last few messages, as a one-line reminder; ``""`` when there are none.

    Rule-based on purpose: repeated openers, the same tacked-on question, ending
    nearly every message with a question, or "哈哈" everywhere.
    """
    lines = [str(line).strip() for line in recent[:window] if str(line).strip()]
    if len(lines) < 2:
        return ""
    notes = []
    for opener in OPENERS:
        if sum(1 for line in lines if line.startswith(opener)) >= 2:
            notes.append(f"最近好几条都用「{opener}」开头")
            break
    asks = [ask for ask in GENERIC_ASKS if sum(1 for line in lines if ask in line[-12:]) >= 2]
    if asks:
        notes.append(f"句末反复问「{asks[0].rstrip('？')}」")
    elif len(lines) >= 3 and sum(1 for line in lines if line.rstrip("～~。.…! ！").endswith(("？", "?", "吗", "呢"))) >= len(lines) - 1:
        notes.append("几乎每条都用问句收尾")
    if sum(line.count("哈哈") for line in lines) >= 3:
        notes.append("「哈哈」用得太多")
    verdicts = [line for line in lines[:5] if VERDICT.search(line)]
    if len(lines) >= 3 and len(verdicts) >= 3:
        notes.append("最近几条都是一句点评（「这东西」「也就」「才是」「听着」这种），像人机")
    elif len(lines) >= 4 and all(10 <= len(line) <= 32 for line in lines[:4]) and not any(
        "？" in line or "?" in line for line in lines[:4]
    ):
        notes.append("最近几条长短、口气都差不多，像念稿")
    if not notes:
        return ""
    return "、".join(notes) + "，这次换掉，别再用。"


_ASKS_WHAT = re.compile(r"[?？]|[吗嘛]$|啥|什么|是谁|哪个|咋回事|怎么回事")


def guessing_at(text: str, unknown: list[str]) -> list[str]:
    """The words she said she didn't get while writing a line that isn't asking about them.

    In the same decision that listed 「机械教」 as unknown she sent 「机械教听着就不太轻松」; with
    「朱诺大招」 unknown she guessed it backwards.
    """
    terms = [str(term).strip() for term in unknown or () if str(term).strip()]
    if not terms or not str(text or "").strip():
        return []
    raw = str(text).strip().rstrip("～~。.… ")
    if _ASKS_WHAT.search(raw):
        return []
    return terms


def _text_of(content: Any) -> Any:
    """Flatten a multi-part message into its text parts; other content passes through."""
    if not isinstance(content, list):
        return content
    return " ".join(
        str(part.get("text", "")) for part in content if isinstance(part, dict) and part.get("type") == "text"
    )


class ProactiveMessageGenerator:
    def __init__(self, context, config, data_dir=None):
        self.context = context
        self.config = config
        self.data_dir = data_dir  # where call statistics go; None in tests

    def _delivery(self) -> dict:
        return self.config.get("delivery_settings", {}) or {}

    # ------------------------------------------------------------------ prompt

    async def generate(
        self,
        *,
        umo: str,
        persona: PersonaContext,
        current_time: datetime,
        current_state: str,
        intent: str,
        unanswered_count: int,
        relationship_context: str = "",
        timeline_context: str = "",
        recent_sent: list[str] | None = None,
        retry_note: str = "",
        decide: bool = False,
        include_history: bool = True,
        group_mode: bool = False,
        asking: bool = False,
        home: str = "",
        chiming: bool = False,
        chatter: list[str] | None = None,
    ) -> str:
        """The message to send; ``""`` when she stays silent.

        ``asking`` marks a due follow-up (an interview he mentioned, ...): a fresh question
        about him is then the point of the message, so only repeating an unanswered topic counts as chasing.
        `home` is the room she is in when she has been home for a while; a street scene is then made up.
        ``chatter`` is what the group just said when she is chiming in: a draft that reads it back is cut,
        one that still sounds like a bot (a verdict, a made-up story, a paragraph) is written once more.
        """
        settings = self._delivery()
        pending = (
            await self.unanswered_texts(umo)
            if unanswered_count > 0 and include_history and not group_mode
            else []
        )
        # the template ends the clause with its own 。; a hint that ends in one too would read 。。
        hint = self._build_unanswered_hint(settings, unanswered_count).rstrip("。.")
        task = str(settings.get("proactive_prompt", "")).format(
            current_time=current_time.strftime("%Y-%m-%d %H:%M"),
            current_state=current_state,
            intent=intent,
            unanswered_count=unanswered_count,
            unanswered_hint=hint,
        )
        if group_mode or unanswered_count <= 0:
            # nothing is pending (or it is a group): the count and its tone line only push a mood
            task = task.replace(f"；对方已经 {unanswered_count} 次没回你了，{hint}。", "。")
        history = (
            await self._recent_history(umo, int(settings.get("recent_chat_messages", 8))) if include_history else NO_HISTORY
        )
        talk_is_warm = True
        if include_history and history and history.strip() != NO_HISTORY:
            last_talk = await self._last_exchange_at(umo)
            if last_talk is not None:
                try:
                    talk_is_warm = current_time.replace(tzinfo=None) - last_talk <= FOLLOW_UP_FRESH
                except TypeError:
                    talk_is_warm = True
        parts = [
            f"<persona>\n{persona.prompt}\n</persona>\n\n<recent_conversation>\n{history}\n</recent_conversation>\n\n{task}",
            HUMAN_PROACTIVE_RULE,
        ]
        if unanswered_count > 0 and not group_mode:
            rule = UNANSWERED_RULE
            if pending:
                quoted = "\n".join(f"- {line}" for line in pending[:3])
                rule += f"\n他还没回的是：\n{quoted}"
            if asking:
                rule += "\n- 这次是有正事想问他（见上面的由头），可以问这一件，问完就停，别连带别的。"
            elif unanswered_count >= 2:
                rule += UNANSWERED_AGAIN_RULE.format(count=unanswered_count)
            parts.append(rule)
        elif history and history.strip() != NO_HISTORY and talk_is_warm:
            parts.append(FOLLOW_UP_RULE)
        if recent_sent:
            said = "\n".join(f"- {line}" for line in recent_sent[:8])
            parts.append(
                f"\n\n<recent_proactive>\n你最近已经主动说过的话（不要重复这些内容、场景和句式）：\n{said}\n</recent_proactive>\n"
                + FRESH_ANGLE_RULE
            )
            habits = style_habits(recent_sent)
            if habits:
                parts.append("\n【口头禅提醒】" + habits)
        if retry_note:
            parts.append("\n\n【重写要求】" + retry_note)
        if decide:
            parts.append(GROUP_CHIME_RULE if chiming else DECIDE_RULE + (GROUP_DECIDE_RULE if group_mode else ""))
        if timeline_context:
            # acute states in full, lingering ones (lonely week, cold nights, winter) one at a time
            cues = proactive_hints(timeline_context, current_time, asking=asking)
            parts += ["\n\n" + block for block in (timeline_context, *cues)]
        if relationship_context:
            parts.append("\n\n" + relationship_context)
        if timeline_context:
            parts.append(CURRENT_STATE_RULE)

        prompt = "".join(parts)
        names = self._speaker_names(persona)
        text = await self._reply(umo, prompt, decide, names)
        if text and chiming and decide and self._guessed(umo, text):
            return ""
        if text and too_literary(text):
            logger.info("[模拟人生] 主动消息太像散文，重写一次 umo=%s text=%s", umo, text)
            rewritten = await self._reply(umo, prompt + "\n\n【重写要求】" + PLAIN_RETRY_NOTE, decide, names)
            text = rewritten or text
            if text and too_literary(text):
                text = plainer(text)
        if text:
            plain = drop_outfit_talk(text, intent)
            if plain != text:
                logger.info("[模拟人生] 主动消息在描述自己的穿着，已删掉 umo=%s %s → %s", umo, text, plain)
                text = plain
        if text and not group_mode and reads_like_itinerary(text):
            logger.info("[模拟人生] 主动消息像在报日程，重写一次 umo=%s text=%s", umo, text)
            rewritten = await self._reply(umo, prompt + "\n\n【重写要求】" + ITINERARY_RETRY_NOTE, decide, names)
            if rewritten and not reads_like_itinerary(rewritten):
                text = rewritten
            elif decide:
                return ""  # she was free to stay quiet; a timetable is not worth sending
        season_slip = wrong_season(text, current_time.month) if text else ""
        if season_slip:
            logger.info("[模拟人生] 主动消息季节不对（%s），重写一次 umo=%s", season_slip, umo)
            note = f"现在是 {current_time.month} 月，你刚才写了「{season_slip}」，季节不对。按现在的季节和天气重写。"
            text = await self._reply(umo, prompt + "\n\n【重写要求】" + note, decide, names) or ""
            if text and wrong_season(text, current_time.month):
                return ""
        outside = street_scene(text) if text and home else ""
        if outside:
            logger.info("[模拟人生] 主动消息写了外面的事（%s），可她一直在家，重写一次 umo=%s text=%s", outside, umo, text)
            note = (
                f"你现在在家（{home}），这几个小时都没出门，刚才写的「{outside}」是外面的事，对不上。"
                "只说你在家里此刻真实的事。"
            )
            text = await self._reply(umo, prompt + "\n\n【重写要求】" + note, decide, names) or ""
            if text and street_scene(text):
                return ""
        hour_slip = wrong_hour(text, current_time.hour) if text else ""
        if hour_slip:
            logger.info("[模拟人生] 主动消息时间不对（%s，%s 点），重写一次 umo=%s", hour_slip, current_time.hour, umo)
            note = f"现在是 {current_time.strftime('%H:%M')}，你刚才写了「{hour_slip}」，这个时间对不上。按现在的时间重写。"
            text = await self._reply(umo, prompt + "\n\n【重写要求】" + note, decide, names) or ""
            if text and wrong_hour(text, current_time.hour):
                return ""
        threshold = 1 if asking else unanswered_count
        if text and pending and chases_unanswered(text, pending, threshold):
            logger.info("[模拟人生] 主动消息又在追问没回的话题，重写一次 umo=%s text=%s", umo, text)
            text = await self._reply(umo, prompt + "\n\n【重写要求】" + CHASE_RETRY_NOTE, decide, names)
            if text and chases_unanswered(text, pending, threshold):
                logger.info("[模拟人生] 重写后仍在追问，这次不发 umo=%s", umo)
                return ""
        if text and not group_mode and rambling(text):
            # last, on a text that passed every check above: the short version must pass them too,
            # else the first thing of the checked text is what goes out
            logger.info("[模拟人生] 主动消息像在写日记，重写一次 umo=%s text=%s", umo, text)
            rewritten = await self._reply(umo, prompt + "\n\n【重写要求】" + BRIEF_RETRY_NOTE, decide, names)
            rewritten = drop_outfit_talk(rewritten, intent) if rewritten else ""
            sound = bool(rewritten) and not (
                rambling(rewritten) or too_literary(rewritten) or reads_like_itinerary(rewritten)
                or wrong_season(rewritten, current_time.month) or wrong_hour(rewritten, current_time.hour)
                or (home and street_scene(rewritten))
                or (pending and chases_unanswered(rewritten, pending, threshold))
            )
            shorter = rewritten if sound else brief(text)
            logger.info("[模拟人生] 主动消息改短 umo=%s %s → %s", umo, text, shorter)
            text = shorter
        if text and chiming:
            text = self._sound_like_the_group(umo, text, chatter or ())
            if self._parrots(umo, text, chatter or ()):
                return ""
            found = group_voice.problems(text)
            if found:
                logger.info("[模拟人生] 群里接话像人机（%s），重写一次 umo=%s text=%s", "；".join(found), umo, text)
                note = group_voice.retry_note(text, found)
                text = await self._reply(umo, prompt + "\n\n【重写要求】" + note, decide, names)
                if text and decide and self._guessed(umo, text):
                    return ""
                text = self._sound_like_the_group(umo, text, chatter or ()) if text else ""
                still = group_voice.problems(text)
                if still:
                    logger.info("[模拟人生] 重写后还是像人机（%s），这次不接 umo=%s text=%s", "；".join(still), umo, text)
                    return ""
                if self._parrots(umo, text, chatter or ()):
                    return ""
        return text

    def _guessed(self, umo: str, text: str) -> bool:
        """She listed words she didn't get and still commented on them: stay quiet (they are looked up later)."""
        unknown = (getattr(self, "_last_unknown", None) or {}).get(umo) or []
        guessed = guessing_at(text, unknown)
        if guessed:
            logger.info("[模拟人生] 群里接话时她自己说看不懂「%s」，还在猜着接，这次不接 umo=%s text=%s", "、".join(guessed), umo, text)
        return bool(guessed)

    @staticmethod
    def _parrots(umo: str, text: str, chatter) -> bool:
        """The draft says a line of the group again (often another bot's comment): not worth a rewrite."""
        line = group_voice.echoes(text, chatter)
        if line:
            logger.info("[模拟人生] 群里接话在复述「%s」，这次不接 umo=%s text=%s", line, umo, text)
        return bool(line)

    @staticmethod
    def _sound_like_the_group(umo: str, text: str, chatter) -> str:
        """Cut an opening that only reads back what the group just said."""
        trimmed = group_voice.drop_echo_lead(text, chatter)
        if trimmed != text:
            logger.info("[模拟人生] 群里接话开头在复述群友的话，已删掉 umo=%s %s → %s", umo, text, trimmed)
        return trimmed

    def _speaker_names(self, persona: PersonaContext) -> tuple[str, ...]:
        """Her names (the setting, the persona's 「你叫…」, its id), so a "月月：" label is stripped exactly.

        Empty when neither the setting nor the persona names her: the label is then judged by its wording.
        """
        names = [her_name.configured(self.config), her_name.from_prompt(getattr(persona, "prompt", ""))]
        names = [name for name in names if name]
        if not names:
            return ()
        # 「林小雨」 is labelled 「小雨：」 too
        names += [name[-2:] for name in names if re.fullmatch(r"[一-鿿]{3,4}", name)]
        return tuple(dict.fromkeys([*names, str(getattr(persona, "id", "") or "")]))

    async def _reply(self, umo: str, prompt: str, decide: bool, names: tuple[str, ...] = ()) -> str:
        """One answer from the model, cleaned the same way whether it is a first draft or a rewrite."""
        return self._clean(umo, await self._answer(umo, prompt, decide), names)

    @staticmethod
    def _clean(umo: str, text: str, names: tuple[str, ...] = ()) -> str:
        """Drop a leading speaker label, stage directions and meta talk ("以下是…的回复：")."""
        if not text:
            return text
        from .reply_rhythm import drop_meta, drop_stage_directions, strip_speaker_label

        text = strip_speaker_label(text, names)
        if text:
            in_character = drop_meta(drop_stage_directions(text))
            if in_character != text:
                logger.info("[模拟人生] 主动消息有出戏的幕后话 umo=%s text=%s", umo, text)
                text = in_character
        return text

    async def _answer(self, umo: str, prompt: str, decide: bool) -> str:
        raw = await self._ask(umo, prompt)
        verdict = self.parse_decision(raw)
        if not verdict and _DECISION_KEY.search(raw or ""):
            # a decision object we cannot read: never send the JSON itself (nor a "silent" verdict)
            logger.info("[模拟人生] 主动消息是读不懂的决定 JSON，这次不发 umo=%s raw=%s", umo, str(raw)[:200])
            return ""
        last = getattr(self, "_last_unknown", None)
        if last is None:
            last = self._last_unknown = {}
        last[umo] = list((verdict or {}).get("unknown") or [])
        if verdict and verdict.get("unknown"):
            unknown = getattr(self, "_unknown_terms", None)
            if unknown is None:
                unknown = self._unknown_terms = {}
            unknown[umo] = list(dict.fromkeys([*unknown.get(umo, []), *verdict["unknown"]]))[:5]
        if not decide:
            # models sometimes answer in the decision format even when not asked to;
            # never send the JSON itself
            return verdict["text"] if verdict else raw
        if not verdict:
            return raw
        if verdict["decision"] != "send":
            logger.info("[模拟人生] 这次决定不开口 umo=%s 理由=%s", umo, verdict["reason"] or "无")
            return ""
        return verdict["text"].strip()

    def take_unknown_terms(self, umo: str) -> list[str]:
        """Words she said she didn't get in her last chime-in decision (cleared once read)."""
        unknown = getattr(self, "_unknown_terms", None) or {}
        return unknown.pop(umo, [])

    async def _ask(self, umo: str, prompt: str) -> str:
        provider_id = str((self.config.get("schedule_settings", {}) or {}).get("proactive_llm_provider") or "").strip()
        provider = (self.context.get_provider_by_id(provider_id) if provider_id else None) or self.context.get_using_provider()
        if not provider:
            raise RuntimeError("no chat model is configured")
        response = await model_usage.text_chat(
            provider, data_dir=self.data_dir, config=self.config, prompt=prompt, session_id=f"proactive_message::{umo}"
        )
        for name in RESPONSE_TEXT_FIELDS:
            value = getattr(response, name, None)
            if isinstance(value, str) and value.strip():
                return value.strip()
        raise RuntimeError("the model wrote an empty message")

    @staticmethod
    def parse_decision(raw: str) -> dict:
        """``{"decision": "send"|"silent", "reason", "text"}`` from the model's JSON, or ``{}``.

        Tolerates the usual slips: a trailing comma, prose after the object, a raw line
        break inside "text", full-width quotes around the keys.
        """
        text = str(raw or "")
        for data in ProactiveMessageGenerator._decision_objects(text):
            if not isinstance(data, dict):
                continue
            word = str(data.get("decision") or "").strip().lower()
            if word not in DECISION_WORDS:
                continue
            unknown = data.get("unknown") or []
            if isinstance(unknown, str):
                unknown = re.split(r"[,，、\s]+", unknown)
            if not isinstance(unknown, list):
                unknown = []
            return {
                "decision": "send" if word in SEND_WORDS else "silent",
                "reason": str(data.get("reason") or "").strip()[:120],
                "text": str(data.get("text") or "").strip(),
                "unknown": [str(term).strip() for term in unknown if isinstance(term, (str, int)) and str(term).strip()][:5],
            }
        return {}

    @staticmethod
    def _decision_objects(text: str):
        """The objects the model may have meant, most faithful first."""
        if "{" not in text and not _DECISION_KEY.search(text):
            return
        try:
            yield extract_json_object(text)  # fences, prose around, trailing commas, cut off
        except ValueError:
            pass
        lenient = json.JSONDecoder(strict=False)  # a raw line break inside a string
        for found in re.finditer(r"\{", text):
            try:
                value, _ = lenient.raw_decode(text, found.start())
            except ValueError:
                continue
            yield value
            break
        decision = _DECISION_FIELD.search(text)
        if decision:  # last resort: read the fields one by one
            yield {
                "decision": decision.group(1),
                "reason": ProactiveMessageGenerator._field(text, "reason"),
                "text": ProactiveMessageGenerator._field(text, "text"),
            }

    @staticmethod
    def _field(text: str, name: str) -> str:
        found = re.search(_FIELD.format(name=name), text, re.S)
        if not found:
            return ""
        if found.group(2) is not None:
            return found.group(2)
        try:
            return json.loads(f'"{found.group(1)}"', strict=False)
        except ValueError:
            return found.group(1)

    # ------------------------------------------------------------------ unanswered hint

    @staticmethod
    def _build_unanswered_hint(settings: dict, count: int) -> str:
        method = str(settings.get("unanswered_hint_method", "segmented") or "segmented").strip().lower()
        if method != "placeholder":
            return ProactiveMessageGenerator._parse_unanswered_hint(settings.get("unanswered_hint_template", ""), count)
        template = str(settings.get("unanswered_hint_placeholder_template", "") or "").strip()
        if not template:
            return ""
        try:
            return template.format(unanswered_count=max(0, int(count)))
        except (KeyError, IndexError, ValueError, TypeError):
            return ""

    @staticmethod
    def _parse_unanswered_hint(template: object, count: int) -> str:
        """Lines look like ``<n>: <text>``; the line with the highest ``n`` not above ``count`` wins."""
        try:
            count = max(0, int(count))
        except (TypeError, ValueError):
            count = 0
        candidates = []
        for order, line in enumerate(str(template).splitlines()):
            found = HINT_LINE.match(line)
            if found and found.group(2).strip() and int(found.group(1)) <= count:
                candidates.append((int(found.group(1)), order, found.group(2).strip()))
        return max(candidates)[2] if candidates else ""

    # ------------------------------------------------------------------ conversation history

    async def _load_history(self, umo: str) -> list | None:
        manager = self.context.conversation_manager
        conversation_id = await manager.get_curr_conversation_id(umo)
        if not conversation_id:
            return None
        conversation = await manager.get_conversation(umo, conversation_id)
        raw = getattr(conversation, "history", "[]")
        history = json.loads(raw) if isinstance(raw, str) else raw
        return history if isinstance(history, list) else None

    async def _last_exchange_at(self, umo: str) -> datetime | None:
        """When he last really said something here (not a turn standing for her own message); naive local time.

        ``None`` when the history doesn't say (no time reminders).
        """
        try:
            history = await self._load_history(umo)
        except Exception as exc:
            logger.debug("[模拟人生] 读不到聊天记录 %s: %s", umo, exc)
            return None
        for item in reversed(history or []):
            if not isinstance(item, dict) or item.get("role") != "user":
                continue
            text = str(_text_of(item.get("content", "")) or "")
            if text.lstrip().startswith((PROACTIVE_MARK, *OLDER_MARKS)):
                continue
            found = _REMINDER_TIME.search(text)
            if not found:
                return None
            try:
                return datetime.fromisoformat(f"{found.group(1)}T{int(found.group(2).split(':')[0]):02d}:{found.group(2).split(':')[1]}")
            except ValueError:
                return None
        return None

    async def _recent_history(self, umo: str, count: int) -> str:
        if count <= 0:
            return NO_HISTORY
        try:
            history = await self._load_history(umo)
            if history is None:
                return NO_HISTORY
            lines = [
                f"{item.get('role', 'unknown')}: {_text_of(item.get('content', ''))}"
                for item in history[-count:]
                if isinstance(item, dict)
            ]
            return "\n".join(lines) or NO_HISTORY
        except Exception as exc:
            logger.debug("[模拟人生] 读不到聊天记录 %s: %s", umo, exc)
            return NO_HISTORY

    async def recent_proactive_texts(self, umo: str, limit: int = 5) -> list[str]:
        """Her last few self-initiated messages, newest first."""
        if limit <= 0:
            return []
        try:
            history = await self._load_history(umo)
        except Exception as exc:  # pragma: no cover - defensive
            logger.debug("[模拟人生] 读取主动消息历史失败 %s: %s", umo, exc)
            return []
        texts: list[str] = []
        prompt_before = ""
        for item in history or []:
            if not isinstance(item, dict):
                continue
            role = item.get("role", "")
            text = str(_text_of(item.get("content", "")) or "").strip()
            if role == "user":
                prompt_before = text
            elif role == "assistant":
                if text and prompt_before.startswith((PROACTIVE_MARK, *OLDER_MARKS)):
                    texts.append(text)
                prompt_before = ""
        return texts[-limit:][::-1]

    async def recent_reply_texts(self, umo: str, limit: int = 3) -> list[str]:
        """Her last few ordinary replies (answers to his messages, not her own proactive ones), newest first."""
        if limit <= 0:
            return []
        try:
            history = await self._load_history(umo)
        except Exception as exc:  # pragma: no cover - defensive
            logger.debug("[模拟人生] 读取最近的回复失败 %s: %s", umo, exc)
            return []
        texts: list[str] = []
        prompt_before = ""
        for item in history or []:
            if not isinstance(item, dict):
                continue
            role = item.get("role", "")
            text = str(_text_of(item.get("content", "")) or "").strip()
            if role == "user":
                prompt_before = text
            elif role == "assistant":
                if text and prompt_before and not prompt_before.startswith((PROACTIVE_MARK, *OLDER_MARKS)):
                    texts.append(text)
                prompt_before = ""
        return texts[-limit:][::-1]

    async def unanswered_texts(self, umo: str, limit: int = 3) -> list[str]:
        """Her self-initiated messages after his last real message, newest first."""
        try:
            history = await self._load_history(umo)
        except Exception as exc:  # pragma: no cover - defensive
            logger.debug("[模拟人生] 读取未回复消息失败 %s: %s", umo, exc)
            return []
        tail: list[str] = []
        prompt_before = ""
        for item in history or []:
            if not isinstance(item, dict):
                continue
            role = item.get("role", "")
            text = str(_text_of(item.get("content", "")) or "").strip()
            if role == "user":
                prompt_before = text
                if not text.startswith((PROACTIVE_MARK, *OLDER_MARKS)):
                    tail = []
            elif role == "assistant":
                if text and prompt_before.startswith((PROACTIVE_MARK, *OLDER_MARKS)):
                    tail.append(text)
                prompt_before = ""
        return tail[-limit:][::-1]

    def _history_note(self, intent: str) -> str:
        template = str(self._delivery().get("proactive_history_note_template", "")).strip()
        # only why she spoke: the writing instructions appended to the intent stay out of the chat
        reason = _history_reason(intent)
        fallback = f"{PROACTIVE_MARK}\n起因：{reason}"
        if not template:
            return fallback
        try:
            note = template.format(intent=reason)
        except (KeyError, IndexError, ValueError):
            return fallback
        # the mark is how unanswered_texts / recent_proactive_texts / group recall tell her own
        # messages from his: a custom template only changes the words after it
        if note.lstrip().startswith((PROACTIVE_MARK, *OLDER_MARKS)):
            return note
        return f"{PROACTIVE_MARK}\n{note}"

    async def record_conversation(
        self, *, umo: str, persona_id: str, intent: str, assistant_text: str, now: datetime | None = None
    ) -> bool:
        """Store the proactive message in the chat history so later replies know she said it.

        ``now`` adds the time reminder AstrBot puts on every user turn, so the history (and the
        panel's recap) dates this turn by when she sent it, not by his previous message.
        """
        manager = self.context.conversation_manager
        parts = [TextPart(text=self._history_note(intent))]
        if now is not None:
            parts.append(TextPart(text=f"<system_reminder>Current datetime: {now:%Y-%m-%d %H:%M}</system_reminder>"))
        try:
            conversation_id = await manager.get_curr_conversation_id(umo) or await manager.new_conversation(
                umo, persona_id=persona_id
            )
            if not conversation_id:
                logger.warning("[模拟人生] 主动消息没记入聊天记录：新建对话失败 umo=%s", umo)
                return False
            await manager.add_message_pair(
                cid=conversation_id,
                user_message=UserMessageSegment(content=parts),
                assistant_message=AssistantMessageSegment(content=[TextPart(text=assistant_text)]),
            )
            logger.info("[模拟人生] 主动消息记入聊天记录 umo=%s conversation=%s", umo, conversation_id)
            return True
        except Exception as exc:
            logger.error("[模拟人生] 主动消息没能记入聊天记录 umo=%s: %s", umo, exc)
            return False
