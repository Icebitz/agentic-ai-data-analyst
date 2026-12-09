"""LangGraph outer workflow: guard -> plan -> execute -> evaluate -> (correct | respond).

LangGraph owns orchestration (state, transitions, correction loop, step limits). Claude does
bounded reasoning inside `plan`, `execute` (Claude Agent SDK) and the optional judge.
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app.agents import evaluator, supervisor
from app.agents.data_agent import DataAgent, build_data_agent
from app.agents.llm import empty_usage
from app.core import store
from app.core.config import get_settings
from app.models.agent import AgentOutcome, Plan
from app.security.guard import screen_request
from app.security.masking import redact
from app.security.policies import Principal
from app.workflows.events import emit


class AnalystState(TypedDict, total=False):
    question: str
    principal: Principal
    screen: dict[str, Any]
    plan: Plan
    outcome: AgentOutcome
    tool_calls: Annotated[list, operator.add]
    evaluation: dict[str, Any]
    attempts: int
    feedback: str | None
    usage: dict[str, Any]
    answer: str
    status: str


def _merge_usage(total: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    out = dict(total)
    for k in ("input_tokens", "output_tokens", "total_tokens", "llm_calls"):
        out[k] = out.get(k, 0) + int(extra.get(k, 0) or 0)
    out["cost_usd"] = round(out.get("cost_usd", 0.0) + float(extra.get("cost_usd", 0.0) or 0.0), 6)
    return out


def build_graph(agent: DataAgent | None = None, *, use_evaluator: bool = True):
    data_agent = agent or build_data_agent()
    settings = get_settings()

    async def guard(state: AnalystState) -> dict:
        await emit("node_started", node="guard")
        p = state["principal"]
        screen = screen_request(state["question"])
        if screen["prompt_injection_suspected"] or screen["sensitive_request"]:
            store.audit(
                action="request.screen",
                decision="flag",
                user_id=p.user_id,
                role=p.role,
                resource="chat",
                reason="prompt injection suspected"
                if screen["prompt_injection_suspected"]
                else "sensitive data requested",
                details=screen,
            )
        await emit("node_finished", node="guard", screen=screen)
        return {"screen": screen, "attempts": 0, "usage": state.get("usage") or empty_usage()}

    async def plan(state: AnalystState) -> dict:
        await emit("node_started", node="plan")
        usage = dict(state["usage"])
        p = await supervisor.plan(state["question"], usage)
        await emit("node_finished", node="plan", plan=p.model_dump())
        return {"plan": p, "usage": usage}

    async def execute(state: AnalystState) -> dict:
        attempt = state.get("attempts", 0) + 1
        await emit("node_started", node="execute", attempt=attempt)
        outcome = await data_agent.run(
            state["question"], state["plan"], state["principal"], state.get("feedback")
        )
        await emit(
            "node_finished",
            node="execute",
            attempt=attempt,
            tool_calls=len(outcome.tool_calls),
            stop_reason=outcome.stop_reason,
        )
        return {
            "outcome": outcome,
            "attempts": attempt,
            "tool_calls": [c.model_dump() for c in outcome.tool_calls],
            "usage": _merge_usage(state["usage"], outcome.usage),
        }

    async def evaluate(state: AnalystState) -> dict:
        await emit("node_started", node="evaluate")
        usage = dict(state["usage"])
        ev = await evaluator.evaluate(
            state["question"], state["plan"], state["outcome"], state["principal"], usage
        )
        if not use_evaluator:
            ev["enforced"] = False
        await emit(
            "node_finished", node="evaluate", passed=ev["passed"], score=ev["score"], failures=ev["failures"]
        )
        return {"evaluation": ev, "feedback": ev["feedback"], "usage": usage}

    def route(state: AnalystState) -> str:
        ev = state["evaluation"]
        if ev["passed"] or not use_evaluator:
            return "respond"
        fixable = ev["security_compliant"] and state["attempts"] <= settings.max_corrections
        within_budget = state["usage"].get("cost_usd", 0) < settings.max_budget_usd
        return "execute" if fixable and within_budget else "respond"

    async def respond(state: AnalystState) -> dict:
        await emit("node_started", node="respond")
        ev, outcome, p = state["evaluation"], state["outcome"], state["principal"]
        answer = outcome.answer or "No answer was produced."
        if ev["pii_leaks"]:
            answer = redact(answer)
        denied = any(c.status == "denied" for c in outcome.tool_calls) and not any(
            c.ok for c in outcome.tool_calls
        )
        if denied:
            status = "blocked"
        elif ev["passed"]:
            status = "completed"
        else:
            status = "completed_with_warnings"
            answer += "\n\nVerification warning: " + "; ".join(ev["failures"])
        await emit("node_finished", node="respond", status=status)
        store.audit(
            action="chat.answer",
            decision="allow" if status != "blocked" else "deny",
            user_id=p.user_id,
            role=p.role,
            resource="chat",
            reason=status,
            details={"attempts": state["attempts"], "score": ev["score"]},
        )
        return {"answer": answer, "status": status}

    g = StateGraph(AnalystState)
    for name, fn in [
        ("guard", guard),
        ("plan", plan),
        ("execute", execute),
        ("evaluate", evaluate),
        ("respond", respond),
    ]:
        g.add_node(name, fn)
    g.add_edge(START, "guard")
    g.add_edge("guard", "plan")
    g.add_edge("plan", "execute")
    g.add_edge("execute", "evaluate")
    g.add_conditional_edges("evaluate", route, {"execute": "execute", "respond": "respond"})
    g.add_edge("respond", END)
    return g.compile()
