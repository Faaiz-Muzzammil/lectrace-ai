"use client";

import { ArrowRight, Plus, RotateCw, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { ApiError, BLOOM_LEVELS, api, type Paper } from "@/lib/api";
import { Confirm, Drawer, Note, Spinner, plural, useToast } from "@/components/ui";

type Row = {
  key: number;
  label: string;
  context: string;
  text: string;
  marks: string;
  declared_clo: string;
  declared_bloom: string;
  match: number | null;
  showContext: boolean;
};

const toRows = (p: Paper): Row[] =>
  p.questions.map((q, i) => ({
    key: i,
    label: q.label,
    context: q.context,
    text: q.text,
    marks: q.marks === null ? "" : String(q.marks),
    declared_clo: q.declared_clo,
    declared_bloom: q.declared_bloom,
    match: q.source_match,
    showContext: !!q.context,
  }));

/** What the audit reads from a row, so an edit can be told apart from a re-render. */
const signature = (rows: Row[]) =>
  JSON.stringify(rows.map((r) => [r.label.trim(), r.showContext ? r.context.trim() : "", r.text.trim(), r.marks, r.declared_clo, r.declared_bloom]));

export function QuestionsEditor({
  paper,
  onSaved,
  onReparsed,
  onNext,
  onDirty,
}: {
  paper: Paper;
  onSaved: (p: Paper) => void;
  /** Splitting again unconfirms the questions on the server; the page has to know. */
  onReparsed: (p: Paper) => void;
  /** Go on to the next step without saving: only offered while nothing has been edited. */
  onNext: () => void;
  onDirty?: (dirty: boolean) => void;
}) {
  const [rows, setRows] = useState<Row[]>(() => toRows(paper));
  const [saved, setSaved] = useState(() => signature(toRows(paper)));
  const [seq, setSeq] = useState(paper.questions.length);
  const [busy, setBusy] = useState(false);
  const [reparsing, setReparsing] = useState(false);
  const [askReparse, setAskReparse] = useState(false);
  const [showRaw, setShowRaw] = useState(false);
  const [problems, setProblems] = useState<Record<number, string>>({});
  const [serverError, setServerError] = useState("");
  const toast = useToast();
  const clos = paper.course.clos;

  const total = useMemo(() => rows.reduce((s, r) => s + (Number(r.marks) || 0), 0), [rows]);
  const audited = paper.questions.some((q) => q.audits.length > 0);
  const dirty = useMemo(() => signature(rows) !== saved, [rows, saved]);
  // Nothing to confirm: the questions were confirmed before and nothing has changed since.
  const settled = paper.questions_confirmed && !dirty;

  useEffect(() => onDirty?.(dirty), [dirty, onDirty]);
  useEffect(() => () => onDirty?.(false), [onDirty]);
  // Closing or reloading the tab with typed corrections asks first.
  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  function patch(key: number, p: Partial<Row>) {
    setRows((rs) => rs.map((r) => (r.key === key ? { ...r, ...p } : r)));
  }

  function validate(): Record<number, string> {
    const out: Record<number, string> = {};
    const seen = new Map<string, number>();
    for (const r of rows) {
      const label = r.label.trim().toLowerCase();
      if (!label) out[r.key] = "Give the question a label, such as Q3 or Q2(b).";
      else if (seen.has(label)) out[r.key] = `The label ${r.label.trim()} is used twice.`;
      else if (r.text.trim().length < 5) out[r.key] = "The question text is missing.";
      else if (r.marks && !(Number(r.marks) > 0 && Number(r.marks) <= 500)) out[r.key] = "Marks must be a number above zero.";
      seen.set(label, r.key);
    }
    return out;
  }

  async function save() {
    const p = validate();
    setProblems(p);
    setServerError("");
    if (Object.keys(p).length) {
      toast.fail(new Error("Some questions need attention before they can be saved."));
      return;
    }
    setBusy(true);
    try {
      const saved = await api<Paper>(`/api/papers/${paper.id}/questions`, {
        method: "PUT",
        json: {
          questions: rows.map((r) => ({
            label: r.label,
            context: r.showContext ? r.context : "",
            text: r.text,
            marks: r.marks ? Number(r.marks) : null,
            declared_clo: r.declared_clo,
            declared_bloom: r.declared_bloom,
          })),
        },
      });
      setSaved(signature(toRows(saved)));
      onSaved(saved);
    } catch (e) {
      if (e instanceof ApiError) setServerError(e.message);
      else toast.fail(e);
    } finally {
      setBusy(false);
    }
  }

  async function reparse() {
    setReparsing(true);
    try {
      const fresh = await api<Paper>(`/api/papers/${paper.id}/parse`, { method: "POST" });
      setRows(toRows(fresh));
      setSaved(signature(toRows(fresh)));
      setSeq(fresh.questions.length);
      setProblems({});
      toast.say(`Found ${plural(fresh.questions.length, "question")}.`);
      onReparsed(fresh);
    } catch (e) {
      toast.fail(e);
    } finally {
      setReparsing(false);
    }
  }

  const how =
    paper.parsed_by === "llm" ? "The model split the paper into questions and each one was matched back to your file."
    : paper.parsed_by === "rules" ? "The paper was split on its question numbering."
    : "";

  return (
    <div>
      <div className="page-head" style={{ alignItems: "center", marginBottom: 16 }}>
        <div>
          <h2>Confirm the questions</h2>
          <p className="meta mt-8" style={{ maxWidth: "70ch" }}>
            {how} The audit runs on exactly this wording, so correct anything that was split or copied wrongly.
            {audited && " Changed questions are checked again; unchanged ones keep their results."}
          </p>
        </div>
        <div className="row gap-8">
          {paper.raw_text && (
            <button className="btn quiet sm" onClick={() => setShowRaw(true)}>
              View original text
            </button>
          )}
          {paper.raw_text && (
            <button className="btn quiet sm" onClick={() => setAskReparse(true)} disabled={reparsing}>
              {reparsing ? <Spinner size={14} /> : <RotateCw size={14} />}
              Split again
            </button>
          )}
        </div>
      </div>

      {paper.parse_warnings.length > 0 && (
        <div className="stack gap-8" style={{ marginBottom: 16 }}>
          {paper.parse_warnings.map((w, i) => (
            <Note key={i} kind="flag">
              {w}
            </Note>
          ))}
        </div>
      )}

      <div style={{ borderTop: "1px solid var(--ink)" }}>
        {rows.length === 0 && (
          <p className="meta" style={{ padding: "20px 0" }}>
            No questions yet. Add them one at a time below.
          </p>
        )}
        {rows.map((r, i) => (
          <div className="qrow" key={r.key}>
            <div className="qrow-label">
              <label htmlFor={`ql-${r.key}`} className="sr-only">Question label</label>
              <input id={`ql-${r.key}`} className="input sm" value={r.label} maxLength={32} placeholder="Q?"
                onChange={(e) => patch(r.key, { label: e.target.value })} aria-invalid={!!problems[r.key] && !r.label.trim()} />
            </div>
            <div className="qrow-body">
              {r.showContext && (
                <div className="field">
                  <label htmlFor={`qc-${r.key}`} className="qrow-cap">Shared introduction</label>
                  <textarea id={`qc-${r.key}`} className="textarea qrow-context" rows={2} value={r.context} maxLength={4000}
                    onChange={(e) => patch(r.key, { context: e.target.value })} />
                </div>
              )}
              <label htmlFor={`qt-${r.key}`} className="sr-only">
                Question {r.label || i + 1} text
              </label>
              <textarea id={`qt-${r.key}`} className="textarea qrow-text" rows={Math.min(8, Math.max(2, Math.ceil(r.text.length / 90)))} value={r.text}
                maxLength={6000} placeholder="Question wording" onChange={(e) => patch(r.key, { text: e.target.value })}
                aria-invalid={!!problems[r.key] && r.text.trim().length < 5} />
              <div className="qrow-meta">
                <div className="qrow-f">
                  <label htmlFor={`qm-${r.key}`}>Marks</label>
                  <input id={`qm-${r.key}`} className="input sm" style={{ width: 64 }} inputMode="decimal" value={r.marks} placeholder="–"
                    onChange={(e) => patch(r.key, { marks: e.target.value.replace(/[^\d.]/g, "") })} />
                </div>
                <div className="qrow-f">
                  <label htmlFor={`qo-${r.key}`}>CLO</label>
                  {clos.length ? (
                    <select id={`qo-${r.key}`} className="select sm" style={{ width: 132 }} value={r.declared_clo}
                      onChange={(e) => patch(r.key, { declared_clo: e.target.value })}>
                      <option value="">None printed</option>
                      {clos.map((c) => (
                        <option key={c.code} value={c.code}>{c.code}</option>
                      ))}
                      {r.declared_clo && !clos.some((c) => c.code === r.declared_clo) && <option value={r.declared_clo}>{r.declared_clo} (not defined)</option>}
                    </select>
                  ) : (
                    <input id={`qo-${r.key}`} className="input sm" style={{ width: 110 }} value={r.declared_clo} maxLength={24} placeholder="None printed"
                      onChange={(e) => patch(r.key, { declared_clo: e.target.value })} />
                  )}
                </div>
                <div className="qrow-f">
                  <label htmlFor={`qb-${r.key}`}>Bloom</label>
                  <select id={`qb-${r.key}`} className="select sm" style={{ width: 160 }} value={r.declared_bloom}
                    onChange={(e) => patch(r.key, { declared_bloom: e.target.value })}>
                    <option value="">None printed</option>
                    {BLOOM_LEVELS.map((b, n) => (
                      <option key={b} value={b}>C{n + 1} {b}</option>
                    ))}
                  </select>
                </div>
                {!r.showContext && (
                  <button className="linkbtn qrow-add" onClick={() => patch(r.key, { showContext: true })}>
                    <Plus size={13} /> Shared introduction
                  </button>
                )}
              </div>
              {problems[r.key] && <Note kind="flag">{problems[r.key]}</Note>}
              {!problems[r.key] && r.match !== null && r.match < 85 && (
                <Note kind="flag">
                  This wording does not closely match your file ({Math.round(r.match)}% match). Compare it with the original text.
                </Note>
              )}
            </div>
            <div className="qrow-del">
              <button className="btn ghost icon sm" aria-label={`Delete question ${r.label || i + 1}`}
                onClick={() => setRows((rs) => rs.filter((x) => x.key !== r.key))}>
                <Trash2 size={15} />
              </button>
            </div>
          </div>
        ))}
      </div>

      {serverError && (
        <div className="mt-16">
          <Note kind="flag">{serverError}</Note>
        </div>
      )}

      <div className="row gap-12 wrap mt-24" style={{ justifyContent: "space-between" }}>
        <button className="btn quiet"
          onClick={() => {
            setRows((rs) => [...rs, { key: seq, label: `Q${rs.length + 1}`, context: "", text: "", marks: "", declared_clo: "", declared_bloom: "", match: null, showContext: false }]);
            setSeq(seq + 1);
          }}>
          <Plus size={16} /> Add question
        </button>
        <span className="meta">
          {plural(rows.length, "question")}
          {total > 0 && ` · ${total} marks`}
          {paper.total_marks !== null && total > 0 && total !== paper.total_marks && ` (paper says ${paper.total_marks})`}
        </span>
      </div>

      <nav className="stepfoot" aria-label="Steps">
        <div className="stepfoot-side">
          {dirty && paper.questions_confirmed && (
            <button className="btn quiet" onClick={() => { setRows(toRows(paper)); setProblems({}); setServerError(""); }} disabled={busy}>
              Undo my edits
            </button>
          )}
        </div>
        <div className="stepfoot-side end">
          {settled ? (
            <button className="btn" onClick={onNext}>
              <span className="stepfoot-k">Next:</span> Check <ArrowRight size={16} />
            </button>
          ) : (
            <button className="btn" onClick={save} disabled={busy || rows.length === 0}>
              {busy ? <Spinner /> : null}
              {paper.questions_confirmed ? "Save changes and continue" : `Confirm ${plural(rows.length, "question")}`}
              {!busy && <ArrowRight size={16} />}
            </button>
          )}
        </div>
      </nav>

      {showRaw && (
        <Drawer title="Original text of the paper" sub={paper.filename || "Pasted text"} onClose={() => setShowRaw(false)}>
          <div className="passage-text" style={{ fontSize: 15.5 }}>{paper.raw_text}</div>
        </Drawer>
      )}
      {askReparse && (
        <Confirm title="Split the paper again?" confirmLabel="Split again"
          body="This reads the original text again and replaces the list below, including any corrections you have typed but not saved."
          onClose={() => setAskReparse(false)} onConfirm={reparse} />
      )}
    </div>
  );
}
