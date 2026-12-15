# Dataset: GAIE-801 sample course

**Self-built.** One course, condensed from real lecture slides by the project team, with two exam papers and
ground-truth labels that the team wrote. It is used for the demo, the tests and the evaluation.

| | Count |
| --- | --- |
| Lecture decks | 21 (16 PDF, 5 PPTX), 170 slides, placed on teaching weeks 1 to 16 |
| Class recording transcripts | 1 (Lecture 7, WebVTT, 10 timed cues) |
| Exam papers | 2: mid-semester (Week 9, 6 questions) and end-semester (Week 18, 10 questions) |
| Questions | 16 |
| Planted gaps | 7 (3 in the mid-semester exam, 4 in the end-semester exam) |

## Source

- **Lectures:** condensed by the team from the slides of *GAIE-801 Generative AI for Education* (MS ITL),
  taught by Dr. Sohail Iqbal at NUST-SEECS. Each sample lecture keeps the real lecture's main points in
  fewer slides and is placed on the week the course's lesson plan gives it (Week 9 is the mid-semester break).
- **Transcript, exam papers, labels:** written by the team.
- **Licence:** the lecture content is condensed from the course slides and remains the instructor's. No open-source
  licence is granted; please ask the team before reusing the code or data.

The repository holds no binary course files. The lecture decks (`.pptx`, `.pdf`), the transcript (`.vtt`)
and both papers (`.docx`) are generated from one source file,
[`backend/lectrace/sample/content.py`](../backend/lectrace/sample/content.py), when the sample course is loaded
in the app (they appear in `backend/data/sample_files/`).

## Files here

Both are generated from `content.py`; a test fails if they drift. To regenerate:

```bash
cd backend
.venv/Scripts/python -m lectrace.sample.dataset
```

### `labels.csv`: ground truth, one row per question

| Column | Values | Meaning |
| --- | --- | --- |
| `paper`, `exam_week`, `question`, `marks` | | Which question, and the week the exam is held |
| `printed_clo`, `printed_bloom` | | What the paper itself says (the mid-semester paper prints no Bloom levels) |
| `planted` | `yes` / `no` | A gap was planted in this question, so it should be flagged |
| `gap_type` | `coverage`, `timing`, `prerequisite`, `bloom_clo`, or empty | Which kind of gap |
| `coverage` | `found`, `mentioned_only`, `not_found` | Is the question's main topic in the lectures? |
| `taught_before_exam` | `yes`, `no`, `n/a` | Was that topic first taught before the exam week? (`n/a`: not in the lectures) |
| `prerequisites` | `found`, `not_found`, `n/a` | Is the background it relies on in the lectures? |
| `bloom` | Remember … Create | The Bloom level the wording actually asks for |
| `clo` | CLO-1, CLO-2, CLO-3 | The outcome the question actually assesses |
| `reason` | | Why a planted question should be flagged |
| `text` | | The question |

The seven planted gaps:

| Paper | Question | Gap |
| --- | --- | --- |
| Mid-semester | Q4 | Prerequisite: Cohen's d and the pooled standard deviation are in no lecture |
| Mid-semester | Q5 | Timing: virtual learning assistants are first taught in Week 11, after the Week 9 exam |
| Mid-semester | Q6 | Coverage: item response theory is in no lecture |
| End-semester | Q1(c) | Bloom and CLO: a recall question printed as CLO-3 at Evaluate |
| End-semester | Q2(b) | Coverage: differential privacy is in no lecture |
| End-semester | Q4 | Coverage: Gagne's nine events are only named in a list, never explained |
| End-semester | Q5 | Prerequisite: Bayes' theorem is in no lecture |

The labels were written by the two team members, not by independent faculty, and have not been checked by a
second annotator.

### `lectures.csv`: one row per lecture file

`lecture, week, title, kind (slides | transcript), format (pdf | pptx | vtt), units (slides or cues), words`.
