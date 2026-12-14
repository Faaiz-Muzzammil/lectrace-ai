"""Process-wide objects: database, evidence index, model client, background workers."""

from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from sqlalchemy import select, update

from .config import Settings
from .db import AuditRun, Course, Database, Lecture, utcnow
from .knowledge.embeddings import Embedder, FastEmbedEmbedder
from .knowledge.store import LectureIndex
from .llm import LLMBackend, LLMClient
from .tracing import make_tracer

log = logging.getLogger("lectrace")


class Runtime:
    def __init__(
        self,
        settings: Settings,
        *,
        backend: LLMBackend | None = None,
        embedder: Embedder | None = None,
        inline_jobs: bool = False,
    ):
        settings.ensure_dirs()
        self.settings = settings
        self.db = Database(settings.db_path)
        self.embedder: Embedder = embedder or FastEmbedEmbedder(settings.embed_model, settings.model_cache_dir)
        self.index = LectureIndex(settings.chroma_dir, self.embedder, self.db)

        reason = ""
        if backend is None and settings.llm_configured:
            try:
                from .llm.gemini import GeminiBackend

                backend = GeminiBackend(settings.gemini_api_key, settings.gemini_model, settings.llm_timeout_s)
            except Exception as e:
                reason = f"The Gemini client could not start: {e}"
                log.error(reason)
        self.tracer = make_tracer(settings)
        self.llm = LLMClient(
            backend,
            self.db,
            rpm=settings.llm_rpm,
            tpm=settings.llm_tpm,
            max_retries=settings.llm_max_retries,
            temperature=settings.temperature,
            cache_enabled=settings.llm_cache,
            tracer=self.tracer,
            unavailable_reason=reason,
            fallback_models=settings.fallback_model_list,
            thinking=settings.thinking_level or None,
            terse=settings.terse_output,
        )

        self._inline = inline_jobs
        self._executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="lectrace-job")
        self._cancel: dict[int, threading.Event] = {}
        self._lock = threading.Lock()
        self.write_lock = threading.Lock()  # serialises read-modify-write updates from worker threads
        self.recover()

    # ---- background jobs

    def submit(self, fn: Callable[..., Any], *args: Any) -> None:
        if self._inline:
            fn(self, *args)
            return

        def run() -> None:
            try:
                fn(self, *args)
            except Exception:  # job functions record their own failures; this is the last resort
                log.exception("Background job %s%s crashed", getattr(fn, "__name__", fn), args)

        self._executor.submit(run)

    def cancel_flag(self, run_id: int) -> threading.Event:
        with self._lock:
            return self._cancel.setdefault(run_id, threading.Event())

    def request_cancel(self, run_id: int) -> None:
        self.cancel_flag(run_id).set()

    def clear_cancel(self, run_id: int) -> None:
        with self._lock:
            self._cancel.pop(run_id, None)

    # ---- startup and shutdown

    def recover(self) -> None:
        """Anything left 'running' by a previous process did not finish."""
        with self.db.session() as s:
            s.execute(
                update(AuditRun)
                .where(AuditRun.status.in_(("queued", "running")))
                .values(status="interrupted", error="The server stopped while this run was in progress.", finished_at=utcnow())
            )
            s.execute(
                update(Lecture)
                .where(Lecture.status == "processing")
                .values(status="error", error="The server stopped while this file was being processed. Upload it again.")
            )
            s.execute(update(Course).where(Course.graph_status == "building").values(graph_status="stale"))

    def active_run(self, s, *, paper_id: int | None = None, course_id: int | None = None) -> AuditRun | None:
        q = select(AuditRun).where(AuditRun.status.in_(("queued", "running")))
        if paper_id is not None:
            q = q.where(AuditRun.paper_id == paper_id)
        if course_id is not None:
            q = q.where(AuditRun.course_id == course_id)
        return s.scalars(q.order_by(AuditRun.id.desc())).first()

    def shutdown(self) -> None:
        with self._lock:
            for ev in self._cancel.values():
                ev.set()
        self._executor.shutdown(wait=False, cancel_futures=True)
        if self.tracer is not None:
            self.tracer.flush()
        self.db.dispose()
