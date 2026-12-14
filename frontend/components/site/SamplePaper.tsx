"use client";

import { ChevronDown } from "lucide-react";
import { useState } from "react";
import { AnimatedBackground } from "@/components/kit/animated-background";
import { PaperSheet } from "@/components/paper/PaperSheet";
import { FINAL_SHEET } from "./finalSheet";

const VIEWS = [
  { id: "set", label: "Original exam" },
  { id: "marked", label: "With review notes" },
];

/** The sample final as a printed page, red-pen marks on or off, folded until asked. */
export function SamplePaper() {
  const [marked, setMarked] = useState(true);
  const [open, setOpen] = useState(false);
  return (
    <div className="sample-paper">
      <div className="sample-bar">
        <div className="seg" role="group" aria-label="What to show on the paper">
          <AnimatedBackground
            defaultValue={marked ? "marked" : "set"}
            onValueChange={(id) => id && setMarked(id === "marked")}
            className="rounded-[7px] bg-[var(--pen-green)]"
            transition={{ type: "spring", bounce: 0.12, duration: 0.4 }}
          >
            {VIEWS.map((v) => (
              <button key={v.id} type="button" data-id={v.id} aria-pressed={marked === (v.id === "marked")}>
                {v.label}
              </button>
            ))}
          </AnimatedBackground>
        </div>
        <p className="meta">Four problems added on purpose, marked in red: Q1(c), Q2(b), Q4 and Q5.</p>
      </div>
      <div className={`sheet-fold ${open ? "open" : ""}`} id="sample-final">
        {/* Folded, the cover's distribution table is skipped so the marked questions come first. */}
        <PaperSheet sheet={FINAL_SHEET} marked={marked} compact={!open} />
        {!open && (
          <div className="fold-cover">
            <button className="btn quiet" onClick={() => setOpen(true)} aria-controls="sample-final" aria-expanded={open}>
              <ChevronDown size={16} /> Show the whole exam
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
