"""Agent 04, Verifier: every citation is checked; a claim with none standing gets flagged.

Two layers. The code layer has already run by the time this agent is called:
references must exist, quotes must be present in the cited passage, and the
passage must fall inside the teaching window. This agent adds the judgement
code cannot make: does the passage actually support the claim?

It also runs a second look before any "no evidence" flag is raised. A wrong
flag tells a teacher they did not teach something they did, so the Verifier is
shown the closest passages and asked whether any of them teaches the concept.
"""

from __future__ import annotations

from ..llm import Trace
from .common import DATA_NOTICE, AuditContext, format_passage, quote_score, QUOTE_MATCH_MIN
from .schemas import AnswerFinding, ConceptFinding, VerifiedCitation, VerifierSubmission

AGENT = "verifier"
MAX_ITEMS_PER_CALL = 14
RECHECK_CANDIDATES = 4

SYSTEM = f"""You are the Verifier agent in Lectrace. Other agents made claims about a course and cited lecture passages. You check each one strictly and independently.

You receive the passages, then a list of items. Judge every item only from the passage text shown. Do not use your own knowledge of the subject to fill a gap: a claim that is true in general but that the passage does not state is not_supported.

Item kinds
- CONCEPT: do the cited passages teach or explain the named concept?
    supported: a passage defines, explains, or works through it.
    partially_supported: a passage only names it in passing, previews it, or recalls it without explanation.
    not_supported: the passages are about something else.
- CLAIM: do the cited passages support the statement?
    supported: the passages state it, or it follows from them by direct, plain reasoning.
    partially_supported: they cover part of it, or support a weaker version.
    not_supported: they do not say this.
- RECHECK: another agent found no lecture evidence for a concept. You are shown the closest passages.
    supported: at least one passage teaches or explains the concept. Put its reference in "ref" and copy 5 to 30 consecutive words from it into "quote".
    partially_supported: a passage only names it in passing. Put that reference in "ref".
    not_supported: none of the passages teach it.

Return one verdict per item, using the item id exactly as given, with a one-sentence reason.
{DATA_NOTICE}"""


def _teaching_cits(cits: list[VerifiedCitation]) -> list[VerifiedCitation]:
    """Citations that passed the code checks and point at real lecture text."""
    return [c for c in cits if c.status in ("verified", "out_of_window") and c.source != "attested"]


