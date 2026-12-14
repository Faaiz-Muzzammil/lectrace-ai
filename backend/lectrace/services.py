"""Units of work behind the API: ingest a lecture, build the graph, run an audit."""

from __future__ import annotations

import hashlib
import logging
import time
from typing import Any

from sqlalchemy import delete, func, select

from .agents.common import AuditContext
from .agents.concept import build_course_graph
from .agents.coverage import QuestionInput
from .agents.schemas import DeptRules, QuestionAuditResult
from .db import (
    Attestation,
    AuditRun,
    Chunk,
    Course,
    Lecture,
    Paper,
    Question,
    QuestionAudit,
    RunEvent,
    utcnow,
)
from .ingest.parsers import ParseError, parse_lecture_file, split_long_text
from .knowledge.graph import ConceptGraph
from .llm import LLMError, Trace
from .llm.client import RunCancelled
from .paper.checks import question_list_issues
from .pipeline.paper_graph import audit_paper
from .pipeline.question_graph import QuestionOutcome, audit_question
from .pipeline.rules import paper_checks
from .runtime import Runtime

log = logging.getLogger("lectrace")

UNIT_LETTER = {"slide": "S", "page": "P", "segment": "T", "section": "N"}


class UserError(Exception):
    """A problem the teacher can fix; the message is shown as-is."""


PAID_TIER_MESSAGE = (
    "Your own exam papers are only sent to Gemini on the paid tier, which Google does not use for training. "
    "If your key is on the paid tier, set LECTRACE_GEMINI_PAID_TIER=true in backend/.env and restart the server. "
    "The sample course can be audited without it."
)


def papers_may_use_model(settings, course: Course) -> bool:
    """True when this course's papers may be sent to the model: paid tier confirmed, or the sample course."""
    return bool(settings.gemini_paid_tier or course.is_sample)


def require_private_model(settings, course: Course) -> None:
    if not papers_may_use_model(settings, course):
        raise UserError(PAID_TIER_MESSAGE)


# =========================================================================== lectures


def next_ref_prefix(s, course_id: int, number: int, exclude_id: int | None = None) -> str:
    """'L6' for the first material of lecture 6, then 'L6b', 'L6c' …"""
    q = select(Lecture.ref_prefix).where(Lecture.course_id == course_id, Lecture.number == number)
    if exclude_id is not None:
        q = q.where(Lecture.id != exclude_id)
    used = set(s.scalars(q))
    base = f"L{number}"
    if base not in used:
        return base
    for letter in "bcdefghijklmnopqrstuvwxyz":
        if f"{base}{letter}" not in used:
            return f"{base}{letter}"
    raise UserError(f"Lecture {number} already has the maximum number of files attached.")


def material_changed(s, course_id: int, reason: str, *, graph: bool = True) -> None:
    """Record that something audits depend on has changed, so earlier results show as out of date."""
    course = s.get(Course, course_id)
    if course is None:
        return
    course.material_version = (course.material_version or 0) + 1
    course.material_note = reason[:300]
    course.material_changed_at = utcnow()
    if graph and course.graph_status == "ready":
        course.graph_status = "stale"


def mark_graph_stale(s, course_id: int, reason: str = "Course material changed") -> None:
    material_changed(s, course_id, reason, graph=True)


