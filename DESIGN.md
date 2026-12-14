---
version: alpha
name: Lectrace AI
description: Every question, traced to the lecture. Premium black and white - pure #000 and #fff in alternating bands, greys for hierarchy, hairlines for structure - with one functional red reserved for questions that need attention.

colors:
  white: "#ffffff"
  recessed: "#fafafa"
  hover: "#f4f4f4"
  hairline: "#ebebeb"
  hairline-strong: "#d4d4d4"
  black: "#000000"
  ink-2: "#262626"
  muted: "#5e5e5e"
  faint: "#737373"
  red: "#c43e16"
  red-wash: "#fbefeb"
  dark-ground: "#000000"
  dark-sheet: "#0c0c0c"
  dark-hover: "#171717"
  dark-hairline: "#1f1f1f"
  dark-hairline-strong: "#333333"
  dark-muted: "#a3a3a3"
  dark-faint: "#8f8f8f"
  dark-red: "#ff7a52"

typography:
  display:
    fontFamily: "Funnel Display"
    fontSize: "clamp(44px, 6.6vw, 88px)"
    fontWeight: 500
    lineHeight: 0.98
    letterSpacing: "-0.04em"
  headline:
    fontFamily: "Funnel Display"
    fontSize: "clamp(30px, 3.6vw, 48px)"
    fontWeight: 500
    lineHeight: 1.04
    letterSpacing: "-0.035em"
  body:
    fontFamily: "Funnel Sans"
    fontSize: "15-17px"
    fontWeight: 400
    lineHeight: 1.55
  paper:
    fontFamily: "Newsreader"
    fontSize: "19-20px"
    fontWeight: 400
    lineHeight: 1.45
  coordinate:
    fontFamily: "DM Mono"
    fontSize: "11.5-13px"
    fontWeight: 400

rounded:
  sm: "6px"
  md: "10px"
  lg: "16px"
  pill: "999px"
---

# Design System: Lectrace AI

## Overview

**Premium black and white.** True black and true white, alternating section by section, with
greys for hierarchy and 1px hairlines for structure. The landing page opens on a black hero: a
white headline, a slow white aurora behind it, and the white product window (the sample course
plotted by teaching week, with a draggable red exam line) floating on the black. Sections then
alternate white and black down to a black footer. The app (Operate mode) is white with black
actions.

History: replaced the dark "Observatory Atlas", then "Clean Ledger" monochrome, then the
"Marking pens" colour pass, all at the user's request. On 2026-12-02 the user asked for "black
and white, but premium", and for plain wording throughout.

## Colors

- **Black `#000` and white `#fff`** carry everything: text, the one filled action per view,
  passed results (filled disc), the selected tab, completed steps, decided chips.
- **Greys:** muted `#5e5e5e` (6.6:1 on white), faint `#737373` (4.7:1); on black `#a3a3a3`
  (8.9:1) and `#8f8f8f` (6.6:1). Hairlines `#ebebeb` / `#1f1f1f`.
- **Red, the one functional exception:** `#c43e16` on white (5.2:1), `#ff7a52` on black (7.6:1).
  Only for questions that need attention: topics not found in the lectures, taught after the
  exam, the exam line. Always with a dashed stroke and a word. Never decoration, never a button.
- No tinted near-blacks (a generated-page tell): black is `#000`.

### Theme scopes
`frontend/app/globals.css` declares light primitives on `:root, .theme-light`, dark primitives
on `.theme-dark`, and one alias layer on all three, so every derived token recomputes inside a
scope. Put `.theme-dark` on a section to turn it black; put `.theme-light` on a sheet inside it
(the hero's product window) to keep that sheet white. Old role names (`--pen-green`,
`--highlight`, `--forest`, `--lamp`) still exist and resolve to black, white or red.

## Typography

Funnel Display for headlines (weight 500, tracking no tighter than -0.04em), Funnel Sans for the
interface, Newsreader for exam wording and topic names (italic), DM Mono only for weeks, file
types and commands. The pairing was dealt by taste-skill for a software page. No eyebrow labels,
no gradient text.

## Writing

Plain words a tired teacher understands on the first read. One vocabulary everywhere:

