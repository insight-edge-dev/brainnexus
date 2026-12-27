"use client";

/**
 * /platform/commercial/supplier-bills: invoices of the providers against what was measured, and costs that several clients
 * share (Mission 45, T32 and T33). Nothing entered is changed later: a correction is a new entry.
 */
import { useCallback, useState } from "react";
import type { BillingCase, SharedCost, SharedCosts, SupplierInvoices } from "../../../contracts/generated";
import { commercialApi, indiaDay, money, rupees, typedOf, unitsOf } from "../../../lib/commercial-client";
import { formatInt, formatUtc, humanize } from "../../../lib/format";
import type { ApiMode } from "../../../lib/mode";
import { providerName } from "../../../lib/studio-client";
import { useSandbox } from "../../../lib/use-sandbox";
import { ActionError, ActionStatus, useAction } from "../../m37/common";
import { LoadingState } from "../../ui/primitives";
import { AskDialog, Card, CommercialPage, DataTable, Example, PERSON, REASON, type Ask, type Values } from "./kit";
import { SecondPerson } from "./SecondPerson";

const OUTCOME: Record<string, string> = { INVOICE_ACCEPTED: "Invoice accepted, difference booked as a correction", ASKED_PROVIDER: "Provider was asked", EXPLAINED: "Explained, nothing to correct" };
const BASIS: Record<string, string> = { EQUAL: "In equal parts", USAGE: "By what each client used", WEIGHTS: "By parts that you enter", NOT_SHARED_YET: "Not shared yet" };
const beside = (v: string) => (unitsOf(v, 6) !== null && !v.trim().startsWith("-") ? null : "Write an amount, 0 or more.");
const monthEnd = (month: string) => new Date(Date.UTC(Number(month.slice(0, 4)), Number(month.slice(5, 7)), 0)).toISOString().slice(0, 10);

function caseText(c: BillingCase): string {
  if (c.kind === "MATCH") return "Equal";
  if (c.kind === "NOT_COMPARABLE") return c.unknown_orders ? `Cannot be compared: ${c.unknown_orders} ${c.unknown_orders === 1 ? "order" : "orders"} without an amount` : "Cannot be compared: an amount is missing";
  return `Differs by ${money(c.currency, c.difference_micro)}`;
}

