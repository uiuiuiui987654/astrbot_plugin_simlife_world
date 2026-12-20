"""Solar terms, the turn of the seasons, the weather around today, and the owner's special days.

Everything here becomes short notes for the schedule generator; special days on
the day itself also become a proactive-message reason (through
:mod:`followups`).

``calendar_settings.special_days`` lines look like::

    11-20 主人生日
    2025-05-20 认识纪念日      # with a year: "认识纪念日（第 2 年）"
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from astrbot.api import logger

from .models import weather_for_date

try:
    from lunar_python import Solar
except ImportError:  # pragma: no cover - AstrBot installs requirements.txt
    Solar = None

# Approximate Gregorian dates (they move by at most a day between years);
# used when lunar_python is not available.
SOLAR_TERMS: tuple[tuple[int, int, str], ...] = (
    (1, 5, "小寒"), (1, 20, "大寒"), (2, 4, "立春"), (2, 19, "雨水"),
    (3, 5, "惊蛰"), (3, 20, "春分"), (4, 4, "清明"), (4, 20, "谷雨"),
    (5, 5, "立夏"), (5, 21, "小满"), (6, 5, "芒种"), (6, 21, "夏至"),
    (7, 7, "小暑"), (7, 22, "大暑"), (8, 7, "立秋"), (8, 23, "处暑"),
    (9, 7, "白露"), (9, 23, "秋分"), (10, 8, "寒露"), (10, 23, "霜降"),
    (11, 7, "立冬"), (11, 22, "小雪"), (12, 7, "大雪"), (12, 21, "冬至"),
)
TERM_NAMES = frozenset(name for _, _, name in SOLAR_TERMS)
SEASON_STARTS = {"立春": "春", "立夏": "夏", "立秋": "秋", "立冬": "冬"}
SEASON_FEEL = {
    "春": "天慢慢回暖，可以收起最厚的衣服",
    "夏": "开始热起来了，空调、冷饮和短袖都要安排上",
    "秋": "暑气还没完全散，早晚开始有凉意",
    "冬": "真正冷下来了，该把厚外套和被子翻出来",
}
CUSTOMS = {
    "立春": "咬春吃春卷",
    "清明": "踏青、吃青团",
    "立夏": "称体重、吃立夏蛋",
    "夏至": "吃凉面",
    "立秋": "贴秋膘",
    "冬至": "吃饺子或汤圆",
    "立冬": "吃饺子",
    "腊八节": "喝腊八粥",
}
TURN_DAYS = 3  # how long "季节刚换" is worth mentioning
UPCOMING_DAYS = 3
WEATHER_SWING = 5  # °C between yesterday's and today's high worth a note
LINE = re.compile(r"^\s*(?:(\d{4})-)?(\d{1,2})-(\d{1,2})\s+(.+?)\s*$")


def solar_term(day: date) -> str:
    if Solar is not None:
        try:
            name = Solar.fromYmd(day.year, day.month, day.day).getLunar().getJieQi()
            if name in TERM_NAMES:
                return name
            return ""
        except Exception:
            logger.debug("[模拟人生] 计算节气失败，改用近似日期", exc_info=True)
    for month, mday, name in SOLAR_TERMS:
        if (day.month, day.day) == (month, mday):
            return name
    return ""


def season_turn(day: date) -> tuple[str, int] | None:
    """``(season, days since it began)`` when a season began within :data:`TURN_DAYS` days."""
    for back in range(TURN_DAYS):
        name = solar_term(day - timedelta(days=back))
        if name in SEASON_STARTS:
            return SEASON_STARTS[name], back
    return None


# --------------------------------------------------------------- special days


def parse_special_days(lines: Any) -> list[dict[str, Any]]:
    """``[{"month", "day", "year" (or None), "name"}]`` from config lines; bad lines are skipped."""
    if isinstance(lines, str):
        lines = lines.splitlines()
    result = []
    for raw in lines or []:
        found = LINE.match(str(raw or ""))
        if not found:
            if str(raw or "").strip():
                logger.warning("[模拟人生] 看不懂的纪念日：%s（格式：11-20 主人生日）", raw)
            continue
        year, month, mday, name = found.groups()
        try:
            date(2000, int(month), int(mday))  # 2000 is a leap year, so 02-29 is allowed
        except ValueError:
            logger.warning("[模拟人生] 纪念日日期不存在：%s", raw)
            continue
        result.append({"year": int(year) if year else None, "month": int(month), "day": int(mday), "name": name})
    return result


def _occurs_on(item: dict[str, Any], day: date) -> bool:
    if (item["month"], item["day"]) == (day.month, day.day):
        return True
    # 02-29 is celebrated on 02-28 in other years
    leap = day.year % 4 == 0 and (day.year % 100 != 0 or day.year % 400 == 0)
    return (item["month"], item["day"]) == (2, 29) and (day.month, day.day) == (2, 28) and not leap


def label(item: dict[str, Any], day: date) -> str:
    years = day.year - item["year"] if item.get("year") else 0
    return f"{item['name']}（第 {years} 年）" if years > 0 else item["name"]


def special_days_on(items: list[dict[str, Any]], day: date) -> list[str]:
    return [label(item, day) for item in items if _occurs_on(item, day)]


def special_days_ahead(items: list[dict[str, Any]], day: date, days: int = UPCOMING_DAYS) -> list[tuple[int, str]]:
    found = []
    for ahead in range(1, days + 1):
        target = day + timedelta(days=ahead)
        found += [(ahead, name) for name in special_days_on(items, target)]
    return found


BIRTHDAY = re.compile(r"我(?:的)?生日(?:是|在)?\s*(?P<m>\d{1,2})\s*月\s*(?P<d>\d{1,2})\s*(?:号|日)?")
# 「今天是我生日」要说完整一句：后面跟标点、语气词或结尾，「今天是我生日的前一天」「…生日礼物到的日子」不算
BIRTHDAY_TODAY = re.compile(r"(?:今天(?:是)?我(?:的)?生日|我今天生日)(?=$|\s|[！!。.~～，,…啦呀哦了耶诶嘛])")
# 假设、愿望、相对日子：说的不是「今天就是他生日」
NOT_TODAY_MARKERS = ("要是", "如果", "假如", "假设", "希望", "就好了", "前一天", "后一天", "前天", "后天", "之前", "之后", "才是")
BIRTHDAY_NAME = "主人生日"


def birthday_in(text: str, today: date) -> tuple[str, bool] | None:
    """``("MM-DD", is_today)`` when he says when his birthday is, else ``None``."""
    message = str(text or "")
    if "吗" in message or "?" in message or "？" in message or message.startswith("/"):
        return None
    if BIRTHDAY_TODAY.search(message):
        if any(marker in message for marker in NOT_TODAY_MARKERS):
            return None
        return f"{today:%m-%d}", True
    found = BIRTHDAY.search(message)
    if not found:
        return None
    month, day = int(found.group("m")), int(found.group("d"))
    try:
        date(2000, month, day)
    except ValueError:
        return None
    return f"{month:02d}-{day:02d}", (month, day) == (today.month, today.day)


def add_birthday(config: dict, month_day: str, *, replace: bool = True) -> bool:
    """Put his birthday into ``calendar_settings.special_days``; ``False`` if it is there already.

    ``replace=False`` (a passing「今天是我生日」) never overwrites a different stored birthday;
    only an explicit date like「我生日是3月5号」corrects one.
    """
    settings = config.setdefault("calendar_settings", {})
    lines = [str(line) for line in settings.get("special_days", []) or []]
    for item in parse_special_days(lines):
        if f"{item['month']:02d}-{item['day']:02d}" == month_day and "生日" in item["name"]:
            return False
    if not replace and any(BIRTHDAY_NAME in line for line in lines):
        return False
    lines = [line for line in lines if not (BIRTHDAY_NAME in line)]  # a corrected date replaces the old one
    settings["special_days"] = lines + [f"{month_day} {BIRTHDAY_NAME}"]
    save = getattr(config, "save_config", None)
    if callable(save):
        save()
    return True


# ----------------------------------------------------------------- the notes


def weather_note(day: date, today_weather: Any = None) -> str:
    """Yesterday → today → tomorrow, so the day's plan and talk can mention the change."""
    yesterday, tomorrow = weather_for_date(day - timedelta(days=1)), weather_for_date(day + timedelta(days=1))
    today = today_weather or weather_for_date(day)
    note = f"天气走势：昨天 {yesterday.label} → 今天 {today.label} → 明天 {tomorrow.label}。"
    swing = today.temperature_high - yesterday.temperature_high
    if swing <= -WEATHER_SWING:
        note += f"今天比昨天冷了 {-swing}°C 左右，出门要多穿，可能会抱怨降温。"
    elif swing >= WEATHER_SWING:
        note += f"今天比昨天暖和 {swing}°C 左右，可以穿得轻便些。"
    if any(word in tomorrow.condition for word in ("雨", "雷")) and not any(word in today.condition for word in ("雨", "雷")):
        note += "明天要下雨，今天可以顺手准备伞或把要晒的东西收好。"
    return note


