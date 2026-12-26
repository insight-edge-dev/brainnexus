"use client";

/** /platform/commercial: every client with its subscription, credits and open documents (Mission 45, T36, T38, T40). */
import Link from "next/link";
import type { ClientsCommercial } from "../../../contracts/generated";
import { STATE_TEXT, commercialApi, creditsOrUnknown, dayOf } from "../../../lib/commercial-client";
import { formatInt } from "../../../lib/format";
import type { ApiMode } from "../../../lib/mode";
import { KpiCard, StatusBadge } from "../../ui/primitives";
import { Card, CommercialPage, DataTable, SwitchedOff } from "./kit";

export function StateBadge({ state }: { state: string | null }) {
  if (!state) return <span className="muted">No subscription</span>;
  const tone = state === "active" || state === "trial" ? "badge-ok" : state === "grace" ? "badge-warn" : state === "draft" ? "badge-neutral" : "badge-bad";
  return (
    <span className={`badge ${tone}`} data-testid="subscription-state" data-state={state}>
      {STATE_TEXT[state] ?? state}
    </span>
  );
}

export function ClientsCreditsView({ mode }: { mode: ApiMode }) {
  return (
    <CommercialPage<ClientsCommercial>
      mode={mode}
      eyebrow="Commercial"
      title="Clients and credits"
      subtitle="Which plan each client has, how many credits are left, and which documents are open."
      load={commercialApi.clients}
      loadingLabel="Reading the clients…"
    >
      {(r) => {
        const has = r.items.filter((c) => c.state);
        return (
          <>
            <SwitchedOff />
            <div className="grid grid-kpi mt-2">
              <KpiCard label="With a subscription" value={formatInt(has.length)} unit={`of ${r.items.length}`} icon="users" />
              <KpiCard label="Cannot start new work" value={formatInt(r.items.filter((c) => !c.works).length)} icon="ban" tone={r.items.some((c) => !c.works) ? "red" : ""} />
              <KpiCard label="Payment late" value={formatInt(r.items.filter((c) => c.state === "grace").length)} icon="clock" tone={r.items.some((c) => c.state === "grace") ? "amber" : ""} />
              <KpiCard label="Drafts to check" value={formatInt(r.items.reduce((n, c) => n + c.draft_documents, 0))} icon="file" />
            </div>
            <Card title="Clients" note="A client without a subscription works under its own limits and uses no credits." testId="commercial-clients">
              <DataTable
                testId="commercial-client-table"
                caption="Clients, their plan and their credits"
                empty="There is no client yet."
                head={["Client", "Plan", "State", "Free credits", "Held", "Used in this period", "Documents", ""]}
                rows={r.items.map((c) => ({
                  key: c.tenant_id,
                  cells: [
                    <span key="n">
                      <strong>{c.name}</strong>
                      <div className="cell-sub">
                        <StatusBadge value={c.client_status} />
                      </div>
                    </span>,
                    c.plan_name ?? "—",
                    <span key="s">
                      <StateBadge state={c.state} />
                      {c.period_end ? <div className="cell-sub">until {dayOf(c.period_end)}</div> : null}
                    </span>,
                    c.available_microcredits === null && !c.state ? "—" : creditsOrUnknown(c.available_microcredits),
                    c.held_microcredits === null && !c.state ? "—" : creditsOrUnknown(c.held_microcredits),
                    c.used_this_period_microcredits === null && !c.state ? "—" : creditsOrUnknown(c.used_this_period_microcredits),
                    c.draft_documents || c.unpaid_documents ? `${c.draft_documents} drafts, ${c.unpaid_documents} unpaid` : "none",
                    <Link key="a" className="btn btn-sm" data-testid="commercial-open" href={`/platform/commercial/clients/${encodeURIComponent(c.tenant_id)}`}>
                      Open
                    </Link>,
                  ],
                }))}
              />
            </Card>
          </>
        );
      }}
    </CommercialPage>
  );
}
