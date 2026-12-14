"""End to end: sample course in, audited and repaired paper out, through the real graphs."""

from __future__ import annotations

from sqlalchemy import select

from lectrace.agents.schemas import QuestionAuditResult
from lectrace.db import AuditRun, Course, Lecture, Paper, Question, RunEvent
from lectrace.services import effective_audit, paper_summary, run_graph_build, run_paper_audit, suggested_audit


def _start_run(rt, course_id, kind="paper"):
    with rt.db.session() as s:
        paper = s.scalars(select(Paper).where(Paper.course_id == course_id)).first()
        run = AuditRun(course_id=course_id, paper_id=paper.id if kind == "paper" else None, kind=kind)
        s.add(run)
        s.flush()
        return run.id, paper.id


def _results(rt, paper_id) -> dict[str, list[QuestionAuditResult]]:
    out = {}
    with rt.db.session() as s:
        for q in s.scalars(select(Question).where(Question.paper_id == paper_id).order_by(Question.position)):
            out[q.label] = [QuestionAuditResult.model_validate(a.result) for a in q.audits if a.verdict != "error"]
    return out


def test_sample_ingests_every_format(rt, sample):
    with rt.db.session() as s:
        lectures = list(s.scalars(select(Lecture).where(Lecture.course_id == sample).order_by(Lecture.number, Lecture.id)))
        assert len(lectures) == 22  # 21 lectures, and a class recording transcript for Lecture 7
        assert all(lec.status == "ready" for lec in lectures), [(lec.filename, lec.error) for lec in lectures]
        by_prefix = {lec.ref_prefix: lec for lec in lectures}
        assert by_prefix["L5"].unit_count == 10 and by_prefix["L5"].parser == "python-pptx"
        assert by_prefix["L7"].parser == "pymupdf" and by_prefix["L7"].unit_count == 8
        assert by_prefix["L7b"].kind == "transcript" and by_prefix["L7b"].parser == "transcript"
        assert by_prefix["L16"].week == 11 and by_prefix["L13"].week == 8
    p = rt.index.get(sample, "L7-S6")
    assert p is not None and p.label == "Lecture 7 · Slide 6" and p.week == 4
    assert "Step-based tutoring systems nearly match human tutors" in p.text


def test_graph_build(rt, sample):
    run_id, _ = _start_run(rt, sample, kind="graph")
    run_graph_build(rt, run_id)
    with rt.db.session() as s:
        run = s.get(AuditRun, run_id)
        course = s.get(Course, sample)
        assert run.status == "completed", run.error
        assert course.graph_status == "ready"
        names = {n["name"]: n for n in course.graph["nodes"]}
        assert names["Does it work? VanLehn's meta-analysis"]["first_week"] == 4
        assert names["Case: Jill Watson at Georgia Tech"]["first_week"] == 11
        assert all(n["refs"] for n in course.graph["nodes"])
        assert any(e["to"] == "how-tutoring-model-teache" for e in course.graph["edges"])


