"""Run the evaluation: a plain single prompt (the baseline) versus the Lectrace agents, on the same papers.

    python -m lectrace.eval --sample --runs 5                    # both sample papers, labels from data/labels.csv
    python -m lectrace.eval --sample --papers mid --runs 1       # a quick check on the mid-semester paper only
    python -m lectrace.eval --paper 3 --gold labels.csv --runs 5 # your own paper and labels
    python -m lectrace.eval --score-review                       # after filling in results/fix_review.csv

Both systems use the same model, lectures, CLOs and questions. Results go to the
repository's results/ folder:

    metrics.csv     one row per measure: paper, metric, baseline, lectrace, n, note
    results.md      the same numbers as tables
    results.json    everything, including every run
    fix_review.csv  each flagged question and its rewrite, for a person to judge

A gold file is JSON ({"Q4": {"flag": true, "bloom": "Analyze", "clo": "CLO-1", "gap": "prerequisite"}})
or CSV with the columns of data/labels.csv (question, planted, bloom, clo, gap_type; an optional
paper column picks that paper's rows).

Nothing here writes audit results into the app's database; the paper's stored
review state is left alone. Repeated runs bypass the response cache so that
consistency is measured on fresh model calls.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import select

from ..config import get_settings
from ..db import Course, Paper
from ..llm import Trace
from ..pipeline.paper_graph import audit_paper
from ..runtime import Runtime
from .. import services
from ..services import _build_graph, _question_input, build_context
from .baseline import check_citations, run_baseline
from .metrics import bloom_agreement, catch_rate, consistency, label_accuracy, share

RESULTS_DIR = Path(__file__).resolve().parents[3] / "results"
REVIEW_FILE = "fix_review.csv"
REVIEW_FLAG = "reviewer: flag correct? (y/n)"
REVIEW_FIX = "reviewer: rewrite usable as-is? (y/n)"
POOLED = "Both papers"

# Which of Lectrace's checks should raise each kind of planted gap.
GAP_CHECKS = {
    "coverage": {"coverage"},
    "timing": {"timing"},
    "prerequisite": {"prerequisites"},
    "bloom_clo": {"bloom_clo"},
}


# --------------------------------------------------------------------------- gold labels


def norm_clo(code: str) -> str:
    c = re.sub(r"\s+", "", (code or "").upper())
    m = re.match(r"CLO-?(\d+)$", c)
    return f"CLO-{int(m.group(1))}" if m else c


def normalize_gold(raw: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    bad = [k for k, v in raw.items() if not isinstance(v, dict) or not isinstance(v.get("flag"), bool)]
    if bad:
        raise ValueError(f"Each gold entry needs a true/false flag. Check: {', '.join(bad)}")
    return {
        k: {"flag": v["flag"], "bloom": v.get("bloom", ""), "clo": norm_clo(v.get("clo", "")), "gap": v.get("gap", "")}
        for k, v in raw.items()
    }


def load_gold(path: Path, paper_title: str | None = None) -> dict[str, dict[str, Any]]:
    """Read a gold file: JSON keyed by question label, or CSV in the layout of data/labels.csv."""
    if path.suffix.lower() != ".csv":
        return normalize_gold(json.loads(path.read_text(encoding="utf-8")))
    with path.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    if rows and "paper" in rows[0] and paper_title is not None:
        rows = [r for r in rows if r["paper"].strip().lower() == paper_title.strip().lower()]
        if not rows:
            raise ValueError(f"The gold file has no rows for the paper '{paper_title}'.")
    out = {}
    for r in rows:
        flag = (r.get("planted") or r.get("flag") or "").strip().lower()
        if flag not in ("yes", "no", "true", "false", "1", "0"):
            raise ValueError(f"{r.get('question')}: 'planted' must be yes or no.")
        out[r["question"].strip()] = {"flag": flag in ("yes", "true", "1"), "bloom": r.get("bloom", "").strip(),
                                      "clo": r.get("clo", ""), "gap": (r.get("gap_type") or r.get("gap") or "").strip()}  # fmt: skip
    return normalize_gold(out)


# --------------------------------------------------------------------------- running both systems


def _empty_system() -> dict[str, Any]:
    return {"flags": [], "bloom": [], "clo": [], "seconds": [], "calls": [], "citations": {"offered": 0, "valid": 0, "supported": 0}}


def collect(rt: Runtime, paper_id: int, gold: dict[str, dict[str, Any]], runs: int = 5, log: Callable = print) -> dict[str, Any]:
    """Run the baseline and Lectrace `runs` times on one paper. Returns the raw per-run results."""
    rt.llm.require()
    with rt.db.session() as s:
        paper = s.get(Paper, paper_id)
        if paper is None:
            raise SystemExit(f"Paper {paper_id} not found.")
        course = paper.course
        if not services.papers_may_use_model(rt.settings, course):
            raise SystemExit(services.PAID_TIER_MESSAGE)
        course_id, course_name, title = course.id, f"{course.code} {course.title}", paper.title
        graph_ready = course.graph_status == "ready" and bool(course.graph)
    if not graph_ready:
        log("Building the concept graph first…")
        _build_graph(rt, course_id, Trace())
    with rt.db.session() as s:
        paper = s.get(Paper, paper_id)
        ctx = build_context(rt, s, paper.course, paper)
        questions = [_question_input(q) for q in paper.questions]

    unknown = sorted(set(gold) - {q.label for q in questions})
    if unknown:
        raise SystemExit(f"The gold labels name questions that are not in {title}: {', '.join(unknown)}")
    passages = rt.index.all_passages(course_id)
    by_id = {q.id: q for q in questions}

    base, lec = _empty_system(), _empty_system()
    base["truncated"] = False
    lec["fixes"] = {"flagged": 0, "repaired": 0}
    lec["reasons"] = {"caught": 0, "right_check": 0}
    review_rows: list[dict[str, Any]] = []

    for i in range(1, runs + 1):
        salt = f"eval-{int(time.time())}-{i}"

        trace = Trace(cache_salt=salt)
        t0 = time.monotonic()
        items, truncated = run_baseline(
            rt.llm, course=course_name, assessment_week=ctx.assessment_week, passages=passages,
            questions=questions, trace=trace, clos=ctx.clos, assumed_prior=ctx.assumed_prior,
        )  # fmt: skip
        base["seconds"].append(time.monotonic() - t0)
        base["calls"].append(int(trace.stats["llm_calls"]))
        base["flags"].append({k: v.flag for k, v in items.items()})
        base["bloom"].append({k: v.bloom_level for k, v in items.items()})
        base["clo"].append({k: norm_clo(v.clo) for k, v in items.items()})
        cit = check_citations(items, passages)
        base["citations"]["offered"] += cit["offered"]
        base["citations"]["valid"] += cit["valid"]
        base["truncated"] = base["truncated"] or truncated
        log(f"{title}, run {i}/{runs}: baseline flagged {sorted(k for k, v in items.items() if v.flag)}")

        trace = Trace(cache_salt=salt)
        t0 = time.monotonic()
        outcomes, _summary = audit_paper(ctx, questions, trace, concurrency=rt.settings.concurrency)
        lec["seconds"].append(time.monotonic() - t0)
        lec["calls"].append(int(trace.stats["llm_calls"]))
        flags, bloom, clo = {}, {}, {}
        for o in outcomes:
            label = by_id[o.question_id].label
            if not o.history:
                continue
            first, last = o.history[0], o.history[-1]
            flags[label] = first.verdict == "fail"
            bloom[label] = first.bloom.level
            clo[label] = norm_clo(first.bloom.clo_code)
            for r in o.history:
                # Only citations a model wrote: links added in code from the concept graph,
                # and the teacher's own attestations, are not counted.
                cits = [c for f in r.concepts if f.origin != "concept_graph" for c in f.citations]
                cits += [c for st in r.answer.steps for c in st.citations]
                for c in cits:
                    if c.source == "attested":
                        continue
                    lec["citations"]["offered"] += 1
                    # A correct citation to a later week is still a real citation; timing is judged separately.
                    ok = c.status in ("verified", "out_of_window")
                    lec["citations"]["valid"] += int(ok)
                    lec["citations"]["supported"] += int(ok and c.support in ("supported", "attested"))
            g = gold.get(label)
            if g and g["flag"] and flags[label]:
                lec["reasons"]["caught"] += 1
                want = GAP_CHECKS.get(g["gap"], set())
                lec["reasons"]["right_check"] += int(any(c.key in want and c.status in ("fail", "warn") for c in first.checks))
            if first.verdict == "fail":
                lec["fixes"]["flagged"] += 1
                repaired = last.origin == "fix" and last.verdict in ("pass", "flag")
                lec["fixes"]["repaired"] += int(repaired)
                if i == 1:
                    review_rows.append({
                        "paper": title,
                        "question": label,
                        "original": first.text,
                        "why_flagged": "; ".join(c.summary for c in first.failing()),
                        "rewrite": last.text if repaired else "",
                        "evidence": "; ".join(sorted({c.label for f in last.concepts for c in f.citations if c.status == "verified"})),
                        REVIEW_FLAG: "",
                        REVIEW_FIX: "",
                    })  # fmt: skip
        lec["flags"].append(flags)
        lec["bloom"].append(bloom)
        lec["clo"].append(clo)
        log(f"{title}, run {i}/{runs}: lectrace flagged {sorted(k for k, v in flags.items() if v)}")

    return {
        "paper": title, "paper_id": paper_id, "course": course_name, "model": rt.llm.model, "runs": runs,
        "questions": len(questions), "gold": gold, "systems": {"baseline": base, "lectrace": lec},
        "review_rows": review_rows,
    }  # fmt: skip


def pool(raws: list[dict[str, Any]], name: str = POOLED) -> dict[str, Any]:
    """Merge several papers' raw results into one, as if they were one paper (labels prefixed by paper)."""
    runs = min(r["runs"] for r in raws)

    def prefixed(d: dict[str, Any], paper: str) -> dict[str, Any]:
        return {f"{paper} / {k}": v for k, v in d.items()}

    systems: dict[str, Any] = {}
    for sysname in ("baseline", "lectrace"):
        merged: dict[str, Any] = _empty_system()
        for key in ("flags", "bloom", "clo"):
            merged[key] = [
                {k: v for r in raws for k, v in prefixed(r["systems"][sysname][key][i], r["paper"]).items()} for i in range(runs)
            ]
        for r in raws:
            s = r["systems"][sysname]
            merged["seconds"] += s["seconds"]
            merged["calls"] += s["calls"]
            for k in merged["citations"]:
                merged["citations"][k] += s["citations"][k]
            for extra in ("fixes", "reasons"):
                if extra in s:
                    merged.setdefault(extra, {k: 0 for k in s[extra]})
                    for k, v in s[extra].items():
                        merged[extra][k] += v
            if "truncated" in s:
                merged["truncated"] = merged.get("truncated", False) or s["truncated"]
        systems[sysname] = merged
    return {
        "paper": name, "paper_id": None, "course": raws[0]["course"], "model": raws[0]["model"], "runs": runs,
        "questions": sum(r["questions"] for r in raws),
        "gold": {k: v for r in raws for k, v in prefixed(r["gold"], r["paper"]).items()},
        "systems": systems, "review_rows": [row for r in raws for row in r["review_rows"]],
    }  # fmt: skip


