"use client";

import DotGrid from "@/components/reactbits/DotGrid";
import { useResolvedTheme } from "@/components/theme";

/** React Bits DotGrid behind the hero: grey dots that lean away from the pointer and ripple on click. */
export function HeroField() {
  const dark = useResolvedTheme() === "dark";
  return (
    <div className="hero-field" aria-hidden>
      <DotGrid dotSize={3} gap={22} baseColor={dark ? "#3a3a3d" : "#d4d4d8"} activeColor={dark ? "#fafafa" : "#0a0a0a"} proximity={130} strength={0.9}
        shockRadius={260} shockStrength={4} swell={0.9} glow={0} fade={0} />
    </div>
  );
}
