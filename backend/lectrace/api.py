"""HTTP API. Every input is validated here before it reaches a service or an agent."""

from __future__ import annotations

import datetime as dt
import logging
import re
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator
from sqlalchemy import func, select

from . import __version__, services
from .agents.schemas import BLOOM_LEVELS, BloomLevel, DeptRules, normalize_bloom, normalize_clo
from .config import Settings, get_settings
from .db import (
    CLO,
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
from .export.build import audit_report_docx, obe_xlsx, revised_paper_docx
from .export.changes import changes_docx, paper_changes_json
from .export.pdf import audit_report_pdf, changes_pdf, obe_pdf, revised_paper_pdf
from .ingest.parsers import (
    ALLOWED_LECTURE_EXT,
    ALLOWED_PAPER_EXT,
    MEDIA_EXT,
    TRANSCRIPT_EXT,
    ParseError,
    clean_text,
    docling_available,
    extract_paper_text,
    media_mime,
    unsupported_message,
)
from .knowledge.embeddings import Embedder
from starlette.concurrency import run_in_threadpool

from .llm import LLMBackend, LLMError, LLMUnavailable, Trace
from .paper.checks import question_list_issues, text_problems
from .paper.parse import MAX_PAPER_CHARS, MAX_QUESTIONS, parse_paper
from .runtime import Runtime
from .security import (
    BodyLimitMiddleware,
    HostGuardMiddleware,
    JSONGzipMiddleware,
    OriginGuardMiddleware,
    RequestContextMiddleware,
    inside,
)
from .services import UserError

log = logging.getLogger("lectrace")

MAX_WEEK = 60
MEDIA_PATH = re.compile(r"/api/lectures/\d+/media")
AssessmentType = Literal["quiz", "midterm", "final", "assignment", "other"]
LectureKind = Literal["slides", "notes", "transcript", "recording"]


# =========================================================================== request models


def _clean(v: Any) -> Any:
    return v.strip() if isinstance(v, str) else v


MIN_YEAR, MAX_YEAR = 2000, 2100


def _sane_date(v: dt.date | None) -> dt.date | None:
    if v is not None and not (MIN_YEAR <= v.year <= MAX_YEAR):
        raise ValueError(f"Give a date between {MIN_YEAR} and {MAX_YEAR}.")
    return v


class CourseIn(BaseModel):
    code: str = Field(min_length=1, max_length=32)
    title: str = Field(min_length=1, max_length=200)
    term: str = Field(default="", max_length=64)
    assumed_prior: str = Field(default="", max_length=4000)

    _strip = field_validator("code", "title", "term", "assumed_prior", mode="before")(_clean)


class CourseUpdate(BaseModel):
    code: str | None = Field(default=None, min_length=1, max_length=32)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    term: str | None = Field(default=None, max_length=64)
    assumed_prior: str | None = Field(default=None, max_length=4000)
    rules: DeptRules | None = None

    _strip = field_validator("code", "title", "term", "assumed_prior", mode="before")(_clean)


class CLOIn(BaseModel):
    code: str = Field(min_length=1, max_length=24)
    description: str = Field(min_length=3, max_length=600)
    bloom_level: BloomLevel
    plo_code: str = Field(default="", max_length=24)

    _strip = field_validator("code", "description", "plo_code", mode="before")(_clean)

    @field_validator("bloom_level", mode="before")
    @classmethod
    def _level(cls, v):
        return normalize_bloom(v) or v if isinstance(v, str) else v

    @field_validator("code")
    @classmethod
    def _code(cls, v: str) -> str:
        v = normalize_clo(v)
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9._\-]{0,23}", v):
            raise ValueError("Use letters, digits, dots or hyphens, for example CLO-1.")
        return v

    @field_validator("plo_code")
    @classmethod
    def _plo(cls, v: str) -> str:
        m = re.fullmatch(r"(?i)\s*plo\s*[-_ :#]?\s*0*(\d{1,2})\s*", v)
        return f"PLO-{int(m.group(1))}" if m else v.upper()


class CLOList(BaseModel):
    clos: list[CLOIn] = Field(max_length=20)

    @model_validator(mode="after")
    def _unique(self):
        codes = [c.code for c in self.clos]
        dup = sorted({c for c in codes if codes.count(c) > 1})
        if dup:
            raise ValueError(f"CLO codes must be unique. Repeated: {', '.join(dup)}.")
        return self


class LectureUpdate(BaseModel):
    number: int | None = Field(default=None, ge=1, le=200)
    week: int | None = Field(default=None, ge=1, le=MAX_WEEK)
    title: str | None = Field(default=None, max_length=200)
    date: dt.date | None = None
    clear_date: bool = False

    _strip = field_validator("title", mode="before")(_clean)
    _date = field_validator("date")(_sane_date)


class AttestationIn(BaseModel):
    kind: Literal["verbal", "prior"]
    concept: str = Field(min_length=2, max_length=200)
    week: int | None = Field(default=None, ge=1, le=MAX_WEEK)
    note: str = Field(default="", max_length=1000)

    _strip = field_validator("concept", "note", mode="before")(_clean)

    @model_validator(mode="after")
    def _week_needed(self):
        if self.kind == "verbal" and self.week is None:
            raise ValueError("Give the teaching week in which the topic was covered verbally.")
        if self.kind == "prior":
            self.week = None
        return self


class PaperUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    assessment_type: AssessmentType | None = None
    week: int | None = Field(default=None, ge=1, le=MAX_WEEK)
    date: dt.date | None = None
    clear_date: bool = False
    total_marks: float | None = Field(default=None, gt=0, le=1000)
    clear_total_marks: bool = False
    instructions: str | None = Field(default=None, max_length=4000)

    _strip = field_validator("title", "instructions", mode="before")(_clean)
    _date = field_validator("date")(_sane_date)


class QuestionIn(BaseModel):
    label: str = Field(min_length=1, max_length=32)
    context: str = Field(default="", max_length=4000)
    text: str = Field(min_length=5, max_length=6000)
    marks: float | None = Field(default=None, gt=0, le=500)
    declared_clo: str = Field(default="", max_length=24)
    declared_bloom: str = Field(default="", max_length=16)

    _strip = field_validator("label", "context", "text", "declared_clo", "declared_bloom", mode="before")(_clean)

    @field_validator("declared_clo")
    @classmethod
    def _clo(cls, v: str) -> str:
        return normalize_clo(v)

    @field_validator("declared_bloom")
    @classmethod
    def _bloom(cls, v: str) -> str:
        if not v:
            return ""
        level = normalize_bloom(v)
        if not level:
            raise ValueError(f"Unknown Bloom level. Use one of: {', '.join(BLOOM_LEVELS)}.")
        return level


class QuestionList(BaseModel):
    questions: list[QuestionIn] = Field(min_length=1, max_length=MAX_QUESTIONS)

    @model_validator(mode="after")
    def _unique(self):
        labels = [q.label.lower() for q in self.questions]
        dup = sorted({q.label for q in self.questions if labels.count(q.label.lower()) > 1})
        if dup:
            raise ValueError(f"Question labels must be unique. Repeated: {', '.join(dup)}.")
        return self