# --------------------------------------------------------------------------- measures


def summarize(raw: dict[str, Any]) -> dict[str, Any]:
    gold = raw["gold"]
    gold_flag = {k: v["flag"] for k, v in gold.items()}
    gold_bloom = {k: v["bloom"] for k, v in gold.items()}
    gold_clo = {k: v["clo"] for k, v in gold.items()}

    def mean(key: str, rows: list[dict[str, Any]]) -> float | None:
        vals = [r[key] for r in rows if r.get(key) is not None]
        return round(sum(vals) / len(vals), 3) if vals else None

    report: dict[str, Any] = {
        "paper": raw["paper"], "paper_id": raw["paper_id"], "course": raw["course"], "model": raw["model"],
        "runs": raw["runs"], "questions": raw["questions"],
        "gold_flags": sorted(k for k, v in gold_flag.items() if v), "systems": {},
    }  # fmt: skip
    for name, data in raw["systems"].items():
        per_run = [catch_rate(gold_flag, f) for f in data["flags"]]
        kappas = [bloom_agreement(gold_bloom, b) for b in data["bloom"]]
        clos = [label_accuracy(gold_clo, c) for c in data["clo"]]
        cit = data["citations"]
        report["systems"][name] = {
            "catch_rate": {k: mean(k, per_run) for k in ("precision", "recall", "f1")},
            "catch_rate_per_run": per_run,
            "bloom_agreement": {k: mean(k, kappas) for k in ("kappa", "weighted_kappa", "exact_match")},
            "clo_accuracy": mean("accuracy", clos),
            "consistency": consistency(data["flags"]),
            "citations": {**cit, "valid_share": share(cit["valid"], cit["offered"])},
            "seconds_per_paper": round(sum(data["seconds"]) / len(data["seconds"]), 1) if data["seconds"] else None,
            "model_calls_per_paper": round(sum(data["calls"]) / len(data["calls"]), 1) if data["calls"] else None,
        }
    b, l = report["systems"]["baseline"], report["systems"]["lectrace"]
    b["lectures_truncated"] = raw["systems"]["baseline"].get("truncated", False)
    b["citations"].pop("supported", None)  # the baseline has no Verifier to ask
    l["citations"]["supported_share"] = share(l["citations"]["supported"], l["citations"]["offered"])
    fixes, reasons = raw["systems"]["lectrace"]["fixes"], raw["systems"]["lectrace"]["reasons"]
    l["fixes"] = {**fixes, "passed_reaudit_share": share(fixes["repaired"], fixes["flagged"])}
    l["gap_reason"] = {**reasons, "share": share(reasons["right_check"], reasons["caught"])}
    report["_review_rows"] = raw["review_rows"]
    return report


