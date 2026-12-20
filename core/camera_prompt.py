"""Prompt building for the camera: English scene / outfit / pose wording from the life state.

Pure functions only — no network. ``camera_photo`` sends the prompts to the drawing API.
"""

from __future__ import annotations

import logging
import re
from typing import Any

logger = logging.getLogger("astrbot")

COMFY_PROXY_URL = "http://127.0.0.1:8189/v1/images/generations"

DEFAULT_STYLE_PROMPT = (
    "masterpiece, best quality, anime illustration, clean linework, "
    "soft colors, detailed background, no text, no watermark"
)
DEFAULT_CHARACTER = "yueyue"
DEFAULT_CHARACTER_PROMPT = (
    "1girl, solo, long silver-white hair, lavender gradient hair, purple eyes, "
    "whale-fin ear ornaments, whale tail, pale skin, detailed hair"
)

ANIME_STYLE = (
    "masterpiece, best quality, anime illustration, 1girl, solo, yueyue, "
    "long silver-white hair, lavender gradient hair, purple eyes, "
    "whale-fin ear ornaments, whale tail, pale skin, detailed hair, "
    "clean linework, soft colors, detailed background, "
    "no text, no watermark"
)

DEFAULT_NEGATIVE_PROMPT = (
    "lowres, {bad}, error, fewer, extra, missing, worst quality, "
    "jpeg artifacts, bad quality, watermark, unfinished, displeasing, "
    "chromatic aberration, signature, extra digits, artistic error, "
    "username, scan, [abstract]"
)


def camera_settings(config: Any) -> dict[str, Any]:
    if not isinstance(config, dict):
        return {}
    section = config.get("camera_settings")
    return section if isinstance(section, dict) else {}


def compose_style_prompt(settings: dict[str, Any]) -> str:
    """Build the drawing-model prompt from the three user-facing pieces."""
    style = str(settings.get("style_prompt") or DEFAULT_STYLE_PROMPT).strip()
    character = str(settings.get("character") or DEFAULT_CHARACTER).strip()
    character_prompt = str(
        settings.get("character_prompt") or DEFAULT_CHARACTER_PROMPT
    ).strip()
    return ", ".join(
        part for part in (style, character, character_prompt) if part
    )

ROOM_EN = {
    "卧室": "bedroom",
    "主卧": "bedroom",
    "次卧": "bedroom",
    "厨房": "kitchen",
    "客厅": "living room",
    "书房": "study",
    "餐厅": "dining room",
    "浴室": "bathroom",
    "卫生间": "bathroom",
    "露台": "terrace",
    "阳台": "balcony",
    "健身房": "home gym",
    "健身室": "home gym",
    "画室": "art studio",
    "衣帽间": "walk-in closet",
    "影音室": "home theater",
    "楼梯厅": "stair hall",
    "玄关": "entryway",
    "洗衣房": "laundry room",
    "走廊": "hallway",
}

ROOM_ENV_EN = {
    "bedroom": "bed with a rumpled duvet, wooden nightstand, warm bedside lamp, bookshelf",
    "kitchen": "kitchen table, wooden cabinets, warm ceiling lamp",
    "living room": "sofa, coffee table, warm floor lamp",
    "study": "desk, bookshelf, warm desk lamp",
    "dining room": "dining table, wooden chairs, warm pendant lamp",
    "bathroom": "clean bathroom, soft warm light",
    "terrace": "metal railing, potted plants, open sky",
    "balcony": "metal railing, potted plants, open sky",
    "home gym": "yoga mat, fitness mirror, dumbbells, treadmill, gym equipment",
    "art studio": "easel, paint cart, canvases, wooden floor",
    "walk-in closet": "wardrobe rail, shelves, full-length mirror",
    "home theater": "screen, sofa, popcorn machine",
    "stair hall": "staircase, handrail, entry shelf",
    "entryway": "shoe cabinet, key tray, front door",
}

OUTDOOR_SCENES = {
    "cafe": ("cozy cafe", "wooden tables, coffee cups, warm pendant lights, window seats"),
    "park": ("green park", "trees, walking path, benches, sunlight through leaves"),
    "bookstore": ("bookstore", "tall bookshelves, warm reading lamps, quiet aisles"),
    "museum": ("art museum", "white gallery walls, framed paintings, polished floor"),
    "cinema": ("cinema", "movie posters, marquee lights, popcorn stand"),
    "beach": ("seaside beach", "sand, ocean waves, blue sky, distant horizon"),
    "mall": ("shopping mall", "glass storefronts, escalators, bright atrium"),
    "office": ("modern office", "desks, monitors, glass windows, city view"),
    "street": ("old street", "stone pavement, shop signs, potted plants"),
    "food": ("canteen", "serving counter, tables, trays of food"),
    "supermarket": ("supermarket", "product aisles, shopping cart, bright ceiling lights"),
    "grocery": ("small grocery store", "shelves of snacks and drinks, wooden counter"),
    "market": ("bustling food market", "market stalls, produce baskets, warm daylight"),
    "nightmarket": ("night market", "glowing lanterns, food stalls, crowded street"),
    "station": ("train station", "platform, railway tracks, departure board"),
    "airport": ("airport terminal", "check-in counters, large windows, departure boards"),
    "hotel": ("hotel lobby", "reception desk, lounge sofas, warm lamps"),
    "travel": ("unfamiliar city", "foreign street, signs, distant buildings"),
    "temple": ("shrine", "torii gate, stone steps, lanterns, old trees"),
    "onsen": ("hot spring ryokan", "steaming bath, wooden deck, mountains"),
    "harbor": ("harbor", "boats, sea wind, railings, distant water"),
    "mountain": ("mountain trail", "trees, rocky path, misty peaks"),
    "izakaya": ("izakaya", "counter seats, warm lanterns, bottles on shelves"),
    "transit": ("on the way", "moving train or bus interior, window view of the city"),
    "botanical": ("botanical garden", "greenhouse, tropical plants, glass roof"),
    "riverside": ("riverside walkway", "river, railing, trees, footpath"),
    "lakeside": ("lakeside", "calm lake, distant mountains, wooden pier"),
    "campsite": ("campsite", "tent, campfire, pine trees, open sky"),
    "amusement": ("amusement park", "ferris wheel, colorful rides, park path"),
    "flower_shop": ("flower shop", "bouquets, buckets of flowers, wooden shelves"),
    "bakery": ("bakery", "bread shelves, warm oven light, pastry counter"),
    "library": ("library", "tall bookshelves, reading tables, green desk lamps"),
    "generic": ("city street", "shops, street lamps, trees, passing people"),
}

