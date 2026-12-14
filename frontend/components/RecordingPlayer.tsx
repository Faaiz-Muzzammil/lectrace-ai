"use client";

import { Play } from "lucide-react";
import { useImperativeHandle, useRef, useState, type Ref } from "react";
import { clock, mediaSrc, type LectureMedia } from "@/lib/api";

export type PlayerHandle = {
  /** Seek to `start` and play; with `end`, stop there (a cited part, not the rest of the lecture). */
  playFrom: (start: number, end?: number | null) => void;
};

/**
 * A lecture recording. Opens at `start` when given, reports the playing time through
 * `onTime` so a transcript can follow it, and stops at the end of a part played with playFrom.
 */
export function RecordingPlayer({
  media,
  start,
  onTime,
  ref,
}: {
  media: LectureMedia;
  start?: number | null;
  onTime?: (seconds: number) => void;
  ref?: Ref<PlayerHandle>;
}) {
  const el = useRef<HTMLVideoElement & HTMLAudioElement>(null);
  const stopAt = useRef<number | null>(null);
  const [failed, setFailed] = useState(false);

  useImperativeHandle(ref, () => ({
    playFrom(from, end) {
      const m = el.current;
      if (!m) return;
      stopAt.current = end ?? null;
      m.currentTime = from;
      void m.play().catch(() => {});
    },
  }));

  if (failed) {
    return (
      <p className="meta player-failed">
        This browser cannot play the recording. The transcript can still be read and cited. Converting the file to MP4 (video) or MP3
        (audio) lets it play here.
      </p>
    );
  }

  const src = mediaSrc(media) + (start ? `#t=${Math.floor(start)}` : "");
  const common = {
    ref: el,
    src,
    controls: true,
    preload: "metadata" as const,
    onError: () => setFailed(true),
    onTimeUpdate: () => {
      const t = el.current?.currentTime ?? 0;
      if (stopAt.current !== null && t >= stopAt.current) {
        stopAt.current = null;
        el.current?.pause();
      }
      onTime?.(t);
    },
    // A seek by the teacher ends a cited part: from then on the recording plays on.
    onSeeking: () => {
      const t = el.current?.currentTime ?? 0;
      if (stopAt.current !== null && t >= stopAt.current) stopAt.current = null;
    },
  };
  return media.kind === "audio" ? (
    <audio {...common} className="player audio" />
  ) : (
    <video {...common} playsInline className="player" />
  );
}

/** "Play 12:30–13:45": plays one timed passage of a recording. */
export function PlayPart({ start, end, onPlay, label }: { start: number; end?: number | null; onPlay: () => void; label?: string }) {
  const span = end && end > start ? `${clock(start)}–${clock(end)}` : clock(start);
  return (
    <button type="button" className="timecode" onClick={onPlay} aria-label={`${label ?? "Play"} from ${clock(start)}`}>
      <Play size={11} aria-hidden fill="currentColor" />
      <span className="mono">{span}</span>
    </button>
  );
}
