"""SQLite engine and ORM models."""

from __future__ import annotations

import datetime as dt
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from sqlalchemy import (
    JSON,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Course(Base):
    __tablename__ = "courses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(200))
    term: Mapped[str] = mapped_column(String(64), default="")
    assumed_prior: Mapped[str] = mapped_column(Text, default="")
    rules: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    graph: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    graph_status: Mapped[str] = mapped_column(String(16), default="none")  # none|building|ready|stale|error
    graph_error: Mapped[str] = mapped_column(Text, default="")
    graph_built_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    is_sample: Mapped[int] = mapped_column(Integer, default=0)
    # Bumped whenever anything an audit depends on changes: lecture files, their weeks,
    # attestations, assumed prior knowledge, CLOs or department rules.
    material_version: Mapped[int] = mapped_column(Integer, default=0)
    material_note: Mapped[str] = mapped_column(String(300), default="")
    material_changed_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)

    clos: Mapped[list["CLO"]] = relationship(
        back_populates="course", cascade="all, delete-orphan", order_by="CLO.position"
    )
    lectures: Mapped[list["Lecture"]] = relationship(
        back_populates="course", cascade="all, delete-orphan", order_by="Lecture.number"
    )
    attestations: Mapped[list["Attestation"]] = relationship(
        back_populates="course", cascade="all, delete-orphan", order_by="Attestation.id"
    )
    papers: Mapped[list["Paper"]] = relationship(
        back_populates="course", cascade="all, delete-orphan", order_by="Paper.id"
    )


class CLO(Base):
    __tablename__ = "clos"
    __table_args__ = (UniqueConstraint("course_id", "code", name="uq_clo_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    code: Mapped[str] = mapped_column(String(24))
    description: Mapped[str] = mapped_column(Text)
    bloom_level: Mapped[str] = mapped_column(String(16))
    plo_code: Mapped[str] = mapped_column(String(24), default="")

    course: Mapped[Course] = relationship(back_populates="clos")


class Lecture(Base):
    """One uploaded teaching material, attached to a numbered lecture and a teaching week."""

    __tablename__ = "lectures"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    week: Mapped[int] = mapped_column(Integer)
    date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    title: Mapped[str] = mapped_column(String(200), default="")
    kind: Mapped[str] = mapped_column(String(16), default="slides")  # slides|notes|transcript|recording
    ref_prefix: Mapped[str] = mapped_column(String(16), default="")  # e.g. "L6" or "L6b"
    filename: Mapped[str] = mapped_column(String(255), default="")
    stored_path: Mapped[str] = mapped_column(String(500), default="")
    # A recording: stored_path is the video or audio file, and media_mime says which.
    media_mime: Mapped[str] = mapped_column(String(32), default="")
    duration_s: Mapped[int] = mapped_column(Integer, default=0)
    # The teacher's own transcript of that recording, when it was attached.
    transcript_path: Mapped[str] = mapped_column(String(500), default="")
    transcript_filename: Mapped[str] = mapped_column(String(255), default="")
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(16), default="processing")  # processing|ready|error
    error: Mapped[str] = mapped_column(Text, default="")
    parser: Mapped[str] = mapped_column(String(32), default="")
    warnings: Mapped[list[str]] = mapped_column(JSON, default=list)
    notes: Mapped[list[str]] = mapped_column(JSON, default=list)  # informational, not problems
    progress: Mapped[str] = mapped_column(String(120), default="")  # shown while processing
    unit_count: Mapped[int] = mapped_column(Integer, default=0)
    char_count: Mapped[int] = mapped_column(Integer, default=0)
    concepts_cache: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)

    course: Mapped[Course] = relationship(back_populates="lectures")
    chunks: Mapped[list["Chunk"]] = relationship(
        back_populates="lecture", cascade="all, delete-orphan", order_by="Chunk.id"
    )


