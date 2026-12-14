"""Turns agent findings into checks and a verdict. Plain code, no model.

Agents gather and assess evidence; this module decides. Keeping the decision
rules here makes verdicts reproducible and lets the wording stay careful: the
system reports what the uploaded material does and does not show, and never
claims a topic "was not taught".
"""

from __future__ import annotations

from ..agents.common import AuditContext
from ..agents.schemas import (
    BLOOM_LEVELS,
    BLOOM_RANK,
    AnswerFinding,
    BloomFinding,
    Check,
    ConceptFinding,
    FixInfo,
    VerifiedCitation,
)
from rapidfuzz import fuzz

import logging
import math

from ..knowledge.graph import norm_key
from ..paper.checks import text_problems, word_overlap

log = logging.getLogger("lectrace")

GRAPH_EDGE_MIN_CONFIDENCE = 0.75
ATTESTATION_MATCH = 90
GROUNDING_FAIL_BELOW = 0.6
BLOOM_FAIL_CONFIDENCE = 0.7
# A rewrite has moved off the question's topic when it is both far from it in meaning and shares
# few of its topic words. Calibrated on bge-small: faithful rewrites scored 0.66-0.88, a rewrite that
# swapped ADDIE for a made-up "five-step process" 0.60-0.66 with a third of the words shared.
TOPIC_MIN_SIMILARITY = 0.66
TOPIC_MIN_OVERLAP = 0.35


# --------------------------------------------------------------------------- concepts


def apply_attestations(ctx: AuditContext, concepts: list[ConceptFinding]) -> list[ConceptFinding]:
    """Apply the teacher's attestations in code, whatever the agents did or did not cite.

    When a teacher has put on record that a topic was covered verbally, or is
    assumed from earlier courses, that must take effect on the next audit. It
    cannot depend on a model choosing to search for and cite the attestation.
    """
    if not ctx.attestations:
        return concepts
    for f in concepts:
        key = norm_key(f.name)
        if not key:
            continue
        for a in ctx.attestations:
            akey = norm_key(a["concept"])
            if not akey or (akey != key and fuzz.token_set_ratio(akey, key) < ATTESTATION_MATCH):
                continue
            if a["kind"] == "prior":
                if not any(c.status == "verified" and c.support in ("supported", "unchecked") for c in f.citations):
                    f.claimed_status = "assumed_prior"
                    f.note = (f.note + " " if f.note else "") + "On record as assumed prior knowledge (teacher attestation)."
                continue
            if any(c.ref == a["ref"] for c in f.citations):
                continue
            p = ctx.index.get(ctx.course_id, a["ref"])
            if p is None:
                continue
            f.citations.append(
                VerifiedCitation(
                    ref=p.ref, label=p.label, week=p.week, lecture_no=p.lecture_no, lecture_id=p.lecture_id,
                    source="attested", quote=a["concept"], quote_match=100.0,
                    status="out_of_window" if p.week > ctx.assessment_week else "verified", support="attested",
                    reason="Matched to the teacher's attestation on record.",
                )
            )  # fmt: skip
    return concepts


def resolve_concept(f: ConceptFinding, assessment_week: int) -> ConceptFinding:
    """Settle a concept's status from its citations after both verification layers."""
    teach_ok = ("supported", "unchecked")
    in_window = [c for c in f.citations if c.status == "verified" and c.source != "attested" and c.support in teach_ok]
    attested = [c for c in f.citations if c.status == "verified" and c.source == "attested"]
    later = [
        c
        for c in f.citations
        if c.status == "out_of_window" and (c.support in teach_ok or c.source == "attested")
    ]
    mention = [c for c in f.citations if c.status == "verified" and c.support == "partially_supported"]

    if in_window:
        f.status, f.first_week = "evidence_found", min(c.week for c in in_window)
    elif attested:
        f.status, f.first_week = "attested", min(c.week for c in attested)
    elif f.claimed_status == "assumed_prior":
        f.status, f.first_week = "assumed_prior", None
    elif later:
        f.status, f.first_week = "taught_later", min(c.week for c in later)
    elif mention:
        f.status, f.first_week = "mentioned_only", None
    else:
        f.status, f.first_week = "no_evidence", None

    if any(c.support == "unchecked" for c in in_window) and not any(c.support == "supported" for c in in_window):
        f.note = (f.note + " " if f.note else "") + "The Verifier could not rule on this evidence; treat it as provisional."
    return f


