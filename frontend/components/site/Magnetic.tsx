"use client";

import type { ReactNode } from "react";
import Magnet from "@/components/reactbits/Magnet";

/** React Bits Magnet: the main button leans a few pixels toward the pointer. */
export function Magnetic({ children }: { children: ReactNode }) {
  return (
    <Magnet padding={60} magnetStrength={4} maxOffset={8}>
      {children}
    </Magnet>
  );
}
