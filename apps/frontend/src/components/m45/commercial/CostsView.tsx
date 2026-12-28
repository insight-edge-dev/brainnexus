"use client";

/**
 * /platform/commercial/costs: what the suppliers cost, by whatever a person wants to know it, down to the single order, and
 * equal work of different engines side by side (Mission 45, T31 and T46). Only for the Super Admin; clients never see it.
 */
import { useCallback, useState } from "react";
import type { CostReport, CostSum, EngineReport, OrderOut } from "../../../contracts/generated";
import { CLASS_TEXT, NOT_KNOWN, commercialApi, money, rupees, say } from "../../../lib/commercial-client";
import { formatInt, formatUtc, humanize, platformLabel } from "../../../lib/format";
import type { ApiMode } from "../../../lib/mode";
import { providerName } from "../../../lib/studio-client";
import { useSandbox } from "../../../lib/use-sandbox";
import { ActionError, ActionStatus, useAction } from "../../m37/common";
import { KpiCard, LoadingState, Notice } from "../../ui/primitives";
import { AskDialog, Card, CommercialPage, DataTable, Example, REASON } from "./kit";
import { Beside, GrowthPart, OperationPart, total } from "./ReportParts";

const GROUPS = [
  ["provider", "Provider"],
  ["client", "Client"],
  ["brand", "Brand"],
  ["platform", "Platform"],
  ["role", "Agent"],
  ["department", "Department"],
  ["workflow", "Workflow"],
  ["format", "Kind of content"],
  ["piece", "Piece"],
  ["attempt", "Attempt"],
  ["operation", "Kind of order"],
  ["model", "Engine"],
  ["part", "Part of a piece"],
  ["file", "File"],
  ["day", "Day"],
] as const;
const today = () => new Date(Date.now() + 5.5 * 3600_000).toISOString().slice(0, 10);
const daysAgo = (n: number) => new Date(Date.now() + 5.5 * 3600_000 - n * 86400_000).toISOString().slice(0, 10);

function groupName(group: string, g: { value?: string | null; name?: string | null; client_name?: string | null }): string {
  if (g.value === null || g.value === undefined) return "Not linked to one";
  if (group === "file") return [`File ${g.value.slice(0, 8)}`, g.name, g.client_name].filter(Boolean).join(" · ");
  const n =
    group === "provider" ? providerName(g.value) : group === "platform" ? platformLabel(g.value) : group === "attempt" ? (g.value === "1" ? "First attempt" : `Attempt ${g.value}`) : ["operation", "part", "department"].includes(group) ? humanize(g.value) : null;
  const name = g.name ?? n ?? (["role", "workflow", "piece"].includes(group) ? "Name not stored" : g.value);
  return g.client_name ? `${name} · ${g.client_name}` : name;
}

const orders = (n: number) => `${formatInt(n)} ${n === 1 ? "order" : "orders"}`;

function Amount({ s, k }: { s: CostSum; k: string }) {
  const x = s.classes[k];
  if (!x || !x.orders) return <span className="muted">—</span>;
  if (k === "unknown") return <strong>{orders(x.orders)}</strong>;
  return (
    <>
      <div>{x.without_inr === x.orders ? money("USD", x.usd_micro) : rupees(x.inr_micropaisa)}</div>
      <div className="cell-sub">
        {orders(x.orders)}{x.without_inr && x.without_inr !== x.orders ? `, ${formatInt(x.without_inr)} without an exchange rate` : ""}
      </div>
    </>
  );
}

function OrderRow({ o }: { o: OrderOut }) {
  return (
    <>
      <div>{o.content_title ?? humanize(o.part ?? o.operation)}</div>
      <div className="cell-sub">
        {[o.client_name, o.brand_name, o.format, o.platform ? platformLabel(o.platform) : null].filter(Boolean).join(" · ") || "Not linked to a piece"}
      </div>
    </>
  );
}

