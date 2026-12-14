"""Paper-level department rules: Bloom mix, CLO coverage, total marks. Plain code."""

from __future__ import annotations

from typing import Any

from ..agents.schemas import BLOOM_LEVELS, DeptRules

LOWER = {"Remember", "Understand"}
HIGHER = {"Analyze", "Evaluate", "Create"}


def paper_checks(
    rules: DeptRules,
    clos: list[dict[str, str]],
    rows: list[dict[str, Any]],
    paper_total: float | None = None,
) -> dict[str, Any]:
    """rows: one per question: {label, marks, bloom, clo}. Missing marks weigh each question equally."""
    has_marks = any(r.get("marks") for r in rows)
    basis = "marks" if has_marks else "questions"

    def weight(r: dict[str, Any]) -> float:
        return float(r.get("marks") or 0) if has_marks else 1.0

    total = sum(weight(r) for r in rows)
    bloom = {lvl: 0.0 for lvl in BLOOM_LEVELS}
    clo_marks: dict[str, float] = {c["code"]: 0.0 for c in clos}
    unclassified = unmapped = 0.0
    for r in rows:
        w = weight(r)
        if r.get("bloom") in bloom:
            bloom[r["bloom"]] += w
        else:
            unclassified += w
        if r.get("clo") in clo_marks:
            clo_marks[r["clo"]] += w
        else:
            unmapped += w

    def pct(x: float) -> float:
        return round(100.0 * x / total, 1) if total else 0.0

    lower = pct(sum(bloom[lvl] for lvl in LOWER))
    higher = pct(sum(bloom[lvl] for lvl in HIGHER))
    checks: list[dict[str, Any]] = []

    def add(key: str, title: str, status: str, summary: str, items: list[str] | None = None) -> None:
        checks.append({"key": key, "title": title, "status": status, "summary": summary, "items": items or []})

    stated_total = sum(float(r.get("marks") or 0) for r in rows)
    expected = rules.expected_total_marks if rules.expected_total_marks is not None else paper_total
    if expected is not None and has_marks:
        ok = abs(stated_total - expected) < 0.01
        add(
            "total_marks", "Total marks", "pass" if ok else "fail",
            f"Question marks add up to {stated_total:g}" + ("." if ok else f"; the paper should total {expected:g}."),
        )  # fmt: skip
    missing_marks = [r["label"] for r in rows if not r.get("marks")]
    if has_marks and missing_marks:
        add("marks_missing", "Marks stated", "warn", f"No marks stated for: {', '.join(missing_marks)}.")

    if rules.max_lower_order_pct is not None:
        ok = lower <= rules.max_lower_order_pct + 1e-9
        add(
            "lower_order", "Lower-order share", "pass" if ok else "fail",
            f"Remember and Understand carry {lower:g}% of {basis}; the limit is {rules.max_lower_order_pct:g}%.",
        )  # fmt: skip
    if rules.min_higher_order_pct is not None:
        ok = higher + 1e-9 >= rules.min_higher_order_pct
        add(
            "higher_order", "Higher-order share", "pass" if ok else "fail",
            f"Analyze and above carry {higher:g}% of {basis}; the minimum is {rules.min_higher_order_pct:g}%.",
        )  # fmt: skip
    if clos and rules.require_all_clos_assessed:
        untouched = [c for c, m in clo_marks.items() if m == 0]
        add(
            "clo_coverage", "Every CLO assessed", "pass" if not untouched else "fail",
            "Every course outcome is assessed by at least one question."
            if not untouched
            else f"Not assessed by any question: {', '.join(untouched)}.",
        )  # fmt: skip
    if clos and rules.require_clo and unmapped > 0:
        labels = [r["label"] for r in rows if r.get("clo") not in clo_marks]
        add("clo_unmapped", "Questions mapped to a CLO", "fail", f"No CLO mapped for: {', '.join(labels)}.")

    return {
        "basis": basis,
        "total": round(total, 2),
        "stated_total_marks": round(stated_total, 2) if has_marks else None,
        "bloom": [{"level": lvl, "weight": round(v, 2), "pct": pct(v)} for lvl, v in bloom.items()],
        "bloom_unclassified_pct": pct(unclassified),
        "lower_order_pct": lower,
        "higher_order_pct": higher,
        "clo": [
            {
                "code": c["code"],
                "plo": c.get("plo_code", ""),
                "bloom_level": c.get("bloom_level", ""),
                "weight": round(clo_marks[c["code"]], 2),
                "pct": pct(clo_marks[c["code"]]),
            }
            for c in clos
        ],
        "clo_unmapped_pct": pct(unmapped),
        "checks": checks,
    }
