"""Things the owner mentioned that are worth asking about later.

"明天下午面试" or "我有点发烧" in a private chat becomes a follow-up that falls
due once there should be news (after the interview, a few hours later), and
becomes a reason for the next proactive message: "面试怎么样了？". It is closed
when that message has been sent, when the owner brings the topic up again
after it is due, or when it expires.

Extraction is rule-based on purpose: it runs on every incoming message and must
cost nothing — no model call.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from astrbot.api import logger

from .jsonio import STATE_LOCK, atomic_write_json

FILE = "followups.json"
MAX_PER_SESSION = 20
SNIPPET_CHARS = 40

# topic -> words; the first matching topic names the follow-up
EVENTS: dict[str, tuple[str, ...]] = {
    "面试": ("面试", "笔试", "面签"),
    "考试": ("考试", "期末", "期中", "考研", "四级", "六级", "考证", "答辩"),
    "体检": ("体检", "复查", "看医生", "看病", "去医院", "拔牙", "手术"),
    "出差": ("出差",),
    "加班": ("加班", "通宵"),
    "开会": ("汇报", "述职", "开会", "评审", "路演"),
    "比赛": ("比赛", "演出", "表演", "马拉松"),
    "出行": ("航班", "飞机", "高铁", "火车", "出发", "旅游", "回老家"),
    "搬家": ("搬家",),
    "约会": ("约会", "相亲", "见家长"),
    "聚会": ("聚餐", "聚会", "团建", "婚礼"),
}
SPECIAL_DAY = "纪念日"
WEEKLY_NOTE = "周记"
HER_PROMISE = "她答应的"
MISSING_HIM = "想你了"
OWN_TOPICS = frozenset({SPECIAL_DAY, WEEKLY_NOTE, HER_PROMISE, MISSING_HIM})  # queued by the plugin, not mentioned by the owner
HEALTH_WORDS = ("感冒", "发烧", "头疼", "头痛", "胃疼", "肚子疼", "不舒服", "生病", "咳嗽", "嗓子疼", "拉肚子")
HEALTH_DELAY = timedelta(hours=4)
HEALTH_TTL = timedelta(hours=36)
EVENT_TTL = timedelta(days=2)
NEGATIONS = ("不用", "取消", "不去", "没有", "推迟到", "改到")

WEEKDAYS = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}
DAY_WORDS = {"今天": 0, "今晚": 0, "今早": 0, "明天": 1, "明早": 1, "明晚": 1, "后天": 2}
CLOCK = re.compile(r"(上午|早上|中午|下午|傍晚|晚上|今晚|明晚)?\s*(\d{1,2})\s*(?:点|:|：)(半|\d{2})?")
WEEKDAY = re.compile(r"(下|这|本)?(?:周|星期|礼拜)([一二三四五六日天])")
MONTH_DAY = re.compile(r"(\d{1,2})\s*(?:号|日)")
PART_OF_DAY = {"早上": 9, "上午": 10, "中午": 12, "下午": 15, "傍晚": 18, "晚上": 20, "今晚": 20, "明晚": 20}


def _event_day(text: str, today: date) -> date | None:
    for word, offset in DAY_WORDS.items():
        if word in text:
            return today + timedelta(days=offset)
    found = WEEKDAY.search(text)
    if found:
        prefix, name = found.groups()
        ahead = (WEEKDAYS[name] - today.weekday()) % 7
        if prefix == "下":
            ahead += 7
        return today + timedelta(days=ahead)
    if "周末" in text:
        return today + timedelta(days=(5 - today.weekday()) % 7)
    found = MONTH_DAY.search(text)
    if found:
        day = int(found.group(1))
        try:
            candidate = today.replace(day=day)
        except ValueError:
            return None
        if candidate < today:
            month = today.month % 12 + 1
            try:
                candidate = candidate.replace(year=today.year + (month == 1), month=month)
            except ValueError:
                return None
        return candidate
    return None


def _event_hour(text: str) -> float | None:
    found = CLOCK.search(text)
    if found:
        part, hour, minute = found.groups()
        value = int(hour)
        if part in {"下午", "傍晚", "晚上", "今晚", "明晚"} and value < 12:
            value += 12
        if value > 23:
            return None
        return value + (0.5 if minute == "半" else int(minute) / 60 if minute else 0)
    for word, hour in PART_OF_DAY.items():
        if word in text:
            return float(hour)
    return None


def _snippet(text: str, word: str) -> str:
    """The clause around ``word``, trimmed to a short quote."""
    clauses = re.split(r"[。！？!?\n，,；;]", text)
    for clause in clauses:
        if word in clause:
            clause = clause.strip()
            return clause if len(clause) <= SNIPPET_CHARS else clause[: SNIPPET_CHARS - 1] + "…"
    return text[:SNIPPET_CHARS]


def extract(text: str, now: datetime) -> list[dict[str, Any]]:
    """Follow-ups found in one message (at most one per topic)."""
    text = str(text or "").strip()
    if not text or text.startswith("/") or len(text) > 400:
        return []
    found: list[dict[str, Any]] = []
    for topic, words in EVENTS.items():
        word = next((item for item in words if item in text), "")
        if not word:
            continue
        snippet = _snippet(text, word)
        if any(negation in snippet for negation in NEGATIONS):
            continue
        day = _event_day(snippet, now.date()) or _event_day(text, now.date())
        if day is None:
            continue
        hour = _event_hour(snippet)
        if hour is None:
            start = None
            due = datetime.combine(day, time(18, 30), tzinfo=now.tzinfo)
        else:
            start = datetime.combine(day, time(0), tzinfo=now.tzinfo) + timedelta(hours=hour)
            due = start + timedelta(hours=2)
        if due <= now:
            continue
        found.append({
            "topic": topic, "word": word, "text": snippet, "due": due, "expires": due + EVENT_TTL,
            "day": day.isoformat(), "at": start.isoformat(timespec="minutes") if start else "",
        })
    word = next((item for item in HEALTH_WORDS if item in text), "")
    if word:
        snippet = _snippet(text, word)
        recovered = any(negation in text for negation in ("没有", "不是", "好了", "好多了")) or any(
            prefix + word in text for prefix in ("不", "没")
        )
        if not recovered:
            due = now + HEALTH_DELAY
            found.append({"topic": "身体", "word": word, "text": snippet, "due": due, "expires": now + HEALTH_TTL})
    return found


# ------------------------------------------------------------------ storage


def _load(data_dir: Path) -> dict[str, Any]:
    try:
        payload = json.loads((Path(data_dir) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"schema_version": 1, "sessions": {}}
    if not isinstance(payload, dict) or not isinstance(payload.get("sessions"), dict):
        return {"schema_version": 1, "sessions": {}}
    return payload


def _save(data_dir: Path, payload: dict[str, Any]) -> None:
    atomic_write_json(Path(data_dir) / FILE, payload)


def _when(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def _live(items: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    kept = []
    for item in items:
        expires = _when(item.get("expires"))
        if item.get("done") or expires is None or expires <= now:
            continue
        kept.append(item)
    return kept[-MAX_PER_SESSION:]


def note_message(data_dir: Path, umo: str, text: str, now: datetime) -> list[dict[str, Any]]:
    """Close follow-ups the owner just talked about, then add new ones from ``text``. Returns the new ones."""
    message = str(text or "")
    new = extract(message, now)
    if not new and not message.strip():
        return []
    with STATE_LOCK:
        payload = _load(data_dir)
        items = _live(payload["sessions"].get(umo, []), now)
        for item in items:
            due = _when(item.get("due"))
            word = str(item.get("word") or "")
            if word and due is not None and due <= now and word in message:
                item["done"] = "owner_mentioned"  # they told us themselves; no need to ask
        topics = {item.get("topic") for item in new}
        # a new mention of the same thing replaces the older one (e.g. the time changed)
        items = [item for item in items if item.get("done") or item.get("topic") not in topics]
        added = []
        for found in new:
            key = hashlib.sha1(f"{umo}|{found['topic']}|{found['due'].isoformat()}".encode()).hexdigest()[:10]
            entry = {
                "id": key,
                "topic": found["topic"],
                "word": found["word"],
                "text": found["text"],
                "mentioned_at": now.isoformat(timespec="minutes"),
                "due": found["due"].isoformat(timespec="minutes"),
                "expires": found["expires"].isoformat(timespec="minutes"),
            }
            if found.get("day"):
                entry["day"], entry["at"] = found["day"], found.get("at") or ""
            items.append(entry)
            added.append(entry)
        if not added and not any(item.get("done") for item in items):
            return []
        payload["sessions"][umo] = _live(items, now) + [item for item in items if item.get("done")][-5:]
        _save(data_dir, payload)
    for entry in added:
        logger.info("[模拟人生] 记下待跟进：%s（%s 之后可以问问）", entry["topic"], entry["due"])
    return added


def add(
    data_dir: Path,
    umo: str,
    *,
    topic: str,
    text: str,
    due: datetime,
    expires: datetime,
    now: datetime,
    extra: dict[str, Any] | None = None,
) -> bool:
    """Add one follow-up directly (special days); ``False`` when the same one exists already."""
    key = hashlib.sha1(f"{umo}|{topic}|{text}|{due.date().isoformat()}".encode()).hexdigest()[:10]
    with STATE_LOCK:
        payload = _load(data_dir)
        items = payload["sessions"].get(umo, [])
        if any(item.get("id") == key for item in items):
            return False
        items = _live(items, now) + [item for item in items if item.get("done")][-5:]
        items.append(
            {
                "id": key,
                "topic": topic,
                "word": "",
                "text": text,
                "mentioned_at": now.isoformat(timespec="minutes"),
                "due": due.isoformat(timespec="minutes"),
                "expires": expires.isoformat(timespec="minutes"),
                **(extra or {}),
            }
        )
        payload["sessions"][umo] = items
        _save(data_dir, payload)
    return True


def pending(data_dir: Path, umo: str, now: datetime) -> list[dict[str, Any]]:
    """Open follow-ups of a session, earliest due first (including ones not due yet)."""
    with STATE_LOCK:
        items = _live(_load(data_dir)["sessions"].get(umo, []), now)
    return sorted(items, key=lambda item: str(item.get("due")))


def all_pending(data_dir: Path, now: datetime) -> list[dict[str, Any]]:
    """Open follow-ups of every chat (each with its ``umo``), earliest due first."""
    with STATE_LOCK:
        sessions = _load(data_dir)["sessions"]
    items = [{**item, "umo": umo} for umo, entries in sessions.items() for item in _live(entries, now)]
    return sorted(items, key=lambda item: str(item.get("due")))


def mentioned_on_between(data_dir: Path, start: str, end: str) -> list[dict[str, Any]]:
    """Follow-ups the owner mentioned from ``start`` to ``end`` (ISO dates, inclusive), earliest first."""
    with STATE_LOCK:
        sessions = _load(data_dir)["sessions"]
    items = [
        item
        for entries in sessions.values()
        for item in entries
        if start <= str(item.get("mentioned_at") or "")[:10] <= end and item.get("topic") not in OWN_TOPICS
    ]
    return sorted(items, key=lambda item: str(item.get("mentioned_at")))


def mentioned_on(data_dir: Path, day: str) -> list[dict[str, Any]]:
    """Every follow-up first mentioned on ``day`` (any chat, closed ones included), except special days."""
    with STATE_LOCK:
        sessions = _load(data_dir)["sessions"]
    return [
        item
        for entries in sessions.values()
        for item in entries
        if str(item.get("mentioned_at") or "").startswith(day) and item.get("topic") not in OWN_TOPICS
    ]


# which due follow-up is taken first: his day, then what he told her, then her own
PRIORITY = {SPECIAL_DAY: 0, MISSING_HIM: 2, WEEKLY_NOTE: 2, HER_PROMISE: 3}
OWNER_PRIORITY = 1


def due(data_dir: Path, umo: str, now: datetime) -> dict[str, Any] | None:
    """The most important follow-up that is due now (oldest first within the same rank), if any."""
    ready = []
    for item in pending(data_dir, umo, now):
        moment = _when(item.get("due"))
        if moment is not None and moment <= now:
            ready.append(item)
    if not ready:
        return None
    return min(ready, key=lambda item: (PRIORITY.get(str(item.get("topic")), OWNER_PRIORITY), str(item.get("due"))))


def close_topic(data_dir: Path, umo: str, topic: str, reason: str = "resolved") -> None:
    with STATE_LOCK:
        payload = _load(data_dir)
        changed = False
        for item in payload["sessions"].get(umo, []):
            if item.get("topic") == topic and not item.get("done"):
                item["done"] = reason
                changed = True
        if changed:
            _save(data_dir, payload)


def mark_done(data_dir: Path, umo: str, item_id: str, reason: str = "asked") -> None:
    with STATE_LOCK:
        payload = _load(data_dir)
        for item in payload["sessions"].get(umo, []):
            if item.get("id") == item_id:
                item["done"] = reason
        _save(data_dir, payload)


TIMELINE_DAYS = 3
_WEEKDAY_NAMES = "一二三四五六日"


def _say_day(day: date, today: date) -> str:
    offset = (day - today).days
    word = {-2: "前天", -1: "昨天", 0: "今天", 1: "明天", 2: "后天"}.get(offset)
    return word or f"{day.month}月{day.day}日（周{_WEEKDAY_NAMES[day.weekday()]}）"


def chat_timeline_note(data_dir: Path, umo: str, now: datetime) -> str:
    """When the things he mentioned happen, said from today: the chat model can't count days.

    A real run: on 11-10 he said "明天下午3点面试"; on 11-11 at 22:50 she answered his good night
    with "面试时记得保持自信" — the interview had been that afternoon. "明天" in the old
    message means 11-11, which the model read as still ahead.
    """
    with STATE_LOCK:
        entries = list(_load(data_dir)["sessions"].get(umo, []))
    today = now.date()
    lines = []
    for item in entries:
        if item.get("topic") not in EVENTS:
            continue
        try:
            day = date.fromisoformat(str(item.get("day") or str(item.get("due") or "")[:10]))
        except ValueError:
            continue
        if not -TIMELINE_DAYS <= (day - today).days <= 14:
            continue
        at = _when(item.get("at"))
        when = _say_day(day, today) + (at.strftime(" %H:%M") if at else "")
        moment = at or datetime.combine(day, time(23, 59), tzinfo=now.tzinfo)
        # a real run: at 15:00 on the day of a 15:00 interview she told him "别熬到面试"
        if at and timedelta(0) < moment - now <= timedelta(hours=2):
            minutes = int((moment - now).total_seconds() // 60)
            state = f"马上就到，还有{minutes}分钟" if minutes < 60 else "快到了，还有一个多小时"
        elif moment > now:
            state = "还没到"
        elif item.get("done") == "owner_mentioned":
            state = "已经过去了，他跟你说过情况了"
        elif at is None and day == today:
            state = "就是今天，可能还没结束"
        elif now - moment <= timedelta(hours=2):
            state = "就是这会儿，刚开始不久，可能还没结束，结果他还没说"
        else:
            state = "已经过去了，结果他还没说"
        lines.append(f"- 他说的「{item.get('text')}」→ {when}，{state}。")
    if not lines:
        return ""
    return (
        "【他说过的事，按现在的时间算】\n" + "\n".join(lines[-4:])
        + "\n他原话里的「明天」「下周」是按他说话那天算的；聊到这些事时按上面的时间说，"
        "已经过去的别再当成还没发生（别再说「到时候加油」），还没到的别当成已经过去。"
    )


NOT_HEARD = "你还不知道结果，别写「听说」「听说有好消息」，直接问他。"


def label(item: dict[str, Any]) -> str:
    """How a follow-up is listed to the owner."""
    if item.get("topic") == WEEKLY_NOTE:
        return "周日晚上的周记"
    if item.get("topic") == HER_PROMISE:
        return f"她答应你：{item.get('text')}"
    if item.get("topic") == MISSING_HIM:
        return f"你{item.get('text')}，她想问问你"
    return str(item.get("text") or "")


def intent_for(item: dict[str, Any], now: datetime) -> str:
    """The proactive-message reason built from a due follow-up."""
    if item.get("topic") == MISSING_HIM:
        from .absence import check_in_intent

        return check_in_intent(int(item.get("days") or 2))
    if item.get("topic") == HER_PROMISE:
        from .her_promises import intent_for as promise_intent

        return promise_intent(str(item.get("text") or ""))
    if item.get("topic") == WEEKLY_NOTE:
        from .weekly_note import intent_for as weekly_intent

        return weekly_intent(str(item.get("text") or ""))
    if item.get("topic") == SPECIAL_DAY:
        from .owner_gifts import mention

        gift = mention(item.get("gift") or {})
        return (
            f"今天是「{item.get('text')}」。想在今天第一时间跟主人说点什么："
            "祝福、一个小惊喜的预告，或者只是说你记得。要真心、具体，别像节日群发。"
            + (f"\n{gift}" if gift else "")
        )
    mentioned = _when(item.get("mentioned_at"))
    when = ""
    if mentioned is not None:
        days = (now.date() - mentioned.date()).days
        when = "今天" if days <= 0 else "昨天" if days == 1 else "前天" if days == 2 else f"{days}天前"
    if item.get("topic") == "身体":
        return (
            f"主人{when}说过「{item.get('text')}」，过了几个小时了，想问问现在好点没有。"
            "关心要具体自然，像惦记着他，不要像医生问诊，也不要一次问一大串。"
        )
    return (
        f"主人{when}提到「{item.get('text')}」，现在应该已经有结果了，想问问怎么样。"
        "自然地问一句，可以带上自己的期待或安慰，不要像在核对日程。"
        # a real one: "我正边吃边想你说的面试结果，听说有好消息吗？" — she had heard nothing
        + NOT_HEARD
    )