def ingest_lecture(rt: Runtime, lecture_id: int) -> None:
    """Parse an uploaded file into citable passages and index them."""
    with rt.db.session() as s:
        lec = s.get(Lecture, lecture_id)
        if lec is None:
            return
        path, kind, course_id = lec.stored_path, lec.kind, lec.course_id
        prefix, number, week, lecture_title = lec.ref_prefix, lec.number, lec.week, lec.title
        media_mime, transcript_path = lec.media_mime, lec.transcript_path

    def fail(message: str) -> None:
        with rt.db.session() as s:
            lec = s.get(Lecture, lecture_id)
            if lec is not None:
                lec.status, lec.error = "error", message

    from pathlib import Path

    duration = 0
    try:
        if media_mime:
            recording = _read_recording(rt, lecture_id, Path(path), transcript_path, f"Lecture {number}: {lecture_title}")
            doc, duration = recording.doc, recording.duration_s
            doc.warnings, doc.notes = list(doc.warnings) + recording.warnings, list(doc.notes) + recording.notes
        else:
            doc = parse_lecture_file(Path(path), kind=kind, pdf_engine=rt.settings.pdf_engine)
    except (ParseError, UserError) as e:
        fail(str(e))
        return
    except RunCancelled:
        fail("Reading was stopped. Use Try again to read the file again.")
        return
    except LLMError as e:
        fail(f"The recording could not be transcribed: {e} Use Try again, or attach the lecture's transcript.")
        return
    except Exception as e:
        log.exception("Parsing lecture %s failed", lecture_id)
        fail(f"The file could not be read: {e}")
        return

    vision_warnings, vision_notes = _read_pictures(rt, lecture_id, doc, f"Lecture {number}: {lecture_title}")
    doc.units = [u for u in doc.units if u.text.strip()]
    if not doc.units:
        fail(
            "No text could be read from this file. Its pages are pictures only"
            + (", and none of them could be read." if rt.llm.available else
               "; add a Gemini API key so they can be read, then use Try again.")
        )
        return

    rows: list[Chunk] = []
    digest = hashlib.sha256()
    for unit in doc.units:
        digest.update(unit.text.encode("utf-8"))
        parts = split_long_text(unit.text)
        letter = UNIT_LETTER.get(unit.kind, "U")
        for i, part in enumerate(parts, start=1):
            ref = f"{prefix}-{letter}{unit.no}" + (f".{i}" if len(parts) > 1 else "")
            locator = unit.locator + (f" (part {i} of {len(parts)})" if len(parts) > 1 else "")
            rows.append(
                Chunk(
                    course_id=course_id, lecture_id=lecture_id, ref=ref, source="lecture",
                    lecture_no=number, week=week, unit_no=unit.no, part_no=i,
                    locator=locator, title=unit.title[:300], lecture_title=lecture_title[:200], text=part,
                    start_s=unit.start, end_s=unit.end,
                )
            )  # fmt: skip
    content_hash = digest.hexdigest()

    try:
        with rt.db.session() as s:
            lec = s.get(Lecture, lecture_id)
            if lec is None:
                return
            old_refs = list(s.scalars(select(Chunk.ref).where(Chunk.lecture_id == lecture_id)))
            s.execute(delete(Chunk).where(Chunk.lecture_id == lecture_id))
            s.flush()
            s.add_all(rows)
            s.flush()
            warnings = list(doc.warnings)
            twin = s.scalars(
                select(Lecture).where(
                    Lecture.course_id == course_id, Lecture.content_hash == content_hash, Lecture.id != lecture_id
                )
            ).first()
            if twin is not None:
                warnings.append(
                    f"This file has the same content as “{twin.filename}” (Lecture {twin.number}). "
                    "If that is a duplicate upload, delete one of them."
                )
            lec.unit_count, lec.char_count = len(doc.units), doc.char_count
            lec.duration_s = int(duration or 0)
            lec.parser, lec.warnings, lec.content_hash = doc.parser, warnings + vision_warnings, content_hash
            lec.notes, lec.progress = list(doc.notes) + vision_notes, ""
            for r in rows:
                s.expunge(r)
        rt.index.remove_refs(course_id, old_refs)
        rt.index.add_chunks(course_id, rows)
    except Exception as e:
        log.exception("Indexing lecture %s failed", lecture_id)
        with rt.db.session() as s:
            s.execute(delete(Chunk).where(Chunk.lecture_id == lecture_id))
        rt.index.invalidate(course_id)
        fail(f"The file was read but could not be indexed: {e}")
        return

    with rt.db.session() as s:
        lec = s.get(Lecture, lecture_id)
        if lec is not None:
            lec.status, lec.error = "ready", ""
            lec.concepts_cache = None
            mark_graph_stale(s, course_id, f"Lecture {lec.number} file “{lec.filename}” was added or read again")


def _read_recording(rt: Runtime, lecture_id: int, path, transcript_path: str, context: str):
    """Transcribe a recording, or line up the teacher's transcript with it. Returns a RecordingResult."""
    from pathlib import Path

    from .ingest.media import read_recording
    from .ingest.parsers import parse_transcript_file, sniff

    sniff(path)
    transcript = None
    if transcript_path:
        try:
            transcript = parse_transcript_file(Path(transcript_path))
        except ParseError as e:
            raise UserError(f"The attached transcript could not be read: {e}") from e
    elif not rt.llm.available:
        raise UserError(
            "A recording is transcribed by the AI model, and no Gemini API key is configured. Add a key and use "
            "Try again, or delete this file and upload the recording again with its transcript (.vtt, .srt or .txt)."
        )

    def progress(message: str) -> None:
        with rt.write_lock, rt.db.session() as s:
            lec = s.get(Lecture, lecture_id)
            if lec is not None:
                lec.progress = message[:120]

    return read_recording(
        rt.llm, path, context=context, trace=Trace(token_budget=rt.settings.max_run_tokens),
        transcript=transcript, read_screen=rt.settings.describe_images, on_progress=progress,
    )  # fmt: skip


