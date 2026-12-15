"""Write the sample course to real files (PPTX, PDF, VTT, DOCX) and load it like any upload."""

from __future__ import annotations

import re
import shutil
import uuid
from pathlib import Path

from ..db import CLO, Course, Lecture, Paper, Question
from ..ingest.parsers import extract_paper_text
from ..paper.parse import parse_with_rules
from ..runtime import Runtime
from ..services import ingest_lecture, next_ref_prefix
from . import content

_ASCII = {
    "−": "-", "–": "-", "—": "-", "₂": "2", "²": "^2", "×": "x", "≤": "<=", "≥": ">=", "…": "...", "·": "*",
    "“": '"', "”": '"', "‘": "'", "’": "'", "Δ": "delta ", "é": "e",
}


def _ascii(s: str) -> str:
    for a, b in _ASCII.items():
        s = s.replace(a, b)
    return s


def _file_stem(title: str) -> str:
    """A title as a file name. Windows reads a colon as a hidden data stream and shows an empty file."""
    return re.sub(r'\s*[:/\\|]\s*', " - ", re.sub(r'[<>"?*]', "", title)).strip()


def write_pptx(path: Path, slides: list[content.Slide]) -> None:
    from pptx import Presentation

    prs = Presentation()
    for i, (title, bullets, notes) in enumerate(slides):
        layout = prs.slide_layouts[0 if i == 0 else 1]
        slide = prs.slides.add_slide(layout)
        slide.shapes.title.text = title
        body = slide.placeholders[1]
        tf = body.text_frame
        tf.text = bullets[0] if bullets else ""
        for b in bullets[1:]:
            tf.add_paragraph().text = b
        if notes:
            slide.notes_slide.notes_text_frame.text = notes
    prs.save(str(path))


def write_pdf(path: Path, slides: list[content.Slide]) -> None:
    import pymupdf as fitz

    doc = fitz.open()
    for title, bullets, _notes in slides:
        page = doc.new_page(width=720, height=405)
        if page.insert_textbox(fitz.Rect(48, 24, 672, 104), _ascii(title), fontsize=24, fontname="hebo") < 0:
            raise ValueError(f"Slide title '{title}' does not fit on a PDF page.")
        body = "\n".join(f"- {_ascii(b)}" for b in bullets)
        spare = page.insert_textbox(fitz.Rect(48, 112, 672, 390), body, fontsize=14, fontname="helv", lineheight=1.5)
        if spare < 0:  # pymupdf writes nothing when the text does not fit
            raise ValueError(f"Slide '{title}' does not fit on a PDF page; shorten its bullets.")
    doc.save(str(path))
    doc.close()