class DecisionIn(BaseModel):
    # reject / restore: turn down an AI rewrite or your own edit (or take that back).
    # The question stays open, and the rejected wording is never suggested again.
    action: Literal["approve", "reopen", "reject", "restore"]
    audit_id: int | None = None
    note: str = Field(default="", max_length=2000)
    accept_open_flags: bool = False

    _strip = field_validator("note", mode="before")(_clean)


class EditIn(BaseModel):
    text: str = Field(min_length=5, max_length=6000)
    auto_fix: bool = False

    _strip = field_validator("text", mode="before")(_clean)


# =========================================================================== serialisers


def _iso(v: dt.datetime | dt.date | None) -> str | None:
    if v is None:
        return None
    if isinstance(v, dt.datetime):
        return v.replace(tzinfo=dt.timezone.utc).isoformat()
    return v.isoformat()


def clo_out(c: CLO) -> dict[str, Any]:
    return {"id": c.id, "code": c.code, "description": c.description, "bloom_level": c.bloom_level, "plo_code": c.plo_code}


def lecture_out(lec: Lecture) -> dict[str, Any]:
    return {
        "id": lec.id, "course_id": lec.course_id, "number": lec.number, "week": lec.week, "date": _iso(lec.date),
        "title": lec.title, "kind": lec.kind, "ref_prefix": lec.ref_prefix, "filename": lec.filename,
        "status": lec.status, "error": lec.error, "parser": lec.parser, "warnings": lec.warnings or [],
        "notes": lec.notes or [], "progress": lec.progress or "",
        "unit_count": lec.unit_count, "char_count": lec.char_count, "created_at": _iso(lec.created_at),
        "media": media_out(lec), "transcript_filename": lec.transcript_filename or None,
    }  # fmt: skip


def media_out(lec: Lecture | None) -> dict[str, Any] | None:
    """Where to play a lecture's recording, or None when it has none."""
    if lec is None or not lec.media_mime:
        return None
    return {
        "url": f"/api/lectures/{lec.id}/media",
        "kind": "audio" if lec.media_mime.startswith("audio/") else "video",
        "duration_s": lec.duration_s or None,
    }


def attestation_out(a: Attestation) -> dict[str, Any]:
    return {"id": a.id, "kind": a.kind, "concept": a.concept, "week": a.week, "note": a.note,
            "ref": f"V{a.id}" if a.kind == "verbal" else None, "created_at": _iso(a.created_at)}  # fmt: skip


def run_out(r: AuditRun | None) -> dict[str, Any] | None:
    if r is None:
        return None
    return {
        "id": r.id, "kind": r.kind, "status": r.status, "error": r.error, "model": r.model, "stats": r.stats or {},
        "paper_id": r.paper_id, "course_id": r.course_id, "target_question_id": r.target_question_id,
        "created_at": _iso(r.created_at), "started_at": _iso(r.started_at), "finished_at": _iso(r.finished_at),
    }  # fmt: skip


def course_out(s, c: Course, rt: Runtime) -> dict[str, Any]:
    lectures = c.lectures
    weeks = [lec.week for lec in lectures if lec.status == "ready"]
    try:
        rules = DeptRules.model_validate(c.rules or {}).model_dump()
    except ValidationError:
        rules = DeptRules().model_dump()
    return {
        "id": c.id, "code": c.code, "title": c.title, "term": c.term, "assumed_prior": c.assumed_prior,
        "rules": rules, "is_sample": bool(c.is_sample), "created_at": _iso(c.created_at),
        "clos": [clo_out(x) for x in c.clos],
        "graph_status": c.graph_status, "graph_error": c.graph_error, "graph_built_at": _iso(c.graph_built_at),
        "material_version": c.material_version or 0, "material_note": c.material_note or "",
        "material_changed_at": _iso(c.material_changed_at),
        "graph_stats": (c.graph or {}).get("stats"),
        "counts": {
            "lectures": len({lec.number for lec in lectures}),
            "files": len(lectures),
            "files_ready": sum(1 for lec in lectures if lec.status == "ready"),
            "files_processing": sum(1 for lec in lectures if lec.status == "processing"),
            "files_failed": sum(1 for lec in lectures if lec.status == "error"),
            "passages": sum(lec.unit_count for lec in lectures if lec.status == "ready"),
            "papers": len(c.papers),
            "attestations": len(c.attestations),
        },
        "weeks": {"first": min(weeks) if weeks else None, "last": max(weeks) if weeks else None},
        "active_graph_run": run_out(_active(s, course_id=c.id, kind="graph")),
    }  # fmt: skip


def _active(s, *, course_id: int | None = None, paper_id: int | None = None, kind: str | None = None) -> AuditRun | None:
    q = select(AuditRun).where(AuditRun.status.in_(("queued", "running")))
    if course_id is not None:
        q = q.where(AuditRun.course_id == course_id)
    if paper_id is not None:
        q = q.where(AuditRun.paper_id == paper_id)
    if kind is not None:
        q = q.where(AuditRun.kind == kind)
    return s.scalars(q.order_by(AuditRun.id.desc())).first()


def question_out(q: Question) -> dict[str, Any]:
    suggested = services.suggested_audit(q)
    effective = services.effective_audit(q)
    paper = q.paper
    course = paper.course
    return {
        "id": q.id, "position": q.position, "label": q.label, "context": q.context, "text": q.text,
        "marks": q.marks, "declared_clo": q.declared_clo, "declared_bloom": q.declared_bloom,
        "source_match": q.source_match, "review_status": q.review_status, "final_text": q.final_text,
        "final_source": q.final_source, "final_audit_id": q.final_audit_id, "teacher_note": q.teacher_note,
        "reviewed_at": _iso(q.reviewed_at),
        "audits": [
            {"id": a.id, "run_id": a.run_id, "attempt": a.attempt, "origin": a.origin, "text": a.text,
             "verdict": a.verdict, "result": a.result, "created_at": _iso(a.created_at),
             "stale": services.audit_is_stale(a, course, paper), "assessment_week": a.assessment_week,
             "rejected": bool(a.rejected)}
            for a in q.audits
        ],
        "suggested_audit_id": suggested.id if suggested else None,
        "effective_audit_id": effective.id if effective else None,
        "paper_verdict": services.paper_verdict(q),
        "fixed": services.was_fixed(q),
    }  # fmt: skip


def paper_brief(p: Paper) -> dict[str, Any]:
    qs = p.questions
    # Counted by the wording that goes into the paper: a suggested fix counts once it is approved.
    verdicts = {"pass": 0, "flag": 0, "fail": 0, "error": 0, "unaudited": 0, "fixed": 0}
    for q in qs:
        v = services.paper_verdict(q)
        if v is None:
            verdicts["error" if any(a.verdict == "error" for a in q.audits) else "unaudited"] += 1
        else:
            verdicts[v] = verdicts.get(v, 0) + 1
        verdicts["fixed"] += services.was_fixed(q)
    return {
        "id": p.id, "course_id": p.course_id, "title": p.title, "assessment_type": p.assessment_type,
        "week": p.week, "date": _iso(p.date), "total_marks": p.total_marks, "filename": p.filename,
        "parsed_by": p.parsed_by, "questions_confirmed": bool(p.questions_confirmed),
        "question_count": len(qs), "approved_count": sum(1 for q in qs if q.review_status == "approved"),
        "verdicts": verdicts, "created_at": _iso(p.created_at),
        "stale_count": sum(
            1 for q in qs if (eff := services.effective_audit(q)) is not None and services.audit_is_stale(eff, p.course, p)
        ),
    }  # fmt: skip


