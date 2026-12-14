"use client";

import { ArrowLeft, ArrowRight, Download, FileText } from "lucide-react";
import { useState } from "react";
import useSWR from "swr";
import {
  download,
  fetcher,
  type ChangeOutcome,
  type CheckStatus,
  type Paper,
  type PaperChanges,
  type QuestionChange,
  type Verdict,
} from "@/lib/api";
import { Glyph, Note, Spinner, errorText, plural, useToast, type GlyphStatus } from "@/components/ui";

const OUTCOME: Record<ChangeOutcome, { word: string; glyph: GlyphStatus; tag: string }> = {
  fixed: { word: "Fixed", glyph: "pass", tag: "solid" },
  not_passed: { word: "Not passed", glyph: "fail", tag: "dashed" },
  passed: { word: "Passed", glyph: "pass", tag: "" },
  not_checked: { word: "Not checked", glyph: "none", tag: "hatched" },
};
const ORDER: ChangeOutcome[] = ["fixed", "not_passed", "passed", "not_checked"];

const AI_WORD: Record<QuestionChange["ai"], string> = {
  not_needed: "No AI change needed: it passed as set.",
  accepted: "You accepted the AI rewrite.",
  edited: "You used your own wording.",
  not_used: "You did not use the AI rewrite.",
  awaiting: "An AI rewrite that passes is waiting for your review.",
  rejected: "You rejected the AI rewrite.",
  no_fix: "No AI rewrite passed the check.",
  not_checked: "Not checked yet.",
};

const AFTER_WORD: Record<QuestionChange["after_kind"], string> = {
  approved: "After · in the paper",
  suggested: "After · AI suggestion, not approved",
  unchanged: "After · in the paper",
};

const CHANGE_WORD: Record<QuestionChange["checks"][number]["change"], string> = {
  fixed: "Fixed",
  improved: "Improved",
  still_open: "Still open",
  new_issue: "New issue",
  same: "No change",
  worse: "Weaker",
};

const VERDICT_WORD: Record<Verdict, string> = { pass: "Passed", flag: "Passed with a note", fail: "Needs attention", error: "Not checked" };
const STATUS_WORD: Record<CheckStatus, string> = { pass: "Pass", warn: "Note", fail: "Flag", skipped: "Not checked" };

function verdictGlyph(v: Verdict | ""): GlyphStatus {
  return v === "" ? "none" : v === "flag" ? "warn" : v;
}

function VerdictLabel({ v }: { v: Verdict | "" }) {
  return (
    <span className="cmp-verdict">
      <Glyph status={verdictGlyph(v)} />
      {v ? VERDICT_WORD[v] : "Not checked"}
    </span>
  );
}

/** One side of the comparison. Before shows what was removed, after shows what was added. */
function Diffed({ diff, side }: { diff: QuestionChange["diff"]; side: "before" | "after" }) {
  return (
    <p className="cmp-text">
      {diff.map((d, i) => {
        if (d.op === "eq") return <span key={i}>{d.text}</span>;
        if (d.op === "del" && side === "before") return <del key={i}>{d.text}</del>;
        if (d.op === "ins" && side === "after") return <ins key={i}>{d.text}</ins>;
        return null;
      })}
    </p>
  );
}

