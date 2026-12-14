"use client";

import { Check, ChevronDown, ChevronRight, MoveRight, Pencil, RotateCw, Undo2, X } from "lucide-react";
import { useEffect, useMemo, useState, type FormEvent } from "react";
import { ApiError, api, type Audit, type AuditResult, type ConceptFinding, type Paper, type Question, type Run } from "@/lib/api";
import { RunLedger } from "@/components/RunLedger";
import { Dialog, Dots, Field, Glyph, Note, RefChip, Spinner, marks, useToast } from "@/components/ui";

// Check titles come from the backend and are stored with each result; show them in plain words.
const CHECK_TITLE: Record<string, string> = {
  Coverage: "Coverage",
  Prerequisites: "Background knowledge",
  Timing: "Timing",
  "Answerable from lectures": "Can be answered",
  "Bloom level and CLO": "Level and outcome",
};
const checkTitle = (t: string) => CHECK_TITLE[t] ?? t;

const SOURCE: Record<string, string> = { original: "Original wording", fix: "Suggested fix", teacher_edit: "Your edit" };

const STATE: Record<string, string> = {
  pass: "Passed",
  flag: "Passed with a note",
  fail: "Needs attention",
  error: "Could not be checked",
  none: "Not checked",
  approved: "Approved",
  approved_open: "Approved, issue open",
};

const CONCEPT_WORD: Record<ConceptFinding["status"], string> = {
  evidence_found: "evidence found",
  attested: "covered in class (your note)",
  assumed_prior: "students already know this",
  taught_later: "taught after the exam",
  mentioned_only: "only mentioned in passing",
  no_evidence: "not found in your lectures",
};

/** One entry per distinct wording, newest audit of each. */
function wordings(q: Question): Audit[] {
  const seen = new Map<string, Audit>();
  for (const a of q.audits) {
    if (a.verdict === "error") continue;
    seen.set(a.text.trim(), a);
  }
  return Array.from(seen.values()).sort((a, b) => a.id - b.id);
}

function wordingName(a: Audit, all: Audit[]): string {
  if (a.origin === "original") return "Original";
  const same = all.filter((x) => x.origin === a.origin);
  const n = same.indexOf(a) + 1;
  if (a.origin === "fix") return same.length > 1 ? `Rewrite ${n}` : "Rewrite";
  return same.length > 1 ? `Your edit ${n}` : "Your edit";
}

/** The small prerequisite chain from the proposal's walkthrough: what the question needs, and whether it was taught. */
function Chain({ concepts }: { concepts: ConceptFinding[] }) {
  const pre = concepts.filter((c) => c.role === "prerequisite");
  const core = concepts.filter((c) => c.role === "core");
  if (!core.length) return null;
  const cls = (c: ConceptFinding) =>
    c.status === "no_evidence" || c.status === "mentioned_only" ? "missing" : c.status === "taught_later" ? "late" : "";
  return (
    <div className="chain" aria-label="What the question needs">
      {pre.map((c) => (
        <span key={c.name} className={`node ${cls(c)}`} title={`${c.name}: ${CONCEPT_WORD[c.status]}`}>
          {c.name}
        </span>
      ))}
      {pre.length > 0 && <MoveRight size={18} className="arrow" aria-label="needed for" />}
      {core.map((c) => (
        <span key={c.name} className={`node core ${cls(c)}`} title={`${c.name}: ${CONCEPT_WORD[c.status]}`}>
          {c.name}
        </span>
      ))}
    </div>
  );
}

