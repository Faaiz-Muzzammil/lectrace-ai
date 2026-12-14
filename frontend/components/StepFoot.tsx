"use client";

import { ArrowLeft, ArrowRight } from "lucide-react";
import Link from "next/link";

/** One way to move through any sequence in the app: the step before on the left, the step after on the right. */
export type StepLink = {
  label: string;
  /** A page to go to, or */
  href?: string;
  /** an action on this page. */
  onClick?: () => void;
  disabled?: boolean;
  /** Said beside a disabled link, so the teacher knows why. */
  hint?: string;
};

function Go({ to, dir, primary }: { to: StepLink; dir: "back" | "next"; primary: boolean }) {
  const cls = `btn ${primary ? "" : "quiet"}`;
  const body =
    dir === "back" ? (
      <>
        <ArrowLeft size={16} /> <span className="stepfoot-k">Back:</span> {to.label}
      </>
    ) : (
      <>
        <span className="stepfoot-k">Next:</span> {to.label} <ArrowRight size={16} />
      </>
    );
  if (to.href && !to.disabled)
    return (
      <Link href={to.href} className={cls}>
        {body}
      </Link>
    );
  return (
    <button type="button" className={cls} onClick={to.onClick} disabled={to.disabled}>
      {body}
    </button>
  );
}

export function StepFoot({ back, next, nextPrimary = true }: { back?: StepLink; next?: StepLink; nextPrimary?: boolean }) {
  if (!back && !next) return null;
  return (
    <nav className="stepfoot" aria-label="Steps">
      <div className="stepfoot-side">{back && <Go to={back} dir="back" primary={false} />}</div>
      <div className="stepfoot-side end">
        {next?.disabled && next.hint && <span className="meta stepfoot-hint">{next.hint}</span>}
        {next && <Go to={next} dir="next" primary={nextPrimary} />}
      </div>
    </nav>
  );
}