def evaluate(rt: Runtime, paper_id: int, gold: dict[str, dict[str, Any]], runs: int = 5, log: Callable = print) -> dict[str, Any]:
    """Evaluate one paper. Returns its report; `_review_rows` holds the rows for fix_review.csv."""
    return summarize(collect(rt, paper_id, normalize_gold(gold), runs=runs, log=log))


METRICS_FIELDS = ["paper", "metric", "baseline", "lectrace", "n", "note"]


def metrics_rows(report: dict[str, Any]) -> list[dict[str, Any]]:
    b, l = report["systems"]["baseline"], report["systems"]["lectrace"]
    p, runs, nq = report["paper"], report["runs"], report["questions"]
    per = f"mean of {runs} run(s)"

    def row(metric: str, bv: Any, lv: Any, n: Any, note: str) -> dict[str, Any]:
        return {"paper": p, "metric": metric, "baseline": "" if bv is None else bv, "lectrace": "" if lv is None else lv, "n": n, "note": note}

    bc, lc = b["citations"], l["citations"]
    return [
        row("precision", b["catch_rate"]["precision"], l["catch_rate"]["precision"], nq, f"flags against planted gaps; {per}"),
        row("recall", b["catch_rate"]["recall"], l["catch_rate"]["recall"], nq, f"planted gaps caught; {per}"),
        row("f1", b["catch_rate"]["f1"], l["catch_rate"]["f1"], nq, per),
        row("bloom_kappa", b["bloom_agreement"]["kappa"], l["bloom_agreement"]["kappa"], nq, f"Cohen's kappa against the labels; {per}"),
        row("bloom_weighted_kappa", b["bloom_agreement"]["weighted_kappa"], l["bloom_agreement"]["weighted_kappa"], nq, f"linear-weighted; {per}"),
        row("bloom_exact_match", b["bloom_agreement"]["exact_match"], l["bloom_agreement"]["exact_match"], nq, per),
        row("clo_accuracy", b["clo_accuracy"], l["clo_accuracy"], nq, f"CLO matches the label; {per}"),
        row("consistency_identical", b["consistency"]["identical_share"], l["consistency"]["identical_share"], runs,
            f"share of questions with the same flag in all {runs} runs"),
        row("consistency_pairwise", b["consistency"]["pairwise_agreement"], l["consistency"]["pairwise_agreement"], runs,
            "mean agreement between two runs"),
        row("citation_valid", bc["valid_share"], lc["valid_share"], f"{bc['offered']} / {lc['offered']}",
            "reference exists and the quote is in that passage (code check); n = citations offered, baseline / lectrace"),
        row("citation_supported", None, lc["supported_share"], lc["offered"],
            "valid, and the Verifier agent agrees the passage supports the claim"),
        row("gap_reason_match", None, l["gap_reason"]["share"], l["gap_reason"]["caught"],
            "of the planted gaps caught, flagged by the matching check (coverage, timing, prerequisites, Bloom/CLO)"),
        row("fixes_passed_reaudit", None, l["fixes"]["passed_reaudit_share"], l["fixes"]["flagged"],
            "flagged questions whose rewrite passed the second audit"),
        row("fixes_accepted_by_reviewer", None, None, "",
            f"fill in {REVIEW_FILE}, then run: python -m lectrace.eval --score-review"),
        row("flags_confirmed_by_reviewer", None, None, "", f"from {REVIEW_FILE}"),
        row("seconds_per_paper", b["seconds_per_paper"], l["seconds_per_paper"], runs, per),
        row("model_calls_per_paper", b["model_calls_per_paper"], l["model_calls_per_paper"], runs, per),
    ]  # fmt: skip


