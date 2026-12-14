"""A scripted stand-in for the model, for tests only.

It is not a mock that returns canned audit results. It plays each agent's role
against whatever passages the real pipeline shows it: it issues real tool
calls, quotes real passage text, and submits through the same schemas. So the
tests exercise retrieval, the tool loop, citation checking, the Verifier's
second look, the judge and the fix/re-audit loop exactly as production does.
"""

from __future__ import annotations

import json
import re
import threading
from typing import Any

from lectrace.llm.base import LLMRequest, LLMResponse, ToolCall

PASSAGE = re.compile(r"\[([A-Za-z0-9.\-]+)\] ([^\n]*)\n(.*?)(?=\n\n\[[A-Za-z0-9.\-]+\] |\n\n[A-Z][A-Za-z ]+\n|\Z)", re.S)

# question cue -> what the question needs. Each need: (concept, role, phrase that teaches it or None)
NEEDS: list[tuple[str, list[tuple[str, str, str | None]]]] = [
    ("four components", [("The four components of an ITS", "core", "Student model: a running estimate"),
                         ("How the tutoring model teaches", "core", "Hint sequences: an escalating ladder")]),
    ("gpt tutor", [("Two trials, two opposite results", "core", "GPT Base, an unrestricted chatbot"),
                   ("Tutor, not answer machine", "core", "AI gives hints before answers")]),
    ("early warning", [("Baker and Yacef's five categories of EDM", "core", "Prediction: estimate an unknown variable"),
                       ("Four types of analytics", "core", "Predictive: what will happen?")]),
    ("pooled standard deviation", [("VanLehn's meta-analysis", "core", "VanLehn (2011) reviewed 28 evaluation studies"),
                                   ("Cohen's d with a pooled standard deviation", "prerequisite", None)]),
    ("small gap", [("VanLehn's meta-analysis", "core", "Step-based tutoring systems nearly match human tutors")]),
    ("jill watson", [("Virtual learning assistants", "core", "Jill Watson answered 78.7% of questions")]),
    ("item response theory", [("Item response theory", "core", None)]),
    ("personalization loop", [("The personalization loop", "core", "Adapt: change the explanation, pace or difficulty"),
                              ("Personalized assessment and practice", "core", "Create more questions based on a student's mistakes")]),
]  # fmt: skip

ANSWERS: dict[str, tuple[str, list[tuple[str, str]], list[str]]] = {
    "four components": ("fully", [
        ("The student model estimates which skill the learner has not yet mastered.", "Student model: a running estimate"),
        ("The tutoring model then chooses the next hint from an escalating ladder of hints.", "Hint sequences: an escalating ladder"),
    ], []),
    "gpt tutor": ("fully", [
        ("Unrestricted GPT raised practice scores by 48%, but later exam scores fell by 17%.", "GPT Base, an unrestricted chatbot"),
        ("A tutor design gives hints before answers, so students still do the thinking.", "AI gives hints before answers"),
    ], []),
    "early warning": ("fully", [
        ("Estimating dropout risk from logins and submissions is prediction.", "Prediction: estimate an unknown variable"),
        ("A flag that says what will happen is predictive analytics.", "Predictive: what will happen?"),
    ], []),
    "pooled standard deviation": ("partially", [
        ("Step-based tutoring systems reach 0.76 against 0.79 for human tutors.", "Step-based tutoring systems nearly match human tutors"),
    ], ["how to compute Cohen's d with a pooled standard deviation"]),
    "small gap": ("fully", [
        ("VanLehn reviewed 28 evaluation studies from 1975 to 2010.", "VanLehn (2011) reviewed 28 evaluation studies"),
        ("Step-based systems reach 0.76 against 0.79 for human tutors, so they nearly match them.", "Step-based tutoring systems nearly match human tutors"),
    ], []),
    "jill watson": ("no", [], ["how a virtual learning assistant is grounded and kept from giving answers away"]),
    "item response theory": ("no", [], ["item response theory (IRT)"]),
    "personalization loop": ("fully", [
        ("The loop adapts the explanation, pace or difficulty to what the student knows.", "Adapt: change the explanation, pace or difficulty"),
        ("New questions are generated from the student's own mistakes.", "Create more questions based on a student's mistakes"),
    ], []),
}  # fmt: skip