export function SupplierBillsView({ mode }: { mode: ApiMode }) {
  const [entering, setEntering] = useState<Values | null>(null);
  const [deciding, setDeciding] = useState<BillingCase | null>(null);
  const a = useAction();
  return (
    <CommercialPage<SupplierInvoices>
      mode={mode}
      eyebrow="Commercial"
      title="Bills of the suppliers"
      subtitle="Enter what a provider invoiced. The application compares it with its own records, and a person decides about every difference. Several invoices for the same period are compared together."
      load={commercialApi.supplierInvoices}
      loadingLabel="Reading the invoices…"
    >
      {(r, put) => {
        const open = r.cases.filter((c) => c.open);
        const providers = [...new Set([...r.waiting.map((w) => w.provider_id), ...r.invoices.map((i) => i.provider_id)])];
        return (
          <>
            <ActionStatus a={a} testId="bills" />
            {r.new_lines !== null ? (
              <p className="small" role="status" data-testid="bill-entered">
                {formatInt(r.new_lines)} new lines were stored{r.ignored_lines ? `, ${formatInt(r.ignored_lines)} were known already and were ignored` : ""}.
              </p>
            ) : null}
            <Card title="Waiting for a decision" note={open.length ? `${open.length} differences are open.` : "No difference is open."} testId="cases-open">
              <DataTable
                testId="case-table"
                caption="Differences that a person must decide"
                empty="Nothing to decide."
                head={["Provider and invoice", "Invoiced", "In our records", "Result", ""]}
                rows={open.map((c) => ({
                  key: c.case_id,
                  cells: [
                    <span key="p">
                      <strong>{providerName(c.provider_id)}</strong>
                      <div className="cell-sub">{c.invoice_id.startsWith("w29:") ? "Found by a check of a client's usage" : c.invoice_id}</div>
                    </span>,
                    money(c.currency, c.invoiced_micro),
                    <span key="m">
                      {money(c.currency, c.measured_micro)} measured
                      {c.estimated_micro ? <div className="cell-sub">and {money(c.currency, c.estimated_micro)} estimated</div> : null}
                      {c.booked_micro ? <div className="cell-sub">and {money(c.currency, c.booked_micro)} booked by an earlier decision</div> : null}
                    </span>,
                    <span key="r">
                      {caseText(c)}
                      {c.decisions.map((d) => (
                        <div key={d.decided_at} className="cell-sub">
                          {OUTCOME[d.outcome]}, {d.person_name}, {formatUtc(d.decided_at)}
                        </div>
                      ))}
                    </span>,
                    <span key="a" className="btn-row">
                      <button type="button" className="btn btn-sm btn-primary" data-testid="case-decide" onClick={() => setDeciding(c)}>
                        Decide
                      </button>
                      {c.invoice_id.startsWith("w29:") ? null : (
                        <button
                          type="button"
                          className="btn btn-sm"
                          data-testid="case-compare"
                          disabled={a.busy}
                          onClick={() =>
                            void a.run(async () => {
                              put(await commercialApi.compareSupplierInvoice({ provider_id: c.provider_id, invoice_id: c.invoice_id }));
                              return "Compared again.";
                            })
                          }
                        >
                          Compare again
                        </button>
                      )}
                    </span>,
                  ],
                }))}
              />
            </Card>
            <Card
              title="Invoices"
              testId="bills"
              note={r.waiting.length ? `Not entered yet: ${r.waiting.map((w) => `${providerName(w.provider_id)} ${w.month} (${w.orders} orders)`).join(", ")}.` : "There is an invoice for every month with real orders."}
              actions={
                <button
                  type="button"
                  className="btn btn-primary"
                  data-testid="bill-add"
                  disabled={!providers.length}
                  onClick={() => {
                    const w = r.waiting[0];
                    setEntering({ provider_id: w?.provider_id ?? providers[0], revision: "1", ...(w ? { start: `${w.month}-01`, end: monthEnd(w.month) } : {}) });
                  }}
                >
                  Enter an invoice
                </button>
              }
            >
              <DataTable
                testId="bill-table"
                caption="Invoices of the providers"
                empty={providers.length ? "No invoice was entered yet." : "There were no real orders yet, so no provider sends an invoice."}
                head={["Provider", "Invoice", "Period", "Lines", "Result", ""]}
                rows={r.invoices.map((i) => {
                  const c = r.cases.find((x) => x.case_id === i.case_id);
                  return {
                    key: `${i.provider_id}-${i.invoice_id}`,
                    cells: [
                      providerName(i.provider_id),
                      <span key="i">
                        {i.invoice_id} <Example on={i.example} />
                        <div className="cell-sub">{i.revision > 1 ? `corrected, version ${i.revision}` : "as first entered"}</div>
                      </span>,
                      `${indiaDay(i.period_start)} to ${indiaDay(i.period_end, true)}`,
                      <span key="l">
                        {i.lines.map((l) => (
                          <div key={`${l.line_id}-${l.revision}`} className={l.replaced ? "small muted" : "small"}>
                            {humanize(l.meter)}: {l.amount === null ? "amount not known" : `${l.amount} ${i.currency}`}
                            {l.charge === "TAX" ? " (tax)" : l.charge === "PAYMENT_FEE" ? " (payment fee)" : ""}
                            {l.replaced ? " (replaced)" : ""}
                          </div>
                        ))}
                        <div className="cell-sub" data-testid="bill-apart">
                          Price {money(i.currency, i.price_micro)}. Taxes {i.tax_micro === null ? "not named" : money(i.currency, i.tax_micro)}. Payment fees {i.fee_micro === null ? "not named" : money(i.currency, i.fee_micro)}.
                        </div>
                      </span>,
                      c ? caseText(c) : "not compared yet",
                      <button key="a" type="button" className="btn btn-sm" data-testid="bill-correct" onClick={() => setEntering({ provider_id: i.provider_id, invoice_id: i.invoice_id, revision: String(i.revision + 1), currency: i.currency, start: indiaDay(i.period_start), end: indiaDay(i.period_end, true), example: i.example ? "yes" : "", count: String(new Set(i.lines.map((l) => l.line_id)).size), lines: i.lines.filter((l) => !l.replaced && l.meter !== "removed_line").map((l) => `${l.meter}; ${l.amount ?? ""}${CHARGE_WORD[l.charge ?? ""] ? `; ${CHARGE_WORD[l.charge ?? ""]}` : ""}`).join("\n") })}>
                        Enter a corrected version
                      </button>,
                    ],
                  };
                })}
              />
            </Card>
            <Shared mode={mode} />
            {entering ? <EnterBill initial={entering} providers={providers} onClose={() => setEntering(null)} put={put} /> : null}
            {deciding ? (
              <AskDialog
                title={`Decide: ${providerName(deciding.provider_id)}`}
                confirmLabel="Save the decision"
                testId="case-dialog"
                onClose={() => setDeciding(null)}
                asks={[
                  { name: "outcome", label: "Decision", kind: "select", wide: true, options: Object.entries(OUTCOME).filter(([k]) => k !== "INVOICE_ACCEPTED" || deciding.difference_micro !== null) },
                  PERSON,
                  REASON,
                ]}
                onSubmit={async (v) => put(await commercialApi.decideCase(deciding.case_id, { outcome: v.outcome as "EXPLAINED", person_name: v.person_name.trim(), reason: v.reason.trim() }))}
              >
                <p>{caseText(deciding)}. A decision stays in the record and cannot be taken back.</p>
              </AskDialog>
            ) : null}
          </>
        );
      }}
    </CommercialPage>
  );
}