ACTIVITY_EN = (
    # what the schedule really writes: "在画室用数位屏勾线稿", "给水族箱喂鱼", "选一张黑胶听"
    ("线稿", "drawing line art on a pen display"),
    ("数位屏", "drawing on a pen display"),
    ("数位板", "drawing on a drawing tablet"),
    ("画水彩", "painting with watercolors"),
    ("画画", "drawing"),
    ("绘画", "drawing"),
    ("速写", "sketching"),
    ("喂鱼", "feeding the fish in the aquarium"),
    ("黑胶", "listening to a vinyl record"),
    ("唱片", "listening to a vinyl record"),
    ("浇水", "watering the potted plants"),
    ("洗碗", "washing the dishes"),
    ("收拾厨房", "tidying the kitchen"),
    ("手账", "writing in a journal"),
    ("搭配", "picking an outfit in front of the mirror"),
    ("首饰", "picking an outfit in front of the mirror"),
    ("跑步机", "jogging on a treadmill"),
    ("慢跑", "jogging"),
    ("核心训练", "doing core exercises"),
    ("纪录片", "watching a documentary"),
    ("文艺片", "watching a movie"),
    ("电影", "watching a movie"),
    ("看剧", "watching a drama"),
    ("追剧", "watching a drama"),
    ("骑单车", "riding a bicycle"),
    ("骑车", "riding a bicycle"),
    ("采购", "shopping for groceries"),
    ("挑书", "browsing books"),
    ("闲聊", "chatting"),
    ("泡澡", "soaking in a warm bath"),
    ("泡浴", "soaking in a warm bath"),
    ("淋浴", "taking a shower"),
    ("洗澡", "taking a shower"),
    ("沐浴", "taking a bath"),
    ("教程", "sitting at the desk studying a tutorial and organizing notes"),
    ("笔记", "sitting at the desk studying a tutorial and organizing notes"),
    ("复习", "reviewing notes at the desk"),
    ("学习", "studying at the desk"),
    ("平板支撑", "doing a plank"),
    ("瑜伽", "doing yoga"),
    ("拉伸", "stretching"),
    ("看书", "reading a book"),
    ("阅读", "reading a book"),
    ("读书", "reading a book"),
    ("摘抄", "writing notes in a notebook"),
    ("写字", "writing"),
    ("做饭", "cooking"),
    ("吃饭", "eating a meal"),
    ("喝咖啡", "drinking coffee"),
    ("喝茶", "drinking tea"),
    ("午睡", "taking a nap"),
    ("小睡", "taking a nap"),
    ("打盹", "dozing off"),
    ("睡觉", "sleeping"),
    ("休息", "resting"),
    ("听音乐", "listening to music"),
    ("刷手机", "using a smartphone"),
    ("玩手机", "using a smartphone"),
    ("护肤", "doing skincare"),
    ("梳头", "brushing her hair"),
    ("换衣服", "changing clothes"),
    ("发呆", "spacing out"),
    ("撑伞", "walking home in the rain, holding an umbrella"),
    ("步行", "walking along the street"),
    ("走回家", "walking home along the street"),
    ("路上", "on the way"),
    ("散步", "taking a walk"),
)

OUTFIT_EN = (
    ("睡衣", "white and lavender whale-print pajama set with collared top and long pants, whale-shaped slippers"),
    ("睡裙", "white and lavender sleep dress, barefoot"),
    ("女仆", "white and lavender frilly maid dress"),
    ("卫衣", "oversized hoodie and casual pants"),
    ("毛衣", "cozy knit sweater and skirt"),
    ("校服", "school uniform"),
    ("和服", "kimono"),
    ("汉服", "hanfu"),
    ("旗袍", "qipao"),
    ("风衣", "light grey thin trench coat"),
    ("薄外套", "lightweight cropped color-block jacket"),
    ("外套", "light outerwear jacket"),
    ("直筒休闲裤", "straight-leg long casual pants"),
    ("休闲裤", "long casual pants"),
    ("直筒裤", "straight-leg trousers"),
    ("长裤", "long pants"),
    ("牛仔裤", "jeans"),
    ("短裤", "casual shorts"),
    ("针织", "cozy knit top"),
    ("短袖", "short-sleeve top"),
    ("拼色", "color-block"),
    ("百褶", "pleated skirt"),
    ("半身裙", "pleated midi skirt"),
    ("短袜", "white ankle socks"),
    ("袜", "white ankle socks"),
    ("单鞋", "pale purple low-heel shoes"),
    ("运动鞋", "white sneakers"),
    ("鞋", "pale purple low-heel shoes"),
    ("项链", "thin silver necklace"),
    ("发夹", "lavender hair clip"),
    ("斜挎包", "small crossbody bag"),
    ("包", "small white handbag"),
    ("裙", "casual dress"),
    ("衬衫", "casual shirt"),
    ("运动服", "sportswear"),
)


_COOKING = re.compile(r"做饭|烹饪|下厨|烘焙|炒|煮|炖|煎个|煎蛋|熬粥|熬汤|烤吐司|热剩菜|热一热|食材：|做法：")
_EATING = re.compile(r"吃饭|用餐|早餐|午餐|晚餐|早饭|午饭|晚饭|(?<![好小])吃|喝(?:茶|咖啡|牛奶|汤|粥|水|奶茶)")


def _is_cooking(activity: Any) -> bool:
    """ "做小米粥配咸鸭蛋（食材：…；做法：…）" is cooking, though it never says 做饭."""
    return bool(_COOKING.search(str(activity or "")))


def _is_eating(activity: Any) -> bool:
    """Eating or drinking — not "茶几", which made every scene by the coffee table a meal."""
    text = str(activity or "")
    return not _is_cooking(text) and bool(_EATING.search(text))


def _english_activity(activity: str) -> str:
    """What she is doing, or ``""`` — the pose says it then, and "relaxing at home" was wrong outdoors."""
    text = str(activity or "")
    if _is_cooking(text):
        return "cooking"
    # the thing named first is what she is mainly doing ("做一组核心训练，累了就躺平听黑胶")
    found = [(text.find(key), index, value) for index, (key, value) in enumerate(ACTIVITY_EN) if key in text]
    if found:
        return min(found)[2]
    if _is_eating(text):
        return "eating a meal"
    return ""


# "运动活力风搭配", "记录今天的运动量", "看运动纪录片" are not exercise
_WORKOUT = re.compile(r"拉伸|伸展|拉筋|瑜伽|跑步机|慢跑|晨跑|夜跑|跑步|锻炼|核心训练|平板支撑|力量训练|跳绳|健身操|做运动|深蹲|仰卧起坐")


def _is_workout(state: dict[str, Any]) -> bool:
    now = state.get("now") if isinstance(state.get("now"), dict) else {}
    return bool(_WORKOUT.search(str(now.get("activity") or "")))


def _is_bathing(state: dict[str, Any]) -> bool:
    now = state.get("now") if isinstance(state.get("now"), dict) else {}
    raw = " ".join(
        [
            str(now.get("activity") or ""),
            str(now.get("state") or ""),
        ]
    )
    return any(
        word in raw
        for word in ("泡澡", "泡浴", "洗澡", "淋浴", "沐浴", "浴缸", "浴盐")
    )


def _sleepwear(state: dict[str, Any], text: str, *, in_bed: bool) -> str:
    """Her pajamas; the schedule often says which ("鲸鱼连帽睡衣裹着被子")."""
    now = state.get("now") if isinstance(state.get("now"), dict) else {}
    said = f"{now.get('activity') or ''} {text}"
    if "睡裙" in said:
        wear = "white and lavender nightgown"
    elif "连帽睡衣" in said:
        wear = "white and lavender hooded whale pajamas"
    else:
        wear = "white and lavender whale-print pajamas, collared pajama top, long pajama pants"
    if in_bed:
        # under the duvet only the collar shows: naming the pants and bare feet pulled her legs out
        # from under the blanket in a real photo, against "body and legs hidden under the blanket"
        return wear.split(",")[0]
    return wear + ", whale-shaped slippers"


