"""Replies that copy a line from the persona's example dialogue word for word.

A persona ends with examples ("老大：晚饭吃啥好 / 月月：吃点热乎的，饺子就行。别又点那家油得反光的外卖。")
meant to show the tone. Real runs answered "中午吃什么好呢" with exactly that line, and "今天好累"
with the example's "又被压榨到这个点", although the persona says never to copy them.
"""

from __future__ import annotations

import re
from collections import Counter
from difflib import SequenceMatcher

from .her_name import from_prompt

_LINE = re.compile(r"^\s*([^\s：:【】（）()]{1,12})[：:]\s*(.+?)\s*$")
# replies are typed one sentence per line now (no full stops): the line end ends a sentence too
_SENTENCES = re.compile(r"(?<=[。！？!?…\n])")
_NOISE = re.compile(r"[\W_]+", re.UNICODE)
MIN_CHARS = 6

RETRY_NOTE = (
    "（你刚才那句照抄了人格示例里的原句「{line}」。示例只是让你学语气，这次换成你自己的话，"
    "按你此刻真实的状态和对方刚说的这句来回，意思可以一样，说法必须不同。）"
)


def _plain(text: str) -> str:
    return _NOISE.sub("", str(text or ""))


def example_lines(system_prompt: str) -> list[str]:
    """Use her declared name, then alternating replies, then an unambiguous majority.

    In balanced examples the user normally speaks first, so a frequency tie must
    not select that user's lines as the character's example replies.
    """
    lines = [match.groups() for match in map(_LINE.match, str(system_prompt or "").splitlines()) if match]
    if not lines:
        return []
    counts = Counter(name for name, _ in lines)
    speaker = from_prompt(system_prompt)
    if speaker not in counts:
        # An unnamed character can still be identified by two or more Q/A pairs.
        # One-off "性格：…" / "姓名：…" lines are not dialogue and must not shift the pairing.
        dialogue = [line for line in lines if counts[line[0]] >= 2]
        answers = {name for name, _ in dialogue[1::2]}
        questions = {name for name, _ in dialogue[::2]}
        if len(dialogue) >= 4 and len(answers) == 1 and not answers.intersection(questions):
            speaker = next(iter(answers))
        else:
            ranked = counts.most_common()
            speaker, count = ranked[0]
            if count < 3 or len(ranked) < 2 or ranked[1][1] == count:
                return []
    found = []
    for name, said in lines:
        if name != speaker:
            continue
        for sentence in _SENTENCES.split(said):
            if len(_plain(sentence)) >= MIN_CHARS:
                found.append(sentence.strip())
    return found


def copied(reply: str, examples: list[str]) -> list[str]:
    """The example sentences ``reply`` repeats (contained, or ≥ 80 % the same)."""
    if not examples:
        return []
    hits = []
    for sentence in _SENTENCES.split(str(reply or "")):
        mine = _plain(sentence)
        if len(mine) < MIN_CHARS:
            continue
        for example in examples:
            theirs = _plain(example)
            if theirs in mine or SequenceMatcher(None, mine, theirs).ratio() >= 0.8:
                if example not in hits:
                    hits.append(example)
                break
    return hits


def without(reply: str, examples: list[str]) -> str:
    """``reply`` minus its copied sentences; ``""`` when nothing of its own is left."""
    kept = [sentence for sentence in _SENTENCES.split(str(reply or "")) if sentence.strip() and not copied(sentence, examples)]
    return "".join(kept).strip()
