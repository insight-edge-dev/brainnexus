"use client";

/**
 * /platform/budgets, the part of the providers (Mission 47, PROPOSED ADR-0079): for each provider what is approved, spent and left, the balance of
 * the account beside it, the prices in use with where they come from, the most the Super Admin accepts for each, and orders whose bill is unclear.
 * Every state is the backend's. Nothing here looks up a price or orders anything.
 */
import Link from "next/link";
import { useEffect, useId, useState, type FormEvent } from "react";
import type { ProviderMoneyLine, ProviderMoneyOut, SpendingBudgetsOut } from "../../contracts/generated";
import { budgetsApi, EACH, HEALTH, PRICE_STATE, priceOf, reservedOf } from "../../lib/budgets-client";
import { formatUtc } from "../../lib/format";
import { balanceText } from "../../lib/guardian-ops-client";
import type { ApiMode } from "../../lib/mode";
import { usdOf } from "../../lib/spending-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { CodeField } from "../m45/parts";
import { Notice } from "../ui/primitives";

export type Proof = { name: string; typed: string; code: string };
type Who = Pick<SpendingBudgetsOut, "code_needed" | "command">;
export const proven = (d: Who, w: Proof): boolean => w.name.trim().includes(" ") && (!d.code_needed || w.code.trim().length >= 12);

/** Who lets more money out: the name, what is typed again, and on a development computer the code of the own terminal. */
export function Proven({ d, w, set, ask }: { d: Who; w: Proof; set: (w: Proof) => void; ask: string }) {
  const id = useId();
  return (
    <>
      <div className="form-grid">
        <div className="field"><label htmlFor={`${id}-n`}>Your first and last name</label><input id={`${id}-n`} className="input" autoComplete="name" maxLength={120} value={w.name} onChange={(e) => set({ ...w, name: e.target.value })} data-testid="budget-name" /></div>
        <div className="field"><label htmlFor={`${id}-t`}>{ask}</label><input id={`${id}-t`} className="input" autoComplete="off" maxLength={60} value={w.typed} onChange={(e) => set({ ...w, typed: e.target.value })} data-testid="budget-typed" /></div>
      </div>
      {d.code_needed && d.command ? <CodeField command={d.command} name={w.name} value={w.code} onChange={(code) => set({ ...w, code })} testId="budget-code" /> : null}
    </>
  );
}

type Shared = { d: SpendingBudgetsOut; onChanged: () => void; onStop: (what: "stop" | "release", provider: string, name: string) => void };

/** `changes`: how many decisions were made on this page; each one is read again here. */
export function ProviderMoney({ mode, changes, ...rest }: { mode: ApiMode; changes: number } & Shared) {
  const r = useSandbox<ProviderMoneyOut>(mode, budgetsApi.providers);
  const { refresh } = r;
  useEffect(() => {
    if (changes) refresh();
  }, [changes, refresh]);
  return (
    <section className="card" aria-labelledby="money-h" data-testid="provider-money">
      <div className="card-head"><div><h2 id="money-h">What each provider costs</h2><p>Your budget here and the balance of the account at the provider are two different things. Both have to be enough.</p></div></div>
      <div className="card-body stack">
        <SectionGate state={r.state} retry={r.retry} what="The providers" testId="provider-money-state" rows={3}>
          {(m) => (
            <>
              <Notice tone="info">{m.source_note} {m.automatic ? "When a price changes and stays inside the most you set, work goes on." : "When the price list changes, orders wait until the new list is confirmed on the page Spending approvals."}</Notice>
              {m.providers.map((x) => <Provider key={x.provider_id} x={x} {...rest} />)}
            </>
          )}
        </SectionGate>
      </div>
    </section>
  );
}