export function CostsView({ mode }: { mode: ApiMode }) {
  const [tab, setTab] = useState<"costs" | "operation" | "growth" | "engines">("costs");
  const [q, setQ] = useState({ group: "provider", start: daysAgo(29), end: today(), client: "", provider: "" });
  const load = useCallback(() => commercialApi.costs({ ...q, client: q.client || null, provider: q.provider || null }), [q]);
  const [open, setOpen] = useState<string | null>(null); // the group whose orders are shown
  const change = (x: Partial<typeof q>) => {
    setQ((old) => ({ ...old, ...x }));
    setOpen(null);
  };
  return (
    <CommercialPage<CostReport>
      mode={mode}
      eyebrow="Commercial"
      title="What suppliers cost"
      subtitle="Every order that went to a provider, with the amount as far as it is known. Clients never see this page."
      load={load}
      loadingLabel="Adding up the orders…"
      actions={
        <div className="tabs" role="group" aria-label="View">
          {(["costs", "operation", "growth", "engines"] as const).map((t) => (
            <button key={t} type="button" className="tab" aria-pressed={tab === t} onClick={() => setTab(t)} data-testid={`costs-tab-${t}`}>
              {t === "costs" ? "Costs" : t === "operation" ? "Operation" : t === "growth" ? "Growth" : "Compare engines"}
            </button>
          ))}
        </div>
      }
    >
      {(r) => (
        <>
          <section className="card" aria-label="Period and grouping">
            <div className="card-body">
              <div className="row" style={{ alignItems: "end" }}>
                <div className="field">
                  <label htmlFor="cost-from">From</label>
                  <input id="cost-from" type="date" className="input" value={q.start} max={q.end} data-testid="cost-from" onChange={(e) => e.target.value && change({ start: e.target.value })} />
                </div>
                <div className="field">
                  <label htmlFor="cost-to">To</label>
                  <input id="cost-to" type="date" className="input" value={q.end} min={q.start} data-testid="cost-to" onChange={(e) => e.target.value && change({ end: e.target.value })} />
                </div>
                {tab === "costs" ? (
                  <div className="field">
                    <label htmlFor="cost-group">Show by</label>
                    <select id="cost-group" className="select" value={q.group} data-testid="cost-group" onChange={(e) => change({ group: e.target.value })}>
                      {GROUPS.map(([v, l]) => (
                        <option key={v} value={v}>
                          {l}
                        </option>
                      ))}
                    </select>
                  </div>
                ) : null}
                {tab === "costs" && (q.client || q.provider) ? (
                  <button type="button" className="btn btn-sm" data-testid="cost-filter-off" onClick={() => change({ client: "", provider: "" })}>
                    Show all again (only {q.client || providerName(q.provider)} is shown)
                  </button>
                ) : null}
              </div>
            </div>
          </section>
          {tab === "engines" ? <Engines mode={mode} start={q.start} end={q.end} /> : tab === "operation" ? <OperationPart mode={mode} start={q.start} end={q.end} /> : tab === "growth" ? <GrowthPart mode={mode} start={q.start} end={q.end} /> : <Costs mode={mode} r={r} q={q} open={open} setOpen={setOpen} change={change} />}
        </>
      )}
    </CommercialPage>
  );
}

type Q = { group: string; start: string; end: string; client: string; provider: string };

