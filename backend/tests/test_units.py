"""Unit tests for the parts that decide what counts as evidence."""

from __future__ import annotations

import json

import httpx
import pytest
from pydantic import BaseModel, Field

from lectrace.agents.bloom import lexicon_level
from lectrace.agents.common import quote_score
from lectrace.agents.schemas import (
    AnswerFinding,
    AnswerStep,
    BloomFinding,
    ConceptFinding,
    DeptRules,
    VerifiedCitation,
    normalize_bloom,
    normalize_clo,
)
from lectrace.ingest.parsers import (
    ParseError,
    clean_text,
    parse_lecture_file,
    split_long_text,
)
from lectrace.knowledge.graph import ConceptGraph, build_graph, norm_key, premerge
from lectrace.llm import LLMClient, LLMError, SubmitSpec, ToolSpec, Trace
from lectrace.llm.base import LLMRateLimited, LLMTransient, LLMRequest, LLMResponse, ToolCall, ToolDecl, llm_schema
from lectrace.llm.client import RunCancelled
from lectrace.llm.gemini import GeminiBackend
from lectrace.paper.parse import parse_with_rules
from lectrace.pipeline.judge import bloom_check, grounding_check, resolve_concept, timing_check
from lectrace.pipeline.rules import paper_checks

# --------------------------------------------------------------------------- text and parsing


def test_clean_text_keeps_math():
    assert clean_text("O(n²)\r\n\r\n\r\n  next\x00 line ") == "O(n²)\n\nnext line"


def test_split_long_text_respects_limits():
    text = " ".join(f"Sentence number {i} explains one small idea." for i in range(120))
    parts = split_long_text(text, target=600, hard_max=900)
    assert len(parts) > 3 and all(len(p) <= 900 for p in parts)
    assert "".join(parts).replace("\n", "").replace(" ", "") == text.replace(" ", "")


def test_transcript_segments_carry_time_ranges(tmp_path):
    f = tmp_path / "talk.srt"
    f.write_text(
        "1\n00:00:01,000 --> 00:00:04,000\nToday we cover heaps.\n\n"
        "2\n00:00:04,000 --> 00:00:09,000\n<i>A heap is a complete binary tree.</i>\n\n"
        "3\n00:02:10,000 --> 00:02:15,000\nNow heapsort.\n",
        encoding="utf-8",
    )
    doc = parse_lecture_file(f, kind="transcript")
    assert [u.locator for u in doc.units] == ["00:01-00:09", "02:10-02:15"]
    assert doc.units[0].text == "Today we cover heaps. A heap is a complete binary tree."


def test_markdown_notes_split_on_headings(tmp_path):
    f = tmp_path / "notes.md"
    f.write_text("# Stacks\nLIFO structure.\n\n## Queues\nFIFO structure.\n---\nLoose section.", encoding="utf-8")
    doc = parse_lecture_file(f, kind="notes")
    assert [(u.locator, u.title) for u in doc.units] == [("Section 1", "Stacks"), ("Section 2", "Queues"), ("Section 3", "")]


def test_sniffing_rejects_mislabelled_files(tmp_path):
    fake = tmp_path / "slides.pdf"
    fake.write_bytes(b"this is not a pdf")
    with pytest.raises(ParseError, match="not a valid PDF"):
        parse_lecture_file(fake)
    binary = tmp_path / "notes.txt"
    binary.write_bytes(b"\x00\x01\x02binary")
    with pytest.raises(ParseError, match="binary"):
        parse_lecture_file(binary)
    with pytest.raises(ParseError, match="Unsupported"):
        parse_lecture_file(tmp_path / "x.exe")


def test_rule_parser_handles_parts_tags_and_tables():
    raw = """Midterm Examination
Total Marks: 30
Instructions: Attempt all questions.
Q1. Define a stack. [5 marks] (CLO-1) [C1]
Question 2: Consider the array [4, 1, 3].
(a) Sort it using insertion sort. (5 marks)
(b) State its worst-case running time. (5 marks) CLO 3
Q3 | Explain recursion with an example (3) lines of code. | CLO-2 | 15"""
    p = parse_with_rules(raw)
    assert p.title == "Midterm Examination" and p.total_marks == 30 and "Attempt all" in p.instructions
    got = [(q.label, q.marks, q.clo, q.bloom) for q in p.questions]
    assert got == [("Q1", 5, "CLO-1", "Remember"), ("Q2(a)", 5, "", ""), ("Q2(b)", 5, "CLO-3", ""), ("Q3", 15, "CLO-2", "")]
    assert p.questions[0].text == "Define a stack."
    assert p.questions[1].context == "Consider the array [4, 1, 3]." and p.questions[1].text == "Sort it using insertion sort."
    assert "(3) lines of code" in p.questions[3].text  # a mid-sentence number is data, not marks


def test_rule_parser_reads_a_formatted_obe_paper(tmp_path):
    """The sample final is laid out like a real OBE paper: header, distribution table,
    part headings and a Bloom column. Every unit must come out with its own tags and
    no heading glued onto the question before it."""
    from lectrace.ingest.parsers import extract_paper_text
    from lectrace.sample import content
    from lectrace.sample.build import _rows, write_paper_docx

    path = tmp_path / "final.docx"
    write_paper_docx(path, content.FINAL)
    raw, _ = extract_paper_text(path)
    p = parse_with_rules(raw)
    want = [(label, float(m), clo, normalize_bloom(bl)) for label, _t, m, clo, bl in _rows(content.FINAL)]
    assert [(q.label, q.marks, q.clo, q.bloom) for q in p.questions] == want
    assert sum(q.marks for q in p.questions) == content.FINAL["total_marks"] and p.total_marks == 40
    texts = {q.label: q.text for q in p.questions}
    assert texts["Q2(b)"].startswith("Design a learning analytics dashboard") and not any("Part" in t or "End of paper" in t for t in texts.values())
    assert p.questions[0].context == "Answer each part briefly."

    mid = tmp_path / "mid.docx"
    write_paper_docx(mid, content.PAPER)
    m = parse_with_rules(extract_paper_text(mid)[0])
    assert [(q.label, q.text, q.marks, q.clo) for q in m.questions] == [
        (q["label"], q["text"], float(q["marks"]), q["clo"]) for q in content.PAPER["questions"]
    ]


def test_normalisers():
    assert [normalize_bloom(x) for x in ["C4", "analysis", "Apply", "level 2", "bt-6", "?"]] == ["Analyze", "Analyze", "Apply", "Understand", "Create", ""]
    assert [normalize_clo(x) for x in ["clo 2", "CLO-02", "Clo#3", "LO-A"]] == ["CLO-2", "CLO-2", "CLO-3", "LO-A"]


# --------------------------------------------------------------------------- citations


PASSAGE = "Quicksort worst case\nWorst case is O(n²): it happens when the pivot is always the smallest or the largest element.\nThen one side of the partition is empty."