def add_graph_prerequisites(ctx: AuditContext, concepts: list[ConceptFinding]) -> list[ConceptFinding]:
    """Use the time-aware graph to catch prerequisites first taught after the assessment.

    The Coverage agent reasons from the question; the graph knows the course's
    own teaching order. A core concept can be taught in Week 6 while something
    the lectures themselves build it on only appears in Week 8.
    """
    if not ctx.graph:
        return concepts
    present = {norm_key(f.name) for f in concepts} | {f.graph_node for f in concepts if f.graph_node}
    added: list[ConceptFinding] = []
    for f in concepts:
        if f.role != "core" or f.status not in ("evidence_found", "attested") or not f.graph_node:
            continue
        for node, edge, _dist in ctx.graph.prerequisites(f.graph_node, 1):
            strong = edge["basis"] in ("stated", "implied") or edge["confidence"] >= GRAPH_EDGE_MIN_CONFIDENCE
            if not strong or node["id"] in present or norm_key(node["name"]) in present:
                continue
            if node["first_week"] is None or node["first_week"] <= ctx.assessment_week:
                continue
            cits = []
            for ref in node["refs"][:2]:
                p = ctx.index.get(ctx.course_id, ref)
                if p is not None:
                    cits.append(
                        VerifiedCitation(
                            ref=p.ref, label=p.label, week=p.week, lecture_no=p.lecture_no, lecture_id=p.lecture_id,
                            source=p.source, quote=p.text[:180].strip(), quote_match=100.0,
                            status="out_of_window" if p.week > ctx.assessment_week else "verified",
                            support="unchecked",
                        )
                    )  # fmt: skip
            basis = {"stated": "the lectures state", "implied": "the lectures use it to explain", "domain": "subject knowledge says"}[edge["basis"]]
            added.append(
                ConceptFinding(
                    name=node["name"],
                    role="prerequisite",
                    why_needed=f"The course concept graph links it as a prerequisite of {f.name} ({basis} the dependency).",
                    claimed_status="",
                    status="taught_later",
                    citations=cits,
                    first_week=node["first_week"],
                    graph_node=node["id"],
                    origin="concept_graph",
                    note="Added from the concept graph, not from the Coverage agent.",
                )
            )
            present.add(node["id"])
    return concepts + added


# --------------------------------------------------------------------------- wording helpers


def _where(f: ConceptFinding, limit: int = 3) -> str:
    seen: list[str] = []
    for c in f.citations:
        if c.status in ("verified", "out_of_window") and c.support != "not_supported" and c.label and c.label not in seen:
            seen.append(c.label)
    return "; ".join(seen[:limit])


def _concept_line(f: ConceptFinding, assessment_week: int) -> str:
    where = _where(f)
    if f.status == "evidence_found":
        return f"{f.name}: taught in {where} (Week {f.first_week})."
    if f.status == "attested":
        return f"{f.name}: covered in class in Week {f.first_week}, as you noted."
    if f.status == "assumed_prior":
        return f"{f.name}: treated as something students already know."
    if f.status == "taught_later":
        return (
            f"{f.name}: first taught in Week {f.first_week} ({where}), "
            f"after this exam in Week {assessment_week}."
        )
    if f.status == "mentioned_only":
        return f"{f.name}: mentioned in passing ({where}) but never explained."
    return f"{f.name}: not found in your uploaded lectures."


def _names(fs: list[ConceptFinding]) -> str:
    return ", ".join(f.name for f in fs)


# --------------------------------------------------------------------------- the five checks


def _existence_check(key: str, title: str, fs: list[ConceptFinding], week: int, none_msg: str) -> Check:
    if not fs:
        return Check(key=key, title=title, status="pass", summary=none_msg)  # type: ignore[arg-type]
    missing = [f for f in fs if f.status == "no_evidence"]
    thin = [f for f in fs if f.status == "mentioned_only"]
    items = [_concept_line(f, week) for f in fs]
    noun = "background topic" if key == "prerequisites" else "topic"
    if missing:
        return Check(
            key=key, title=title, status="fail", items=items,  # type: ignore[arg-type]
            summary=f"Not found in your lectures ({noun}): {_names(missing)}.",
        )
    if thin:
        return Check(
            key=key, title=title, status="warn", items=items,  # type: ignore[arg-type]
            summary=f"Mentioned in passing but never explained: {_names(thin)}.",
        )
    found = [f for f in fs if f.status in ("evidence_found", "taught_later")]
    where = "; ".join(w for w in (_where(f, 2) for f in found[:2]) if w)
    if key == "coverage":
        summary = f"Taught in {where}." if where else "Every topic it needs is accounted for."
    else:
        summary = f"Also taught: {_names(fs)}." if found else f"Accounted for: {_names(fs)}."
    return Check(key=key, title=title, status="pass", summary=summary, items=items)  # type: ignore[arg-type]


