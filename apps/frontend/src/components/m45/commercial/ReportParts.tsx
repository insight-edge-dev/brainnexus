"use client";

/** Two reports that share no figure: what running the business cost and delivered, and what was done to grow it (Mission 45, T37). */
import { useCallback } from "react";
import type { CostSum, GrowthReport, OperationReport, ReportedCost } from "../../../contracts/generated";
import { EVENT_TEXT, NOT_KNOWN, commercialApi, money, rupees, say } from "../../../lib/commercial-client";
import { creditsText } from "../../../lib/credits";
import { formatInt } from "../../../lib/format";
import type { ApiMode } from "../../../lib/mode";
import { providerName } from "../../../lib/studio-client";
import { useSandbox } from "../../../lib/use-sandbox";
import { ActionError } from "../../m37/common";
import { KpiCard, LoadingState, Notice } from "../../ui/primitives";
import { Card, DataTable, Example } from "./kit";

export function Beside({ currency, micro, without }: { currency: string; micro: number | null; without: number }) {
  return (
    <>
      <div>{micro === null ? "not named" : money(currency, micro)}</div>
      {micro !== null && without ? <div className="cell-sub">{formatInt(without)} more {without === 1 ? "invoice names" : "invoices name"} none</div> : null}
    </>
  );
}

export function total(s: CostSum): string {
  if (!s.real_orders) return "No real orders";
  return s.total_inr_micropaisa !== null ? rupees(s.total_inr_micropaisa) : s.total_usd_micro !== null ? money("USD", s.total_usd_micro) : NOT_KNOWN;
}

type Span = { mode: ApiMode; start: string; end: string };
const known = (s: CostSum) => `${formatInt(s.real_orders)} real orders, ${formatInt(s.classes.unknown?.orders ?? 0)} without an amount`;

function Shared({ items, empty }: { items: ReportedCost[]; empty: string }) {
  return (
    <Card title="Shared costs" note="Every entry whose period touches these days, with its whole amount. Only entries that a second person approved." testId="report-shared">
      <DataTable
        testId="report-shared-table"
        caption="Shared costs in this report"
        empty={empty}
        head={["Cost", "Period", "Price", "Taxes", "Payment fees"]}
        rows={items.map((x) => ({
          key: x.cost_id,
          cells: [
            <span key="n">
              <strong>{x.name}</strong> <Example on={x.example} />
              {x.purpose === null ? <div className="cell-sub">Nobody decided yet what it is for.</div> : null}
            </span>,
            `${x.period_start} to ${x.period_end}`,
            money(x.currency, x.amount_micro),
            x.tax_micro === null ? "not named" : money(x.currency, x.tax_micro),
            x.fee_micro === null ? "not named" : money(x.currency, x.fee_micro),
          ],
        }))}
      />
    </Card>
  );
}

