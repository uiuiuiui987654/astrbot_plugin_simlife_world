"""Days that are copies of each other.

Given the last few days as reference, the schedule model tends to hand back the same
afternoon every day (手账抄两段书摘 → 低强度拉伸 → 阳台摇椅听风铃 → 数位屏勾线稿试两支新笔刷)
and the same evening (浴盐泡澡听播客 → 黑胶翻杂志). Daily routines — sleep, washing up,
meals, getting dressed, the way there and back — are supposed to repeat; the free time
in between is what makes one day differ from the next. This module finds the free-time
blocks that came back on every recent day, so the prompt can name them and the plan
can be sent back when it copies them again.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any, Iterable

ROUTINE_WORDS = (
    "睡觉", "睡到", "入睡", "关灯", "起床", "洗漱", "护肤", "睡衣", "早餐", "早饭", "午饭", "午餐", "晚饭", "晚餐",
    "吃", "做早", "熬", "煮", "炒", "做饭", "收拾碗", "洗碗", "路上", "步行", "骑", "开车", "打车", "地铁", "公交",
    "出门", "回家", "玄关", "换鞋", "外出鞋", "午睡", "小睡",
    # a simulated run sent back three plans in a row for repeating 「睡眠」「午休」「睡眠」
    "睡眠", "午休", "就寝", "补觉", "上床", "早睡", "晚睡",
    # getting dressed: 「回衣帽间换好今天的…风，在全身镜前理了理领口」 every morning
    "衣帽间", "换好今天",
    # cooking written the way the menu asks for: 「做香菇豆腐煲（食材：…；做法：…）」
    "食材：", "做法：",
)
MIN_DAYS = 3
SIMILAR = 0.5
_CJK = re.compile(r"[\u4e00-\u9fff]")


def _activity(item: Any) -> str:
    if isinstance(item, dict):
        return str(item.get("activity") or "")
    return str(getattr(item, "activity", "") or "")


def _timeline(plan: Any) -> list[Any]:
    if isinstance(plan, dict):
        return list(plan.get("timeline") or [])
    return list(getattr(plan, "timeline", ()) or ())


def _pairs(text: str) -> set[str]:
    chars = _CJK.findall(text)
    return {a + b for a, b in zip(chars, chars[1:])}


def similar(a: str, b: str) -> bool:
    left, right = _pairs(a), _pairs(b)
    if not left or not right:
        return False
    return 2 * len(left & right) / (len(left) + len(right)) >= SIMILAR


def free_time(plan: Any) -> list[str]:
    """The day's activities that are not routine (sleep, meals, washing, travel...)."""
    return [
        text
        for text in (_activity(item).strip() for item in _timeline(plan))
        if text and not any(word in text for word in ROUTINE_WORDS)
    ]


def stale_activities(history_plans: Iterable[Any], days: int = MIN_DAYS) -> list[str]:
    """Free-time activities that showed up on each of the last ``days`` days (latest wording)."""
    recent = [free_time(plan) for plan in list(history_plans or [])[-days:]]
    if len(recent) < days:
        return []
    *earlier, latest = recent
    stale = []
    for text in latest:
        if all(any(similar(text, other) for other in day) for day in earlier):
            if not any(similar(text, kept) for kept in stale):
                stale.append(text)
    return stale


def copied(plan_items: Iterable[Any], stale: list[str]) -> list[str]:
    """Today's free-time activities that repeat one of ``stale`` again."""
    today = free_time({"timeline": list(plan_items)})
    return [text for text in today if any(similar(text, old) for old in stale)]


