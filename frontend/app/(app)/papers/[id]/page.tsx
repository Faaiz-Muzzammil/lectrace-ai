"use client";

import { ArrowLeft, ArrowRight, Check, Columns2, Download, Eye, FileCheck2, FileSpreadsheet, FileText, Pencil, Play, Printer } from "lucide-react";
import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import useSWR from "swr";
import { ApiError, api, download, fetcher, isActive, type Paper, type Run } from "@/lib/api";
import { PaperSheet, sheetFromPaper } from "@/components/paper/PaperSheet";
import { QuestionSheet } from "@/components/paper/QuestionSheet";
import { QuestionsEditor } from "@/components/paper/QuestionsEditor";
import { LiveCheck } from "@/components/paper/LiveCheck";
import { ChangesView } from "@/components/paper/ChangesView";
import { StepFoot } from "@/components/StepFoot";
import { Confirm, Dialog, Dots, Field, Glyph, Note, Spinner, errorText, plural, useToast, type GlyphStatus } from "@/components/ui";

/** The four steps of an exam, in order. Preview and the comparison are views beside them, not steps. */
const STEPS = ["questions", "check", "review", "export"] as const;
type Step = (typeof STEPS)[number];
type View = Step | "preview" | "changes";
const VIEWS: readonly string[] = [...STEPS, "preview", "changes"];
const STEP_TITLE: Record<Step, string> = { questions: "Questions", check: "Check", review: "Review", export: "Export" };

const BLOOM_FILL: Record<string, string> = {
  Remember: "var(--bloom-1)",
  Understand: "var(--bloom-2)",
  Apply: "var(--bloom-3)",
  Analyze: "var(--bloom-4)",
  Evaluate: "var(--bloom-5)",
  Create: "var(--bloom-6)",
};

// ------------------------------------------------------------------ paper details dialog

function EditPaper({ paper, onClose, onSaved }: { paper: Paper; onClose: () => void; onSaved: () => void }) {
  const [title, setTitle] = useState(paper.title);
  const [type, setType] = useState(paper.assessment_type);
  const [week, setWeek] = useState(String(paper.week));
  const [date, setDate] = useState(paper.date ?? "");
  const [total, setTotal] = useState(paper.total_marks?.toString() ?? "");
  const [instructions, setInstructions] = useState(paper.instructions);
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const toast = useToast();
  const audited = paper.questions.some((q) => q.audits.length > 0);

  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErrors({});
    try {
      await api(`/api/papers/${paper.id}`, {
        method: "PATCH",
        json: {
          title, assessment_type: type, week: Number(week), instructions,
          date: date || null, clear_date: !date,
          total_marks: total ? Number(total) : null, clear_total_marks: !total,
        },
      });
      onSaved();
      onClose();
    } catch (err) {
      if (err instanceof ApiError && Object.keys(err.fields).length) setErrors(err.fields);
      else toast.fail(err);
      setBusy(false);
    }
  }

  return (
    <Dialog title="Exam details" onClose={onClose}>
      <form onSubmit={save} className="stack gap-16 mt-16" noValidate>
        <Field label="Title" htmlFor="ep-t" error={errors.title}>
          <input id="ep-t" className="input" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} aria-invalid={!!errors.title} />
        </Field>
        <div className="form-grid c2">
          <Field label="Type" htmlFor="ep-ty">
            <select id="ep-ty" className="select" value={type} onChange={(e) => setType(e.target.value)}>
              {["quiz", "midterm", "final", "assignment", "other"].map((t) => (
                <option key={t} value={t}>{t[0].toUpperCase() + t.slice(1)}</option>
              ))}
            </select>
          </Field>
          <Field label="Sat in teaching week" htmlFor="ep-w" error={errors.week}>
            <input id="ep-w" className="input" inputMode="numeric" value={week} aria-invalid={!!errors.week}
              onChange={(e) => setWeek(e.target.value.replace(/[^\d]/g, ""))} />
          </Field>
          <Field label="Total marks" htmlFor="ep-m" hint="Optional" error={errors.total_marks}>
            <input id="ep-m" className="input" inputMode="decimal" value={total} onChange={(e) => setTotal(e.target.value.replace(/[^\d.]/g, ""))} />
          </Field>
          <Field label="Date" htmlFor="ep-d" hint="Optional">
            <input id="ep-d" className="input" type="date" value={date} onChange={(e) => setDate(e.target.value)} />
          </Field>
        </div>
        <Field label="Instructions to candidates" htmlFor="ep-i" hint="Printed at the top of the revised paper." error={errors.instructions}>
          <textarea id="ep-i" className="textarea" rows={3} value={instructions} maxLength={4000} onChange={(e) => setInstructions(e.target.value)} />
        </Field>
        {audited && Number(week) !== paper.week && (
          <Note kind="flag">
            Changing the week changes which lectures count as taught. Run the check again after saving.
          </Note>
        )}
        <div className="dialog-actions">
          <button type="button" className="btn quiet" onClick={onClose} disabled={busy}>Cancel</button>
          <button className="btn" disabled={busy || !title.trim() || !week}>
            {busy && <Spinner />} Save
          </button>
        </div>
      </form>
    </Dialog>
  );
}

