"use client";

import { AnimatePresence, MotionConfig, motion } from "motion/react";
import { useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { Marked, Typed, type AgentKey } from "@/components/paper/LiveCheck";

/*
  The hero: the live check from the app, replayed on three questions of the sample midterm
  (GAIE-801, Week 9). Every AI helper has its own cursor on the paper, moves to the words it is
  working on, marks them the way it does in the app and says what it is doing. Verdicts are
  stamped as they land and the paper follows the work down the page. Every fact is the real
  sample course: Q1 is taught in Lecture 7 (Week 4); Q4 needs Cohen's d, which no lecture
  teaches, and gets the sample's real rewrite; Q5 is only taught in Lecture 16 (Week 11).

  It plays while on screen, pauses off screen and in a hidden tab, and loops after a beat.
  Under reduced motion it shows the finished check, without cursors.
*/

type Kind = "start" | "tool" | "warn" | "result";
type Verdict = "pass" | "flag" | "ready";

interface Step {
  agent: AgentKey;
  q: string;
  kind: Kind;
  say: string;
  hl?: string[];
  verdict?: Verdict;
  rewrite?: string;
  ms?: number;
}

const QS = [
  {
    label: "Q1", marks: 5, clo: "CLO-1",
    text: "Analyse how the four components of an intelligent tutoring system work together when a student working in MATHia asks for a hint on an algebra step.",
  },
  {
    label: "Q4", marks: 5, clo: "CLO-1",
    text: "VanLehn (2011) reports effect sizes of 0.76 for step-based tutoring systems and 0.79 for human tutoring. Using Cohen's d with a pooled standard deviation, calculate the effect size for a class whose mean rose from 62 to 70 with standard deviations of 10 and 12, and analyse how it compares with VanLehn's figures.",
  },
  {
    label: "Q5", marks: 5, clo: "CLO-2",
    text: "Design a virtual learning assistant that answers this course's questions at any hour. Using the Jill Watson and CS50 Duck cases, state what it should be grounded in, how it should guide students rather than hand over answers, and what it must never do.",
  },
];

const REWRITE =
  "Using VanLehn's (2011) meta-analysis on the slides, compare the effect sizes of answer-based systems, step-based tutoring systems and human tutoring, and analyse what the small gap between step-based and human tutoring suggests about intelligent tutoring systems.";

const SCRIPT: Step[] = [
  { agent: "pipeline", q: "Q1", kind: "start", say: "Q1: reading it, handing it to Coverage, Test answerer and Level checker." },
  { agent: "bloom", q: "Q1", kind: "result", say: "Analyse: Bloom level Analyze, matches CLO-1.", hl: ["analyse"] },
  { agent: "coverage", q: "Q1", kind: "tool", say: "Searching lectures for intelligent tutoring system components", hl: ["intelligent tutoring system", "four components"] },
  { agent: "answer", q: "Q1", kind: "tool", say: "Answering from the lectures given before Week 9", hl: ["hint"] },
  { agent: "coverage", q: "Q1", kind: "result", say: "Found in Lecture 7, taught in Week 4.", hl: ["intelligent tutoring system", "four components"] },
  { agent: "verifier", q: "Q1", kind: "tool", say: "Checking each citation against Lecture 7", hl: ["MATHia"] },
  { agent: "pipeline", q: "Q1", kind: "result", say: "Q1 passes every check.", verdict: "pass" },

  { agent: "pipeline", q: "Q4", kind: "start", say: "Q4: reading it, handing it to Coverage, Test answerer and Level checker." },
  { agent: "bloom", q: "Q4", kind: "result", say: "Calculate, then analyse: Analyze, matches CLO-1.", hl: ["calculate"] },
  { agent: "coverage", q: "Q4", kind: "tool", say: "Searching lectures for Cohen's d and the pooled standard deviation", hl: ["cohen's d", "pooled standard deviation"] },
  { agent: "coverage", q: "Q4", kind: "warn", say: "Cohen's d and the pooled standard deviation are not in any lecture.", hl: ["cohen's d", "pooled standard deviation"], ms: 1700 },
  { agent: "answer", q: "Q4", kind: "warn", say: "Cannot answer from the lectures: no evidence of the formula in any lecture.", hl: ["effect sizes"] },
  { agent: "pipeline", q: "Q4", kind: "result", say: "Needs attention: no evidence found for a prerequisite.", verdict: "flag" },
  { agent: "fix", q: "Q4", kind: "start", say: "Rewriting it to need only what was taught" },
  { agent: "fix", q: "Q4", kind: "result", say: "Suggested a rewrite built on VanLehn's slide.", rewrite: REWRITE, ms: 5200 },
  { agent: "pipeline", q: "Q4", kind: "result", say: "The rewrite passes every check. Review it before you approve.", verdict: "ready", ms: 1700 },

  { agent: "pipeline", q: "Q5", kind: "start", say: "Q5: reading it, handing it to Coverage, Test answerer and Level checker." },
  { agent: "bloom", q: "Q5", kind: "result", say: "Design: Bloom level Create, matches CLO-2.", hl: ["design"] },
  { agent: "coverage", q: "Q5", kind: "tool", say: "Searching lectures for virtual learning assistants, Jill Watson", hl: ["virtual learning assistant", "jill watson"] },
  { agent: "coverage", q: "Q5", kind: "warn", say: "Only in Lecture 16, taught in Week 11, after the Week 9 exam.", hl: ["virtual learning assistant", "jill watson"], ms: 1800 },
  { agent: "verifier", q: "Q5", kind: "tool", say: "Checking the citation against Lecture 16", hl: ["cs50 duck"] },
  { agent: "pipeline", q: "Q5", kind: "result", say: "Needs attention: taught after the exam.", verdict: "flag", ms: 3400 },
];

const PACE: Record<Kind, number> = { start: 1150, tool: 1350, warn: 1500, result: 1300 };
const SHOWN: { key: AgentKey; name: string; short: string }[] = [
  { key: "pipeline", name: "Lead", short: "LD" },
  { key: "coverage", name: "Coverage", short: "CV" },
  { key: "answer", name: "Test answerer", short: "TA" },
  { key: "bloom", name: "Level checker", short: "LC" },
  { key: "verifier", name: "Fact checker", short: "FC" },
  { key: "fix", name: "Rewriter", short: "RW" },
];
const NAME = Object.fromEntries(SHOWN.map((a) => [a.key, a.name])) as Record<AgentKey, string>;
const VERDICT_WORD: Record<Verdict, string> = { pass: "Passed", flag: "Needs attention", ready: "Rewrite passes" };

interface AgentNow {
  q: string;
  kind: Kind;
  say: string;
  last: number;
}

interface Live {
  agents: Partial<Record<AgentKey, AgentNow>>;
  hl: Record<string, Partial<Record<AgentKey, string[]>>>;
  verdict: Record<string, Verdict>;
  rewrite: Record<string, string>;
  focus: string | null;
}

/** The paper after the first `upto + 1` steps of the script. */
function fold(upto: number): Live {
  const s: Live = { agents: {}, hl: {}, verdict: {}, rewrite: {}, focus: null };
  SCRIPT.slice(0, upto + 1).forEach((e, i) => {
    s.agents[e.agent] = { q: e.q, kind: e.kind, say: e.say, last: i };
    s.focus = e.q;
    const hl = (s.hl[e.q] ??= {});
    if (e.hl) hl[e.agent] = e.hl;
    if (e.rewrite) s.rewrite[e.q] = e.rewrite;
    if (e.agent === "pipeline" && e.kind === "start") {
      s.hl[e.q] = {};
      delete s.verdict[e.q];
    }
    if (e.verdict) {
      s.verdict[e.q] = e.verdict;
      if (e.verdict !== "ready") s.hl[e.q] = {};
    }
  });
  return s;
}

const busy = (k: Kind) => k !== "result";

interface Spot {
  x: number;
  y: number;
  flip: boolean;
}

function Pointer({ lead }: { lead: boolean }) {
  return (
    <svg viewBox="0 0 16 16" aria-hidden className={`lc-ptr hc-ptr ${lead ? "lead" : ""}`}>
      <path d="M1.5 1.2 14 6.6 8.4 8.3 6.2 14 1.5 1.2Z" strokeWidth="1.3" strokeLinejoin="round" />
    </svg>
  );
}

const REDUCED = "(prefers-reduced-motion: reduce)";
function watchReduced(notify: () => void) {
  const query = window.matchMedia(REDUCED);
  query.addEventListener("change", notify);
  return () => query.removeEventListener("change", notify);
}

export function HeroCheck() {
  // The server cannot know this setting, so the first render matches its HTML and then updates.
  const reduce = useSyncExternalStore(watchReduced, () => window.matchMedia(REDUCED).matches, () => false);
  const root = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLDivElement>(null);
  const view = useRef<HTMLDivElement>(null);
  const [step, setStep] = useState(-1);
  const [inView, setInView] = useState(false);
  const [shown, setShown] = useState(true);
  const [spots, setSpots] = useState<Partial<Record<AgentKey, Spot>>>({});
  const [shift, setShift] = useState(0);
  const [size, setSize] = useState(0);

  const end = SCRIPT.length - 1;
  const at = reduce ? end : step;
  const live = useMemo(() => fold(at), [at]);

  useEffect(() => {
    const el = root.current;
    if (!el) return;
    const io = new IntersectionObserver(([e]) => setInView(e.isIntersecting), { threshold: 0.25 });
    io.observe(el);
    const onVis = () => setShown(!document.hidden);
    document.addEventListener("visibilitychange", onVis);
    const ro = new ResizeObserver(() => setSize((n) => n + 1));
    if (canvas.current) ro.observe(canvas.current);
    return () => {
      io.disconnect();
      ro.disconnect();
      document.removeEventListener("visibilitychange", onVis);
    };
  }, []);

  // The replay: one step at a time, then a beat on the finished paper, then from the top.
  useEffect(() => {
    if (reduce || !inView || !shown) return;
    const wait = step < 0 ? 700 : step >= end ? (SCRIPT[end].ms ?? 3400) : (SCRIPT[step].ms ?? PACE[SCRIPT[step].kind]);
    const t = window.setTimeout(() => setStep((s) => (s >= end ? -1 : s + 1)), wait);
    return () => window.clearTimeout(t);
  }, [step, end, inView, shown, reduce]);

  // Follow the work down the paper, the way the app does.
  useLayoutEffect(() => {
    const c = canvas.current;
    const v = view.current;
    if (!c || !v) return;
    if (!live.focus || step < 0) return setShift(0);
    const row = c.querySelector<HTMLElement>(`[data-q="${live.focus}"]`);
    if (!row) return;
    const room = Math.max(0, c.scrollHeight - v.clientHeight);
    setShift(Math.min(room, Math.max(0, row.offsetTop - 28)));
  }, [live.focus, step, size]);

  // Where each cursor points: the words it marked, else its place on the question.
  useLayoutEffect(() => {
    const c = canvas.current;
    if (!c || reduce) return;
    const base = c.getBoundingClientRect();
    const next: Partial<Record<AgentKey, Spot>> = {};
    // Each placed tag, as the box it covers on the paper.
    const taken: { l: number; r: number; y: number; h: number }[] = [];
    SHOWN.forEach((a, i) => {
      const st = live.agents[a.key];
      if (!st) return;
      const row = c.querySelector(`[data-q="${st.q}"]`);
      if (!row) return;
      const rel = (el: Element) => {
        const r = el.getBoundingClientRect();
        return { l: r.left - base.left, t: r.top - base.top, w: r.width, h: r.height };
      };
      const mark = row.querySelector(`mark[data-agent="${a.key}"]`);
      const num = row.querySelector(".hc-num");
      const rw = row.querySelector(".lc-rewrite");
      const text = row.querySelector(".hc-text");
      let x = 0;
      let y = 0;
      if (mark) {
        const r = rel(mark);
        x = r.l + Math.min(r.w * 0.7, r.w - 4);
        y = r.t + r.h - 3;
      } else if (a.key === "pipeline" && num) {
        const r = rel(num);
        x = r.l + r.w - 6;
        y = r.t + r.h - 4;
      } else if (a.key === "fix" && rw) {
        const r = rel(rw);
        x = r.l + Math.min(r.w - 10, 140);
        y = r.t + 14;
      } else if (text) {
        const r = rel(text);
        x = r.l + Math.min(Math.max(20, r.w - 30), 40 + i * 60);
        y = r.t + 10;
      } else return;
      const recent = st.last >= at - 1;
      // A helper that has finished here is hidden, so it neither moves nor blocks the others.
      if (!recent || SCRIPT[at]?.q !== st.q) {
        next[a.key] = { x, y, flip: x > base.width - 240 };
        return;
      }
      const tall = recent ? 30 + 16 * Math.ceil((st.say.length * 6.4) / 214) : 26;
      const wide = recent ? Math.min(230, 24 + st.say.length * 6.4) : 24 + NAME[a.key].length * 7;
      const flip = x > base.width - 240;
      const box = () => (flip ? { l: x - wide, r: x + 4 } : { l: x + 13, r: x + 13 + wide });
      // Move down past any tag this one would cover.
      for (let n = 0; n < 8; n++) {
        const b = box();
        const hit = taken.find((p) => b.l < p.r && b.r > p.l && y + 15 < p.y + p.h && y + 15 + tall > p.y);
        if (!hit) break;
        y = hit.y + hit.h - 13;
      }
      taken.push({ ...box(), y: y + 15, h: tall + 4 });
      next[a.key] = { x, y, flip };
    });
    setSpots(next);
  }, [live, at, size, reduce]);

  const current = at >= 0 ? SCRIPT[at] : null;
  const working = SHOWN.filter((a) => {
    const st = live.agents[a.key];
    return st && current && st.q === current.q && st.last >= at - 1 && busy(st.kind);
  });

  return (
    <MotionConfig reducedMotion="user">
      <div ref={root} className="hc" data-loop role="img"
        aria-label="A replay of a check on the sample midterm. Six AI helpers each have a cursor on the paper. Q1 passes: it is taught in Lecture 7, Week 4. Q4 needs Cohen's d, which no lecture teaches, so the Rewriter suggests a fair rewrite. Q5 is only taught in Week 11, after the Week 9 exam.">
        <div className="hc-view" ref={view} aria-hidden>
          <div className="hc-canvas" ref={canvas} style={{ transform: `translateY(${-shift}px)` }}>
            <div className="hc-head">
              <span className="hc-kicker">GAIE-801 · Midterm · Week 9</span>
              <span className="hc-rule" />
            </div>
            <ol className="hc-qs">
              {QS.map((q) => {
                const v = live.verdict[q.label];
                const on = current?.q === q.label && step >= 0 && !reduce;
                return (
                  <li key={q.label} data-q={q.label} className={`hc-q ${on ? "on" : ""}`}>
                    <span className={`hc-num ${v ? `v-${v}` : ""}`}>{q.label}</span>
                    <div className="hc-body">
                      <p className="hc-text">
                        <Marked text={q.text} hl={live.hl[q.label]} />
                      </p>
                      {live.rewrite[q.label] && (
                        <p className="lc-rewrite">
                          <span className="lc-rw-k">Suggested rewrite</span>
                          <Typed text={live.rewrite[q.label]} />
                        </p>
                      )}
                      <p className="hc-meta">
                        <span>{q.marks} marks · {q.clo}</span>
                        {v && <span className={`hc-v v-${v}`} key={`${q.label}-${v}`}>{VERDICT_WORD[v]}</span>}
                      </p>
                    </div>
                  </li>
                );
              })}
            </ol>

            {!reduce && (
              <div className="lc-layer">
                {SHOWN.map((a) => {
                  const st = live.agents[a.key];
                  const spot = spots[a.key];
                  if (!st || !spot) return null;
                  const here = current?.q === st.q;
                  const recent = st.last >= at - 1;
                  const isBusy = here && recent && busy(st.kind);
                  return (
                    <motion.div key={a.key}
                      className={`lc-cursor ${a.key === "pipeline" ? "lead" : ""} ${spot.flip ? "flip" : ""} ${isBusy ? "busy" : ""} ${recent ? "" : "quiet"}`}
                      initial={{ x: spot.x + 10, y: spot.y + 10, opacity: 0 }}
                      animate={{ x: spot.x, y: spot.y, opacity: here && recent ? 1 : 0 }}
                      transition={{ type: "spring", duration: 0.7, bounce: 0 }}>
                      <Pointer lead={a.key === "pipeline"} />
                      <span className={`lc-tag k-${st.kind}`}>
                        <b>{NAME[a.key]}</b>
                        <AnimatePresence initial={false} mode="popLayout">
                          {recent && (
                            <motion.span key={st.say} className="lc-say"
                              initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, transition: { duration: 0.1 } }}
                              transition={{ duration: 0.2, ease: "easeOut" }}>
                              {st.say}
                              {isBusy && <span className="lc-dots"><i /><i /><i /></span>}
                            </motion.span>
                          )}
                        </AnimatePresence>
                      </span>
                    </motion.div>
                  );
                })}
              </div>
            )}
          </div>
        </div>

        <div className="hc-roster" aria-hidden>
          <ul>
            {SHOWN.map((a) => {
              const st = live.agents[a.key];
              const state = working.includes(a) ? "working" : st ? "done" : "waiting";
              return (
                <li key={a.key} className={`hc-agent ${state}`} title={a.name}>
                  <span className="hc-av">{a.short}</span>
                </li>
              );
            })}
          </ul>
          <span className="hc-status">
            {reduce || at >= end
              ? "3 checked: 1 passed, 1 rewrite to review, 1 needs you"
              : current
                ? `Checking ${current.q} · ${working.length} helper${working.length === 1 ? "" : "s"} working`
                : "Starting the check"}
          </span>
        </div>
      </div>
    </MotionConfig>
  );
}