def _legacy_outfit(text: str, *, at_home: bool) -> str:
    """Keyword matching on the outfit's one-line description, for plans without outfit items."""
    matches: list[str] = []
    for key, value in OUTFIT_EN:
        if key not in text or value in matches:
            continue
        if key in ("睡衣", "睡裙"):
            continue
        if at_home and key in ("鞋", "单鞋", "运动鞋", "包", "斜挎包", "风衣", "外套", "薄外套"):
            continue
        if key == "外套" and "薄外套" in text:
            continue
        if key in ("休闲裤", "直筒裤", "长裤") and "直筒休闲裤" in text:
            continue
        if key == "袜" and "短袜" in text:
            continue
        if key == "鞋" and "运动鞋" in text:
            continue
        if key == "包" and "斜挎包" in text:
            continue
        if key == "半身裙" and "百褶" in text:
            continue
        if key == "裙" and any(word in text for word in ("女仆", "百褶", "半身裙")):
            continue
        matches.append(value)
    if not matches:
        return ""
    if "针织" in text and "短袖" in text:
        matches = [item for item in matches if item not in ("cozy knit top", "short-sleeve top")]
        matches.insert(0, "white short-sleeve knit top" if "白色" in text else "short-sleeve knit top")
    if "浅紫" in text:
        matches = [
            item.replace("straight-leg long casual pants", "light purple straight-leg long casual pants")
            for item in matches
        ]
    if at_home:
        matches.append("indoor slippers")
    return ", ".join(matches)


def _english_outfit(
    state: dict[str, Any], *, for_sleep: bool = False, at_home: bool = False
) -> str:
    """What she is wearing right now, as tags (no "no ..." phrases: those go to the negative prompt)."""
    from . import camera_outfit

    appearance = state.get("appearance")
    appearance = appearance if isinstance(appearance, dict) else {}
    text = str(appearance.get("description") or appearance.get("name") or "")
    if for_sleep:
        return _sleepwear(state, text, in_bed=True)
    if appearance.get("is_sleepwear"):
        return _sleepwear(state, text, in_bed=False)
    if _is_bathing(state):
        now = state.get("now") if isinstance(state.get("now"), dict) else {}
        activity = str(now.get("activity") or "")
        if any(word in activity for word in ("淋浴", "洗澡", "冲")):
            return "white bath towel wrapped around her body, wet hair, barefoot"
        return "white towel wrapped around her hair, bare shoulders, barefoot"
    workout = _is_workout(state) and at_home
    if workout and not camera_outfit.is_sporty(state):
        return "white and lavender athletic top, dark grey leggings, ponytail, barefoot"
    tags = camera_outfit.outfit_tags(state, at_home=at_home, workout=workout)
    if tags:
        if workout:
            tags.append("barefoot")
        return ", ".join(tags)
    return _legacy_outfit(text, at_home=at_home) or ("casual home outfit, indoor slippers" if at_home else "casual outfit")


def _at_home(state: dict[str, Any]) -> bool:
    now = state.get("now") if isinstance(state.get("now"), dict) else {}
    kind = str(now.get("kind") or "").strip()
    # 「地铁站门口」也会被认成玄关；明确不是 home 的段落不能按房间算在家
    if kind:
        return kind == "home"
    return bool(str(now.get("room") or "").strip())


def _is_napping(state: dict[str, Any]) -> bool:
    now = state.get("now") if isinstance(state.get("now"), dict) else {}
    activity = str(now.get("activity") or "")
    return any(word in activity for word in ("午睡", "午休", "小睡", "小憩", "打盹"))


def _is_sleeping(state: dict[str, Any]) -> bool:
    now = state.get("now") if isinstance(state.get("now"), dict) else {}
    raw = " ".join(
        [
            str(now.get("activity") or ""),
            str(now.get("state") or ""),
        ]
    )
    return (
        "sleep" in raw.lower()
        or "睡觉" in raw
        or "睡眠" in raw
        or "入睡" in raw
        or "午睡" in raw
        or "小睡" in raw
        or "打盹" in raw
        or "赖床" in raw
    )


def _english_room(state: dict[str, Any]) -> str:
    now = state.get("now") if isinstance(state.get("now"), dict) else {}
    for text in (now.get("room"), now.get("location")):
        cleaned = _clean(text, 30)
        for key, value in ROOM_EN.items():
            if key in cleaned:
                return value
    return "home room"


# 坐车的「路上」不是走路：地铁/公交/高铁里不能画成人行道
RIDE_WORDS = (
    "地铁", "公交", "巴士", "高铁", "动车", "火车", "列车",
    "打车", "出租", "开车", "坐车", "车上", "飞机",
)


def is_riding(text: str) -> bool:
    return any(word in str(text or "") for word in RIDE_WORDS)


def _outdoor_context(state: dict[str, Any]) -> tuple[str, str]:
    """Return an English subject and environment for the current outside scene."""
    now = state.get("now") if isinstance(state.get("now"), dict) else {}
    scene = str(now.get("scene") or "").strip()
    activity = str(now.get("activity") or "")
    location = str(now.get("location") or "")
    raw = f"{activity} {location}"
    walking = any(
        word in raw for word in ("步行", "走路", "散步", "撑伞", "走回家", "回家路上", "路上")
    ) and not is_riding(raw)
    if walking:
        rainy = any(
            word in raw for word in ("雨", "撑伞", "打伞", "伞")
        ) or "雨" in str(
            (state.get("weather") or {}).get("description")
            if isinstance(state.get("weather"), dict)
            else ""
        )
        if rainy:
            return (
                "rainy city street",
                "wet pavement reflecting street lamps, light rain, raindrops, "
                "trees along the sidewalk, a light purple folding umbrella, "
                "outdoors on the street",
            )
        if scene == "transit" or "路上" in location:
            return (
                "city street",
                "sidewalk, street lamps, trees, shops, outdoors on the street",
            )
    if scene == "transit":
        return (
            "on the way",
            "moving train or bus interior, window view of the city",
        )
    return OUTDOOR_SCENES.get(
        scene,
        ("city street", "shops, street lamps, trees, passing people"),
    )


def _english_time_light(state: dict[str, Any], *, indoors: bool = True) -> str:
    now_time = _clean(state.get("now_time"), 10)
    hour = 20
    if ":" in now_time:
        try:
            hour = int(now_time.split(":", 1)[0])
        except ValueError:
            hour = 20
    if 5 <= hour < 8:
        return "early morning, soft morning light"
    if 8 <= hour < 12:
        return "morning, natural daylight"
    if 12 <= hour < 17:
        return "afternoon, natural daylight"
    if 17 <= hour < 19:
        return "evening, warm golden light"
    # a street at night was lit by "warm indoor lighting, window with night sky"
    return "night, warm indoor lighting" if indoors else "night, street lights, dark sky"


def _time_negative_prompt(
    state: dict[str, Any], base: str = DEFAULT_NEGATIVE_PROMPT
) -> str:
    """Keep a daytime scene from drifting into a night scene."""
    base = str(base or DEFAULT_NEGATIVE_PROMPT).strip()
    now_time = str(state.get("now_time") or "")
    hour = 20
    if ":" in now_time:
        try:
            hour = int(now_time.split(":", 1)[0])
        except ValueError:
            hour = 20
    if 6 <= hour < 18:
        return (
            base
            + ", night, night sky, city night lights, dark room, "
            "indoor nighttime lighting, moon"
        )
    if 5 <= hour < 6:
        return base + ", bright noon sunlight, harsh midday sun"
    return base


def _english_weather(state: dict[str, Any]) -> str:
    weather = state.get("weather") if isinstance(state.get("weather"), dict) else {}
    # description 往往只是「阳光充足，适合外出」这类说明，天气本身在 condition 里
    text = f"{weather.get('condition') or ''} {weather.get('description') or ''}"
    now_time = _clean(state.get("now_time"), 10)
    hour = 20
    if ":" in now_time:
        try:
            hour = int(now_time.split(":", 1)[0])
        except ValueError:
            hour = 20
    if "雨" in text:
        return "light rain"
    if "微风" in text:
        return "gentle breeze"
    if "晴朗" in text or "晴" in text:
        return "clear night sky" if hour >= 19 or hour < 5 else "clear sky"
    if "多云" in text:
        return "partly cloudy"
    if "阴" in text:
        return "overcast"
    if "大风" in text:
        return "windy"
    if "寒冷" in text:
        return "cold weather"
    if "闷热" in text:
        return "hot humid haze"
    if "凉爽" in text:
        return "cool weather"
    return "calm weather"