def _read_pictures(rt: Runtime, lecture_id: int, doc, context: str) -> tuple[list[str], list[str]]:
    """Have the model read slide pictures and scanned pages. Returns (warnings, notes)."""
    from .ingest.parsers import _compact_ranges
    from .ingest.vision import describe_units

    pictured = [u for u in doc.units if u.images]
    if not pictured:
        return [], []
    where = _compact_ranges([u.no for u in pictured])
    word = pictured[0].locator.split()[0].lower() + "s"
    total = doc.image_count
    if not rt.llm.available or not rt.settings.describe_images:
        why = "no Gemini API key is configured" if not rt.llm.available else "picture reading is turned off"
        return [
            f"{total} picture(s) or scanned page(s) ({word} {where}) were not read because {why}. Anything taught "
            "only in them cannot be cited. Add a key, then use Read again."
        ], []

    def progress(done: int, n: int) -> None:
        with rt.write_lock, rt.db.session() as s:
            lec = s.get(Lecture, lecture_id)
            if lec is not None:
                lec.progress = f"Reading pictures: {done} of {n}"

    progress(0, total)
    try:
        report = describe_units(
            rt.llm, doc.units, context=context, trace=Trace(token_budget=rt.settings.max_run_tokens),
            concurrency=rt.settings.concurrency, on_progress=progress,
        )  # fmt: skip
    except LLMError as e:
        return [f"The pictures could not be read ({e}). Use Read again later."], []
    warnings: list[str] = []
    notes: list[str] = []
    if report.read:
        notes.append(
            f"{report.read} picture(s) or scanned page(s) ({word} {where}) were read by AI. Their text is marked "
            "“described by AI” or “read by AI” wherever it is quoted."
        )
    if report.failed:
        warnings.append(
            f"{report.failed} picture(s) could not be read: " + "; ".join(report.failures[:3])
            + (" …" if len(report.failures) > 3 else "") + " Use Read again to retry."
        )
    return warnings, notes


def restamp_lecture(rt: Runtime, s, lec: Lecture, *, number: int, week: int) -> None:
    """Apply a changed lecture number or week to its passages and to the vector index."""
    renumber = number != lec.number
    old_refs: list[str] = []
    if renumber:
        new_prefix = next_ref_prefix(s, lec.course_id, number, exclude_id=lec.id)
        old_prefix = lec.ref_prefix
        lec.ref_prefix = new_prefix
    lec.number, lec.week = number, week
    chunks = list(s.scalars(select(Chunk).where(Chunk.lecture_id == lec.id)))
    for c in chunks:
        if renumber:
            old_refs.append(c.ref)
            c.ref = new_prefix + c.ref[len(old_prefix) :]
        c.lecture_no, c.week = number, week
    s.flush()
    if renumber:
        rt.index.remove_refs(lec.course_id, old_refs)
        rt.index.add_chunks(lec.course_id, chunks)
        lec.concepts_cache = None  # stored concept refs point at the old names
    else:
        rt.index.update_week(lec.course_id, chunks)
    mark_graph_stale(s, lec.course_id, f"“{lec.filename}” was moved to Lecture {number}, Week {week}")


def delete_lecture(rt: Runtime, s, lec: Lecture) -> None:
    refs = list(s.scalars(select(Chunk.ref).where(Chunk.lecture_id == lec.id)))
    course_id, path, name, transcript = lec.course_id, lec.stored_path, lec.filename, lec.transcript_path
    s.delete(lec)
    s.flush()
    rt.index.remove_refs(course_id, refs)
    mark_graph_stale(s, course_id, f"Lecture file “{name}” was deleted")
    _unlink(path)
    _unlink(transcript)


def _unlink(path: str) -> None:
    if not path:
        return
    try:
        from pathlib import Path

        Path(path).unlink(missing_ok=True)
    except OSError:
        pass


# =========================================================================== attestations


def add_attestation(rt: Runtime, s, course_id: int, *, kind: str, concept: str, week: int | None, note: str) -> Attestation:
    att = Attestation(course_id=course_id, kind=kind, concept=concept.strip(), week=week, note=note.strip())
    s.add(att)
    s.flush()
    if kind == "verbal":
        text = f"Teacher attestation: “{att.concept}” was covered verbally in class in Week {week}."
        if att.note:
            text += f" Teacher's note: {att.note}"
        chunk = Chunk(
            course_id=course_id, attestation_id=att.id, ref=f"V{att.id}", source="attested",
            lecture_no=0, week=int(week or 0), unit_no=att.id, part_no=1,
            locator="Covered verbally", title=att.concept, text=text,
        )  # fmt: skip
        s.add(chunk)
        s.flush()
        rt.index.add_chunks(course_id, [chunk])
    what = f"covered verbally in Week {week}" if kind == "verbal" else "assumed prior knowledge"
    mark_graph_stale(s, course_id, f"Attestation recorded: “{att.concept}” {what}")
    return att


