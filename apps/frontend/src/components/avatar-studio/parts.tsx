"use client";

/** Shared pieces of the Avatar & Voice Studio: who asks about whom, the wide dialog, plain lists of reasons. */
import { useEffect, useId, useRef, type ReactNode } from "react";
import type { StudioListAge, StudioNote, StudioRightState } from "../../contracts/generated";
import { forAudience } from "../../lib/audience";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import type { At } from "../../lib/studio-client";
import { dateText, providerName, rightText, endsText } from "../../lib/studio-client";

/** What every section needs: the client and brand asked about, and what this person may do there (the backend decides again). */
export interface Desk {
  mode: ApiMode;
  at: At;
  admin: boolean;
  /** A read-only client account. */
  viewer: boolean;
  /** Changes preferences and records rights for the client: its administrator (or the Super Admin). */
  clientAdmin: boolean;
  /** Stores and overrides choices. */
  chooser: boolean;
  /** Starts production runs of the client. */
  author: boolean;
  /** Bound to one brand: rights, consents and the client's settings are not theirs to see. */
  brandOnly: boolean;
  actorId: string | null;
}

export function WideDialog({ title, onClose, children, foot, testId }: { title: string; onClose: () => void; children: ReactNode; foot?: ReactNode; testId: string }) {
  const id = useId();
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (d && !d.open) d.showModal();
    return () => {
      if (d?.open) d.close();
    };
  }, []);
  return (
    <dialog
      ref={ref}
      className="modal as-wide"
      aria-labelledby={id}
      data-testid={testId}
      onCancel={(e) => {
        if (e.target !== ref.current) return;
        e.preventDefault();
        onClose();
      }}
    >
      <div className="modal-head as-dialog-head">
        <h2 id={id}>{title}</h2>
        <button type="button" className="btn btn-sm btn-ghost" onClick={onClose} data-testid={`${testId}-close`}>
          Close
        </button>
      </div>
      <div className="modal-body stack as-dialog-body">{children}</div>
      {foot ? <div className="modal-foot">{foot}</div> : null}
    </dialog>
  );
}

const LANGS: Record<string, string> = { en: "English", hi: "Hindi" };
const plain = (s: string) => {
  const t = forAudience(s).replace(/\bfor (en|hi)\b/g, (_, l: string) => `for ${LANGS[l]}`);
  return t.charAt(0).toUpperCase() + t.slice(1);
};
export function Reasons({ items, testId }: { items: readonly (StudioNote | string)[]; testId?: string }) {
  if (items.length === 0) return null;
  return (
    <ul className="as-reasons" data-testid={testId}>
      {items.map((n, i) => (
        <li key={i} data-code={typeof n === "string" ? undefined : n.code}>
          {plain(typeof n === "string" ? n : n.message)}
        </li>
      ))}
    </ul>
  );
}

const RIGHT_TONE: Record<StudioRightState["status"], string> = {
  IN_FORCE: "ok", NOT_NEEDED: "neutral", NOT_RECORDED: "neutral", REQUESTED: "info", REJECTED: "warn", REVOKED: "warn", EXPIRED: "warn", NOT_COVERED: "warn",
};
export function VoiceEnds({ day }: { day: string | null | undefined }) {
  const t = endsText(day);
  return t ? <span className="badge badge-warn as-ends" data-testid="voice-ends">{t}</span> : null;
}
export function RightBadge({ r }: { r: StudioRightState }) {
  return (
    <span className={`badge badge-${RIGHT_TONE[r.status]}`} data-testid="right-state" data-status={r.status}>
      {rightText(r.status)}
      {r.status === "IN_FORCE" && r.expires_on ? ` until ${dateText(r.expires_on)}` : ""}
    </span>
  );
}

/** How old the stored lists are. A stale list is said in words; a list never read is not "0 days old". */
export function ListAge({ lists, admin }: { lists: readonly StudioListAge[]; admin: boolean }) {
  const real = lists.filter((l) => l.provider_id !== "mock");
  if (real.length === 0) return <p className="small muted" data-testid="list-age">No provider list has been read into this installation yet.{admin ? " Import or read it under Provider lists." : ""}</p>;
  return (
    <p className="small muted as-age" data-testid="list-age">
      {real.map((l) => (
        <span key={l.provider_id} data-stale={l.stale}>
          {providerName(l.provider_id)} list:{" "}
          {l.read_at === null ? "never read" : <>read {formatUtc(l.read_at)}, {l.age_days < 1 ? "less than a day" : `${Math.floor(l.age_days)} day${Math.floor(l.age_days) === 1 ? "" : "s"}`} old</>}
          {l.stale && l.read_at !== null ? <span className="badge badge-warn">out of date</span> : null}
        </span>
      ))}
    </p>
  );
}