type Charge = "PRICE" | "TAX" | "PAYMENT_FEE";
const CHARGE_WORD: Record<string, string> = { TAX: "tax", PAYMENT_FEE: "fee" };

/** "images; 12.50" per line, with "; tax" or "; fee" for what is no price; the amount may be missing. */
function billLines(typed: string): { meter: string; amount: string | null; charge: Charge }[] | null {
  const out = [];
  for (const raw of typed.split("\n").map((x) => x.trim()).filter(Boolean)) {
    const m = /^([^;]{2,60})(?:;\s*(-?\d{1,12}(?:\.\d{1,6})?)?\s*(?:;\s*(tax|fee|price)?\s*)?)?$/i.exec(raw);
    const meter = m?.[1].trim().toLowerCase().replace(/[^a-z]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 41);
    if (!m || !meter || meter.length < 2) return null;
    const kind = m[3]?.toLowerCase();
    out.push({ meter, amount: m[2] ?? null, charge: kind === "tax" ? ("TAX" as const) : kind === "fee" ? ("PAYMENT_FEE" as const) : ("PRICE" as const) });
  }
  return out.length ? out : null;
}

function EnterBill({ initial, providers, onClose, put }: { initial: Values; providers: string[]; onClose: () => void; put: (r: SupplierInvoices) => void }) {
  const again = Number(initial.revision) > 1;
  return (
    <AskDialog
      title={again ? `Corrected version of ${initial.invoice_id}` : "Enter an invoice"}
      confirmLabel="Save and compare"
      testId="bill-dialog"
      onClose={onClose}
      initial={initial}
      check={(v) => (v.start && v.end && v.start > v.end ? "The period ends before it begins." : null)}
      asks={[
        { name: "provider_id", label: "Provider", kind: "select", options: (again ? [initial.provider_id] : providers).map((p) => [p, providerName(p)] as const) },
        { name: "invoice_id", label: "Number of the invoice", when: () => !again, check: (v) => (/^[A-Za-z0-9][A-Za-z0-9._/-]{0,99}$/.test(v.trim()) ? null : "Letters, digits and . _ / - only.") },
        { name: "start", label: "Period from", kind: "date" },
        { name: "end", label: "Period to", kind: "date" },
        { name: "currency", label: "Currency", kind: "select", options: [["USD", "US dollar"], ["INR", "Rupee"]] },
        { name: "lines", label: "Lines", kind: "area", wide: true, hint: "One line each: what it is for; the amount. For example: Images; 12.50. With a minus when the provider gives something back. Leave the amount out when the invoice does not name it. Write ; tax or ; fee behind a tax or a payment fee, for example: Sales tax; 2.25; tax. Only the price is compared with the orders.", check: (v) => (billLines(v) ? null : "Write each line as: what it is for; amount") },
        { name: "example", label: "This is only an example, not a real invoice", kind: "check", optional: true },
      ]}
      onSubmit={async (v) => {
        const lines = billLines(v.lines)!;
        // a line that the corrected invoice does not have any more counts nothing from now on
        for (let n = lines.length; n < Number(initial.count ?? 0); n++) lines.push({ meter: "removed_line", amount: "0", charge: "PRICE" });
        put(await commercialApi.enterSupplierInvoice({ provider_id: v.provider_id, invoice_id: v.invoice_id.trim(), revision: Number(v.revision), currency: v.currency as "USD", period_start: v.start, period_end: v.end, example: v.example === "yes", lines: lines.map((l, i) => ({ line_id: String(i + 1), meter: l.meter, quantity: null, amount: l.amount, charge: l.charge })) }));
      }}
    />
  );
}

