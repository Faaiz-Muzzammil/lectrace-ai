"""What agents call: structured calls and tool-using loops, with the safety rails.

Every model call goes through `LLMClient._call`, which applies, in order:
a persistent response cache, a requests-per-minute limiter, and retry with
backoff for rate limits and transient failures. Replies are always validated
against a Pydantic model; invalid replies are sent back to the model with the
exact validation error and a bounded number of chances to correct them.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field, replace
from typing import Any, Callable

from pydantic import BaseModel, ValidationError

from ..db import Database, LLMCacheEntry
from .base import (
    LLMBackend,
    LLMError,
    LLMModelUnavailable,
    LLMRateLimited,
    LLMRequest,
    LLMResponse,
    LLMRetriesExhausted,
    LLMTransient,
    LLMUnavailable,
    ToolDecl,
    llm_schema,
)

# Failures after which the same conversation may start over on another model.
_MODEL_LOST = (LLMModelUnavailable, LLMRetriesExhausted)


class _ConversationLost(Exception):
    """The model holding a conversation stopped serving it partway through."""

    def __init__(self, model: str, cause: LLMError):
        super().__init__(str(cause))
        self.model, self.cause = model, cause


class RunCancelled(Exception):
    """The teacher cancelled the run."""


# --------------------------------------------------------------------------- tracing


@dataclass
class Trace:
    """Collects events and usage for one run. Safe to share across worker threads."""

    sink: Callable[[dict[str, Any]], None] | None = None
    is_cancelled: Callable[[], bool] | None = None
    question_id: int | None = None
    cache_salt: str = ""
    use_cache: bool = True
    token_budget: int = 0  # 0: no limit. Input plus output tokens across the whole run.
    stats: dict[str, float] = field(
        default_factory=lambda: {
            "llm_calls": 0,
            "cache_hits": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "tool_calls": 0,
            "retries": 0,
            "fallback_calls": 0,
        }
    )
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def emit(self, agent: str, kind: str, message: str, data: dict[str, Any] | None = None) -> None:
        if self.sink is not None:
            try:
                self.sink(
                    {
                        "question_id": self.question_id,
                        "agent": agent,
                        "kind": kind,
                        "message": message,
                        "data": data,
                    }
                )
            except Exception:
                pass  # tracing must never break an audit

    def bump(self, key: str, n: float = 1) -> None:
        with self._lock:
            self.stats[key] = self.stats.get(key, 0) + n

    def check_cancelled(self) -> None:
        if self.is_cancelled is not None and self.is_cancelled():
            raise RunCancelled()

    def for_question(self, question_id: int | None) -> "Trace":
        """A view bound to one question that shares stats and sink with the parent."""
        child = Trace(
            sink=self.sink,
            is_cancelled=self.is_cancelled,
            question_id=question_id,
            cache_salt=self.cache_salt,
            use_cache=self.use_cache,
            token_budget=self.token_budget,
        )
        child.stats = self.stats
        child._lock = self._lock
        return child


# --------------------------------------------------------------------------- rate limiting


class RateLimiter:
    """Sliding one-minute windows for requests and for (estimated) input tokens, one pair per model.

    Gemini counts its quotas per model, so a model's calls never hold back another's.
    Blocks the caller until a slot is free. After the API answers 429, `pause`
    holds back every worker calling that model, not only the one that was
    refused: otherwise the others keep firing into the same exhausted quota and
    use up their retries.
    """

    # After a 429 the model's per-minute cap drops to this share of what it was, and climbs
    # back one step per quiet minute. The real quota is often lower than the configured one
    # (shared keys, per-project limits), and learning it stops the run from hitting it again.
    BACKOFF = 0.7
    RECOVER_EVERY_S = 60.0

    def __init__(self, per_minute: int, tokens_per_minute: int = 0):
        self.per_minute = max(1, int(per_minute))
        self.tokens_per_minute = max(0, int(tokens_per_minute))
        self._windows: dict[str, deque[tuple[float, int]]] = {}
        self._paused: dict[str, float] = {}
        self._cap: dict[str, int] = {}
        self._cap_changed: dict[str, float] = {}
        # Callers continuing a conversation that are waiting for a slot. Fresh requests
        # give way to them, so a started question finishes before a new one takes its slots.
        self._waiters: dict[str, int] = {}
        self._lock = threading.Lock()

    def pause(self, model: str, seconds: float) -> None:
        with self._lock:
            self._paused[model] = max(self._paused.get(model, 0.0), time.monotonic() + seconds)

    def penalize(self, model: str) -> None:
        """The API refused a call on `model` for rate: lower its cap so later calls stay under it."""
        with self._lock:
            cap = self._cap.get(model, self.per_minute)
            self._cap[model] = max(1, int(cap * self.BACKOFF))
            self._cap_changed[model] = time.monotonic()

    def cap(self, model: str) -> int:
        with self._lock:
            return self._cap_of(model, time.monotonic())

    def _cap_of(self, model: str, now: float) -> int:
        """The model's current per-minute cap, recovering after quiet minutes. Lock held."""
        cap = self._cap.get(model, self.per_minute)
        if cap < self.per_minute:
            steps = int((now - self._cap_changed.get(model, now)) // self.RECOVER_EVERY_S)
            if steps > 0:
                cap = min(self.per_minute, cap + steps)
                self._cap[model] = cap
                self._cap_changed[model] = now
        return cap

    def _wait_for(self, model: str, tokens: int, now: float) -> float:
        """Seconds until `model` has a free slot; 0 when it has one now. Call with the lock held."""
        times = self._windows.setdefault(model, deque())
        while times and now - times[0][0] >= 60.0:
            times.popleft()
        wait = self._paused.get(model, 0.0) - now
        if wait > 0:
            return wait
        # A request bigger than the whole token budget still goes once the window is empty.
        over_tokens = (
            self.tokens_per_minute > 0
            and bool(times)
            and sum(t for _, t in times) + tokens > self.tokens_per_minute
        )
        cap = self._cap_of(model, now)
        if len(times) < cap and not over_tokens:
            return 0.0
        if len(times) >= cap:
            # The slot that frees up is the one `cap` places from the end of the window.
            return 60.0 - (now - times[len(times) - cap][0]) + 0.05
        return 60.0 - (now - times[0][0]) + 0.05

    def try_acquire(self, model: str = "", tokens: int = 0, *, yield_to_waiters: bool = False) -> bool:
        """Takes a slot on `model` if one is free right now, without waiting. With
        `yield_to_waiters`, a free slot is left for a conversation already waiting on it."""
        with self._lock:
            now = time.monotonic()
            if yield_to_waiters and self._waiters.get(model, 0) > 0:
                return False
            if self._wait_for(model, tokens, now) > 0:
                return False
            self._windows[model].append((now, max(0, int(tokens))))
            return True

    def acquire(
        self, trace: Trace | None = None, *, model: str = "", tokens: int = 0, priority: bool = False
    ) -> float:
        waited = 0.0
        if priority:
            with self._lock:
                self._waiters[model] = self._waiters.get(model, 0) + 1
        try:
            while True:
                with self._lock:
                    now = time.monotonic()
                    wait = self._wait_for(model, tokens, now)
                    if wait <= 0 and (priority or self._waiters.get(model, 0) == 0):
                        self._windows[model].append((now, max(0, int(tokens))))
                        return waited
                if trace is not None:
                    trace.check_cancelled()
                step = min(max(wait, 0.05), 1.0)
                time.sleep(step)
                waited += step
        finally:
            if priority:
                with self._lock:
                    self._waiters[model] = max(0, self._waiters.get(model, 0) - 1)


# The house style for everything the agents write: short, plain, exact. It cuts output
# tokens (and so time) without making the teacher-facing text hard to read.
TERSE_STYLE = """Output style. Teachers read what you write, and every token costs time.
- Lead with the fact. Short plain sentences, one idea each.
- No filler, hedging, pleasantries, or restating the question or the passages.
- Each reason or explanation: 25 words at most. Each claim: 20 words at most.
- Keep quotes, passage references, numbers, names and technical terms exact.
- Never drop "not", "no", "never" or "only"."""

# Only the exam-check agents write in it. Lecture reading (slide pictures, the topic map)
# keeps full descriptions, because search depends on them.
TERSE_AGENTS = {"coverage", "answer", "bloom", "verifier", "fix"}

_THINKING_ORDER = ["minimal", "low", "medium", "high"]
# Agents whose output is a teacher-facing rewrite think at least this hard.
_MIN_THINKING = {"fix": "medium"}

_IMAGE_TOKENS = 1300  # rough cost of one picture of up to 1600 px


def estimate_tokens(req: LLMRequest) -> int:
    """Input tokens a request will use, from its size (about 4 characters per token)."""
    chars = len(req.system)
    images = 0
    media = 0
    for t in req.turns:
        if t.get("role") == "user":
            chars += len(t.get("text", ""))
            images += len(t.get("images", []))
            media += sum(int(m.get("tokens") or 0) for m in t.get("media", []))
        else:
            chars += len(json.dumps(t.get("raw") or t.get("results") or "", ensure_ascii=False, default=str))
    for tool in req.tools:
        chars += len(tool.name) + len(tool.description) + len(json.dumps(tool.parameters))
    if req.json_schema:
        chars += len(json.dumps(req.json_schema))
    return chars // 4 + images * _IMAGE_TOKENS + media


# --------------------------------------------------------------------------- tool specs


@dataclass
class ToolSpec:
    name: str
    description: str
    args: type[BaseModel]
    fn: Callable[[Any], dict[str, Any]]
    describe: Callable[[Any], str] | None = None  # short line for the run trace


@dataclass
class SubmitSpec:
    """The tool an agent calls to hand in its final, schema-checked answer."""

    name: str
    description: str
    schema: type[BaseModel]
    # Returns problems to send back to the model. An empty list accepts the answer.
    validate: Callable[[Any], list[str]] | None = None


# --------------------------------------------------------------------------- the client

_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.I)


