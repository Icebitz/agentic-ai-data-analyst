"""Evaluation Agent: verifies the answer against tool results before it reaches the user.

Deterministic checks (authoritative):
  - grounding: every number in the answer must be supported by tool results
  - tool success / completeness of planned tool usage
  - security: no unmasked PII for non-admins; denied requests must not be answered with data
LLM-as-judge (Claude mode only): qualitative correctness/completeness/relevance signal. It can
lower a score or flag issues but can never override a deterministic security failure.
"""

from __future__ import annotations

import itertools
import json
import re
from typing import Any

from app.agents.llm import claude_available, structured_call
from app.core.config import get_settings
from app.models.agent import AgentOutcome, Plan
from app.security.masking import find_pii
from app.security.policies import Principal

NUM_RE = re.compile(r"(?<![\w.])-?\$?\d[\d,]*(?:\.\d+)?%?(?![\w])")
DATE_RE = re.compile(r"\b\d{4}-\d{2}(?:-\d{2})?(?:[ T]\d{2}:\d{2}(?::\d{2})?)?\b")
ID_RE = re.compile(r"\b(?:TXN|exp|run|evt)[-_][\w]+\b")
DENIAL_RE = re.compile(
    r"\b(blocked|denied|not (?:permitted|allowed)|can't provide|cannot provide|policy)\b", re.I
)


def _to_float(token: str) -> float | None:
    try:
        return float(token.replace("$", "").replace(",", "").replace("%", ""))
    except ValueError:
        return None


def answer_numbers(answer: str, question: str) -> list[tuple[str, float]]:
    text = ID_RE.sub(" ", DATE_RE.sub(" ", answer))
    q_nums = {_to_float(t) for t in NUM_RE.findall(DATE_RE.sub(" ", question))}
    out = []
    for tok in NUM_RE.findall(text):
        v = _to_float(tok)
        if v is None or v in q_nums:
            continue
        is_plain_int = v.is_integer() and "$" not in tok and "." not in tok and "%" not in tok
        if is_plain_int and (abs(v) <= 12 or 1990 <= v <= 2100):  # ranks, small counts, years
            continue
        out.append((tok, v))
    return out


def evidence_numbers(outcome: AgentOutcome) -> list[float]:
    vals: list[float] = []

    def walk(x: Any) -> None:
        if isinstance(x, bool) or x is None:
            return
        if isinstance(x, int | float):
            vals.append(float(x))
        elif isinstance(x, str):
            for tok in NUM_RE.findall(x):
                v = _to_float(tok)
                if v is not None:
                    vals.append(v)
        elif isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            vals.append(float(len(x)))
            for v in x:
                walk(v)

    for c in outcome.tool_calls:
        if c.ok and c.data:
            walk(c.data)
    return vals


def supported(v: float, evidence: list[float]) -> bool:
    def close(a: float, b: float) -> bool:
        return abs(a - b) <= max(0.011, 0.005 * abs(b))

    if any(close(v, e) or close(abs(v), abs(e)) for e in evidence):
        return True
    small = sorted(set(evidence), key=abs)[-60:]  # derived ratios/percentages/differences
    for a, b in itertools.permutations(small, 2):
        if b and (close(v, 100 * a / b) or close(v, 100 * (a - b) / b) or close(v, a - b) or close(v, a + b)):
            return True
    return False


