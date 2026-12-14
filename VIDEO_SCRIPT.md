# Lectrace AI: demo video script

Target length: about 7 minutes. Speaking pace is about 150 words a minute, so each section's word count is set to fit its time limit.

1. Introduction (0:00–0:30)

[Screen: title card "Lectrace AI: Every question, traced to the lecture", with both names]

**Video 01 - Masood:** Hi! I'm Muhammad Masood Zaman.

**Faaiz:** and I'm Faaiz Muzzammil and this is lectrace AI.

**Faaiz:** Here's what lectrace is about. After almost every exam, a student says a question wasn't taught and the teacher says it was, and nobody can prove either side. Teachers also spend hours matching every question to course outcomes by hand for accreditation. Lectrace checks the paper against the lectures before the exam is sat, and does the outcome mapping for you.

---

## 2. Approach (0:30–2:15)

[Screen: architecture slide. Lectures and paper go in, six agents in the middle, a revised paper, an audit report and an OBE sheet come out]

**Video 02 - Masood:** The teacher uploads two things: their lectures, each marked with its week, and a draft exam. Lectures can be slides, notes or class recordings. For every question, Lectrace checks four things:
- Was it taught?
- Was it taught before the exam?
- Were the basics behind it taught?
- Does it match the right Bloom level and course outcome?

**Faaiz:** Our AI technique is retrieval-augmented generation with a team of LLM agents. We use Google's Gemini models, coordinated with LangGraph. A Concept agent builds a graph of what was taught, in which week, and what depends on what. Then for each question, a Coverage agent finds where the lectures teach it, an Answer agent tries to answer it using only lectures given before the exam, a Verifier agent checks every citation, and a Bloom and OBE agent classifies the question. If a question fails, a Fix agent rewrites it, and the rewrite goes through the same audit again.

[Screen: the "How accuracy is protected" table from the README]

**Video 03 - Masood:** The AI never has the final say. Code checks that every citation points to a real slide and that every quote is really there. A Verifier agent double-checks each claim. The Answer agent can only read lectures from before the exam. Pass or flag is decided by code, and nothing changes without the teacher's approval.

**Faaiz:** For data, we used the Generative AI for Education course. That's 21 lectures built from the real course slides, as PowerPoint and PDF, plus one class recording transcript. We set two exams with 16 questions in total and planted seven problems in them: topics never taught, a topic tested before it was taught, missing prerequisites, a topic that's only named in passing, and a Bloom-level mismatch. For every question, we wrote down what a careful reviewer would mark, and we test against that.

*(about 330 words, 1:45)*

---

## 3. Live demo (2:15–5:15)

[Screen: terminal on the left showing the backend log, browser on the right showing the course page]

**Faaiz:** 

### Successful case: Q5

[Open Q5]

**Faaiz:** 

[Click the citation so the slide passage opens]

**Faaiz:** Every finding links to the exact passage, so the teacher can check it in one click. The Fix agent rewrote the question, and its second rewrite passed the re-audit, so it's offered as a suggestion. Question 6 is similar: item response theory isn't in any lecture, and that's flagged too.

### Unsuccessful case: Q4

[Open Q4, then the history of its attempts]

**Faaiz:** Here's where the AI didn't succeed. Question 4 needs Cohen's d with a pooled standard deviation, and Lectrace correctly found that no lecture teaches it. But both of the Fix agent's rewrites failed their own re-audit. The first one drifted from Apply up to Analyze, and the second jumped to Create and to the wrong course outcome. After two tries, Lectrace stops and hands the question to the teacher. It doesn't pass off a bad rewrite.

[Cut past the one-minute re-audit if needed]

### Export

**Faaiz:** Finally, I approve the changes and download the revised paper, the check report and the OBE sheet.

[Open the Word file, then the Excel OBE sheet: each question with its CLO, Bloom level and marks]

*(about 430 words of speech, plus actions and cuts, 3:00)*

---

## 4. Results and conclusion (5:15–7:00)

[Screen: results slide]

**Faaiz:** On the mid-semester paper, Lectrace flagged all three planted problems, each for the right reason: a missing prerequisite, a timing gap and a topic with no coverage. None of the three sound questions was flagged. Its Bloom levels matched our labels on four of six questions. Two of the three flagged questions got a rewrite that passed re-audit, and the third went to the teacher, as you saw.

> **Optional:** If you run the evaluation harness before recording (see the notes after the script), replace the paragraph above with:
>
> "Against a plain single-prompt baseline on the same papers and labels, over five runs: precision was [X] against [Y], recall [X] against [Y], Bloom agreement had a Cohen's kappa of [X] against [Y], and results were consistent across runs [X]% of the time against [Y]%. [X]% of Lectrace's citations pointed to a real slide with the quoted words in it, against [Y]% for the plain prompt. [X]% of rewrites passed re-audit, and we judged [X]% usable as they were."
>
> Take every number from the "Both papers" rows of `results/metrics.csv`, and put the same numbers on the results slide.

**Video 04 - Masood:** It has limits. It's cautious, so even good questions can get a note. It only knows what's uploaded, so anything said in an unrecorded class must be marked "covered verbally".

**Faaiz:** That's Lectrace: every question, traced to the lecture. Thanks for watching.

*(about 280 words, 1:50)*

---

## Notes for the team (not to be read aloud)

**Where the numbers come from.** The results paragraph uses your saved mid-semester run (run 11, 14 December), checked against the reference labels in `data/labels.csv` (exported from `backend/lectrace/sample/content.py`):

- Flagged ("Needs attention"): Q4, Q5 and Q6, which are the planted ones. Q1, Q2 and Q3 passed with a note.
- Bloom matches: Q1, Q2, Q5 and Q6. Q3 and Q4 were read as Apply where the label says Analyze.
- Rewrites: Q5 passed on its second rewrite and Q6 on its first. Both of Q4's rewrites failed, and your own edit passed (run 12).
- Cost: 103 model calls, 332 seconds and about 209,000 input tokens.

**What changed from your draft:**

- Added the project's name. The rubric asks for the title in the introduction, and your draft never said it.
- Corrected the data claims. Faculty didn't label the questions and no questions were "added". The real setup is 21 lectures, 16 questions and seven planted problems, with labels you wrote yourselves.
- Replaced the made-up Q4 example (recurrence relations, Lecture 6, slide 14) with what the app actually finds.
- Changed the "same difficulty, still matches" claim. On Q4 it was false, and that failure now serves as your required unsuccessful case.
- Replaced the metrics with ones you actually have. The comparison with the baseline only exists once you run the evaluation harness.
- Added lessons learned and limitations, which the rubric requires.

**To get the baseline numbers** (this takes a while and uses your Gemini quota: both papers, 5 runs each; at about 100 calls per six questions that is well over 1,000 model calls):

```powershell
cd backend
.venv\Scripts\python -m lectrace.eval --sample --runs 5
```

It writes `results/metrics.csv`, `results/results.md` and `results/fix_review.csv`. Mark each row of `fix_review.csv` y/n, then run `.venv\Scripts\python -m lectrace.eval --score-review` to add "fixes accepted" to `metrics.csv`. Use `--papers mid --runs 1` for a cheap trial run first.

**On the end-semester exam:** run 13 was cancelled after 5 of 10 questions. Don't claim results for it unless you rerun it.