def _english_pose(state: dict[str, Any], activity_en: str, room: str) -> str:
    """让构图服从当前活动，避免睡觉时还坐着。"""
    now = state.get("now") if isinstance(state.get("now"), dict) else {}
    raw = " ".join(
        [
            str(now.get("activity") or ""),
            str(now.get("state") or ""),
            str(activity_en or ""),
        ]
    )
    # A desk/table nap is a leaning pose, not a full nap on the sofa.
    if any(
        word in raw
        for word in ("趴在", "趴桌", "趴着", "趴在桌上", "趴在书桌", "打盹")
    ) and ("桌" in raw or room in ("study", "art studio", "dining room")):
        if room in ("study", "art studio") or any(
            word in raw for word in ("书桌", "桌面", "桌子")
        ):
            return (
                "leaning forward with her head resting on her folded arms on the desk, "
                "eyes half closed, relaxed sleepy posture"
            )
        return (
            "leaning forward with her head resting on her folded arms on the table, "
            "eyes half closed, relaxed sleepy posture"
        )
    if _is_sleeping(state):
        if room == "bedroom":
            return (
                "lying in bed on her side, curled up, a thick duvet pulled up to her chin "
                "completely covering her body, only her head on the pillow and one hand visible, "
                "body and legs hidden under the blanket, eyes peacefully closed, asleep"
            )
        return (
            "lying on the sofa on her side, head resting on a cushion, curled up, "
            "eyes peacefully closed, asleep, a soft blanket over her body, "
            "relaxed napping pose"
        )
    if _is_bathing(state):
        if any(word in raw for word in ("淋浴", "洗澡", "冲")):
            return (
                "standing under a warm shower, water streaming over her shoulders, "
                "wet hair, relaxed posture, steam around her"
            )
        return (
            "soaking in a bathtub filled with warm water, shoulders above the water, "
            "head tilted back against the tub, eyes half closed, relaxed posture, "
            "steam and a few bubbles around her"
        )
    if not _at_home(state):
        scene = str(now.get("scene") or "").strip()
        if is_riding(raw) and not any(word in raw for word in ("步行", "散步", "走路", "走回家")):
            if any(word in raw for word in ("看书", "阅读", "读书")):
                return "sitting by the window reading a book, relaxed posture"
            return "sitting by the window, relaxed posture, looking out at the view"
        if any(word in raw for word in ("散步", "走", "逛", "步行", "walk")):
            if any(word in raw for word in ("撑伞", "打伞", "雨伞")) or "雨" in raw:
                return (
                    "walking on a rainy street while holding a light purple "
                    "folding umbrella, relaxed stride, raindrops around her, outdoors"
                )
            if any(word in raw for word in ("逛店", "逛商场", "购物", "逛街")):
                return (
                    "walking while carrying a small shopping bag, relaxed stride, "
                    "looking around the shops"
                )
            return "walking naturally along the path, relaxed stride"
        if any(word in raw for word in ("跑", "晨跑", "慢跑", "run", "jog")):
            return "jogging along the path, natural running posture"
        if any(word in raw for word in ("骑", "单车", "自行车", "cycle")):
            return "riding a bicycle along the path, relaxed posture"
        if any(word in raw for word in ("游泳", "泳池", "海里", "swim")):
            return "swimming in the water, shoulders above the surface, natural motion"
        if any(word in raw for word in ("野餐", "草地", "picnic")):
            return "sitting on a picnic blanket, relaxed posture, one hand resting on the blanket"
        if any(word in raw for word in ("钓鱼", "垂钓", "fishing")):
            return "sitting by the water fishing, relaxed posture, holding a fishing rod"
        if any(word in raw for word in ("看书", "阅读", "读书", "reading")):
            if scene in ("cafe", "bookstore", "library"):
                return "sitting at a table reading a book, relaxed posture"
            return "sitting on a bench reading a book, relaxed posture"
        if any(word in raw for word in ("吃饭", "用餐", "吃", "eating")):
            return "sitting at a table eating, casual posture"
        if any(word in raw for word in ("喝", "咖啡", "茶", "drink")):
            if scene in ("cafe", "bakery", "restaurant"):
                return "sitting at a cafe table with a warm drink, relaxed posture"
            return "holding a warm drink, relaxed posture"
        if any(word in raw for word in ("拍照", "相机", "photo", "camera")):
            return "holding a camera, looking through the viewfinder"
        if any(word in raw for word in ("购物", "买东西", "逛街", "购物袋", "shopping")):
            if scene in ("supermarket", "grocery", "market", "nightmarket", "mall"):
                return (
                    "walking through the shop with a shopping basket, relaxed posture, "
                    "looking at the shelves"
                )
            return "walking with a small shopping bag, relaxed posture"
        if any(word in raw for word in ("坐着", "坐下", "休息", "发呆", "晒太阳", "sit")):
            if scene in ("beach", "harbor", "lakeside"):
                return "sitting by the water, relaxed posture, looking at the view"
            return "sitting on a bench, relaxed posture"
        if any(word in raw for word in ("看电影", "演出", "剧场", "cinema")):
            return "sitting in a theater seat, relaxed posture"
        if any(word in raw for word in ("温泉", "泡汤", "onsen")):
            return "soaking in a warm outdoor hot spring, shoulders above the water, relaxed posture"
        if any(word in raw for word in ("坐车", "地铁", "公交", "火车", "高铁", "transit")):
            return "sitting by the window, relaxed posture, looking out at the view"
        if any(word in raw for word in ("聊天", "约会", "聊天", "chat")):
            return "sitting together and chatting, relaxed posture"
        if any(word in raw for word in ("等", "排队", "wait")):
            return "standing and waiting patiently, hands in pockets"
        if any(word in raw for word in ("看展", "博物馆", "美术馆", "museum")):
            return "standing in front of an exhibit, looking at the artwork, relaxed posture"
        if any(word in raw for word in ("逛花店", "花店", "花", "flower")):
            return "standing at a flower shop, looking at the bouquets, relaxed posture"
        # Scene-aware fallback: never default every outdoor photo to standing.
        if scene in ("cafe", "bakery", "food", "izakaya"):
            return "sitting at a table, relaxed posture"
        if scene in ("bookstore", "library"):
            return "sitting at a reading table with a book, relaxed posture"
        if scene in ("park", "botanical", "riverside", "lakeside"):
            return "sitting on a bench, relaxed posture, enjoying the view"
        if scene == "beach":
            return "walking barefoot along the beach, relaxed stride"
        if scene == "harbor":
            return "standing by the harbor railing, looking at the water, relaxed posture"
        if scene == "museum":
            return "walking slowly through the gallery, looking at the exhibits"
        if scene == "cinema":
            return "sitting in a theater seat, relaxed posture"
        if scene in ("mall", "supermarket", "grocery", "market", "nightmarket"):
            return "walking through the shops, relaxed posture"
        if scene in ("office",):
            return "sitting at a desk, relaxed posture"
        if scene in ("station", "airport", "transit"):
            return "sitting with luggage, relaxed posture"
        if scene == "temple":
            return "standing quietly at the shrine, relaxed posture"
        if scene == "onsen":
            return "soaking in a warm hot spring, shoulders above the water, relaxed posture"
        if scene == "campsite":
            return "sitting by the campfire, relaxed posture"
        if scene in ("amusement", "travel", "street", "generic"):
            return "walking along the street, relaxed posture"
        if scene == "flower_shop":
            return "standing at the flower shop, looking at the bouquets, relaxed posture"
        return "walking slowly and enjoying the view, relaxed posture"
    # At home, pick a posture from the current activity and the furniture close to her.
    if any(word in raw for word in ("摇椅", "摇摇椅", "秋千", "风铃", "毛毯", "晒太阳")):
        if room in ("balcony", "terrace"):
            return (
                "sitting in a rocking chair on the balcony, wrapped in a soft blanket, "
                "relaxed posture, soft daylight on her, a wind chime hanging nearby, "
                "open sky beyond the railing"
            )
        return (
            "sitting in a comfortable chair, wrapped in a soft blanket, relaxed posture, "
            "soft daylight on her, a wind chime nearby"
        )
    if any(word in raw for word in ("趴在", "趴着", "趴桌", "打盹", "眯一会儿")):
        if room in ("study", "art studio") or any(
            word in raw for word in ("书桌", "桌面", "桌子")
        ):
            return (
                "leaning forward with her head resting on her folded arms on the desk, "
                "eyes half closed, relaxed sleepy posture"
            )
        return (
            "leaning forward with her head resting on her folded arms on the table, "
            "eyes half closed, relaxed sleepy posture"
        )
    doing = str(now.get("activity") or "")
    if _is_cooking(doing):
        return "standing at the kitchen counter cooking, holding a spatula, wearing an apron"
    if any(word in doing for word in ("线稿", "数位屏", "数位板", "勾线", "上色")):
        return "sitting at the desk drawing on a pen display with a stylus, leaning slightly forward"
    if any(word in doing for word in ("搭配", "首饰", "全身镜", "试衣", "试穿")):
        return "standing in front of a full-length mirror, adjusting her outfit, looking at her reflection"
    if any(word in doing for word in ("跑步机", "慢跑")):
        return "jogging on a treadmill, natural running posture"
    if "核心训练" in doing:
        return "doing core exercises on a yoga mat"
    if any(word in doing for word in ("洗碗", "收拾厨房", "收拾碗筷")):
        return "standing at the kitchen sink washing dishes"
    if any(word in doing for word in ("黑胶", "唱片")):
        return "standing by the record player, holding a vinyl record"
    if "喂鱼" in doing or ("水族箱" in doing and "喂" in doing):
        return "leaning toward the aquarium, feeding the fish"
    if "浇水" in doing and not any(word in doing for word in ("看书", "阅读")):
        return "watering potted plants with a small watering can"
    if any(word in doing for word in ("手账", "摘抄", "誊")):
        seat = "sitting on the bed" if room == "bedroom" else "sitting at the desk"
        return f"{seat} writing in a notebook, holding a pen"
    if any(word in raw for word in ("看书", "阅读", "读书", "摘抄", "翻书")):
        seat = {
            "bedroom": "on the edge of the bed",
            "study": "at the desk",
            "art studio": "at the drafting table",
            "living room": "on the sofa",
            "dining room": "at the dining table",
            "balcony": "on the balcony chair",
            "terrace": "on the terrace chair",
        }.get(room, "on the sofa")
        return f"sitting {seat} reading a book, relaxed posture"
    if _is_eating(doing):
        return "sitting at the dining table eating, casual posture"
    if any(word in raw for word in ("看电视", "电影", "看剧", "追剧", "综艺", "纪录片", "视频")):
        return "sitting on the sofa watching the screen, relaxed posture"
    if any(word in raw for word in ("游戏", "桌游", "拼图")):
        return "sitting at the table playing a game, leaning forward slightly"
    if any(word in raw for word in ("聊天", "说话", "聊天", "聊两句")):
        return "sitting comfortably while chatting, relaxed posture"
    if any(word in raw for word in ("护肤", "化妆", "面膜", "梳妆")):
        return "sitting in front of the vanity mirror, relaxed posture"
    if room == "bedroom" and any(
        word in raw for word in ("看书", "阅读", "读书", "摘抄", "翻书")
    ):
        return "sitting on the edge of the bed reading a book, relaxed posture"
    if room == "study" and any(
        word in raw for word in ("教程", "笔记", "学习", "复习")
    ):
        return (
            "sitting at the desk in front of the monitor, studying a tutorial "
            "and organizing notes, relaxed upright posture"
        )
    if any(word in raw for word in ("平板支撑", "plank")):
        return "holding a plank on a yoga mat"
    if any(word in raw for word in ("拉伸", "伸展", "拉筋", "stretching")):
        return (
            "stretching on a yoga mat beside the fitness mirror, one leg extended, "
            "relaxed workout posture"
        )
    if any(word in raw for word in ("瑜伽", "yoga")):
        return "doing yoga on a yoga mat"
    if any(word in raw for word in ("做饭", "cooking")):
        return "standing in the kitchen cooking"
    if any(word in raw for word in ("吃饭", "用餐", "eating")):
        return "sitting at the dining table eating"
    if any(word in raw for word in ("工作", "办公", "写代码", "working")):
        return "sitting at the desk working"
    if any(word in raw for word in ("听音乐", "耳机", "music")):
        return "relaxing with headphones"
    if any(word in raw for word in ("刷手机", "玩手机", "手机")):
        if room == "bedroom":
            return "lying on the bed using a smartphone"
        if room == "study":
            return "sitting at the desk using a smartphone"
        return "sitting on the sofa using a smartphone"
    if any(word in raw for word in ("绘画", "画画", "画水彩", "画插画", "速写")):
        return "sitting at the drafting table drawing, leaning slightly forward"
    if any(word in raw for word in ("发呆", "休息", "放松", "放空")):
        if room == "bedroom":
            return "lying on the bed relaxing"
        if room == "study":
            return "leaning back in the desk chair, resting, relaxed posture"
        return "sitting on the sofa relaxing"
    if any(word in raw for word in ("躺", "蜷")):
        if room == "bedroom":
            return "lying on the bed, relaxed and awake, eyes open"
        return "lying on the sofa, relaxed and awake, eyes open"
    if room == "bedroom":
        return "sitting on the edge of the bed, relaxed posture"
    if room in ("study", "art studio"):
        return "sitting at the desk, relaxed posture"
    if room == "living room":
        return "sitting on the sofa, relaxed posture"
    if room == "dining room":
        return "sitting at the dining table, relaxed posture"
    if room == "kitchen":
        return "standing in the kitchen, relaxed posture"
    if room == "home gym":
        return "sitting on the yoga mat, relaxed posture"
    return "sitting at home, relaxed posture"