function Details({ r, courseId }: { r: AuditResult; courseId: number }) {
  return (
    <div className="detail">
      <h4>What the question needs</h4>
      <Chain concepts={r.concepts} />
      <p className="meta mt-8">Solid: taught before the exam. Dashed: not found, or taught later.</p>
      <div className="mt-8">
        {r.concepts.map((c) => (
          <div className="concept" key={`${c.role}-${c.name}`}>
            <div>
              <b>{c.name}</b>{" "}
              <span className="muted">
                ({c.role === "core" ? "core" : "prerequisite"}): {CONCEPT_WORD[c.status]}
                {c.first_week !== null && c.status !== "assumed_prior" ? `, Week ${c.first_week}` : ""}
              </span>
            </div>
            {c.why_needed && <div className="why">{c.why_needed}</div>}
            {c.note && <div className="why">{c.note}</div>}
            {c.citations.length > 0 && (
              <div className="refs">
                {c.citations.map((cit, i) => (
                  <RefChip key={i} courseId={courseId} c={cit} />
                ))}
              </div>
            )}
          </div>
        ))}
      </div>

      <h4>Answer from the lectures alone</h4>
      {r.answer.steps.length === 0 ? (
        <p className="meta">
          {r.answer.answerable === "no"
            ? "Using only the lectures given before the exam week, Lectrace could not answer this question."
            : "No answer steps were recorded."}
        </p>
      ) : (
        r.answer.steps.map((s, i) => (
          <div className="stepline" key={i}>
            <Glyph status={s.support === "supported" || s.support === "attested" ? "pass" : s.support === "partially_supported" || s.support === "unchecked" ? "warn" : "fail"} />
            <div>
              <div className="serif" style={{ fontSize: 15.5 }}>{s.claim}</div>
              {s.reason && s.support !== "supported" && <div className="meta">{s.reason}</div>}
              {s.citations.length > 0 && (
                <div className="refs">
                  {s.citations.map((cit, j) => (
                    <RefChip key={j} courseId={courseId} c={cit} />
                  ))}
                </div>
              )}
            </div>
          </div>
        ))
      )}
      {r.answer.missing.length > 0 && (
        <p className="mt-8" style={{ fontSize: 14 }}>
          <b>Needed but not found in the lectures:</b> {r.answer.missing.join("; ")}
        </p>
      )}

      <h4>Bloom level and outcome</h4>
      <p style={{ fontSize: 14 }}>
        <b>{r.bloom.level || "Not classified"}</b>
        {r.bloom.level && <span className="muted">, model confidence {r.bloom.confidence.toFixed(2)}</span>}
        {r.bloom.runner_up && <span className="muted">; could also be {r.bloom.runner_up}</span>}
      </p>
      {r.bloom.rationale && <p className="meta mt-8">{r.bloom.rationale}</p>}
      {r.bloom.clo_code ? (
        <p className="mt-8" style={{ fontSize: 14 }}>
          <b>{r.bloom.clo_code}</b>
          <span className="muted">, {r.bloom.clo_fit} fit{r.bloom.clo_level ? ` (the outcome is written at ${r.bloom.clo_level})` : ""}.</span>
          {r.bloom.clo_rationale && <span className="meta"> {r.bloom.clo_rationale}</span>}
        </p>
      ) : (
        r.bloom.clo_rationale && <p className="meta mt-8">{r.bloom.clo_rationale}</p>
      )}
      {r.bloom.needs_confirmation && (
        <p className="meta mt-8">Models agree only moderately with expert raters on Bloom levels. Treat this one as a suggestion to confirm.</p>
      )}
    </div>
  );
}

function ApproveWithFlags({ q, audit, onClose, onDone }: { q: Question; audit: Audit; onClose: () => void; onDone: () => void }) {
  const [note, setNote] = useState("");
  const [ack, setAck] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const failing = audit.result.checks.filter((c) => c.status === "fail");

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (note.trim().length < 10) return setError("Say briefly why this wording is acceptable (at least 10 characters).");
    if (!ack) return setError("Tick the box to confirm you have read the open flags.");
    setBusy(true);
    try {
      await api(`/api/questions/${q.id}/decision`, { method: "POST", json: { action: "approve", audit_id: audit.id, note, accept_open_flags: true } });
      onDone();
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not record the decision.");
      setBusy(false);
    }
  }

  return (
    <Dialog title={`Approve ${q.label} with open flags?`} onClose={onClose}>
      <form onSubmit={submit} className="stack gap-16 mt-8" noValidate>
        <p className="muted">
          You decide what was taught. Your reason goes in the check report next to:
        </p>
        <ul className="checks">
          {failing.map((c) => (
            <li key={c.key} className="checkrow">
              <Glyph status="fail" />
              <span>
                <b>{checkTitle(c.title)}.</b> {c.summary}
              </span>
            </li>
          ))}
        </ul>
        <Field label="Why this wording is acceptable" htmlFor="ov-note">
          <textarea id="ov-note" className="textarea" rows={3} value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)}
            placeholder="Covered in the Week 5 tutorial; students were told it is examinable." />
        </Field>
        <label className="check">
          <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />
          <span className="t">I have read the flags and approve this wording as it stands</span>
        </label>
        {error && <Note kind="flag">{error}</Note>}
        <div className="dialog-actions">
          <button type="button" className="btn quiet" onClick={onClose} disabled={busy}>Cancel</button>
          <button className="btn" disabled={busy}>
            {busy && <Spinner />} Approve with flags
          </button>
        </div>
      </form>
    </Dialog>
  );
}

