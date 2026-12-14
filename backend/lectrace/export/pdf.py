"""The three deliverables as print-ready PDFs: the revised paper, the check report and the
outcomes (OBE) report.

Each document is written as HTML with one shared print style and laid out by PyMuPDF's
Story engine (already a dependency for reading lectures), then every page gets a running
footer with the course, the document and "Page n of N". The look follows the app:
black and white, hairline rules, red only for questions that need attention, always with
a word and a dashed stroke so it never relies on colour alone.
"""

from __future__ import annotations

import datetime as dt
import io
import re
from html import escape

from ..db import Course, Paper
from ..services import audit_is_stale, effective_audit, paper_summary
from .build import SOURCE_WORD, STATUS_WORD, VERDICT_WORD, WORDING_NOTE, Row, _bloom, _clo, _evidence, collect

BLOOM_TAG = {"Remember": "C1", "Understand": "C2", "Apply": "C3", "Analyze": "C4", "Evaluate": "C5", "Create": "C6"}
BLOOM_ORDER = list(BLOOM_TAG)
BLOOM_FILL = {  # a neutral ramp that deepens with the level, as in the app
    "Remember": "#e4e4e7", "Understand": "#c4c4ca", "Apply": "#9a9aa3",
    "Analyze": "#6b6b74", "Evaluate": "#3f3f46", "Create": "#0a0a0a",
}

INK, MUTE, FAINT, RULE, SOFT, FLAG = "#0a0a0a", "#52525b", "#6b6b74", "#d4d4d8", "#f4f4f5", "#c42a1c"

CSS = f"""
* {{ font-family: sans-serif; color: {INK}; }}
body {{ font-size: 10pt; line-height: 1.4; }}
p {{ margin: 0 0 6pt 0; }}
h1 {{ font-size: 19pt; font-weight: bold; margin: 0 0 4pt 0; }}
h2 {{ font-size: 13pt; font-weight: bold; margin: 18pt 0 8pt 0; padding-bottom: 4pt; border-bottom: 1.2px solid {INK}; }}
h3 {{ font-size: 11pt; font-weight: bold; margin: 14pt 0 6pt 0; }}
h4 {{ font-size: 9.5pt; font-weight: bold; margin: 10pt 0 4pt 0; }}
.kicker {{ font-size: 8.5pt; font-weight: bold; color: {FAINT}; margin-bottom: 4pt; }}
.meta {{ color: {MUTE}; font-size: 9.5pt; }}
.small {{ font-size: 8.5pt; color: {MUTE}; }}
.serif, .serif * {{ font-family: serif; }}
table {{ border-collapse: collapse; width: 100%; }}
th {{ font-size: 8.5pt; font-weight: bold; text-align: left; padding: 4pt 6pt; border: 0.8px solid {RULE}; border-bottom: 1.2px solid {INK}; }}
td {{ font-size: 9.5pt; padding: 4pt 6pt; border: 0.8px solid {RULE}; vertical-align: top; }}
td.r, th.r {{ text-align: right; }}
td.c, th.c {{ text-align: center; }}
.note {{ font-size: 8.5pt; color: {MUTE}; font-style: italic; border-left: 2px solid {INK}; padding: 2pt 0 2pt 8pt; margin: 10pt 0; }}
.warn {{ border: 1px dashed {FLAG}; color: {FLAG}; padding: 5pt 8pt; margin: 8pt 0; font-size: 9pt; font-weight: bold; }}
.v-pass {{ font-weight: bold; }}
.v-note {{ font-weight: bold; color: {MUTE}; }}
.v-flag {{ font-weight: bold; color: {FLAG}; }}
.v-none {{ color: {FAINT}; }}
.quote {{ font-family: serif; border-left: 2px solid {RULE}; padding: 1pt 0 1pt 8pt; margin: 2pt 0 6pt 0; }}
.wording {{ font-family: serif; font-size: 11pt; border-left: 2px solid {INK}; padding: 2pt 0 2pt 9pt; margin: 2pt 0 8pt 0; }}
.label {{ font-size: 8.5pt; font-weight: bold; color: {FAINT}; margin: 6pt 0 1pt 0; }}
ul {{ margin: 0 0 6pt 0; padding-left: 14pt; }}
li {{ margin-bottom: 2pt; }}
.stat td {{ border: 0; border-left: 2px solid {INK}; padding: 2pt 10pt; }}
.stat .n {{ font-size: 18pt; font-weight: bold; }}
.stat .k {{ font-size: 8.5pt; color: {MUTE}; }}
.bar {{ background-color: {SOFT}; height: 7pt; }}
.bar div {{ height: 7pt; background-color: {INK}; }}
"""