def _snapshot_is_home(location: str) -> bool:
    text = str(location or "")
    return any(
        word in text
        for word in (
            "卧室",
            "主卧",
            "次卧",
            "浴室",
            "卫生间",
            "厨房",
            "客厅",
            "书房",
            "餐厅",
            "健身室",
            "健身房",
            "阳台",
            "玄关",
            "衣帽间",
            "画室",
            "影音室",
            "露台",
            "楼梯厅",
        )
    )


def _scene_from_snapshot_location(location: str) -> str:
    text = str(location or "")
    groups = (
        ("cafe", ("咖啡馆", "咖啡店", "咖啡厅")),
        ("park", ("公园", "植物园")),
        ("library", ("图书馆",)),
        ("bookstore", ("书店",)),
        ("mall", ("商场", "购物中心")),
        ("supermarket", ("超市",)),
        ("market", ("市集", "夜市", "市场")),
        ("beach", ("海边", "沙滩", "海滩")),
        ("harbor", ("港口", "码头")),
        ("museum", ("博物馆", "美术馆")),
        ("cinema", ("电影院", "影院")),
        ("station", ("车站", "火车站", "地铁站", "机场")),
        ("office", ("公司", "办公室")),
        ("temple", ("神社", "寺庙")),
        ("onsen", ("温泉",)),
        ("campsite", ("营地", "露营地")),
        ("amusement", ("游乐园",)),
        ("riverside", ("河边", "河畔")),
        ("lakeside", ("湖边", "湖畔")),
        ("bakery", ("面包店", "烘焙")),
        ("flower_shop", ("花店",)),
        ("transit", ("地铁", "公交", "高铁", "列车")),
    )
    for scene, words in groups:
        if any(word in text for word in words):
            return scene
    return "generic"


