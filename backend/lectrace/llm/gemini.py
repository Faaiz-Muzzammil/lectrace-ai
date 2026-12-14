"""Gemini backend on the Interactions API (google-genai >= 2.3).

Calls are stateless (store=False): nothing about a course or an exam paper is
kept server-side between calls, and the conversation history is resent each
turn. Model steps (including thought signatures) are echoed back exactly as
received, which the API requires for multi-step function calling.

Lecture recordings are the one exception to statelessness: a recording is too
large to resend, so it goes up once through the Files API, is read in clipped
windows with generate_content (which can clip a video to a time range), and is
deleted as soon as it has been read.
"""

from __future__ import annotations

import base64
import json
import re
import time
from dataclasses import replace
from typing import Any

from .base import (
    LLMError,
    LLMModelUnavailable,
    LLMRateLimited,
    LLMRequest,
    LLMResponse,
    LLMTransient,
    LLMUnavailable,
    ToolCall,
)

_DAILY = re.compile(r"per ?day|perday|daily", re.I)
_RETRY_HINT = re.compile(r"retry(?:\s+in|Delay['\"]?:\s*['\"]?)\s*([0-9.]+)\s*s", re.I)
MEDIA_READY_TIMEOUT_S = 20 * 60  # Google processes a long video for a while before it can be read
MEDIA_CALL_TIMEOUT_S = 600


