"use client";

/** What each connector may do, under which terms and until when (Mission 46, T07). One administrator records it, another one approves it. */
import { useId, useState } from "react";
import type { ConnectorEntry, ConnectorRecordIn, ConnectorState, ConnectorStateList } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import { guardianApi, today } from "../../lib/guardian-ops-client";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionError, ActionStatus, ReasonDialog, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { Card, StateBadge } from "../m45/GuardianFrame";

const LOOK: Record<ConnectorState["state"], { state: "ok" | "warning" | "critical" | "unknown"; label: string; text: string }> = {
  none: { state: "unknown", label: "No record", text: "It does not run: nobody recorded what it may do." },
  waiting: { state: "warning", label: "Waits", text: "It does not run before another administrator approved the record." },
  refused: { state: "unknown", label: "Refused", text: "It does not run: the last record was refused." },
  approved: { state: "ok", label: "Approved", text: "The record allows it. The other switches of this installation still count." },
  ends_soon: { state: "warning", label: "Ends soon", text: "The record ends within 30 days. Read the terms again and record it anew." },
  ended: { state: "critical", label: "Ended", text: "It does not run: the last day of the record is over." },
  stopped: { state: "critical", label: "Stopped", text: "It does not run: an administrator stopped it." },
};
const ACT = { read: "read data", send: "send and change" } as const;
const day = (iso: string) => formatUtc(`${iso}T00:00:00.000Z`).replace(/,? 00:00.*$/, "");

export function ConnectorRecordsCard({ mode }: { mode: ApiMode }) {
  const r = useSandbox<ConnectorStateList>(mode, guardianApi.connectors);
  const act = useAction();
  const [ask, setAsk] = useState<{ x: ConnectorState; what: "record" | "approve" | "refuse" | "stop" } | null>(null);
  const close = () => (act.reset(), setAsk(null));
  const save = (fn: () => Promise<ConnectorState>) => void act.run(async () => {
    const n = await fn();
    setAsk(null);
    r.refresh();
    return `Stored for ${n.label}. ${LOOK[n.state].text}`;
  });
  return (
    <SectionGate state={r.state} retry={r.retry} what="The connectors" testId="connectors-state">
      {(d) => (
        <Card id="connectors" title="Connectors" sub="What each connector may do, under which terms and until when. Without an approved record nothing leaves.">
          <ActionStatus a={act} testId="connector" />
          <ul className="list">{d.items.map((x) => (
            <li key={x.connector_id} className="list-row" data-testid="connector" data-connector={x.connector_id} data-state={x.state} style={{ flexWrap: "wrap" }}>
              <StateBadge state={LOOK[x.state].state} label={LOOK[x.state].label} />
              <div className="grow" style={{ minWidth: 220, overflowWrap: "anywhere" }}>
                <div className="list-title">{x.label}</div>
                <div className="list-sub" style={{ whiteSpace: "normal" }}>{x.about} {LOOK[x.state].text}</div>
                {x.counts ? <Entry e={x.counts} testId="connector-counts" /> : null}
                {x.waits ? <Entry e={x.waits} testId="connector-waits" title={x.counts ? "A new record waits" : undefined} /> : null}
                {x.history.length ? <details className="small"><summary>What was recorded ({x.history.length})</summary><ol>{x.history.map((e) => <li key={e.record_id}><Entry e={e} /></li>)}</ol></details> : null}
              </div>
              {x.waits ? (x.you_may_decide ? <>
                <button type="button" className="btn btn-sm btn-primary" data-testid="connector-approve" onClick={() => (act.reset(), setAsk({ x, what: "approve" }))}>Approve…</button>
                <button type="button" className="btn btn-sm" data-testid="connector-refuse" onClick={() => (act.reset(), setAsk({ x, what: "refuse" }))}>Refuse…</button>
              </> : <span className="small muted">Another administrator decides.</span>) : <button type="button" className="btn btn-sm" data-testid="connector-record" onClick={() => (act.reset(), setAsk({ x, what: "record" }))}>{x.counts ? "Record it anew…" : "Record it…"}</button>}
              {x.waits || (x.counts && x.state !== "ended") ? <button type="button" className="btn btn-sm" data-testid="connector-stop" onClick={() => (act.reset(), setAsk({ x, what: "stop" }))}>Stop…</button> : null}
            </li>))}</ul>
          {ask?.what === "record" ? <RecordForm x={ask.x} busy={act.busy} error={act.error} onCancel={close} onSend={(b) => save(() => guardianApi.recordConnector(ask.x.connector_id, b))} /> : null}
          {ask && ask.what !== "record" ? <Decide x={ask.x} what={ask.what} busy={act.busy} error={act.error} onCancel={close} onSend={(person_name, reason) => save(() => ask.what === "stop" ? guardianApi.stopConnector(ask.x.connector_id, { person_name, reason }) : guardianApi.reviewConnector(ask.x.connector_id, { record_id: ask.x.waits!.record_id, approve: ask.what === "approve", person_name, reason }))} /> : null}
        </Card>
      )}
    </SectionGate>
  );
}

