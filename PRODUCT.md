# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Primary: university teachers and exam committees who set quizzes, midterms and finals. They are in the days before an exam, holding a draft paper and the lectures they actually delivered, and need to know whether every question is fair: taught before the paper is sat, answerable from the course material, aligned to a course learning outcome (CLO) at the intended Bloom level.

Secondary: evaluators of the project (instructors of the Generative AI course it was built for) who need to see the agent architecture, the accuracy safeguards and the evaluation method.

## Product Purpose

Lectrace audits an exam paper against the lectures that were actually delivered, by teaching week. It repairs questions that do not hold up, audits the repairs again, and hands the teacher a revised paper (.docx), an audit report (.docx) and an OBE sheet (.xlsx). The teacher approves every change. Success: a teacher sits an exam knowing that no question tests something students were never taught, and can defend any question with a lecture citation.

## Positioning

Every verdict is traced to a specific lecture passage and teaching week, and the model is never the last word on a fact the system can check in code: citations are resolved against the database, quotes must be found in the cited passage, a separate Verifier agent judges each claim, timing comes from lecture records, and pass/flag verdicts are computed in plain code. Wording is careful by design: "no evidence found in the uploaded lectures", never "not taught".

## Operating Context

- Runs locally on one machine: FastAPI backend on 127.0.0.1:8000, Next.js web app on localhost:3000, no login.
- Workflow: create a course, upload lectures (PPTX, PDF, DOCX, text, VTT transcripts, or video/audio class recordings, optionally with their transcript) each tagged with its teaching week, define CLOs/PLOs and department rules, build the concept graph, add a paper and confirm its question split, run the audit, review each question (approve, edit, or attest "covered verbally" / "assumed prior knowledge"), export.
- Agents: Concept (graph), Coverage, Answer, Verifier, Bloom + OBE, Fix. Up to two rewrites per failing question, each re-audited.
- Gemini API for model calls (stateless, store=false); embeddings (bge-small-en-v1.5) computed locally; responses cached in SQLite.

## Capabilities and Constraints

- Without a Gemini key: upload and search lectures, define outcomes, parse and edit papers. Concept graph and audits need the key.
- Verdicts: pass, pass with notes, flagged, not audited.
- Terminology: course, lecture, teaching week, paper, question, audit, run, citation/passage reference, concept graph, CLO, PLO, Bloom level, OBE sheet, attestation.
- Not a hosted service; must not be exposed to a network as-is.

## Brand Commitments

- Name: Lectrace AI. Tagline: "Every question, traced to the lecture."
- Voice: plain, precise, careful about claims; addresses the teacher directly; never overstates what the model knows.
- Visual identity: premium black and white, with red reserved for questions that need attention (user decision, 2026-12-02; replaces the earlier looks).
- Wording: plain language a teacher understands on the first read, no jargon (user decision, 2026-12-02). Vocabulary table in DESIGN.md.

## Evidence on Hand

- The sample course (backend/lectrace/sample, backend/data/sample_files): GAIE-801 Generative AI for Education (MS ITL, Dr. Sohail Iqbal, NUST-SEECS), 21 lectures condensed from the real course slides and placed on the lesson plan's weeks 1 to 16 (Week 9 is the mid-semester break), a class recording transcript for Lecture 7, a mid-semester exam in Week 9 with three planted gaps, and an end-semester exam in Week 18 with four. This is the only demonstration material.
- README facts: six agents, 142 tests, roughly 60 to 150 model calls for a ten-question paper on first run, cached re-runs.
- No evaluation results, users, institutions, testimonials or metrics may be claimed. None exist yet.
- Credits: built by Faaiz Muzzammil and Muhammad Masood Zaman for a Generative AI course.

## Product Principles

1. The teacher decides. Nothing in the paper changes without approval.
2. Show the evidence, not the confidence: every claim links to a passage and a week.
3. Say what the system checked, and what it could not.
4. Local and private by default.

## Accessibility & Inclusion

Status must never rely on colour alone (verdicts readable by shape and text). Keyboard operable throughout; respect reduced motion.
