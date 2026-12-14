"use client";

import { Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { useSWRConfig } from "swr";
import { ApiError, BLOOM_LEVELS, api, type BloomLevel, type CLO, type Course, type DeptRules } from "@/lib/api";
import { Field, Note, Spinner, useToast } from "@/components/ui";

type Row = { key: number; code: string; description: string; bloom_level: BloomLevel; plo_code: string };

function CloEditor({ course }: { course: Course }) {
  const [rows, setRows] = useState<Row[]>(() => course.clos.map((c, i) => ({ key: i, ...c })));
  const [seq, setSeq] = useState(course.clos.length);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const { mutate } = useSWRConfig();
  const toast = useToast();

  const dirty = JSON.stringify(rows.map(({ key: _k, ...r }) => r)) !== JSON.stringify(course.clos.map(({ id: _i, ...c }) => c));

  function patch(key: number, p: Partial<Row>) {
    setRows((rs) => rs.map((r) => (r.key === key ? { ...r, ...p } : r)));
  }

  function validate(): string {
    const codes = rows.map((r) => r.code.trim().toUpperCase().replace(/\s+/g, ""));
    for (const [i, r] of rows.entries()) {
      if (!r.code.trim()) return `Row ${i + 1}: give the outcome a code, for example CLO-${i + 1}.`;
      if (r.description.trim().length < 3) return `${r.code}: write what the outcome says.`;
    }
    const dup = codes.find((c, i) => codes.indexOf(c) !== i);
    return dup ? `The code ${dup} is used twice.` : "";
  }

  async function save() {
    const p = validate();
    setProblem(p);
    if (p) return;
    setBusy(true);
    try {
      const saved = await api<CLO[]>(`/api/courses/${course.id}/clos`, {
        method: "PUT",
        json: { clos: rows.map(({ key: _k, ...r }) => r) },
      });
      setRows(saved.map((c, i) => ({ key: i, code: c.code, description: c.description, bloom_level: c.bloom_level, plo_code: c.plo_code })));
      setSeq(saved.length);
      mutate(`/api/courses/${course.id}`);
      toast.say("Course outcomes saved.");
    } catch (e) {
      if (e instanceof ApiError) setProblem(e.message);
      else toast.fail(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section>
      <div className="section-head">
        <h2>Course learning outcomes</h2>
        <p>Each question is matched to one of these.</p>
      </div>
      {rows.length === 0 ? (
        <p className="meta" style={{ padding: "16px 0" }}>
          No outcomes yet. Without them the audit still checks coverage, timing and grounding, and reports a Bloom level,
          but it cannot check CLO alignment or fill the OBE sheet.
        </p>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th style={{ width: 104 }}>Code</th>
              <th>The student will be able to…</th>
              <th style={{ width: 150 }}>Bloom level</th>
              <th style={{ width: 104 }}>PLO</th>
              <th style={{ width: 36 }}>
                <span className="sr-only">Remove</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={r.key}>
                <td>
                  <input className="input sm" value={r.code} maxLength={24} aria-label={`Outcome ${i + 1} code`}
                    onChange={(e) => patch(r.key, { code: e.target.value })} />
                </td>
                <td>
                  <textarea className="textarea" style={{ minHeight: 32, padding: "5px 8px", fontSize: 14 }} rows={2} value={r.description}
                    maxLength={600} aria-label={`Outcome ${i + 1} description`} onChange={(e) => patch(r.key, { description: e.target.value })} />
                </td>
                <td>
                  <select className="select sm" value={r.bloom_level} aria-label={`Outcome ${i + 1} Bloom level`}
                    onChange={(e) => patch(r.key, { bloom_level: e.target.value as BloomLevel })}>
                    {BLOOM_LEVELS.map((b, n) => (
                      <option key={b} value={b}>
                        C{n + 1} {b}
                      </option>
                    ))}
                  </select>
                </td>
                <td>
                  <input className="input sm" value={r.plo_code} maxLength={24} placeholder="PLO-1" aria-label={`Outcome ${i + 1} PLO`}
                    onChange={(e) => patch(r.key, { plo_code: e.target.value })} />
                </td>
                <td>
                  <button className="btn ghost icon sm" aria-label={`Remove ${r.code || "this outcome"}`}
                    onClick={() => setRows((rs) => rs.filter((x) => x.key !== r.key))}>
                    <Trash2 size={15} />
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {problem && (
        <div className="mt-12">
          <Note kind="flag">{problem}</Note>
        </div>
      )}
      <div className="row gap-8 mt-16">
        <button
          className="btn quiet"
          disabled={rows.length >= 20}
          onClick={() => {
            setRows((rs) => [...rs, { key: seq, code: `CLO-${rs.length + 1}`, description: "", bloom_level: "Apply", plo_code: "" }]);
            setSeq(seq + 1);
          }}
        >
          <Plus size={16} /> Add outcome
        </button>
        <button className="btn" onClick={save} disabled={busy || !dirty}>
          {busy && <Spinner />}
          Save outcomes
        </button>
      </div>
    </section>
  );
}

const ALIGNMENT: { value: DeptRules["bloom_alignment"]; label: string; help: string }[] = [
  { value: "within_one", label: "Within one level of its CLO", help: "A CLO written at Apply accepts questions at Understand, Apply or Analyze." },
  { value: "exact", label: "Same level as its CLO", help: "Strict. Use only if your department requires an exact match." },
  { value: "at_most", label: "Not above its CLO", help: "Questions may be easier than the CLO level but not harder." },
  { value: "off", label: "Do not compare", help: "Report the Bloom level without checking it against the CLO." },
];

function pctOrNull(v: string): number | null {
  if (v.trim() === "") return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : NaN;
}

function RulesEditor({ course }: { course: Course }) {
  const r0 = course.rules;
  const [alignment, setAlignment] = useState(r0.bloom_alignment);
  const [requireClo, setRequireClo] = useState(r0.require_clo);
  const [allClos, setAllClos] = useState(r0.require_all_clos_assessed);
  const [lower, setLower] = useState(r0.max_lower_order_pct?.toString() ?? "");
  const [higher, setHigher] = useState(r0.min_higher_order_pct?.toString() ?? "");
  const [total, setTotal] = useState(r0.expected_total_marks?.toString() ?? "");
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { mutate } = useSWRConfig();
  const toast = useToast();

  async function save() {
    const e: Record<string, string> = {};
    const lo = pctOrNull(lower);
    const hi = pctOrNull(higher);
    const tm = pctOrNull(total);
    if (lo !== null && (Number.isNaN(lo) || lo < 0 || lo > 100)) e.lower = "Enter a percentage from 0 to 100, or leave it empty.";
    if (hi !== null && (Number.isNaN(hi) || hi < 0 || hi > 100)) e.higher = "Enter a percentage from 0 to 100, or leave it empty.";
    if (tm !== null && (Number.isNaN(tm) || tm <= 0 || tm > 1000)) e.total = "Enter the total marks, or leave it empty.";
    if (lo !== null && hi !== null && !e.lower && !e.higher && lo + hi > 100) e.higher = "The two shares add up to more than 100%.";
    setErrors(e);
    if (Object.keys(e).length) return;
    setBusy(true);
    try {
      await api(`/api/courses/${course.id}`, {
        method: "PATCH",
        json: {
          rules: {
            bloom_alignment: alignment,
            require_clo: requireClo,
            require_all_clos_assessed: allClos,
            max_lower_order_pct: lo,
            min_higher_order_pct: hi,
            expected_total_marks: tm,
          },
        },
      });
      mutate(`/api/courses/${course.id}`);
      toast.say("Department rules saved. They apply the next time an exam is checked.");
    } catch (err) {
      toast.fail(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="section">
      <div className="section-head">
        <h2>Department rules</h2>
        <p>Checked on every paper in this course.</p>
      </div>
      <div className="split" style={{ marginTop: 20 }}>
        <div className="stack gap-24">
          <fieldset style={{ border: 0, padding: 0, margin: 0 }}>
            <legend className="label" style={{ marginBottom: 10, padding: 0 }}>
              How a question&apos;s Bloom level must relate to its CLO
            </legend>
            <div className="stack gap-12">
              {ALIGNMENT.map((a) => (
                <label key={a.value} className="check">
                  <input type="radio" name="alignment" checked={alignment === a.value} onChange={() => setAlignment(a.value)}
                    style={{ borderRadius: "50%" }} />
                  <span>
                    <span className="t">{a.label}</span>
                    <br />
                    <span className="d">{a.help}</span>
                  </span>
                </label>
              ))}
            </div>
          </fieldset>
          <label className="check">
            <input type="checkbox" checked={requireClo} onChange={(e) => setRequireClo(e.target.checked)} />
            <span>
              <span className="t">Every question must map to a CLO</span>
              <br />
              <span className="d">A question that fits none of the outcomes is flagged.</span>
            </span>
          </label>
          <label className="check">
            <input type="checkbox" checked={allClos} onChange={(e) => setAllClos(e.target.checked)} />
            <span>
              <span className="t">Every CLO must be assessed by the paper</span>
              <br />
              <span className="d">Usual for final exams. Leave off for quizzes and midterms that cover part of the course.</span>
            </span>
          </label>
        </div>
        <div className="stack gap-16">
          <Field label="Most marks allowed at Remember and Understand" htmlFor="r-lo" hint="Percent of the paper. Empty means no limit." error={errors.lower}>
            <input id="r-lo" className="input" inputMode="decimal" value={lower} aria-invalid={!!errors.lower} placeholder="e.g. 40"
              onChange={(e) => setLower(e.target.value)} />
          </Field>
          <Field label="Fewest marks required at Analyze and above" htmlFor="r-hi" hint="Percent of the paper. Empty means no minimum." error={errors.higher}>
            <input id="r-hi" className="input" inputMode="decimal" value={higher} aria-invalid={!!errors.higher} placeholder="e.g. 20"
              onChange={(e) => setHigher(e.target.value)} />
          </Field>
          <Field label="Total marks every paper should carry" htmlFor="r-tm" hint="Empty uses the total stated on each paper." error={errors.total}>
            <input id="r-tm" className="input" inputMode="decimal" value={total} aria-invalid={!!errors.total}
              onChange={(e) => setTotal(e.target.value)} />
          </Field>
          <div>
            <button className="btn" onClick={save} disabled={busy}>
              {busy && <Spinner />}
              Save rules
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}

export function OutcomesTab({ course }: { course: Course }) {
  return (
    <>
      <CloEditor course={course} key={`clo-${course.clos.map((c) => c.id).join("-")}`} />
      <RulesEditor course={course} />
    </>
  );
}
