"""群里即时接话：她自己看群消息、自己决定插不插一句，不靠别的插件。

以前群里「没@她也接话」要靠群聊增强类插件（或 AstrBot 自带的主动回复），
和模拟人生自己的群聊主动消息各管各的，开两个就会抢着回、重复回。
这里把它收进插件里：

- 群消息进来时记一份到内存（``GroupLog``），接话和群里主动消息都从这里读群友在聊什么；
  刚重启、内存里还没有时才去读 AstrBot 的群聊消息记录。
- 每条群消息按概率决定「要不要想一想」：叫到她的名字几乎一定想，她刚说过话后的接茬更容易，
  普通闲聊偶尔想。
- 想接的话先等群里停顿几秒（一阵消息只想一次），再交给主动消息那套流程让模型决定说不说、说什么。
- 次数有上限（每小时想几次、每天说几句、两句之间至少隔多久），不会刷屏。
- 「闭嘴」后的安静、今天说了几句、连着几句没人理，存在数据目录的 ``group_chime_state.json`` 里，
  重启插件不清零。

被@、被回复的消息 AstrBot 自己会回，这里不碰。
"""

from __future__ import annotations

import json
import re
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterable

from . import group_chatter
from .jsonio import STATE_LOCK, atomic_write_json

STATE_FILE = "group_chime_state.json"

DEFAULTS: dict[str, Any] = {
    "enable": False,
    "base_probability": 0.12,
    "name_probability": 0.9,
    "follow_probability": 0.45,
    "follow_seconds": 180,
    "question_bonus": 0.08,
    "nicknames": [],
    "pause_seconds": 8,
    "max_wait_seconds": 40,
    "min_gap_seconds": 120,
    "attempts_per_hour": 8,
    "daily_max": 20,
    "hourly_max": 4,
    "mute_minutes": 90,
    "ignored_backoff": True,
    "other_bots": [],
}

# 这些只是占位，不是在聊天
NOISE = frozenset({
    "[Image]", "[Face]", "[Video]", "[Forward]", "[Record]", "[File]", "[Json]",
    "[图片]", "[表情]", "[视频]", "[文件]", "[语音]", "[转发]", "[卡片]",
})
QUESTION = re.compile(r"[?？]|[吗呢嘛]\s*$|谁|什么|怎么|咋|为啥|为什么|有没有|是不是|能不能|要不要|会不会|哪个|哪里|多少")
LOG_SIZE = 60
# 群友叫她别说了：真人会闭嘴一阵，而不是过两分钟又冒出来
STOP_TALKING = re.compile(
    r"闭嘴|别说话|别说了|别讲了|(?:你|先|给我)安静|安静(?:点|一点|一会儿?)|^安静$|少说(?:两|几)句|别吵|别插嘴|别刷屏|别接话|"
    r"话(?:真|好|太)多|吵死了?|shut\s*up|^滚|滚吧|滚远点",
    re.I,
)
# 被认出来是机器人：先少说点。「无人机」「打人机」「扫地机器人」不是在说她
CALLED_A_BOT = re.compile(
    r"(?<![无打刷])人机(?!交互|对战|模式|局)|(?<!扫地)(?<!送餐)机器人|人工智障|智障|是不是ai|你是ai|bot吧|AI吧|你到底是谁", re.I
)
# 被嫌插嘴（「你教我做事，」「谁问你了」）：和被叫人机一样先少说，不算有人理她
REBUKE = re.compile(r"你教我做事|教我做事|谁问你了?|没人问你|关你(?:屁|什么|啥)事|要你管|多管闲事|插什么嘴|有你什么事")
# 连着没人理：第二句起隔 15 分钟，每多一句翻倍，最长 6 小时。她平时本来就隔几十分钟才接一句，
# 以前 3 分钟起、最多 1 小时的退避一句也拦不住（12-14 一个群没人理她，她照样接了 10 句）
BACKOFF_BASE_SECONDS = 15 * 60
BACKOFF_CAP_SECONDS = 6 * 3600


def _float(value: Any, default: float, low: float = 0.0, high: float = 1.0) -> float:
    try:
        return max(low, min(high, float(value)))
    except (TypeError, ValueError):
        return default


def _int(value: Any, default: int, low: int = 0) -> int:
    try:
        return max(low, int(value))
    except (TypeError, ValueError):
        return default


