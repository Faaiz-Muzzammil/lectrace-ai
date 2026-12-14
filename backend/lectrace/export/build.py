"""The three deliverables: revised paper (.docx), audit report (.docx), OBE sheet (.xlsx)."""

from __future__ import annotations

import datetime as dt
import io
from dataclasses import dataclass
from typing import Any

from ..agents.schemas import QuestionAuditResult
from ..db import Course, Paper, Question
from ..services import audit_is_stale, effective_audit, paper_summary

WORDING_NOTE = (
    "How to read this report. Lectrace compares each question with the lecture material that was uploaded. "
    "“No evidence found” means the uploaded slides, notes and transcripts do not show the topic; it does not "
    "mean the topic was not taught. Topics covered verbally can be recorded by the teacher as attestations. "
    "Bloom levels are model estimates with a stated confidence and should be confirmed by the teacher. "
    "Every flag is advice; the teacher's decision is final."
)

STATUS_WORD = {"pass": "Pass", "warn": "Note", "fail": "Flag", "skipped": "Not checked"}
VERDICT_WORD = {"pass": "Passed", "flag": "Passed with notes", "fail": "Flagged", "error": "Not audited"}
SOURCE_WORD = {
    "original": "Original wording",
    "fix": "Rewrite proposed by the Fix agent",
    "teacher_edit": "Edited by the teacher",
    "": "Original wording",
}


@dataclass
class Row:
    q: Question
    final_text: str
    source: str
    approved: bool
    result: QuestionAuditResult | None  # audit of the wording in effect
    original: QuestionAuditResult | None  # audit of the wording as submitted
    plo: str


def collect(course: Course, paper: Paper) -> list[Row]:
    plo_of = {c.code: c.plo_code for c in course.clos}
    rows: list[Row] = []
    for q in paper.questions:
        eff = effective_audit(q)
        result = _load(eff.result) if eff is not None else None
        first = next((a for a in reversed(q.audits) if a.origin == "original" and a.verdict != "error"), None)
        approved = q.review_status == "approved"
        if approved:
            text, source = q.final_text or q.text, q.final_source or "original"
        else:
            text, source = q.text, "original"  # nothing changes without the teacher
            result = _load(first.result) if first is not None else None
        clo = (result.bloom.clo_code if result else "") or q.declared_clo
        rows.append(
            Row(q=q, final_text=text, source=source, approved=approved, result=result,
                original=_load(first.result) if first is not None else None, plo=plo_of.get(clo, ""))
        )  # fmt: skip
    return rows


def _load(data: dict[str, Any]) -> QuestionAuditResult | None:
    try:
        return QuestionAuditResult.model_validate(data)
    except Exception:
        return None


def _clo(r: Row) -> str:
    return (r.result.bloom.clo_code if r.result else "") or r.q.declared_clo


def _bloom(r: Row) -> str:
    return (r.result.bloom.level if r.result else "") or r.q.declared_bloom


def _evidence(result: QuestionAuditResult | None, limit: int = 6) -> list[tuple[str, str]]:
    """(label, quote) for citations that passed every check."""
    if result is None:
        return []
    seen: dict[str, str] = {}
    cits = [c for f in result.concepts for c in f.citations] + [c for s in result.answer.steps for c in s.citations]
    for c in cits:
        if c.status == "verified" and c.support in ("supported", "attested") and c.label and c.label not in seen:
            seen[c.label] = c.quote
    return list(seen.items())[:limit]


# =========================================================================== revised paper


