"use client";

/** Balances of the providers, their errors, backups and the receivers of alerts (Mission 45, T20, T21, T24). For the Super Admin. */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { BackupHealth, BalanceStatementList, OpenOrder, OpenOrderList, ProviderErrorList, ProviderHealth, ProviderPlan, ProviderPlanIn, ProviderPlanTestIn, ProviderRunway, Receiver, ReceiverIn, ReceiverList, ServedModel, StudioCatalogueState } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import { amountFrom, balanceText, guardianApi, valueText } from "../../lib/guardian-ops-client";
import type { ApiMode } from "../../lib/mode";
import { studioApi } from "../../lib/studio-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionError, ActionStatus, ReasonDialog, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { ConnectorRecordsCard } from "../m46/ConnectorRecords";
import { ProviderKeysCard } from "../m47/ProviderKeys";
import { EmptyState, Notice } from "../ui/primitives";
import { Card, GuardianFrame, StateBadge } from "./GuardianFrame";

const NAME: Record<string, string> = { openai: "OpenAI", elevenlabs: "ElevenLabs", heygen: "HeyGen" };
const CLASS: Record<string, string> = {
  billing: "Payment", quota: "Credit used up", hard_limit: "Spending limit", sign_in: "Key refused", rate: "Too many at once", transient: "No answer or a short fault", order: "The order itself", own_stop: "Stopped by us", unknown: "Not known",
};
const pname = (p: string) => NAME[p] ?? p;

