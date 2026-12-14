"use client";

import { Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, isActive, type Run, type RunEvent } from "@/lib/api";
import { Spinner, plural, useToast } from "./ui";

const AGENT_NAME: Record<string, string> = {
  concept: "topic mapper",
  coverage: "coverage",
  answer: "test answerer",
  verifier: "fact checker",
  bloom: "level checker",
  fix: "rewriter",
  pipeline: "lectrace",
  parser: "reader",
};

export interface RunFeed {
  run: Run | null;
  events: RunEvent[];
  lost: boolean;
  /** True once the run has stopped and every event has been fetched. */
  settled: boolean;
}

/** Polls a run's events while it is active. Pass null to stay idle (when a parent supplies the feed). */
export function useRunFeed(runId: number | null): RunFeed {
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [run, setRun] = useState<Run | null>(null);
  const [lost, setLost] = useState(false);
  const [settled, setSettled] = useState(false);
  const last = useRef(0);

  useEffect(() => {
    if (runId === null) return;
    let alive = true;
    let timer: number | undefined;
    last.current = 0;
    setEvents([]);
    setRun(null);
    setSettled(false);

    async function tick() {
      try {
        const res = await api<{ run: Run; events: RunEvent[] }>(`/api/runs/${runId}/events?after=${last.current}`);
        if (!alive) return;
        setLost(false);
        setRun(res.run);
        if (res.events.length) {
          last.current = res.events[res.events.length - 1].id;
          setEvents((prev) => [...prev, ...res.events].slice(-600));
        }
        if (!isActive(res.run) && res.events.length < 300) {
          setSettled(true);
          return;
        }
      } catch {
        if (!alive) return;
        setLost(true);
      }
      timer = window.setTimeout(tick, 1200);
    }
    tick();
    return () => {
      alive = false;
      if (timer) window.clearTimeout(timer);
    };
  }, [runId]);

  return { run, events, lost, settled };
}

/** Live record of what the agents are doing. Polls while the run is active, unless a parent passes `feed`. */
export function RunLedger({
  runId,
  title,
  labels,
  onSettled,
  compact,
  feed,
}: {
  runId: number;
  title: string;
  labels?: Record<number, string>;
  onSettled?: (run: Run) => void;
  compact?: boolean;
  feed?: RunFeed;
}) {
  const own = useRunFeed(feed ? null : runId);
  const { run, events, lost, settled } = feed ?? own;
  const [cancelling, setCancelling] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const toast = useToast();
  const onSettledRef = useRef(onSettled);
  onSettledRef.current = onSettled;
  const told = useRef<number | null>(null);

  useEffect(() => {
    if (settled && run && told.current !== run.id) {
      told.current = run.id;
      onSettledRef.current?.(run);
    }
  }, [settled, run]);

  useEffect(() => {
    const el = box.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [events]);

  const active = isActive(run);
  const graphRun = run?.kind === "graph";
  const lecTotal = run?.stats.lectures_total ?? 0;
  const lecDone = run?.stats.lectures_done ?? 0;
  const total = graphRun ? lecTotal : (run?.stats.questions_total ?? 0);
  const done = graphRun ? lecDone : (run?.stats.questions_done ?? 0);
  const pct = total ? Math.round((done / total) * 100) : 0;
  // Graph builds finish with one linking call after every lecture is read.
  const linking = graphRun && lecTotal > 0 && lecDone >= lecTotal;
  const busy = active && (!total || linking);

  async function cancel() {
    setCancelling(true);
    try {
      await api(`/api/runs/${runId}/cancel`, { method: "POST" });
    } catch (e) {
      toast.fail(e);
      setCancelling(false);
    }
  }

  const status =
    run?.status === "completed"
      ? "Finished"
      : run?.status === "failed"
        ? "Stopped with an error"
        : run?.status === "cancelled"
          ? "Cancelled"
          : run?.status === "interrupted"
            ? "Interrupted"
            : cancelling
              ? "Cancelling"
              : run?.status === "queued"
                ? "Waiting to start"
                : "Working";

  return (
    <section className="ledger inv" aria-label={title}>
      <div className="ledger-head">
        <div>
          <h2>{title}</h2>
          <div className="row gap-8 mt-8" style={{ color: "var(--inv-muted)", fontSize: 14 }}>
            {active && <Spinner size={14} />}
            <span aria-live="polite">
              {status}
              {total > 0 && !graphRun ? `, ${done} of ${plural(total, "question")} done` : ""}
              {graphRun && total > 0 && active ? (linking ? ", linking topics across lectures" : `, ${done} of ${total} lecture files read`) : ""}
              {lost ? ". Connection lost, retrying" : ""}
            </span>
          </div>
        </div>
        {active && (
          <button className="btn quiet sm" onClick={cancel} disabled={cancelling}>
            <Square size={12} fill="currentColor" />
            Cancel
          </button>
        )}
      </div>
      <div className={`progress ${busy ? "busy" : ""}`} aria-hidden>
        <i style={{ width: busy ? "100%" : `${active ? pct : 100}%` }} />
      </div>
      {run?.error && (
        <p style={{ marginBottom: 12, fontWeight: 600 }} role="alert">
          {run.error}
        </p>
      )}
      <div
        className="events"
        ref={box}
        style={compact ? { maxHeight: 200 } : undefined}
        onScroll={(e) => {
          const el = e.currentTarget;
          stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
        }}
        tabIndex={0}
        aria-label="What the AI helpers are doing"
      >
        {events.length === 0 && <div style={{ color: "var(--inv-muted)" }}>Starting the check.</div>}
        {events.map((e) => (
          <div key={e.id} className={`event ${e.kind}`}>
            <span className="who">{AGENT_NAME[e.agent] ?? e.agent}</span>
            <span className="msg">
              {e.question_id && labels?.[e.question_id] && !e.message.startsWith(labels[e.question_id]) ? (
                <b>{labels[e.question_id]} </b>
              ) : null}
              {e.message}
            </span>
          </div>
        ))}
      </div>
      {run && !active && (run.stats.llm_calls !== undefined || run.stats.cache_hits !== undefined) && (
        <div className="ledger-stats">
          <span>{plural(run.stats.llm_calls ?? 0, "model call")}</span>
          {!!run.stats.cache_hits && <span>{run.stats.cache_hits} answered from cache</span>}
          {!!run.stats.spilled_calls && <span>{run.stats.spilled_calls} sent to the backup model</span>}
          <span>{plural(run.stats.tool_calls ?? 0, "lecture lookup")}</span>
          <span>{((run.stats.input_tokens ?? 0) + (run.stats.output_tokens ?? 0)).toLocaleString()} tokens</span>
          {run.stats.seconds !== undefined && <span>{run.stats.seconds}s</span>}
          <span className="mono">{run.model}</span>
        </div>
      )}
    </section>
  );
}
