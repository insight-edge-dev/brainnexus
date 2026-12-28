"use client";

/** Shared pieces of the pages about financial content (Mission 47, PROPOSED ADR-0081). */
import { useId, useState, type ReactNode } from "react";
import type { FinanceReason, FinanceRecord, FinanceRecordsOut, FinanceSubject } from "../../contracts/generated";
import { financeApi, reasonText, WHO, type RecordKind } from "../../lib/finance-client";
import { dayOf } from "../../lib/spending-client";
import { ActionStatus, ReasonDialog, useAction } from "../m37/common";
import { StatusBadge } from "../ui/primitives";

/** Labels a control; the control itself takes the id. */
export function Labelled({ label, hint, wide, children }: { label: string; hint?: string; wide?: boolean; children: (id: string, hintId: string | undefined) => ReactNode }) {
  const id = useId();
  return (
    <div className={wide ? "field span-2" : "field"}>
      <label htmlFor={id}>{label}</label>
      {children(id, hint ? `${id}-h` : undefined)}
      {hint ? <span className="field-hint" id={`${id}-h`}>{hint}</span> : null}
    </div>
  );
}

export function Text({ label, value, onChange, testId, hint, area, type = "text", max = 300, wide, required }: { label: string; value: string; onChange: (v: string) => void; testId?: string; hint?: string; area?: boolean; type?: "text" | "date" | "datetime-local" | "url" | "number"; max?: number; wide?: boolean; required?: boolean }) {
  return (
    <Labelled label={label} hint={hint} wide={wide ?? area}>
      {(id, by) => area
        ? <textarea id={id} className="textarea" aria-describedby={by} rows={3} maxLength={max} required={required} value={value} onChange={(e) => onChange(e.target.value)} data-testid={testId} />
        : <input id={id} className="input" aria-describedby={by} type={type} maxLength={max} required={required} value={value} onChange={(e) => onChange(e.target.value)} data-testid={testId} />}
    </Labelled>
  );
}

export function Choice({ label, value, options, onChange, testId, hint }: { label: string; value: string; options: readonly (readonly [string, string])[]; onChange: (v: string) => void; testId?: string; hint?: string }) {
  return (
    <Labelled label={label} hint={hint}>
      {(id, by) => (
        <select id={id} className="select" aria-describedby={by} value={value} onChange={(e) => onChange(e.target.value)} data-testid={testId}>
          {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      )}
    </Labelled>
  );
}

export function Several({ legend, options, value, onChange, testId }: { legend: string; options: readonly (readonly [string, string])[]; value: string[]; onChange: (v: string[]) => void; testId?: string }) {
  return (
    <fieldset className="field span-2" style={{ border: 0, padding: 0, margin: 0 }} data-testid={testId}>
      <legend>{legend}</legend>
      <div className="btn-row" style={{ flexWrap: "wrap" }}>
        {options.map(([v, l]) => (
          <label className="check-row" key={v}><input type="checkbox" checked={value.includes(v)} onChange={(e) => onChange(e.target.checked ? [...value, v] : value.filter((x) => x !== v))} data-testid={testId ? `${testId}-${v}` : undefined} /> <span>{l}</span></label>
        ))}
      </div>
    </fieldset>
  );
}

export function Reasons({ items, testId }: { items: FinanceReason[]; testId: string }) {
  if (!items.length) return null;
  return (
    <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }} data-testid={testId}>
      {items.map((r) => <li key={`${r.code}-${r.country ?? ""}`}>{reasonText(r)} <span className="muted">Comes from {WHO[r.who]}.</span></li>)}
    </ul>
  );
}

const TONE: Record<FinanceRecord["state"], string> = { draft: "idle", authorized: "ok", ended: "idle", withdrawn: "failed" };

