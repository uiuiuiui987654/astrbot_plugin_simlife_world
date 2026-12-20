"""What she is wearing today, as drawing tags.

The day's outfit comes as items by category (hairstyle, top, bottom, shoes ...), each with a
Chinese name like "雾霾蓝高领针织衫" and a line of details. Each garment is translated on its
own, with its colour: "dusty blue turtleneck sweater". The details are never read — they are
chat for the owner ("跟睡衣鲸鱼主题呼应", "配浅色裙装不显痕") and used to add pajamas and
dresses she was not wearing.

At home she has taken off her coat, shoes, hat and bag; outside she has them all.
"""

from __future__ import annotations

import re
from typing import Any

# longest first: "白紫" before "白", "雾霾蓝" before "蓝"
COLORS = (
    ("浅灰紫", "light greyish purple"), ("雾霾蓝", "dusty blue"), ("牛仔蓝", "denim blue"), ("象牙白", "ivory"),
    ("白紫", "white and lavender"), ("粉紫", "pink and purple"), ("紫灰", "purple-grey"), ("灰紫", "greyish purple"),
    ("奶白", "cream white"), ("米白", "off-white"), ("米色", "beige"), ("浅杏", "apricot"), ("杏色", "apricot"),
    ("深蓝", "dark blue"), ("藏蓝", "navy blue"), ("藏青", "navy blue"), ("浅蓝", "light blue"), ("天蓝", "sky blue"),
    ("浅紫", "light purple"), ("淡紫", "light purple"), ("雾紫", "dusty lavender"), ("藕荷", "pale lilac"),
    ("深紫", "dark purple"), ("烟灰", "smoke grey"), ("雾灰", "misty grey"), ("浅灰", "light grey"), ("深灰", "dark grey"),
    ("焦糖", "caramel brown"), ("深棕", "dark brown"), ("浅棕", "light brown"), ("咖啡色", "coffee brown"),
    ("卡其", "khaki"), ("驼色", "camel"), ("酒红", "wine red"), ("浅粉", "light pink"), ("鹅黄", "pale yellow"),
    ("墨绿", "dark green"), ("薄荷", "mint green"), ("蓝", "blue"), ("白", "white"), ("紫", "purple"), ("灰", "grey"),
    ("棕", "brown"), ("粉", "pink"), ("红", "red"), ("橙", "orange"), ("黄", "yellow"), ("绿", "green"), ("黑", "black"),
    ("银", "silver"), ("金", "gold"),
)
PATTERNS = (
    ("格纹", "plaid"), ("格子", "plaid"), ("细格", "plaid"), ("条纹", "striped"), ("波点", "polka dot"), ("碎花", "floral"),
    ("蕾丝", "lace"), ("珍珠", "pearl"),
)