# The exam itself is set in serif with a plain ruled table, like a printed paper.
PAPER_CSS = f"""
* {{ font-family: serif; color: #000000; }}
body {{ font-size: 11pt; line-height: 1.45; }}
p {{ margin: 0 0 5pt 0; }}
.hd {{ text-align: center; margin-bottom: 12pt; }}
.inst {{ font-family: sans-serif; font-weight: bold; font-size: 13pt; margin: 0; }}
.dept {{ font-family: sans-serif; font-size: 10.5pt; color: #444444; margin: 2pt 0 0 0; }}
.title {{ font-family: sans-serif; font-weight: bold; font-size: 16pt; margin: 8pt 0 0 0; }}
.draft {{ font-family: sans-serif; font-size: 8.5pt; font-weight: bold; border: 1px dashed {FLAG}; color: {FLAG}; padding: 4pt 8pt; margin-bottom: 12pt; }}
table {{ border-collapse: collapse; width: 100%; }}
td, th {{ border: 0.8px solid #bdbdbd; padding: 5pt 7pt; vertical-align: top; }}
th {{ font-family: sans-serif; font-size: 9pt; font-weight: bold; text-align: left; border-bottom: 1.2px solid #000000; }}
.facts td {{ font-family: sans-serif; font-size: 9.5pt; }}
.facts .k {{ color: #555555; }}
.cand {{ font-family: sans-serif; font-size: 9.5pt; color: #444444; margin: 12pt 0 4pt 0; }}
h3 {{ font-family: sans-serif; font-size: 10.5pt; font-weight: bold; margin: 14pt 0 5pt 0; }}
ol {{ margin: 0; padding-left: 18pt; }}
li {{ margin-bottom: 2pt; }}
.q {{ margin-top: 16pt; }}
.q .n {{ font-family: sans-serif; font-weight: bold; width: 34pt; }}
.q .c {{ font-family: sans-serif; font-size: 9pt; text-align: center; width: 40pt; }}
.q .m {{ font-family: sans-serif; font-weight: bold; text-align: right; width: 38pt; }}
.part td {{ font-family: sans-serif; font-weight: bold; font-size: 10pt; border-top: 1.2px solid #000000; }}
.stem td {{ font-style: italic; color: #444444; }}
.end {{ font-family: sans-serif; font-size: 9pt; text-align: center; color: #555555; margin-top: 18pt; }}
"""


def h(s: object) -> str:
    return escape(str(s or ""), quote=True)


def _num(v: float | None) -> str:
    if v is None:
        return ""
    return f"{v:g}"


def render(html: str, *, css: str, title: str, footer: str, landscape: bool = False) -> bytes:
    """Lay out `html` on A4 pages and add a running footer with page numbers."""
    import pymupdf

    story = pymupdf.Story(html=f"<body>{html}</body>", user_css=css)
    buf = io.BytesIO()
    writer = pymupdf.DocumentWriter(buf)
    page = pymupdf.paper_rect("a4-l" if landscape else "a4")
    body = page + (50, 50, -50, -58)
    more = 1
    while more:
        dev = writer.begin_page(page)
        more, _ = story.place(body)
        story.draw(dev)
        writer.end_page()
    writer.close()

    doc = pymupdf.open("pdf", buf.getvalue())
    n = doc.page_count
    w, ht = page.width, page.height
    for i, pg in enumerate(doc, start=1):
        pg.draw_line((50, ht - 44), (w - 50, ht - 44), color=(0.83, 0.83, 0.85), width=0.6)
        pg.insert_htmlbox(
            pymupdf.Rect(50, ht - 40, w - 50, ht - 22),
            f'<table style="width:100%;border-collapse:collapse"><tr>'
            f'<td style="font-family:sans-serif;font-size:7.5pt;color:#6b6b74">{h(footer)}</td>'
            f'<td style="font-family:sans-serif;font-size:7.5pt;color:#6b6b74;text-align:right">Page {i} of {n}</td>'
            f"</tr></table>",
        )
    doc.subset_fonts()
    doc.set_metadata({"title": title, "author": "Lectrace AI", "creator": "Lectrace AI", "producer": "Lectrace AI"})
    return doc.tobytes(garbage=3, deflate=True)


