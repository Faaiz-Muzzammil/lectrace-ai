"""The evaluation harness: metrics, the dataset files, and a full baseline-versus-agents run on the sample paper."""

from __future__ import annotations

import copy
import csv

from sqlalchemy import select

from lectrace.agents.coverage import QuestionInput
from lectrace.db import Paper, QuestionAudit
from lectrace.eval.__main__ import (
    POOLED,
    REVIEW_FILE,
    REVIEW_FIX,
    REVIEW_FLAG,
    collect,
    evaluate,
    load_gold,
    metrics_rows,
    normalize_gold,
    pool,
    score_review,
    summarize,
    to_markdown,
    write_outputs,
)
from lectrace.eval.baseline import run_baseline
from lectrace.eval.metrics import bloom_agreement, catch_rate, consistency, label_accuracy
from lectrace.sample import content, dataset
from lectrace.sample.build import build_files
from lectrace.sample.content import GOLD


def test_catch_rate():
    gold = {"Q1": False, "Q2": True, "Q3": True, "Q4": False}
    m = catch_rate(gold, {"Q1": True, "Q2": True, "Q3": False})
    assert (m["precision"], m["recall"], m["true_positives"], m["false_positives"], m["false_negatives"]) == (0.5, 0.5, 1, 1, 1)
    assert catch_rate(gold, {})["recall"] == 0.0


def test_bloom_agreement():
    gold = {"Q1": "Remember", "Q2": "Apply", "Q3": "Analyze", "Q4": "Apply"}
    assert bloom_agreement(gold, dict(gold))["kappa"] == 1.0
    off = bloom_agreement(gold, {"Q1": "Understand", "Q2": "Apply", "Q3": "Apply", "Q4": "Apply"})
    assert 0 < off["kappa"] < 1 and off["weighted_kappa"] >= off["kappa"] and off["exact_match"] == 0.5
    assert bloom_agreement({"Q1": "Apply"}, {"Q1": "Apply"})["kappa"] is None
    assert bloom_agreement({"Q1": "Apply", "Q2": "Apply"}, {"Q1": "Apply", "Q2": "Apply"})["kappa"] is None


def test_label_accuracy():
    assert label_accuracy({"Q1": "CLO-1", "Q2": "CLO-2"}, {"Q1": "CLO-1"}) == {"accuracy": 0.5, "n": 2}
    assert label_accuracy({"Q1": ""}, {})["accuracy"] is None


def test_consistency():
    same = [{"Q1": True, "Q2": False}] * 3
    assert consistency(same)["identical_share"] == 1.0 and consistency(same)["unstable"] == []
    mixed = consistency([{"Q1": True, "Q2": False}, {"Q1": False, "Q2": False}])
    assert mixed["identical_share"] == 0.5 and mixed["unstable"] == ["Q1"] and mixed["pairwise_agreement"] == 0.5
    assert consistency([{"Q1": True}])["identical_share"] is None


def test_dataset_files_match_the_sample_course():
    # data/labels.csv and data/lectures.csv are generated from content.py; regenerate with
    # `python -m lectrace.sample.dataset` after changing the sample course.
    assert dataset.main(["--check"]) == 0
    s = dataset.summary()
    assert (s["lectures"], s["papers"], s["questions"], s["planted"]) == (21, 2, 16, 7)
    rows = dataset.label_rows()
    planted = {(r["paper"], r["question"]) for r in rows if r["planted"] == "yes"}
    assert len(planted) == 7 and all(r["gap_type"] for r in rows if r["planted"] == "yes")
    assert all(not r["gap_type"] for r in rows if r["planted"] == "no")
    assert not any("not taught" in r["reason"] or "never taught" in r["reason"] for r in rows)


def test_gold_from_labels_csv_matches_content():
    path = dataset.DATA_DIR / "labels.csv"
    for title, gold in content.GOLD_BY_PAPER.items():
        assert load_gold(path, title) == normalize_gold(gold)