function Costs({ mode, r, q, open, setOpen, change }: { mode: ApiMode; r: CostReport; q: Q; open: string | null; setOpen: (v: string | null) => void; change: (x: Partial<Q>) => void }) {
  const t = r.totals;
  const groupWord = GROUPS.find(([v]) => v === r.group)?.[1] ?? r.group;
  return (
    <>
      <div className="grid grid-kpi mt-2">
        <KpiCard label="Real orders" value={formatInt(t.real_orders)} icon="receipt" note={`${formatInt(t.failed_orders)} failed and not charged, ${formatInt(t.unclear_orders)} unclear`} testId="cost-orders" />
        <KpiCard label="Total" value={total(t)} icon="spend" note={t.total_inr_micropaisa === null && t.real_orders ? "Some amounts or exchange rates are missing" : "All real orders have an amount"} testId="cost-total" />
        <KpiCard label="Not known" value={formatInt(t.classes.unknown?.orders ?? 0)} unit={t.classes.unknown?.orders === 1 ? "order" : "orders"} icon="alert" tone={t.classes.unknown?.orders ? "amber" : ""} note="Orders without an amount. They are never counted as free." testId="cost-unknown" />
        <KpiCard label="Per delivered piece" value={rupees(r.pieces.inr_micropaisa_per_delivered)} icon="check" note={`${formatInt(r.pieces.delivered)} of ${formatInt(r.pieces.with_real_orders)} pieces delivered. Failed ones are part of the cost.`} testId="cost-per-piece" />
      </div>
      {t.examples ? (
        <div className="mt-2">
          <Notice tone="warn">Some amounts use a rate that is only an example. Enter the real one under Rates.</Notice>
        </div>
      ) : null}
      <Card title={`By ${groupWord.toLowerCase()}`} note={`${r.start} to ${r.end}, days in India. Simulated orders cost nothing and are only counted.`} testId="cost-groups">
        <DataTable
          testId="cost-table"
          caption={`Supplier costs by ${groupWord.toLowerCase()}`}
          empty="No orders in this period."
          head={[groupWord, "Confirmed by invoice", "Measured", "Estimated", "Not known", "Simulated", "Total", ""]}
          rows={r.groups.map((g) => {
            const v = g.value ?? "";
            return {
              key: v || "(none)",
              cells: [
                <strong key="n">{groupName(r.group, g)}</strong>,
                <Amount key="r" s={g} k="reconciled" />,
                <Amount key="m" s={g} k="measured" />,
                <Amount key="e" s={g} k="estimated" />,
                <Amount key="u" s={g} k="unknown" />,
                g.classes.simulated?.orders ? orders(g.classes.simulated.orders) : <span className="muted">—</span>,
                <span key="t">
                  {total(g)} <Example on={g.examples} />
                </span>,
                <span key="a" className="btn-row">
                  <button type="button" className="btn btn-sm" aria-expanded={open === v} data-testid="cost-open" onClick={() => setOpen(open === v ? null : v)}>
                    {open === v ? "Close" : "Orders"}
                  </button>
                  {(r.group === "client" || r.group === "provider") && v && !q[r.group] ? (
                    <button type="button" className="btn btn-sm" data-testid="cost-only" onClick={() => change({ [r.group]: v, group: r.group === "client" ? "format" : "operation" })}>
                      Only this
                    </button>
                  ) : null}
                </span>,
              ],
            };
          })}
        />
        {r.group_count > r.groups.length ? <p className="card-body small muted">The {r.groups.length} largest of {r.group_count} are shown.</p> : null}
      </Card>
      {open !== null ? <OrdersOf mode={mode} q={q} value={open} title={groupName(r.group, r.groups.find((g) => (g.value ?? "") === open) ?? {})} /> : null}
      {r.beside_the_price.length ? (
        <Card title="Taxes and payment fees" note="As the real invoices of this period name them. They are in no amount above, and no rate of a tax is assumed." testId="cost-beside">
          <DataTable
            testId="cost-beside-table"
            caption="Taxes and payment fees of the invoices"
            head={["Provider", "Invoices", "Taxes", "Payment fees"]}
            rows={r.beside_the_price.map((x) => ({
              key: `${x.provider_id}-${x.currency}`,
              cells: [
                providerName(x.provider_id),
                formatInt(x.invoices),
                <Beside key="t" currency={x.currency} micro={x.tax_micro} without={x.without_tax} />,
                <Beside key="f" currency={x.currency} micro={x.fee_micro} without={x.without_fee} />,
              ],
            }))}
          />
        </Card>
      ) : null}
      {r.adjustments.length ? (
        <Card title="Corrections after an invoice" note="Differences that a person accepted. They are added to the orders above, which stay as they were.">
          <DataTable
            testId="cost-adjustments"
            caption="Accepted differences"
            head={["Provider", "Invoice", "Difference", "Decided by", "On"]}
            rows={r.adjustments.map((a, i) => ({ key: `${a.invoice_id}-${i}`, cells: [providerName(a.provider_id), a.invoice_id, money(a.currency, a.adjustment_micro), a.person_name, formatUtc(a.decided_at)] }))}
          />
        </Card>
      ) : null}
    </>
  );
}