def write_vtt(path: Path, cues: list[tuple[int, str]]) -> None:
    def ts(sec: int) -> str:
        return f"{sec // 3600:02d}:{(sec % 3600) // 60:02d}:{sec % 60:02d}.000"

    lines = ["WEBVTT", ""]
    for i, (start, text) in enumerate(cues):
        end = cues[i + 1][0] if i + 1 < len(cues) else start + 12
        lines += [f"{ts(start)} --> {ts(end)}", text, ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def _sections(p: dict) -> list[dict]:
    """Both sample papers as sections of questions; the midterm is one untitled section."""
    if "sections" in p:
        return p["sections"]
    return [{"title": "", "marks": p["total_marks"], "questions": p["questions"]}]


def _rows(p: dict) -> list[tuple[str, str, int | float, str, str]]:
    """Every answerable unit as (label, text, marks, CLO, Bloom tag), in paper order."""
    out = []
    for sec in _sections(p):
        for q in sec["questions"]:
            if "parts" in q:
                out += [(f"{q['label']}({letter})", text, m, clo, bl) for letter, text, m, clo, bl in q["parts"]]
            else:
                out.append((q["label"], q["text"], q["marks"], q["clo"], q.get("bloom", "")))
    return out


def write_paper_docx(path: Path, p: dict | None = None) -> None:
    """Lay a sample paper out the way a conventional OBE exam paper is set.

    Header block, candidate details, numbered instructions, a question-wise
    CLO and Bloom table, then the questions in one ruled table with a part
    heading row for each section and CLO, Bloom and marks columns.
    """
    import docx
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm, Pt, RGBColor

    p = p or content.PAPER
    has_bloom = any(r[4] for r in _rows(p))
    d = docx.Document()
    sec = d.sections[0]
    sec.page_height, sec.page_width = Cm(29.7), Cm(21.0)
    sec.left_margin = sec.right_margin = Cm(2.0)
    sec.top_margin = sec.bottom_margin = Cm(1.8)
    base = d.styles["Normal"]
    base.font.name = "Calibri"
    base.font.size = Pt(11)

    def line(text: str = "", *, bold=False, size: float | None = None, center=False, after: float = 4, grey=False):
        para = d.add_paragraph()
        para.paragraph_format.space_after = Pt(after)
        if center:
            para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        if text:
            run = para.add_run(text)
            run.bold = bold
            if size:
                run.font.size = Pt(size)
            if grey:
                run.font.color.rgb = RGBColor(0x55, 0x5B, 0x66)
        return para

    def shade(cell, hex_fill: str) -> None:
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        tc_pr = cell._tc.get_or_add_tcPr()
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), hex_fill)
        tc_pr.append(shd)

    # Header
    line(content.INSTITUTION, bold=True, size=16, center=True, after=0)
    line(content.DEPARTMENT, size=12, center=True, after=2)
    line(p["title"], bold=True, size=14, center=True, after=10)
    facts = d.add_table(rows=3, cols=2)
    facts.style = "Table Grid"
    cells = [
        f"Course: {content.COURSE['code']} {content.COURSE['title']}",
        f"Instructor: {content.INSTRUCTOR}",
        f"Teaching week: {p['week']}",
        f"Time allowed: {p['time_allowed']}",
        f"Maximum marks: {p['total_marks']:g}",
        f"Term: {content.COURSE['term']}",
    ]
    for i, text in enumerate(cells):
        facts.cell(i // 2, i % 2).text = text
    line(after=2)
    line("Name: ______________________________    Registration No.: __________________", after=10)

    # Instructions
    line("Instructions to candidates", bold=True, after=2)
    for i, text in enumerate(p.get("instruction_list") or [p["instructions"]], 1):
        line(f"{i}. {text}", after=1)
    line(after=6)

    # Question-wise distribution (on the cover, before the questions, as most OBE papers set it)
    rows = _rows(p)
    line("Question-wise distribution", bold=True, after=2)
    head = ["Question", "Marks", "CLO"] + (["Bloom level"] if has_bloom else [])
    spec = d.add_table(rows=1, cols=len(head))
    spec.style = "Table Grid"
    spec.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, h in enumerate(head):
        spec.rows[0].cells[i].text = h
        shade(spec.rows[0].cells[i], "E7EAF0")
    for label, _text, marks, clo, bloom in rows:
        r = spec.add_row().cells
        vals = [label.removeprefix("Q"), f"{marks:g}", clo] + ([bloom] if has_bloom else [])
        for i, v in enumerate(vals):
            r[i].text = v
    tot = spec.add_row().cells
    tot[0].text, tot[1].text = "Total", f"{p['total_marks']:g}"
    line(after=10)

    # The questions
    cols = ["No.", "Question", "CLO"] + (["Bloom"] if has_bloom else []) + ["Marks"]
    qt = d.add_table(rows=1, cols=len(cols))
    qt.style = "Table Grid"
    widths = [Cm(1.4), Cm(11.6), Cm(1.6)] + ([Cm(1.4)] if has_bloom else []) + [Cm(1.4)]
    for i, h in enumerate(cols):
        qt.rows[0].cells[i].text = h
        shade(qt.rows[0].cells[i], "E7EAF0")

    def qrow(vals: list[str]) -> None:
        r = qt.add_row().cells
        for i, v in enumerate(vals):
            r[i].text = v

    for section in _sections(p):
        if section["title"]:
            r = qt.add_row().cells
            merged = r[0].merge(r[-1])
            merged.text = f"{section['title']} ({section['marks']:g} marks)"
            shade(merged, "F3F4F7")
        for q in section["questions"]:
            if "parts" in q:
                stem = qt.add_row().cells
                stem[0].text = q["label"]
                stem[1].text = q["stem"]
                for letter, text, marks, clo, bloom in q["parts"]:
                    qrow([f"({letter})", text, clo] + ([bloom] if has_bloom else []) + [f"{marks:g}"])
            else:
                qrow([q["label"], q["text"], q["clo"]] + ([q.get("bloom", "")] if has_bloom else []) + [f"{q['marks']:g}"])
    for row in qt.rows:
        for i, w in enumerate(widths):
            row.cells[i].width = w
    line(after=10)
    line("End of paper", center=True, grey=True)
    d.save(str(path))


def build_files(out_dir: Path) -> dict[str, Path]:
    """Write every sample file into out_dir. Returns {key: path}."""
    out_dir.mkdir(parents=True, exist_ok=True)
    files: dict[str, Path] = {}
    for lec in content.LECTURES:
        stem = f"Lecture {lec['number']:02d} - {_file_stem(lec['title'])}"
        if lec["format"] == "pdf":
            path = out_dir / f"{stem}.pdf"
            write_pdf(path, lec["slides"])
        else:
            path = out_dir / f"{stem}.pptx"
            write_pptx(path, lec["slides"])
        files[f"L{lec['number']}"] = path
    t = content.TRANSCRIPT
    files[f"L{t['number']}-transcript"] = out_dir / f"Lecture {t['number']:02d} - recording transcript.vtt"
    write_vtt(files[f"L{t['number']}-transcript"], t["cues"])
    files["paper"] = out_dir / f"{content.COURSE['code']} Mid-Semester Exam.docx"
    write_paper_docx(files["paper"], content.PAPER)
    files["final"] = out_dir / f"{content.COURSE['code']} End-Semester Exam.docx"
    write_paper_docx(files["final"], content.FINAL)
    return files


def _add_paper(s, course_id: int, p: dict, src: Path, store) -> None:
    """Store a sample paper file and its rule-parsed questions, already confirmed."""
    stored = store(src)
    raw, _warn = extract_paper_text(Path(stored))
    parsed = parse_with_rules(raw)
    paper = Paper(
        course_id=course_id, title=p["title"], assessment_type=p["assessment_type"], week=p["week"],
        total_marks=p["total_marks"], instructions=p["instructions"], filename=src.name,
        stored_path=stored, raw_text=raw, parsed_by="rules", parse_warnings=[], questions_confirmed=1,
    )  # fmt: skip
    s.add(paper)
    s.flush()
    for i, q in enumerate(parsed.questions):
        s.add(
            Question(
                paper_id=paper.id, position=i, label=q.label, context=q.context, text=q.text,
                marks=q.marks, declared_clo=q.clo, declared_bloom=q.bloom, source_match=q.source_match,
            )
        )  # fmt: skip


def add_missing_sample_papers(rt: Runtime, course_id: int) -> int:
    """Give a sample course created before the final existed its final paper. Returns papers added."""
    with rt.db.session() as s:
        titles = {p.title for p in s.get(Course, course_id).papers}
    wanted = [(key, p) for key, p in (("paper", content.PAPER), ("final", content.FINAL)) if p["title"] not in titles]
    if not wanted:
        return 0
    staging = rt.settings.data_dir / "sample_files"
    files = build_files(staging)

    def store(src: Path) -> str:
        dest = rt.settings.upload_dir / f"{uuid.uuid4().hex}{src.suffix.lower()}"
        shutil.copyfile(src, dest)
        return str(dest)

    with rt.db.session() as s:
        for key, p in wanted:
            _add_paper(s, course_id, p, files[key], store)
    return len(wanted)


def install_sample(rt: Runtime) -> int:
    """Create the sample course in the database from generated files. Returns the course id."""
    staging = rt.settings.data_dir / "sample_files"
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
    files = build_files(staging)

    def store(src: Path) -> str:
        dest = rt.settings.upload_dir / f"{uuid.uuid4().hex}{src.suffix.lower()}"
        shutil.copyfile(src, dest)
        return str(dest)

    lecture_ids: list[int] = []
    with rt.db.session() as s:
        course = Course(**content.COURSE, rules=content.RULES, is_sample=1)
        s.add(course)
        s.flush()
        for i, c in enumerate(content.CLOS):
            s.add(CLO(course_id=course.id, position=i, **c))

        materials = [
            (lec["number"], lec["week"], lec["title"], "slides", files[f"L{lec['number']}"]) for lec in content.LECTURES
        ]
        t = content.TRANSCRIPT
        materials.append((t["number"], t["week"], t["title"], "transcript", files[f"L{t['number']}-transcript"]))
        for number, week, title, kind, path in materials:
            lec = Lecture(
                course_id=course.id, number=number, week=week, title=title, kind=kind,
                ref_prefix=next_ref_prefix(s, course.id, number),
                filename=path.name, stored_path=store(path), status="processing",
            )  # fmt: skip
            s.add(lec)
            s.flush()
            lecture_ids.append(lec.id)

        # The midterm first: tests and the eval harness address the course's first paper.
        _add_paper(s, course.id, content.PAPER, files["paper"], store)
        _add_paper(s, course.id, content.FINAL, files["final"], store)
        course_id = course.id

    for lid in lecture_ids:
        ingest_lecture(rt, lid)
    return course_id
