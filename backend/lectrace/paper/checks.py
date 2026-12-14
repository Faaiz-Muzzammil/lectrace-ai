"""Plain-code checks on question wording and on a paper's question list. No model involved.

- `text_problems`: does this text read like an exam question at all? Catches a change note pasted in
  as the question ("Removed the Cohen's d calculation…"), page furniture, exam instructions, and text
  that asks the student to do nothing.
- `question_list_issues`: what a split of the paper may have got wrong: a missing question number or
  part, marks that do not add up to the paper's total, and items that do not read like questions.
- `content_words` / `word_overlap`: the topic words two wordings share, for the topic check on rewrites.
"""

from __future__ import annotations

import re
from typing import Any

MIN_WORDS = 4

# Starts like a note about an edit rather than a question for students.
_EDIT_NOTE = re.compile(
    r"^\s*(?:removed|replaced|changed|rewrote|rewritten|revised|updated|added|deleted|fixed|simplified|reworded|"
    r"shortened|modified|note\s*:|todo\b|this (?:question|rewrite|version) (?:was|has been|now))\b",
    re.I,
)
_EDIT_PHRASE = re.compile(r"\b(?:the original (?:question|wording)|this rewrite|un-?taught)\b", re.I)

# Headers, footers and cover-page lines that end up inside a question when a paper is split.
_FURNITURE = re.compile(
    r"\bpage \d+ of \d+\b|\bturn over\b|\bend of (?:the )?paper\b|\b(?:name|roll no\.?|registration no\.?|"
    r"reg\. no\.?|student id)\s*[:_]|_{6,}|\bp\.?t\.?o\.?\b",
    re.I,
)

# Lines that are exam instructions, not questions.
_INSTRUCTION = re.compile(
    r"^\s*(?:attempt (?:all|any)|answer (?:all|any)|time allowed|total marks|maximum marks|instructions?\b|"
    r"all questions carry|use of calculators?)",
    re.I,
)

# Something the student is asked to do, or a question word.
_TASK = re.compile(
    r"\b(?:analy[sz]e|apply|appraise|argue|assess|build|calculate|categori[sz]e|choose|classify|compare|compute|"
    r"construct|contrast|create|critique|decide|define|demonstrate|derive|describe|design|determine|develop|devise|"
    r"differentiate|discuss|distinguish|draft|draw|estimate|evaluate|examine|explain|find|formulate|give|identify|"
    r"illustrate|interpret|justify|label|list|match|name|outline|plan|predict|prepare|prioriti[sz]e|propose|prove|"
    r"rank|recommend|relate|select|show|sketch|solve|state|suggest|summari[sz]e|update|use|using|write|"
    r"how|what|why|which|when|where|who|whether|true or false|fill in)\b",
    re.I,
)

_STOP = set(
    """the a an and or of to in for on with by from at as is are be this that these those it its their they them
    what which how why when where who whom whose than then into about using use used your you can could should
    would will must may might not no does do did has have had was were been being each any all some such one two
    three four five six seven eight nine ten first second third also only more most other student students question
    questions answer marks give state describe explain discuss analyse analyze evaluate design create compare
    justify identify list apply propose recommend calculate""".split()
)


def _words(text: str) -> list[str]:
    return re.findall(r"[A-Za-z][A-Za-z'\-]*", text)


def text_problems(text: str, context: str = "") -> list[str]:
    """Reasons this text does not read like an exam question. Empty when it does."""
    t = (text or "").strip()
    words = _words(t)
    if len(words) < MIN_WORDS:
        return [f"It is too short to be a question ({len(words)} word{'s' if len(words) != 1 else ''})."]
    letters = sum(ch.isalpha() for ch in t)
    if letters < 0.5 * len(t.replace(" ", "")):
        return ["It is mostly numbers or symbols, not a question."]
    problems = []
    if _EDIT_NOTE.search(t) or (_EDIT_PHRASE.search(t) and not t.rstrip().endswith("?") and not _TASK.search(t[:60])):
        problems.append("It reads like a note about a change, not a question for students. Write the question itself.")
    if _FURNITURE.search(t):
        problems.append("It contains page header or footer text (a page number, name line or similar).")
    if _INSTRUCTION.search(t):
        problems.append("It reads like the exam's instructions, not a question.")
    if not problems and "?" not in t and not _TASK.search(f"{context} {t}"):
        problems.append("It does not ask the student to do anything. Start with the task (Explain…, Compare…) or ask a question.")
    return problems


def content_words(text: str) -> set[str]:
    """Topic words: lower-cased, plural 's' dropped, without common and task words."""
    return {w.lower().rstrip("s") for w in re.findall(r"[A-Za-z][A-Za-z\-]{2,}", text) if w.lower() not in _STOP}


def word_overlap(a: str, b: str) -> float:
    """Share of the shorter wording's topic words that the other one also uses, 0-1."""
    x, y = content_words(a), content_words(b)
    if not x or not y:
        return 0.0
    return len(x & y) / min(len(x), len(y))


_LABEL = re.compile(r"^\s*Q?\s*(\d+)\s*(?:\(\s*([a-z]|[ivx]+)\s*\))?\s*$", re.I)


def _issue(key: str, labels: list[str], message: str, level: str = "warn") -> dict[str, Any]:
    return {"key": key, "level": level, "labels": labels, "message": message}


def question_list_issues(questions: list[dict[str, Any]], total_marks: float | None) -> list[dict[str, Any]]:
    """Problems with a paper's question list. Each question: {label, context, text, marks}."""
    issues: list[dict[str, Any]] = []
    if not questions:
        return issues

    # Numbering: a gap in Q1, Q2 … or in the parts (a), (b) … of one question.
    numbers: dict[int, list[str]] = {}
    for q in questions:
        m = _LABEL.match(q["label"])
        if m:
            numbers.setdefault(int(m.group(1)), []).append((m.group(2) or "").lower())
    if numbers:
        missing = [f"Q{n}" for n in range(min(numbers), max(numbers) + 1) if n not in numbers]
        for n, parts in sorted(numbers.items()):
            letters = sorted(p for p in parts if len(p) == 1)
            if letters:
                missing += [f"Q{n}({chr(c)})" for c in range(ord("a"), ord(letters[-1])) if chr(c) not in letters]
        if missing:
            issues.append(_issue(
                "numbering", missing,
                f"The numbering skips {', '.join(missing)}. A question may have been missed when the paper was split: "
                "check the original paper, and add it or renumber.",
            ))  # fmt: skip

    # Marks.
    no_marks = [q["label"] for q in questions if not q.get("marks")]
    if no_marks and len(no_marks) < len(questions):
        issues.append(_issue("marks_missing", no_marks, f"{', '.join(no_marks)} {'has' if len(no_marks) == 1 else 'have'} no marks."))
    if total_marks and not no_marks:
        added = sum(float(q["marks"]) for q in questions)
        if abs(added - float(total_marks)) > 0.01:
            issues.append(_issue(
                "marks_total", [],
                f"The questions add up to {added:g} marks, but the paper's total is {float(total_marks):g}. "
                "A question or its marks may be missing.",
            ))  # fmt: skip

    # Items that do not read like questions.
    for q in questions:
        probs = text_problems(q["text"], q.get("context", ""))
        if probs:
            issues.append(_issue("not_a_question", [q["label"]], f"{q['label']}: {' '.join(probs)}"))
    return issues
