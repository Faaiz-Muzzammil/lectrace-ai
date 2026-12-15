"""The comparison system: one plain prompt, no agents, no retrieval, no verification.

It gets the same model, the same lectures, the same course outcomes and the same
paper as Lectrace, in a single call, and is asked for the same judgement:
flag or not, Bloom level, CLO, and the slides that support it. Whatever it claims
is taken at face value, which is the point of the comparison. Its citations are
checked afterwards, by the same code that checks Lectrace's, only to measure them.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from ..agents.common import QUOTE_MATCH_MIN, quote_score
from ..agents.coverage import QuestionInput
from ..knowledge.store import Passage
from ..llm import LLMClient, Trace

BASELINE_CHAR_BUDGET = 180_000

SYSTEM = """You review an exam paper against the lecture material of a course.

For each question decide whether it should be flagged. Flag a question if answering it needs something the lectures do not teach, or that is only taught after the assessment week, or a prerequisite that the lectures never cover and that is not assumed prior knowledge, or if its Bloom level or topic does not fit the course learning outcome (CLO) or Bloom level printed beside it. Also give the question's level on the revised Bloom's taxonomy and the course learning outcome (CLO) it assesses.

Support each judgement with up to three citations. A citation is the reference shown in square brackets before a lecture passage, e.g. L7-S3, and a short quote of 5 to 30 words copied exactly from that passage.

Return one entry per question, using the question labels exactly as given."""


class BaselineCitation(BaseModel):
    ref: str = Field(description="The passage reference in square brackets, e.g. L7-S3")
    quote: str = Field(description="5 to 30 words copied exactly from that passage")


class BaselineItem(BaseModel):
    label: str
    flag: bool
    reason: str = Field(default="", description="One sentence; empty if not flagged")
    citations: list[BaselineCitation] = Field(default_factory=list, description="Up to three")
    bloom_level: Literal["Remember", "Understand", "Apply", "Analyze", "Evaluate", "Create"]
    clo: str = Field(default="", description="The CLO code it assesses, e.g. CLO-2, or empty if none fits")


class BaselineOutput(BaseModel):
    items: list[BaselineItem]


def run_baseline(
    llm: LLMClient,
    *,
    course: str,
    assessment_week: int,
    passages: list[Passage],
    questions: list[QuestionInput],
    trace: Trace,
    clos: list[dict[str, str]] | None = None,
    assumed_prior: str = "",
) -> tuple[dict[str, BaselineItem], bool]:
    """Returns ({label: item}, truncated). `truncated` says the lectures did not all fit in the prompt."""
    blocks, used, truncated = [], 0, False
    for p in sorted(passages, key=lambda x: (x.week, x.lecture_no, x.chunk_id)):
        block = f"[{p.ref}] {p.label} · Week {p.week}\n{p.text}"
        if used + len(block) > BASELINE_CHAR_BUDGET:
            truncated = True
            break
        blocks.append(block)
        used += len(block)

    def printed(q: QuestionInput) -> str:
        """The CLO and Bloom tag printed on the paper, which Lectrace's agents are judged against too."""
        tags = [t for t in (q.declared_clo, q.declared_bloom) if t]
        return f" [printed on the paper: {', '.join(tags)}]" if tags else ""

    qtext = "\n".join(
        f"{q.label}: " + (f"(Shared introduction: {q.context}) " if q.context else "") + q.text + printed(q) for q in questions
    )
    outcomes = "\n".join(f"- {c['code']} ({c.get('bloom_level', '')}): {c['description']}" for c in clos or [])
    prompt = (
        f"Course: {course}\nThe assessment is held in teaching week {assessment_week}.\n\n"
        + (f"ASSUMED PRIOR KNOWLEDGE\n{assumed_prior.strip()}\n\n" if assumed_prior.strip() else "")
        + (f"COURSE LEARNING OUTCOMES\n{outcomes}\n\n" if outcomes else "")
        + "LECTURE MATERIAL\n" + "\n\n".join(blocks) + f"\n\nEXAM QUESTIONS\n{qtext}"
    )
    wanted = {q.label for q in questions}

    def validate(out: BaselineOutput) -> list[str]:
        missing = sorted(wanted - {i.label.strip() for i in out.items})
        return [f"No entry for: {', '.join(missing)}."] if missing else []

    out: BaselineOutput = llm.structured(
        agent="baseline", system=SYSTEM, prompt=prompt, schema=BaselineOutput, trace=trace, validate=validate
    )
    return {i.label.strip(): i for i in out.items if i.label.strip() in wanted}, truncated


def check_citations(items: dict[str, BaselineItem], passages: list[Passage]) -> dict[str, int]:
    """Count the baseline's citations whose reference exists and whose quote is in that passage.

    The same rule as Lectrace's own citation check (`verify_citation`), without the Verifier agent.
    """
    by_ref = {p.ref.lower(): p for p in passages}
    offered = valid = 0
    for item in items.values():
        for c in item.citations[:3]:
            offered += 1
            p = by_ref.get(c.ref.strip().strip("[]").lower())
            valid += int(p is not None and quote_score(c.quote, f"{p.title}\n{p.text}") >= QUOTE_MATCH_MIN)
    return {"offered": offered, "valid": valid}