# each table: specific names first
TOPS = (
    (("女仆裙", "女仆装"), "frilly maid dress"),
    (("高领",), "turtleneck sweater"),
    (("开衫",), "cardigan"),
    (("连帽卫衣", "连帽运动卫衣"), "hoodie"),
    (("卫衣",), "sweatshirt"),
    (("针织短袖", "短袖针织"), "short-sleeve knit top"),
    (("针织", "毛衣"), "knit sweater"),
    (("衬衫", "衬衣"), "collared shirt"),
    (("T恤", "t恤", "短袖"), "t-shirt"),
    (("吊带",), "camisole"),
    (("背心",), "tank top"),
    (("上衣",), "top"),
)
OUTERWEAR = (
    (("风衣",), "trench coat"),
    (("羽绒",), "down jacket"),
    (("大衣",), "coat"),
    (("西装", "西服"), "blazer"),
    (("开衫",), "cardigan"),
    (("连帽", "卫衣外套"), "hooded jacket"),
    (("运动外套",), "track jacket"),
    (("外套", "夹克"), "jacket"),
)
BOTTOMS = (
    (("内衬", "安全裤", "打底裤"), ""),
    (("背带裙",), "pinafore dress"),
    (("连衣裙",), "dress"),
    (("百褶",), "pleated skirt"),
    (("短裙",), "miniskirt"),
    (("中裙", "长裙", "半身裙", "半裙"), "midi skirt"),
    (("裙",), "skirt"),
    (("牛仔裤",), "jeans"),
    (("短裤",), "shorts"),
    (("运动裤", "束脚"), "jogger pants"),
    (("阔腿",), "wide-leg pants"),
    (("直筒",), "straight-leg pants"),
    (("裤",), "pants"),
)
UNDERLAYER = re.compile("内衬|安全裤|打底裤")
DRESSES = (
    (("背带裙",), "pinafore dress"),
    (("针织连衣裙",), "knit dress"),
    (("睡裙",), "nightgown"),
    (("连衣裙", "裙"), "dress"),
)
LEGWEAR = (
    (("连裤袜", "腿袜", "丝袜"), "pantyhose"),
    (("过膝",), "thighhighs"),
    (("短袜",), "ankle socks"),
    (("袜",), "socks"),
)
SHOES = (
    (("乐福",), "loafers"),
    (("玛丽珍",), "mary janes"),
    (("高跟",), "high heels"),
    (("浅口", "单鞋", "平底"), "flats"),
    (("帆布鞋",), "canvas sneakers"),
    (("跑鞋", "运动鞋", "休闲鞋"), "sneakers"),
    (("靴",), "boots"),
    (("凉鞋",), "sandals"),
    (("拖鞋",), "slippers"),
    (("鞋",), "shoes"),
)
HAIR = (
    (("高马尾",), "high ponytail"),
    (("低马尾",), "low ponytail"),
    (("双马尾",), "twintails"),
    (("马尾",), "ponytail"),
    (("侧辫",), "side braid"),
    (("麻花辫", "辫"), "braid"),
    (("低髻", "发髻", "丸子", "盘发"), "hair bun"),
    (("半扎", "半挽"), "half updo"),
    (("披散", "披肩", "垂落", "垂到", "散着"), "hair down"),
)
HEADWEAR = (
    (("贝雷帽",), "beret"),
    (("发带",), "hairband"),
    (("蝴蝶结",), "hair bow"),
    (("发夹", "发卡"), "hair clip"),
    (("帽",), "hat"),
)
ACCESSORIES = (
    (("项链",), "necklace"),
    (("耳坠", "耳环", "耳线", "耳钉"), "earrings"),
    (("手链", "手镯"), "bracelet"),
    (("眼镜",), "round glasses"),
    (("围巾",), "scarf"),
    (("发夹", "发卡"), "hair clip"),
    (("手表",), "wristwatch"),
)
BAGS = (
    (("托特",), "tote bag"),
    (("双肩", "背包"), "backpack"),
    (("斜挎", "挎包"), "crossbody bag"),
    (("包",), "handbag"),
)

# nobody sees these in a photo; makeup and perfume would only add noise
NEVER = frozenset({"underwear", "underpants", "makeup", "fragrance", "other"})
# taken off at the door
OUTSIDE_ONLY = frozenset({"outerwear", "shoes", "bag"})
INDOOR_HEADWEAR = frozenset({"hairband", "hair bow", "hair clip"})
INDOOR_ACCESSORIES = frozenset({"necklace", "earrings", "bracelet", "round glasses", "hair clip", "wristwatch"})
SPORTY = ("运动", "跑步", "健身", "瑜伽")


def color_of(name: str) -> str:
    """The first colour named in ``name``, in English ("雾霾蓝高领针织衫" -> "dusty blue")."""
    text = str(name or "")
    best = (len(text) + 1, "")
    for word, english in COLORS:
        at = text.find(word)
        if at != -1 and at < best[0]:
            best = (at, english)
    return best[1]


def _pattern_of(name: str) -> str:
    return next((english for word, english in PATTERNS if word in str(name or "")), "")


def _lookup(name: str, table: tuple) -> str | None:
    """The garment ``name`` is, ``""`` for one that is never drawn, ``None`` when not in the table."""
    for words, english in table:
        if any(word in name for word in words):
            return english
    return None


def _tag(name: str, table: tuple, *, colored: bool = True, lookup_name: str | None = None) -> str:
    garment = _lookup(name if lookup_name is None else lookup_name, table)
    if not garment:
        return ""
    parts = [color_of(name) if colored else "", _pattern_of(name), garment]
    if "maid dress" in garment and not parts[0]:
        parts[0] = "white and lavender"
    return " ".join(part for part in parts if part)


