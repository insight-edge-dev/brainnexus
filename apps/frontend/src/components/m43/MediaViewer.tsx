"use client";

/**
 * Mission 43 (operator OP-03/OP-13, beyond RC4): previews and players for every kind of file, in one place.
 *
 * Images open in a lightbox with full screen, slides have a contact sheet, video and audio play with seeking (the browser
 * asks the authorized proxy for byte ranges), text files show their text. Every address is a same-origin route that checks
 * the reader's scope on each request; this module never sees a storage address.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import type { ContentTextPreview } from "../../contracts/generated";
import { useSandbox } from "../../lib/use-sandbox";
import { SectionGate } from "../m41/common";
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
}

export function isTextMime(mime: string | null): boolean {
  const m = (mime ?? "").split(";")[0].trim();
  return m.startsWith("text/") || m === "application/json" || m === "application/x-subrip";
}

function TextFile({ load }: { load: () => Promise<ContentTextPreview> }) {
  const file = useSandbox("connected-sandbox", load);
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

/** One file, shown or played in place. `onOpen` opens the lightbox (images). */
export function FileView({ item, onOpen }: { item: ViewerItem; onOpen?: () => void }) {
  const [broken, setBroken] = useState<string | null>(null);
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
    return <video key={item.url} src={item.url} poster={item.poster ?? undefined} controls playsInline preload="metadata" className="viewer-video" aria-label={item.label} onError={fail} data-testid="content-preview-video" />;
  }
  if (item.url && item.kind === "audio") {
    return <audio key={item.url} src={item.url} controls preload="metadata" style={{ width: "100%" }} aria-label={item.label} onError={fail} data-testid="content-preview-audio" />;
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
    <ol className="contact-sheet" aria-label="All slides" data-testid="contact-sheet">
      {items.map((s, i) => (
        <li key={s.id}>
          <button type="button" aria-current={s.id === current ? "true" : undefined} onClick={() => onPick(i)} data-testid="contact-sheet-item">
            {/* eslint-disable-next-line @next/next/no-img-element -- same-origin preview, authorized on each request */}
            {s.url ? <img src={s.url} alt="" loading="lazy" /> : <Icon name="file" size={18} />}
            <span className="small">{s.label}</span>
          </button>
        </li>
      ))}
    </ol>
  );
}

/** Files over the whole window: arrow keys move, Esc closes, and the browser's full screen is one button. */
export function Lightbox({ items, index, onIndex, onClose }: { items: readonly ViewerItem[]; index: number; onIndex: (i: number) => void; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const item = items[Math.max(0, Math.min(items.length - 1, index))];
  const go = useCallback((by: number) => onIndex((index + by + items.length) % items.length), [index, items.length, onIndex]);
  useEffect(() => {
    const d = ref.current;
    if (d && !d.open) d.showModal();
    return () => {
      if (d?.open) d.close();
    };
  }, []);
  if (!item) return null;
  const many = items.length > 1;
  const full = () => {
    if (document.fullscreenElement) void document.exitFullscreen();
    else void ref.current?.requestFullscreen?.().catch(() => undefined);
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
      <div className="lightbox-bar">
        <span className="small" data-testid="lightbox-position" aria-live="polite">
          {item.label}
          {many ? ` · ${index + 1} of ${items.length}` : ""}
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
      <div className="lightbox-body">
        <FileView key={item.id} item={item} />
      </div>
    </dialog>
  );
}
