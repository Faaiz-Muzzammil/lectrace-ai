"use client";

import { MotionConfig, motion } from "motion/react";

/** The hero headline, word by word out of a soft blur (the React Bits BlurText motion, kept as a real h1). */
export function HeroTitle({ lead, accent, id }: { lead: string; accent: string; id: string }) {
  const words = [...lead.split(" ").map((w) => ({ w, em: false })), ...accent.split(" ").map((w) => ({ w, em: true }))];
  return (
    <MotionConfig reducedMotion="user">
      <h1 id={id} aria-label={`${lead} ${accent}`}>
        {words.map(({ w, em }, i) => {
          const Tag = em ? motion.em : motion.span;
          return (
            <span key={i} className="hw" aria-hidden>
              <Tag
                initial={{ opacity: 0, filter: "blur(10px)", y: "0.25em" }}
                animate={{ opacity: 1, filter: "blur(0px)", y: 0 }}
                transition={{ duration: 0.8, delay: 0.15 + i * 0.07, ease: [0.16, 1, 0.3, 1] }}
                style={{ display: "inline-block" }}
              >
                {w}
              </Tag>{" "}
            </span>
          );
        })}
      </h1>
    </MotionConfig>
  );
}
