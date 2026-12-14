import {
  ArrowRight,
  AudioLines,
  Check,
  FileSpreadsheet,
  FileText,
  Gauge,
  Lock,
  Network,
  NotebookText,
  PenLine,
  Presentation,
  SearchCheck,
  ShieldCheck,
  WandSparkles,
  X,
} from "lucide-react";
import Link from "next/link";
import type { CSSProperties } from "react";
import { Terminal } from "@/components/kit/terminal";
import { BoardChart } from "@/components/site/BoardChart";
import BlurText from "@/components/reactbits/BlurText";
import GlareHover from "@/components/reactbits/GlareHover";
import SpotlightCard from "@/components/reactbits/SpotlightCard";
import { Count } from "@/components/site/Count";
import { HeroField } from "@/components/site/HeroField";
import { HeroTitle } from "@/components/site/HeroTitle";
import { Magnetic } from "@/components/site/Magnetic";
import { SampleButton } from "@/components/site/SampleButton";
import { HeroCheck } from "@/components/site/HeroCheck";

/* Every fact on this page comes from the sample course (backend/lectrace/sample) or the README.
   Nothing here claims users, results or metrics that do not exist. */

const d = (i: number) => ({ "--d": i }) as CSSProperties;

const FACTS = [
  { n: 6, t: "AI helpers, one job each" },
  { n: 5, t: "checks on every question" },
  { n: 3, t: "files to hand in" },
  { n: 0, t: "changes without your say" },
];

const FORMATS = [
  { icon: Presentation, name: "Slides", ext: ".pptx" },
  { icon: FileText, name: "PDF handouts", ext: ".pdf" },
  { icon: NotebookText, name: "Lecture notes", ext: ".docx" },
  { icon: FileText, name: "Plain text", ext: ".txt" },
  { icon: AudioLines, name: "Class recordings", ext: ".mp4 · .vtt" },
];

const QUESTIONS = ["Q1", "Q2", "Q3", "Q4", "Q5", "Q6"];
const FLAGGED = new Set(["Q4", "Q5", "Q6"]);

const EXAM_WEEK = 9;

const GAPS = [
  {
    q: "Q4",
    marks: 5,
    text: "VanLehn (2011) reports effect sizes of 0.76 for step-based tutoring and 0.79 for human tutoring. Using Cohen's d with a pooled standard deviation, calculate the effect size for a class whose mean rose from 62 to 70…",
    chain: [{ n: "VanLehn's effect sizes", w: 4 }, { n: "Cohen's d", w: null }],
    finding: "Needs Cohen's d and a pooled standard deviation, which no lecture teaches.",
  },
  {
    q: "Q5",
    marks: 5,
    text: "Design a virtual learning assistant that answers this course's questions at any hour. Using the Jill Watson and CS50 Duck cases, state what it should be grounded in…",
    chain: [{ n: "LLMs", w: 3 }, { n: "Virtual assistants", w: 11 }],
    finding: "The exam is in Week 9. Chatbots and virtual assistants come in Week 11.",
  },
  {
    q: "Q6",
    marks: 5,
    text: "Evaluate whether item response theory gives a fairer estimate of student ability than raw percentage scores on an AI-generated quiz, using the three-parameter logistic model.",
    chain: [{ n: "Item response theory", w: null }, { n: "3PL model", w: null }],
    finding: "No lecture, slide or recording mentions it.",
  },
];

const LECTURES = [
  { w: "W4", name: "Intelligent Tutoring Systems", ext: ".pdf" },
  { w: "W4", name: "Tutoring systems, class recording", ext: ".vtt" },
  { w: "W5", name: "Educational Data Mining", ext: ".pdf" },
  { w: "W6", name: "Recommendation Systems", ext: ".pptx" },
];

const CHECKS = [
  { t: "Coverage", r: "assistants, W11", ok: true },
  { t: "Background knowledge", r: "LLMs, W3", ok: true },
  { t: "Timing", r: "after the exam", ok: false },
  { t: "Can be answered", r: "not before W9", ok: false },
  { t: "Level and outcome", r: "Create · CLO-2", ok: true },
];

const HELPERS = [
  { icon: Network, n: "Topic mapper", job: "Lists every topic in your course, the week it was first taught, and what it builds on.", bound: "Weeks come from your records, not the AI." },
  { icon: SearchCheck, n: "Coverage checker", job: "Finds where your lectures teach what each question needs.", bound: "Every finding must point to a real slide." },
  { icon: PenLine, n: "Test answerer", job: "Tries to answer the question using only lectures given before the exam.", bound: "It cannot see later lectures." },
  { icon: ShieldCheck, n: "Fact checker", job: "Re-reads every slide another helper pointed to.", bound: "Looks again before calling a topic missing." },
  { icon: Gauge, n: "Level checker", job: "Judges the Bloom level and which course outcome the question matches.", bound: "Adds a note instead of failing when unsure." },
  { icon: WandSparkles, n: "Rewriter", job: "Suggests new wording for a question that fails.", bound: "Its rewrite is checked again before you see it." },
];