def delete_attestation(rt: Runtime, s, att: Attestation) -> None:
    refs = list(s.scalars(select(Chunk.ref).where(Chunk.attestation_id == att.id)))
    course_id, concept = att.course_id, att.concept
    s.execute(delete(Chunk).where(Chunk.attestation_id == att.id))
    s.delete(att)
    s.flush()
    rt.index.remove_refs(course_id, refs)
    mark_graph_stale(s, course_id, f"Attestation removed: “{concept}”")


# =========================================================================== events


def event_sink(rt: Runtime, run_id: int):
    def sink(ev: dict[str, Any]) -> None:
        with rt.db.session() as s:
            s.add(
                RunEvent(
                    run_id=run_id,
                    question_id=ev.get("question_id"),
                    agent=ev.get("agent", "")[:24],
                    kind=ev.get("kind", "info")[:16],
                    message=ev.get("message", ""),
                    data=ev.get("data"),
                )
            )

    return sink


def _finish(rt: Runtime, run_id: int, status: str, error: str = "", stats: dict[str, Any] | None = None) -> None:
    with rt.db.session() as s:
        run = s.get(AuditRun, run_id)
        if run is None:
            return
        run.status, run.error, run.finished_at = status, error, utcnow()
        if stats:
            run.stats = {**(run.stats or {}), **stats}
    rt.clear_cancel(run_id)


def _trace_stats(trace: Trace, started: float) -> dict[str, Any]:
    return {**{k: int(v) for k, v in trace.stats.items()}, "seconds": round(time.monotonic() - started, 1)}


# =========================================================================== concept graph


def _save_extraction(rt: Runtime, lecture_id: int, entry: dict[str, Any]) -> None:
    with rt.write_lock, rt.db.session() as s:
        lec = s.get(Lecture, lecture_id)
        if lec is not None:
            lec.concepts_cache = entry


def _graph_progress(rt: Runtime, run_id: int, done: int, total: int) -> None:
    with rt.write_lock, rt.db.session() as s:
        run = s.get(AuditRun, run_id)
        if run is not None:
            run.stats = {**(run.stats or {}), "lectures_done": done, "lectures_total": total}


def _build_graph(rt: Runtime, course_id: int, trace: Trace, run_id: int | None = None) -> dict[str, Any]:
    rt.llm.require()
    with rt.db.session() as s:
        course = s.get(Course, course_id)
        if course is None:
            raise UserError("The course no longer exists.")
        name = f"{course.code} {course.title}".strip()
        lectures = [
            {
                "id": lec.id, "number": lec.number, "week": lec.week, "title": lec.title,
                "content_hash": lec.content_hash, "cached": lec.concepts_cache,
            }
            for lec in course.lectures
            if lec.status == "ready"
        ]  # fmt: skip
        atts = [
            {"kind": a.kind, "concept": a.concept, "week": a.week, "ref": f"V{a.id}"} for a in course.attestations
        ]
        if not lectures:
            raise UserError("Upload at least one lecture before building the concept graph.")
        course.graph_status, course.graph_error = "building", ""

    try:
        graph, to_store = build_course_graph(
            rt.llm, rt.index, course_id=course_id, course_name=name, lectures=lectures, attestations=atts, trace=trace,
            concurrency=rt.settings.concurrency,
            on_extracted=lambda lec_id, entry: _save_extraction(rt, lec_id, entry),
            on_progress=lambda done, total: _graph_progress(rt, run_id, done, total) if run_id else None,
        )  # fmt: skip
    except BaseException as e:
        with rt.db.session() as s:
            course = s.get(Course, course_id)
            if course is not None:
                cancelled = isinstance(e, RunCancelled)
                course.graph_status = "stale" if (course.graph or cancelled) else "error"
                course.graph_error = "" if cancelled else str(e)
        raise

    with rt.db.session() as s:
        course = s.get(Course, course_id)
        if course is None:
            raise UserError("The course was deleted while its graph was being built.")
        for lec_id, entry in to_store.items():
            lec = s.get(Lecture, lec_id)
            if lec is not None:
                lec.concepts_cache = entry
        # Material may have changed while the model was working.
        current = {
            lec.id: lec.content_hash for lec in course.lectures if lec.status == "ready"
        }
        unchanged = current == {lec["id"]: lec["content_hash"] for lec in lectures}
        course.graph = graph
        course.graph_built_at = utcnow()
        course.graph_status = "ready" if unchanged else "stale"
        course.graph_error = ""
    return graph