def settings(config: Any) -> dict:
    """``group_reply_settings`` with defaults filled in and every number clamped."""
    raw = (config.get("group_reply_settings", {}) if isinstance(config, dict) else {}) or {}
    merged = {**DEFAULTS, **{k: v for k, v in raw.items() if k in DEFAULTS}}
    merged["enable"] = bool(merged["enable"])
    for key in ("base_probability", "name_probability", "follow_probability", "question_bonus"):
        merged[key] = _float(merged[key], DEFAULTS[key])
    merged["ignored_backoff"] = bool(merged["ignored_backoff"])
    for key in ("follow_seconds", "pause_seconds", "max_wait_seconds", "min_gap_seconds", "attempts_per_hour", "daily_max",
                "hourly_max", "mute_minutes"):
        merged[key] = _int(merged[key], DEFAULTS[key])
    merged["max_wait_seconds"] = max(merged["max_wait_seconds"], merged["pause_seconds"])
    for key in ("nicknames", "other_bots"):
        values = merged[key]
        if isinstance(values, (str, int)):
            values = re.split(r"[,，、\s]+", str(values))
        merged[key] = [str(name).strip() for name in values or () if str(name).strip()]
    return merged


def is_noise(text: str) -> bool:
    text = str(text or "").strip()
    if not text:
        return True
    leftover = text
    for token in NOISE:
        leftover = leftover.replace(token, "")
    return not leftover.strip()


def tells_her_to_stop(text: str) -> bool:
    return bool(STOP_TALKING.search(str(text or "").strip()))


def calls_her_a_bot(text: str) -> bool:
    return bool(CALLED_A_BOT.search(str(text or "")))


def rebukes_her(text: str) -> bool:
    return bool(REBUKE.search(str(text or "")))


# 「12月月底」「这个月月薪」「每月月初」: a name made of one character twice (月月, 天天) also turns up
# where a date word meets the next word. Such a false 「叫到她」 raised the odds five-fold and reset the
# ignored count, and she then posted four lines in 25 minutes nobody answered.
_DATE_BEFORE = "0123456789０１２３４５６７８９一二三四五六七八九十百两几半个每本整今明昨"
_DATE_AFTER = ("初", "底", "末", "份", "薪", "供", "租", "中旬", "上旬", "下旬", "结")


def _named_at(text: str, name: str, start: int) -> bool:
    if len(name) != 2 or name[0] != name[1]:
        return True
    before = text[start - 1] if start > 0 else ""
    if before and before in _DATE_BEFORE:
        return False
    return not text.startswith(_DATE_AFTER, start + len(name))


def mentions(text: str, names: Iterable[str]) -> bool:
    """Her name (or a nickname) appears in the message: someone is talking about or to her."""
    text = str(text or "")
    for name in names:
        if not name or name == "她":
            continue
        start = text.find(name)
        while start >= 0:
            if _named_at(text, name, start):
                return True
            start = text.find(name, start + 1)
    return False


def chance(text: str, cfg: dict, *, named: bool, following: bool) -> float:
    """How likely this message makes her think about saying something."""
    if named:
        return cfg["name_probability"]
    value = cfg["base_probability"]
    if following:
        value = max(value, cfg["follow_probability"])
    if QUESTION.search(str(text or "")):
        value += cfg["question_bonus"]
    return max(0.0, min(1.0, value))


@dataclass(slots=True)
class Line:
    at: datetime
    sender_id: str
    sender_name: str
    text: str
    hers: bool = False
    bot: bool = False  # another bot in the group: kept for the pause, never read as the group's talk