BLOOM = {
    "four components": "Analyze",
    "gpt tutor": "Evaluate",
    "early warning": "Analyze",
    "pooled standard deviation": "Analyze",
    "small gap": "Analyze",
    "jill watson": "Create",
    "item response theory": "Evaluate",
    "personalization loop": "Create",
}

# cue -> (rewrite, the phrase it cites, what the Fix agent searches for)
FIXES = {
    "pooled standard deviation": (
        "Using VanLehn's (2011) meta-analysis on the slides, compare the effect sizes of answer-based systems, step-based "
        "tutoring systems and human tutoring, and analyse what the small gap between step-based and human tutoring "
        "suggests about intelligent tutoring systems.",
        "Step-based tutoring systems nearly match human tutors",
        "VanLehn meta-analysis effect sizes step-based tutoring human tutoring",
    ),
}
BAD_FIX = "Using Cohen's d with a pooled standard deviation, calculate the effect size of step-based tutoring, showing all steps."


def _ascii(s: str) -> str:
    for a, b in {"−": "-", "²": "^2", "…": "...", "₂": "2"}.items():
        s = s.replace(a, b)
    return s


class SimModel:
    """Implements LLMBackend. `mistakes` lets a test make it misbehave on purpose."""

    name = "sim"
    model = "sim-1"

    def __init__(self, mistakes: set[str] | None = None):
        self.mistakes = mistakes or set()
        self.calls: list[tuple[str, LLMRequest]] = []
        # Recordings handed to upload_media, and the uploads deleted afterwards.
        self.uploads: list[tuple[str, str]] = []
        self.deleted: list[str] = []
        self.video_seconds = 1500.0  # length the Files API reports for an uploaded video
        self._lock = threading.Lock()
        self._n = 0

    # ---- plumbing

    def _id(self) -> str:
        with self._lock:
            self._n += 1
            return f"call_{self._n}"

    def _call(self, name: str, args: dict[str, Any]) -> LLMResponse:
        cid = self._id()
        return LLMResponse(
            tool_calls=[ToolCall(cid, name, args)],
            raw=[{"type": "function_call", "id": cid, "name": name, "arguments": args}],
            input_tokens=100,
            output_tokens=20,
        )

    def _json(self, obj: Any) -> LLMResponse:
        text = json.dumps(obj, ensure_ascii=False)
        return LLMResponse(text=text, raw=[{"type": "model_output", "content": [{"type": "text", "text": text}]}], input_tokens=100, output_tokens=40)

    @staticmethod
    def _agent(system: str) -> str:
        for key, name in [
            ("Coverage agent", "coverage"), ("Answer agent", "answer"), ("Verifier agent", "verifier"),
            ("Bloom and OBE agent", "bloom"), ("Fix agent", "fix"), ("consolidating concepts", "consolidate"),
            ("Concept agent", "concept"), ("extract the questions", "parser"),
            ("You review an exam paper", "baseline"),
            ("You read pictures taken from university lecture material", "vision"),
            ("You transcribe recordings of university lectures", "media"),
            ("You read what is shown in recordings of university lectures", "media"),
        ]:  # fmt: skip
            if key in system:
                return name
        return "unknown"

    @staticmethod
    def _first(req: LLMRequest) -> str:
        return next(t["text"] for t in req.turns if t["role"] == "user")

    @staticmethod
    def _passages(req: LLMRequest) -> dict[str, str]:
        """Every passage visible in the conversation so far: {ref: text}."""
        out: dict[str, str] = {}
        for t in req.turns:
            if t["role"] == "user":
                for m in PASSAGE.finditer(t["text"]):
                    out.setdefault(m.group(1), m.group(3).strip())
            elif t["role"] == "tool":
                for r in t["results"]:
                    for p in (r["result"] or {}).get("passages", []) or []:
                        if isinstance(p, dict):  # concept lookups list bare references
                            out.setdefault(p["ref"], p["text"])
        return out

    @staticmethod
    def _question(prompt: str) -> str:
        m = re.search(r"<question[^>]*>\n(.*?)\n</question>", prompt, re.S)
        return m.group(1) if m else prompt

    @staticmethod
    def _cue(question: str) -> str | None:
        low = question.lower()
        return next((cue for cue, _ in NEEDS if cue in low), None)

    @staticmethod
    def _find(passages: dict[str, str], phrase: str) -> tuple[str, str] | None:
        for needle in (phrase, _ascii(phrase)):
            for ref, text in passages.items():
                i = text.find(needle)
                if i != -1:
                    end = text.find("\n", i)
                    line = text[i : end if end != -1 else len(text)]
                    return ref, " ".join(line.split()[:22])
        return None

    def _rounds(self, req: LLMRequest) -> int:
        return sum(1 for t in req.turns if t["role"] == "tool")

    # ---- dispatch

    def complete(self, req: LLMRequest) -> LLMResponse:
        agent = self._agent(req.system)
        with self._lock:
            self.calls.append((agent, req))
        return getattr(self, f"_{agent}")(req)

    # ---- agents

    def _coverage(self, req: LLMRequest) -> LLMResponse:
        question = self._question(self._first(req))
        cue = self._cue(question)
        needs = dict(NEEDS).get(cue, []) if cue else []
        # Look the core concept up in the graph first (as the real model often does), then search in the
        # lecture's likely wording, one concept per round, then read around the first hit.
        looked = any(t["role"] == "model" and any(st.get("name") == "lookup_concept" for st in t["raw"]) for t in req.turns)
        if needs and not looked and not req.allowed_tools and "lookup_concept" in {t.name for t in req.tools}:
            return self._call("lookup_concept", {"name": needs[0][0]})
        n = self._rounds(req) - (1 if looked else 0)
        if n < len(needs) and not req.allowed_tools:
            name, _role, phrase = needs[n]
            return self._call("search_lectures", {"query": f"{name} {phrase or ''}".strip(), "k": 5})
        passages = self._passages(req)
        if n == len(needs) and needs and not req.allowed_tools:
            first = next((self._find(passages, ph) for _n, _r, ph in needs if ph and self._find(passages, ph)), None)
            if first:
                return self._call("open_passage", {"ref": first[0]})
        concepts = []
        for name, role, phrase in needs:
            hit = self._find(passages, phrase) if phrase else None
            if hit:
                ref, quote = hit
                if "bad_quote_once" in self.mistakes and self._rounds(req) < 3:
                    quote = "this sentence does not appear anywhere in the lecture at all"
                concepts.append({"name": name, "role": role, "why_needed": f"The question is about {name}.",
                                 "status": "evidence_found", "citations": [{"ref": ref, "quote": quote}]})  # fmt: skip
            else:
                concepts.append({"name": name, "role": role, "why_needed": f"Needed to answer about {name}.",
                                 "status": "no_evidence", "citations": []})  # fmt: skip
        if not concepts:
            concepts = [{"name": "Unknown topic", "role": "core", "why_needed": "", "status": "no_evidence", "citations": []}]
        if "invent_ref" in self.mistakes:
            concepts[0]["status"] = "evidence_found"
            concepts[0]["citations"] = [{"ref": "L99-S1", "quote": "a passage that does not exist"}]
        return self._call("submit_coverage", {"topic": cue or "unknown", "concepts": concepts})

    def _answer(self, req: LLMRequest) -> LLMResponse:
        question = self._question(self._first(req))
        cue = self._cue(question)
        if cue is None:
            return self._call("submit_answer", {"answerable": "no", "steps": [], "missing": ["everything"]})
        answerable, steps, missing = ANSWERS[cue]
        n = self._rounds(req)
        if n < len(steps) and not req.allowed_tools:
            return self._call("search_lectures", {"query": steps[n][1], "k": 5})
        passages = self._passages(req)
        out = []
        for claim, phrase in steps:
            hit = self._find(passages, phrase)
            if hit:
                out.append({"claim": claim, "citations": [{"ref": hit[0], "quote": hit[1]}]})
            else:
                missing = [*missing, claim]
        if steps and not out:
            answerable = "no"
        elif missing and answerable == "fully":
            answerable = "partially"
        return self._call("submit_answer", {"answerable": answerable, "steps": out, "missing": missing})

    def _verifier(self, req: LLMRequest) -> LLMResponse:
        prompt = self._first(req)
        items = re.findall(r"^([CAR]\d+) \((\w+)\) cited: ([^\n]*)", prompt.split("ITEMS", 1)[1], re.M)
        verdicts = []
        for item_id, kind, _refs in items:
            if "reject_all" in self.mistakes and kind != "RECHECK":
                verdicts.append({"id": item_id, "verdict": "not_supported", "ref": "", "quote": "", "reason": "Not stated."})
            elif kind == "RECHECK":
                verdicts.append({"id": item_id, "verdict": "not_supported", "ref": "", "quote": "", "reason": "None of the passages teach it."})
            else:
                verdicts.append({"id": item_id, "verdict": "supported", "ref": "", "quote": "", "reason": "The passage states this."})
        return self._json({"verdicts": verdicts})

    def _bloom(self, req: LLMRequest) -> LLMResponse:
        prompt = self._first(req)
        cue = self._cue(self._question(prompt))
        level = BLOOM.get(cue or "", "Understand")
        printed = re.search(r"CLO printed on the paper: (CLO-\d+)", prompt)
        listed = re.findall(r"^- (CLO-\d+) ", prompt, re.M)
        code = printed.group(1) if printed and printed.group(1) in listed else (listed[0] if listed else "")
        return self._json({
            "bloom_level": level, "bloom_rationale": f"The question asks the student to {level.lower()}.",
            "confidence": 0.85, "runner_up": "None", "clo_code": code,
            "clo_fit": "strong" if code else "none", "clo_rationale": "Matches the outcome wording." if code else "",
        })  # fmt: skip

    def _fix(self, req: LLMRequest) -> LLMResponse:
        question = self._question(self._first(req))
        cue = self._cue(question)
        if cue not in FIXES:
            return self._call("submit_fix", {"can_fix": False, "rewritten_question": "", "change_summary": "", "citations": [],
                                              "reason_if_not": "The topic has no lecture evidence before the assessment, so no faithful rewrite exists."})  # fmt: skip
        text, phrase, query = FIXES[cue]
        if self._rounds(req) == 0 and not req.allowed_tools:
            return self._call("search_lectures", {"query": query, "k": 6})
        if "bad_fix" in self.mistakes:
            text = BAD_FIX
        hit = self._find(self._passages(req), phrase)
        cits = [{"ref": hit[0], "quote": hit[1]}] if hit else []
        return self._call("submit_fix", {"can_fix": True, "rewritten_question": text,
                                          "change_summary": "Removed the Cohen's d calculation; the slides give VanLehn's effect sizes directly.",
                                          "citations": cits, "reason_if_not": ""})  # fmt: skip

    def _concept(self, req: LLMRequest) -> LLMResponse:
        prompt = self._first(req)
        concepts, seen = [], set()
        for ref, text in self._passages(req).items():
            title = text.split("\n", 1)[0].strip()
            key = title.lower()
            if not title or key in seen or key in {"summary"} or "-S1" == ref[-3:] and ref.count("-") == 1 and ref.endswith("S1"):
                continue
            seen.add(key)
            concepts.append({"name": title[:60], "aliases": [], "depth": "developed", "summary": text.split("\n")[-1][:160], "refs": [ref]})
        relations = []
        if "Lecture 7" in prompt.split("\n")[1]:
            relations.append({"prerequisite": "The four components of an ITS", "concept": "How the tutoring model teaches",
                              "basis": "implied", "ref": ""})  # fmt: skip
        return self._json({"concepts": concepts, "relations": relations})

    def _consolidate(self, req: LLMRequest) -> LLMResponse:
        return self._json({"merges": [], "edges": []})

    def _parser(self, req: LLMRequest) -> LLMResponse:
        raw = self._first(req)
        qs = []
        for m in re.finditer(r"^(Q\d+)\. (.*?) \[(\d+) marks\] \((CLO-\d+)\)", raw, re.M):
            qs.append({"label": m.group(1), "context": "", "text": m.group(2), "marks": float(m.group(3)), "clo": m.group(4), "bloom": ""})
        return self._json({"title": "Parsed paper", "instructions": "", "total_marks": 0, "questions": qs})

    def _vision(self, req: LLMRequest) -> LLMResponse:
        images = req.turns[0].get("images", [])
        assert images and images[0]["mime_type"] in {"image/png", "image/jpeg", "image/webp"} and images[0]["data"]
        if "decorative" in self.mistakes:
            return self._json({"teaching": False, "description": ""})
        return self._json({"teaching": True, "description": "A max-heap drawn as a tree: root 20 with children 12 and 9."})

    # ---- recordings

    def upload_media(self, path: str, mime_type: str) -> dict[str, Any]:
        self.uploads.append((path, mime_type))
        video = mime_type.startswith("video/")
        return {"uri": f"sim://files/{len(self.uploads)}", "name": f"files/{len(self.uploads)}",
                "duration_s": self.video_seconds if video else None}  # fmt: skip

    def delete_media(self, handle: dict[str, Any]) -> None:
        self.deleted.append(handle["name"])

    def _media(self, req: LLMRequest) -> LLMResponse:
        """A lecture on heaps: speech every 30 seconds, a new slide every 5 minutes."""
        media = req.turns[0]["media"][0]
        assert media["uri"].startswith("sim://") and media["digest"]
        if "media_fails" in self.mistakes:
            from lectrace.llm.base import LLMError

            raise LLMError("the recording could not be read")
        screen_only = "You read what is shown" in req.system
        clipped = media.get("start_s") is not None
        if clipped:
            a, b = int(media["start_s"]), int(media["end_s"])
            total = b
        else:  # audio: the window is named in the prompt; this recording is 40 minutes long
            from lectrace.ingest.media import seconds_of

            m = re.search(r"from ([\d:]+) to ([\d:]+) only", self._first(req))
            a, b = seconds_of(m.group(1)), seconds_of(m.group(2))
            total = 2400
        segs = []
        for t in range(a, min(b, total), 30):
            rel = t - a if clipped else t  # a clip counts from its own start
            clock = lambda x: f"{x // 60}:{x % 60:02d}"  # noqa: E731
            screen = f"Slide: Heap sort step {t // 300 + 1}" if t % 300 == 0 and media["kind"] == "video" else ""
            speech = "" if screen_only else f"At {t} seconds we sift the root down the max-heap."
            if speech or screen:
                segs.append({"start": clock(rel), "end": clock(rel + 30), "speech": speech, "on_screen": screen})
        return self._json({"segments": segs, "reached_end": b >= total})

    def _baseline(self, req: LLMRequest) -> LLMResponse:
        """A plain-prompt reviewer that only notices the most obvious gap, cites a slide that does not exist,
        and puts every question under the first CLO."""
        prompt = self._first(req)
        assert "COURSE LEARNING OUTCOMES" in prompt and "[" in prompt.split("LECTURE MATERIAL", 1)[1][:40]
        items = []
        for label, text in re.findall(r"^(Q\d+): (.*)$", prompt.split("EXAM QUESTIONS", 1)[1], re.M):
            cue = self._cue(text)
            irt = "item response theory" in text.lower()
            items.append({"label": label, "flag": irt, "reason": "",
                          "citations": [{"ref": "L99-S4", "quote": "item response theory models ability"}] if irt else [],
                          "bloom_level": BLOOM.get(cue or "", "Understand") if cue != "four components" else "Understand",
                          "clo": "CLO-1"})  # fmt: skip
        return self._json({"items": items})

    def _unknown(self, req: LLMRequest) -> LLMResponse:  # pragma: no cover
        raise AssertionError(f"SimModel does not know this agent: {req.system[:80]}")
