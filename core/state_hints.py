"""Short writing cues for proactive messages, keyed off phrases in the state context.

The state context (``SmartContextInjector`` + life state) describes her body and
surroundings in plain words — "宿醉", "没吃早饭", "冬天"… Each ``StateHint`` turns a
recognised phrase into a reminder of how that state should colour the message.
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass
from datetime import datetime

Markers = tuple[str, ...]


def _mentions(text: str, markers: Markers) -> bool:
    return any(marker in text for marker in markers)


@dataclass(frozen=True, slots=True)
class StateHint:
    """``gate`` must match before any case is tried; the first case whose marker groups all match wins."""

    name: str
    gate: Markers
    cases: tuple[tuple[tuple[Markers, ...], str], ...]

    @classmethod
    def simple(cls, name: str, markers: Markers, text: str) -> StateHint:
        return cls(name, markers, (((), text),))

    def pick(self, context: str) -> str:
        if self.gate and not _mentions(context, self.gate):
            return ""
        for groups, text in self.cases:
            if all(_mentions(context, group) for group in groups):
                return text
        return ""


# Order matters: hints are appended to the prompt in this sequence.
STATE_HINTS: tuple[StateHint, ...] = (
    StateHint(
        "illness",
        (
            "生病中",
            "生病第",
            "恢复期",
            "恢复中",
            "症状：",
            "病程第",
            "养病记录",
            "刚退烧",
        ),
        (
            (
                (("刚退烧",),),
                "【退烧恢复】你刚退烧，身体还虚，胃口也没完全回来。主动消息要短、慢、轻，可以说想喝点粥、想吃清淡的，不要约运动或出门，也不要硬撑着说自己好了。",
            ),
            (
                (("发烧",),),
                "【发烧状态】你现在在发烧，主动消息要非常短、虚弱、慢一点；不要逞强，不要约出门或运动，也不要报数值。可以只说想躺着、想喝水、想喝点粥，或轻轻说一句“今天有点没力气”。",
            ),
            (
                (),
                "【生病/恢复期要求】你现在身体不舒服或还在恢复。主动消息要短、轻、慢，语气可以有点虚弱；不要约对方出门、运动或聚会，不要逞强，也不要报身体数值。可以只说身体感受、想安静休息，或轻轻问一句对方在做什么。",
            ),
        ),
    ),
    StateHint.simple(
        "weather",
        (
            "坏天气",
            "阴雨",
            "下雨",
            "小雨",
            "中雨",
            "大雨",
            "暴雨",
            "温差",
            "降温",
            "风大",
        ),
        "【天气影响】最近天气不太好，语气可以安静、慵懒一点，不要约对方去户外或远的地方；可以聊天气、宅在家的小事，或者轻轻提醒对方带伞、别着凉。",
    ),
    StateHint(
        "rain",
        ("淋得有点狼狈", "没带伞", "衣服湿了", "洗了热水澡"),
        (
            (
                (("洗了热水澡", "暖和过来了"),),
                "【淋雨恢复】你刚淋了雨，但已经洗了热水澡或喝了热茶，缓过来一点。语气可以从狼狈转成松一口气，可以说“总算暖和了”，顺手提醒对方雨天带伞；不要一直抱怨。",
            ),
            (
                (),
                "【淋雨状态】你刚在坏天气里淋了一阵，可以有点狼狈地抱怨一句没带伞、衣服湿了，想赶紧回去换衣服或泡热水澡，但不要夸张卖惨；也可以顺手提醒对方出门带伞。",
            ),
        ),
    ),
    StateHint.simple(
        "sunny",
        ("天气不错", "晴天"),
        "【好天气影响】最近天气很好，语气可以轻快一点，可以提晒太阳、散步、公园、开窗通风这类小事；但不要每句都聊天气，也不要强行邀约。",
    ),
    StateHint(
        "season",
        (),
        (
            (
                (("冬天", "冬季"),),
                "【冬季影响】现在是冬天，语气可以更想宅家、喝热饮、注意保暖，不要约对方去太远或太冷的地方；可以聊热汤、被窝、窗外的天色。",
            ),
            (
                (("夏天", "夏季"),),
                "【夏季影响】现在是夏天，语气可以轻快一点，可以提冷饮、空调、傍晚散步，但避免约对方中午暴晒或长时间户外。",
            ),
        ),
    ),
    StateHint.simple(
        "social",
        # not "有点闷" alone: a rainy streak is "心情有点闷" too
        ("没怎么和人说话", "很久没和人"),
        "【孤独状态】你这几天没怎么见朋友，有点闷。语气可以黏一点，但别说“最近有点安静”“没人陪我”，也别拿“你在干嘛”找话。",
    ),
    StateHint.simple(
        "thirst",
        ("口渴", "嘴巴很干", "想喝水"),
        "【口渴状态】你现在有点缺水，可以提到想喝水、嘴巴干，主动消息短一点，不要约吃重口或喝酒；顺手喝杯水会更舒服。",
    ),
    StateHint(
        "hangover",
        ("宿醉", "昨晚喝了酒", "昨晚喝了点酒", "今天头有点沉", "头很沉", "喝得有点多"),
        (
            (
                (("头很沉", "喝得有点多", "重度"),),
                "【重度宿醉】你现在宿醉得很厉害，主动消息要非常短、很虚弱，可以直接说头沉、想躺着、想喝水；不要聊天太久，不要约任何事，也不要逞强说自己没事。",
            ),
            (
                (("好受一些",),),
                "【宿醉缓解】你喝了水、吃了点东西，宿醉缓过来一点。语气可以稍微回暖，愿意正常聊几句，但不要约酒或重口味，也不用一直强调自己不舒服。",
            ),
            (
                (),
                "【轻度宿醉】你昨晚喝了点酒，今天有点没精神，主动消息短一点、慢一点，可以提到想喝水、吃清淡的；不要约喝酒或重口味，也不用反复解释自己喝多了。",
            ),
        ),
    ),
    StateHint.simple(
        "tipsy",
        ("微醺",),
        "【微醺状态】你现在有点微醺，话可以比平时多一点、软一点，可以分享一件小事或说真心话；但不要鼓励对方喝酒，也不要开车或出门冒险。",
    ),
    StateHint.simple(
        "stress",
        ("工作有点久", "加班", "肩颈发紧", "脑子也累了", "工作压力"),
        "【工作疲惫】你今天工作很久，语气可以有点累，但不要长篇抱怨。可以说想休息、想喝点热的、想找人聊两句；不要约高强度活动，也不要硬撑着说自己没事。",
    ),
    StateHint.simple(
        "afterglow",
        ("昨天和人聊过天", "心情还留着一点暖"),
        "【社交余温】你昨天和人聊得还不错，今天心情还留着一点暖。可以自然地提起昨天聊过的一件小事，或者轻轻分享一个今天的细节；不要刻意煽情，也不要重复昨天说过的话。",
    ),
    StateHint.simple(
        "appetite",
        ("没什么胃口", "吃几口就饱", "胃口稍微好一点"),
        "【胃口状态】你现在胃口不太好，主动消息短一点；可以提想吃点粥、汤或清淡的，不要约火锅、烧烤、酒或重口味。如果已经吃了点粥汤，语气可以松一点，别一直说吃不下。",
    ),
    StateHint.simple(
        "eye",
        ("眼睛有点酸", "盯屏幕久了", "眼睛舒服一点"),
        "【用眼疲劳】你盯屏幕有点久，眼睛发酸。主动消息短一点，可以说想闭眼休息、想看看远处、想站起来走走；不要约继续打游戏或刷剧。",
    ),
    StateHint.simple(
        "heat",
        (
            "太阳有点毒",
            "晒得头有点晕",
            "有点中暑",
            "中暑刚缓",
            "怕晒",
            "肩膀被晒得有点红",
            "昨天晒伤",
            "还红着",
        ),
        "【高温暴晒】你被太阳晒得有点晕，可能还有点缺水。主动消息短一点，可以说想躲阴凉、想喝水、想早点回家；不要约中午出门或户外运动。",
    ),
    StateHint.simple(
        "stomach",
        ("胃里有点烧", "吃得太重口", "胃里好受一些"),
        "【肠胃不适】你吃得太重口，胃里有点烧。主动消息可以提想喝粥、喝温水、吃点清淡的；不要约火锅、烧烤、酒或夜宵。",
    ),
    StateHint.simple(
        "late_meal",
        ("睡前吃夜宵", "胃有点胀", "吃了夜宵"),
        "【夜宵影响】你睡前吃了夜宵，胃有点胀。主动消息可以提想站起来走走、喝点温水、晚点再躺；不要约继续吃夜宵或喝酒。",
    ),
    StateHint.simple(
        "breakfast",
        ("没吃早饭", "上午有点没力气", "上午总有点虚"),
        "【没吃早饭】你今天没吃早饭，上午有点虚。主动消息可以提想找点吃的、喝点热的；不要硬撑到中午，也不要约太费体力的活动。",
    ),
    StateHint.simple(
        "commute",
        ("通勤约", "路上有点累", "通勤有点久"),
        "【通勤疲劳】你今天路上折腾得有点久，人有点累。主动消息可以提想歇一会儿、想早点到家；不要约再跑远路或安排紧凑的下一场。",
    ),
    StateHint.simple(
        "dehydration",
        ("水喝太少了", "嘴巴很干", "头有点疼", "有点口渴"),
        "【缺水状态】你今天水喝得太少，有点口渴甚至头疼。主动消息可以提想喝水、喝温水；不要硬撑着，也不要约剧烈运动。",
    ),
    StateHint.simple(
        "nap",
        ("午睡睡太久", "起来有点懵", "人清醒一点"),
        "【午睡后】你午睡睡久了，刚起来有点懵。主动消息可以慢一点，说想洗把脸、喝口水、缓一缓；不要马上安排费脑子或剧烈活动。",
    ),
    StateHint(
        "music",
        (),
        (
            (
                (("睡前听了快歌",),),
                "【睡前音乐】你刚听了快歌，人有点兴奋。主动消息可以提想听点轻音乐缓缓、想早点静下来；不要约继续嗨或熬夜。",
            ),
            (
                (("睡前听了会儿音乐",),),
                "【睡前音乐】你听了会儿音乐，人放松下来了。主动消息语气可以轻一点、慢一点，适合说困了或想早点睡。",
            ),
        ),
    ),
    StateHint.simple(
        "temperature",
        ("晚上温度不太舒服",),
        "【夜间温度】晚上温度不太舒服，你睡得有点沉不下去。主动消息可以提想开空调/风扇、想加床被子、想早点调好房间温度；不要约熬夜或出门吹风。",
    ),
    StateHint.simple(
        "lunch",
        ("没吃午饭", "下午有点饿", "下午总有点虚"),
        "【没吃午饭】你今天错过了午饭，下午有点饿。主动消息可以提想找点吃的、想喝点热的垫一下；不要硬撑到晚上，也别约太费体力的活动。",
    ),
    StateHint.simple(
        "meal_time",
        ("吃饭时间忽早忽晚", "饭点太乱"),
        "【饭点乱】你最近吃饭时间忽早忽晚，肠胃有点不适应。主动消息可以提想吃点热的、想固定饭点、想早点吃晚饭；不要约夜宵或重口。",
    ),
    StateHint(
        "reading",
        (),
        (
            (
                (("快歌有点分心",),),
                "【看书分心】你快歌有点吵，书没看进去。主动消息可以提想换首轻音乐或干脆关掉；语气可以有点无奈。",
            ),
            (
                (("看书看太久",),),
                "【看书久了】你看书看太久，眼睛有点酸。主动消息可以提想合上书歇一会儿、看看远处；不要约继续长时间用眼。",
            ),
            (
                (("看了会儿书",),),
                "【看书放松】你刚看了会儿书，心静下来了。主动消息可以轻一点，适合说想早点睡或想再翻几页。",
            ),
        ),
    ),
    StateHint.simple(
        "instrument",
        ("弹了会儿琴", "工作上的烦心事淡了点"),
        "【练琴放松】你刚弹了会儿琴，心情松下来一些。主动消息可以轻一点，适合分享刚弹的曲子或说手指有点酸；不要马上又安排高强度工作。",
    ),
    StateHint.simple(
        "cooking",
        ("自己做了顿饭", "烤了点甜点", "满屋香味"),
        "【下厨】你自己做了饭/烤了甜点，心情不错。主动消息可以提想拍照分享、想让人尝尝；语气可以带点小得意，但不要报数值。",
    ),
    StateHint.simple(
        "tooth",
        ("牙有点酸", "牙齿有点吃不消", "吃甜食没刷牙"),
        "【牙齿不适】你最近甜食吃多了，牙齿有点酸。主动消息可以提想刷牙、想少吃点甜的；不要约奶茶蛋糕或夜宵。",
    ),
    StateHint(
        "movie",
        (),
        (
            (
                (("昨晚电影看太晚",),),
                "【昨晚看太晚】你昨晚电影看太晚，今天有点困。主动消息可以短一点、慢一点；不要约今天再熬夜看片。",
            ),
            (
                (("电影看得有点晚", "睡意被拖后"),),
                "【晚场电影】电影看得有点晚，睡意被拖后了。主动消息可以提想喝水、想早点睡；不要约下一部或熬夜刷剧。",
            ),
            (
                (("爆米花",), ("渴",)),
                "【爆米花口渴】爆米花有点咸，嘴里发渴。主动消息可以提想喝水、想泡杯茶；不要继续吃咸的。",
            ),
        ),
    ),
    StateHint.simple(
        "hygiene",
        ("身上有点味道",),
        "【身上有味道】你觉得自己身上有点味道，不太想凑近人。主动消息可以提想先洗澡、换衣服；不要约见面或出门社交。",
    ),
    StateHint.simple(
        "cozy",
        ("香薰、轻音乐和热茶", "睡意来得更快"),
        "【睡前三件套】你现在香薰、轻音乐、热茶配着书，整个人很松。主动消息可以很轻、很短，适合说有点困了、想早点睡；不要约熬夜。",
    ),
    StateHint.simple(
        "stiff",
        ("肩颈有点发僵", "肩颈发僵", "睡不安稳", "昨天久坐没活动", "今天肩颈还紧"),
        "【肩颈发僵】你坐太久没活动，肩颈有点僵。主动消息可以提想站起来拉伸、想活动一下；不要约继续久坐或高强度运动。",
    ),
    StateHint.simple(
        "overtraining",
        ("运动量有点大", "练得太狠", "练太猛", "肌肉有点发酸"),
        "【运动过量】你今天练得有点狠，肌肉发酸。主动消息可以提想休息、想拉伸放松；不要约继续高强度训练。",
    ),
    StateHint.simple(
        "monday",
        ("周一又要上班", "提不起劲"),
        "【周一状态】你今天有点周一低落，提不起劲。主动消息可以短一点、语气懒一点；适合说不想上班、想再歇一天，但不用一直抱怨。",
    ),
    StateHint.simple(
        "solitude",
        ("社交电量用完", "想一个人待会儿"),
        "【社交电量】你今天聊了很久，社交电量用完了。主动消息可以短一点，说想安静待会儿、想回家；不要约下一场社交。",
    ),
    StateHint.simple(
        "social_hangover",
        ("昨天聊太久", "还没缓过来"),
        "【社交后劲】你昨天聊得太久，今天还有点没缓过来。主动消息可以短一点、少约活动；适合说今天想静一静、还没回血。",
    ),
    StateHint.simple(
        "wind_down",
        ("晚上有点难入睡", "聊得太兴奋"),
        "【社交后难入睡】你聊得太兴奋，晚上有点睡不着。主动消息可以说想洗个热水澡、听会儿轻音乐、早点安静下来；不要约继续聊天。",
    ),
    StateHint.simple(
        "soreness",
        ("腿有点酸", "昨天运动完", "腿没那么酸"),
        "【运动酸痛】你昨天运动完，今天腿有点酸。主动消息可以提想泡热水澡、拉伸一下、少走动；不要约跑步、爬山或高强度运动，也别硬撑着说没事。",
    ),
    StateHint.simple(
        "sedentary",
        ("没怎么运动", "身体有点发懒", "久坐"),
        "【久坐状态】你最近一周都没怎么运动，身体有点发懒。主动消息可以提想站起来走走、伸个懒腰、晒晒太阳；不要一开口就约高强度运动，先从轻活动开始。",
    ),
    StateHint.simple(
        "afternoon_dip",
        ("午后有点犯困",),
        "【午后犯困】你午后有点犯困，效率不太高。主动消息可以短一点、语气懒一点，适合说想喝点水、想活动一下或想早点休息；不要约高强度活动。",
    ),
    StateHint.simple(
        "morning_grogginess",
        ("昨晚没睡够", "早上有点懵"),
        "【早上没睡醒】你昨晚没睡够，早上有点懵。主动消息可以慢一点、短一点，适合说想喝点热水、想缓一缓；不要约早起高强度活动。",
    ),
    StateHint.simple(
        "evening_sleepiness",
        ("这个点有点困了", "想早点睡"),
        "【晚上困了】这个点你有点困了。主动消息可以短一点、语气软一点，适合说想早点洗澡睡觉、想安静下来；不要约熬夜或继续玩。",
    ),
)
HINTS_BY_NAME = {hint.name: hint for hint in STATE_HINTS}

# Background states that last for days or a whole season (no social life this week, cold nights, winter, a sunny spell...).
# They would otherwise ride on every proactive message; one per message is plenty.
LINGERING = frozenset({"weather", "sunny", "season", "social", "temperature", "sedentary", "meal_time"})


def state_hints(context: str) -> list[str]:
    """Every hint that applies to ``context``, in prompt order."""
    text = str(context or "")
    return [hint_text for hint in STATE_HINTS if (hint_text := hint.pick(text))]


def proactive_hints(context: str, when: datetime, *, asking: bool = False) -> list[str]:
    """The hints for one proactive message: at most two acute states, in prompt order, plus one lingering state chosen per hour.

    A due follow-up (``asking``) is about him, so only illness stays, to keep the tone right.
    """
    text = str(context or "")
    found = [(hint.name, hint_text) for hint in STATE_HINTS if (hint_text := hint.pick(text))]
    if asking:
        return [hint_text for name, hint_text in found if name == "illness"]
    picked = [hint_text for name, hint_text in found if name not in LINGERING][:2]
    lingering = [hint_text for name, hint_text in found if name in LINGERING]
    if lingering:
        # crc32, not hour % n: proactive slots like 9/12/15/18 would always land on the same index
        picked.append(lingering[zlib.crc32(when.strftime("%Y%m%d%H").encode()) % len(lingering)])
    return picked