def to_markdown(r: dict[str, Any]) -> str:
    b, l = r["systems"]["baseline"], r["systems"]["lectrace"]

    def row(name: str, f) -> str:
        return f"| {name} | {f(b)} | {f(l)} |"

    lines = [
        f"## {r['paper']}",
        "",
        f"{r['course']}, model `{r['model']}`, {r['runs']} run(s), {r['questions']} questions, "
        f"planted gaps: {', '.join(r['gold_flags']) or 'none'}.",
        "",
        "| Measure | Plain prompt | Lectrace agents |",
        "|---|---|---|",
        row("Catch rate: precision", lambda s: s["catch_rate"]["precision"]),
        row("Catch rate: recall", lambda s: s["catch_rate"]["recall"]),
        row("Catch rate: F1", lambda s: s["catch_rate"]["f1"]),
        row("Bloom agreement: Cohen's κ", lambda s: s["bloom_agreement"]["kappa"]),
        row("Bloom agreement: weighted κ", lambda s: s["bloom_agreement"]["weighted_kappa"]),
        row("CLO matches the label", lambda s: s["clo_accuracy"]),
        row(f"Consistency: same flag in all {r['runs']} runs", lambda s: s["consistency"]["identical_share"]),
        row("Citations valid (slide exists, quote found)", lambda s: s["citations"]["valid_share"]),
        row("Seconds per paper", lambda s: s["seconds_per_paper"]),
        row("Model calls per paper", lambda s: s["model_calls_per_paper"]),
        "",
        f"- Citations the Verifier also agreed with (Lectrace): {l['citations']['supported_share']} "
        f"({l['citations']['supported']} of {l['citations']['offered']}).",
        f"- Planted gaps flagged by the right check (Lectrace): {l['gap_reason']['right_check']} of {l['gap_reason']['caught']} caught.",
        f"- Fixes that passed re-audit (Lectrace): {l['fixes']['repaired']} of {l['fixes']['flagged']} flagged questions.",
    ]
    if b.get("lectures_truncated"):
        lines.append("- The lectures did not all fit in the plain prompt and were truncated for the baseline.")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- files