def _same_week_by_date(f: ConceptFinding, ctx: AuditContext | None) -> str:
    """'before' or 'after' when lecture and paper dates settle a same-week case, else ''."""
    if ctx is None or ctx.assessment_date is None or f.first_week is None:
        return ""
    dates = [
        ctx.lecture_dates.get(c.lecture_id)
        for c in f.citations
        if c.week == f.first_week and c.lecture_id is not None and c.status == "verified" and c.support != "not_supported"
    ]
    if not dates or any(d is None for d in dates):
        return ""
    first = min(dates)
    return "before" if first < ctx.assessment_date else "after"


def timing_check(concepts: list[ConceptFinding], week: int, ctx: AuditContext | None = None) -> Check:
    late = [f for f in concepts if f.status == "taught_later"]
    dated = [f for f in concepts if f.status in ("evidence_found", "attested") and f.first_week is not None]
    if late:
        return Check(
            key="timing",
            title="Timing",
            status="fail",
            summary="; ".join(f"{f.name} is first taught in Week {f.first_week}, but the exam is in Week {week}" for f in late) + ".",
            items=[_concept_line(f, week) for f in late],
        )
    if not dated:
        return Check(
            key="timing", title="Timing", status="skipped",
            summary="No lecture with a week was found to compare with the exam week.",
        )
    latest = max(f.first_week for f in dated)  # type: ignore[type-var]
    items = [f"{f.name}: first taught in Week {f.first_week}" for f in dated]
    # Weeks are the finest grain the system has. Evidence from the assessment's
    # own week may have come after the paper was sat, so the teacher confirms.
    same_week = [f for f in dated if f.first_week == week]
    if same_week:
        settled = {f.name: _same_week_by_date(f, ctx) for f in same_week}
        after = [f for f in same_week if settled[f.name] == "after"]
        if after:
            return Check(
                key="timing",
                title="Timing",
                status="fail",
                summary=(
                    f"{_names(after)} was first taught in Week {week}, but on a date after this exam "
                    f"({ctx.assessment_date.isoformat()})."  # type: ignore[union-attr]
                ),
                items=items,
            )
        if all(v == "before" for v in settled.values()):
            return Check(
                key="timing", title="Timing", status="pass", items=items,
                summary=(
                    f"Taught in Week {week}, on a date before this exam ({ctx.assessment_date.isoformat()})."  # type: ignore[union-attr]
                ),
            )
        return Check(
            key="timing",
            title="Timing",
            status="warn",
            summary=(
                f"{_names(same_week)} is first taught in Week {week}, the same week as this exam. "
                "Check that the lecture came before the exam, or add both dates so Lectrace can check."
            ),
            items=items,
        )
    return Check(
        key="timing", title="Timing", status="pass", items=items,
        summary=f"Taught by Week {latest}; the exam is in Week {week}.",
    )


def grounding_check(answer: AnswerFinding, concepts: list[ConceptFinding] | None = None) -> Check:
    check = _grounding_from_answer(answer)
    # What a teacher attests was covered verbally cannot be found in the files,
    # so the lecture-only answer will come up short. That is expected, and is a
    # note for the record rather than a flag, provided nothing else is missing.
    concepts = concepts or []
    attested = [f for f in concepts if f.status == "attested"]
    open_gaps = [f for f in concepts if f.status in ("no_evidence", "mentioned_only", "taught_later")]
    if check.status == "fail" and attested and not open_gaps:
        return Check(
            key="grounding",
            title=check.title,
            status="warn",
            summary=(
                "Cannot be answered from your uploaded lectures alone; it relies on what you said was covered "
                f"in class ({_names(attested)})."
            ),
            items=check.items,
        )
    return check


