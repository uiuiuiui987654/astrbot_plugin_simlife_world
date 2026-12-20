"""她自己的小资料库：群里、私聊里碰到不认识的游戏、梗、术语、人名，上网查一下记下来。

以前她碰到不懂的词只能硬接（把游戏等级「90」当成体重），被群友骂「人工智障」。
这里给她一个查资料、记资料的地方：

- ``knowledge.json`` 存她查过的词条：词、两三句大白话说明、来源、什么时候查的、用过几次。
- 聊天时消息里出现记过的词，就把那条说明悄悄塞给模型（``notes_for``），她就「知道」了。
- 查资料先翻自己的本子，没有再上网：用 AstrBot 里已经配好的联网搜索 key
  （DeepSeek / Tavily / 博查 / Brave，哪个有 key 用哪个），搜到的结果交给模型压成两三句话再记下。
- 上网有每天的次数上限；资料库有条数上限，满了先扔最久没用的。

这里只放数据和联网的部分；调模型、挂工具在 ``mixins/knowledge.py``。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

import json

from astrbot.api import logger

from .jsonio import atomic_write_json, synchronized

FILE_NAME = "knowledge.json"
# v2: 删掉「对不上/不确定」的说明和成人用品说明（migrations 里登记）
SCHEMA_VERSION = 2

DEFAULTS: dict[str, Any] = {
    "enable": True,
    "web_search": True,
    "auto_learn": True,
    "daily_web_lookups": 30,
    "max_entries": 400,
    "notes_per_message": 3,
}

MAX_TERM = 24
MAX_NOTE = 160
SEARCH_TIMEOUT = 20

# 太常见、匹配上也没意义的词
TOO_COMMON = frozenset({"这个", "那个", "什么", "怎么", "游戏", "东西", "今天", "明天", "我们", "你们", "他们"})

# 整理结果自己承认没对上（「……和聊天语境对不上，看不出群友喊它是为什么」）：存下来只会把一个
# 无关的意思当成「你知道的」塞给她。模型常把这句写在末尾，所以整段都要看。
# 承认对不上的说法；「懵圈：搞不清状况」这种释义本身带「搞不清」的不算
UNSURE_NOTE = re.compile(
    r"不确定|对不上|无法确定|不能确定|不能据此|"
    r"(?:看不出|说不准|搞不清)(?:这里|这儿|在这|群里|此处|具体|到底|是指|指的|是哪|是什么|是不是|它)"
)
# 查的其实是群友的昵称/网名（「Monika_怡红公子」→「怡红」，「终将成为帕鲁」→「帕鲁」）
NICKNAME_NOTE = re.compile(r"网名|群昵称|当昵称|当成昵称|这个别号|昵称或用户名|用户名的一部分|那个ID|这个ID")
# 群友昵称里的商品名被查成了成人用品说明，这种不进她的资料库
ADULT_NOTE = re.compile(r"成人用品|成人玩具|飞机杯|情趣用品")

# 群聊记录的一行：「[3分钟前] 昵称：说的话」。昵称不是她要懂的词
SPEAKER_LINE = re.compile(r"^\s*(?:-\s*)?(?:\[\d+分钟前\]\s*)?(?P<name>[^：:\n]{1,32}?)\s*[：:]\s*(?P<body>.*)$")
_ASCII_KEY = re.compile(r"[\x00-\x7f]+")
# 后台自己学的词里，带括号、问号或者像一句话的（「搓的（指制作」「那得不少钱指的是什么」）不去查
NOT_A_TERM = re.compile(r"[()（）?？]|(?:是什么|什么意思|指的是什么|指什么)$")
MAX_AUTO_TERM = 12
MISS_DAYS = 7  # 查过没对上的词，这么多天里不再上网查


def settings(config: Any) -> dict:
    raw = (config.get("knowledge_settings", {}) if isinstance(config, dict) else {}) or {}
    merged = {**DEFAULTS, **{k: v for k, v in raw.items() if k in DEFAULTS}}
    for key in ("enable", "web_search", "auto_learn"):
        merged[key] = bool(merged[key])
    for key in ("daily_web_lookups", "max_entries", "notes_per_message"):
        try:
            merged[key] = max(0, int(merged[key]))
        except (TypeError, ValueError):
            merged[key] = DEFAULTS[key]
    return merged


def normalize(term: str) -> str:
    """The key a term is stored under: no spaces or surrounding punctuation, ASCII lower-cased."""
    text = re.sub(r"\s+", "", str(term or ""))
    text = text.strip("「」『』“”\"'‘’《》<>()（）[]【】,，。.!！?？:：;；~～")
    return text.lower()[:MAX_TERM]


def clean_term(term: str) -> str:
    text = " ".join(str(term or "").split())
    return text.strip("「」『』“”\"'‘’《》<>()（）[]【】,，。.!！?？:：;；~～ ")[:MAX_TERM]


def usable_term(term: str) -> bool:
    key = normalize(term)
    if len(key) < 2 or key in TOO_COMMON:
        return False
    return not key.isdigit()  # "90" alone means nothing without what it is a number of


def note_is_usable(note: str) -> bool:
    """False for notes that admit they did not match, explain a nickname, or describe adult products."""
    text = str(note or "")
    return not (UNSURE_NOTE.search(text) or NICKNAME_NOTE.search(text) or ADULT_NOTE.search(text))


def split_speakers(text: str) -> tuple[str, list[str]]:
    """``("[3分钟前] 小明：去打ow吗")`` → ``("去打ow吗", ["小明"])``: what was said, and who said it.

    Lines without a speaker label are kept whole.
    """
    said: list[str] = []
    names: list[str] = []
    for line in str(text or "").splitlines():
        match = SPEAKER_LINE.match(line)
        if match and match.group("name").strip():
            names.append(match.group("name").strip())
            said.append(match.group("body"))
        else:
            said.append(line)
    return "\n".join(said), names


def is_speaker_name(term: str, names: Iterable[str]) -> bool:
    """``term`` is (part of) one of these nicknames: 「怡红」 in 「Monika_怡红公子#51693」."""
    key = normalize(term)
    if not key:
        return False
    for name in names:
        name_key = re.sub(r"\s+", "", str(name or "")).lower()
        if name_key and (key in name_key or (len(name_key) >= 2 and name_key in key)):
            return True
    return False