def revised_paper_docx(course: Course, paper: Paper, *, show_tags: bool = True) -> bytes:
    import docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
    from docx.shared import Cm, Pt

    rows = collect(course, paper)
    d = docx.Document()
    for section in d.sections:
        section.left_margin = section.right_margin = Cm(2.2)
        section.top_margin = section.bottom_margin = Cm(2)
    style = d.styles["Normal"]
    style.font.name, style.font.size = "Times New Roman", Pt(12)
    width = d.sections[0].page_width - d.sections[0].left_margin - d.sections[0].right_margin

    pending = [r.q.label for r in rows if not r.approved]
    if pending:
        p = d.add_paragraph()
        run = p.add_run(
            f"DRAFT. {len(pending)} question(s) not yet approved by the teacher and shown in their original "
            f"wording: {', '.join(pending)}."
        )
        run.bold, run.font.size = True, Pt(10)

    p = d.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(f"{course.code} {course.title}".strip())
    r.bold, r.font.size = True, Pt(14)
    p = d.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(paper.title)
    r.bold, r.font.size = True, Pt(13)

    total = paper.total_marks if paper.total_marks is not None else sum(r.q.marks or 0 for r in rows) or None
    meta = [f"Assessment: {paper.assessment_type.title()}", f"Teaching week: {paper.week}"]
    if paper.date:
        meta.append(f"Date: {paper.date.isoformat()}")
    if total:
        meta.append(f"Total marks: {total:g}")
    p = d.add_paragraph("        ".join(meta))
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    if paper.instructions.strip():
        p = d.add_paragraph()
        p.add_run("Instructions: ").bold = True
        p.add_run(paper.instructions.strip())
    d.add_paragraph("_" * 86)

    last_context = None
    for row in rows:
        q = row.q
        if q.context.strip() and q.context != last_context:
            d.add_paragraph(q.context.strip())
        last_context = q.context if q.context.strip() else None
        p = d.add_paragraph()
        p.paragraph_format.tab_stops.add_tab_stop(width, WD_TAB_ALIGNMENT.RIGHT)
        p.paragraph_format.space_after = Pt(10)
        p.add_run(f"{q.label}.  ").bold = True
        p.add_run(row.final_text.strip())
        tail = []
        if q.marks:
            tail.append(f"[{q.marks:g}]")
        if show_tags and (_clo(row) or _bloom(row)):
            tail.append("(" + ", ".join(x for x in (_clo(row), row.plo, _bloom(row)) if x) + ")")
        if tail:
            p.add_run("\t" + " ".join(tail)).bold = True

    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


# =========================================================================== audit report


