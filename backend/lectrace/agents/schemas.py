"""Typed contracts.

Two families live here:
  *Submission / Extracted* models are what a model is asked to return. They are
  deliberately flat (no optionals, no unions) so they survive the JSON Schema
  subset model APIs accept.
  *Finding / Result* models are what the system stores after its own checks.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

BloomLevel = Literal["Remember", "Understand", "Apply", "Analyze", "Evaluate", "Create"]
BLOOM_LEVELS: list[str] = ["Remember", "Understand", "Apply", "Analyze", "Evaluate", "Create"]
BLOOM_RANK: dict[str, int] = {name: i for i, name in enumerate(BLOOM_LEVELS)}

_BLOOM_ALIASES = {
    "c1": "Remember", "c2": "Understand", "c3": "Apply", "c4": "Analyze", "c5": "Evaluate", "c6": "Create",
    "knowledge": "Remember", "remembering": "Remember", "recall": "Remember",
    "comprehension": "Understand", "understanding": "Understand",
    "application": "Apply", "applying": "Apply",
    "analysis": "Analyze", "analyse": "Analyze", "analysing": "Analyze", "analyzing": "Analyze",
    "evaluation": "Evaluate", "evaluating": "Evaluate",
    "synthesis": "Create", "creating": "Create", "creation": "Create",
}  # fmt: skip


def normalize_bloom(value: str | None) -> str:
    """Map 'C3', 'application', 'analyse' and similar to a canonical level. '' if unknown."""
    if not value:
        return ""
    v = value.strip().lower().replace("-", "").replace(" ", "")
    v = v.removeprefix("bloom").removeprefix("level").removeprefix("bt").removeprefix("l") if v[:1] != "c" else v
    for name in BLOOM_LEVELS:
        if v == name.lower():
            return name
    if v in _BLOOM_ALIASES:
        return _BLOOM_ALIASES[v]
    if v.isdigit() and 1 <= int(v) <= 6:
        return BLOOM_LEVELS[int(v) - 1]
    return ""


def normalize_clo(value: str | None) -> str:
    """'clo 2', 'CLO2', 'CLO-02' -> 'CLO-2'. Other codes are upper-cased and kept."""
    import re

    if not value:
        return ""
    v = value.strip()
    m = re.fullmatch(r"(?i)\s*clo\s*[-_ :#]?\s*0*(\d{1,2})\s*", v)
    if m:
        return f"CLO-{int(m.group(1))}"
    return v.upper()[:24]


# =========================================================================== model-facing


class CitationIn(BaseModel):
    ref: str = Field(description="Passage reference exactly as shown in square brackets, e.g. L6-S14")
    quote: str = Field(description="5 to 30 words copied verbatim from that passage")


# ---- Concept agent


class ExtractedConcept(BaseModel):
    name: str = Field(description="Canonical short name, e.g. 'Quicksort'")
    aliases: list[str] = Field(default_factory=list, description="Other names used for it in the passages")
    depth: Literal["mentioned", "introduced", "developed"]
    summary: str = Field(description="One sentence: what this lecture says about the concept")
    refs: list[str] = Field(description="References of the passages that teach it, most relevant first")


class ExtractedRelation(BaseModel):
    prerequisite: str = Field(description="Name of the concept that is needed first")
    concept: str = Field(description="Name of the concept that builds on it")
    basis: Literal["stated", "implied"]
    ref: str = Field(default="", description="Reference of the passage showing the dependency")


class LectureConcepts(BaseModel):
    concepts: list[ExtractedConcept]
    relations: list[ExtractedRelation] = Field(default_factory=list)


class MergeGroup(BaseModel):
    canonical: str = Field(description="Best name for the merged concept")
    ids: list[int] = Field(description="Ids of the entries that are the same concept")


class DomainEdge(BaseModel):
    prerequisite_id: int
    concept_id: int
    confidence: float = Field(ge=0, le=1)


class Consolidation(BaseModel):
    merges: list[MergeGroup] = Field(default_factory=list)
    edges: list[DomainEdge] = Field(default_factory=list)


# ---- Coverage agent


class RequiredConceptIn(BaseModel):
    name: str = Field(description="Concept the question requires, named as a lecture would name it")
    role: Literal["core", "prerequisite"]
    why_needed: str = Field(description="One short sentence: why answering needs this")
    status: Literal["evidence_found", "mentioned_only", "no_evidence", "assumed_prior"]
    citations: list[CitationIn] = Field(default_factory=list)


class CoverageSubmission(BaseModel):
    topic: str = Field(description="What the question is about, in a few words")
    concepts: list[RequiredConceptIn] = Field(min_length=1, max_length=8)


# ---- Answer agent


class AnswerStepIn(BaseModel):
    claim: str = Field(description="One statement the answer depends on")
    citations: list[CitationIn] = Field(default_factory=list)


class AnswerSubmission(BaseModel):
    answerable: Literal["fully", "partially", "no"]
    steps: list[AnswerStepIn] = Field(default_factory=list, max_length=8)
    missing: list[str] = Field(
        default_factory=list, description="Knowledge the answer needs that the lecture passages do not contain"
    )


# ---- Verifier agent


class ClaimVerdictIn(BaseModel):
    id: str = Field(description="The item id exactly as given, e.g. A2 or R1")
    verdict: Literal["supported", "partially_supported", "not_supported"]
    ref: str = Field(default="", description="For RECHECK items: the passage that teaches the concept, else empty")
    quote: str = Field(default="", description="For RECHECK items judged supported: 5 to 30 words copied from that passage")
    reason: str = Field(description="One sentence")


class VerifierSubmission(BaseModel):
    verdicts: list[ClaimVerdictIn]


# ---- Bloom + OBE agent


class BloomSubmission(BaseModel):
    bloom_level: BloomLevel
    bloom_rationale: str = Field(description="One or two sentences on the thinking the question demands")
    confidence: float = Field(ge=0, le=1)
    runner_up: Literal["Remember", "Understand", "Apply", "Analyze", "Evaluate", "Create", "None"] = "None"
    clo_code: str = Field(default="", description="Code of the best-matching CLO, or empty if none fits")
    clo_fit: Literal["strong", "partial", "none"]
    clo_rationale: str = Field(default="", description="One sentence on why this CLO fits or why none does")


# ---- Fix agent


class FixSubmission(BaseModel):
    can_fix: bool
    rewritten_question: str = Field(default="", description="The full rewritten question text; empty if can_fix is false")
    change_summary: str = Field(default="", description="One or two sentences: what changed and why it now passes")
    citations: list[CitationIn] = Field(default_factory=list)
    reason_if_not: str = Field(default="", description="If can_fix is false: why no faithful rewrite exists")


# ---- Paper parsing


class ParsedQuestionIn(BaseModel):
    label: str = Field(description="e.g. Q1, Q2(a)")
    context: str = Field(default="", description="Shared introduction for multi-part questions, else empty")
    text: str = Field(description="The question text, copied exactly")
    marks: float = Field(default=0, ge=0, description="0 if not stated")
    clo: str = Field(default="", description="e.g. CLO-2 if printed, else empty")
    bloom: str = Field(default="", description="Bloom level if printed, else empty")


class ParsedPaperIn(BaseModel):
    title: str = ""
    instructions: str = ""
    total_marks: float = Field(default=0, ge=0)
    questions: list[ParsedQuestionIn]


# =========================================================================== stored results

CitationStatus = Literal["verified", "quote_mismatch", "unknown_ref", "out_of_window"]
Support = Literal["supported", "partially_supported", "not_supported", "attested", "unchecked"]
ConceptStatus = Literal[
    "evidence_found", "mentioned_only", "no_evidence", "assumed_prior", "attested", "taught_later"
]
CheckStatus = Literal["pass", "warn", "fail", "skipped"]
Verdict = Literal["pass", "flag", "fail", "error"]


class VerifiedCitation(BaseModel):
    ref: str
    label: str = ""  # "Lecture 6 · Slide 14"
    week: int = 0
    lecture_no: int = 0
    lecture_id: int | None = None
    source: str = "lecture"
    quote: str = ""
    quote_match: float = 0.0  # 0-100, how closely the quote matches the passage text
    status: CitationStatus = "verified"
    support: Support = "unchecked"
    reason: str = ""

    @property
    def usable(self) -> bool:
        """Passed the code checks and was not rejected by the Verifier."""
        return self.status == "verified" and self.support != "not_supported"


class ConceptFinding(BaseModel):
    name: str
    role: Literal["core", "prerequisite"]
    why_needed: str = ""
    claimed_status: str = ""
    status: ConceptStatus
    citations: list[VerifiedCitation] = Field(default_factory=list)
    first_week: int | None = None  # earliest week with usable evidence
    graph_node: str | None = None
    origin: Literal["coverage_agent", "concept_graph", "verifier_recheck"] = "coverage_agent"
    note: str = ""


class AnswerStep(BaseModel):
    claim: str
    citations: list[VerifiedCitation] = Field(default_factory=list)
    support: Literal[
        "supported", "partially_supported", "not_supported", "attested", "uncited", "unchecked"
    ] = "uncited"
    reason: str = ""


class AnswerFinding(BaseModel):
    answerable: Literal["fully", "partially", "no"] = "no"
    steps: list[AnswerStep] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    support_score: float = 0.0  # share of steps the Verifier confirmed


class BloomFinding(BaseModel):
    level: str = ""
    rationale: str = ""
    confidence: float = 0.0
    runner_up: str = ""
    lexicon_level: str = ""  # level suggested by the opening verb alone
    lexicon_verb: str = ""
    clo_code: str = ""
    clo_fit: str = "none"
    clo_rationale: str = ""
    clo_level: str = ""  # Bloom level the mapped CLO is written at
    declared_clo: str = ""
    declared_bloom: str = ""
    needs_confirmation: bool = False


class Check(BaseModel):
    key: Literal["coverage", "prerequisites", "timing", "grounding", "bloom_clo", "topic"]
    title: str
    status: CheckStatus
    summary: str
    items: list[str] = Field(default_factory=list)


class FixInfo(BaseModel):
    attempt: int
    can_fix: bool
    change_summary: str = ""
    reason: str = ""
    citations: list[VerifiedCitation] = Field(default_factory=list)
    addressed: list[str] = Field(default_factory=list)  # check keys the rewrite set out to fix
    target_bloom: str = ""  # Bloom level the rewrite had to keep or reach
    target_clo: str = ""  # CLO the rewrite had to stay on


class QuestionAuditResult(BaseModel):
    question_id: int
    label: str
    text: str
    context: str = ""
    attempt: int = 0
    origin: Literal["original", "fix", "teacher_edit"] = "original"
    verdict: Verdict = "pass"
    checks: list[Check] = Field(default_factory=list)
    topic: str = ""
    concepts: list[ConceptFinding] = Field(default_factory=list)
    answer: AnswerFinding = Field(default_factory=AnswerFinding)
    bloom: BloomFinding = Field(default_factory=BloomFinding)
    fix: FixInfo | None = None  # the Fix agent output that produced this wording
    notes: list[str] = Field(default_factory=list)
    error: str = ""
    seconds: float = 0.0

    @field_validator("seconds")
    @classmethod
    def _round(cls, v: float) -> float:
        return round(v, 2)

    def check(self, key: str) -> Check | None:
        return next((c for c in self.checks if c.key == key), None)

    def failing(self) -> list[Check]:
        return [c for c in self.checks if c.status == "fail"]


# =========================================================================== department rules


class DeptRules(BaseModel):
    """Paper-setting rules. Defaults are permissive; a department tightens them."""

    require_clo: bool = True  # every question must map to a course CLO
    bloom_alignment: Literal["off", "within_one", "exact", "at_most"] = "within_one"
    # How a question's Bloom level may relate to the level its CLO is written at.
    #   within_one: at most one level away.  exact: same level.  at_most: not above the CLO level.
    max_lower_order_pct: float | None = Field(default=None, ge=0, le=100)  # Remember + Understand share of marks
    min_higher_order_pct: float | None = Field(default=None, ge=0, le=100)  # Analyze and above share of marks
    require_all_clos_assessed: bool = False
    expected_total_marks: float | None = Field(default=None, gt=0, le=1000)

    @field_validator("expected_total_marks", mode="before")
    @classmethod
    def _zero_is_unset(cls, v):
        # Older saved rules may hold 0 for "no expected total"; read it as unset.
        return None if v == 0 else v