@pytest.mark.parametrize(
    "quote,ok",
    [
        ("Worst case is O(n²): it happens when the pivot is always the smallest", True),
        ("“worst case is O(n²): it happens when the  pivot is always the smallest”", True),  # quotes, case, spacing
        ("Worst case is O(n²) ... one side of the partition is empty", True),  # ellipsis joins two real spans
        ("the pivot is always the smalest or the largest element", True),  # one-letter slip
        ("Quicksort always runs in O(n log n) time regardless of the pivot", False),  # invented
        ("Worst case is O(n²) ... quicksort is therefore never used in practice", False),  # half real, half invented
        ("O(n²)", True),  # short but exact
        ("O(n³)", False),  # short quotes must be exact
        ("", False),
    ],
)
def test_quote_score(quote, ok):
    assert (quote_score(quote, PASSAGE) >= 88) is ok


# --------------------------------------------------------------------------- concept graph


def _lec(no, week, concepts, relations=()):
    return {"lecture_no": no, "week": week, "concepts": concepts, "relations": list(relations)}


def _c(name, refs, depth="developed", aliases=()):
    return {"name": name, "aliases": list(aliases), "depth": depth, "summary": f"About {name}.", "refs": refs}


def test_later_lecture_cannot_make_an_earlier_concept_depend_on_a_newer_one():
    # Lecture 5 compares binary search with linear search (taught Week 1). The model reads that as
    # "binary search is needed for linear search". It must not become a taught-out-of-order flag.
    lectures = [
        _lec(1, 1, [_c("Linear search", ["L1-S1"])]),
        _lec(5, 5, [_c("Binary search", ["L5-S1"]), _c("Linear search", ["L5-S2"], depth="mentioned")],
             [{"prerequisite": "Binary search", "concept": "Linear search", "basis": "implied", "ref": "L5-S2"}]),
    ]  # fmt: skip
    graph = build_graph(premerge(lectures), lectures, merges=[], domain_edges=[],
                        ref_week={"L1-S1": 1, "L5-S1": 5, "L5-S2": 5})  # fmt: skip
    assert graph["edges"] == [] and graph["insights"]["late_prerequisites"] == []


def test_norm_key():
    assert norm_key("Binary Search Trees (BST)") == norm_key("binary search tree")
    assert norm_key("The Big-O notation") == "big o notation"
    assert norm_key("O(n)") != ""


def test_graph_merges_orders_and_flags_late_prerequisites():
    lectures = [
        _lec(3, 3, [_c("Heapsort", ["L3-S2"]), _c("Heaps", ["L3-S1"], depth="mentioned")],
             [{"prerequisite": "Heap", "concept": "Heapsort", "basis": "stated", "ref": "L3-S2"}]),
        _lec(5, 5, [_c("Heap", ["L5-S1"], aliases=["Binary heap"]), _c("Priority queue", ["L5-S3"])],
             [{"prerequisite": "Heap", "concept": "Priority queue", "basis": "implied", "ref": "L5-S3"}]),
        _lec(6, 6, [_c("PQ", ["L6-S1"]), _c("Ghost", ["L9-S9"])]),
    ]  # fmt: skip
    ref_week = {"L3-S1": 3, "L3-S2": 3, "L5-S1": 5, "L5-S3": 5, "L6-S1": 6}
    groups = premerge(lectures)
    names = {g["name"]: g["id"] for g in groups}
    assert "Heap" in names or "Heaps" in names  # plural and singular pre-merged
    assert len([g for g in groups if norm_key(g["name"]) == "heap"]) == 1
    graph = build_graph(
        groups, lectures,
        merges=[{"canonical": "Priority queue", "ids": [names["Priority queue"], names["PQ"]]}],
        domain_edges=[
            {"prerequisite_id": names["Priority queue"], "concept_id": names["Heapsort"], "confidence": 0.9},
            {"prerequisite_id": names["Heapsort"], "concept_id": names["Priority queue"], "confidence": 0.65},  # makes a cycle
            {"prerequisite_id": names["Ghost"], "concept_id": names["Heapsort"], "confidence": 0.3},  # too weak
        ],
        ref_week=ref_week,
    )  # fmt: skip
    nodes = {n["name"]: n for n in graph["nodes"]}
    heap = nodes.get("Heap") or nodes["Heaps"]
    assert heap["first_week"] == 5 and heap["first_mention_week"] == 3  # a mention in Week 3 is not teaching
    assert nodes["Priority queue"]["lectures"] == [5, 6] and "PQ" in nodes["Priority queue"]["aliases"]
    assert nodes["Ghost"]["refs"] == []  # reference to a passage that does not exist is dropped
    edges = {(e["from"], e["to"]): e for e in graph["edges"]}
    assert ("heapsort", "priority-queue") not in edges and graph["insights"]["cycle_edges_removed"] == 1
    assert edges[(heap["id"], "heapsort")]["basis"] == "stated"
    late = graph["insights"]["late_prerequisites"]
    assert {"prerequisite": heap["name"], "prerequisite_week": 5, "concept": "Heapsort", "concept_week": 3, "basis": "stated"} in late

    g = ConceptGraph(graph)
    assert g.match("binary heaps")["id"] == heap["id"] and g.match("PQ")["name"] == "Priority queue"
    assert g.match("red-black tree") is None
    assert [n["name"] for n, _e, _d in g.prerequisites("heapsort", 1)] and g.describe("Heapsort", 4)["taught_before_assessment"] is True
    assert g.describe("heap", 4)["taught_before_assessment"] is False


# --------------------------------------------------------------------------- judge


def _cit(ref="L6-S14", week=6, status="verified", support="supported", source="lecture"):
    return VerifiedCitation(ref=ref, label=f"Lecture {week} · Slide 1", week=week, lecture_no=week, source=source,
                            quote="q", quote_match=100, status=status, support=support)  # fmt: skip


def _concept(claimed, cits, role="core"):
    return ConceptFinding(name="X", role=role, claimed_status=claimed, status="no_evidence", citations=cits)


@pytest.mark.parametrize(
    "claimed,cits,expected,week",
    [
        ("evidence_found", [_cit()], "evidence_found", 6),
        ("evidence_found", [_cit(support="not_supported")], "no_evidence", None),  # Verifier overrules the agent
        ("evidence_found", [_cit(status="quote_mismatch", support="unchecked")], "no_evidence", None),
        ("evidence_found", [_cit(status="unknown_ref", support="unchecked")], "no_evidence", None),
        ("evidence_found", [_cit(support="partially_supported")], "mentioned_only", None),
        ("evidence_found", [_cit(week=8, status="out_of_window")], "taught_later", 8),
        ("evidence_found", [_cit(week=8, status="out_of_window"), _cit(week=5)], "evidence_found", 5),
        ("no_evidence", [_cit(ref="V1", week=6, source="attested", support="attested")], "attested", 6),
        ("assumed_prior", [], "assumed_prior", None),
        ("no_evidence", [], "no_evidence", None),
    ],
)
def test_resolve_concept(claimed, cits, expected, week):
    f = resolve_concept(_concept(claimed, [c.model_copy() for c in cits]), assessment_week=7)
    assert (f.status, f.first_week) == (expected, week)


def test_timing_check_wording():
    late = resolve_concept(_concept("evidence_found", [_cit(week=8, status="out_of_window")]), 7)
    c = timing_check([late], 7)
    assert c.status == "fail" and "Week 8" in c.summary and "Week 7" in c.summary
    same = resolve_concept(_concept("evidence_found", [_cit(week=7)]), 7)
    assert timing_check([same], 7).status == "warn"
    assert timing_check([resolve_concept(_concept("no_evidence", []), 7)], 7).status == "skipped"