def _accessories(name: str) -> list[tuple[str, str]]:
    """``(tag, plain name)`` for each thing in an accessory line ("细银项链与耳鳍旁小发夹" holds two)."""
    found: list[tuple[str, str]] = []
    for piece in re.split(r"[与和、及，,]", str(name or "")):
        plain = _lookup(piece, ACCESSORIES)
        tag = _tag(piece, ACCESSORIES)
        if tag and plain and all(tag != other for other, _ in found):
            found.append((tag, plain))
    return found


def _items(state: dict[str, Any]) -> list[dict[str, str]]:
    outfit = state.get("outfit") if isinstance(state.get("outfit"), dict) else {}
    result = []
    for item in outfit.get("items") or []:
        if isinstance(item, dict) and str(item.get("name") or "").strip():
            result.append({"category": str(item.get("category") or "").strip().lower(), "name": str(item["name"]).strip()})
    return result


def has_items(state: dict[str, Any]) -> bool:
    return any(item["category"] not in NEVER for item in _items(state))


def is_sporty(state: dict[str, Any]) -> bool:
    """Today's clothes are already workout clothes (a sweatshirt and jogger pants day)."""
    return any(
        item["category"] in ("top", "bottom") and any(word in item["name"] for word in SPORTY)
        for item in _items(state)
    )


def outfit_tags(state: dict[str, Any], *, at_home: bool, workout: bool = False) -> list[str]:
    """Hair, clothes, legwear, shoes and a few accessories, in that order; ``[]`` without structured items."""
    hair: list[str] = []
    clothes: list[str] = []
    legs: list[str] = []
    feet: list[str] = []
    extras: list[str] = []
    bag = ""
    for item in _items(state):
        category, name = item["category"], item["name"]
        if category in NEVER or (at_home and category in OUTSIDE_ONLY) or (workout and category in ("outerwear", "bag", "accessory", "headwear")):
            continue
        if category == "hairstyle":
            for words, english in HAIR:
                if any(word in name for word in words) and english not in hair:
                    hair.append(english)
                    break
            if "低髻" in name and "half updo" not in hair and ("半挽" in name or "半扎" in name):
                hair.append("half updo")
            if "蝴蝶结" in name:
                extras.append((color_of(name.split("配")[-1]) + " hair bow").strip())
        elif category == "headwear":
            tag = _tag(name, HEADWEAR)
            plain = _lookup(name, HEADWEAR)
            if tag and (not at_home or plain in INDOOR_HEADWEAR):
                extras.append(tag)
        elif category == "top":
            tag = _tag(name, TOPS) or _tag(name, OUTERWEAR)
            if tag:
                clothes.append(tag)
        elif category == "dress":
            tag = _tag(name, DRESSES)
            if tag:
                clothes.insert(0, tag)
        elif category == "bottom":
            # 「浅紫带内衬百褶短裙」是裙子；只有单独一件安全裤/打底裤才不画
            tag = _tag(name, BOTTOMS, lookup_name=UNDERLAYER.sub("", name))
            if tag:
                clothes.append(tag)
        elif category == "outerwear":
            tag = _tag(name, OUTERWEAR)
            if tag:
                clothes.append(tag)
        elif category == "legwear":
            tag = _tag(name, LEGWEAR)
            if tag:
                legs.append(tag)
        elif category == "shoes":
            tag = _tag(name, SHOES)
            if tag:
                feet.append(tag)
        elif category == "accessory":
            for tag, plain in _accessories(name):
                if at_home and plain not in INDOOR_ACCESSORIES:
                    continue
                extras.append(tag)
        elif category == "bag" and not bag:
            bag = _tag(name, BAGS)
    if not clothes:
        return []
    if at_home and not workout:
        feet = ["indoor slippers"]
    tags: list[str] = []
    for tag in hair + clothes + legs[:1] + feet[:1] + extras[:3] + ([bag] if bag else []):
        if tag and tag not in tags:
            tags.append(tag)
    return tags


def wears_pants(tags: list[str]) -> bool:
    text = " ".join(tags)
    return any(word in text for word in ("pants", "jeans", "shorts")) and not any(word in text for word in ("skirt", "dress"))