def _grounding_from_answer(answer: AnswerFinding) -> Check:
    title = "Answerable from lectures"
    n = len(answer.steps)
    bad = [s for s in answer.steps if s.support in ("not_supported", "uncited")]
    partial = [s for s in answer.steps if s.support in ("partially_supported", "unchecked")]
    items = [f"Not in the lectures: {m}" for m in answer.missing]
    items += [f"Step not backed by your lectures: {s.claim}" + (f" ({s.reason})" if s.reason else "") for s in bad]
    items += [f"Step only partly backed by your lectures: {s.claim}" + (f" ({s.reason})" if s.reason else "") for s in partial]

    if answer.answerable == "no" or n == 0:
        return Check(
            key="grounding", title=title, status="fail", items=items,
            summary="A student using only the lectures given before this exam could not answer this.",
        )
    score = answer.support_score
    if score < GROUNDING_FAIL_BELOW:
        return Check(
            key="grounding", title=title, status="fail", items=items,
            summary=f"Only {n - len(bad) - len(partial)} of {n} steps of the answer are backed by your lectures.",
        )
    if bad or partial or answer.missing or answer.answerable == "partially":
        gap = (
            (f"1 fact it needs is not in your lectures" if len(answer.missing) == 1
             else f"{len(answer.missing)} facts it needs are not in your lectures")
            if answer.missing
            else f"{len(bad) + len(partial)} of {n} steps of the answer not fully backed by your lectures"
        )
        return Check(key="grounding", title=title, status="warn", items=items, summary=f"Mostly answerable, but {gap}.")
    return Check(
        key="grounding", title=title, status="pass",
        summary=("Every step of the answer is backed by your lectures." if n != 1 else "The answer is backed by your lectures."),
    )


def bloom_check(ctx: AuditContext, b: BloomFinding) -> Check:
    title = "Bloom level and CLO"
    rules = ctx.rules
    items: list[str] = [f"Bloom level: {b.level} (confidence {round(b.confidence * 100)}%)."]
    if b.runner_up:
        items.append(f"Could also be: {b.runner_up}.")
    if b.lexicon_level and b.lexicon_level != b.level:
        items.append(f"The word “{b.lexicon_verb}” on its own usually means {b.lexicon_level}.")
    status = "pass"
    notes: list[str] = []

    def raise_to(level: str) -> None:
        nonlocal status
        order = {"pass": 0, "warn": 1, "fail": 2}
        if order[level] > order[status]:
            status = level

    if not ctx.clos:
        return Check(
            key="bloom_clo", title=title, status="skipped", items=items,
            summary=f"Bloom level {b.level}. Add your course learning outcomes to check which one it matches.",
        )

    # CLO mapping
    if not b.clo_code:
        notes.append("no course CLO fits this question")
        raise_to("fail" if rules.require_clo else "warn")
        if b.clo_rationale:
            items.append(b.clo_rationale)
    else:
        items.append(f"Closest learning outcome: {b.clo_code} ({b.clo_fit} match). {b.clo_rationale}".strip())
        if b.clo_fit == "partial":
            notes.append(f"only partly matches {b.clo_code}")
            raise_to("warn")
        if b.declared_clo and b.declared_clo != b.clo_code:
            notes.append(f"the exam says {b.declared_clo}, but the wording matches {b.clo_code} better")
            raise_to("warn")

    # Bloom level against the CLO's level
    if b.clo_code and b.clo_level and rules.bloom_alignment != "off":
        q, c = BLOOM_RANK[b.level], BLOOM_RANK[b.clo_level]
        off = (
            (rules.bloom_alignment == "exact" and q != c)
            or (rules.bloom_alignment == "within_one" and abs(q - c) > 1)
            or (rules.bloom_alignment == "at_most" and q > c)
        )
        if off:
            notes.append(f"the question is at {b.level}, but {b.clo_code} is at {b.clo_level}")
            sure = b.confidence >= BLOOM_FAIL_CONFIDENCE and not b.needs_confirmation
            raise_to("fail" if sure else "warn")

    if b.declared_bloom and b.declared_bloom != b.level:
        notes.append(f"the exam says {b.declared_bloom}, but the wording reads as {b.level}")
        raise_to("warn")
    if b.needs_confirmation:
        notes.append("the Bloom level is uncertain, so please confirm it")
        raise_to("warn")

    head = f"{b.level}" + (f", matches {b.clo_code}" if b.clo_code and status == "pass" else "")
    summary = head + ("." if not notes else ": " + "; ".join(notes) + ".")
    return Check(key="bloom_clo", title=title, status=status, summary=summary, items=items)  # type: ignore[arg-type]


