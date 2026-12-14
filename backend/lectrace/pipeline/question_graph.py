"""The per-question agent graph: audit, and on failure fix and re-audit.

                    ┌──────────┐
          ┌────────▶│ coverage │────┐
          │         └──────────┘    ▼
    ┌───────┐       ┌──────────┐  ┌────────┐   ┌───────┐  pass / flag
    │ begin │──────▶│  answer  │─▶│ verify │──▶│ judge │──────────────▶ END
    └───────┘       └──────────┘  └────────┘   └───────┘
        ▲ │         ┌──────────┐                ▲   │ fail, attempts left
        │ └────────▶│  bloom   │────────────────┘   ▼
        │           └──────────┘                 ┌─────┐
        └────────────────────────────────────────│ fix │──▶ END (no faithful rewrite)
                     re-audit the rewrite        └─────┘

Coverage, Answer and Bloom run in parallel. The Verifier waits for the two
that cite passages. The judge is plain code. A rewrite from the Fix agent
re-enters at `begin` and is audited by the same agents as the original.
"""

from __future__ import annotations

import operator
import time
from dataclasses import dataclass, field
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph

from ..agents.answer import run_answer
from ..agents.bloom import run_bloom
from ..agents.common import AuditContext
from ..agents.coverage import QuestionInput, run_coverage
from ..agents.fix import run_fix
from ..agents.schemas import AnswerFinding, BloomFinding, ConceptFinding, FixInfo, QuestionAuditResult
from ..agents.verifier import run_verifier
from ..llm import Trace
from ..llm.client import RunCancelled
from .judge import add_graph_prerequisites, apply_attestations, bloom_target, build_checks, resolve_concept


class QState(TypedDict, total=False):
    q: QuestionInput
    text: str
    attempt: int
    origin: str
    allow_fix: bool
    started: float
    topic: str
    concepts: list[ConceptFinding]
    answer: AnswerFinding
    bloom: BloomFinding
    result: QuestionAuditResult
    pending_fix: FixInfo | None
    fix_failed: FixInfo | None
    history: Annotated[list[QuestionAuditResult], operator.add]
    earlier: Annotated[list[dict[str, str]], operator.add]


@dataclass
class QuestionOutcome:
    question_id: int
    history: list[QuestionAuditResult] = field(default_factory=list)
    fix_failed: FixInfo | None = None
    error: str = ""

    @property
    def final(self) -> QuestionAuditResult | None:
        return self.history[-1] if self.history else None


def _ctx(config) -> AuditContext:
    return config["configurable"]["ctx"]


def _trace(config) -> Trace:
    return config["configurable"]["trace"]


# --------------------------------------------------------------------------- nodes


def begin(state: QState, config) -> dict[str, Any]:
    trace = _trace(config)
    trace.check_cancelled()
    what = {
        "original": "the original wording",
        "fix": f"rewrite {state.get('attempt', 0)}",
        "teacher_edit": "the teacher's edit",
    }.get(state.get("origin", "original"), "the wording")
    trace.emit("pipeline", "start", f"{state['q'].label}: auditing {what}.", {"text": state["text"]})
    return {"started": time.monotonic()}


def coverage(state: QState, config) -> dict[str, Any]:
    topic, concepts = run_coverage(_ctx(config), state["q"], state["text"], _trace(config))
    return {"topic": topic, "concepts": concepts}


def answer(state: QState, config) -> dict[str, Any]:
    return {"answer": run_answer(_ctx(config), state["q"], state["text"], _trace(config))}


def bloom(state: QState, config) -> dict[str, Any]:
    return {"bloom": run_bloom(_ctx(config), state["q"], state["text"], _trace(config))}


def verify(state: QState, config) -> dict[str, Any]:
    concepts, ans = run_verifier(_ctx(config), state["concepts"], state["answer"], _trace(config))
    return {"concepts": concepts, "answer": ans}


def judge(state: QState, config) -> dict[str, Any]:
    ctx, trace, q = _ctx(config), _trace(config), state["q"]
    concepts = apply_attestations(ctx, state["concepts"])
    concepts = [resolve_concept(f, ctx.assessment_week) for f in concepts]
    concepts = add_graph_prerequisites(ctx, concepts)
    origin = state.get("origin", "original")
    fix_info = state.get("pending_fix") if origin == "fix" else None
    checks, verdict = build_checks(
        ctx, concepts, state["answer"], state["bloom"], fix_info,
        original=q.text if origin != "original" else None, text=state["text"], context=q.context,
    )  # fmt: skip
    result = QuestionAuditResult(
        question_id=q.id,
        label=q.label,
        text=state["text"],
        context=q.context,
        attempt=state.get("attempt", 0),
        origin=origin,  # type: ignore[arg-type]
        verdict=verdict,  # type: ignore[arg-type]
        checks=checks,
        topic=state.get("topic", ""),
        concepts=concepts,
        answer=state["answer"],
        bloom=state["bloom"],
        fix=state.get("pending_fix") if origin == "fix" else None,
        seconds=time.monotonic() - state.get("started", time.monotonic()),
    )
    failing = [c.title for c in checks if c.status == "fail"]
    flagged = [c.title for c in checks if c.status == "warn"]
    if verdict == "pass":
        msg = f"{q.label}: all checks passed."
    elif verdict == "flag":
        msg = f"{q.label}: passed with notes for the teacher ({', '.join(flagged)})."
    else:
        msg = f"{q.label}: flagged ({', '.join(failing)})."
    trace.emit("pipeline", "result", msg, {"verdict": verdict, "attempt": result.attempt, "origin": origin})
    return {"result": result, "history": [result]}