def run_verifier(
    ctx: AuditContext,
    concepts: list[ConceptFinding],
    answer: AnswerFinding,
    trace: Trace,
) -> tuple[list[ConceptFinding], AnswerFinding]:
    """Stamps a support verdict on every citation and answer step. Mutates and returns its inputs."""
    trace.emit(AGENT, "start", "Checking every citation against the passage it points to.")

    passages: dict[str, str] = {}  # ref -> formatted text, shown once
    items: list[dict] = []

    def need(ref: str) -> bool:
        if ref in passages:
            return True
        p = ctx.index.get(ctx.course_id, ref)
        if p is None:
            return False
        passages[ref] = format_passage(p, ctx.assessment_week, max_chars=1600)
        return True

    # CONCEPT items and RECHECK items
    for i, f in enumerate(concepts, start=1):
        cits = [c for c in _teaching_cits(f.citations) if need(c.ref)]
        if cits:
            items.append(
                {
                    "id": f"C{i}",
                    "kind": "CONCEPT",
                    "target": ("concept", i - 1),
                    "refs": sorted({c.ref for c in cits}),
                    "text": f'Do the cited passages teach or explain "{f.name}"?',
                }
            )
            continue
        if any(c.status == "verified" and c.source == "attested" for c in f.citations):
            continue  # a teacher attestation stands on its own
        if f.claimed_status == "assumed_prior":
            continue
        # Nothing usable was cited: take a second look before this becomes a flag.
        cands: list[str] = []
        for p in ctx.index.search(ctx.course_id, f.name, k=RECHECK_CANDIDATES):
            if p.source != "attested" and need(p.ref):
                cands.append(p.ref)
        node = ctx.graph.match(f.name) if ctx.graph else None
        for ref in (node or {}).get("refs", [])[:2]:
            if ref not in cands and need(ref):
                cands.append(ref)
        if not cands:
            continue
        items.append(
            {
                "id": f"R{i}",
                "kind": "RECHECK",
                "target": ("recheck", i - 1),
                "refs": cands,
                "text": f'No lecture evidence was found for "{f.name}"'
                + (f" (needed because: {f.why_needed})" if f.why_needed else "")
                + ". Does any of these passages teach or explain it?",
            }
        )

    # CLAIM items
    for i, s in enumerate(answer.steps, start=1):
        cits = [c for c in s.citations if c.status == "verified"]
        lecture = [c for c in cits if c.source != "attested" and need(c.ref)]
        if lecture:
            s.support = "unchecked"  # overwritten below when the Verifier rules on it
            s.reason = "The Verifier did not return a verdict for this step."
            items.append(
                {
                    "id": f"A{i}",
                    "kind": "CLAIM",
                    "target": ("step", i - 1),
                    "refs": sorted({c.ref for c in lecture}),
                    "text": s.claim,
                }
            )
        elif cits:
            s.support = "attested"
            s.reason = "Rests on a teacher attestation; there is no lecture text to check it against."
        else:
            s.support = "uncited"
            s.reason = "No citation for this step survived the reference and quote checks."

    verdicts: dict[str, dict] = {}
    for start in range(0, len(items), MAX_ITEMS_PER_CALL):
        batch = items[start : start + MAX_ITEMS_PER_CALL]
        refs = sorted({r for it in batch for r in it["refs"]})
        prompt = (
            f"{ctx.header()}\n\nPASSAGES\n"
            + "\n\n".join(passages[r] for r in refs)
            + "\n\nITEMS\n"
            + "\n".join(f"{it['id']} ({it['kind']}) cited: {', '.join(it['refs'])}\n    {it['text']}" for it in batch)
        )
        wanted = {it["id"] for it in batch}

        def validate(sub: VerifierSubmission, wanted=wanted) -> list[str]:
            got = {v.id.strip() for v in sub.verdicts}
            miss = sorted(wanted - got)
            return [f"No verdict was returned for: {', '.join(miss)}. Return one verdict for every item."] if miss else []

        try:
            sub: VerifierSubmission = ctx.llm.structured(
                agent=AGENT, system=SYSTEM, prompt=prompt, schema=VerifierSubmission, trace=trace, validate=validate
            )
        except Exception as e:
            if type(e).__name__ == "RunCancelled":
                raise
            trace.emit(AGENT, "error", f"Verification call failed; these citations stay unchecked. {e}")
            continue
        for v in sub.verdicts:
            verdicts[v.id.strip()] = v.model_dump()

    # Apply verdicts
    counts = {"supported": 0, "partially_supported": 0, "not_supported": 0}
    rescued = 0
    for it in items:
        v = verdicts.get(it["id"])
        kind, idx = it["target"]
        if v is None:
            continue
        counts[v["verdict"]] = counts.get(v["verdict"], 0) + 1
        if kind == "concept":
            for c in concepts[idx].citations:
                if c.ref in it["refs"] and c.status in ("verified", "out_of_window"):
                    c.support, c.reason = v["verdict"], v["reason"]
        elif kind == "step":
            step = answer.steps[idx]
            step.support, step.reason = v["verdict"], v["reason"]
            for c in step.citations:
                if c.ref in it["refs"] and c.status == "verified":
                    c.support = v["verdict"]
        elif kind == "recheck" and v["verdict"] in ("supported", "partially_supported"):
            ref = (v.get("ref") or "").strip().strip("[]")
            passage = ctx.index.get(ctx.course_id, ref) if ref else None
            if passage is None or passage.ref not in it["refs"]:
                continue  # the Verifier must point at a passage it was shown
            quote = (v.get("quote") or "").strip()
            score = quote_score(quote, f"{passage.title}\n{passage.text}") if quote else 0.0
            if score < QUOTE_MATCH_MIN:
                quote, score = passage.text[:180].strip(), 100.0
            f = concepts[idx]
            f.citations.append(
                VerifiedCitation(
                    ref=passage.ref,
                    label=passage.label,
                    week=passage.week,
                    lecture_no=passage.lecture_no,
                    lecture_id=passage.lecture_id,
                    source=passage.source,
                    quote=quote,
                    quote_match=round(score, 1),
                    status="out_of_window" if passage.week > ctx.assessment_week else "verified",
                    support=v["verdict"],
                    reason=v["reason"],
                )
            )
            f.origin = "verifier_recheck"
            f.note = "Found on the Verifier's second look, after the Coverage agent reported no evidence."
            rescued += 1

    answer.support_score = _support_score(answer)
    msg = (
        f"{counts['supported']} supported, {counts['partially_supported']} partly supported, "
        f"{counts['not_supported']} not supported."
    )
    if rescued:
        msg += f" Second look found evidence for {rescued} concept(s) first reported as missing."
    trace.emit(AGENT, "result", msg if items else "Nothing to verify: no citations were offered.")
    return concepts, answer


def _support_score(answer: AnswerFinding) -> float:
    if not answer.steps:
        return 0.0
    weight = {
        "supported": 1.0,
        "attested": 1.0,
        "partially_supported": 0.5,
        "unchecked": 0.5,
        "not_supported": 0.0,
        "uncited": 0.0,
    }
    return round(sum(weight.get(s.support, 0.0) for s in answer.steps) / len(answer.steps), 2)