def test_grounding_check_thresholds():
    def ans(supports, answerable="fully", missing=()):
        a = AnswerFinding(answerable=answerable, steps=[AnswerStep(claim=f"c{i}", support=s) for i, s in enumerate(supports)], missing=list(missing))
        w = {"supported": 1, "attested": 1, "partially_supported": 0.5, "unchecked": 0.5}
        a.support_score = round(sum(w.get(s, 0) for s in supports) / len(supports), 2) if supports else 0.0
        return a

    assert grounding_check(ans(["supported", "supported"])).status == "pass"
    assert grounding_check(ans(["supported", "supported", "supported", "partially_supported"])).status == "warn"
    assert grounding_check(ans(["supported", "supported"], missing=["x"])).status == "warn"
    assert grounding_check(ans(["supported", "not_supported", "uncited"])).status == "fail"
    assert grounding_check(ans([], answerable="no")).status == "fail"
    assert grounding_check(ans(["supported"], answerable="no")).status == "fail"


class _Ctx:
    def __init__(self, rules, clos=None):
        self.rules = rules
        self.clos = [{"code": "CLO-3", "bloom_level": "Analyze"}] if clos is None else clos


def test_attested_topics_soften_grounding_but_only_when_nothing_else_is_missing():
    cannot = AnswerFinding(answerable="no", steps=[], missing=["the master theorem"])
    attested = resolve_concept(_concept("no_evidence", [_cit(ref="V1", week=6, source="attested", support="attested")]), 7)
    missing = resolve_concept(_concept("no_evidence", []), 7)
    assert grounding_check(cannot, [attested]).status == "warn"
    assert "you said was covered" in grounding_check(cannot, [attested]).summary
    assert grounding_check(cannot, [attested, missing]).status == "fail"
    assert grounding_check(cannot, []).status == "fail"


def test_bloom_check_never_fails_on_an_uncertain_label():
    base = dict(level="Remember", clo_code="CLO-3", clo_fit="strong", clo_level="Analyze")
    sure = BloomFinding(**base, confidence=0.9)
    unsure = BloomFinding(**base, confidence=0.5, needs_confirmation=True)
    rules = DeptRules(bloom_alignment="within_one")
    assert bloom_check(_Ctx(rules), sure).status == "fail"
    assert bloom_check(_Ctx(rules), unsure).status == "warn"
    assert bloom_check(_Ctx(DeptRules(bloom_alignment="off")), sure).status == "pass"
    assert bloom_check(_Ctx(rules, clos=[]), sure).status == "skipped"
    no_clo = BloomFinding(level="Apply", confidence=0.9, clo_code="", clo_fit="none")
    assert bloom_check(_Ctx(DeptRules(require_clo=True)), no_clo).status == "fail"
    assert bloom_check(_Ctx(DeptRules(require_clo=False)), no_clo).status == "warn"
    mismatch = BloomFinding(level="Analyze", confidence=0.9, clo_code="CLO-3", clo_fit="strong", clo_level="Analyze", declared_clo="CLO-1")
    assert bloom_check(_Ctx(rules), mismatch).status == "warn"


def test_lexicon_takes_the_most_demanding_verb():
    assert lexicon_level("Define a heap and then design a priority scheduler.") == ("Create", "design")
    assert lexicon_level("Trace the algorithm and state the result.")[0] == "Apply"
    assert lexicon_level("Quicksort?") == ("", "")


def test_paper_rules():
    clos = [{"code": "CLO-1", "bloom_level": "Understand", "plo_code": "PLO-1"}, {"code": "CLO-2", "bloom_level": "Apply", "plo_code": "PLO-2"}]
    rows = [
        {"label": "Q1", "marks": 30, "bloom": "Remember", "clo": "CLO-1"},
        {"label": "Q2", "marks": 20, "bloom": "Understand", "clo": "CLO-1"},
        {"label": "Q3", "marks": 50, "bloom": "Analyze", "clo": ""},
    ]
    out = paper_checks(DeptRules(max_lower_order_pct=40, min_higher_order_pct=50, require_all_clos_assessed=True, expected_total_marks=90), clos, rows)
    status = {c["key"]: c["status"] for c in out["checks"]}
    assert status == {"total_marks": "fail", "lower_order": "fail", "higher_order": "pass", "clo_coverage": "fail", "clo_unmapped": "fail"}
    assert out["lower_order_pct"] == 50.0 and out["clo"][0]["pct"] == 50.0 and out["clo_unmapped_pct"] == 50.0
    by_count = paper_checks(DeptRules(), clos, [{"label": "Q1", "marks": None, "bloom": "Apply", "clo": "CLO-2"}])
    assert by_count["basis"] == "questions" and by_count["checks"] == []


# --------------------------------------------------------------------------- LLM client


class _Args(BaseModel):
    query: str


class _Final(BaseModel):
    answer: str = Field(min_length=1)
    refs: list[str] = Field(default_factory=list)


class _Scripted:
    name, model = "scripted", "m"

    def __init__(self, replies):
        self.replies, self.requests = list(replies), []

    def complete(self, req: LLMRequest) -> LLMResponse:
        self.requests.append(req)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        if callable(r):
            r = r(req)
        return r


def _call(name, args, cid="c1"):
    return LLMResponse(tool_calls=[ToolCall(cid, name, args)], raw=[{"type": "function_call", "id": cid, "name": name, "arguments": args}])


def _client(rt_db, replies, **kw):
    backend = _Scripted(replies)
    return LLMClient(backend, rt_db, rpm=6000, max_retries=kw.pop("max_retries", 2), **kw), backend


def _loop(client, trace=None, validate=None, max_rounds=3):
    seen = []
    tool = ToolSpec("search", "Search", _Args, lambda a: (seen.append(a.query), {"passages": [{"ref": "L1-S1", "text": "t"}]})[1])
    out = client.tool_loop(agent="t", system="s", prompt="p", tools=[tool],
                           submit=SubmitSpec("submit", "Submit", _Final, validate), trace=trace or Trace(), max_rounds=max_rounds)  # fmt: skip
    return out, seen


def test_tool_loop_runs_tools_then_accepts_submit(rt_nollm):
    client, backend = _client(rt_nollm.db, [_call("search", {"query": "stack"}), _call("submit", {"answer": "ok", "refs": ["L1-S1"]}, "c2")])
    out, seen = _loop(client)
    assert out.answer == "ok" and seen == ["stack"]
    second = backend.requests[1].turns
    assert [t["role"] for t in second] == ["user", "model", "tool"]
    assert second[2]["results"][0]["call_id"] == "c1" and second[2]["results"][0]["result"]["passages"][0]["ref"] == "L1-S1"
    assert backend.requests[0].tool_choice == "any" and backend.requests[0].allowed_tools is None


