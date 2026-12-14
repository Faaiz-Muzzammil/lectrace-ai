import { useId } from "react";

/**
 * The Lectrace mark, the same as app/icon.svg and the README logo: a rounded square
 * with an "L" (the lecture timeline running to the exam) and a dashed ring (the
 * question being traced).
 *
 * The square takes the text colour, and the L and ring are cut out of it, so the
 * background shows through. That keeps the mark right on light and dark bands alike.
 */
export function Mark({ size = 22 }: { size?: number }) {
  const cut = `lectrace-mark-${useId().replace(/[^a-zA-Z0-9_-]/g, "")}`;
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden fill="none">
      <mask id={cut} maskUnits="userSpaceOnUse" x="0" y="0" width="32" height="32">
        <rect width="32" height="32" rx="7" fill="#fff" />
        <path d="M10 8v16h12" stroke="#000" strokeWidth="3.2" strokeLinecap="square" />
        <circle cx="22" cy="10" r="2.6" stroke="#000" strokeWidth="1.6" strokeDasharray="2 1.6" />
      </mask>
      <rect width="32" height="32" rx="7" fill="currentColor" mask={`url(#${cut})`} />
    </svg>
  );
}
