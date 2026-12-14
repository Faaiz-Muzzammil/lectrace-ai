"""Metrics for the evaluation plan: catch rate, agreement, consistency."""

from __future__ import annotations

from itertools import combinations
from typing import Any

from sklearn.metrics import cohen_kappa_score, precision_recall_fscore_support

from ..agents.schemas import BLOOM_LEVELS


def catch_rate(gold: dict[str, bool], pred: dict[str, bool]) -> dict[str, Any]:
    """Precision and recall of flags against the ground-truth labels. Labels missing from pred count as not flagged."""
    labels = sorted(gold)
    y_true = [int(gold[k]) for k in labels]
    y_pred = [int(pred.get(k, False)) for k in labels]
    p, r, f1, _ = precision_recall_fscore_support(y_true, y_pred, average="binary", zero_division=0)
    tp = sum(1 for t, q in zip(y_true, y_pred) if t and q)
    return {
        "precision": round(float(p), 3),
        "recall": round(float(r), 3),
        "f1": round(float(f1), 3),
        "true_positives": tp,
        "false_positives": sum(1 for t, q in zip(y_true, y_pred) if not t and q),
        "false_negatives": sum(1 for t, q in zip(y_true, y_pred) if t and not q),
        "planted_gaps": sum(y_true),
        "questions": len(labels),
    }


def bloom_agreement(gold: dict[str, str], pred: dict[str, str]) -> dict[str, Any]:
    """Cohen's kappa (unweighted, and linear-weighted since Bloom levels are ordered)."""
    labels = [k for k in sorted(gold) if gold[k] in BLOOM_LEVELS and pred.get(k) in BLOOM_LEVELS]
    if len(labels) < 2:
        return {"kappa": None, "weighted_kappa": None, "exact_match": None, "n": len(labels)}
    a = [BLOOM_LEVELS.index(gold[k]) for k in labels]
    b = [BLOOM_LEVELS.index(pred[k]) for k in labels]
    exact = sum(1 for x, y in zip(a, b) if x == y) / len(labels)
    if len(set(a) | set(b)) < 2:  # kappa is undefined when only one category appears
        return {"kappa": None, "weighted_kappa": None, "exact_match": round(exact, 3), "n": len(labels)}
    every = list(range(len(BLOOM_LEVELS)))
    return {
        "kappa": round(float(cohen_kappa_score(a, b, labels=every)), 3),
        "weighted_kappa": round(float(cohen_kappa_score(a, b, labels=every, weights="linear")), 3),
        "exact_match": round(exact, 3),
        "n": len(labels),
    }


def label_accuracy(gold: dict[str, str], pred: dict[str, str]) -> dict[str, Any]:
    """Share of questions whose predicted label (e.g. CLO) equals the gold one. A missing prediction is wrong."""
    labels = [k for k in sorted(gold) if gold[k]]
    if not labels:
        return {"accuracy": None, "n": 0}
    right = sum(1 for k in labels if pred.get(k, "") == gold[k])
    return {"accuracy": round(right / len(labels), 3), "n": len(labels)}


def share(part: int, whole: int) -> float | None:
    return round(part / whole, 3) if whole else None


def consistency(runs: list[dict[str, bool]]) -> dict[str, Any]:
    """Do repeated runs raise the same flags?

    identical_share: questions whose flag is the same in every run.
    pairwise_agreement: mean share of questions on which two runs agree.
    """
    if len(runs) < 2:
        return {"runs": len(runs), "identical_share": None, "pairwise_agreement": None, "unstable": []}
    labels = sorted(set().union(*runs))
    unstable = [k for k in labels if len({r.get(k, False) for r in runs}) > 1]
    pairs = [
        sum(1 for k in labels if a.get(k, False) == b.get(k, False)) / len(labels) for a, b in combinations(runs, 2)
    ]
    return {
        "runs": len(runs),
        "identical_share": round(1 - len(unstable) / len(labels), 3) if labels else None,
        "pairwise_agreement": round(sum(pairs) / len(pairs), 3) if pairs else None,
        "unstable": unstable,
    }