def _stamp() -> str:
    return dt.datetime.now().strftime("%d %B %Y, %H:%M")


def _course_line(course: Course) -> str:
    return f"{course.code} {course.title}".strip()


# =========================================================================== revised paper

_PART_RX = re.compile(r"^\s*(?:part|section)\s+(?:[A-H]|[IVX]{1,4}|\d{1,2})\s*(?:[-–—:.)|]\s*.*)?$", re.I)
_QSTART_RX = re.compile(r"^\s*Q(?:uestion)?\s*[.#:-]?\s*(\d{1,2})\b", re.I)
_SUB_RX = re.compile(r"^(Q?\d+[^()]*)\(([^)]+)\)$")


def _sections_from_raw(raw: str) -> dict[str, str]:
    """Section headings in the uploaded text ("Part B: Short questions"), keyed by the first question under each."""
    out: dict[str, str] = {}
    pending: str | None = None
    for line in raw.splitlines():
        if _PART_RX.match(line):
            pending = line.split("|")[0].strip()
            continue
        m = _QSTART_RX.match(line)
        if m and pending:
            out[f"Q{int(m.group(1))}"] = pending
            pending = None
    return out


def _header_from_raw(raw: str, title: str) -> list[str]:
    """The institution and department lines printed above the title in the uploaded file, if any."""
    lines = [x.strip() for x in raw.splitlines() if x.strip()][:6]
    at = next((i for i, x in enumerate(lines) if x.lower() == title.strip().lower()), -1)
    if at <= 0:
        return []
    return [x for x in lines[:at] if len(x) <= 80 and "|" not in x][-2:]


def revised_paper_pdf(course: Course, paper: Paper, *, show_tags: bool = True) -> bytes:
    rows = collect(course, paper)
    raw = paper.raw_text or ""
    header = _header_from_raw(raw, paper.title)
    parts = _sections_from_raw(raw)
    total = paper.total_marks if paper.total_marks is not None else (sum(r.q.marks or 0 for r in rows) or None)
    time_m = re.search(r"time allowed\s*[:-]?\s*([^.|\n]+)", f"{raw}\n{paper.instructions}", re.I)

    out: list[str] = []
    pending = [r.q.label for r in rows if not r.approved]
    if pending:
        out.append(
            f'<p class="draft">DRAFT. {len(pending)} question(s) not yet approved and shown in their original '
            f"wording: {h(', '.join(pending))}.</p>"
        )

    out.append('<div class="hd">')
    if len(header) == 2:
        out.append(f'<p class="inst">{h(header[0])}</p><p class="dept">{h(header[1])}</p>')
    elif header:
        out.append(f'<p class="inst">{h(header[0])}</p>')
    out.append(f'<p class="title">{h(paper.title)}</p></div>')

    facts = [("Course", _course_line(course)), ("Assessment", paper.assessment_type.title()),
             ("Teaching week", str(paper.week))]  # fmt: skip
    if time_m:
        facts.append(("Time allowed", time_m.group(1).strip()))
    if total:
        facts.append(("Maximum marks", _num(total)))
    if paper.date:
        facts.append(("Date", paper.date.strftime("%d %B %Y")))
    if len(facts) % 2:
        facts.append(("", ""))
    out.append('<table class="facts">')
    for i in range(0, len(facts), 2):
        cells = "".join(
            f'<td><span class="k">{h(k)}{":" if k else ""}</span> <b>{h(v)}</b></td>' for k, v in facts[i : i + 2]
        )
        out.append(f"<tr>{cells}</tr>")
    out.append("</table>")
    out.append(
        '<p class="cand">Name: ________________________________ &#160;&#160; '
        "Registration No.: ____________________</p>"
    )

    instr = [re.sub(r"^\s*\d+[.)]\s*", "", x).strip() for x in (paper.instructions or "").splitlines()]
    instr = [x for x in instr if x]
    if instr:
        out.append("<h3>Instructions to candidates</h3><ol>")
        out.extend(f"<li>{h(x)}</li>" for x in instr)
        out.append("</ol>")

    tags = show_tags and any(_clo(r) or _bloom(r) for r in rows)
    cols = 5 if tags else 3
    out.append('<table class="q"><tr><th>No.</th><th>Question</th>')
    if tags:
        out.append('<th class="c">CLO</th><th class="c">Bloom</th>')
    out.append('<th class="r">Marks</th></tr>')
    seen_base: set[str] = set()
    for r in rows:
        q = r.q
        m = _SUB_RX.match(q.label)
        base = m.group(1) if m else q.label
        if base in parts and base not in seen_base:
            out.append(f'<tr class="part"><td colspan="{cols}">{h(parts[base])}</td></tr>')
        if m and base not in seen_base:
            out.append(f'<tr class="stem"><td class="n">{h(base)}</td><td colspan="{cols - 1}">{h(q.context)}</td></tr>')
        elif not m and q.context.strip():
            out.append(f'<tr class="stem"><td></td><td colspan="{cols - 1}">{h(q.context)}</td></tr>')
        seen_base.add(base)
        label = f"({m.group(2)})" if m else q.label
        out.append(f'<tr><td class="n">{h(label)}</td><td>{h(r.final_text.strip())}</td>')
        if tags:
            bloom = _bloom(r)
            out.append(f'<td class="c">{h(_clo(r))}</td><td class="c">{h(BLOOM_TAG.get(bloom, bloom))}</td>')
        out.append(f'<td class="m">{h(_num(q.marks))}</td></tr>')
    if total:
        out.append(f'<tr><td></td><td style="text-align:right"><b>Total</b></td>{"<td></td><td></td>" if tags else ""}'
                   f'<td class="m">{h(_num(total))}</td></tr>')  # fmt: skip
    out.append('</table><p class="end">End of paper</p>')

    return render("".join(out), css=PAPER_CSS, title=f"{paper.title}, revised",
                  footer=f"{_course_line(course)} · {paper.title}")  # fmt: skip