def run_graph_build(rt: Runtime, run_id: int) -> None:
    started = time.monotonic()
    flag = rt.cancel_flag(run_id)
    trace = Trace(sink=event_sink(rt, run_id), is_cancelled=flag.is_set, token_budget=rt.settings.max_run_tokens)
    with rt.db.session() as s:
        run = s.get(AuditRun, run_id)
        if run is None or run.status != "queued":
            rt.clear_cancel(run_id)
            return  # cancelled before a worker picked it up
        run.status, run.started_at, run.model = "running", utcnow(), rt.llm.model
        course_id = run.course_id
    try:
        graph = _build_graph(rt, course_id, trace, run_id)
        _finish(rt, run_id, "completed", stats={**_trace_stats(trace, started), **graph["stats"]})
    except RunCancelled:
        _finish(rt, run_id, "cancelled", stats=_trace_stats(trace, started))
    except (UserError, LLMError) as e:
        trace.emit("concept", "error", str(e))
        _finish(rt, run_id, "failed", str(e), _trace_stats(trace, started))
    except Exception as e:
        log.exception("Graph build %s failed", run_id)
        trace.emit("concept", "error", f"Unexpected error: {e}")
        _finish(rt, run_id, "failed", f"Unexpected error: {e}", _trace_stats(trace, started))


# =========================================================================== audits


def build_context(rt: Runtime, s, course: Course, paper: Paper) -> AuditContext:
    try:
        rules = DeptRules.model_validate(course.rules or {})
    except Exception:
        rules = DeptRules()
    return AuditContext(
        course_id=course.id,
        course_code=course.code,
        course_title=course.title,
        assumed_prior=course.assumed_prior or "",
        prior_attested=[
            a.concept + (f" ({a.note})" if a.note else "") for a in course.attestations if a.kind == "prior"
        ],
        clos=[
            {"code": c.code, "description": c.description, "bloom_level": c.bloom_level, "plo_code": c.plo_code}
            for c in course.clos
        ],
        rules=rules,
        assessment_type=paper.assessment_type,
        assessment_week=paper.week,
        index=rt.index,
        graph=ConceptGraph(course.graph),
        llm=rt.llm,
        max_tool_rounds=rt.settings.max_tool_rounds,
        max_fix_attempts=rt.settings.max_fix_attempts,
        material_version=course.material_version or 0,
        assessment_date=paper.date,
        lecture_dates={lec.id: lec.date for lec in course.lectures if lec.date is not None},
        attestations=[
            {"kind": a.kind, "concept": a.concept, "week": a.week, "ref": f"V{a.id}" if a.kind == "verbal" else ""}
            for a in course.attestations
        ],
    )


def _question_input(q: Question) -> QuestionInput:
    return QuestionInput(
        id=q.id, label=q.label, text=q.text, context=q.context or "", marks=q.marks,
        declared_clo=q.declared_clo or "", declared_bloom=q.declared_bloom or "",
    )  # fmt: skip


def store_outcome(
    rt: Runtime, run_id: int, q: QuestionInput, outcome: QuestionOutcome, ctx: AuditContext | None = None
) -> None:
    # Several questions can finish at once; the progress count is derived from
    # stored rows under a lock so no update is lost.
    with rt.write_lock, rt.db.session() as s:
        if s.get(Question, q.id) is None:
            return  # deleted while the audit ran
        if outcome.error and not outcome.history:
            s.add(
                QuestionAudit(
                    run_id=run_id, question_id=q.id, attempt=0, origin="original", text=q.text,
                    verdict="error", result={"error": outcome.error, "question_id": q.id, "label": q.label},
                    material_version=ctx.material_version if ctx else 0,
                    assessment_week=ctx.assessment_week if ctx else 0,
                )
            )  # fmt: skip
        # A rewrite the teacher already rejected stays rejected when a re-audit produces it again.
        rejected_texts = {
            a.text.strip()
            for a in s.scalars(select(QuestionAudit).where(QuestionAudit.question_id == q.id, QuestionAudit.rejected == 1))
        }
        for r in outcome.history:
            s.add(
                QuestionAudit(
                    run_id=run_id, question_id=q.id, attempt=r.attempt, origin=r.origin, text=r.text,
                    verdict=r.verdict, result=r.model_dump(mode="json"),
                    material_version=ctx.material_version if ctx else 0,
                    assessment_week=ctx.assessment_week if ctx else 0,
                    rejected=int(r.origin != "original" and r.text.strip() in rejected_texts),
                )
            )  # fmt: skip
        s.flush()
        run = s.get(AuditRun, run_id)
        if run is not None:
            done = s.scalar(
                select(func.count(func.distinct(QuestionAudit.question_id))).where(QuestionAudit.run_id == run_id)
            )
            run.stats = {**(run.stats or {}), "questions_done": int(done or 0)}


