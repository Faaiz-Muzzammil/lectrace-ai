"""Agent 05, Bloom + OBE: Bloom level, CLO match, and how sure we are.

Published comparisons put even strong models at only moderate agreement with
expert raters on Bloom level, so this agent never returns a bare label. It
reports a confidence, a runner-up level, and an independent verb-lexicon
reading. When those disagree, the result is marked for the teacher to confirm
instead of being treated as a finding.
"""

from __future__ import annotations

import re

from ..llm import Trace
from .common import DATA_NOTICE, AuditContext, format_passages, question_block
from .coverage import QuestionInput
from .schemas import BLOOM_RANK, BloomFinding, BloomSubmission, normalize_bloom, normalize_clo

AGENT = "bloom"
LOW_CONFIDENCE = 0.6
LEXICON_DOUBT = 0.8

# Verb cues, lowest level first. Only a tiebreaker and a sanity check: the
# model classifies by the thinking demanded, not by the verb.
LEXICON: list[tuple[str, list[str]]] = [
    ("Remember", ["define", "list", "state", "name", "identify", "recall", "label", "enumerate", "what is", "what are", "write down", "mention"]),
    ("Understand", ["explain", "describe", "summarize", "summarise", "discuss", "illustrate", "interpret", "classify", "outline", "paraphrase", "give an example", "give examples"]),
    ("Apply", ["apply", "compute", "calculate", "solve", "trace", "implement", "demonstrate", "execute", "perform", "determine", "convert", "simulate", "show", "dry run", "insert", "sort", "use the", "write a function", "write a program", "write code", "draw"]),
    ("Analyze", ["analyze", "analyse", "compare", "contrast", "derive", "differentiate", "distinguish", "examine", "prove", "deduce", "break down", "why does", "why is"]),
    ("Evaluate", ["evaluate", "justify", "critique", "criticise", "criticize", "assess", "argue", "defend", "judge", "recommend", "which is better", "which would you choose"]),
    ("Create", ["design", "develop", "propose", "devise", "formulate", "create", "invent", "compose", "construct an algorithm"]),
]  # fmt: skip


def lexicon_level(text: str) -> tuple[str, str]:
    """Level suggested by cue verbs alone: the most demanding cue found. ('', '') if none.

    A question often chains verbs ("trace ... and state the result"); its level
    is set by the hardest thing it asks, so the highest cue wins and the
    earliest one breaks ties.
    """
    low = text.lower()
    best: tuple[int, int, str, str] | None = None  # (rank, -position, level, verb)
    for rank, (level, verbs) in enumerate(LEXICON):
        for v in verbs:
            m = re.search(rf"\b{re.escape(v)}\b", low)
            if m and (best is None or (rank, -m.start()) > (best[0], best[1])):
                best = (rank, -m.start(), level, v)
    return (best[2], best[3]) if best else ("", "")


SYSTEM = f"""You are the Bloom and OBE agent in Lectrace. You classify an exam question on the revised Bloom's taxonomy (cognitive domain) and map it to the course learning outcome (CLO) it assesses.

Bloom levels, lowest to highest
- Remember: recall facts, definitions, lists.
- Understand: explain an idea in one's own words, interpret, summarise, give examples.
- Apply: carry out a known procedure on a new instance (compute, trace, solve, implement).
- Analyze: break something down, find causes or relationships, reason about why (derive, compare, justify a complexity).
- Evaluate: judge against criteria and defend a choice.
- Create: produce something new (design an algorithm, propose a structure).

Rules
- Classify by the thinking the question actually demands, not by its opening verb. "Explain why quicksort is quadratic in the worst case" demands analysis. "Analyze quicksort" followed by a request to restate its definition is Remember.
- Use the lecture passages: if they show the exact answer was presented in class, reproducing it is Remember or Understand even when the verb is higher.
- confidence is your probability from 0 to 1 that an experienced instructor would assign the same level. Adjacent levels are often ambiguous; say so through the number. Name a runner_up when another level is plausible, otherwise "None".
- CLO mapping: choose the single CLO the question best assesses, by what the CLO says, not by its number. clo_fit is "strong", "partial" or "none". If no CLO fits, return clo_code "" and clo_fit "none". Use only CLO codes from the list given.
- {DATA_NOTICE}"""


