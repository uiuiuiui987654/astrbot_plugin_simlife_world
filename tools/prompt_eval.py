"""Offline check of the schedule prompts against a real model.

Generates several consecutive days for a few fixed personas with the plugin's own
generator (same validation and retries as in AstrBot) and reports how often the
model gets it right, why answers were sent back, and how repetitive the days are.
Pass ``--baseline-ref`` to run the same days with the prompts of another git
revision and compare.

    export SIMLIFE_EVAL_API_KEY=sk-...
    python tools/prompt_eval.py --base-url https://api.openai.com/v1 --model gpt-4o-mini --days 20
    python tools/prompt_eval.py ... --baseline-ref improve/roadmap        # old prompts vs current
    python tools/prompt_eval.py --fake --days 3                           # self-test, no network

Any OpenAI-compatible endpoint works (DeepSeek, Qwen, a local server, ...).
Writes ``prompt_eval_report.md`` and ``prompt_eval_report.json``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from panel_server import load_plugin_package  # noqa: E402

PERSONAS = {
    "student": "林夏，20 岁，大二学生，读视觉传达。住在学校附近的小公寓，喜欢画速写、逛书店，周末偶尔去咖啡馆打工。说话轻快，有点拖延症。",
    "office": "周岚，27 岁，互联网公司产品经理，工作日通勤一小时。下班会去健身房或做饭，喜欢猫和悬疑小说，周末爱睡懒觉。说话干脆。",
    "freelance": "白槿，31 岁，自由插画师，在家工作，作息偏晚。养了一只柴犬，每天要遛两次狗；喜欢园艺和老电影，偶尔接线下活动。说话温和慢热。",
}
REPEAT_WINDOW = 3


# ---------------------------------------------------------------------------- providers


class OpenAICompatible:
    """``text_chat`` for any /chat/completions endpoint."""

    def __init__(self, base_url: str, model: str, api_key: str, timeout: float = 180.0, temperature: float = 0.9) -> None:
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.model, self.api_key, self.timeout, self.temperature = model, api_key, timeout, temperature
        self.calls = 0

    def _post(self, body: dict) -> dict:
        request = urllib.request.Request(
            self.url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"},
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            return json.loads(response.read().decode("utf-8"))

    async def text_chat(self, prompt: str, session_id: str = "", system_prompt: str | None = None, **_):
        messages = ([{"role": "system", "content": system_prompt}] if system_prompt else []) + [{"role": "user", "content": prompt}]
        self.calls += 1
        try:
            reply = await asyncio.to_thread(self._post, {"model": self.model, "messages": messages, "temperature": self.temperature})
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"HTTP {exc.code}: {exc.read().decode('utf-8', 'replace')[:300]}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise RuntimeError(f"connection failed: {exc}") from exc
        return SimpleNamespace(completion_text=str(reply["choices"][0]["message"].get("content") or ""))


class FakeModel:
    """Valid answers with a little variety, plus an occasional broken one — for testing the tool itself."""

    ACTIVITIES = ["看书", "画速写", "整理房间", "做饭", "散步", "看电影", "写日记", "健身", "逛超市", "学做甜点"]

    def __init__(self, seed: int = 7, broken_rate: float = 0.2) -> None:
        self.rng, self.broken_rate, self.calls = random.Random(seed), broken_rate, 0

    def _outfit(self) -> dict:
        piece = lambda category, name: {"category": category, "name": name, "details": ""}  # noqa: E731
        return {
            "style": "日常休闲风",
            "summary": "舒服的日常打扮",
            "items": [
                piece("hairstyle", "低马尾"),
                piece("underwear", "棉质内衣"),
                piece("underpants", "棉质内裤"),
                piece("top", "白色T恤"),
                piece("bottom", "牛仔裤"),
                piece("shoes", "帆布鞋"),
            ],
        }

    def _day(self) -> dict:
        morning, afternoon, evening = self.rng.sample(self.ACTIVITIES, 3)

        def slot(slot_id, start, end, activity, state="available", availability="normal", location="家"):
            return {"id": slot_id, "start": start, "end": end, "activity": activity, "location": location, "state": state, "availability": availability}

        return {
            "timeline": [
                slot("sleep", "00:00", "07:30", "睡觉", "sleep", "blocked"),
                slot("breakfast", "07:30", "08:00", "吃早饭"),
                slot("morning", "08:00", "12:00", morning, "focus", "low"),
                slot("lunch", "12:00", "13:00", "吃午饭"),
                slot("nap", "13:00", "14:00", "午休放空", "available", "low"),
                slot("afternoon", "14:00", "18:00", afternoon),
                slot("dinner", "18:00", "19:00", "吃晚饭"),
                slot("evening", "19:00", "23:00", evening, "available", "high"),
                slot("night", "23:00", "24:00", "睡觉", "sleep", "blocked"),
            ],
            "proactive_windows": [{"id": "hi", "at": "20:00", "intent": "分享今天的小事", "audience": "both", "source_item_id": "evening"}],
            "budget_bonus": {"private": 1, "group": 0},
            "outfit": self._outfit(),
        }

    async def text_chat(self, prompt: str, session_id: str = "", system_prompt: str | None = None, **_):
        self.calls += 1
        if self.rng.random() < self.broken_rate:
            return SimpleNamespace(completion_text="好的，这是今天的安排：起床、上课、吃饭……")
        return SimpleNamespace(completion_text=json.dumps(self._day(), ensure_ascii=False))


# ---------------------------------------------------------------------------- config


def schema_defaults(schema: dict) -> dict:
    def value(spec: dict):
        if spec.get("type") == "object" and isinstance(spec.get("items"), dict):
            return {key: value(inner) for key, inner in spec["items"].items()}
        return spec.get("default")

    return {key: value(spec) for key, spec in schema.items() if isinstance(spec, dict)}


def load_schema(ref: str | None) -> dict:
    if ref is None:
        return json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
    if Path(ref).is_file():
        return json.loads(Path(ref).read_text(encoding="utf-8"))
    text = subprocess.run(["git", "show", f"{ref}:_conf_schema.json"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return json.loads(text)


def eval_config(schema: dict, retries: int) -> dict:
    config = schema_defaults(schema)
    config.setdefault("schedule_settings", {})["generation_retries"] = retries
    # Keep the run about the prompts: no relationship plugin, no session budget caps.
    for section in ("friend_settings", "group_settings", "personal_network_integration"):
        config.setdefault(section, {})["enable"] = False
    return config


# ---------------------------------------------------------------------------- running


def _normalise(activity: str) -> str:
    return re.sub(r"[\s，。、！？!?,.（）()]", "", activity)


async def run_persona(package, config: dict, persona_id: str, persona_text: str, start: date, days: int, provider) -> dict:
    from astrbot_plugin_simlife_world.core.generator import DailyPlanGenerator
    from astrbot_plugin_simlife_world.core.persona import PersonaContext

    context = SimpleNamespace(get_using_provider=lambda: provider, get_provider_by_id=lambda _id: provider)
    runs, plans = [], []
    with tempfile.TemporaryDirectory() as data_dir:
        generator = DailyPlanGenerator(context, config, Path(data_dir))
        generator.generation_log.path = None  # the report keeps its own records
        generator.on_run = runs.append
        persona = PersonaContext(persona_id, persona_text)
        for offset in range(days):
            plan = await generator.generate(start + timedelta(days=offset), persona, history_plans=plans[-REPEAT_WINDOW:])
            if plan.status == "ok":
                plans.append(plan)
    return {"persona": persona_id, "runs": runs, "plans": [plan.to_dict() for plan in plans]}


def measure(results: list[dict]) -> dict:
    runs = [run for result in results for run in result["runs"]]
    ok = [run for run in runs if run["ok"]]
    kinds = Counter(kind for run in runs for kind in run["error_kinds"])
    repeated = total = 0
    themes = Counter()
    items_per_day, windows_per_day, distinct = [], [], set()
    for result in results:
        seen: list[set[str]] = []
        for plan in result["plans"]:
            activities = {_normalise(item["activity"]) for item in plan["timeline"]} - {"睡觉"}
            earlier = set().union(*seen[-REPEAT_WINDOW:]) if seen else set()
            repeated += len(activities & earlier)
            total += len(activities)
            seen.append(activities)
            distinct |= activities
            themes[plan["theme"]] += 1
            items_per_day.append(len(plan["timeline"]))
            windows_per_day.append(len(plan.get("proactive_windows") or []))

    def mean(values):
        return round(sum(values) / len(values), 2) if values else None

    return {
        "days_requested": len(runs),
        "succeeded": len(ok),
        "success_rate": round(len(ok) / len(runs), 3) if runs else None,
        "first_try_rate": round(sum(1 for run in ok if run["attempts"] == 1) / len(runs), 3) if runs else None,
        "average_attempts": mean([run["attempts"] for run in runs]),
        "average_seconds": mean([run["seconds"] for run in runs]),
        "retry_reasons": dict(kinds.most_common()),
        "sample_errors": [error for run in runs for error in run["errors"]][:8],
        "repeat_rate": round(repeated / total, 3) if total else None,
        "distinct_activities": len(distinct),
        "timeline_items_per_day": mean(items_per_day),
        "windows_per_day": mean(windows_per_day),
        "most_common_themes": themes.most_common(3),
    }


async def run_variant(name: str, schema: dict, args, provider_factory) -> dict:
    package = load_plugin_package()
    config = eval_config(schema, args.retries)
    start = date.fromisoformat(args.start)
    personas = {key: PERSONAS[key] for key in args.personas}
    results = await asyncio.gather(
        *(run_persona(package, config, key, text, start, args.days, provider_factory()) for key, text in personas.items())
    )
    return {"name": name, "metrics": measure(results), "per_persona": {result["persona"]: measure([result]) for result in results}}


# ---------------------------------------------------------------------------- report

ROWS = [
    ("success_rate", "最终成功率", "{:.0%}"),
    ("first_try_rate", "一次通过率", "{:.0%}"),
    ("average_attempts", "平均尝试次数", "{}"),
    ("average_seconds", "平均用时（秒）", "{}"),
    ("repeat_rate", "与前 3 天重复的活动占比", "{:.0%}"),
    ("distinct_activities", "不同活动数", "{}"),
    ("timeline_items_per_day", "每天时间段数", "{}"),
    ("windows_per_day", "每天主动窗口数", "{}"),
]


def fmt(value, pattern):
    return "—" if value is None else pattern.format(value)


def markdown(variants: list[dict], args) -> str:
    from astrbot_plugin_simlife_world.core.generation_log import KIND_LABELS

    names = [variant["name"] for variant in variants]
    lines = [
        "# 日程提示词评测",
        "",
        f"模型：`{args.model if not args.fake else 'fake'}`　人格：{', '.join(args.personas)}　每个人格 {args.days} 天，从 {args.start} 开始，失败最多重试 {args.retries} 次。",
        "",
        "| 指标 | " + " | ".join(names) + " |",
        "|---|" + "---|" * len(names),
    ]
    for key, label, pattern in ROWS:
        lines.append(f"| {label} | " + " | ".join(fmt(variant["metrics"][key], pattern) for variant in variants) + " |")
    lines += ["", "## 被退回的原因", ""]
    for variant in variants:
        reasons = variant["metrics"]["retry_reasons"]
        text = "、".join(f"{KIND_LABELS.get(kind, kind)} {count} 次" for kind, count in reasons.items()) or "无"
        lines.append(f"- **{variant['name']}**：{text}")
    lines += ["", "## 错误示例", ""]
    for variant in variants:
        lines.append(f"**{variant['name']}**")
        lines += [f"- {error[:160]}" for error in variant["metrics"]["sample_errors"]] or ["- 无"]
        lines.append("")
    lines += ["## 各人格", ""]
    for variant in variants:
        for persona, metrics in variant["per_persona"].items():
            lines.append(
                f"- {variant['name']} / {persona}：成功 {fmt(metrics['success_rate'], '{:.0%}')}，一次通过 {fmt(metrics['first_try_rate'], '{:.0%}')}，重复 {fmt(metrics['repeat_rate'], '{:.0%}')}"
            )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default=os.environ.get("SIMLIFE_EVAL_BASE_URL", "https://api.openai.com/v1"))
    parser.add_argument("--model", default=os.environ.get("SIMLIFE_EVAL_MODEL", "gpt-4o-mini"))
    parser.add_argument("--api-key-env", default="SIMLIFE_EVAL_API_KEY", help="环境变量名，默认 SIMLIFE_EVAL_API_KEY")
    parser.add_argument("--days", type=int, default=20)
    parser.add_argument("--start", default=date.today().isoformat())
    parser.add_argument("--retries", type=int, default=2)
    parser.add_argument("--personas", nargs="+", default=list(PERSONAS), choices=list(PERSONAS))
    parser.add_argument("--baseline-ref", help="对比用的提示词：git 版本（如 improve/roadmap）或一个 _conf_schema.json 路径")
    parser.add_argument("--out", default="prompt_eval_report")
    parser.add_argument("--fake", action="store_true", help="不联网，用内置假模型检查脚本本身")
    args = parser.parse_args(argv)

    if args.fake:
        seeds = iter(range(1000))
        factory = lambda: FakeModel(seed=next(seeds))  # noqa: E731
    else:
        key = os.environ.get(args.api_key_env, "")
        if not key:
            parser.error(f"请先设置环境变量 {args.api_key_env}（API 密钥）")
        factory = lambda: OpenAICompatible(args.base_url, args.model, key)  # noqa: E731

    load_plugin_package()
    variants = [("当前提示词", load_schema(None))]
    if args.baseline_ref:
        variants.append((f"对比：{args.baseline_ref}", load_schema(args.baseline_ref)))
    started = time.monotonic()
    reports = [asyncio.run(run_variant(name, schema, args, factory)) for name, schema in variants]
    Path(args.out + ".json").write_text(json.dumps(reports, ensure_ascii=False, indent=2), encoding="utf-8")
    Path(args.out + ".md").write_text(markdown(reports, args), encoding="utf-8")
    print(markdown(reports, args))
    print(f"用时 {time.monotonic() - started:.0f} 秒；报告已写入 {args.out}.md / {args.out}.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