def run_paper_audit(rt: Runtime, run_id: int) -> None:
    started = time.monotonic()
    flag = rt.cancel_flag(run_id)
    trace = Trace(sink=event_sink(rt, run_id), is_cancelled=flag.is_set, token_budget=rt.settings.max_run_tokens)

    with rt.db.session() as s:
        run = s.get(AuditRun, run_id)
        if run is None or run.paper_id is None or run.status != "queued":
            rt.clear_cancel(run_id)
            return  # cancelled before a worker picked it up
        run.status, run.started_at, run.model = "running", utcnow(), rt.llm.model
        paper_id, course_id = run.paper_id, run.course_id

    try:
        rt.llm.require()
        with rt.db.session() as s:
            paper = s.get(Paper, paper_id)
            course = s.get(Course, course_id)
            if paper is None or course is None:
                raise UserError("The paper no longer exists.")
            questions = [_question_input(q) for q in paper.questions]
            graph_ready = course.graph_status == "ready" and bool(course.graph)
            ready = s.scalar(
                select(func.count()).select_from(Lecture).where(Lecture.course_id == course_id, Lecture.status == "ready")
            )
        if not questions:
            raise UserError("This paper has no questions to audit.")
        if not ready:
            raise UserError("Upload at least one lecture before auditing a paper.")

        if not graph_ready:
            trace.emit("concept", "info", "The concept graph is missing or out of date; building it first.")
            _build_graph(rt, course_id, trace, run_id)

        with rt.db.session() as s:
            paper = s.get(Paper, paper_id)
            course = s.get(Course, course_id)
            ctx = build_context(rt, s, course, paper)
            # A fresh audit replaces earlier results and reopens the review.
            qids = [q.id for q in paper.questions]
            s.execute(delete(QuestionAudit).where(QuestionAudit.question_id.in_(qids)))
            for q in paper.questions:
                q.review_status, q.final_text, q.final_source = "pending", "", ""
                q.final_audit_id, q.reviewed_at = None, None
            run = s.get(AuditRun, run_id)
            run.stats = {"questions_total": len(questions), "questions_done": 0}

        trace.emit(
            "pipeline", "info",
            f"Auditing {len(questions)} question(s) against lectures delivered up to Week {ctx.assessment_week}.",
        )  # fmt: skip
        _outcomes, summary = audit_paper(
            ctx, questions, trace,
            concurrency=rt.settings.audit_concurrency,
            on_done=lambda q, o: store_outcome(rt, run_id, q, o, ctx),
        )  # fmt: skip
        trace.emit(
            "pipeline", "result",
            f"Audit finished: {summary.get('pass', 0)} passed, {summary.get('flag', 0)} passed with notes, "
            f"{summary.get('fail', 0)} need the teacher, {summary.get('fixed', 0)} repaired by the Fix agent"
            + (f", {summary['error']} could not be audited." if summary.get("error") else "."),
        )  # fmt: skip
        # Every question must come back with a result. One that did not is named, so it is not
        # mistaken for a question that passed, and the export stays closed until it is checked.
        with rt.db.session() as s:
            paper = s.get(Paper, paper_id)
            missed = [q.label for q in paper.questions if not any(a.verdict != "error" for a in q.audits)]
        if missed:
            trace.emit(
                "pipeline", "warn",
                f"Not checked: {', '.join(missed)}. Check {'it' if len(missed) == 1 else 'them'} again from the review.",
                {"missed": missed},
            )  # fmt: skip
        _finish(rt, run_id, "completed", stats={**_trace_stats(trace, started), "summary": summary, "missed": missed})
    except RunCancelled:
        trace.emit("pipeline", "warn", "The run was cancelled. Results for finished questions were kept.")
        _finish(rt, run_id, "cancelled", stats=_trace_stats(trace, started))
    except (UserError, LLMError) as e:
        trace.emit("pipeline", "error", str(e))
        _finish(rt, run_id, "failed", str(e), _trace_stats(trace, started))
    except Exception as e:
        log.exception("Audit run %s failed", run_id)
        trace.emit("pipeline", "error", f"Unexpected error: {e}")
        _finish(rt, run_id, "failed", f"Unexpected error: {e}", _trace_stats(trace, started))


