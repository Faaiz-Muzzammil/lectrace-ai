"""Agent 03, Answer: can the question be answered from the delivered lectures alone?"""

from __future__ import annotations

from ..llm import SubmitSpec, Trace
from .common import (
    DATA_NOTICE,
    AuditContext,
    citation_problems,
    dedupe_citations,
    format_passages,
    lecture_tools,
    question_block,
    verify_citation,
)
from .coverage import QuestionInput
from .schemas import AnswerFinding, AnswerStep, AnswerSubmission

AGENT = "answer"

SYSTEM = f"""You are the Answer agent in Lectrace. You play a student who attended every lecture up to the assessment and knows nothing else about the subject.

Answer the exam question using only the lecture passages your tools return. Write the answer as a short list of steps. Each step is one claim the answer depends on, with a citation to the passage that states it.

Rules
- Use only what the passages say. If a step needs knowledge the passages do not contain, do not supply it from your own knowledge of the subject. List it under "missing" in a few words instead.
- Every step needs at least one citation: the passage reference exactly as shown in square brackets, and a quote of 5 to 30 consecutive words copied exactly from that passage.
- A step may combine cited facts with plain reasoning (arithmetic, substitution, tracing an algorithm the passages define). Cite the passages it combines.
- Start from the passages given. Search only for facts they lack, trying different wording. If they already support every step, submit at once. You can only see lectures delivered up to the assessment week. Make several searches in the same turn when you need several facts: every turn is a separate model call, and turns are limited.
- Passages marked "Teacher attestation" record that a topic was covered verbally. You may cite one for the fact that the topic was covered; it has no content to quote, so use the topic name as the quote.
- answerable: "fully" if the passages support a complete answer worth full marks, "partially" if they support only some of it, "no" if they do not let a student answer.
- Use 2 to 6 steps. For a question you cannot answer at all, return no steps.
- {DATA_NOTICE}
When you are done, call submit_answer."""


def run_answer(ctx: AuditContext, q: QuestionInput, text: str, trace: Trace) -> AnswerFinding:
    """Returns the lecture-only answer with citations checked in code (not yet by the Verifier)."""
    trace.emit(AGENT, "start", f"Answering from lectures delivered up to Week {ctx.assessment_week} only.")
    seed = ctx.index.search(ctx.course_id, f"{q.context} {text}".strip(), k=8, max_week=ctx.assessment_week)

    prompt = f"""{ctx.header()}

{question_block(q.label, text, q.context, q.marks)}

Passages from a first search on the question text (search only for what they do not cover):
{format_passages(seed, ctx.assessment_week)}"""

    def validate(sub: AnswerSubmission) -> list[str]:
        problems: list[str] = []
        if sub.answerable != "no" and not sub.steps:
            problems.append("answerable is not 'no' but there are no steps. Add the steps or set answerable to 'no'.")
        for i, s in enumerate(sub.steps, start=1):
            if not s.citations:
                problems.append(f"step {i} has no citation. Cite a passage, or move the knowledge to 'missing'.")
            problems += citation_problems(ctx, s.citations, f"step {i}")
        return problems[:8]

    sub: AnswerSubmission = ctx.llm.tool_loop(
        agent=AGENT,
        system=SYSTEM,
        prompt=prompt,
        tools=lecture_tools(ctx, max_week=ctx.assessment_week, with_graph=False),
        submit=SubmitSpec(
            name="submit_answer",
            description="Hand in the lecture-only answer: the steps with citations, and anything missing.",
            schema=AnswerSubmission,
            validate=validate,
        ),
        trace=trace,
        max_rounds=ctx.max_tool_rounds,
    )

    steps = [
        AnswerStep(
            claim=s.claim.strip(),
            citations=dedupe_citations([verify_citation(ctx, c, max_week=ctx.assessment_week) for c in s.citations]),
        )
        for s in sub.steps
        if s.claim.strip()
    ]
    missing = [m.strip() for m in sub.missing if m.strip()][:6]
    trace.emit(
        AGENT,
        "result",
        f"Lecture-only answer: {sub.answerable} answerable, {len(steps)} step(s)"
        + (f", missing: {'; '.join(missing)}" if missing else "."),
    )
    return AnswerFinding(answerable=sub.answerable, steps=steps, missing=missing)