def _parse_json_text(text: str) -> Any:
    t = _FENCE.sub("", text.strip())
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        start, end = t.find("{"), t.rfind("}")
        if start != -1 and end > start:
            return json.loads(t[start : end + 1])
        raise


def _short_errors(e: ValidationError, limit: int = 8) -> list[str]:
    out = []
    for err in e.errors()[:limit]:
        loc = ".".join(str(x) for x in err["loc"]) or "(root)"
        out.append(f"{loc}: {err['msg']}")
    return out


class LLMClient:
    MAX_CORRECTIONS = 2

    def __init__(
        self,
        backend: LLMBackend | None,
        db: Database,
        *,
        rpm: int = 10,
        tpm: int = 0,
        max_retries: int = 5,
        temperature: float | None = None,
        cache_enabled: bool = True,
        tracer: Any = None,
        unavailable_reason: str = "",
        fallback_models: list[str] | None = None,
        thinking: str | None = None,
        terse: bool = False,
    ):
        self.backend = backend
        self.db = db
        self.max_retries = max_retries
        self.temperature = temperature
        self.cache_enabled = cache_enabled
        self.limiter = RateLimiter(rpm, tpm)
        self.thinking = thinking or None
        self.terse = terse
        self.tracer = tracer
        self._unavailable_reason = unavailable_reason
        self._fallbacks = [m.strip() for m in (fallback_models or []) if m and m.strip()]
        self._down: dict[str, float] = {}
        self._down_lock = threading.Lock()
        # Requests being answered right now, by cache key. An identical request that arrives
        # meanwhile waits for that answer instead of spending a second call on it.
        self._inflight: dict[str, threading.Event] = {}
        self._inflight_lock = threading.Lock()

    @property
    def available(self) -> bool:
        return self.backend is not None

    @property
    def primary_model(self) -> str:
        return self.backend.model if self.backend else ""

    @property
    def models(self) -> list[str]:
        if self.backend is None:
            return []
        out = [self.backend.model]
        for m in self._fallbacks:
            if m and m not in out:
                out.append(m)
        return out

    @property
    def model(self) -> str:
        """The model new conversations start on: the first in the chain that is not resting."""
        chain = self.models
        if not chain:
            return ""
        now = time.monotonic()
        with self._down_lock:
            for m in chain:
                if self._down.get(m, 0.0) <= now:
                    return m
            return min(chain, key=lambda m: self._down.get(m, 0.0))

    def model_status(self) -> list[dict[str, Any]]:
        now = time.monotonic()
        with self._down_lock:
            return [
                {"model": m, "resting_for_s": max(0, round(self._down.get(m, 0.0) - now))}
                for m in self.models
            ]

    def _rest(self, model: str, seconds: float) -> None:
        with self._down_lock:
            self._down[model] = max(self._down.get(model, 0.0), time.monotonic() + seconds)

    def _alternative(self, current: str) -> str | None:
        now = time.monotonic()
        with self._down_lock:
            for m in self.models:
                if m != current and self._down.get(m, 0.0) <= now:
                    return m
        return None

    def _take_slot(self, req: LLMRequest, trace: Trace, est: int) -> tuple[LLMRequest, float]:
        """A rate-limit slot for this request. When its model has used up this minute's
        requests, a fresh request moves to the next model in the chain that has a slot free
        (each model has its own quota), instead of waiting. A conversation already holding
        a model's steps stays on it and waits, ahead of fresh requests: finishing a started
        question sooner beats starting another one."""
        fresh = not any(t.get("role") == "model" for t in req.turns)
        if self.limiter.try_acquire(req.model, est, yield_to_waiters=fresh):
            return req, 0.0
        if not fresh:
            return req, self.limiter.acquire(trace, model=req.model, tokens=est, priority=True)
        now = time.monotonic()
        for m in self.models:
            if m == req.model:
                continue
            with self._down_lock:
                resting = self._down.get(m, 0.0) > now
            if not resting and self.limiter.try_acquire(m, est, yield_to_waiters=True):
                trace.bump("spilled_calls")
                return replace(req, model=m), 0.0
        return req, self.limiter.acquire(trace, model=req.model, tokens=est)

    # ---- recordings

    def upload_media(self, path: str, mime_type: str, trace: Trace | None = None) -> dict[str, Any]:
        """Hand a recording to the provider so calls can refer to it. Returns
        {"uri", "name", "duration_s" (float or None)}. Call delete_media when done."""
        self.require()
        assert self.backend is not None
        upload = getattr(self.backend, "upload_media", None)
        if upload is None:
            raise LLMError("This model backend cannot read recordings.")
        last: LLMError | None = None
        for attempt in range(max(1, self.max_retries)):
            if trace is not None:
                trace.check_cancelled()
            try:
                return upload(path, mime_type)
            except LLMTransient as e:
                last = e
                time.sleep(min(30.0, 2.0 * (attempt + 1)))
        raise LLMRetriesExhausted(f"The recording could not be uploaded: {last}")

    def delete_media(self, handle: dict[str, Any] | None) -> None:
        """Remove an uploaded recording from the provider. Never raises."""
        delete = getattr(self.backend, "delete_media", None)
        if handle and delete is not None:
            try:
                delete(handle)
            except Exception:
                pass

    def require(self) -> None:
        if self.backend is None:
            raise LLMUnavailable(
                self._unavailable_reason
                or "No Gemini API key is configured. Add GEMINI_API_KEY to backend/.env and restart the server."
            )

    # ---- one call, with cache, limiter and retries

    def _cache_key(self, req: LLMRequest, salt: str) -> str:
        payload = json.dumps(
            {"backend": self.backend.name if self.backend else "", "salt": salt, **req.fingerprint()},
            sort_keys=True,
            ensure_ascii=False,
            default=str,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def thinking_for(self, agent: str) -> str | None:
        if not self.thinking:
            return None
        floor = _MIN_THINKING.get(agent)
        if floor and _THINKING_ORDER.index(floor) > _THINKING_ORDER.index(self.thinking):
            return floor
        return self.thinking

    def _call(self, agent: str, req: LLMRequest, trace: Trace) -> LLMResponse:
        self.require()
        assert self.backend is not None
        trace.check_cancelled()
        if req.thinking is None and self.thinking:
            req = replace(req, thinking=self.thinking_for(agent))
        if self.terse and agent in TERSE_AGENTS and req.system and TERSE_STYLE not in req.system:
            req = replace(req, system=f"{req.system}\n\n{TERSE_STYLE}")

        use_cache = self.cache_enabled and trace.use_cache
        key = self._cache_key(req, trace.cache_salt)
        if not use_cache:
            return self._call_model(agent, req, trace, key, store=False)
        hit = self._cache_get(key, req, trace)
        if hit is not None:
            return hit
        # Single flight: only one worker asks the model for a given request at a time.
        while True:
            with self._inflight_lock:
                ev = self._inflight.get(key)
                if ev is None:
                    ev = self._inflight[key] = threading.Event()
                    break
            while not ev.wait(0.5):
                trace.check_cancelled()
            hit = self._cache_get(key, req, trace)
            if hit is not None:
                trace.bump("deduped_calls")
                return hit
            # The other worker failed; take the lead and try ourselves.
        try:
            return self._call_model(agent, req, trace, key, store=True)
        finally:
            with self._inflight_lock:
                self._inflight.pop(key, None)
            ev.set()

    CANCEL_POLL_S = 0.25

    def _complete(self, req: LLMRequest, trace: Trace) -> LLMResponse:
        """The model call itself, abandoned the moment the run is cancelled.

        A call can take up to the request timeout (longer when the model is overloaded), and
        the SDK cannot interrupt it. It runs on its own thread; a cancel stops waiting for it
        at once. Its late answer is dropped, never cached and never counted."""
        assert self.backend is not None
        if trace.is_cancelled is None:
            return self.backend.complete(req)
        box: dict[str, Any] = {}
        done = threading.Event()

        def run() -> None:
            try:
                box["resp"] = self.backend.complete(req)  # type: ignore[union-attr]
            except BaseException as e:  # handed back to the waiting worker below
                box["err"] = e
            finally:
                done.set()

        threading.Thread(target=run, daemon=True, name="llm-call").start()
        while not done.wait(self.CANCEL_POLL_S):
            trace.check_cancelled()
        if "err" in box:
            raise box["err"]
        return box["resp"]

    def _cache_get(self, key: str, req: LLMRequest, trace: Trace) -> LLMResponse | None:
        with self.db.session() as s:
            hit = s.get(LLMCacheEntry, key)
            if hit is None:
                return None
            value = hit.value
        trace.bump("cache_hits")
        resp = LLMResponse.from_json(value)
        resp.cached = True
        resp.model = req.model
        return resp

    def _call_model(self, agent: str, req: LLMRequest, trace: Trace, key: str, *, store: bool) -> LLMResponse:
        if trace.token_budget and trace.stats["input_tokens"] + trace.stats["output_tokens"] >= trace.token_budget:
            raise LLMError(
                f"This run reached its token budget of {trace.token_budget:,} tokens and was stopped. "
                "Raise LECTRACE_MAX_RUN_TOKENS in backend/.env to allow more."
            )

        attempt = 0
        switches = 0
        est = estimate_tokens(req) if self.limiter.tokens_per_minute else 0
        while True:
            req, waited = self._take_slot(req, trace, est)
            # "Lite" models already think at their lightest by default; a set level only slows
            # them down. An agent's own floor (the rewriter's "medium") still applies.
            if req.thinking and req.thinking == self.thinking and "lite" in req.model:
                req = replace(req, thinking=None)
            if waited >= 5:
                trace.emit(agent, "info", f"Waited {waited:.0f}s for the model rate limit.")
            started = time.monotonic()
            try:
                resp = self._complete(req, trace)
                break
            except (LLMTransient, LLMModelUnavailable) as e:
                # A conversation that already holds this model's steps (thought signatures,
                # function calls) must stay on it. A fresh request may move to the next model.
                fresh = not any(t.get("role") == "model" for t in req.turns)
                if isinstance(e, LLMModelUnavailable):
                    rest = e.cooldown_s
                elif isinstance(e, LLMRateLimited):
                    rest = max(60.0, float(e.retry_after or 0))
                else:
                    rest = 120.0
                if isinstance(e, LLMRateLimited):
                    # The quota is lower than we thought: send fewer calls a minute from now on.
                    self.limiter.penalize(req.model)
                alt = self._alternative(req.model) if fresh and switches < len(self.models) else None
                if alt is not None:
                    self._rest(req.model, rest)
                    switches += 1
                    trace.bump("fallback_calls")
                    trace.emit(agent, "warn", f"{req.model} is not available right now ({_short(e)}). Switching to {alt}.")
                    req = replace(req, model=alt)
                    continue
                if isinstance(e, LLMModelUnavailable):
                    # Resting it lets a conversation pinned here start again on another model.
                    self._rest(req.model, rest)
                    raise
                attempt += 1
                if attempt > self.max_retries:
                    self._rest(req.model, rest)
                    raise LLMRetriesExhausted(f"{e} (gave up after {self.max_retries} retries)") from e
                delay = min(60.0, 2.0 ** attempt) + random.uniform(0, 1.0)
                if isinstance(e, LLMRateLimited):
                    if e.retry_after:
                        delay = max(delay, min(e.retry_after + 1.0, 90.0))
                    # Every worker on this model waits too, instead of spending its retries on the same quota.
                    self.limiter.pause(req.model, delay)
                trace.bump("retries")
                trace.emit(agent, "warn", f"{e} Retrying in {delay:.0f}s (attempt {attempt}/{self.max_retries}).")
                deadline = time.monotonic() + delay
                while time.monotonic() < deadline:
                    trace.check_cancelled()
                    time.sleep(min(0.5, max(0.0, deadline - time.monotonic())))

        resp.model = req.model
        trace.bump("llm_calls")
        trace.bump("input_tokens", resp.input_tokens)
        trace.bump("output_tokens", resp.output_tokens)
        if self.tracer is not None:
            self.tracer.generation(
                agent=agent, req=req, resp=resp, seconds=time.monotonic() - started, question_id=trace.question_id
            )
        if store:
            try:
                with self.db.session() as s:
                    s.merge(LLMCacheEntry(key=key, model=req.model, value=resp.to_json()))
            except Exception:
                pass  # two workers racing on the same key is harmless
        return resp

    # ---- structured single call

    def structured(
        self,
        *,
        agent: str,
        system: str,
        prompt: str,
        schema: type[BaseModel],
        trace: Trace,
        validate: Callable[[Any], list[str]] | None = None,
        images: list[dict[str, str]] | None = None,
        media: list[dict[str, Any]] | None = None,
    ) -> Any:
        """One call that must return JSON matching `schema`. `images`: [{mime_type, data (base64)}].
        `media`: recordings uploaded with upload_media (see LLMRequest)."""
        self.require()
        first: dict[str, Any] = {"role": "user", "text": prompt}
        if images:
            first["images"] = list(images)
        if media:
            first["media"] = list(media)
        js = llm_schema(schema)
        return self._with_restart(
            agent, trace, lambda start: self._structured_once(agent, system, first, schema, js, trace, validate, start)
        )

    def _with_restart(self, agent: str, trace: Trace, attempt: Callable[[str], Any]) -> Any:
        """Run `attempt(start_model)`. If its model drops out partway (daily quota spent, or
        overloaded past every retry), start the conversation over on the next model that is
        free. Its earlier steps carry that model's thought signatures, so they cannot move."""
        start = ""
        restarts = 0
        while True:
            try:
                return attempt(start)
            except _ConversationLost as lost:
                alt = self._alternative(lost.model) if restarts < len(self.models) - 1 else None
                if alt is None:
                    raise lost.cause from None
                restarts += 1
                trace.bump("fallback_calls")
                trace.emit(
                    agent, "warn",
                    f"{lost.model} stopped answering partway ({_short(lost.cause)}). Starting this step again on {alt}.",
                )  # fmt: skip
                start = alt

    def _call_in(self, agent: str, req: LLMRequest, trace: Trace) -> LLMResponse:
        """`_call`, marking a lost model as fatal to the conversation only once it holds model steps."""
        try:
            return self._call(agent, req, trace)
        except _MODEL_LOST as e:
            if any(t.get("role") == "model" for t in req.turns):
                raise _ConversationLost(req.model, e) from e
            raise

    def _structured_once(
        self,
        agent: str,
        system: str,
        first: dict[str, Any],
        schema: type[BaseModel],
        js: dict[str, Any],
        trace: Trace,
        validate: Callable[[Any], list[str]] | None,
        start: str,
    ) -> Any:
        turns: list[dict[str, Any]] = [first]
        last_problem = ""
        pinned = start
        for round_no in range(self.MAX_CORRECTIONS + 1):
            req = LLMRequest(
                model=pinned or self.model,
                system=system,
                turns=turns,
                tool_choice="none",
                json_schema=js,
                temperature=self.temperature,
            )
            resp = self._call_in(agent, req, trace)
            pinned = resp.model or req.model
            problems: list[str]
            obj = None
            try:
                obj = schema.model_validate(_parse_json_text(resp.text))
                problems = validate(obj) if validate else []
            except ValidationError as e:
                problems = _short_errors(e)
            except (json.JSONDecodeError, ValueError) as e:
                problems = [f"The reply was not valid JSON: {e}"]
            if not problems:
                return obj
            last_problem = "; ".join(problems)
            if obj is not None and round_no == self.MAX_CORRECTIONS:
                trace.emit(agent, "warn", f"Accepted a reply with unresolved problems: {last_problem}")
                return obj
            trace.emit(agent, "warn", f"Reply rejected, asking the model to correct it: {last_problem}")
            turns = turns + [
                {"role": "model", "raw": resp.raw or [_text_step(resp.text)]},
                {
                    "role": "user",
                    "text": "Your reply was rejected for these reasons:\n- "
                    + "\n- ".join(problems)
                    + "\nReturn the corrected JSON object only.",
                },
            ]
        raise LLMError(f"{agent}: the model did not return a valid reply. Last problem: {last_problem}")

    # ---- tool-using loop

    def tool_loop(
        self,
        *,
        agent: str,
        system: str,
        prompt: str,
        tools: list[ToolSpec],
        submit: SubmitSpec,
        trace: Trace,
        max_rounds: int = 5,
    ) -> Any:
        """Let the model call tools until it hands in an answer through `submit`.

        The model decides what to look up and when it has enough. After
        `max_rounds` rounds of tool use it is restricted to the submit tool, so
        the loop always terminates.
        """
        self.require()
        by_name = {t.name: t for t in tools}
        decls = [ToolDecl(t.name, t.description, llm_schema(t.args)) for t in tools]
        decls.append(ToolDecl(submit.name, submit.description, llm_schema(submit.schema)))
        return self._with_restart(
            agent, trace,
            lambda start: self._tool_loop_once(agent, system, prompt, by_name, decls, submit, trace, max_rounds, start),
        )  # fmt: skip

    def _tool_loop_once(
        self,
        agent: str,
        system: str,
        prompt: str,
        by_name: dict[str, ToolSpec],
        decls: list[ToolDecl],
        submit: SubmitSpec,
        trace: Trace,
        max_rounds: int,
        start: str,
    ) -> Any:
        turns: list[dict[str, Any]] = [{"role": "user", "text": prompt}]
        corrections = 0
        last_problem = "no answer was submitted"
        tool_rounds = 0
        pinned = start

        for _ in range(max_rounds + self.MAX_CORRECTIONS + 3):
            force_submit = tool_rounds >= max_rounds
            req = LLMRequest(
                model=pinned or self.model,
                system=system,
                turns=turns,
                tools=decls,
                tool_choice="any",
                allowed_tools=[submit.name] if force_submit else None,
                temperature=self.temperature,
            )
            resp = self._call_in(agent, req, trace)
            pinned = resp.model or req.model

            if not resp.tool_calls:
                turns = turns + [
                    {"role": "model", "raw": resp.raw or [_text_step(resp.text)]},
                    {"role": "user", "text": f"Reply only by calling a tool. Call {submit.name} when you are done."},
                ]
                tool_rounds += 1
                continue

            results: list[dict[str, Any]] = []
            accepted = None
            used_lookup = False
            for call in resp.tool_calls:
                if call.name == submit.name:
                    try:
                        obj = submit.schema.model_validate(call.args)
                    except ValidationError as e:
                        problems = _short_errors(e)
                        last_problem = "; ".join(problems)
                        results.append(_result(call, {"accepted": False, "problems": problems}))
                        continue
                    problems = submit.validate(obj) if submit.validate else []
                    if problems and corrections < self.MAX_CORRECTIONS:
                        corrections += 1
                        last_problem = "; ".join(problems)
                        trace.emit(agent, "warn", f"Submission sent back for correction: {last_problem}")
                        results.append(
                            _result(
                                call,
                                {
                                    "accepted": False,
                                    "problems": problems,
                                    "instruction": f"Fix these and call {submit.name} again.",
                                },
                            )
                        )
                        continue
                    accepted = obj
                    continue

                tool = by_name.get(call.name)
                if tool is None:
                    results.append(_result(call, {"error": f"Unknown tool '{call.name}'."}))
                    continue
                if force_submit:
                    results.append(
                        _result(call, {"error": f"Lookup budget is used up. Call {submit.name} now."})
                    )
                    continue
                try:
                    args = tool.args.model_validate(call.args)
                except ValidationError as e:
                    results.append(_result(call, {"error": "Invalid arguments: " + "; ".join(_short_errors(e))}))
                    continue
                trace.check_cancelled()
                try:
                    out = tool.fn(args)
                except Exception as e:  # a tool bug must not kill the agent
                    out = {"error": f"The tool failed: {e}"}
                used_lookup = True
                trace.bump("tool_calls")
                line = tool.describe(args) if tool.describe else call.name
                trace.emit(agent, "tool", line, {"tool": call.name, "args": call.args, "summary": _summarise(out)})
                results.append(_result(call, out))

            if accepted is not None:
                return accepted
            if used_lookup or not any(c.name == submit.name for c in resp.tool_calls):
                tool_rounds += 1
            turns = turns + [{"role": "model", "raw": resp.raw}, {"role": "tool", "results": results}]

        raise LLMError(f"{agent}: the model did not submit a valid answer. Last problem: {last_problem}")


def _short(e: Exception) -> str:
    text = str(e)
    return text if len(text) <= 120 else text[:117] + "..."


def _result(call, payload: dict[str, Any]) -> dict[str, Any]:
    return {"call_id": call.id, "name": call.name, "result": payload}


def _text_step(text: str) -> dict[str, Any]:
    return {"type": "model_output", "content": [{"type": "text", "text": text or ""}]}


def _summarise(out: dict[str, Any]) -> str:
    if "error" in out:
        return str(out["error"])[:160]
    if "found" in out:  # a concept lookup
        if not out["found"]:
            return "not in the concept graph"
        week = out.get("first_taught_week")
        return f"found: first taught in Week {week}" if week is not None else "found: only mentioned, no teaching evidence"
    if isinstance(out.get("passages"), list):
        refs = [p.get("ref", "?") if isinstance(p, dict) else str(p) for p in out["passages"][:8]]
        return f"{len(out['passages'])} passage(s): {', '.join(refs)}" if refs else "no passages"
    return json.dumps(out, ensure_ascii=False, default=str)[:160]