def paper_out(s, p: Paper, rt: Runtime) -> dict[str, Any]:
    course = p.course
    last = s.scalars(
        select(AuditRun).where(AuditRun.paper_id == p.id, AuditRun.kind == "paper").order_by(AuditRun.id.desc())
    ).first()
    ready = sum(1 for lec in course.lectures if lec.status == "ready")
    usable = sum(1 for lec in course.lectures if lec.status == "ready" and lec.week <= p.week)
    stale = [
        q.label for q in p.questions
        if (eff := services.effective_audit(q)) is not None and services.audit_is_stale(eff, course, p)
    ]
    return {
        **paper_brief(p),
        "stale_questions": stale,
        "material_note": course.material_note or "",
        "material_changed_at": _iso(course.material_changed_at),
        "instructions": p.instructions,
        "raw_text": p.raw_text,
        "parse_warnings": p.parse_warnings or [],
        # What the question list itself may have got wrong (a skipped number, marks that do not add up).
        "question_issues": question_list_issues(
            [{"label": q.label, "context": q.context, "text": q.text, "marks": q.marks} for q in p.questions], p.total_marks
        ),
        "export_check": services.export_check(course, p),
        "course": {
            "id": course.id, "code": course.code, "title": course.title, "graph_status": course.graph_status,
            "clos": [clo_out(c) for c in course.clos],
        },
        "questions": [question_out(q) for q in p.questions],
        "summary": services.paper_summary(course, p),
        "active_run": run_out(_active(s, paper_id=p.id)),
        "last_run": run_out(last),
        "readiness": {
            "llm": rt.llm.available,
            "private_model": services.papers_may_use_model(rt.settings, course),
            "lectures_ready": ready,
            "lectures_in_window": usable,
            "lectures_processing": sum(1 for lec in course.lectures if lec.status == "processing"),
            "has_questions": bool(p.questions),
            "has_clos": bool(course.clos),
        },
    }  # fmt: skip


def passage_out(c: Chunk) -> dict[str, Any]:
    return {
        "ref": c.ref, "label": c.label, "source": c.source, "lecture_no": c.lecture_no, "week": c.week,
        "locator": c.locator, "title": c.title, "text": c.text, "lecture_id": c.lecture_id,
        "start_s": c.start_s, "end_s": c.end_s,
    }  # fmt: skip


# =========================================================================== uploads


def _safe_name(name: str | None) -> str:
    base = Path((name or "file").replace("\\", "/")).name
    base = re.sub(r"[\x00-\x1f\x7f]", "", base).strip() or "file"
    return base[:255]


async def _save_upload(file: UploadFile, allowed: set[str], settings: Settings) -> tuple[Path, str]:
    """Stream an upload to disk under a generated name, enforcing type and size."""
    original = _safe_name(file.filename)
    ext = Path(original).suffix.lower()
    if ext not in allowed:
        raise HTTPException(415, f"“{original}”: {unsupported_message(ext, allowed)}")
    limit_mb = settings.max_media_upload_mb if ext in MEDIA_EXT else settings.max_upload_mb
    limit = limit_mb * 1024 * 1024
    dest = settings.upload_dir / f"{uuid.uuid4().hex}{ext}"
    size = 0
    try:
        with dest.open("wb") as out:
            while True:
                block = await file.read(1024 * 1024)
                if not block:
                    break
                size += len(block)
                if size > limit:
                    raise HTTPException(413, f"“{original}” is larger than the {limit_mb} MB limit.")
                out.write(block)
    except HTTPException:
        dest.unlink(missing_ok=True)
        raise
    if size == 0:
        dest.unlink(missing_ok=True)
        raise HTTPException(400, f"“{original}” is empty.")
    return dest, original


def _parse_date(value: str | None, field: str) -> dt.date | None:
    if value is None or not value.strip():
        return None
    try:
        return _sane_date(dt.date.fromisoformat(value.strip()))
    except ValueError as e:
        msg = str(e) if str(e).startswith("Give a date") else "use the format YYYY-MM-DD."
        raise HTTPException(422, f"{field}: {msg}") from None


# =========================================================================== app


def get_rt(request: Request) -> Runtime:
    return request.app.state.rt


# Module level on purpose: with postponed annotations FastAPI resolves this name
# from module globals, and would otherwise mistake `rt` for a query parameter.
RT = Annotated[Runtime, Depends(get_rt)]


