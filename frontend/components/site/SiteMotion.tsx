"use client";

import { usePathname } from "next/navigation";
import { useLayoutEffect } from "react";

/**
 * Scroll moments for the public site. Marks each `[data-reveal]` block with `data-in` the first
 * time it scrolls into view, and gives its children an index (`--i`) for staggering. site.css
 * ("scroll moments") owns every animation.
 *
 * Fail-safe: the hidden "before" states only apply once `html.motion-ready` is set here, so with
 * no script nothing is hidden. Blocks already on screen when this runs are marked at once, so
 * nothing visible blinks out and back. Reduced motion never sees a hidden state (CSS media query).
 *
 * Also marks each `[data-loop]` block with `data-offscreen` while it is out of view, so its
 * looping animations stop costing frames during scroll.
 */
export function SiteMotion() {
  const pathname = usePathname();

  useLayoutEffect(() => {
    const blocks = [...document.querySelectorAll<HTMLElement>("[data-reveal]:not([data-in])")];
    const io = new IntersectionObserver(
      (entries) => {
        for (const e of entries) {
          if (!e.isIntersecting) continue;
          (e.target as HTMLElement).dataset.in = "";
          io.unobserve(e.target);
        }
      },
      { rootMargin: "0px 0px -12% 0px" },
    );

    const vh = window.innerHeight;
    for (const el of blocks) {
      [...el.children].forEach((c, i) => (c as HTMLElement).style.setProperty("--i", String(i)));
      const r = el.getBoundingClientRect();
      if (r.top < vh && r.bottom > 0) el.dataset.in = "";
      else io.observe(el);
    }
    document.documentElement.classList.add("motion-ready");

    const loops = new IntersectionObserver((entries) => {
      for (const e of entries) (e.target as HTMLElement).toggleAttribute("data-offscreen", !e.isIntersecting);
    });
    document.querySelectorAll("[data-loop]").forEach((el) => loops.observe(el));

    return () => {
      io.disconnect();
      loops.disconnect();
    };
  }, [pathname]);

  return null;
}
