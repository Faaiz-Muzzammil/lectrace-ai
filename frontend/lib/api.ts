// Typed client for the Lectrace API. One place for the base URL and error shape.

const API_TARGET = (process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");

/** True when the API runs on this machine; false for the hosted demo, which may be waking up. */
export const IS_LOCAL_API = /^https?:\/\/(localhost|127\.|\[::1\])/i.test(API_TARGET);

/**
 * Where the browser sends API calls. A hosted API is reached through the web app's own address
 * (the rewrite in next.config.mjs), so a network that allows the site allows the API too.
 */
export const API_URL = IS_LOCAL_API ? API_TARGET : "";

const UNREACHABLE = IS_LOCAL_API
  ? `Cannot reach the Lectrace server at ${API_URL}. Start it with “python -m lectrace” in the backend folder.`
  : "Cannot reach the Lectrace server. If the demo has been idle it may take a minute to wake up. Try again shortly.";

const READ_TIMEOUT_MS = 30_000;

export class ApiError extends Error {
  status: number;
  fields: Record<string, string>;
  code?: string;
  constructor(message: string, status: number, fields: Record<string, string> = {}, code?: string) {
    super(message);
    this.status = status;
    this.fields = fields;
    this.code = code;
  }
}

async function parseError(res: Response): Promise<ApiError> {
  let detail = `The server answered ${res.status}.`;
  let fields: Record<string, string> = {};
  let code: string | undefined;
  try {
    const body = await res.json();
    if (typeof body?.detail === "string") detail = body.detail;
    else if (Array.isArray(body?.detail)) detail = body.detail.map((d: { msg?: string }) => d.msg).join("; ");
    if (body?.fields) fields = body.fields;
    code = body?.code;
  } catch {
    /* not JSON */
  }
  return new ApiError(detail, res.status, fields, code);
}

export async function api<T>(path: string, init?: RequestInit & { json?: unknown }): Promise<T> {
  const headers: Record<string, string> = { ...(init?.headers as Record<string, string>) };
  let body = init?.body;
  if (init?.json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(init.json);
  }
  // Reads are quick, so a read that hangs means the server is stuck: give up rather than leave
  // polling frozen. Writes are not cut off: re-splitting a paper waits on the model.
  const isRead = (init?.method ?? "GET").toUpperCase() === "GET";
  const signal = init?.signal ?? (isRead ? AbortSignal.timeout(READ_TIMEOUT_MS) : undefined);
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, { ...init, headers, body, signal, cache: "no-store" });
  } catch (e) {
    if (e instanceof DOMException && e.name === "TimeoutError") {
      throw new ApiError("The Lectrace server took too long to answer. Try again in a moment.", 0);
    }
    throw new ApiError(UNREACHABLE, 0);
  }
  if (!res.ok) throw await parseError(res);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const fetcher = <T,>(path: string) => api<T>(path);