def write_outputs(reports: list[dict[str, Any]], out: Path) -> None:
    """Write metrics.csv, results.md, results.json and fix_review.csv for these reports."""
    out.mkdir(parents=True, exist_ok=True)
    review_rows = [row for r in reports if r["paper"] != POOLED for row in r.get("_review_rows", [])]
    clean = [{k: v for k, v in r.items() if k != "_review_rows"} for r in reports]
    (out / "results.json").write_text(json.dumps(clean, indent=2, ensure_ascii=False), encoding="utf-8")
    md = ["# Lectrace evaluation", "", "Plain single prompt versus the Lectrace agents, scored against `data/labels.csv`.", ""]
    md += [to_markdown(r) for r in clean]
    md.append(f"Fix quality and flag correctness need a person: fill in `{REVIEW_FILE}`, then run "
              "`python -m lectrace.eval --score-review`.\n")  # fmt: skip
    (out / "results.md").write_text("\n".join(md), encoding="utf-8")
    with (out / "metrics.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=METRICS_FIELDS, lineterminator="\n")
        w.writeheader()
        for r in clean:
            w.writerows(metrics_rows(r))
    fields = ["paper", "question", "original", "why_flagged", "rewrite", "evidence", REVIEW_FLAG, REVIEW_FIX]
    with (out / REVIEW_FILE).open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(review_rows)


def _yes(v: str) -> bool | None:
    v = (v or "").strip().lower()
    return True if v in ("y", "yes") else False if v in ("n", "no") else None


def score_review(out: Path) -> dict[str, dict[str, Any]]:
    """Read a filled-in fix_review.csv and write the reviewer's numbers into metrics.csv."""
    with (out / REVIEW_FILE).open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    scores: dict[str, dict[str, Any]] = {}
    for paper in [*dict.fromkeys(r["paper"] for r in rows), POOLED]:
        mine = rows if paper == POOLED else [r for r in rows if r["paper"] == paper]
        fixes = [_yes(r[REVIEW_FIX]) for r in mine if r["rewrite"].strip()]
        flags = [_yes(r[REVIEW_FLAG]) for r in mine]
        fixes_done, flags_done = [x for x in fixes if x is not None], [x for x in flags if x is not None]
        scores[paper] = {
            "fixes_accepted_by_reviewer": (share(sum(fixes_done), len(fixes_done)), f"{sum(fixes_done)} of {len(fixes_done)}"),
            "flags_confirmed_by_reviewer": (share(sum(flags_done), len(flags_done)), f"{sum(flags_done)} of {len(flags_done)}"),
        }
    path = out / "metrics.csv"
    with path.open(encoding="utf-8", newline="") as fh:
        metrics = list(csv.DictReader(fh))
    for m in metrics:
        got = scores.get(m["paper"], {}).get(m["metric"])
        if got is not None:
            m["lectrace"] = "" if got[0] is None else got[0]
            m["n"] = got[1]
            m["note"] = f"marked by a person in {REVIEW_FILE}; rewrites (or flags) marked y, of those marked"
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=METRICS_FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(metrics)
    return scores


# --------------------------------------------------------------------------- command line


def _sample_papers(rt: Runtime, which: str) -> list[tuple[int, dict[str, dict[str, Any]]]]:
    from ..sample import content
    from ..sample.build import add_missing_sample_papers, install_sample

    with rt.db.session() as s:
        course = s.scalars(select(Course).where(Course.is_sample == 1)).first()
        course_id = course.id if course else None
    if course_id is None:
        print("Loading the sample course…")
        course_id = install_sample(rt)
    else:
        add_missing_sample_papers(rt, course_id)
    titles = {"mid": [content.PAPER["title"]], "final": [content.FINAL["title"]]}.get(
        which, [content.PAPER["title"], content.FINAL["title"]]
    )
    out = []
    with rt.db.session() as s:
        for title in titles:
            pid = s.scalars(select(Paper.id).where(Paper.course_id == course_id, Paper.title == title)).first()
            if pid is None:
                raise SystemExit(f"The sample course has no paper called {title}.")
            out.append((pid, normalize_gold(content.GOLD_BY_PAPER[title])))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m lectrace.eval", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sample", action="store_true", help="Use the built-in sample course and its labels")
    ap.add_argument("--papers", choices=["mid", "final", "both"], default="both", help="Which sample papers (default both)")
    ap.add_argument("--paper", type=int, help="Paper id (see the paper's URL in the app)")
    ap.add_argument("--gold", type=Path, help="Labels for --paper: JSON, or CSV like data/labels.csv")
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--out", type=Path, default=RESULTS_DIR)
    ap.add_argument("--score-review", action="store_true", help=f"Score a filled-in {REVIEW_FILE} into metrics.csv")
    args = ap.parse_args(argv)

    if args.score_review:
        if not (args.out / REVIEW_FILE).exists() or not (args.out / "metrics.csv").exists():
            print(f"Run the evaluation first: {args.out / REVIEW_FILE} or metrics.csv is missing.", file=sys.stderr)
            return 2
        for paper, s in score_review(args.out).items():
            print(f"{paper}: " + "; ".join(f"{k} {v[0]} ({v[1]})" for k, v in s.items()))
        print(f"Updated {(args.out / 'metrics.csv').resolve()}")
        return 0
    if not args.sample and (args.paper is None or args.gold is None):
        ap.error("give --paper and --gold, or use --sample")
    if not 1 <= args.runs <= 20:
        ap.error("--runs must be between 1 and 20")

    rt = Runtime(get_settings())
    try:
        if args.sample:
            targets = _sample_papers(rt, args.papers)
        else:
            with rt.db.session() as s:
                paper = s.get(Paper, args.paper)
                if paper is None:
                    print(f"Paper {args.paper} not found.", file=sys.stderr)
                    return 2
                title = paper.title
            try:
                targets = [(args.paper, load_gold(args.gold, title))]
            except (OSError, ValueError, json.JSONDecodeError) as e:
                print(f"Could not read the gold file: {e}", file=sys.stderr)
                return 2

        raws = [collect(rt, pid, gold, runs=args.runs) for pid, gold in targets]
        reports = [summarize(r) for r in raws]
        if len(raws) > 1:
            reports.append(summarize(pool(raws)))
        write_outputs(reports, args.out)
        print()
        for r in reports:
            print(to_markdown(r))
        print(f"Written to {args.out.resolve()}")
        return 0
    finally:
        rt.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
