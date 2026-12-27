"use client";

/** /platform/commercial/rates: what one unit costs at a provider, and exchange rates; every version stays (Mission 45, T30). */
import { useState } from "react";
import type { FxRate, RateCard, Rates } from "../../../contracts/generated";
import { commercialApi } from "../../../lib/commercial-client";
import { formatUtc, humanize } from "../../../lib/format";
import type { ApiMode } from "../../../lib/mode";
import { providerName } from "../../../lib/studio-client";
import { AskDialog, Card, CommercialPage, DataTable, Example, type Ask } from "./kit";
import { SecondPerson } from "./SecondPerson";

const NUMBER = /^\d{1,12}(\.\d{1,12})?$/;
const SOURCE: Ask = { name: "source_ref", label: "Where the figure comes from", wide: true, hint: "For example the price page of the provider and the day you read it.", check: (v) => (v.trim().length < 3 ? "Name the source." : null) };
const STATED = [["NOT_KNOWN", "Not known"], ["NOT_INCLUDED", "Not in the rate"], ["INCLUDED", "In the rate"]] as const;
const statedText = (c: RateCard) =>
  [["Taxes", c.taxes], ["Payment fees", c.fees]].map(([k, v]) => `${k}: ${v === "INCLUDED" ? "in the rate" : v === "NOT_INCLUDED" ? "not in it" : "not known"}`).join(". ");
const EXAMPLE: Ask = { name: "example", label: "This is only an example, not the real figure", kind: "check", optional: true };

function change(now: RateCard, before: RateCard | undefined): string {
  if (!before) return "first version";
  if (now.currency !== before.currency || now.unit !== before.unit) return "other unit or currency";
  const a = Number(before.rate_per_unit), b = Number(now.rate_per_unit);
  if (before.rate_per_unit === null || now.rate_per_unit === null || !a) return "cannot be compared";
  const p = ((b - a) / a) * 100;
  return p === 0 ? "same as before" : `${p > 0 ? "+" : ""}${p.toFixed(1)} % against version ${before.version}`;
}

/** Now in the form of a date-and-time field, in the time of this computer. */
const localNow = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60_000).toISOString().slice(0, 16);

