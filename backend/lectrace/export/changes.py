"""Before and after: what the check and the AI suggestions changed on the paper, question by question.

One read model feeds the app's side-by-side view, the PDF and the Word file, so all three
agree. Each question gets an outcome:

- passed:      the wording in the paper passes, and it was not failing before;
- fixed:       the question failed as set, and the wording now in the paper passes;
- not_passed:  the wording in the paper still has open flags;
- not_checked: the question has no check result.

and a word-level diff between the wording as set and the wording after (the approved
wording, or, while a question waits for review, the AI suggestion that passed).
"""

from __future__ import annotations

import difflib
import re
from dataclasses import asdict, dataclass, field
from typing import Any

from ..agents.schemas import QuestionAuditResult
from ..db import Course, Paper, Question
from ..services import effective_audit, suggested_audit

OUTCOME_WORD = {
    "passed": "Passed",
    "fixed": "Fixed",
    "not_passed": "Not passed",
    "not_checked": "Not checked",
}
OUTCOME_ORDER = ["fixed", "not_passed", "passed", "not_checked"]

AI_WORD = {
    "not_needed": "Not needed: passed as set",
    "accepted": "AI rewrite accepted",
    "edited": "Your own edit used",
    "not_used": "AI rewrite not used",
    "awaiting": "AI rewrite waiting for your review",
    "rejected": "AI rewrite rejected by you",
    "no_fix": "No AI rewrite passed the check",
    "not_checked": "Not checked",
}

AFTER_WORD = {
    "approved": "In the paper (approved)",
    "suggested": "AI suggestion (not approved yet)",
    "unchanged": "In the paper (unchanged)",
}

CHANGE_WORD = {
    "fixed": "Fixed",
    "improved": "Improved",
    "still_open": "Still open",
    "new_issue": "New issue",
    "same": "No change",
    "worse": "Weaker",
}

_STATUS_RANK = {"fail": 0, "warn": 1, "pass": 2, "skipped": -1}


@dataclass
class CheckDelta:
    key: str
    title: str
    before: str  # pass | warn | fail | skipped | ""
    after: str
    change: str  # fixed | improved | still_open | new_issue | same | worse
    before_summary: str = ""
    after_summary: str = ""


@dataclass
class Change:
    question_id: int
    label: str
    marks: float | None
    context: str
    outcome: str
    approved: bool
    before_text: str
    after_text: str
    after_kind: str  # approved | suggested | unchanged
    before_verdict: str  # pass | flag | fail | ""
    after_verdict: str
    ai: str
    ai_text: str = ""
    ai_verdict: str = ""
    change_summary: str = ""
    teacher_note: str = ""
    notes: list[str] = field(default_factory=list)
    diff: list[tuple[str, str]] = field(default_factory=list)  # (eq | del | ins, text)
    checks: list[CheckDelta] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return _norm(self.before_text) != _norm(self.after_text)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["changed"] = self.changed
        d["diff"] = [{"op": op, "text": t} for op, t in self.diff]
        return d


# --------------------------------------------------------------------------- diff

_TOKEN = re.compile(r"\s+|\w+|[^\w\s]")


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def word_diff(before: str, after: str) -> list[tuple[str, str]]:
    """Word-level diff: runs of ("eq" | "del" | "ins", text), in reading order.

    Joining the "eq" and "del" runs gives the wording before; "eq" and "ins" the wording after.
    A space between two changed words belongs to the change, so a rewritten phrase is one run.
    """
    a = _TOKEN.findall(_norm(before))
    b = _TOKEN.findall(_norm(after))
    ops = difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes()
    out: list[tuple[str, str]] = []
    dels: list[str] = []
    inss: list[str] = []

    def flush() -> None:
        if dels:
            out.append(("del", "".join(dels)))
        if inss:
            out.append(("ins", "".join(inss)))
        dels.clear()
        inss.clear()

    for n, (tag, i1, i2, j1, j2) in enumerate(ops):
        gap = (
            tag == "equal"
            and 0 < n < len(ops) - 1
            and all(not t.strip() for t in a[i1:i2])
            and ops[n - 1][0] != "equal"
            and ops[n + 1][0] != "equal"
        )
        if tag == "equal" and not gap:
            flush()
            text = "".join(a[i1:i2])
            if out and out[-1][0] == "eq":
                out[-1] = ("eq", out[-1][1] + text)
            else:
                out.append(("eq", text))
        else:
            dels.extend(a[i1:i2])
            inss.extend(b[j1:j2])
    flush()
    return out


# --------------------------------------------------------------------------- read model


def _load(data: dict[str, Any] | None) -> QuestionAuditResult | None:
    if not data:
        return None
    try:
        return QuestionAuditResult.model_validate(data)
    except Exception:
        return None