def pose_hint_for_snapshot(snapshot: dict[str, Any]) -> str:
    """Return an English pose hint for a life-sim snapshot.

    Used by the OmniDraw selfie tool so chat selfies follow the same
    sit/lie/lean rules as the in-app camera.
    """
    # get_simlife_snapshot 在算姿势时还没加上 "ok"；只拒绝明确失败的快照
    if not isinstance(snapshot, dict) or snapshot.get("ok") is False:
        return ""
    current = snapshot.get("current")
    if not isinstance(current, dict):
        return ""
    activity = str(current.get("activity") or "").strip()
    location = str(current.get("location") or "").strip()
    state_name = str(current.get("state") or "").strip()
    if not activity and not location:
        return ""
    kind = "home" if _snapshot_is_home(location) else "outside"
    state = {
        "now": {
            "activity": activity,
            "state": state_name,
            "kind": kind,
            "room": "" if kind == "outside" else location,
            "location": location,
            "scene": "" if kind == "home" else _scene_from_snapshot_location(location),
        }
    }
    return _english_pose(
        state,
        _english_activity(activity),
        _english_room(state),
    )


# ---------------------------------------------------------------- putting the tags together

_NEGATION = re.compile(r"^no\s+(.+)$", re.I)
KEEP_NEGATIONS = frozenset({"no humans"})  # a real tag: "nobody in the picture"
OPEN_AIR_ROOMS = frozenset({"balcony", "terrace"})
CHARACTER_NEGATIVE = "bad anatomy, bad hands, extra limbs, extra fingers, multiple girls, text, watermark"
SCENE_NEGATIVE = "1girl, 1boy, person, people, human, character, photorealistic, 3d render, text, watermark"


def join_tags(*parts: Any) -> str:
    """Comma-join, dropping empty pieces and tags said twice (the first place wins)."""
    seen: set[str] = set()
    result: list[str] = []
    for part in parts:
        for tag in _split_tags(part):
            key = tag.lower()
            if key not in seen:
                seen.add(key)
                result.append(tag)
    return ", ".join(result)


def _split_tags(value: Any) -> list[str]:
    """Split on commas outside parentheses, so a weighted "(a, b:1.2)" stays one piece."""
    tags, depth, current = [], 0, ""
    for char in str(value or ""):
        if char == "(":
            depth += 1
        elif char == ")":
            depth = max(0, depth - 1)
        if char == "," and depth == 0:
            tags.append(current)
            current = ""
        else:
            current += char
    tags.append(current)
    return [tag.strip() for tag in tags if tag.strip()]


def split_negations(style: Any) -> tuple[str, list[str]]:
    """Take "no text, no watermark" out of a style line: ``(what to draw, what not to draw)``.

    A drawing model reads the positive prompt as a list of things to put in the picture;
    "no watermark" there asks for a watermark as much as it forbids one.
    """
    keep, avoid = [], []
    for tag in _split_tags(style):
        found = _NEGATION.match(tag)
        if found and tag.lower() not in KEEP_NEGATIONS:
            avoid.append(found.group(1).strip())
        else:
            keep.append(tag)
    return ", ".join(keep), avoid


def negative_for(
    state: dict[str, Any], *, target: str, prompt: str = "", base: str = DEFAULT_NEGATIVE_PROMPT, style: str = ""
) -> str:
    """The negative prompt for one photo: the configured one, the hour, and what this picture must not show."""
    parts: list[Any] = [_time_negative_prompt(state, base)]
    parts.append(split_negations(style)[1])
    if target == TARGET_CHARACTER:
        parts.append(CHARACTER_NEGATIVE)
        lowered = str(prompt or "").lower()
        if any(word in lowered for word in ("pants", "jeans", "shorts", "leggings")) and not any(
            word in lowered for word in ("skirt", "dress")
        ):
            parts.append("skirt, dress")
        if "candid shot" in lowered:
            parts.append("looking at viewer, posing for the camera")
        if _at_home(state) and not _is_bathing(state):
            parts.append("outdoor shoes, coat, handbag, bag, backpack, shoulder bag")
        if _is_sleeping(state):
            parts.append("shoes, open eyes, standing")
        if _is_bathing(state):
            parts.append("clothes, shoes")
    else:
        parts.append(SCENE_NEGATIVE)
    return join_tags(*[", ".join(part) if isinstance(part, list) else part for part in parts])


def _room_furniture(home_items: list[dict[str, Any]] | None, room_name: Any, already: str = "", limit: int = 5) -> str:
    """The furniture that really stands in this room, in English (only what the table can name)."""
    wanted = str(room_name or "").strip()
    if not wanted or not home_items:
        return ""
    names: list[str] = []
    for item in home_items:
        if not isinstance(item, dict) or wanted not in str(item.get("room") or ""):
            continue
        english = _english_item_name(item.get("name"))
        if english != "furniture" and english not in names and english not in already:
            names.append(english)
        if len(names) >= limit:
            break
    return ", ".join(names)


# where her eyes are: on what she is doing, not on the camera. First match wins.
GAZE = (
    (("eyes peacefully closed", "asleep"), "closed eyes"),
    (("eyes half closed",), "half-closed eyes"),
    (("cooking",), "looking down at the pan, focused on cooking"),
    (("mirror",), "looking at the mirror, looking at her reflection"),
    (("washing dishes",), "looking down at the sink"),
    (("pen display", "drawing", "writing", "notebook", "studying", "working", "playing a game"), "looking down at her work, focused"),
    (("reading",), "looking down at the book"),
    (("smartphone",), "looking at her phone"),
    (("eating", "drink"), "looking down at the food"),
    (("watching the screen", "theater seat"), "looking at the screen"),
    (("aquarium",), "looking at the fish"),
    (("vinyl record",), "looking down at the record"),
    (("watering",), "looking at the plants"),
    (("fishing",), "looking at the water"),
    (("camera",), "looking through the viewfinder"),
    (("exhibit", "artwork", "bouquets", "shelves", "shops"), "looking at the display"),
    (("looking out", "looking at the view", "enjoying the view", "looking at the water"), "looking into the distance"),
    (("walking", "jogging", "riding", "running"), "looking ahead"),
    (("chatting",), "looking to the side"),
)


def _gaze(placement: str, extra: str = "") -> str:
    """Eye direction for the pose; nothing when the caller asked for a look at the camera (a selfie)."""
    if any(word in str(extra or "").lower() for word in ("looking at viewer", "selfie", "looking at the camera")):
        return ""
    lowered = str(placement or "").lower()
    for words, gaze in GAZE:
        if any(word in lowered for word in words):
            return gaze
    return "looking away"


def _weather_tag(state: dict[str, Any], *, open_air: bool) -> str:
    """Outdoors the weather is the scene; indoors only rain shows, through the window."""
    weather = _english_weather(state)
    if open_air:
        return weather
    return "rain outside the window" if "rain" in weather else ""


