// The sample course (GAIE-801 Generative AI for Education, backend/lectrace/sample) drawn as a chart.
// Weeks and gaps come from the real sample: the mid-semester exam is sat in Week 9 (the break,
// after Lecture 13), Cohen's d and item response theory appear in no lecture, and virtual
// learning assistants (Jill Watson, the CS50 Duck) are first taught in Week 11.
// The board shows the first twelve weeks, which is where the midterm's story happens.
// This is a simplified reading of the audit for the landing page; the real audit also
// checks answerability, citations and Bloom level.

export type Depth = "developed" | "introduced" | "mentioned";

export interface Star {
  id: string;
  name: string;
  week: number | null; // null: in no lecture
  y: number;
  depth: Depth;
}

export const LECTURES: { week: number; title: string }[] = [
  { week: 1, title: "Intro, ML" },
  { week: 2, title: "Trends" },
  { week: 3, title: "NLP, CV" },
  { week: 4, title: "Tutoring" },
  { week: 5, title: "Analytics" },
  { week: 6, title: "Personal" },
  { week: 7, title: "Curriculum" },
  { week: 8, title: "Thinking" },
  { week: 9, title: "Break" },
  { week: 10, title: "Design" },
  { week: 11, title: "Chatbots" },
  { week: 12, title: "Feedback" },
];

export const STARS: Star[] = [
  { id: "gen", name: "Generative AI", week: 1, y: 150, depth: "developed" },
  { id: "ml", name: "Machine learning", week: 1, y: 300, depth: "introduced" },
  { id: "trends", name: "AI in schools, 2026", week: 2, y: 220, depth: "developed" },
  { id: "nlp", name: "NLP and LLMs", week: 3, y: 130, depth: "developed" },
  { id: "cv", name: "Computer vision", week: 3, y: 340, depth: "introduced" },
  { id: "its", name: "ITS components", week: 4, y: 170, depth: "developed" },
  { id: "vanlehn", name: "VanLehn effect sizes", week: 4, y: 300, depth: "developed" },
  { id: "edm", name: "EDM categories", week: 5, y: 130, depth: "developed" },
  { id: "la", name: "Learning analytics", week: 5, y: 260, depth: "developed" },
  { id: "personal", name: "Personalization loop", week: 6, y: 200, depth: "developed" },
  { id: "recsys", name: "Recommenders", week: 6, y: 330, depth: "introduced" },
  { id: "curriculum", name: "Curriculum levers", week: 7, y: 150, depth: "developed" },
  { id: "bastani", name: "GPT Tutor trial", week: 7, y: 285, depth: "developed" },
  { id: "crit", name: "Critical thinking", week: 8, y: 225, depth: "developed" },
  { id: "design", name: "Instructional design", week: 10, y: 140, depth: "developed" },
  { id: "prompt", name: "Prompting", week: 10, y: 300, depth: "introduced" },
  { id: "vla", name: "Virtual assistants", week: 11, y: 205, depth: "developed" },
  { id: "feedback", name: "AI feedback", week: 12, y: 300, depth: "developed" },
  { id: "cohen", name: "Cohen's d", week: null, y: 300, depth: "developed" },
  { id: "irt", name: "Item response theory", week: null, y: 120, depth: "developed" },
];

/** Prerequisite lines, prerequisite first. */
export const LINKS: [string, string][] = [
  ["ml", "gen"],
  ["ml", "nlp"],
  ["ml", "cv"],
  ["gen", "trends"],
  ["its", "vanlehn"],
  ["edm", "la"],
  ["la", "personal"],
  ["personal", "recsys"],
  ["bastani", "curriculum"],
  ["curriculum", "crit"],
  ["design", "feedback"],
  ["prompt", "feedback"],
  ["nlp", "vla"],
  ["prompt", "vla"],
  ["vanlehn", "cohen"],
  ["la", "irt"],
];

export interface Question {
  label: string;
  marks: number;
  topic: string;
  text: string;
  needs: string[];
}

export const QUESTIONS: Question[] = [
  { label: "Q1", marks: 5, topic: "The four components of an ITS", needs: ["its"],
    text: "Analyse how the four components of an intelligent tutoring system work together when a student working in MATHia asks for a hint." },
  { label: "Q2", marks: 5, topic: "Unrestricted GPT or GPT Tutor", needs: ["bastani"],
    text: "Bastani et al. found that an unrestricted chatbot lowered later exam scores while a hint-giving GPT Tutor avoided the drop. Evaluate what this implies." },
  { label: "Q3", marks: 5, topic: "An early warning system", needs: ["edm", "la"],
    text: "Analyse which category of educational data mining an early warning system uses, and which type of learning analytics its flag represents." },
  { label: "Q4", marks: 5, topic: "Effect size, by Cohen's d", needs: ["vanlehn", "cohen"],
    text: "Using Cohen's d with a pooled standard deviation, calculate a class's effect size and compare it with VanLehn's figures." },
  { label: "Q5", marks: 5, topic: "A virtual learning assistant", needs: ["vla"],
    text: "Design a virtual learning assistant for this course, using the Jill Watson and CS50 Duck cases." },
  { label: "Q6", marks: 5, topic: "Item response theory", needs: ["irt"],
    text: "Evaluate whether item response theory gives a fairer estimate of ability than raw percentage scores, using the three-parameter logistic model." },
];

export type Verdict = "pass" | "note" | "flag";

export function judge(q: Question, examWeek: number): { verdict: Verdict; reason: string } {
  const stars = q.needs.map((id) => STARS.find((s) => s.id === id)!);
  const missing = stars.filter((s) => s.week === null);
  if (missing.length) return { verdict: "flag", reason: `No evidence of ${missing[0].name} in any lecture` };
  const late = stars.filter((s) => s.week! > examWeek);
  if (late.length) {
    const s = late.sort((a, b) => b.week! - a.week!)[0];
    return { verdict: "flag", reason: `No evidence of ${s.name} before Week ${s.week}` };
  }
  const weeks = Array.from(new Set(stars.map((s) => s.week!))).sort((a, b) => a - b);
  if (weeks.includes(examWeek)) return { verdict: "note", reason: `Only taught in the week of the exam` };
  return { verdict: "pass", reason: `Taught in Week ${weeks.join(" and ")}` };
}
