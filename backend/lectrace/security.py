"""Request guards for an API with no login that runs on the teacher's own machine.

Without a login, the threat is a web page the teacher has open in another tab:

* DNS rebinding: a hostile domain re-pointed at 127.0.0.1 makes the browser treat the API as
  same-origin, so the page could read every exam paper. Fixed by accepting only known Host headers.
* Cross-site writes: a plain HTML form, or a fetch with a typeless body, needs no CORS preflight,
  so any site could upload files, approve wordings or start audits that spend the Gemini quota.
  Fixed by refusing state-changing requests whose Origin is not the web app.
* Oversized bodies: the multipart parser spools a whole upload to disk before the route's own
  size check runs. Fixed by capping the body as it streams in.

Every guard is plain ASGI middleware, so streamed responses (recordings, exports) are untouched.
"""

from __future__ import annotations

import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable, Iterable, MutableMapping
from pathlib import Path
from typing import Any

from starlette.exceptions import HTTPException
from starlette.middleware.gzip import GZipMiddleware

log = logging.getLogger("lectrace")

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "::1")
SLOW_REQUEST_S = 3.0
_REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{8,64}")


def _header(scope: Scope, name: bytes) -> str | None:
    for key, value in scope.get("headers") or ():
        if key == name:
            return value.decode("latin-1")
    return None


async def _send_json(send: Send, status: int, detail: str, extra: Iterable[tuple[bytes, bytes]] = ()) -> None:
    import json

    body = json.dumps({"detail": detail}).encode("utf-8")
    await send({
        "type": "http.response.start",
        "status": status,
        "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()), *extra],
    })  # fmt: skip
    await send({"type": "http.response.body", "body": body})


def host_name(host_header: str) -> str:
    """'localhost:8000' -> 'localhost', '[::1]:8000' -> '::1'."""
    h = host_header.strip().lower()
    if h.startswith("["):
        return h[1 : h.find("]")] if "]" in h else h
    return h.rsplit(":", 1)[0] if h.count(":") == 1 else h


def is_loopback(host: str) -> bool:
    h = host.strip().strip("[]").lower()
    return h in LOOPBACK_HOSTS or h.startswith("127.")


# --------------------------------------------------------------------------- request context


