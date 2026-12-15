<div align="center">

<img src="frontend/app/icon.svg" width="72" height="72" alt="Lectrace AI logo">

# Lectrace AI

**Every question, traced to the lecture.**

Lectrace AI checks an exam paper against the lectures that were actually taught, week by week.<br>
It rewrites the questions that don't hold up, checks the rewrites again, and gives the teacher<br>
a revised paper, an audit report and an OBE sheet. Nothing changes without the teacher's approval.

<br>

![Python](https://img.shields.io/badge/Python-3.11+-000000?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-000000?style=flat-square&logo=fastapi&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-000000?style=flat-square&logo=langchain&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-16-000000?style=flat-square&logo=nextdotjs&logoColor=white)
![React](https://img.shields.io/badge/React-19-000000?style=flat-square&logo=react&logoColor=white)
![Gemini](https://img.shields.io/badge/Gemini_API-000000?style=flat-square&logo=googlegemini&logoColor=white)
![Tests](https://img.shields.io/badge/tests-149-000000?style=flat-square)

**[Live demo](https://lectrace-ai.vercel.app)** · [Try it](#try-it-in-a-few-minutes) · [How it works](#how-it-works) · [Quick start](#quick-start) · [Data](#data) · [Accuracy](#how-accuracy-is-protected) · [Evaluation](#evaluation) · [Results](#results) · [Failure cases](#failure-cases) · [Limitations](#limitations) · [Team](#team) · [Credits](#credits)

</div>

<br>

## The problem

Before an exam, a teacher needs to know four things about each question:

- Was its topic **taught before the exam**?
- Can it be **answered from the course material**?
- Is it at the **Bloom level** the teacher intended?
- Does it match a **course learning outcome (CLO)**?

Checking this by hand, question by question against weeks of slides, takes a long time and things get missed. Lectrace does the check and backs every verdict with the lecture passage and teaching week it relied on. **The teacher still makes every decision.**

**Who it's for:** university teachers and exam committees in the days before a quiz, midterm or final, holding a draft paper and the lectures they actually gave. Departments that report on outcome-based education (OBE) also get the CLO and Bloom mapping for each question, which they otherwise build by hand.

<br>

## Try it in a few minutes

No installation or key needed. The submitted version is tagged [`final`](https://github.com/Faaiz-Muzzammil/lectrace-ai/tree/final).

1. Open the [live demo](https://lectrace-ai.vercel.app) and choose **Try the sample course**. If nobody has used it for a while, the server may take up to a minute to wake.
2. Open the **Mid-Semester Exam** (Week 9, six questions). Three of its questions have a planted problem.
3. Choose **Check the exam** and watch the agents work. A full check took five to seven minutes in our runs.
4. Open a flagged question to see the lecture evidence, then approve, edit or reject the suggested wording.
5. Download the revised paper, the check report and the outcomes sheet.

<br>

## How it works

```mermaid
flowchart LR
    A[Upload lectures<br/>tagged by week] --> B[Concept graph]
    P[Draft paper] --> Q[Split into<br/>questions]
    B --> AUD
    Q --> AUD

    subgraph AUD [Audit, per question]
        direction LR
        S((start)) --> C[Coverage]
        S --> AN[Answer]
        S --> BL[Bloom + OBE]
        C --> V[Verifier]
        AN --> V
        V --> J{{Judge<br/>plain code}}
        BL --> J
        J -- flagged --> F[Fix]
        F -- rewrite, up to 2 tries --> S
    end

    J -- pass --> R[Teacher review]
    F -- no faithful rewrite --> R
    R --> E[Export<br/>.docx · .docx · .xlsx]
```

| Step | What happens |
| --- | --- |
| **1 · Upload** | Lecture slides, notes, transcripts (PPTX, PDF, DOCX, text, VTT, SRT) and class recordings (MP4, MOV, WebM, MP3, M4A, WAV and more), each tagged with the week it was taught, plus the draft paper. A recording can come with its transcript; without one, Gemini transcribes it. |
| **2 · Concept graph** | The **Concept** agent records each concept, the week it was first taught, and the concepts it depends on. |
| **3 · Audit** | For every question: **Coverage** lists what a student must know and finds where the lectures teach it. **Answer** tries to answer using only lectures taught by the exam week. **Bloom + OBE** picks the Bloom level and the matching course outcome. **Verifier** checks every citation, and looks again before anything is reported as missing. |
| **4 · Fix** | A flagged question goes to the **Fix** agent. Its rewrite is audited again by the same agents. After two tries, the question is left for the teacher. |
| **5 · Review** | The teacher approves a rewrite, rejects it (the original wording stays), edits it (the edit is audited too), or records that a topic was *covered verbally* or is *assumed prior knowledge*. |
| **6 · Export** | Revised paper (`.docx`), audit report (`.docx`) and OBE sheet (`.xlsx`). |

All the questions in a paper are audited at the same time (LangGraph `Send` fan-out), and each result appears in the web app as soon as it is ready.

Slides and papers are read with python-pptx, python-docx and PyMuPDF, keeping each slide's or page's number so a citation can point at it. [Docling](https://github.com/docling-project/docling) is optional: when it is installed, it reads PDFs that turn out to be scanned images.

### Why retrieval and agents

The technique is **retrieval-augmented generation with a team of LLM agents** (Gemini, coordinated by LangGraph). We chose it over the alternatives because of what a teacher needs from the answer:

- **Evidence, not an opinion.** Each verdict has to point at a slide and a week. Retrieval over the uploaded lectures gives the model passages with references it can cite, and code can then check those references. A single prompt holding the whole course gives no checkable trail, and a large course does not fit in it: that is our [baseline](#evaluation).
- **Time matters.** "Taught before the exam" is a filter on the lecture's week. With retrieval, the Answer agent's search tool simply cannot return later lectures. A single prompt can only be asked to ignore them.
- **No training data.** There is no labelled set of exam questions per course, and the lectures change every term, so fine-tuning a model is not an option. Retrieval works on whatever the teacher uploads today.
- **Separate questions, separate agents.** Coverage, answerability, Bloom/CLO and rewriting are different questions with different evidence. Splitting them keeps each prompt short (which matters on a free-tier quota), lets each agent have only the tools it needs, and lets a separate Verifier judge claims it did not make.
- **A bounded repair loop.** LangGraph runs the three checks in parallel and makes "fix, then audit again, at most twice" an explicit graph rather than a hope inside one prompt.
- **Local embeddings.** `bge-small-en-v1.5` runs on the teacher's machine through FastEmbed: free, fast enough, and lecture text is not sent anywhere to be indexed.

### Lecture recordings

A class recording (video or audio) becomes timed transcript passages, so a citation reads *Lecture 4 · 12:30-13:45* and the teacher can play that moment.

| You upload | What becomes the lecture text |
| --- | --- |
| Recording + its transcript (`.vtt`, `.srt`, `.txt`, `.md`) | Your transcript, word for word. For a video, Gemini adds what was on screen (slides, the board, equations, code), attached to the passage playing at that moment. Works without an API key, minus the on-screen notes. |
| Recording only | Gemini transcribes the speech and, for a video, what was on screen. Needs an API key. |

Text written by the model is marked *transcribed by AI* or *described by AI* wherever it is quoted. Drop a recording and its transcript together with the same name (`lecture-4.mp4`, `lecture-4.vtt`) and they are paired automatically. In the app, the lecture view plays the recording with the transcript following along, and every cited passage opens at its moment with a **Play the cited part** button.

<br>

## Quick start

**Requirements:** Python 3.11+ (the scripts use 3.12), Node.js 20.9+, and a Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey).

```bash
git clone https://github.com/Faaiz-Muzzammil/lectrace-ai.git
cd lectrace-ai
```

### Windows: one command

```powershell
.\run.ps1 -Setup        # first time: installs everything and creates backend\.env
# add your key to backend\.env  →  GEMINI_API_KEY=...
.\run.ps1               # starts the API and the web app in two windows
```

### By hand (any OS)

```bash
# Backend: API on http://127.0.0.1:8000
cd backend
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt     # macOS/Linux: .venv/bin/python
cp .env.example .env                                         # then set GEMINI_API_KEY
.venv/Scripts/python -m lectrace.check                       # optional: tests the key with two small calls
.venv/Scripts/python -m lectrace

# Frontend: web app on http://localhost:3000
cd ../frontend
npm install
npm run dev
```

Open **http://localhost:3000** and choose **Try the sample course**.

> [!NOTE]
> The first lecture upload downloads the embedding model (`bge-small-en-v1.5`, about 130 MB) once.
> Without an API key you can still upload and search lectures, define outcomes, and parse and edit papers. The concept graph and audits need the model, and a recording needs its transcript attached.

<br>

### Live demo

**https://lectrace-ai.vercel.app** runs the same code: the web app on Vercel, the API on [Modal](https://modal.com) (`deploy/modal_app.py`).

- Everyone who opens the demo shares one database, and it resets when the API has been idle for 20 minutes. Choose **Try the sample course** to start again.
- The first request after an idle spell wakes the API, which can take from a few seconds to a minute.
- The demo key is on Gemini's free tier, so your own exam papers are split by rules and are not audited (see [Privacy and scope](#privacy-and-scope)). The sample course is audited in full.
- Don't upload unreleased exam papers to the demo: anyone with the link can see them until it resets.

**Updating the demo.** Every push to `main` rebuilds the web app on Vercel, which is connected to this repository. The API does not redeploy on push: after changing `backend/`, run `modal deploy deploy/modal_app.py`.

**Deploying your own copy.**

1. **API on Modal** (the free Starter plan covers a demo):
   ```bash
   pip install modal
   modal token new                      # log in
   python deploy/modal_secret.py        # stores GEMINI_API_KEY from backend/.env as a Modal secret
   modal deploy deploy/modal_app.py     # prints the API address
   ```
   The model and rate settings are copied from `backend/.env`. The API accepts changes only from `https://lectrace-ai.vercel.app`; set `LECTRACE_WEB_ORIGIN` to your own web app's address when you run `modal deploy`.
2. **Web app on Vercel:** import this repository, set **Root Directory** to `frontend`, and add the environment variable `NEXT_PUBLIC_API_URL` with the API address from step 1.

The browser only ever talks to the web app's own address: `next.config.mjs` passes `/api` on to the hosted API. A school or office network that allows the site therefore allows the whole app, even if it blocks the API's host.

The API can't run on Vercel itself: it needs a long-lived process for audit runs and more room than a serverless function allows.

<br>

## Data

The dataset is in [`data/`](data/). It is **self-built**: one course, condensed by the team from real lecture slides, with two exam papers and ground-truth labels the team wrote. [`data/README.md`](data/README.md) describes it in full.

| | |
| --- | --- |
| Course | **GAIE-801 Generative AI for Education** (MS ITL), from AI foundations to educational leadership |
| Lecture decks | **21** (16 PDF, 5 PPTX; 170 slides) on teaching weeks 1 to 16, plus **1** class recording transcript |
| Exam papers | **2**: mid-semester (Week 9, 6 questions) and end-semester (Week 18, 10 questions) |
| Questions | **16**, of which **7** have a planted gap (3 and 4) |
| Labels | [`data/labels.csv`](data/labels.csv): coverage, taught before the exam, prerequisites, Bloom level, CLO and the planted gap for every question |
| Source | Lectures condensed from Dr. Sohail Iqbal's GAIE-801 slides (NUST-SEECS). Transcript, papers and labels written by the team. |
| Licence | Lecture content is condensed from the course slides and remains the instructor's. No open-source licence is granted; please ask the team before reusing the code or data. |

The planted gaps cover every kind of problem Lectrace checks for: a topic in no lecture, a topic only named in passing, a topic taught after the exam, a missing prerequisite, and a question whose Bloom level does not fit its CLO.

The repository holds no binary course files. The decks, transcript and papers are generated from [`backend/lectrace/sample/content.py`](backend/lectrace/sample/content.py) when you choose **Try the sample course**, and `data/labels.csv` is exported from the same file (`python -m lectrace.sample.dataset`; a test fails if they drift apart).

<br>

## How accuracy is protected

> The model is never the last word on a fact the system can check itself.

| Risk | What stops it |
| --- | --- |
| A citation to a slide that doesn't exist | References are looked up in the database in code. Unknown ones are thrown away. |
| A made-up quote | The quoted words must appear in the cited passage (close match, or exact for short quotes). The agent gets two chances to correct it, then the citation is dropped. |
| A real passage that doesn't support the claim | The **Verifier** judges each claim against the full passage, separately from the agent that made it. |
| A false "no evidence" flag | Before a concept is reported missing, the Verifier is shown the closest passages and asked whether any of them teaches it. |
| The Answer agent using what it already knows | Its search tool is limited in code to lectures taught by the exam week, and every step must carry a verified citation. |
| A rewrite that still fails | Every rewrite is audited again by the same agents before the teacher sees it as a suggestion. |
| An unreliable Bloom label | Reported with a confidence, a second choice and a separate reading from the question's verbs. Uncertain labels become notes for the teacher, never automatic failures. |
| Timing mistakes | Weeks come from the lecture records. Verdicts are computed in code, not by the model. |
| A transcription mistake in a recording | The teacher's own transcript is used as written when attached. Text the model transcribed is marked as AI-written, and every cited passage plays the moment it came from, so the teacher can check it. |
| Instructions hidden in a slide or a paper | Lecture and paper text is passed as data, with an explicit instruction not to follow anything inside it. Agents can only call the read-only tools they are given. |
| A teacher's decision being ignored | Attestations ("covered verbally", "assumed prior knowledge") are matched in code and always take effect on the next audit. |

Verdicts (**pass**, **pass with notes**, **flagged**) come from [`backend/lectrace/pipeline/judge.py`](backend/lectrace/pipeline/judge.py), which is plain code. The wording is deliberately careful: reports say *"no evidence found in the uploaded lectures"*, never *"not taught"*.

<br>

## Configuration

All settings live in `backend/.env`. Start from [`backend/.env.example`](backend/.env.example), which explains each one.

| Setting | Default | Meaning |
| --- | --- | --- |
| `GEMINI_API_KEY` | none | Required for the concept graph and audits. |
| `LECTRACE_GEMINI_PAID_TIER` | `false` | Set to `true` only for a paid-tier key. Until then, your own papers are split into questions by rules and can't be audited. The sample course still works. |
| `GEMINI_MODEL` | `gemini-3.8-flash` | Any Gemini model that supports function calling. |
| `GEMINI_FALLBACK_MODELS` | see example | Models tried in order when the main one is busy or out of quota. |
| `LECTRACE_LLM_RPM` | `10` | Model calls per minute, for each model. Raise it on a paid key. |
| `LECTRACE_LLM_TPM` | `200000` | Estimated input tokens per minute. `0` turns the limit off. |
| `LECTRACE_CONCURRENCY` | `3` | Questions audited in parallel, capped at one for every 10 calls a minute. |
| `LECTRACE_THINKING_LEVEL` | `low` | How much the model reasons on each call: `minimal`, `low`, `medium`, `high` or empty. |
| `LECTRACE_MAX_FIX_ATTEMPTS` | `2` | Rewrites tried for each failing question. |
| `LECTRACE_PDF_ENGINE` | `auto` | `auto`, `native` or `docling`. |
| `LECTRACE_MAX_UPLOAD_MB` | `50` | Upload size limit. |
| `LECTRACE_MAX_MEDIA_UPLOAD_MB` | `1024` | Upload size limit for lecture recordings (video or audio). Gemini accepts up to 2000 MB. |
| `LECTRACE_CORS_ORIGINS` | `http://localhost:3000,http://127.0.0.1:3000` | The web app's address. Requests that change data from any other page are refused. |
| `LECTRACE_ALLOWED_HOSTS` | `localhost,127.0.0.1,::1` | Host names the API answers to. |
| `LECTRACE_ALLOW_REMOTE` | `false` | Must be `true` before the API will listen on anything but this machine. |
| `LECTRACE_MAX_JSON_MB` | `4` | Size limit for requests that are not file uploads. |
| `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` | none | Turn on Langfuse tracing. |

The web app reads one setting, `NEXT_PUBLIC_API_URL`: where the API is. It defaults to `http://127.0.0.1:8000`, so local use needs nothing.

**Optional extras:** `pip install -r requirements-optional.txt` adds Docling (OCR for scanned PDFs; a large install) and Langfuse.

### Cost and rate limits

A ten-question paper takes roughly **60 to 150 model calls** on its first run. Responses are cached in SQLite, so running it again on unchanged lectures costs nothing.

- Calls are paced to `LECTRACE_LLM_RPM` and `LECTRACE_LLM_TPM`. If Gemini still answers `429`, every worker using that model waits out the delay together instead of using up its retries.
- When a model is overloaded or out of daily quota, new work moves to the next model in `GEMINI_FALLBACK_MODELS`.
- A picture repeated on several slides is read only once.
- A video is read in 10-minute clips at low media resolution, so each call pays only for the minutes it reads (audio in 30-minute windows). Readings are cached by the file's content, so uploading the same recording again costs nothing.

<br>

## Evaluation

The harness runs two systems on the same questions and scores both against [`data/labels.csv`](data/labels.csv):

- **Baseline** ([`baseline.py`](backend/lectrace/eval/baseline.py)): the same Gemini model, given the same lectures, CLOs, assumed prior knowledge and paper (with its printed CLO and Bloom tags) in **one plain prompt**, asked for the same judgement (flag, Bloom level, CLO, supporting slides). No agents, no retrieval, no checking.
- **Lectrace**: the full agent pipeline.

```bash
cd backend
.venv/Scripts/python -m lectrace.eval --sample --runs 5             # both sample papers, 5 runs each
.venv/Scripts/python -m lectrace.eval --sample --papers mid --runs 1  # a quick check on one paper
.venv/Scripts/python -m lectrace.eval --paper 3 --gold labels.csv --runs 5   # your own paper and labels
```

Each run skips the response cache, so every run makes fresh model calls. Results are written to [`results/`](results/):

| Measure | `metric` in `metrics.csv` | How it is computed |
| --- | --- | --- |
| Catch rate | `precision`, `recall`, `f1` | Flags against the planted gaps, mean over runs |
| Bloom agreement | `bloom_kappa` (and weighted, exact match) | Cohen's kappa against the labelled Bloom level |
| CLO agreement | `clo_accuracy` | Share of questions mapped to the labelled CLO |
| Consistency | `consistency_identical`, `consistency_pairwise` | Share of questions with the same flag in all 5 runs |
| Citations | `citation_valid` | Share of citations whose slide exists and whose quote is found in it, checked by the same code for both systems |
| Grounding | `citation_supported` | Valid, and the Verifier agent agrees the slide supports the claim (Lectrace only) |
| Right reason | `gap_reason_match` | Of the planted gaps caught, the share flagged by the matching check |
| Repairs | `fixes_passed_reaudit` | Flagged questions whose rewrite passed the second audit |
| Fixes accepted | `fixes_accepted_by_reviewer` | Rewrites a person marked usable as-is in `results/fix_review.csv` |
| Effort | `seconds_per_paper`, `model_calls_per_paper` | Mean over runs |

Two measures need a person: mark each row of `results/fix_review.csv` with `y` or `n`, then run `python -m lectrace.eval --score-review` to write them into `metrics.csv`.

<br>

## Results

> [!NOTE]
> The five-run comparison with the baseline has not been run, so this README makes no claim that Lectrace beats a single prompt. The command above produces those numbers in `results/metrics.csv`.

What we have is two full runs of the agents on the mid-semester paper, both on 14 December 2026 with `gemini-3.5-flash-lite` as the main model, and no baseline:

| | Run 1 | Run 2 |
| --- | --- | --- |
| Sample questions checked | 6 | 5 (Q1 had been replaced by a placeholder while testing) |
| Planted gaps flagged | 3 of 3 | 3 of 3 |
| Sound questions wrongly flagged | 0 of 3 | 0 of 2 |
| Planted-gap questions with a rewrite that passed re-audit | 2 of 3 (Q5, Q6) | 1 of 3 (Q5) |
| Model calls, time | 103 calls, 332 s | 105 calls, 382 s, placeholder included |

In run 1 the Bloom levels matched our labels on 4 of 6 questions. The flags were the same in both runs, but the rewrites were not. Two runs on one short paper show that the pipeline works; they do not measure how accurate it is.

<br>

## Failure cases

**1. Both rewrites of mid-semester Q4 failed re-audit, in both runs.** Q4 needs Cohen's d with a pooled standard deviation, which no lecture explains. Lectrace flagged it correctly, but in run 1 the Fix agent's first rewrite moved the question to a different Bloom level and the second moved it to Create and to the wrong CLO. Both failed the re-audit's Bloom/CLO check (`fix_target_check` in [`judge.py`](backend/lectrace/pipeline/judge.py)), so after two tries the question went to the teacher with no suggestion. The safeguard worked: no bad rewrite was offered. But the Fix agent could not hold the target level while removing the untaught calculation, and the teacher had to write the fix (that edit then passed its own audit).

**2. Rewrites vary between runs.** Q6 (item response theory, in no lecture) got a rewrite that passed in run 1. In run 2 both rewrites asked how bias affects estimates of student ability, which the lectures do not explain either, so both were flagged for coverage and the question was left for the teacher.

**3. Bloom levels read one step low.** In run 1, Q3 and Q4 (labelled Analyze: "analyse which category…") were read as Apply. A one-step difference is inside the course's `within_one` rule, so it did not cause a false flag, but it is why Bloom agreement is reported as kappa rather than assumed.

<br>

## Limitations

- **It only knows what was uploaded.** A topic explained aloud in an unrecorded class shows as *no evidence found* until the teacher records it as *covered verbally*. This is why flags never say "not taught".
- **Pictures are a weak spot.** A concept taught only in a diagram or a screenshot depends on the model's description of that picture. If the picture was not described (no API key at upload, or judged decorative), the concept can be flagged as missing when it was on the slide.
- **Quote matching is close, not exact.** A quote counts as found when it matches the cited passage with a similarity of at least 88 out of 100; quotes under 12 characters must match exactly. This tolerates bullet and punctuation differences, and could let a slightly altered quote through.
- **Weeks, not hours.** Timing is checked by teaching week. A lecture in the same week as the exam needs both dates entered to be settled, otherwise it becomes a note for the teacher.
- **Bloom levels are judgements.** The Bloom agent reports a confidence and a second choice; uncertain levels become notes, not failures. Human raters disagree on Bloom levels too.
- **It is cautious.** Sound questions often get *passed with a note*, which the teacher has to read.
- **A small, self-built dataset.** One course, 16 questions, labelled by the two of us rather than by independent faculty, with no second annotator. Any numbers show how Lectrace behaves on this course; they do not show how it generalises.
- **Cost and quota.** A ten-question paper takes about 60 to 150 model calls on its first run. Free-tier Gemini keys allow few calls a day on Flash models, so a free key needs the Flash-Lite models (see [Configuration](#configuration)).
- **Own papers need a paid-tier key.** Until `LECTRACE_GEMINI_PAID_TIER=true`, only the sample course's papers are sent to the model (see [Privacy and scope](#privacy-and-scope)).
- **File types.** Old `.ppt` files must be converted to `.pptx`. Scanned PDFs need the optional Docling install.
- **One machine, one user.** No login, and not meant to be exposed to a network. The live demo is public, so it is shared by every visitor and resets after 20 idle minutes.
- **The baseline's prompt is capped** at 180,000 characters of lecture text; the sample course fits, a larger course would be truncated for the baseline (the harness reports this).

<br>

## Tests

```bash
cd backend
.venv/Scripts/python -m pytest
```

The **149 tests** never call Gemini. A scripted model plays each agent against the real pipeline. It makes real tool calls, quotes real passage text, and submits through the same schemas, so retrieval, citation checking, the fix loop and exports run as they do in production. The Gemini request format is checked against the installed SDK with a mock transport.

```bash
cd frontend
npm run typecheck
```

<br>

## Project layout

```
lectrace_ai/
├── run.ps1                  one-command setup and launch (Windows)
├── deploy/                  hosted demo: modal_app.py (API on Modal), modal_secret.py (stores the Gemini key)
├── data/                    the dataset: labels.csv (ground truth), lectures.csv, README
├── results/                 where the evaluation harness writes metrics.csv, results.md and fix_review.csv
├── backend/
│   ├── lectrace/
│   │   ├── agents/          Concept, Coverage, Answer, Verifier, Bloom + OBE, Fix: prompts and typed outputs
│   │   ├── pipeline/        LangGraph graphs (question_graph.py, paper_graph.py), judge.py, rules.py
│   │   ├── knowledge/       local embeddings (bge-small), ChromaDB + BM25 retrieval, NetworkX concept graph
│   │   ├── ingest/          PPTX, PDF, DOCX, text and transcript parsers; recordings (media.py)
│   │   ├── llm/             provider-neutral client: cache, rate limit, retries, tool loop; Gemini backend
│   │   ├── paper/           splitting a paper into questions (model with source matching, or rules)
│   │   ├── export/          revised paper, audit report, OBE sheet
│   │   ├── eval/            evaluation harness: baseline.py (single prompt), __main__.py (both systems), metrics.py
│   │   ├── sample/          the sample course (content.py), its files (build.py) and data/ export (dataset.py)
│   │   ├── api.py           FastAPI endpoints and input validation
│   │   └── services.py      ingestion, graph build and audit runs
│   ├── tests/               149 tests, including end-to-end runs through the real graphs
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   ├── app/
│   │   ├── (site)/          landing page and guide
│   │   └── (app)/           courses, course workspace, paper workspace
│   ├── components/          lectures, outcomes, concept graph, question review, run ledger, recording player
│   └── lib/api.ts           typed API client
├── DESIGN.md                visual system: tokens, type, components
└── PRODUCT.md               users, purpose, principles
```

### Built with

| Layer | Stack |
| --- | --- |
| Agents | LangGraph, Google Gen AI SDK (Gemini), function calling with read-only tools |
| Retrieval | ChromaDB, BM25, FastEmbed (`bge-small-en-v1.5`, runs locally), RapidFuzz |
| Concept graph | NetworkX |
| API | FastAPI, Pydantic, SQLAlchemy + SQLite |
| Documents | python-pptx, python-docx, PyMuPDF, openpyxl, Docling (optional) |
| Recordings | Gemini Files API and video clipping (`generate_content`), HTML5 media with byte-range streaming |
| Web app | Next.js, React, Tailwind CSS, Radix UI, Motion, SWR |
| Evaluation | scikit-learn, Langfuse (optional) |
| Demo hosting | Vercel (web app), Modal (API) |

<br>

## Privacy and scope

> [!IMPORTANT]
> Lectrace runs on **one machine**. The API listens on `127.0.0.1` only and has **no login**. Don't expose it to a network as it is. The [live demo](#live-demo) does, on purpose, and holds nothing but the sample course.

- The API has no login, so it guards against other web pages open in the same browser. It answers only to `localhost`, `127.0.0.1` and `::1` (no DNS rebinding). It accepts changes only from the web app's origin (no cross-site form posts). It caps request sizes before anything is written to disk. It refuses Office files that would unpack to gigabytes. It sends `no-store`, `nosniff` and frame-blocking headers. The web app sends a content security policy.
- `python -m lectrace` refuses to listen on a network address unless `LECTRACE_ALLOW_REMOTE=true`.
- The [live demo](#live-demo) is the one public instance, and it is for the sample course only. It answers to any host name (its address is assigned by Modal) but still accepts changes only from the demo web app. Its database is temporary and shared by every visitor.
- Lecture files, papers and the vector index stay in `backend/data/`. Embeddings are computed on your machine.
- Only the passages and questions an agent is working on are sent to the Gemini API, in stateless calls (`store=false`).
- A lecture recording is the one exception: it is too large to resend, so it is uploaded once through Gemini's Files API, read, and deleted from Google as soon as it has been read. Your copy stays in `backend/data/uploads/`.
- Your own exam papers are sent to Gemini only after you set `LECTRACE_GEMINI_PAID_TIER=true`. Google doesn't use paid-tier requests for training. Google gives no way to read a key's tier, so you confirm it yourself.
- Check your institution's policy and your Gemini plan's data terms before uploading exam papers that haven't been released yet.
- No model is trained on your papers.

<br>

## Our contribution

Lectrace is our own design and code. The libraries and models below do the parsing, embedding, storage, orchestration and language generation; what we built on top of them is:

- **The audit method:** six agents (Concept, Coverage, Answer, Verifier, Bloom + OBE, Fix) with their prompts, read-only tools and typed Pydantic outputs, wired as LangGraph graphs with parallel checks and a bounded fix → re-audit loop.
- **Checking in code, not by the model:** citation resolution and quote matching ([`agents/common.py`](backend/lectrace/agents/common.py)), the Verifier's second look before any "no evidence" flag, and plain-code verdicts, timing and Bloom/CLO rules ([`pipeline/judge.py`](backend/lectrace/pipeline/judge.py)).
- **Time-aware retrieval:** hybrid search (vectors + BM25) whose tools are limited to lectures taught by the exam week, and a concept graph that records the week each concept is first taught and catches prerequisites taught after the exam.
- **Teacher control:** approve, reject or edit each rewrite (edits are audited too), and attestations ("covered verbally", "assumed prior knowledge") that are applied in code on the next audit.
- **Free-tier handling:** a model client with a persistent response cache, per-model rate limits, fallback models and short, terse prompts.
- **Recordings:** class recordings and transcripts turned into timed, citable passages.
- **Outputs:** the revised paper, audit report and OBE sheet, and a before/after view.
- **The dataset and evaluation:** the sample course and its labels, the single-prompt baseline, the evaluation harness, and 149 tests with a scripted model.
- **The web app** (Next.js) and API (FastAPI).

<br>

## Team

| Member | Contribution |
| --- | --- |
| **Faaiz Muzzammil** (580525) | **Idea and development.** Came up with Lectrace: tracing each exam question back to the lectures that taught it. Built it: the agents and LangGraph pipeline, retrieval and concept graph, the API, the web app, the evaluation harness and tests, and the hosted demo. |
| **Muhammad Masood Zaman** (539471) | **Feature ideas.** Suggested ideas for features of the app. |

Built for the Generative AI for Education course.

<br>

## Credits

**Models**

| Model | Used for | Licence |
| --- | --- | --- |
| [Google Gemini](https://ai.google.dev/gemini-api) (Flash and Flash-Lite models, via the Gemini API) | every agent, the baseline, transcribing recordings, describing pictures | Gemini API terms of service |
| [BAAI `bge-small-en-v1.5`](https://huggingface.co/BAAI/bge-small-en-v1.5), run through [FastEmbed](https://github.com/qdrant/fastembed) | lecture embeddings, on the local machine | MIT |

**Libraries.** Backend: [LangGraph](https://github.com/langchain-ai/langgraph), [Google Gen AI SDK](https://github.com/googleapis/python-genai), [FastAPI](https://fastapi.tiangolo.com), [Uvicorn](https://www.uvicorn.org), [Pydantic](https://docs.pydantic.dev) and pydantic-settings, [SQLAlchemy](https://www.sqlalchemy.org) with SQLite, [ChromaDB](https://www.trychroma.com), [FastEmbed](https://github.com/qdrant/fastembed), [NetworkX](https://networkx.org), [RapidFuzz](https://github.com/rapidfuzz/RapidFuzz), [python-pptx](https://github.com/scanny/python-pptx), [python-docx](https://github.com/python-openxml/python-docx), [PyMuPDF](https://pymupdf.readthedocs.io), [openpyxl](https://openpyxl.readthedocs.io), [scikit-learn](https://scikit-learn.org) (precision, recall, Cohen's kappa), [pytest](https://pytest.org), [HTTPX](https://www.python-httpx.org); optional [Docling](https://github.com/docling-project/docling) and [Langfuse](https://langfuse.com). Web app: [Next.js](https://nextjs.org), [React](https://react.dev), [Tailwind CSS](https://tailwindcss.com), [Radix UI](https://www.radix-ui.com), [Motion](https://motion.dev), [anime.js](https://animejs.com), [SWR](https://swr.vercel.app), [Lucide](https://lucide.dev) icons, [Zod](https://zod.dev), [ansi-to-react](https://github.com/nteract/ansi-to-react), class-variance-authority, clsx, tailwind-merge and react-use-measure.

**Borrowed code.** These UI components were copied into the repository from their registries and then adapted:

| Component | Source | In |
| --- | --- | --- |
| Animated background, sliding number | [Motion Primitives](https://motion-primitives.com) by ibelick (MIT) | `frontend/components/kit/` |
| Terminal, scroll fade | [Watermelon UI](https://ui.watermelon.sh) | `frontend/components/kit/` |
| Button | [shadcn/ui](https://ui.shadcn.com) (MIT) | `frontend/components/kit/button.tsx` |
| Blur text, count up, glare hover, magnet, spotlight card | [React Bits](https://reactbits.dev) by David Haz (MIT + Commons Clause) | `frontend/components/reactbits/` |

**Fonts:** Geist and Geist Mono (Vercel), Source Serif 4 (Adobe), all under the SIL Open Font License, served through `next/font`.

**Course material:** the sample lectures are condensed from Dr. Sohail Iqbal's *GAIE-801 Generative AI for Education* slides (NUST-SEECS). See [Data](#data).

<div align="center">
<br>
<sub>Lectrace AI · Every question, traced to the lecture.</sub>
</div>