class GroupLog:
    """The last few dozen messages of each group, as they came in (kept in memory only)."""

    def __init__(self, size: int = LOG_SIZE):
        self._size = size
        self._lines: dict[str, deque[Line]] = {}
        self._seq = 0

    def add(self, umo: str, line: Line) -> None:
        self._lines.setdefault(umo, deque(maxlen=self._size)).append(line)

    def has_any(self, umo: str) -> bool:
        return bool(self._lines.get(umo))

    def last_at(self, umo: str) -> datetime | None:
        lines = self._lines.get(umo)
        return lines[-1].at if lines else None

    def rows(self, umo: str) -> list[SimpleNamespace]:
        """In the shape of AstrBot's message history rows, so ``group_chatter`` reads both alike."""
        rows = []
        for number, line in enumerate(self._lines.get(umo, ()), start=1):
            if line.bot:
                continue
            utc = line.at.astimezone(timezone.utc).replace(tzinfo=None)
            rows.append(
                SimpleNamespace(
                    id=number,
                    created_at=utc,
                    sender_id="bot" if line.hers else line.sender_id,
                    sender_name=line.sender_name,
                    content={"type": "bot" if line.hers else "user", "message": [{"type": "plain", "text": line.text}]},
                )
            )
        return rows

    def lines(
        self, umo: str, now: datetime, spoke_at: datetime | None = None, window: timedelta | None = None,
        *, owners: Iterable[str] = (),
    ) -> list[str]:
        return group_chatter.lines_since_her(self.rows(umo), now, spoke_at, window, owners=owners)

    def recent_texts(self, umo: str, count: int = 6) -> list[str]:
        return [
            f"{line.sender_name}：{line.text}"
            for line in list(self._lines.get(umo, ()))[-count:] if not line.hers and not line.bot
        ]


@dataclass(slots=True)
class _Count:
    attempts: deque = field(default_factory=deque)
    day: str = ""
    sent: int = 0
    sent_at: deque = field(default_factory=deque)
    ignored: int = 0  # her chime-ins in a row nobody answered
    muted_until: datetime | None = None
    last_sent: datetime | None = None  # her last chime-in (the plugin forgets when she spoke on a restart)


