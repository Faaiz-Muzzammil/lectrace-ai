"""The HTTP surface: validation, uploads, the audit run, teacher review, exports."""

from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient

from lectrace.api import create_app
from lectrace.knowledge.embeddings import HashEmbedder
from lectrace.sample.build import build_files

from .conftest import make_settings
from .fakes import SimModel


@pytest.fixture
def client(tmp_path):
    app = create_app(make_settings(tmp_path), backend=SimModel(), embedder=HashEmbedder(), inline_jobs=True)
    with TestClient(app) as c:
        yield c


@pytest.fixture
def client_nollm(tmp_path):
    app = create_app(make_settings(tmp_path), backend=None, embedder=HashEmbedder(), inline_jobs=True)
    with TestClient(app) as c:
        yield c


@pytest.fixture
def files(tmp_path):
    return build_files(tmp_path / "files")


def _course(client) -> int:
    r = client.post("/api/courses", json={"code": " GAI-301 ", "title": "Generative AI"})
    assert r.status_code == 201, r.text
    assert r.json()["code"] == "GAI-301"
    return r.json()["id"]


def _upload(client, cid, path, number, week, kind="slides"):
    with path.open("rb") as fh:
        return client.post(
            f"/api/courses/{cid}/lectures",
            data={"number": number, "week": week, "kind": kind},
            files={"file": (path.name, fh)},
        )


# --------------------------------------------------------------------------- validation


def test_health_reports_missing_key(client_nollm):
    h = client_nollm.get("/api/health").json()
    assert h["ok"] and h["llm"]["configured"] is False
    assert ".pptx" in h["limits"]["lecture_types"]


def test_course_validation(client):
    assert client.post("/api/courses", json={"code": "", "title": "x"}).status_code == 422
    r = client.post("/api/courses", json={"code": "X" * 40, "title": "x"})
    assert r.status_code == 422 and "code" in r.json()["fields"]
    assert client.get("/api/courses/999").status_code == 404


def test_clo_validation(client):
    cid = _course(client)
    ok = client.put(f"/api/courses/{cid}/clos", json={"clos": [
        {"code": "clo 1", "description": "Describe structures", "bloom_level": "C2", "plo_code": "plo1"},
        {"code": "CLO-2", "description": "Apply algorithms", "bloom_level": "apply"},
    ]})  # fmt: skip
    assert ok.status_code == 200, ok.text
    assert [(c["code"], c["bloom_level"], c["plo_code"]) for c in ok.json()] == [("CLO-1", "Understand", "PLO-1"), ("CLO-2", "Apply", "")]
    dup = client.put(f"/api/courses/{cid}/clos", json={"clos": [
        {"code": "CLO-1", "description": "aaa", "bloom_level": "Apply"},
        {"code": "clo1", "description": "bbb", "bloom_level": "Apply"},
    ]})  # fmt: skip
    assert dup.status_code == 422 and "unique" in dup.json()["detail"]
    bad = client.put(f"/api/courses/{cid}/clos", json={"clos": [{"code": "CLO-1", "description": "aaa", "bloom_level": "Ponder"}]})
    assert bad.status_code == 422


def test_rules_validation(client):
    cid = _course(client)
    r = client.patch(f"/api/courses/{cid}", json={"rules": {"max_lower_order_pct": 140}})
    assert r.status_code == 422
    r = client.patch(f"/api/courses/{cid}", json={"rules": {"max_lower_order_pct": 40, "bloom_alignment": "exact"}})
    assert r.status_code == 200 and r.json()["rules"]["bloom_alignment"] == "exact"


