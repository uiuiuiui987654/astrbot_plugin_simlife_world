"""Module-level constants and helpers shared by main.py and the plugin mixins."""

from __future__ import annotations

import functools
import re
from pathlib import Path

from astrbot.api import logger

from .. import her_name

GROUP_PRIVACY_TERMS = (
    "日程",
    "今日计划",
    "今天计划",
    "穿搭",
    "家具",
    "客厅",
    "卧室",
    "厨房",
    "阳台",
    "书房",
    "浴室",
    "健身房",
    "公司",
    "单位",
    "上班",
    "下班",
    "出门",
    "回家",
    "在家",
    "家里",
    "家中",
    "宅家",
)

GROUP_OUTPUT_TERMS = (
    "日程",
    "今日计划",
    "今天计划",
    "穿搭",
    "家具",
    "客厅",
    "卧室",
    "厨房",
    "阳台",
    "书房",
    "浴室",
    "健身房",
    "在家",
    "家里",
    "家中",
    "公司",
    "单位",
    "上班",
    "下班",
    "出门",
    "回家",
)
# of GROUP_OUTPUT_TERMS: private only when they are about her, not about the person she answers
GROUP_SELF_TERMS = frozenset(("客厅", "卧室", "厨房", "阳台", "书房", "浴室", "健身房", "在家", "家里", "家中", "公司", "单位", "上班", "下班", "出门", "回家"))

def give_intent_patterns(name: str = "") -> tuple[re.Pattern, ...]:
    """主人说要给她东西：「给你带了杯奶茶」「送条围巾给你」「（拿了杯奶茶给她）」。

    「给他」在主人嘴里几乎都是别人；「拿手机给你看」「带个朋友给你认识」也不是递东西。
    「她」只在动作描写（括号或 *…* 里）才算，由调用方用 ``_inside_narration`` 检查。
    """
    names = "|".join(re.escape(value) for value in dict.fromkeys(("你", "她", str(name or "").strip())) if value)
    return _give_intent_patterns(names)


@functools.lru_cache(maxsize=8)
def _give_intent_patterns(names: str) -> tuple[re.Pattern, ...]:
    return (
        re.compile(
            r"(?:我要|我|想|准备)?(?:拿|送|递|带)"
            rf"(?P<item>[^，。,.!?！？\s]{{0,12}}?)给(?P<to>{names})"
            r"(?!看|瞧|听|认识|尝尝?看|玩)"
        ),
        re.compile(
            rf"给(?P<to>{names})(?:拿|送|递|带)"
            r"(?!过?去|回|来|过来|了?过去)"
            r"(?P<item>[^，。,.!?！？\s]{0,12})"
        ),
    )


def _inside_narration(raw: str, index: int) -> bool:
    """Whether ``raw[index]`` sits inside an action description: （…）, (…) or *…*."""
    before = raw[:index]
    opened = max(before.rfind("（"), before.rfind("("))
    closed = max(before.rfind("）"), before.rfind(")"))
    return opened > closed or before.count("*") % 2 == 1

# 月月主动请求主人递东西：「顺手递我一下」「帮我拿条浴巾」。
GIVE_REQUEST_PATTERNS = (
    re.compile(
        r"(?P<ask>顺手|帮我|帮忙|劳驾|麻烦)?(?P<ba>把|将)?"
        r"(?P<verb>递给|拿给|送给|带给|递|拿|送|带)(?:给)?我"
        # 「带我去看海」「送我回家」「拿我开涮」「你送我的花」不是要东西
        r"(?!去|回|出|到|玩|走|逛|上|的|开涮|开玩笑|寻开心|怎么|兜风|过去)"
        r"(?P<tail>一下|下|过来|来|嘛|吧)?"
    ),
    re.compile(
        r"(?:帮我|帮忙|给我|替我)"
        r"(?:递给|拿给|送给|带给|递|拿|送|带)"
        r"(?:一下|下|点|个|条|件|杯|瓶|盒|袋|份|张|本|双|支)?"
        r"(?P<item>[^，。,.!?！？\s]{1,12})"
    ),
)

GIVE_REQUEST_NEGATED_RE = re.compile(
    r"(?:不用|别|不必|不需要|不是|没让你)[^，。,.!?！？]{0,6}"
    r"(?:递给|拿给|送给|带给|递|拿|送|带)(?:给)?我"
)

GIFT_ITEM_PREFIX_RE = re.compile(
    r"^(?:一下|下|点|个|条|件|杯|瓶|盒|袋|份|碗|盘|罐|串|块|颗|张|本|双|支|束|捧|朵|枝|箱|套)+"
    r"(?!子)"  # 「杯子」「盒子」是东西本身，不是量词
)


