"""Input rules added on top of the basic field checks, the paid-tier guard, and fix targets."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from lectrace.agents.schemas import BloomFinding, Check, FixInfo
from lectrace.api import create_app
from lectrace.knowledge.embeddings import HashEmbedder
from lectrace.pipeline.judge import fix_target_check

from .conftest import make_settings
from .fakes import SimModel

LECTURE = b"Stacks are last-in first-out structures. Push adds an item and pop removes the newest item."
PAPER = "Q1. Explain how a stack works when items are pushed and popped. [5 marks]\nQ2. Describe the pop operation on a stack. [5 marks]"


def _client(tmp_path, **over):
    app = create_app(make_settings(tmp_path, **over), backend=SimModel(), embedder=HashEmbedder(), inline_jobs=True)
    return TestClient(app)


@pytest.fixture
def client(tmp_path):
    with _client(tmp_path) as c:
        yield c


def _course(c, code="CS-201", term="Fall 2026") -> int:
    r = c.post("/api/courses", json={"code": code, "title": "Data structures", "term": term})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _lecture(c, cid, number, week, name="l.txt"):
    return c.post(f"/api/courses/{cid}/lectures", data={"number": number, "week": week}, files={"file": (name, LECTURE)})


def _paper(c, cid, week=6):
    r = c.post(f"/api/courses/{cid}/papers", data={"title": "Midterm", "week": week, "text": PAPER})
    assert r.status_code == 201, r.text
    return r.json()


# --------------------------------------------------------------------------- courses


def test_duplicate_course_code_and_term_is_refused(client):
    _course(client)
    r = client.post("/api/courses", json={"code": "cs-201", "title": "Again", "term": "fall 2026"})
    assert r.status_code == 409 and "already exists" in r.json()["detail"]
    assert client.post("/api/courses", json={"code": "CS-201", "title": "Next run", "term": "Spring 2027"}).status_code == 201
    other = _course(client, code="CS-301")
    assert client.patch(f"/api/courses/{other}", json={"code": "CS-201"}).status_code == 409


def test_zero_expected_total_reads_as_unset(client):
    cid = _course(client)
    r = client.patch(f"/api/courses/{cid}", json={"rules": {"expected_total_marks": 0}})
    assert r.status_code == 200 and r.json()["rules"]["expected_total_marks"] is None
    assert client.patch(f"/api/courses/{cid}", json={"rules": {"expected_total_marks": -5}}).status_code == 422


# --------------------------------------------------------------------------- dates and weeks


def test_dates_must_be_plausible(client):
    cid = _course(client)
    r = client.post(f"/api/courses/{cid}/lectures", data={"number": 1, "week": 1, "date": "1066-10-14"},
                    files={"file": ("l.txt", LECTURE)})  # fmt: skip
    assert r.status_code == 422 and "between" in r.json()["detail"]
    lec = _lecture(client, cid, 1, 1).json()
    assert client.patch(f"/api/lectures/{lec['id']}", json={"date": "2999-01-01"}).status_code == 422
    paper = _paper(client, cid)
    assert client.patch(f"/api/papers/{paper['id']}", json={"date": "1900-01-01"}).status_code == 422
    assert client.patch(f"/api/papers/{paper['id']}", json={"date": "2026-10-20"}).status_code == 200


def test_files_of_one_lecture_share_a_week(client):
    cid = _course(client)
    first = _lecture(client, cid, 3, 2, "slides.txt")
    assert first.status_code == 201
    r = _lecture(client, cid, 3, 5, "notes.txt")
    assert r.status_code == 422 and "Week 2" in r.json()["detail"]
    second = _lecture(client, cid, 3, 2, "notes.txt").json()
    # Moving one file of the lecture to another week moves the whole lecture.
    assert client.patch(f"/api/lectures/{second['id']}", json={"week": 4}).status_code == 200
    weeks = {x["week"] for x in client.get(f"/api/courses/{cid}/lectures").json()}
    assert weeks == {4}
    # Renumbering a file into a lecture held in another week is refused.
    other = _lecture(client, cid, 7, 7, "l7.txt").json()
    r = client.patch(f"/api/lectures/{other['id']}", json={"number": 3})
    assert r.status_code == 422 and "Week 4" in r.json()["detail"]
    assert client.patch(f"/api/lectures/{other['id']}", json={"number": 3, "week": 4}).status_code == 200


def test_search_ignores_surrounding_spaces(client):
    cid = _course(client)
    assert client.get(f"/api/courses/{cid}/search", params={"q": "   a   "}).status_code == 422


def test_audit_needs_a_lecture_before_the_paper(client):
    cid = _course(client)
    _lecture(client, cid, 1, 5)
    paper = _paper(client, cid, week=2)
    qs = [{"label": q["label"], "text": q["text"]} for q in paper["questions"]]
    assert client.put(f"/api/papers/{paper['id']}/questions", json={"questions": qs}).status_code == 200
    r = client.post(f"/api/papers/{paper['id']}/audit")
    assert r.status_code == 400 and "first lecture is in Week 5" in r.json()["detail"]


# --------------------------------------------------------------------------- privacy


def test_real_papers_stay_off_the_model_until_paid_tier_is_confirmed(tmp_path):
    with _client(tmp_path, LECTRACE_GEMINI_PAID_TIER=False) as c:
        assert c.get("/api/health").json()["llm"]["paid_tier"] is False
        cid = _course(c)
        _lecture(c, cid, 1, 1)
        paper = _paper(c, cid)
        assert paper["parsed_by"] != "llm"
        assert any("paid tier" in w for w in paper["parse_warnings"])
        assert paper["readiness"]["private_model"] is False
        qs = [{"label": q["label"], "text": q["text"]} for q in paper["questions"]]
        assert c.put(f"/api/papers/{paper['id']}/questions", json={"questions": qs}).status_code == 200
        r = c.post(f"/api/papers/{paper['id']}/audit")
        assert r.status_code == 400 and "LECTRACE_GEMINI_PAID_TIER" in r.json()["detail"]
        qid = c.get(f"/api/papers/{paper['id']}").json()["questions"][0]["id"]
        assert c.post(f"/api/questions/{qid}/reaudit").status_code == 400
        assert c.post(f"/api/questions/{qid}/edit", json={"text": "Describe the push operation on a stack."}).status_code == 400


# --------------------------------------------------------------------------- fix targets


def _bloom_check() -> Check:
    return Check(key="bloom_clo", title="Bloom level and CLO", status="pass", summary="Analyze, matches CLO-2.")


def test_rewrite_that_drifts_to_another_clo_fails():
    b = BloomFinding(level="Analyze", confidence=0.9, clo_code="CLO-3", clo_fit="strong")
    out = fix_target_check(_bloom_check(), b, FixInfo(attempt=1, can_fix=True, target_bloom="Analyze", target_clo="CLO-2"))
    assert out.status == "fail" and "CLO-2" in out.summary


def test_rewrite_bloom_shift_fails_only_when_sure():
    fix = FixInfo(attempt=1, can_fix=True, target_bloom="Analyze", target_clo="CLO-2")
    sure = BloomFinding(level="Remember", confidence=0.9, clo_code="CLO-2", clo_fit="strong")
    unsure = BloomFinding(level="Apply", confidence=0.5, clo_code="CLO-2", clo_fit="strong")
    assert fix_target_check(_bloom_check(), sure, fix).status == "fail"
    assert fix_target_check(_bloom_check(), unsure, fix).status == "warn"
    kept = BloomFinding(level="Analyze", confidence=0.9, clo_code="CLO-2", clo_fit="strong")
    assert fix_target_check(_bloom_check(), kept, fix).status == "pass"


# --------------------------------------------------------------------------- question wording and lists


def test_text_that_is_not_a_question_is_named():
    from lectrace.paper.checks import text_problems

    assert text_problems("Explain how a stack works when items are pushed and popped.") == []
    assert text_problems("Which of these structures is last-in first-out?") == []
    note = "Removed un-taught statistical calculations (Cohen's d). Replaced with an analysis of effect sizes."
    assert "note about a change" in text_problems(note)[0]
    assert "instructions" in text_problems("Attempt all questions. Time allowed: 3 hours.")[0]
    assert "too short" in text_problems("Page 2 of 4")[0]
    assert "header or footer" in text_problems("Explain the pop operation. Page 3 of 5 Turn over")[0]
    assert "does not ask" in text_problems("The role of stacks in compilers today.")[0]


def test_question_list_gaps_and_marks():
    from lectrace.paper.checks import question_list_issues

    qs = [{"label": lab, "text": "Explain this part of the topic.", "marks": m} for lab, m in [("Q1(a)", 3), ("Q1(c)", 2), ("Q2", 5), ("Q4", 5)]]
    issues = {i["key"]: i for i in question_list_issues(qs, 20)}
    assert issues["numbering"]["labels"] == ["Q3", "Q1(b)"]
    assert "15 marks" in issues["marks_total"]["message"] and "20" in issues["marks_total"]["message"]
    whole = [{"label": f"Q{i}", "text": "Explain this part of the topic.", "marks": 5} for i in (1, 2, 3, 4)]
    assert question_list_issues(whole, 20) == []


def test_topic_check_flags_a_rewrite_that_changes_subject():
    from types import SimpleNamespace

    from lectrace.pipeline.judge import topic_check

    ctx = SimpleNamespace(index=SimpleNamespace(embedder=HashEmbedder()))
    original = "Explain how a stack works when items are pushed and popped."
    assert topic_check(ctx, original, "Explain how a stack behaves when items are pushed onto it and popped off.").status == "pass"
    drift = topic_check(ctx, original, "Describe how a hash table resolves collisions with chaining.")
    assert drift.status == "warn" and "different topic" in drift.summary
    note = topic_check(ctx, original, "Removed the push example and replaced it with a pop-only question.")
    assert note.status == "warn" and "note about a change" in note.summary


def test_paper_lists_question_issues_and_stays_closed_until_checked(client):
    cid = _course(client)
    assert _lecture(client, cid, 1, 1).status_code == 201
    text = "Q1. Explain how a stack works when items are pushed and popped. [5 marks]\nQ3. Describe the pop operation on a stack. [5 marks]"
    r = client.post(f"/api/courses/{cid}/papers", data={"title": "Midterm", "week": 6, "text": text, "total_marks": 20})
    assert r.status_code == 201, r.text
    paper = r.json()
    keys = {i["key"] for i in paper["question_issues"]}
    assert "numbering" in keys and "Q2" in next(i for i in paper["question_issues"] if i["key"] == "numbering")["message"]
    assert paper["export_check"]["ready"] is False
    assert paper["export_check"]["blockers"][0]["message"] == "The paper has not been checked yet."
    r = client.get(f"/api/papers/{paper['id']}/export/paper")
    assert r.status_code == 409 and "not been checked" in r.json()["detail"]


def test_an_edit_that_is_not_a_question_is_refused(client):
    cid = _course(client)
    _lecture(client, cid, 1, 1)
    paper = _paper(client, cid)
    qid = paper["questions"][0]["id"]
    r = client.post(f"/api/questions/{qid}/edit", json={"text": "Changed the wording to mention pop."})
    assert r.status_code == 422 and "note about a change" in r.json()["detail"]
