"""Live check of the model connection: `python -m lectrace.check`.

Makes two small real calls with the configured key: one structured reply and
one tool-calling round trip. Run it once after putting GEMINI_API_KEY in .env.
It sends only the fixed test sentences below, never course material.
"""

from __future__ import annotations

import sys
import time

from pydantic import BaseModel, Field

from .config import get_settings
from .db import Database
from .llm import LLMClient, LLMError, SubmitSpec, ToolSpec, Trace


class _Reply(BaseModel):
    level: str = Field(description="One of: Remember, Understand, Apply, Analyze, Evaluate, Create")
    reason: str


class _LookupArgs(BaseModel):
    topic: str


class _Final(BaseModel):
    week: int
    quote: str


def main() -> int:
    settings = get_settings()
    if not settings.llm_configured:
        print("GEMINI_API_KEY is not set. Copy backend/.env.example to backend/.env and add your key.")
        return 2
    from .llm.gemini import GeminiBackend

    print(f"Model: {settings.gemini_model}")
    try:
        backend = GeminiBackend(settings.gemini_api_key, settings.gemini_model, settings.llm_timeout_s)
    except Exception as e:
        print(f"Could not create the Gemini client: {e}")
        return 1
    client = LLMClient(backend, Database(":memory:"), rpm=settings.llm_rpm, max_retries=1, cache_enabled=False)
    trace = Trace(sink=lambda ev: print(f"   · {ev['kind']}: {ev['message']}"))

    try:
        t0 = time.monotonic()
        r = client.structured(
            agent="check",
            system="You classify exam questions on Bloom's taxonomy.",
            prompt="Question: Trace insertion sort on the array [3, 1, 2].",
            schema=_Reply,
            trace=trace,
        )
        print(f"1/2 structured reply ok in {time.monotonic() - t0:.1f}s: {r.level} ({r.reason[:80]})")

        t0 = time.monotonic()
        tool = ToolSpec(
            name="lookup",
            description="Look up when a topic was taught.",
            args=_LookupArgs,
            fn=lambda a: {"topic": a.topic, "week": 6, "passage": "As the temperature gets close to zero, sampling almost always picks the most probable token."},
            describe=lambda a: f"looked up {a.topic}",
        )
        f = client.tool_loop(
            agent="check",
            system="Use the lookup tool to find when the topic was taught, then call submit with the week and a quote from the passage.",
            prompt="Topic: temperature in sampling",
            tools=[tool],
            submit=SubmitSpec("submit", "Hand in the week and a quote.", _Final),
            trace=trace,
            max_rounds=3,
        )
        print(f"2/2 tool round trip ok in {time.monotonic() - t0:.1f}s: week {f.week}, quote “{f.quote[:60]}”")
    except LLMError as e:
        print(f"\nFAILED: {e}")
        return 1
    used = trace.stats
    print(f"\nAll good. {int(used['llm_calls'])} calls, {int(used['input_tokens'])} input and {int(used['output_tokens'])} output tokens.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