# =========================================================================== check report

_V_CLASS = {"pass": "v-pass", "flag": "v-note", "fail": "v-flag", "error": "v-none"}
_S_CLASS = {"pass": "v-pass", "warn": "v-note", "fail": "v-flag", "skipped": "v-none"}
_V_MARK = {"pass": "●", "flag": "○", "fail": "▲", "error": "·"}
_S_MARK = {"pass": "●", "warn": "○", "fail": "▲", "skipped": "·"}


def _verdict(v: str | None) -> str:
    if not v:
        return '<span class="v-none">·&#160;Not&#160;checked</span>'
    return f'<span class="{_V_CLASS.get(v, "")}">{_V_MARK.get(v, "")}&#160;{h(VERDICT_WORD.get(v, v)).replace(" ", "&#160;")}</span>'


def _status(s: str) -> str:
    return f'<span class="{_S_CLASS.get(s, "")}">{_S_MARK.get(s, "")}&#160;{h(STATUS_WORD.get(s, s).replace(" ", "\u00a0"))}</span>'


def _title_block(kicker: str, course: Course, paper: Paper, extra: str = "") -> str:
    return (
        f'<p class="kicker">{h(kicker.upper())}</p><h1>{h(paper.title)}</h1>'
        f'<p class="meta">{h(_course_line(course))} · {h(paper.assessment_type.title())} · '
        f"exam in teaching week {paper.week}</p>"
        f'<p class="small">Generated {h(_stamp())} by Lectrace AI{h(extra)}</p>'
    )


