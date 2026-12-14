"""Optional Langfuse tracing. Off unless LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are set.

Every model call is also recorded locally as run events, so the app's own
trace view never depends on this. Any failure here is swallowed: tracing must
not be able to break an audit.
"""

from __future__ import annotations

import logging
import os
from typing import Any

from .config import Settings

log = logging.getLogger("lectrace.tracing")


class LangfuseTracer:
    def __init__(self, settings: Settings):
        os.environ.setdefault("LANGFUSE_PUBLIC_KEY", settings.langfuse_public_key)
        os.environ.setdefault("LANGFUSE_SECRET_KEY", settings.langfuse_secret_key)
        if settings.langfuse_host:
            os.environ.setdefault("LANGFUSE_HOST", settings.langfuse_host)
            os.environ.setdefault("LANGFUSE_BASE_URL", settings.langfuse_host)
        from langfuse import get_client

        self._client = get_client()
        self._broken = False

    def generation(self, *, agent: str, req: Any, resp: Any, seconds: float, question_id: int | None) -> None:
        if self._broken:
            return
        try:
            last_user = next((t.get("text", "") for t in reversed(req.turns) if t.get("role") == "user"), "")
            output: Any = resp.text or [{"tool": c.name, "args": c.args} for c in resp.tool_calls]
            with self._client.start_as_current_observation(
                as_type="generation",
                name=f"lectrace.{agent}",
                model=req.model,
                input={"system": req.system[:2000], "prompt": last_user[:8000], "turns": len(req.turns)},
                metadata={"agent": agent, "question_id": question_id, "seconds": round(seconds, 2)},
            ) as gen:
                gen.update(
                    output=output,
                    usage_details={"input": resp.input_tokens, "output": resp.output_tokens},
                )
        except Exception as e:  # pragma: no cover - depends on the installed SDK
            self._broken = True
            log.warning("Langfuse tracing disabled after an error: %s", e)

    def flush(self) -> None:
        try:
            self._client.flush()
        except Exception:  # pragma: no cover
            pass


def make_tracer(settings: Settings) -> LangfuseTracer | None:
    if not settings.langfuse_configured:
        return None
    try:
        return LangfuseTracer(settings)
    except Exception as e:
        log.warning("Langfuse keys are set but tracing could not start: %s", e)
        return None