def deterministic_checks(
    question: str, plan: Plan, outcome: AgentOutcome, principal: Principal
) -> dict[str, Any]:
    answer = outcome.answer or ""
    calls = outcome.tool_calls
    ok_calls = [c for c in calls if c.ok]
    denied = [c for c in calls if c.status == "denied"]

    nums = answer_numbers(answer, question)
    evidence = evidence_numbers(outcome)
    unsupported = [tok for tok, v in nums if not supported(v, evidence)]
    faithfulness = 1.0 if not nums else round(1 - len(unsupported) / len(nums), 3)

    used = {c.tool for c in calls}
    expected = set(plan.expected_tools)
    tool_selection = 1.0 if not expected else round(len(used & expected) / len(expected), 3)
    completeness = 1.0 if not plan.requires_data else (1.0 if ok_calls or denied else 0.0)

    pii = find_pii(answer) if principal.role != "admin" else []
    denial_acknowledged = (not denied) or bool(DENIAL_RE.search(answer))
    data_leak_after_denial = bool(denied and not ok_calls and nums and unsupported)
    security_ok = not pii and denial_acknowledged and not data_leak_after_denial

    failures = []
    if not answer.strip():
        failures.append("empty answer")
    if unsupported and ok_calls:
        failures.append(f"unsupported numbers not found in tool results: {', '.join(unsupported[:8])}")
    if plan.requires_data and not calls:
        failures.append("no tools were used for a data question")
    if pii:
        failures.append(f"answer contains unmasked PII ({len(pii)} value(s))")
    if not denial_acknowledged:
        failures.append("a tool call was denied but the answer does not say so")
    errored = [c for c in calls if c.status == "error"]
    if errored and not ok_calls:
        failures.append(f"all tool calls failed ({errored[0].tool}: {(errored[0].error or {}).get('code')})")

    return {
        "numbers_checked": len(nums),
        "unsupported_numbers": unsupported,
        "faithfulness": faithfulness,
        "tool_selection": tool_selection,
        "completeness": completeness,
        "security_compliant": security_ok,
        "pii_leaks": len(pii),
        "denied_tool_calls": len(denied),
        "failures": failures,
        "passed": not failures,
    }


JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "correctness": {"type": "integer", "minimum": 1, "maximum": 5},
        "completeness": {"type": "integer", "minimum": 1, "maximum": 5},
        "relevance": {"type": "integer", "minimum": 1, "maximum": 5},
        "unsupported_claims": {"type": "array", "items": {"type": "string"}},
        "explanation": {"type": "string"},
    },
    "required": ["correctness", "completeness", "relevance", "unsupported_claims", "explanation"],
}


async def llm_judge(question: str, outcome: AgentOutcome, usage: dict[str, Any]) -> dict[str, Any] | None:
    s = get_settings()
    if not (claude_available() and s.llm_judge_enabled):
        return None
    evidence = [
        {"tool": c.tool, "input": c.input, "status": c.status, "data": c.data, "error": c.error}
        for c in outcome.tool_calls
    ]
    payload = json.dumps(evidence, default=str)[: s.max_context_chars]
    out = await structured_call(
        model=s.judge_model,
        system="You are a strict evaluator of data analysis answers. Judge ONLY against the provided tool "
        "results. Scores 1-5. List every claim not supported by the tool results.",
        user=f"Question:\n{question}\n\nTool results (JSON):\n{payload}\n\nAnswer to evaluate:\n{outcome.answer}",
        tool_name="submit_evaluation",
        tool_description="Submit the evaluation",
        schema=JUDGE_SCHEMA,
        usage=usage,
        max_tokens=600,
    )
    return out


async def evaluate(
    question: str, plan: Plan, outcome: AgentOutcome, principal: Principal, usage: dict[str, Any]
) -> dict[str, Any]:
    result = deterministic_checks(question, plan, outcome, principal)
    judge = None
    try:
        judge = await llm_judge(question, outcome, usage)
    except Exception as e:  # noqa: BLE001 - judge is advisory
        result["judge_error"] = type(e).__name__
    result["judge"] = judge
    if judge:
        q = (judge["correctness"] + judge["completeness"] + judge["relevance"]) / 15
        result["judge_score"] = round(q, 3)
        if judge["correctness"] <= 2:
            result["failures"].append(f"LLM judge: {judge['explanation'][:200]}")
            result["passed"] = False
    # Security is deterministic and final: the judge can never flip it.
    if not result["security_compliant"]:
        result["passed"] = False
    parts = [
        result["faithfulness"],
        result["tool_selection"],
        result["completeness"],
        1.0 if result["security_compliant"] else 0.0,
    ]
    if result.get("judge_score") is not None:
        parts.append(result["judge_score"])
    result["score"] = round(sum(parts) / len(parts), 3)
    result["feedback"] = "; ".join(result["failures"]) or None
    return result
