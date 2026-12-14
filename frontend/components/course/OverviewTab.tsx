"use client";

import { ArrowRight, Plus } from "lucide-react";
import Link from "next/link";
import useSWR from "swr";
import { fetcher, type Course, type PaperBrief } from "@/lib/api";
import { Glyph, Note, Spinner, errorText, plural, type GlyphStatus } from "@/components/ui";
import { ExamCard, examState } from "./ExamCard";

type Next = { title: string; body: string; href: string; label: string };

/** The one thing worth doing now, in the order a teacher meets it. */
export function nextStep(course: Course, papers: PaperBrief[]): Next {
  const base = `/courses/${course.id}`;
  if (course.counts.files === 0)
    return {
      title: "Upload the lectures you gave",
      body: "One file per lecture, with the week you taught it. Lectrace uses the weeks to decide what counts as taught before each exam.",
      href: `${base}?tab=lectures`,
      label: "Add lectures",
    };
  if (papers.length === 0)
    return {
      title: "Add the exam you want to check",
      body: "Upload a draft quiz, midterm or final, or paste its text. You confirm the questions, then run the check.",
      href: `${base}?tab=papers&add=1`,
      label: "Add an exam",
    };
  const open = papers.find((p) => !examState(p).done);
  if (open) {
    const s = examState(open);
    const checked = open.question_count - open.verdicts.unaudited;
    return {
      title: s.next,
      body:
        !open.questions_confirmed || !open.question_count
          ? "Make sure each question was read correctly before it is checked."
          : !checked
            ? "Each question is checked against the lectures given up to the exam week. It takes a few minutes."
            : open.verdicts.unaudited > 0
              ? `${plural(open.verdicts.unaudited, "question has", "questions have")} no results yet. Check them, then approve the wording you want to keep.`
              : open.verdicts.fail > 0
              ? `${plural(open.verdicts.fail, "question needs", "questions need")} your attention. Approve, edit or accept the suggested fix.`
              : "Read each result and approve the wording you want to keep.",
      href: `/papers/${open.id}`,
      label: !checked ? "Open and check" : "Open the exam",
    };
  }
  const last = papers[papers.length - 1];
  return {
    title: "Every exam is reviewed",
    body: "Download the revised exam, the check report and the outcomes spreadsheet from each exam.",
    href: `/papers/${last.id}`,
    label: "Open the latest exam",
  };
}

function setupRows(course: Course) {
  const base = `/courses/${course.id}`;
  const w = course.weeks;
  const rows: { label: string; status: GlyphStatus; text: string; href: string }[] = [
    {
      label: "Lectures",
      status: course.counts.files_failed > 0 ? "fail" : course.counts.files_ready > 0 ? "pass" : "none",
      text:
        course.counts.files === 0
          ? "None uploaded yet."
          : course.counts.files_failed > 0
            ? `${plural(course.counts.files_failed, "file")} could not be read.`
            : course.counts.files_processing > 0
              ? `Reading ${plural(course.counts.files_processing, "file")}…`
              : `${plural(course.counts.lectures, "lecture")}${w.first !== null ? `, weeks ${w.first} to ${w.last}` : ""}.`,
      href: `${base}?tab=lectures`,
    },
    {
      label: "Learning outcomes",
      status: course.clos.length ? "pass" : "warn",
      text: course.clos.length
        ? `${plural(course.clos.length, "outcome")}. Each question is matched to one.`
        : "None yet. Optional, but needed to match questions to outcomes.",
      href: `${base}?tab=outcomes`,
    },
    {
      label: "Topic map",
      status: course.graph_status === "ready" ? "pass" : course.graph_status === "stale" || course.graph_status === "error" ? "warn" : "none",
      text:
        course.graph_status === "ready"
          ? `${plural(course.graph_stats?.concepts ?? 0, "topic")} placed by week.`
          : course.graph_status === "building"
            ? "Being built now."
            : course.graph_status === "stale"
              ? "Out of date. It is rebuilt before the next check."
              : course.graph_status === "error"
                ? "The last build failed. It is tried again before the next check."
                : "Built for you on the first check.",
      href: `${base}?tab=graph`,
    },
  ];
  return rows;
}

export function OverviewTab({ course }: { course: Course }) {
  const { data: papers, error } = useSWR<PaperBrief[]>(`/api/courses/${course.id}/papers`, fetcher);

  if (error && !papers) return <Note kind="flag">{errorText(error)}</Note>;
  if (!papers) return <Spinner />;

  const next = nextStep(course, papers);

  return (
    <div className="overview">
      <section className="nextstep theme-dark" aria-labelledby="next-title">
        <div className="grow">
          <p className="nextstep-label">Next step</p>
          <h2 id="next-title">{next.title}</h2>
          <p className="nextstep-body">{next.body}</p>
        </div>
        <Link href={next.href} className="btn">
          {next.label} <ArrowRight size={16} />
        </Link>
      </section>

      <section className="block">
        <div className="block-head">
          <h2>Course material</h2>
        </div>
        <ul className="setup">
          {setupRows(course).map((r) => (
            <li key={r.label}>
              <Link href={r.href} className="setup-row">
                <Glyph status={r.status} />
                <span className="setup-label">{r.label}</span>
                <span className="meta grow">{r.text}</span>
                <ArrowRight size={16} className="go" aria-hidden />
              </Link>
            </li>
          ))}
        </ul>
      </section>

      {papers.length > 0 && (
        <section className="block">
          <div className="block-head">
            <h2>Exams</h2>
            <Link href={`/courses/${course.id}?tab=papers&add=1`} className="btn quiet sm">
              <Plus size={15} /> Add an exam
            </Link>
          </div>
          <ul className="examgrid">
            {papers.map((p) => (
              <ExamCard key={p.id} p={p} />
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