def test_upload_rejects_bad_files(client, files, tmp_path):
    cid = _course(client)
    r = client.post(f"/api/courses/{cid}/lectures", data={"number": 1, "week": 1}, files={"file": ("virus.exe", b"MZ")})
    assert r.status_code == 415
    r = client.post(f"/api/courses/{cid}/lectures", data={"number": 1, "week": 1}, files={"file": ("old.ppt", b"x")})
    assert r.status_code == 415 and ".pptx" in r.json()["detail"]
    r = client.post(f"/api/courses/{cid}/lectures", data={"number": 1, "week": 1}, files={"file": ("empty.pdf", b"")})
    assert r.status_code == 400
    r = client.post(f"/api/courses/{cid}/lectures", data={"number": 1, "week": 99}, files={"file": ("a.txt", b"hello world")})
    assert r.status_code == 422
    # Right extension, wrong content: accepted for processing, then reported as unreadable.
    r = client.post(f"/api/courses/{cid}/lectures", data={"number": 1, "week": 1}, files={"file": ("fake.pptx", b"not a zip at all")})
    assert r.status_code == 201 and r.json()["status"] == "error" and "not a valid .pptx" in r.json()["error"]
    # Path tricks in the filename never reach the filesystem.
    r = client.post(f"/api/courses/{cid}/lectures", data={"number": 2, "week": 1}, files={"file": ("..\\..\\evil.txt", b"Stacks are LIFO structures used widely.")})
    assert r.status_code == 201 and r.json()["filename"] == "evil.txt" and r.json()["status"] == "ready"


def test_upload_size_limit(tmp_path):
    app = create_app(make_settings(tmp_path, LECTRACE_MAX_UPLOAD_MB=1), backend=SimModel(), embedder=HashEmbedder(), inline_jobs=True)
    with TestClient(app) as c:
        cid = _course(c)
        r = c.post(f"/api/courses/{cid}/lectures", data={"number": 1, "week": 1}, files={"file": ("big.txt", b"a" * (1024 * 1024 + 10))})
        assert r.status_code == 413


def test_lecture_lifecycle(client, files):
    cid = _course(client)
    r = _upload(client, cid, files["L10"], 6, 6)
    assert r.status_code == 201 and r.json()["status"] == "ready" and r.json()["unit_count"] == 10
    lid = r.json()["id"]
    second = _upload(client, cid, files["L7-transcript"], 6, 6)
    assert second.json()["ref_prefix"] == "L6b" and second.json()["kind"] == "transcript"

    p = client.get(f"/api/courses/{cid}/passages/L6-S8").json()
    assert p["label"] == "Lecture 6 · Slide 8" and p["week"] == 6

    hits = client.get(f"/api/courses/{cid}/search", params={"q": "cold-start problem new student no interaction history"}).json()
    assert any(h["ref"] == "L6-S8" for h in hits)
    assert client.get(f"/api/courses/{cid}/search", params={"q": "cold start", "max_week": 5}).json() == []

    # Moving the lecture changes week and reference names everywhere.
    r = client.patch(f"/api/lectures/{lid}", json={"number": 7, "week": 9})
    assert r.status_code == 200 and r.json()["ref_prefix"] == "L7"
    assert client.get(f"/api/courses/{cid}/passages/L6-S8").status_code == 404
    assert client.get(f"/api/courses/{cid}/passages/L7-S8").json()["week"] == 9
    early = client.get(f"/api/courses/{cid}/search", params={"q": "cold-start problem new student", "max_week": 8}).json()
    assert all(not h["ref"].startswith("L7-") for h in early)  # only the Week 6 transcript is in range

    assert client.delete(f"/api/lectures/{lid}").status_code == 204
    assert client.get(f"/api/courses/{cid}/passages/L7-S8").status_code == 404


def test_attestation_validation(client):
    cid = _course(client)
    assert client.post(f"/api/courses/{cid}/attestations", json={"kind": "verbal", "concept": "Limits"}).status_code == 422
    r = client.post(f"/api/courses/{cid}/attestations", json={"kind": "verbal", "concept": "Bloom's two sigma problem", "week": 4, "note": "Whiteboard"})
    assert r.status_code == 201 and r.json()["ref"].startswith("V")
    assert client.post(f"/api/courses/{cid}/attestations", json={"kind": "verbal", "concept": "bloom's two sigma problem", "week": 4}).status_code == 409
    p = client.get(f"/api/courses/{cid}/passages/{r.json()['ref']}").json()
    assert p["source"] == "attested" and "covered verbally" in p["text"]
    assert client.delete(f"/api/attestations/{r.json()['id']}").status_code == 204