function AttestDialog({ paper, q, result, onClose, onStarted }: { paper: Paper; q: Question; result: AuditResult; onClose: () => void; onStarted: (run: Run) => void }) {
  const gaps = result.concepts.filter((c) => c.status === "no_evidence" || c.status === "mentioned_only");
  const [concept, setConcept] = useState(gaps[0]?.name ?? "");
  const [kind, setKind] = useState<"verbal" | "prior">("verbal");
  const [week, setWeek] = useState(String(Math.max(1, paper.week - 1)));
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(e: FormEvent) {
    e.preventDefault();
    const w = Number(week);
    if (concept.trim().length < 2) return setError("Name the topic.");
    if (kind === "verbal" && (!Number.isInteger(w) || w < 1)) return setError("Give the teaching week it was covered in.");
    if (kind === "verbal" && w > paper.week) return setError(`Week ${w} is after this exam (Week ${paper.week}), so it would not count as taught before it.`);
    setBusy(true);
    setError("");
    try {
      try {
        await api(`/api/courses/${paper.course.id}/attestations`, { method: "POST", json: { kind, concept, week: kind === "verbal" ? w : null, note } });
      } catch (err) {
        if (!(err instanceof ApiError && err.status === 409)) throw err; // already on record is fine
      }
      onStarted(await api<Run>(`/api/questions/${q.id}/reaudit`, { method: "POST" }));
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not record this.");
      setBusy(false);
    }
  }

  return (
    <Dialog title="Taught without slides?" onClose={onClose}>
      <form onSubmit={submit} className="stack gap-16 mt-8" noValidate>
        <p className="muted">
          Saved on the course, marked as yours in every report. {q.label} is checked again with it.
        </p>
        <Field label="Topic" htmlFor="att-c">
          {gaps.length > 0 ? (
            <select id="att-c" className="select" value={concept} onChange={(e) => setConcept(e.target.value)}>
              {gaps.map((g) => (
                <option key={g.name} value={g.name}>{g.name}</option>
              ))}
            </select>
          ) : (
            <input id="att-c" className="input" value={concept} maxLength={200} onChange={(e) => setConcept(e.target.value)} />
          )}
        </Field>
        <div className="form-grid" style={{ gridTemplateColumns: "minmax(0,1fr) 110px" }}>
          <Field label="What happened" htmlFor="att-k">
            <select id="att-k" className="select" value={kind} onChange={(e) => setKind(e.target.value as "verbal" | "prior")}>
              <option value="verbal">I covered it in class</option>
              <option value="prior">Students know it from an earlier course</option>
            </select>
          </Field>
          <Field label="Week" htmlFor="att-w">
            <input id="att-w" className="input" inputMode="numeric" value={kind === "verbal" ? week : ""} disabled={kind !== "verbal"}
              onChange={(e) => setWeek(e.target.value.replace(/[^\d]/g, ""))} />
          </Field>
        </div>
        <Field label="Note" htmlFor="att-n" hint="Optional. What you said, or which course covers it.">
          <input id="att-n" className="input" value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} />
        </Field>
        {error && <Note kind="flag">{error}</Note>}
        <div className="dialog-actions">
          <button type="button" className="btn quiet" onClick={onClose} disabled={busy}>Cancel</button>
          <button className="btn" disabled={busy}>
            {busy && <Spinner />} Save and check again
          </button>
        </div>
      </form>
    </Dialog>
  );
}

