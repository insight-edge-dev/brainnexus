"use client";

/**
 * Everything that ends or must be renewed (Mission 45, T25): owner, real end date, proof. A notice stays until somebody records
 * the renewal with its proof. Nothing is renewed or paid here, and a key is only named.
 */
import { useCallback, useId, useState } from "react";
import type { Renewal, RenewalDetail, RenewalIn, RenewalList, RenewalMissing } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import { endText, guardianApi, today, type State } from "../../lib/guardian-ops-client";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionError, ActionStatus, ReasonDialog, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { EmptyState, Notice } from "../ui/primitives";
import { Card, GuardianFrame, StateBadge } from "./GuardianFrame";

const KIND: Record<RenewalIn["kind"], string> = {
  host: "Server", domain: "Domain", certificate: "Certificate", dns_cdn: "Name service or CDN", provider_subscription: "Provider plan", credential: "Key", sign_in_grant: "Sign-in service", storage: "Storage", backup: "Backup", notification: "Alert receiver", other: "Other",
};
const STATUS: Record<Renewal["status"], [State, string]> = {
  ok: ["ok", "Good"], no_end: ["ok", "No end"], unknown: ["unknown", "End not known"], ends_soon: ["warning", "Ends soon"], ran_out: ["critical", "Ran out"], payment_failing: ["critical", "Payment fails"], retired: ["unknown", "Out of use"],
};
const BLOCKS: Record<string, string> = { global: "all work", tenant: "all work of this client", brand: "the work of one brand", platform: "posts to one platform", provider: "orders to one provider", destination: "posts with one link" };