/** POST a form and report upload progress (0 to 1). Lecture files can be large recordings. */
export function uploadForm<T>(path: string, body: FormData, onProgress?: (done: number) => void): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_URL}${path}`);
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && onProgress) onProgress(e.loaded / e.total);
    };
    xhr.onerror = () =>
      reject(new ApiError(UNREACHABLE, 0));
    xhr.onload = async () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve((xhr.responseText ? JSON.parse(xhr.responseText) : undefined) as T);
        return;
      }
      reject(await parseError(new Response(xhr.responseText || null, { status: xhr.status })));
    };
    xhr.send(body);
  });
}

/** "12:30" or "1:02:03", from seconds. */
export function clock(seconds: number): string {
  const t = Math.max(0, Math.floor(seconds));
  const h = Math.floor(t / 3600);
  const m = Math.floor((t % 3600) / 60);
  const s = String(t % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
}

/** Where the browser plays a lecture recording. */
export const mediaSrc = (m: LectureMedia) => `${API_URL}${m.url}`;

export async function download(path: string): Promise<void> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, { cache: "no-store" });
  } catch {
    throw new ApiError(UNREACHABLE, 0);
  }
  if (!res.ok) throw await parseError(res);
  const blob = await res.blob();
  const name = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "")?.[1] ?? "download";
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

// ---------------------------------------------------------------- types

export const BLOOM_LEVELS = ["Remember", "Understand", "Apply", "Analyze", "Evaluate", "Create"] as const;
export type BloomLevel = (typeof BLOOM_LEVELS)[number];

export interface Health {
  ok: boolean;
  version: string;
  llm: {
    configured: boolean;
    provider: string;
    model: string;
    primary_model: string;
    models: { model: string; resting_for_s: number }[];
    requests_per_minute: number;
    max_run_tokens: number;
  };
  embedder: { model: string; loaded: boolean };
  pdf: { engine: string; docling_installed: boolean };
  limits: {
    max_upload_mb: number;
    /** Lecture recordings (video or audio) have their own, larger limit. */
    max_media_upload_mb?: number;
    max_fix_attempts: number;
    max_questions: number;
    max_week: number;
    lecture_types: string[];
    /** Video and audio formats. A transcript can be attached to these. */
    recording_types?: string[];
    transcript_types?: string[];
    paper_types: string[];
  };
  courses: number;
}

export interface CLO {
  id?: number;
  code: string;
  description: string;
  bloom_level: BloomLevel;
  plo_code: string;
}

export interface DeptRules {
  require_clo: boolean;
  bloom_alignment: "off" | "within_one" | "exact" | "at_most";
  max_lower_order_pct: number | null;
  min_higher_order_pct: number | null;
  require_all_clos_assessed: boolean;
  expected_total_marks: number | null;
}

export interface Run {
  id: number;
  kind: "paper" | "question" | "graph";
  status: "queued" | "running" | "completed" | "failed" | "cancelled" | "interrupted";
  error: string;
  model: string;
  stats: {
    questions_total?: number;
    questions_done?: number;
    llm_calls?: number;
    cache_hits?: number;
    input_tokens?: number;
    output_tokens?: number;
    tool_calls?: number;
    retries?: number;
    fallback_calls?: number;
    spilled_calls?: number;
    seconds?: number;
    summary?: Record<string, number>;
    lectures_done?: number;
    lectures_total?: number;
  };
  paper_id: number | null;
  course_id: number;
  target_question_id: number | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface RunEvent {
  id: number;
  ts: string;
  question_id: number | null;
  agent: string;
  kind: "start" | "tool" | "result" | "info" | "warn" | "error";
  message: string;
  data: Record<string, unknown> | null;
}

export interface Course {
  id: number;
  code: string;
  title: string;
  term: string;
  assumed_prior: string;
  rules: DeptRules;
  is_sample: boolean;
  created_at: string;
  clos: CLO[];
  graph_status: "none" | "building" | "ready" | "stale" | "error";
  graph_error: string;
  graph_built_at: string | null;
  graph_stats: { concepts: number; edges: number; lectures: number } | null;
  counts: {
    lectures: number;
    files: number;
    files_ready: number;
    files_processing: number;
    files_failed: number;
    passages: number;
    papers: number;
    attestations: number;
  };
  weeks: { first: number | null; last: number | null };
  active_graph_run: Run | null;
}

export interface Lecture {
  id: number;
  course_id: number;
  number: number;
  week: number;
  date: string | null;
  title: string;
  kind: "slides" | "notes" | "transcript" | "recording";
  ref_prefix: string;
  filename: string;
  status: "processing" | "ready" | "error";
  error: string;
  parser: string;
  warnings: string[];
  notes: string[];
  progress: string;
  unit_count: number;
  char_count: number;
  created_at: string;
  /** The recording to play, when this lecture file is a video or audio recording. */
  media: LectureMedia | null;
  /** The teacher's own transcript of that recording, when one was attached. */
  transcript_filename: string | null;
}

export interface LectureMedia {
  url: string;
  kind: "video" | "audio";
  duration_s: number | null;
}

export interface Passage {
  ref: string;
  label: string;
  source: "lecture" | "attested";
  lecture_no: number;
  week: number;
  locator: string;
  title: string;
  text: string;
  lecture_id: number | null;
  lecture_title?: string;
  filename?: string;
  similarity?: number | null;
  /** Seconds into the lecture recording, for timed transcript passages. */
  start_s?: number | null;
  end_s?: number | null;
  media?: LectureMedia | null;
}

export interface Attestation {
  id: number;
  kind: "verbal" | "prior";
  concept: string;
  week: number | null;
  note: string;
  ref: string | null;
  created_at: string;
}

export interface GraphNode {
  id: string;
  name: string;
  aliases: string[];
  summary: string;
  depth: "mentioned" | "introduced" | "developed";
  first_week: number | null;
  first_mention_week: number;
  lectures: number[];
  taught_in: number[];
  refs: string[];
}

export interface GraphEdge {
  from: string;
  to: string;
  basis: "stated" | "implied" | "domain";
  confidence: number;
  ref: string;
  direct: boolean;
}

export interface GraphPayload {
  status: Course["graph_status"];
  error: string;
  built_at: string | null;
  graph: {
    nodes: GraphNode[];
    edges: GraphEdge[];
    insights: {
      late_prerequisites: {
        prerequisite: string;
        prerequisite_week: number;
        concept: string;
        concept_week: number;
        basis: string;
      }[];
      mentioned_only: string[];
      cycle_edges_removed: number;
    };
    stats: { concepts: number; edges: number; lectures: number };
  } | null;
  lectures: { number: number; week: number; title: string }[];
  assessments: { id: number; title: string; week: number; type: string }[];
  active_run: Run | null;
  last_run: Run | null;
}

export interface Citation {
  ref: string;
  label: string;
  week: number;
  lecture_no: number;
  source: "lecture" | "attested";
  quote: string;
  quote_match: number;
  status: "verified" | "quote_mismatch" | "unknown_ref" | "out_of_window";
  support: "supported" | "partially_supported" | "not_supported" | "attested" | "unchecked";
  reason: string;
}

export type ConceptStatus =
  | "evidence_found"
  | "mentioned_only"
  | "no_evidence"
  | "assumed_prior"
  | "attested"
  | "taught_later";

export interface ConceptFinding {
  name: string;
  role: "core" | "prerequisite";
  why_needed: string;
  claimed_status: string;
  status: ConceptStatus;
  citations: Citation[];
  first_week: number | null;
  graph_node: string | null;
  origin: "coverage_agent" | "concept_graph" | "verifier_recheck";
  note: string;
}

export type CheckStatus = "pass" | "warn" | "fail" | "skipped";
export type Verdict = "pass" | "flag" | "fail" | "error";

export interface Check {
  key: "coverage" | "prerequisites" | "timing" | "grounding" | "bloom_clo";
  title: string;
  status: CheckStatus;
  summary: string;
  items: string[];
}

export interface AuditResult {
  question_id: number;
  label: string;
  text: string;
  context: string;
  attempt: number;
  origin: "original" | "fix" | "teacher_edit";
  verdict: Verdict;
  checks: Check[];
  topic: string;
  concepts: ConceptFinding[];
  answer: {
    answerable: "fully" | "partially" | "no";
    steps: { claim: string; citations: Citation[]; support: string; reason: string }[];
    missing: string[];
    support_score: number;
  };
  bloom: {
    level: string;
    rationale: string;
    confidence: number;
    runner_up: string;
    lexicon_level: string;
    lexicon_verb: string;
    clo_code: string;
    clo_fit: string;
    clo_rationale: string;
    clo_level: string;
    declared_clo: string;
    declared_bloom: string;
    needs_confirmation: boolean;
  };
  fix: { attempt: number; can_fix: boolean; change_summary: string; reason: string; citations: Citation[] } | null;
  notes: string[];
  error: string;
  seconds: number;
}

export interface Audit {
  id: number;
  run_id: number;
  attempt: number;
  origin: "original" | "fix" | "teacher_edit";
  text: string;
  verdict: Verdict;
  result: AuditResult & { error?: string };
  created_at: string;
  stale: boolean;
  assessment_week: number;
  /** The teacher turned this rewrite down; it is never suggested again until restored. */
  rejected: boolean;
}

export interface Question {
  id: number;
  position: number;
  label: string;
  context: string;
  text: string;
  marks: number | null;
  declared_clo: string;
  declared_bloom: string;
  source_match: number | null;
  review_status: "pending" | "approved";
  final_text: string;
  final_source: string;
  final_audit_id: number | null;
  teacher_note: string;
  reviewed_at: string | null;
  audits: Audit[];
  suggested_audit_id: number | null;
  effective_audit_id: number | null;
  /** Check result of the wording that goes into the paper: the approved one, else the original. */
  paper_verdict: Verdict | null;
  /** Failed as set; the approved wording passes. */
  fixed: boolean;
}

export interface PaperSummary {
  basis: "marks" | "questions";
  total: number;
  stated_total_marks: number | null;
  bloom: { level: string; weight: number; pct: number }[];
  bloom_unclassified_pct: number;
  lower_order_pct: number;
  higher_order_pct: number;
  clo: { code: string; plo: string; bloom_level: string; weight: number; pct: number }[];
  clo_unmapped_pct: number;
  checks: { key: string; title: string; status: CheckStatus; summary: string; items: string[] }[];
}

export interface PaperBrief {
  id: number;
  course_id: number;
  title: string;
  assessment_type: string;
  week: number;
  date: string | null;
  total_marks: number | null;
  filename: string;
  parsed_by: string;
  questions_confirmed: boolean;
  question_count: number;
  approved_count: number;
  /** Counted by the wording in the paper; a suggested fix counts once approved. */
  verdicts: { pass: number; flag: number; fail: number; error: number; unaudited: number; fixed: number };
  created_at: string;
  stale_count: number;
}

export interface Paper extends PaperBrief {
  stale_questions: string[];
  material_note: string;
  material_changed_at: string | null;
  instructions: string;
  raw_text: string;
  parse_warnings: string[];
  course: { id: number; code: string; title: string; graph_status: string; clos: CLO[] };
  questions: Question[];
  summary: PaperSummary;
  active_run: Run | null;
  last_run: Run | null;
  readiness: {
    llm: boolean;
    /** Paid Gemini tier confirmed (LECTRACE_GEMINI_PAID_TIER), or the sample course. */
    private_model: boolean;
    lectures_ready: number;
    lectures_in_window: number;
    lectures_processing: number;
    has_questions: boolean;
    has_clos: boolean;
  };
}

/** Before and after, per question: GET /api/papers/{id}/changes. */
export type ChangeOutcome = "passed" | "fixed" | "not_passed" | "not_checked";
export type AiStatus = "not_needed" | "accepted" | "edited" | "not_used" | "awaiting" | "rejected" | "no_fix" | "not_checked";

export interface QuestionChange {
  question_id: number;
  label: string;
  marks: number | null;
  context: string;
  outcome: ChangeOutcome;
  approved: boolean;
  changed: boolean;
  before_text: string;
  after_text: string;
  after_kind: "approved" | "suggested" | "unchanged";
  before_verdict: Verdict | "";
  after_verdict: Verdict | "";
  ai: AiStatus;
  ai_text: string;
  ai_verdict: Verdict | "";
  change_summary: string;
  teacher_note: string;
  notes: string[];
  diff: { op: "eq" | "del" | "ins"; text: string }[];
  checks: {
    key: string;
    title: string;
    before: CheckStatus | "";
    after: CheckStatus | "";
    change: "fixed" | "improved" | "still_open" | "new_issue" | "same" | "worse";
    before_summary: string;
    after_summary: string;
  }[];
}

export interface PaperChanges {
  paper_id: number;
  counts: Record<ChangeOutcome, number>;
  ai: Record<AiStatus, number>;
  changed: number;
  questions: QuestionChange[];
}

export const isActive = (r: Run | null | undefined) => !!r && (r.status === "queued" || r.status === "running");
