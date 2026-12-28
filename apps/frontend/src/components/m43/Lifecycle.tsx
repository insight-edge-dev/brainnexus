"use client";

/**
 * Mission 43: the one lifecycle of a content item or a content request, as the backend derives it from the stored records
 * (GET /content/lifecycle/{item_id}). There is no percentage: a phase is done when its records say so. A phase with
 * outputs opens them; the backend lists only the outputs that this person may see.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import type { ContentLifecycle, ContentLifecyclePhase, ContentPhaseOutput } from "../../contracts/generated";
import { contentApi } from "../../lib/content-client";
import { formatUtc } from "../../lib/format";
import { useSandbox } from "../../lib/use-sandbox";
import { pollMs, usePoll } from "../../lib/use-poll";
import { SectionGate } from "../m41/common";
import { StoredReason } from "../m45/StoredReason";

export const PHASE_STATE_LABEL: Record<ContentLifecyclePhase["state"], string> = {
  done: "done",
  current: "in progress",
  held: "held",
  failed: "failed",
  rejected: "rejected",
  cancelled: "cancelled",
  not_needed: "not needed",
  not_started: "not started",
};
const BADGE: Record<ContentLifecyclePhase["state"], string> = {
  done: "badge-ok",
  current: "badge-accent",
  held: "badge-hold",
  failed: "badge-bad",
  rejected: "badge-warn",
  cancelled: "badge-neutral",
  not_needed: "badge-neutral",
  not_started: "badge-neutral",
};

/** An item that nobody is working on any more changes only when somebody acts on it here. */
export function isMoving(l: Pick<ContentLifecycle, "current" | "stopped">): boolean {
  return l.stopped === null && !["published", "performance", "learning"].includes(l.current);
}

export function LifecycleStrip({
  itemId,
  tenant,
  version = null,
  onOutput,
  onChange,
  stamp,
}: {
  itemId: string;
  tenant: string | null;
  version?: number | null;
  onOutput?: (o: ContentPhaseOutput) => void;
  /** Called when the item moved to another phase since the last look. */
  onChange?: () => void;
  /** What the page around it knows (the status). A decision made there is read here at once, not at the next poll. */
  stamp?: string;
}) {
  const load = useCallback(() => contentApi.lifecycle(itemId, tenant, version), [itemId, tenant, version]);
  const life = useSandbox<ContentLifecycle>("connected-sandbox", load);
  const { refresh, poll } = life;
  const now = life.state.data ? `${life.state.data.current}/${life.state.data.stopped}/${life.state.data.versions_count}` : null;
  const seen = useRef<string | null>(null);
  useEffect(() => {
    if (!now) return;
    if (seen.current && seen.current !== now) onChange?.();
    seen.current = now;
  }, [now, onChange]);
  const known = useRef(stamp);
  useEffect(() => {
    if (known.current === stamp) return;
    known.current = stamp;
    refresh();
  }, [stamp, refresh]);
  usePoll(poll, pollMs(!!tenant), !!life.state.data && isMoving(life.state.data));
  const [open, setOpen] = useState<string | null>(null);
  return (
    <SectionGate state={life.state} retry={life.retry} what="Lifecycle" testId="lifecycle-state" rows={1}>
      {(l) => {
        const shown = l.phases.find((p) => p.key === (open ?? l.current)) ?? l.phases[0];
        return (
          <div className="stack" style={{ gap: "0.6rem" }} data-testid="lifecycle" data-current={l.current} data-stopped={l.stopped ?? ""}>
            <ol className="lifecycle" aria-label="Lifecycle">
              {l.phases.map((p) => (
                <li key={p.key} data-state={p.state} data-testid="lifecycle-phase" data-phase={p.key}>
                  <button type="button" aria-pressed={shown.key === p.key} aria-current={p.key === l.current ? "step" : undefined} onClick={() => setOpen(p.key)}>
                    <span className="lifecycle-dot" aria-hidden="true" />
                    <span>{p.label}</span>
                    <span className="sr-only">: {PHASE_STATE_LABEL[p.state]}</span>
                  </button>
                </li>
              ))}
            </ol>
            <div className="lifecycle-detail" data-testid="lifecycle-detail" data-phase={shown.key}>
              <span className="row" style={{ gap: "0.5rem", flexWrap: "wrap" }}>
                <strong>{shown.label}</strong>
                <span className={`badge ${BADGE[shown.state]}`}>{PHASE_STATE_LABEL[shown.state]}</span>
                {l.stopped_label && shown.key === l.current ? <span className="badge badge-warn" data-testid="lifecycle-stopped">{l.stopped_label}</span> : null}
                {shown.state === "not_started" ? null : (
                  <span className="small muted">
                    {shown.started_at ? `started ${formatUtc(shown.started_at)}` : shown.state === "cancelled" ? "never started" : "start time not reported"}
                    {shown.finished_at && shown.finished_at !== shown.started_at ? ` · finished ${formatUtc(shown.finished_at)}` : ""}
                  </span>
                )}
              </span>
              {shown.note ? <div className="small"><StoredReason text={shown.note} testId="lifecycle-note" /></div> : null}
              {shown.outputs.length && onOutput ? (
                <span className="btn-row">
                  {shown.outputs.map((o, i) => (
                    <button key={`${o.kind}-${i}`} type="button" className="btn btn-sm" onClick={() => onOutput(o)} data-testid="lifecycle-output" data-kind={o.kind}>
                      {o.label}
                    </button>
                  ))}
                </span>
              ) : null}
            </div>
          </div>
        );
      }}
    </SectionGate>
  );
}
