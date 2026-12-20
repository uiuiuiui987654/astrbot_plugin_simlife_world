"""Her daily diary in her own words.

The automatic entry used to be a report — "主题：自我提升日，天气：…，收支：收入 0 元…" —
which no one writes about their own day. Once a day, after the day is over, the light
model gets what really happened (schedule, life memory, the day's small event) and writes
three to five sentences in her voice; the facts stay underneath. Without a model, or when
the call fails, the factual entry is kept as before.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Iterable

SYSTEM_PROMPT = "你在睡前给自己写手账日记。只写真实发生过的事，第一人称，口语，简短。"
SESSION_PREFIX = "diary_"
MAX_ACTIVITIES = 20
# 起床、洗漱、护肤这类每天都一样的段先去掉：只截前 14 段时傍晚和晚上的安排全被截掉，
# 模型看不到晚上做了什么，就把别的事安到傍晚（12-08「站在窗边看晚霞」，那会儿其实在沙发上看剧）
ROUTINE = ("洗漱", "刷牙", "护肤", "换睡衣", "起床")
MAX_CHARS = 260

# A line to him as the last sentence, night after night: 「老大今晚睡得沉不沉呢。」(12-14)
# 「老大今晚要是还没睡，记得盖好被子。」(12-16) 「老大要是闻到肯定想尝一块。」(12-09) — seven of twelve
# entries closed on him. A diary may end on him now and then; ending on him every day is a tic.
OWNER = "主人"
_SENTENCE = re.compile(r"[^。！？!?…\n]+[。！？!?…~～]*")
# a thought sent his way, not something that happened: those are the ones that can go
_MUSING = re.compile(r"[呢吧吗]$|要是|记得|肯定|会不会|不知道|有没有|别忘|早点|晚安|好不好|应该")
TIC_WINDOW = 3
TIC_COUNT = 2
CLOSING_RULE = "\n- 前几天的日记都是拿一句关于{name}的话收尾的。今天别这样：写完最后一件事就停，不要再补一句对他说的话或惦记他的话。"


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in _SENTENCE.findall(str(text or "")) if part.strip()]


def closes_on_him(text: str, names: Iterable[str] = ()) -> bool:
    """Whether the entry's last sentence is about the owner."""
    parts = _sentences(str(text or "").split("\n\n", 1)[0])
    return bool(parts) and any(name and name in parts[-1] for name in (OWNER, *names))


def closing_tic(recent: Iterable[str], names: Iterable[str] = ()) -> bool:
    """Most of the last few entries (oldest first) closed on him."""
    latest = [text for text in recent or [] if str(text or "").strip()][-TIC_WINDOW:]
    return sum(1 for text in latest if closes_on_him(text, names)) >= TIC_COUNT


def drop_closing(text: str, names: Iterable[str] = ()) -> str:
    """The entry without a last sentence that only muses about him; unchanged when it tells something that happened."""
    parts = _sentences(text)
    if len(parts) < 3 or not closes_on_him(text, names):
        return text
    last = parts[-1].rstrip("。！？!?…~～")
    if not _MUSING.search(last):
        return text
    return str(text)[: str(text).rfind(parts[-1])].rstrip()


def _activities(plan: Any) -> list[str]:
    timeline = getattr(plan, "timeline", None) or (plan.get("timeline") if isinstance(plan, dict) else ()) or ()
    lines = []
    for item in timeline:
        get = item.get if isinstance(item, dict) else lambda key, default="": getattr(item, key, default)
        activity = str(get("activity", "") or "").strip()
        night = str(get("state", "") or "") == "sleep" and (get("start", "") == "00:00" or get("end", "") == "24:00")
        if not activity or night or "睡觉" in activity[:4]:
            continue
        if any(word in activity for word in ROUTINE) and len(activity) <= 16:
            continue
        lines.append(f"{get('start', '')} {activity}（{get('location', '')}）")
    return lines[:MAX_ACTIVITIES]


def prompt(
    persona_prompt: str, day: date, plan: Any, memories: list[str], small_event: str, weather: str,
    *, recent: Iterable[str] = (), names: Iterable[str] = (),
) -> str:
    """``recent``: her last diary entries, oldest first; ``names``: what she calls the owner besides 「主人」."""
    parts = [
        f"<persona>\n{persona_prompt}\n</persona>",
        f"日期：{day.isoformat()}，天气：{weather or '未知'}",
        "这一天的安排（真实发生过）：\n" + ("\n".join(f"- {line}" for line in _activities(plan)) or "- 没记下"),
    ]
    if memories:
        parts.append("这一天记住的事：\n" + "\n".join(f"- {line}" for line in memories[:10]))
    if small_event:
        parts.append(f"这一天的小插曲：{small_event}")
    parts.append(
        "用你自己的口吻写这天的日记，3-5 句："
        "\n- 挑一两件印象最深的写，带上当时的感受或一个小细节；别按时间顺序记流水账。"
        "\n- 可以提到主人（用你平时叫他的方式），但只写上面真的发生过的事，不要编新的。"
        "\n- 不要写钱、数字账目、天气预报腔，也不要总结升华或写“今天是充实的一天”。"
        + (CLOSING_RULE.format(name=next((name for name in names if name), OWNER)) if closing_tic(recent, names) else "")
        + "\n只输出日记正文。"
    )
    return "\n\n".join(parts)


def clean(reply: str) -> str:
    text = str(reply or "").strip().strip("`").strip()
    for prefix in ("日记：", "日记:", "正文：", "正文:"):
        if text.startswith(prefix):
            text = text[len(prefix):].strip()
    if len(text) < 8:
        return ""
    return text if len(text) <= MAX_CHARS else text[: MAX_CHARS - 1] + "…"
