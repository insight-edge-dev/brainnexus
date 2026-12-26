"use client";

/**
 * Mission 43 (operator OP-03/OP-13, beyond RC4): previews and players for every kind of file, in one place.
 *
 * Images open in a lightbox with full screen, slides have a contact sheet, video and audio play with seeking (the browser
 * asks the authorized proxy for byte ranges), text files show their text. Every address is a same-origin route that checks
 * the reader's scope on each request; this module never sees a storage address.
 */
import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode, type TouchEvent } from "react";
import type { ContentTextPreview, MediaStatus } from "../../contracts/generated";
import { toVtt } from "../../lib/captions";
import { useSandbox } from "../../lib/use-sandbox";
import { SectionGate } from "../m41/common";
import { MediaBadge } from "../m44/MediaBadge";
import { Icon } from "../ui/Icon";

export interface ViewerItem {
  id: string;
  label: string;
  kind: string;
  mime: string | null;
  /** null: no inline preview exists for this file. */
  url: string | null;
  downloadUrl: string | null;
  /** A still shown before a video plays (its first frame is often dark). */
  poster?: string | null;
  /** Reads the file as text (captions, manifests, articles). */
  loadText?: () => Promise<ContentTextPreview>;
  /** Captions of a video or a narration (SRT or WebVTT), read when it is shown. */
  captions?: { label: string; load: () => Promise<ContentTextPreview> } | null;
  /** What the file is and whether it may be published, as the backend says it. */
  media_status?: MediaStatus | null;
  synthetic?: boolean | null;
}

/** One finger to the left or right: the next or previous file. Two fingers (zoom) and vertical scrolling stay as they are. */
export function useSwipe(go: (by: 1 | -1) => void) {
  const from = useRef<{ x: number; y: number } | null>(null);
  return {
    onTouchStart: (e: TouchEvent) => {
      from.current = e.touches.length === 1 && !(e.target as HTMLElement).closest("video, audio") ? { x: e.touches[0].clientX, y: e.touches[0].clientY } : null;
    },
    onTouchEnd: (e: TouchEvent) => {
      const a = from.current;
      from.current = null;
      if (!a) return;
      const dx = e.changedTouches[0].clientX - a.x;
      const dy = e.changedTouches[0].clientY - a.y;
      if (Math.abs(dx) > 45 && Math.abs(dx) > 1.5 * Math.abs(dy)) go(dx < 0 ? 1 : -1);
    },
  };
}

/** The caption file as a same-page address the player can read. null while it loads, or when it cannot be used. */
function useCaptions(c: ViewerItem["captions"]): string | null {
  const [url, setUrl] = useState<string | null>(null);
  const ref = useRef(c);
  useEffect(() => {
    ref.current = c;
  });
  const key = c?.label ?? null;
  useEffect(() => {
    let live = true;
    let made: string | null = null;
    void ref.current?.load().then(
      (t) => {
        if (!live || t.truncated || !t.text) return;
        made = URL.createObjectURL(new Blob([toVtt(t.text)], { type: "text/vtt" }));
        setUrl(made);
      },
      () => undefined, // the video plays without captions; the caption file itself is listed with the others
    );
    return () => {
      live = false;
      setUrl(null);
      if (made) URL.revokeObjectURL(made);
    };
  }, [key]);
  return url;
}

export function isTextMime(mime: string | null): boolean {
  const m = (mime ?? "").split(";")[0].trim();
  return m.startsWith("text/") || m === "application/json" || m === "application/x-subrip";
}

function TextFile({ load }: { load: () => Promise<ContentTextPreview> }) {
  const file = useSandbox("connected-sandbox", load);
  if (file.state.error?.error_code === "NOT_PREVIEWABLE")
    return (
      <div className="media-thumb viewer-none" data-testid="content-preview-none">
        This file has no inline preview. Use the download.
      </div>
    );
  return (
    <SectionGate state={file.state} retry={file.retry} what="Text file" testId="viewer-text-state" rows={1}>
      {(d) => (
        <div className="stack" style={{ gap: "0.4rem" }}>
          <pre className="mono viewer-text" tabIndex={0} data-testid="viewer-text">
            {d.text || "The file is empty."}
          </pre>
          {d.truncated ? <span className="small muted">Only the first part is shown. Download the file to read all of it.</span> : null}
        </div>
      )}
    </SectionGate>
  );
}

/** What a narration says, from its caption file: a player for sound has no place to draw captions. */
function Words({ load }: { load: () => Promise<ContentTextPreview> }) {
  const [open, setOpen] = useState(false);
  return (
    <details onToggle={(e) => setOpen(e.currentTarget.open)} data-testid="viewer-words">
      <summary className="small">Read the words</summary>
      {open ? <TextFile load={load} /> : null}
    </details>
  );
}