export function OperationPart({ mode, start, end }: Span) {
  const load = useCallback(() => commercialApi.operation(start, end), [start, end]);
  const r = useSandbox<OperationReport>(mode, load);
  if (r.state.status === "error") return <ActionError error={r.state.error} testId="operation-error" />;
  const d = r.state.data;
  if (!d) return <LoadingState label="Reading the report about operation…" rows={2} />;
  return (
    <div data-testid="report-operation">
      <div className="mt-2">
        <Notice>Running the business: the pieces of the clients and everything that keeps the work going. Research and growth work is in the other report.</Notice>
      </div>
      <div className="grid grid-kpi mt-2">
        <KpiCard label="Supplier orders for operation" value={total(d.costs)} icon="spend" note={known(d.costs)} testId="operation-total" />
        <KpiCard label="Pieces delivered" value={formatInt(d.clients.reduce((n, c) => n + c.pieces_delivered, 0))} icon="check" note={`of ${formatInt(d.clients.reduce((n, c) => n + c.pieces, 0))} with real orders`} testId="operation-pieces" />
        <KpiCard label="Credits used by clients" value={creditsText(d.clients.reduce((n, c) => n + c.credits_used_microcredits, 0))} icon="receipt" testId="operation-credits" />
        <KpiCard label="Not assigned to a report" value={formatInt(d.without_a_purpose.real_orders)} unit={d.without_a_purpose.real_orders === 1 ? "order" : "orders"} icon="alert" tone={d.without_a_purpose.real_orders ? "amber" : ""} note={d.without_a_purpose.real_orders ? `They name no piece and no agent: ${total(d.without_a_purpose)}. In no other sum.` : "Every real order names a piece or an agent."} testId="operation-unassigned" />
      </div>
      <Card title="By client" testId="operation-clients">
        <DataTable
          testId="operation-client-table"
          caption="Operation by client"
          empty="Nothing happened in this period."
          head={["Client", "Supplier orders", "Pieces delivered", "Credits used"]}
          rows={d.clients.map((c) => ({
            key: c.tenant_id,
            cells: [
              <strong key="n">{c.client_name}</strong>,
              <span key="t">
                {total(c.costs)}
                <div className="cell-sub">{known(c.costs)}</div>
              </span>,
              `${formatInt(c.pieces_delivered)} of ${formatInt(c.pieces)}`,
              creditsText(c.credits_used_microcredits),
            ],
          }))}
        />
      </Card>
      <Shared items={d.shared_costs} empty="No shared cost for running the business touches these days." />
      {d.beside_the_price.length ? (
        <Card title="Taxes and payment fees of invoices" note="As the invoices name them; in no amount above.">
          <DataTable
            testId="operation-beside"
            caption="Taxes and payment fees"
            head={["Provider", "Taxes", "Payment fees"]}
            rows={d.beside_the_price.map((x) => ({
              key: `${x.provider_id}-${x.currency}`,
              cells: [providerName(x.provider_id), <Beside key="t" currency={x.currency} micro={x.tax_micro} without={x.without_tax} />, <Beside key="f" currency={x.currency} micro={x.fee_micro} without={x.without_fee} />],
            }))}
          />
        </Card>
      ) : null}
    </div>
  );
}

export function GrowthPart({ mode, start, end }: Span) {
  const load = useCallback(() => commercialApi.growth(start, end), [start, end]);
  const r = useSandbox<GrowthReport>(mode, load);
  if (r.state.status === "error") return <ActionError error={r.state.error} testId="growth-error" />;
  const d = r.state.data;
  if (!d) return <LoadingState label="Reading the report about growth…" rows={2} />;
  const asked = d.applications;
  const events = Object.entries(d.subscription_events);
  return (
    <div data-testid="report-growth">
      <div className="mt-2">
        <Notice>Growing the business: research, strategy, search, audience, conversion and learning, and what came of it. The work on the pieces of clients is in the other report. Subscriptions are simulated while selling is switched off.</Notice>
      </div>
      <div className="grid grid-kpi mt-2">
        <KpiCard label="Supplier orders for growth" value={total(d.costs)} icon="spend" note={known(d.costs)} testId="growth-total" />
        <KpiCard label="New clients" value={formatInt(d.new_clients)} icon="check" note={`${formatInt(d.active_clients)} are active today`} testId="growth-clients" />
        <KpiCard label="Running subscriptions" value={formatInt(d.running_subscriptions)} icon="receipt" note="as of today" testId="growth-subscriptions" />
        <KpiCard label="Applications" value={formatInt(asked.waiting + asked.approved + asked.refused)} icon="activity" note={`${asked.approved} approved, ${asked.refused} refused, ${asked.waiting} waiting`} testId="growth-applications" />
      </div>
      <Card title="Growth work by department" testId="growth-departments">
        <DataTable
          testId="growth-department-table"
          caption="Growth work by department"
          empty="No growth work was ordered from a supplier in this period."
          head={["Department", "Supplier orders"]}
          rows={d.departments.map((x) => ({
            key: x.department,
            cells: [
              <strong key="n">{x.department}</strong>,
              <span key="t">
                {total(x.costs)}
                <div className="cell-sub">{known(x.costs)}</div>
              </span>,
            ],
          }))}
        />
      </Card>
      {events.length ? (
        <Card title="What happened to subscriptions">
          <DataTable testId="growth-events" caption="Changes of subscriptions in this period" head={["What", "How often"]} rows={events.map(([k, n]) => ({ key: k, cells: [say(EVENT_TEXT, k), formatInt(n)] }))} />
        </Card>
      ) : null}
      <Shared items={d.shared_costs} empty="No shared cost for growing the business touches these days." />
    </div>
  );
}