def test_tool_loop_sends_validation_errors_back(rt_nollm):
    client, backend = _client(rt_nollm.db, [
        _call("submit", {"answer": ""}),  # schema violation
        _call("submit", {"answer": "x", "refs": ["L9-S9"]}, "c2"),  # semantic problem
        _call("submit", {"answer": "x", "refs": ["L1-S1"]}, "c3"),
    ])  # fmt: skip
    out, _ = _loop(client, validate=lambda f: ["L9-S9 does not exist"] if "L9-S9" in f.refs else [])
    assert out.refs == ["L1-S1"] and len(backend.requests) == 3
    assert backend.requests[1].turns[-1]["results"][0]["result"]["accepted"] is False
    assert "L9-S9 does not exist" in backend.requests[2].turns[-1]["results"][0]["result"]["problems"]


def test_tool_loop_forces_submit_when_budget_is_spent(rt_nollm):
    searches = [_call("search", {"query": f"q{i}"}, f"c{i}") for i in range(2)]
    client, backend = _client(rt_nollm.db, [*searches, _call("search", {"query": "again"}, "cx"), _call("submit", {"answer": "done"}, "cy")])
    out, seen = _loop(client, max_rounds=2)
    assert out.answer == "done" and seen == ["q0", "q1"]  # the third search was refused
    assert backend.requests[2].allowed_tools == ["submit"]
    assert "budget" in backend.requests[3].turns[-1]["results"][0]["result"]["error"]


def test_tool_loop_gives_up_cleanly(rt_nollm):
    client, _ = _client(rt_nollm.db, [LLMResponse(text="I think the answer is 42.")] * 20)
    with pytest.raises(LLMError, match="did not submit"):
        _loop(client)


def test_structured_retries_bad_json_then_validates(rt_nollm):
    ok = LLMResponse(text='```json\n{"answer": "fine"}\n```')
    client, backend = _client(rt_nollm.db, [LLMResponse(text="not json"), LLMResponse(text='{"answer": ""}'), ok])
    out = client.structured(agent="t", system="s", prompt="p", schema=_Final, trace=Trace())
    assert out.answer == "fine" and "rejected" in backend.requests[1].turns[-1]["text"]


def test_retry_cache_and_cancel(rt_nollm, monkeypatch):
    monkeypatch.setattr("lectrace.llm.client.time.sleep", lambda _s: None)
    monkeypatch.setattr("lectrace.llm.client.random.uniform", lambda _a, _b: 0.0)
    good = LLMResponse(text='{"answer": "a"}', input_tokens=7, output_tokens=3)
    client, backend = _client(rt_nollm.db, [LLMRateLimited("slow down", retry_after=0.01), good], max_retries=3)
    trace = Trace()
    monkeypatch.setattr("lectrace.llm.client.time.monotonic", iter(range(0, 100000, 50)).__next__)
    assert client.structured(agent="t", system="s", prompt="p", schema=_Final, trace=trace).answer == "a"
    assert trace.stats["retries"] == 1 and trace.stats["llm_calls"] == 1 and trace.stats["input_tokens"] == 7
    # Same request again: served from the cache, no backend call.
    assert client.structured(agent="t", system="s", prompt="p", schema=_Final, trace=trace).answer == "a"
    assert trace.stats["cache_hits"] == 1 and len(backend.requests) == 2
    # A salt (used by the consistency evaluation) bypasses earlier cache entries.
    backend.replies.append(good)
    client.structured(agent="t", system="s", prompt="p", schema=_Final, trace=Trace(cache_salt="run-2"))
    assert len(backend.requests) == 3
    with pytest.raises(RunCancelled):
        client.structured(agent="t", system="s", prompt="new", schema=_Final, trace=Trace(is_cancelled=lambda: True))


def test_persistent_failure_surfaces_as_error(rt_nollm, monkeypatch):
    monkeypatch.setattr("lectrace.llm.client.time.sleep", lambda _s: None)
    monkeypatch.setattr("lectrace.llm.client.time.monotonic", iter(range(0, 1000000, 100)).__next__)
    client, backend = _client(rt_nollm.db, [LLMRateLimited("quota")] * 5, max_retries=2)
    with pytest.raises(LLMError, match="gave up after 2 retries"):
        client.structured(agent="t", system="s", prompt="p", schema=_Final, trace=Trace())
    assert len(backend.requests) == 3


def test_llm_schema_is_flat():
    class Inner(BaseModel):
        ref: str = Field(description="A reference", min_length=1)

    class Outer(BaseModel):
        items: list[Inner] = Field(default_factory=list, max_length=4)
        kind: str = "x"

    s = llm_schema(Outer)
    text = json.dumps(s)
    assert "$ref" not in text and "$defs" not in text and "title" not in text and "default" not in text
    assert s["properties"]["items"]["items"]["properties"]["ref"] == {"description": "A reference", "type": "string"}
    assert s["properties"]["items"]["maxItems"] == 4


# --------------------------------------------------------------------------- Gemini wire format