def context(config: dict, day: date) -> str:
    """All calendar notes for the generator; ``""`` when there is nothing to say."""
    settings = config.get("calendar_settings", {}) or {}
    lines = []
    if settings.get("weather_trend", True):
        lines.append(weather_note(day))
    if settings.get("solar_terms", True):
        term = solar_term(day)
        if term:
            custom = CUSTOMS.get(term, "")
            weatherish = any(word in term for word in ("雨", "雪", "露", "霜", "暑", "寒"))
            lines.append(
                f"今天是{term}" + (f"，可以应个景（比如{custom}），不必刻意。" if custom else "。")
                # 12-07「大雪」节气那天其实下小雨，日程却写「跟群里说今天下雨又下雪」
                + (f"「{term}」只是节气名，天气照上面的实际天气写，别当成今天真的{term}。" if weatherish else "")
            )
        turn = season_turn(day)
        if turn:
            season, back = turn
            lines.append(f"{'今天' if back == 0 else f'{back} 天前'}{season}天开始了：{SEASON_FEEL[season]}。")
    items = parse_special_days(settings.get("special_days", []))
    for name in special_days_on(items, day):
        lines.append(f"今天是「{name}」：日程里要有和这一天相关的安排（准备礼物、蛋糕、一句祝福、一起做点什么），但别把一整天都排满。")
    for ahead, name in special_days_ahead(items, day):
        lines.append(f"{ahead} 天后是「{name}」：可以开始悄悄准备了，别提前说破。")
    lines = [line for line in lines if line]
    return "日历与天气：\n" + "\n".join(f"- {line}" for line in lines) if lines else ""