def _clean_gift_item(value: str) -> str:
    item = str(value or "").strip().lstrip("了着过点个些把将请")
    item = GIFT_ITEM_PREFIX_RE.sub("", item)
    item = item.strip("，。,.!?！？、 ")
    item = item.rstrip("吧啊呀哦嘛呢啦呗")
    return item


def pending_gift_note(actions: list[dict]) -> str:
    """What she knows about things he said he'd give her, told the way she'd see it.

    The panel shows these as buttons, but she lives in the house, not in the panel:
    the note never mentions windows, buttons or clicking.
    """
    gifts = [action for action in actions if (action.get("kind") or "gift") == "gift"]
    if not gifts:
        return ""
    names = []
    for action in gifts[:2]:
        label = str(action.get("label") or "")
        name = re.sub(r"^把|递给\S*$", "", label).strip()
        if name and name not in names:
            names.append(name)
    what = "、".join(names) if names and names != ["东西"] else "东西"
    return (
        f"【还没到手的东西】主人之前说要给你{what}，还没给到你手上。"
        "想提就像平常一样随口问一句（比如“你说的那个呢”），不提也行；"
        "不要说观察窗、按钮、面板、点一下这类词。"
    )


def _requested_gift_label(
    text: str,
    known_items: list[str] | None = None,
) -> str | None:
    """识别她请求递东西的回复，返回观察窗按钮文案。"""
    raw = str(text or "").strip()
    if not raw or GIVE_REQUEST_NEGATED_RE.search(raw):
        return None
    match = None
    for pattern in GIVE_REQUEST_PATTERNS:
        for candidate in pattern.finditer(raw):
            if _is_hand_over_request(raw, candidate):
                match = candidate
                break
        if match:
            break
    if not match:
        return None

    prefix_clauses = [part for part in _CLAUSE_SPLIT_RE.split(raw[: match.start()]) if part.strip()]
    near = (
        (prefix_clauses[-1] if prefix_clauses else "")
        + match.group(0)
        + _CLAUSE_SPLIT_RE.split(raw[match.end() :])[0]
    )
    for name in sorted(
        {str(item).strip() for item in (known_items or []) if str(item).strip()},
        key=len,
        reverse=True,
    ):
        if name in near:
            return f"把{name}递给{her_name.get()}"

    item = _clean_gift_item(str(match.groupdict().get("item") or ""))
    if item:
        return f"把{item}递给{her_name.get()}"

    if prefix_clauses:
        # only the clause right before the request names the thing ("浴巾在床上，顺手递我一下")
        segment = re.split(r"[把将]", prefix_clauses[-1])[-1]
        segment = _clean_gift_item(segment)
        segment = re.split(r"(?:在|放|就|正|刚|已经)", segment)[0].strip()
        segment = re.sub(r"^(?:那个|这个|那|这)", "", segment)
        segment = _clean_gift_item(segment)
        if (segment and segment not in ("月月", her_name.get(), "这边", "那边")
                and not _NOT_AN_ITEM_RE.search(segment)):
            return f"把{segment}递给{her_name.get()}"

    after = _clean_gift_item(_CLAUSE_SPLIT_RE.split(raw[match.end() :])[0])
    if after and not _NOT_AN_ITEM_RE.search(after):
        return f"把{after[:12]}递给{her_name.get()}"
    return f"把东西递给{her_name.get()}"


_CLAUSE_SPLIT_RE = re.compile(r"[，,。.!?！？；;~～…\s]+")
# pronouns and time words: "下次带我…" / "你什么时候…" are not the thing to hand over
_NOT_AN_ITEM_RE = re.compile(r"[你我他她]|什么|时候|下次|明天|今天|昨天|晚上|早上|周末|哈哈|怎么")


def _is_hand_over_request(raw: str, match: re.Match) -> bool:
    """A bare 拿/送/带 + 我 only asks for something with 帮我/顺手/把… or 一下/过来."""
    groups = match.groupdict()
    if "verb" not in groups:
        return True
    if groups.get("verb") not in ("拿", "送", "带"):
        return True
    if groups.get("ask") or groups.get("ba") or groups.get("tail") in ("一下", "过来"):
        return True
    clause = _CLAUSE_SPLIT_RE.split(raw[: match.start()])[-1]
    return bool(re.search(r"[把将]", clause))


GROUP_PRIVACY_RULE = (
    "【群聊隐私硬性规则】当前是群聊。禁止提及、暗示或解释自己的日程、"
    "今日计划、具体地点、房间、穿搭、家具和位置变化；也不要提自己正在上班、"
    "下班、出门或回家。只允许自然流露当前生理与心情。不要解释这条规则。"
)