export function QuestionSheet({
  paper,
  q,
  locked,
  canAudit,
  onChanged,
}: {
  paper: Paper;
  q: Question;
  locked: boolean; // a full-paper audit is running
  canAudit: boolean;
  onChanged: () => void;
}) {
  const toast = useToast();
  const all = useMemo(() => wordings(q), [q]);
  const [pick, setPick] = useState<number | null>(q.effective_audit_id);
  const [open, setOpen] = useState(false);
  const [allChecks, setAllChecks] = useState(false);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [autoFix, setAutoFix] = useState(false);
  const [busy, setBusy] = useState(false);
  const [override, setOverride] = useState(false);
  const [attest, setAttest] = useState(false);
  const [localRun, setLocalRun] = useState<number | null>(null);

  const serverRun = paper.active_run && paper.active_run.kind === "question" && paper.active_run.target_question_id === q.id ? paper.active_run.id : null;
  const runId = serverRun ?? localRun;

  // Follow the server's choice when new audits arrive or a decision lands.
  useEffect(() => {
    setPick(q.effective_audit_id);
  }, [q.effective_audit_id, q.audits.length]);

  const selected = all.find((a) => a.id === pick) ?? all[all.length - 1] ?? null;
  const original = [...all].reverse().find((a) => a.origin === "original") ?? null;
  const errorAudit = q.audits.find((a) => a.verdict === "error");
  const approved = q.review_status === "approved";
  const r = selected?.result ?? null;
  const disabled = locked || busy || runId !== null;

  async function decide(body: Record<string, unknown>, done: string) {
    setBusy(true);
    try {
      await api(`/api/questions/${q.id}/decision`, { method: "POST", json: body });
      toast.say(done);
      onChanged();
    } catch (e) {
      toast.fail(e);
    } finally {
      setBusy(false);
    }
  }

  async function startRun(path: string, json?: unknown) {
    setBusy(true);
    try {
      const run = await api<Run>(path, { method: "POST", json });
      setLocalRun(run.id);
      setEditing(false);
      onChanged();
    } catch (e) {
      toast.fail(e);
    } finally {
      setBusy(false);
    }
  }

  // The wording the editor opened with, and whether the draft matches some other checked wording.
  const editFrom = selected?.text ?? q.text;
  const unchanged = draft.trim() === editFrom.trim();
  const sameAsOther = !unchanged && all.some((a) => a.text.trim() === draft.trim());
  // Grow the editor with its text, so the whole question is always in view.
  const grow = (el: HTMLTextAreaElement | null) => {
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight + 2}px`;
  };

  const hasGap = !!r && r.concepts.some((c) => c.status === "no_evidence" || c.status === "mentioned_only");
  const weeks = r ? r.concepts.map((c) => c.first_week).filter((w): w is number => w !== null) : [];
  const latestWeek = weeks.length ? Math.max(...weeks) : null;
  // An approved wording that still fails a check stays visible as an open issue.
  const openIssue = approved && q.paper_verdict === "fail";
  const status = approved ? (openIssue ? "approved_open" : "approved") : selected ? selected.verdict : errorAudit ? "error" : "none";

  return (
    <article className={`qblock ${status === "none" ? "stale" : ""}`} id={`q-${q.id}`} aria-label={`Question ${q.label}`}>
      <div className="qpaper">
        <div className="qhead">
          <span className="qlabel">{q.label}</span>
          <Dots className="meta" items={[
            marks(q.marks),
            q.declared_clo,
            latestWeek !== null && (
              <span key="w" className="mono qweek" title="The latest teaching week among the topics this question needs">W{latestWeek}</span>
            ),
          ]} />
          <span className={`qstate s-${status === "approved_open" ? "fail" : status}`}>
            <Glyph status={status === "approved" ? "pass" : status === "approved_open" ? "fail" : status === "none" ? "none" : (status as "pass" | "flag" | "fail" | "error")} />
            {STATE[status]}
          </span>
        </div>
        {q.context && <div className="qcontext">{q.context}</div>}

        {editing ? (
          <form
            onSubmit={(e) => { e.preventDefault(); startRun(`/api/questions/${q.id}/edit`, { text: draft, auto_fix: autoFix }); }}
            onKeyDown={(e) => { if (e.key === "Escape" && !busy) { e.preventDefault(); setEditing(false); } }}
            onBlur={(e) => {
              // Clicking away from an untouched wording closes the editor; a changed one stays open.
              if (!busy && !e.currentTarget.contains(e.relatedTarget as Node | null) && unchanged) setEditing(false);
            }}
            className="qeditform"
          >
            <label htmlFor={`edit-${q.id}`} className="sr-only">Your wording for {q.label}</label>
            <textarea id={`edit-${q.id}`} ref={grow} className="qedit" rows={2} value={draft} maxLength={6000}
              onChange={(e) => { setDraft(e.target.value); grow(e.target); }} autoFocus
              onFocus={(e) => { const end = e.target.value.length; e.target.setSelectionRange(end, end); }} />
            {sameAsOther && <p className="meta">This wording has already been checked. Pick it from the wordings below.</p>}
            <label className="check">
              <input type="checkbox" checked={autoFix} onChange={(e) => setAutoFix(e.target.checked)} />
              <span>
                <span className="t">If my wording has a problem, suggest a fix</span>
              </span>
            </label>
            <div className="row gap-8 wrap">
              <button className="btn sm" disabled={busy || draft.trim().length < 5 || unchanged || sameAsOther}
                title={unchanged ? "Change the wording first" : undefined}>
                {busy && <Spinner size={14} />} Check this wording
              </button>
              <button type="button" className="btn quiet sm" onClick={() => setEditing(false)} disabled={busy}>Cancel</button>
            </div>
          </form>
        ) : (
          <p className="qtext">{selected ? selected.text : q.text}</p>
        )}

        {!editing && selected && original && selected.text.trim() !== original.text.trim() && (
          <div className="qwas">
            Replaces the original wording
            <span className="serif">{original.text}</span>
          </div>
        )}

        {!editing && r?.fix && r.fix.can_fix && (
          <div className="fixbox inv">
            <div className="lab">
              Suggested fix, checked the same way
            </div>
            {r.fix.change_summary}
            {r.fix.citations.length > 0 && (
              <div className="refs" style={{ marginTop: 10 }}>
                {r.fix.citations.map((c, i) => (
                  <RefChip key={i} courseId={paper.course.id} c={c} />
                ))}
              </div>
            )}
          </div>
        )}

        {all.length > 1 && !editing && (
          <div className="wordings" role="group" aria-label={`Wordings of ${q.label}`}>
            {all.map((a) => (
              <button key={a.id} className="wording" aria-pressed={selected?.id === a.id} onClick={() => setPick(a.id)}>
                <Glyph status={a.verdict} />
                <span className={a.rejected ? "wording-rejected" : undefined}>{wordingName(a, all)}</span>
                {a.rejected && <span className="meta">rejected</span>}
                {approved && q.final_audit_id === a.id && <span className="sr-only"> (approved)</span>}
              </button>
            ))}
          </div>
        )}
      </div>

      <div className="qmargin">
        {runId !== null ? (
          <RunLedger runId={runId} title={`Checking ${q.label}`} compact
            onSettled={(run) => {
              setLocalRun(null);
              onChanged();
              if (run.status === "failed") toast.fail(new Error(run.error || "The check could not finish. Try again."));
            }} />
        ) : !selected ? (
          <div>
            {errorAudit ? (
              <Note kind="flag">
                <b>This question could not be checked.</b> {errorAudit.result.error}
              </Note>
            ) : (
              <div className="row gap-12">
                <Glyph status="none" />
                <span className="muted">Not checked yet.</span>
              </div>
            )}
            {canAudit && !locked && (
              <button className="btn quiet sm mt-12" disabled={disabled} onClick={() => startRun(`/api/questions/${q.id}/reaudit`)}>
                <RotateCw size={14} /> Check this question
              </button>
            )}
          </div>
        ) : (
          <>
            {(() => {
              const passed = r!.checks.filter((c) => c.status === "pass");
              const shown = allChecks ? r!.checks : r!.checks.filter((c) => c.status !== "pass");
              return (
                <>
                  {shown.length > 0 && (
                    <ul className="checks">
                      {shown.map((c) => (
                        <li key={c.key} className={`checkrow ${c.status}`}>
                          <Glyph status={c.status} />
                          <span>
                            <b>{checkTitle(c.title)}.</b> {c.summary}
                          </span>
                        </li>
                      ))}
                    </ul>
                  )}
                  {passed.length > 0 && (
                    <button className="detail-toggle checks-fold" onClick={() => setAllChecks(!allChecks)} aria-expanded={allChecks}>
                      <Glyph status="pass" />
                      {allChecks
                        ? "Hide the passed checks"
                        : passed.length === r!.checks.length
                          ? `All ${passed.length} checks passed`
                          : `${passed.length} other ${passed.length === 1 ? "check" : "checks"} passed`}
                    </button>
                  )}
                </>
              );
            })()}
            {r!.notes.map((n, i) => (
              <p key={i} className="meta mt-8">{n}</p>
            ))}

            <button className="detail-toggle" onClick={() => setOpen(!open)} aria-expanded={open}>
              {open ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
              {open ? "Hide the evidence" : "Evidence from your lectures"}
            </button>
            {open && <Details r={r!} courseId={paper.course.id} />}

            <div className="decide">
              {approved ? (
                <>
                  <span className={`approved-line grow ${openIssue ? "open" : ""}`}>
                    {openIssue ? <Glyph status="fail" /> : <span className="glyph pass"><Check size={12} strokeWidth={3} aria-hidden /></span>}
                    {openIssue ? "Approved with an open issue" : "Approved"}: {SOURCE[q.final_source] ?? "wording"}
                    {q.final_audit_id !== selected.id && <span className="meta" style={{ fontWeight: 400 }}> (not the one shown)</span>}
                  </span>
                  <button className="btn ghost sm" disabled={disabled} onClick={() => decide({ action: "reopen" }, `${q.label} reopened.`)}>
                    <Undo2 size={14} /> Reopen
                  </button>
                </>
              ) : (
                <>
                  <button className="btn sm" disabled={disabled}
                    onClick={() => selected.verdict === "fail" ? setOverride(true) : decide({ action: "approve", audit_id: selected.id }, `${q.label} approved.`)}>
                    {busy ? <Spinner size={14} /> : <Check size={14} />}
                    {selected.verdict === "fail" ? "Approve anyway…" : "Approve"}
                  </button>
                  {selected.origin !== "original" && (
                    selected.rejected ? (
                      <button className="btn quiet sm" disabled={disabled}
                        onClick={() => decide({ action: "restore", audit_id: selected.id }, `${q.label}: rewrite restored.`)}>
                        <Undo2 size={14} /> Restore
                      </button>
                    ) : (
                      <button className="btn quiet sm" disabled={disabled}
                        title="Turn this rewrite down. The original wording stays in the paper."
                        onClick={() => decide({ action: "reject", audit_id: selected.id }, `${q.label}: rewrite rejected. The original wording stays.`)}>
                        <X size={14} /> Reject
                      </button>
                    )
                  )}
                  <button className="btn quiet sm" disabled={disabled || !canAudit} onClick={() => { setDraft(selected.text); setAutoFix(false); setEditing(true); }}>
                    <Pencil size={14} /> Edit
                  </button>
                  {hasGap && (
                    <button className="btn quiet sm" disabled={disabled || !canAudit} onClick={() => setAttest(true)}>
                      I taught this…
                    </button>
                  )}
                  <button className="btn ghost sm" disabled={disabled || !canAudit} onClick={() => startRun(`/api/questions/${q.id}/reaudit`)} title="Check this question again" aria-label="Check again">
                    <RotateCw size={14} />
                  </button>
                </>
              )}
            </div>
            {approved && q.teacher_note && <p className="meta mt-8">Your note: {q.teacher_note}</p>}
          </>
        )}
      </div>

      {override && selected && <ApproveWithFlags q={q} audit={selected} onClose={() => setOverride(false)} onDone={onChanged} />}
      {attest && r && <AttestDialog paper={paper} q={q} result={r} onClose={() => setAttest(false)} onStarted={(run) => { setLocalRun(run.id); onChanged(); }} />}
    </article>
  );
}
