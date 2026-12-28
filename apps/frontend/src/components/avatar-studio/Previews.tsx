"use client";

/** Pictures, videos and sound of the providers' avatars and voices, from our own preview route. A picture loads when it comes
 * into view, video and sound only when asked. A preview that cannot be read says why; nothing else is shown in its place. */
import { useCallback, useEffect, useRef, useState } from "react";
import type { StudioPerson } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import { SandboxApiError } from "../../lib/sandbox-client";
import { PREVIEW_PROBLEM, loadPreview, previewPath, type PreviewFile, type PreviewPart } from "../../lib/studio-client";
import { Icon } from "../ui/Icon";

export interface PreviewState {
  file: PreviewFile | null;
  problem: { code: string; text: string } | null;
  busy: boolean;
}

export function usePreview(path: string | null, wanted: boolean): PreviewState & { again: () => void } {
  const [s, setS] = useState<PreviewState & { path: string | null }>({ file: null, problem: null, busy: false, path: null });
  const [turn, setTurn] = useState(0);
  useEffect(() => {
    if (!path || !wanted) return;
    const stop = new AbortController();
    let url: string | null = null;
    loadPreview(path, stop.signal).then(
      (file) => {
        url = file.url;
        if (stop.signal.aborted) URL.revokeObjectURL(file.url);
        else setS({ file, problem: null, busy: false, path });
      },
      (e: unknown) => {
        if (stop.signal.aborted) return;
        const code = e instanceof SandboxApiError ? e.errorCode : "UNKNOWN";
        setS({ file: null, problem: { code, text: PREVIEW_PROBLEM[code] ?? (e instanceof Error ? e.message : "The preview cannot be read.") }, busy: false, path });
      },
    );
    return () => {
      stop.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [path, wanted, turn]);
  const mine = s.path === path;
  return { file: mine ? s.file : null, problem: mine ? s.problem : null, busy: wanted && !!path && (!mine || (!s.file && !s.problem)), again: useCallback(() => (setS({ file: null, problem: null, busy: true, path: null }), setTurn((n) => n + 1)), []) };
}

export function CachedFrom({ at }: { at: string | null }) {
  if (!at) return null;
  return (
    <span className="small muted" data-testid="preview-cached">
      Stored preview, from {formatUtc(at)}
    </span>
  );
}

export function PersonPicture({ p, tenant, large = false, onProblem }: { p: StudioPerson; tenant: string | null; large?: boolean; onProblem?: (code: string) => void }) {
  const box = useRef<HTMLDivElement>(null);
  const [seen, setSeen] = useState(large);
  const has = p.previews.includes("image");
  const s = usePreview(has ? previewPath(p, "image", tenant) : null, seen);
  useEffect(() => {
    if (seen || !box.current) return;
    const o = new IntersectionObserver((e) => e.some((x) => x.isIntersecting) && setSeen(true), { rootMargin: "200px" });
    o.observe(box.current);
    return () => o.disconnect();
  }, [seen]);
  const code = s.problem?.code;
  useEffect(() => {
    if (code) onProblem?.(code);
  }, [code, onProblem]);
  return (
    <div className={`as-face${large ? " is-large" : ""}`} ref={box} data-testid="person-picture" data-state={!has ? "none" : s.file ? "shown" : s.problem ? s.problem.code : "loading"}>
      {s.file ? (
        // eslint-disable-next-line @next/next/no-img-element -- a blob of our own preview route
        <img src={s.file.url} alt={`Sample picture of ${p.name}`} />
      ) : (
        <span className="as-noface">
          <Icon name="user" size={large ? 40 : 26} />
          <span className="small">{!has ? "No picture" : s.problem ? (code === "READING_IS_OFF" ? "Picture not stored" : "Picture not available") : "Loading picture"}</span>
        </span>
      )}
      {large && s.file ? <CachedFrom at={s.file.storedAt} /> : null}
      {large && s.problem ? <p className="small muted">{s.problem.text}</p> : null}
    </div>
  );
}

/** Video or sound: the file is read when the person asks for it. */
export function PlayPreview({ path, part, name, small = true }: { path: string; part: Exclude<PreviewPart, "image">; name: string; small?: boolean }) {
  const [on, setOn] = useState(false);
  const s = usePreview(path, on);
  const word = part === "audio" ? "voice sample" : "sample video";
  if (!on)
    return (
      <button type="button" className={`btn${small ? " btn-sm" : ""}`} onClick={() => setOn(true)} aria-label={`Play the ${word} of ${name}`} data-testid={`play-${part}`}>
        <Icon name="play" size={12} /> {part === "audio" ? "Listen" : "Play sample"}
      </button>
    );
  return (
    <div className="as-play" data-testid={`preview-${part}`} data-state={s.file ? "ready" : s.problem ? s.problem.code : "loading"}>
      {s.busy ? (
        <span className="small muted" role="status">
          <span className="spinner" aria-hidden="true" /> Loading the {word}…
        </span>
      ) : null}
      {s.file && part === "audio" ? <audio src={s.file.url} controls autoPlay aria-label={`Voice sample of ${name}`} /> : null}
      {s.file && part === "video" ? <video src={s.file.url} controls autoPlay playsInline aria-label={`Sample video of ${name}`} /> : null}
      {s.file ? <CachedFrom at={s.file.storedAt} /> : null}
      {s.problem ? (
        <span className="small" role="alert">
          {s.problem.text}{" "}
          {s.problem.code === "READING_IS_OFF" || s.problem.code === "NO_PREVIEW" ? null : (
            <button type="button" className="btn btn-sm btn-ghost" onClick={s.again}>
              Try again
            </button>
          )}
        </span>
      ) : null}
    </div>
  );
}
