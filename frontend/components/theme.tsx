"use client";

import { Monitor, Moon, Sun } from "lucide-react";
import { useCallback, useEffect, useState, useSyncExternalStore } from "react";

export type ThemePref = "light" | "dark" | "system";
type Resolved = "light" | "dark";

const KEY = "lectrace-theme";
const DARK_QUERY = "(prefers-color-scheme: dark)";

/* Runs in <head> before the first paint, so a dark page never flashes white.
   Kept tiny and self-contained: it cannot import anything. */
export const THEME_SCRIPT = `(function(){try{var p=localStorage.getItem("${KEY}");if(p!=="light"&&p!=="dark")p="system";var d=p==="dark"||(p==="system"&&matchMedia("${DARK_QUERY}").matches);var r=document.documentElement;r.dataset.theme=d?"dark":"light";r.style.colorScheme=d?"dark":"light";}catch(e){}})();`;

function readPref(): ThemePref {
  try {
    const p = localStorage.getItem(KEY);
    return p === "light" || p === "dark" ? p : "system";
  } catch {
    return "system";
  }
}

function resolve(pref: ThemePref): Resolved {
  if (pref !== "system") return pref;
  return window.matchMedia(DARK_QUERY).matches ? "dark" : "light";
}

/** Swap the theme with every transition off, so colours change at once instead of smearing. */
function apply(next: Resolved) {
  const root = document.documentElement;
  if (root.dataset.theme === next) return;
  const off = document.createElement("style");
  off.textContent = "*,*::before,*::after{transition:none!important}";
  document.head.appendChild(off);
  root.dataset.theme = next;
  root.style.colorScheme = next;
  window.getComputedStyle(root).opacity; // force the style flush before transitions return
  requestAnimationFrame(() => requestAnimationFrame(() => off.remove()));
}

/* The resolved theme lives on <html data-theme>; components that paint on canvas read it here. */
function subscribe(cb: () => void) {
  const mo = new MutationObserver(cb);
  mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  return () => mo.disconnect();
}

export function useResolvedTheme(): Resolved {
  return useSyncExternalStore(
    subscribe,
    () => (document.documentElement.dataset.theme === "dark" ? "dark" : "light"),
    () => "light",
  );
}

export function useTheme() {
  const [pref, setPrefState] = useState<ThemePref>("system");

  useEffect(() => setPrefState(readPref()), []);

  // While on "system", follow the device as it changes (e.g. at sunset), and stay in step with other tabs.
  useEffect(() => {
    const mq = window.matchMedia(DARK_QUERY);
    const onDevice = () => readPref() === "system" && apply(resolve("system"));
    const onStorage = (e: StorageEvent) => {
      if (e.key !== KEY) return;
      const p = readPref();
      setPrefState(p);
      apply(resolve(p));
    };
    mq.addEventListener("change", onDevice);
    window.addEventListener("storage", onStorage);
    return () => {
      mq.removeEventListener("change", onDevice);
      window.removeEventListener("storage", onStorage);
    };
  }, []);

  const setPref = useCallback((p: ThemePref) => {
    try {
      if (p === "system") localStorage.removeItem(KEY);
      else localStorage.setItem(KEY, p);
    } catch {
      /* private mode: the choice lasts for this page only */
    }
    setPrefState(p);
    apply(resolve(p));
  }, []);

  return { pref, setPref };
}

const OPTIONS: { value: ThemePref; label: string; Icon: typeof Sun }[] = [
  { value: "light", label: "Light", Icon: Sun },
  { value: "dark", label: "Dark", Icon: Moon },
  { value: "system", label: "Match device", Icon: Monitor },
];

/** Light, dark, or follow the device. Arrow keys move between the three, as in any radio group. */
export function ThemeSwitch({ className = "" }: { className?: string }) {
  const { pref, setPref } = useTheme();

  function onKey(e: React.KeyboardEvent<HTMLDivElement>) {
    const i = OPTIONS.findIndex((o) => o.value === pref);
    const step = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const next = OPTIONS[(i + step + OPTIONS.length) % OPTIONS.length];
    setPref(next.value);
    (e.currentTarget.querySelector(`[data-value="${next.value}"]`) as HTMLButtonElement | null)?.focus();
  }

  return (
    <div className={`themeswitch ${className}`} role="radiogroup" aria-label="Colour theme" onKeyDown={onKey}>
      {OPTIONS.map(({ value, label, Icon }) => (
        <button key={value} type="button" role="radio" data-value={value} aria-checked={pref === value}
          tabIndex={pref === value ? 0 : -1} aria-label={label} title={label} onClick={() => setPref(value)}>
          <Icon size={15} strokeWidth={1.75} aria-hidden />
        </button>
      ))}
    </div>
  );
}