def audit_report_pdf(course: Course, paper: Paper, *, model: str = "") -> bytes:
    rows = collect(course, paper)
    summary = paper_summary(course, paper)
    out: list[str] = [_title_block("Check report", course, paper, f" · model {model}" if model else "")]

    first = [r.original.verdict if r.original else None for r in rows]
    stats = [
        (len(rows), "questions"),
        (first.count("pass"), "passed"),
        (first.count("flag"), "passed with a note"),
        (first.count("fail"), "needed attention"),
        (sum(r.approved for r in rows), "approved by you"),
    ]
    out.append('<table class="stat" style="margin:14pt 0 4pt 0"><tr>')
    out.extend(f'<td style="width:20%"><p class="n">{n}</p><p class="k">{h(k)}</p></td>' for n, k in stats)
    out.append("</tr></table>")
    out.append(f'<p class="note">{h(WORDING_NOTE)}</p>')

    stale = [r.q.label for r in rows if (eff := effective_audit(r.q)) is not None and audit_is_stale(eff, course, paper)]
    if stale:
        out.append(
            f'<p class="warn">Out of date: results for {h(", ".join(stale))} were produced before the latest change '
            f"to the course material ({h(course.material_note or 'lectures, attestations or rules')}). "
            "Run the check again before relying on them.</p>"
        )

    out.append("<h2>Overview</h2><table><tr><th>Question</th><th>First check</th><th>Wording in the paper</th>"
               "<th>Bloom / CLO</th><th>Your review</th></tr>")  # fmt: skip
    for r in rows:
        out.append(
            f"<tr><td><b>{h(r.q.label)}</b></td><td>{_verdict(r.original.verdict if r.original else None)}</td>"
            f"<td>{h(SOURCE_WORD.get(r.source, r.source))}</td>"
            f"<td>{h(' / '.join(x for x in (_bloom(r), _clo(r)) if x) or '-')}</td>"
            f"<td>{'<b>Approved</b>' if r.approved else 'Pending'}</td></tr>"
        )
    out.append("</table>")

    if summary["checks"]:
        out.append("<h2>Department rules</h2><table><tr><th>Rule</th><th>Result</th><th>Detail</th></tr>")
        for c in summary["checks"]:
            out.append(f"<tr><td><b>{h(c['title'])}</b></td><td>{_status(c['status'])}</td><td>{h(c['summary'])}</td></tr>")
        out.append("</table>")

    out.append("<h2>Question by question</h2>")
    for r in rows:
        out.append(_question_section(r))

    atts = list(course.attestations)
    if atts:
        out.append("<h2>Your attestations on record</h2><ul>")
        for a in atts:
            kind = f"covered verbally in Week {a.week}" if a.kind == "verbal" else "assumed prior knowledge"
            out.append(f"<li><b>{h(a.concept)}</b>: {h(kind)}.{(' ' + h(a.note)) if a.note else ''}</li>")
        out.append("</ul>")

    return render("".join(out), css=CSS, title=f"Check report, {paper.title}",
                  footer=f"{_course_line(course)} · {paper.title} · Check report")  # fmt: skip


def _question_section(r: Row) -> str:
    q = r.q
    out = [f"<h3>{h(q.label)}{' · ' + h(_num(q.marks)) + ' marks' if q.marks else ''} &#160; "
           f"{_verdict(r.result.verdict if r.result else None)}</h3>"]  # fmt: skip
    if q.context.strip():
        out.append(f'<p class="label">SHARED INTRODUCTION</p><p class="quote">{h(q.context.strip())}</p>')
    out.append(f'<p class="label">ORIGINAL WORDING</p><p class="wording">{h(q.text.strip())}</p>')
    if r.approved and r.final_text.strip() != q.text.strip():
        out.append(f'<p class="label">WORDING IN THE REVISED PAPER</p><p class="wording">{h(r.final_text.strip())}</p>')
        out.append(f'<p class="small">{h(SOURCE_WORD.get(r.source, r.source))}, approved by you.'
                   + (f" What changed: {h(r.result.fix.change_summary)}" if r.result and r.result.fix
                      and r.result.fix.change_summary else "") + "</p>")  # fmt: skip
    if not r.approved:
        out.append('<p class="small"><i>Not reviewed yet. The original wording stands until you approve a change.</i></p>')
    if q.teacher_note.strip():
        out.append(f'<p class="small"><b>Your note:</b> {h(q.teacher_note.strip())}</p>')

    blocks = [("Check of the original wording", r.original)]
    if r.result is not None and r.original is not None and r.result.text.strip() != r.original.text.strip():
        blocks.append(("Check of the revised wording", r.result))
    for heading, res in blocks:
        if res is None:
            out.append('<p class="small">This question has not been checked.</p>')
            continue
        out.append(f"<h4>{h(heading)}: {_verdict(res.verdict)}</h4>")
        out.append('<table><tr><th style="width:105pt">Check</th><th style="width:72pt">Result</th><th>Finding</th></tr>')
        for c in res.checks:
            items = "".join(f"<li>{h(i)}</li>" for i in c.items[:6])
            out.append(f"<tr><td><b>{h(c.title)}</b></td><td>{_status(c.status)}</td>"
                       f"<td>{h(c.summary)}{'<ul>' + items + '</ul>' if items else ''}</td></tr>")  # fmt: skip
        out.append("</table>")
        ev = _evidence(res)
        if ev:
            out.append('<p class="label" style="margin-top:8pt">LECTURE EVIDENCE</p>')
            for label, quote in ev:
                out.append(f'<p class="quote"><b style="font-family:sans-serif;font-size:8.5pt">{h(label)}</b>'
                           + (f"<br/>“{h(quote)}”" if quote else "") + "</p>")  # fmt: skip
        for n in res.notes:
            out.append(f'<p class="small">Note: {h(n)}</p>')
    return "".join(out)