def _moment(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


class ChimeLimiter:
    """How often she may think about chiming in, and how often she actually does.

    With ``path`` the mute, today's count, the ignored streak and her last chime-in are kept in that
    file: a deploy inside a 90-minute 「闭嘴」 used to let her talk again at once.
    """

    def __init__(self, path: Path | str | None = None):
        self._counts: dict[str, _Count] = {}
        self._path = Path(path) if path else None
        self._load()

    def _load(self) -> None:
        if self._path is None or not self._path.exists():
            return
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        groups = data.get("groups") if isinstance(data, dict) else None
        for umo, item in groups.items() if isinstance(groups, dict) else ():
            if not isinstance(item, dict):
                continue
            try:
                self._counts[str(umo)] = _Count(
                    day=str(item.get("day") or ""),
                    sent=max(0, int(item.get("sent") or 0)),
                    ignored=max(0, int(item.get("ignored") or 0)),
                    muted_until=_moment(item.get("muted_until")),
                    last_sent=_moment(item.get("last_sent")),
                )
            except (TypeError, ValueError):
                continue

    def _save(self) -> None:
        if self._path is None:
            return
        groups = {
            umo: {
                "day": count.day,
                "sent": count.sent,
                "ignored": count.ignored,
                "muted_until": count.muted_until.isoformat() if count.muted_until else None,
                "last_sent": count.last_sent.isoformat() if count.last_sent else None,
            }
            for umo, count in self._counts.items()
        }
        try:
            with STATE_LOCK:
                atomic_write_json(self._path, {"schema_version": 1, "groups": groups})
        except OSError:
            pass  # the limits still hold in memory

    def _count(self, umo: str, now: datetime) -> _Count:
        count = self._counts.setdefault(umo, _Count())
        day = now.date().isoformat()
        if count.day != day:
            if count.day:
                # a new day: last night's silence counts for less (one line per 6 h forever is too quiet)
                count.ignored //= 2
            count.day, count.sent = day, 0
        while count.attempts and now - count.attempts[0] >= timedelta(hours=1):
            count.attempts.popleft()
        while count.sent_at and now - count.sent_at[0] >= timedelta(hours=1):
            count.sent_at.popleft()
        return count

    def mute(self, umo: str, now: datetime, minutes: int) -> datetime:
        count = self._count(umo, now)
        count.muted_until = now + timedelta(minutes=max(1, minutes))
        count.ignored = 0
        self._save()
        return count.muted_until

    def muted(self, umo: str, now: datetime) -> bool:
        until = self._counts.get(umo) and self._counts[umo].muted_until
        try:
            return bool(until) and now < until
        except TypeError:
            return False

    def note_answered(self, umo: str, now: datetime) -> None:
        """Someone talked to her (@, reply, her name): she is part of the talk again."""
        count = self._count(umo, now)
        if count.ignored:
            count.ignored = 0
            self._save()

    def note_doubted(self, umo: str, now: datetime) -> None:
        """Called a bot (or told she butts in): talk less for a while, the same as being ignored twice."""
        self._count(umo, now).ignored += 2
        self._save()

    def backoff_seconds(self, umo: str, now: datetime, cfg: dict) -> int:
        """How long after her last line she should wait, given how many went unanswered."""
        ignored = self._count(umo, now).ignored
        if not cfg.get("ignored_backoff", True) or ignored < 2:
            return 0
        base = max(cfg.get("min_gap_seconds") or 0, BACKOFF_BASE_SECONDS)
        return int(min(BACKOFF_CAP_SECONDS, base * 2 ** (ignored - 2)))

    def refusal(self, umo: str, now: datetime, cfg: dict, spoke_at: datetime | None) -> str:
        """Why not now ("" when she may)."""
        count = self._count(umo, now)
        if self.muted(umo, now):
            return "told to be quiet"
        if cfg["daily_max"] and count.sent >= cfg["daily_max"]:
            return "chimed in enough today"
        if cfg.get("hourly_max") and len(count.sent_at) >= cfg["hourly_max"]:
            return "said enough this hour"
        if cfg["attempts_per_hour"] and len(count.attempts) >= cfg["attempts_per_hour"]:
            return "thought about it enough this hour"
        spoke_at = self._latest(spoke_at, count.last_sent)
        if spoke_at is not None and cfg["min_gap_seconds"]:
            try:
                if timedelta(0) <= now - spoke_at < timedelta(seconds=cfg["min_gap_seconds"]):
                    return "just said something in the group"
            except TypeError:  # naive vs aware after a timezone change
                pass
        wait = self.backoff_seconds(umo, now, cfg)
        if wait and spoke_at is not None:
            try:
                if timedelta(0) <= now - spoke_at < timedelta(seconds=wait):
                    return f"nobody answered her last {count.ignored} lines"
            except TypeError:
                pass
        return ""

    def quiet_refusal(self, umo: str, now: datetime, cfg: dict, spoke_at: datetime | None) -> str:
        """Only 「闭嘴」 and the nobody-answered backoff: for her own group messages (sharing, windows),
        which keep their own budget but must not talk over being told off or ignored ("" when she may)."""
        if self.muted(umo, now):
            return "told to be quiet"
        count = self._count(umo, now)
        spoke_at = self._latest(spoke_at, count.last_sent)
        wait = self.backoff_seconds(umo, now, cfg)
        if wait and spoke_at is not None:
            try:
                if timedelta(0) <= now - spoke_at < timedelta(seconds=wait):
                    return f"nobody answered her last {count.ignored} lines"
            except TypeError:  # naive vs aware
                pass
        return ""

    @staticmethod
    def _latest(first: datetime | None, second: datetime | None) -> datetime | None:
        if first is None or second is None:
            return first or second
        try:
            return max(first, second)
        except TypeError:  # naive vs aware
            return first

    def note_attempt(self, umo: str, now: datetime) -> None:
        self._count(umo, now).attempts.append(now)

    def note_sent(self, umo: str, now: datetime) -> None:
        count = self._count(umo, now)
        count.sent += 1
        count.sent_at.append(now)
        count.ignored += 1  # until someone answers
        count.last_sent = now
        self._save()

    def sent_today(self, umo: str, now: datetime) -> int:
        return self._count(umo, now).sent


# 这些插件 / 设置也会在群里没被@时说话，和这里同时开会抢着回
OTHER_GROUP_SPEAKERS = {
    "astrbot_plugin_group_chat_plus": "群聊增强（group_chat_plus）",
    "astrbot_plugin_proactive_chat": "主动聊天（proactive_chat）",
}


def other_speakers(stars: Iterable[Any], core_config: Any) -> list[str]:
    """Plugins (and AstrBot's own active reply) that would also talk in groups unasked."""
    found = []
    for star in stars or ():
        name = str(getattr(star, "name", "") or getattr(star, "root_dir_name", "") or "")
        if name in OTHER_GROUP_SPEAKERS and getattr(star, "activated", True):
            found.append(OTHER_GROUP_SPEAKERS[name])
    try:
        active = ((core_config or {}).get("provider_ltm_settings", {}) or {}).get("active_reply", {}) or {}
        if active.get("enable"):
            found.append("AstrBot 自带的主动回复（provider_ltm_settings.active_reply）")
    except AttributeError:
        pass
    return found
