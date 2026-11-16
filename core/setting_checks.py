"""Problems with the settings that would otherwise fail quietly.

Shared by ``/模拟人生 自检`` and the panel's system page. Each finding is
``{"level": "warn"|"info", "text": ...}``; an empty list means all is well.
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any

from . import auto_backup, calendar_notes, model_usage

PROVIDER_KEYS = (
    ("schedule_llm_provider", "排日程用的模型"),
    ("proactive_llm_provider", "主动消息用的模型"),
    ("interaction_llm_provider", "小互动用的模型"),
)
BACKUP_STALE_DAYS = 2


def _special_day_problems(lines: Any) -> list[str]:
    if isinstance(lines, str):
        lines = lines.splitlines()
    return [str(line).strip() for line in lines or [] if str(line).strip() and not calendar_notes.parse_special_days([line])]


def check(config: dict, data_dir: Path | None, context: Any, now: datetime) -> list[dict[str, str]]:
    findings: list[dict[str, str]] = []
    warn = lambda text: findings.append({"level": "warn", "text": text})  # noqa: E731
    info = lambda text: findings.append({"level": "info", "text": text})  # noqa: E731

    schedule = config.get("schedule_settings", {}) or {}
    lookup = getattr(context, "get_provider_by_id", None)
    for key, label in PROVIDER_KEYS:
        provider_id = str(schedule.get(key) or "").strip()
        if provider_id and callable(lookup) and lookup(provider_id) is None:
            warn(f"{label}「{provider_id}」找不到，现在用的是默认模型")

    bad = _special_day_problems((config.get("calendar_settings", {}) or {}).get("special_days", []))
    if bad:
        warn(f"有 {len(bad)} 个纪念日看不懂，会被跳过：「{bad[0]}」（写成 11-20 主人生日）")

    if data_dir is not None:
        limit = model_usage.daily_limit(config)
        if limit:
            used = model_usage.calls_on(data_dir, now.date().isoformat())
            if used >= limit:
                warn(f"今天的模型调用已到上限（{used}/{limit}），主动消息和小互动暂停到明天")
            elif used >= limit * 0.8:
                info(f"今天的模型调用快到上限了（{used}/{limit}）")
        if (Path(data_dir) / "plans.json").exists():
            daily = [item for item in auto_backup.snapshots(data_dir) if item["kind"] == "daily"]
            if not daily:
                info("还没有自动备份，下一次每日刷新时会备份")
            else:
                age = (now.date() - date.fromisoformat(daily[0]["date"])).days
                if age > BACKUP_STALE_DAYS:
                    warn(f"最近一次自动备份是 {age} 天前，可能写入失败，看看日志")

    if not (config.get("delivery_settings", {}) or {}).get("follow_up_enable", True):
        info("「惦记主人说过的事」已关闭")
    return findings