const RULES = [
  { t: "Every finding points to a slide", d: "If the slide or the quote is not in your files, the finding is thrown out." },
  { t: "A second AI re-reads the evidence", d: "A separate fact checker confirms the slide says what was claimed." },
  { t: "Fixed rules decide pass or fail", d: "Teaching weeks come from your records. The verdict is worked out in plain code." },
  { t: "Your files stay on your computer", d: "Only the question and the lecture text being checked are sent to the AI." },
];

const FILES = [
  { icon: FileText, name: "Revised exam", ext: ".pdf", d: "Your approved wording, laid out as a printed paper, with optional outcome and Bloom labels.", kind: "paper" },
  { icon: FileText, name: "Check report", ext: ".pdf", d: "What was checked, where it was found, what changed and who approved it.", kind: "report" },
  { icon: FileSpreadsheet, name: "Outcomes report", ext: ".pdf", d: "Questions matched to CLOs, PLOs and Bloom levels, with totals. Also as a spreadsheet.", kind: "sheet" },
] as const;

const FAQ = [
  {
    q: "Does “not found” mean I didn’t teach it?",
    a: "No. Lectrace only knows your files, so it says “not found in your lectures”. If you covered a topic on the whiteboard, tell it, and the question is checked again with your note.",
  },
  {
    q: "What leaves my computer?",
    a: "Only the question and the lecture text being checked, sent to Gemini. It is asked not to keep a copy, and your exams do not train it. Lectures, exams and results stay in a folder on your machine.",
  },
  {
    q: "Will it change my exam?",
    a: "Not on its own. Every suggested fix waits for you: approve it, edit it, or keep your wording. You can download early; unapproved questions keep their wording and the exam is marked as a draft.",
  },
  {
    q: "What do I need to run it?",
    a: "Python 3.11+, Node.js 20+ and a free Gemini API key. One command installs everything; a second starts it. Without a key you can still upload and search lectures and add exams.",
  },
  {
    q: "How long does a check take?",
    a: "A ten-question exam takes roughly 60 to 150 AI requests the first time. Checking an unchanged exam again is free, because answers are saved.",
  },
];