def fix_target_check(check: Check, bloom: BloomFinding, fix: FixInfo) -> Check:
    """A rewrite must keep the CLO and Bloom level it was asked to keep.

    The Fix agent is told the targets, but only the re-audit can show whether the
    rewrite held them. Drifting to another outcome fails, so the loop tries again
    or hands the question to the teacher; a Bloom shift fails when the Bloom agent
    is sure of it and is a note when it is not.
    """
    notes: list[str] = []
    status = check.status
    order = {"skipped": -1, "pass": 0, "warn": 1, "fail": 2}

    def raise_to(level: str) -> None:
        nonlocal status
        if order[level] > order[status]:
            status = level

    if fix.target_clo and bloom.clo_code and bloom.clo_code != fix.target_clo:
        notes.append(f"the rewrite matches {bloom.clo_code}, but it had to stay on {fix.target_clo}")
        raise_to("fail")
    if fix.target_bloom in BLOOM_RANK and bloom.level in BLOOM_RANK and bloom.level != fix.target_bloom:
        notes.append(f"the rewrite reads as {bloom.level}, but it had to be at {fix.target_bloom}")
        sure = bloom.confidence >= BLOOM_FAIL_CONFIDENCE and not bloom.needs_confirmation
        raise_to("fail" if sure else "warn")
    if not notes:
        return check
    items = [*check.items, f"Rewrite target: {fix.target_bloom or 'same Bloom level'}"
             + (f", {fix.target_clo}" if fix.target_clo else "") + "."]
    summary = check.summary.rstrip(".") + ("; " if check.status != "skipped" else ". ") + "; ".join(notes) + "."
    return Check(key=check.key, title=check.title, status=status, summary=summary, items=items)  # type: ignore[arg-type]


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def topic_check(ctx: AuditContext, original: str, text: str, context: str = "") -> Check:
    """A rewrite, the AI's or the teacher's, must still test what the original question tested.

    Every other check asks whether the new wording is fair to students; none asks whether it is
    still the same question. A rewrite can pass them all by asking about something else that the
    lectures happen to cover. It also catches text that is not a question at all, such as a note
    about the change pasted in as the new wording.
    """
    title = "Same topic"
    problems = text_problems(text, context)
    if problems:
        return Check(key="topic", title=title, status="warn", summary=" ".join(problems))
    overlap = word_overlap(original, text)
    similarity = None
    try:
        a, b = ctx.index.embedder.embed_documents([original, text])
        similarity = _cosine(a, b)
    except Exception as exc:  # the check is advice; a missing model must not stop the audit
        log.warning("topic check: could not embed the wordings: %s", exc)
    items = [f"Topic words shared with the original: {overlap:.0%}."]
    if similarity is not None:
        items.append(f"Similarity in meaning to the original: {similarity:.2f}.")
    drifted = overlap < TOPIC_MIN_OVERLAP and (similarity is None or similarity < TOPIC_MIN_SIMILARITY)
    if drifted:
        return Check(
            key="topic", title=title, status="warn", items=items,
            summary="This wording may test a different topic from the original question. "
            "Check that it still assesses what you meant to assess.",
        )  # fmt: skip
    return Check(key="topic", title=title, status="pass", items=items, summary="It tests the same topic as the original question.")


def build_checks(
    ctx: AuditContext,
    concepts: list[ConceptFinding],
    answer: AnswerFinding,
    bloom: BloomFinding,
    fix: FixInfo | None = None,
    original: str | None = None,
    text: str = "",
    context: str = "",
) -> tuple[list[Check], str]:
    """`original` is given for a rewrite (the AI's or the teacher's), to check it kept the topic."""
    week = ctx.assessment_week
    core = [f for f in concepts if f.role == "core"]
    prereq = [f for f in concepts if f.role == "prerequisite"]
    checks = [
        _existence_check("coverage", "Coverage", core, week, "No topics were identified."),
        _existence_check("prerequisites", "Prerequisites", prereq, week, "No other background topics are needed."),
        timing_check(concepts, week, ctx),
        grounding_check(answer, concepts),
        bloom_check(ctx, bloom),
    ]
    if fix is not None:
        checks[4] = fix_target_check(checks[4], bloom, fix)
    if not core:
        checks[0] = Check(
            key="coverage", title="Coverage", status="warn",
            summary="Lectrace could not work out what this question is about.",
        )
    if original is not None and text and original.strip() != text.strip():
        checks.append(topic_check(ctx, original, text, context))
    if any(c.status == "fail" for c in checks):
        verdict = "fail"
    elif any(c.status == "warn" for c in checks):
        verdict = "flag"
    else:
        verdict = "pass"
    return checks, verdict


def bloom_target(ctx: AuditContext, bloom: BloomFinding) -> str:
    """The Bloom level a rewrite should aim for."""
    if bloom.clo_level and ctx.rules.bloom_alignment != "off":
        q, c = BLOOM_RANK.get(bloom.level, 0), BLOOM_RANK[bloom.clo_level]
        if ctx.rules.bloom_alignment == "exact":
            return bloom.clo_level
        if ctx.rules.bloom_alignment == "at_most" and q > c:
            return bloom.clo_level
        if ctx.rules.bloom_alignment == "within_one" and abs(q - c) > 1:
            return BLOOM_LEVELS[c - 1 if q < c else c + 1]
    return bloom.declared_bloom or bloom.level