/** One thing on record: its state, who stated it, how to change or withdraw it. */
export function OnRecord({ kind, tenant, s, title, children, onEdit, onDone, testId }: { kind: RecordKind; tenant?: string | null; s: FinanceSubject; title: string; children?: ReactNode; onEdit?: () => void; onDone: (d: FinanceRecordsOut) => void; testId: string }) {
  const a = useAction();
  const [asked, setAsked] = useState(false);
  const [name, setName] = useState("");
  const r = s.in_force ?? s.newest;
  const d = r.decision;
  const withdraw = async (reason: string) => {
    if (!s.in_force) return;
    const id = s.in_force.record_id;
    if (await a.run(async () => (onDone(await financeApi.withdraw({ kind, record_id: id, reason, full_name: name.trim(), tenant_id: tenant ?? null })), "Withdrawn. It does not count any more."))) setAsked(false);
  };
  return (
    <div className="list-row stack" data-testid={testId} data-key={s.subject_key} data-state={s.state} style={{ gap: 6, overflowWrap: "anywhere" }}>
      <div className="btn-row" style={{ alignItems: "center" }}>
        <strong>{title}</strong>
        <StatusBadge value={TONE[s.state]} label={s.state_label} />
        {s.in_force && s.newest.record_id !== s.in_force.record_id ? <span className="small muted">A newer draft exists. It counts for nothing yet.</span> : null}
      </div>
      {children}
      {d ? (
        <span className="small muted">
          {d.event === "withdrawn" ? `Withdrawn by ${d.person_name} on ${dayOf(d.decided_at)}: ${d.reason}` : `Stated by ${d.person_name} on ${dayOf(d.decided_at)}. ${d.valid_until ? `Counts until ${dayOf(d.valid_until)}.` : "Counts until it is withdrawn."}`}
          {d.adviser_name ? ` Adviser: ${d.adviser_name}, ${d.adviser_qualification} (as stated). ${d.adviser_confirmation}` : ""}
        </span>
      ) : null}
      {r.ends_soon ? <span className="small" data-testid="finance-ends-soon">It ends soon. Somebody should look at it again.</span> : null}
      <div className="btn-row">
        {onEdit ? <button type="button" className="btn btn-sm" onClick={onEdit} data-testid="finance-edit">Open and change</button> : null}
        {s.in_force ? <button type="button" className="btn btn-sm" onClick={() => (a.reset(), setAsked(true))} data-testid="finance-withdraw">Withdraw</button> : null}
      </div>
      {asked ? (
        <ReasonDialog title={`Withdraw ${title}?`} confirmLabel="Withdraw" tone="danger" minLength={5} busy={a.busy} confirmDisabled={!name.trim().includes(" ")} onConfirm={(x) => void withdraw(x)} onCancel={() => setAsked(false)} testId="finance-withdraw-dialog">
          <p>It stops counting at once. What was written stays readable.</p>
          <Text label="Your first and last name" value={name} onChange={setName} max={120} testId="finance-withdraw-name" />
          {a.error ? <ActionStatus a={a} testId="finance-withdraw" /> : null}
        </ReasonDialog>
      ) : null}
      {asked ? null : <ActionStatus a={a} testId="finance-withdraw" />}
    </div>
  );
}

/** The end of every form here: a name, one sentence, and the two ways to save. */
export function Confirmed({ statement, busy, name, onName, ok, onOk, onSave, onClose, children }: { statement: string; busy: boolean; name: string; onName: (v: string) => void; ok: boolean; onOk: (v: boolean) => void; onSave: (confirm: boolean) => void; onClose: () => void; children?: ReactNode }) {
  return (
    <>
      <div className="form-grid">
        {children}
        <Text label="Your first and last name" value={name} onChange={onName} max={120} testId="finance-name" />
      </div>
      <label className="check-row"><input type="checkbox" checked={ok} onChange={(e) => onOk(e.target.checked)} data-testid="finance-accept" /> <span>{statement}</span></label>
      <div className="btn-row">
        <button type="button" className="btn btn-primary" disabled={busy || !ok || !name.trim().includes(" ")} onClick={() => onSave(true)} data-testid="finance-save">{busy ? "Saving…" : "Put on record in my name"}</button>
        <button type="button" className="btn" disabled={busy} onClick={() => onSave(false)} data-testid="finance-draft">Save as a draft</button>
        <button type="button" className="btn" disabled={busy} onClick={onClose}>Close</button>
      </div>
    </>
  );
}