def test_paper_needs_model_only_for_audit(client_nollm, files):
    cid = _course(client_nollm)
    _upload(client_nollm, cid, files["L1"], 1, 1)
    with files["paper"].open("rb") as fh:
        r = client_nollm.post(f"/api/courses/{cid}/papers", data={"title": "Midterm", "week": 9}, files={"file": ("mid.docx", fh)})
    assert r.status_code == 201, r.text
    paper = r.json()
    assert paper["parsed_by"] == "rules" and len(paper["questions"]) == 6
    assert paper["questions"][3]["marks"] == 5 and paper["questions"][3]["declared_clo"] == "CLO-1"
    assert "pooled standard deviation" in paper["questions"][3]["text"] and "[5 marks]" not in paper["questions"][3]["text"]
    r = client_nollm.post(f"/api/papers/{paper['id']}/audit")
    assert r.status_code == 503 and "GEMINI_API_KEY" in r.json()["detail"]


def test_paper_validation(client):
    cid = _course(client)
    assert client.post(f"/api/courses/{cid}/papers", data={"title": "Quiz", "week": 3}).status_code == 422
    assert client.post(f"/api/courses/{cid}/papers", data={"title": "Quiz", "week": 3, "text": "too short"}).status_code == 400
    r = client.post(f"/api/courses/{cid}/papers", data={"title": "Quiz", "week": 3, "text": "Q1. Explain what a stack is. [5 marks]\nQ2. Explain what a queue is. [5 marks]"})
    assert r.status_code == 201
    pid = r.json()["id"]
    # Not confirmed yet, and no lectures: both block the audit with a clear reason.
    assert "Confirm the question list" in client.post(f"/api/papers/{pid}/audit").json()["detail"]
    bad = client.put(f"/api/papers/{pid}/questions", json={"questions": [{"label": "Q1", "text": "abc"}]})
    assert bad.status_code == 422
    dup = client.put(f"/api/papers/{pid}/questions", json={"questions": [
        {"label": "Q1", "text": "Explain what a stack is."}, {"label": "q1", "text": "Explain what a queue is."}]})  # fmt: skip
    assert dup.status_code == 422 and "unique" in dup.json()["detail"]
    ok = client.put(f"/api/papers/{pid}/questions", json={"questions": [
        {"label": "Q1", "text": "Explain what a stack is.", "marks": 5, "declared_bloom": "c2"}]})  # fmt: skip
    assert ok.status_code == 200 and ok.json()["questions"][0]["declared_bloom"] == "Understand"
    assert "Upload at least one lecture" in client.post(f"/api/papers/{pid}/audit").json()["detail"]


def test_outdated_sample_is_kept_as_an_ordinary_course(client):
    """When the sample subject changes, the old sample course stays (with anything done in it) and the new one installs."""
    old = client.post("/api/courses", json={"code": "OLD-100", "title": "An earlier sample"}).json()
    from lectrace.db import Course

    with client.app.state.rt.db.session() as s:
        s.get(Course, old["id"]).is_sample = 1
    r = client.post("/api/sample")
    assert r.status_code == 201 and r.json()["created"] and r.json()["course_id"] != old["id"]
    kept = client.get(f"/api/courses/{old['id']}").json()
    assert kept["is_sample"] is False and kept["code"] == "OLD-100"
    assert client.get(f"/api/courses/{r.json()['course_id']}").json()["code"] == "GAIE-801"


# --------------------------------------------------------------------------- the whole journey