export function RenewalsView({ mode, client = false }: { mode: ApiMode; client?: boolean }) {
  const list = useSandbox<RenewalList>(mode, guardianApi.renewals);
  const act = useAction();
  const [form, setForm] = useState<{ start?: RenewalMissing } | null>(null);
  const [renewing, setRenewing] = useState<Renewal | null>(null);
  const [retiring, setRetiring] = useState<Renewal | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const done = (words: string) => { list.refresh(); return words; };
  return (
    <GuardianFrame mode={mode} client={client} section="renewals" title="Renewals" subtitle="Domains, certificates, plans, keys and storage with their real end date. You are reminded 30, 15, 7, 3 and 1 day before." actions={<button type="button" className="btn btn-primary" onClick={() => (act.reset(), setForm({}))} data-testid="renewal-add">Add an entry</button>}>
      <ActionStatus a={act} testId="renewal" />
      <SectionGate state={list.state} retry={list.retry} what="The renewals" testId="renewals-state" rows={3}>
        {(d) => (
          <div className="stack">
            <Card id="renewals" title="Entries" sub="The most urgent first.">
              {d.items.length ? (
                <div className="table-wrap" tabIndex={0} role="region" aria-label="Renewals">
                  <table className="data-table">
                    <thead><tr><th scope="col">What</th><th scope="col">Ends</th><th scope="col">State</th><th scope="col">Owner</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
                    <tbody>
                      {d.items.map((r) => (
                        <tr key={r.asset_id} data-testid="renewal" data-status={r.status}>
                          <th scope="row">
                            <strong>{r.name}</strong>
                            <div className="small muted">{KIND[r.kind]}{r.vendor ? ` · ${r.vendor}` : ""}{r.secret_name ? ` · ${r.secret_name}` : ""}{client || r.tenant_id === "platform-operator" ? "" : ` · ${r.tenant_id}`}</div>
                            {r.blocks_level ? <div className="small">{r.blocks_now ? "Stops now: " : "Stops after its end: "}{BLOCKS[r.blocks_level]}{["brand", "platform", "provider", "destination"].includes(r.blocks_level) ? ` (${r.blocks_key})` : ""}</div> : null}
                          </th>
                          <td data-label="Ends"><div>{endText(r)}<div className="small muted">{r.auto_renew === "yes" ? "Renews by itself" : r.auto_renew === "no" ? "Does not renew by itself" : "Automatic renewal not known"}</div></div></td>
                          <td data-label="State"><div><StateBadge state={STATUS[r.status][0]} label={STATUS[r.status][1]} /></div></td>
                          <td data-label="Owner"><div>{r.owner_name}<div className="small muted">Proof: {r.proof} ({r.proof_on})</div></div></td>
                          <td>
                            <div className="row" style={{ gap: "0.35rem", flexWrap: "wrap" }}>
                              <button type="button" className="btn btn-sm" onClick={() => (act.reset(), setRenewing(r))} data-testid="renewal-renew">Record renewal</button>
                              <button type="button" className="btn btn-sm" onClick={() => setOpen(open === r.asset_id ? null : r.asset_id)} aria-expanded={open === r.asset_id}>History</button>
                              <button type="button" className="btn btn-sm" onClick={() => (act.reset(), setRetiring(r))}>Out of use</button>
                            </div>
                            {open === r.asset_id ? <History mode={mode} r={r} /> : null}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : <EmptyState icon="calendar" title="Nothing entered yet">Add what this {client ? "client" : "installation"} depends on, with its end date and where you read it.</EmptyState>}
            </Card>
            {d.not_listed.length ? (
              <Card id="missing" title="Not entered yet" sub="This installation can depend on these. Nobody has said when they end, so nobody will be warned.">
                <ul className="list">
                  {d.not_listed.map((m) => (
                    <li key={`${m.kind}-${m.name}`} className="list-row" data-testid="renewal-missing">
                      <div className="grow"><div className="list-title">{m.name}</div><div className="list-sub">{KIND[m.kind]}{m.secret_name ? ` · ${m.secret_name}` : ""}</div></div>
                      <button type="button" className="btn btn-sm" onClick={() => (act.reset(), setForm({ start: m }))}>Enter…</button>
                    </li>
                  ))}
                </ul>
              </Card>
            ) : null}
          </div>
        )}
      </SectionGate>
      {form ? <AddForm key={form.start?.name ?? "new"} client={client} start={form.start} busy={act.busy} error={act.error} onCancel={() => (act.reset(), setForm(null))} onSend={(b) => void act.run(async () => { await guardianApi.addRenewal(null, b); setForm(null); return done(`Entered: ${b.name}.`); })} /> : null}
      {renewing ? <RenewForm key={renewing.asset_id} r={renewing} busy={act.busy} error={act.error} onCancel={() => (act.reset(), setRenewing(null))} onSend={(proof, end, on, proofOn) => void act.run(async () => { await guardianApi.renew(renewing, { version: renewing.version, end_known: end, ends_on: end === "date" ? on : null, proof, proof_on: proofOn }); setRenewing(null); return done(`Recorded for ${renewing.name}.`); })} /> : null}
      {retiring ? (
        <ReasonDialog title={`Take ${retiring.name} out of use?`} confirmLabel="Out of use" minLength={5} busy={act.busy} testId="retire-dialog" onCancel={() => setRetiring(null)} onConfirm={(reason) => void act.run(async () => { await guardianApi.retire(retiring, { version: retiring.version, reason }); setRetiring(null); return done(`${retiring.name} is out of use. Its history stays.`); })}>
          <p>You will not be reminded of it any more{retiring.blocks_now ? ", and what it stopped goes on" : ""}. Do this only when nothing uses it.</p>
          {act.error ? <ActionError error={act.error} /> : null}
        </ReasonDialog>
      ) : null}
    </GuardianFrame>
  );
}

function History({ mode, r }: { mode: ApiMode; r: Renewal }) {
  const load = useCallback(() => guardianApi.renewal(r), [r]);
  const h = useSandbox<RenewalDetail>(mode, load);
  return (
    <SectionGate state={h.state} retry={h.retry} what="The history" testId="renewal-history" rows={1}>
      {(d) => <ol className="small">{d.events.map((e, i) => <li key={i}>{formatUtc(e.at)} · {e.event} by {e.actor}{typeof e.detail.ends_on === "string" ? ` · until ${e.detail.ends_on}` : ""}{typeof e.detail.proof === "string" ? ` · ${e.detail.proof}` : ""}</li>)}</ol>}
    </SectionGate>
  );
}

type End = RenewalIn["end_known"];
function EndFields({ end, on, setEnd, setOn }: { end: End; on: string; setEnd: (e: End) => void; setOn: (d: string) => void }) {
  const id = useId();
  return (
    <>
      <fieldset className="fieldset">
        <legend>When does it end?</legend>
        {(["date", "no_end", "unknown"] as const).map((e) => (
          <label key={e} className="check-row"><input type="radio" name={`${id}-e`} checked={end === e} onChange={() => setEnd(e)} data-testid={`end-${e}`} /> {e === "date" ? "On a date" : e === "no_end" ? "It has no end" : "I do not know"}</label>
        ))}
      </fieldset>
      {end === "date" ? <div className="field"><label htmlFor={`${id}-d`}>Last day it works</label><input id={`${id}-d`} type="date" className="input" required value={on} onChange={(e) => setOn(e.target.value)} data-testid="end-date" /></div> : null}
    </>
  );
}

function RenewForm({ r, busy, error, onCancel, onSend }: { r: Renewal; busy: boolean; error: unknown; onCancel: () => void; onSend: (proof: string, end: End, on: string, proofOn: string) => void }) {
  const id = useId();
  const [end, setEnd] = useState<End>("date");
  const [on, setOn] = useState("");
  const [proofOn, setProofOn] = useState(today());
  return (
    <ReasonDialog title={`Renewal of ${r.name}`} confirmLabel="Record it" minLength={5} reasonLabel="Proof: where do you see the new date? (invoice, contract, page of the vendor)" busy={busy} confirmDisabled={(end === "date" && !on) || !proofOn} testId="renew-dialog" onCancel={onCancel} onConfirm={(proof) => onSend(proof, end, on, proofOn)}>
      <p>Recorded now: {endText(r)}. Renew it with the vendor first. This only records what you see there.</p>
      <EndFields end={end} on={on} setEnd={setEnd} setOn={setOn} />
      <div className="field"><label htmlFor={`${id}-p`}>Day of the proof</label><input id={`${id}-p`} type="date" className="input" max={today()} value={proofOn} onChange={(e) => setProofOn(e.target.value)} /></div>
      {error ? <ActionError error={error} testId="renew-error" /> : null}
    </ReasonDialog>
  );
}

function AddForm({ client, start, busy, error, onCancel, onSend }: { client: boolean; start?: RenewalMissing; busy: boolean; error: unknown; onCancel: () => void; onSend: (b: RenewalIn) => void }) {
  const id = useId();
  const [v, setV] = useState({ kind: (start?.kind ?? "domain") as RenewalIn["kind"], name: start?.name ?? "", vendor: "", owner: "", secret: start?.secret_name ?? "", auto: "unknown" as NonNullable<RenewalIn["auto_renew"]>, level: start?.blocks_level ?? "", key: start?.blocks_key ?? "" });
  const [end, setEnd] = useState<End>("date");
  const [on, setOn] = useState("");
  const set = (k: keyof typeof v) => (e: { target: { value: string } }) => setV((x) => ({ ...x, [k]: e.target.value }));
  const levels = client ? ["tenant", "brand", "platform", "provider", "destination"] : ["global", "platform", "provider"];
  const needsKey = ["brand", "platform", "provider", "destination"].includes(v.level);
  return (
    <ReasonDialog
      title="Add an entry" confirmLabel="Save" minLength={5} reasonLabel="Proof: where did you read the date? (invoice, contract, page of the vendor)" busy={busy} testId="renewal-dialog"
      confirmDisabled={v.name.trim().length < 2 || v.owner.trim().length < 2 || (end === "date" && !on) || (needsKey && !v.key.trim())} onCancel={onCancel}
      onConfirm={(proof) => onSend({ kind: v.kind, name: v.name.trim(), vendor: v.vendor.trim() || null, owner_name: v.owner.trim(), secret_name: v.secret.trim() || null, end_known: end, ends_on: end === "date" ? on : null, auto_renew: v.auto, payment: "unknown", proof, proof_on: today(), blocks_level: (v.level || null) as RenewalIn["blocks_level"], blocks_key: needsKey ? v.key.trim() : null, brand_id: null })}
    >
      <Notice tone="info">Never enter a key or a password. Its name is enough.</Notice>
      <div className="field"><label htmlFor={`${id}-k`}>Kind</label><select id={`${id}-k`} className="select" value={v.kind} onChange={set("kind")}>{Object.entries(KIND).map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select></div>
      <div className="field"><label htmlFor={`${id}-n`}>Name</label><input id={`${id}-n`} className="input" value={v.name} maxLength={160} onChange={set("name")} data-testid="renewal-name" /></div>
      <div className="field"><label htmlFor={`${id}-v`}>Vendor (optional)</label><input id={`${id}-v`} className="input" value={v.vendor} maxLength={160} onChange={set("vendor")} /></div>
      <div className="field"><label htmlFor={`${id}-o`}>Who takes care of it</label><input id={`${id}-o`} className="input" value={v.owner} maxLength={120} onChange={set("owner")} data-testid="renewal-owner" /></div>
      <div className="field"><label htmlFor={`${id}-s`}>Name of the setting with its key (optional)</label><input id={`${id}-s`} className="input" value={v.secret} maxLength={210} placeholder="SAMPLE_API_KEY" autoComplete="off" onChange={set("secret")} /></div>
      <EndFields end={end} on={on} setEnd={setEnd} setOn={setOn} />
      <div className="field"><label htmlFor={`${id}-a`}>Does it renew by itself?</label><select id={`${id}-a`} className="select" value={v.auto} onChange={set("auto")}><option value="unknown">I do not know</option><option value="yes">Yes</option><option value="no">No</option></select></div>
      <div className="field"><label htmlFor={`${id}-l`}>What must stop when it has ended?</label><select id={`${id}-l`} className="select" value={v.level} onChange={set("level")}><option value="">Nothing, only warn</option>{levels.map((l) => <option key={l} value={l}>{BLOCKS[l]}</option>)}</select></div>
      {needsKey ? <div className="field"><label htmlFor={`${id}-b`}>Which one?</label><input id={`${id}-b`} className="input" value={v.key} maxLength={500} onChange={set("key")} /></div> : null}
      {error ? <ActionError error={error} testId="renewal-dialog-error" /> : null}
    </ReasonDialog>
  );
}