def run_question_audit(rt: Runtime, run_id: int, text: str, origin: str, allow_fix: bool) -> None:
    """Audit one wording of one question: a teacher's edit, or a re-audit after new attestations."""
    started = time.monotonic()
    flag = rt.cancel_flag(run_id)
    trace = Trace(sink=event_sink(rt, run_id), is_cancelled=flag.is_set, token_budget=rt.settings.max_run_tokens)

    with rt.db.session() as s:
        run = s.get(AuditRun, run_id)
        if run is None or run.target_question_id is None or run.status != "queued":
            rt.clear_cancel(run_id)
            return  # cancelled before a worker picked it up
        run.status, run.started_at, run.model = "running", utcnow(), rt.llm.model
        run.stats = {"questions_total": 1, "questions_done": 0}
        qid, course_id = run.target_question_id, run.course_id

    try:
        rt.llm.require()
        with rt.db.session() as s:
            course = s.get(Course, course_id)
            graph_ready = course is not None and course.graph_status == "ready" and bool(course.graph)
        if not graph_ready:
            trace.emit("concept", "info", "The concept graph is out of date; rebuilding it first.")
            _build_graph(rt, course_id, trace, run_id)
        with rt.db.session() as s:
            q = s.get(Question, qid)
            if q is None:
                raise UserError("The question no longer exists.")
            ctx = build_context(rt, s, q.paper.course, q.paper)
            qi = _question_input(q)
            base_attempt = s.scalar(select(func.max(QuestionAudit.attempt)).where(QuestionAudit.question_id == qid)) or 0

        outcome = audit_question(ctx, qi, trace, text=text, origin=origin, allow_fix=allow_fix)
        # Number these after anything already stored for the question.
        for i, r in enumerate(outcome.history):
            r.attempt = base_attempt + 1 + i
            if i == 0:
                r.origin = origin  # type: ignore[assignment]
        store_outcome(rt, run_id, qi, outcome, ctx)
        status = "failed" if outcome.error and not outcome.history else "completed"
        _finish(rt, run_id, status, outcome.error, _trace_stats(trace, started))
    except RunCancelled:
        _finish(rt, run_id, "cancelled", stats=_trace_stats(trace, started))
    except (UserError, LLMError) as e:
        trace.emit("pipeline", "error", str(e))
        _finish(rt, run_id, "failed", str(e), _trace_stats(trace, started))
    except Exception as e:
        log.exception("Question audit %s failed", run_id)
        trace.emit("pipeline", "error", f"Unexpected error: {e}")
        _finish(rt, run_id, "failed", f"Unexpected error: {e}", _trace_stats(trace, started))


# =========================================================================== read models


def audit_is_stale(a: QuestionAudit, course: Course, paper: Paper) -> bool:
    """True when the lectures, attestations, rules or assessment week changed after this audit."""
    if (a.material_version or 0) != (course.material_version or 0):
        return True
    return bool(a.assessment_week) and a.assessment_week != paper.week


def effective_audit(q: Question) -> QuestionAudit | None:
    """The audit that currently speaks for a question.

    Approved: the wording the teacher chose. Otherwise the suggestion: the most
    recent wording that passed, else the most recent audit of any kind.
    """
    audits = [a for a in q.audits if a.verdict != "error"]
    if not audits:
        return None
    if q.review_status == "approved" and q.final_audit_id:
        chosen = next((a for a in audits if a.id == q.final_audit_id), None)
        if chosen is not None:
            return chosen
    live = [a for a in audits if not a.rejected]
    return suggested_audit(q) or (live or audits)[-1]


def paper_verdict(q: Question) -> str | None:
    """The check result of the wording that goes into the exported paper.

    Approved: the wording the teacher chose. Pending: the original wording, which stays in
    the paper until a change is approved. A passing suggestion does not count until then.
    """
    audits = [a for a in q.audits if a.verdict != "error"]
    if q.review_status == "approved":
        chosen = next((a for a in audits if a.id == q.final_audit_id), None)
        if chosen is not None:
            return chosen.verdict
    original = [a for a in audits if a.origin == "original"]
    if original:
        return original[-1].verdict
    return audits[-1].verdict if audits else None


def was_fixed(q: Question) -> bool:
    """Failed as set, and the wording now approved for the paper passes."""
    if q.review_status != "approved":
        return False
    first = next((a for a in q.audits if a.origin == "original" and a.verdict != "error"), None)
    return first is not None and first.verdict == "fail" and paper_verdict(q) in ("pass", "flag")


