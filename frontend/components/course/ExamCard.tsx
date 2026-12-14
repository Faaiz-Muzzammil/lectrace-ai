"use client";

import { ArrowRight, Trash2 } from "lucide-react";
import Link from "next/link";
import type { PaperBrief } from "@/lib/api";
import { Dots, plural } from "@/components/ui";

const cap = (s: string) => s[0].toUpperCase() + s.slice(1);

/** Where an exam stands, in one plain phrase, and the step that comes next. */
export function examState(p: PaperBrief): { word: string; next: string; done: boolean } {
  if (!p.question_count) return { word: "No questions found yet", next: "Add the questions", done: false };
  if (!p.questions_confirmed) return { word: "Questions need confirming", next: `Confirm how ${p.title} splits into questions`, done: false };
  const checked = p.question_count - p.verdicts.unaudited;
  if (!checked) return { word: "Not checked yet", next: `Check ${p.title} against your lectures`, done: false };
  if (p.verdicts.unaudited > 0)
    return { word: `${p.verdicts.unaudited} of ${p.question_count} not checked`, next: `Finish checking ${p.title}`, done: false };
  if (p.approved_count < p.question_count) {
    const left = p.question_count - p.approved_count;
    return { word: `${p.approved_count} of ${p.question_count} approved`, next: `Review ${p.title}: ${plural(left, "question")} left`, done: false };
  }
  return { word: "Reviewed. Ready to download", next: "Download the revised exam and reports", done: true };
}

/** One bar per exam: each question is a slice, shaded by its result. Text beside it carries the meaning. */
export function ExamBar({ p }: { p: PaperBrief }) {
  const v = p.verdicts;
  const total = Math.max(1, p.question_count);
  const parts = [
    { key: "pass", n: v.pass, label: "passed" },
    { key: "flag", n: v.flag, label: "passed with a note" },
    { key: "fail", n: v.fail, label: "need attention" },
    { key: "none", n: v.unaudited + v.error, label: "not checked" },
  ];
  return (
    <div className="vbar" role="img" aria-label={parts.filter((x) => x.n).map((x) => `${x.n} ${x.label}`).join(", ") || "No questions"}>
      {parts.map((x) => x.n > 0 && <i key={x.key} className={`v-${x.key}`} style={{ flexGrow: x.n / total }} />)}
    </div>
  );
}

export function ExamCard({ p, onDelete }: { p: PaperBrief; onDelete?: () => void }) {
  const s = examState(p);
  return (
    <li className="examcard">
      <Link href={`/papers/${p.id}`} className="examcard-link">
        <div className="examcard-head">
          <span className="examcard-title">{p.title}</span>
          <ArrowRight size={17} className="go" aria-hidden />
        </div>
        <Dots className="meta" items={[cap(p.assessment_type), `Week ${p.week}`, plural(p.question_count, "question"),
          p.total_marks ? `${p.total_marks} marks` : null]} />
        <ExamBar p={p} />
        <div className="examcard-foot">
          <span className={s.done ? "examcard-done" : "meta"}>{s.word}</span>
          {p.verdicts.fail > 0 && <span className="tag dashed">{p.verdicts.fail} need attention</span>}
        </div>
      </Link>
      {onDelete && (
        <button className="btn ghost icon sm examcard-del" aria-label={`Delete ${p.title}`} onClick={onDelete}>
          <Trash2 size={15} />
        </button>
      )}
    </li>
  );
}
