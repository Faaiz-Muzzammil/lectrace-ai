"use client";

import { createScope, createTimeline, stagger, svg as animeSvg, utils, type Scope } from "animejs";
import {
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type PointerEvent as ReactPointerEvent,
} from "react";
import { MoveHorizontal } from "lucide-react";
import { ScrollFade } from "@/components/kit/scroll-fade";
import { SlidingNumber } from "@/components/kit/sliding-number";
import { LECTURES, LINKS, QUESTIONS, STARS, judge } from "./sky";

const W = 1060;
const H = 316;
const TOP = 18;
const BOTTOM = 250;
const WEEKS = LECTURES.length;
const COL = 72; // one teaching week across the board
const x = (week: number) => 64 + (week - 1) * COL;
const examX = (week: number) => x(week) + COL / 2;
const ABSENT_X = 968;
const y = (raw: number) => 40 + ((raw - 112) * 190) / 240;
const textW = (s: string) => s.length * 6.9;

// useLayoutEffect warns on the server; the intro only ever runs in the browser.
const useBrowserLayoutEffect = typeof window === "undefined" ? useEffect : useLayoutEffect;

/** A circle drawn the way a lecturer rings a word: one loop that overshoots its start. */
function ring(cx: number, cy: number, rx: number, ry: number) {
  const pts: string[] = [];
  const start = -2.2;
  const turn = Math.PI * 2 + 0.5;
  for (let i = 0; i <= 48; i++) {
    const t = start + (turn * i) / 48;
    const grow = 1 + 0.07 * (i / 48);
    pts.push(`${(cx + Math.cos(t) * rx * grow).toFixed(1)},${(cy + Math.sin(t) * ry * grow).toFixed(1)}`);
  }
  return `M${pts.join(" L")}`;
}

/**
 * The hero board: the real sample course's first twelve weeks written in chalk.
 * The yellow line is the exam week (drag it, or pick a week on the ledge). Topics a
 * question needs that are missing, or taught after the exam, get ringed in coral chalk,
 * and the ledge says how many of the midterm's questions need attention.
 */
