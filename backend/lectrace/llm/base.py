"""Provider-neutral request and response types.

Agents never talk to a vendor SDK. They build an LLMRequest; a backend turns it
into one API call. That keeps the Gemini specifics in a single file and lets
the test suite drive every agent with a scripted backend.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any, Protocol

from pydantic import BaseModel


class LLMError(Exception):
    """The model call failed in a way a retry will not fix."""


class LLMUnavailable(LLMError):
    """No model is configured (missing API key)."""


class LLMTransient(LLMError):
    """A temporary failure: overload, timeout, dropped connection."""


class LLMRateLimited(LLMTransient):
    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class LLMRetriesExhausted(LLMError):
    """A temporary failure outlasted every retry on this model. Another model may still answer."""


class LLMModelUnavailable(LLMError):
    """This model cannot serve requests for a while (daily quota spent, or model not found).

    Retrying the same model will not help; another model may.
    """

    def __init__(self, message: str, cooldown_s: float):
        super().__init__(message)
        self.cooldown_s = cooldown_s


@dataclass
class ToolDecl:
    name: str
    description: str
    parameters: dict[str, Any]


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict[str, Any]


@dataclass
class LLMRequest:
    """One model call.

    turns is a list of dicts in one of three shapes:
      {"role": "user",  "text": str}         may also carry "images" and "media" (see below)
      {"role": "model", "raw": [...]}        provider steps, echoed back untouched
      {"role": "tool",  "results": [{"call_id", "name", "result": dict}]}

    A user turn's "media" is a list of recordings uploaded beforehand:
      {"kind": "video" | "audio", "mime_type", "uri", "digest", "tokens",
       "start_s", "end_s"}   start_s / end_s clip a video to that window (optional)
    """

    model: str
    system: str
    turns: list[dict[str, Any]]
    tools: list[ToolDecl] = field(default_factory=list)
    tool_choice: str = "auto"  # auto | any | none
    allowed_tools: list[str] | None = None
    json_schema: dict[str, Any] | None = None
    temperature: float | None = None
    # Gemini's reasoning depth: minimal | low | medium | high. None leaves the model default.
    thinking: str | None = None

    def fingerprint(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "system": self.system,
            # An uploaded recording's address changes with every upload; its content does not.
            "turns": [_stable_turn(t) for t in self.turns],
            "tools": [[t.name, t.description, t.parameters] for t in self.tools],
            "tool_choice": self.tool_choice,
            "allowed_tools": self.allowed_tools,
            "json_schema": self.json_schema,
            "temperature": self.temperature,
            "thinking": self.thinking,
        }


def _stable_turn(turn: dict[str, Any]) -> dict[str, Any]:
    if not turn.get("media"):
        return turn
    return {**turn, "media": [{k: v for k, v in m.items() if k != "uri"} for m in turn["media"]]}


@dataclass
class LLMResponse:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    raw: list[dict[str, Any]] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    cached: bool = False
    model: str = ""  # the model that actually answered (fallbacks can differ from the one asked for)

    def to_json(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "tool_calls": [{"id": c.id, "name": c.name, "args": c.args} for c in self.tool_calls],
            "raw": self.raw,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
        }

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> "LLMResponse":
        return cls(
            text=d.get("text", ""),
            tool_calls=[ToolCall(c["id"], c["name"], c.get("args") or {}) for c in d.get("tool_calls", [])],
            raw=d.get("raw", []),
            input_tokens=int(d.get("input_tokens", 0)),
            output_tokens=int(d.get("output_tokens", 0)),
        )


class LLMBackend(Protocol):
    name: str
    model: str

    def complete(self, req: LLMRequest) -> LLMResponse: ...


# --------------------------------------------------------------------------- schema shaping

_DROP_KEYS = {"title", "default", "examples", "minLength", "maxLength", "pattern", "uniqueItems", "format"}


def llm_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Pydantic JSON Schema reduced to what model APIs accept reliably.

    References are inlined, and keywords the API ignores or rejects are removed.
    Constraints dropped here are still enforced when the reply is validated
    against the Pydantic model itself.
    """
    schema = copy.deepcopy(model.model_json_schema())
    defs = schema.pop("$defs", {})

    def walk(node: Any, depth: int = 0) -> Any:
        if depth > 24:
            raise ValueError(f"Schema for {model.__name__} is recursive or too deep")
        if isinstance(node, list):
            return [walk(x, depth + 1) for x in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            name = node["$ref"].rsplit("/", 1)[-1]
            merged = {**copy.deepcopy(defs[name]), **{k: v for k, v in node.items() if k != "$ref"}}
            return walk(merged, depth + 1)
        if "allOf" in node and len(node["allOf"]) == 1:
            merged = {**node["allOf"][0], **{k: v for k, v in node.items() if k != "allOf"}}
            return walk(merged, depth + 1)
        out: dict[str, Any] = {}
        for k, v in node.items():
            if k in _DROP_KEYS:
                continue
            if k == "properties" and isinstance(v, dict):
                out[k] = {pk: walk(pv, depth + 1) for pk, pv in v.items()}
            else:
                out[k] = walk(v, depth + 1)
        if out.get("type") == "object":
            out.setdefault("properties", {})
            out.pop("additionalProperties", None)
        return out

    return walk(schema)
