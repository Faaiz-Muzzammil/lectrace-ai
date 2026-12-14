"use client";

import { AudioLines, FileText, Paperclip, Pencil, Plus, RotateCw, Search, Trash2, TriangleAlert, Upload, Video, X } from "lucide-react";
import { useRef, useState, type DragEvent, type FormEvent } from "react";
import useSWR, { useSWRConfig } from "swr";
import {
  API_URL,
  ApiError,
  api,
  clock,
  fetcher,
  uploadForm,
  type Attestation,
  type Course,
  type Health,
  type Lecture,
  type Passage,
} from "@/lib/api";
import { Confirm, Dialog, Drawer, Field, Note, Spinner, errorText, plural, usePassage, useToast } from "@/components/ui";
import { PlayPart, RecordingPlayer, type PlayerHandle } from "@/components/RecordingPlayer";

const UNIT: Record<Lecture["kind"], [string, string]> = {
  slides: ["slide", "slides"],
  notes: ["section of notes", "sections of notes"],
  transcript: ["transcript segment", "transcript segments"],
  recording: ["transcript segment", "transcript segments"],
};

// Used until the server says which formats it takes (matches the server's lists).
const RECORDING_TYPES = [".mp4", ".m4v", ".mov", ".webm", ".mpeg", ".mpg", ".avi", ".wmv", ".3gp", ".flv", ".mp3", ".m4a", ".wav", ".aac", ".ogg", ".flac", ".opus"];
const TRANSCRIPT_TYPES = [".vtt", ".srt", ".txt", ".md"];

type Staged = {
  key: number;
  file: File;
  number: string;
  week: string;
  kind: Lecture["kind"];
  title: string;
  error?: string;
  guessedWeek: boolean;
  /** The teacher's transcript of a recording, uploaded with it. */
  transcript?: File;
  /** Upload progress, 0 to 1, while this file is being sent. */
  sent?: number;
};

const extOf = (name: string) => (name.lastIndexOf(".") > 0 ? name.slice(name.lastIndexOf(".")).toLowerCase() : "");

/** "Lecture 4.en.vtt" and "Lecture 4.mp4" share the stem "lecture 4". */
function stem(name: string): string {
  const dot = name.lastIndexOf(".");
  return (dot > 0 ? name.slice(0, dot) : name).toLowerCase().replace(/\.[a-z]{2}(-[a-z]{2})?$/, "").trim();
}

// Formats that cannot be read, and what to save them as (matches the server's list).
export const LEGACY: Record<string, string> = {
  ".ppt": ".pptx", ".pps": ".pptx", ".pot": ".pptx", ".odp": ".pptx", ".key": ".pptx or .pdf",
  ".doc": ".docx", ".dot": ".docx", ".odt": ".docx", ".rtf": ".docx", ".pages": ".docx or .pdf",
};

function guess(file: File, nextNumber: number, recordingTypes: string[]): Omit<Staged, "key" | "file"> {
  const name = file.name;
  const ext = extOf(name);
  const lec = /(?:lecture|lec|l)[\s_.\-]*0*(\d{1,3})(?!\d)/i.exec(name);
  const wk = /(?:week|wk)[\s_.\-]*0*(\d{1,2})(?!\d)/i.exec(name);
  const number = lec ? Number(lec[1]) : nextNumber;
  const kind: Lecture["kind"] = recordingTypes.includes(ext)
    ? "recording"
    : ext === ".vtt" || ext === ".srt" || /transcript|caption|recording/i.test(name)
      ? "transcript"
      : /^\.(pptx|pptm|ppsx|ppsm|potx|potm)$/.test(ext) || (ext === ".pdf" && !/notes|handout/i.test(name))
        ? "slides"
        : "notes";
  return { number: String(number), week: wk ? wk[1] : String(number), kind, title: "", guessedWeek: !wk };
}