def test_audit_review_and_export(client):
    r = client.post("/api/sample")
    assert r.status_code == 201 and r.json()["created"]
    cid = r.json()["course_id"]
    assert client.post("/api/sample").json() == {"course_id": cid, "created": False}

    course = client.get(f"/api/courses/{cid}").json()
    assert course["counts"]["files_ready"] == 22 and course["counts"]["lectures"] == 21
    pid = client.get(f"/api/courses/{cid}/papers").json()[0]["id"]

    run = client.post(f"/api/papers/{pid}/audit")
    assert run.status_code == 202, run.text
    run_id = run.json()["id"]
    done = client.get(f"/api/runs/{run_id}").json()
    assert done["status"] == "completed" and done["stats"]["questions_done"] == 6
    ev = client.get(f"/api/runs/{run_id}/events").json()["events"]
    assert ev and client.get(f"/api/runs/{run_id}/events", params={"after": ev[-1]["id"]}).json()["events"] == []

    graph = client.get(f"/api/courses/{cid}/graph").json()
    assert graph["status"] == "ready" and graph["graph"]["nodes"] and graph["assessments"][0]["week"] == 9

    paper = client.get(f"/api/papers/{pid}").json()
    q = {x["label"]: x for x in paper["questions"]}
    # Counted by the wording in the paper: Q4's passing rewrite does not count until it is approved.
    assert paper["verdicts"] == {"pass": 3, "flag": 0, "fail": 3, "error": 0, "unaudited": 0, "fixed": 0}
    assert q["Q4"]["suggested_audit_id"] == q["Q4"]["audits"][1]["id"]
    assert q["Q5"]["suggested_audit_id"] is None

    # Approve a passing question in its original wording.
    a1 = q["Q1"]["audits"][0]["id"]
    r = client.post(f"/api/questions/{q['Q1']['id']}/decision", json={"action": "approve", "audit_id": a1})
    assert r.status_code == 200 and r.json()["question"]["final_source"] == "original"

    # Approve the Fix agent's rewrite for Q4.
    r = client.post(f"/api/questions/{q['Q4']['id']}/decision", json={"action": "approve", "audit_id": q["Q4"]["suggested_audit_id"]})
    assert r.json()["question"]["final_source"] == "fix"
    assert r.json()["question"]["paper_verdict"] == "pass" and r.json()["question"]["fixed"] is True
    after_fix = client.get(f"/api/papers/{pid}").json()["verdicts"]
    assert after_fix["pass"] == 4 and after_fix["fail"] == 2 and after_fix["fixed"] == 1

    # A wording with open flags cannot be approved silently.
    a5 = q["Q5"]["audits"][0]["id"]
    r = client.post(f"/api/questions/{q['Q5']['id']}/decision", json={"action": "approve", "audit_id": a5})
    assert r.status_code == 409
    r = client.post(f"/api/questions/{q['Q5']['id']}/decision", json={"action": "approve", "audit_id": a5, "accept_open_flags": True, "note": "ok"})
    assert r.status_code == 422
    # Another question's audit id is rejected.
    assert client.post(f"/api/questions/{q['Q5']['id']}/decision", json={"action": "approve", "audit_id": a1}).status_code == 404

    # The teacher rewrites Q5 onto a taught topic; the edit is audited before it can be approved.
    r = client.post(f"/api/questions/{q['Q5']['id']}/edit", json={"text": "A student keeps confusing precision and recall. Design a revision activity for them that follows the personalization loop."})
    assert r.status_code == 202
    q5 = next(x for x in client.get(f"/api/papers/{pid}").json()["questions"] if x["label"] == "Q5")
    edit = q5["audits"][-1]
    # It is moved onto another topic, so it passes every fairness check but carries a note to confirm the topic.
    edit_checks = {c["key"]: c for c in edit["result"]["checks"]}
    assert edit["origin"] == "teacher_edit" and edit["verdict"] == "flag" and edit["attempt"] == 1
    assert edit_checks["topic"]["status"] == "warn" and "different topic" in edit_checks["topic"]["summary"]
    assert all(c["status"] == "pass" for k, c in edit_checks.items() if k != "topic")
    # A note about the change is not a question: it is refused before any model is called.
    r = client.post(f"/api/questions/{q5['id']}/edit", json={"text": "Removed the IRT calculation and replaced it with the personalization loop."})
    assert r.status_code == 422 and "note about a change" in r.json()["detail"]
    r = client.post(f"/api/questions/{q5['id']}/decision", json={"action": "approve", "audit_id": edit["id"]})
    assert r.json()["question"]["final_source"] == "teacher_edit"
    assert client.post(f"/api/questions/{q5['id']}/edit", json={"text": edit["text"]}).status_code == 409

    # Nothing has changed since the audit, so nothing is out of date.
    assert client.get(f"/api/papers/{pid}").json()["stale_questions"] == []

    # Q6: the teacher records that the topic was covered verbally, then re-audits.
    r = client.post(f"/api/courses/{cid}/attestations", json={"kind": "verbal", "concept": "Item response theory", "week": 5, "note": "Explained on the whiteboard alongside knowledge tracing."})
    assert r.status_code == 201
    assert client.get(f"/api/courses/{cid}").json()["graph_status"] == "stale"
    assert client.post(f"/api/questions/{q['Q6']['id']}/reaudit").status_code == 202
    q6 = next(x for x in client.get(f"/api/papers/{pid}").json()["questions"] if x["label"] == "Q6")
    again = q6["audits"][-1]
    checks = {c["key"]: c for c in again["result"]["checks"]}
    # The attestation takes effect in code, even though the scripted model never cites it.
    assert again["origin"] == "original" and again["verdict"] == "flag", checks
    assert checks["coverage"]["status"] == "pass" and "as you noted" in " ".join(checks["coverage"]["items"])
    assert checks["grounding"]["status"] == "warn" and "you said was covered" in checks["grounding"]["summary"]
    assert again["result"]["concepts"][0]["status"] == "attested"
    assert q6["suggested_audit_id"] == again["id"]
    r = client.post(f"/api/questions/{q6['id']}/decision", json={"action": "approve", "audit_id": again["id"]})
    assert r.status_code == 200  # no override needed once the teacher's word is on record
    assert client.get(f"/api/courses/{cid}").json()["graph_status"] == "ready"  # rebuilt before the re-audit
    # The attestation changed the course record: every other question's result is now out of date,
    # while the re-audited Q6 is current.
    after = client.get(f"/api/papers/{pid}").json()
    assert sorted(after["stale_questions"]) == ["Q1", "Q2", "Q3", "Q4", "Q5"]
    assert "Item response theory" in after["material_note"]

    # Before and after, while Q2 and Q3 still wait for a decision.
    ch = client.get(f"/api/papers/{pid}/changes").json()
    by = {c["label"]: c for c in ch["questions"]}
    assert ch["counts"] == {"fixed": 3, "not_passed": 0, "passed": 3, "not_checked": 0}
    assert by["Q2"]["outcome"] == "passed" and not by["Q2"]["approved"] and by["Q2"]["after_kind"] == "unchanged"

    # Export stays closed while questions wait for a decision.
    ready = client.get(f"/api/papers/{pid}").json()["export_check"]
    assert not ready["ready"] and [b["key"] for b in ready["blockers"]] == ["pending"]
    assert ready["blockers"][0]["labels"] == ["Q2", "Q3"]
    assert {w["key"] for w in ready["warnings"]} == {"stale"}  # the attestation changed the record after Q1, Q4, Q5
    r = client.get(f"/api/papers/{pid}/export/paper")
    assert r.status_code == 409 and "Q2 and Q3 are waiting for your decision" in r.json()["detail"]
    for label in ("Q2", "Q3"):
        x = next(y for y in client.get(f"/api/papers/{pid}").json()["questions"] if y["label"] == label)
        r = client.post(f"/api/questions/{x['id']}/decision", json={"action": "approve", "audit_id": x["audits"][0]["id"]})
        assert r.status_code == 200
    assert client.get(f"/api/papers/{pid}").json()["export_check"]["ready"] is True

    # Exports: print-ready PDFs by default.
    import docx
    import pymupdf
    from openpyxl import load_workbook

    def pdf_text(content: bytes) -> str:
        doc = pymupdf.open("pdf", content)
        # flags=0 spells out ligatures ("fi"), and joining the words undoes line wrapping.
        return " ".join(" ".join(pg.get_text("text", flags=0) for pg in doc).split())

    r = client.get(f"/api/papers/{pid}/export/paper")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert "revised.pdf" in r.headers["content-disposition"]
    text = pdf_text(r.content)
    assert not text.startswith("DRAFT")
    assert "small gap between step-based and human tutoring" in text  # approved fix is in
    assert "pooled standard deviation" not in text  # replaced wording is out
    assert "follows the personalization loop" in text  # teacher edit is in
    assert "item response theory" in text.lower()  # Q6 kept its original wording
    assert "Page 1 of" in text

    r = client.get(f"/api/papers/{pid}/export/report")
    assert "check-report.pdf" in r.headers["content-disposition"]
    report = pdf_text(r.content)
    assert "does not mean the topic was not taught" in report
    assert "Cohen's d with a pooled standard deviation" in report and "Lecture 7 · Slide 6" in report

    r = client.get(f"/api/papers/{pid}/export/obe")
    assert "outcomes-report.pdf" in r.headers["content-disposition"]
    obe = pdf_text(r.content)
    assert "Question mapping" in obe and "CLO-3" in obe and "PLO-3" in obe

    # The Word files and the spreadsheet are still there for anyone who needs to edit the data.
    r = client.get(f"/api/papers/{pid}/export/paper?format=docx")
    assert "revised.docx" in r.headers["content-disposition"]
    assert "small gap" in "\n".join(p.text for p in docx.Document(io.BytesIO(r.content)).paragraphs)
    assert client.get(f"/api/papers/{pid}/export/paper?format=xlsx").status_code == 400

    # Before and after: what passed, what did not, and what got fixed, with the word diff.
    ch = client.get(f"/api/papers/{pid}/changes").json()
    by = {c["label"]: c for c in ch["questions"]}
    assert ch["counts"] == {"fixed": 3, "not_passed": 0, "passed": 3, "not_checked": 0}
    assert by["Q2"]["outcome"] == "passed" and by["Q2"]["approved"]
    assert by["Q1"]["outcome"] == "passed" and by["Q1"]["ai"] == "not_needed" and not by["Q1"]["changed"]
    assert by["Q4"]["outcome"] == "fixed" and by["Q4"]["ai"] == "accepted" and by["Q4"]["after_kind"] == "approved"
    assert any(d["op"] == "ins" and "small gap" in d["text"] for d in by["Q4"]["diff"])
    assert any(d["op"] == "del" and "pooled standard deviation" in d["text"] for d in by["Q4"]["diff"])
    assert any(k["change"] == "fixed" for k in by["Q4"]["checks"])
    assert by["Q5"]["outcome"] == "fixed" and by["Q5"]["ai"] == "edited"
    assert by["Q6"]["outcome"] == "fixed" and not by["Q6"]["changed"]  # fixed by the attestation, same wording

    r = client.get(f"/api/papers/{pid}/export/changes")
    assert r.status_code == 200 and "before-and-after.pdf" in r.headers["content-disposition"]
    changes = pdf_text(r.content)
    assert "Before and after" in changes and "AI rewrite accepted" in changes and "Your own edit used" in changes
    assert "small gap between step-based and human tutoring" in changes and "pooled standard deviation" in changes
    r = client.get(f"/api/papers/{pid}/export/changes?format=docx")
    assert "before-and-after.docx" in r.headers["content-disposition"]
    assert client.get(f"/api/papers/{pid}/export/changes?format=xlsx").status_code == 400

    r = client.get(f"/api/papers/{pid}/export/obe?format=xlsx")
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames[:4] == ["Question mapping", "CLO summary", "Bloom summary", "Rule checks"]
    rows = list(wb["Question mapping"].iter_rows(values_only=True))
    assert rows[0][0] == "Question" and len(rows) == 7
    q4row = next(x for x in rows if x[0] == "Q4")
    assert q4row[2] == "CLO-1" and q4row[3] == "PLO-1" and q4row[4] == "Analyze" and q4row[10] == "Approved"

    # Reopen puts a question back to pending.
    r = client.post(f"/api/questions/{q['Q1']['id']}/decision", json={"action": "reopen"})
    assert r.json()["question"]["review_status"] == "pending"

    # Deleting the course removes everything.
    assert client.delete(f"/api/courses/{cid}").status_code == 204
    assert client.get(f"/api/papers/{pid}").status_code == 404


