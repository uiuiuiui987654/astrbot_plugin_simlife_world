"""A record of every plan generation: how many tries it took, why tries failed, how long it ran.

Kept in ``generation_log.json`` (60 days) so the panel can show the success rate
and the most common reasons a model's answer was sent back.
"""

from __future__ import annotations

import json
import threading
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from .jsonio import atomic_write_json

FILE_NAME = "generation_log.json"
KEEP_DAYS = 60
MAX_ENTRIES = 2000

# (category, label, words that identify it) — checked in order, first match wins.
ERROR_KINDS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("provider", "模型不可用或无输出", ("no chat model", "returned nothing", "timed out", "timeout", "connection", "HTTP")),
    ("json", "不是合法 JSON", ("JSON object", "JSON", "malformed")),
    ("missing", "缺少字段", ("lacks", "missing", "no outfit object", "needs a", "need a")),
    ("budget", "主动窗口超额度", ("超过了额度",)),
    ("window", "主动窗口不合规", ("proactive window", "proactive_windows", "audience")),
    ("timeline", "时间线不连续或格式错误", ("timeline", "segment", "HH:MM", "00:00", "24:00", "重叠", "时间格式", "时间区间")),
    ("outfit", "穿搭不完整", ("outfit", "underwear", "underpants", "category", "bottom", "garment")),
    ("realism", "不符合身体或天气状态", ("睡眠", "运动", "外出", "社交", "精力", "意愿", "生病", "恢复期", "病情", "天气", "宿醉", "吃饭", "休息", "通勤")),
)
KIND_LABELS = {kind: label for kind, label, _ in ERROR_KINDS} | {"other": "其他"}


def classify_error(message: str) -> str:
    text = str(message or "")
    for kind, _, words in ERROR_KINDS:
        if any(word in text for word in words):
            return kind
    return "other"


class GenerationLog:
    def __init__(self, data_dir: Path | None) -> None:
        self.path = Path(data_dir) / FILE_NAME if data_dir else None
        self._lock = threading.Lock()

    def _read(self) -> list[dict[str, Any]]:
        if self.path is None or not self.path.exists():
            return []
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        entries = payload.get("entries") if isinstance(payload, dict) else None
        return [entry for entry in entries or [] if isinstance(entry, dict)]

    def record(self, entry: dict[str, Any]) -> None:
        """Append one run; old entries fall off after ``KEEP_DAYS`` days or ``MAX_ENTRIES`` runs."""
        if self.path is None:
            return
        with self._lock:
            entries = self._read() + [entry]
            cutoff = (datetime.fromisoformat(entry["at"]) - timedelta(days=KEEP_DAYS)).isoformat()
            entries = [item for item in entries if str(item.get("at", "")) >= cutoff][-MAX_ENTRIES:]
            self.path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_json(self.path, {"schema_version": 1, "entries": entries})

    def entries(self) -> list[dict[str, Any]]:
        with self._lock:
            return self._read()

    def summary(self, now: datetime, days: int = 30) -> dict[str, Any]:
        """Success rate, average tries and the usual reasons for retries over the last ``days`` days."""
        since = (now - timedelta(days=days)).isoformat()
        runs = [entry for entry in self.entries() if str(entry.get("at", "")) >= since]
        ok = [entry for entry in runs if entry.get("ok")]
        reasons = Counter(kind for entry in runs for kind in entry.get("error_kinds", []))
        recent_failures = [
            {
                "at": entry.get("at", ""),
                "date": entry.get("date", ""),
                "mode": entry.get("mode", ""),
                "error": str(entry.get("errors", [""])[-1] if entry.get("errors") else "")[:200],
            }
            for entry in reversed(runs)
            if not entry.get("ok")
        ][:5]
        return {
            "days": days,
            "runs": len(runs),
            "succeeded": len(ok),
            "success_rate": round(len(ok) / len(runs), 3) if runs else None,
            "first_try_rate": round(sum(1 for entry in ok if entry.get("attempts") == 1) / len(runs), 3) if runs else None,
            "average_attempts": round(sum(int(entry.get("attempts", 0)) for entry in runs) / len(runs), 2) if runs else None,
            "average_seconds": round(sum(float(entry.get("seconds", 0)) for entry in runs) / len(runs), 1) if runs else None,
            "reasons": [{"kind": kind, "label": KIND_LABELS.get(kind, kind), "count": count} for kind, count in reasons.most_common()],
            "recent_failures": recent_failures,
        }