export function BoardChart() {
  const [week, setWeek] = useState(9);
  const [hoverWeek, setHoverWeek] = useState<number | null>(null);
  const [dragging, setDragging] = useState(false);
  const [ready, setReady] = useState(false);
  const svg = useRef<SVGSVGElement>(null);
  const scope = useRef<Scope | null>(null);

  // Chalk goes on the board once: week lines, then topics in week order, then the links.
  useBrowserLayoutEffect(() => {
    const el = svg.current;
    if (!el) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      el.dataset.intro = "done";
      setReady(true);
      return;
    }
    el.dataset.intro = "pending";
    scope.current = createScope({ root: svg }).add(() => {
      const cols = animeSvg.createDrawable(".col line");
      const links = animeSvg.createDrawable(".link:not(.broken)");
      el.dataset.intro = "drawing";
      createTimeline({
        defaults: { ease: "outExpo" },
        onComplete: (self) => {
          utils.cleanInlineStyles(self);
          el.dataset.intro = "done";
          setReady(true);
        },
      })
        .add(cols, { draw: ["0 0", "0 1"], duration: 900, delay: stagger(60) }, 0)
        .add(".col text", { opacity: [0, 1], duration: 500, delay: stagger(60) }, 150)
        .add(".topic", {
          opacity: [0, 1],
          translateY: [6, 0],
          duration: 600,
          delay: (t: unknown) => Number((t as SVGGElement).dataset.week) * 80,
        }, 300)
        .add(links, { draw: ["0 0", "0 1"], duration: 800, delay: stagger(25) }, 900)
        .add(".link.broken, .absent-label", { opacity: [0, 1], duration: 600 }, 1300)
        .add(".exam-line", { opacity: [0, 1], duration: 600 }, 1200);
    });
    return () => {
      scope.current?.revert();
      el.dataset.intro = "done";
    };
  }, []);

  // On narrow screens the board scrolls sideways; open it at the exam end, where the gaps are.
  useEffect(() => {
    const scroller = svg.current?.closest<HTMLElement>(".overflow-x-auto");
    if (scroller && scroller.scrollWidth > scroller.clientWidth) scroller.scrollLeft = scroller.scrollWidth - scroller.clientWidth;
  }, []);

  const pos = useMemo(() => {
    const m = new Map<string, { x: number; y: number }>();
    for (const s of STARS) m.set(s.id, { x: s.week === null ? ABSENT_X : x(s.week), y: y(s.y) });
    return m;
  }, []);

  const results = QUESTIONS.map((q) => ({ q, ...judge(q, week) }));
  const flagged = results.filter((r) => r.verdict === "flag");

  // A gap is a topic a flagged question needs that is in no lecture, or taught after the exam.
  const gapOf = new Map<string, string[]>();
  for (const r of flagged) {
    for (const id of r.q.needs) {
      const s = STARS.find((t) => t.id === id)!;
      if (s.week === null || s.week > week) gapOf.set(id, [...(gapOf.get(id) ?? []), r.q.label]);
    }
  }

  function weekAt(clientX: number) {
    const el = svg.current;
    const ctm = el?.getScreenCTM();
    if (!el || !ctm) return week;
    const pt = el.createSVGPoint();
    pt.x = clientX;
    pt.y = 0;
    const sx = pt.matrixTransform(ctm.inverse()).x;
    return Math.min(WEEKS, Math.max(1, Math.round((sx - examX(1)) / COL) + 1));
  }
  function grab(e: ReactPointerEvent<SVGElement>) {
    e.preventDefault();
    (e.currentTarget as Element).setPointerCapture(e.pointerId);
    setDragging(true);
    setWeek(weekAt(e.clientX));
  }
  const move = (e: ReactPointerEvent<SVGElement>) => dragging && setWeek(weekAt(e.clientX));
  const drop = () => setDragging(false);

  function pickKeys(e: KeyboardEvent<HTMLDivElement>) {
    const d = e.key === "ArrowRight" || e.key === "ArrowUp" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowDown" ? -1 : 0;
    const to = e.key === "Home" ? 1 : e.key === "End" ? WEEKS : d ? Math.min(WEEKS, Math.max(1, week + d)) : null;
    if (to === null) return;
    e.preventDefault();
    setWeek(to);
    e.currentTarget.querySelector<HTMLButtonElement>(`[data-week="${to}"]`)?.focus();
  }

  return (
    <div className="board-work">
      <div className="board-chart">
        <ScrollFade hideScrollbar={false}>
          <svg ref={svg} viewBox={`0 0 ${W} ${H}`} data-intro="pending" role="img"
            className={`chalk ${dragging ? "dragging" : ""} ${hoverWeek ? "week-focus" : ""} ${ready ? "ready" : ""}`}
            aria-label={`The sample course's first ${WEEKS} weeks. With the exam in Week ${week}, ${flagged.length} of ${QUESTIONS.length} questions need attention.`}
            onPointerLeave={() => setHoverWeek(null)}>
            {LECTURES.map((l) => (
              <g key={l.week} className={`col ${l.week > week ? "after" : ""}`} onPointerEnter={() => setHoverWeek(l.week)}>
                <rect className="col-hit" x={x(l.week) - 14} y={TOP} width={COL} height={H - TOP} />
                <line x1={x(l.week)} y1={TOP} x2={x(l.week)} y2={BOTTOM} />
                <text x={x(l.week)} y={276} className="wk">W{l.week}</text>
                <text x={x(l.week)} y={294} className="wt">{l.title}</text>
              </g>
            ))}

            <text x={ABSENT_X} y={276} className="wk absent-label">In no lecture</text>

            <g className="exam-wrap" style={{ transform: `translateX(${examX(week)}px)` }}>
              <g className="exam-line">
                <line x1={0} y1={6} x2={0} y2={BOTTOM + 6} />
                <text x={-8} y={14} textAnchor="end">exam</text>
                <rect className="grab" x={-22} y={0} width={44} height={BOTTOM + 10} onPointerDown={grab}
                  onPointerMove={move} onPointerUp={drop} onPointerCancel={drop} />
              </g>
            </g>

            {LINKS.map(([a, b], i) => {
              const p = pos.get(a)!;
              const q = pos.get(b)!;
              const broken = STARS.find((s) => s.id === b)!.week === null || STARS.find((s) => s.id === a)!.week === null;
              return <line key={i} x1={p.x} y1={p.y} x2={q.x} y2={q.y} pathLength={broken ? 1 : undefined}
                className={`link ${broken ? "broken" : ""}`} />;
            })}

            {STARS.map((s) => {
              const p = pos.get(s.id)!;
              const absent = s.week === null;
              const after = !absent && s.week! > week;
              const anchor = absent ? "middle" : "start";
              const tx = absent ? p.x : p.x + 10;
              const ty = absent ? p.y + 22 : p.y + 4;
              const dim = hoverWeek !== null && s.week !== hoverWeek;
              return (
                <g key={s.id} data-week={s.week ?? WEEKS + 1}
                  className={`topic ${s.depth} ${absent ? "absent" : ""} ${after ? "after" : ""} ${dim ? "dim" : ""}`}>
                  <circle cx={p.x} cy={p.y} r={absent ? 5 : s.depth === "developed" ? 4.5 : 3.2} />
                  <text x={tx} y={ty} textAnchor={anchor}>{s.name}</text>
                </g>
              );
            })}

            {/* coral rings round every gap, with the questions that hit it */}
            {ready &&
              [...gapOf.entries()].map(([id, qs]) => {
                const s = STARS.find((t) => t.id === id)!;
                const p = pos.get(id)!;
                const w = textW(s.name);
                const absent = s.week === null;
                const cx = absent ? p.x : p.x + 10 + w / 2 - 6;
                const cy = absent ? p.y + 11 : p.y;
                const rx = Math.max(w / 2 + 18, 34);
                const ry = absent ? 26 : 16;
                return (
                  <g key={`${id}-${week}`} className="gap-ring">
                    <path d={ring(cx, cy, rx, ry)} pathLength={1} />
                    <text x={cx} y={cy - ry - 7} textAnchor="middle">{qs.join(" ")}</text>
                  </g>
                );
              })}

          </svg>
        </ScrollFade>
      </div>

      <div className="ledge">
        <div className="exam-pick" role="radiogroup" aria-label="Week the exam is held" onKeyDown={pickKeys}>
          <span aria-hidden>Exam in week</span>
          {LECTURES.map((l) => (
            <button key={l.week} type="button" role="radio" data-week={l.week} aria-checked={l.week === week}
              aria-label={`Week ${l.week}`} tabIndex={l.week === week ? 0 : -1} onClick={() => setWeek(l.week)}>
              {l.week}
            </button>
          ))}
        </div>
        <p className="ledge-result" aria-live="polite">
          <b><SlidingNumber value={flagged.length} /></b> of {QUESTIONS.length} questions need attention
          {flagged.length > 0 && <span className="mono">{flagged.map((r) => r.q.label).join(" · ")}</span>}
        </p>
        <p className="ledge-hint">
          <MoveHorizontal size={15} aria-hidden /> Drag the exam line, or pick a week
        </p>
      </div>
    </div>
  );
}