// ------------------------------------------------------------------ step 2: audit

function AuditStage({ paper, onChanged, onBack, onDone }: { paper: Paper; onChanged: () => void; onBack: () => void; onDone: () => void }) {
  const toast = useToast();
  const [starting, setStarting] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [shown, setShown] = useState<number | null>(null);
  const r = paper.readiness;
  const active = paper.active_run && paper.active_run.kind === "paper" ? paper.active_run : null;
  const runId = active?.id ?? shown;
  // Keep watching a run found on the paper after it ends, so the replay can finish on screen.
  useEffect(() => {
    if (active) setShown(active.id);
  }, [active?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const audited = paper.questions.some((q) => q.audits.length > 0);

  const ready: { status: GlyphStatus; text: string; block?: boolean }[] = [
    r.llm
      ? { status: "pass", text: "AI model connected." }
      : { status: "fail", text: "No AI key. Add GEMINI_API_KEY to backend/.env and restart.", block: true },
    ...(r.llm && !r.private_model
      ? [{
          status: "fail" as GlyphStatus,
          text: "Exam papers only go to Gemini on the paid tier, which is not used for training. If your key is paid, set LECTRACE_GEMINI_PAID_TIER=true in backend/.env and restart.",
          block: true,
        }]
      : []),
    r.lectures_processing > 0
      ? { status: "fail", text: `${plural(r.lectures_processing, "lecture file")} still being read.`, block: true }
      : r.lectures_ready === 0
        ? { status: "fail", text: "No lectures uploaded yet.", block: true }
        : r.lectures_in_window === 0
          ? { status: "fail", text: `No lecture is from Week ${paper.week} or earlier. Check the exam week or the lecture weeks.`, block: true }
          : { status: "pass", text: `${plural(r.lectures_in_window, "lecture file")} up to Week ${paper.week} count as taught.` },
    paper.questions_confirmed
      ? { status: "pass", text: `${plural(paper.question_count, "question")} confirmed.` }
      : { status: "fail", text: "Confirm the questions first.", block: true },
    r.has_clos
      ? { status: "pass", text: `${plural(paper.course.clos.length, "learning outcome")} to match against.` }
      : { status: "warn", text: "No learning outcomes yet, so the outcome check is skipped." },
    paper.course.graph_status === "ready"
      ? { status: "pass", text: "Topic map up to date." }
      : { status: "skipped", text: "The topic map will be built first (one AI request per lecture)." },
  ];
  const blocked = ready.some((x) => x.block);

  async function start() {
    setStarting(true);
    try {
      const run = await api<Run>(`/api/papers/${paper.id}/audit`, { method: "POST" });
      setShown(run.id);
      onChanged();
    } catch (e) {
      toast.fail(e);
    } finally {
      setStarting(false);
    }
  }

  const aside = (
    <div>
      <h2 style={{ marginBottom: 6 }}>{audited ? "Check this exam again" : "Before you start"}</h2>
      <p className="meta" style={{ marginBottom: 14, maxWidth: "52ch" }}>
        AI helpers read each question on the paper against your lectures. You can watch each one work. A question that
        fails gets a suggested fix, checked the same way.
      </p>
      <ul className="checks">
        {ready.map((x, i) => (
          <li key={i} className={`checkrow ${x.status === "fail" ? "fail" : ""}`}>
            <Glyph status={x.status} />
            <span>{x.text}</span>
          </li>
        ))}
      </ul>
      <div className="row gap-12 mt-24 wrap">
        {/* Once results exist, moving on to Review is the main way forward; running again is the quieter choice. */}
        <button className={`btn ${audited ? "quiet" : ""}`} disabled={blocked || starting || !!active} onClick={() => (audited ? setConfirm(true) : start())}>
          {starting || active ? <Spinner /> : <Play size={15} fill="currentColor" />}
          {active ? "Checking" : audited ? "Run the check again" : "Run the check"}
        </button>
      </div>
      <p className="meta mt-12">About 6 to 15 AI requests per question. Unchanged questions are free to check again.</p>
      {paper.last_run && !active && paper.last_run.kind === "paper" && paper.last_run.status !== "completed" && (
        <div className="mt-16">
          <Note kind="flag">
            <b>The last check {paper.last_run.status === "cancelled" ? "was cancelled" : paper.last_run.status === "interrupted" ? "was interrupted" : "stopped with an error"}.</b>{" "}
            {paper.last_run.error} Results for questions that had finished were kept.
          </Note>
        </div>
      )}
    </div>
  );

  return (
    <>
      <LiveCheck paper={paper} runId={runId} aside={aside}
        onSettled={(run) => {
          onChanged();
          if (run.status === "completed") {
            toast.say("Check finished. Review the results.");
            onDone();
          } else {
            setShown(null);
          }
        }} />
      <StepFoot
        back={{ label: "Questions", onClick: onBack, disabled: !!active }}
        next={{ label: "Review", onClick: onDone, disabled: !audited || !!active,
          hint: active ? "Review opens when the check finishes." : !audited ? "Run the check first." : undefined }} />
      {confirm && (
        <Confirm title="Run the check again?" confirmLabel="Run the check again"
          body="This replaces the current results for every question and reopens the ones you have approved. Unchanged questions are answered from the cache, so it is quick."
          onClose={() => setConfirm(false)} onConfirm={start} />
      )}
    </>
  );
}

// ------------------------------------------------------------------ step 3: rail

/** The paper at a glance: one bar, one row per result, the question index, and the reference figures folded. */
function Rail({ paper, locked, onChanged }: { paper: Paper; locked: boolean; onChanged: () => void }) {
  const toast = useToast();
  const [approving, setApproving] = useState(false);
  // Questions whose current wording passed every check and still wait for the teacher.
  const ready = paper.questions.filter((q) => {
    if (q.review_status === "approved" || q.effective_audit_id === null) return false;
    return q.audits.find((a) => a.id === q.effective_audit_id)?.verdict === "pass";
  });

  async function approveReady() {
    setApproving(true);
    let ok = 0;
    for (const q of ready) {
      try {
        await api(`/api/questions/${q.id}/decision`, { method: "POST", json: { action: "approve", audit_id: q.effective_audit_id } });
        ok += 1;
      } catch (e) {
        toast.fail(e);
        break;
      }
    }
    setApproving(false);
    if (ok) toast.say(`${plural(ok, "question")} approved. You can reopen any of them.`);
    onChanged();
  }

  const s = paper.summary;
  const v = paper.verdicts;
  const total = Math.max(1, paper.question_count);
  const classified = s.bloom.filter((b) => b.pct > 0);
  const unchecked = v.error + v.unaudited;
  const parts = [
    { key: "pass", n: v.pass, label: "Passed", status: "pass" as const },
    { key: "flag", n: v.flag, label: "With a note", status: "warn" as const },
    { key: "fail", n: v.fail, label: "Needs attention", status: "fail" as const },
    { key: "none", n: unchecked, label: "Not checked", status: "none" as const },
  ];
  return (
    <aside className="rail" aria-label="Exam summary">
      <div className="rail-block">
        <p className="rail-big">
          <b>{paper.approved_count}</b> of {paper.question_count} approved
        </p>
        <div className="vbar" role="img" aria-label={parts.map((p) => `${p.label} ${p.n}`).join(", ")}>
          {parts.map((p) => p.n > 0 && <i key={p.key} className={`v-${p.key}`} style={{ flexGrow: p.n / total }} />)}
        </div>
        <div className="tally mt-12">
          {parts.filter((p) => p.n > 0 || p.key !== "none").map((p) => (
            <div key={p.key} style={{ display: "contents" }}>
              <Glyph status={p.status} /><span>{p.label}</span><span className="n">{p.n}</span>
            </div>
          ))}
        </div>
        {v.fixed > 0 && (
          <p className="meta mt-8" style={{ fontSize: 13.5 }}>
            {v.fixed === 1 ? "1 question was" : `${v.fixed} questions were`} fixed by a rewrite you approved.
          </p>
        )}
        {ready.length > 0 && (
          <button className="btn quiet sm mt-16" style={{ width: "100%", whiteSpace: "normal", height: "auto", minHeight: 34 }}
            disabled={locked || approving} onClick={approveReady}>
            {approving ? <Spinner size={14} /> : <Check size={14} />}
            {ready.length === 1 ? "Approve the 1 that passed" : `Approve all ${ready.length} that passed`}
          </button>
        )}
        <nav className="qindex mt-16" aria-label="Jump to question">
          {paper.questions.map((q) => {
            // The wording in the paper: the approved one, else the original until a change is approved.
            const v = q.paper_verdict;
            const word = v ? { pass: "passed", flag: "passed with a note", fail: "needs attention", error: "not checked" }[v] : "not checked";
            const approvedQ = q.review_status === "approved";
            const cls = approvedQ ? `approved${v === "fail" ? " open" : ""}` : v ?? "none";
            return (
              <a key={q.id} href={`#q-${q.id}`} className={cls}
                title={`${q.label}: ${approvedQ ? (v === "fail" ? "approved, issue open" : "approved") : word}${q.fixed ? ", fixed by a rewrite" : ""}`}>
                {q.label}
              </a>
            );
          })}
        </nav>
      </div>

      {(classified.length > 0 || s.clo.length > 0 || s.checks.length > 0) && (
        <details className="rail-block rail-more">
          <summary>
            Levels, outcomes and rules
            {s.checks.some((c) => c.status === "fail") && <span className="rail-flag">rule not met</span>}
          </summary>
          {classified.length > 0 && (
            <>
              <h3>Bloom levels by {s.basis}</h3>
              <div className="bar" role="img" aria-label={classified.map((b) => `${b.level} ${b.pct}%`).join(", ")}>
                {classified.map((b) => (
                  <i key={b.level} style={{ width: `${b.pct}%`, background: BLOOM_FILL[b.level] }} />
                ))}
              </div>
              <div className="barkey">
                {classified.map((b) => (
                  <div key={b.level} style={{ display: "contents" }}>
                    <i style={{ background: BLOOM_FILL[b.level] }} />
                    <span>{b.level}</span>
                    <span className="n">{b.pct}%</span>
                  </div>
                ))}
              </div>
            </>
          )}
          {s.clo.length > 0 && (
            <>
              <h3>Outcomes by {s.basis}</h3>
              <div className="tally" style={{ gridTemplateColumns: "auto 1fr auto" }}>
                {s.clo.map((c) => (
                  <div key={c.code} style={{ display: "contents" }}>
                    <span style={{ fontWeight: 600 }}>{c.code}</span>
                    <span className="meta">{c.plo}</span>
                    <span className="n">{c.pct}%</span>
                  </div>
                ))}
                {s.clo_unmapped_pct > 0 && (<><span>No CLO</span><span /><span className="n">{s.clo_unmapped_pct}%</span></>)}
              </div>
            </>
          )}
          {s.checks.length > 0 && (
            <>
              <h3>Department rules</h3>
              <ul className="checks">
                {s.checks.map((c) => (
                  <li key={c.key} className="checkrow" style={{ border: 0, padding: "5px 0", margin: 0 }}>
                    <Glyph status={c.status} />
                    <span style={{ fontSize: 13.5 }}>{c.summary}</span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </details>
      )}
    </aside>
  );
}

// ------------------------------------------------------------------ step 4: export

function ExportStage({ paper, onCompare, onBack, backTo }: { paper: Paper; onCompare: () => void; onBack: () => void; backTo: Step }) {
  const toast = useToast();
  const [busy, setBusy] = useState<string | null>(null);
  const [tags, setTags] = useState(true);
  const pending = paper.questions.filter((q) => q.review_status !== "approved");

  async function get(kind: string, query = "", key = kind) {
    setBusy(key);
    try {
      await download(`/api/papers/${paper.id}/export/${kind}${query}`);
    } catch (e) {
      toast.fail(e);
    } finally {
      setBusy(null);
    }
  }

  // One row per file. Every row: what it is on the left, its formats on the right, in the same order.
  const items: {
    kind: string; icon: typeof FileText; title: string; text: string;
    other?: { label: string; query: string; icon: typeof FileText };
  }[] = [
    { kind: "paper", icon: FileCheck2, title: "Revised exam", text: "Your approved wording, laid out as a printed paper.",
      other: { label: "Word", query: "?format=docx", icon: FileText } },
    { kind: "changes", icon: Columns2, title: "Before and after", text: "Each question as set beside its wording after the check, with changed words marked.",
      other: { label: "Word", query: "?format=docx", icon: FileText } },
    { kind: "report", icon: FileText, title: "Check report", text: "What was checked and where the lectures teach it, question by question.",
      other: { label: "Word", query: "?format=docx", icon: FileText } },
    { kind: "obe", icon: FileSpreadsheet, title: "Outcomes report", text: "Questions matched to CLOs, PLOs and Bloom levels, with the spread of marks.",
      other: { label: "Spreadsheet", query: "?format=xlsx", icon: FileSpreadsheet } },
  ];

  return (
    <div className="dl">
      <h2>Download</h2>
      {pending.length === 0 && <p className="meta mt-8">Every question has been approved.</p>}
      {pending.length > 0 && (
        <div className="mt-16">
          <Note kind="flag">
            <b>{pending.map((q) => q.label).join(", ")} not approved yet.</b> You can still download: the exam is marked as a
            draft and those questions keep their original wording.
          </Note>
        </div>
      )}
      <ul className="dl-list">
        {items.map((it) => {
          const pdfQuery = it.kind === "paper" ? `?tags=${tags}` : "";
          const otherQuery = it.kind === "paper" && it.other ? `${it.other.query}&tags=${tags}` : it.other?.query ?? "";
          return (
            <li key={it.kind} className="dl-item">
              <it.icon className="dl-icon" size={20} strokeWidth={1.5} aria-hidden />
              <div className="dl-body">
                <h3 className="dl-title">{it.title}</h3>
                <p className="dl-text">{it.text}</p>
                {it.kind === "paper" && (
                  <label className="dl-opt">
                    <input type="checkbox" checked={tags} onChange={(e) => setTags(e.target.checked)} />
                    Print CLO, PLO and Bloom tags
                  </label>
                )}
                {it.kind === "changes" && (
                  <button className="dl-link" onClick={onCompare}>
                    Compare on screen <ArrowRight size={14} />
                  </button>
                )}
              </div>
              <div className="dl-actions">
                <button className={`btn sm ${it.kind === "paper" ? "" : "quiet"}`} disabled={busy !== null}
                  onClick={() => get(it.kind, pdfQuery)} aria-label={`${it.title}, PDF`}>
                  {busy === it.kind ? <Spinner size={14} /> : <Download size={14} />} PDF
                </button>
                {it.other && (
                  <button className="btn ghost sm" disabled={busy !== null}
                    onClick={() => get(it.kind, otherQuery, it.kind + it.other!.label)} aria-label={`${it.title}, ${it.other.label}`}>
                    {busy === it.kind + it.other.label ? <Spinner size={14} /> : <it.other.icon size={14} />} {it.other.label}
                  </button>
                )}
              </div>
            </li>
          );
        })}
      </ul>
      <StepFoot nextPrimary={false}
        back={{ label: STEP_TITLE[backTo], onClick: onBack }}
        next={{ label: `All exams in ${paper.course.code}`, href: `/courses/${paper.course.id}?tab=papers` }} />
    </div>
  );
}

// ------------------------------------------------------------------ preview: the paper as it will print

function PreviewStage({ paper, onBack }: { paper: Paper; onBack: () => void }) {
  const toast = useToast();
  const audited = paper.questions.some((q) => q.audits.length > 0);
  const anyApproved = paper.approved_count > 0;
  const [wording, setWording] = useState<"original" | "revised">(anyApproved ? "revised" : "original");
  const [marked, setMarked] = useState(audited);
  const [busy, setBusy] = useState(false);
  const sheet = sheetFromPaper(paper, wording);

  async function get() {
    setBusy(true);
    try {
      await download(`/api/papers/${paper.id}/export/paper?tags=true`);
    } catch (e) {
      toast.fail(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="sheet-stage">
      <div className="preview-bar">
        <div className="row gap-12 wrap">
          <button className="btn ghost sm" onClick={onBack}>
            <ArrowLeft size={15} /> Back
          </button>
          <div className="seg" role="group" aria-label="Wording to show">
            <button aria-pressed={wording === "original"} onClick={() => setWording("original")}>As set</button>
            <button aria-pressed={wording === "revised"} onClick={() => setWording("revised")}>With approved changes</button>
          </div>
          {audited && (
            <label className="check">
              <input type="checkbox" checked={marked} onChange={(e) => setMarked(e.target.checked)} />
              <span className="t">Show check marks</span>
            </label>
          )}
        </div>
        <div className="row gap-8">
          <button className="btn quiet sm" onClick={() => window.print()}>
            <Printer size={15} /> Print
          </button>
          <button className="btn sm" onClick={get} disabled={busy}>
            {busy ? <Spinner /> : <Download size={15} />} Revised paper (PDF)
          </button>
        </div>
      </div>
      {wording === "revised" && !anyApproved && (
        <div className="preview-bar">
          <Note>Nothing is approved yet, so the paper reads exactly as set. Approve or edit questions in Review.</Note>
        </div>
      )}
      <PaperSheet sheet={sheet} marked={marked && audited} />
    </div>
  );
}

// ------------------------------------------------------------------ page

/** Write the view into the address: a new history entry per step, so the browser's Back and Forward walk the steps. */
function writeView(v: View, mode: "push" | "replace") {
  const url = new URL(window.location.href);
  if (v === "questions") url.searchParams.delete("step");
  else url.searchParams.set("step", v);
  url.searchParams.delete("view"); // the older name for the same thing
  if (url.href === window.location.href) return;
  if (mode === "push") window.history.pushState(null, "", url);
  else window.history.replaceState(null, "", url);
}

function PaperPage() {
  const params = useParams<{ id: string }>();
  const search = useSearchParams();
  const id = Number(params.id);
  const { data: paper, error, mutate } = useSWR<Paper>(Number.isInteger(id) ? `/api/papers/${id}` : null, fetcher, {
    refreshInterval: (p) => (isActive(p?.active_run) ? 2500 : 0),
  });
  const [edit, setEdit] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [leaveTo, setLeaveTo] = useState<View | null>(null);
  // The step the preview was opened from, so closing it goes back there.
  const lastStep = useRef<Step>("questions");

  const audited = !!paper && paper.questions.some((q) => q.audits.length > 0);
  const paperRun = !!paper && isActive(paper.active_run) && paper.active_run!.kind === "paper";
  const confirmed = !!paper && paper.questions_confirmed && paper.question_count > 0;
  const open: Record<View, boolean> = {
    questions: !paperRun,
    check: confirmed,
    review: confirmed && audited,
    export: confirmed,
    changes: confirmed,
    preview: !!paper && paper.questions.length > 0,
  };

  // An exam always opens on its first step. A step named in the address (a reload, Back or Forward) is honoured
  // while it is open to the teacher; while a check runs the questions are locked, so it opens on the check.
  const asked = search.get("step") ?? search.get("view");
  const named = asked === "audit" ? "check" : asked;
  const view: View = !paper
    ? "questions"
    : named && VIEWS.includes(named) && open[named as View]
      ? (named as View)
      : paperRun
        ? "check"
        : "questions";
  if ((STEPS as readonly string[]).includes(view)) lastStep.current = view as Step;

  // Keep the address in step with what is shown when a step closes under the teacher (a check starts,
  // the questions are split again), without adding a history entry.
  useEffect(() => {
    if (paper) writeView(view, "replace");
  }, [paper, view]);

  const go = useCallback(
    (v: View, opts: { force?: boolean } = {}) => {
      if (v === view) return;
      if (view === "questions" && dirty && !opts.force) {
        setLeaveTo(v);
        return;
      }
      writeView(v, "push");
      window.scrollTo({ top: 0 });
    },
    [view, dirty],
  );

  if (!Number.isInteger(id) || (error && !paper)) {
    return (
      <main className="page">
        <Note kind="flag">{Number.isInteger(id) ? errorText(error) : "This paper address is not valid."}</Note>
      </main>
    );
  }
  if (!paper) {
    return (
      <main className="page" aria-busy="true">
        <div className="skel" style={{ width: 360, height: 30 }} />
        <div className="skel mt-16" style={{ width: 220 }} />
      </main>
    );
  }

  const done = paper.question_count > 0 && paper.approved_count === paper.question_count;
  const desc: Record<Step, string> = {
    questions: paper.questions_confirmed ? `${paper.question_count} confirmed` : "Confirm the questions",
    check: paperRun ? "Running" : !audited ? "Not run yet" : paper.verdicts.unaudited > 0 ? `${paper.question_count - paper.verdicts.unaudited} of ${paper.question_count} checked` : "Done",
    review: audited ? `${paper.approved_count} of ${paper.question_count} approved` : "Approve or edit",
    export: "Four files",
  };
  // Progress stays on the stepper whichever step is open.
  const reached: Record<Step, boolean> = { questions: paper.questions_confirmed, check: audited && !paperRun, review: done, export: false };
  const here: Step | null = view === "changes" ? "export" : view === "preview" ? null : view;
  const steps = STEPS.map((key) => ({
    key,
    title: STEP_TITLE[key],
    desc: desc[key],
    enabled: open[key],
    state: key === here ? "now" : reached[key] ? "done" : open[key] ? "open" : "todo",
  }));

  return (
    <main className="page">
      <div className="page-head">
        <div style={{ minWidth: 0 }}>
          <h1>{paper.title}</h1>
          <Dots className="meta-line" items={[
            paper.assessment_type[0].toUpperCase() + paper.assessment_type.slice(1),
            <Link key="c" href={`/courses/${paper.course.id}?tab=papers`}>{paper.course.code}</Link>,
            <span key="w" className="exam-week" title={`Lectures up to Week ${paper.week} count as taught`}>Exam in Week {paper.week}</span>,
            paper.total_marks ? `${paper.total_marks} marks` : null,
          ]} />
        </div>
        <div className="row gap-8">
          <button className="btn quiet sm" onClick={() => go(view === "preview" ? lastStep.current : "preview")}
            aria-pressed={view === "preview"} disabled={!open.preview}>
            <Eye size={15} /> {view === "preview" ? "Close preview" : "Preview"}
          </button>
          <button className="btn quiet sm" onClick={() => setEdit(true)} disabled={paperRun}>
            <Pencil size={14} /> Details
          </button>
        </div>
      </div>

      <nav className="steps" aria-label="Progress">
        {steps.map((s, i) => (
          <button key={s.key} className={`step ${s.state}`} disabled={!s.enabled} onClick={() => go(s.key)} aria-current={s.key === here ? "step" : undefined}>
            <span className="num">{i + 1}</span>
            <div className="t">{s.title}</div>
            <div className="d">{s.desc}</div>
          </button>
        ))}
      </nav>

      {view === "questions" && (
        <QuestionsEditor key={`${paper.id}-${paper.questions.map((q) => q.id).join("-")}`} paper={paper}
          onDirty={setDirty}
          onNext={() => go("check")}
          onReparsed={(p) => mutate(p, { revalidate: false })}
          onSaved={(p) => { mutate(p, { revalidate: false }); setDirty(false); go("check", { force: true }); }} />
      )}

      {view === "check" && (
        <AuditStage paper={paper} onChanged={() => mutate()} onBack={() => go("questions")} onDone={() => go("review")} />
      )}

      {view === "review" && (
        <>
          {(() => {
            const unchecked = paper.questions.filter((q) => q.audits.length === 0);
            if (!unchecked.length || paperRun) return null;
            return (
              <div className="stale-bar">
                <Glyph status="none" />
                <span>
                  <b>{unchecked.map((q) => q.label).join(", ")}</b> {unchecked.length === 1 ? "has" : "have"} no results yet.
                </span>
                <button className="btn quiet sm" onClick={() => go("check")}>Check the exam</button>
              </div>
            );
          })()}
          <div className="manuscript">
            <div>
              {paper.questions.map((q) => (
                <QuestionSheet key={q.id} paper={paper} q={q} locked={paperRun} canAudit={paper.readiness.llm && paper.readiness.private_model} onChanged={() => mutate()} />
              ))}
            </div>
            <Rail paper={paper} locked={paperRun} onChanged={() => mutate()} />
          </div>
          <StepFoot back={{ label: "Check", onClick: () => go("check") }} next={{ label: "Export", onClick: () => go("export") }} />
        </>
      )}

      {view === "export" && (
        <ExportStage paper={paper} onCompare={() => go("changes")}
          backTo={open.review ? "review" : "check"} onBack={() => go(open.review ? "review" : "check")} />
      )}

      {view === "changes" && <ChangesView paper={paper} onBack={() => go("export")} onReview={() => go("review")} />}

      {view === "preview" && <PreviewStage paper={paper} onBack={() => go(lastStep.current)} />}

      {edit && <EditPaper paper={paper} onClose={() => setEdit(false)} onSaved={() => mutate()} />}

      {leaveTo && (
        <Confirm title="Leave without saving?" confirmLabel="Leave without saving"
          body="You have edited the questions but not saved them. Leaving this step discards those edits."
          onClose={() => setLeaveTo(null)}
          onConfirm={() => { const to = leaveTo; setLeaveTo(null); setDirty(false); go(to, { force: true }); }} />
      )}
    </main>
  );
}

export default function Page() {
  return (
    <Suspense fallback={<main className="page" aria-busy="true" />}>
      <PaperPage />
    </Suspense>
  );
}