def auto_learnable(term: str) -> bool:
    """Words worth looking up on her own: a word or short name, not a sentence or a note to herself."""
    if not usable_term(term):
        return False
    raw = " ".join(str(term or "").split())
    return not NOT_A_TERM.search(raw) and len(normalize(term)) <= MAX_AUTO_TERM


def _key_in(key: str, squashed: str, plain: str) -> bool:
    if _ASCII_KEY.fullmatch(key):
        # 英文短词按整词算：「html」里没有「tm」，「know how」里没有「ow」
        return re.search(rf"(?<![a-z0-9]){re.escape(key)}(?![a-z0-9])", plain) is not None
    return key in squashed


def drop_unusable_entries(payload: dict) -> dict:
    """Migration step: take out the entries whose note :func:`note_is_usable` rejects."""
    entries = payload.get("entries")
    if isinstance(entries, list):
        payload["entries"] = [
            item for item in entries
            if not (isinstance(item, dict) and not note_is_usable(item.get("note")))
        ]
    return payload


@dataclass(slots=True)
class Entry:
    term: str
    note: str
    source: str = ""
    learned_at: str = ""
    used: int = 0
    aliases: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {
            "term": self.term, "note": self.note, "source": self.source,
            "learned_at": self.learned_at, "used": self.used, "aliases": list(self.aliases),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Entry | None":
        if not isinstance(data, dict):
            return None
        term, note = clean_term(data.get("term", "")), str(data.get("note") or "").strip()
        if not term or not note:
            return None
        try:
            used = max(0, int(data.get("used") or 0))
        except (TypeError, ValueError):
            used = 0
        aliases = tuple(clean_term(a) for a in data.get("aliases") or () if clean_term(a))
        return cls(term, note[:MAX_NOTE], str(data.get("source") or "")[:200], str(data.get("learned_at") or ""), used, aliases)

    def keys(self) -> list[str]:
        return [key for key in dict.fromkeys(normalize(t) for t in (self.term, *self.aliases)) if usable_term(key)]


class KnowledgeBase:
    """``knowledge.json`` in the plugin's data folder. Every call reads and writes the file under the state lock."""

    def __init__(self, data_dir: Path | str):
        self.path = Path(data_dir) / FILE_NAME

    # ------------------------------------------------------------------ file

    def _load(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {"schema_version": SCHEMA_VERSION}
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        data.setdefault("entries", [])
        data.setdefault("web_lookups", {})
        return data

    def entries(self) -> list[Entry]:
        # 旧数据里「对不上/不确定」的说明：迁移会删掉，这里再挡一道，免得迁移没跑时照样注入
        return [
            entry for entry in (Entry.from_dict(item) for item in self._load()["entries"])
            if entry and note_is_usable(entry.note)
        ]

    # ------------------------------------------------------------------ reading

    def get(self, term: str) -> Entry | None:
        key = normalize(term)
        if not key:
            return None
        return next((entry for entry in self.entries() if key in entry.keys()), None)

    def find_in(self, text: str, limit: int = 3, *, transcript: bool = True,
                speakers: Iterable[str] = ()) -> list[Entry]:
        """The entries whose word turns up in ``text``, longest word first (``原神`` before ``原``).

        With ``transcript`` (the default) lines like 「[3分钟前] 昵称：说的话」 are matched on what
        was said only, and words that are part of a speaker's nickname (those labels plus
        ``speakers``) never match: 「Monika_怡红公子：好冷」 is not about 「怡红」.
        """
        said, names = split_speakers(text) if transcript else (str(text or ""), [])
        names = [*names, *(str(name) for name in speakers or () if str(name or "").strip())]
        squashed = re.sub(r"\s+", "", said).lower()
        plain = said.lower()
        if not squashed or limit <= 0:
            return []
        found: list[tuple[int, Entry]] = []
        for entry in self.entries():
            hits = [
                len(key) for key in entry.keys()
                if _key_in(key, squashed, plain) and not is_speaker_name(key, names)
            ]
            if hits:
                found.append((max(hits), entry))
        found.sort(key=lambda pair: -pair[0])
        return [entry for _, entry in found[:limit]]

    # ------------------------------------------------------------------ writing

    @synchronized
    def put(self, term: str, note: str, *, source: str = "", now: datetime | None = None,
            aliases: Iterable[str] = (), max_entries: int = DEFAULTS["max_entries"]) -> Entry | None:
        term, note = clean_term(term), " ".join(str(note or "").split())[:MAX_NOTE]
        if not usable_term(term) or not note:
            return None
        data = self._load()
        key = normalize(term)
        kept = []
        old_used = 0
        for item in data["entries"]:
            entry = Entry.from_dict(item)
            if entry is None:
                continue
            if key in entry.keys():
                old_used = entry.used
                aliases = (*entry.aliases, *aliases)
                continue
            kept.append(entry)
        alias_list = tuple(dict.fromkeys(a for a in (clean_term(a) for a in aliases) if a and normalize(a) != key))
        new = Entry(term, note, source[:200], (now or datetime.now()).isoformat(timespec="minutes"), old_used, alias_list)
        kept.append(new)
        if max_entries and len(kept) > max_entries:
            # forget what was used least, oldest first; the one just learned always stays
            older = sorted(kept[:-1], key=lambda e: (e.used, e.learned_at))
            kept = older[len(kept) - max_entries:] + [new]
        data["entries"] = [entry.as_dict() for entry in kept]
        atomic_write_json(self.path, data)
        return new

    @synchronized
    def forget(self, term: str) -> bool:
        key = normalize(term)
        data = self._load()
        before = len(data["entries"])
        data["entries"] = [
            item for item in data["entries"]
            if not ((entry := Entry.from_dict(item)) and key in entry.keys())
        ]
        if len(data["entries"]) == before:
            return False
        atomic_write_json(self.path, data)
        return True

    @synchronized
    def mark_used(self, entries: Iterable[Entry]) -> None:
        keys = {normalize(entry.term) for entry in entries}
        if not keys:
            return
        data = self._load()
        for item in data["entries"]:
            if isinstance(item, dict) and normalize(item.get("term", "")) in keys:
                try:
                    item["used"] = int(item.get("used") or 0) + 1
                except (TypeError, ValueError):
                    item["used"] = 1
        atomic_write_json(self.path, data)

    # ------------------------------------------------------------------ misses

    @synchronized
    def note_miss(self, term: str, now: datetime) -> None:
        """Remember that looking ``term`` up gave nothing usable, so it is not looked up again soon."""
        key = normalize(term)
        if not key:
            return
        data = self._load()
        misses = self._fresh_misses(data, now)
        misses[key] = now.date().isoformat()
        data["misses"] = misses
        atomic_write_json(self.path, data)

    def missed_recently(self, term: str, now: datetime) -> bool:
        return normalize(term) in self._fresh_misses(self._load(), now)

    @staticmethod
    def _fresh_misses(data: dict, now: datetime) -> dict[str, str]:
        raw = data.get("misses")
        if not isinstance(raw, dict):
            return {}
        today = now.date()
        fresh = {}
        for key, day in raw.items():
            try:
                if (today - datetime.fromisoformat(str(day)).date()).days < MISS_DAYS:
                    fresh[str(key)] = str(day)
            except ValueError:
                continue
        return fresh

    def overlapping(self, term: str, shortest: int = 3) -> Entry | None:
        """A stored entry whose word contains ``term`` or is contained in it (both at least ``shortest`` long)."""
        key = normalize(term)
        if len(key) < shortest:
            return None
        for entry in self.entries():
            for other in entry.keys():
                if len(other) >= shortest and (other in key or key in other):
                    return entry
        return None

    # ------------------------------------------------------------------ web budget

    @synchronized
    def take_web_lookup(self, now: datetime, daily: int) -> bool:
        """Spend one of today's web lookups; False when they are used up."""
        if daily <= 0:
            return False
        data = self._load()
        day = now.date().isoformat()
        counts = {k: v for k, v in data["web_lookups"].items() if k == day}
        if int(counts.get(day, 0)) >= daily:
            return False
        counts[day] = int(counts.get(day, 0)) + 1
        data["web_lookups"] = counts
        atomic_write_json(self.path, data)
        return True


def notes_block(entries: list[Entry]) -> str:
    """What she knows about the words in this message, for the model (never shown to anyone)."""
    if not entries:
        return ""
    lines = "\n".join(f"- {entry.term}：{entry.note}" for entry in entries)
    return (
        "【你知道的】下面是你之前查过、记得的资料，聊到时可以自然用上，不用说「我查过」，也别照着念：\n" + lines
    )


# ---------------------------------------------------------------------- web search

@dataclass(slots=True)
class Hit:
    title: str
    url: str
    snippet: str


PROVIDERS = ("deepseek", "tavily", "bocha", "brave")
_KEY_FIELDS = {
    "deepseek": "websearch_deepseek_key",
    "tavily": "websearch_tavily_key",
    "bocha": "websearch_bocha_key",
    "brave": "websearch_brave_key",
}


def _keys(provider_settings: dict, name: str) -> list[str]:
    value = provider_settings.get(_KEY_FIELDS[name])
    if isinstance(value, str):
        value = [value]
    return [str(key).strip() for key in value or () if str(key).strip()]


def search_providers(provider_settings: dict) -> list[tuple[str, str]]:
    """``(provider, key)`` to try, AstrBot's chosen web search provider first."""
    chosen = str(provider_settings.get("websearch_provider") or "").strip().lower()
    order = ([chosen] if chosen in PROVIDERS else []) + [name for name in PROVIDERS if name != chosen]
    found = []
    for name in order:
        keys = _keys(provider_settings, name)
        if keys:
            found.append((name, keys[0]))
    return found


async def _post(session, url: str, *, json_body: dict, headers: dict) -> dict:
    async with session.post(url, json=json_body, headers=headers) as response:
        if response.status != 200:
            raise RuntimeError(f"{url} HTTP {response.status}: {(await response.text())[:200]}")
        return await response.json(content_type=None)


async def _search_one(session, name: str, key: str, query: str, count: int) -> list[Hit]:
    if name == "deepseek":
        data = await _post(session, "https://api.deepseek.com/v1/tools/search",
                           json_body={"query": query, "count": count, "need_content": False},
                           headers={"Authorization": f"Bearer {key}"})
        return [Hit(i.get("title", ""), i.get("url", ""), i.get("summary") or i.get("snippet") or "")
                for i in data.get("results", [])]
    if name == "tavily":
        data = await _post(session, "https://api.tavily.com/search",
                           json_body={"query": query, "max_results": count},
                           headers={"Authorization": f"Bearer {key}"})
        return [Hit(i.get("title", ""), i.get("url", ""), i.get("content", "")) for i in data.get("results", [])]
    if name == "bocha":
        data = await _post(session, "https://api.bochaai.com/v1/web-search",
                           json_body={"query": query, "count": count, "summary": True},
                           headers={"Authorization": f"Bearer {key}"})
        pages = ((data.get("data") or {}).get("webPages") or {}).get("value") or []
        return [Hit(i.get("name", ""), i.get("url", ""), i.get("summary") or i.get("snippet") or "") for i in pages]
    if name == "brave":
        async with session.get("https://api.search.brave.com/res/v1/web/search",
                               params={"q": query, "count": count},
                               headers={"X-Subscription-Token": key, "Accept": "application/json"}) as response:
            if response.status != 200:
                raise RuntimeError(f"brave HTTP {response.status}")
            data = await response.json(content_type=None)
        return [Hit(i.get("title", ""), i.get("url", ""), i.get("description", ""))
                for i in (data.get("web") or {}).get("results", [])]
    return []


async def web_search(provider_settings: dict, query: str, count: int = 5) -> tuple[list[Hit], str]:
    """Search with the first provider that answers; ``(hits, error)``."""
    providers = search_providers(provider_settings or {})
    if not providers:
        return [], "AstrBot 里没有配置联网搜索的 key（DeepSeek / Tavily / 博查 / Brave）"
    import aiohttp

    errors = []
    timeout = aiohttp.ClientTimeout(total=SEARCH_TIMEOUT)
    async with aiohttp.ClientSession(trust_env=True, timeout=timeout) as session:
        for name, key in providers:
            try:
                seen: set[str] = set()
                hits = []
                for hit in await _search_one(session, name, key, query, count):
                    mark = hit.url or hit.title
                    if (hit.snippet or hit.title) and mark not in seen:
                        seen.add(mark)
                        hits.append(hit)
            except Exception as exc:  # one provider down: try the next
                logger.info("[模拟人生] 联网搜索 %s 失败：%s", name, exc)
                errors.append(f"{name}: {exc}")
                continue
            if hits:
                return hits[:count], ""
            errors.append(f"{name}: 没有结果")
    return [], "；".join(errors)


def hits_text(hits: list[Hit], limit: int = 1500) -> str:
    out = []
    for number, hit in enumerate(hits, 1):
        out.append(f"[{number}] {hit.title}\n{' '.join(hit.snippet.split())[:400]}")
    return "\n\n".join(out)[:limit]


SUMMARY_PROMPT = (
    "下面是关于「{term}」的网络搜索结果。{context}"
    "\n请用两三句大白话（不超过 100 字）说清楚它是什么，挑和上面语境最相关的意思；"
    "只写搜索结果里有的事实，不要编；搜索结果对不上或看不出来、要靠猜，"
    "或者它只是聊天里某个人的昵称/网名的一部分时，只输出「不确定」。"
    "不要写来源、不要分点、不要客套。"
    "\n\n{results}"
)


def summary_prompt(term: str, hits: list[Hit], context: str = "") -> str:
    where = f"它出现在这样的聊天里：「{context[:200]}」。" if context.strip() else ""
    return SUMMARY_PROMPT.format(term=term, context=where, results=hits_text(hits))


def usable_summary(text: str) -> str:
    text = " ".join(str(text or "").split()).strip()
    if not text or len(text) < 6 or not note_is_usable(text):
        return ""
    return text[:MAX_NOTE]