def audit_report_docx(course: Course, paper: Paper, *, model: str = "") -> bytes:
    import docx
    from docx.shared import Cm, Pt, RGBColor

    rows = collect(course, paper)
    summary = paper_summary(course, paper)
    d = docx.Document()
    for section in d.sections:
        section.left_margin = section.right_margin = Cm(2.2)
    d.styles["Normal"].font.name, d.styles["Normal"].font.size = "Calibri", Pt(10.5)

    d.add_heading("Lectrace audit report", level=0)
    p = d.add_paragraph()
    p.add_run(f"{course.code} {course.title}".strip()).bold = True
    p.add_run(f"\n{paper.title}\n{paper.assessment_type.title()}, teaching week {paper.week}")
    stamp = dt.datetime.now().strftime("%d %B %Y, %H:%M")
    d.add_paragraph(f"Generated {stamp}" + (f" · model {model}" if model else ""))

    note = d.add_paragraph()
    nr = note.add_run(WORDING_NOTE)
    nr.italic, nr.font.size = True, Pt(9.5)

    # ---- overview
    d.add_heading("Overview", level=1)
    counts = {"approved": sum(r.approved for r in rows), "total": len(rows)}
    changed = [r for r in rows if r.approved and r.source != "original"]
    flagged_first = [r for r in rows if r.original is not None and r.original.verdict == "fail"]
    d.add_paragraph(
        f"{counts['total']} question(s) audited. {len(flagged_first)} flagged in their original wording. "
        f"{len(changed)} revised and approved. {counts['approved']} of {counts['total']} approved by the teacher."
    )
    table = d.add_table(rows=1, cols=5)
    table.style = "Light Grid Accent 1"
    for cell, text in zip(table.rows[0].cells, ["Q", "Original audit", "Wording in the paper", "Bloom / CLO", "Review"]):
        cell.text = text
    for r in rows:
        cells = table.add_row().cells
        cells[0].text = r.q.label
        cells[1].text = VERDICT_WORD.get(r.original.verdict, "") if r.original else "Not audited"
        cells[2].text = SOURCE_WORD.get(r.source, r.source)
        cells[3].text = " / ".join(x for x in (_bloom(r), _clo(r)) if x) or "-"
        cells[4].text = "Approved" if r.approved else "Pending"

    stale = [
        r.q.label for r in rows
        if (eff := effective_audit(r.q)) is not None and audit_is_stale(eff, course, paper)
    ]
    if stale:
        p = d.add_paragraph()
        run = p.add_run(
            f"Out of date: the results for {', '.join(stale)} were produced before the latest change to the course "
            f"material ({course.material_note or 'lectures, attestations or rules'}). Re-run the audit before relying on them."
        )
        run.bold = True

    if summary["checks"]:
        d.add_heading("Department rules", level=1)
        for c in summary["checks"]:
            p = d.add_paragraph(style="List Bullet")
            p.add_run(f"{c['title']}: ").bold = True
            p.add_run(f"{STATUS_WORD.get(c['status'], c['status'])}. {c['summary']}")

    # ---- per question
    d.add_heading("Question by question", level=1)
    for r in rows:
        q = r.q
        d.add_heading(f"{q.label}" + (f"  ·  {q.marks:g} marks" if q.marks else ""), level=2)
        if q.context.strip():
            d.add_paragraph(f"Shared introduction: {q.context.strip()}")
        p = d.add_paragraph()
        p.add_run("Original wording: ").bold = True
        p.add_run(q.text.strip())
        if r.approved and r.final_text.strip() != q.text.strip():
            p = d.add_paragraph()
            p.add_run("Wording in the revised paper: ").bold = True
            p.add_run(r.final_text.strip())
            p = d.add_paragraph()
            p.add_run("Source of the change: ").bold = True
            p.add_run(SOURCE_WORD.get(r.source, r.source) + ", approved by the teacher.")
            if r.result and r.result.fix and r.result.fix.change_summary:
                d.add_paragraph(f"What changed: {r.result.fix.change_summary}")
        if not r.approved:
            p = d.add_paragraph()
            run = p.add_run("Not yet reviewed by the teacher. The original wording stands until it is.")
            run.italic = True
        if q.teacher_note.strip():
            p = d.add_paragraph()
            p.add_run("Teacher's note: ").bold = True
            p.add_run(q.teacher_note.strip())

        blocks = [("Audit of the original wording", r.original)]
        if r.result is not None and r.original is not None and r.result.text.strip() != r.original.text.strip():
            blocks.append(("Audit of the wording in the revised paper", r.result))
        for heading, res in blocks:
            if res is None:
                d.add_paragraph("This question has not been audited.")
                continue
            p = d.add_paragraph()
            hr = p.add_run(f"{heading}: {VERDICT_WORD.get(res.verdict, res.verdict)}")
            hr.bold = True
            for c in res.checks:
                p = d.add_paragraph(style="List Bullet")
                tag = p.add_run(f"{c.title} [{STATUS_WORD.get(c.status, c.status)}] ")
                tag.bold = True
                if c.status == "fail":
                    tag.font.color.rgb = RGBColor(0x8A, 0x1F, 0x11)
                p.add_run(c.summary)
                for item in c.items[:6]:
                    sub = d.add_paragraph(item, style="List Bullet 2")
                    sub.paragraph_format.space_after = Pt(0)
            ev = _evidence(res)
            if ev:
                p = d.add_paragraph()
                p.add_run("Evidence: ").bold = True
                for label, quote in ev:
                    e = d.add_paragraph(style="List Bullet 2")
                    e.add_run(label).bold = True
                    if quote:
                        e.add_run(f"  “{quote}”")
            for n in res.notes:
                d.add_paragraph(f"Note: {n}")

    atts = list(course.attestations)
    if atts:
        d.add_heading("Teacher attestations on record", level=1)
        for a in atts:
            kind = f"Covered verbally in Week {a.week}" if a.kind == "verbal" else "Assumed prior knowledge"
            d.add_paragraph(f"{a.concept}: {kind}." + (f" {a.note}" if a.note else ""), style="List Bullet")

    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


# =========================================================================== OBE sheet


