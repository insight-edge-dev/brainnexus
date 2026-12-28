"use client";

/**
 * On /platform/guardian/capacity (Mission 45, T05 and PLAN-06): how long the events of finished work are kept. Nothing recorded means
 * without end; the page suggests no duration, a person names it and says who decided it.
 */
import { useId, useState } from "react";
import type { EventKeepingIn, EventKeepingView } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import { guardianApi } from "../../lib/guardian-ops-client";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionError, ActionStatus, ReasonDialog, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { Card } from "./GuardianFrame";

const [LEAST, MOST] = [90, 3650];
const words = (days: number | null) => (days === null ? "without end" : `${days} days`);

export function EventKeeping({ mode }: { mode: ApiMode }) {
  const k = useSandbox<EventKeepingView>(mode, guardianApi.eventKeeping);
  const act = useAction();
  const [asking, setAsking] = useState(false);
  return (
    <Card id="event-keeping" title="How long events are kept" sub="Which step of a finished job was taken, started, handed over and ended, and when.">
      <ActionStatus a={act} testId="keeping" />
      <SectionGate state={k.state} retry={k.retry} what="The duration" testId="keeping-state">
        {(d) => (
          <div className="stack" data-testid="keeping" data-days={d.days ?? "none"}>
            <p style={{ margin: 0 }}><strong data-testid="keeping-now">{d.days === null ? "Kept without end" : `Kept for ${d.days} days`}</strong>{d.next ? <span data-testid="keeping-next">. From {formatUtc(d.next.from_at)}: {words(d.next.days)}. Until then you can take it back.</span> : null}</p>
            <p className="small muted" style={{ margin: 0 }}>{d.events ? `${d.events.toLocaleString("en")} events, the oldest from ${formatUtc(d.oldest_at)}.` : "No events yet."}{d.last_text && d.last_at ? ` ${d.last_text} (${formatUtc(d.last_at)})` : ""}</p>
            <p className="small muted" style={{ margin: 0 }}>Results, decisions, approvals, costs and the audit trail always stay. For a client with a legal hold or an open incident nothing is removed.</p>
            <div><button type="button" className="btn btn-sm" disabled={act.busy} data-testid="keeping-change" onClick={() => (act.reset(), setAsking(true))}>Change the duration</button></div>
            {d.history.length ? (
              <details className="small"><summary>Earlier records</summary>
                <ul className="list">{d.history.map((h) => <li key={h.recorded_at} className="list-row" data-testid="keeping-record"><div className="grow"><div className="list-title">{words(h.days)}, from {formatUtc(h.effective_from)}</div><div className="list-sub" style={{ whiteSpace: "normal" }}>Decided by {h.person_name}: {h.reason}. Recorded by {h.recorded_by}, {formatUtc(h.recorded_at)}.</div></div></li>)}</ul>
              </details>
            ) : null}
            {asking ? <KeepingForm x={d} busy={act.busy} error={act.error} onCancel={() => (act.reset(), setAsking(false))} onSend={(b) => void act.run(async () => { const n = await guardianApi.keepEvents(b); setAsking(false); k.refresh(); return n.next ? `Recorded. It counts from ${formatUtc(n.next.from_at)}.` : "Recorded. It counts now."; })} /> : null}
          </div>
        )}
      </SectionGate>
    </Card>
  );
}

function KeepingForm({ x, busy, error, onCancel, onSend }: { x: EventKeepingView; busy: boolean; error: unknown; onCancel: () => void; onSend: (b: EventKeepingIn) => void }) {
  const id = useId();
  const last = x.next ? x.next.days : x.days;
  const [end, setEnd] = useState<boolean | null>(null);
  const [days, setDays] = useState("");
  const [name, setName] = useState("");
  const n = /^\d+$/.test(days.trim()) ? Number(days) : NaN;
  const value = end === false ? null : n;
  const good = end !== null && (end === false || (n >= LEAST && n <= MOST)) && value !== last;
  return (
    <ReasonDialog title="How long events are kept" confirmLabel="Record it" minLength={5} reasonLabel="Why" busy={busy} confirmDisabled={!good || name.trim().length < 3} testId="keeping-dialog" onCancel={onCancel} onConfirm={(reason) => onSend({ version: x.version, days: value, person_name: name.trim(), reason })}>
      <p>A first or a shorter duration counts after seven days. What is removed then cannot be brought back, except from a backup.</p>
      <fieldset className="fieldset">
        <legend>Duration</legend>
        <label className="check-row"><input type="radio" name={`${id}-e`} checked={end === false} onChange={() => setEnd(false)} data-testid="keeping-forever" /> Without end</label>
        <label className="check-row"><input type="radio" name={`${id}-e`} checked={end === true} onChange={() => setEnd(true)} data-testid="keeping-limited" /> A number of days</label>
      </fieldset>
      {end ? <div className="field"><label htmlFor={`${id}-d`}>Days</label><input id={`${id}-d`} className="input" inputMode="numeric" value={days} maxLength={4} onChange={(e) => setDays(e.target.value)} data-testid="keeping-days" /><span className="field-hint">From {LEAST} to {MOST}.</span></div> : null}
      <div className="field"><label htmlFor={`${id}-n`}>Who decided it</label><input id={`${id}-n`} className="input" value={name} maxLength={120} autoComplete="name" onChange={(e) => setName(e.target.value)} data-testid="keeping-person" /></div>
      {end !== null && value === last ? <p className="small muted">This is recorded already.</p> : null}
      {error ? <ActionError error={error} testId="keeping-dialog-error" /> : null}
    </ReasonDialog>
  );
}