def allowed_copies(stale: list[str]) -> int:
    """How many of the stale blocks may come back: a habit or two is fine, the whole day is not."""
    return max(2, len(stale) // 2)


def prompt_block(stale: list[str]) -> str:
    if not stale:
        return ""
    listed = "、".join(f"「{text}」" for text in stale[:8])
    return (
        "【别过成复制粘贴的一天】最近几天每天都有这些：" + listed + "。"
        f"真人不会天天一模一样：今天这些里最多留 {allowed_copies(stale)} 件（真正的习惯可以留），"
        "其余换成别的事、换个地方，或者干脆不做；留下的也写出今天有什么不同"
        "（看到第几页了、画的是什么、换了哪张唱片），别照抄原句。"
        "空出来的时间可以做些平时没做过的：出门见朋友、学点新东西、收拾一个角落、追一部剧、发会儿呆都行。"
    )


def check(plan_items: Iterable[Any], stale: list[str]) -> None:
    """Raise ``ValueError`` when the plan copies too many of the stale blocks."""
    if not stale:
        return
    again = copied(plan_items, stale)
    if len(again) > allowed_copies(stale):
        listed = "、".join(f"「{text}」" for text in again[:6])
        raise ValueError(
            f"日程和前几天几乎一样：{listed} 又出现了。最多保留 {allowed_copies(stale)} 件，"
            "其余换成不同的活动，留下的也要写出今天的不同。"
        )


# Copying yesterday. stale_activities only flags what came back on three days running, so a
# day that took half its evening from yesterday word for word passed (2026-12-15: 6 of 12
# free-time blocks — 睡前读物、听风声放空、影音室纪录片… — were yesterday's sentences).
COPY_SIMILAR = 0.8  # near-identical wording, not "she reads again"
MIN_COPIES = 3  # a habit or three may stay the same


def _overlap(a: str, b: str) -> float:
    left, right = _pairs(a), _pairs(b)
    if not left or not right:
        return 0.0
    return 2 * len(left & right) / (len(left) + len(right))


def yesterday_free_time(history_plans: Iterable[Any], target) -> list[str]:
    """Free-time blocks of the day before ``target`` when it is the last history plan, else ``[]``."""
    plans = list(history_plans or [])
    if not plans:
        return []
    latest = plans[-1]
    day = str(latest.get("date") if isinstance(latest, dict) else getattr(latest, "date", "") or "")
    try:
        if date.fromisoformat(day[:10]) != target - timedelta(days=1):
            return []
    except (TypeError, ValueError):
        return []
    return free_time(latest)


def copied_from_yesterday(plan_items: Iterable[Any], yesterday: list[str]) -> list[str]:
    """Today's free-time blocks that are near word-for-word one of yesterday's."""
    if not yesterday:
        return []
    today = free_time({"timeline": list(plan_items)})
    return [text for text in today if any(_overlap(text, old) >= COPY_SIMILAR for old in yesterday)]


def too_much_like_yesterday(plan_items: Iterable[Any], yesterday: list[str]) -> list[str]:
    """The copied blocks when there are more than a few (and more than a third of the free time)."""
    items = list(plan_items)
    again = copied_from_yesterday(items, yesterday)
    free = len(free_time({"timeline": items}))
    return again if len(again) > max(MIN_COPIES, free // 3) else []


def check_yesterday(plan_items: Iterable[Any], yesterday: list[str]) -> None:
    """Raise ``ValueError`` when the plan copies too many of yesterday's blocks word for word."""
    again = too_much_like_yesterday(plan_items, yesterday)
    if again:
        listed = "、".join(f"「{text}」" for text in again[:6])
        raise ValueError(
            f"日程和昨天有 {len(again)} 段几乎一字不差：{listed}。"
            "换成别的事，或者写出今天有什么不同（看到哪了、换了什么、在哪儿做），别照抄昨天的原句。"
        )


# The routine itself. It is supposed to come back every day, but not in the same words: for a
# week every morning read 「起床洗漱，灌一杯温水，把银白长发松松扎成低马尾」 and every night
# 「坐在梳妆台前慢慢涂护肤品，香薰机滴了两滴精油」; 12-17 and 12-18 both rode the bus past
# 「车窗外的太阳亮得晃眼，街上旗子被晒得垂着」. The model copies what it is shown, so the days it
# is given as reference carry the routine without its wording (brief), and a day that still
# repeats yesterday's routine sentences is sent back.
ROUTINE_SIMILAR = 0.7
MAX_ROUTINE_COPIES = 3
_CLAUSE_END = re.compile(r"[，,；;。（(]")
ROUTINE_RULE = (
    "【例行的事别天天同一句】起床洗漱、换衣服、护肤、路上、睡前这些每天都有，写法却不必每天一样："
    "多数时候一句带过就行（「起床洗漱」「坐公交去菜市场」），偶尔写一个今天才有的细节"
    "（水太凉、头发打结了、车上没座）。不要每天都是同一杯温水、同一个发型、同一句车窗外的风景、同样的两滴精油。"
)


def is_routine(text: str) -> bool:
    return any(word in str(text or "") for word in ROUTINE_WORDS)


def brief(text: str) -> str:
    """A routine block without its wording: 「起床洗漱，灌一杯温水，把银白长发…」 → 「起床洗漱」.

    What it was stays (which dish, where the bus went, which pajamas); how it was put does not.
    Free-time blocks come back unchanged.
    """
    text = str(text or "").strip()
    if not is_routine(text):
        return text
    head = _CLAUSE_END.split(text, 1)[0].strip()
    return head if len(head) >= 2 else text


def routine_sentences(plan: Any) -> list[str]:
    """The day's routine blocks that were written out (more than one clause)."""
    return [
        text
        for text in (_activity(item).strip() for item in _timeline(plan))
        if text and is_routine(text) and brief(text) != text
    ]


def yesterday_routine(history_plans: Iterable[Any], target) -> list[str]:
    """Yesterday's written-out routine blocks when the last history plan is the day before ``target``."""
    plans = list(history_plans or [])
    if not plans or not _is_day_before(plans[-1], target):
        return []
    return routine_sentences(plans[-1])


def _is_day_before(plan: Any, target) -> bool:
    day = str(plan.get("date") if isinstance(plan, dict) else getattr(plan, "date", "") or "")
    try:
        return date.fromisoformat(day[:10]) == target - timedelta(days=1)
    except (TypeError, ValueError):
        return False


def routine_copies(plan_items: Iterable[Any], routine: list[str]) -> list[str]:
    """Today's written-out routine blocks that are nearly yesterday's sentences."""
    if not routine:
        return []
    today = routine_sentences({"timeline": list(plan_items)})
    return [text for text in today if any(_overlap(text, old) >= ROUTINE_SIMILAR for old in routine)]


def check_routine(plan_items: Iterable[Any], routine: list[str]) -> None:
    """Raise ``ValueError`` when more than a few routine blocks repeat yesterday's wording."""
    again = routine_copies(plan_items, routine)
    if len(again) > MAX_ROUTINE_COPIES:
        listed = "、".join(f"「{text}」" for text in again[:5])
        raise ValueError(
            f"有 {len(again)} 段例行的事和昨天几乎是同一句：{listed}。"
            "这些事可以照做，但换个写法：一句带过，或者写一个今天才有的细节，别再用昨天的原句。"
        )


WORK_THEME = "工作日"
JOB_WORDS = (
    "职业", "工作", "上班", "公司", "单位", "同事", "老板", "兼职", "打工", "学生", "上学", "上课", "大学", "老师",
    "设计师", "画师", "插画", "程序员", "店员", "护士", "医生", "主播", "作家", "编辑", "自由职业", "工作室",
)


_OWNER_CLAUSE_WORDS = ("主人", "他", "对方", "哥哥")
_NEGATED = re.compile(r"(不用|不必|不需要|没有|没在|没|不是|无|不)\s*$")


def has_job(persona_prompt: str) -> bool:
    """Whether the persona gives her any work or school to go to.

    Only clauses about her count: 「主人工作累了…」 is his job, and 「不用上班」「没有工作」 say she has none.
    """
    for clause in re.split(r"[，,。；;！!？?\n]", str(persona_prompt or "")):
        if any(word in clause.replace("其他", "") for word in _OWNER_CLAUSE_WORDS):
            continue
        for word in JOB_WORDS:
            index = clause.find(word)
            while index >= 0:
                if not _NEGATED.search(clause[:index]):
                    return True
                index = clause.find(word, index + 1)
    return False

# Things a person picks up on a whim. Whether one sticks is up to the habit tracker.
NEW_THINGS = (
    ("钩针", "跟着视频学钩针，先钩一个杯垫"),
    ("尤克里里", "翻出尤克里里，跟着教程学一首简单的歌"),
    ("烘焙", "第一次试着烤戚风蛋糕"),
    ("养多肉", "去花市挑两盆多肉回来养"),
    ("拼图", "开一盒一千片的拼图，先拼边框"),
    ("日语", "下个背单词软件，开始学五十音"),
    ("胶片", "翻出旧胶片机，出门拍一卷"),
    ("书法", "买了字帖，晚上练半小时硬笔字"),
    ("骑行", "骑车去一条没走过的路线"),
    ("游泳", "办张游泳卡，去泳馆游几圈"),
    ("手冲咖啡", "研究手冲咖啡，试两种豆子"),
    ("纪录片", "开始追一部讲海洋的纪录片"),
    ("羽毛球", "约人去打一次羽毛球"),
    ("香薰蜡烛", "买材料自己做一个香薰蜡烛"),
    ("播客", "找一档新播客，从第一期听起"),
)
NOVELTY_CHANCE = 0.1


def novelty_block(persona_id: str, target, history_plans: Iterable[Any], rng=None) -> str:
    """Now and then (about one day in ten) something new she feels like trying today."""
    import random

    rng = rng or random.Random(f"{persona_id}:{getattr(target, 'isoformat', lambda: target)()}:new")
    if rng.random() >= NOVELTY_CHANCE:
        return ""
    seen = " ".join(_activity(item) for plan in history_plans or [] for item in _timeline(plan))
    fresh = [(key, idea) for key, idea in NEW_THINGS if key not in seen]
    if not fresh:
        return ""
    _key, idea = rng.choice(fresh)
    return (
        f"【想试试的新东西】她今天心血来潮想试试：{idea}。挑一段合适的空闲时间安排上（activity 里写清楚），"
        "第一次做难免手生或者半途而废，那也很正常；以后要不要接着做，看她自己喜不喜欢。"
    )


def _clock(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


def _hhmm(text: str, default: int) -> int:
    try:
        hour, minute = str(text).split(":")[:2]
        return int(hour) * 60 + int(minute)
    except (TypeError, ValueError):
        return default


def night(plan_items: Iterable[Any]) -> tuple[int, int] | None:
    """``(wake, bedtime)`` in minutes after midnight from the day's two sleep blocks."""
    items = sorted(plan_items, key=lambda item: _hhmm(_get(item, "start"), 0))
    wake = bedtime = None
    for item in items:
        asleep = str(_get(item, "state") or "") == "sleep"
        start, end = _hhmm(_get(item, "start"), 0), _hhmm(_get(item, "end"), 0) if _get(item, "end") != "24:00" else 24 * 60
        if asleep and start == (wake or 0):
            wake = end  # contiguous sleep blocks from midnight
        if asleep and end == 24 * 60:
            bedtime = start
    if wake is None or bedtime is None:
        return None
    return wake, bedtime


def _get(item: Any, key: str) -> Any:
    return item.get(key) if isinstance(item, dict) else getattr(item, key, "")


def check_sleep(plan_items: Iterable[Any], wake_time: str, sleep_time: str, *, weekend: bool, rest_more: bool) -> None:
    """Raise ``ValueError`` when she sleeps far longer, or keeps far other hours, than her rhythm.

    There was only a minimum, so plans drifted to getting up at 09:40 and lights out at 21:50
    — almost twelve hours a night, every night, against a 07:00 / 23:30 rhythm.
    """
    found = night(list(plan_items))
    if found is None:
        return
    wake, bedtime = found
    usual_wake, usual_bed = _hhmm(wake_time, 7 * 60), _hhmm(sleep_time, 23 * 60 + 30)
    if usual_bed < 6 * 60:
        usual_bed += 24 * 60  # "01:00" means after midnight
    hours = wake + (24 * 60 - bedtime)
    usual = usual_wake + 24 * 60 - usual_bed  # 设置里的作息本身一晚多长；按设置睡不能被判成睡太久
    cap = max(570, usual + 60) + (60 if rest_more else 0) + (60 if weekend else 0)
    problems = []
    if hours > cap:
        problems.append(f"一晚睡了约 {hours // 60} 小时 {hours % 60} 分（{_clock(bedtime)} 睡、{_clock(wake)} 起），最多 {cap // 60} 小时 {cap % 60} 分")
    late = wake - usual_wake
    if not rest_more and late > (180 if weekend else 120):
        problems.append(f"{_clock(wake)} 才起床，比平时的 {wake_time} 晚太多")
    if not rest_more and usual_bed - bedtime > 120:
        problems.append(f"{_clock(bedtime)} 就睡了，比平时的 {sleep_time} 早太多")
    if problems:
        raise ValueError("作息不对：" + "；".join(problems) + f"。按起床 {wake_time}、入睡 {sleep_time} 左右安排。")
WORK_MINUTES = 120


def pick_theme(options: Iterable[Any], target, recent_themes: list[str], *, day_off: bool, rng=None, job: bool = True) -> str:
    """Today's theme: not the one she had yesterday or two days running, no work day on days off.

    The theme used to be drawn uniformly every day, so she had "自我提升日" three days in a
    row and "工作日" on a Sunday. Work days get double weight on ordinary weekdays.
    """
    import random

    rng = rng or random
    pool = [str(value).strip() for value in options or [] if str(value).strip()]
    if not pool:
        return ""
    recent = [str(theme or "") for theme in recent_themes[-2:]]
    choices = [theme for theme in pool if not (recent and theme == recent[-1])]
    if day_off or not job:
        # without a job in her persona a "work day" makes the model invent a different one each time
        choices = [theme for theme in choices if theme != WORK_THEME]
    choices = choices or pool
    weights = [2 if theme == WORK_THEME and not day_off else 1 for theme in choices]
    return rng.choices(choices, weights=weights, k=1)[0]


def honest_theme(theme: str, work_minutes: int) -> str:
    """The theme the finished day actually had: a "工作日" without real work was a day off."""
    if theme == WORK_THEME and work_minutes < WORK_MINUTES:
        return "休闲日"
    return theme
