"""Agent 06, Fix: rewrite a failing question so it rests on what was delivered.

The rewrite is a proposal. It goes back through the same Coverage, Answer,
Verifier and Bloom agents as any other wording, and only then to the teacher.
"""

from __future__ import annotations

import re

from ..llm import SubmitSpec, Trace
from ..paper.checks import text_problems
from .common import (
    DATA_NOTICE,
    AuditContext,
    citation_problems,
    clean_question_text,
    dedupe_citations,
    format_passages,
    lecture_tools,
    question_block,
    verify_citation,
)
from .coverage import QuestionInput
from .schemas import FixInfo, FixSubmission, QuestionAuditResult

AGENT = "fix"

SYSTEM = f"""You are the Fix agent in Lectrace. An exam question failed an audit against the lectures that were actually delivered. Rewrite it so that it passes, changing as little as possible.

You receive the question, the checks it failed, and what the lectures do and do not contain. Independent agents will audit your rewrite again, so it has to hold up on its own.

A good rewrite
- Can be answered completely from lectures delivered up to the assessment week. Search to confirm what was taught, and build the question on that. Make several searches in the same turn when you need several: every turn is a separate model call, and turns are limited.
- Does not depend on any concept listed as having no lecture evidence, or as first taught after the assessment.
- Keeps the same topic area where the lectures allow it, the same learning outcome, the target Bloom level, and a workload that fits the marks.
- Reads like the teacher's own question: same register, self-contained, one clear task. No hints, no answers, no references to slides or lectures.
- rewritten_question holds the question wording only: no label, no marks, no tags or markup.
- Where the audit flagged the Bloom level or CLO, adjusts what the question demands so it meets the target.

If the topic was never taught before the assessment and no faithful rewrite exists, set can_fix to false and say why in reason_if_not. Do not swap in an unrelated question just to pass.

Cite the passages your rewrite relies on: the reference exactly as shown in square brackets and a quote of 5 to 30 consecutive words copied exactly from that passage.
{DATA_NOTICE}
When you are done, call submit_fix."""


def _norm(s: str) -> str:
    return re.sub(r"\W+", " ", s.lower()).strip()


def _evidence_summary(result: QuestionAuditResult, week: int) -> str:
    lines = []
    for f in result.concepts:
        where = "; ".join(sorted({c.label for c in f.citations if c.status in ("verified", "out_of_window") and c.label})[:3])
        if f.status == "evidence_found":
            lines.append(f"- {f.name} ({f.role}): taught, first evidence Week {f.first_week}. {where}")
        elif f.status == "attested":
            lines.append(f"- {f.name} ({f.role}): covered verbally in Week {f.first_week} per the teacher.")
        elif f.status == "assumed_prior":
            lines.append(f"- {f.name} ({f.role}): assumed prior knowledge.")
        elif f.status == "taught_later":
            lines.append(f"- {f.name} ({f.role}): first taught in Week {f.first_week}, AFTER the assessment. Do not rely on it.")
        elif f.status == "mentioned_only":
            lines.append(f"- {f.name} ({f.role}): only mentioned in passing, never explained. Do not rely on it.")
        else:
            lines.append(f"- {f.name} ({f.role}): NO lecture evidence. Do not rely on it.")
    return "\n".join(lines) or "(none identified)"