function OrdersOf({ mode, q, value, title }: { mode: ApiMode; q: Q; value: string; title: string }) {
  const load = useCallback(() => commercialApi.costs({ ...q, client: q.client || null, provider: q.provider || null }, value), [q, value]);
  const r = useSandbox<CostReport>(mode, load);
  const [ending, setEnding] = useState<OrderOut | null>(null);
  const a = useAction();
  if (r.state.status === "error") return <ActionError error={r.state.error} testId="cost-orders-error" />;
  if (!r.state.data) return <LoadingState label="Reading the orders…" rows={1} />;
  const items = r.state.data.orders ?? [];
  return (
    <Card title={`Orders: ${title}`} note={r.state.data.order_count && r.state.data.order_count > items.length ? `The newest ${items.length} of ${r.state.data.order_count}.` : `${items.length} orders`} testId="cost-orders-card">
      <DataTable
        testId="cost-order-table"
        caption={`Single orders of ${title}`}
        head={["When", "For", "Engine", "Agent", "Attempt", "Result", "Amount", ""]}
        rows={items.map((o) => ({
          key: o.request_id,
          cells: [
            formatUtc(o.created_at),
            <OrderRow key="o" o={o} />,
            <span key="e">
              {providerName(o.provider_id)}
              <div className="cell-sub">{o.model_id ?? "engine not named"}</div>
              {o.synthetic ? null : <div className="cell-sub">{o.account ? `account ${o.account}` : "paid account unknown"}</div>}
            </span>,
            <span key="r">
              {o.role_name ?? "—"}
              <div className="cell-sub">{o.department ? humanize(o.department) : ""}</div>
            </span>,
            o.attempt ?? "—",
            o.synthetic ? "Simulated" : o.state === "SUCCEEDED" || o.state === "RECONCILED" ? "Done" : o.state === "FAILED_NOT_CHARGED" ? "Failed, not charged" : o.state === "PENDING" ? "Not sent yet" : "Unclear, stays reserved",
            <span key="a">
              {o.cost.inr_micropaisa !== null ? rupees(o.cost.inr_micropaisa) : money(o.cost.currency, o.cost.micro)} <Example on={o.cost.example} />
              <div className="cell-sub">
                {o.cost.class === "unknown" ? null : say(CLASS_TEXT, o.cost.class)}
                {o.cost.inr_micropaisa !== null && o.cost.micro !== null ? ` · ${money(o.cost.currency, o.cost.micro)} at ${o.cost.fx_rate}` : ""}
              </div>
            </span>,
            o.state === "PENDING" ? (
              <button key="c" type="button" className="btn btn-sm" data-testid="order-cancel" onClick={() => setEnding(o)}>
                Cancel
              </button>
            ) : null,
          ],
        }))}
      />
      {a.done ? (
        <div className="card-body">
          <ActionStatus a={a} testId="order" />
        </div>
      ) : null}
      {ending ? (
        <AskDialog
          title="Cancel this order?"
          confirmLabel="Cancel the order"
          tone="danger"
          testId="order-dialog"
          onClose={() => setEnding(null)}
          asks={[REASON]}
          onSubmit={async (v) => {
            await commercialApi.cancelOrder(ending.tenant_id, ending.request_id, v.reason.trim());
            void a.run(async () => "The order was cancelled and its amount is free again.");
            r.refresh();
          }}
        >
          <p>It was not sent to the provider yet. If it goes out in this moment, the cancellation is refused and the amount stays reserved.</p>
        </AskDialog>
      ) : null}
    </Card>
  );
}

function Engines({ mode, start, end }: { mode: ApiMode; start: string; end: string }) {
  const load = useCallback(() => commercialApi.engines(start, end), [start, end]);
  const r = useSandbox<EngineReport>(mode, load);
  if (r.state.status === "error") return <ActionError error={r.state.error} testId="engines-error" />;
  if (!r.state.data) return <LoadingState label="Comparing…" rows={2} />;
  const items = r.state.data.items;
  return (
    <div data-testid="engines">
      <div className="mt-2">
        <Notice>
          Each table holds the same kind of work. Quality is what the checks and the people said about the finished pieces. Simulated orders are left out.{" "}
          {items.length ? null : <strong data-testid="engines-empty">There were no real orders in this period.</strong>}
        </Notice>
      </div>
      {items.map((w) => (
        <Card key={`${w.operation}-${w.part}`} title={humanize(w.part ?? w.operation)} note={w.comparable ? `${w.engines.length} engines did this work.` : "Only one engine did this work so far, so there is nothing to compare it with."} testId="engine-work">
          <DataTable
            testId="engine-table"
            caption={`Engines for ${humanize(w.part ?? w.operation)}`}
            head={["Engine", "Orders", "Pieces accepted", "Checks passed", "Cost per success", "Usual time"]}
            rows={w.engines.map((e) => {
              const [prov, ...model] = e.engine.split(": ");
              return {
                key: e.engine,
                cells: [
                  <span key="n">
                    <strong>{providerName(prov)}</strong>
                    <div className="cell-sub">{model.join(": ")}</div>
                    {e.few ? <span className="badge badge-warn">Few orders, not certain</span> : null}
                  </span>,
                  <span key="o">
                    {formatInt(e.orders)}
                    <div className="cell-sub">
                      {e.succeeded} done, {e.failed} failed, {e.unclear} unclear, {e.repeats} repeats
                    </div>
                  </span>,
                  e.pieces ? `${e.pieces_accepted} of ${e.pieces}${e.pieces_refused ? `, ${e.pieces_refused} refused` : ""}` : "—",
                  e.checks_passed + e.checks_failed ? `${e.checks_passed} of ${e.checks_passed + e.checks_failed}` : "not checked",
                  <span key="c">
                    {e.inr_micropaisa_per_success !== null ? rupees(e.inr_micropaisa_per_success) : money("USD", e.usd_micro_per_success)}
                    <div className="cell-sub">{e.cost_classes.map((k) => say(CLASS_TEXT, k)).join(", ")}</div>
                  </span>,
                  e.median_seconds === null ? NOT_KNOWN : `${e.median_seconds} s`,
                ],
              };
            })}
          />
        </Card>
      ))}
    </div>
  );
}