class Chunk(Base):
    """A citable passage: one slide, page, transcript segment, or a part of one."""

    __tablename__ = "chunks"
    __table_args__ = (UniqueConstraint("course_id", "ref", name="uq_chunk_ref"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    lecture_id: Mapped[int | None] = mapped_column(
        ForeignKey("lectures.id", ondelete="CASCADE"), index=True, nullable=True
    )
    attestation_id: Mapped[int | None] = mapped_column(
        ForeignKey("attestations.id", ondelete="CASCADE"), index=True, nullable=True
    )
    ref: Mapped[str] = mapped_column(String(48))
    source: Mapped[str] = mapped_column(String(16), default="lecture")  # lecture|attested
    lecture_no: Mapped[int] = mapped_column(Integer, default=0)
    week: Mapped[int] = mapped_column(Integer, default=0)
    unit_no: Mapped[int] = mapped_column(Integer, default=0)
    part_no: Mapped[int] = mapped_column(Integer, default=1)
    locator: Mapped[str] = mapped_column(String(64), default="")  # "Slide 14", "Page 3", "12:30-13:45"
    title: Mapped[str] = mapped_column(String(300), default="")
    lecture_title: Mapped[str] = mapped_column(String(200), default="")  # retrieval context only
    text: Mapped[str] = mapped_column(Text)
    # Seconds into the lecture recording, for transcript passages that carry times.
    start_s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    end_s: Mapped[int | None] = mapped_column(Integer, nullable=True)

    lecture: Mapped[Lecture | None] = relationship(back_populates="chunks")

    @property
    def label(self) -> str:
        if self.source == "attested":
            return f"Teacher attestation · Week {self.week}"
        return f"Lecture {self.lecture_no} · {self.locator}"


class Attestation(Base):
    """A teacher's statement that fills a gap the uploaded materials cannot show.

    kind="verbal": the topic was covered in class without slides (needs a week).
    kind="prior":  the topic is assumed knowledge from earlier courses.
    """

    __tablename__ = "attestations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    concept: Mapped[str] = mapped_column(String(200))
    week: Mapped[int | None] = mapped_column(Integer, nullable=True)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)

    course: Mapped[Course] = relationship(back_populates="attestations")


class Paper(Base):
    __tablename__ = "papers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    assessment_type: Mapped[str] = mapped_column(String(24), default="midterm")
    week: Mapped[int] = mapped_column(Integer)
    date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    total_marks: Mapped[float | None] = mapped_column(Float, nullable=True)
    instructions: Mapped[str] = mapped_column(Text, default="")
    filename: Mapped[str] = mapped_column(String(255), default="")
    stored_path: Mapped[str] = mapped_column(String(500), default="")
    raw_text: Mapped[str] = mapped_column(Text, default="")
    parsed_by: Mapped[str] = mapped_column(String(24), default="")  # llm|rules|manual
    parse_warnings: Mapped[list[str]] = mapped_column(JSON, default=list)
    questions_confirmed: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)

    course: Mapped[Course] = relationship(back_populates="papers")
    questions: Mapped[list["Question"]] = relationship(
        back_populates="paper", cascade="all, delete-orphan", order_by="Question.position"
    )
    runs: Mapped[list["AuditRun"]] = relationship(
        back_populates="paper", cascade="all, delete-orphan", order_by="AuditRun.id"
    )


class Question(Base):
    __tablename__ = "questions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    label: Mapped[str] = mapped_column(String(32))
    context: Mapped[str] = mapped_column(Text, default="")  # shared stem for sub-parts
    text: Mapped[str] = mapped_column(Text)
    marks: Mapped[float | None] = mapped_column(Float, nullable=True)
    declared_clo: Mapped[str] = mapped_column(String(24), default="")
    declared_bloom: Mapped[str] = mapped_column(String(16), default="")
    source_match: Mapped[float | None] = mapped_column(Float, nullable=True)  # parse fidelity, 0-100

    # Teacher review state
    review_status: Mapped[str] = mapped_column(String(16), default="pending")  # pending|approved
    final_text: Mapped[str] = mapped_column(Text, default="")
    final_source: Mapped[str] = mapped_column(String(16), default="")  # original|fix|teacher_edit
    final_audit_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    teacher_note: Mapped[str] = mapped_column(Text, default="")
    reviewed_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)

    paper: Mapped[Paper] = relationship(back_populates="questions")
    audits: Mapped[list["QuestionAudit"]] = relationship(
        back_populates="question", cascade="all, delete-orphan", order_by="QuestionAudit.id"
    )


class AuditRun(Base):
    __tablename__ = "audit_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    paper_id: Mapped[int | None] = mapped_column(
        ForeignKey("papers.id", ondelete="CASCADE"), index=True, nullable=True
    )
    course_id: Mapped[int] = mapped_column(Integer, index=True)
    kind: Mapped[str] = mapped_column(String(16), default="paper")  # paper|question|graph
    status: Mapped[str] = mapped_column(String(16), default="queued")
    # queued|running|completed|failed|cancelled|interrupted
    error: Mapped[str] = mapped_column(Text, default="")
    model: Mapped[str] = mapped_column(String(64), default="")
    stats: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    paper_checks: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    target_question_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)

    paper: Mapped[Paper | None] = relationship(back_populates="runs")
    events: Mapped[list["RunEvent"]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="RunEvent.id"
    )