# =========================================================================== outcomes (OBE) report


def _bar(pct: float, fill: str = INK) -> str:
    pct = max(0.0, min(100.0, float(pct or 0)))
    inner = f'<div style="width:{pct:.1f}%;background-color:{fill}"></div>' if pct > 0 else ""
    return f'<div class="bar">{inner}</div>'


def obe_pdf(course: Course, paper: Paper) -> bytes:
    rows = collect(course, paper)
    summary = paper_summary(course, paper)
    basis = summary["basis"]
    out: list[str] = [_title_block("Outcomes report (OBE)", course, paper)]

    out.append(
        '<table class="stat" style="margin:14pt 0 4pt 0"><tr>'
        f'<td style="width:20%"><p class="n">{len(rows)}</p><p class="k">questions</p></td>'
        f'<td style="width:20%"><p class="n">{h(_num(summary["total"]))}</p><p class="k">{h(basis)} counted</p></td>'
        f'<td style="width:20%"><p class="n">{summary["lower_order_pct"]:g}%</p><p class="k">lower order (Remember, Understand)</p></td>'
        f'<td style="width:20%"><p class="n">{summary["higher_order_pct"]:g}%</p><p class="k">higher order (Analyze and above)</p></td>'
        f'<td style="width:20%"><p class="n">{len([c for c in summary["clo"] if c["pct"] > 0])} of {len(course.clos)}</p>'
        '<p class="k">CLOs assessed</p></td></tr></table>'
    )

    # Bloom and CLO distributions, one flat table each (the layout engine cannot nest tables).
    by_level = {b["level"]: b for b in summary["bloom"]}
    out.append(f'<h2>Bloom levels by {h(basis)}</h2><table><tr><th style="width:130pt">Level</th>'
               '<th style="width:50pt">Tag</th><th>Share</th><th class="r" style="width:70pt">Share %</th></tr>')
    for lv in BLOOM_ORDER:
        pct = by_level.get(lv, {}).get("pct", 0)
        out.append(f"<tr><td>{h(lv)}</td><td>{BLOOM_TAG[lv]}</td><td>{_bar(pct, BLOOM_FILL[lv])}</td>"
                   f'<td class="r">{pct:g}%</td></tr>')
    if summary["bloom_unclassified_pct"]:
        u = summary["bloom_unclassified_pct"]
        out.append(f'<tr><td>Not classified</td><td></td><td>{_bar(u, RULE)}</td><td class="r">{u:g}%</td></tr>')
    out.append("</table>")

    desc = {c.code: c.description for c in course.clos}
    out.append(f"<h2>Learning outcomes by {h(basis)}</h2>")
    if summary["clo"] or summary["clo_unmapped_pct"]:
        out.append('<table><tr><th style="width:55pt">CLO</th><th style="width:55pt">PLO</th>'
                   '<th style="width:330pt">Outcome</th><th>Share</th><th class="r" style="width:70pt">Share %</th></tr>')
        for c in summary["clo"]:
            out.append(f'<tr><td><b>{h(c["code"])}</b></td><td>{h(c["plo"])}</td>'
                       f'<td><span class="small">{h(desc.get(c["code"], ""))}</span></td>'
                       f'<td>{_bar(c["pct"])}</td><td class="r">{c["pct"]:g}%</td></tr>')
        if summary["clo_unmapped_pct"]:
            u = summary["clo_unmapped_pct"]
            out.append(f'<tr><td><b>None</b></td><td></td><td><span class="small">Questions not matched to a CLO</span></td>'
                       f'<td>{_bar(u, RULE)}</td><td class="r">{u:g}%</td></tr>')
        out.append("</table>")
    else:
        out.append('<p class="small">No learning outcomes are defined for this course.</p>')

    out.append("<h2>Department rules</h2>")
    if summary["checks"]:
        out.append("<table><tr><th>Rule</th><th>Result</th><th>Detail</th></tr>")
        for c in summary["checks"]:
            out.append(f"<tr><td><b>{h(c['title'])}</b></td><td>{_status(c['status'])}</td><td>{h(c['summary'])}</td></tr>")
        out.append("</table>")
    else:
        out.append('<p class="small">No department rules are set for this course.</p>')

    out.append(
        "<h2>Question mapping</h2><table><tr>"
        '<th>Q</th><th class="r">Marks</th><th>CLO</th><th>PLO</th><th>Bloom level</th>'
        '<th class="r">Confidence</th><th>Printed CLO / Bloom</th><th>Check</th><th>Review</th><th>Lecture evidence</th></tr>'
    )
    for r in rows:
        b = r.result.bloom if r.result else None
        conf = f"{b.confidence:.2f}" if b and b.level else ""
        if b and b.needs_confirmation:
            conf += " · confirm"
        printed = " / ".join(x for x in (r.q.declared_clo, r.q.declared_bloom) if x) or "-"
        out.append(
            f"<tr><td><b>{h(r.q.label)}</b></td><td class=\"r\">{h(_num(r.q.marks))}</td><td>{h(_clo(r))}</td>"
            f"<td>{h(r.plo)}</td><td>{h(_bloom(r))}</td><td class=\"r\">{h(conf)}</td><td>{h(printed)}</td>"
            f"<td>{_verdict(r.result.verdict if r.result else None)}</td>"
            f"<td>{'Approved' if r.approved else 'Pending'}</td>"
            f"<td><span class=\"small\">{h('; '.join(label for label, _ in _evidence(r.result)) or '-')}</span></td></tr>"
        )
    out.append("</table>")
    out.append(f'<p class="note">{h(WORDING_NOTE)}</p>')

    return render("".join(out), css=CSS, title=f"Outcomes report, {paper.title}", landscape=True,
                  footer=f"{_course_line(course)} · {paper.title} · Outcomes report")  # fmt: skip