export function RatesView({ mode }: { mode: ApiMode }) {
  const [asking, setAsking] = useState<"rate" | "fx" | null>(null);
  return (
    <CommercialPage<Rates>
      mode={mode}
      eyebrow="Commercial"
      title="Rates of the suppliers"
      subtitle="A rate counts after a second person approved it, for orders from its start on. Orders that were counted already keep their rate; nothing is changed backwards."
      load={commercialApi.rates}
      loadingLabel="Reading the rates…"
    >
      {(r, put) => {
        const lines = new Map<string, RateCard[]>();
        for (const c of r.cards) lines.set(`${c.provider_id}|${c.meter}`, [...(lines.get(`${c.provider_id}|${c.meter}`) ?? []), c]);
        const known = new Map(r.meters.map((m) => [`${m.provider_id}|${m.meter}|${m.unit}`, m]));
        for (const c of r.cards) known.set(`${c.provider_id}|${c.meter}|${c.unit}`, c);
        const missing = r.meters.filter((m) => !lines.get(`${m.provider_id}|${m.meter}`)?.some((c) => c.in_force));
        return (
          <>
            <Card
              title="What one unit costs"
              testId="rates"
              note={missing.length ? `Without a rate: ${missing.map((m) => `${providerName(m.provider_id)}, ${humanize(m.meter).toLowerCase()}`).join("; ")}.` : "Everything that was measured so far has a rate."}
              actions={
                <button type="button" className="btn btn-primary" data-testid="rate-add" disabled={!known.size} onClick={() => setAsking("rate")}>
                  Enter a rate
                </button>
              }
            >
              <DataTable
                testId="rate-table"
                caption="Rates with all their versions"
                empty={known.size ? "No rate was entered yet." : "Nothing was measured yet. As soon as a real order is counted, its unit can get a rate here."}
                head={["Provider", "For", "Version", "Rate", "Change", "Counts from", "Source"]}
                rows={[...lines.values()].flatMap((versions) =>
                  versions.map((c, i) => ({
                    key: `${c.provider_id}-${c.meter}-${c.version}`,
                    cells: [
                      providerName(c.provider_id),
                      `${humanize(c.meter)} (per ${humanize(c.unit).toLowerCase()})`,
                      <span key="v">
                        {c.version} {c.in_force ? <span className="badge badge-ok">In use</span> : null} <Example on={c.example} />
                        <SecondPerson s={c.second} what={`version ${c.version} of this rate`} onDone={async () => put(await commercialApi.rates())} />
                      </span>,
                      <span key="r">
                        {c.rate_per_unit === null ? "not known" : `${c.rate_per_unit} ${c.currency}`}
                        <div className="cell-sub">{statedText(c)}</div>
                      </span>,
                      change(c, versions[i + 1]),
                      formatUtc(c.effective_from),
                      c.source_ref ?? "—",
                    ],
                  })),
                )}
              />
            </Card>
            <Card
              title="Exchange rates to rupees"
              testId="fx"
              note="Without one, amounts in dollars stay in dollars and have no value in rupees."
              actions={
                <button type="button" className="btn btn-primary" data-testid="fx-add" onClick={() => setAsking("fx")}>
                  Enter an exchange rate
                </button>
              }
            >
              <DataTable
                testId="fx-table"
                caption="Exchange rates"
                empty="No exchange rate was entered yet."
                head={["From", "Rupees for one", "Read on", "Source", "Entered"]}
                rows={r.fx.map((f: FxRate) => ({
                  key: f.fx_id,
                  cells: [
                    <span key="c">
                      {f.from_currency} {f.in_force ? <span className="badge badge-ok">In use</span> : null} <Example on={f.example} />
                      <SecondPerson s={f.second} what="this exchange rate" onDone={async () => put(await commercialApi.rates())} />
                    </span>,
                    f.rate ?? "not known",
                    formatUtc(f.as_of),
                    f.source_ref ?? "—",
                    formatUtc(f.created_at),
                  ],
                }))}
              />
            </Card>
            {asking === "rate" ? (
              <AskDialog
                title="Enter a rate"
                confirmLabel="Save the rate"
                testId="rate-dialog"
                onClose={() => setAsking(null)}
                initial={{ start: new Date().toISOString().slice(0, 10) }}
                asks={[
                  { name: "what", label: "For", kind: "select", wide: true, options: [...known].map(([k, m]) => [k, `${providerName(m.provider_id)}: ${humanize(m.meter)} (per ${humanize(m.unit).toLowerCase()})`] as const) },
                  { name: "rate", label: "Cost of one unit", kind: "number", check: (v) => (NUMBER.test(v.trim()) ? null : "Write a number, for example 0.0000025.") },
                  { name: "currency", label: "Currency", kind: "select", options: [["USD", "US dollar"], ["INR", "Rupee"]] },
                  { name: "start", label: "Counts from", kind: "date" },
                  { name: "taxes", label: "Taxes", kind: "select", options: STATED },
                  { name: "fees", label: "Payment fees", kind: "select", options: STATED },
                  SOURCE,
                  EXAMPLE,
                ]}
                onSubmit={async (v) => {
                  const m = known.get(v.what)!;
                  const last = Math.max(0, ...r.cards.filter((c) => c.provider_id === m.provider_id && c.meter === m.meter).map((c) => c.version));
                  put(await commercialApi.addRate({ provider_id: m.provider_id, meter: m.meter, unit: m.unit, rate_per_unit: v.rate.trim(), currency: v.currency as "USD" | "INR", taxes: v.taxes as "NOT_KNOWN", fees: v.fees as "NOT_KNOWN", effective_from: `${v.start}T00:00:00.000Z`, source_ref: v.source_ref.trim(), example: v.example === "yes", expected_version: last }));
                }}
              />
            ) : null}
            {asking === "fx" ? (
              <AskDialog
                title="Enter an exchange rate"
                confirmLabel="Save the exchange rate"
                testId="fx-dialog"
                onClose={() => setAsking(null)}
                initial={{ currency: "USD", at: localNow() }}
                asks={[
                  { name: "currency", label: "From", max: 3, check: (v) => (/^[A-Za-z]{3}$/.test(v.trim()) ? null : "Three letters, for example USD.") },
                  { name: "rate", label: "Rupees for one", kind: "number", check: (v) => (/^\d{1,9}(\.\d{1,9})?$/.test(v.trim()) && Number(v) > 0 ? null : "Write a number above zero.") },
                  { name: "at", label: "Read at", kind: "datetime", hint: "Your local time" },
                  SOURCE,
                  EXAMPLE,
                ]}
                onSubmit={async (v) => put(await commercialApi.addFx({ from_currency: v.currency.trim().toUpperCase(), rate: v.rate.trim(), as_of: new Date(v.at).toISOString(), source_ref: v.source_ref.trim(), example: v.example === "yes" }))}
              />
            ) : null}
          </>
        );
      }}
    </CommercialPage>
  );
}