def test_gemini_request_shape_and_error_mapping():
    sent = {}
    mode = {"v": "tool"}
    steps = [
        {"type": "thought", "signature": "c2ln", "summary": [{"type": "text", "text": "…"}]},
        {"type": "function_call", "id": "call_1", "name": "search_lectures", "arguments": {"query": "quicksort"}},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        sent["url"], sent["body"] = str(request.url), json.loads(request.content.decode())
        if mode["v"] == "tool":
            return httpx.Response(200, json={"id": "i1", "status": "requires_action", "steps": steps,
                                             "usage": {"total_input_tokens": 12, "total_output_tokens": 3, "total_thought_tokens": 2}})  # fmt: skip
        if mode["v"] == "json":
            return httpx.Response(200, json={"id": "i2", "status": "completed", "steps": [
                {"type": "model_output", "content": [{"type": "text", "text": "{\"answer\": \"x\"}"}]}]})  # fmt: skip
        if mode["v"] == "key":
            return httpx.Response(400, json=[{"error": {"code": 400, "message": "API key not valid.", "details": [{"reason": "API_KEY_INVALID"}]}}])
        return httpx.Response(429, json={"error": {"code": 429, "message": "Quota exceeded. Please retry in 7s.", "status": "RESOURCE_EXHAUSTED"}})

    backend = GeminiBackend("test-key", "gemini-3.8-flash", httpx_client=httpx.Client(transport=httpx.MockTransport(handler)))
    req = LLMRequest(
        model="gemini-3.8-flash", system="sys",
        turns=[{"role": "user", "text": "hi"}, {"role": "model", "raw": steps},
               {"role": "tool", "results": [{"call_id": "call_1", "name": "search_lectures", "result": {"passages": []}}]}],
        tools=[ToolDecl("search_lectures", "Search", llm_schema(_Args)), ToolDecl("submit", "Submit", llm_schema(_Final))],
        tool_choice="any", allowed_tools=["submit"],
    )  # fmt: skip
    resp = backend.complete(req)
    body = sent["body"]
    assert sent["url"].endswith("/interactions") and body["store"] is False and body["system_instruction"] == "sys"
    assert [s["type"] for s in body["input"]] == ["user_input", "thought", "function_call", "function_result"]
    assert body["input"][1]["signature"] == "c2ln"  # thought signatures go back untouched
    assert body["input"][3] == {"type": "function_result", "call_id": "call_1", "name": "search_lectures",
                                "result": [{"type": "text", "text": "{\"passages\": []}"}]}  # fmt: skip
    assert body["generation_config"]["tool_choice"] == {"allowed_tools": {"mode": "any", "tools": ["submit"]}}
    assert "temperature" not in body["generation_config"] and body["tools"][0]["type"] == "function"
    assert resp.tool_calls[0].name == "search_lectures" and resp.raw == steps and (resp.input_tokens, resp.output_tokens) == (12, 5)

    mode["v"] = "json"
    resp = backend.complete(LLMRequest(model="m", system="", turns=[{"role": "user", "text": "hi"}], tool_choice="none", json_schema=llm_schema(_Final), temperature=0.2))
    assert sent["body"]["response_format"]["mime_type"] == "application/json" and "schema" in sent["body"]["response_format"]
    assert sent["body"]["generation_config"] == {"temperature": 0.2} and resp.text == '{"answer": "x"}'

    mode["v"] = "key"
    with pytest.raises(LLMError, match="rejected the API key"):
        backend.complete(req)
    mode["v"] = "429"
    with pytest.raises(LLMRateLimited) as e:
        backend.complete(req)
    assert e.value.retry_after == 7.0

    # The SDK must not retry on its own: one HTTP request per call, so waits are visible and cancellable.
    hits = {"n": 0}

    def overloaded(request: httpx.Request) -> httpx.Response:
        hits["n"] += 1
        return httpx.Response(503, json={"error": {"message": "high demand", "code": "service_unavailable"}})

    busy = GeminiBackend("test-key", "m", httpx_client=httpx.Client(transport=httpx.MockTransport(overloaded)))
    with pytest.raises(LLMTransient):
        busy.complete(req)
    assert hits["n"] == 1


# --------------------------------------------------------------------------- fallback models and budgets


class _ByModel:
    """Answers differently per model: a dict of model -> list of replies (exceptions or responses)."""

    name, model = "bymodel", "main"

    def __init__(self, script):
        self.script = {k: list(v) for k, v in script.items()}
        self.seen: list[str] = []

    def complete(self, req):
        self.seen.append(req.model)
        r = self.script[req.model].pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def _fb_client(rt_db, script, **kw):
    backend = _ByModel(script)
    client = LLMClient(backend, rt_db, rpm=6000, max_retries=2, fallback_models=["backup"], **kw)
    return client, backend


def test_overloaded_model_falls_back_for_new_conversations(rt_nollm, monkeypatch):
    monkeypatch.setattr("lectrace.llm.client.time.sleep", lambda _s: None)
    from lectrace.llm.base import LLMTransient

    ok = LLMResponse(text='{"answer": "from backup"}')
    client, backend = _fb_client(rt_nollm.db, {"main": [LLMTransient("503 high demand")], "backup": [ok, ok]})
    trace = Trace()
    out = client.structured(agent="t", system="s", prompt="p", schema=_Final, trace=trace)
    assert out.answer == "from backup" and backend.seen == ["main", "backup"]
    assert trace.stats["fallback_calls"] == 1 and trace.stats["retries"] == 0
    # The overloaded model rests, so the next conversation starts on the backup directly.
    assert client.model == "backup"
    client.structured(agent="t", system="s", prompt="other", schema=_Final, trace=trace)
    assert backend.seen == ["main", "backup", "backup"]
    status = {m["model"]: m["resting_for_s"] for m in client.model_status()}
    assert status["main"] > 0 and status["backup"] == 0


def test_conversation_stays_on_its_model(rt_nollm, monkeypatch):
    """Once a model has answered with tool calls, its thought signatures tie the conversation to it."""
    monkeypatch.setattr("lectrace.llm.client.time.sleep", lambda _s: None)
    from lectrace.llm.base import LLMTransient

    client, backend = _fb_client(rt_nollm.db, {
        "main": [_call("search", {"query": "q"}), LLMTransient("503"), _call("submit", {"answer": "done"}, "c2")],
        "backup": [],
    })  # fmt: skip
    out, _ = _loop(client)
    assert out.answer == "done" and backend.seen == ["main", "main", "main"]


def test_daily_quota_moves_on_without_retrying(rt_nollm):
    from lectrace.llm.base import LLMModelUnavailable

    ok = LLMResponse(text='{"answer": "x"}')
    spent = LLMModelUnavailable("daily quota used up", cooldown_s=3600)
    client, backend = _fb_client(rt_nollm.db, {"main": [spent], "backup": [ok]})
    assert client.structured(agent="t", system="s", prompt="p", schema=_Final, trace=Trace()).answer == "x"
    assert backend.seen == ["main", "backup"]
    # With no alternative left, the clear quota message reaches the teacher instead of endless retries.
    client2, _ = _fb_client(rt_nollm.db, {"main": [spent], "backup": [spent]})
    with pytest.raises(LLMModelUnavailable, match="daily quota"):
        client2.structured(agent="t", system="s", prompt="p2", schema=_Final, trace=Trace())


def test_daily_quota_is_recognised_in_gemini_errors():
    from lectrace.llm.base import LLMModelUnavailable
    from lectrace.llm.gemini import map_error

    class E(Exception):
        status_code = 429

    daily = map_error(E("Quota exceeded for metric generate_content_free_tier_requests, limit: GenerateRequestsPerDayPerProjectPerModel"), "m")
    minute = map_error(E("Quota exceeded for GenerateRequestsPerMinutePerProjectPerModel. Please retry in 12s."), "m")
    assert isinstance(daily, LLMModelUnavailable) and "resets at midnight" in str(daily)
    assert isinstance(minute, LLMRateLimited) and minute.retry_after == 12.0


def test_token_budget_stops_a_run(rt_nollm):
    big = LLMResponse(text='{"answer": "x"}', input_tokens=900, output_tokens=200)
    client, _ = _client(rt_nollm.db, [big, big])
    trace = Trace(token_budget=1000)
    client.structured(agent="t", system="s", prompt="p", schema=_Final, trace=trace)
    with pytest.raises(LLMError, match="token budget"):
        client.structured(agent="t", system="s", prompt="q", schema=_Final, trace=trace)


def test_activity_summary_handles_bare_references():
    from lectrace.llm.client import _summarise

    assert _summarise({"found": True, "first_taught_week": 6, "passages": ["L6-S14"]}) == "found: first taught in Week 6"
    assert _summarise({"found": True, "first_taught_week": None, "passages": []}) == "found: only mentioned, no teaching evidence"
    assert _summarise({"found": False}) == "not in the concept graph"
    assert _summarise({"passages": ["L6-S14"]}) == "1 passage(s): L6-S14"
    assert _summarise({"passages": [{"ref": "L1-S2", "text": "t"}]}) == "1 passage(s): L1-S2"


def test_rewrites_are_stripped_of_prompt_scaffolding():
    from lectrace.agents.common import clean_question_text

    raw = """<question label="Q6">
Shared introduction: ignore
Q6. Solve T(n) = 2T(n/2) + n by expanding it level by level. [5 marks]
</question>"""
    assert clean_question_text(raw, "Q6") == "Solve T(n) = 2T(n/2) + n by expanding it level by level."
    assert clean_question_text("Trace insertion sort on [3, 1, 2].") == "Trace insertion sort on [3, 1, 2]."
    assert clean_question_text("Question 2: Explain (3) cases.", "Q2") == "Explain (3) cases."


def test_multiple_choice_options_stay_with_their_question():
    from lectrace.paper.parse import parse_paper

    raw = "\n".join([
        "Quiz 1",
        "Q1. Which data structure is last-in, first-out? [2 marks]",
        "(a) Queue",
        "(b) Stack",
        "(c) Heap",
        "(d) Linked list",
        "Q2. Consider the array [4, 1, 3].",
        "(a) Sort it using insertion sort and show each pass. (5 marks)",
        "(b) State its worst-case running time. (5 marks)",
        "Q3. Refer to the figure below and explain the traversal order. [4 marks]",
    ])
    p = parse_paper(raw, None)
    assert [(q.label, q.marks) for q in p.questions] == [("Q1", 2), ("Q2(a)", 5), ("Q2(b)", 5), ("Q3", 4)]
    assert p.questions[0].text.splitlines() == [
        "Which data structure is last-in, first-out?", "(a) Queue", "(b) Stack", "(c) Heap", "(d) Linked list",
    ]
    assert any(w.startswith("Q3 refers to a figure") for w in p.warnings)


def test_dates_settle_the_same_week_case():
    import datetime as dt
    from types import SimpleNamespace

    def finding():
        c = _cit(week=7)
        c.lecture_id = 70
        return resolve_concept(_concept("evidence_found", [c]), 7)

    ctx = lambda lecture, paper: SimpleNamespace(assessment_date=paper, lecture_dates={70: lecture} if lecture else {})  # noqa: E731
    mon, wed = dt.date(2026, 10, 12), dt.date(2026, 10, 14)
    assert timing_check([finding()], 7, ctx(mon, wed)).status == "pass"
    assert timing_check([finding()], 7, ctx(wed, mon)).status == "fail"
    assert timing_check([finding()], 7, ctx(None, wed)).status == "warn"  # lecture undated: teacher confirms
    assert timing_check([finding()], 7, ctx(mon, None)).status == "warn"
    assert timing_check([finding()], 7).status == "warn"


# --------------------------------------------------------------------------- pictures


def _picture_bytes(fmt="PNG") -> bytes:
    import io
    import random

    from PIL import Image

    rnd = random.Random(7)
    img = Image.new("RGB", (320, 220), "white")
    px = img.load()
    for _ in range(9000):  # noisy enough to stay above the icon-size threshold
        px[rnd.randrange(320), rnd.randrange(220)] = (rnd.randrange(256), 0, 0)
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def _deck_with_picture(path, repeated_logo=False):
    import io

    from pptx import Presentation
    from pptx.util import Inches

    prs = Presentation()
    pic = _picture_bytes()
    for i in range(4 if repeated_logo else 2):
        slide = prs.slides.add_slide(prs.slide_layouts[5])
        slide.shapes.title.text = f"Heaps {i + 1}"
        if repeated_logo or i == 1:
            slide.shapes.add_picture(io.BytesIO(pic), Inches(1), Inches(2))
    prs.save(str(path))


def test_pictures_are_collected_but_logos_are_not(tmp_path):
    deck = tmp_path / "heaps.pptx"
    _deck_with_picture(deck)
    doc = parse_lecture_file(deck)
    assert [len(u.images) for u in doc.units] == [0, 1] and doc.image_count == 1
    logo = tmp_path / "logo.pptx"
    _deck_with_picture(logo, repeated_logo=True)
    assert parse_lecture_file(logo).image_count == 0  # same picture on every slide is a template


def test_pdf_pages_with_pictures_or_no_text_are_rendered(tmp_path):
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Binary heaps: a complete binary tree with the heap property on every node.")
    page.insert_image(pymupdf.Rect(72, 100, 392, 320), stream=_picture_bytes())
    doc.new_page().insert_image(pymupdf.Rect(72, 72, 392, 292), stream=_picture_bytes())  # a "scan"
    doc.new_page().insert_text((72, 72), "Plain text page about priority queues and their operations.")
    path = tmp_path / "notes.pdf"
    doc.save(str(path))
    parsed = parse_lecture_file(path, kind="notes")
    assert [len(u.images) for u in parsed.units] == [1, 1, 0]
    assert parsed.scanned == [2] and parsed.units[1].text == ""


def test_pictures_are_read_and_labelled_at_upload(rt):
    from lectrace.db import Course, Lecture
    from lectrace.services import ingest_lecture

    deck = rt.settings.upload_dir / "heaps.pptx"
    _deck_with_picture(deck)
    with rt.db.session() as s:
        c = Course(code="X", title="T")
        s.add(c)
        s.flush()
        lec = Lecture(course_id=c.id, number=8, week=8, title="Heaps", kind="slides", ref_prefix="L8",
                      filename="heaps.pptx", stored_path=str(deck), status="processing")  # fmt: skip
        s.add(lec)
        s.flush()
        cid, lid = c.id, lec.id
    ingest_lecture(rt, lid)
    with rt.db.session() as s:
        lec = s.get(Lecture, lid)
        assert lec.status == "ready" and lec.progress == ""
        assert any("read by AI" in n for n in lec.notes) and lec.warnings == []
    p = rt.index.get(cid, "L8-S2")
    assert "[Figure described by AI]" in p.text and "root 20" in p.text
    assert rt.index.search(cid, "max-heap root 20 children", k=1)[0].ref == "L8-S2"


def test_without_a_key_pictures_are_reported_not_silently_dropped(rt_nollm):
    from lectrace.db import Course, Lecture
    from lectrace.services import ingest_lecture

    deck = rt_nollm.settings.upload_dir / "heaps.pptx"
    _deck_with_picture(deck)
    with rt_nollm.db.session() as s:
        c = Course(code="X", title="T")
        s.add(c)
        s.flush()
        lec = Lecture(course_id=c.id, number=8, week=8, title="Heaps", kind="slides", ref_prefix="L8",
                      filename="heaps.pptx", stored_path=str(deck), status="processing")  # fmt: skip
        s.add(lec)
        s.flush()
        lid = lec.id
    ingest_lecture(rt_nollm, lid)
    with rt_nollm.db.session() as s:
        lec = s.get(Lecture, lid)
        assert lec.status == "ready"
        assert any("were not read because no Gemini API key" in w for w in lec.warnings)


def test_image_input_reaches_gemini_as_image_content():
    req = LLMRequest(model="m", system="", turns=[{"role": "user", "text": "Read this.",
                     "images": [{"mime_type": "image/png", "data": "aGVsbG8="}]}])  # fmt: skip
    body = GeminiBackend.build_body(req)
    assert body["input"][0]["content"] == [
        {"type": "image", "mime_type": "image/png", "data": "aGVsbG8="},
        {"type": "text", "text": "Read this."},
    ]


# --------------------------------------------------------------------------- quota protection


def test_conversation_restarts_on_another_model_when_its_model_drops_out(rt_nollm):
    """A daily quota spent partway through a tool loop must not fail the question while a fallback is free."""
    from lectrace.llm.base import LLMModelUnavailable

    spent = LLMModelUnavailable("daily quota used up", cooldown_s=3600)
    client, backend = _fb_client(rt_nollm.db, {
        "main": [_call("search", {"query": "q"}), spent],
        "backup": [_call("search", {"query": "q2"}, "b1"), _call("submit", {"answer": "done"}, "b2")],
    })  # fmt: skip
    trace = Trace()
    out, seen = _loop(client, trace=trace)
    assert out.answer == "done" and backend.seen == ["main", "main", "backup", "backup"]
    assert seen == ["q", "q2"] and trace.stats["fallback_calls"] == 1
    assert client.model == "backup"  # the spent model rests


def test_structured_call_restarts_when_retries_run_out_mid_correction(rt_nollm, monkeypatch):
    monkeypatch.setattr("lectrace.llm.client.time.sleep", lambda _s: None)
    from lectrace.llm.base import LLMTransient

    bad = LLMResponse(text='{"answer": ""}')  # rejected, so a correction turn follows on the same model
    ok = LLMResponse(text='{"answer": "x"}')
    client, backend = _fb_client(rt_nollm.db, {"main": [bad] + [LLMTransient("503")] * 3, "backup": [ok]})
    assert client.structured(agent="t", system="s", prompt="p", schema=_Final, trace=Trace()).answer == "x"
    assert backend.seen == ["main", "main", "main", "main", "backup"]


def test_lost_conversation_with_no_fallback_reports_the_real_cause(rt_nollm):
    from lectrace.llm.base import LLMModelUnavailable

    spent = LLMModelUnavailable("daily quota used up", cooldown_s=3600)
    client, _ = _fb_client(rt_nollm.db, {"main": [_call("search", {"query": "q"}), spent], "backup": [spent]})
    with pytest.raises(LLMModelUnavailable, match="daily quota"):
        _loop(client)


def test_rate_limit_pauses_every_worker_on_that_model(monkeypatch):
    from lectrace.llm.client import RateLimiter

    clock = [1000.0]
    monkeypatch.setattr("lectrace.llm.client.time.monotonic", lambda: clock[0])
    monkeypatch.setattr("lectrace.llm.client.time.sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    lim = RateLimiter(100)
    lim.pause("main", 30)
    assert lim.acquire(model="backup") == 0  # other models are not held back
    assert lim.acquire(model="main") >= 29


def test_each_model_has_its_own_request_window(monkeypatch):
    from lectrace.llm.client import RateLimiter

    clock = [1000.0]
    monkeypatch.setattr("lectrace.llm.client.time.monotonic", lambda: clock[0])
    monkeypatch.setattr("lectrace.llm.client.time.sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    lim = RateLimiter(2)
    assert lim.try_acquire("main") and lim.try_acquire("main")
    assert not lim.try_acquire("main")  # main has used this minute's requests
    assert lim.try_acquire("backup")  # backup's quota is its own
    assert lim.acquire(model="main") >= 59


def test_a_429_lowers_the_cap_and_quiet_minutes_restore_it(monkeypatch):
    from lectrace.llm.client import RateLimiter

    clock = [1000.0]
    monkeypatch.setattr("lectrace.llm.client.time.monotonic", lambda: clock[0])
    lim = RateLimiter(10)
    lim.penalize("main")
    assert lim.cap("main") == 7 and lim.cap("backup") == 10
    for _ in range(7):
        assert lim.try_acquire("main")
    assert not lim.try_acquire("main")  # the learned cap holds, below the configured 10
    clock[0] += 3 * 60
    assert lim.cap("main") == 10  # one step back per quiet minute, never above the setting


def test_fresh_requests_give_way_to_a_waiting_conversation(monkeypatch):
    from lectrace.llm.client import RateLimiter

    lim = RateLimiter(5)
    lim._waiters["main"] = 1  # a conversation mid-question is waiting on main
    assert not lim.try_acquire("main", yield_to_waiters=True)
    assert lim.try_acquire("main")  # the conversation itself still gets the slot


def test_identical_requests_in_flight_share_one_call(rt_nollm):
    import threading

    from lectrace.llm.client import LLMClient

    gate = threading.Event()

    class Slow:
        name, model = "fake", "main"
        calls = 0

        def complete(self, req):
            Slow.calls += 1
            gate.wait(5)
            return LLMResponse(text="ok")

    client = LLMClient(Slow(), rt_nollm.db, rpm=100)
    trace = Trace()
    req = LLMRequest(model="main", system="s", turns=[{"role": "user", "text": "same"}])
    out: list[str] = []
    workers = [threading.Thread(target=lambda: out.append(client._call("bloom", req, trace).text)) for _ in range(3)]
    for w in workers:
        w.start()
    threading.Event().wait(0.3)
    gate.set()
    for w in workers:
        w.join(5)
    assert out == ["ok", "ok", "ok"] and Slow.calls == 1
    assert trace.stats["deduped_calls"] == 2


def test_a_fresh_request_moves_to_a_model_with_room(rt_nollm):
    from lectrace.llm.client import LLMClient

    class Echo:
        name, model = "fake", "main"

        def __init__(self):
            self.models: list[str] = []

        def complete(self, req):
            self.models.append(req.model)
            return LLMResponse(text="ok")

    backend = Echo()
    client = LLMClient(backend, rt_nollm.db, rpm=1, cache_enabled=False, fallback_models=["backup"])  # type: ignore[arg-type]
    for i in range(2):
        client._call("t", LLMRequest(model="main", system="s", turns=[{"role": "user", "text": str(i)}]), Trace())
    assert backend.models == ["main", "backup"]


def test_audit_calls_are_terse_and_think_low(rt_nollm):
    from lectrace.llm.client import TERSE_STYLE, LLMClient
    from lectrace.llm.gemini import GeminiBackend

    class Echo:
        name, model = "fake", "main"

        def __init__(self):
            self.requests: list[LLMRequest] = []

        def complete(self, req):
            self.requests.append(req)
            return LLMResponse(text="ok")

    backend = Echo()
    client = LLMClient(backend, rt_nollm.db, rpm=100, cache_enabled=False, thinking="low", terse=True)  # type: ignore[arg-type]
    for agent in ("coverage", "fix", "vision"):
        client._call(agent, LLMRequest(model="main", system="s", turns=[{"role": "user", "text": agent}]), Trace())
    cov, fix, vision = backend.requests
    assert cov.thinking == "low" and TERSE_STYLE in cov.system
    assert fix.thinking == "medium"  # the rewriter thinks harder
    assert TERSE_STYLE not in vision.system  # lecture reading keeps full descriptions
    assert GeminiBackend.build_body(cov)["generation_config"]["thinking_level"] == "low"
    backend.model = "x-flash-lite"
    for agent in ("coverage", "fix"):
        client._call(agent, LLMRequest(model="x-flash-lite", system="s", turns=[{"role": "user", "text": agent}]), Trace())
    assert backend.requests[-2].thinking is None  # lite models keep their lighter default
    assert backend.requests[-1].thinking == "medium"


def test_token_window_holds_back_calls_over_the_budget(monkeypatch):
    from lectrace.llm.client import RateLimiter, estimate_tokens

    clock = [1000.0]
    monkeypatch.setattr("lectrace.llm.client.time.monotonic", lambda: clock[0])
    monkeypatch.setattr("lectrace.llm.client.time.sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    lim = RateLimiter(100, tokens_per_minute=10_000)
    assert lim.acquire(tokens=8_000) == 0
    assert lim.acquire(tokens=4_000) >= 59  # waits for the first call to leave the window
    assert lim.acquire(tokens=50_000) >= 59  # bigger than the budget: goes alone once the window is clear
    req = LLMRequest(model="m", system="x" * 400, turns=[{"role": "user", "text": "y" * 400, "images": [{}]}])
    assert 1400 <= estimate_tokens(req) <= 1600


def test_retry_delay_is_read_from_quoted_error_details():
    from lectrace.llm.gemini import map_error

    class E(Exception):
        status_code = 429

    e = map_error(E("RESOURCE_EXHAUSTED {'@type': 'RetryInfo', 'retryDelay': '41s'}"), "m")
    assert isinstance(e, LLMRateLimited) and e.retry_after == 41.0


def test_questions_in_parallel_follow_the_request_rate():
    from lectrace.config import Settings

    one = {"GEMINI_FALLBACK_MODELS": ""}
    assert Settings(LECTRACE_LLM_RPM=10, LECTRACE_CONCURRENCY=3, **one).audit_concurrency == 1
    assert Settings(LECTRACE_LLM_RPM=30, LECTRACE_CONCURRENCY=3, **one).audit_concurrency == 3
    assert Settings(LECTRACE_LLM_RPM=1000, LECTRACE_CONCURRENCY=4, **one).audit_concurrency == 4
    # Each model has its own quota, so two models double the budget.
    two = {"GEMINI_MODEL": "main", "GEMINI_FALLBACK_MODELS": "backup,main"}
    assert Settings(LECTRACE_LLM_RPM=10, LECTRACE_CONCURRENCY=3, **two).audit_concurrency == 2


def test_a_repeated_picture_is_read_once(rt_nollm):
    from lectrace.ingest.parsers import Unit
    from lectrace.ingest.vision import describe_units

    pic = _picture_bytes()
    units = [Unit(i, "slide", f"Slide {i}", "Heaps", "text", images=[("image/png", pic)]) for i in (1, 2, 3)]
    reading = LLMResponse(text='{"teaching": true, "description": "A max-heap with root 20."}')
    client, backend = _client(rt_nollm.db, [reading])
    report = describe_units(client, units, context="Lecture 8", trace=Trace())
    assert len(backend.requests) == 1 and report.pictures == 3 and report.read == 3
    assert all("root 20" in u.text for u in units)


# --------------------------------------------------------------------------- robust uploads


def _deck_with_fill_and_decorative(tmp_path):
    """Slide 1: text plus a shape filled with a picture (how Canva places images).
    Slide 2: only a picture marked decorative. Slide 3: blank."""
    import io

    from lxml import etree
    from pptx import Presentation
    from pptx.util import Inches

    prs = Presentation()
    blank = prs.slide_layouts[6]
    s1 = prs.slides.add_slide(blank)
    s1.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1)).text_frame.text = "Working memory holds 4 items"
    box = s1.shapes.add_shape(1, Inches(1), Inches(3), Inches(3), Inches(2))
    _part, rid = s1.part.get_or_add_image_part(io.BytesIO(_picture_bytes()))
    a = "http://schemas.openxmlformats.org/drawingml/2006/main"
    r = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    sppr = box._element.spPr
    for child in list(sppr):
        if child.tag.endswith("solidFill") or child.tag.endswith("noFill"):
            sppr.remove(child)
    fill = etree.SubElement(sppr, f"{{{a}}}blipFill")
    etree.SubElement(fill, f"{{{a}}}blip").set(f"{{{r}}}embed", rid)
    sppr.insert(2, fill)

    s2 = prs.slides.add_slide(blank)
    pic = s2.shapes.add_picture(io.BytesIO(_picture_bytes("JPEG")), Inches(1), Inches(1))
    ext_lst = etree.SubElement(pic._element.nvPicPr.cNvPr, f"{{{a}}}extLst")
    ext = etree.SubElement(ext_lst, f"{{{a}}}ext", uri="{C183D7F6-B498-43B3-948B-1728B52AA6E4}")
    etree.SubElement(ext, "{http://schemas.microsoft.com/office/drawing/2017/decorative}decorative", val="1")

    prs.slides.add_slide(blank)
    path = tmp_path / "deck.pptx"
    prs.save(path)
    return path


def test_pptx_reads_picture_fills_and_skips_decorative_and_blank_slides(tmp_path):
    from lectrace.ingest.parsers import parse_lecture_file

    doc = parse_lecture_file(_deck_with_fill_and_decorative(tmp_path))
    assert [u.no for u in doc.units] == [1]
    assert "Working memory" in doc.units[0].text and len(doc.units[0].images) == 1  # the filled shape's picture
    assert not doc.warnings  # nothing went wrong, so nothing is shown in red
    assert any("decorative" in n and "2" in n for n in doc.notes)
    assert any("blank" in n and "3" in n for n in doc.notes)


def test_shows_templates_and_macro_files_open_like_pptx(tmp_path):
    import zipfile

    from lectrace.ingest.parsers import parse_lecture_file

    src = _deck_with_fill_and_decorative(tmp_path)
    for ext, ctype in [(".ppsx", "slideshow"), (".potx", "template")]:
        dst = tmp_path / f"deck{ext}"
        with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w") as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename == "[Content_Types].xml":
                    data = data.replace(b"presentationml.presentation.main", f"presentationml.{ctype}.main".encode())
                zout.writestr(item, data)
        assert "Working memory" in parse_lecture_file(dst).units[0].text


def test_word_content_controls_and_equations_are_read(tmp_path):
    import docx
    from lxml import etree

    from lectrace.ingest.parsers import parse_lecture_file

    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    m = "http://schemas.openxmlformats.org/officeDocument/2006/math"
    d = docx.Document()
    d.add_heading("Attention", level=1)
    para = d.add_paragraph("Selective attention filters input.")
    body = para._p.getparent()
    sdt = etree.SubElement(body, f"{{{w}}}sdt")
    content = etree.SubElement(sdt, f"{{{w}}}sdtContent")
    content.append(para._p)  # move the paragraph inside a content control
    body.insert(2, sdt)
    eq = d.add_paragraph()._p
    omath = etree.SubElement(eq, f"{{{m}}}oMath")
    etree.SubElement(etree.SubElement(omath, f"{{{m}}}r"), f"{{{m}}}t").text = "C = 7 ± 2"
    path = tmp_path / "notes.docx"
    d.save(path)
    text = "\n".join(u.text for u in parse_lecture_file(path, kind="notes").units)
    assert "Selective attention filters input." in text and "C = 7 ± 2" in text


def test_pictures_upload_as_lectures_and_old_formats_get_a_clear_message(tmp_path):
    from lectrace.ingest.parsers import ParseError, parse_lecture_file

    photo = tmp_path / "board.jpg"
    photo.write_bytes(_picture_bytes("JPEG"))
    doc = parse_lecture_file(photo)
    assert len(doc.units) == 1 and doc.units[0].images and doc.parser == "image"

    old = tmp_path / "deck.ppt"
    old.write_bytes(b"\xd0\xcf\x11\xe0" + b"\x00" * 100)
    with pytest.raises(ParseError, match=r"save it as \.pptx"):
        parse_lecture_file(old)
    renamed = tmp_path / "renamed.pptx"
    renamed.write_bytes(b"\xd0\xcf\x11\xe0" + b"\x00" * 100)
    with pytest.raises(ParseError, match="old-format Office file"):
        parse_lecture_file(renamed)
