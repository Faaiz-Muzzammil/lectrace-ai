"use client";

import { BookOpen, CircleHelp, FileCheck2, LayoutGrid, Library, Menu, Moon, Network, PanelLeftClose, PanelLeftOpen, Sun, Target, X } from "lucide-react";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { Suspense, createContext, useContext, useEffect, useState, type ReactNode } from "react";
import useSWR from "swr";
import { ThemeSwitch, useResolvedTheme } from "@/components/theme";
import { API_URL, IS_LOCAL_API, fetcher, type Course, type Health, type Paper, type PaperBrief } from "@/lib/api";
import { Mark } from "./Mark";
import { Dialog } from "./ui";

export function useHealth() {
  return useSWR<Health>("/api/health", fetcher, { refreshInterval: 20000, shouldRetryOnError: true, errorRetryInterval: 4000 });
}

/** True while the sidebar is folded to icons: links then carry their name as a tooltip. */
const Folded = createContext(false);
const FOLD_KEY = "lectrace.side.folded";

/** The tooltip a folded link needs. Expanded, the visible label is enough. */
function useTip(label: string) {
  return useContext(Folded) ? label : undefined;
}

/** The course, in the order a teacher works through it: set up the material, then check exams against it. */
export const COURSE_TABS = ["overview", "lectures", "outcomes", "graph", "papers"] as const;
export type CourseTab = (typeof COURSE_TABS)[number];
export const COURSE_TAB_LABEL: Record<CourseTab, string> = {
  overview: "Overview",
  lectures: "Lectures",
  outcomes: "Learning outcomes",
  graph: "Topic map",
  papers: "Exams",
};
export const courseTabHref = (courseId: number, t: CourseTab) =>
  t === "overview" ? `/courses/${courseId}` : `/courses/${courseId}?tab=${t}`;

/** Which course the current address belongs to, and where in it the teacher is. */
function useWhere() {
  const pathname = usePathname() ?? "";
  const search = useSearchParams();
  const courseMatch = /^\/courses\/(\d+)/.exec(pathname);
  const paperMatch = /^\/papers\/(\d+)/.exec(pathname);
  const paperId = paperMatch ? Number(paperMatch[1]) : null;
  // Same key as the exam page, so this costs no extra request.
  const { data: paper } = useSWR<Paper>(paperId ? `/api/papers/${paperId}` : null, fetcher);
  const courseId = courseMatch ? Number(courseMatch[1]) : paper ? paper.course.id : null;
  const asked = search.get("tab") as CourseTab | null;
  const tab: CourseTab | null = paperId ? "papers" : courseId ? (asked && COURSE_TABS.includes(asked) ? asked : "overview") : null;
  return { pathname, courseId, paperId, tab };
}