# The room's usual furniture, swapped for what this activity needs. A real photo of her drawing
# on a pen display put her at an easel, because the studio's furniture was always "easel, canvases".
ACTIVITY_FURNITURE = (
    (("线稿", "数位屏", "数位板", "勾线", "上色"), "desk with a pen display, stylus, desk lamp, shelves of art supplies"),
    (("画水彩", "水彩", "油画", "素描"), "easel, canvas, paint palette, brushes in a jar"),
    (("手账", "摘抄", "誊", "写字"), "desk, open notebook, pens, desk lamp"),
    (("跑步机",), "treadmill, fitness mirror, water bottle"),
    (("瑜伽", "拉伸", "核心训练", "平板支撑"), "yoga mat, fitness mirror, dumbbells"),
    (("黑胶", "唱片"), "record player, shelf of vinyl records, sofa"),
    (("喂鱼", "水族箱"), "aquarium with fish, sofa, side table"),
)
# a tag that contradicts the first furniture tag (drawn digitally, there is no easel in front of her)
_CLASHES = {
    "desk with a pen display": ("easel", "canvases", "canvas", "paint cart"),
}


def _furniture_for(room: str, activity: str) -> str:
    for words, furniture in ACTIVITY_FURNITURE:
        if any(word in activity for word in words):
            return furniture
    return ROOM_ENV_EN.get(room, "cozy home interior")


def build_anime_prompt(
    state: dict[str, Any],
    *,
    style_prompt: str = "",
    extra_prompt: str = "",
    home_items: list[dict[str, Any]] | None = None,
) -> str:
    """The prompt for a photo with her in it.

    Order: quality and character, pose, clothes, what she is doing, place and furniture,
    light, weather. No "no ..." phrases — what must not appear is in ``negative_for``.
    """
    now = state.get("now") if isinstance(state.get("now"), dict) else {}
    activity = _english_activity(now.get("activity"))
    at_home = _at_home(state)
    if at_home:
        place = _english_room(state)
        furniture = _furniture_for(place, str(now.get("activity") or ""))
        if _is_bathing(state):
            furniture = "bathtub filled with warm water, bath salts, soft steam, folded towels, waterproof speaker"
        furniture = join_tags(furniture, _room_furniture(home_items, now.get("room"), furniture))
        for clash in _CLASHES.get(furniture.split(",")[0].strip(), ()):
            furniture = join_tags(*[tag for tag in _split_tags(furniture) if tag != clash])
    else:
        place, furniture = _outdoor_context(state)
    open_air = (not at_home) or place in OPEN_AIR_ROOMS
    sleeping = _is_sleeping(state)
    appearance = state.get("appearance")
    appearance = appearance if isinstance(appearance, dict) else {}
    for_sleep = bool(appearance.get("is_sleepwear")) or (sleeping and not _is_napping(state))
    outfit = _english_outfit(state, for_sleep=sleeping and for_sleep, at_home=at_home)
    placement = _english_pose(state, activity, place)
    style, _avoid = split_negations(style_prompt or ANIME_STYLE)
    gaze = _gaze(placement, extra_prompt)
    return join_tags(
        style,
        str(extra_prompt or "").strip().strip(","),
        f"({placement}:1.2)",
        f"({gaze}:1.1)" if gaze else "",
        "candid shot" if gaze else "",
        outfit,
        "" if activity and activity.split(" ")[0] in placement else activity,
        place,
        furniture,
        _english_time_light(state, indoors=not open_air),
        _weather_tag(state, open_air=open_air),
        "detailed scenery" if open_air else "detailed interior",
        "lived-in and cozy" if at_home else "",
        "casual anime snapshot",
    )

TARGET_CHARACTER = "character"
TARGET_ITEM = "item"
TARGET_ROOM = "room"


def _clean(value: Any, limit: int = 200) -> str:
    return str(value or "").strip()[:limit]


def persona_visual_from_prompt(prompt: str) -> str:
    """从人格系统提示里抽取“银白长发、紫色眼睛”这类可画出来的外貌关键词。"""
    text = str(prompt or "")
    match = re.search(r"固定立绘是[^：:\n]{0,20}[：:]([^。；\n]+)", text)
    if not match:
        return ""
    parts = [
        part.strip(" ，,。")
        for part in re.split(r"[、,，]", match.group(1))
        if part.strip()
    ]
    visual = [
        part
        for part in parts
        if any(word in part for word in ("发", "眼睛", "瞳"))
        and not any(word in part for word in ("耳鳍", "尾巴", "女仆装", "衣服"))
    ]
    return "、".join(visual[:2])


def _time_period(hour: int) -> str:
    if 5 <= hour < 8:
        return "清晨"
    if 8 <= hour < 11:
        return "上午"
    if 11 <= hour < 13:
        return "中午"
    if 13 <= hour < 17:
        return "下午"
    if 17 <= hour < 19:
        return "傍晚"
    if 19 <= hour < 23:
        return "夜晚"
    return "深夜"


OUTDOOR_MARKERS = (
    "露台",
    "阳台",
    "庭院",
    "院子",
    "花园",
    "屋顶",
    "天台",
    "户外",
    "街",
    "公园",
    "小区",
    "门口",
    "海边",
    "山",
)


def _is_outdoor(
    kind: str, location: str, room: str, floor: int | None = None
) -> bool:
    if kind and kind != "home":
        return True
    text = f"{location} {room}"
    return any(marker in text for marker in OUTDOOR_MARKERS)


def _furniture_environment(
    home_items: list[dict[str, Any]] | None,
    *,
    room: str = "",
    floor: int | None = None,
) -> str:
    items = [item for item in (home_items or []) if isinstance(item, dict)]
    room_text = str(room or "").strip()
    if room_text:
        selected = [
            item
            for item in items
            if str(item.get("room") or "").strip() == room_text
        ]
    elif floor is not None:
        selected = [
            item for item in items if int(item.get("floor") or 0) == floor
        ]
    else:
        selected = []
    if not selected:
        return ""
    names: list[str] = []
    for item in selected:
        name = _clean(item.get("name"), 20)
        if name and name not in names:
            names.append(name)
        if len(names) >= 8:
            break
    if not names:
        return ""
    detail = "、".join(names)
    descriptions = [
        _clean(item.get("description"), 40)
        for item in selected[:2]
        if _clean(item.get("description"), 40)
    ]
    if descriptions:
        detail += "（" + "；".join(descriptions) + "）"
    return "房间里能看到" + detail + "。"


def _item_description_for_weather(description: Any, weather_text: str) -> str:
    """物品描述里可能带着旧天气（如坐垫被雨淋湿），与当前天气冲突时弱化。"""
    text = _clean(description, 120)
    if not text:
        return ""
    rainy_now = any(
        marker in weather_text for marker in ("雨", "阵雨", "雷雨", "暴雨", "小雨")
    )
    wet_words = ("雨", "淋湿", "湿透", "水渍", "积水", "潮湿")
    if not rainy_now and any(word in text for word in wet_words):
        return "有日常使用的痕迹，当前天气不是雨天"
    return text