# =========================================================================== before and after

_O_CLASS = {"passed": "v-pass", "fixed": "v-pass", "not_passed": "v-flag", "not_checked": "v-none"}
_O_MARK = {"passed": "●", "fixed": "◆", "not_passed": "▲", "not_checked": "·"}
_C_CLASS = {"fixed": "v-pass", "improved": "v-pass", "still_open": "v-flag", "new_issue": "v-flag",
            "same": "v-none", "worse": "v-note"}  # fmt: skip

CHANGES_CSS = CSS + f"""
.ins {{ background-color: #e4e4e7; font-weight: bold; }}
.del {{ text-decoration: line-through; color: {FAINT}; }}
.side td, .side td * {{ font-family: serif; font-size: 10.5pt; line-height: 1.45; }}
.side td {{ width: 50%; }}
.side th {{ width: 50%; }}
.group {{ font-size: 12pt; }}
"""


def _outcome(o: str) -> str:
    from .changes import OUTCOME_WORD

    word = OUTCOME_WORD.get(o, o).replace(" ", "&#160;")
    return f'<span class="{_O_CLASS.get(o, "")}">{_O_MARK.get(o, "")}&#160;{word}</span>'


def _diff_html(diff: list[tuple[str, str]], side: str) -> str:
    """One side of the comparison: `before` shows removals struck, `after` shows additions shaded."""
    out = []
    for op, text in diff:
        if op == "eq":
            out.append(h(text))
        elif op == "del" and side == "before":
            out.append(f'<span class="del">{h(text)}</span>')
        elif op == "ins" and side == "after":
            out.append(f'<span class="ins">{h(text)}</span>')
    return "".join(out)


def changes_pdf(course: Course, paper: Paper) -> bytes:
    from .changes import AFTER_WORD, AI_WORD, CHANGE_WORD, OUTCOME_ORDER, OUTCOME_WORD, paper_changes

    data = paper_changes(course, paper)
    changes = data["questions"]
    counts = data["counts"]
    out: list[str] = [_title_block("Before and after", course, paper)]

    stats = [
        (len(changes), "questions"),
        (counts["fixed"], "fixed"),
        (counts["not_passed"], "not passed"),
        (counts["passed"], "passed"),
        (data["ai"]["accepted"], "AI rewrites accepted"),
    ]
    out.append('<table class="stat" style="margin:14pt 0 4pt 0"><tr>')
    out.extend(f'<td style="width:20%"><p class="n">{n}</p><p class="k">{h(k)}</p></td>' for n, k in stats)
    out.append("</tr></table>")
    out.append(
        '<p class="note">Left: the question as set. Right: the wording after the check, either the wording you '
        "approved or, while a question waits for review, the AI rewrite that passed. Removed words are "
        '<span class="del">struck through</span>; added words are <span class="ins">shaded and bold</span>. '
        "● passed &#160; ◆ fixed &#160; ▲ not passed.</p>"
    )

    ordered = sorted(changes, key=lambda c: OUTCOME_ORDER.index(c.outcome))
    out.append("<h2>Overview</h2><table><tr><th>Question</th><th>Outcome</th><th>Check as set</th>"
               "<th>Check after</th><th>Wording</th><th>AI suggestion</th></tr>")  # fmt: skip
    for c in ordered:
        fixed = sum(d.change == "fixed" for d in c.checks)
        out.append(
            f"<tr><td><b>{h(c.label)}</b></td><td>{_outcome(c.outcome)}</td>"
            f"<td>{_verdict(c.before_verdict or None)}</td><td>{_verdict(c.after_verdict or None)}</td>"
            f"<td>{'Changed' if c.changed else 'Unchanged'}{f' · {fixed} check(s) fixed' if fixed else ''}</td>"
            f"<td>{h(AI_WORD.get(c.ai, c.ai))}</td></tr>"
        )
    out.append("</table>")

    for outcome in OUTCOME_ORDER:
        group = [c for c in changes if c.outcome == outcome]
        if not group:
            continue
        out.append(f'<h2 class="group">{_outcome(outcome)} &#160;<span class="meta">{len(group)} question(s)</span></h2>')
        for c in group:
            out.append(_change_section(c, AFTER_WORD, AI_WORD, CHANGE_WORD))

    return render("".join(out), css=CHANGES_CSS, title=f"Before and after, {paper.title}", landscape=True,
                  footer=f"{_course_line(course)} · {paper.title} · Before and after")  # fmt: skip


