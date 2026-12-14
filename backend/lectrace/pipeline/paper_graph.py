"""The paper-level graph: fan every question out to the question graph, then collect.

    START ──Send(q1)──▶ audit_question ──┐
          ──Send(q2)──▶ audit_question ──┼──▶ collect ──▶ END
          ──Send(qN)──▶ audit_question ──┘

Questions are independent, so they run concurrently up to the configured
limit. Each outcome is handed to `on_done` as soon as it finishes so results
are stored (and visible in the UI) while the rest of the paper is still running.
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, Callable, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from ..agents.common import AuditContext
from ..agents.coverage import QuestionInput
from ..llm import Trace
from .question_graph import QuestionOutcome, audit_question


class PState(TypedDict, total=False):
    questions: list[QuestionInput]
    outcomes: Annotated[list[QuestionOutcome], operator.add]
    summary: dict[str, int]


def _fan_out(state: PState):
    return [Send("audit_question", {"q": q}) for q in state["questions"]]


def _audit(payload: dict[str, Any], config) -> dict[str, Any]:
    cfg = config["configurable"]
    q: QuestionInput = payload["q"]
    outcome = audit_question(cfg["ctx"], q, cfg["trace"], allow_fix=cfg.get("allow_fix", True))
    on_done: Callable[[QuestionInput, QuestionOutcome], None] | None = cfg.get("on_done")
    if on_done is not None:
        on_done(q, outcome)
    return {"outcomes": [outcome]}


def _collect(state: PState, config) -> dict[str, Any]:
    counts = {"pass": 0, "flag": 0, "fail": 0, "error": 0, "fixed": 0}
    for o in state.get("outcomes", []):
        final = o.final
        if o.error or final is None:
            counts["error"] += 1
            continue
        counts[final.verdict] = counts.get(final.verdict, 0) + 1
        if final.origin == "fix" and final.verdict in ("pass", "flag"):
            counts["fixed"] += 1
    return {"summary": counts}


def build_paper_graph():
    g = StateGraph(PState)
    g.add_node("audit_question", _audit)
    g.add_node("collect", _collect)
    g.add_conditional_edges(START, _fan_out, ["audit_question"])
    g.add_edge("audit_question", "collect")
    g.add_edge("collect", END)
    return g.compile()


_GRAPH = None


def audit_paper(
    ctx: AuditContext,
    questions: list[QuestionInput],
    trace: Trace,
    *,
    concurrency: int = 3,
    allow_fix: bool = True,
    on_done: Callable[[QuestionInput, QuestionOutcome], None] | None = None,
) -> tuple[list[QuestionOutcome], dict[str, int]]:
    global _GRAPH
    if not questions:
        return [], {"pass": 0, "flag": 0, "fail": 0, "error": 0, "fixed": 0}
    if _GRAPH is None:
        _GRAPH = build_paper_graph()
    out = _GRAPH.invoke(
        {"questions": questions, "outcomes": []},
        config={
            "configurable": {"ctx": ctx, "trace": trace, "on_done": on_done, "allow_fix": allow_fix},
            "max_concurrency": max(1, concurrency),
            "recursion_limit": 25,
        },
    )
    return list(out.get("outcomes", [])), dict(out.get("summary", {}))