def obe_xlsx(course: Course, paper: Paper) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    rows = collect(course, paper)
    summary = paper_summary(course, paper)
    wb = Workbook()
    head_font = Font(bold=True, color="FFFFFF")
    head_fill = PatternFill("solid", fgColor="111111")
    thin = Side(style="thin", color="CCCCCC")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    wrap = Alignment(wrap_text=True, vertical="top")

    def sheet(ws, title: str, headers: list[str], data: list[list[Any]], widths: list[int]) -> None:
        ws.title = title
        ws.append(headers)
        for cell in ws[1]:
            cell.font, cell.fill, cell.border = head_font, head_fill, border
            cell.alignment = Alignment(wrap_text=True, vertical="center")
        for line in data:
            ws.append([_safe(v) for v in line])
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                cell.alignment, cell.border = wrap, border
        for i, w in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.freeze_panes = "A2"

    data = []
    for r in rows:
        b = r.result.bloom if r.result else None
        data.append([
            r.q.label,
            r.q.marks,
            _clo(r),
            r.plo,
            _bloom(r),
            round(b.confidence, 2) if b and b.level else None,
            "Yes" if b and b.needs_confirmation else ("No" if b and b.level else ""),
            r.q.declared_clo,
            r.q.declared_bloom,
            SOURCE_WORD.get(r.source, r.source),
            "Approved" if r.approved else "Pending",
            VERDICT_WORD.get(r.result.verdict, "") if r.result else "Not audited",
            "; ".join(label for label, _ in _evidence(r.result)),
            r.final_text,
        ])  # fmt: skip
    sheet(
        wb.active,
        "Question mapping",
        ["Question", "Marks", "CLO", "PLO", "Bloom level", "Model confidence", "Bloom needs confirmation",
         "CLO printed on paper", "Bloom printed on paper", "Wording", "Teacher review", "Audit result",
         "Lecture evidence", "Question text"],
        data,
        [10, 8, 9, 9, 13, 11, 14, 12, 12, 26, 12, 16, 44, 70],
    )  # fmt: skip

    sheet(
        wb.create_sheet(),
        "CLO summary",
        ["CLO", "Description", "PLO", "CLO Bloom level", f"Weight ({summary['basis']})", "Share %"],
        [
            [c["code"], next((x.description for x in course.clos if x.code == c["code"]), ""), c["plo"],
             c["bloom_level"], c["weight"], c["pct"]]
            for c in summary["clo"]
        ] + ([["(no CLO mapped)", "", "", "", "", summary["clo_unmapped_pct"]]] if summary["clo_unmapped_pct"] else []),
        [12, 70, 9, 16, 16, 10],
    )  # fmt: skip

    sheet(
        wb.create_sheet(),
        "Bloom summary",
        ["Bloom level", f"Weight ({summary['basis']})", "Share %"],
        [[b["level"], b["weight"], b["pct"]] for b in summary["bloom"]]
        + [["Lower order (Remember + Understand)", "", summary["lower_order_pct"]],
           ["Higher order (Analyze and above)", "", summary["higher_order_pct"]]],
        [36, 16, 10],
    )  # fmt: skip

    sheet(
        wb.create_sheet(),
        "Rule checks",
        ["Rule", "Result", "Detail"],
        [[c["title"], STATUS_WORD.get(c["status"], c["status"]), c["summary"]] for c in summary["checks"]]
        or [["No department rules are configured for this course.", "", ""]],
        [30, 14, 90],
    )

    info = wb.create_sheet("About")
    for line in [
        [f"{course.code} {course.title}".strip()],
        [paper.title],
        [f"{paper.assessment_type.title()}, teaching week {paper.week}"],
        [f"Generated {dt.datetime.now().strftime('%d %B %Y, %H:%M')} by Lectrace AI"],
        [],
        [WORDING_NOTE],
    ]:
        info.append(line)
    info.column_dimensions["A"].width = 120
    info["A6"].alignment = wrap

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _safe(v: Any) -> Any:
    """Stop spreadsheet formula injection from question text or labels."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@"):
        return "'" + v
    return v