class GeminiBackend:
    name = "gemini"

    def __init__(self, api_key: str, model: str, timeout_s: int = 120, httpx_client: Any = None):
        if not api_key:
            raise LLMUnavailable(
                "No Gemini API key is configured. Add GEMINI_API_KEY to backend/.env and restart the server."
            )
        from google import genai
        from google.genai import types as genai_types

        self.model = model
        self._timeout = float(timeout_s)
        self._no_thinking: set[str] = set()  # models that refused a thinking level
        # One attempt per call: LLMClient owns retries, so every wait is visible in the
        # run log and a cancel takes effect between attempts instead of after them.
        no_retry = genai_types.HttpRetryOptions(attempts=1)
        if httpx_client is not None:  # tests inject a mock transport here
            options = genai_types.HttpOptions(httpx_client=httpx_client, retry_options=no_retry)
        else:
            options = genai_types.HttpOptions(retry_options=no_retry)
        self._client = genai.Client(api_key=api_key, http_options=options)

    # ---- request building

    @staticmethod
    def build_body(req: LLMRequest) -> dict[str, Any]:
        steps: list[dict[str, Any]] = []
        for turn in req.turns:
            role = turn["role"]
            if role == "user":
                content: list[dict[str, Any]] = [
                    {"type": "image", "mime_type": im["mime_type"], "data": im["data"]} for im in turn.get("images", [])
                ]
                content.append({"type": "text", "text": turn["text"]})
                steps.append({"type": "user_input", "content": content})
            elif role == "model":
                steps.extend(turn["raw"])
            elif role == "tool":
                for r in turn["results"]:
                    steps.append(
                        {
                            "type": "function_result",
                            "call_id": r["call_id"],
                            "name": r["name"],
                            "result": [
                                {"type": "text", "text": json.dumps(r["result"], ensure_ascii=False, default=str)}
                            ],
                        }
                    )
            else:  # pragma: no cover - programming error
                raise LLMError(f"Unknown turn role: {role}")

        body: dict[str, Any] = {"model": req.model, "input": steps, "store": False}
        if req.system:
            body["system_instruction"] = req.system

        gen: dict[str, Any] = {}
        if req.temperature is not None:
            gen["temperature"] = req.temperature
        if req.thinking:
            gen["thinking_level"] = req.thinking
        if req.tools:
            body["tools"] = [
                {"type": "function", "name": t.name, "description": t.description, "parameters": t.parameters}
                for t in req.tools
            ]
            if req.allowed_tools:
                gen["tool_choice"] = {
                    "allowed_tools": {
                        "mode": "any" if req.tool_choice == "any" else req.tool_choice,
                        "tools": list(req.allowed_tools),
                    }
                }
            elif req.tool_choice != "auto":
                gen["tool_choice"] = req.tool_choice
        if gen:
            body["generation_config"] = gen
        if req.json_schema is not None:
            body["response_format"] = {
                "type": "text",
                "mime_type": "application/json",
                "schema": req.json_schema,
            }
        return body

    # ---- response reading

    @staticmethod
    def read_interaction(interaction: Any) -> LLMResponse:
        status = str(getattr(interaction, "status", "") or "")
        if status in {"failed", "cancelled", "budget_exceeded"}:
            errs = getattr(interaction, "errors", None) or []
            detail = "; ".join(str(getattr(e, "message", e)) for e in errs) or status
            raise LLMError(f"The model call ended with status '{status}': {detail}")

        raw: list[dict[str, Any]] = []
        calls: list[ToolCall] = []
        texts: list[str] = []
        for step in getattr(interaction, "steps", None) or []:
            stype = getattr(step, "type", None)
            if stype in {"user_input", "function_result"}:
                continue
            raw.append(step.model_dump(mode="json", exclude_none=True, by_alias=True))
            if stype == "function_call":
                calls.append(ToolCall(id=step.id, name=step.name, args=dict(step.arguments or {})))
            elif stype == "model_output":
                for part in getattr(step, "content", None) or []:
                    if getattr(part, "type", None) == "text" and getattr(part, "text", None):
                        texts.append(part.text)

        text = getattr(interaction, "output_text", None) or "".join(texts)
        usage = getattr(interaction, "usage", None)
        if status == "incomplete" and not calls and not text:
            raise LLMTransient("The model stopped before producing any output (incomplete).")
        return LLMResponse(
            text=text or "",
            tool_calls=calls,
            raw=raw,
            input_tokens=int(getattr(usage, "total_input_tokens", 0) or 0),
            output_tokens=int(getattr(usage, "total_output_tokens", 0) or 0)
            + int(getattr(usage, "total_thought_tokens", 0) or 0),
        )

    # ---- the call

    def complete(self, req: LLMRequest) -> LLMResponse:
        if req.thinking and req.model in self._no_thinking:
            req = replace(req, thinking=None)
        if any(t.get("media") for t in req.turns):
            return self._complete_media(req)
        try:
            interaction = self._client.interactions.create(timeout=self._timeout, **self.build_body(req))
        except LLMError:
            raise
        except Exception as e:
            err = map_error(e, req.model)
            # A model that does not take a thinking level is asked again without one, and remembered.
            if req.thinking and "thinking" in str(err).lower() and not isinstance(err, LLMTransient):
                self._no_thinking.add(req.model)
                return self.complete(replace(req, thinking=None))
            raise err from e
        return self.read_interaction(interaction)


    # ---- recordings

    def upload_media(self, path: str, mime_type: str) -> dict[str, Any]:
        try:
            f = self._client.files.upload(file=path, config={"mime_type": mime_type, "display_name": "lecture recording"})
            waited = 0.0
            while str(getattr(f.state, "value", f.state) or "") in {"PROCESSING", "STATE_UNSPECIFIED", "None", ""}:
                if waited >= MEDIA_READY_TIMEOUT_S:
                    self.delete_media({"name": f.name})
                    raise LLMError("Google did not finish preparing the recording within 20 minutes. Try again later.")
                time.sleep(3.0)
                waited += 3.0
                f = self._client.files.get(name=f.name)
        except LLMError:
            raise
        except Exception as e:
            raise map_error(e, self.model) from e
        if str(getattr(f.state, "value", f.state)) == "FAILED":
            self.delete_media({"name": f.name})
            detail = getattr(getattr(f, "error", None), "message", "") or "no reason given"
            raise LLMError(f"Google could not process this recording ({detail}). Check that it plays, or convert it to MP4.")
        return {"uri": f.uri, "name": f.name, "duration_s": _duration(getattr(f, "video_metadata", None))}

    def delete_media(self, handle: dict[str, Any]) -> None:
        if handle.get("name"):
            self._client.files.delete(name=handle["name"])

    @staticmethod
    def build_media_call(req: LLMRequest) -> tuple[list[Any], Any]:
        """(contents, config) for generate_content, from a request that carries recordings."""
        from google.genai import types as T

        contents: list[Any] = []
        for turn in req.turns:
            if turn["role"] == "user":
                parts: list[Any] = []
                for m in turn.get("media", []):
                    clip = None
                    if m.get("kind") == "video" and m.get("start_s") is not None:
                        clip = T.VideoMetadata(start_offset=f"{int(m['start_s'])}s", end_offset=f"{int(m['end_s'])}s")
                    parts.append(T.Part(file_data=T.FileData(file_uri=m["uri"], mime_type=m["mime_type"]), video_metadata=clip))
                for im in turn.get("images", []):
                    parts.append(T.Part.from_bytes(data=base64.b64decode(im["data"]), mime_type=im["mime_type"]))
                parts.append(T.Part(text=turn["text"]))
                contents.append(T.Content(role="user", parts=parts))
            elif turn["role"] == "model":
                text = "".join(
                    c.get("text", "") for st in turn["raw"] for c in st.get("content", []) or [] if c.get("type") == "text"
                )
                contents.append(T.Content(role="model", parts=[T.Part(text=text or "{}")]))
            else:  # pragma: no cover - recordings are read with single structured calls
                raise LLMError("Tool calls are not supported in a recording request.")
        config = T.GenerateContentConfig(
            system_instruction=req.system or None,
            temperature=req.temperature,
            # Low resolution is about a third of the tokens per frame, and still reads a slide or a board.
            media_resolution=T.MediaResolution.MEDIA_RESOLUTION_LOW,
            thinking_config=T.ThinkingConfig(thinking_level=req.thinking) if req.thinking else None,
            response_mime_type="application/json" if req.json_schema is not None else None,
            response_json_schema=req.json_schema,
            http_options=T.HttpOptions(timeout=MEDIA_CALL_TIMEOUT_S * 1000),
        )
        return contents, config

    def _complete_media(self, req: LLMRequest) -> LLMResponse:
        contents, config = self.build_media_call(req)
        try:
            resp = self._client.models.generate_content(model=req.model, contents=contents, config=config)
        except Exception as e:
            err = map_error(e, req.model)
            if req.thinking and "thinking" in str(err).lower() and not isinstance(err, LLMTransient):
                self._no_thinking.add(req.model)
                return self._complete_media(replace(req, thinking=None))
            raise err from e
        text = ""
        try:
            text = resp.text or ""
        except Exception:
            text = ""
        cand = (getattr(resp, "candidates", None) or [None])[0]
        finish = str(getattr(getattr(cand, "finish_reason", None), "value", "") or "")
        if not text:
            blocked = getattr(getattr(resp, "prompt_feedback", None), "block_reason", None)
            if blocked:
                raise LLMError(f"Gemini refused to read this recording ({blocked}).")
            raise LLMTransient(f"The model returned nothing for this recording ({finish or 'no reason given'}).")
        usage = getattr(resp, "usage_metadata", None)
        return LLMResponse(
            text=text,
            raw=[{"type": "model_output", "content": [{"type": "text", "text": text}]}],
            input_tokens=int(getattr(usage, "prompt_token_count", 0) or 0),
            output_tokens=int(getattr(usage, "candidates_token_count", 0) or 0)
            + int(getattr(usage, "thoughts_token_count", 0) or 0),
        )