/** One file, shown or played in place. `onOpen` opens the lightbox (images). */
export function FileView({ item, onOpen }: { item: ViewerItem; onOpen?: () => void }) {
  return (
    <div className="with-badge" data-testid="file-view">
      <MediaBadge of={item} corner />
      <OneFile item={item} onOpen={onOpen} />
    </div>
  );
}

function OneFile({ item, onOpen }: { item: ViewerItem; onOpen?: () => void }) {
  const [broken, setBroken] = useState<string | null>(null);
  const captions = useCaptions(item.kind === "video" || item.kind === "audio" ? item.captions : null);
  if (item.url && broken === item.url) {
    return (
      <div className="media-thumb viewer-none" role="alert" data-testid="viewer-broken">
        <span>
          This file could not be loaded.{" "}
          <button type="button" className="btn btn-sm" onClick={() => setBroken(null)}>
            Try again
          </button>
        </span>
      </div>
    );
  }
  const fail = () => setBroken(item.url);
  if (item.url && item.kind === "image") {
    // eslint-disable-next-line @next/next/no-img-element -- same-origin preview, authorized on each request
    const img = <img src={item.url} alt={item.label} onError={fail} data-testid="content-preview-image" />;
    return onOpen ? (
      <button type="button" className="viewer-image" onClick={onOpen} aria-label={`Open ${item.label} larger`} data-testid="viewer-open">
        {img}
      </button>
    ) : (
      <div className="viewer-image">{img}</div>
    );
  }
  if (item.url && item.kind === "video") {
    return (
      <video key={item.url} src={item.url} poster={item.poster ?? undefined} controls playsInline preload="metadata" className="viewer-video" aria-label={item.label} onError={fail} data-testid="content-preview-video">
        {captions ? <track kind="captions" src={captions} label={item.captions?.label} data-testid="viewer-captions" /> : null}
      </video>
    );
  }
  if (item.url && item.kind === "audio") {
    return (
      <div className="stack" style={{ gap: "0.4rem" }}>
        <audio key={item.url} src={item.url} controls preload="metadata" style={{ width: "100%" }} aria-label={item.label} onError={fail} data-testid="content-preview-audio" />
        {item.captions ? <Words load={item.captions.load} /> : null}
      </div>
    );
  }
  if (item.loadText && isTextMime(item.mime)) return <TextFile load={item.loadText} />;
  return (
    <div className="media-thumb viewer-none" data-testid="content-preview-none">
      {item.mime ? `${item.mime}: no inline preview. Use the download.` : "Type not reported: no inline preview."}
    </div>
  );
}

/** Every slide at once; choosing one shows it. */
export function ContactSheet({ items, current, onPick }: { items: readonly ViewerItem[]; current: string | null; onPick: (index: number) => void }) {
  return (
    <ol className="contact-sheet" aria-label="All files" data-testid="contact-sheet">
      {items.map((s, i) => (
        <li key={s.id}>
          <button type="button" aria-current={s.id === current ? "true" : undefined} onClick={() => onPick(i)} data-testid="contact-sheet-item">
            {/* eslint-disable @next/next/no-img-element -- same-origin preview, authorized on each request */}
            {s.kind === "image" && s.url ? <img src={s.url} alt="" loading="lazy" /> : s.poster ? <img src={s.poster} alt="" loading="lazy" /> : <span className="sheet-icon"><Icon name={s.kind === "audio" || s.kind === "video" ? "play" : "file"} size={18} /></span>}
            {/* eslint-enable @next/next/no-img-element */}
            <span className="small">{s.label}</span>
            <span className="compact-badge"><MediaBadge of={s} /></span>
          </button>
        </li>
      ))}
    </ol>
  );
}

/**
 * Several files, one at a time: buttons, arrow keys, a swipe, or the overview below. The one viewer of the product: content
 * items, executions, approvals and the library show their files with it.
 */
