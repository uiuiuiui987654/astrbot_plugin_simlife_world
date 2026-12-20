"""How she types: the texture of a chat message, once its words are settled.

Measured on the real chats this plugin runs in: people's messages there have a median of
8 characters and 8% end in a full stop (her owner: 7 characters, 0%); her replies had a
median of 21 and 94% ended in one. A short answer with a full stop ("行。" "在。" "嗯。")
reads as curt in Chinese chat — he asked "怎么感觉你变冷漠了" after a run of them.

So, before a reply is sent and stored: the full stops go, every sentence stands on a line
of its own (a bubble of its own with segmented replies), a one-word opener is joined with
a space instead of a comma ("嗯 路上呢"), and the dashes of written prose become a pause.
Longer written answers — code, links, lists, a real explanation — are left as they are.
"""

from __future__ import annotations

import re
from typing import Any

# past this it is an explanation he asked for, not a chat line
MAX_CHARS = 160
_WRITTEN = re.compile(r"```|`[^`\n]+`|://|^\s*(?:[-*•·]|\d{1,2}[.、)）])\s*\S", re.M)
_OPENING = "「『“‘（(【《"
_CLOSING = "」』”’）)】》"
_CJK = r"一-鿿"
# "嗯，路上呢" / "行，你挑" / "老大，在吗": one or two characters, then the rest
_OPENER = re.compile(rf"^([{_CJK}]{{1,2}})[，,]\s*(?=[^\s，,])")
_DASH = re.compile(r"\s*(?:——+|--+|—)\s*")
# 「3—5天」「100--200」「C--」：挨着数字或字母的是区间、连字符，不是停顿
_LATIN = re.compile(r"[0-9A-Za-z+]")
_TRAILING = re.compile(rf"(?:[，,、；;：:]+|(?<=[{_CJK}])\.)$")


def applies(text: str) -> bool:
    """A chat line: short, and without code, links or a list."""
    raw = str(text or "")
    return bool(raw.strip()) and len(raw) <= MAX_CHARS and not _WRITTEN.search(raw)


def _sentences(line: str) -> list[str]:
    """``line`` cut at its full stops; "。。。" is how people type a trailing-off and stays."""
    pieces: list[str] = []
    current: list[str] = []
    depth = 0
    size = len(line)
    for index, char in enumerate(line):
        if char in _OPENING:
            depth += 1
        elif char in _CLOSING:
            depth = max(0, depth - 1)
        alone = char == "。" and not (index and line[index - 1] == "。") and not (
            index + 1 < size and line[index + 1] == "。"
        )
        if not alone:
            current.append(char)
            continue
        following = line[index + 1] if index + 1 < size else ""
        if following and following in _CLOSING:
            continue  # 「行。」 → 「行」
        if depth:
            current.append(" ")  # inside a quote: a pause, not a new bubble
            continue
        pieces.append("".join(current))
        current = []
    pieces.append("".join(current))
    return [piece.strip() for piece in pieces if piece.strip()]


def _pause(match: re.Match) -> str:
    before = match.string[: match.start()][-1:]
    after = match.string[match.end():][:1]
    if _LATIN.match(before) or _LATIN.match(after):
        return match.group(0)
    return " "


def _tidy(piece: str) -> str:
    piece = _DASH.sub(_pause, piece).strip()
    piece = _TRAILING.sub("", piece).strip()
    return _OPENER.sub(r"\1 ", piece, count=1)


def casual(text: str) -> str:
    """``text`` the way it would be typed into a chat window. Applying it twice changes nothing."""
    raw = str(text or "")
    if not applies(raw):
        return raw
    lines = [
        tidied
        for line in raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        for sentence in _sentences(line)
        if (tidied := _tidy(sentence))
    ]
    return "\n".join(lines) if lines else raw


def enabled(config: Any) -> bool:
    try:
        settings = (config or {}).get("interaction_settings", {}) or {}
    except AttributeError:
        return True
    return bool(settings.get("typing_style_enable", True))


_DEFAULT_REGEX = r".*?[。？！~…]+|.+$"
# AstrBot never segments on these platforms: the chain goes out as one message
_UNSEGMENTED_PLATFORMS = frozenset({"qq_official_webhook", "weixin_official_account", "dingtalk"})


def astrbot_keeps_lines_together(settings: Any, text: str, platform: str = "") -> bool:
    """AstrBot's segmented reply is on for ``text`` but would not send its lines as separate bubbles.

    The default split pattern only breaks at 。？！~… — with the full stops gone, two sentences
    on two lines would arrive as one bubble. ``settings`` is ``platform_settings.segmented_reply``.
    """
    if not isinstance(settings, dict) or not settings.get("enable") or "\n" not in str(text or ""):
        return False
    if str(platform or "") in _UNSEGMENTED_PLATFORMS:
        return False
    try:
        threshold = int(settings.get("words_count_threshold", 150))
    except (TypeError, ValueError):
        threshold = 150
    if len(text) > threshold:
        return False  # AstrBot leaves long text whole; so do we
    if str(settings.get("split_mode") or "regex") == "words":
        words = settings.get("split_words") or []
        return "\n" not in [str(word) for word in words]
    pattern = str(settings.get("regex") or _DEFAULT_REGEX)
    try:
        found = re.findall(pattern, "甲\n乙", re.DOTALL | re.MULTILINE)
    except re.error:
        found = re.findall(_DEFAULT_REGEX, "甲\n乙", re.DOTALL | re.MULTILINE)
    pieces = [piece if isinstance(piece, str) else "".join(piece) for piece in found]
    return len([piece for piece in pieces if piece.strip()]) < 2
