"use client";

import { Check, LoaderCircle, Minus, TriangleAlert, X } from "lucide-react";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import useSWR from "swr";
import { ApiError, fetcher, type Citation, type LectureMedia, type Passage } from "@/lib/api";
import { PlayPart, RecordingPlayer, type PlayerHandle } from "@/components/RecordingPlayer";

// ---------------------------------------------------------------- small pieces

export function Spinner({ size = 16 }: { size?: number }) {
  return <LoaderCircle size={size} className="spin" aria-hidden />;
}

export type GlyphStatus = "pass" | "warn" | "fail" | "skipped" | "none" | "error" | "flag";

const GLYPH_WORD: Record<string, string> = {
  pass: "Passed",
  warn: "Note",
  flag: "Note",
  fail: "Needs attention",
  skipped: "Not checked",
  none: "Not checked",
  error: "Could not be checked",
};

/** Status by shape, not colour: filled disc, open ring, dashed box, hatching. */
export function Glyph({ status }: { status: GlyphStatus }) {
  const s = status === "flag" ? "warn" : status;
  return (
    <span className={`glyph ${s}`} role="img" aria-label={GLYPH_WORD[status]}>
      {s === "pass" && <Check size={12} strokeWidth={3} aria-hidden />}
      {s === "warn" && <Minus size={10} strokeWidth={3} aria-hidden />}
      {(s === "fail" || s === "error") && <TriangleAlert size={11} strokeWidth={2.25} aria-hidden />}
    </span>
  );
}

export function Field({
  label,
  hint,
  error,
  children,
  htmlFor,
}: {
  label: string;
  hint?: ReactNode;
  error?: string;
  children: ReactNode;
  htmlFor?: string;
}) {
  return (
    <div className="field">
      <label htmlFor={htmlFor}>{label}</label>
      {children}
      {error ? (
        <span className="err" role="alert">
          <TriangleAlert size={14} style={{ marginTop: 2, flex: "none" }} aria-hidden />
          {error}
        </span>
      ) : hint ? (
        <span className="hint">{hint}</span>
      ) : null}
    </div>
  );
}

/** Short facts in a row, separated by evenly spaced dots. Falsy items are skipped. */
export function Dots({ items, className }: { items: ReactNode[]; className?: string }) {
  const shown = items.filter((x) => x !== null && x !== undefined && x !== false && x !== "");
  return (
    <span className={`dots ${className ?? ""}`}>
      {shown.map((x, i) => (
        <span key={i}>{x}</span>
      ))}
    </span>
  );
}

export function Note({ kind = "plain", children }: { kind?: "plain" | "flag" | "inv"; children: ReactNode }) {
  return (
    <div className={`note ${kind === "plain" ? "" : kind}`} role={kind === "flag" ? "alert" : undefined}>
      {kind === "flag" && <TriangleAlert size={16} aria-hidden />}
      <div>{children}</div>
    </div>
  );
}

export function errorText(e: unknown): string {
  if (e instanceof ApiError) return e.message;
  if (e instanceof Error) return e.message;
  return "Something went wrong.";
}

// ---------------------------------------------------------------- toasts

type Toast = { id: number; text: string; err: boolean };
const ToastCtx = createContext<{ say: (text: string) => void; fail: (e: unknown) => void } | null>(null);

export function useToast() {
  const ctx = useContext(ToastCtx);
  if (!ctx) throw new Error("useToast outside provider");
  return ctx;
}