def _duration(meta: Any) -> float | None:
    """Seconds, from the Files API's video metadata ({"videoDuration": "3127.4s"} or similar)."""
    if not meta:
        return None
    if isinstance(meta, dict):
        raw = meta.get("videoDuration") or meta.get("video_duration")
    else:
        raw = getattr(meta, "video_duration", None)
    if raw is None:
        return None
    if hasattr(raw, "total_seconds"):
        return float(raw.total_seconds())
    m = re.match(r"^\s*([0-9.]+)\s*s?\s*$", str(raw))
    return float(m.group(1)) if m else None


def _error_message(e: Exception) -> str:
    """Pull the human-readable message out of an SDK error without dumping the whole body."""
    body = getattr(e, "body", None)
    seen = [body]
    while seen:
        node = seen.pop()
        if isinstance(node, list):
            seen.extend(node)
        elif isinstance(node, dict):
            if isinstance(node.get("message"), str) and node["message"].strip():
                return node["message"].strip()
            seen.extend(node.values())
    return (str(getattr(e, "message", "") or "") or str(e)).strip()[:400]


def map_error(e: Exception, model: str) -> LLMError:
    """Translate SDK and network errors into the three kinds the client understands.

    The Interactions client raises its own status errors (with `status_code`),
    while older surfaces use `code`; both are read here.
    """
    raw = str(e)
    msg = _error_message(e)
    kind = type(e).__name__
    code = getattr(e, "status_code", None) or getattr(e, "code", None)
    try:
        code = int(code) if code is not None else 0
    except (TypeError, ValueError):
        code = 0

    if code == 429 or "RESOURCE_EXHAUSTED" in raw:
        if _DAILY.search(raw):
            return LLMModelUnavailable(
                f"The daily request quota for {model} on this API key is used up. It resets at midnight Pacific "
                f"time. Add billing in Google AI Studio for higher limits, or wait. ({msg})",
                cooldown_s=3600,
            )
        m = _RETRY_HINT.search(raw)
        return LLMRateLimited(f"Gemini rate limit reached: {msg}", retry_after=float(m.group(1)) if m else None)
    if "API_KEY_INVALID" in raw or "API key not valid" in raw or code in {401, 403}:
        return LLMError(
            "Gemini rejected the API key. Check GEMINI_API_KEY in backend/.env, then restart the server. "
            f"({msg})"
        )
    if code == 404:
        return LLMModelUnavailable(
            f"Gemini model '{model}' was not found. Set GEMINI_MODEL in backend/.env to a model your key "
            f"can use. ({msg})",
            cooldown_s=24 * 3600,
        )
    if code in {408, 409, 500, 502, 503, 504} or 500 <= code < 600:
        return LLMTransient(f"Gemini is temporarily unavailable ({code}): {msg}")
    if code:
        return LLMError(f"Gemini rejected the request ({code}): {msg}")
    if any(s in kind.lower() for s in ("timeout", "connect", "network", "protocol", "readerror", "interrupted")):
        return LLMTransient(f"Network problem talking to Gemini ({kind}): {msg}")
    return LLMError(f"Unexpected error calling Gemini ({kind}): {msg}")
