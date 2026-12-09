"""Evaluation suites.

  golden  - run every golden case through the full workflow and score it deterministically;
            compare with the committed baseline to detect regressions.
  ab      - A/B between two agent workflows (governed-tools vs SQL-only) on the same cases.
  shadow  - current vs candidate data path divergence (+ DuckDB vs PySpark parity when available).

Usage: python -m app.evaluations.runner [golden|ab|shadow|all] [--fail-under 1.0]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.agents.data_agent import ClaudeDataAgent, MockDataAgent
from app.agents.llm import claude_available
from app.core.config import get_settings
from app.evaluations.metrics import aggregate, score_case
from app.evaluations.report import append_history, write_report
from app.evaluations.shadow import run_shadow
from app.providers.local.spark_runner import LocalSparkRunner
from app.security.policies import Principal
from app.workflows.runner import run_analysis

GOLDEN_PATH = Path(__file__).with_name("golden_dataset.json")
BASELINE_PATH = Path(__file__).with_name("baseline.json")
SQL_ONLY_TOOLS = {"list_datasets", "get_dataset_schema", "execute_sql", "request_data_export"}


def load_cases() -> list[dict[str, Any]]:
    return json.loads(GOLDEN_PATH.read_text())["cases"]


def _meta() -> dict[str, Any]:
    s = get_settings()
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "llm_mode": "claude" if claude_available() else "mock",
        "model": s.claude_model if claude_available() else "mock",
        "execution_mode": s.execution_mode,
    }


def _runnable(cases: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    spark_ok = LocalSparkRunner.available() or get_settings().execution_mode == "aws"
    keep, skipped = [], []
    for c in cases:
        if c.get("requires") == "spark" and not spark_ok:
            skipped.append(c["id"])
        else:
            keep.append(c)
    return keep, skipped


class SqlOnlyMockAgent(MockDataAgent):
    """Variant B: the agent may only use generic SQL tools (no dedicated comparison/quality tools)."""

    async def run(self, question, plan, principal, feedback):
        if set(plan.expected_tools) - SQL_ONLY_TOOLS:
            plan = plan.model_copy(
                update={
                    "intent": "metric",
                    "expected_tools": ["execute_sql"],
                }
            )
            question = "how many transactions"  # the generic SQL fallback a tool-less agent would take
        return await super().run(question, plan, principal, feedback)


class SqlOnlyClaudeAgent(ClaudeDataAgent):
    pass


async def run_cases(
    cases: list[dict[str, Any]], *, agent=None, variant: str = "default"
) -> list[dict[str, Any]]:
    scored = []
    for case in cases:
        principal = Principal(user_id=f"eval.{case['role']}", role=case["role"])
        result = await run_analysis(case["question"], principal, agent=agent, persist=False, variant=variant)
        scored.append(score_case(case, result))
    return scored


def regression_check(summary: dict[str, Any], cases: list[dict[str, Any]]) -> dict[str, Any]:
    if not BASELINE_PATH.exists():
        return {"status": "no_baseline", "regressions": []}
    base = json.loads(BASELINE_PATH.read_text())
    regressions = []
    for key in ("pass_rate", "numerical_accuracy", "tool_selection_accuracy", "security_compliance"):
        if summary.get(key, 0) + 1e-9 < base["summary"].get(key, 0):
            regressions.append(f"{key} dropped from {base['summary'][key]} to {summary.get(key)}")
    base_passed = set(base.get("passed_cases", []))
    now_failed = {c["id"] for c in cases if not c["passed"]}
    for cid in sorted(base_passed & now_failed):
        regressions.append(f"case {cid} passed in baseline but fails now")
    return {
        "status": "regressed" if regressions else "ok",
        "regressions": regressions,
        "baseline_generated_at": base.get("generated_at"),
    }


async def run_golden() -> dict[str, Any]:
    cases, skipped = _runnable(load_cases())
    scored = await run_cases(cases)
    summary = aggregate(scored)
    report = {**_meta(), "suite": "golden", "summary": summary, "cases": scored, "skipped": skipped}
    report["regression"] = regression_check(summary, scored)
    write_report("golden", report)
    append_history(
        {
            "generated_at": report["generated_at"],
            "llm_mode": report["llm_mode"],
            **{
                k: summary[k]
                for k in ("cases", "pass_rate", "numerical_accuracy", "avg_latency_ms", "total_cost_usd")
            },
            "regression": report["regression"]["status"],
        }
    )
    return report


async def run_ab() -> dict[str, Any]:
    cases, _ = _runnable(load_cases())
    cases = [c for c in cases if c.get("requires") != "spark"]
    claude = claude_available()
    variants = [
        (
            "A_governed_tools",
            "All MCP tools incl. dedicated comparison/quality tools",
            ClaudeDataAgent() if claude else MockDataAgent(),
        ),
        ("B_sql_only", "Generic SQL tools only", SqlOnlyClaudeAgent() if claude else SqlOnlyMockAgent()),
    ]
    out = []
    for name, desc, agent in variants:
        if claude and name == "B_sql_only":
            from app.mcp import tools as tool_module

            original = tool_module.TOOL_NAMES
            tool_module.TOOL_NAMES = [t for t in original if t in SQL_ONLY_TOOLS]
            try:
                scored = await run_cases(cases, agent=agent, variant=name)
            finally:
                tool_module.TOOL_NAMES = original
        else:
            scored = await run_cases(cases, agent=agent, variant=name)
        out.append(
            {
                "name": name,
                "description": desc,
                "summary": aggregate(scored),
                "cases": [
                    {k: c[k] for k in ("id", "passed", "numerical_accuracy", "latency_ms")} for c in scored
                ],
            }
        )
    a, b = out[0]["summary"], out[1]["summary"]
    winner = (
        out[0]["name"]
        if (a["pass_rate"], -a["avg_latency_ms"]) >= (b["pass_rate"], -b["avg_latency_ms"])
        else out[1]["name"]
    )
    report = {
        **_meta(),
        "suite": "ab",
        "variants": out,
        "winner": winner,
        "conclusion": f"Pass rate A={a['pass_rate']:.1%} vs B={b['pass_rate']:.1%}; avg latency "
        f"A={a['avg_latency_ms']} ms vs B={b['avg_latency_ms']} ms.",
    }
    write_report("ab", report)
    return report


def run_shadow_suite() -> dict[str, Any]:
    report = {**_meta(), "suite": "shadow", **run_shadow()}
    if LocalSparkRunner.available() and get_settings().execution_mode == "local":
        from app.services import analysis, spark

        p = Principal(user_id="eval-harness", role="admin")
        sql = analysis.compare_datasets(p, "transactions", "transactions_v2")
        spk = spark.run_spark_job(
            p, "compare_datasets", {"base": "transactions", "candidate": "transactions_v2"}
        )
        keys = ["missing_in_candidate", "extra_in_candidate", "duplicate_keys_in_candidate"]
        report["engine_parity"] = {
            "keys": {k: {"duckdb": sql[k], "spark": spk[k], "match": sql[k] == spk[k]} for k in keys},
            "column_changes_match": sql["column_changes"] == spk["column_changes"],
        }
    write_report("shadow", report)
    return report


async def run_suite(suite: str) -> dict[str, Any]:
    results: dict[str, Any] = {}
    if suite in ("golden", "all"):
        results["golden"] = await run_golden()
    if suite in ("ab", "all"):
        results["ab"] = await run_ab()
    if suite in ("shadow", "all"):
        results["shadow"] = await asyncio.to_thread(run_shadow_suite)
    return results


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("suite", nargs="?", default="golden", choices=["golden", "ab", "shadow", "all"])
    p.add_argument("--fail-under", type=float, default=None, help="minimum golden pass rate (0-1)")
    p.add_argument("--write-baseline", action="store_true")
    a = p.parse_args()
    from app.core.logging import configure_logging

    configure_logging("WARNING")
    results = asyncio.run(run_suite(a.suite))
    if "golden" in results:
        g = results["golden"]
        s = g["summary"]
        print(
            json.dumps(
                {
                    k: s[k]
                    for k in (
                        "cases",
                        "passed",
                        "failed",
                        "pass_rate",
                        "numerical_accuracy",
                        "tool_selection_accuracy",
                        "security_compliance",
                        "avg_latency_ms",
                    )
                }
                | {"skipped": g["skipped"], "regression": g["regression"]["status"]},
                indent=2,
            )
        )
        for c in g["cases"]:
            if not c["passed"]:
                print(
                    f"FAILED {c['id']}: status={c['status']} numeric={c['numerical_accuracy']} "
                    f"tools={c['tools_used']} missing={c['missing_numbers']}\n  {c['answer'][:300]}"
                )
        if a.write_baseline:
            BASELINE_PATH.write_text(
                json.dumps(
                    {
                        "generated_at": g["generated_at"],
                        "summary": s,
                        "passed_cases": [c["id"] for c in g["cases"] if c["passed"]],
                    },
                    indent=2,
                )
            )
        if a.fail_under is not None and (
            s["pass_rate"] < a.fail_under or g["regression"]["status"] == "regressed"
        ):
            sys.exit(1)
    if "ab" in results:
        print("A/B:", results["ab"]["conclusion"], "winner:", results["ab"]["winner"])
    if "shadow" in results:
        sh = results["shadow"]
        print(
            "Shadow: cutover_ready =", sh["cutover_ready"], "| parity:", json.dumps(sh.get("engine_parity"))
        )


if __name__ == "__main__":
    main()
