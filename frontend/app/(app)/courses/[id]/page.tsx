"use client";

import { Trash2 } from "lucide-react";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import useSWR from "swr";
import { api, fetcher, type Course } from "@/lib/api";
import { COURSE_TABS, COURSE_TAB_LABEL, courseTabHref, useHealth, type CourseTab } from "@/components/AppShell";
import { StepFoot } from "@/components/StepFoot";
import { GraphTab } from "@/components/course/GraphTab";
import { LecturesTab } from "@/components/course/LecturesTab";
import { OutcomesTab } from "@/components/course/OutcomesTab";
import { OverviewTab } from "@/components/course/OverviewTab";
import { PapersTab } from "@/components/course/PapersTab";
import { Confirm, Dots, Note, errorText, plural, useToast } from "@/components/ui";

const HEAD: Record<Exclude<CourseTab, "overview">, [string, string]> = {
  papers: ["Exams", "Add a draft exam, check it against your lectures, then review each question."],
  lectures: ["Lectures", "One file per lecture, with the week you taught it. The week decides what counts as taught before each exam."],
  outcomes: ["Learning outcomes", "What students should be able to do, and the rules your department sets for every exam."],
  graph: ["Topic map", "Every topic in your lectures, placed in the week it was first taught."],
};

function CoursePage() {
  const params = useParams<{ id: string }>();
  const id = Number(params.id);
  const router = useRouter();
  const search = useSearchParams();
  const toast = useToast();
  const { data: health } = useHealth();
  const [del, setDel] = useState(false);
  const { data: course, error } = useSWR<Course>(Number.isInteger(id) ? `/api/courses/${id}` : null, fetcher, {
    refreshInterval: (c) => (c && (c.counts.files_processing > 0 || c.graph_status === "building") ? 2000 : 0),
  });

  const requested = search.get("tab") as CourseTab | null;
  const tab: CourseTab = requested && COURSE_TABS.includes(requested) ? requested : "overview";
  // The tabs run in the sidebar's order; each one hands on to the next, the overview has its own next step.
  const at = COURSE_TABS.indexOf(tab);
  const before = at > 0 ? COURSE_TABS[at - 1] : null;
  const after = at > 0 && at < COURSE_TABS.length - 1 ? COURSE_TABS[at + 1] : null;

  if (!Number.isInteger(id) || (error && !course)) {
    return (
      <main className="page">
        <Note kind="flag">{Number.isInteger(id) ? errorText(error) : "This course address is not valid."}</Note>
      </main>
    );
  }
  if (!course) {
    return (
      <main className="page" aria-busy="true">
        <div className="skel" style={{ width: 320, height: 30 }} />
        <div className="skel mt-16" style={{ width: 200 }} />
      </main>
    );
  }

  return (
    <main className="page" key={tab}>
      <div className="page-head">
        {tab === "overview" ? (
          <div style={{ minWidth: 0 }}>
            <h1>{course.title}</h1>
            <div className="meta-line">
              <Dots items={[course.code, course.term]} />
              {course.is_sample && <span className="tag">Sample</span>}
            </div>
          </div>
        ) : (
          <div style={{ minWidth: 0 }}>
            <h1>{HEAD[tab][0]}</h1>
            <p className="sub">{HEAD[tab][1]}</p>
          </div>
        )}
      </div>

      {tab === "overview" && <OverviewTab course={course} />}
      {tab === "papers" && <PapersTab course={course} health={health} startAdding={search.get("add") === "1"} />}
      {tab === "lectures" && <LecturesTab course={course} health={health} />}
      {tab === "outcomes" && <OutcomesTab course={course} />}
      {tab === "graph" && <GraphTab course={course} health={health} />}

      {tab !== "overview" && (
        <StepFoot nextPrimary={false}
          back={before ? { label: COURSE_TAB_LABEL[before], href: courseTabHref(course.id, before) } : undefined}
          next={after ? { label: COURSE_TAB_LABEL[after], href: courseTabHref(course.id, after) } : undefined} />
      )}

      {tab === "overview" && (
        <div className="page-foot">
          <button className="btn ghost sm danger-quiet" onClick={() => setDel(true)}>
            <Trash2 size={15} /> Delete this course
          </button>
        </div>
      )}

      {del && (
        <Confirm
          title="Delete this course?"
          body={
            <>
              “{course.title}”, its {plural(course.counts.files, "lecture file")}, {plural(course.counts.papers, "exam")} and all results
              will be removed. This cannot be undone.
            </>
          }
          confirmLabel="Delete course"
          onClose={() => setDel(false)}
          onConfirm={async () => {
            try {
              await api(`/api/courses/${course.id}`, { method: "DELETE" });
              router.push("/courses");
            } catch (e) {
              toast.fail(e);
            }
          }}
        />
      )}
    </main>
  );
}

export default function Page() {
  return (
    <Suspense fallback={<main className="page" aria-busy="true" />}>
      <CoursePage />
    </Suspense>
  );
}