def test_reject_and_restore_a_rewrite(client):
    cid = client.post("/api/sample").json()["course_id"]
    pid = client.get(f"/api/courses/{cid}/papers").json()[0]["id"]
    assert client.post(f"/api/papers/{pid}/audit").status_code == 202
    q4 = next(x for x in client.get(f"/api/papers/{pid}").json()["questions"] if x["label"] == "Q4")
    original, rewrite = q4["audits"][0], q4["audits"][1]
    assert rewrite["origin"] == "fix" and q4["suggested_audit_id"] == rewrite["id"] and rewrite["rejected"] is False

    def decide(**body):
        return client.post(f"/api/questions/{q4['id']}/decision", json=body)

    # The original wording cannot be rejected, only edited.
    assert decide(action="reject", audit_id=original["id"]).status_code == 422
    assert decide(action="reject").status_code == 422

    # Rejecting the rewrite keeps the question open on its original wording, and stops suggesting it.
    r = decide(action="reject", audit_id=rewrite["id"], note="Changes what the question tests.")
    assert r.status_code == 200, r.text
    after = r.json()["question"]
    assert after["review_status"] == "pending" and after["suggested_audit_id"] is None
    assert after["effective_audit_id"] == original["id"] and after["audits"][1]["rejected"] is True
    change = next(c for c in client.get(f"/api/papers/{pid}/changes").json()["questions"] if c["label"] == "Q4")
    assert change["ai"] == "rejected" and change["after_kind"] == "unchanged"
    # A rejected rewrite with no wording chosen keeps the export closed, and says so by name.
    check = client.get(f"/api/papers/{pid}").json()["export_check"]
    rej = next(b for b in check["blockers"] if b["key"] == "rejected")
    assert not check["ready"] and rej["labels"] == ["Q4"] and "You rejected the AI rewrite of Q4" in rej["message"]
    r = client.get(f"/api/papers/{pid}/export/report")
    assert r.status_code == 409 and "rejected the AI rewrite of Q4" in r.json()["detail"]

    # A re-audit that produces the same rewrite again keeps it rejected.
    assert client.post(f"/api/questions/{q4['id']}/reaudit").status_code == 202
    again = next(x for x in client.get(f"/api/papers/{pid}").json()["questions"] if x["label"] == "Q4")
    same = [a for a in again["audits"] if a["text"].strip() == rewrite["text"].strip()]
    assert len(same) >= 2 and all(a["rejected"] for a in same) and again["suggested_audit_id"] is None

    # Restore brings it back as the suggestion; an approved rewrite must be reopened before it is rejected.
    r = decide(action="restore", audit_id=rewrite["id"])
    assert r.json()["question"]["suggested_audit_id"] is not None
    assert decide(action="approve", audit_id=rewrite["id"]).status_code == 200
    assert decide(action="reject", audit_id=rewrite["id"]).status_code == 409


