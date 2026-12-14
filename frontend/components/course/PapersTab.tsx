"use client";

import { ArrowRight, Plus, FileText, Upload, X } from "lucide-react";
import { useRouter } from "next/navigation";
import { useRef, useState, type FormEvent } from "react";
import useSWR, { useSWRConfig } from "swr";
import { ApiError, api, fetcher, type Course, type Health, type Paper, type PaperBrief } from "@/lib/api";
import { Confirm, Field, Note, Spinner, errorText, useToast } from "@/components/ui";
import { ExamCard } from "./ExamCard";
import { LEGACY } from "./LecturesTab";

const TYPES = [
  ["quiz", "Quiz"],
  ["midterm", "Midterm"],
  ["final", "Final"],
  ["assignment", "Assignment"],
  ["other", "Other"],
] as const;

function NewPaper({ course, health, onCancel }: { course: Course; health?: Health; onCancel?: () => void }) {
  const router = useRouter();
  const toast = useToast();
  const [title, setTitle] = useState("");
  const [type, setType] = useState("midterm");
  const [week, setWeek] = useState("");
  const [date, setDate] = useState("");
  const [total, setTotal] = useState("");
  const [mode, setMode] = useState<"file" | "text">("file");
  const [file, setFile] = useState<File | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [over, setOver] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const types = health?.limits.paper_types ?? [".docx", ".pdf", ".txt", ".md"];
  const maxMb = health?.limits.max_upload_mb ?? 50;
  const maxWeek = health?.limits.max_week ?? 60;

  function pick(f: File | null) {
    if (!f) return setFile(null);
    const ext = f.name.slice(f.name.lastIndexOf(".")).toLowerCase();
    if (!types.includes(ext)) {
      setErrors((e) => ({ ...e, file: LEGACY[ext] ? `${ext} files cannot be read. Open it and save it as ${LEGACY[ext]}.` : `Use one of: ${types.join(", ")}.` }));
      return setFile(null);
    }
    if (f.size > maxMb * 1024 * 1024) {
      setErrors((e) => ({ ...e, file: `Larger than the ${maxMb} MB limit.` }));
      return setFile(null);
    }
    setErrors(({ file: _f, ...e }) => e);
    setFile(f);
    if (!title.trim()) setTitle(f.name.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ").slice(0, 200));
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    const local: Record<string, string> = {};
    const w = Number(week);
    if (!title.trim()) local.title = "Give the exam a title.";
    if (!week || !Number.isInteger(w) || w < 1 || w > maxWeek) local.week = `Enter the teaching week of the exam (1 to ${maxWeek}).`;
    if (total && !(Number(total) > 0 && Number(total) <= 1000)) local.total_marks = "Enter the total marks, or leave it empty.";
    if (mode === "file" && !file) local.file = "Choose the exam file.";
    if (mode === "text" && text.trim().length < 20) local.text = "Paste the questions.";
    setErrors(local);
    if (Object.keys(local).length) return;

    const body = new FormData();
    body.set("title", title.trim());
    body.set("assessment_type", type);
    body.set("week", String(w));
    if (date) body.set("date", date);
    if (total) body.set("total_marks", total);
    if (mode === "file" && file) body.set("file", file);
    else body.set("text", text);
    setBusy(true);
    try {
      const paper = await api<Paper>(`/api/courses/${course.id}/papers`, { method: "POST", body });
      router.push(`/papers/${paper.id}`);
    } catch (err) {
      if (err instanceof ApiError && Object.keys(err.fields).length) setErrors(err.fields);
      else toast.fail(err);
      setBusy(false);
    }
  }

  const lastWeek = course.weeks.last;
  const w = Number(week);
  const beyond = lastWeek !== null && week !== "" && w > lastWeek;

  return (
    <form onSubmit={submit} className="panel stack gap-16" noValidate>
      <div className="row gap-12" style={{ justifyContent: "space-between" }}>
        <h2>Add an exam</h2>
        {onCancel && <button type="button" className="btn ghost sm" onClick={onCancel}>Cancel</button>}
      </div>
      <div className="seg" role="group" aria-label="How to provide the exam" style={{ alignSelf: "flex-start" }}>
        {(["file", "text"] as const).map((m) => (
          <button key={m} type="button" aria-pressed={mode === m} onClick={() => setMode(m)}>
            {m === "file" ? "Upload a file" : "Paste the text"}
          </button>
        ))}
      </div>

      {mode === "file" ? (
        <div className="field">
          {file ? (
            <div className="staged row gap-8">
              <FileText size={16} aria-hidden />
              <span className="grow" style={{ fontWeight: 600, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{file.name}</span>
              <button type="button" className="btn ghost icon sm" aria-label="Remove file" onClick={() => setFile(null)}>
                <X size={15} />
              </button>
            </div>
          ) : (
            <button type="button" className={`drop ${over ? "over" : ""}`} onClick={() => input.current?.click()}
              onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
              onDrop={(e) => { e.preventDefault(); setOver(false); pick(e.dataTransfer.files[0] ?? null); }}>
              <Upload size={20} aria-hidden style={{ marginBottom: 6 }} />
              <b>Drop the exam here, or choose a file</b>
              <span>{types.join(" ")}</span>
            </button>
          )}
          <input ref={input} type="file" accept={types.join(",")} className="sr-only" tabIndex={-1}
            onChange={(e) => { pick(e.target.files?.[0] ?? null); e.target.value = ""; }} />
          {errors.file && <span className="err" role="alert">{errors.file}</span>}
        </div>
      ) : (
        <Field label="Exam text" htmlFor="p-text" error={errors.text} hint="Number the questions Q1, Q2 … and put marks in brackets, e.g. [5 marks].">
          <textarea id="p-text" className="textarea serif" rows={8} value={text} onChange={(e) => setText(e.target.value)}
            aria-invalid={!!errors.text} placeholder={"Q1. Analyse the four components of an intelligent tutoring system. [5 marks]\nQ2. Evaluate the GPT Tutor results of Bastani et al. [5 marks]"} />
        </Field>
      )}

      <Field label="Title" htmlFor="p-title" error={errors.title}>
        <input id="p-title" className="input" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)}
          aria-invalid={!!errors.title} placeholder="Mid-semester exam" />
      </Field>
      <div className="form-grid c2">
        <Field label="Type" htmlFor="p-type">
          <select id="p-type" className="select" value={type} onChange={(e) => setType(e.target.value)}>
            {TYPES.map(([v, l]) => (
              <option key={v} value={v}>{l}</option>
            ))}
          </select>
        </Field>
        <Field label="Exam in teaching week" htmlFor="p-week" error={errors.week}>
          <input id="p-week" className="input" inputMode="numeric" value={week} aria-invalid={!!errors.week}
            onChange={(e) => setWeek(e.target.value.replace(/[^\d]/g, ""))} />
        </Field>
        <Field label="Total marks" htmlFor="p-total" hint="Optional" error={errors.total_marks}>
          <input id="p-total" className="input" inputMode="decimal" value={total} aria-invalid={!!errors.total_marks}
            onChange={(e) => setTotal(e.target.value.replace(/[^\d.]/g, ""))} />
        </Field>
        <Field label="Date" htmlFor="p-date" hint="Optional" error={errors.date}>
          <input id="p-date" className="input" type="date" value={date} onChange={(e) => setDate(e.target.value)} />
        </Field>
      </div>
      {beyond && (
        <Note>
          The latest lecture on record is Week {lastWeek}. Lectures from weeks {lastWeek! + 1} to {w} are missing, so
          anything taught then will show as having no evidence.
        </Note>
      )}
      <div>
        <button className="btn" disabled={busy}>
          {busy ? <Spinner /> : <ArrowRight size={16} />}
          {busy ? "Reading the exam" : "Add exam"}
        </button>
      </div>
    </form>
  );
}

export function PapersTab({ course, health, startAdding = false }: { course: Course; health?: Health; startAdding?: boolean }) {
  const key = `/api/courses/${course.id}/papers`;
  const { data: papers, error } = useSWR<PaperBrief[]>(key, fetcher);
  const { mutate } = useSWRConfig();
  const toast = useToast();
  const [del, setDel] = useState<PaperBrief | null>(null);
  const [adding, setAdding] = useState(startAdding);

  if (error && !papers) return <Note kind="flag">{errorText(error)}</Note>;
  if (!papers) return <Spinner />;
  const empty = papers.length === 0;

  return (
    <div className="stack gap-24">
      {empty || adding ? (
        <div style={{ maxWidth: 760 }}>
          <NewPaper course={course} health={health} onCancel={empty ? undefined : () => {
            setAdding(false);
            // Drop the "add" request from the address, so a reload or Back does not reopen the form.
            const url = new URL(window.location.href);
            if (url.searchParams.has("add")) {
              url.searchParams.delete("add");
              window.history.replaceState(null, "", url);
            }
          }} />
        </div>
      ) : (
        <div className="toolbar">
          <button className="btn" onClick={() => setAdding(true)}>
            <Plus size={16} /> Add an exam
          </button>
        </div>
      )}
      {!empty && (
        <ul className="examgrid">
          {papers.map((p) => (
            <ExamCard key={p.id} p={p} onDelete={() => setDel(p)} />
          ))}
        </ul>
      )}
      {del && (
        <Confirm
          title="Delete this exam?"
          body={<>“{del.title}”, its check results and your review decisions will be deleted. This cannot be undone.</>}
          confirmLabel="Delete exam"
          onClose={() => setDel(null)}
          onConfirm={async () => {
            try {
              await api(`/api/papers/${del.id}`, { method: "DELETE" });
              mutate(key);
              mutate(`/api/courses/${course.id}`);
            } catch (e) {
              toast.fail(e);
            }
          }}
        />
      )}
    </div>
  );
}