def _deltas(before: QuestionAuditResult | None, after: QuestionAuditResult | None) -> list[CheckDelta]:
    if before is None and after is None:
        return []
    b = {c.key: c for c in (before.checks if before else [])}
    a = {c.key: c for c in (after.checks if after else [])}
    keys = list(b) + [k for k in a if k not in b]
    out = []
    for k in keys:
        cb, ca = b.get(k), a.get(k)
        sb = cb.status if cb else ""
        sa = ca.status if ca else sb
        if sb == "fail" and sa in ("pass", "warn"):
            change = "fixed"
        elif sb == "warn" and sa == "pass":
            change = "improved"
        elif sb == "fail" and sa == "fail":
            change = "still_open"
        elif sb in ("pass", "warn", "skipped", "") and sa == "fail":
            change = "new_issue"
        elif sb == "pass" and sa == "warn":
            change = "worse"
        else:
            change = "same"
        out.append(
            CheckDelta(
                key=k, title=(ca or cb).title, before=sb, after=sa if ca else sb, change=change,  # type: ignore[union-attr]
                before_summary=cb.summary if cb else "", after_summary=ca.summary if ca else "",
            )
        )  # fmt: skip
    return out


def question_change(q: Question) -> Change:
    audits = [a for a in q.audits if a.verdict != "error"]
    originals = [a for a in audits if a.origin == "original"]
    # "Before" is the first check of the wording as set; a later check of the same wording
    # (after an attestation, say) is part of the "after".
    before = _load(originals[0].result) if originals else None
    latest = _load(originals[-1].result) if originals else None
    fixes = [a for a in audits if a.origin == "fix"]
    rejected_fixes = [a for a in fixes if a.rejected]
    passing_fixes = [a for a in fixes if a.verdict in ("pass", "flag") and not a.rejected]
    ai_audit = (passing_fixes or fixes or [None])[-1]
    approved = q.review_status == "approved"

    if approved:
        eff = effective_audit(q)
        after_res = _load(eff.result) if eff is not None else latest
        after_text = (q.final_text or q.text).strip()
        after_kind = "approved" if _norm(after_text) != _norm(q.text) else "unchanged"
    else:
        sug = suggested_audit(q)
        if sug is not None and sug.origin != "original" and _norm(sug.text) != _norm(q.text):
            after_res, after_text, after_kind = _load(sug.result), sug.text.strip(), "suggested"
        else:
            after_res, after_text, after_kind = latest, q.text.strip(), "unchanged"

    before_v = before.verdict if before else ""
    # The outcome describes the wording that is actually in the exported paper.
    in_paper = after_res if approved else latest
    paper_v = in_paper.verdict if in_paper else ""
    if not paper_v:
        outcome = "not_checked"
    elif paper_v == "fail":
        outcome = "not_passed"
    elif before_v == "fail":
        outcome = "fixed"
    else:
        outcome = "passed"

    source = q.final_source or "original"
    if not before:
        ai = "not_checked"
    elif approved and source == "fix" and after_kind == "approved":
        ai = "accepted"
    elif approved and source == "teacher_edit" and after_kind == "approved":
        ai = "edited"
    elif fixes and approved:
        ai = "not_used"
    elif passing_fixes:
        ai = "awaiting"
    elif rejected_fixes:
        ai = "rejected"
    elif before_v == "fail":
        ai = "no_fix"
    else:
        ai = "not_needed"

    notes: list[str] = []
    if outcome == "not_passed" and approved:
        notes.append("Approved by you with open flags.")
    if outcome == "fixed" and _norm(in_paper.text if in_paper else "") == _norm(q.text):
        notes.append("Fixed without a wording change: the check passed after the course record changed.")
    if outcome == "not_passed" and ai == "awaiting":
        notes.append("A rewrite that passes is ready. Approve it in Review to fix this question.")
    if after_res is not None:
        notes += [n for n in after_res.notes if n not in notes][:2]

    ai_res = _load(ai_audit.result) if ai_audit is not None else None
    summary = ""
    if after_res is not None and after_res.fix and after_res.fix.change_summary:
        summary = after_res.fix.change_summary
    elif ai_res is not None and ai_res.fix and ai_res.fix.change_summary and ai in ("awaiting", "not_used", "rejected"):
        summary = ai_res.fix.change_summary

    return Change(
        question_id=q.id,
        label=q.label,
        marks=q.marks,
        context=q.context or "",
        outcome=outcome,
        approved=approved,
        before_text=q.text.strip(),
        after_text=after_text,
        after_kind=after_kind,
        before_verdict=before_v,
        after_verdict=after_res.verdict if after_res else "",
        ai=ai,
        ai_text=ai_audit.text.strip() if ai_audit is not None else "",
        ai_verdict=ai_audit.verdict if ai_audit is not None else "",
        change_summary=summary,
        teacher_note=q.teacher_note or "",
        notes=notes,
        diff=word_diff(q.text, after_text),
        checks=_deltas(before, after_res if after_res is not before else None),
    )


def paper_changes(course: Course, paper: Paper) -> dict[str, Any]:
    changes = [question_change(q) for q in paper.questions]
    counts = {k: sum(c.outcome == k for c in changes) for k in OUTCOME_ORDER}
    ai = {k: sum(c.ai == k for c in changes) for k in AI_WORD}
    return {
        "paper_id": paper.id,
        "counts": counts,
        "ai": ai,
        "changed": sum(c.changed for c in changes),
        "questions": changes,
    }


