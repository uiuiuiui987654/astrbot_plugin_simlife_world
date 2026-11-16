"""All that she knows about him for this reply, as one block within a character budget.

The companion notes (his mood, his routine right now, people he mentions, his
preferences, recent chat digests, being back after days away, her own feelings)
used to be appended one by one. Now they are joined into one block; when it
would be longer than the budget, the least pressing notes are left out first,
and only a single overlong note is cut.
"""

from __future__ import annotations

DEFAULT_BUDGET = 600
# higher stays longer: what is about this very moment first, background last
PRIORITY = {"welcome": 6, "feelings": 6, "mood": 5, "routine": 5, "people": 4, "profile": 3, "digest": 2}


def join(notes: dict[str, str], budget: int = DEFAULT_BUDGET) -> str:
    """``notes`` by kind (empty ones ignored) -> one block, or ``""``."""
    kept = [(PRIORITY.get(kind, 1), index, text.strip()) for index, (kind, text) in enumerate(notes.items()) if text and text.strip()]
    if not kept:
        return ""
    budget = max(120, int(budget or DEFAULT_BUDGET))

    def size(items) -> int:
        return sum(len(text) for _, _, text in items) + len(items)

    while len(kept) > 1 and size(kept) > budget:
        kept.remove(min(kept, key=lambda item: (item[0], -item[1])))
    kept.sort(key=lambda item: item[1])
    text = "\n".join(text for _, _, text in kept)
    return text if len(text) <= budget else text[: budget - 1] + "…"
