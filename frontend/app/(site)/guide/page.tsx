import { Check, Minus, TriangleAlert } from "lucide-react";
import type { Metadata } from "next";
import type { CSSProperties } from "react";
import Link from "next/link";
import { SamplePaper } from "@/components/site/SamplePaper";

export const metadata: Metadata = {
  title: "Guide",
  description: "Start Lectrace, check an exam against your lectures, read the results, and see how every finding is checked.",
};

const PARTS = [
  {
    label: "Use it",
    items: [
      ["start", "Getting started"],
      ["workflow", "Checking an exam"],
      ["decisions", "Your decisions"],
      ["exports", "Downloads"],
    ],
  },
  {
    label: "Read the results",
    items: [
      ["results", "What the results mean"],
      ["terms", "Words we use"],
    ],
  },
  {
    label: "Trust it",
    items: [
      ["how-it-checks", "How it checks"],
      ["privacy", "Privacy"],
      ["evaluators", "For evaluators"],
      ["sample-final", "The sample final"],
    ],
  },
  { label: "Help", items: [["troubleshooting", "If something goes wrong"]] },
] as const;

const HELPERS = [
  ["Topic mapper", "Lists the topics in your course, the week each was first taught, and what each builds on.", "Only reads your lectures. Weeks come from your records."],
  ["Coverage checker", "Finds where your lectures teach what the question needs.", "Every finding must point to a real slide or page."],
  ["Test answerer", "Tries to answer the question using only lectures given before the exam.", "Cannot see later lectures; every step must point to a slide."],
  ["Fact checker", "Re-reads every slide another helper pointed to.", "Looks again at the closest slides before calling a topic missing."],
  ["Level checker", "Judges how demanding the question is (Bloom level) and which outcome it matches.", "Adds a note instead of failing when unsure."],
  ["Rewriter", "Suggests new wording for a question that fails.", "Its rewrite is checked the same way before you see it."],
];

const SAFEGUARDS = [
  ["Pointing to a slide that doesn't exist", "Every reference is looked up in your files. If it isn't there, it is thrown out."],
  ["Making up a quote", "A quote must appear word for word on its slide. Two tries to fix it, then it is removed."],
  ["A real slide that doesn't prove the point", "The fact checker reads the whole slide and decides."],
  ["Wrongly calling a topic missing", "The fact checker looks again at the closest matching slides first."],
  ["Answering from general knowledge", "The test answerer can only search lectures given before the exam."],
  ["A rewrite that still has problems", "Every rewrite goes through the same checks."],
  ["Getting the weeks wrong", "Weeks come from your records; pass and fail are worked out by fixed rules."],
  ["Instructions hidden in a file", "Text from your files is treated as content to check, never as instructions."],
  ["Ignoring what you told it", "Your notes on a topic apply every time the question is checked again."],
];

const MEASURES = [
  ["Problems caught", "Real problems flagged, and wrong flags, compared with teachers' answers."],
  ["Level agreement", "How often Lectrace and teachers agree on Bloom level."],
  ["Consistency", "How often checking the same exam twice gives the same result."],
  ["Backed by evidence", "Share of findings pointing to a slide that passed the fact check."],
  ["Fixes that work", "Suggested rewrites that pass the second check."],
  ["Cost", "Time and AI requests per exam."],
];