function ChangeCard({ c, onReview }: { c: QuestionChange; onReview: () => void }) {
  const o = OUTCOME[c.outcome];
  const moved = c.checks.filter((k) => k.change !== "same");
  return (
    <article className="cmp-card" data-outcome={c.outcome} aria-labelledby={`cmp-${c.question_id}`}>
      <header className="cmp-head">
        <h3 id={`cmp-${c.question_id}`}>
          {c.label}
          {c.marks ? <span className="meta"> · {c.marks} marks</span> : null}
        </h3>
        <span className={`tag ${o.tag}`}>
          <Glyph status={o.glyph} /> {o.word}
        </span>
      </header>

      {c.context.trim() && <p className="cmp-context">{c.context}</p>}

      {c.changed ? (
        <div className="cmp-grid">
          <div className="cmp-col">
            <div className="cmp-label">
              <span>Before · as set</span>
              <VerdictLabel v={c.before_verdict} />
            </div>
            <Diffed diff={c.diff} side="before" />
          </div>
          <div className="cmp-col">
            <div className="cmp-label">
              <span>{AFTER_WORD[c.after_kind]}</span>
              <VerdictLabel v={c.after_verdict} />
            </div>
            <Diffed diff={c.diff} side="after" />
          </div>
        </div>
      ) : (
        <div className="cmp-grid one">
          <div className="cmp-col">
            <div className="cmp-label">
              <span>Wording unchanged</span>
              <VerdictLabel v={c.after_verdict || c.before_verdict} />
            </div>
            <p className="cmp-text">{c.before_text}</p>
          </div>
        </div>
      )}

      <p className="cmp-ai">
        <b>AI suggestion.</b> {AI_WORD[c.ai]}
        {c.change_summary && <> What changed: {c.change_summary}</>}
      </p>
      {(c.ai === "not_used" || c.ai === "rejected") && c.ai_text && c.ai_text.trim() !== c.after_text.trim() && (
        <details className="cmp-more">
          <summary>{c.ai === "rejected" ? "Show the AI rewrite you rejected" : "Show the AI rewrite you did not use"}</summary>
          <p className="cmp-text">{c.ai_text}</p>
        </details>
      )}

      {moved.length > 0 && (
        <ul className="cmp-checks" aria-label="Checks that changed">
          {moved.map((k) => (
            <li key={k.key} className={k.change === "still_open" || k.change === "new_issue" ? "open" : ""}>
              <span className="t">{k.title}</span>
              <span className="st">
                <Glyph status={k.before || "none"} /> {k.before ? STATUS_WORD[k.before] : "-"}
                <ArrowRight size={13} aria-label="now" />
                <Glyph status={k.after || "none"} /> {k.after ? STATUS_WORD[k.after] : "-"}
              </span>
              <span className="ch">{CHANGE_WORD[k.change]}</span>
            </li>
          ))}
        </ul>
      )}
      {moved.length === 0 && c.checks.length > 0 && <p className="meta cmp-same">Every check gave the same result before and after.</p>}

      {c.notes.map((n, i) => (
        <p key={i} className="meta cmp-note">{n}</p>
      ))}
      {c.ai === "awaiting" && (
        <button className="btn quiet sm mt-12" onClick={onReview}>
          Review the rewrite <ArrowRight size={14} />
        </button>
      )}
    </article>
  );
}

export function ChangesView({ paper, onBack, onReview }: { paper: Paper; onBack: () => void; onReview: () => void }) {
  const toast = useToast();
  const { data, error } = useSWR<PaperChanges>(`/api/papers/${paper.id}/changes`, fetcher, { revalidateOnMount: true });
  const [show, setShow] = useState<ChangeOutcome | "all">("all");
  const [busy, setBusy] = useState<string | null>(null);

  async function get(format: "pdf" | "docx") {
    setBusy(format);
    try {
      await download(`/api/papers/${paper.id}/export/changes?format=${format}`);
    } catch (e) {
      toast.fail(e);
    } finally {
      setBusy(null);
    }
  }

  const list = data ? ORDER.flatMap((o) => data.questions.filter((q) => q.outcome === o && (show === "all" || show === o))) : [];

  return (
    <div className="cmp-stage">
      <div className="cmp-bar">
        <button className="btn ghost sm" onClick={onBack}>
          <ArrowLeft size={15} /> Back
        </button>
        <div className="row gap-8">
          <button className="btn quiet sm" onClick={() => get("docx")} disabled={busy !== null}>
            {busy === "docx" ? <Spinner size={14} /> : <FileText size={14} />} Word
          </button>
          <button className="btn sm" onClick={() => get("pdf")} disabled={busy !== null}>
            {busy === "pdf" ? <Spinner size={14} /> : <Download size={15} />} Before and after (PDF)
          </button>
        </div>
      </div>

      <h2>Before and after</h2>
      <p className="meta mt-8" style={{ maxWidth: "64ch" }}>
        Each question as set, beside its wording after the check. Removed words are <del className="cmp-key">struck through</del>, added
        words are <ins className="cmp-key">marked</ins>.
      </p>

      {error && !data && (
        <div className="mt-16">
          <Note kind="flag">{errorText(error)}</Note>
        </div>
      )}
      {!data && !error && <div className="skel mt-24" style={{ height: 120 }} />}

      {data && (
        <>
          <div className="seg mt-24 cmp-filter" role="group" aria-label="Show questions">
            <button aria-pressed={show === "all"} onClick={() => setShow("all")}>
              All <span className="n">{data.questions.length}</span>
            </button>
            {ORDER.filter((o) => data.counts[o] > 0 || o !== "not_checked").map((o) => (
              <button key={o} aria-pressed={show === o} onClick={() => setShow(o)} disabled={data.counts[o] === 0}>
                {OUTCOME[o].word} <span className="n">{data.counts[o]}</span>
              </button>
            ))}
          </div>
          <p className="meta mt-12">
            {plural(data.changed, "question")} reworded. {data.ai.accepted} AI {data.ai.accepted === 1 ? "rewrite" : "rewrites"} accepted
            {data.ai.awaiting > 0 && <>, {data.ai.awaiting} waiting for your review</>}.
          </p>
          <div className="stack gap-16 mt-24">
            {list.map((c) => (
              <ChangeCard key={c.question_id} c={c} onReview={onReview} />
            ))}
            {list.length === 0 && <p className="meta">No questions in this group.</p>}
          </div>
        </>
      )}
    </div>
  );
}