def test_evaluate_on_sample(rt, sample, tmp_path):
    with rt.db.session() as s:
        paper_id = s.scalars(select(Paper.id).where(Paper.course_id == sample)).first()
    raw = collect(rt, paper_id, normalize_gold(GOLD), runs=2, log=lambda *_: None)
    report = summarize(raw)
    rows = report["_review_rows"]
    base, lec = report["systems"]["baseline"], report["systems"]["lectrace"]

    assert report["gold_flags"] == ["Q4", "Q5", "Q6"]
    assert lec["catch_rate"] == {"precision": 1.0, "recall": 1.0, "f1": 1.0}
    assert base["catch_rate"]["recall"] < lec["catch_rate"]["recall"]  # the plain prompt saw one gap of three
    assert lec["consistency"]["identical_share"] == 1.0 and lec["consistency"]["runs"] == 2
    assert lec["bloom_agreement"]["kappa"] == 1.0 and base["bloom_agreement"]["kappa"] < 1.0
    assert lec["clo_accuracy"] == 1.0 and base["clo_accuracy"] == 0.5  # the plain prompt said CLO-1 throughout
    assert lec["citations"]["offered"] > 0 and lec["citations"]["valid_share"] == 1.0
    assert lec["citations"]["supported_share"] == 1.0
    assert base["citations"] == {"offered": 2, "valid": 0, "valid_share": 0.0}  # it cited a slide that does not exist
    assert lec["gap_reason"] == {"caught": 6, "right_check": 6, "share": 1.0}
    assert lec["fixes"] == {"flagged": 6, "repaired": 2, "passed_reaudit_share": 0.333}  # Q4 repaired in each of 2 runs
    assert {r["question"] for r in rows} == {"Q4", "Q5", "Q6"}
    q4 = next(r for r in rows if r["question"] == "Q4")
    assert "small gap" in q4["rewrite"] and "Cohen's d" in q4["why_flagged"]
    assert "| Catch rate: recall |" in to_markdown(report)

    # Two papers pool into one set of questions.
    twin = copy.deepcopy(raw)
    twin["paper"] = "Copy of the mid-semester exam"
    both = summarize(pool([raw, twin]))
    assert both["paper"] == POOLED and both["questions"] == 12 and len(both["gold_flags"]) == 6
    assert both["systems"]["lectrace"]["catch_rate"]["recall"] == 1.0
    assert both["systems"]["lectrace"]["fixes"]["flagged"] == 12

    # The files: metrics.csv has one row per measure, and a filled-in review is scored into it.
    write_outputs([report, both], tmp_path)
    with (tmp_path / "metrics.csv").open(encoding="utf-8") as fh:
        metrics = list(csv.DictReader(fh))
    assert len(metrics) == 2 * len(metrics_rows(report))
    recall = next(m for m in metrics if m["paper"] == report["paper"] and m["metric"] == "recall")
    assert recall["lectrace"] == "1.0" and float(recall["baseline"]) < 1.0
    with (tmp_path / REVIEW_FILE).open(encoding="utf-8-sig") as fh:
        review = list(csv.DictReader(fh))
    assert {r["question"] for r in review} == {"Q4", "Q5", "Q6"}
    for r in review:
        r[REVIEW_FLAG], r[REVIEW_FIX] = "y", ("y" if r["rewrite"] else "")
    with (tmp_path / REVIEW_FILE).open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=list(review[0]))
        w.writeheader()
        w.writerows(review)
    scores = score_review(tmp_path)
    assert scores[POOLED]["fixes_accepted_by_reviewer"] == (1.0, "1 of 1")
    with (tmp_path / "metrics.csv").open(encoding="utf-8") as fh:
        accepted = [m for m in csv.DictReader(fh) if m["metric"] == "fixes_accepted_by_reviewer"]
    assert {m["lectrace"] for m in accepted} == {"1.0"}

    # The old single-paper entry point still works, and the evaluation leaves the app's stored audits untouched.
    assert evaluate(rt, paper_id, GOLD, runs=1, log=lambda *_: None)["systems"]["lectrace"]["catch_rate"]["recall"] == 1.0
    with rt.db.session() as s:
        assert s.scalars(select(QuestionAudit)).first() is None


def test_baseline_sees_what_the_paper_prints_and_the_assumed_prior():
    """The plain prompt gets the same facts as the agents, or the comparison is not fair."""
    seen = {}

    class OneAnswer:
        def structured(self, *, prompt, schema, **_):
            seen["prompt"] = prompt
            return schema(items=[{"label": "Q1(c)", "flag": True, "bloom_level": "Remember"}])

    q = QuestionInput(id=1, label="Q1(c)", text="List the phases.", declared_clo="CLO-3", declared_bloom="Evaluate")
    run_baseline(
        OneAnswer(), course="X", assessment_week=18, passages=[], questions=[q], trace=None,
        assumed_prior="No statistics is assumed.",
    )  # fmt: skip
    assert "Q1(c): List the phases. [printed on the paper: CLO-3, Evaluate]" in seen["prompt"]
    assert "No statistics is assumed." in seen["prompt"]


def test_sample_file_names_are_safe_on_windows(tmp_path):
    """A colon in a Windows file name hides the content in an alternate stream and leaves an empty file."""
    files = build_files(tmp_path)
    assert len(list(tmp_path.iterdir())) == len(files)
    for path in files.values():
        assert not set(path.name) & set(':<>"/\\|?*')
        assert path.stat().st_size > 0
