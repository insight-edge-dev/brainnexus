"use client";

/** What a client would like to have, chosen here and taken out as a file (Mission 46). Making the file stores and buys nothing. */
import { useId, useState } from "react";
import type { ClientSelectionFile, SelectionChoice, SelectionCosts, SelectionOffer } from "../../contracts/generated";
import { creditsOrUnknown, rupeesOfPaisa } from "../../lib/commercial-client";
import { clientSelectionApi } from "../../lib/search-client";
import { ActionError, useAction } from "../m37/common";
import { Notice } from "../ui/primitives";

interface Line { brand: string; format: string; pieces: string }
const NEW = "new:"; // a brand that is not set up yet; several of them stay apart
const NEW_BRANDS = [1, 2, 3];

const whole = (v: string, most: number) => /^\d{1,6}$/.test(v.trim()) && Number(v) >= 1 && Number(v) <= most;

function choiceOf(plan: string, every: "month" | "year", extras: Record<string, string>, lines: Line[], offer: SelectionOffer): SelectionChoice {
  const brands = new Map<string, SelectionChoice["brands"][number]>();
  for (const l of lines) {
    const b = brands.get(l.brand) ?? { brand: l.brand.startsWith(NEW) ? null : l.brand, pieces: [] };
    b.pieces.push({ channel: offer.formats.find((f) => f.format === l.format)?.channel ?? "", format: l.format, pieces_per_month: Number(l.pieces) });
    brands.set(l.brand, b);
  }
  return { plan, pay_every: every, extras: Object.entries(extras).filter(([, n]) => n.trim()).map(([extra, n]) => ({ extra, count: Number(n) })), brands: [...brands.values()] };
}