def build_environment(
    state: dict[str, Any],
    home_items: list[dict[str, Any]] | None = None,
    *,
    room: str = "",
    floor: int | None = None,
    anime: bool = False,
) -> str:
    """把当前地点、时间、天气和房间家具写成生图用的环境描写。"""
    now = state.get("now") if isinstance(state.get("now"), dict) else {}
    now_location = _clean(now.get("location"), 40)
    now_room = _clean(now.get("room"), 20)
    current_room = _clean(room or now_room, 20)
    floor_value = floor if floor is not None else now.get("floor")
    try:
        floor_number = int(floor_value) if floor_value is not None else None
    except (TypeError, ValueError):
        floor_number = None
    kind = _clean(now.get("kind"), 10) or "home"
    weather = state.get("weather") if isinstance(state.get("weather"), dict) else {}
    weather_text = _clean(
        weather.get("description") or weather.get("condition"), 60
    )
    now_time = _clean(state.get("now_time"), 10)
    hour = 20
    if ":" in now_time:
        try:
            hour = int(now_time.split(":", 1)[0])
        except ValueError:
            hour = 20
    period = _time_period(hour)

    if current_room and current_room != now_room and floor_number is not None:
        location = f"{floor_number}楼{current_room}"
    else:
        location = now_location or current_room or "家里"
    outdoor = _is_outdoor(kind, location, current_room, floor_number)

    header = (
        "【当前场景，画面须保持一致】"
        if anime
        else "【当前真实环境，必须保留，不要改成白天或其他天气】"
    )
    parts = [
        header
        + f"现在是{period}（{now_time or '当前时间'}），"
        f"天气：{weather_text or '未知'}，地点是{location}"
    ]
    if floor_number is not None and current_room:
        parts.append(f"（{floor_number}楼{current_room}）")
    parts.append("。")
    furniture = _furniture_environment(
        home_items, room=current_room, floor=floor_number
    )
    if furniture:
        parts.append(
            ("露台/室外空间里能看到" if outdoor else "房间里能看到")
            + furniture.replace("房间里能看到", "", 1)
        )
    if 19 <= hour or hour < 6:
        if outdoor:
            parts.append(
                "现在是有风/微风的夜晚，露台灯光与室内透出的光线照亮局部，天空是夜色；"
                "不要改成白天、阴天日光或晴天，也不要下雨。"
            )
        else:
            parts.append(
                "室内亮着暖色灯光，窗外是夜色，光线柔和但有生活阴影；"
                "不要改成白天或室外日光，也不要下雨。"
            )
    elif outdoor:
        parts.append("室外有自然天光，空气通透，保留真实天气和光线。")
    elif anime:
        parts.append("室内有自然光，日常生活的使用痕迹。")
    else:
        parts.append("自然光从窗户照进来，室内有日常生活的使用痕迹。")
    parts.append("不是样板间，不要摆拍式的完美整洁。")
    text = "".join(parts)
    if anime:
        # 让 node_auto 稳定选择 Illustrious 二次元引擎，避免触发风景/ZImage 关键词。
        text = (
            text.replace("城市", "街区")
            .replace("夜景", "夜晚")
            .replace("真实环境", "当前场景")
            .replace("真实", "")
            .replace("摄影", "")
            .replace("照片", "")
        )
    return text


ITEM_EN = {
    "水族箱": "aquarium",
    "鱼缸": "aquarium",
    "唱片机": "record player",
    "钢琴": "piano",
    "数位屏": "pen display",
    "画架": "easel",
    "香薰机": "aroma diffuser",
    "健身镜": "fitness mirror",
    "全身镜": "full-length mirror",
    "首饰柜": "jewelry cabinet",
    "餐边柜": "sideboard",
    "浴缸": "bathtub",
    "吐司机": "toaster",
    "洗碗机": "dishwasher",
    "咖啡机": "coffee machine",
    "微波炉": "microwave",
    "烤箱": "oven",
    "风铃": "wind chime",
    "绿植": "potted plants",
    "望远镜": "telescope",
    "投影": "projector",
    "音箱": "speaker",
    "抱枕": "cushions",
    "电脑": "computer",
    "显示器": "monitor",
    "餐桌": "dining table",
    "摇椅": "rocking chair",
    "沙发": "sofa",
    "床": "bed",
    "书桌": "desk",
    "书柜": "bookshelf",
    "书架": "bookshelf",
    "衣柜": "wardrobe",
    "冰箱": "refrigerator",
    "床头灯": "bedside lamp",
    "茶几": "coffee table",
    "洗衣机": "washing machine",
    "电视": "television",
    "地毯": "rug",
    "椅子": "chair",
    "灯": "lamp",
    "花盆": "potted plant",
    "植物": "potted plant",
    "烧烤架": "barbecue grill",
    "跑步机": "treadmill",
    "瑜伽垫": "yoga mat",
    "镜子": "mirror",
    "梳妆台": "vanity table",
    "置物架": "shelf",
    "鞋柜": "shoe cabinet",
}


def _english_room_name(value: Any) -> str:
    text = _clean(value, 30)
    for key, room in ROOM_EN.items():
        if key in text:
            return room
    return "home room"


def _english_item_name(value: Any) -> str:
    text = _clean(value, 30)
    for key, name in ITEM_EN.items():
        if key in text:
            return name
    return "furniture"


def build_anime_scene_prompt(
    state: dict[str, Any],
    *,
    item: dict[str, Any] | None = None,
    style_prompt: str = "",
    home_items: list[dict[str, Any]] | None = None,
) -> str:
    """The prompt for a photo of a room or a piece of furniture, nobody in it."""
    now = state.get("now") if isinstance(state.get("now"), dict) else {}
    open_air = False
    if isinstance(item, dict):
        room = _english_room_name(item.get("room"))
        subject = f"close-up of a {_english_item_name(item.get('name'))}, {room}"
        furniture = ROOM_ENV_EN.get(room, "cozy home interior")
        furniture = join_tags(furniture, _room_furniture(home_items, item.get("room"), furniture, limit=3))
        open_air = room in OPEN_AIR_ROOMS
    elif not _at_home(state):
        place, furniture = _outdoor_context(state)
        subject = place
        open_air = True
    else:
        room = _english_room(state)
        subject = f"{room} interior"
        furniture = ROOM_ENV_EN.get(room, "cozy home interior")
        furniture = join_tags(furniture, _room_furniture(home_items, now.get("room"), furniture))
        open_air = room in OPEN_AIR_ROOMS
    style, _avoid = split_negations(style_prompt or "anime background, flat cel shading, colorful anime illustration")
    return join_tags(
        style,
        "no humans, scenery",
        subject,
        furniture,
        _english_time_light(state, indoors=not open_air),
        _weather_tag(state, open_air=open_air),
        "detailed background, cozy lived-in atmosphere",
    )


def build_prompt(
    state: dict[str, Any],
    *,
    target: str,
    item: dict[str, Any] | None = None,
    home_items: list[dict[str, Any]] | None = None,
    persona_visual: str = "",
    style_prompt: str = "",
    extra_prompt: str = "",
) -> tuple[str, str, str]:
    """返回 (prompt, mode, caption)。

    mode 为 selfie 时使用万象画卷的人设参考图；空字符串走普通文生图。
    """
    now = state.get("now") if isinstance(state.get("now"), dict) else {}
    activity = _clean(now.get("activity"), 80) or "在家里待着"
    location = _clean(now.get("location"), 40) or _clean(now.get("room"), 20) or "家里"
    if target == TARGET_CHARACTER:
        return (
            build_anime_prompt(
                state, style_prompt=style_prompt, extra_prompt=extra_prompt, home_items=home_items
            ),
            "",
            f"拍下了{activity}",
        )

    if target == TARGET_ITEM and isinstance(item, dict):
        item_name = _clean(item.get("name"), 30) or "家具"
        return (
            build_anime_scene_prompt(
                state, item=item, style_prompt=style_prompt, home_items=home_items
            ),
            "",
            f"拍下了{item_name}",
        )

    return (
        build_anime_scene_prompt(state, style_prompt=style_prompt, home_items=home_items),
        "",
        f"拍下了{location}",
    )