def run_fix(
    ctx: AuditContext,
    q: QuestionInput,
    failed: QuestionAuditResult,
    bloom_target: str,
    earlier: list[dict[str, str]],
    attempt: int,
    trace: Trace,
) -> tuple[FixInfo, str]:
    """Returns (FixInfo, rewritten text). The text is '' when no faithful rewrite exists.

    `earlier` lists previous rewrites of this question and why each failed re-audit.
    """
    failing = failed.failing()
    trace.emit(
        AGENT,
        "start",
        f"Rewrite attempt {attempt} of {ctx.max_fix_attempts}: " + ", ".join(c.title.lower() for c in failing) + " failed.",
    )

    failed_block = "\n".join(
        f"- {c.title}: {c.summary}" + "".join(f"\n    · {it}" for it in c.items[:5]) for c in failing
    )
    # The CLO printed on the paper is the teacher's; keep it when it is a course CLO.
    codes = {c["code"] for c in ctx.clos}
    declared = failed.bloom.declared_clo
    clo = declared if declared and (declared in codes or not codes) else (failed.bloom.clo_code or declared)
    clo_desc = next((c["description"] for c in ctx.clos if c["code"] == clo), "")
    target = [f"Bloom level to aim for: {bloom_target}"]
    if clo:
        target.append(f"Learning outcome to keep: {clo}" + (f" ({clo_desc})" if clo_desc else ""))
    if q.marks:
        target.append(f"Marks: {q.marks:g}")

    earlier_block = ""
    if earlier:
        earlier_block = "\n\nEarlier rewrites that failed re-audit (do not repeat them):\n" + "\n".join(
            f"- “{e['text']}”\n    failed because: {e['why']}" for e in earlier
        )

    missing = "; ".join(failed.answer.missing) or "(nothing listed)"
    seed_query = " ".join([q.context, failed.topic or failed.text] + [f.name for f in failed.concepts if f.status == "evidence_found"])
    seed = ctx.index.search(ctx.course_id, seed_query.strip(), k=6, max_week=ctx.assessment_week)

    prompt = f"""{ctx.header()}

The question as it stands:
{question_block(q.label, failed.text, q.context, q.marks)}

Checks it failed:
{failed_block}

What the audit found about the concepts it needs:
{_evidence_summary(failed, ctx.assessment_week)}

Knowledge the lecture-only answer was missing: {missing}

Targets for the rewrite:
{chr(10).join("- " + t for t in target)}{earlier_block}

Passages delivered up to Week {ctx.assessment_week} on this topic (search further yourself):
{format_passages(seed, ctx.assessment_week)}"""

    original = _norm(failed.text)
    tried = {_norm(e["text"]) for e in earlier}

    def validate(sub: FixSubmission) -> list[str]:
        if not sub.can_fix:
            return [] if sub.reason_if_not.strip() else ["can_fix is false but reason_if_not is empty. Say why no faithful rewrite exists."]
        text = clean_question_text(sub.rewritten_question, q.label)
        problems: list[str] = []
        if len(text) < 15:
            problems.append("rewritten_question is empty or too short.")
        elif _norm(text) == original:
            problems.append("rewritten_question is the same as the failing question. Change what made it fail.")
        elif _norm(text) in tried:
            problems.append("This rewrite was already tried and failed re-audit. Write a different one.")
        elif len(text) > max(900, 4 * len(failed.text)):
            problems.append("rewritten_question is much longer than the original. Keep it to one clear task.")
        if len(text) >= 15:
            problems += [f"rewritten_question: {p}" for p in text_problems(text, q.context)]
        if not sub.citations:
            problems.append("Cite at least one lecture passage the rewrite relies on.")
        problems += citation_problems(ctx, sub.citations, "fix")
        return problems[:6]

    sub: FixSubmission = ctx.llm.tool_loop(
        agent=AGENT,
        system=SYSTEM,
        prompt=prompt,
        tools=lecture_tools(ctx, max_week=ctx.assessment_week),
        submit=SubmitSpec(
            name="submit_fix",
            description="Hand in the rewritten question, or report that no faithful rewrite exists.",
            schema=FixSubmission,
            validate=validate,
        ),
        trace=trace,
        max_rounds=ctx.max_tool_rounds,
    )

    addressed = [c.key for c in failing]
    if not sub.can_fix or not sub.rewritten_question.strip():
        reason = sub.reason_if_not.strip() or "The Fix agent could not produce a rewrite."
        trace.emit(AGENT, "result", f"No faithful rewrite: {reason}")
        return (
            FixInfo(attempt=attempt, can_fix=False, reason=reason, addressed=addressed,
                    target_bloom=bloom_target, target_clo=clo),
            "",
        )  # fmt: skip

    cits = dedupe_citations([verify_citation(ctx, c, max_week=ctx.assessment_week) for c in sub.citations])
    text = clean_question_text(sub.rewritten_question, q.label)
    trace.emit(AGENT, "result", f"Proposed rewrite: “{text}”", {"change": sub.change_summary})
    return (
        FixInfo(
            attempt=attempt,
            can_fix=True,
            change_summary=sub.change_summary.strip(),
            citations=cits,
            addressed=addressed,
            target_bloom=bloom_target,
            target_clo=clo,
        ),
        text,
    )
