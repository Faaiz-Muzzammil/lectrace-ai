"use client";

import Link from "next/link";
import { AnimatedBackground } from "@/components/kit/animated-background";

const NAV = [
  { href: "/#how", label: "How it works" },
  { href: "/#trust", label: "Accuracy" },
  { href: "/#faq", label: "FAQ" },
  { href: "/guide", label: "Guide" },
];

/** Site links with one soft pill that glides to whichever link the pointer is on. */
export function SiteNav() {
  return (
    <nav className="sitenav" aria-label="Site">
      <AnimatedBackground
        className="rounded-full bg-[var(--plate-2)]"
        transition={{ type: "spring", bounce: 0.15, duration: 0.35 }}
        enableHover
      >
        {NAV.map((n) => (
          <Link key={n.href} href={n.href} data-id={n.href} className={n.href === "/guide" ? undefined : "max-[760px]:hidden"}>
            {n.label}
          </Link>
        ))}
      </AnimatedBackground>
    </nav>
  );
}