def test_full_audit_finds_planted_gaps_and_repairs(rt, sample, sim):
    run_id, paper_id = _start_run(rt, sample)
    run_paper_audit(rt, run_id)

    with rt.db.session() as s:
        run = s.get(AuditRun, run_id)
        assert run.status == "completed", run.error
        assert run.stats["questions_done"] == 6
        assert s.get(Course, sample).graph_status == "ready"  # built on demand
        events = list(s.scalars(select(RunEvent).where(RunEvent.run_id == run_id)))
        assert {e.agent for e in events} >= {"concept", "coverage", "answer", "verifier", "bloom", "fix", "pipeline"}

    res = _results(rt, paper_id)

    for label in ("Q1", "Q2", "Q3"):
        assert [r.verdict for r in res[label]] == ["pass"], (label, res[label][0].checks)

    # Q4: prerequisite gap, repaired on the first rewrite, and the rewrite was re-audited.
    q4 = res["Q4"]
    assert q4[0].verdict == "fail"
    assert q4[0].check("prerequisites").status == "fail"
    assert "Cohen's d with a pooled standard deviation" in q4[0].check("prerequisites").summary
    assert q4[0].check("coverage").status == "pass"
    assert len(q4) == 2 and q4[1].origin == "fix" and q4[1].verdict == "pass"
    assert "small gap between step-based and human tutoring" in q4[1].text
    assert q4[1].fix is not None and q4[1].fix.citations[0].ref == "L7-S6"
    assert q4[1].fix.target_clo == "CLO-1" and q4[1].fix.target_bloom == "Analyze"
    assert all(c.status != "fail" for c in q4[1].checks)

    # Q5: virtual learning assistants are first taught in Week 11, after the Week 9 exam.
    # Timing fails; coverage itself is fine.
    q5 = res["Q5"]
    assert q5[-1].verdict == "fail" and len(q5) == 1
    assert q5[0].check("timing").status == "fail"
    assert "Week 11" in q5[0].check("timing").summary
    assert q5[0].check("coverage").status == "pass"
    vla = q5[0].concepts[0]
    assert vla.status == "taught_later" and vla.first_week == 11
    assert any("no faithful rewrite" in n for n in q5[0].notes)

    # Q6: nothing in any lecture. Wording must stay careful.
    q6 = res["Q6"]
    assert q6[0].verdict == "fail" and q6[0].check("coverage").status == "fail"
    text = " ".join(c.summary + " ".join(c.items) for c in q6[0].checks).lower()
    assert "not found in your lectures" in text or "not found in your uploaded lectures" in text
    assert "not taught" not in text and "wasn't taught" not in text

    # Every surviving citation points at a real passage inside the window and quotes it.
    for label, history in res.items():
        for r in history:
            for step in r.answer.steps:
                for c in step.citations:
                    assert c.status == "verified" and c.week <= 9 and c.quote_match >= 88, (label, c)

    with rt.db.session() as s:
        paper = s.get(Paper, paper_id)
        q4row = next(q for q in paper.questions if q.label == "Q4")
        assert suggested_audit(q4row).origin == "fix"
        assert effective_audit(q4row).origin == "fix"
        q5row = next(q for q in paper.questions if q.label == "Q5")
        assert suggested_audit(q5row) is None
        summary = paper_summary(paper.course, paper)
        assert summary["stated_total_marks"] == 30
        assert {c["key"]: c["status"] for c in summary["checks"]}["total_marks"] == "pass"


def test_bad_fix_is_caught_by_reaudit_and_capped(rt, sample):
    """A rewrite that still needs the missing prerequisite must not be accepted, and attempts stop at the limit."""
    rt.llm.backend.mistakes.add("bad_fix")
    run_id, paper_id = _start_run(rt, sample)
    run_paper_audit(rt, run_id)
    q4 = _results(rt, paper_id)["Q4"]
    # original + exactly max_fix_attempts (2) rewrites, every one re-audited and rejected
    assert [r.verdict for r in q4] == ["fail", "fail", "fail"], [r.verdict for r in q4]
    assert [r.origin for r in q4] == ["original", "fix", "fix"]
    assert all(r.check("prerequisites").status == "fail" for r in q4)
    assert any("needs the teacher" in n for n in q4[-1].notes)
    with rt.db.session() as s:
        q = s.scalars(select(Question).where(Question.paper_id == paper_id, Question.label == "Q4")).one()
        assert suggested_audit(q) is None


def test_invented_reference_never_counts_as_evidence(rt, sample):
    rt.llm.backend.mistakes.add("invent_ref")
    run_id, paper_id = _start_run(rt, sample)
    run_paper_audit(rt, run_id)
    q6 = _results(rt, paper_id)["Q6"][0]
    irt = q6.concepts[0]
    assert irt.status == "no_evidence"
    assert all(c.status == "unknown_ref" for c in irt.citations)
    assert q6.check("coverage").status == "fail"


def test_verifier_rejection_turns_claims_into_flags(rt, sample):
    rt.llm.backend.mistakes.add("reject_all")
    run_id, paper_id = _start_run(rt, sample)
    run_paper_audit(rt, run_id)
    q1 = _results(rt, paper_id)["Q1"][0]
    assert q1.verdict == "fail"
    assert q1.check("grounding").status == "fail"
    assert q1.check("coverage").status == "fail"


def test_rerun_uses_cache(rt, sample, sim):
    run_id, _ = _start_run(rt, sample)
    run_paper_audit(rt, run_id)
    first = len(sim.calls)
    run_id2, _ = _start_run(rt, sample)
    run_paper_audit(rt, run_id2)
    with rt.db.session() as s:
        run2 = s.get(AuditRun, run_id2)
        assert run2.status == "completed"
        assert run2.stats["cache_hits"] > 0 and run2.stats["llm_calls"] == 0
    assert len(sim.calls) == first