def run_bloom(ctx: AuditContext, q: QuestionInput, text: str, trace: Trace) -> BloomFinding:
    trace.emit(AGENT, "start", "Classifying Bloom level and matching the course outcomes.")
    seed = ctx.index.search(ctx.course_id, f"{q.context} {text}".strip(), k=3, max_week=ctx.assessment_week)
    codes = {c["code"] for c in ctx.clos}

    if ctx.clos:
        clo_block = "\n".join(
            f"- {c['code']} (written at Bloom level: {c['bloom_level'] or 'not stated'}): {c['description']}"
            for c in ctx.clos
        )
    else:
        clo_block = "(No CLOs are defined for this course. Return clo_code \"\" and clo_fit \"none\".)"

    declared = []
    if q.declared_clo:
        declared.append(f"CLO printed on the paper: {q.declared_clo}")
    if q.declared_bloom:
        declared.append(f"Bloom level printed on the paper: {q.declared_bloom}")

    prompt = f"""{ctx.header()}

Course learning outcomes:
{clo_block}

{question_block(q.label, text, q.context, q.marks)}
{chr(10).join(declared)}

What the lectures presented on this topic (for judging whether the answer was shown in class):
{format_passages(seed, ctx.assessment_week)}"""

    def validate(sub: BloomSubmission) -> list[str]:
        code = normalize_clo(sub.clo_code)
        if code and code not in codes:
            return [f"clo_code '{sub.clo_code}' is not one of: {', '.join(sorted(codes)) or '(none)'}. Use a listed code or \"\"."]
        if sub.clo_fit != "none" and not code and codes:
            return ["clo_fit is not 'none' but clo_code is empty. Give the code or set clo_fit to 'none'."]
        return []

    sub: BloomSubmission = ctx.llm.structured(
        agent=AGENT, system=SYSTEM, prompt=prompt, schema=BloomSubmission, trace=trace, validate=validate
    )

    code = normalize_clo(sub.clo_code)
    if code not in codes:
        code = ""
    fit = sub.clo_fit if code else "none"
    clo_level = next((normalize_bloom(c["bloom_level"]) for c in ctx.clos if c["code"] == code), "")
    lex_level, lex_verb = lexicon_level(text)
    runner = "" if sub.runner_up == "None" else sub.runner_up

    confidence = round(float(sub.confidence), 2)
    far_from_lexicon = bool(lex_level) and abs(BLOOM_RANK[lex_level] - BLOOM_RANK[sub.bloom_level]) >= 2
    # The verb reading is crude, so on its own it only matters when the model is not sure either.
    needs_confirmation = confidence < LOW_CONFIDENCE or (far_from_lexicon and confidence < LEXICON_DOUBT)

    finding = BloomFinding(
        level=sub.bloom_level,
        rationale=sub.bloom_rationale.strip(),
        confidence=confidence,
        runner_up=runner,
        lexicon_level=lex_level,
        lexicon_verb=lex_verb,
        clo_code=code,
        clo_fit=fit,
        clo_rationale=sub.clo_rationale.strip(),
        clo_level=clo_level,
        declared_clo=normalize_clo(q.declared_clo),
        declared_bloom=normalize_bloom(q.declared_bloom),
        needs_confirmation=needs_confirmation,
    )
    trace.emit(
        AGENT,
        "result",
        f"Bloom: {finding.level} (confidence {finding.confidence:.2f})"
        + (f", CLO: {finding.clo_code} ({finding.clo_fit} fit)" if finding.clo_code else ", no CLO match")
        + (". Marked for teacher confirmation." if needs_confirmation else "."),
    )
    return finding