export function ProviderHealthView({ mode }: { mode: ApiMode }) {
  const r = useSandbox<ProviderHealth>(mode, guardianApi.providers);
  const act = useAction();
  const [stating, setStating] = useState<ProviderRunway | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  return (
    <GuardianFrame mode={mode} section="providers" title="Providers" subtitle="The keys, how long each balance lasts and what went wrong with orders. Nothing is topped up automatically.">
      <ProviderKeysCard mode={mode} />
      <ActionStatus a={act} testId="balance" />
      <SectionGate state={r.state} retry={r.retry} what="The balances" testId="runway-state">
        {(d) => (
          <Card id="runway" title="Balances" sub="A balance older than 7 days counts as not known.">
            <div className="table-wrap" tabIndex={0} role="region" aria-label="Balances">
              <table className="data-table">
                <thead><tr><th scope="col">Provider</th><th scope="col">Left</th><th scope="col">Lasts</th><th scope="col">State</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
                <tbody>
                  {d.runway.map((x) => (
                    <tr key={x.provider_id} data-testid="runway" data-provider={x.provider_id} data-state={x.state}>
                      <th scope="row">{pname(x.provider_id)}<div className="small muted">{x.as_of ? `${x.source === "provider" ? "Read from the provider" : `Stated by ${x.person_name}`}, ${formatUtc(x.as_of)}` : "No balance stated"}</div></th>
                      <td data-label="Left"><div>{balanceText(x.left, x.unit)}{x.used_since ? <div className="small muted">{balanceText(x.used_since, x.unit)} used or held since then</div> : null}</div></td>
                      <td data-label="Lasts"><div>{x.days_left === null ? (x.state === "ok" ? "nothing used lately" : "not known") : `about ${x.days_left} day(s)`}{x.spike ? <div className="small">The last day used {x.spike} times more than usual.</div> : null}</div></td>
                      <td data-label="State"><div><StateBadge state={x.state} /><div className="small muted">{x.reason}</div></div></td>
                      <td>
                        <div className="row" style={{ gap: "0.35rem", flexWrap: "wrap" }}>
                          <button type="button" className="btn btn-sm" data-testid="balance-state" onClick={() => (act.reset(), setStating(x))}>State the balance…</button>
                          <button type="button" className="btn btn-sm" aria-expanded={open === x.provider_id} onClick={() => setOpen(open === x.provider_id ? null : x.provider_id)}>Earlier</button>
                        </div>
                        {open === x.provider_id ? <Statements mode={mode} provider={x.provider_id} /> : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        )}
      </SectionGate>
      <ReadBalance mode={mode} onRead={r.retry} />
      {r.state.data ? <Plans rows={r.state.data.plans} onChange={r.refresh} /> : null}
      {r.state.data ? <Models rows={r.state.data.models} /> : null}
      <ConnectorRecordsCard mode={mode} />
      <OpenOrders mode={mode} />
      <Errors mode={mode} />
      {stating ? <BalanceForm key={stating.provider_id} x={stating} busy={act.busy} error={act.error} onCancel={() => (act.reset(), setStating(null))} onSend={(amount, name, at, proof) => void act.run(async () => { await guardianApi.balance({ provider_id: stating.provider_id, unit: stating.unit, amount, as_of: at, person_name: name, proof }); setStating(null); r.refresh(); return `Recorded for ${pname(stating.provider_id)}.`; })} /> : null}
    </GuardianFrame>
  );
}

const PLAN: Record<ProviderPlan["state"], { state: "ok" | "warning" | "critical" | "unknown"; label: string; text: string }> = {
  not_recorded: { state: "unknown", label: "Not recorded", text: "Nobody recorded the plan, so a change is not noticed." },
  recorded: { state: "ok", label: "On record", text: "Another plan than this one stops the orders until the right was tested." },
  changed: { state: "critical", label: "Orders wait", text: "The plan changed. Orders go on after somebody tested whether it still allows them." },
  tested: { state: "ok", label: "Tested", text: "The plan includes what we order and allows commercial use." },
  refused: { state: "critical", label: "Orders wait", text: "The plan does not allow our orders. Change the plan at the provider, then record it here." },
};

/** The plan each account has. After a change its orders wait until a person tested the right again (V4C08). */
function Plans({ rows, onChange }: { rows: ProviderPlan[]; onChange: () => void }) {
  const act = useAction();
  const [ask, setAsk] = useState<{ x: ProviderPlan; what: "plan" | "test" } | null>(null);
  const close = () => (act.reset(), setAsk(null));
  const save = (fn: () => Promise<ProviderPlan>) => void act.run(async () => {
    const n = await fn();
    setAsk(null);
    onChange();
    return `Recorded for ${pname(n.provider_id)}. ${n.orders_wait ? "Its orders wait." : "Its orders are not held back."}`;
  });
  return (
    <Card id="plans" title="Plans" sub="ElevenLabs names its plan when its balance is read. For OpenAI and HeyGen a person records it. Nothing is bought or changed here.">
      <ActionStatus a={act} testId="plan" />
      <ul className="list">{rows.map((x) => (
        <li key={x.provider_id} className="list-row" data-testid="provider-plan" data-plan-of={x.provider_id} data-state={x.state} style={{ flexWrap: "wrap" }}>
          <StateBadge state={PLAN[x.state].state} label={PLAN[x.state].label} />
          <div className="grow" style={{ minWidth: 220 }}>
            <div className="list-title">{pname(x.provider_id)}{x.plan ? ` · ${x.plan}` : ""}</div>
            <div className="list-sub" style={{ whiteSpace: "normal" }}>{PLAN[x.state].text}</div>
            {x.history.length ? <details className="small"><summary>What was recorded ({x.history.length})</summary><ol>{x.history.map((h) => <li key={h.record_id}>{formatUtc(h.recorded_at)} · {h.kind === "plan" ? `Plan ${h.plan}${h.changed ? " (changed)" : ""}` : h.orders_included && h.commercial_use ? "Tested: allowed" : `Tested: ${h.orders_included ? "" : "our orders are not included. "}${h.commercial_use ? "" : "commercial use is not allowed."}`} · {h.person_name ?? "read from the provider"} · {h.proof}</li>)}</ol></details> : null}
          </div>
          <button type="button" className="btn btn-sm" data-testid="plan-state" onClick={() => (act.reset(), setAsk({ x, what: "plan" }))}>Record the plan…</button>
          {x.record_id ? <button type="button" className="btn btn-sm" data-testid="plan-test" onClick={() => (act.reset(), setAsk({ x, what: "test" }))}>Record a test…</button> : null}
        </li>))}</ul>
      {ask?.what === "plan" ? <PlanForm key={ask.x.provider_id} x={ask.x} busy={act.busy} error={act.error} onCancel={close} onSend={(b) => save(() => guardianApi.statePlan(b))} /> : null}
      {ask?.what === "test" ? <PlanTestForm key={ask.x.provider_id} x={ask.x} busy={act.busy} error={act.error} onCancel={close} onSend={(b) => save(() => guardianApi.testPlan(ask.x.provider_id, b))} /> : null}
    </Card>
  );
}

const PROOF = "Proof: where did you see it? (page of the account, contract)";

function PlanForm({ x, busy, error, onCancel, onSend }: { x: ProviderPlan; busy: boolean; error: unknown; onCancel: () => void; onSend: (b: ProviderPlanIn) => void }) {
  const id = useId();
  const [plan, setPlan] = useState(x.plan ?? "");
  const [other, setOther] = useState(false);
  const [name, setName] = useState("");
  return (
    <ReasonDialog title={`Plan at ${pname(x.provider_id)}`} confirmLabel="Record it" minLength={5} reasonLabel={PROOF} busy={busy} confirmDisabled={!plan.trim() || name.trim().length < 3} testId="plan-dialog" onCancel={onCancel} onConfirm={(proof) => onSend({ provider_id: x.provider_id, plan: plan.trim(), other_conditions: other, person_name: name.trim(), proof })}>
      {x.plan ? <p>Another plan, or other conditions, makes every order at {pname(x.provider_id)} wait until the right was tested.</p> : <p>This is the first record. It stops nothing.</p>}
      <div className="field"><label htmlFor={`${id}-p`}>Plan, as the account names it</label><input id={`${id}-p`} className="input" value={plan} maxLength={120} onChange={(e) => setPlan(e.target.value)} data-testid="plan-name" /></div>
      {x.plan ? <label className="check-row"><input type="checkbox" checked={other} onChange={(e) => setOther(e.target.checked)} data-testid="plan-other" /> The same plan, but its conditions changed</label> : null}
      <div className="field"><label htmlFor={`${id}-n`}>Who read it</label><input id={`${id}-n`} className="input" value={name} maxLength={120} autoComplete="name" onChange={(e) => setName(e.target.value)} data-testid="plan-person" /></div>
      {error ? <ActionError error={error} testId="plan-dialog-error" /> : null}
    </ReasonDialog>
  );
}

function PlanTestForm({ x, busy, error, onCancel, onSend }: { x: ProviderPlan; busy: boolean; error: unknown; onCancel: () => void; onSend: (b: ProviderPlanTestIn) => void }) {
  const id = useId();
  const [found, setFound] = useState<{ orders?: boolean; use?: boolean }>({});
  const [name, setName] = useState("");
  const ask = (k: "orders" | "use", words: string) => (
    <fieldset className="fieldset">
      <legend>{words}</legend>
      {[true, false].map((v) => <label key={String(v)} className="check-row"><input type="radio" name={`${id}-${k}`} checked={found[k] === v} onChange={() => setFound({ ...found, [k]: v })} data-testid={`plan-${k}-${v ? "yes" : "no"}`} /> {v ? "Yes" : "No"}</label>)}
    </fieldset>
  );
  return (
    <ReasonDialog title={`Test the right at ${pname(x.provider_id)}`} confirmLabel="Record what I found" minLength={5} reasonLabel={PROOF} busy={busy} confirmDisabled={found.orders === undefined || found.use === undefined || name.trim().length < 3} testId="plan-test-dialog" onCancel={onCancel} onConfirm={(proof) => onSend({ record_id: x.record_id!, orders_included: found.orders!, commercial_use: found.use!, person_name: name.trim(), proof })}>
      <p>Open the account and look at the plan {x.plan}. Two times yes lets the orders go on; one no holds them back. No order is sent for this.</p>
      {ask("orders", "Does the plan include the models and functions we order?")}
      {ask("use", "Does the plan allow commercial use of the results?")}
      <div className="field"><label htmlFor={`${id}-n`}>Who looked</label><input id={`${id}-n`} className="input" value={name} maxLength={120} autoComplete="name" onChange={(e) => setName(e.target.value)} data-testid="plan-test-person" /></div>
      {error ? <ActionError error={error} testId="plan-test-dialog-error" /> : null}
    </ReasonDialog>
  );
}

const FIT: Record<string, string> = { ok: "As ordered", critical: "Another model", unknown: "Not named" };

/** Which model each provider says it used, beside the one we ordered (T27). */
function Models({ rows }: { rows: ServedModel[] }) {
  return (
    <Card id="models" title="Models in the answers" sub="The newest answer for each model. A dated version of the ordered model fits. Pictures, voices and films come without a name.">
      {rows.length ? <ul className="list">{rows.map((x) => (
        <li key={`${x.provider_id}-${x.ordered}`} className="list-row" data-testid="served-model" data-state={x.state}>
          <StateBadge state={x.state} label={FIT[x.state]} />
          <div className="grow"><div className="list-title">{pname(x.provider_id)} · ordered {x.ordered}</div><div className="list-sub" style={{ whiteSpace: "normal" }}>{x.served ? `The answer names ${x.served}` : "The answer names no model"} ({formatUtc(x.at)}).{x.state === "critical" ? " Test the model again before you rely on it. The emergency switch stops this provider." : ""}</div></div>
        </li>))}</ul> : <EmptyState icon="check" title="No order yet since this is recorded" />}
    </Card>
  );
}

/** The one balance a provider tells by itself. A person asks for it; nothing asks by a timer. */
function ReadBalance({ mode, onRead }: { mode: ApiMode; onRead: () => void }) {
  const s = useSandbox<StudioCatalogueState>(mode, studioApi.catalogue);
  const act = useAction();
  return (
    <Card id="read-balance" title="Read a balance from the provider" sub="ElevenLabs tells the credits of its account when it is asked. For OpenAI and HeyGen a person states the balance above.">
      <SectionGate state={s.state} retry={s.retry} what="The last reading" testId="read-balance-state" rows={1}>
        {(d) => (
          <div className="stack">
            <p data-testid="read-balance-last">{d.credits ? <>ElevenLabs: last read {formatUtc(d.credits.read_at)}, {balanceText(d.credits.left, "credits")} left of {balanceText(d.credits.allowed, "credits")}.</> : "ElevenLabs: not read yet."}</p>
            <div className="row">
              <button type="button" className="btn btn-sm" data-testid="read-balance" disabled={act.busy || !d.switch.on} aria-describedby={d.switch.on ? undefined : "read-balance-why"} onClick={() => void act.run(async () => {
                await studioApi.readCredits();
                s.retry();
                onRead();
                return "The balance was read and stored.";
              })}>{act.busy ? "Reading…" : "Read it now"}</button>
              {d.switch.on ? null : <span id="read-balance-why" className="small muted" data-testid="read-balance-why">{d.switch.not_possible_here ?? <>Reading from the providers is switched off. A Super Admin switches it on in the <Link href="/avatar-studio/lists">Avatar & Voice Studio</Link>.</>}</span>}
            </div>
            <ActionStatus a={act} testId="read-balance" />
          </div>
        )}
      </SectionGate>
    </Card>
  );
}

function Statements({ mode, provider }: { mode: ApiMode; provider: string }) {
  const load = useCallback(() => guardianApi.statements(provider), [provider]);
  const s = useSandbox<BalanceStatementList>(mode, load);
  return (
    <SectionGate state={s.state} retry={s.retry} what="Earlier balances" testId="statements" rows={1}>
      {(d) => d.items.length ? <ol className="small">{d.items.map((x) => <li key={x.recorded_at}>{formatUtc(x.as_of)} · {balanceText(x.amount, x.unit)} · {x.person_name} · {x.proof}</li>)}</ol> : <p className="small muted">None.</p>}
    </SectionGate>
  );
}

function BalanceForm({ x, busy, error, onCancel, onSend }: { x: ProviderRunway; busy: boolean; error: unknown; onCancel: () => void; onSend: (amount: number, name: string, at: string, proof: string) => void }) {
  const id = useId();
  const [amount, setAmount] = useState("");
  const [name, setName] = useState("");
  const [at, setAt] = useState(() => new Date().toISOString().slice(0, 16));
  const n = amountFrom(amount, x.unit);
  const when = new Date(`${at}Z`);
  return (
    <ReasonDialog title={`Balance of ${pname(x.provider_id)}`} confirmLabel="Record it" minLength={5} reasonLabel="Proof: where did you see it? (page of the account, invoice)" busy={busy} confirmDisabled={n === null || name.trim().length < 3 || Number.isNaN(when.getTime())} testId="balance-dialog" onCancel={onCancel} onConfirm={(proof) => onSend(n!, name.trim(), when.toISOString(), proof)}>
      <p>Open the account of the provider and copy what it says now. This buys nothing.</p>
      <div className="field"><label htmlFor={`${id}-a`}>{x.unit === "credits" ? "Credits left" : "Money left, in US dollars"}</label><input id={`${id}-a`} className="input" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} aria-invalid={amount !== "" && n === null} data-testid="balance-amount" />{amount !== "" && n === null ? <span className="field-hint">Enter a number{x.unit === "credits" ? " without decimals" : ", for example 12.50"}.</span> : null}</div>
      <div className="field"><label htmlFor={`${id}-t`}>Seen at (UTC)</label><input id={`${id}-t`} type="datetime-local" className="input" value={at} onChange={(e) => setAt(e.target.value)} /></div>
      <div className="field"><label htmlFor={`${id}-n`}>Who read it</label><input id={`${id}-n`} className="input" value={name} maxLength={120} autoComplete="name" onChange={(e) => setName(e.target.value)} data-testid="balance-name" /></div>
      {error ? <ActionError error={error} testId="balance-dialog-error" /> : null}
    </ReasonDialog>
  );
}

const CHARGED = { yes: "The provider has charged it.", no: "The provider charged nothing.", unknown: "Nobody knows yet whether it was charged." };

/** Orders whose outcome nobody knows: never sent again, their amount reserved, until the provider or a person with evidence says what happened. */
export function OpenOrders({ mode }: { mode: ApiMode }) {
  const o = useSandbox<OpenOrderList>(mode, guardianApi.openOrders);
  const act = useAction();
  const [x, setX] = useState<OpenOrder | null>(null);
  return (
    <Card id="open-orders" title="Orders without a known outcome" sub="They are not sent again, and their amount stays reserved. The provider is asked where it can be; otherwise a person settles them with the bill.">
      <ActionStatus a={act} testId="settle" />
      <SectionGate state={o.state} retry={o.retry} what="The orders without a known outcome" testId="open-orders-state">
        {(d) => d.items.length ? (
          <ul className="list">{d.items.map((i) => (
            <li key={i.request_id} className="list-row" data-testid="open-order" data-needs-person={i.needs_person} style={{ flexWrap: "wrap" }}>
              <StateBadge state={i.needs_person ? "warning" : "unknown"} label={i.needs_person ? "Settle it" : "Still waiting"} />
              <div className="grow" style={{ minWidth: 220 }}>
                <div className="list-title">{pname(i.provider_id)} · {i.operation} · {i.client_name ?? i.tenant_id}{i.brand_name ? `, ${i.brand_name}` : ""}</div>
                <div className="list-sub" style={{ whiteSpace: "normal" }}>Sent {formatUtc(i.sent_at)}. {i.why} {i.needs_person ? CHARGED[i.charged] : ""} Reserved: {balanceText(i.reserved_micro_usd, "usd_micro")}.{i.provider_ref ? <> Number at the provider: <code style={{ overflowWrap: "anywhere" }}>{i.provider_ref}</code></> : null}</div>
              </div>
              {i.needs_person && !i.you_may_settle ? <span className="small muted" data-testid="open-order-who">A billing approver of this client settles it. The Super Admin invites one on the client’s team page.</span> : null}
              {i.you_may_settle ? <button type="button" className="btn btn-sm" data-testid="open-order-settle" onClick={() => (act.reset(), setX(i))}>Settle…</button> : null}
            </li>))}</ul>
        ) : <EmptyState icon="check" title="Every order has a known outcome" />}
      </SectionGate>
      {x ? <SettleForm key={x.request_id} x={x} busy={act.busy} error={act.error} onCancel={() => (act.reset(), setX(null))} onSend={(charged, evidence) => void act.run(async () => { await guardianApi.settleOrder(x.request_id, { tenant_id: x.tenant_id, charged_usd: charged, evidence }); setX(null); o.refresh(); return charged ? "The cost is recorded." : "Recorded: nothing was charged. The amount is free again."; })} /> : null}
    </Card>
  );
}

function SettleForm({ x, busy, error, onCancel, onSend }: { x: OpenOrder; busy: boolean; error: unknown; onCancel: () => void; onSend: (charged: string | null, evidence: string) => void }) {
  const id = useId();
  const [paid, setPaid] = useState<"yes" | "no" | null>(null);
  const [usd, setUsd] = useState("");
  const good = /^[0-9]{1,6}(\.[0-9]{1,6})?$/.test(usd.trim()) && Number(usd) > 0;
  return (
    <ReasonDialog title={`Settle the order at ${pname(x.provider_id)}`} confirmLabel="Record it" minLength={5} reasonLabel="Evidence: where did you see it? (invoice, page of the account)" busy={busy} confirmDisabled={paid === null || (paid === "yes" && !good)} onCancel={onCancel} onConfirm={(why) => onSend(paid === "yes" ? usd.trim() : null, why)} testId="settle-dialog">
      <p>Look in the account of the provider for an order sent {formatUtc(x.sent_at)}. This is recorded once and cannot be changed. Nothing is ordered or paid here.</p>
      <fieldset className="field" style={{ border: 0, padding: 0, margin: 0 }}>
        <legend>Was it charged?</legend>
        <label className="check-row"><input type="radio" name={`${id}-p`} checked={paid === "yes"} onChange={() => setPaid("yes")} data-testid="settle-yes" /> Yes</label>
        <label className="check-row"><input type="radio" name={`${id}-p`} checked={paid === "no"} onChange={() => setPaid("no")} data-testid="settle-no" /> No, the account shows nothing for it</label>
      </fieldset>
      {paid === "yes" ? <div className="field"><label htmlFor={`${id}-u`}>Charged, in US dollars</label><input id={`${id}-u`} className="input" inputMode="decimal" value={usd} maxLength={13} onChange={(e) => setUsd(e.target.value)} data-testid="settle-usd" /></div> : null}
      {error ? <ActionError error={error} testId="settle-error" /> : null}
    </ReasonDialog>
  );
}

function Errors({ mode }: { mode: ApiMode }) {
  const [days, setDays] = useState(7);
  const load = useCallback(() => guardianApi.errors(days), [days]);
  const e = useSandbox<ProviderErrorList>(mode, load);
  return (
    <Card id="errors" title="Errors of orders" sub="From the recorded orders. Test orders are left out." actions={<select className="select" aria-label="Period" value={days} onChange={(x) => setDays(Number(x.target.value))} style={{ width: "auto" }}><option value={1}>Last day</option><option value={7}>Last 7 days</option><option value={30}>Last 30 days</option></select>}>
      <SectionGate state={e.state} retry={e.retry} what="The errors" testId="errors-state">
        {(d) => d.total ? (
          <div className="stack">
            <div className="row" style={{ flexWrap: "wrap", gap: "0.5rem" }}>{d.counts.map((c) => <span key={`${c.provider_id}-${c.error_class}`} className="badge badge-neutral" data-testid="error-count">{pname(c.provider_id)}: {CLASS[c.error_class] ?? c.error_class} · {c.count}</span>)}</div>
            <div className="table-wrap" tabIndex={0} role="region" aria-label="Errors">
              <table className="data-table">
                <thead><tr><th scope="col">When</th><th scope="col">Order</th><th scope="col">What</th><th scope="col">What the system did</th></tr></thead>
                <tbody>{d.items.map((x) => (
                  <tr key={x.request_id} data-testid="provider-error" data-class={x.error_class}>
                    <th scope="row" className="small">{formatUtc(x.at)}</th>
                    <td data-label="Order"><div>{pname(x.provider_id)} · {x.operation}<div className="small muted">{x.tenant_id}{x.brand_id ? ` · ${x.brand_id}` : ""}</div></div></td>
                    <td data-label="What"><div>{CLASS[x.error_class] ?? x.error_class}<div className="small muted">{[x.provider_code, x.http_status ? `answer ${x.http_status}` : null].filter(Boolean).join(" · ") || "no code reported"}</div></div></td>
                    <td data-label="What the system did"><div>{x.what_happened}{x.needs_settling ? <div className="small"><strong>A person must settle it.</strong></div> : null}</div></td>
                  </tr>))}</tbody>
              </table>
            </div>
          </div>
        ) : <EmptyState icon="check" title="No error in this period" />}
      </SectionGate>
    </Card>
  );
}

const Q: [string, string, string][] = [["backup_age", "Newest backup", "hours"], ["restore_check", "Restore check", "days"], ["restore_time", "Time a restore takes", "minutes"], ["backup_away", "Copy away from the server", "yes"]];

export function BackupsView({ mode }: { mode: ApiMode }) {
  const b = useSandbox<BackupHealth>(mode, guardianApi.backups);
  return (
    <GuardianFrame mode={mode} section="backups" title="Backups" subtitle="Read from the records of the backup and restore scripts. A backup counts once a restore of it was checked.">
      <SectionGate state={b.state} retry={b.retry} what="The backups" testId="backups-state">
        {(d) => (<>
          <Card id="backups" title="State of the backups">
            <ul className="list">
              {Q.map(([k, label, unit]) => { const a = d.answers[k]; return a ? (
                <li key={k} className="list-row" data-testid="backup-answer" data-key={k} data-state={a.state}>
                  <StateBadge state={a.state} />
                  <div className="grow"><div className="list-title">{label}: {k === "backup_age" || k === "restore_check" ? (a.value === null ? "not known" : `${valueText(a.value, unit)} ago`) : valueText(a.value, unit)}</div><div className="list-sub" style={{ whiteSpace: "normal" }}>{a.text}</div></div>
                </li>) : null; })}
            </ul>
            <p className="small muted">{d.backup_at ? `Newest backup: ${formatUtc(d.backup_at)}, ${d.backup_where}.` : "No backup found."}{d.failed_at ? ` Last failed attempt: ${formatUtc(d.failed_at)}.` : ""}{d.restore_at ? ` Last restore check: ${formatUtc(d.restore_at)}.` : ""}</p>
            {d.restore_problems.length ? <Notice tone="bad">{d.restore_problems.join(" · ")}</Notice> : null}
            <details className="small"><summary>How to make a backup and check it</summary><pre style={{ whiteSpace: "pre-wrap", margin: "6px 0 0" }}>./dev.sh sandbox backup{"\n"}./dev.sh sandbox restore-check</pre><p>The check restores the newest backup into a database of its own, checks its tables, walls between clients and audit trail, and removes that database again.</p></details>
          </Card>
          <CopiesAway a={d.away} />
        </>)}
      </SectionGate>
    </GuardianFrame>
  );
}

const sizeText = (n: number) => (n >= 1e8 ? `${(n / 1e9).toFixed(2)} GB` : `${(n / 1e6).toFixed(1)} MB`);

/** Encrypted copies that survive the loss of this computer. What is decided is typed by a person in a terminal, never here. */
function CopiesAway({ a }: { a: BackupHealth["away"] }) {
  const { key, destination: to } = a;
  const missing = [key ? null : "a public key", to ? null : "an approved destination", to && !a.sending ? "the switch for sending" : null].filter(Boolean);
  return (
    <Card id="copies-away" title="Encrypted copies away from this computer">
      {a.problem ? <Notice tone="bad">{a.problem}</Notice> : null}
      <p data-testid="copies-missing">{missing.length ? `Still missing: ${missing.join(", ")}. Until then nothing is sent.` : "Everything is decided. A copy is sent when a person or a timer starts it."}</p>
      <dl className="kv">
        <dt>Public key</dt><dd>{key ? `${key.keys.map((k) => `${k.slice(0, 12)}…`).join(", ")}, recorded by ${key.recorded_by}, ${formatUtc(key.recorded_at)}` : "none"}</dd>
        <dt>Destination</dt><dd style={{ overflowWrap: "anywhere" }}>{to ? `${to.kind === "disk" ? "Disk" : "Store"} ${to.address} (${to.region}), approved by ${to.approved_by}, ${formatUtc(to.approved_at)}` : "none"}</dd>
        <dt>Kept</dt><dd>{to ? `${to.keep_days} days. Nothing is deleted by the application.` : "not decided"}</dd>
      </dl>
      {a.copies.length ? (
        <ul className="list">
          {a.copies.map((c) => (
            <li key={c.name} className="list-row" data-testid="backup-copy" data-copy={c.name}>
              <div className="grow" style={{ minWidth: 0 }}>
                <div className="list-title">{c.name} · {sizeText(c.bytes)}</div>
                <div className="list-sub" style={{ whiteSpace: "normal" }}>
                  {c.sent_at ? `Sent ${formatUtc(c.sent_at)}, keep until ${c.keep_until ? formatUtc(c.keep_until) : "not known"}. ${c.found ? "Found unchanged" : "Not found, or changed,"} ${c.looked_at ? formatUtc(c.looked_at) : ""}.` : "Encrypted on this computer, not sent."}{" "}
                  {c.returned_at ? `${c.returned_ok ? "Opened and compared" : "Opened, and it did not fit,"} ${formatUtc(c.returned_at)}.` : "Nobody has opened it again yet."}
                </div>
                <details className="small"><summary>What it holds</summary><ul>{c.holds.map((h) => <li key={h.file}>{h.file}, {sizeText(h.bytes)}</li>)}</ul><p style={{ overflowWrap: "anywhere" }}>SHA-256 {c.sha256}</p></details>
              </div>
            </li>
          ))}
        </ul>
      ) : <EmptyState icon="info" title="No encrypted copy yet" />}
      <details className="small"><summary>How a copy is made</summary><pre style={{ whiteSpace: "pre-wrap", margin: "6px 0 0" }}>./dev.sh sandbox away status{"\n"}./dev.sh sandbox away make{"\n"}./dev.sh sandbox away send</pre><p>The key and the destination are decided by a person in a terminal. This computer knows only the public key and cannot open a copy again.</p></details>
    </Card>
  );
}

export function ReceiversView({ mode }: { mode: ApiMode }) {
  const l = useSandbox<ReceiverList>(mode, guardianApi.receivers);
  const act = useAction();
  const [adding, setAdding] = useState(false);
  const wait = (r: Receiver, minutes: number) => act.run(async () => { await guardianApi.changeReceiver(r.receiver_id, { version: r.version, enabled: r.enabled, min_severity: r.min_severity, after_minutes: minutes }); l.refresh(); return `${r.name} is told after ${minutes} minutes without an answer.`; });
  const change = (r: Receiver, enabled: boolean) => act.run(async () => { await guardianApi.changeReceiver(r.receiver_id, { version: r.version, enabled, min_severity: r.min_severity }); l.refresh(); return `${r.name} is switched ${enabled ? "on" : "off"}.`; });
  return (
    <GuardianFrame mode={mode} section="receivers" title="Alert receivers" subtitle="Where alerts go besides this application, so that they reach somebody who is not looking at it." actions={<button type="button" className="btn btn-primary" data-testid="receiver-add" onClick={() => (act.reset(), setAdding(true))}>Add a receiver</button>}>
      <ActionStatus a={act} testId="receiver" />
      <SectionGate state={l.state} retry={l.retry} what="The receivers" testId="receivers-state">
        {(d) => (
          <div className="stack">
            {d.delivery_enabled ? null : <Notice tone="warn"><span data-testid="delivery-off">Sending is switched off on this server (BN_ALERT_DELIVERY_ENABLED). Alerts are only shown in the application.</span></Notice>}
            <Card id="receivers" title="Receivers" sub="Only the title, the severity and the page are sent. No text of a client.">
              {d.items.length && !d.items.some((r) => r.step === 2 && r.enabled) ? <Notice tone="info"><span data-testid="no-second-step">Nobody is asked when an alert stays without an answer. Add a second person as the second step.</span></Notice> : null}
              {d.items.length ? <ul className="list">{d.items.map((r) => (
                <li key={r.receiver_id} className="list-row" data-testid="receiver" style={{ flexWrap: "wrap" }}>
                  <StateBadge state={r.enabled ? "ok" : "unknown"} label={r.enabled ? "On" : "Off"} />
                  <div className="grow" style={{ minWidth: 200 }}><div className="list-title">{r.name} · {r.kind === "telegram" ? "Telegram" : "Webhook"}</div><div className="list-sub" style={{ whiteSpace: "normal" }}><span data-testid="receiver-step">{r.step === 2 ? `Second step: after ${r.after_minutes} minutes without an answer` : "At once"}</span> · {r.min_severity === "critical" ? "Only what needs action now" : "Every warning"} · setting {r.secret_name}{r.last_delivery ? ` · last: ${r.last_delivery.result === "delivered" ? "delivered" : `not delivered (${r.last_delivery.code})`}${r.last_delivery.at ? `, ${formatUtc(r.last_delivery.at)}` : ""}${r.last_delivery.stand_in ? ", test network" : ""}` : " · nothing sent yet"}</div></div>
                  {r.step === 2 && r.after_minutes ? <select className="select" style={{ width: "auto" }} aria-label={`Minutes ${r.name} waits for an answer`} data-testid="receiver-wait" disabled={act.busy} value={r.after_minutes} onChange={(e) => void wait(r, Number(e.target.value))}>{[...new Set([5, 10, 15, 30, 60, 120, 240, r.after_minutes])].sort((a, b) => a - b).map((m) => <option key={m} value={m}>{m} minutes</option>)}</select> : null}
                  <button type="button" className="btn btn-sm" disabled={act.busy} onClick={() => void act.run(async () => { const x = await guardianApi.testReceiver(r.receiver_id); l.refresh(); if (x.result === "delivered") return `The test message arrived (${x.receipt}).`; throw new Error(x.code === "DELIVERY_OFF" ? "Not sent: sending is switched off on this server." : `Not delivered: ${x.code}.`); })}>Send a test</button>
                  <button type="button" className="btn btn-sm" disabled={act.busy} data-testid="receiver-switch" onClick={() => void change(r, !r.enabled)}>{r.enabled ? "Switch off" : "Switch on"}</button>
                </li>))}</ul> : <EmptyState icon="alert" title="No receiver yet">Alerts are shown only in this application.</EmptyState>}
            </Card>
          </div>
        )}
      </SectionGate>
      {adding ? <ReceiverForm busy={act.busy} error={act.error} onCancel={() => (act.reset(), setAdding(false))} onSend={(b) => void act.run(async () => { await guardianApi.addReceiver(b); setAdding(false); l.refresh(); return `${b.name} is added and still off. Send a test, then switch it on.`; })} /> : null}
    </GuardianFrame>
  );
}

function ReceiverForm({ busy, error, onCancel, onSend }: { busy: boolean; error: unknown; onCancel: () => void; onSend: (b: ReceiverIn) => void }) {
  const id = useId();
  const [v, setV] = useState({ kind: "telegram" as ReceiverIn["kind"], secret: "BN_ALERT_SENDER", target: "BN_ALERT_CHAT", low: false, second: false, minutes: 30 });
  const names = (kind: ReceiverIn["kind"], second: boolean) => ({ kind, second, secret: kind === "telegram" ? "BN_ALERT_SENDER" : `BN_ALERT_WEBHOOK${second ? "_SECOND" : ""}`, target: `BN_ALERT_CHAT${second ? "_SECOND" : ""}` });
  const waits = Number.isInteger(v.minutes) && v.minutes >= 5 && v.minutes <= 1440;
  const good = (s: string) => /^BN_ALERT_[A-Z0-9_]{2,60}$/.test(s);
  return (
    <ReasonDialog title="Add a receiver of alerts" confirmLabel="Add it" minLength={2} reasonLabel="Name" busy={busy} testId="receiver-dialog" confirmDisabled={(v.second && !waits) || !good(v.secret) || (v.kind === "telegram" && !good(v.target))} onCancel={onCancel} onConfirm={(name) => onSend({ kind: v.kind, name: name.slice(0, 120), secret_name: v.secret, target_name: v.kind === "telegram" ? v.target : null, min_severity: v.low ? "warning" : "critical", step: v.second ? 2 : 1, after_minutes: v.second ? v.minutes : null })}>
      <Notice tone="info">Enter only the names of the settings. A person with access to the server puts the values there.</Notice>
      <div className="field"><label htmlFor={`${id}-k`}>Kind</label><select id={`${id}-k`} className="select" value={v.kind} onChange={(e) => setV({ ...v, ...names(e.target.value as ReceiverIn["kind"], v.second) })}><option value="telegram">Telegram</option><option value="webhook">Webhook (an address that takes messages)</option></select></div>
      <div className="field"><label htmlFor={`${id}-w`}>When it is told</label><select id={`${id}-w`} className="select" value={v.second ? "2" : "1"} onChange={(e) => setV({ ...v, ...names(v.kind, e.target.value === "2") })}><option value="1">At once</option><option value="2">Second step: when nobody has answered</option></select></div>
      {v.second ? <div className="field"><label htmlFor={`${id}-m`}>Minutes to wait for an answer</label><input id={`${id}-m`} className="input" type="number" min={5} max={1440} value={v.minutes} onChange={(e) => setV({ ...v, minutes: Number(e.target.value) })} /><span className="field-hint">5 to 1440. An answer is &quot;I have seen it&quot; on the alert, given by a person.</span></div> : null}
      <div className="field"><label htmlFor={`${id}-s`}>{v.kind === "telegram" ? "Setting with the key of the sender" : "Setting with the address"}</label><input id={`${id}-s`} className="input" value={v.secret} onChange={(e) => setV({ ...v, secret: e.target.value })} /><span className="field-hint">Begins with BN_ALERT_.</span></div>
      {v.kind === "telegram" ? <div className="field"><label htmlFor={`${id}-t`}>Setting with the chat</label><input id={`${id}-t`} className="input" value={v.target} onChange={(e) => setV({ ...v, target: e.target.value })} /></div> : null}
      <label className="check-row"><input type="checkbox" checked={v.low} onChange={(e) => setV({ ...v, low: e.target.checked })} /> Send warnings too, not only what needs action now</label>
      {error ? <ActionError error={error} testId="receiver-dialog-error" /> : null}
    </ReasonDialog>
  );
}
