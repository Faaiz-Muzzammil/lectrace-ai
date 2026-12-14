import { Check, Minus, TriangleAlert } from "lucide-react";
import { Fragment, type ReactNode } from "react";
import type { Paper, Question } from "@/lib/api";

// A paper drawn as the printed exam it will become: header, candidate details,
// numbered instructions, the question-wise distribution, then the questions in a
// ruled table with CLO, Bloom and marks columns. Audit findings are written onto it
// like an examiner's red pen: a dashed ring on the question number and a note under it.

export type SheetVerdict = "pass" | "note" | "flag" | "none";
export interface SheetMark {
  verdict: SheetVerdict;
  note?: string;
}
export interface SheetItem {
  label: string; // "Q3" or "(a)"
  key: string; // "Q3" or "Q1(a)", for anchors
  text: string;
  was?: string; // original wording when the shown wording is a revision
  marks: number | null;
  clo: string;
  bloom: string;
  mark?: SheetMark;
}
export interface SheetQuestion {
  label: string;
  stem?: string;
  items: SheetItem[]; // one item for a question without parts
  parts: boolean;
}
export interface SheetSection {
  title?: string;
  questions: SheetQuestion[];
}
export interface Sheet {
  institution?: string;
  department?: string;
  title: string;
  facts: [string, string][];
  instructions: string[];
  sections: SheetSection[];
  total: number | null;
  draft?: boolean;
}

const BLOOM_TAG: Record<string, string> = {
  Remember: "C1", Understand: "C2", Apply: "C3", Analyze: "C4", Evaluate: "C5", Create: "C6",
};
const bloomTag = (b: string) => BLOOM_TAG[b] ?? b;
const fmt = (n: number | null) => (n === null || n === undefined ? "" : Number.isInteger(n) ? String(n) : n.toFixed(1));

function Pen({ mark }: { mark: SheetMark }) {
  if (mark.verdict === "none" || mark.verdict === "pass" || !mark.note) return null;
  return (
    <p className={`ps-pen v-${mark.verdict}`}>
      {mark.verdict === "flag" ? <TriangleAlert size={12} strokeWidth={2.4} aria-hidden /> : <Minus size={12} strokeWidth={2.6} aria-hidden />}
      <span>{mark.note}</span>
    </p>
  );
}

function Num({ label, mark, marked }: { label: string; mark?: SheetMark; marked: boolean }) {
  const v = marked && mark ? mark.verdict : "none";
  return (
    <span className={`ps-num v-${v}`}>
      {label}
      {v === "pass" && (
        <span className="ps-tick" role="img" aria-label="Passed">
          <Check size={9} strokeWidth={3.2} />
        </span>
      )}
      {v === "flag" && <span className="sr-only">, flagged</span>}
      {v === "note" && <span className="sr-only">, passed with a note</span>}
    </span>
  );
}

