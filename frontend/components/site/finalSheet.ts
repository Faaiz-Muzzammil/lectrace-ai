// The sample final (backend/lectrace/sample/content.py, FINAL) drawn for the landing page.
// The red-pen marks are the four planted gaps, as a careful reviewer marks them (GOLD_FINAL).
// They show what the audit is built to find; run the audit on the sample to see its own findings.

import type { Sheet, SheetItem, SheetMark } from "@/components/paper/PaperSheet";

const pass: SheetMark = { verdict: "pass" };
const flag = (note: string): SheetMark => ({ verdict: "flag", note });

const part = (q: string, l: string, text: string, marks: number, clo: string, bloom: string, mark: SheetMark = pass): SheetItem => ({
  label: `(${l})`, key: `${q}(${l})`, text, marks, clo, bloom, mark,
});
const single = (q: string, text: string, marks: number, clo: string, bloom: string, mark: SheetMark = pass): SheetItem => ({
  label: q, key: q, text, marks, clo, bloom, mark,
});

export const FINAL_SHEET: Sheet = {
  institution: "National University of Sciences and Technology (NUST)",
  department: "School of Electrical Engineering and Computer Science (SEECS)",
  title: "End-Semester Exam",
  facts: [
    ["Course", "GAIE-801 Generative AI for Education"],
    ["Instructor", "Dr. Sohail Iqbal"],
    ["Teaching week", "18"],
    ["Time allowed", "3 hours"],
    ["Maximum marks", "40"],
    ["Term", "Fall 2026 · MS (ITL)"],
  ],
  instructions: [
    "There are six questions on this paper, in two parts. Attempt all questions.",
    "Marks, the course learning outcome (CLO) and the Bloom level are shown against every question.",
    "Be precise: vague answers such as \"AI helps students\" earn no marks, and invented facts lose marks.",
    "Time allowed: 3 hours. Closed book.",
  ],
  total: 40,
  sections: [
    {
      title: "Part A: Short questions (16 marks)",
      questions: [
        {
          label: "Q1", stem: "Answer each part briefly.", parts: true, items: [
            part("Q1", "a", "Compare content-based and collaborative filtering for recommending learning resources, and analyse which of the two suffers more from the cold-start problem.", 3, "CLO-1", "C4"),
            part("Q1", "b", "Using the EU AI Act's risk levels, classify a tool that grades admissions essays and a spell-checker, and analyse why the two are treated differently.", 3, "CLO-1", "C4"),
            part("Q1", "c", "List the five phases of the ADDIE model.", 2, "CLO-3", "C5",
              flag("Bloom level and CLO. A recall question (Remember) tagged CLO-3 at C5, Evaluate. Rewrite it to ask for a judgement, or retag it.")),
          ],
        },
        {
          label: "Q2", stem: "Answer both parts.", parts: true, items: [
            part("Q2", "a", "Following the rubric-based feedback workflow, design an AI feedback prompt for a Grade 10 persuasive essay that gives two strengths and two next steps without assigning a grade, and justify each design choice.", 4, "CLO-2", "C6"),
            part("Q2", "b", "Design a learning analytics dashboard that reports average quiz scores by class under differential privacy, and choose a privacy budget (epsilon) for it, with reasons.", 4, "CLO-2", "C6",
              flag("Coverage. No evidence of differential privacy in any of the 21 lectures.")),
          ],
        },
      ],
    },
    {
      title: "Part B: Long questions (24 marks)",
      questions: [
        { label: "Q3", parts: false, items: [single("Q3", "A university plans to flag first-year students as high, medium or low dropout risk. Evaluate the plan against the responsible AI checklist, and recommend what must be in place before an advisor contacts a flagged student.", 6, "CLO-3", "C5")] },
        {
          label: "Q4", parts: false, items: [
            single("Q4", "Using Gagne's nine events of instruction, design a 50-minute lesson that teaches Grade 9 teachers to write effective prompts, naming each event and the activity you would use for it.", 6, "CLO-2", "C6",
              flag("Coverage. Lecture 15 only names Gagne's nine events in a list of other models. No evidence they are taught.")),
          ],
        },
        {
          label: "Q5", parts: false, items: [
            single("Q5", "Using Bayes' theorem, update Bayesian Knowledge Tracing's estimate that a student has mastered a skill after one correct answer, given a prior mastery of 0.4, a guess rate of 0.2 and a slip rate of 0.1, and analyse what the result means for the student model.", 6, "CLO-1", "C4",
              flag("Prerequisites. Knowledge tracing is described in Week 5, but no evidence that Bayes' theorem is taught.")),
          ],
        },
        {
          label: "Q6", stem: "Answer both parts.", parts: true, items: [
            part("Q6", "a", "Compare how Finland, Estonia and South Korea introduced AI into schools, and evaluate which approach Pakistan should follow first.", 3, "CLO-3", "C5"),
            part("Q6", "b", "Design a first-90-days plan for introducing generative AI in a university department that follows NUST's GenAI guidelines, stating what information staff may put into AI tools.", 3, "CLO-2", "C6"),
          ],
        },
      ],
    },
  ],
};
