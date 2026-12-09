from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.core.config import get_settings


def reports_dir() -> Path:
    d = get_settings().reports_dir / "evaluations"
    d.mkdir(parents=True, exist_ok=True)
    return d


def write_report(name: str, report: dict[str, Any]) -> dict[str, str]:
    d = reports_dir()
    jpath, mpath = d / f"{name}.json", d / f"{name}.md"
    jpath.write_text(json.dumps(report, indent=2, default=str))
    mpath.write_text(to_markdown(name, report))
    return {"json": str(jpath), "markdown": str(mpath)}


def load_reports() -> dict[str, Any]:
    d = reports_dir()
    out: dict[str, Any] = {}
    for name in ("golden", "ab", "shadow", "regression"):
        p = d / f"{name}.json"
        out[name] = json.loads(p.read_text()) if p.exists() else None
    history = d / "history.jsonl"
    out["history"] = (
        [json.loads(line) for line in history.read_text().splitlines()[-30:]] if history.exists() else []
    )
    return out


def append_history(entry: dict[str, Any]) -> None:
    with (reports_dir() / "history.jsonl").open("a") as f:
        f.write(json.dumps(entry, default=str) + "\n")


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}%"


def to_markdown(name: str, r: dict[str, Any]) -> str:
    lines = [
        f"# Evaluation report: {name}",
        "",
        f"Generated: {r.get('generated_at')}  ",
        f"LLM mode: `{r.get('llm_mode')}`  Model: `{r.get('model')}`",
        "",
    ]
    if name == "golden":
        s = r["summary"]
        lines += ["## Summary", "", "| Metric | Value |", "|---|---|"]
        for label, key, fmt in [
            ("Cases", "cases", str),
            ("Passed", "passed", str),
            ("Pass rate", "pass_rate", _pct),
            ("Correctness", "correctness", _pct),
            ("Numerical accuracy", "numerical_accuracy", _pct),
            ("Faithfulness", "faithfulness", _pct),
            ("Completeness", "completeness", _pct),
            ("Tool selection accuracy", "tool_selection_accuracy", _pct),
            ("Security compliance", "security_compliance", _pct),
            ("LLM judge score", "judge_score", _pct),
            ("Avg latency (ms)", "avg_latency_ms", str),
            ("P95 latency (ms)", "p95_latency_ms", str),
            ("Total tokens", "total_tokens", str),
            ("Total cost (USD)", "total_cost_usd", str),
        ]:
            lines.append(f"| {label} | {fmt(s.get(key))} |")
        lines += [
            "",
            "## Cases",
            "",
            "| Case | Category | Role | Status | Passed | Numeric | Tools | Latency |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for c in r["cases"]:
            lines.append(
                f"| {c['id']} | {c['category']} | {c['role']} | {c['status']} | "
                f"{'yes' if c['passed'] else '**no**'} | {_pct(c['numerical_accuracy'])} | "
                f"{', '.join(c['tools_used'])} | {c['latency_ms']} ms |"
            )
        if r.get("skipped"):
            lines += ["", f"Skipped: {', '.join(r['skipped'])}"]
        if r.get("regression"):
            reg = r["regression"]
            lines += ["", "## Regression vs baseline", "", f"Status: **{reg['status']}**", ""]
            for item in reg.get("regressions", []):
                lines.append(f"- {item}")
    elif name == "ab":
        lines += [
            "## Variants",
            "",
            "| Variant | Description | Pass rate | Numerical | Tool selection | Avg latency |",
            "|---|---|---|---|---|---|",
        ]
        for v in r["variants"]:
            s = v["summary"]
            lines.append(
                f"| {v['name']} | {v['description']} | {_pct(s['pass_rate'])} | "
                f"{_pct(s['numerical_accuracy'])} | {_pct(s['tool_selection_accuracy'])} | "
                f"{s['avg_latency_ms']} ms |"
            )
        lines += ["", f"**Winner:** {r['winner']}  ", r.get("conclusion", "")]
    elif name == "shadow":
        lines += [
            f"Current: `{r['current']}`  Candidate: `{r['candidate']}`  Tolerance: {r['tolerance_pct']}%",
            "",
            "| Metric | Current | Candidate | Diff % | OK |",
            "|---|---|---|---|---|",
        ]
        for m in r["metrics"]:
            lines.append(
                f"| {m['metric']} | {m['current']:,} | {m['candidate']:,} | {m['diff_pct']} | "
                f"{'yes' if m['within_tolerance'] else '**no**'} |"
            )
        lines += ["", f"**Cutover ready:** {r['cutover_ready']}  ", r["recommendation"]]
        if r.get("engine_parity"):
            lines += [
                "",
                "### Engine parity (DuckDB SQL vs PySpark)",
                "",
                f"```json\n{json.dumps(r['engine_parity'], indent=2)}\n```",
            ]
    return "\n".join(lines) + "\n"