export function MediaDeck({ items, index, onIndex, title, note, sheet = true, children }: { items: readonly ViewerItem[]; index: number; onIndex: (i: number) => void; title: string; note?: ReactNode; sheet?: boolean; children?: ReactNode }) {
  const [large, setLarge] = useState<"window" | "screen" | null>(null);
  const at = Math.max(0, Math.min(items.length - 1, index));
  const item = items[at];
  const many = items.length > 1;
  const go = useCallback((by: number) => onIndex(Math.max(0, Math.min(items.length - 1, at + by))), [at, items.length, onIndex]);
  const swipe = useSwipe(go);
  const visual = useMemo(() => items.some((i) => i.kind === "image" || i.kind === "video"), [items]);
  if (!item) return null;
  const keys = (e: KeyboardEvent) => {
    if (!many || (e.target as HTMLElement).closest("video, audio, input, select, textarea, pre")) return;
    if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
      e.preventDefault();
      go(e.key === "ArrowRight" ? 1 : -1);
    }
  };
  return (
    <section className="media-deck stack" role="group" aria-roledescription={many ? "carousel" : undefined} aria-label={title} onKeyDown={keys} data-testid="media-deck" data-index={at} data-item={item.id}>
      <div {...swipe}>
        <FileView key={item.id} item={item} onOpen={() => setLarge("window")} />
      </div>
      <div className="media-deck-bar">
        {many ? (
          <button type="button" className="btn btn-sm" disabled={at === 0} onClick={() => go(-1)} aria-label="Previous file" data-testid="deck-prev">
            <span aria-hidden="true">‹</span> Previous
          </button>
        ) : null}
        <span className="small media-deck-name" aria-live="polite" data-testid="deck-position">
          {item.label}
          {many ? ` · ${at + 1} of ${items.length}` : ""} <MediaBadge of={item} />
        </span>
        {many ? (
          <button type="button" className="btn btn-sm" disabled={at === items.length - 1} onClick={() => go(1)} aria-label="Next file" data-testid="deck-next">
            Next <span aria-hidden="true">›</span>
          </button>
        ) : null}
        <span className="btn-row">
          {item.url ? (
            <>
              <button type="button" className="btn btn-sm" onClick={() => setLarge("window")} data-testid="deck-large">
                Larger
              </button>
              <button type="button" className="btn btn-sm" onClick={() => setLarge("screen")} data-testid="deck-full">
                Full screen
              </button>
            </>
          ) : null}
          {item.downloadUrl ? (
            <a className="btn btn-sm" href={item.downloadUrl} download data-testid="deck-download">
              Download
            </a>
          ) : null}
          {children}
        </span>
      </div>
      {note}
      {sheet && many && visual ? <ContactSheet items={items} current={item.id} onPick={onIndex} /> : null}
      {large ? <Lightbox items={items} index={at} onIndex={onIndex} onClose={() => setLarge(null)} full={large === "screen"} /> : null}
    </section>
  );
}

/** Files over the whole window: arrow keys move, Esc closes. `full` opens it in the browser's full screen at once. */
export function Lightbox({ items, index, onIndex, onClose, full: startFull = false }: { items: readonly ViewerItem[]; index: number; onIndex: (i: number) => void; onClose: () => void; full?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  const frame = useRef<HTMLDivElement>(null); // a browser refuses full screen for a <dialog> itself
  const item = items[Math.max(0, Math.min(items.length - 1, index))];
  const go = useCallback((by: number) => onIndex((index + by + items.length) % items.length), [index, items.length, onIndex]);
  const swipe = useSwipe(go);
  useEffect(() => {
    const d = ref.current;
    if (d && !d.open) d.showModal();
    // The press that opened this viewer still counts for the browser. Refused or not supported: the window view stays.
    if (startFull && !document.fullscreenElement) void frame.current?.requestFullscreen?.().catch(() => undefined);
    return () => {
      if (d?.open) d.close();
    };
  }, [startFull]);
  if (!item) return null;
  const many = items.length > 1;
  const full = () => {
    if (document.fullscreenElement) void document.exitFullscreen();
    else void frame.current?.requestFullscreen?.().catch(() => undefined);
  };
  return (
    <dialog
      ref={ref}
      className="modal lightbox"
      aria-label={item.label}
      data-testid="lightbox"
      data-item={item.id}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      onKeyDown={(e) => {
        // the players use the arrow keys for seeking and volume
        if (!many || (e.target as HTMLElement).closest("video, audio")) return;
        if (e.key === "ArrowRight") go(1);
        if (e.key === "ArrowLeft") go(-1);
      }}
    >
      <div ref={frame} className="lightbox-frame" data-testid="lightbox-frame">
      <div className="lightbox-bar">
        <span className="small" data-testid="lightbox-position" aria-live="polite">
          {item.label}
          {many ? ` · ${index + 1} of ${items.length}` : ""} <MediaBadge of={item} />
        </span>
        <span className="btn-row">
          {many ? (
            <>
              <button type="button" className="btn btn-sm" onClick={() => go(-1)} data-testid="lightbox-prev">
                Previous
              </button>
              <button type="button" className="btn btn-sm" onClick={() => go(1)} data-testid="lightbox-next">
                Next
              </button>
            </>
          ) : null}
          <button type="button" className="btn btn-sm" onClick={full} data-testid="lightbox-full">
            Full screen
          </button>
          {item.downloadUrl ? (
            <a className="btn btn-sm" href={item.downloadUrl} download data-testid="lightbox-download">
              Download
            </a>
          ) : null}
          <button type="button" className="btn btn-sm" onClick={onClose} data-testid="lightbox-close">
            Close
          </button>
        </span>
      </div>
      <div className="lightbox-body" {...swipe}>
        <FileView key={item.id} item={item} />
      </div>
      </div>
    </dialog>
  );
}