def _labels(labels: list[str]) -> str:
    """Q1 / Q1 and Q2 / Q1, Q2 and Q3."""
    if len(labels) < 2:
        return "".join(labels)
    return ", ".join(labels[:-1]) + " and " + labels[-1]


def _were(labels: list[str]) -> str:
    return "was" if len(labels) == 1 else "were"


def export_check(course: Course, paper: Paper) -> dict[str, Any]:
    """Whether the paper may be exported, and what stands in the way.

    Blockers keep every download closed: a question that was never checked, one with a rewrite the
    teacher rejected but no wording chosen, and any other question still waiting for a decision.
    Warnings do not block: approved wordings checked against older material, wordings approved
    with open flags, and problems in the question list itself.
    """
    blockers: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    def block(key: str, labels: list[str], message: str) -> None:
        blockers.append({"key": key, "level": "block", "labels": labels, "message": message})

    def warn(key: str, labels: list[str], message: str) -> None:
        warnings.append({"key": key, "level": "warn", "labels": labels, "message": message})

    qs = list(paper.questions)
    if not qs:
        block("no_questions", [], "This paper has no questions yet.")
        return {"ready": False, "blockers": blockers, "warnings": warnings}

    unchecked = [q.label for q in qs if not any(a.verdict != "error" for a in q.audits)]
    pending = [q for q in qs if q.review_status != "approved" and q.label not in unchecked]
    rejected = [q.label for q in pending if any(a.rejected for a in q.audits)]
    waiting = [q.label for q in pending if q.label not in rejected]
    if unchecked and len(unchecked) == len(qs) and not any(q.audits for q in qs):
        block("not_checked", unchecked, "The paper has not been checked yet.")
    elif unchecked:
        block("not_checked", unchecked,
              f"{_labels(unchecked)} {_were(unchecked)} not checked. Check "
              f"{'it' if len(unchecked) == 1 else 'them'} again before exporting.")  # fmt: skip
    if rejected:
        block("rejected", rejected,
              f"You rejected the AI rewrite of {_labels(rejected)}. Approve the original wording, "
              "write your own, or restore the rewrite.")  # fmt: skip
    if waiting:
        block("pending", waiting, f"{_labels(waiting)} {'is' if len(waiting) == 1 else 'are'} waiting for your decision.")

    approved = [q for q in qs if q.review_status == "approved"]
    stale = [q.label for q in approved if (a := effective_audit(q)) is not None and audit_is_stale(a, course, paper)]
    if stale:
        warn("stale", stale,
             f"{_labels(stale)} {_were(stale)} checked before the lectures or settings changed. "
             "Check again to be sure the result still holds.")  # fmt: skip
    flagged = [q.label for q in approved if (a := effective_audit(q)) is not None and a.verdict == "fail"]
    if flagged:
        warn("open_flags", flagged, f"{_labels(flagged)} {_were(flagged)} approved with open flags. Your note is in the check report.")
    warnings += question_list_issues(
        [{"label": q.label, "context": q.context, "text": q.final_text or q.text, "marks": q.marks} for q in qs],
        paper.total_marks,
    )
    return {"ready": not blockers, "blockers": blockers, "warnings": warnings}


def suggested_audit(q: Question) -> QuestionAudit | None:
    """The wording to suggest: never one the teacher rejected."""
    audits = [a for a in q.audits if a.verdict != "error" and not a.rejected]
    passing = [a for a in audits if a.verdict in ("pass", "flag")]
    if not passing:
        return None
    clean = [a for a in passing if a.verdict == "pass"]
    # Prefer the teacher's own wording when it passes; otherwise the latest wording that does.
    original = next((a for a in reversed(passing) if a.origin == "original"), None)
    if original is not None and (original.verdict == "pass" or not clean):
        return original
    return (clean or passing)[-1]


def paper_summary(course: Course, paper: Paper) -> dict[str, Any]:
    """Department-rule checks over the wording currently in effect for each question."""
    rows = []
    for q in paper.questions:
        a = effective_audit(q)
        bloom = clo = ""
        if a is not None:
            try:
                r = QuestionAuditResult.model_validate(a.result)
                bloom, clo = r.bloom.level, r.bloom.clo_code
            except Exception:
                pass
        rows.append({"label": q.label, "marks": q.marks, "bloom": bloom or q.declared_bloom, "clo": clo or q.declared_clo})
    try:
        rules = DeptRules.model_validate(course.rules or {})
    except Exception:
        rules = DeptRules()
    clos = [
        {"code": c.code, "description": c.description, "bloom_level": c.bloom_level, "plo_code": c.plo_code}
        for c in course.clos
    ]
    return paper_checks(rules, clos, rows, paper.total_marks)