function UploadPanel({ course, health, lectures, onClose }: { course: Course; health?: Health; lectures: Lecture[]; onClose?: () => void }) {
  const [staged, setStaged] = useState<Staged[]>([]);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const transcriptInput = useRef<HTMLInputElement>(null);
  const attachTo = useRef<number | null>(null);
  const seq = useRef(0);
  const { mutate } = useSWRConfig();
  const toast = useToast();
  const recTypes = health?.limits.recording_types ?? RECORDING_TYPES;
  const trTypes = health?.limits.transcript_types ?? TRANSCRIPT_TYPES;
  const types = health?.limits.lecture_types ?? [".pptx", ".pdf", ".docx", ".txt", ".md", ".vtt", ".srt", ...RECORDING_TYPES];
  const docTypes = types.filter((t) => !recTypes.includes(t));
  const maxMb = health?.limits.max_upload_mb ?? 50;
  const maxMediaMb = health?.limits.max_media_upload_mb ?? maxMb;
  const maxWeek = health?.limits.max_week ?? 60;
  const hasModel = health?.llm.configured ?? true;
  const isRecording = (name: string) => recTypes.includes(extOf(name));

  function add(files: FileList | File[]) {
    const list = Array.from(files);
    // A transcript dropped with its recording (same name, e.g. lecture-4.mp4 and lecture-4.vtt) goes with it.
    const recordings = new Map(list.filter((f) => isRecording(f.name)).map((f) => [stem(f.name), f]));
    const pairedNew = new Map<File, File>();
    const pairedStaged = new Map<number, File>();
    const rest: File[] = [];
    for (const f of list) {
      if (trTypes.includes(extOf(f.name))) {
        const rec = recordings.get(stem(f.name));
        if (rec && !pairedNew.has(rec)) {
          pairedNew.set(rec, f);
          continue;
        }
        const waiting = staged.find((s) => s.kind === "recording" && !s.transcript && !pairedStaged.has(s.key) && stem(s.file.name) === stem(f.name));
        if (waiting) {
          pairedStaged.set(waiting.key, f);
          continue;
        }
      }
      rest.push(f);
    }

    let next = Math.max(0, ...lectures.map((l) => l.number), ...staged.map((s) => Number(s.number) || 0)) + 1;
    const fresh: Staged[] = [];
    for (const file of rest) {
      const ext = extOf(file.name);
      const g = guess(file, next, recTypes);
      const limit = isRecording(file.name) ? maxMediaMb : maxMb;
      let error: string | undefined;
      if (!types.includes(ext)) {
        const legacy = LEGACY[ext];
        error = legacy ? `${ext} files cannot be read. Open it and save it as ${legacy}.` : `${ext || "This type"} is not supported. Use ${types.join(", ")}.`;
      } else if (file.size > limit * 1024 * 1024) error = `Larger than the ${limit} MB limit.`;
      else if (file.size === 0) error = "The file is empty.";
      fresh.push({ key: ++seq.current, file, ...g, error, transcript: pairedNew.get(file) });
      if (Number(g.number) >= next) next = Number(g.number) + 1;
    }
    setStaged((s) => [...s.map((x) => (pairedStaged.has(x.key) ? { ...x, transcript: pairedStaged.get(x.key) } : x)), ...fresh]);
  }

  function patch(key: number, p: Partial<Staged>) {
    setStaged((s) => s.map((x) => (x.key === key ? { ...x, ...p } : x)));
  }

  function problem(s: Staged): string | undefined {
    if (s.error) return s.error;
    const n = Number(s.number);
    const w = Number(s.week);
    if (!Number.isInteger(n) || n < 1 || n > 200) return "Lecture number must be a whole number from 1 to 200.";
    if (!Number.isInteger(w) || w < 1 || w > maxWeek) return `Teaching week must be a whole number from 1 to ${maxWeek}.`;
    if (s.transcript && s.transcript.size > maxMb * 1024 * 1024) return `The transcript is larger than the ${maxMb} MB limit.`;
    if (s.transcript && s.transcript.size === 0) return "The transcript is empty.";
    if (s.kind === "recording" && !s.transcript && !hasModel)
      return "Attach the transcript. Without a Gemini API key the recording cannot be transcribed.";
    return undefined;
  }

  const ready = staged.filter((s) => !problem(s));

  async function upload(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    let ok = 0;
    for (const s of ready) {
      const body = new FormData();
      body.set("file", s.file);
      body.set("number", s.number);
      body.set("week", s.week);
      body.set("kind", s.kind);
      if (s.title.trim()) body.set("title", s.title.trim());
      if (s.kind === "recording" && s.transcript) body.set("transcript", s.transcript);
      try {
        patch(s.key, { sent: 0 });
        await uploadForm(`/api/courses/${course.id}/lectures`, body, (sent) => patch(s.key, { sent }));
        ok += 1;
        setStaged((cur) => cur.filter((x) => x.key !== s.key));
      } catch (err) {
        patch(s.key, { error: errorText(err), sent: undefined });
      }
    }
    setBusy(false);
    if (ok) toast.say(`${plural(ok, "file")} uploaded. Reading ${ok === 1 ? "it" : "them"} now.`);
    mutate(`/api/courses/${course.id}/lectures`);
    mutate(`/api/courses/${course.id}`);
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setOver(false);
    if (e.dataTransfer.files.length) add(e.dataTransfer.files);
  }

  return (
    <form onSubmit={upload} noValidate className="panel">
      <div className="row gap-12" style={{ justifyContent: "space-between", marginBottom: 6 }}>
        <h2>Add lectures</h2>
        {onClose && <button type="button" className="btn ghost sm" onClick={onClose}>Close</button>}
      </div>
      <p className="meta" style={{ marginBottom: 16 }}>
        Slides, notes, transcripts or class recordings. Drop a recording with its transcript and they stay together. Lectrace guesses
        the lecture number and week from each file name. Check them before you upload.
      </p>
      <button
        type="button"
        className={`drop ${over ? "over" : ""}`}
        onClick={() => input.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={onDrop}
      >
        <Upload size={20} aria-hidden style={{ marginBottom: 6 }} />
        <b>Drop files here, or choose files</b>
        <span style={{ display: "block" }}>
          {docTypes.join(" ")}, up to {maxMb} MB each
        </span>
        <span style={{ display: "block" }}>
          Video and audio {recTypes.join(" ")}, up to {maxMediaMb} MB
        </span>
      </button>
      <input
        ref={input}
        type="file"
        multiple
        accept={types.join(",")}
        className="sr-only"
        tabIndex={-1}
        onChange={(e) => {
          if (e.target.files) add(e.target.files);
          e.target.value = "";
        }}
      />
      <input
        ref={transcriptInput}
        type="file"
        accept={trTypes.join(",")}
        className="sr-only"
        tabIndex={-1}
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f && attachTo.current !== null) patch(attachTo.current, { transcript: f });
          attachTo.current = null;
          e.target.value = "";
        }}
      />

      {staged.length > 0 && (
        <div className="mt-16">
          {staged.map((s) => {
            const p = problem(s);
            const recording = s.kind === "recording";
            const Icon = !recording ? FileText : s.file.type.startsWith("audio/") ? AudioLines : Video;
            return (
              <div className="staged" key={s.key}>
                <div className="row gap-8" style={{ marginBottom: 10 }}>
                  <Icon size={16} aria-hidden style={{ flex: "none" }} />
                  <span className="grow" style={{ fontWeight: 600, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                    {s.file.name}
                  </span>
                  <button type="button" className="btn ghost icon sm" aria-label={`Remove ${s.file.name}`}
                    onClick={() => setStaged((cur) => cur.filter((x) => x.key !== s.key))}>
                    <X size={15} />
                  </button>
                </div>
                <div className="form-grid c3" style={{ gap: 10, display: s.error ? "none" : undefined }}>
                  <Field label="Lecture no." htmlFor={`n-${s.key}`}>
                    <input id={`n-${s.key}`} className="input sm" inputMode="numeric" value={s.number}
                      onChange={(e) => patch(s.key, { number: e.target.value.replace(/[^\d]/g, "") })} />
                  </Field>
                  <Field label="Teaching week" htmlFor={`w-${s.key}`}>
                    <input id={`w-${s.key}`} className="input sm" inputMode="numeric" value={s.week}
                      onChange={(e) => patch(s.key, { week: e.target.value.replace(/[^\d]/g, ""), guessedWeek: false })} />
                  </Field>
                  <Field label="Kind" htmlFor={`k-${s.key}`}>
                    {recording ? (
                      <select id={`k-${s.key}`} className="select sm" value="recording" disabled>
                        <option value="recording">Recording</option>
                      </select>
                    ) : (
                      <select id={`k-${s.key}`} className="select sm" value={s.kind}
                        onChange={(e) => patch(s.key, { kind: e.target.value as Lecture["kind"] })}>
                        <option value="slides">Slides</option>
                        <option value="notes">Notes</option>
                        <option value="transcript">Transcript</option>
                      </select>
                    )}
                  </Field>
                </div>
                {recording && !s.error && (
                  <div className="row gap-8 mt-8" style={{ flexWrap: "wrap", fontSize: 13.5 }}>
                    <Paperclip size={14} aria-hidden style={{ flex: "none" }} />
                    {s.transcript ? (
                      <>
                        <span className="grow" style={{ minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                          Transcript <b>{s.transcript.name}</b>. Its words are used as written.
                        </span>
                        <button type="button" className="btn ghost sm" disabled={busy} onClick={() => patch(s.key, { transcript: undefined })}>
                          Remove
                        </button>
                      </>
                    ) : (
                      <>
                        <span className="grow meta">
                          {hasModel ? "No transcript attached. Gemini will transcribe the recording." : "No transcript attached."}
                        </span>
                        <button type="button" className="btn quiet sm" disabled={busy}
                          onClick={() => {
                            attachTo.current = s.key;
                            transcriptInput.current?.click();
                          }}>
                          Attach transcript
                        </button>
                      </>
                    )}
                  </div>
                )}
                {s.sent !== undefined && (
                  <div className="upbar mt-8" role="progressbar" aria-label={`Uploading ${s.file.name}`}
                    aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(s.sent * 100)}>
                    <i style={{ transform: `scaleX(${s.sent})` }} />
                  </div>
                )}
                {p ? (
                  <p className="mt-8" style={{ fontSize: 13, fontWeight: 600 }} role="alert">
                    <TriangleAlert size={13} aria-hidden style={{ verticalAlign: -2, marginRight: 6 }} />
                    {p}
                  </p>
                ) : s.guessedWeek ? (
                  <p className="meta mt-8">The week is a guess from the lecture number. Check it.</p>
                ) : null}
              </div>
            );
          })}
          <button className="btn mt-16" disabled={busy || ready.length === 0}>
            {busy ? <Spinner /> : <Upload size={16} />}
            Upload {plural(ready.length, "file")}
          </button>
        </div>
      )}
    </form>
  );
}

function EditLecture({ lecture, onClose }: { lecture: Lecture; onClose: () => void }) {
  const [number, setNumber] = useState(String(lecture.number));
  const [week, setWeek] = useState(String(lecture.week));
  const [title, setTitle] = useState(lecture.title);
  const [date, setDate] = useState(lecture.date ?? "");
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { mutate } = useSWRConfig();
  const toast = useToast();

  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErrors({});
    try {
      await api(`/api/lectures/${lecture.id}`, {
        method: "PATCH",
        json: { number: Number(number), week: Number(week), title, date: date || null, clear_date: !date },
      });
      mutate(`/api/courses/${lecture.course_id}/lectures`);
      mutate(`/api/courses/${lecture.course_id}`);
      toast.say("Lecture updated.");
      onClose();
    } catch (err) {
      if (err instanceof ApiError && Object.keys(err.fields).length) setErrors(err.fields);
      else toast.fail(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog title="Edit lecture details" onClose={onClose}>
      <form onSubmit={save} className="stack gap-16 mt-16" noValidate>
        <p className="meta">{lecture.filename}</p>
        <div className="form-grid c2">
          <Field label="Lecture number" htmlFor="el-n" error={errors.number}>
            <input id="el-n" className="input" inputMode="numeric" value={number} aria-invalid={!!errors.number}
              onChange={(e) => setNumber(e.target.value.replace(/[^\d]/g, ""))} />
          </Field>
          <Field label="Teaching week" htmlFor="el-w" error={errors.week}>
            <input id="el-w" className="input" inputMode="numeric" value={week} aria-invalid={!!errors.week}
              onChange={(e) => setWeek(e.target.value.replace(/[^\d]/g, ""))} />
          </Field>
        </div>
        <Field label="Title" htmlFor="el-t" error={errors.title}>
          <input id="el-t" className="input" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} />
        </Field>
        <Field label="Date delivered" htmlFor="el-d" hint="Optional, for your records">
          <input id="el-d" className="input" type="date" value={date} onChange={(e) => setDate(e.target.value)} />
        </Field>
        {(Number(week) !== lecture.week || Number(number) !== lecture.number) && (
          <Note>Changing the week moves every file of this lecture. Changing the week or number marks the topic map as out of date. Earlier checks keep their old results until you run them again.</Note>
        )}
        <div className="dialog-actions">
          <button type="button" className="btn quiet" onClick={onClose} disabled={busy}>
            Cancel
          </button>
          <button className="btn" disabled={busy || !number || !week}>
            {busy && <Spinner />}
            Save
          </button>
        </div>
      </form>
    </Dialog>
  );
}

function PassageList({ lecture, onClose }: { lecture: Lecture; onClose: () => void }) {
  const { data, error } = useSWR<{ passages: Passage[] }>(`/api/lectures/${lecture.id}/passages`, fetcher);
  const player = useRef<PlayerHandle>(null);
  const [playing, setPlaying] = useState<string | null>(null);
  const media = lecture.media;
  const timed = (data?.passages ?? []).filter((p) => p.start_s != null);

  // The transcript follows the recording: the passage being played is marked, and kept in
  // view while the teacher is following along (it does not pull the list away from them).
  function follow(seconds: number) {
    let now: Passage | undefined;
    for (const p of timed) if ((p.start_s ?? 0) <= seconds) now = p;
    const ref = now?.ref ?? null;
    if (ref === playing) return;
    const was = playing ? document.getElementById(`pp-${playing}`) : null;
    const following = !was || isVisible(was);
    setPlaying(ref);
    if (ref && following) {
      const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      document.getElementById(`pp-${ref}`)?.scrollIntoView({ block: "nearest", behavior: reduce ? "auto" : "smooth" });
    }
  }

  const sub = !media
    ? `Week ${lecture.week}. This is the text Lectrace read from ${lecture.filename}.`
    : lecture.transcript_filename
      ? `Week ${lecture.week}. The text is your transcript, ${lecture.transcript_filename}. Play any passage to hear it in ${lecture.filename}.`
      : `Week ${lecture.week}. Transcribed by AI from ${lecture.filename}. Play any passage to check it against the recording.`;

  return (
    <Drawer title={`Lecture ${lecture.number}: ${lecture.title}`} sub={sub} onClose={onClose}>
      {media && (
        <div className="player-dock">
          <RecordingPlayer ref={player} media={media} onTime={follow} />
        </div>
      )}
      {error ? (
        <Note kind="flag">{errorText(error)}</Note>
      ) : !data ? (
        <Spinner />
      ) : (
        <div className="stack gap-24">
          {data.passages.map((p) => (
            <div key={p.ref} id={`pp-${p.ref}`} className={media ? `passage-row ${playing === p.ref ? "playing" : ""}` : undefined}>
              <div className="row gap-8" style={{ marginBottom: 6 }}>
                {media && p.start_s != null ? (
                  <PlayPart start={p.start_s} end={p.end_s} onPlay={() => player.current?.playFrom(p.start_s ?? 0)} />
                ) : (
                  <b style={{ fontSize: 14 }}>{p.locator}</b>
                )}
                <span className="mono faint">{p.ref}</span>
              </div>
              <div className="passage-text" style={{ fontSize: 15.5 }}>
                {p.text}
              </div>
            </div>
          ))}
        </div>
      )}
    </Drawer>
  );
}

function isVisible(el: HTMLElement): boolean {
  const box = el.getBoundingClientRect();
  return box.bottom > 0 && box.top < window.innerHeight;
}

function duration(seconds: number | null | undefined): string | null {
  if (!seconds) return null;
  return seconds < 60 ? `${seconds} s` : seconds < 3600 ? `${Math.round(seconds / 60)} min` : clock(seconds);
}

function LectureRow({ l, health }: { l: Lecture; health?: Health }) {
  const [edit, setEdit] = useState(false);
  const [view, setView] = useState(false);
  const [del, setDel] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const { mutate } = useSWRConfig();
  const toast = useToast();
  const refresh = () => {
    mutate(`/api/courses/${l.course_id}/lectures`);
    mutate(`/api/courses/${l.course_id}`);
  };

  return (
    <div className="lecfile">
      <div style={{ minWidth: 0 }}>
        {l.status === "ready" ? (
          <button className="name namebtn" title={l.media ? `Play ${l.filename} and read its transcript` : `Read the text of ${l.filename}`} onClick={() => setView(true)}>
            Lecture {l.number}
            {l.title ? `: ${l.title}` : ""}
          </button>
        ) : (
          <div className="name" title={l.filename}>
            Lecture {l.number}
            {l.title ? `: ${l.title}` : ""}
          </div>
        )}
        <div className="meta">
          {l.status === "processing" ? (
            <span className="row gap-8">
              <Spinner size={13} /> Reading {l.filename}
              {l.progress ? `. ${l.progress}` : ""}
              {health && !health.embedder.loaded ? " (first file also downloads the search model, about 130 MB)" : ""}
            </span>
          ) : l.status === "error" ? (
            <span>{l.filename}</span>
          ) : (
            <>
              {l.unit_count} {l.unit_count === 1 ? UNIT[l.kind][0] : UNIT[l.kind][1]}
              {l.media && duration(l.media.duration_s) ? ` · ${l.media.kind === "audio" ? "audio" : "video"}, ${duration(l.media.duration_s)}` : ""} ·{" "}
              <span className="mono" title={[l.filename, l.transcript_filename].filter(Boolean).join(" + ")}>
                {l.filename.split(".").pop()}
                {l.transcript_filename ? ` + ${l.transcript_filename.split(".").pop()}` : ""}
              </span>
            </>
          )}
        </div>
      </div>
      <div className="row gap-4 rowactions">
        {l.status === "error" && (
          <button
            className="btn ghost sm"
            disabled={retrying}
            onClick={async () => {
              setRetrying(true);
              try {
                await api(`/api/lectures/${l.id}/retry`, { method: "POST" });
                refresh();
              } catch (e) {
                toast.fail(e);
              } finally {
                setRetrying(false);
              }
            }}
          >
            <RotateCw size={14} /> Try again
          </button>
        )}
        {l.status !== "processing" && (
          <>
            <button className="btn ghost icon sm" aria-label={`Edit lecture ${l.number}`} onClick={() => setEdit(true)} disabled={l.status === "error"}>
              <Pencil size={15} />
            </button>
            <button className="btn ghost icon sm" aria-label={`Delete ${l.filename}`} onClick={() => setDel(true)}>
              <Trash2 size={15} />
            </button>
          </>
        )}
      </div>
      {l.status === "error" && (
        <div className="warns">
          <Note kind="flag">
            <b>This file could not be read.</b> {l.error}
          </Note>
        </div>
      )}
      {l.status === "ready" && l.warnings.length > 0 && (
        <div className="warns stack gap-8">
          {l.warnings.map((w, i) => (
            <Note key={i} kind="flag">
              {w}
            </Note>
          ))}
        </div>
      )}
      {l.status === "ready" && l.notes.length > 0 && (
        <ul className="lec-notes">
          {l.notes.map((n, i) => (
            <li key={i} className="meta">{n}</li>
          ))}
        </ul>
      )}
      {edit && <EditLecture lecture={l} onClose={() => setEdit(false)} />}
      {view && <PassageList lecture={l} onClose={() => setView(false)} />}
      {del && (
        <Confirm
          title="Delete this lecture file?"
          body={
            <>
              “{l.filename}”{l.transcript_filename ? `, its transcript “${l.transcript_filename}”,` : ""} and the{" "}
              {plural(l.unit_count, l.media ? UNIT.recording[0] : "slide or page", l.media ? UNIT.recording[1] : "slides and pages")} read
              from it will be removed. Results that pointed to it stay until you check again.
            </>
          }
          confirmLabel="Delete file"
          onClose={() => setDel(false)}
          onConfirm={async () => {
            try {
              await api(`/api/lectures/${l.id}`, { method: "DELETE" });
              refresh();
            } catch (e) {
              toast.fail(e);
            }
          }}
        />
      )}
    </div>
  );
}

function EvidenceSearch({ course }: { course: Course }) {
  const [q, setQ] = useState("");
  const [asked, setAsked] = useState("");
  const { data, error, isLoading } = useSWR<Passage[]>(
    asked ? `/api/courses/${course.id}/search?q=${encodeURIComponent(asked)}&k=6` : null,
    fetcher,
    { keepPreviousData: false },
  );
  const open = usePassage();
  return (
    <div>
      <form
        className="row gap-8"
        role="search"
        onSubmit={(e) => {
          e.preventDefault();
          if (q.trim().length >= 2) setAsked(q.trim());
        }}
      >
        <div className="grow" style={{ position: "relative" }}>
          <Search size={16} aria-hidden style={{ position: "absolute", left: 11, top: 11, color: "var(--muted)" }} />
          <input className="input" style={{ paddingLeft: 34 }} value={q} onChange={(e) => setQ(e.target.value)}
            placeholder="Search what the lectures say, e.g. knowledge tracing" aria-label="Search the lectures" maxLength={300} />
        </div>
        <button className="btn quiet" disabled={q.trim().length < 2}>
          Search
        </button>
        {asked && (
          <button type="button" className="btn ghost" onClick={() => { setAsked(""); setQ(""); }}>
            Clear
          </button>
        )}
      </form>
      {asked && (
        <div className="mt-12">
          {error ? (
            <Note kind="flag">{errorText(error)}</Note>
          ) : isLoading || !data ? (
            <Spinner />
          ) : data.length === 0 ? (
            <p className="meta">No passage in the uploaded lectures matches “{asked}”.</p>
          ) : (
            <ul className="rows" style={{ borderTop: "1px solid var(--line)" }}>
              {data.map((p) => (
                <li key={p.ref}>
                  <button className="rowlink" style={{ gridTemplateColumns: "150px minmax(0,1fr)", width: "100%", background: "none", border: 0, textAlign: "left", cursor: "pointer", padding: "12px 4px", alignItems: "start" }}
                    onClick={() => open({ courseId: course.id, ref: p.ref, quote: asked })}>
                    <span style={{ fontSize: 13, fontWeight: 600 }}>
                      {p.source === "attested" ? "Your note" : p.label}
                      <span className="meta" style={{ display: "block", fontWeight: 400 }}>Week {p.week}</span>
                    </span>
                    <span className="serif" style={{ fontSize: 15, display: "-webkit-box", WebkitLineClamp: 2, WebkitBoxOrient: "vertical", overflow: "hidden" }}>
                      {p.text}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

function Attestations({ course }: { course: Course }) {
  const key = `/api/courses/${course.id}/attestations`;
  const { data } = useSWR<Attestation[]>(key, fetcher);
  const { mutate } = useSWRConfig();
  const toast = useToast();
  const [kind, setKind] = useState<"verbal" | "prior">("verbal");
  const [concept, setConcept] = useState("");
  const [week, setWeek] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [prior, setPrior] = useState(course.assumed_prior);
  const [savingPrior, setSavingPrior] = useState(false);

  async function add(e: FormEvent) {
    e.preventDefault();
    const local: Record<string, string> = {};
    if (concept.trim().length < 2) local.concept = "Name the topic.";
    if (kind === "verbal" && !week) local.week = "Give the week it was covered.";
    setErrors(local);
    if (Object.keys(local).length) return;
    setBusy(true);
    try {
      await api(key, { method: "POST", json: { kind, concept, week: kind === "verbal" ? Number(week) : null, note } });
      setConcept("");
      setNote("");
      setWeek("");
      mutate(key);
      mutate(`/api/courses/${course.id}`);
      toast.say("Saved. Check the affected questions again to apply it.");
    } catch (err) {
      if (err instanceof ApiError && Object.keys(err.fields).length) setErrors(err.fields);
      else toast.fail(err);
    } finally {
      setBusy(false);
    }
  }

  async function remove(a: Attestation) {
    try {
      await api(`/api/attestations/${a.id}`, { method: "DELETE" });
      mutate(key);
      mutate(`/api/courses/${course.id}`);
    } catch (e) {
      toast.fail(e);
    }
  }

  async function savePrior() {
    setSavingPrior(true);
    try {
      await api(`/api/courses/${course.id}`, { method: "PATCH", json: { assumed_prior: prior } });
      mutate(`/api/courses/${course.id}`);
      toast.say("Saved what students already know.");
    } catch (e) {
      toast.fail(e);
    } finally {
      setSavingPrior(false);
    }
  }

  return (
    <details className="section fold" open={!!data && data.length > 0}>
      <summary>
        <span>
          <b>Taught something without slides?</b>
          <span className="meta">
            {data && data.length > 0 ? ` ${plural(data.length, "topic")} recorded.` : " Tell Lectrace, so it counts as taught."}
          </span>
        </span>
      </summary>
      <div className="split" style={{ marginTop: 20 }}>
        <div>
          <h3 style={{ marginBottom: 4 }}>Covered in class, or known from earlier courses</h3>
          {!data ? (
            <Spinner />
          ) : data.length === 0 ? (
            <p className="meta" style={{ padding: "12px 0" }}>
              Nothing recorded yet. You can also do this from a question that needs attention.
            </p>
          ) : (
            <ul className="rows">
              {data.map((a) => (
                <li key={a.id} className="row gap-12" style={{ padding: "12px 0" }}>
                  <div className="grow">
                    <b>{a.concept}</b>
                    <div className="meta">
                      {a.kind === "verbal" ? `Covered in class in Week ${a.week}` : "Students already know this"}
                      {a.note ? `. ${a.note}` : ""}
                    </div>
                  </div>
                  <button className="btn ghost icon sm" aria-label={`Remove ${a.concept}`} onClick={() => remove(a)}>
                    <Trash2 size={15} />
                  </button>
                </li>
              ))}
            </ul>
          )}
          <form onSubmit={add} className="stack gap-12 mt-16" noValidate>
            <div className="form-grid" style={{ gridTemplateColumns: "190px minmax(0,1fr) 96px", gap: 10 }}>
              <Field label="Kind" htmlFor="at-k">
                <select id="at-k" className="select" value={kind} onChange={(e) => setKind(e.target.value as "verbal" | "prior")}>
                  <option value="verbal">Covered in class</option>
                  <option value="prior">Students already know this</option>
                </select>
              </Field>
              <Field label="Topic" htmlFor="at-c" error={errors.concept}>
                <input id="at-c" className="input" value={concept} maxLength={200} aria-invalid={!!errors.concept}
                  onChange={(e) => setConcept(e.target.value)} placeholder="Bloom's two sigma problem" />
              </Field>
              <Field label="Week" htmlFor="at-w" error={errors.week}>
                <input id="at-w" className="input" inputMode="numeric" value={kind === "verbal" ? week : ""} disabled={kind !== "verbal"}
                  aria-invalid={!!errors.week} onChange={(e) => setWeek(e.target.value.replace(/[^\d]/g, ""))} />
              </Field>
            </div>
            <Field label="Note" htmlFor="at-n" hint="Optional. What was said, or which earlier course covers it." error={errors.note}>
              <input id="at-n" className="input" value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} />
            </Field>
            <div>
              <button className="btn quiet" disabled={busy}>
                {busy ? <Spinner /> : <Plus size={16} />}
                Record
              </button>
            </div>
          </form>
        </div>
        <div>
          <Field label="What students already know, in general" htmlFor="prior"
            hint="Lectrace will not report these as missing.">
            <textarea id="prior" className="textarea" rows={5} value={prior} maxLength={4000} onChange={(e) => setPrior(e.target.value)}
              placeholder="Programming fundamentals in Python. School-level algebra including logarithms." />
          </Field>
          <button className="btn quiet mt-12" onClick={savePrior} disabled={savingPrior || prior === course.assumed_prior}>
            {savingPrior && <Spinner />}
            Save
          </button>
        </div>
      </div>
    </details>
  );
}

export function LecturesTab({ course, health }: { course: Course; health?: Health }) {
  const { data: lectures, error } = useSWR<Lecture[]>(`/api/courses/${course.id}/lectures`, fetcher, {
    refreshInterval: (latest) => (latest?.some((l) => l.status === "processing") ? 1500 : 0),
  });
  const [adding, setAdding] = useState(false);

  if (error && !lectures) return <Note kind="flag">{errorText(error)}</Note>;
  if (!lectures) return <Spinner />;

  const byWeek = new Map<number, Lecture[]>();
  for (const l of lectures) byWeek.set(l.week, [...(byWeek.get(l.week) ?? []), l]);
  const lastWeek = Math.max(0, ...lectures.map((l) => l.week));
  const weeks = Array.from({ length: lastWeek }, (_, i) => i + 1);
  const empty = lectures.length === 0;

  return (
    <div className="stack gap-24">
      {empty || adding ? (
        <div style={{ maxWidth: 760 }}>
          <UploadPanel course={course} health={health} lectures={lectures} onClose={empty ? undefined : () => setAdding(false)} />
        </div>
      ) : (
        <div className="toolbar">
          <div className="grow" style={{ maxWidth: 620 }}>
            <EvidenceSearch course={course} />
          </div>
          <button className="btn" onClick={() => setAdding(true)}>
            <Plus size={16} /> Add lectures
          </button>
        </div>
      )}
      {!empty && (
        <div>
          <div className="weeks">
            {weeks.map((w) => {
              const items = (byWeek.get(w) ?? []).sort((a, b) => a.number - b.number || a.id - b.id);
              return (
                <div key={w} style={{ display: "contents" }}>
                  <div className="week-label">
                    Week
                    <b>{w}</b>
                  </div>
                  <div className={`week-body ${items.length ? "" : "gap"}`}>
                    {items.length === 0 ? <span className="meta week-none">Nothing uploaded for this week</span> : items.map((l) => <LectureRow key={l.id} l={l} health={health} />)}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}
      <Attestations course={course} />
    </div>
  );
}

export { API_URL };