def test_question_edits_keep_audits_of_untouched_questions(client):
    cid = client.post("/api/sample").json()["course_id"]
    pid = client.get(f"/api/courses/{cid}/papers").json()[0]["id"]
    client.post(f"/api/papers/{pid}/audit")
    paper = client.get(f"/api/papers/{pid}").json()
    body = [
        {"label": x["label"], "text": x["text"], "marks": x["marks"], "declared_clo": x["declared_clo"]}
        for x in paper["questions"]
    ]
    body[0]["text"] = "Analyse how the student model of an intelligent tutoring system decides which hint to give."
    body.pop()  # drop Q6
    r = client.put(f"/api/papers/{pid}/questions", json={"questions": body})
    assert r.status_code == 200, r.text
    after = {x["label"]: x for x in r.json()["questions"]}
    assert "Q6" not in after and after["Q1"]["audits"] == [] and len(after["Q2"]["audits"]) == 1
    unknown = client.put(f"/api/papers/{pid}/questions", json={"questions": [{**body[0], "declared_clo": "CLO-9"}]})
    assert unknown.status_code == 422 and "CLO-9" in unknown.json()["detail"]


def test_week_change_and_rules_change_mark_results_out_of_date(client):
    cid = client.post("/api/sample").json()["course_id"]
    pid = client.get(f"/api/courses/{cid}/papers").json()[0]["id"]
    client.post(f"/api/papers/{pid}/audit")
    assert client.get(f"/api/papers/{pid}").json()["stale_questions"] == []
    # Editing only the course title changes nothing an audit depends on.
    client.patch(f"/api/courses/{cid}", json={"title": "DSA"})
    assert client.get(f"/api/papers/{pid}").json()["stale_questions"] == []
    client.patch(f"/api/papers/{pid}", json={"week": 10})
    paper = client.get(f"/api/papers/{pid}").json()
    assert len(paper["stale_questions"]) == 6 and paper["stale_count"] == 6
    assert all(a["stale"] for q in paper["questions"] for a in q["audits"])
    client.patch(f"/api/papers/{pid}", json={"week": 9})
    assert client.get(f"/api/papers/{pid}").json()["stale_questions"] == []
    client.patch(f"/api/courses/{cid}", json={"rules": {"max_lower_order_pct": 10}})
    assert len(client.get(f"/api/papers/{pid}").json()["stale_questions"]) == 6
    client.post(f"/api/papers/{pid}/audit")
    assert client.get(f"/api/papers/{pid}").json()["stale_questions"] == []