function Shared({ mode }: { mode: ApiMode }) {
  const load = useCallback(() => commercialApi.shared(), []);
  const r = useSandbox<SharedCosts>(mode, load);
  const [asking, setAsking] = useState<SharedCost | "new" | null>(null);
  const [newest, setNewest] = useState<SharedCosts | null>(null);
  if (r.state.status === "error") return <ActionError error={r.state.error} testId="shared-error" />;
  const d = newest ?? r.state.data;
  if (!d) return <LoadingState label="Reading the shared costs…" rows={1} />;
  const old = asking && asking !== "new" ? asking : null;
  const partAsks: Ask[] = d.clients.map((k) => ({ name: `w:${k.tenant_id}`, label: k.name, kind: "number", optional: true, hint: "0 to 1", when: (v) => v.basis === "WEIGHTS", check: (x) => (/^(0(\.\d{1,12})?|1(\.0{1,12})?)$/.test(x.trim()) ? null : "A number from 0 to 1.") }));
  const parts = (v: Values) => d.clients.filter((k) => (v[`w:${k.tenant_id}`] ?? "").trim()).map((k) => ({ client_id: k.tenant_id, weight: v[`w:${k.tenant_id}`].trim() }));
  return (
    <Card
      title="Costs that clients share"
      note="For example a monthly fee. The parts of all clients always add up to the whole. An entry counts after a second person approved its split."
      testId="shared"
      actions={
        <button type="button" className="btn btn-primary" data-testid="shared-add" onClick={() => setAsking("new")}>
          Enter a shared cost
        </button>
      }
    >
      <DataTable
        testId="shared-table"
        caption="Shared costs"
        empty="No shared cost was entered yet."
        head={["Cost", "Period", "Amount", "Shared", ""]}
        rows={d.items.map((s) => ({
          key: s.cost_id,
          cells: [
            <span key="n">
              <strong>{s.name}</strong> <Example on={s.example} /> {s.replaced ? <span className="badge badge-neutral">Replaced</span> : null}
              <div className="cell-sub">{s.source_ref}</div>
              <div className="cell-sub">{s.purpose === "GROWTH" ? "For growing the business" : s.purpose === "OPERATION" ? "For running the business" : "What it is for is not decided"}</div>
              {s.correction_waits ? <div className="cell-sub">A correction waits for a second person. Until then this entry counts.</div> : null}
              <SecondPerson s={s.second} what={`the split of ${s.name}`} onDone={async () => setNewest(await commercialApi.shared())} />
            </span>,
            `${s.period_start} to ${s.period_end}`,
            <span key="a">
              {money(s.currency, s.amount_micro)}
              {s.currency !== "INR" ? <div className="cell-sub">{rupees(s.inr_micropaisa)} in rupees</div> : null}
              <div className="cell-sub">
                Beside it: taxes {s.tax_micro === null ? "not named" : money(s.currency, s.tax_micro)}, payment fees {s.fee_micro === null ? "not named" : money(s.currency, s.fee_micro)}
              </div>
            </span>,
            <span key="s">
              {BASIS[s.basis]}
              {s.shares.map((x) => (
                <div key={x.client_id} className="cell-sub">
                  {x.client_name}: {money(s.currency, x.share_micro)}
                </div>
              ))}
            </span>,
            s.replaced || s.correction_waits || s.second.state === "waiting" || s.second.state === "refused" ? null : (
              <button key="b" type="button" className="btn btn-sm" data-testid="shared-correct" onClick={() => setAsking(s)}>
                {s.basis === "NOT_SHARED_YET" ? "Share it" : "Correct"}
              </button>
            ),
          ],
        }))}
      />
      {asking ? (
        <AskDialog
          title={old ? `New entry for ${old.name}` : "Enter a shared cost"}
          confirmLabel="Save"
          testId="shared-dialog"
          onClose={() => setAsking(null)}
          initial={old ? { name: old.name, category: old.category, amount: String(old.amount_micro / 1_000_000), currency: old.currency, tax: typedOf(old.tax_micro, 6), fee: typedOf(old.fee_micro, 6), start: old.period_start, end: old.period_end, basis: old.basis, purpose: old.purpose ?? "", source_ref: old.source_ref, example: old.example ? "yes" : "" } : {}}
          check={(v) => {
            if (v.start > v.end) return "The period ends before it begins.";
            if (v.basis !== "WEIGHTS") return null;
            const sum = parts(v).reduce((n, x) => n + (unitsOf(x.weight, 12) ?? NaN), 0);
            return sum === 1_000_000_000_000 ? null : `The parts add up to ${sum / 1_000_000_000_000 || 0}. They must add up to exactly 1.`;
          }}
          asks={[
            { name: "name", label: "What it is", check: (v) => (v.trim().length < 3 ? "At least 3 characters." : null) },
            { name: "category", label: "Kind", kind: "select", options: [["subscription", "Monthly or yearly fee"], ["compute", "Computers"], ["storage", "Storage"], ["research", "Research"], ["other", "Something else"]] },
            { name: "amount", label: "Price without taxes and fees", kind: "number", check: (v) => ((unitsOf(v, 6) ?? 0) > 0 ? null : "Write an amount above zero.") },
            { name: "tax", label: "Taxes on the document", kind: "number", optional: true, hint: "As the document names them. Empty: it names none.", check: beside },
            { name: "fee", label: "Payment fees", kind: "number", optional: true, hint: "Empty: it names none.", check: beside },
            { name: "currency", label: "Currency", kind: "select", options: [["INR", "Rupee"], ["USD", "US dollar"]] },
            { name: "start", label: "Period from", kind: "date" },
            { name: "end", label: "Period to", kind: "date" },
            { name: "basis", label: "How it is shared", kind: "select", wide: true, options: Object.entries(BASIS) },
            ...partAsks,
            { name: "purpose", label: "What it is for", kind: "select", wide: true, optional: true, hint: "It decides in which report the cost stands.", options: [["", "Not decided"], ["OPERATION", "Running the business"], ["GROWTH", "Growing the business"]] },
            { name: "source_ref", label: "Document it comes from", wide: true, check: (v) => (v.trim().length < 3 ? "Name the document." : null) },
            { name: "example", label: "This is only an example, not a real cost", kind: "check", optional: true },
            REASON,
          ]}
          onSubmit={async (v) =>
            setNewest(
              await commercialApi.addShared({
                name: v.name.trim(),
                category: v.category as "other",
                provider_id: old?.provider_id ?? null,
                amount_micro: unitsOf(v.amount, 6)!,
                tax_micro: v.tax.trim() ? unitsOf(v.tax, 6) : null,
                fee_micro: v.fee.trim() ? unitsOf(v.fee, 6) : null,
                currency: v.currency,
                period_start: v.start,
                period_end: v.end,
                basis: v.basis as "EQUAL",
                purpose: v.purpose ? (v.purpose as "GROWTH") : null,
                shares: v.basis === "WEIGHTS" ? parts(v) : [],
                source_ref: v.source_ref.trim(),
                example: v.example === "yes",
                replaces: old?.cost_id ?? null,
                reason: v.reason.trim(),
              }),
            )
          }
        />
      ) : null}
    </Card>
  );
}