export default function Guide() {
  return (
    <>
      <header className="guide-top">
        <div className="hero-ground" aria-hidden />
        <div className="shell" data-enter>
          <p className="kicker" style={{ "--d": 0 } as CSSProperties}>The Lectrace guide</p>
          <h1 style={{ "--d": 1 } as CSSProperties}>
            From setup to <em>a fair exam.</em>
          </h1>
          <p className="guide-lede" style={{ "--d": 2 } as CSSProperties}>
            Start Lectrace, check an exam against your lectures, read the results, and see how every finding is checked.
          </p>
          <ul className="guide-jump" style={{ "--d": 3 } as CSSProperties}>
            <li><a href="#start">Getting started</a></li>
            <li><a href="#workflow">Checking an exam</a></li>
            <li><a href="#results">What the results mean</a></li>
            <li><a href="#how-it-checks">How it checks</a></li>
            <li><a href="#troubleshooting">Troubleshooting</a></li>
          </ul>
        </div>
      </header>

      <div className="guide">
        <nav className="toc" aria-label="On this page">
          {PARTS.map((part) => (
            <div key={part.label}>
              <p>{part.label}</p>
              <ol>
                {part.items.map(([id, label]) => (
                  <li key={id}>
                    <a href={`#${id}`}>{label}</a>
                  </li>
                ))}
              </ol>
            </div>
          ))}
        </nav>

        <article className="doc">
          <div className="doc-part">

            <section id="start" aria-labelledby="start-h">
              <h2 id="start-h">Getting started</h2>
              <p>
                You need Python 3.11+, Node.js 20+ and a free Gemini API key from Google AI Studio. On Windows, in the project
                folder:
              </p>
              <pre className="cmd">
                <code>
                  .\run.ps1 -Setup{"   "}<span className="c-dim"># first time: installs everything, creates backend\.env</span>{"\n"}
                  <span className="c-dim"># add GEMINI_API_KEY=... to backend\.env</span>{"\n"}
                  .\run.ps1{"          "}<span className="c-dim"># starts Lectrace</span>
                </code>
              </pre>
              <p>
                Then open <Link href="/courses">your courses</Link> and choose <b>Try the sample course</b>.
              </p>
              <p>
                Without a key you can still upload and search lectures, add outcomes, and add exams. Mapping topics and
                checking need the key. The first upload downloads a small search model (about 130 MB) once.
              </p>
            </section>

            <section id="workflow" aria-labelledby="workflow-h">
              <h2 id="workflow-h">Checking an exam</h2>
              <ol>
                <li><b>Create a course</b> with its code and title.</li>
                <li><b>Upload your lectures</b> (.pptx, .pdf, .docx, text, .vtt transcripts, or class recordings in video or audio, with or without their transcript) and say which week each was taught.</li>
                <li><b>Add learning outcomes</b> (CLOs) and any department rules. Optional, but needed for the outcomes spreadsheet.</li>
                <li><b>Add the exam</b> with the week it is held, and confirm how it was split into questions.</li>
                <li><b>Run the check.</b> Roughly 6 to 15 AI requests per question. Checking an unchanged exam again is free.</li>
                <li><b>Review</b> each question, then <b>download</b>.</li>
              </ol>
            </section>

            <section id="decisions" aria-labelledby="decisions-h">
              <h2 id="decisions-h">Your decisions</h2>
              <p>Nothing in your exam changes until you approve it. For each question you can:</p>
              <ul>
                <li><b>Approve</b> your wording or a suggested fix.</li>
                <li><b>Edit</b> the wording. Your version is checked the same way.</li>
                <li><b>Tell Lectrace</b> you covered a topic in class, or that students already know it.</li>
              </ul>
            </section>

            <section id="exports" aria-labelledby="exports-h">
              <h2 id="exports-h">Downloads</h2>
              <dl className="rows">
                <div><dt>Revised exam <span className="mono">.pdf</span></dt><dd>Your approved wording, with optional outcome and Bloom labels.</dd></div>
                <div><dt>Check report <span className="mono">.pdf</span></dt><dd>What was checked per question, where it was found, what changed, who approved it.</dd></div>
                <div><dt>Outcomes report <span className="mono">.pdf</span></dt><dd>Questions matched to CLOs, PLOs and Bloom levels, with totals and your rules checked. Also as a spreadsheet (<span className="mono">.xlsx</span>).</dd></div>
              </dl>
              <p>You can download early: the exam is marked as a draft and unapproved questions keep their wording.</p>
            </section>
          </div>

          <div className="doc-part">

            <section id="results" aria-labelledby="results-h">
              <h2 id="results-h">What the results mean</h2>
              <p>Each question gets one result, shown by shape as well as colour.</p>
              <dl className="verdicts">
                <div>
                  <span className="vg v-pass" aria-hidden><Check size={11} strokeWidth={3} /></span>
                  <dt>Passed</dt>
                  <dd>Everything it needs was found in lectures before the exam.</dd>
                </div>
                <div>
                  <span className="vg v-note" aria-hidden><Minus size={10} strokeWidth={3} /></span>
                  <dt>Passed with a note</dt>
                  <dd>Fine, but worth a look: taught only in the exam week, or the level is uncertain.</dd>
                </div>
                <div>
                  <span className="vg v-flag" aria-hidden><TriangleAlert size={10} strokeWidth={2.5} /></span>
                  <dt>Needs attention</dt>
                  <dd>A topic is not in your lectures, comes after the exam, or the question can&apos;t be answered from them.</dd>
                </div>
                <div>
                  <span className="stip" aria-hidden />
                  <dt>Not checked</dt>
                  <dd>Not checked yet, or changed since the last check.</dd>
                </div>
              </dl>
              <h3>The five checks</h3>
              <dl className="rows">
                <div><dt>Coverage</dt><dd>Where your lectures teach each topic the question needs.</dd></div>
                <div><dt>Background knowledge</dt><dd>Whether the topics those depend on were taught too.</dd></div>
                <div><dt>Timing</dt><dd>Whether each topic came before the exam week.</dd></div>
                <div><dt>Can be answered</dt><dd>Whether every step of an answer is backed by a slide.</dd></div>
                <div><dt>Level and outcome</dt><dd>How demanding it is (Bloom level) and which outcome it matches.</dd></div>
              </dl>
              <p>
                Every finding links to its slide, with the quoted words highlighted. “Not found in your lectures” means your
                files don&apos;t show a topic, not that you didn&apos;t teach it.
              </p>
            </section>

            <section id="terms" aria-labelledby="terms-h">
              <h2 id="terms-h">Words we use</h2>
              <dl className="rows serif">
                <div><dt>Teaching week</dt><dd>The week a lecture was given. Lectures up to the exam week count as taught.</dd></div>
                <div><dt>Reference</dt><dd>Where a finding came from: a slide, page or point in a recording, and its week.</dd></div>
                <div><dt>Topic map</dt><dd>Every topic, the week it was first taught, and what it builds on.</dd></div>
                <div><dt>CLO and PLO</dt><dd>Course and programme learning outcomes, for outcome-based (OBE) reports.</dd></div>
                <div><dt>Bloom level</dt><dd>How demanding a question is: Remember, Understand, Apply, Analyze, Evaluate, Create.</dd></div>
              </dl>
            </section>
          </div>

          <div className="doc-part">

            <section id="how-it-checks" aria-labelledby="checks-h">
              <h2 id="checks-h">How it checks</h2>
              <p>
                Six AI helpers each do one small job and see only what that job needs. None can change your files. Anything
                that can be checked with plain rules is checked that way.
              </p>
              <h3>The six helpers</h3>
              <dl className="rows">
                {HELPERS.map(([n, job, bound]) => (
                  <div key={n}>
                    <dt>{n}</dt>
                    <dd><p>{job}</p><p>{bound}</p></dd>
                  </div>
                ))}
              </dl>
              <h3>What can go wrong, and what stops it</h3>
              <dl className="rows">
                {SAFEGUARDS.map(([risk, stop]) => (
                  <div key={risk}>
                    <dt>{risk}</dt>
                    <dd>{stop}</dd>
                  </div>
                ))}
              </dl>
            </section>

            <section id="privacy" aria-labelledby="privacy-h">
              <h2 id="privacy-h">Privacy</h2>
              <dl className="rows">
                <div><dt>On your computer</dt><dd>Lectures, exams, results and the search index, in <code>backend/data</code>. No login, so keep it off shared networks.</dd></div>
                <div><dt>Sent to Gemini</dt><dd>Only the question and the lecture text being checked. It is asked not to keep a copy, and your exams don&apos;t train it.</dd></div>
              </dl>
              <p>Check your university&apos;s rules before uploading an exam that hasn&apos;t been given yet.</p>
            </section>

            <section id="evaluators" aria-labelledby="eval-h">
              <h2 id="eval-h">For evaluators</h2>
              <p>
                The test tool gives the same exam to one plain AI prompt and to Lectrace&apos;s helpers, then compares both with
                teacher-marked answers. No results are claimed here; run it yourself.
              </p>
              <pre className="cmd">
                <code>
                  <span className="c-dim">cd backend</span>{"\n"}
                  .venv\Scripts\python -m lectrace.eval --sample --runs 5
                </code>
              </pre>
              <h3>What it measures</h3>
              <dl className="rows">
                {MEASURES.map(([k, v]) => (
                  <div key={k}><dt>{k}</dt><dd>{v}</dd></div>
                ))}
              </dl>
              <p>
                More than 100 automated tests run the whole system with a scripted stand-in for the AI, covering search, reference
                checks, fixes and downloads.
              </p>
            </section>

            <section id="sample-final" aria-labelledby="final-h">
              <h2 id="final-h">The sample final</h2>
              <p>
                The sample course, Generative AI for Education, also has an end-semester exam in the usual outcome-based
                format, with four problems added on purpose. Check it in the app to see Lectrace&apos;s own findings.
              </p>
              <SamplePaper />
            </section>
          </div>

          <div className="doc-part">

            <section id="troubleshooting" aria-labelledby="trouble-h">
              <h2 id="trouble-h">If something goes wrong</h2>
              <div className="faq">
                <details>
                  <summary>The app says it cannot reach the server</summary>
                  <div>
                    <p>In the <code>backend</code> folder run <code>.venv\Scripts\python -m lectrace</code>. The app reconnects on its own.</p>
                  </div>
                </details>
                <details>
                  <summary>The app says “No model key”</summary>
                  <div>
                    <p>
                      Copy <code>backend/.env.example</code> to <code>backend/.env</code>, add your key after{" "}
                      <code>GEMINI_API_KEY=</code> and restart. Test the key with <code>python -m lectrace.check</code>.
                    </p>
                  </div>
                </details>
                <details>
                  <summary>A scanned PDF shows no text</summary>
                  <div>
                    <p>Install the extra reader: <code>pip install -r requirements-optional.txt</code>.</p>
                  </div>
                </details>
                <details>
                  <summary>Checks are slow, or stop with a limit message</summary>
                  <div>
                    <p>
                      A ten-question exam takes 60 to 150 AI requests the first time. On a paid plan, raise{" "}
                      <code>LECTRACE_LLM_RPM</code> and <code>LECTRACE_CONCURRENCY</code> in <code>backend/.env</code>.
                    </p>
                  </div>
                </details>
              </div>
            </section>
          </div>
        </article>
      </div>
    </>
  );
}