def _change_section(c, after_word: dict, ai_word: dict, change_word: dict) -> str:
    out = [f"<h3>{h(c.label)}{' · ' + h(_num(c.marks)) + ' marks' if c.marks else ''} &#160; {_outcome(c.outcome)}</h3>"]
    if c.context.strip():
        out.append(f'<p class="label">SHARED INTRODUCTION</p><p class="quote">{h(c.context.strip())}</p>')
    if c.changed:
        out.append(
            '<table class="side"><tr>'
            f"<th>BEFORE: AS SET &#160; {_verdict(c.before_verdict or None)}</th>"
            f"<th>AFTER: {h(after_word.get(c.after_kind, '').upper())} &#160; {_verdict(c.after_verdict or None)}</th></tr>"
            f"<tr><td>{_diff_html(c.diff, 'before')}</td><td>{_diff_html(c.diff, 'after')}</td></tr></table>"
        )
    else:
        out.append(f'<p class="label">WORDING, UNCHANGED &#160; {_verdict(c.before_verdict or None)}</p>'
                   f'<p class="wording">{h(c.before_text)}</p>')  # fmt: skip

    line = f"<b>AI suggestion:</b> {h(ai_word.get(c.ai, c.ai))}."
    if c.change_summary:
        line += f" What changed: {h(c.change_summary)}"
    out.append(f'<p class="small" style="margin-top:6pt">{line}</p>')
    if c.ai in ("not_used", "rejected") and c.ai_text and c.ai_text.strip() != c.after_text.strip():
        heading = "AI REWRITE YOU REJECTED" if c.ai == "rejected" else "AI REWRITE YOU DID NOT USE"
        out.append(f'<p class="label">{heading} &#160; {_verdict(c.ai_verdict or None)}</p>'
                   f'<p class="quote">{h(c.ai_text)}</p>')  # fmt: skip

    moved = [d for d in c.checks if d.change != "same"]
    if moved or (c.checks and c.outcome != "passed"):
        out.append('<table style="margin-top:4pt"><tr><th style="width:120pt">Check</th><th style="width:80pt">Before</th>'
                   '<th style="width:80pt">After</th><th style="width:80pt">Change</th><th>Finding after</th></tr>')  # fmt: skip
        for d in c.checks:
            out.append(
                f"<tr><td><b>{h(d.title)}</b></td><td>{_status(d.before) if d.before else '-'}</td>"
                f"<td>{_status(d.after) if d.after else '-'}</td>"
                f'<td><span class="{_C_CLASS.get(d.change, "")}">{h(change_word.get(d.change, d.change))}</span></td>'
                f"<td>{h(d.after_summary or d.before_summary)}</td></tr>"
            )
        out.append("</table>")
    elif c.checks:
        out.append('<p class="small">Every check gave the same result before and after.</p>')
    for n in c.notes:
        out.append(f'<p class="small">Note: {h(n)}</p>')
    if c.teacher_note.strip():
        out.append(f'<p class="small"><b>Your note:</b> {h(c.teacher_note.strip())}</p>')
    return "".join(out)