export function PaperSheet({
  sheet,
  marked = true,
  compact = false,
  renderText,
  extra,
  rowClass,
}: {
  sheet: Sheet;
  marked?: boolean;
  compact?: boolean;
  /** Draws an item's wording, e.g. with live highlights. Defaults to the plain text. */
  renderText?: (it: SheetItem) => ReactNode;
  /** Anything to write under an item's wording, e.g. a rewrite as it is proposed. */
  extra?: (it: SheetItem) => ReactNode;
  /** Extra class names for an item's row. */
  rowClass?: (it: SheetItem) => string | undefined;
}) {
  const hasBloom = sheet.sections.some((s) => s.questions.some((q) => q.items.some((i) => i.bloom)));
  const hasClo = sheet.sections.some((s) => s.questions.some((q) => q.items.some((i) => i.clo)));
  const cols = 2 + (hasClo ? 1 : 0) + (hasBloom ? 1 : 0) + 1;
  const all = sheet.sections.flatMap((s) => s.questions.flatMap((q) => q.items.map((i) => ({ q, i }))));

  return (
    <article className={`ps ${compact ? "compact" : ""}`} aria-label={`${sheet.title}, as it will print`}>
      {sheet.draft && <div className="ps-draft" aria-hidden>Draft</div>}
      <header className="ps-head">
        {sheet.institution && <p className="ps-inst">{sheet.institution}</p>}
        {sheet.department && <p className="ps-dept">{sheet.department}</p>}
        <h2 className="ps-title">{sheet.title}</h2>
      </header>

      {sheet.facts.length > 0 && (
        <dl className="ps-facts">
          {sheet.facts.map(([k, v]) => (
            <div key={k}>
              <dt>{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
      )}
      <p className="ps-candidate">
        <span>Name</span>
        <i aria-hidden />
        <span>Registration No.</span>
        <i aria-hidden />
      </p>

      {sheet.instructions.length > 0 && (
        <section className="ps-block">
          <h3>Instructions to candidates</h3>
          <ol className="ps-instr">
            {sheet.instructions.map((t, n) => (
              <li key={n}>{t}</li>
            ))}
          </ol>
        </section>
      )}

      {!compact && all.length > 0 && (hasClo || hasBloom) && (
        <section className="ps-block">
          <h3>Question-wise distribution</h3>
          <table className="ps-dist">
            <thead>
              <tr>
                <th>Question</th>
                <th className="r">Marks</th>
                {hasClo && <th>CLO</th>}
                {hasBloom && <th>Bloom level</th>}
              </tr>
            </thead>
            <tbody>
              {all.map(({ i }) => (
                <tr key={i.key}>
                  <td>{i.key.replace(/^Q/, "")}</td>
                  <td className="r">{fmt(i.marks)}</td>
                  {hasClo && <td>{i.clo}</td>}
                  {hasBloom && <td>{bloomTag(i.bloom)}</td>}
                </tr>
              ))}
              {sheet.total !== null && (
                <tr className="tot">
                  <td>Total</td>
                  <td className="r">{fmt(sheet.total)}</td>
                  {hasClo && <td />}
                  {hasBloom && <td />}
                </tr>
              )}
            </tbody>
          </table>
        </section>
      )}

      <table className="ps-q">
        <thead>
          <tr>
            <th className="n">No.</th>
            <th>Question</th>
            {hasClo && <th className="c">CLO</th>}
            {hasBloom && <th className="c">Bloom</th>}
            <th className="r">Marks</th>
          </tr>
        </thead>
        <tbody>
          {sheet.sections.map((sec, si) => (
            <Fragment key={si}>
              {sec.title && (
                <tr className="ps-part">
                  <td colSpan={cols}>{sec.title}</td>
                </tr>
              )}
              {sec.questions.map((q) => (
                <Fragment key={q.label}>
                  {q.parts && (
                    <tr className="ps-stem">
                      <td className="n"><span className="ps-num v-none">{q.label}</span></td>
                      <td colSpan={cols - 1}>{q.stem}</td>
                    </tr>
                  )}
                  {q.items.map((it) => {
                    const tags = [it.clo, it.bloom && bloomTag(it.bloom)].filter(Boolean).join(", ");
                    return (
                      <tr key={it.key} id={`sheet-${it.key}`}
                        className={[marked && it.mark ? `m-${it.mark.verdict}` : "", rowClass?.(it) ?? ""].join(" ").trim() || undefined}>
                        <td className="n">
                          <Num label={q.parts ? it.label : q.label} mark={it.mark} marked={marked} />
                        </td>
                        <td>
                          <p className="ps-text">{renderText ? renderText(it) : it.text}</p>
                          {extra?.(it)}
                          {it.was && <p className="ps-was">Originally: {it.was}</p>}
                          {tags && <span className="ps-tags">{tags}</span>}
                          {marked && it.mark && <Pen mark={it.mark} />}
                        </td>
                        {hasClo && <td className="c">{it.clo}</td>}
                        {hasBloom && <td className="c">{it.bloom ? bloomTag(it.bloom) : ""}</td>}
                        <td className="r">{fmt(it.marks)}</td>
                      </tr>
                    );
                  })}
                </Fragment>
              ))}
            </Fragment>
          ))}
        </tbody>
      </table>
      <p className="ps-end">End of paper</p>
    </article>
  );
}

// ------------------------------------------------------------------ from a paper in the app

const PART_RX = /^\s*(?:part|section)\s+(?:[A-H]|[IVX]{1,4}|\d{1,2})\s*(?:[-–—:.)|]\s*.*)?$/i;
const QSTART_RX = /^\s*Q(?:uestion)?\s*[.#:-]?\s*(\d{1,2})\b/i;

/** Section headings from the uploaded text, keyed by the first question under each. */
function sectionsFromRaw(raw: string): Map<string, string> {
  const out = new Map<string, string>();
  let pending: string | null = null;
  for (const line of raw.split(/\r?\n/)) {
    if (PART_RX.test(line)) {
      pending = line.split("|")[0].trim();
      continue;
    }
    const m = QSTART_RX.exec(line);
    if (m && pending) {
      out.set(`Q${Number(m[1])}`, pending);
      pending = null;
    }
  }
  return out;
}

/** The header lines printed above the title in the uploaded file, if any. */
function headerFromRaw(raw: string, title: string): string[] {
  const lines = raw.split(/\r?\n/).map((l) => l.trim()).filter(Boolean).slice(0, 6);
  const at = lines.findIndex((l) => l.toLowerCase() === title.trim().toLowerCase());
  return at > 0 ? lines.slice(0, at).filter((l) => l.length <= 80 && !l.includes("|")).slice(-2) : [];
}

function markFor(q: Question): SheetMark {
  const eff = q.audits.find((a) => a.id === q.effective_audit_id);
  if (!eff) return { verdict: "none" };
  const checks = eff.result?.checks ?? [];
  const worst = checks.find((c) => c.status === "fail") ?? checks.find((c) => c.status === "warn");
  const note = worst ? `${worst.title}. ${worst.summary}` : undefined;
  if (eff.verdict === "fail") return { verdict: "flag", note };
  if (eff.verdict === "flag") return { verdict: "note", note };
  if (eff.verdict === "pass") return { verdict: "pass" };
  return { verdict: "none" };
}

export function sheetFromPaper(paper: Paper, wording: "original" | "revised"): Sheet {
  const raw = paper.raw_text ?? "";
  const header = headerFromRaw(raw, paper.title);
  const time = /time allowed\s*[:-]?\s*([^.|\n]+)/i.exec(`${raw}\n${paper.instructions}`)?.[1]?.trim();
  const facts: [string, string][] = [
    ["Course", `${paper.course.code} ${paper.course.title}`],
    ["Teaching week", String(paper.week)],
  ];
  if (time) facts.push(["Time allowed", time]);
  if (paper.total_marks) facts.push(["Maximum marks", String(paper.total_marks)]);
  const parts = sectionsFromRaw(raw);

  const sections: SheetSection[] = [];
  let current: SheetSection = { questions: [] };
  sections.push(current);
  const byBase = new Map<string, SheetQuestion>();
  for (const q of paper.questions) {
    const m = /^(Q?\d+[^()]*)\(([^)]+)\)$/.exec(q.label);
    const base = m ? m[1] : q.label;
    const title = parts.get(base);
    if (title && !byBase.has(base)) {
      current = { title, questions: [] };
      sections.push(current);
    }
    const revised = wording === "revised" && q.review_status === "approved" && q.final_text && q.final_text !== q.text;
    const item: SheetItem = {
      label: m ? `(${m[2]})` : q.label,
      key: q.label,
      text: revised ? q.final_text : q.text,
      was: revised ? q.text : undefined,
      marks: q.marks,
      clo: q.declared_clo,
      bloom: q.declared_bloom,
      mark: markFor(q),
    };
    let sq = byBase.get(base);
    if (!sq) {
      sq = { label: base, stem: m ? q.context : undefined, items: [], parts: !!m };
      byBase.set(base, sq);
      current.questions.push(sq);
    }
    sq.items.push(item);
  }

  const instr = (paper.instructions || "")
    .split(/\n+/)
    .map((s) => s.replace(/^\s*\d+[.)]\s*/, "").trim())
    .filter(Boolean);
  return {
    institution: header.length === 2 ? header[0] : undefined,
    department: header.length === 2 ? header[1] : header[0],
    title: paper.title,
    facts,
    instructions: instr,
    sections: sections.filter((s) => s.questions.length),
    total: paper.total_marks,
    draft: wording === "revised" && paper.approved_count < paper.question_count,
  };
}