function Provider({ x, d, onChanged, onStop }: { x: ProviderMoneyLine } & Shared) {
  const [form, setForm] = useState<"set" | "remove" | null>(null);
  const a = useAction();
  const month = x.usage[0];
  const w = x.wallet;
  const facts: Array<[string, string]> = [
    ["Approved limit of this installation", x.approved_microcredits === null ? "none of its own" : `${usdOf(x.approved_microcredits)}${x.ever_microcredits === null ? "" : `, ${usdOf(x.ever_microcredits)} of it used since the beginning`}`],
    ["Your budget", x.budgets.length ? x.budgets.map((b) => `${usdOf(b.left_microcredits)} left of ${usdOf(b.max_microcredits)} ${EACH[b.period]}, ${usdOf(reservedOf(b))} reserved`).join("; ") : "not set"],
    ["Begins again", x.renews_at ? formatUtc(x.renews_at) : "no budget with a period"],
    ["Balance of the account", !w || w.balance === null ? "not known" : `${balanceText(w.left, w.unit)} left; ${w.source === "provider" ? "read from the provider" : "stated by a person"}, ${formatUtc(w.as_of)}`],
    ["This month", month ? `${month.orders} orders. Expected at most ${usdOf(month.estimated_microcredits)}, cost ${usdOf(month.actual_microcredits)}, ${usdOf(month.reserved_microcredits)} reserved, ${usdOf(month.unclear_microcredits)} unclear` : "no order yet"],
  ];
  const id = `money-${x.provider_id}`;
  return (
    <article className="stack" aria-labelledby={id} data-testid="provider-line" data-provider={x.provider_id} data-orders={x.may_order ? "yes" : "no"} style={{ gap: 8, borderBottom: "1px solid var(--line-soft)", paddingBottom: 14 }}>
      <div className="row" style={{ justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
        <h3 id={id} style={{ margin: 0 }}>{x.name}</h3>
        <span className="btn-row">
          <span className={`badge badge-${x.may_order ? "ok" : "bad"}`}>{x.may_order ? "May order" : "Orders nothing"}</span>
          <span className={`badge badge-${HEALTH[x.health].tone}`}>{HEALTH[x.health].label}</span>
          <span className={`badge badge-${PRICE_STATE[x.price_state].tone}`}>{PRICE_STATE[x.price_state].label}</span>
        </span>
      </div>
      {x.why_not.length ? <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }} data-testid="provider-why">{x.why_not.map((t) => <li key={t}>{t.charAt(0).toUpperCase() + t.slice(1)}</li>)}</ul> : null}
      {x.health_notes.length ? <p className="small" style={{ margin: 0 }}>{x.health_notes.join(". ")}. <Link href="/platform/guardian/providers">Look at it</Link></p> : null}
      <div className="table-wrap" tabIndex={0} role="region" aria-label={`${x.name}: money`}>
        <table className="table" data-testid="provider-facts"><tbody>{facts.map(([k, v]) => <tr key={k}><th scope="row">{k}</th><td>{v}</td></tr>)}</tbody></table>
      </div>
      {x.unclear.length ? (
        <Notice tone="warn">
          {x.unclear.length === 1 ? "One order may have been charged" : `${x.unclear.length} orders may have been charged`}; the money counts as spent until a person has looked at the bill: {x.unclear.map((u) => `${u.client_name ?? "a test"}, ${formatUtc(u.sent_at)}, up to ${usdOf(u.reserved_micro_usd)}`).join("; ")}. <Link href="/platform/guardian/providers">Settle it</Link>
        </Notice>
      ) : null}
      <p className="small" style={{ margin: 0 }} data-testid="provider-prices-words">{x.price_words} {x.prices_since ? `In use since ${formatUtc(x.prices_since)}. ` : ""}{x.prices_not_confirmed ? `${x.prices_not_confirmed} more are written down but not confirmed, so they are not used. ` : ""}<a href={x.price_page} target="_blank" rel="noreferrer">{x.name}: official price page</a></p>
      {x.prices.length ? (
        <details data-testid="provider-prices">
          <summary>Prices in use ({x.prices.length})</summary>
          <div className="table-wrap" tabIndex={0} role="region" aria-label={`${x.name}: prices`}>
            <table className="table">
              <thead><tr><th scope="col">Model</th><th scope="col">For</th><th scope="col">Price</th><th scope="col">Before</th><th scope="col">Most you accept</th></tr></thead>
              <tbody>{x.prices.map((p) => <tr key={`${p.model_id} ${p.name}`}><th scope="row">{p.model_id}{p.version ? <div className="small muted">list {p.version}</div> : null}</th><td>{p.name}</td><td>{usdOf(p.microcredits)}</td><td>{p.before_microcredits === null ? "the same" : usdOf(p.before_microcredits)}</td><td>{p.most_microcredits === null ? "not set" : usdOf(p.most_microcredits)}</td></tr>)}</tbody>
            </table>
          </div>
          {x.tolerance_percent !== null ? <p className="small muted" style={{ margin: 0 }}>A price or a bill may be {x.tolerance_percent} % higher. Set by {x.ceilings_by}, {formatUtc(x.ceilings_at)}.</p> : null}
        </details>
      ) : null}
      {x.usage.length > 1 ? (
        <details data-testid="provider-usage">
          <summary>Earlier months</summary>
          <ul className="small">{x.usage.slice(1).map((u) => <li key={u.period_start}>From {formatUtc(u.period_start)}: {u.orders} orders, cost {usdOf(u.actual_microcredits)} (expected at most {usdOf(u.estimated_microcredits)}){u.higher ? `, ${u.higher} cost more than expected` : ""}</li>)}</ul>
        </details>
      ) : null}
      <span className="btn-row">
        {x.prices.length ? <button type="button" className="btn btn-sm" aria-expanded={form === "set"} onClick={() => (a.reset(), setForm(form === "set" ? null : "set"))} aria-label={`Most for each price: ${x.name}`} data-testid="provider-most">Most for each price</button> : null}
        {x.tolerance_percent !== null ? <button type="button" className="btn btn-sm" aria-expanded={form === "remove"} onClick={() => (a.reset(), setForm(form === "remove" ? null : "remove"))} aria-label={`Remove the most for each price: ${x.name}`} data-testid="provider-most-remove">Remove it</button> : null}
        {x.stopped ? <button type="button" className="btn btn-sm" onClick={() => onStop("release", x.provider_id, x.name)} aria-label={`End the emergency stop: ${x.name}`} data-testid="provider-release">End the stop</button>
          : <button type="button" className="btn btn-sm btn-danger" onClick={() => onStop("stop", x.provider_id, x.name)} aria-label={`Emergency stop: ${x.name}`} data-testid="provider-stop">Stop this provider</button>}
      </span>
      <ActionStatus a={a} testId="price" />
      {form ? <PriceForm key={form} what={form} x={x} d={d} a={a} onDone={() => (setForm(null), onChanged())} /> : null}
    </article>
  );
}