function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const seq = useRef(0);
  const drop = useCallback((id: number) => setItems((xs) => xs.filter((x) => x.id !== id)), []);
  const push = useCallback(
    (text: string, err: boolean) => {
      const id = ++seq.current;
      setItems((xs) => [...xs.slice(-2), { id, text, err }]);
      window.setTimeout(() => drop(id), err ? 9000 : 4200);
    },
    [drop],
  );
  const value = useMemo(
    () => ({ say: (t: string) => push(t, false), fail: (e: unknown) => push(errorText(e), true) }),
    [push],
  );
  return (
    <ToastCtx.Provider value={value}>
      {children}
      <div className="toasts" aria-live="polite">
        {items.map((t) => (
          <div key={t.id} className={`toast ${t.err ? "err" : ""}`} role={t.err ? "alert" : "status"}>
            {t.err && <TriangleAlert size={16} style={{ marginTop: 2, flex: "none" }} aria-hidden />}
            <span>{t.text}</span>
            <button onClick={() => drop(t.id)} aria-label="Dismiss">
              <X size={15} />
            </button>
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

// ---------------------------------------------------------------- overlays

function useOverlay(onClose: () => void) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    const el = ref.current;
    const first = el?.querySelector<HTMLElement>("[data-autofocus], input, textarea, select, button");
    first?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        onClose();
      }
      if (e.key === "Tab" && el) {
        const nodes = Array.from(
          el.querySelectorAll<HTMLElement>("a[href], button:not(:disabled), input, textarea, select, [tabindex]"),
        ).filter((n) => n.offsetParent !== null);
        if (!nodes.length) return;
        const [a, z] = [nodes[0], nodes[nodes.length - 1]];
        if (e.shiftKey && document.activeElement === a) {
          e.preventDefault();
          z.focus();
        } else if (!e.shiftKey && document.activeElement === z) {
          e.preventDefault();
          a.focus();
        }
      }
    };
    document.addEventListener("keydown", onKey, true);
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKey, true);
      document.body.style.overflow = overflow;
      before?.focus?.();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return ref;
}

export function Dialog({
  title,
  onClose,
  children,
  actions,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
  actions?: ReactNode;
}) {
  const ref = useOverlay(onClose);
  const id = useId();
  return (
    <>
      <div className="scrim" onClick={onClose} />
      <div className="dialog" role="dialog" aria-modal="true" aria-labelledby={id} ref={ref}>
        <h2 id={id}>{title}</h2>
        {children}
        {actions && <div className="dialog-actions">{actions}</div>}
      </div>
    </>
  );
}

export function Drawer({
  title,
  sub,
  onClose,
  children,
}: {
  title: ReactNode;
  sub?: ReactNode;
  onClose: () => void;
  children: ReactNode;
}) {
  const ref = useOverlay(onClose);
  const id = useId();
  return (
    <>
      <div className="scrim" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-modal="true" aria-labelledby={id} ref={ref}>
        <div className="drawer-head">
          <div style={{ minWidth: 0 }}>
            <h2 id={id}>{title}</h2>
            {sub && <div className="meta mt-8">{sub}</div>}
          </div>
          <button className="btn ghost icon" onClick={onClose} aria-label="Close" data-autofocus>
            <X size={18} />
          </button>
        </div>
        <div className="drawer-body">{children}</div>
      </aside>
    </>
  );
}

export function Confirm({
  title,
  body,
  confirmLabel,
  onConfirm,
  onClose,
}: {
  title: string;
  body: ReactNode;
  confirmLabel: string;
  onConfirm: () => Promise<void> | void;
  onClose: () => void;
}) {
  const [busy, setBusy] = useState(false);
  return (
    <Dialog
      title={title}
      onClose={onClose}
      actions={
        <>
          <button className="btn quiet" onClick={onClose} disabled={busy}>
            Cancel
          </button>
          <button
            className="btn"
            disabled={busy}
            onClick={async () => {
              setBusy(true);
              try {
                await onConfirm();
                onClose();
              } finally {
                setBusy(false);
              }
            }}
          >
            {busy && <Spinner />}
            {confirmLabel}
          </button>
        </>
      }
    >
      <div className="muted">{body}</div>
    </Dialog>
  );
}

// ---------------------------------------------------------------- passage viewer

type PassageTarget = { courseId: number; ref: string; quote?: string };
const PassageCtx = createContext<((t: PassageTarget) => void) | null>(null);

export function usePassage() {
  const ctx = useContext(PassageCtx);
  if (!ctx) throw new Error("usePassage outside provider");
  return ctx;
}

