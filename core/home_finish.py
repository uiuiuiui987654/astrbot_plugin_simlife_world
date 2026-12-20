"""The colour and pattern of a piece of furniture, a wall or a floor, from the words she used.

「把床单换成浅蓝色条纹的」「卧室的墙刷成奶白色」「客厅换成木地板」 have to end up as something the
panel can show: a colour (hex), a pattern (plain, stripes, plaid, dots, flowers) and, for floors,
what they are made of. Words that name neither (「换成新买的那套」) stay a note on the piece and
change nothing that is drawn.
"""

from __future__ import annotations

import colorsys
import re
from typing import Any

# longest names first when matching: 「牛油果绿」 before 「绿」, 「奶白」 before 「白」
COLORS: dict[str, str] = {
    # whites and creams
    "奶白": "#f6efe2", "米白": "#f1e9da", "乳白": "#f7f2e8", "象牙白": "#f5eedc", "象牙": "#f5eedc",
    "奶油": "#f3e6c8", "奶茶": "#d8bfa3", "燕麦": "#ddd0b8", "米色": "#e6d8bd", "米黄": "#ecdcae",
    "杏色": "#f0d5b5", "香槟": "#e8d5ae", "白": "#f8f6f1",
    # greys and blacks
    "浅灰": "#d6d6d2", "深灰": "#6c6e72", "炭灰": "#55575b", "银灰": "#c2c6c9", "蓝灰": "#8e9eae",
    "烟灰": "#a9a8a6", "雾霾灰": "#b3b5b8", "灰": "#a3a5a6", "黑": "#3a3a3d", "炭黑": "#333336",
    # blues
    "浅蓝": "#bcd8ee", "淡蓝": "#cfe3f1", "天蓝": "#9cc9ea", "雾蓝": "#a3b9cc", "雾霾蓝": "#93a9c0",
    "湖蓝": "#6fb3d2", "海蓝": "#4f8fc0", "宝蓝": "#3f62b5", "藏蓝": "#34496e", "深蓝": "#34507c",
    "藏青": "#2f4466", "牛仔蓝": "#5f7fa8", "克莱因蓝": "#2a44b0", "婴儿蓝": "#c5def2", "蓝": "#7fa9d6",
    # greens
    "浅绿": "#c9dfc0", "淡绿": "#d6e7cd", "薄荷绿": "#b8e0cf", "薄荷": "#b8e0cf", "牛油果绿": "#b7c58b",
    "抹茶绿": "#b3c48f", "抹茶": "#b3c48f", "豆绿": "#a9c29a", "橄榄绿": "#8a9462", "墨绿": "#3f5f4f",
    "深绿": "#46705a", "军绿": "#6b7552", "草绿": "#8fbf6f", "鼠尾草绿": "#a8b89d", "灰绿": "#a8b89d",
    "青绿": "#6fb5a6", "绿": "#8fb98a",
    # yellows and oranges
    "鹅黄": "#f6e39a", "淡黄": "#f7ecb5", "浅黄": "#f7ecb5", "奶黄": "#f6e6ad", "柠檬黄": "#f2de62",
    "姜黄": "#dba63f", "土黄": "#c9a35c", "金": "#d9b65c", "黄": "#f0d264", "橘": "#f0a35e",
    "橙": "#f0a35e", "杏橙": "#f2b98a", "珊瑚": "#f08f7c",
    # reds and pinks
    "浅粉": "#f6d5d9", "淡粉": "#f8dfe2", "樱花粉": "#f6c9d3", "樱粉": "#f6c9d3", "裸粉": "#e8c4bd",
    "藕粉": "#e3c1c4", "玫瑰粉": "#e79aa9", "桃粉": "#f4b3ad", "蜜桃": "#f6bfa6", "脏粉": "#d9a9a9",
    "粉": "#f2b8c2", "酒红": "#7d2f3f", "枣红": "#8c3a3a", "砖红": "#b5573f", "玫红": "#d6457a",
    "大红": "#d0393b", "正红": "#d0393b", "红": "#d9585a",
    # purples
    "浅紫": "#dccde8", "淡紫": "#e3d7ec", "香芋紫": "#c9b3d9", "香芋": "#c9b3d9", "薰衣草紫": "#b9a6dc",
    "薰衣草": "#b9a6dc", "丁香紫": "#c7b0d6", "葡萄紫": "#6c4a86", "深紫": "#5a4378", "紫": "#b59ad0",
    # browns
    "浅棕": "#c9a57c", "深棕": "#6b4a36", "咖啡": "#7a5a45", "咖色": "#7a5a45", "焦糖": "#b8743f",
    "驼色": "#c49a6c", "卡其": "#c8b089", "栗色": "#7d4f3a", "胡桃": "#6e4d3a", "原木": "#d9bd94",
    "棕": "#9a6f52", "褐": "#84604a",
    # teal
    "青": "#6fb5b5", "蓝绿": "#5fa5a0", "孔雀蓝": "#2f8a9a", "蒂芙尼蓝": "#8fd6cf",
}
_BY_LENGTH = sorted(COLORS, key=len, reverse=True)
_ALSO_THINGS = frozenset(
    "咖啡 薄荷 抹茶 奶茶 香槟 薰衣草 珊瑚 焦糖 原木 胡桃 象牙 香芋 蜜桃 燕麦 奶油".split()
)
# a one-character colour needs something that says it is a colour: 「白色」「蓝的」「刷成灰」, not 「白天」「红烧」
_SHORT = re.compile(r"(?P<mod>[浅淡深暗亮]?)(?P<name>[白灰黑蓝绿黄橘橙粉红紫棕褐青金])(?:色|的|白|底|调|$|[，,。\s条格碎波纯])")