function Entry({ e, title, testId }: { e: ConnectorEntry; title?: string; testId?: string }) {
  return (
    <div className="small" data-testid={testId}>
      {title ? <strong>{title}: </strong> : null}
      May {e.may.map((m) => ACT[m]).join(", ")}: {e.what} Until {day(e.until)}. <a href={e.terms_url} target="_blank" rel="noreferrer">Terms</a>, read on {day(e.terms_read_on)}: {e.terms}
      <div className="muted">Recorded by {e.person_name}, {formatUtc(e.recorded_at)}.{e.decided_at ? ` ${e.decision === "APPROVED" ? "Approved" : "Refused"} by ${e.decided_person}: ${e.decided_reason}` : ""}{e.stopped_at ? ` Stopped by ${e.stopped_person}: ${e.stopped_reason}` : ""}</div>
    </div>
  );
}

function RecordForm({ x, busy, error, onCancel, onSend }: { x: ConnectorState; busy: boolean; error: unknown; onCancel: () => void; onSend: (b: ConnectorRecordIn) => void }) {
  const id = useId();
  const [f, setF] = useState({ may: x.does.length === 1 ? x.does : (x.counts?.may ?? []), what: x.counts?.what ?? "", url: x.counts?.terms_url ?? "", read: "", until: "", name: "" });
  const field = (k: "what" | "url" | "read" | "until" | "name", label: string, type = "text", maxLength = 500) => (
    <div className="field"><label htmlFor={`${id}-${k}`}>{label}</label><input id={`${id}-${k}`} className="input" type={type} value={f[k]} maxLength={maxLength} min={k === "until" ? today() : undefined} max={k === "read" ? today() : undefined} onChange={(e) => setF({ ...f, [k]: e.target.value })} data-testid={`connector-${k}`} /></div>
  );
  const ready = f.may.length > 0 && f.what.trim().length >= 10 && /^https:\/\/\S+\.\S+$/.test(f.url.trim()) && !!f.read && !!f.until && f.name.trim().length >= 3;
  return (
    <ReasonDialog title={`Record for ${x.label}`} confirmLabel="Save for the second person" minLength={10} reasonLabel="What the terms allow and forbid, in your own words" busy={busy} confirmDisabled={!ready} testId="connector-dialog" onCancel={onCancel}
      onConfirm={(terms) => onSend({ may: f.may, what: f.what.trim(), terms_url: f.url.trim(), terms_read_on: f.read, terms, until: f.until, person_name: f.name.trim() })}>
      <p>{x.about} Another administrator approves this record. No connection is opened for it.</p>
      <fieldset className="fieldset">
        <legend>What it may do</legend>
        {x.does.map((m) => <label key={m} className="check-row"><input type="checkbox" checked={f.may.includes(m)} onChange={(e) => setF({ ...f, may: x.does.filter((v) => (v === m ? e.target.checked : f.may.includes(v))) })} data-testid={`connector-may-${m}`} /> {ACT[m][0].toUpperCase() + ACT[m].slice(1)}</label>)}
      </fieldset>
      {field("what", "Which data, and for what")}
      {field("url", "Address of the terms (https)", "url")}
      {field("read", "Day you read the terms", "date")}
      {field("until", "Last day it may run (at most a year)", "date")}
      {field("name", "Your name", "text", 120)}
      {error ? <ActionError error={error} testId="connector-dialog-error" /> : null}
    </ReasonDialog>
  );
}

function Decide({ x, what, busy, error, onCancel, onSend }: { x: ConnectorState; what: "approve" | "refuse" | "stop"; busy: boolean; error: unknown; onCancel: () => void; onSend: (name: string, reason: string) => void }) {
  const id = useId();
  const [name, setName] = useState("");
  const verb = { approve: "Approve", refuse: "Refuse", stop: "Stop" }[what];
  return (
    <ReasonDialog title={`${verb}: ${x.label}`} confirmLabel={verb} minLength={5} reasonLabel="Reason" busy={busy} confirmDisabled={name.trim().length < 3} testId="connector-decide" onCancel={onCancel} onConfirm={(reason) => onSend(name.trim(), reason)}>
      {what === "stop" ? <p>Every request of this connector is refused from now on, also one that is allowed today. A new record has to be approved before it runs again.</p> : x.waits ? <Entry e={x.waits} /> : null}
      <div className="field"><label htmlFor={`${id}-n`}>Your name</label><input id={`${id}-n`} className="input" value={name} maxLength={120} autoComplete="name" onChange={(e) => setName(e.target.value)} data-testid="connector-decide-name" /></div>
      {error ? <ActionError error={error} testId="connector-decide-error" /> : null}
    </ReasonDialog>
  );
}