class RequestContextMiddleware:
    """Gives every request an id (echoed as X-Request-ID and quoted in server errors), adds
    security headers to every response, and logs requests that fail or run slow."""

    def __init__(self, app: ASGIApp, *, media_path: re.Pattern[str]):
        self.app = app
        self.media_path = media_path

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        incoming = _header(scope, b"x-request-id") or ""
        rid = incoming if _REQUEST_ID.fullmatch(incoming) else uuid.uuid4().hex[:16]
        scope.setdefault("state", {})["request_id"] = rid
        path: str = scope.get("path", "")
        is_api = path.startswith("/api/")
        is_media = bool(self.media_path.fullmatch(path))
        status = 0
        started = time.perf_counter()

        async def send_wrapper(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = list(message.get("headers") or [])
                have = {k.lower() for k, _ in headers}

                def add(name: bytes, value: bytes) -> None:
                    if name not in have:
                        headers.append((name, value))

                add(b"x-request-id", rid.encode())
                add(b"x-content-type-options", b"nosniff")
                add(b"referrer-policy", b"no-referrer")
                add(b"x-frame-options", b"DENY")
                if is_api and not is_media:
                    # Exam papers are confidential until released: keep them out of every cache.
                    add(b"cache-control", b"no-store")
                    add(b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'")
                elif is_media:
                    add(b"cache-control", b"private, max-age=0, must-revalidate")
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            took = time.perf_counter() - started
            # Uploads and exports are slow by nature; anything else this slow is worth a line.
            slow = took >= SLOW_REQUEST_S and scope.get("method") == "GET" and not is_media
            if status >= 500 or slow:
                log.warning("%s %s -> %s in %.2fs [request %s]", scope.get("method"), path, status or "error", took, rid)


# --------------------------------------------------------------------------- host and origin


class HostGuardMiddleware:
    """Answers only to the host names it was told about, which defeats DNS rebinding."""

    def __init__(self, app: ASGIApp, *, allowed_hosts: Iterable[str]):
        self.app = app
        hosts = {host_name(h) for h in allowed_hosts if h.strip()}
        self.any_host = "*" in hosts
        self.allowed = frozenset(hosts)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket") and not self.any_host:
            raw = _header(scope, b"host")
            # HTTP/1.0 clients may omit Host. A browser never does, so a missing one is no rebinding risk.
            if raw is not None and host_name(raw) not in self.allowed:
                log.warning("Refused a request for host %r. Add it to LECTRACE_ALLOWED_HOSTS if it is yours.", raw[:100])
                if scope["type"] == "http":
                    await _send_json(send, 400, "This server does not answer to that host name.")
                return
        await self.app(scope, receive, send)


class OriginGuardMiddleware:
    """Refuses state-changing requests sent by any page other than the Lectrace web app.

    Browsers attach Origin to every cross-site POST, PUT, PATCH and DELETE, including plain
    form posts that skip the CORS preflight. Requests with no Origin come from scripts and
    tools on this machine (curl, the test suite, the evaluation harness) and are allowed,
    unless the browser's own Sec-Fetch-Site marks them as cross-site."""

    def __init__(self, app: ASGIApp, *, allowed_origins: Iterable[str]):
        self.app = app
        origins = {o.strip().rstrip("/").lower() for o in allowed_origins if o.strip()}
        self.any_origin = "*" in origins
        self.allowed = frozenset(origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("method") in UNSAFE_METHODS and not self.any_origin:
            origin = _header(scope, b"origin")
            if origin is not None:
                if origin.strip().rstrip("/").lower() not in self.allowed:
                    log.warning("Refused a %s from origin %r.", scope.get("method"), origin[:100])
                    await _send_json(send, 403, "Requests that change data are accepted only from the Lectrace web app.")
                    return
            elif (_header(scope, b"sec-fetch-site") or "").lower() == "cross-site":
                await _send_json(send, 403, "Requests that change data are accepted only from the Lectrace web app.")
                return
        await self.app(scope, receive, send)


# --------------------------------------------------------------------------- body size


class BodyLimitMiddleware:
    """Caps a request body before anything buffers it. Multipart uploads may be as large as a
    recording plus its transcript; every other body is small JSON or a form."""

    def __init__(self, app: ASGIApp, *, multipart_limit: int, other_limit: int):
        self.app = app
        self.multipart_limit = multipart_limit
        self.other_limit = other_limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") not in UNSAFE_METHODS:
            await self.app(scope, receive, send)
            return
        ctype = (_header(scope, b"content-type") or "").lower()
        limit = self.multipart_limit if ctype.startswith("multipart/form-data") else self.other_limit
        mb = max(1, limit // (1024 * 1024))
        message = f"The request is larger than the {mb} MB limit."
        declared = _header(scope, b"content-length")
        if declared is not None:
            try:
                too_big = int(declared) > limit
            except ValueError:
                await _send_json(send, 400, "Invalid Content-Length header.")
                return
            if too_big:
                await _send_json(send, 413, message, [(b"connection", b"close")])
                return

        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            msg = await receive()
            if msg["type"] == "http.request":
                received += len(msg.get("body", b""))
                if received > limit:
                    # FastAPI re-raises HTTPException from body parsing, so this becomes a 413.
                    raise HTTPException(413, message)
            return msg

        await self.app(scope, limited_receive, send)


# --------------------------------------------------------------------------- compression


class JSONGzipMiddleware:
    """Compresses API responses, which can run to megabytes for a paper with many audits.
    Recordings are skipped: they are already compressed and are served in byte ranges."""

    def __init__(self, app: ASGIApp, *, media_path: re.Pattern[str], minimum_size: int = 1024):
        self.app = app
        self.gzip = GZipMiddleware(app, minimum_size=minimum_size, compresslevel=5)
        self.media_path = media_path

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and not self.media_path.fullmatch(scope.get("path", "")):
            await self.gzip(scope, receive, send)
        else:
            await self.app(scope, receive, send)


# --------------------------------------------------------------------------- stored files


def inside(path: str | Path, root: Path) -> bool:
    """True when `path` resolves to a location under `root`. Stored paths are generated by the
    server, so a path outside the data folder means the database was altered: never serve it."""
    try:
        Path(path).resolve().relative_to(root.resolve())
        return True
    except (ValueError, OSError):
        return False
