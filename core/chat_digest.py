"""A few lines a day about what they talked about, so it outlives the chat context.

Once a day (at the daily refresh) each private chat's messages since the last
digest are summarised by the model into two or three short lines ("聊了他面试
的事；周末想去爬山；他吐槽同事小王"). The last few days' lines are added to the
chat prompt, so after the conversation history has scrolled out of the model's
window she still knows what was said this week. One model call per chat per day,
and none on days without new messages.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from astrbot.api import logger

from .jsonio import STATE_LOCK, atomic_write_json
from .message_generator import OLDER_MARKS, PROACTIVE_MARK

FILE = "chat_digest.json"
KEEP_DAYS = 30
SHOWN_DAYS = 3
MAX_MESSAGES = 60
MIN_MESSAGES = 4
MAX_LINE_CHARS = 120
SESSION_PREFIX = "chat_digest_"
# 「他说明天下午要面试」: the words count from the line's date, not from today
RELATIVE_TIME = re.compile(r"[今明后昨前]天|[今明]晚|明早|[这下本]周|周末|下个?月|过几天|(?:周|星期|礼拜)[一二三四五六日天]")
PROMPT = (
    "下面是你和主人最近的一段私聊记录。用 2-3 条很短的要点记下聊了什么，方便以后想起来："
    "他说了自己的什么事、你们约了什么、有什么没说完的话题。只写事实。"
    "「主人：」那几行是他说的，他的事写「他……」；「你：」「你（主动说起）：」那几行是你自己说的、做的，"
    "要记就写成「我……」，别写成「他」；分不清是谁的事就不写。"
    "没说完的话题要写清楚具体是什么事（比如「他说周末想去爬山，还没定」），只记得「有件事没说完」、说不出是什么的就不记。"
    "每条不超过 25 个字；没有值得记的就只回「无」。\n\n{history}\n\n只输出要点，每行一条，不要编号以外的任何解释。"
)


def _load(data_dir: Path) -> dict[str, Any]:
    try:
        payload = json.loads((Path(data_dir) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"schema_version": 1, "sessions": {}}
    if not isinstance(payload, dict) or not isinstance(payload.get("sessions"), dict):
        return {"schema_version": 1, "sessions": {}}
    return payload


def _fingerprint(message: dict) -> str:
    return hashlib.sha1(json.dumps(message, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()[:16]


TAIL = 3  # 记下最后几条消息的指纹，按整段去找接着往下读的位置


def _window_end(messages: list[dict], tail: list[str], last_count: int) -> int | None:
    """``tail`` 这几条指纹在 ``messages`` 里结束的位置（下一条的下标）；找不到返回 ``None``。

    历史只会在前面被截掉、后面追加，所以真实位置一定不晚于上次记下的条数；
    优先用上次的条数原样对上，再找不晚于它的最近一处，最后才用更靠后的。
    """
    size = len(tail)
    prints = [_fingerprint(item) for item in messages]
    if size <= last_count <= len(messages) and prints[last_count - size : last_count] == tail:
        return last_count
    ends = [end for end in range(size, len(messages) + 1) if prints[end - size : end] == tail]
    if not ends:
        return None
    earlier = [end for end in ends if end <= last_count]
    return max(earlier) if earlier else min(ends)


def _chat_messages(history: list[dict]) -> list[dict]:
    return [item for item in history if isinstance(item, dict) and item.get("role") in ("user", "assistant")]


def new_messages(data_dir: Path, umo: str, history: list[dict]) -> list[dict]:
    """The messages after the one the last digest ended with (all of them if it is gone)."""
    with STATE_LOCK:
        session = _load(data_dir)["sessions"].get(umo, {})
    last = session.get("last_message")
    tail = session.get("last_tail")
    messages = _chat_messages(history)
    if isinstance(tail, list) and tail and all(isinstance(item, str) for item in tail):
        try:
            last_count = int(session.get("last_count") or 0)
        except (TypeError, ValueError):
            last_count = 0
        end = _window_end(messages, tail, last_count)
        if end is not None:
            return messages[end:][-MAX_MESSAGES:]
    if last:
        for index in range(len(messages) - 1, -1, -1):
            if _fingerprint(messages[index]) == last:
                return messages[index + 1:][-MAX_MESSAGES:]
    return messages[-MAX_MESSAGES:]


# 模型说「没有值得记的」的各种写法：无。/「无」/没有。/没有值得记的
NOTHING = ("无", "没有", "没什么", "暂无")
NOTHING_PREFIXES = ("没有值得", "没什么值得", "无值得")
_EDGE_PUNCT = " 　。.！!～~「」『』\"'“”‘’（）()：:"


def parse(reply: str) -> list[str]:
    lines = []
    for raw in str(reply or "").splitlines():
        line = re.sub(r"^\s*(?:[-*•·]|\d+[.、)）])\s*", "", raw).strip()
        key = line.strip(_EDGE_PUNCT)
        if not key or key in NOTHING or key.startswith(NOTHING_PREFIXES) or line.startswith(("以下", "要点")):
            continue
        lines.append(line[:MAX_LINE_CHARS])
    return lines[:3]


def store(
    data_dir: Path,
    umo: str,
    day: date,
    lines: list[str],
    last_message: dict | None,
    *,
    tail: list[dict] | None = None,
    count: int | None = None,
) -> None:
    with STATE_LOCK:
        payload = _load(data_dir)
        session = payload["sessions"].setdefault(umo, {"days": {}})
        session.setdefault("days", {})
        if lines:
            session["days"][day.isoformat()] = lines
        if last_message is not None:
            session["last_message"] = _fingerprint(last_message)
            # 这一天已经回顾过（模型回「无」也算），插件重载时不再重复回顾
            if str(session.get("digested") or "") < day.isoformat():
                session["digested"] = day.isoformat()
        if tail:
            session["last_tail"] = [_fingerprint(item) for item in tail]
            session["last_count"] = int(count or 0)
        oldest = (day - timedelta(days=KEEP_DAYS)).isoformat()
        session["days"] = {key: value for key, value in sorted(session["days"].items()) if key > oldest}
        atomic_write_json(Path(data_dir) / FILE, payload)


def already_digested(data_dir: Path, umo: str, day: date) -> bool:
    """``day`` 已经回顾过：插件重载/重启时的那次刷新不能再覆盖它。"""
    with STATE_LOCK:
        session = _load(data_dir)["sessions"].get(umo, {})
    done = str(session.get("digested") or "")
    if done:
        return done >= day.isoformat()
    return day.isoformat() in (session.get("days") or {})


def days(data_dir: Path, umo: str) -> dict[str, list[str]]:
    with STATE_LOCK:
        return dict(_load(data_dir)["sessions"].get(umo, {}).get("days", {}))


def chat_note(data_dir: Path, umo: str, today: date) -> str:
    recent = [(day, lines) for day, lines in sorted(days(data_dir, umo).items()) if day < today.isoformat()][-SHOWN_DAYS:]
    if not recent:
        return ""
    body = "；".join(
        f"{day[5:]}：" + "，".join(str(line).rstrip("。.") for line in lines) for day, lines in recent
    )
    # 三天后再读「他说明天下午要面试」，模型会当成从今天算的明天
    when = "日期是聊那天，里面的「明天」「下周」都按那天算，别当成从今天算；" if RELATIVE_TIME.search(body) else ""
    who = "里面的「他」是主人，「我」是你自己；" if "我" in body else ""
    return f"【最近聊过】{body}。{who}{when}这些是你记得的，聊到相关的自然接上；聊天记录里看不到的也别说自己忘了。"


async def digest(data_dir: Path, umo: str, history: list[dict], complete, day: date) -> list[str]:
    """Summarise what is new in ``history`` with ``complete(prompt, session_id) -> str``; stores and returns the lines."""
    if already_digested(data_dir, umo, day):
        return []
    fresh = new_messages(data_dir, umo, history)
    said = transcript(fresh)
    user_turns = sum(1 for speaker, _ in said if speaker == OWNER)
    if len(fresh) < MIN_MESSAGES or user_turns < 2:
        return []
    text = "\n".join(f"{speaker}：{line[:200]}" for speaker, line in said)
    reply = await complete(PROMPT.format(history=text), f"{SESSION_PREFIX}{umo}_{day.isoformat()}")
    lines = parse(reply)
    store(data_dir, umo, day, lines, fresh[-1], tail=fresh[-TAIL:], count=len(_chat_messages(history)))
    if lines:
        logger.info("[模拟人生] %s 的聊天回顾：%s", umo, "；".join(lines))
    return lines


OWNER = "主人"
HER = "你"
HER_OWN = "你（主动说起）"
# AstrBot / 本插件给他那一轮加的外壳，不是他说的话
_REMINDER = re.compile(r"<system_reminder>.*?</system_reminder>", re.S)
_DELAYED = re.compile(r"<delayed_user_messages>(.*?)</delayed_user_messages>", re.S)
_DELAYED_LINE = re.compile(r"^\s*\[[0-9:]+\]\s*[^：:\n]{1,16}[：:]\s*(.+?)\s*$")
PANEL_MARK = "（在观察窗里对你说）"


def _owner_lines(text: str) -> list[str]:
    """他那一轮里真正说的话：去掉时间提醒，延迟合并的一批拆回一句句。"""
    text = _REMINDER.sub("", text).strip()
    batch = _DELAYED.search(text)
    if batch:
        lines = [match.group(1) for raw in batch.group(1).splitlines() if (match := _DELAYED_LINE.match(raw))]
        rest = _DELAYED.sub("", text).strip()
        return lines + ([rest] if rest else [])
    if text.startswith(PANEL_MARK):
        # 观察窗动作「（你伸手牵住月月）」里的「你」是主人
        text = "（在观察窗里）" + text[len(PANEL_MARK):].replace("（你", "（主人")
    return [text] if text else []


def transcript(messages: list[dict]) -> list[tuple[str, str]]:
    """(谁说的, 说了什么)：插件写的主动消息提示整条跳过，她随后那条标成她主动说起的。"""
    lines: list[tuple[str, str]] = []
    proactive = False
    for item in messages:
        text = _plain(item.get("content")).strip()
        if item.get("role") == "user":
            proactive = text.startswith((PROACTIVE_MARK, *OLDER_MARKS))
            if not proactive:
                lines += [(OWNER, line) for line in _owner_lines(text)]
            continue
        text = _REMINDER.sub("", text).strip()
        if text:
            lines.append((HER_OWN if proactive else HER, text))
        proactive = False
    return lines


def _plain(content: Any) -> str:
    if isinstance(content, list):
        return " ".join(str(part.get("text", "")) for part in content if isinstance(part, dict) and part.get("type") == "text")
    return str(content or "")