def paper_changes_json(course: Course, paper: Paper) -> dict[str, Any]:
    data = paper_changes(course, paper)
    return {**data, "questions": [c.to_dict() for c in data["questions"]]}


# --------------------------------------------------------------------------- Word file


def changes_docx(course: Course, paper: Paper) -> bytes:
    import datetime as dt
    import io

    import docx
    from docx.enum.section import WD_ORIENT
    from docx.enum.text import WD_COLOR_INDEX
    from docx.shared import Cm, Pt, RGBColor

    from .build import STATUS_WORD

    data = paper_changes(course, paper)
    changes: list[Change] = data["questions"]
    d = docx.Document()
    for section in d.sections:
        section.orientation = WD_ORIENT.LANDSCAPE
        section.page_width, section.page_height = section.page_height, section.page_width
        section.left_margin = section.right_margin = Cm(2)
    d.styles["Normal"].font.name, d.styles["Normal"].font.size = "Calibri", Pt(10.5)
    flag = RGBColor(0x8A, 0x1F, 0x11)

    d.add_heading("Before and after", level=0)
    p = d.add_paragraph()
    p.add_run(f"{course.code} {course.title}".strip()).bold = True
    p.add_run(f"\n{paper.title}\n{paper.assessment_type.title()}, teaching week {paper.week}")
    d.add_paragraph(f"Generated {dt.datetime.now().strftime('%d %B %Y, %H:%M')} by Lectrace AI")
    c = data["counts"]
    d.add_paragraph(
        f"{len(changes)} question(s): {c['fixed']} fixed, {c['not_passed']} not passed, {c['passed']} passed"
        + (f", {c['not_checked']} not checked" if c["not_checked"] else "")
        + f". {data['ai']['accepted']} AI rewrite(s) accepted."
    )
    note = d.add_paragraph()
    r = note.add_run(
        "Left: the question as set. Right: the wording after the check, either the wording you approved or, "
        "while a question waits for review, the AI rewrite that passed. Removed words are struck through; "
        "added words are highlighted and bold."
    )
    r.italic, r.font.size = True, Pt(9.5)

    def diff_into(par, side: str, diff: list[tuple[str, str]]) -> None:
        for op, text in diff:
            if op == "eq":
                par.add_run(text)
            elif op == "del" and side == "before":
                run = par.add_run(text)
                run.font.strike = True
                run.font.color.rgb = RGBColor(0x6B, 0x6B, 0x74)
            elif op == "ins" and side == "after":
                run = par.add_run(text)
                run.bold = True
                run.font.highlight_color = WD_COLOR_INDEX.GRAY_25

    for outcome in OUTCOME_ORDER:
        group = [x for x in changes if x.outcome == outcome]
        if not group:
            continue
        h = d.add_heading(f"{OUTCOME_WORD[outcome]} ({len(group)})", level=1)
        if outcome == "not_passed":
            for run in h.runs:
                run.font.color.rgb = flag
        for x in group:
            d.add_heading(x.label + (f"  ·  {x.marks:g} marks" if x.marks else ""), level=2)
            if x.changed:
                t = d.add_table(rows=2, cols=2)
                t.style = "Table Grid"
                t.rows[0].cells[0].text = f"Before: as set ({x.before_verdict or 'not checked'})"
                t.rows[0].cells[1].text = f"After: {AFTER_WORD.get(x.after_kind, '')} ({x.after_verdict or 'not checked'})"
                for cell in t.rows[0].cells:
                    for run in cell.paragraphs[0].runs:
                        run.bold = True
                diff_into(t.rows[1].cells[0].paragraphs[0], "before", x.diff)
                diff_into(t.rows[1].cells[1].paragraphs[0], "after", x.diff)
            else:
                p = d.add_paragraph()
                p.add_run("Wording unchanged: ").bold = True
                p.add_run(x.before_text)
            p = d.add_paragraph()
            p.add_run("AI suggestion: ").bold = True
            p.add_run(AI_WORD.get(x.ai, x.ai) + "." + (f" What changed: {x.change_summary}" if x.change_summary else ""))
            if x.ai in ("not_used", "rejected") and x.ai_text and x.ai_text.strip() != x.after_text.strip():
                p = d.add_paragraph()
                p.add_run("AI rewrite you rejected: " if x.ai == "rejected" else "AI rewrite you did not use: ").bold = True
                p.add_run(x.ai_text)
            moved = [k for k in x.checks if k.change != "same"]
            for k in moved:
                p = d.add_paragraph(style="List Bullet")
                was, now = STATUS_WORD.get(k.before, "-"), STATUS_WORD.get(k.after, "-")
                tag = p.add_run(f"{k.title}: {was} before, {now} after [{CHANGE_WORD.get(k.change, k.change)}] ")
                tag.bold = True
                if k.change in ("still_open", "new_issue"):
                    tag.font.color.rgb = flag
                p.add_run(k.after_summary or k.before_summary)
            for n in x.notes:
                d.add_paragraph(f"Note: {n}")

    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()