class QuestionAudit(Base):
    """The audit of one wording of one question: the original, a fix attempt, or a teacher edit."""

    __tablename__ = "question_audits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("audit_runs.id", ondelete="CASCADE"), index=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), index=True)
    attempt: Mapped[int] = mapped_column(Integer, default=0)
    origin: Mapped[str] = mapped_column(String(16), default="original")  # original|fix|teacher_edit
    text: Mapped[str] = mapped_column(Text)
    verdict: Mapped[str] = mapped_column(String(8))  # pass|flag|fail|error
    result: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    # What this audit was judged against, to tell when it has gone out of date.
    material_version: Mapped[int] = mapped_column(Integer, default=0)
    assessment_week: Mapped[int] = mapped_column(Integer, default=0)  # 0: recorded before this was tracked
    # 1 when the teacher rejected this rewrite: it is never suggested again until restored.
    rejected: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)

    question: Mapped[Question] = relationship(back_populates="audits")


class RunEvent(Base):
    __tablename__ = "run_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("audit_runs.id", ondelete="CASCADE"), index=True)
    ts: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    question_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    agent: Mapped[str] = mapped_column(String(24), default="")
    kind: Mapped[str] = mapped_column(String(16), default="info")  # start|tool|result|info|warn|error
    message: Mapped[str] = mapped_column(Text, default="")
    data: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    run: Mapped[AuditRun] = relationship(back_populates="events")


class LLMCacheEntry(Base):
    __tablename__ = "llm_cache"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    model: Mapped[str] = mapped_column(String(64), default="")
    value: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class Database:
    def __init__(self, path: Path | str):
        self.path = str(path)
        url = "sqlite://" if self.path == ":memory:" else f"sqlite:///{self.path}"
        kwargs: dict[str, Any] = {"connect_args": {"check_same_thread": False, "timeout": 30}}
        if self.path == ":memory:":
            from sqlalchemy.pool import StaticPool

            kwargs["poolclass"] = StaticPool
        self.engine = create_engine(url, **kwargs)

        @event.listens_for(self.engine, "connect")
        def _pragmas(dbapi_conn, _record):  # pragma: no cover - driver hook
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            if self.path != ":memory:":
                cur.execute("PRAGMA journal_mode=WAL")
                cur.execute("PRAGMA synchronous=NORMAL")
            cur.execute("PRAGMA busy_timeout=30000")
            cur.close()

        Base.metadata.create_all(self.engine)
        self.upgrade()
        self._factory = sessionmaker(self.engine, expire_on_commit=False, autoflush=False)

    def upgrade(self) -> list[str]:
        """Add columns that newer versions define but an existing database lacks.

        create_all() only creates missing tables. Without this, adding a field to a
        model would break every database made by an earlier version. Columns are
        only ever added, never dropped or retyped, so this is safe to run on every start.
        """
        import json

        from sqlalchemy import inspect, text

        added: list[str] = []
        insp = inspect(self.engine)
        with self.engine.begin() as conn:
            for table in Base.metadata.sorted_tables:
                have = {c["name"] for c in insp.get_columns(table.name)}
                for col in table.columns:
                    if col.name in have:
                        continue
                    ddl_type = col.type.compile(dialect=self.engine.dialect)
                    value: Any = None
                    if col.default is not None and getattr(col.default, "is_scalar", False):
                        value = col.default.arg
                    elif col.default is not None and callable(getattr(col.default, "arg", None)):
                        try:
                            produced = col.default.arg(None)
                            if isinstance(produced, (dict, list)):
                                value = json.dumps(produced)
                        except Exception:
                            value = None
                    if isinstance(value, bool):
                        value = int(value)
                    default_sql = ""
                    if isinstance(value, (int, float)):
                        default_sql = f" DEFAULT {value}"
                    elif isinstance(value, str):
                        default_sql = " DEFAULT '" + value.replace("'", "''") + "'"
                    conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {ddl_type}{default_sql}'))
                    added.append(f"{table.name}.{col.name}")
        return added

    @contextmanager
    def session(self) -> Iterator[Session]:
        s = self._factory()
        try:
            yield s
            s.commit()
        except Exception:
            s.rollback()
            raise
        finally:
            s.close()

    def dispose(self) -> None:
        self.engine.dispose()