/** Mark the quoted words inside the passage, tolerant of spacing, case and "…" joins. */
export function highlight(text: string, quote?: string): ReactNode {
  if (!quote?.trim()) return text;
  const pieces = quote
    .split(/\s*(?:\.{3,}|…|\[…\]|\[\.\.\.\])\s*/)
    .map((p) => p.replace(/^[\s"'“”‘’]+|[\s"'“”‘’]+$/g, ""))
    .filter((p) => p.length >= 3);
  if (!pieces.length) return text;
  const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const pattern = pieces
    .map((p) => p.split(/\s+/).map(esc).join("[\\s\\-•*·]+"))
    .sort((a, b) => b.length - a.length)
    .join("|");
  let re: RegExp;
  try {
    re = new RegExp(`(${pattern})`, "gi");
  } catch {
    return text;
  }
  const parts = text.split(re);
  if (parts.length === 1) return text;
  return parts.map((part, i) => (i % 2 === 1 ? <mark key={i}>{part}</mark> : part));
}

/** The moment of a lecture recording a passage was transcribed from, ready to play. */
function CitedMoment({ media, start, end }: { media: LectureMedia; start: number; end?: number | null }) {
  const player = useRef<PlayerHandle>(null);
  return (
    <div className="stack gap-8" style={{ marginBottom: 20 }}>
      <RecordingPlayer ref={player} media={media} start={start} />
      <div className="row gap-8">
        <PlayPart start={start} end={end} label="Play the cited part" onPlay={() => player.current?.playFrom(start, end)} />
        <span className="meta">The part of the recording this passage comes from</span>
      </div>
    </div>
  );
}

function PassageDrawer({ target, onClose }: { target: PassageTarget; onClose: () => void }) {
  const { data, error } = useSWR<Passage>(
    `/api/courses/${target.courseId}/passages/${encodeURIComponent(target.ref)}`,
    fetcher,
    { shouldRetryOnError: false },
  );
  const marked = data ? highlight(data.text, target.quote) : null;
  const found = Array.isArray(marked);
  return (
    <Drawer
      onClose={onClose}
      title={data ? data.label : "Lecture extract"}
      sub={
        data ? (
          <Dots items={[`Week ${data.week}`, data.lecture_title, data.filename, <span key="r" className="mono">{data.ref}</span>]} />
        ) : (
          <span className="mono">{target.ref}</span>
        )
      }
    >
      {error ? (
        <Note kind="flag">{errorText(error)}</Note>
      ) : !data ? (
        <div className="stack gap-12">
          <div className="skel" style={{ width: "70%" }} />
          <div className="skel" />
          <div className="skel" style={{ width: "85%" }} />
        </div>
      ) : (
        <>
          {data.source === "attested" && (
            <div style={{ marginBottom: 16 }}>
              <Note>
                This is a teacher attestation, not lecture material. It records that the topic was covered in class
                without slides.
              </Note>
            </div>
          )}
          {data.media && data.start_s != null && <CitedMoment media={data.media} start={data.start_s} end={data.end_s} />}
          <div className="passage-text">{marked}</div>
          {target.quote && !found && data.source !== "attested" && (
            <p className="meta mt-16">
              The quoted words could not be located exactly in this passage, so nothing is highlighted.
            </p>
          )}
        </>
      )}
    </Drawer>
  );
}

/** A clickable passage reference. Opens the passage with the quote highlighted. */
export function RefChip({ courseId, c }: { courseId: number; c: Citation }) {
  const open = usePassage();
  if (c.status === "unknown_ref" || c.status === "quote_mismatch") {
    return (
      <span
        className="ref bad"
        title={c.status === "unknown_ref" ? "This reference does not exist, so it was removed." : "The quoted words are not on this slide or page, so it was removed."}
      >
        {c.label || c.ref}
      </span>
    );
  }
  const rejected = c.support === "not_supported";
  return (
    <button
      type="button"
      className={`ref ${c.status === "out_of_window" ? "late" : ""} ${rejected ? "bad" : ""}`}
      onClick={() => open({ courseId, ref: c.ref, quote: c.quote })}
      title={
        rejected
          ? `The fact check rejected this reference. ${c.reason}`
          : c.status === "out_of_window"
            ? "Taught after the exam"
            : c.quote
      }
    >
      {c.source === "attested" ? "Teacher attestation" : c.label} <span className="mono">W{c.week}</span>
    </button>
  );
}

// ---------------------------------------------------------------- providers

export function Providers({ children }: { children: ReactNode }) {
  const [target, setTarget] = useState<PassageTarget | null>(null);
  return (
    <ToastProvider>
      <PassageCtx.Provider value={setTarget}>
        {children}
        {target && <PassageDrawer target={target} onClose={() => setTarget(null)} />}
      </PassageCtx.Provider>
    </ToastProvider>
  );
}

// ---------------------------------------------------------------- formatting

export function plural(n: number, one: string, many?: string) {
  return `${n} ${n === 1 ? one : (many ?? one + "s")}`;
}

export function when(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

export function marks(n: number | null | undefined): string {
  if (n === null || n === undefined) return "";
  return `${Number.isInteger(n) ? n : n.toFixed(1)} ${n === 1 ? "mark" : "marks"}`;
}