| Say | Not |
|---|---|
| check, run the check | audit |
| needs attention | flagged |
| not checked | not audited |
| topic, topic map | concept, concept graph |
| background knowledge | prerequisites |
| covered in class / students already know this | attestation, covered verbally, assumed prior knowledge |
| AI helpers (topic mapper, coverage checker, test answerer, fact checker, level checker, rewriter) | agents, Verifier, Fix agent |
| slide or page, reference | passage, citation |
| exam week, exam | assessment week, paper sat in |
| AI request | model call |
| outcomes spreadsheet | OBE sheet |

Teachers' own terms stay but are explained once: Bloom level ("how demanding the question is"),
CLO and PLO ("learning outcomes"), OBE. Careful claims stay careful: "not found in your
lectures", never "not taught". Check titles from the backend are shown through a plain-word map
in `QuestionSheet.tsx`; the backend summaries in `pipeline/judge.py` use the same vocabulary.

## Layout

Content width 1280px, gutter `clamp(20px, 4vw, 56px)`.

**The app (2026-12-13):** a 252px light sidebar holds the teacher's place: All courses, then the
open course with its sections (Overview, Exams with each exam nested under it, Lectures, Learning
outcomes, Topic map), and "How it works" plus the AI status at the foot. Below 900px it folds into a
top bar with a menu. A course opens on **Overview**: one black "Next step" panel with the single
filled action, exam cards (a result bar per exam), and a course-material checklist. Section pages
name themselves in the h1 (34px), keep add-forms closed behind one button until needed, and hide
row edit/delete until hover or focus on pointer devices. The exam review folds its summary rail
above the questions when the main column is under 980px (container query). Bands alternate white and black, 80-136px
vertical padding. Hero: centred headline, subtitle and two actions, then the product window.
Breakpoints at 1100px and 760px; under 380px the header drops its arrow icon.

## Elevation & Depth

Cards are sheets with a hairline and no shadow. The product window and overlays use a layered
neutral shadow over `border: 1px solid transparent` (forced-colours keeps an edge).

## Components

- **Buttons:** primary is a solid black slab (white on black bands); quiet is an outline. One
  filled action per view.
- **Results:** filled disc = passed; open ring = passed with a note; dashed red ring = needs
  attention; stipple = not checked; solid chip = decided by the teacher.
- **PenCard** (React Bits SpotlightCard): a pointer spotlight, red on the gap cards, black on
  the accuracy cards. **Spark** (React Bits ClickSpark): white and grey sparks on the main button.
- **Product window:** anime.js entrance, Motion Primitives sliding numbers, a Bklit result ring.
- **Terminal** (Watermelon UI): real command and output only.

## Motion

One authored moment: the headline blurs in word by word, the red underline draws under "have
not been taught yet", the aurora fades up (paused off-screen, still under reduced motion, with a
CSS glow as its fallback), and the chart builds week by week. Interaction motion: the nav pill,
spotlights, sparks, button arrows that lean 2px. Hover-only effects sit behind `@media (hover: hover)`.

Below the hero, at most one small scroll moment per section, played once (2026-12-04, "lively
but don't overdo it"): the gap cards rise and each dependency line draws to the missing topic,
the sample exam's problem rows step in, the helpers' hairlines draw across, and the privacy dot
travels only once seen. `SiteMotion.tsx` + `data-reveal`; budget and rules in the
`lectrace-motion` skill.

## Do's and Don'ts

- Do keep red for questions that need attention, dashed and labelled.
- Do write in the vocabulary table above.
- Don't add a second colour, a tinted black, or decoration that carries no meaning.
- Don't put two filled actions in one view.

## Known Gaps

- Results saved before 2026-12-02 keep their old summary wording until the exam is checked again
  (checking an unchanged exam again uses saved AI answers and costs nothing).
- No dark appearance for the app itself.
- The impeccable surface brief still describes the retired Observatory Atlas world.
- taste-skill's finish gate reports structural findings tied to its own starter kit (single
  `.wrap`, one section per screen, a picture in every section, 7:1 body contrast) that this
  Next.js site does not follow.
