"use client";

import { ArrowRight } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { api } from "@/lib/api";
import { Spinner, useToast } from "@/components/ui";

/** Loads the real sample course through the API and opens it in the app. */
export function SampleButton({ quiet = false, label = "Try the sample course" }: { quiet?: boolean; label?: string }) {
  const router = useRouter();
  const toast = useToast();
  const [busy, setBusy] = useState(false);

  async function load() {
    setBusy(true);
    try {
      const r = await api<{ course_id: number }>("/api/sample", { method: "POST" });
      router.push(`/courses/${r.course_id}`);
    } catch (e) {
      toast.fail(e);
      setBusy(false);
    }
  }

  return (
    <button type="button" className={`btn ${quiet ? "quiet" : ""} lg`} onClick={load} disabled={busy}>
      {busy ? <Spinner /> : <ArrowRight size={16} aria-hidden />}
      {busy ? "Opening the sample course" : label}
    </button>
  );
}