export default function Landing() {
  return (
    <>
      {/* ───────────── hero: headline, then the sample course in a black app window ───────────── */}
      <section className="hero" aria-labelledby="hero-title">
        <HeroField />
        <div className="shell hero-in" data-enter>
          <div className="hero-grid">
            <div className="hero-copy">
              <HeroTitle id="hero-title" lead="Every question," accent="traced to the lecture." />
              <BlurText
                className="hero-lede"
                text="Lectrace reads your exam beside the lectures you actually gave, week by week. It circles any question about something not yet taught, suggests a fair fix, and waits for your approval."
                animateBy="words"
                delay={18}
                stepDuration={0.45}
                trigger="load"
              />
              <div className="hero-actions" style={d(3)}>
                <Magnetic>
                  <SampleButton />
                </Magnetic>
                <Link href="/#how" className="btn quiet lg">
                  See how it works
                </Link>
              </div>
            </div>
            <div className="hero-visual" style={d(2)}>
              <HeroCheck />
            </div>
          </div>
          <ul className="hero-facts" style={d(4)} aria-label="Lectrace in numbers">
            {FACTS.map((f) => (
              <li key={f.t}>
                <b>{f.n === 0 ? <Count to={0} from={9} down /> : <Count to={f.n} />}</b>
                <span>{f.t}</span>
              </li>
            ))}
          </ul>
        </div>

        <div className="shell" data-enter>
          <figure className="frame theme-dark" style={d(5)}>
            <div className="frame-bar">
              <span className="frame-dots" aria-hidden>
                <i />
                <i />
                <i />
              </span>
              <span className="frame-title">
                GAIE-801 Generative AI for Education <span>· Mid-semester, Week 9 · 30 marks</span>
              </span>
              <span className="frame-live">
                <i aria-hidden /> Sample course
              </span>
            </div>
            <BoardChart />
          </figure>
        </div>
      </section>

      {/* ───────────── formats strip ───────────── */}
      <section className="band" aria-labelledby="formats-title">
        <div className="shell band-in">
          <div className="band-head">
            <h2 id="formats-title">Works with what you already teach from</h2>
            <p>Tag each file with the week you taught it. That is the whole setup.</p>
          </div>
          <ul className="formats" data-reveal="stagger">
            {FORMATS.map((f) => (
              <li key={f.ext}>
                <f.icon size={18} strokeWidth={1.7} aria-hidden />
                <span>{f.name}</span>
                <span className="mono">{f.ext}</span>
              </li>
            ))}
          </ul>
        </div>
      </section>

      {/* ───────────── the three gaps ───────────── */}
      <section className="sec paper" aria-labelledby="gaps-title">
        <div className="shell">
          <div className="sec-head split">
            <div>
              <p className="kicker">The sample midterm · Generative AI for Education</p>
              <h2 id="gaps-title">
                Three questions that look fine. <em>None of them is fair.</em>
              </h2>
            </div>
            <p>
              From the sample Generative AI for Education course, built from 21 real lectures. Each question asks about
              something the lectures had not covered by exam week: easy to miss when you write the paper, impossible to miss
              once it is traced.
            </p>
          </div>

          <div className="qtally" data-reveal="tally">
            <span className="qtally-label">
              Exam in <b className="mono">W{EXAM_WEEK}</b>
            </span>
            <ol className="qtally-row" aria-label="Six questions, three need attention">
              {QUESTIONS.map((q, i) => (
                <li key={q} className={FLAGGED.has(q) ? "bad" : "good"} style={d(i)}>
                  {FLAGGED.has(q) ? <X size={13} strokeWidth={2.6} aria-hidden /> : <Check size={13} strokeWidth={2.6} aria-hidden />}
                  {q}
                  <span className="sr-only">{FLAGGED.has(q) ? " needs attention" : " passed"}</span>
                </li>
              ))}
            </ol>
            <span className="qtally-sum">
              <b>3 of {QUESTIONS.length}</b> need attention
            </span>
          </div>

          <ol className="gaps" data-reveal="stagger">
            {GAPS.map((g) => (
              <li key={g.q} className="gap">
                <p className="gap-band">
                  <b>{g.q}</b> <span>{g.marks} marks</span> <span className="gap-state">Needs attention</span>
                </p>
                <p className="gap-text">{g.text}</p>
                <div className="gap-chain" aria-label="What the question depends on">
                  {g.chain.map((c, i) => (
                    <span key={c.n} className="gap-node-wrap">
                      {i > 0 && <span className="gap-line" aria-hidden />}
                      <span className={`gap-node ${c.w ? "" : "missing"} ${c.w && c.w > EXAM_WEEK ? "late" : ""}`}>
                        {c.n}
                        <span className="mono">{c.w ? `W${c.w}` : "not found"}</span>
                      </span>
                    </span>
                  ))}
                </div>
                <p className="gap-finding">{g.finding}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>

      {/* ───────────── three steps, each with its own working screen ───────────── */}
      <section className="sec sheet" id="how" aria-labelledby="how-title">
        <div className="shell">
          <div className="sec-head split">
            <div>
              <p className="kicker">How it works</p>
              <h2 id="how-title">
                Three steps. <em>You decide every one.</em>
              </h2>
            </div>
            <p>
              Upload once, check as often as you like. Each question is measured only against the lectures given before the
              exam, and nothing in your paper changes until you approve it.
            </p>
          </div>

          <ol className="flow" data-reveal="steps">
            <li className="flow-step">
              <div className="flow-ui ui-upload" aria-hidden>
                {LECTURES.map((l, i) => (
                  <div key={l.name} className="up-row" style={d(i)}>
                    <span className="up-week mono">{l.w}</span>
                    <span className="up-name">{l.name}</span>
                    <span className="up-ext mono">{l.ext}</span>
                    {i < LECTURES.length - 1 ? (
                      <Check size={14} strokeWidth={2.6} className="up-ok" />
                    ) : (
                      <span className="up-bar">
                        <i />
                      </span>
                    )}
                  </div>
                ))}
              </div>
              <span className="flow-n">01</span>
              <h3>Add your lectures</h3>
              <p>Slides, notes or class recordings, each with the week you taught it. Lectrace maps every topic it finds.</p>
            </li>

            <li className="flow-step">
              <div className="flow-ui ui-checks" aria-hidden>
                <p className="ck-q">
                  <b className="mono">Q5</b> Design a virtual learning assistant that answers this course's questions…
                </p>
                {CHECKS.map((c, i) => (
                  <div key={c.t} className={`ck-row ${c.ok ? "ok" : "no"}`} style={d(i)}>
                    <span className="ck-mark">{c.ok ? <Check size={11} strokeWidth={3} /> : <X size={11} strokeWidth={3} />}</span>
                    <span>{c.t}</span>
                    <span className="ck-r mono">{c.r}</span>
                  </div>
                ))}
              </div>
              <span className="flow-n">02</span>
              <h3>Check the exam</h3>
              <p>Five checks per question: coverage, background, timing, whether it can be answered, and its level.</p>
            </li>

            <li className="flow-step">
              <div className="flow-ui ui-fix" aria-hidden>
                <p className="fx-label">
                  <b className="mono">Q4</b> Suggested fix
                </p>
                <p className="fx-old">Using Cohen's d with a pooled standard deviation, calculate</p>
                <p className="fx-new">Using VanLehn's meta-analysis on the slides, compare the effect sizes</p>
                <p className="fx-note">
                  <span className="fx-ring" /> Checked again: passes, cites Lecture 7, slide 6
                </p>
                <div className="fx-actions">
                  <span className="fx-btn main">Approve</span>
                  <span className="fx-btn">Edit</span>
                  <span className="fx-btn">Keep mine</span>
                </div>
              </div>
              <span className="flow-n">03</span>
              <h3>Decide and download</h3>
              <p>Approve, edit or keep each question. Then take the revised exam, the report and the outcomes sheet.</p>
            </li>
          </ol>
        </div>
      </section>

      {/* ───────────── the six helpers ───────────── */}
      <section className="sec theme-dark helpers-sec" id="helpers" aria-labelledby="helpers-title">
        <div className="shell">
          <div className="sec-head split">
            <div>
              <p className="kicker">Under the hood</p>
              <h2 id="helpers-title">
                Six AI helpers. <em>Each does one small job.</em>
              </h2>
            </div>
            <p>
              None of them can change your files, and each one sees only what its job needs. They hand their work along a
              line, and the fact checker re-reads everything before you see it.
            </p>
          </div>

          <div className="pipe" aria-hidden>
            <span className="pipe-line">
              <i />
            </span>
            {HELPERS.map((h, i) => (
              <span key={h.n} className="pipe-node" style={d(i)}>
                <h.icon size={18} strokeWidth={1.7} />
              </span>
            ))}
          </div>

          <ol className="helpers" data-reveal="stagger">
            {HELPERS.map((h, i) => (
              <li key={h.n}>
                <SpotlightCard theme="dark" className="helper-card" spotlightColor="#ffffff" intensity={0.12} spotlightSize={260} borderGlow={0.7}>
                <span className="helper-top">
                  <span className="helper-icon">
                    <h.icon size={18} strokeWidth={1.7} aria-hidden />
                  </span>
                  <span className="mono">0{i + 1}</span>
                </span>
                <h3>{h.n}</h3>
                <p>{h.job}</p>
                <p className="helper-bound">
                  <Lock size={12} strokeWidth={2} aria-hidden /> {h.bound}
                </p>
                </SpotlightCard>
              </li>
            ))}
          </ol>
        </div>
      </section>

      {/* ───────────── trust: an evidence card ───────────── */}
      <section className="sec paper" id="trust" aria-labelledby="trust-title">
        <div className="shell trust-grid">
          <div>
            <p className="kicker">Accuracy</p>
            <h2 id="trust-title">
              The AI never has <em>the final say.</em>
            </h2>
            <p className="lede">
              Anything that can be checked with plain rules is checked that way. What the AI reads, a second AI checks, and
              every finding carries its proof.
            </p>
            <ul className="rules" data-reveal="stagger">
              {RULES.map((r) => (
                <li key={r.t}>
                  <span className="rule-tick" aria-hidden>
                    <Check size={13} strokeWidth={2.8} />
                  </span>
                  <span>
                    <b>{r.t}</b>
                    {r.d}
                  </span>
                </li>
              ))}
            </ul>
            <Link href="/guide#how-it-checks" className="text-link">
              Every safeguard, in the guide <ArrowRight size={15} aria-hidden />
            </Link>
          </div>

          <div className="evidence" data-reveal="evidence" aria-label="What a finding looks like, from the sample course">
            <div className="ev-head">
              <span className="mono">Q4 · Prerequisites</span>
              <span className="ev-tag bad">Needs attention</span>
            </div>

            <div className="ev-item">
              <p className="ev-topic">
                <span className="ev-dot ok" aria-hidden /> VanLehn’s effect sizes <span className="mono">found · W4</span>
              </p>
              <blockquote className="ev-quote">
                <p>
                  Effect sizes in standard deviations: answer-based 0.30, substep-based 0.40, step-based ITS 0.76, human
                  tutoring 0.79. <mark className="hl">Step-based tutoring systems nearly match human tutors.</mark>
                </p>
                <footer className="mono">Lecture 7 · “Does it work? VanLehn’s meta-analysis”</footer>
              </blockquote>
              <ul className="ev-checks">
                {["Slide is in your files", "Quote found word for word", "Fact checker agrees", "Week 4 is before the exam"].map(
                  (c, i) => (
                    <li key={c} style={d(i)}>
                      <Check size={12} strokeWidth={3} aria-hidden /> {c}
                    </li>
                  ),
                )}
              </ul>
            </div>

            <div className="ev-item missing">
              <p className="ev-topic">
                <span className="ev-dot no" aria-hidden /> Cohen’s d, pooled SD <span className="mono">not found</span>
              </p>
              <p className="ev-note">
                The fact checker looked again at the closest slides. Lecture 7 gives VanLehn’s effect sizes; no slide shows
                how to calculate one.
              </p>
            </div>
          </div>
        </div>
      </section>

      {/* ───────────── downloads ───────────── */}
      <section className="sec sheet" aria-labelledby="files-title">
        <div className="shell">
          <div className="sec-head split">
            <div>
              <p className="kicker">What you take away</p>
              <h2 id="files-title">
                Three files, <em>ready for the exam board.</em>
              </h2>
            </div>
            <p>
              Download when you are done, or early if you need to: the exam is marked as a draft and unapproved questions keep
              your wording.
            </p>
          </div>

          <ul className="docs" data-reveal="stagger">
            {FILES.map((f) => (
              <li key={f.name} className={`doc-card ${f.kind}`}>
                <div className="doc-sheet-wrap" aria-hidden>
                <GlareHover className="doc-sheet" width="100%" height="216px" borderRadius="18px" background="var(--alt)"
                  glareColor="#71717a" glareOpacity={0.28} glareSize={45} transitionDuration={900}>
                  {f.kind === "sheet" ? (
                    <div className="mini-grid">
                      {Array.from({ length: 24 }, (_, i) => (
                        <i key={i} className={i % 6 === 0 ? "h" : i === 15 || i === 22 ? "y" : ""} />
                      ))}
                    </div>
                  ) : (
                    <>
                      <i className="l t" />
                      <i className="l" />
                      <i className="l s" />
                      {f.kind === "report" ? <i className="l chip" /> : <i className="l mark" />}
                      <i className="l" />
                      <i className="l s" />
                    </>
                  )}
                </GlareHover>
                </div>
                <div className="doc-meta">
                  <f.icon size={18} strokeWidth={1.7} aria-hidden />
                  <h3>
                    {f.name} <span className="mono">{f.ext}</span>
                  </h3>
                </div>
                <p>{f.d}</p>
              </li>
            ))}
          </ul>
        </div>
      </section>

      {/* ───────────── questions ───────────── */}
      <section className="sec paper" id="faq" aria-labelledby="faq-title">
        <div className="shell faq-grid">
          <div>
            <p className="kicker">Before you start</p>
            <h2 id="faq-title">
              Questions teachers <em>ask first.</em>
            </h2>
            <p className="lede">Short answers here. The guide has the rest, including what to do if something goes wrong.</p>
            <Link href="/guide" className="text-link">
              Read the guide <ArrowRight size={15} aria-hidden />
            </Link>
          </div>
          <div className="qa">
            {FAQ.map((f, i) => (
              <details key={f.q} open={i === 0}>
                <summary>{f.q}</summary>
                <p>{f.a}</p>
              </details>
            ))}
          </div>
        </div>
      </section>

      {/* ───────────── close: black ───────────── */}
      <section className="close theme-dark" aria-labelledby="start-title">
        <div className="shell close-in">
          <div>
            <h2 id="start-title">
              See a full check <em>in a few minutes.</em>
            </h2>
            <p className="lede">
              Start Lectrace and open the sample Generative AI for Education course: 21 lectures, from AI foundations to
              educational leadership, a midterm with three problems added on purpose and a final with four.
            </p>
            <div className="close-cta">
              <SampleButton />
              <Link href="/guide#start" className="btn quiet lg">
                Setup guide
              </Link>
            </div>
            <p className="meta-small">
              Evaluating the project? The guide shows <Link href="/guide#evaluators">how to test it</Link>.
            </p>
          </div>
          <Terminal
            id="run-local"
            className="close-terminal"
            command=".\run.ps1"
            cwd="lectrace_ai"
            stdout={"API:     http://127.0.0.1:8000\nWeb app: http://localhost:3000"}
            exitCode={0}
          />
        </div>
      </section>
    </>
  );
}