def _group_message_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, dict):
                text = part.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "\n".join(parts)
    return ""


_GROUP_PLAN_STOPWORDS = {
    "一个",
    "一些",
    "一下",
    "一起",
    "一点",
    "没有",
    "已经",
    "现在",
    "今天",
    "明天",
    "昨天",
    "早上",
    "上午",
    "中午",
    "下午",
    "晚上",
    "时候",
    "什么",
    "怎么",
    "这个",
    "那个",
    "这些",
    "那些",
    "自己",
    "我们",
    "你们",
    "他们",
    "她们",
    "别人",
    "东西",
    "事情",
    "地方",
    "这边",
    "那边",
    "这里",
    "那里",
    "出来",
    "起来",
    "下来",
    "过来",
    "回来",
    "上去",
    "下去",
    "进去",
    "出去",
    "开始",
    "准备",
    "然后",
    "因为",
    "所以",
    "但是",
    "而且",
    "如果",
    "虽然",
    "可以",
    "需要",
    "觉得",
    "知道",
    "看到",
    "听到",
    "感觉",
    "有点",
    "比较",
    "非常",
    "特别",
    "一直",
    "还是",
    "就是",
    "不是",
    "真的",
    "其实",
    "应该",
    "可能",
    "大概",
    "简单",
    "慢慢",
    "轻轻",
    "顺手",
    "随手",
    "收拾",
    "整理",
    "活动",
    "安排",
    "计划",
    "工作",
    "生活",
    "休息",
    "睡觉",
    "起床",
    "吃饭",
    "喝水",
    "洗澡",
    "刷牙",
    "洗脸",
    "穿衣",
    "换衣",
    "出门",
    "回家",
    "在家",
    "路上",
    "房间",
    "时间",
    "天气",
    "心情",
    "身体",
    "状态",
    "样子",
    "声音",
    "味道",
    "颜色",
    "衣服",
    "鞋子",
    "袜子",
    "裤子",
    "裙子",
    "外套",
    "帽子",
    "头发",
    "眼睛",
    "嘴巴",
    "手指",
    "肩膀",
    "脖子",
    "肚子",
    "肠胃",
    "精神",
    "力气",
    "习惯",
    "节奏",
    "氛围",
}


def _group_plan_terms(plan) -> set[str]:
    """从当日计划提取群聊需要屏蔽的具体事项词。"""
    from collections import Counter

    texts: list[str] = []
    for item in getattr(plan, "timeline", None) or []:
        texts.append(str(getattr(item, "activity", "") or ""))
        texts.append(str(getattr(item, "location", "") or ""))
    outfit = getattr(plan, "outfit", None)
    if outfit is not None:
        outfit_texts = [
            str(getattr(outfit, "summary", "") or ""),
            str(getattr(outfit, "style", "") or ""),
        ]
        for outfit_item in getattr(outfit, "items", None) or []:
            outfit_texts.append(str(getattr(outfit_item, "name", "") or ""))
            outfit_texts.append(str(getattr(outfit_item, "details", "") or ""))
        for text in outfit_texts:
            if text.strip():
                texts.extend([text, text])
    counts: Counter[str] = Counter()
    for text in texts:
        for run in re.findall(r"[\u4e00-\u9fff]+", text):
            # shorter pieces ("鲸鱼", "画鲸鱼") are too common: they hid every answer about her day
            for size in (4,):
                for index in range(0, max(0, len(run) - size + 1)):
                    token = run[index : index + size]
                    if token in _GROUP_PLAN_STOPWORDS:
                        continue
                    counts[token] += 1
    return {token for token, count in counts.items() if count >= 2}


# plugin root (this file lives in <root>/core/mixins/)
PLUGIN_ROOT = Path(__file__).resolve().parents[2]


def _plugin_version() -> str:
    try:
        text = PLUGIN_ROOT.joinpath("metadata.yaml").read_text(encoding="utf-8")
        match = re.search(r"(?m)^version:\s*(\S+)", text)
        return match.group(1).strip() if match else "未知"
    except Exception:
        logger.debug("[模拟人生] _plugin_version 出错，已忽略", exc_info=True)
        return "未知"


PLUGIN_ID = "astrbot_plugin_simlife_world"

def _frontend_ui_version() -> str:
    try:
        text = (
            PLUGIN_ROOT.joinpath("views")
            .joinpath("life", "index.html")
            .read_text(encoding="utf-8")
        )
        match = re.search(r"app\.js\?v=([^\"'&<>]+)", text)
        return match.group(1).strip() if match else "未知"
    except Exception:
        logger.debug("[模拟人生] _frontend_ui_version 出错，已忽略", exc_info=True)
        return "未知"