PATTERNS: tuple[tuple[str, tuple[str, ...], str], ...] = (
    ("stripes", ("条纹", "竖条", "横条", "条子", "细条"), "条纹"),
    ("plaid", ("格子", "格纹", "方格", "棋盘格", "千鸟格"), "格子"),
    ("dots", ("波点", "圆点", "点点", "星星", "小星星"), "波点"),
    ("floral", ("碎花", "小花", "印花", "花朵", "樱花图案", "花纹"), "碎花"),
    ("plain", ("纯色", "素色", "净色"), "纯色"),
)

FLOORS: tuple[tuple[str, tuple[str, ...], str], ...] = (
    ("wood", ("木地板", "实木", "原木", "木纹", "木头", "复合地板"), "木地板"),
    ("tile", ("瓷砖", "地砖", "大理石", "石材", "水磨石"), "瓷砖"),
    ("carpet", ("地毯", "毛毯", "绒毯", "满铺"), "地毯"),
    ("concrete", ("水泥", "微水泥", "清水混凝土", "混凝土"), "水泥地"),
    ("deck", ("防腐木", "甲板", "户外木"), "防腐木"),
)


def _shade(color: str, modifier: str) -> str:
    """``color`` lighter (浅/淡/亮) or darker (深/暗)."""
    if not modifier:
        return color
    r, g, b = (int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    hue, light, sat = colorsys.rgb_to_hls(r, g, b)
    light = min(0.93, light + (1 - light) * 0.5) if modifier in "浅淡亮" else max(0.2, light * 0.6)
    if modifier in "浅淡":
        sat *= 0.85
    r, g, b = colorsys.hls_to_rgb(hue, light, sat)
    return "#" + "".join(f"{round(max(0, min(1, v)) * 255):02x}" for v in (r, g, b))


def color_of(content: str) -> tuple[str, str]:
    """``(hex, name)`` of the colour ``content`` names, or ``("", "")``."""
    text = str(content or "")
    for name in _BY_LENGTH:
        if len(name) < 2:
            continue
        at = text.find(name)
        if at < 0:
            continue
        rest = text[at + len(name):]
        # 「咖啡色的沙发套」 is a colour, 「咖啡机」「薄荷糖」「原木风」 are not
        if name in _ALSO_THINGS and rest and not rest.startswith(("色", "系", "调", "的")):
            continue
        return COLORS[name], name if name.endswith("色") else name + "色"
    found = _SHORT.search(text)
    if found:
        base = COLORS[found.group("name")]
        modifier = found.group("mod")
        return _shade(base, modifier), f"{modifier}{found.group('name')}色"
    return "", ""


def pattern_of(content: str) -> tuple[str, str]:
    text = str(content or "")
    for key, words, name in PATTERNS:
        if any(word in text for word in words):
            return key, name
    return "", ""


def floor_of(content: str) -> tuple[str, str]:
    """What a floor is made of when ``content`` says so (「换成木地板」), else ``("", "")``."""
    text = str(content or "")
    for key, words, name in FLOORS:
        if any(word in text for word in words):
            return key, name
    return "", ""


def describe(content: str, *, floor: bool = False) -> dict[str, Any]:
    """What can be drawn of ``content``: ``color``, ``pattern`` and (for a floor) ``kind``; empty when nothing can."""
    text = " ".join(str(content or "").split())
    look: dict[str, Any] = {}
    color, color_name = color_of(text)
    if color:
        look["color"], look["color_name"] = color, color_name
    pattern, pattern_name = pattern_of(text)
    if pattern and pattern != "plain":
        look["pattern"], look["pattern_name"] = pattern, pattern_name
    if floor:
        kind, kind_name = floor_of(text)
        if kind:
            look["kind"], look["kind_name"] = kind, kind_name
    return look


def visible(look: Any) -> bool:
    """Whether the panel draws anything different for this look."""
    return isinstance(look, dict) and bool(look.get("color") or look.get("pattern") or look.get("kind"))