def test_existing_database_gains_new_columns(tmp_path):
    """A database made by an earlier version is upgraded in place on start-up."""
    import sqlite3

    from lectrace.db import Course, Database

    path = tmp_path / "old.sqlite3"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE courses (id INTEGER PRIMARY KEY, code VARCHAR(32), title VARCHAR(200))")
    con.execute("INSERT INTO courses (id, code, title) VALUES (1, 'CS-1', 'Old course')")
    con.commit()
    con.close()
    db = Database(path)
    cols = {r[1] for r in sqlite3.connect(path).execute("PRAGMA table_info(courses)")}
    assert {"material_version", "rules", "graph_status", "is_sample"} <= cols
    with db.session() as s:
        c = s.get(Course, 1)
        assert c.title == "Old course" and c.material_version == 0 and c.rules == {} and c.graph_status == "none"
    assert db.upgrade() == []  # idempotent
    db.dispose()


def test_cancel_stops_a_run_while_a_model_call_hangs(tmp_path):
    """A cancel must not wait for a slow or overloaded model call to come back."""
    import threading
    import time

    release = threading.Event()

    class Hanging(SimModel):
        def complete(self, req):
            release.wait(30)  # an overloaded model that answers very late
            return super().complete(req)

    app = create_app(make_settings(tmp_path), backend=Hanging(), embedder=HashEmbedder(), inline_jobs=False)
    try:
        with TestClient(app) as c:
            cid = c.post("/api/sample").json()["course_id"]
            pid = c.get(f"/api/courses/{cid}/papers").json()[0]["id"]
            run_id = c.post(f"/api/papers/{pid}/audit").json()["id"]
            for _ in range(100):  # wait until it is inside a model call
                if c.get(f"/api/runs/{run_id}").json()["status"] == "running":
                    break
                time.sleep(0.05)
            time.sleep(0.5)
            started = time.monotonic()
            assert c.post(f"/api/runs/{run_id}/cancel").status_code == 200
            status = ""
            while time.monotonic() - started < 10:
                status = c.get(f"/api/runs/{run_id}").json()["status"]
                if status != "running":
                    break
                time.sleep(0.1)
            assert status == "cancelled" and time.monotonic() - started < 3
    finally:
        release.set()


def test_cancel_ends_a_queued_run_at_once(client):
    cid = client.post("/api/sample").json()["course_id"]
    pid = client.get(f"/api/courses/{cid}/papers").json()[0]["id"]
    from lectrace.db import AuditRun

    rt = client.app.state.rt if hasattr(client.app.state, "rt") else None
    assert rt is not None
    with rt.db.session() as s:
        run = AuditRun(course_id=cid, paper_id=pid, kind="paper", status="queued", model="m", stats={})
        s.add(run)
        s.flush()
        run_id = run.id
    r = client.post(f"/api/runs/{run_id}/cancel")
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    from lectrace import services

    services.run_paper_audit(rt, run_id)  # the worker's turn comes: it leaves the run alone
    assert client.get(f"/api/runs/{run_id}").json()["status"] == "cancelled"