def after_judge(state: QState, config) -> str:
    ctx = _ctx(config)
    r = state["result"]
    if r.verdict == "fail" and state.get("allow_fix", True) and state.get("attempt", 0) < ctx.max_fix_attempts:
        return "fix"
    return END


def fix(state: QState, config) -> dict[str, Any]:
    ctx, trace, q = _ctx(config), _trace(config), state["q"]
    failed = state["result"]
    attempt = state.get("attempt", 0) + 1
    new_earlier: list[dict[str, str]] = []
    if failed.origin == "fix":
        new_earlier.append({"text": failed.text, "why": "; ".join(c.summary for c in failed.failing())})
    info, text = run_fix(
        ctx,
        q,
        failed,
        bloom_target(ctx, failed.bloom),
        earlier=state.get("earlier", []) + new_earlier,
        attempt=attempt,
        trace=trace,
    )
    if not text:
        return {"fix_failed": info, "earlier": new_earlier}
    return {"text": text, "attempt": attempt, "origin": "fix", "pending_fix": info, "earlier": new_earlier}


def after_fix(state: QState, config) -> str:
    return END if state.get("fix_failed") is not None else "begin"


# --------------------------------------------------------------------------- graph


def build_question_graph():
    g = StateGraph(QState)
    g.add_node("begin", begin)
    g.add_node("coverage", coverage)
    g.add_node("answer", answer)
    g.add_node("bloom", bloom)
    g.add_node("verify", verify)
    g.add_node("judge", judge)
    g.add_node("fix", fix)

    g.add_edge(START, "begin")
    g.add_edge("begin", "coverage")
    g.add_edge("begin", "answer")
    g.add_edge("begin", "bloom")
    g.add_edge(["coverage", "answer"], "verify")
    g.add_edge(["verify", "bloom"], "judge")
    g.add_conditional_edges("judge", after_judge, {"fix": "fix", END: END})
    g.add_conditional_edges("fix", after_fix, {"begin": "begin", END: END})
    return g.compile()


_GRAPH = None


def question_graph():
    global _GRAPH
    if _GRAPH is None:
        _GRAPH = build_question_graph()
    return _GRAPH


def audit_question(
    ctx: AuditContext,
    q: QuestionInput,
    trace: Trace,
    *,
    text: str | None = None,
    origin: str = "original",
    allow_fix: bool = True,
) -> QuestionOutcome:
    """Run one question through the graph. Never raises except on cancellation."""
    qtrace = trace.for_question(q.id)
    state: QState = {
        "q": q,
        "text": (text if text is not None else q.text).strip(),
        "attempt": 0,
        "origin": origin,
        "allow_fix": allow_fix,
        "history": [],
        "earlier": [],
    }
    try:
        out = question_graph().invoke(
            state,
            config={
                "configurable": {"ctx": ctx, "trace": qtrace},
                "recursion_limit": 12 * (ctx.max_fix_attempts + 2),
                "max_concurrency": 3,
            },
        )
    except RunCancelled:
        raise
    except Exception as e:
        cause = e
        # LangGraph may wrap node errors; surface the original message.
        while getattr(cause, "__cause__", None) is not None and not str(cause):
            cause = cause.__cause__  # type: ignore[assignment]
        if isinstance(cause, RunCancelled) or isinstance(e.__cause__, RunCancelled):
            raise RunCancelled() from e
        qtrace.emit("pipeline", "error", f"{q.label}: the audit could not be completed. {cause}")
        return QuestionOutcome(question_id=q.id, error=str(cause) or type(cause).__name__)

    history: list[QuestionAuditResult] = list(out.get("history", []))
    fix_failed = out.get("fix_failed")
    final = history[-1] if history else None
    if final is not None and final.verdict == "fail":
        if fix_failed is not None:
            final.notes.append(f"The Fix agent found no faithful rewrite: {fix_failed.reason}")
        elif allow_fix and final.attempt >= ctx.max_fix_attempts and ctx.max_fix_attempts > 0:
            final.notes.append(
                f"{ctx.max_fix_attempts} rewrite(s) were tried and none passed re-audit. This question needs the teacher."
            )
            qtrace.emit(
                "pipeline", "warn",
                f"{q.label}: {ctx.max_fix_attempts} rewrite(s) failed re-audit. Left for the teacher.",
            )  # fmt: skip
    return QuestionOutcome(question_id=q.id, history=history, fix_failed=fix_failed)