function CourseNav({ courseId, tab, paperId }: { courseId: number; tab: CourseTab | null; paperId: number | null }) {
  const folded = useContext(Folded);
  const { data: course } = useSWR<Course>(`/api/courses/${courseId}`, fetcher);
  const { data: papers } = useSWR<PaperBrief[]>(`/api/courses/${courseId}/papers`, fetcher);
  const href = (t: CourseTab) => courseTabHref(courseId, t);
  const icon: Record<CourseTab, typeof BookOpen> = { overview: LayoutGrid, lectures: BookOpen, outcomes: Target, graph: Network, papers: FileCheck2 };
  const count: Record<CourseTab, number | undefined> = {
    overview: undefined,
    lectures: course?.counts.lectures,
    outcomes: course?.clos.length,
    graph: course?.graph_stats?.concepts,
    papers: course?.counts.papers,
  };
  const items = COURSE_TABS.map((key) => ({ key, label: COURSE_TAB_LABEL[key], icon: icon[key], n: count[key] }));

  return (
    <div className="side-course">
      <p className="side-label">Course</p>
      <div className="side-coursename">
        <span className="side-code">{course?.code ?? " "}</span>
        <span className="side-title" title={course?.title}>{course?.title ?? "Loading course"}</span>
      </div>
      <ul className="side-list">
        {items.map((it) => {
          const here = tab === it.key && !(it.key === "papers" && paperId !== null);
          return (
            <li key={it.key}>
              <Link href={href(it.key)} className="side-link" aria-current={here ? "page" : undefined}
                data-within={it.key === "papers" && paperId !== null ? "" : undefined} title={folded ? it.label : undefined}>
                <it.icon size={17} strokeWidth={1.75} aria-hidden />
                <span className="grow">{it.label}</span>
                {it.n !== undefined && it.n > 0 && <span className="side-n">{it.n}</span>}
              </Link>
              {it.key === "papers" && papers && papers.length > 0 && (
                <ul className="side-sub">
                  {papers.map((p) => (
                    <li key={p.id}>
                      <Link href={`/papers/${p.id}`} className="side-link sub" aria-current={paperId === p.id ? "page" : undefined}>
                        <span className="grow">{p.title}</span>
                        {p.verdicts.fail > 0 && (
                          <span className="side-flag" title={`${p.verdicts.fail} need attention`}>
                            {p.verdicts.fail}
                            <span className="sr-only"> need attention</span>
                          </span>
                        )}
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function StatusButton() {
  const { data, error } = useHealth();
  const [open, setOpen] = useState(false);
  const offline = !!error && !data;
  const noKey = !!data && !data.llm.configured;
  const bad = offline || noKey;
  const word = offline ? (IS_LOCAL_API ? "Server not running" : "Server waking up") : noKey ? "AI key missing" : data ? "AI ready" : "Connecting";
  const tip = useTip(word);
  return (
    <>
      <button className={`side-status ${bad ? "off" : ""}`} onClick={() => setOpen(true)} aria-haspopup="dialog" title={tip}>
        <span className={`dot ${bad ? "hollow" : ""}`} aria-hidden />
        <span className="grow">{word}</span>
      </button>
      {open && (
        <Dialog
          title={offline ? (IS_LOCAL_API ? "The Lectrace server is not running" : "The demo server is waking up") : noKey ? "Add a Gemini API key" : "System status"}
          onClose={() => setOpen(false)}
          actions={<button className="btn" onClick={() => setOpen(false)}>Close</button>}
        >
          {offline ? (
            <div className="stack gap-12 muted">
              <p>
                The web app could not reach {IS_LOCAL_API ? <span className="mono">{API_URL}</span> : "the Lectrace server"}.
              </p>
              {IS_LOCAL_API ? (
                <p>
                  Open a terminal in the <span className="mono">backend</span> folder and run{" "}
                  <span className="mono">.venv\Scripts\python -m lectrace</span>. This page reconnects by itself.
                </p>
              ) : (
                <p>The demo server sleeps when nobody has used it for a while and takes about a minute to wake. This page reconnects by itself.</p>
              )}
            </div>
          ) : noKey ? (
            <div className="stack gap-12 muted">
              <p>
                Uploading lectures, searching them and editing exams all work without a key. Building the topic map and
                checking exams need the AI model.
              </p>
              <ol style={{ margin: 0, paddingLeft: 20 }} className="stack gap-8">
                <li>
                  Copy <span className="mono">backend/.env.example</span> to <span className="mono">backend/.env</span>.
                </li>
                <li>
                  Put your key after <span className="mono">GEMINI_API_KEY=</span>. Keys come from Google AI Studio.
                </li>
                <li>Restart the server. This indicator turns solid when the key is loaded.</li>
              </ol>
            </div>
          ) : data ? (
            <table className="table">
              <tbody>
                <tr>
                  <td className="muted">AI model</td>
                  <td>
                    {data.llm.provider} · <span className="mono">{data.llm.model}</span>
                  </td>
                </tr>
                <tr>
                  <td className="muted">Speed limit</td>
                  <td>{data.llm.requests_per_minute} AI requests per minute</td>
                </tr>
                <tr>
                  <td className="muted">Lecture search</td>
                  <td>
                    <span className="mono">{data.embedder.model}</span>, runs on this computer
                  </td>
                </tr>
                <tr>
                  <td className="muted">PDF reading</td>
                  <td>
                    {data.pdf.docling_installed ? "Text, plus scanned pages" : "Text only (scanned pages cannot be read)"}
                  </td>
                </tr>
                <tr>
                  <td className="muted">Suggested fixes</td>
                  <td>Up to {data.limits.max_fix_attempts} per question, then you decide</td>
                </tr>
                <tr>
                  <td className="muted">Version</td>
                  <td className="mono">{data.version}</td>
                </tr>
              </tbody>
            </table>
          ) : null}
        </Dialog>
      )}
    </>
  );
}

function SideNav() {
  const { pathname, courseId, paperId, tab } = useWhere();
  const tip = useTip("All courses");
  return (
    <nav className="side-nav" aria-label="App">
      <ul className="side-list">
        <li>
          <Link href="/courses" className="side-link" aria-current={pathname === "/courses" ? "page" : undefined} title={tip}>
            <Library size={17} strokeWidth={1.75} aria-hidden />
            <span className="grow">All courses</span>
          </Link>
        </li>
      </ul>
      {courseId !== null && <CourseNav courseId={courseId} tab={tab} paperId={paperId} />}
    </nav>
  );
}

/** The folded rail shows the theme as one icon; opening the drawer gives the full switch. */
function ThemeMini() {
  const dark = useResolvedTheme() === "dark";
  return (
    <button type="button" className="side-link side-theme-mini" title="Theme" aria-label="Theme: open the sidebar to change it">
      {dark ? <Moon size={17} strokeWidth={1.75} aria-hidden /> : <Sun size={17} strokeWidth={1.75} aria-hidden />}
    </button>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [folded, setFolded] = useState(false);
  // A new page closes the menu on narrow screens.
  useEffect(() => setOpen(false), [pathname]);
  // Escape closes the open menu too.
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);
  // The fold is the teacher's choice and holds across visits.
  useEffect(() => {
    try {
      setFolded(localStorage.getItem(FOLD_KEY) === "1");
    } catch {}
  }, []);

  function fold(next: boolean) {
    setFolded(next);
    try {
      localStorage.setItem(FOLD_KEY, next ? "1" : "0");
    } catch {}
  }

  // Ctrl+\ or Cmd+\ folds and unfolds, as in most editors.
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "\\" && (e.ctrlKey || e.metaKey) && !e.altKey) {
        e.preventDefault();
        setFolded((f) => {
          try {
            localStorage.setItem(FOLD_KEY, f ? "0" : "1");
          } catch {}
          return !f;
        });
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  function onRailClick(e: React.MouseEvent) {
    const t = e.target as Element;
    // On narrow screens any link closes the menu, including the course tabs, which share one path.
    if (open && t.closest("a")) setOpen(false);
    // Folded, a link just goes where it points and the rail stays as the teacher left it.
    // The controls that need room (status, theme) unfold it.
    if (!folded || t.closest(".side-fold") || t.closest("a") || !t.closest("button")) return;
    fold(false);
  }

  return (
    <Folded.Provider value={folded}>
      <div className={`appshell ${folded ? "folded" : ""}`}>
        <a href="#main" className="skip">Skip to content</a>
        <aside className={`side ${open ? "open" : ""}`} onClick={onRailClick}>
          <div className="side-top">
            <Link href="/" className="wordmark" aria-label="Lectrace AI home" title={folded ? "Lectrace AI home" : undefined}>
              <Mark />
              <span className="wordmark-text">
                Lectrace <span>AI</span>
              </span>
            </Link>
            <button className="btn ghost icon side-fold" onClick={() => fold(!folded)} aria-expanded={!folded}
              aria-controls="side-panel" aria-label={folded ? "Expand sidebar" : "Collapse sidebar"}
              title={folded ? "Expand sidebar (Ctrl+\\)" : "Collapse sidebar (Ctrl+\\)"}>
              {folded ? <PanelLeftOpen size={18} strokeWidth={1.75} /> : <PanelLeftClose size={18} strokeWidth={1.75} />}
            </button>
            <button className="btn ghost icon side-menu" onClick={() => setOpen(!open)} aria-expanded={open} aria-controls="side-panel"
              aria-label={open ? "Close menu" : "Open menu"}>
              {open ? <X size={18} /> : <Menu size={18} />}
            </button>
          </div>
          <div className="side-panel" id="side-panel">
            <Suspense fallback={null}>
              <SideNav />
            </Suspense>
            <div className="side-foot">
              <Link href="/guide" className="side-link" title={folded ? "How it works" : undefined}>
                <CircleHelp size={17} strokeWidth={1.75} aria-hidden />
                <span className="grow">How it works</span>
              </Link>
              <StatusButton />
              <div className="side-theme">
                <span>Theme</span>
                <ThemeSwitch />
              </div>
              <ThemeMini />
            </div>
          </div>
        </aside>
        <div id="main" className="appshell-main">{children}</div>
      </div>
    </Folded.Provider>
  );
}