def create_app(
    settings: Settings | None = None,
    *,
    backend: LLMBackend | None = None,
    embedder: Embedder | None = None,
    inline_jobs: bool = False,
) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.rt = Runtime(settings, backend=backend, embedder=embedder, inline_jobs=inline_jobs)
        try:
            yield
        finally:
            app.state.rt.shutdown()

    app = FastAPI(title="Lectrace AI", version=__version__, lifespan=lifespan)
    # Added innermost first: a request passes RequestContext, HostGuard, OriginGuard, CORS,
    # BodyLimit and gzip in that order. CORS sits outside BodyLimit so a 413 still reaches
    # the web app as a readable answer, not as a failed connection.
    app.add_middleware(JSONGzipMiddleware, media_path=MEDIA_PATH)
    app.add_middleware(
        BodyLimitMiddleware,
        multipart_limit=settings.max_request_bytes,
        other_limit=settings.max_json_mb * 1024 * 1024,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-Request-ID"],
        expose_headers=["Content-Disposition", "X-Request-ID"],
        max_age=600,
    )
    app.add_middleware(OriginGuardMiddleware, allowed_origins=settings.cors_origin_list)
    app.add_middleware(HostGuardMiddleware, allowed_hosts=settings.allowed_host_list)
    app.add_middleware(RequestContextMiddleware, media_path=MEDIA_PATH)

    # ---- errors

    @app.exception_handler(UserError)
    async def _user_error(_req: Request, exc: UserError):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.exception_handler(LLMError)
    async def _llm_error(_req: Request, exc: LLMError):
        return JSONResponse(
            {"detail": str(exc), "code": "llm_unavailable" if isinstance(exc, LLMUnavailable) else "llm_error"},
            status_code=503 if isinstance(exc, LLMUnavailable) else 502,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(_req: Request, exc: RequestValidationError):
        fields: dict[str, str] = {}
        lines: list[str] = []
        for err in exc.errors():
            loc = [str(x) for x in err["loc"] if x not in ("body", "query", "path")]
            name = ".".join(loc)
            msg = err["msg"].removeprefix("Value error, ")
            fields.setdefault(name or "_", msg)
            lines.append(f"{name}: {msg}" if name else msg)
        return JSONResponse({"detail": "; ".join(lines[:6]) or "Invalid input.", "fields": fields}, status_code=422)

    @app.exception_handler(Exception)
    async def _unexpected(req: Request, exc: Exception):
        rid = getattr(req.state, "request_id", "")
        log.exception("Unhandled error in %s %s [request %s]", req.method, req.url.path, rid)
        # The handler answers outside the middleware stack, so it sets its own headers. The
        # exception text stays in the log: it can quote file paths or lecture content.
        return JSONResponse(
            {"detail": f"Something went wrong on the server. The error has been logged (reference {rid}).",
             "request_id": rid},
            status_code=500,
            headers={"X-Request-ID": rid, "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )  # fmt: skip

    # ---- lookups

    def course_or_404(s, course_id: int) -> Course:
        c = s.get(Course, course_id)
        if c is None:
            raise HTTPException(404, "Course not found.")
        return c

    def paper_or_404(s, paper_id: int) -> Paper:
        p = s.get(Paper, paper_id)
        if p is None:
            raise HTTPException(404, "Paper not found.")
        return p

    def _no_duplicate_course(s, code: str, term: str, exclude_id: int | None = None) -> None:
        q = select(Course).where(func.lower(Course.code) == code.lower(), func.lower(Course.term) == term.lower())
        if exclude_id is not None:
            q = q.where(Course.id != exclude_id)
        if s.scalars(q).first() is not None:
            when = f" for {term}" if term else " with no term"
            raise HTTPException(409, f"A course {code}{when} already exists. Open it, or give this one a different term.")

    def no_active_paper_run(s, paper_id: int, what: str) -> None:
        if _active(s, paper_id=paper_id) is not None:
            raise HTTPException(409, f"An audit of this paper is running. Wait for it to finish or cancel it before {what}.")

    # ======================================================================= system

    @app.get("/api/health")
    def health(rt: RT):
        with rt.db.session() as s:
            courses = s.scalar(select(func.count()).select_from(Course))
        return {
            "ok": True,
            "version": __version__,
            "llm": {
                "configured": rt.llm.available,
                "provider": "Gemini",
                "model": rt.llm.model or settings.gemini_model,
                "primary_model": rt.llm.primary_model or settings.gemini_model,
                "models": rt.llm.model_status(),
                "max_run_tokens": settings.max_run_tokens,
                "requests_per_minute": settings.llm_rpm,
                "tokens_per_minute": settings.llm_tpm,
                "questions_in_parallel": settings.audit_concurrency,
                "paid_tier": settings.gemini_paid_tier,
            },
            "embedder": {"model": rt.embedder.name, "loaded": bool(getattr(rt.embedder, "loaded", True))},
            "pdf": {"engine": settings.pdf_engine, "docling_installed": docling_available()},
            "tracing": {"langfuse": rt.tracer is not None},
            "limits": {
                "max_upload_mb": settings.max_upload_mb,
                "max_media_upload_mb": settings.max_media_upload_mb,
                "max_fix_attempts": settings.max_fix_attempts,
                "max_questions": MAX_QUESTIONS,
                "max_week": MAX_WEEK,
                "lecture_types": sorted(ALLOWED_LECTURE_EXT),
                "recording_types": sorted(MEDIA_EXT),
                "transcript_types": sorted(TRANSCRIPT_EXT),
                "paper_types": sorted(ALLOWED_PAPER_EXT),
            },
            "courses": courses,
        }

    @app.post("/api/sample", status_code=201)
    def load_sample(rt: RT):
        from .sample import content as sample_content

        with rt.db.session() as s:
            existing = s.scalars(select(Course).where(Course.is_sample == 1)).first()
            if existing is not None and existing.code != sample_content.COURSE["code"]:
                # The sample subject changed since this one was installed. Keep the old course and
                # whatever the teacher did with it as an ordinary course; install the current sample.
                existing.is_sample = 0
                existing = None
            existing_id = existing.id if existing is not None else None
        from .sample.build import add_missing_sample_papers, install_sample

        if existing_id is not None:
            # A sample course made before the final existed gains it; nothing else is touched.
            add_missing_sample_papers(rt, existing_id)
            return {"course_id": existing_id, "created": False}
        return {"course_id": install_sample(rt), "created": True}

    # ======================================================================= courses

    @app.get("/api/courses")
    def list_courses(rt: RT):
        with rt.db.session() as s:
            return [course_out(s, c, rt) for c in s.scalars(select(Course).order_by(Course.id.desc()))]

    @app.post("/api/courses", status_code=201)
    def create_course(body: CourseIn, rt: RT):
        with rt.db.session() as s:
            _no_duplicate_course(s, body.code, body.term)
            c = Course(**body.model_dump(), rules=DeptRules().model_dump())
            s.add(c)
            s.flush()
            return course_out(s, c, rt)

    @app.get("/api/courses/{course_id}")
    def get_course(course_id: int, rt: RT):
        with rt.db.session() as s:
            return course_out(s, course_or_404(s, course_id), rt)

    @app.patch("/api/courses/{course_id}")
    def update_course(course_id: int, body: CourseUpdate, rt: RT):
        with rt.db.session() as s:
            c = course_or_404(s, course_id)
            data = body.model_dump(exclude_unset=True)
            if data.get("code") is not None or data.get("term") is not None:
                code = data.get("code") or c.code
                term = data["term"] if data.get("term") is not None else c.term
                _no_duplicate_course(s, code, term, exclude_id=c.id)
            changed: list[str] = []
            if data.get("assumed_prior") is not None and data["assumed_prior"] != c.assumed_prior:
                changed.append("assumed prior knowledge")
            for key in ("code", "title", "term", "assumed_prior"):
                if data.get(key) is not None:
                    setattr(c, key, data[key])
            if body.rules is not None:
                new_rules = body.rules.model_dump()
                if new_rules != (c.rules or {}):
                    changed.append("department rules")
                c.rules = new_rules
            if changed:
                services.material_changed(s, c.id, "Changed: " + " and ".join(changed), graph=False)
            s.flush()
            return course_out(s, c, rt)

    @app.delete("/api/courses/{course_id}", status_code=204)
    def delete_course(course_id: int, rt: RT):
        with rt.db.session() as s:
            c = course_or_404(s, course_id)
            if _active(s, course_id=course_id) is not None:
                raise HTTPException(409, "A run is in progress for this course. Cancel it before deleting the course.")
            paths = [lec.stored_path for lec in c.lectures] + [lec.transcript_path for lec in c.lectures]
            paths += [p.stored_path for p in c.papers]
            s.delete(c)
        rt.index.drop_course(course_id)
        for p in paths:
            services._unlink(p)
        return Response(status_code=204)

    @app.put("/api/courses/{course_id}/clos")
    def replace_clos(course_id: int, body: CLOList, rt: RT):
        with rt.db.session() as s:
            c = course_or_404(s, course_id)
            before = [(x.code, x.description, x.bloom_level, x.plo_code) for x in c.clos]
            c.clos.clear()
            s.flush()
            for i, item in enumerate(body.clos):
                c.clos.append(CLO(position=i, **item.model_dump()))
            s.flush()
            if before != [(x.code, x.description, x.bloom_level, x.plo_code) for x in c.clos]:
                services.material_changed(s, c.id, "Course learning outcomes changed", graph=False)
            return [clo_out(x) for x in c.clos]

    # ======================================================================= lectures

    @app.get("/api/courses/{course_id}/lectures")
    def list_lectures(course_id: int, rt: RT):
        with rt.db.session() as s:
            c = course_or_404(s, course_id)
            return [lecture_out(lec) for lec in sorted(c.lectures, key=lambda x: (x.number, x.id))]

    @app.post("/api/courses/{course_id}/lectures", status_code=201)
    async def upload_lecture(
        course_id: int,
        rt: RT,
        file: UploadFile = File(...),
        number: int = Form(..., ge=1, le=200),
        week: int = Form(..., ge=1, le=MAX_WEEK),
        title: str = Form("", max_length=200),
        kind: LectureKind = Form("slides"),
        date: str | None = Form(None),
        transcript: UploadFile | None = File(None),
    ):
        """One teaching material. A video or audio recording may come with its transcript
        attached (`transcript`): the transcript is then the spoken text, and the recording
        is what the teacher plays from a citation."""
        with rt.db.session() as s:
            c = course_or_404(s, course_id)
            _same_lecture_same_week(c.lectures, number, week)
        when = _parse_date(date, "date")
        is_recording = Path(_safe_name(file.filename)).suffix.lower() in MEDIA_EXT
        if transcript is not None and transcript.filename and not is_recording:
            raise HTTPException(
                422, "transcript: A transcript can be attached only to a video or audio recording. "
                "Upload it on its own as a transcript instead."
            )  # fmt: skip
        dest, original = await _save_upload(file, ALLOWED_LECTURE_EXT, settings)
        t_dest: Path | None = None
        t_name = ""
        try:
            if transcript is not None and transcript.filename:
                t_dest, t_name = await _save_upload(transcript, TRANSCRIPT_EXT, settings)
            mime = media_mime(dest)
            if mime:
                kind = "recording"
            elif dest.suffix.lower() in {".vtt", ".srt"}:
                kind = "transcript"
            with rt.db.session() as s:
                lec = Lecture(
                    course_id=course_id, number=number, week=week, date=when,
                    title=title.strip() or Path(original).stem[:200], kind=kind,
                    ref_prefix=services.next_ref_prefix(s, course_id, number),
                    filename=original, stored_path=str(dest), status="processing",
                    media_mime=mime, transcript_path=str(t_dest) if t_dest else "", transcript_filename=t_name,
                )  # fmt: skip
                s.add(lec)
                s.flush()
                lecture_id, out = lec.id, lecture_out(lec)
        except Exception:
            dest.unlink(missing_ok=True)
            if t_dest is not None:
                t_dest.unlink(missing_ok=True)
            raise
        rt.submit(services.ingest_lecture, lecture_id)
        if inline_jobs:
            with rt.db.session() as s:
                out = lecture_out(s.get(Lecture, lecture_id))
        return out

    def _same_lecture_same_week(lectures, number: int, week: int, exclude_id: int | None = None) -> None:
        """All files of one lecture belong to the same teaching week."""
        other = next((x for x in lectures if x.number == number and x.id != exclude_id and x.week != week), None)
        if other is not None:
            raise HTTPException(
                422, f"week: Lecture {number} is in Week {other.week}. Use Week {other.week} for this file too, "
                f"or change the week of Lecture {number} first."
            )  # fmt: skip

    def lecture_or_404(s, lecture_id: int) -> Lecture:
        lec = s.get(Lecture, lecture_id)
        if lec is None:
            raise HTTPException(404, "Lecture file not found.")
        return lec

    @app.patch("/api/lectures/{lecture_id}")
    def update_lecture(lecture_id: int, body: LectureUpdate, rt: RT):
        with rt.db.session() as s:
            lec = lecture_or_404(s, lecture_id)
            if lec.status == "processing":
                raise HTTPException(409, "This file is still being processed. Try again in a moment.")
            if body.title is not None:
                lec.title = body.title
            old_date = lec.date
            if body.clear_date:
                lec.date = None
            elif body.date is not None:
                lec.date = body.date
            if lec.date != old_date:
                services.material_changed(s, lec.course_id, f"Date of “{lec.filename}” changed", graph=False)
            number = body.number if body.number is not None else lec.number
            week = body.week if body.week is not None else lec.week
            if (number, week) != (lec.number, lec.week):
                if _active(s, course_id=lec.course_id) is not None:
                    raise HTTPException(409, "A run is in progress for this course. Change lecture weeks after it finishes.")
                lectures = lec.course.lectures
                # Moving the whole lecture to another week moves its other files with it.
                siblings = [] if number != lec.number else [x for x in lectures if x.number == number and x.id != lec.id]
                if number != lec.number:
                    _same_lecture_same_week(lectures, number, week, exclude_id=lec.id)
                if any(x.status == "processing" for x in siblings):
                    raise HTTPException(409, f"Another file of Lecture {number} is still being processed. Try again in a moment.")
                services.restamp_lecture(rt, s, lec, number=number, week=week)
                for x in siblings:
                    if x.week != week:
                        services.restamp_lecture(rt, s, x, number=x.number, week=week)
            s.flush()
            return lecture_out(lec)

    @app.delete("/api/lectures/{lecture_id}", status_code=204)
    def remove_lecture(lecture_id: int, rt: RT):
        with rt.db.session() as s:
            lec = lecture_or_404(s, lecture_id)
            if lec.status == "processing":
                raise HTTPException(409, "This file is still being processed. Try again in a moment.")
            services.delete_lecture(rt, s, lec)
        return Response(status_code=204)

    @app.post("/api/lectures/{lecture_id}/retry")
    def retry_lecture(lecture_id: int, rt: RT):
        with rt.db.session() as s:
            lec = lecture_or_404(s, lecture_id)
            if lec.status == "processing":
                raise HTTPException(409, "This file is already being processed.")
            if not lec.stored_path or not Path(lec.stored_path).exists():
                raise HTTPException(410, "The uploaded file is no longer on disk. Delete this entry and upload it again.")
            lec.status, lec.error, lec.progress = "processing", "", ""
        rt.submit(services.ingest_lecture, lecture_id)
        with rt.db.session() as s:
            return lecture_out(s.get(Lecture, lecture_id))

    @app.get("/api/lectures/{lecture_id}/media")
    def lecture_media(lecture_id: int, rt: RT):
        """The lecture's recording, streamed with byte ranges so a player can seek to a citation."""
        with rt.db.session() as s:
            lec = lecture_or_404(s, lecture_id)
            path, mime, name = lec.stored_path, lec.media_mime, lec.filename
        if not mime:
            raise HTTPException(404, "This lecture file is not a recording.")
        if not path or not inside(path, settings.data_dir):
            log.error("Lecture %s points outside the data folder; refusing to serve it.", lecture_id)
            raise HTTPException(404, "This lecture file is not a recording.")
        if not Path(path).exists():
            raise HTTPException(410, "The recording is no longer on disk. Delete this entry and upload it again.")
        # Browsers play "video/mp4" and "audio/mpeg"; the names Gemini uses differ for a few types.
        playable = {"video/mov": "video/quicktime", "audio/mp3": "audio/mpeg", "audio/m4a": "audio/mp4"}.get(mime, mime)
        return FileResponse(path, media_type=playable, filename=name, content_disposition_type="inline")

    @app.get("/api/lectures/{lecture_id}/passages")
    def lecture_passages(lecture_id: int, rt: RT):
        with rt.db.session() as s:
            lec = lecture_or_404(s, lecture_id)
            return {"lecture": lecture_out(lec), "passages": [passage_out(c) for c in lec.chunks]}

    @app.get("/api/courses/{course_id}/passages/{ref}")
    def get_passage(course_id: int, ref: str, rt: RT):
        with rt.db.session() as s:
            c = s.scalars(select(Chunk).where(Chunk.course_id == course_id, Chunk.ref == ref)).first()
            if c is None:
                raise HTTPException(404, "That passage is no longer in the course material.")
            out = passage_out(c)
            if c.lecture is not None:
                out["lecture_title"], out["filename"] = c.lecture.title, c.lecture.filename
                out["media"] = media_out(c.lecture)
            return out

    @app.get("/api/courses/{course_id}/search")
    def search_lectures(
        course_id: int,
        rt: RT,
        q: str = Query(min_length=2, max_length=300),
        max_week: int | None = Query(default=None, ge=1, le=MAX_WEEK),
        k: int = Query(default=8, ge=1, le=20),
    ):
        q = q.strip()
        if len(q) < 2:
            raise HTTPException(422, "q: type at least 2 characters to search.")
        with rt.db.session() as s:
            course_or_404(s, course_id)
        hits = rt.index.search(course_id, q, k=k, max_week=max_week)
        return [
            {"ref": p.ref, "label": p.label, "week": p.week, "lecture_no": p.lecture_no, "source": p.source,
             "title": p.title, "text": p.text, "similarity": p.similarity}
            for p in hits
        ]  # fmt: skip

    # ======================================================================= attestations

    @app.get("/api/courses/{course_id}/attestations")
    def list_attestations(course_id: int, rt: RT):
        with rt.db.session() as s:
            return [attestation_out(a) for a in course_or_404(s, course_id).attestations]

    @app.post("/api/courses/{course_id}/attestations", status_code=201)
    def create_attestation(course_id: int, body: AttestationIn, rt: RT):
        with rt.db.session() as s:
            c = course_or_404(s, course_id)
            clash = next(
                (a for a in c.attestations
                 if a.kind == body.kind and a.concept.lower() == body.concept.lower() and a.week == body.week),
                None,
            )  # fmt: skip
            if clash is not None:
                raise HTTPException(409, "The same attestation is already on record.")
            att = services.add_attestation(rt, s, course_id, **body.model_dump())
            return attestation_out(att)

    @app.delete("/api/attestations/{attestation_id}", status_code=204)
    def remove_attestation(attestation_id: int, rt: RT):
        with rt.db.session() as s:
            att = s.get(Attestation, attestation_id)
            if att is None:
                raise HTTPException(404, "Attestation not found.")
            services.delete_attestation(rt, s, att)
        return Response(status_code=204)

    # ======================================================================= concept graph

    @app.get("/api/courses/{course_id}/graph")
    def get_graph(course_id: int, rt: RT):
        with rt.db.session() as s:
            c = course_or_404(s, course_id)
            last = s.scalars(
                select(AuditRun).where(AuditRun.course_id == course_id, AuditRun.kind == "graph").order_by(AuditRun.id.desc())
            ).first()
            return {
                "status": c.graph_status,
                "error": c.graph_error,
                "built_at": _iso(c.graph_built_at),
                "graph": c.graph,
                "lectures": [
                    {"number": lec.number, "week": lec.week, "title": lec.title}
                    for lec in sorted(c.lectures, key=lambda x: (x.number, x.id))
                    if lec.status == "ready" and lec.ref_prefix == f"L{lec.number}"
                ],
                "assessments": [{"id": p.id, "title": p.title, "week": p.week, "type": p.assessment_type} for p in c.papers],
                "active_run": run_out(_active(s, course_id=course_id, kind="graph")),
                "last_run": run_out(last),
            }

    @app.post("/api/courses/{course_id}/graph/build", status_code=202)
    def build_graph(course_id: int, rt: RT):
        rt.llm.require()
        with rt.db.session() as s:
            c = course_or_404(s, course_id)
            if _active(s, course_id=course_id) is not None:
                raise HTTPException(409, "A run is already in progress for this course.")
            if not any(lec.status == "ready" for lec in c.lectures):
                raise UserError("Upload at least one lecture before building the concept graph.")
            run = AuditRun(course_id=course_id, kind="graph", status="queued", model=rt.llm.model)
            s.add(run)
            s.flush()
            run_id = run.id
        rt.submit(services.run_graph_build, run_id)
        with rt.db.session() as s:
            return run_out(s.get(AuditRun, run_id))

    # ======================================================================= papers

    @app.get("/api/courses/{course_id}/papers")
    def list_papers(course_id: int, rt: RT):
        with rt.db.session() as s:
            return [paper_brief(p) for p in course_or_404(s, course_id).papers]

    def _store_parsed(s, paper: Paper, parsed) -> None:
        paper.questions.clear()
        s.flush()
        for i, q in enumerate(parsed.questions):
            paper.questions.append(
                Question(
                    position=i, label=q.label, context=q.context, text=q.text, marks=q.marks,
                    declared_clo=q.clo, declared_bloom=q.bloom, source_match=q.source_match,
                )
            )  # fmt: skip
        paper.parsed_by = parsed.parsed_by
        paper.parse_warnings = parsed.warnings
        paper.questions_confirmed = 0
        if parsed.total_marks and paper.total_marks is None:
            paper.total_marks = parsed.total_marks
        if parsed.instructions and not paper.instructions:
            paper.instructions = parsed.instructions

    @app.post("/api/courses/{course_id}/papers", status_code=201)
    async def create_paper(
        course_id: int,
        rt: RT,
        title: str = Form(..., min_length=1, max_length=200),
        assessment_type: AssessmentType = Form("midterm"),
        week: int = Form(..., ge=1, le=MAX_WEEK),
        date: str | None = Form(None),
        total_marks: float | None = Form(None, gt=0, le=1000),
        text: str | None = Form(None, max_length=MAX_PAPER_CHARS),
        file: UploadFile | None = File(None),
    ):
        with rt.db.session() as s:
            may_use_model = services.papers_may_use_model(settings, course_or_404(s, course_id))
        when = _parse_date(date, "date")
        title = title.strip()
        if not title:
            raise HTTPException(422, "title: give the paper a title.")
        has_file = file is not None and bool(file.filename)
        if not has_file and not (text or "").strip():
            raise HTTPException(422, "Upload the paper as a file or paste its text.")

        stored, original, warnings = "", "", []
        if has_file:
            dest, original = await _save_upload(file, ALLOWED_PAPER_EXT, settings)  # type: ignore[arg-type]
            try:
                raw, warnings = await run_in_threadpool(extract_paper_text, dest, settings.pdf_engine)
            except ParseError as e:
                dest.unlink(missing_ok=True)
                raise HTTPException(400, str(e)) from None
            stored = str(dest)
        else:
            raw = clean_text(text or "")
        if len(raw) < 20:
            services._unlink(stored)
            raise HTTPException(400, "No readable question text was found in the paper.")
        if len(raw) > MAX_PAPER_CHARS:
            services._unlink(stored)
            raise HTTPException(413, f"The paper is too long ({len(raw):,} characters; the limit is {MAX_PAPER_CHARS:,}).")

        parsed = await run_in_threadpool(parse_paper, raw, rt.llm if may_use_model else None, Trace())
        if not may_use_model and rt.llm.available:
            parsed.warnings.insert(0, "Split by rules: papers are not sent to Gemini until the paid tier is confirmed.")
        parsed.warnings = [*warnings, *parsed.warnings]
        with rt.db.session() as s:
            paper = Paper(
                course_id=course_id, title=title, assessment_type=assessment_type, week=week, date=when,
                total_marks=total_marks, filename=original, stored_path=stored, raw_text=raw,
            )  # fmt: skip
            s.add(paper)
            s.flush()
            _store_parsed(s, paper, parsed)
            s.flush()
            return paper_out(s, paper, rt)

    @app.get("/api/papers/{paper_id}")
    def get_paper(paper_id: int, rt: RT):
        with rt.db.session() as s:
            return paper_out(s, paper_or_404(s, paper_id), rt)

    @app.patch("/api/papers/{paper_id}")
    def update_paper(paper_id: int, body: PaperUpdate, rt: RT):
        with rt.db.session() as s:
            p = paper_or_404(s, paper_id)
            data = body.model_dump(exclude_unset=True)
            if "week" in data and data["week"] is not None and data["week"] != p.week:
                no_active_paper_run(s, paper_id, "changing the assessment week")
            for key in ("title", "assessment_type", "week", "instructions"):
                if data.get(key) is not None:
                    setattr(p, key, data[key])
            if body.clear_date:
                p.date = None
            elif body.date is not None:
                p.date = body.date
            if body.clear_total_marks:
                p.total_marks = None
            elif body.total_marks is not None:
                p.total_marks = body.total_marks
            s.flush()
            return paper_out(s, p, rt)

    @app.delete("/api/papers/{paper_id}", status_code=204)
    def delete_paper(paper_id: int, rt: RT):
        with rt.db.session() as s:
            p = paper_or_404(s, paper_id)
            no_active_paper_run(s, paper_id, "deleting it")
            path = p.stored_path
            s.delete(p)
        services._unlink(path)
        return Response(status_code=204)

    @app.post("/api/papers/{paper_id}/parse")
    def reparse_paper(paper_id: int, rt: RT):
        with rt.db.session() as s:
            p = paper_or_404(s, paper_id)
            no_active_paper_run(s, paper_id, "parsing it again")
            raw = p.raw_text
            may_use_model = services.papers_may_use_model(settings, p.course)
        parsed = parse_paper(raw, rt.llm if may_use_model else None, Trace(use_cache=False))
        if not may_use_model and rt.llm.available:
            parsed.warnings.insert(0, "Split by rules: papers are not sent to Gemini until the paid tier is confirmed.")
        with rt.db.session() as s:
            p = paper_or_404(s, paper_id)
            _store_parsed(s, p, parsed)
            s.flush()
            return paper_out(s, p, rt)

    @app.put("/api/papers/{paper_id}/questions")
    def replace_questions(paper_id: int, body: QuestionList, rt: RT):
        """Save the teacher-confirmed question list. Unchanged questions keep their audits."""
        with rt.db.session() as s:
            p = paper_or_404(s, paper_id)
            no_active_paper_run(s, paper_id, "editing its questions")
            codes = {c.code for c in p.course.clos}
            if codes:
                unknown = sorted({q.declared_clo for q in body.questions if q.declared_clo and q.declared_clo not in codes})
                if unknown:
                    raise HTTPException(
                        422, f"These CLO codes are not defined for the course: {', '.join(unknown)}. "
                        f"Defined: {', '.join(sorted(codes))}."
                    )  # fmt: skip
            old = {q.label.lower(): q for q in p.questions}
            keep: list[Question] = []
            for i, item in enumerate(body.questions):
                cur = old.pop(item.label.lower(), None)
                same = cur is not None and cur.text.strip() == item.text and (cur.context or "").strip() == item.context
                if cur is not None and same:
                    cur.position, cur.label, cur.marks = i, item.label, item.marks
                    cur.declared_clo, cur.declared_bloom = item.declared_clo, item.declared_bloom
                    keep.append(cur)
                else:
                    if cur is not None:
                        s.delete(cur)
                    fresh = Question(
                        paper_id=p.id, position=i, label=item.label, context=item.context, text=item.text,
                        marks=item.marks, declared_clo=item.declared_clo, declared_bloom=item.declared_bloom,
                    )  # fmt: skip
                    s.add(fresh)
                    keep.append(fresh)
            for gone in old.values():
                s.delete(gone)
            p.questions_confirmed = 1
            if p.parsed_by == "":
                p.parsed_by = "manual"
            s.flush()
            s.refresh(p)
            return paper_out(s, p, rt)

    # ======================================================================= audits

    @app.post("/api/papers/{paper_id}/audit", status_code=202)
    def start_audit(paper_id: int, rt: RT):
        rt.llm.require()
        with rt.db.session() as s:
            p = paper_or_404(s, paper_id)
            services.require_private_model(settings, p.course)
            if _active(s, paper_id=paper_id) is not None:
                raise HTTPException(409, "An audit of this paper is already running.")
            if _active(s, course_id=p.course_id, kind="graph") is not None:
                raise HTTPException(409, "The concept graph for this course is being built. Start the audit when it finishes.")
            if not p.questions:
                raise UserError("This paper has no questions. Add or parse the questions first.")
            if not p.questions_confirmed:
                raise UserError("Confirm the question list before auditing, so the audit runs on the right wording.")
            lectures = p.course.lectures
            if any(lec.status == "processing" for lec in lectures):
                raise UserError("Some lecture files are still being processed. Start the audit when they are ready.")
            if not any(lec.status == "ready" for lec in lectures):
                raise UserError("Upload at least one lecture before auditing a paper.")
            if not any(lec.status == "ready" and lec.week <= p.week for lec in lectures):
                first = min(lec.week for lec in lectures if lec.status == "ready")
                raise UserError(
                    f"This paper is set in Week {p.week}, but the first lecture is in Week {first}, so every question "
                    "would be flagged. Check the paper's week or the lecture weeks."
                )
            run = AuditRun(course_id=p.course_id, paper_id=p.id, kind="paper", status="queued", model=rt.llm.model,
                           stats={"questions_total": len(p.questions), "questions_done": 0})  # fmt: skip
            s.add(run)
            s.flush()
            run_id = run.id
        rt.submit(services.run_paper_audit, run_id)
        with rt.db.session() as s:
            return run_out(s.get(AuditRun, run_id))

    def question_or_404(s, question_id: int) -> Question:
        q = s.get(Question, question_id)
        if q is None:
            raise HTTPException(404, "Question not found.")
        return q

    def _start_question_run(rt: Runtime, question_id: int, text: str, origin: str, allow_fix: bool) -> dict[str, Any]:
        rt.llm.require()
        with rt.db.session() as s:
            q = question_or_404(s, question_id)
            services.require_private_model(settings, q.paper.course)
            no_active_paper_run(s, q.paper_id, "auditing a single question")
            run = AuditRun(
                course_id=q.paper.course_id, paper_id=q.paper_id, kind="question", status="queued",
                model=rt.llm.model, target_question_id=q.id, stats={"questions_total": 1, "questions_done": 0},
            )  # fmt: skip
            s.add(run)
            s.flush()
            run_id = run.id
        rt.submit(services.run_question_audit, run_id, text, origin, allow_fix)
        with rt.db.session() as s:
            return run_out(s.get(AuditRun, run_id))  # type: ignore[return-value]

    @app.post("/api/questions/{question_id}/edit", status_code=202)
    def edit_question(question_id: int, body: EditIn, rt: RT):
        """Audit the teacher's own rewording. Nothing is approved until the teacher says so."""
        with rt.db.session() as s:
            q = question_or_404(s, question_id)
            if any(a.text.strip() == body.text and a.verdict != "error" for a in q.audits):
                raise HTTPException(409, "This exact wording has already been audited. Pick it from the list of wordings.")
            if problems := text_problems(body.text, q.context):
                raise HTTPException(422, f"text: {' '.join(problems)}")
        return _start_question_run(rt, question_id, body.text, "teacher_edit", body.auto_fix)

    @app.post("/api/questions/{question_id}/reaudit", status_code=202)
    def reaudit_question(question_id: int, rt: RT):
        """Audit the original wording again, for example after recording a verbal attestation."""
        with rt.db.session() as s:
            text = question_or_404(s, question_id).text
        return _start_question_run(rt, question_id, text, "original", True)

    @app.post("/api/questions/{question_id}/decision")
    def decide(question_id: int, body: DecisionIn, rt: RT):
        with rt.db.session() as s:
            q = question_or_404(s, question_id)
            no_active_paper_run(s, q.paper_id, "recording a decision")
            if body.action == "reopen":
                q.review_status, q.final_text, q.final_source = "pending", "", ""
                q.final_audit_id, q.reviewed_at = None, None
            elif body.action in ("reject", "restore"):
                if body.audit_id is None:
                    raise HTTPException(422, "audit_id: choose which rewrite to reject.")
                audit = s.get(QuestionAudit, body.audit_id)
                if audit is None or audit.question_id != q.id:
                    raise HTTPException(404, "That wording is not an audited wording of this question.")
                if audit.origin == "original":
                    raise HTTPException(422, "The original wording cannot be rejected. Edit it instead.")
                same = [a for a in q.audits if a.text.strip() == audit.text.strip() and a.origin != "original"]
                if body.action == "reject" and q.review_status == "approved" and q.final_audit_id in {a.id for a in same}:
                    raise HTTPException(409, "This wording is approved. Reopen the question before rejecting it.")
                for a in same:  # every check of this wording, so it does not come back as a suggestion
                    a.rejected = 1 if body.action == "reject" else 0
                if body.note:
                    q.teacher_note = body.note
            else:
                if body.audit_id is None:
                    raise HTTPException(422, "audit_id: choose which wording to approve.")
                audit = s.get(QuestionAudit, body.audit_id)
                if audit is None or audit.question_id != q.id or audit.verdict == "error":
                    raise HTTPException(404, "That wording is not an audited wording of this question.")
                if audit.verdict == "fail" and not body.accept_open_flags:
                    raise HTTPException(
                        409,
                        "This wording still has open flags. To approve it anyway, confirm that you accept them "
                        "and add a note saying why.",
                    )
                if audit.verdict == "fail" and len(body.note) < 10:
                    raise HTTPException(422, "note: say briefly why this wording is acceptable despite the flags (at least 10 characters).")
                q.review_status = "approved"
                audit.rejected = 0  # approving a wording you had rejected takes the rejection back
                q.final_text, q.final_source, q.final_audit_id = audit.text, audit.origin, audit.id
                q.teacher_note, q.reviewed_at = body.note, utcnow()
            s.flush()
            return {"question": question_out(q), "summary": services.paper_summary(q.paper.course, q.paper)}

    # ======================================================================= runs

    def run_or_404(s, run_id: int) -> AuditRun:
        r = s.get(AuditRun, run_id)
        if r is None:
            raise HTTPException(404, "Run not found.")
        return r

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: int, rt: RT):
        with rt.db.session() as s:
            return run_out(run_or_404(s, run_id))

    @app.get("/api/runs/{run_id}/events")
    def run_events(run_id: int, rt: RT, after: int = Query(default=0, ge=0), limit: int = Query(default=300, ge=1, le=1000)):
        with rt.db.session() as s:
            run = run_or_404(s, run_id)
            rows = list(
                s.scalars(
                    select(RunEvent).where(RunEvent.run_id == run_id, RunEvent.id > after).order_by(RunEvent.id).limit(limit)
                )
            )
            return {
                "run": run_out(run),
                "events": [
                    {"id": e.id, "ts": _iso(e.ts), "question_id": e.question_id, "agent": e.agent, "kind": e.kind,
                     "message": e.message, "data": e.data}
                    for e in rows
                ],
            }  # fmt: skip

    @app.post("/api/runs/{run_id}/cancel")
    def cancel_run(run_id: int, rt: RT):
        with rt.db.session() as s:
            run = run_or_404(s, run_id)
            if run.status not in ("queued", "running"):
                raise HTTPException(409, "This run has already finished.")
        rt.request_cancel(run_id)
        with rt.db.session() as s:
            run = s.get(AuditRun, run_id)
            if run is not None and run.status == "queued":
                # No worker has it yet: it ends now, and the worker skips it when its turn comes.
                run.status, run.finished_at = "cancelled", utcnow()
            s.flush()
            return run_out(run)

    # ======================================================================= exports

    @app.get("/api/papers/{paper_id}/changes")
    def paper_changes(paper_id: int, rt: RT):
        """Before and after, per question: outcome, AI suggestion status, word diff and check changes."""
        with rt.db.session() as s:
            p = paper_or_404(s, paper_id)
            return paper_changes_json(p.course, p)

    @app.get("/api/papers/{paper_id}/export/{kind}")
    def export(
        paper_id: int,
        kind: Literal["paper", "report", "obe", "changes"],
        rt: RT,
        tags: bool = True,
        format: Literal["pdf", "docx", "xlsx"] = "pdf",
    ):
        """Every deliverable is a print-ready PDF by default. The outcomes data is also offered as
        a spreadsheet (format=xlsx), and the paper and report as Word files (format=docx)."""
        if format == "xlsx" and kind != "obe":
            raise UserError("Only the outcomes report is available as a spreadsheet.")
        if format == "docx" and kind == "obe":
            raise UserError("The outcomes report is available as a PDF or a spreadsheet.")
        with rt.db.session() as s:
            p = paper_or_404(s, paper_id)
            if not p.questions:
                raise UserError("This paper has no questions to export.")
            course = p.course
            check = services.export_check(course, p)
            if not check["ready"]:
                raise HTTPException(409, "Not ready to export. " + " ".join(b["message"] for b in check["blockers"]))
            stem = re.sub(r"[^A-Za-z0-9]+", "-", f"{course.code}-{p.title}").strip("-")[:80] or "paper"
            docx_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            pdf = format == "pdf"
            ext, mime = ("pdf", "application/pdf") if pdf else ("docx", docx_type)
            if kind == "paper":
                data = revised_paper_pdf(course, p, show_tags=tags) if pdf else revised_paper_docx(course, p, show_tags=tags)
                name = f"{stem}-revised.{ext}"
            elif kind == "report":
                last = s.scalars(select(AuditRun).where(AuditRun.paper_id == p.id).order_by(AuditRun.id.desc())).first()
                model = last.model if last else ""
                data = audit_report_pdf(course, p, model=model) if pdf else audit_report_docx(course, p, model=model)
                name = f"{stem}-check-report.{ext}"
            elif kind == "changes":
                data = changes_pdf(course, p) if pdf else changes_docx(course, p)
                name = f"{stem}-before-and-after.{ext}"
            elif pdf:
                data, name, mime = obe_pdf(course, p), f"{stem}-outcomes-report.pdf", "application/pdf"
            else:
                data, name = obe_xlsx(course, p), f"{stem}-outcomes.xlsx"
                mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        return Response(content=data, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{name}"'})

    return app