function save(f: ClientSelectionFile): void {
  const url = URL.createObjectURL(new Blob([f.text], { type: "application/json" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = f.filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

export function SelectionForm({ offer }: { offer: SelectionOffer }) {
  const id = useId();
  const a = useAction();
  const [planId, setPlan] = useState(offer.plans[0]?.plan ?? "");
  const [every, setEvery] = useState<"month" | "year">("month");
  const [extras, setExtras] = useState<Record<string, string>>({});
  const [lines, setLines] = useState<Line[]>([]);
  const [made, setMade] = useState<ClientSelectionFile | null>(null);
  const plan = offer.plans.find((p) => p.plan === planId);
  if (!plan) return <Notice tone="warn">No plan is offered today, so nothing can be chosen.</Notice>;
  const formats = offer.formats.filter((f) => plan.formats.includes(f.format));
  const brands = [...offer.brands.map((b) => [b.brand, b.name] as const), ...NEW_BRANDS.map((n) => [`${NEW}${n}`, `New brand ${n}`] as const)];
  const change = (fn: () => void) => {
    setMade(null); // what was calculated belongs to another choice now
    fn();
  };
  const put = (i: number, v: Partial<Line>) => change(() => setLines(lines.map((l, k) => (k === i ? { ...l, ...v } : l))));
  const bad = lines.some((l) => !whole(l.pieces, offer.most_pieces)) || Object.values(extras).some((n) => n.trim() && !whole(n, offer.most_extras));
  const make = () => a.run(async () => setMade(await clientSelectionApi.file(choiceOf(planId, every, extras, lines, offer))));
  return (
    <section className="card" aria-labelledby={`${id}-h`} data-testid="selection-form">
      <div className="card-head"><h2 id={`${id}-h`}>Choose what you would like to have</h2></div>
      <div className="card-body stack">
        <p className="small muted" style={{ margin: 0 }}>This is a wish. It stores nothing here, buys nothing and switches nothing on. You get a file that can be read in below.</p>
        <div className="form-grid">
          <div className="field">
            <label htmlFor={`${id}-p`}>Plan</label>
            <select id={`${id}-p`} className="select" value={planId} disabled={a.busy} data-testid="selection-plan"
              onChange={(e) => change(() => { setPlan(e.target.value); setExtras({}); setLines([]); })}>
              {offer.plans.map((p) => <option key={p.plan} value={p.plan}>{p.name}{p.priced ? "" : " (no approved price)"}</option>)}
            </select>
            <span className="field-hint">
              A month: {rupeesOfPaisa(plan.price_month_paisa)}. A year: {rupeesOfPaisa(plan.price_year_paisa)}. Before tax.{plan.example ? " These are examples, not prices of the owner." : ""}
            </span>
          </div>
          <div className="field">
            <label htmlFor={`${id}-e`}>Calculate for</label>
            <select id={`${id}-e`} className="select" value={every} disabled={a.busy} data-testid="selection-every" onChange={(e) => change(() => setEvery(e.target.value as "month" | "year"))}>
              <option value="month">One month</option>
              <option value="year">One year</option>
            </select>
          </div>
          {plan.extras.map((x) => (
            <div className="field" key={x.extra}>
              <label htmlFor={`${id}-x-${x.extra}`}>How many: {x.name}</label>
              <input id={`${id}-x-${x.extra}`} className="input" type="number" min={1} max={offer.most_extras} value={extras[x.extra] ?? ""} disabled={a.busy} placeholder="none"
                data-testid={`selection-extra-${x.extra}`} onChange={(e) => change(() => setExtras({ ...extras, [x.extra]: e.target.value }))} />
              <span className="field-hint">{rupeesOfPaisa(x.price_paisa)} for one</span>
            </div>
          ))}
        </div>
        {lines.map((l, i) => (
          <div className="toolbar" key={i} style={{ alignItems: "end", padding: 0, border: 0 }} data-testid="selection-line">
            <div className="field">
              <label htmlFor={`${id}-b${i}`}>Brand</label>
              <select id={`${id}-b${i}`} className="select" value={l.brand} disabled={a.busy} onChange={(e) => put(i, { brand: e.target.value })}>
                {brands.map(([k, name]) => <option key={k} value={k}>{name}</option>)}
              </select>
            </div>
            <div className="field">
              <label htmlFor={`${id}-f${i}`}>Kind of content</label>
              <select id={`${id}-f${i}`} className="select" value={l.format} disabled={a.busy} onChange={(e) => put(i, { format: e.target.value })}>
                {formats.map((f) => <option key={f.format} value={f.format}>{f.label} on {f.channel_label}</option>)}
              </select>
            </div>
            <div className="field">
              <label htmlFor={`${id}-n${i}`}>Pieces a month</label>
              <input id={`${id}-n${i}`} className="input" type="number" min={1} max={offer.most_pieces} value={l.pieces} disabled={a.busy} data-testid={`selection-pieces-${i}`} onChange={(e) => put(i, { pieces: e.target.value })} />
            </div>
            <button type="button" className="btn btn-sm" disabled={a.busy} aria-label={`Remove line ${i + 1}`} onClick={() => change(() => setLines(lines.filter((_, k) => k !== i)))}>Remove</button>
          </div>
        ))}
        {bad ? <p className="field-error" style={{ margin: 0 }} data-testid="selection-amounts">Amounts are whole numbers: 1 to {offer.most_pieces} pieces, 1 to {offer.most_extras} of an extra.</p> : null}
        <span className="btn-row">
          <button type="button" className="btn btn-sm" disabled={a.busy || !formats.length} data-testid="selection-add-line" onClick={() => change(() => setLines([...lines, { brand: brands[0][0], format: formats[0].format, pieces: "" }]))}>
            Add content for a brand
          </button>
          <button type="button" className="btn btn-primary btn-sm" disabled={a.busy || bad} data-testid="selection-make" onClick={() => void make()}>Calculate and make the file</button>
        </span>
        {a.error ? <ActionError error={a.error} /> : null}
        {made ? (
          <div className="stack" data-testid="selection-made">
            <CostsTable costs={made.costs} />
            <span className="btn-row"><button type="button" className="btn btn-primary btn-sm" data-testid="selection-save" onClick={() => save(made)}>Save the file</button></span>
          </div>
        ) : null}
      </div>
    </section>
  );
}

export function CostsTable({ costs }: { costs: SelectionCosts }) {
  return (
    <>
      <div className="table-wrap" tabIndex={0} role="region" aria-label="Costs">
        <table className="table" data-testid="selection-costs">
          <thead><tr><th scope="col">What</th><th scope="col">How many</th><th scope="col">Costs</th></tr></thead>
          <tbody>
            {costs.lines.map((l, i) => <tr key={i}><td>{l.text}</td><td>{l.count}</td><td>{rupeesOfPaisa(l.amount_paisa)}</td></tr>)}
            <tr><th scope="row">Together for one {costs.period}, before tax</th><td /><td data-testid="selection-total">{costs.total_paisa === null ? "cannot be calculated" : <strong>{rupeesOfPaisa(costs.total_paisa)}</strong>}</td></tr>
          </tbody>
        </table>
      </div>
      {costs.missing.length ? <Notice tone="warn">The costs cannot be calculated. {costs.missing.join(" ")}</Notice> : null}
      {costs.needed_microcredits !== null ? <p className="small muted" style={{ margin: 0 }}>The content needs {creditsOrUnknown(costs.needed_microcredits)} credits. The plan with the extras has {creditsOrUnknown(costs.included_microcredits)}.</p> : null}
      {costs.example ? <p className="small muted" style={{ margin: 0 }}>At least one price is an example and not a price of the owner.</p> : null}
    </>
  );
}
