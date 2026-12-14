"use client";

import { Network, RotateCw, Search, X } from "lucide-react";
import { Fragment, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import useSWR, { useSWRConfig } from "swr";
import { api, fetcher, isActive, type Course, type GraphEdge, type GraphNode, type GraphPayload, type Health } from "@/lib/api";
import { RunLedger } from "@/components/RunLedger";
import { Dots, Note, Spinner, errorText, plural, usePassage, useToast, when } from "@/components/ui";

type Linked = { n: GraphNode; e: GraphEdge; late: boolean };

const isLate = (from?: GraphNode, to?: GraphNode) =>
  !!from && !!to && from.first_week !== null && to.first_week !== null && from.first_week > to.first_week;

type Box = { x: number; y: number; w: number; h: number };

/** Walk the links from one topic: everything it rests on, and everything that rests on it. */
function chain(id: string, edges: GraphEdge[]) {
  const up = new Map<string, string[]>();
  const down = new Map<string, string[]>();
  for (const e of edges) {
    up.set(e.to, [...(up.get(e.to) ?? []), e.from]);
    down.set(e.from, [...(down.get(e.from) ?? []), e.to]);
  }
  const walk = (start: string, next: Map<string, string[]>) => {
    const seen = new Set<string>();
    const todo = [...(next.get(start) ?? [])];
    while (todo.length) {
      const n = todo.pop()!;
      if (seen.has(n) || n === start) continue;
      seen.add(n);
      todo.push(...(next.get(n) ?? []));
    }
    return seen;
  };
  return { needs: walk(id, up), leads: walk(id, down) };
}

function edgePath(a: Box, b: Box): string {
  const ax = a.x + a.w / 2;
  const bx = b.x + b.w / 2;
  if (b.y > a.y + a.h / 2) {
    // Downward, the usual case: earlier week to later week.
    const y1 = a.y + a.h;
    const y2 = b.y;
    const k = Math.max(24, (y2 - y1) * 0.45);
    return `M${ax},${y1} C${ax},${y1 + k} ${bx},${y2 - k} ${bx},${y2}`;
  }
  if (Math.abs(b.y - a.y) < 4) {
    // Same line: a low arch over the chips.
    const lift = Math.min(40, 14 + Math.abs(bx - ax) * 0.12);
    return `M${ax},${a.y} C${ax},${a.y - lift} ${bx},${b.y - lift} ${bx},${b.y}`;
  }
  // Upward: a prerequisite that is taught later.
  const y1 = a.y;
  const y2 = b.y + b.h;
  const k = Math.max(24, (y1 - y2) * 0.45);
  return `M${ax},${y1} C${ax},${y1 - k} ${bx},${y2 + k} ${bx},${y2}`;
}

function TopicMap({
  data,
  selected,
  onSelect,
  query,
}: {
  data: GraphPayload;
  selected: string | null;
  onSelect: (id: string | null) => void;
  query: string;
}) {
  const graph = data.graph!;
  const byId = useMemo(() => new Map(graph.nodes.map((n) => [n.id, n])), [graph]);
  const direct = useMemo(() => graph.edges.filter((e) => e.direct && byId.has(e.from) && byId.has(e.to)), [graph, byId]);
  const [hover, setHover] = useState<string | null>(null);
  const focus = hover ?? selected;

  const weeks = useMemo(() => {
    const all = [
      ...graph.nodes.map((n) => n.first_week ?? n.first_mention_week),
      ...data.lectures.map((l) => l.week),
      ...data.assessments.map((a) => a.week),
    ].filter((w) => w > 0);
    const last = Math.max(1, ...all);
    return Array.from({ length: last }, (_, i) => i + 1);
  }, [graph, data.lectures, data.assessments]);

  // Order each week so a topic sits under the topics it builds on: fewer and shorter crossings.
  const byWeek = useMemo(() => {
    const m = new Map<number, GraphNode[]>();
    for (const n of graph.nodes) {
      const w = n.first_week ?? n.first_mention_week;
      m.set(w, [...(m.get(w) ?? []), n]);
    }
    const pos = new Map<string, number>();
    const preds = new Map<string, string[]>();
    const succs = new Map<string, string[]>();
    for (const e of direct) {
      preds.set(e.to, [...(preds.get(e.to) ?? []), e.from]);
      succs.set(e.from, [...(succs.get(e.from) ?? []), e.to]);
    }
    const mean = (ids: string[] | undefined) => {
      const v = (ids ?? []).map((i) => pos.get(i)).filter((x): x is number => x !== undefined);
      return v.length ? v.reduce((s, x) => s + x, 0) / v.length : undefined;
    };
    const place = (list: GraphNode[], key: (n: GraphNode) => number | undefined) => {
      list.sort((a, b) => (key(a) ?? 0.5) - (key(b) ?? 0.5) || a.name.localeCompare(b.name));
      list.forEach((n, i) => pos.set(n.id, list.length > 1 ? i / (list.length - 1) : 0.5));
    };
    const order = [...m.keys()].sort((a, b) => a - b);
    for (const w of order) place(m.get(w)!, (n) => mean(preds.get(n.id)));
    for (const w of [...order].reverse()) place(m.get(w)!, (n) => mean(preds.get(n.id)) ?? mean(succs.get(n.id)));
    return m;
  }, [graph, direct]);

  const lateNeeds = useMemo(() => {
    const s = new Set<string>();
    for (const e of graph.edges) if (isLate(byId.get(e.from), byId.get(e.to))) s.add(e.to);
    return s;
  }, [graph, byId]);

  const trace = useMemo(() => (focus ? chain(focus, direct) : null), [focus, direct]);

  // Measure the chips, then draw the links over them.
  const wrap = useRef<HTMLDivElement>(null);
  const chips = useRef(new Map<string, HTMLButtonElement>());
  const [boxes, setBoxes] = useState<Map<string, Box>>(new Map());
  const [size, setSize] = useState({ w: 0, h: 0 });
  useLayoutEffect(() => {
    const el = wrap.current;
    if (!el) return;
    const measure = () => {
      const r = el.getBoundingClientRect();
      const m = new Map<string, Box>();
      chips.current.forEach((c, id) => {
        const b = c.getBoundingClientRect();
        m.set(id, { x: b.left - r.left, y: b.top - r.top, w: b.width, h: b.height });
      });
      setBoxes(m);
      setSize({ w: el.scrollWidth, h: el.scrollHeight });
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    document.fonts?.ready.then(measure);
    return () => ro.disconnect();
  }, [byWeek]);

  const q = query.trim().toLowerCase();
  const matches = (n: GraphNode) => !q || n.name.toLowerCase().includes(q) || n.aliases.some((a) => a.toLowerCase().includes(q));
  const found = q ? graph.nodes.filter(matches).length : 0;

  const titles = new Map<number, string[]>();
  for (const l of data.lectures) titles.set(l.week, [...(titles.get(l.week) ?? []), l.title || `Lecture ${l.number}`]);
  const exams = new Map<number, string[]>();
  for (const a of data.assessments) exams.set(a.week, [...(exams.get(a.week) ?? []), a.title]);

  const roleOf = (id: string) =>
    !trace ? "" : id === focus ? "on" : trace.needs.has(id) ? "need" : trace.leads.has(id) ? "lead" : "dim";
  const edgeRole = (e: GraphEdge) => {
    if (!trace || !focus) return "";
    const inUp = (id: string) => id === focus || trace.needs.has(id);
    const inDown = (id: string) => id === focus || trace.leads.has(id);
    if (inUp(e.from) && inUp(e.to)) return "need";
    if (inDown(e.from) && inDown(e.to)) return "lead";
    return "dim";
  };
  const edges = direct
    .map((e) => ({ e, role: edgeRole(e), late: isLate(byId.get(e.from), byId.get(e.to)) }))
    .sort((x, y) => Number(x.role !== "dim" && x.role !== "") - Number(y.role !== "dim" && y.role !== ""));

  const f = focus ? byId.get(focus) : undefined;

  return (
    <div className="tm-map">
      <p className="tm-status meta" aria-live="polite">
        {q ? (
          found ? `${plural(found, "topic")} match “${query.trim()}”.` : `No topic matches “${query.trim()}”.`
        ) : f && trace ? (
          <>
            <b>{f.name}</b>, whole chain: needs {plural(trace.needs.size, "topic")} first, leads to {trace.leads.size}.{" "}
            {selected && !hover && <button className="linkbtn" onClick={() => onSelect(null)}>Clear</button>}
          </>
        ) : (
          "Arrows point from a topic to the topics that build on it. Point at a topic to trace its chain."
        )}
      </p>

      <div className="tm-graph" ref={wrap} data-tracing={trace ? "" : undefined} onMouseLeave={() => setHover(null)}>
        <svg className="tm-edges" width={size.w} height={size.h} aria-hidden>
          <defs>
            {["base", "need", "lead", "late"].map((k) => (
              <marker key={k} id={`tm-arrow-${k}`} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">
                <path d="M0,1 L9,5 L0,9 z" className={`tm-arrowhead ${k}`} />
              </marker>
            ))}
          </defs>
          {edges.map(({ e, role, late }) => {
            const a = boxes.get(e.from);
            const b = boxes.get(e.to);
            if (!a || !b) return null;
            const kind = role === "need" || role === "lead" ? role : late ? "late" : "base";
            return (
              <path key={`${e.from}>${e.to}`} d={edgePath(a, b)} className="tm-edge"
                data-role={role || undefined} data-late={late || undefined}
                markerEnd={role === "dim" ? undefined : `url(#tm-arrow-${kind})`} />
            );
          })}
        </svg>

        <ol className="tm-bands">
          {weeks.map((w) => {
            const list = byWeek.get(w) ?? [];
            const lec = titles.get(w) ?? [];
            return (
              <Fragment key={w}>
                <li className="tm-band" data-empty={list.length === 0 || undefined}>
                  <p className="tm-bandhead">
                    <span className="tm-wk">Week <b>{w}</b></span>
                    <span className="tm-lec">{lec.length ? lec.join(" · ") : "No lecture"}</span>
                    {list.length === 0 && <span className="tm-lec">· no new topics</span>}
                  </p>
                  {list.length > 0 && (
                    <div className="tm-topics">
                      {list.map((n) => {
                        const named = n.first_week === null;
                        const role = roleOf(n.id);
                        return (
                          <button key={n.id} ref={(el) => { if (el) chips.current.set(n.id, el); else chips.current.delete(n.id); }}
                            className="tm-topic" data-role={role || undefined} data-named={named || undefined}
                            data-miss={(q && !matches(n)) || undefined} data-hit={(q && matches(n)) || undefined}
                            aria-pressed={n.id === selected}
                            aria-label={`${n.name}, ${named ? `only mentioned in week ${n.first_mention_week}` : `first taught week ${n.first_week}`}`}
                            onMouseEnter={() => setHover(n.id)}
                            onFocus={() => setHover(n.id)}
                            onBlur={() => setHover(null)}
                            onClick={() => onSelect(n.id === selected ? null : n.id)}>
                            {n.name}
                            {lateNeeds.has(n.id) && <span className="tm-flag">needs a later topic</span>}
                          </button>
                        );
                      })}
                    </div>
                  )}
                </li>
                {exams.has(w) && (
                  <li className="tm-exam">
                    <span>
                      <b>{exams.get(w)!.join(", ")}</b> after Week {w}. Topics below were not yet taught.
                    </span>
                  </li>
                )}
              </Fragment>
            );
          })}
        </ol>
      </div>

      <div className="tm-legend meta">
        <span><i className="tm-key" /> taught</span>
        <span><i className="tm-key named" /> only mentioned</span>
        <span><i className="tm-key ln" /> builds on</span>
        <span><i className="tm-key ln on" /> traced chain</span>
        <span><i className="tm-key exam" /> exam</span>
      </div>
    </div>
  );
}

function NodeDetail({
  course,
  data,
  id,
  onSelect,
}: {
  course: Course;
  data: GraphPayload;
  id: string;
  onSelect: (id: string | null) => void;
}) {
  const graph = data.graph!;
  const open = usePassage();
  const node = graph.nodes.find((n) => n.id === id);
  if (!node) return null;
  const byId = new Map(graph.nodes.map((n) => [n.id, n]));
  const needs: Linked[] = graph.edges
    .filter((e) => e.to === id && byId.has(e.from))
    .map((e) => ({ e, n: byId.get(e.from)!, late: isLate(byId.get(e.from), node) }));
  const feeds: Linked[] = graph.edges
    .filter((e) => e.from === id && byId.has(e.to))
    .map((e) => ({ e, n: byId.get(e.to)!, late: isLate(node, byId.get(e.to)) }));
  const basis = { stated: "the lectures say so", implied: "the lectures use it", domain: "subject knowledge" } as const;

  return (
    <div className="tm-detail">
      <div className="row gap-8" style={{ justifyContent: "space-between", alignItems: "flex-start" }}>
        <p className="tm-eyebrow">
          {node.first_week === null
            ? `Mentioned in Week ${node.first_mention_week}`
            : `Week ${node.first_week} · ${node.depth === "developed" ? "taught in depth" : "taught briefly"}`}
        </p>
        <button className="btn ghost icon sm" onClick={() => onSelect(null)} aria-label="Close topic">
          <X size={16} />
        </button>
      </div>
      <h2>{node.name}</h2>
      {node.first_week === null && <p className="meta mt-8">No slide or page explains it.</p>}
      {node.summary && <p className="tm-summary">{node.summary}</p>}
      {node.aliases.length > 0 && <p className="meta mt-12">Also called {node.aliases.join(", ")}</p>}

      <h3 className="tm-h">Where it is taught</h3>
      <div className="refs">
        {node.refs.length === 0 && <span className="meta">No slide on record.</span>}
        {node.refs.map((r) => (
          <button key={r} className="ref" onClick={() => open({ courseId: course.id, ref: r })}>
            <span className="mono">{r}</span>
          </button>
        ))}
      </div>

      {[
        { title: "Needs first", list: needs, lateWord: "taught later" },
        { title: "Needed for", list: feeds, lateWord: "taught earlier" },
      ].map(({ title, list, lateWord }) => (
        <div key={title}>
          <h3 className="tm-h">
            {title} <span className="tm-count">{list.length}</span>
          </h3>
          {list.length === 0 ? (
            <p className="meta">Nothing linked.</p>
          ) : (
            <ul className="tm-links">
              {list.map(({ e, n, late }) => (
                <li key={n.id}>
                  <button className="tm-link" onClick={() => onSelect(n.id)}>
                    <span className="tm-linkname">{n.name}</span>
                    <span className="meta">
                      <Dots items={[n.first_week === null ? "mentioned only" : `Week ${n.first_week}`, basis[e.basis]]} />
                    </span>
                  </button>
                  {late && <span className="tm-flag">{lateWord}</span>}
                </li>
              ))}
            </ul>
          )}
        </div>
      ))}
    </div>
  );
}

export function GraphTab({ course, health }: { course: Course; health?: Health }) {
  const key = `/api/courses/${course.id}/graph`;
  const { data, error } = useSWR<GraphPayload>(key, fetcher);
  const { mutate } = useSWRConfig();
  const toast = useToast();
  const [starting, setStarting] = useState(false);
  const [runId, setRunId] = useState<number | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const side = useRef<HTMLElement>(null);

  // One column on narrow screens: bring the detail into view when a topic is picked.
  useEffect(() => {
    const el = side.current;
    if (!selected || !el || window.matchMedia("(min-width: 1000px)").matches) return;
    el.scrollIntoView({ behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
  }, [selected]);

  if (error && !data) return <Note kind="flag">{errorText(error)}</Note>;
  if (!data) return <Spinner />;

  const active = isActive(data.active_run);
  const shownRun = active ? data.active_run!.id : runId;
  const noKey = health ? !health.llm.configured : false;
  const noLectures = course.counts.files_ready === 0;
  const graph = data.graph;
  const blocked = noKey ? "Add a Gemini API key first (see the indicator at the top right)." : noLectures ? "Upload at least one lecture first." : "";

  async function build() {
    setStarting(true);
    try {
      const run = await api<{ id: number }>(`${key}/build`, { method: "POST" });
      setRunId(run.id);
      setSelected(null);
      mutate(key);
      mutate(`/api/courses/${course.id}`);
    } catch (e) {
      toast.fail(e);
    } finally {
      setStarting(false);
    }
  }

  const header = (
    <div className="toolbar" style={{ marginBottom: 20 }}>
      <div>
        <p className="meta">
          {graph
            ? `${plural(graph.stats.concepts, "topic")} and ${plural(graph.stats.edges, "link between topics", "links between topics")} from ${plural(graph.stats.lectures, "lecture file")}. Built ${when(data.built_at)}.`
            : "Lectrace reads every lecture and lists each topic with the week it was first taught."}
        </p>
      </div>
      <div className="stack gap-8" style={{ alignItems: "flex-end" }}>
        <button className="btn" onClick={build} disabled={starting || active || !!blocked}>
          {starting || active ? <Spinner /> : graph ? <RotateCw size={16} /> : <Network size={16} />}
          {active ? "Building" : graph ? "Rebuild topic map" : "Build topic map"}
        </button>
        {blocked && <span className="meta">{blocked}</span>}
      </div>
    </div>
  );

  return (
    <>
      {header}
      {data.status === "stale" && graph && !active && (
        <div style={{ marginBottom: 16 }}>
          <Note kind="flag">
            <b>This topic map is out of date.</b> Your lectures or notes changed since it was built. It is rebuilt
            automatically before the next audit, or you can rebuild it now.
          </Note>
        </div>
      )}
      {data.status === "error" && !active && (
        <div style={{ marginBottom: 16 }}>
          <Note kind="flag">
            <b>The last build failed.</b> {data.error}
          </Note>
        </div>
      )}
      {shownRun !== null && (
        <div style={{ marginBottom: 24 }}>
          <RunLedger runId={shownRun} title="Mapping topics" compact
            onSettled={() => { mutate(key); mutate(`/api/courses/${course.id}`); }} />
        </div>
      )}

      {!graph ? (
        !active && shownRun === null ? (
          <div className="empty">
            <div className="empty-in">
              <h2>No topic map yet</h2>
              <p>
                Building it takes one AI request per lecture, plus one to link the topics. You do not have to do it
                by hand: the first audit of any paper builds it for you.
              </p>
            </div>
          </div>
        ) : null
      ) : graph.nodes.length === 0 ? (
        <Note>No topics were found in your uploaded lectures. Check that the files contain text, not only images.</Note>
      ) : (
        <>
          <div className="tm">
            <div style={{ minWidth: 0 }}>
              <div className="tm-search">
                <Search size={16} aria-hidden />
                <input className="input" value={query} onChange={(e) => setQuery(e.target.value)}
                  placeholder="Find a topic" aria-label="Find a topic" />
              </div>
              <TopicMap data={data} selected={selected} onSelect={setSelected} query={query} />
            </div>
            <aside className="tm-side" data-empty={!selected || undefined} ref={side}>
              {selected ? (
                <NodeDetail course={course} data={data} id={selected} onSelect={setSelected} />
              ) : (
                <div>
                  <h3>Select a topic</h3>
                  <p className="meta mt-8">
                    See the slides that teach it, what it builds on, and what builds on it. A topic below an exam line
                    had not been taught when that exam was held.
                  </p>
                </div>
              )}
            </aside>
          </div>

          {(graph.insights.late_prerequisites.length > 0 || graph.insights.mentioned_only.length > 0) && (
            <section className="section">
              <div className="section-head">
                <h2>Worth a look</h2>
                <p>Patterns in the teaching order, not errors.</p>
              </div>
              <ul className="rows">
                {graph.insights.late_prerequisites.map((l, i) => (
                  <li key={i} style={{ padding: "12px 0" }}>
                    <b>{l.concept}</b> (Week {l.concept_week}) builds on <b>{l.prerequisite}</b>, which is first taught
                    in Week {l.prerequisite_week}.
                    <span className="meta"> A question on {l.concept} set before Week {l.prerequisite_week + 1} may assume something not yet covered.</span>
                  </li>
                ))}
                {graph.insights.mentioned_only.length > 0 && (
                  <li style={{ padding: "12px 0" }}>
                    <b>Named but never explained:</b> {graph.insights.mentioned_only.join(", ")}.
                    <span className="meta"> If these were explained in class, record them under “Taught something without slides?” in Lectures.</span>
                  </li>
                )}
              </ul>
            </section>
          )}
        </>
      )}
    </>
  );
}
