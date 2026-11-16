"""Her daily diary in her own words.

The automatic entry used to be a report — "主题：自我提升日，天气：…，收支：收入 0 元…" —
which no one writes about their own day. Once a day, after the day is over, the light
model gets what really happened (schedule, life memory, the day's small event) and writes
three to five sentences in her voice; the facts stay underneath. Without a model, or when
the call fails, the factual entry is kept as before.
"""

from __future__ import annotations

from datetime import date
from typing import Any

SYSTEM_PROMPT = "你在睡前给自己写手账日记。只写真实发生过的事，第一人称，口语，简短。"
SESSION_PREFIX = "diary_"
MAX_ACTIVITIES = 14
MAX_CHARS = 260


def _activities(plan: Any) -> list[str]:
    timeline = getattr(plan, "timeline", None) or (plan.get("timeline") if isinstance(plan, dict) else ()) or ()
    lines = []
    for item in timeline:
        get = item.get if isinstance(item, dict) else lambda key, default="": getattr(item, key, default)
        activity = str(get("activity", "") or "").strip()
        if activity and "睡觉" not in activity[:4]:
            lines.append(f"{get('start', '')} {activity}（{get('location', '')}）")
    return lines[:MAX_ACTIVITIES]


def prompt(persona_prompt: str, day: date, plan: Any, memories: list[str], small_event: str, weather: str) -> str:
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
        "\n只输出日记正文。"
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
