"""Export the sample course's dataset to plain files in the repository's data/ folder.

    python -m lectrace.sample.dataset            # writes ../data/labels.csv and ../data/lectures.csv
    python -m lectrace.sample.dataset --check    # exit 1 if those files are out of date

`content.py` is the single source: the lecture slides, both exam papers and the
ground-truth labels. This module turns it into CSV files anyone can open, and a
test keeps the committed files identical to what it produces.
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path
from typing import Any

from . import content

REPO_ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = REPO_ROOT / "data"

BLOOM_TAG = {"C1": "Remember", "C2": "Understand", "C3": "Apply", "C4": "Analyze", "C5": "Evaluate", "C6": "Create"}

LABEL_FIELDS = [
    "paper", "exam_week", "question", "marks", "printed_clo", "printed_bloom",
    "planted", "gap_type", "coverage", "taught_before_exam", "prerequisites", "bloom", "clo",
    "reason", "text",
]  # fmt: skip

LECTURE_FIELDS = ["lecture", "week", "title", "kind", "format", "units", "words"]


def _units(p: dict) -> list[tuple[str, str, float, str, str]]:
    """Every answerable unit of a sample paper as (label, text, marks, printed CLO, printed Bloom tag)."""
    sections = p.get("sections") or [{"questions": p["questions"]}]
    out = []
    for sec in sections:
        for q in sec["questions"]:
            if "parts" in q:
                out += [(f"{q['label']}({letter})", text, m, clo, bl) for letter, text, m, clo, bl in q["parts"]]
            else:
                out.append((q["label"], q["text"], q["marks"], q["clo"], q.get("bloom", "")))
    return out


def label_rows() -> list[dict[str, Any]]:
    rows = []
    for p in (content.PAPER, content.FINAL):
        gold = content.GOLD_BY_PAPER[p["title"]]
        units = _units(p)
        if [u[0] for u in units] != list(gold):
            raise ValueError(f"The labels for {p['title']} do not list the same questions as the paper.")
        for label, text, marks, clo, tag in units:
            g = gold[label]
            rows.append({
                "paper": p["title"], "exam_week": p["week"], "question": label, "marks": f"{marks:g}",
                "printed_clo": clo, "printed_bloom": BLOOM_TAG.get(tag, ""),
                "planted": "yes" if g["flag"] else "no", "gap_type": g["gap"],
                "coverage": g["coverage"], "taught_before_exam": g["before_exam"], "prerequisites": g["prerequisites"],
                "bloom": g["bloom"], "clo": g["clo"], "reason": g["reason"], "text": text,
            })  # fmt: skip
    return rows


def lecture_rows() -> list[dict[str, Any]]:
    rows = []
    for lec in content.LECTURES:
        words = sum(len(" ".join([t, *bullets, notes]).split()) for t, bullets, notes in lec["slides"])
        rows.append({"lecture": lec["number"], "week": lec["week"], "title": lec["title"], "kind": "slides",
                     "format": lec["format"], "units": len(lec["slides"]), "words": words})  # fmt: skip
    t = content.TRANSCRIPT
    rows.append({"lecture": t["number"], "week": t["week"], "title": t["title"], "kind": "transcript", "format": "vtt",
                 "units": len(t["cues"]), "words": sum(len(text.split()) for _s, text in t["cues"])})  # fmt: skip
    return rows


def summary() -> dict[str, int]:
    labels = label_rows()
    return {
        "lectures": len(content.LECTURES),
        "pdf_decks": sum(1 for x in content.LECTURES if x["format"] == "pdf"),
        "pptx_decks": sum(1 for x in content.LECTURES if x["format"] == "pptx"),
        "slides": sum(len(x["slides"]) for x in content.LECTURES),
        "transcripts": 1,
        "papers": 2,
        "questions": len(labels),
        "planted": sum(1 for r in labels if r["planted"] == "yes"),
    }


def to_csv(rows: list[dict[str, Any]], fields: list[str]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


def files() -> dict[str, str]:
    """{file name: contents} for everything this module writes."""
    return {
        "labels.csv": to_csv(label_rows(), LABEL_FIELDS),
        "lectures.csv": to_csv(lecture_rows(), LECTURE_FIELDS),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m lectrace.sample.dataset", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    ap.add_argument("--out", type=Path, default=DATA_DIR)
    ap.add_argument("--check", action="store_true", help="only report whether the files are up to date")
    args = ap.parse_args(argv)
    stale = []
    for name, text in files().items():
        path = args.out / name
        current = path.read_text(encoding="utf-8") if path.exists() else None
        if current == text:
            continue
        stale.append(name)
        if not args.check:
            args.out.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
    if args.check:
        print("Out of date: " + ", ".join(stale) if stale else "Up to date.")
        return 1 if stale else 0
    print(f"Wrote {', '.join(stale) or 'nothing (already up to date)'} to {args.out.resolve()}")
    print(summary())
    return 0


if __name__ == "__main__":
    sys.exit(main())