const plainPrice = (micro: number) => usdOf(micro).replace("USD ", "");
const keyOf = (p: { model_id: string; name: string }) => `${p.model_id} ${p.name}`;

function PriceForm({ what, x, d, a, onDone }: { what: "set" | "remove"; x: ProviderMoneyLine; onDone: () => void } & Pick<Shared, "d"> & { a: ReturnType<typeof useAction> }) {
  const id = useId();
  const [most, setMost] = useState<Record<string, string>>(() => Object.fromEntries(x.prices.map((p) => [keyOf(p), p.most_microcredits === null ? "" : plainPrice(p.most_microcredits)])));
  const [tolerance, setTolerance] = useState(x.tolerance_percent === null ? "" : String(x.tolerance_percent));
  const [reason, setReason] = useState("");
  const [w, setW] = useState<Proof>({ name: "", typed: "", code: "" });
  const lines = x.prices.map((p) => ({ p, value: priceOf(most[keyOf(p)] ?? "") }));
  const percent = /^\d{1,3}$/.test(tolerance.trim()) && Number(tolerance) <= 100 ? Number(tolerance) : null;
  // the server judges it again; here it decides only whether the person is asked
  const more = what === "remove" || x.tolerance_percent === null || x.price_state === "cost" || (percent ?? 0) > x.tolerance_percent || lines.some((l) => (l.value ?? 0) > (l.p.most_microcredits ?? -1));
  const low = lines.filter((l) => l.value !== null && l.value < l.p.microcredits);
  const word = what === "remove" ? "REMOVE" : x.name;
  const filled = what === "remove" || (percent !== null && lines.every((l) => l.value !== null));
  const ready = filled && reason.trim().length >= 3 && (!more || (d.may_raise && w.typed.trim().toUpperCase() === word.toUpperCase() && proven(d, w)));
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!ready) return;
    const proof = { full_name: w.name.trim(), confirmation: w.typed.trim(), ...(d.code_needed ? { code: w.code.trim() } : {}) };
    const ok = await a.run(async () => {
      if (what === "remove") await budgetsApi.pricesRemove(x.provider_id, { version: x.ceilings_version, reason: reason.trim(), ...proof });
      else await budgetsApi.prices(x.provider_id, {
        lines: lines.map((l) => ({ model_id: l.p.model_id, name: l.p.name, most_microcredits: l.value ?? 0 })), tolerance_percent: percent ?? 0, version: x.ceilings_version, reason: reason.trim(), ...(more ? proof : {}),
      });
      return what === "remove" ? `The most for each price of ${x.name} is removed.` : `The most for each price of ${x.name} is recorded.`;
    });
    if (ok) onDone();
  };
  return (
    <form className="stack" onSubmit={(e) => void submit(e)} aria-label={`${what === "remove" ? "Remove the most for each price" : "Most for each price"}: ${x.name}`} data-testid="price-form">
      {what === "remove" ? <p className="small" style={{ margin: 0 }}>After that no price of {x.name} has a maximum of its own, and every changed price list waits for the second person.</p> : (
        <>
          <p className="small" style={{ margin: 0 }}>Say the most you accept for each price. When a price is higher or new, only {x.name} stops; the others go on. This raises no budget.</p>
          <div className="form-grid">
            {lines.map(({ p }, i) => (
              <div className="field" key={keyOf(p)}><label htmlFor={`${id}-${i}`}>{p.model_id}: {p.name} (USD)</label><input id={`${id}-${i}`} className="input" inputMode="decimal" maxLength={12} value={most[keyOf(p)] ?? ""} aria-describedby={`${id}-${i}-h`} onChange={(e) => setMost((o) => ({ ...o, [keyOf(p)]: e.target.value }))} data-testid="price-most" /><span id={`${id}-${i}-h`} className="field-hint">Now {usdOf(p.microcredits)}.</span></div>
            ))}
            <div className="field"><label htmlFor={`${id}-tol`}>May be higher by (%)</label><input id={`${id}-tol`} className="input" inputMode="numeric" maxLength={3} value={tolerance} aria-describedby={`${id}-tol-h`} onChange={(e) => setTolerance(e.target.value)} data-testid="price-tolerance" /><span id={`${id}-tol-h`} className="field-hint">0 to 100. For a price against the confirmed one, and for a bill against what was expected.</span></div>
          </div>
        </>
      )}
      <div className="field"><label htmlFor={`${id}-r`}>Reason</label><input id={`${id}-r`} className="input" maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} data-testid="price-reason" /></div>
      {low.length && what === "set" ? <Notice tone="warn">Below the price of today for {low.map((l) => l.p.name).join("; ")}: {x.name} stops at once.</Notice> : null}
      {more && !d.may_raise ? <Notice tone="warn">This lets more money out than now, and this program may not do that.</Notice> : null}
      {more && d.may_raise ? <Proven d={d} w={w} set={setW} ask={`Type ${word} to confirm`} /> : null}
      <span className="btn-row"><button type="submit" className={`btn ${what === "remove" ? "btn-danger" : "btn-primary"}`} disabled={!ready || a.busy} data-testid="price-submit">{a.busy ? "Recording…" : what === "remove" ? "Remove in my name" : more ? "Allow these prices in my name" : "Save"}</button></span>
    </form>
  );
}
