"use client";

import { ArrowRight, Plus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import useSWR from "swr";
import { ApiError, api, fetcher, type Course, type PaperBrief } from "@/lib/api";
import { examState } from "@/components/course/ExamCard";
import { nextStep } from "@/components/course/OverviewTab";
import { Field, Note, Spinner, errorText, useToast } from "@/components/ui";

function NewCourseForm({ onDone, autoFocus }: { onDone: (c: Course) => void; autoFocus?: boolean }) {
  const [code, setCode] = useState("");
  const [title, setTitle] = useState("");
  const [term, setTerm] = useState("");
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const toast = useToast();

  async function submit(e: FormEvent) {
    e.preventDefault();
    const local: Record<string, string> = {};
    if (!code.trim()) local.code = "Give the course code, for example GAIE-801.";
    if (!title.trim()) local.title = "Give the course title.";
    setErrors(local);
    if (Object.keys(local).length) return;
    setBusy(true);
    try {
      onDone(await api<Course>("/api/courses", { method: "POST", json: { code, title, term } }));
    } catch (err) {
      if (err instanceof ApiError && Object.keys(err.fields).length) setErrors(err.fields);
      else toast.fail(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="stack gap-16" noValidate>
      <div className="form-grid c2">
        <Field label="Course code" htmlFor="c-code" error={errors.code}>
          <input id="c-code" className="input" value={code} onChange={(e) => setCode(e.target.value)} maxLength={32}
            placeholder="GAIE-801" aria-invalid={!!errors.code} autoFocus={autoFocus} />
        </Field>
        <Field label="Term" htmlFor="c-term" hint="Optional" error={errors.term}>
          <input id="c-term" className="input" value={term} onChange={(e) => setTerm(e.target.value)} maxLength={64}
            placeholder="Fall 2026" />
        </Field>
      </div>
      <Field label="Course title" htmlFor="c-title" error={errors.title}>
        <input id="c-title" className="input" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200}
          placeholder="Generative AI for Education" aria-invalid={!!errors.title} />
      </Field>
      <div>
        <button className="btn" disabled={busy}>
          {busy ? <Spinner /> : <Plus size={16} />}
          Create course
        </button>
      </div>
    </form>
  );
}

function graphWord(c: Course) {
  if (c.graph_status === "ready") return `${c.graph_stats?.concepts ?? 0} topics mapped`;
  if (c.graph_status === "building") return "Mapping topics";
  if (c.graph_status === "stale") return "Topic map out of date";
  return "Topics not mapped yet";
}

/** How urgent an open exam is: questions needing attention first, then unchecked, then unapproved. */
function urgency(p: PaperBrief) {
  if (examState(p).done) return -1;
  if (p.verdicts.fail > 0) return 3;
  if (p.verdicts.unaudited > 0 || !p.questions_confirmed) return 2;
  return 1;
}

/** The one thing worth doing next, across every course: the most urgent open exam, newest first. */
function Resume({ courses }: { courses: Course[] }) {
  const ids = courses.map((c) => c.id);
  // Same keys the course pages use, so opening a course after this costs no extra request.
  const { data } = useSWR<PaperBrief[][]>(ids.length ? ["papers-of", ...ids] : null, () =>
    Promise.all(ids.map((id) => fetcher<PaperBrief[]>(`/api/courses/${id}/papers`))),
  );
  if (!data) return null;

  let best: { course: Course; papers: PaperBrief[]; score: number; at: string } | null = null;
  for (const [i, course] of courses.entries()) {
    const papers = data[i] ?? [];
    for (const p of papers) {
      const score = urgency(p);
      if (score < 0) continue;
      if (!best || score > best.score || (score === best.score && p.created_at > best.at))
        best = { course, papers, score, at: p.created_at };
    }
  }
  // Nothing open: the newest course says what it still needs, or that it is done.
  const chosen = best ?? (() => {
    const i = courses.reduce((a, c, j) => (c.id > courses[a].id ? j : a), 0);
    return { course: courses[i], papers: data[i] ?? [] };
  })();
  const next = nextStep(chosen.course, chosen.papers);

  return (
    <section className="nextstep theme-dark" aria-labelledby="resume-title">
      <div className="grow">
        <p className="nextstep-label">
          {best ? "Pick up where you left off" : "Next step"} · <span className="code">{chosen.course.code}</span>
        </p>
        <h2 id="resume-title">{next.title}</h2>
        <p className="nextstep-body">{next.body}</p>
      </div>
      <Link href={next.href} className="btn">
        {next.label} <ArrowRight size={16} />
      </Link>
    </section>
  );
}

export default function Home() {
  const router = useRouter();
  const toast = useToast();
  const { data: courses, error, isLoading } = useSWR<Course[]>("/api/courses", fetcher);
  const [loadingSample, setLoadingSample] = useState(false);
  const [adding, setAdding] = useState(false);

  async function loadSample() {
    setLoadingSample(true);
    try {
      const r = await api<{ course_id: number }>("/api/sample", { method: "POST" });
      router.push(`/courses/${r.course_id}`);
    } catch (e) {
      toast.fail(e);
      setLoadingSample(false);
    }
  }

  const hasSample = courses?.some((c) => c.is_sample);

  return (
    <main className="page home">
      <div className="page-head">
        <div>
          <h1>Your courses</h1>
          <p className="sub">Each course holds the lectures you gave and the exams you set.</p>
        </div>
        {courses && courses.length > 0 && !adding && (
          <button className="btn quiet" onClick={() => setAdding(true)}>
            <Plus size={15} /> New course
          </button>
        )}
      </div>

      {courses && courses.length > 0 && !adding && <Resume courses={courses} />}

      {error && !courses ? (
        <Note kind="flag">{errorText(error)}</Note>
      ) : isLoading || !courses ? (
        <div className="stack gap-16" aria-busy="true">
          <div className="skel" style={{ width: "40%", height: 20 }} />
          <div className="skel" style={{ width: "62%" }} />
          <div className="skel" style={{ width: "50%" }} />
        </div>
      ) : courses.length === 0 ? (
        <div className="split">
          <div className="empty">
            <div className="empty-in">
              <h2>Start with a course you have taught</h2>
              <p>
                You need its slides or notes, the week each was taught, and a draft exam. Or try the sample first: eight
                lectures and a midterm with three problems added on purpose.
              </p>
              <div className="mt-24">
                <button className="btn" onClick={loadSample} disabled={loadingSample}>
                  {loadingSample ? <Spinner /> : <ArrowRight size={16} />}
                  {loadingSample ? "Opening the sample course" : "Try the sample course"}
                </button>
              </div>
            </div>
          </div>
          <div>
            <h2 style={{ marginBottom: 18 }}>New course</h2>
            <NewCourseForm onDone={(c) => router.push(`/courses/${c.id}`)} />
          </div>
        </div>
      ) : (
        <div className={adding ? "split" : ""}>
          <ul className="coursegrid">
            {courses.map((c) => (
              <li key={c.id}>
                <Link href={`/courses/${c.id}`} className="coursecard">
                  <div className="row gap-8" style={{ justifyContent: "space-between" }}>
                    <span className="meta">{[c.code, c.term].filter(Boolean).join(" · ")}</span>
                    {c.is_sample && <span className="tag">Sample</span>}
                  </div>
                  <span className="coursecard-title">{c.title}</span>
                  <dl className="coursecard-stats">
                    <div>
                      <dt>Lectures</dt>
                      <dd>{c.counts.lectures}</dd>
                    </div>
                    <div>
                      <dt>Weeks</dt>
                      <dd>{c.weeks.first !== null ? `${c.weeks.first}–${c.weeks.last}` : "–"}</dd>
                    </div>
                    <div>
                      <dt>Exams</dt>
                      <dd>{c.counts.papers}</dd>
                    </div>
                  </dl>
                  <span className="coursecard-foot">
                    {graphWord(c)}
                    <ArrowRight size={17} className="go" aria-hidden />
                  </span>
                </Link>
              </li>
            ))}
          </ul>
          {adding && (
            <div>
              <div className="row gap-12" style={{ justifyContent: "space-between", marginBottom: 18 }}>
                <h2>New course</h2>
                <button className="btn ghost sm" onClick={() => setAdding(false)}>Cancel</button>
              </div>
              <NewCourseForm autoFocus onDone={(c) => router.push(`/courses/${c.id}`)} />
            </div>
          )}
          {!hasSample && !adding && (
            <p className="meta mt-24">
              Want a worked example?{" "}
              <button className="linkbtn" onClick={loadSample} disabled={loadingSample}>
                {loadingSample ? "Opening the sample…" : "Try the sample course"}
              </button>
            </p>
          )}
        </div>
      )}
    </main>
  );
}
