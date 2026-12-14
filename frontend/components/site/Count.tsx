"use client";

import CountUp from "@/components/reactbits/CountUp";

/** React Bits CountUp, rolling once when the number scrolls into view. */
export function Count({ to, from = 0, down = false }: { to: number; from?: number; down?: boolean }) {
  return <CountUp to={down ? from : to} from={down ? to : from} direction={down ? "down" : "up"} duration={1.4} mode="roll" trigger="view" />;
}
