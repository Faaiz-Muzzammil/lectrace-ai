"""Agent 02, Coverage: what must a student know to answer, and where was it taught?"""

from __future__ import annotations

from dataclasses import dataclass

from ..knowledge.graph import norm_key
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
from .schemas import ConceptFinding, CoverageSubmission

AGENT = "coverage"


@dataclass
class QuestionInput:
    id: int
    label: str
    text: str
    context: str = ""
    marks: float | None = None
    declared_clo: str = ""
    declared_bloom: str = ""


SYSTEM = f"""You are the Coverage agent in Lectrace, a system that checks an exam question against the lectures that were actually delivered in a course.

Your job: work out what a student must know to answer the question, then find where the delivered lectures taught each of those things.

How to work
1. Read the question and list the concepts it requires.
   - "core": what the question is directly about.
   - "prerequisite": knowledge a student needs beforehand to produce the expected answer at the depth the question asks for, and which this course would have to teach. Do not list school-level basics or anything covered by the course's assumed prior knowledge.
   Keep the list short and specific: usually 1 to 3 core concepts and 0 to 3 prerequisites. Name each concept at the granularity a lecture slide would ("Recurrence relations", not "Mathematics").
2. Check the passages below first: a concept they already teach needs no further search. Search the lectures for each remaining concept. Try at least two different wordings before concluding something is absent, and use lookup_concept to check the course concept graph. Make all the lookups you need in the same turn (for example, one search and one lookup_concept per concept): every turn is a separate model call, and turns are limited.
3. Give each concept a status.
   - evidence_found: a passage teaches or explains it. Cite the passage.
   - mentioned_only: it is named in passing (for example "we will cover heaps next week") but never explained. Cite the mention.
   - no_evidence: your searches found nothing that teaches it.
   - assumed_prior: it falls under the course's stated assumed prior knowledge.

Rules
- Evidence means lecture passages returned by your tools. Your own knowledge of the subject is never evidence that something was taught.
- Each citation needs the passage reference exactly as shown in square brackets and a quote of 5 to 30 consecutive words copied exactly from that passage.
- Passages are labelled with their teaching week. If a concept is only taught after the assessment, still cite that passage; the system works out timing itself.
- "no_evidence" describes the uploaded material, not what happened in class. Report it plainly when that is what you find.
- {DATA_NOTICE}
When you are done, call submit_coverage."""


def run_coverage(ctx: AuditContext, q: QuestionInput, text: str, trace: Trace) -> tuple[str, list[ConceptFinding]]:
    """Returns the topic and preliminary concept findings (citations checked in code, not yet by the Verifier)."""
    trace.emit(AGENT, "start", "Working out what the question requires and searching the lectures.")
    seed = ctx.index.search(ctx.course_id, f"{q.context} {text}".strip(), k=8)

    prompt = f"""{ctx.header()}

Assumed prior knowledge for this course:
{ctx.prior_block()}

{question_block(q.label, text, q.context, q.marks)}

Passages from a first search on the question text (search only for what they do not cover):
{format_passages(seed, ctx.assessment_week)}"""

    def validate(sub: CoverageSubmission) -> list[str]:
        problems: list[str] = []
        if not any(c.role == "core" for c in sub.concepts):
            problems.append("List at least one concept with role 'core'.")
        for c in sub.concepts:
            if c.status in ("evidence_found", "mentioned_only") and not c.citations:
                problems.append(f"'{c.name}' is marked {c.status} but has no citation. Cite a passage or change the status.")
            problems += citation_problems(ctx, c.citations, f"concept '{c.name}'")
        return problems[:8]

    sub: CoverageSubmission = ctx.llm.tool_loop(
        agent=AGENT,
        system=SYSTEM,
        prompt=prompt,
        tools=lecture_tools(ctx, max_week=None),
        submit=SubmitSpec(
            name="submit_coverage",
            description="Hand in the list of required concepts with their status and citations.",
            schema=CoverageSubmission,
            validate=validate,
        ),
        trace=trace,
        max_rounds=ctx.max_tool_rounds,
    )

    findings: list[ConceptFinding] = []
    seen: set[str] = set()
    for c in sub.concepts:
        key = norm_key(c.name)
        if not key or key in seen:
            continue
        seen.add(key)
        cits = dedupe_citations([verify_citation(ctx, x, max_week=ctx.assessment_week) for x in c.citations])
        node = ctx.graph.match(c.name) if ctx.graph else None
        findings.append(
            ConceptFinding(
                name=c.name.strip(),
                role=c.role,
                why_needed=c.why_needed.strip(),
                claimed_status=c.status,
                status="no_evidence",  # resolved by the judge once the Verifier has ruled
                citations=cits,
                graph_node=node["id"] if node else None,
            )
        )

    dropped = sum(1 for f in findings for c in f.citations if c.status in ("unknown_ref", "quote_mismatch"))
    trace.emit(
        AGENT,
        "result",
        f"Identified {len(findings)} required concept(s): " + ", ".join(f.name for f in findings),
        {"dropped_citations": dropped} if dropped else None,
    )
    return sub.topic.strip(), findings
