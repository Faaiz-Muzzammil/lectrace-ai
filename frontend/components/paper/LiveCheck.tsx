"use client";

import { AnimatePresence, MotionConfig, motion, useReducedMotion } from "motion/react";
import { Fragment, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { Paper, Run, RunEvent } from "@/lib/api";
import { RunLedger, useRunFeed, type RunFeed } from "@/components/RunLedger";
import { PaperSheet, sheetFromPaper, type SheetItem, type SheetVerdict } from "./PaperSheet";

// The check, watched live. The exam sits on the left as it will print; every AI helper has
// its own cursor on it, moves to the question it is working on, highlights the words it is
// searching for and says what it is doing. Verdicts are stamped on the paper as they land.
// Events arrive from the server in batches, so they are replayed at a readable pace and the
// replay speeds up when it falls behind.

export type AgentKey = "pipeline" | "concept" | "coverage" | "answer" | "bloom" | "verifier" | "fix";

interface AgentDef {
  key: AgentKey;
  name: string;
  short: string;
  role: string;
}

const AGENTS: AgentDef[] = [
  { key: "pipeline", name: "Lead", short: "LD", role: "Hands each question to the helpers and gives the verdict." },
  { key: "concept", name: "Topic mapper", short: "TM", role: "Maps what each lecture teaches." },
  { key: "coverage", name: "Coverage", short: "CV", role: "Finds what the question needs in your lectures." },
  { key: "answer", name: "Test answerer", short: "TA", role: "Answers the question from your lectures only." },
  { key: "bloom", name: "Level checker", short: "LC", role: "Reads the Bloom level and matches your outcomes." },
  { key: "verifier", name: "Fact checker", short: "FC", role: "Checks every citation against the passage it quotes." },
  { key: "fix", name: "Rewriter", short: "RW", role: "Called only when a check fails. Proposes a fair rewrite." },
];
const BY_KEY = Object.fromEntries(AGENTS.map((a) => [a.key, a])) as Record<AgentKey, AgentDef>;

const GROUPS: { title: string; keys: AgentKey[] }[] = [
  { title: "leads the check", keys: ["pipeline"] },
  { title: "first, if the topic map is old", keys: ["concept"] },
  { title: "read each question in parallel", keys: ["coverage", "answer", "bloom"] },
  { title: "then", keys: ["verifier"] },
  { title: "only if a check fails", keys: ["fix"] },
];

// Highlights are drawn in this order of priority where two helpers mark the same words.
const HL_ORDER: AgentKey[] = ["bloom", "coverage", "verifier", "answer"];

const STOP = new Set(
  ("what which with from that this their there about lecture lectures question questions using between does into your " +
    "each they been have when where then than also given following answer marks students course week weeks taught " +
    "would could should will must shall them these those other some more most such only very used uses").split(" "),
);

const BLOOM_VERBS = (
  "define list recall state name identify label outline explain describe summarise summarize classify discuss interpret " +
  "illustrate apply calculate compute solve use demonstrate implement show sketch draw analyse analyze compare contrast " +
  "differentiate distinguish examine evaluate justify assess critique argue judge design create propose construct develop " +
  "formulate derive prove write"
).split(" ");

// ------------------------------------------------------------------ folding events into live state

interface AgentState {
  target: string | null; // a sheet item key, or "head" for work on the whole course
  say: string;
  kind: RunEvent["kind"];
  last: number; // index of the agent's latest event in the replay
  done: number;
}

interface LiveVerdict {
  verdict: SheetVerdict;
  note?: string;
}

interface LiveState {
  agents: Partial<Record<AgentKey, AgentState>>;
  hl: Record<string, Partial<Record<AgentKey, string[]>>>;
  kept: Record<string, string[]>; // concepts the coverage helper settled on, kept after the verdict
  verdict: Record<string, LiveVerdict>;
  rewrite: Record<string, string>;
  focus: string | null;
  count: number;
}

const EMPTY: LiveState = { agents: {}, hl: {}, kept: {}, verdict: {}, rewrite: {}, focus: null, count: 0 };

function terms(query: string): string[] {
  return query
    .toLowerCase()
    .split(/[^a-z0-9'-]+/)
    .filter((w) => w.length >= 4 && !STOP.has(w))
    .slice(0, 6);
}

function firstVerb(text: string): string | null {
  let best: { at: number; verb: string } | null = null;
  for (const v of BLOOM_VERBS) {
    const m = new RegExp(`\\b${v}\\b`, "i").exec(text);
    if (m && (!best || m.index < best.at)) best = { at: m.index, verb: m[0] };
  }
  return best?.verb ?? null;
}

function sayFor(e: RunEvent, label: string | null): string {
  let m = e.message
    .replace(/^Searched lectures for/, "Searching lectures for")
    .replace(/^Read around/, "Reading around")
    .replace(/^Looked up/, "Looking up")
    .replace(/^Waited (\d+)s for the model rate limit\.$/, "Waited $1s for a free model slot.");
  if (e.agent === "pipeline" && e.kind === "start" && label) {
    const what = /auditing (.+)\.$/.exec(m)?.[1] ?? "the wording";
    m = `${label}: reading ${what}, handing it to Coverage, Test answerer and Level checker.`;
  }
  return m.length > 96 ? `${m.slice(0, 93).trimEnd()}…` : m;
}

function fold(events: RunEvent[], keyOf: Record<number, string>, textOf: Record<string, string>): LiveState {
  const s: LiveState = { agents: {}, hl: {}, kept: {}, verdict: {}, rewrite: {}, focus: null, count: events.length };
  events.forEach((e, i) => {
    const agent = e.agent as AgentKey;
    if (!BY_KEY[agent]) return;
    const key = e.question_id !== null ? (keyOf[e.question_id] ?? null) : null;
    const target = key ?? (agent === "concept" || agent === "pipeline" ? "head" : null);
    const prev = s.agents[agent];
    s.agents[agent] = {
      target: target ?? prev?.target ?? null,
      say: sayFor(e, key),
      kind: e.kind,
      last: i,
      done: (prev?.done ?? 0) + (e.kind === "result" ? 1 : 0),
    };
    if (key) s.focus = key;
    if (!key) return;

    const hl = (s.hl[key] ??= {});
    const args = (e.data?.args ?? null) as Record<string, unknown> | null;
    if (e.kind === "tool" && args) {
      if (typeof args.query === "string") hl[agent] = terms(args.query);
      else if (typeof args.name === "string") hl[agent] = [String(args.name).toLowerCase()];
    }
    if (agent === "bloom" && e.kind === "start") {
      const v = firstVerb(textOf[key] ?? "");
      if (v) hl.bloom = [v.toLowerCase()];
    }
    if (agent === "coverage" && e.kind === "result") {
      const list = /concept\(s\):\s*(.+)$/.exec(e.message)?.[1];
      if (list) hl.coverage = list.split(/,\s*/).map((x) => x.trim().toLowerCase()).filter(Boolean).slice(0, 8);
    }
    if (agent === "verifier" && e.kind === "start" && hl.coverage) hl.verifier = hl.coverage;
    if (agent === "fix" && e.kind === "start") delete s.rewrite[key];
    if (agent === "fix" && e.kind === "result") {
      const text = /“(.+)”/.exec(e.message)?.[1];
      if (text) s.rewrite[key] = text;
    }
    if (agent === "pipeline" && e.kind === "start") {
      delete s.verdict[key];
      s.hl[key] = {};
    }
    if (agent === "pipeline" && e.kind === "result") {
      const v = String(e.data?.verdict ?? "");
      const origin = String(e.data?.origin ?? "original");
      const why = /\(([^)]+)\)\.?$/.exec(e.message)?.[1];
      if (hl.coverage?.length) s.kept[key] = hl.coverage;
      s.hl[key] = {};
      if (origin === "fix") {
        s.verdict[key] = v === "pass"
          ? { verdict: "note", note: "The suggested rewrite passes every check. Review it before you approve." }
          : { verdict: "flag", note: `The rewrite is still flagged${why ? `: ${why}` : ""}.` };
      } else if (v === "pass") s.verdict[key] = { verdict: "pass" };
      else if (v === "flag") s.verdict[key] = { verdict: "note", note: why ? `A note for you: ${why}.` : undefined };
      else if (v === "fail") s.verdict[key] = { verdict: "flag", note: why ? `Needs attention: ${why}.` : undefined };
    }
  });
  return s;
}

// ------------------------------------------------------------------ the wording, with live highlights

const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

export function Marked({ text, hl, kept }: { text: string; hl?: Partial<Record<AgentKey, string[]>>; kept?: string[] }) {
  const spans: { start: number; end: number; agent: AgentKey | "kept"; term: string }[] = [];
  const claim = (agent: AgentKey | "kept", list: string[] | undefined) => {
    if (!list) return;
    let n = 0;
    for (const term of list) {
      // A phrase matches whole; a single word also matches its plural and other endings.
      const words = term.split(/\s+/).filter(Boolean);
      const rx = words.length > 1
        ? new RegExp(words.map(esc).join("\\s+"), "gi")
        : new RegExp(`\\b${esc(term.replace(/s$/, ""))}[\\w'-]*`, "gi");
      for (const m of text.matchAll(rx)) {
        const start = m.index ?? 0;
        const end = start + m[0].length;
        if (spans.some((x) => start < x.end && end > x.start)) continue;
        spans.push({ start, end, agent, term });
        if (++n >= 6) return;
      }
    }
  };
  for (const a of HL_ORDER) claim(a, hl?.[a]);
  claim("kept", kept);
  if (!spans.length) return <>{text}</>;
  spans.sort((a, b) => a.start - b.start);
  const out: ReactNode[] = [];
  let at = 0;
  for (const s of spans) {
    if (s.start > at) out.push(<Fragment key={`t${at}`}>{text.slice(at, s.start)}</Fragment>);
    out.push(
      <mark key={`${s.agent}-${s.start}`} className={`lc-hl a-${s.agent}`} data-agent={s.agent}
        title={s.agent === "kept" ? "Needed by this question" : `${BY_KEY[s.agent].name} is looking at this`}>
        {text.slice(s.start, s.end)}
      </mark>,
    );
    at = s.end;
  }
  if (at < text.length) out.push(<Fragment key={`t${at}`}>{text.slice(at)}</Fragment>);
  return <>{out}</>;
}

export function Typed({ text }: { text: string }) {
  const reduce = useReducedMotion();
  const [n, setN] = useState(reduce ? text.length : 0);
  useEffect(() => {
    if (reduce) {
      setN(text.length);
      return;
    }
    let raf = 0;
    const t0 = performance.now();
    const dur = Math.min(2400, 22 * text.length);
    const step = (t: number) => {
      const k = Math.min(1, (t - t0) / dur);
      setN(Math.round(k * text.length));
      if (k < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [text, reduce]);
  return (
    <>
      <span className="sr-only">{text}</span>
      <span aria-hidden>
        {text.slice(0, n)}
        {n < text.length && <span className="lc-caret" />}
      </span>
    </>
  );
}

// ------------------------------------------------------------------ cursors

function Pointer({ lead }: { lead: boolean }) {
  return (
    <svg viewBox="0 0 16 16" aria-hidden className="lc-ptr">
      <path d="M1.5 1.2 14 6.6 8.4 8.3 6.2 14 1.5 1.2Z"
        fill={lead ? "#ffffff" : "#0a0a0a"} stroke={lead ? "#0a0a0a" : "#ffffff"} strokeWidth="1.3" strokeLinejoin="round" />
    </svg>
  );
}

interface Spot {
  x: number;
  y: number;
  flip: boolean;
}

// Only the latest helpers say what they are doing on the paper; the roster carries the rest.
const isRecent = (st: AgentState, count: number) => st.last >= count - 2;
// A tag's height, estimated from its wording at about 6.4px a character in a 232px line.
const tagHeight = (st: AgentState, count: number) =>
  isRecent(st, count) ? 30 + 16 * Math.ceil((st.say.length * 6.4) / 232) : 26;

const busyKind = (k?: RunEvent["kind"]) => k === "start" || k === "tool" || k === "info" || k === "warn";

function Cursors({ live, spots, ended }: { live: LiveState; spots: Partial<Record<AgentKey, Spot>>; ended: boolean }) {
  return (
    <div className="lc-layer" aria-hidden>
      {AGENTS.map((a) => {
        const st = live.agents[a.key];
        const spot = spots[a.key];
        if (!st || !spot) return null;
        const recent = isRecent(st, live.count);
        const busy = !ended && busyKind(st.kind);
        return (
          <motion.div key={a.key}
            className={`lc-cursor ${a.key === "pipeline" ? "lead" : ""} ${spot.flip ? "flip" : ""} ${busy ? "busy" : ""} ${recent ? "" : "quiet"}`}
            initial={{ x: 8, y: 8, opacity: 0 }}
            animate={{ x: spot.x, y: spot.y, opacity: ended ? 0.35 : recent || busy ? 1 : 0.7 }}
            transition={{ type: "spring", duration: 0.7, bounce: 0 }}>
            <Pointer lead={a.key === "pipeline"} />
            <span className={`lc-tag k-${st.kind}`}>
              <b>{a.name}</b>
              <AnimatePresence initial={false} mode="popLayout">
                {recent && !ended && (
                  <motion.span key={st.say} className="lc-say"
                    initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, transition: { duration: 0.1 } }}
                    transition={{ duration: 0.2, ease: "easeOut" }}>
                    {st.say}
                    {busy && <span className="lc-dots"><i /><i /><i /></span>}
                  </motion.span>
                )}
              </AnimatePresence>
            </span>
          </motion.div>
        );
      })}
    </div>
  );
}

// ------------------------------------------------------------------ roster

function Roster({ live, run, ended }: { live: LiveState; run: Run | null; ended: boolean }) {
  const order = useMemo(
    () => GROUPS.filter((g) => g.keys.some((k) => k !== "concept" || live.agents.concept)),
    [live.agents.concept],
  );
  const working = AGENTS.filter((a) => !ended && busyKind(live.agents[a.key]?.kind)).length;
  return (
    <section className="lc-roster" aria-label="AI helpers">
      <div className="lc-roster-head">
        <h2>Helpers at work</h2>
        <span className="lc-count">
          {ended ? "Done" : run?.status === "queued" || !live.count ? "Getting ready" : `${working} working now`}
        </span>
      </div>
      {order.map((g) => (
        <div key={g.title} className="lc-group">
          <h3>{g.title}</h3>
          <ul>
            {g.keys.map((k) => {
              const a = BY_KEY[k];
              const st = live.agents[k];
              const state = !st ? "waiting" : !ended && busyKind(st.kind) ? "working" : "done";
              return (
                <li key={k} className={`lc-agent ${state}`}>
                  <span className="lc-av">{a.short}</span>
                  <div style={{ minWidth: 0 }}>
                    <div className="lc-name">
                      <span>{a.name}</span>
                      <span className="lc-state">
                        {state === "working" ? "working" : state === "done" ? (st!.done ? `${st!.done} done` : "idle") : "waiting"}
                      </span>
                    </div>
                    <AnimatePresence initial={false} mode="popLayout">
                      <motion.p key={st?.say ?? a.role} className="lc-doing"
                        initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, transition: { duration: 0.1 } }}
                        transition={{ duration: 0.2, ease: "easeOut" }}>
                        {st && !ended ? st.say : a.role}
                      </motion.p>
                    </AnimatePresence>
                  </div>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </section>
  );
}

// ------------------------------------------------------------------ the stage

export function LiveCheck({
  paper,
  runId,
  aside,
  onSettled,
}: {
  paper: Paper;
  runId: number | null;
  /** The right-hand column while no check is running. */
  aside: ReactNode;
  onSettled?: (run: Run) => void;
}) {
  const reduce = useReducedMotion();
  const feed = useRunFeed(runId);
  const [playedId, setPlayedId] = useState(0);
  const frame = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLDivElement>(null);
  const userAt = useRef(0);
  const [spots, setSpots] = useState<Partial<Record<AgentKey, Spot>>>({});
  const [size, setSize] = useState(0);
  const told = useRef<number | null>(null);
  const onSettledRef = useRef(onSettled);
  onSettledRef.current = onSettled;

  useEffect(() => setPlayedId(0), [runId]);

  const keyOf = useMemo(() => Object.fromEntries(paper.questions.map((q) => [q.id, q.label])), [paper.questions]);
  const textOf = useMemo(() => Object.fromEntries(paper.questions.map((q) => [q.label, q.text])), [paper.questions]);
  const labels = keyOf;

  const played = useMemo(() => feed.events.filter((e) => e.id <= playedId), [feed.events, playedId]);
  const queue = feed.events.length - played.length;
  const live = useMemo(() => (runId === null ? EMPTY : fold(played, keyOf, textOf)), [runId, played, keyOf, textOf]);
  const drained = feed.settled && queue === 0;

  // Replay: one event at a time, slower for results, faster when behind or once the run is over.
  useEffect(() => {
    const next = feed.events.find((e) => e.id > playedId);
    if (!next) return;
    const base = next.kind === "result" ? 950 : next.kind === "start" ? 700 : 560;
    const speed = Math.max(1, queue / 5) * (feed.settled ? 3 : 1);
    const t = window.setTimeout(() => setPlayedId(next.id), base / speed);
    return () => window.clearTimeout(t);
  }, [feed.events, feed.settled, playedId, queue]);

  // Hand back once the replay has caught up, with a beat to see the last stamp.
  useEffect(() => {
    if (!drained || !feed.run || told.current === feed.run.id) return;
    const run = feed.run;
    const t = window.setTimeout(() => {
      told.current = run.id;
      onSettledRef.current?.(run);
    }, 1400);
    return () => window.clearTimeout(t);
  }, [drained, feed.run]);

  useEffect(() => {
    const el = canvas.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setSize((n) => n + 1));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // Where each cursor points: the words it highlighted, else its place on the question's row.
  useLayoutEffect(() => {
    const root = canvas.current;
    if (!root || runId === null) return;
    const base = root.getBoundingClientRect();
    const next: Partial<Record<AgentKey, Spot>> = {};
    const taken: { x: number; y: number; h: number }[] = [];
    AGENTS.forEach((a, i) => {
      const st = live.agents[a.key];
      if (!st?.target) return;
      let x = 0;
      let y = 0;
      const rel = (el: Element) => {
        const r = el.getBoundingClientRect();
        return { l: r.left - base.left, t: r.top - base.top, w: r.width, h: r.height };
      };
      if (st.target === "head") {
        const h = root.querySelector(".ps-head");
        if (!h) return;
        const r = rel(h);
        x = r.l + r.w / 2 - 60 + i * 26;
        y = r.t + r.h - 6;
      } else {
        const row = root.querySelector(`#${CSS.escape(`sheet-${st.target}`)}`);
        if (!row) return;
        const mark = row.querySelector(`mark[data-agent="${a.key}"]`);
        const num = row.querySelector(".ps-num");
        const rw = row.querySelector(".lc-rewrite");
        const text = row.querySelector(".ps-text");
        if (mark) {
          const r = rel(mark);
          x = r.l + Math.min(r.w * 0.7, r.w - 4);
          y = r.t + r.h - 3;
        } else if (a.key === "pipeline" && num) {
          const r = rel(num);
          x = r.l + r.w - 4;
          y = r.t + r.h - 4;
        } else if (a.key === "fix" && rw) {
          const r = rel(rw);
          x = r.l + Math.min(r.w - 10, 120);
          y = r.t + r.h - 4;
        } else if (text) {
          const r = rel(text);
          x = r.l + Math.min(Math.max(20, r.w - 30), 30 + i * 64);
          y = r.t + 8 + (i % 2) * 10;
        } else return;
      }
      // Stack a cursor whose tag would sit on top of another's.
      const tall = tagHeight(st, live.count);
      for (let n = 0; n < 8; n++) {
        const hit = taken.find((p) => Math.abs(p.x - x) < 130 && y < p.y + p.h && y + tall > p.y);
        if (!hit) break;
        y = hit.y + hit.h;
        x += 6;
      }
      taken.push({ x, y, h: tall });
      next[a.key] = { x, y, flip: x > base.width - 250 };
    });
    setSpots(next);
  }, [live, runId, size]);

  // Follow the work down the paper, unless the teacher has just scrolled it themselves.
  useEffect(() => {
    const box = frame.current;
    const root = canvas.current;
    if (!box || !root || !live.focus || Date.now() - userAt.current < 5000) return;
    const row = root.querySelector<HTMLElement>(`#${CSS.escape(`sheet-${live.focus}`)}`);
    if (!row) return;
    const top = row.getBoundingClientRect().top - box.getBoundingClientRect().top + box.scrollTop;
    const view = box.clientHeight;
    if (top < box.scrollTop + 60 || top > box.scrollTop + view - 160) {
      box.scrollTo({ top: Math.max(0, top - view * 0.3), behavior: reduce ? "auto" : "smooth" });
    }
  }, [live.focus, reduce]);

  const running = runId !== null;
  const audited = paper.questions.some((q) => q.audits.length > 0);
  const sheet = useMemo(() => {
    const s = sheetFromPaper(paper, "original");
    if (!running) return s;
    for (const sec of s.sections)
      for (const q of sec.questions)
        for (const it of q.items) it.mark = live.verdict[it.key] ?? { verdict: "none" };
    return s;
  }, [paper, running, live.verdict]);

  const activeRows = useMemo(() => {
    const set = new Set<string>();
    if (drained) return set;
    for (const a of AGENTS) {
      const st = live.agents[a.key];
      if (st?.target && st.target !== "head" && busyKind(st.kind)) set.add(st.target);
    }
    return set;
  }, [live, drained]);

  const ledgerFeed: RunFeed = { run: feed.run, events: played, lost: feed.lost, settled: drained };

  return (
    <MotionConfig reducedMotion="user">
      <div className={`lc ${running ? "running" : ""}`}>
        <div className="lc-paper" ref={frame} tabIndex={0} aria-label="The exam paper"
          onWheel={() => (userAt.current = Date.now())} onTouchMove={() => (userAt.current = Date.now())}
          onKeyDown={() => (userAt.current = Date.now())}>
          <div className="lc-canvas" ref={canvas}>
            <PaperSheet sheet={sheet} compact marked={running || audited}
              renderText={running ? (it: SheetItem) => <Marked text={it.text} hl={live.hl[it.key]} kept={live.kept[it.key]} /> : undefined}
              extra={running ? (it: SheetItem) => live.rewrite[it.key] ? (
                <p className="lc-rewrite"><span className="lc-rw-k">Suggested rewrite</span><Typed text={live.rewrite[it.key]} /></p>
              ) : null : undefined}
              rowClass={running ? (it: SheetItem) => (activeRows.has(it.key) ? "lc-active" : undefined) : undefined} />
            {running && <Cursors live={live} spots={spots} ended={drained} />}
          </div>
        </div>
        <div className="lc-side">
          {running ? (
            <>
              <Roster live={live} run={feed.run} ended={drained} />
              <div className="mt-16">
                <RunLedger runId={runId} title="Log" labels={labels} compact feed={ledgerFeed} />
              </div>
            </>
          ) : (
            aside
          )}
        </div>
      </div>
    </MotionConfig>
  );
}
