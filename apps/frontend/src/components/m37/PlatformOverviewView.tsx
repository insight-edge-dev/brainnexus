"use client";

/**
 * /platform: Super Admin dashboard (Mission 37; PROPOSED beyond RC4; sandbox, pre-T00).
 * Source: GET /sandbox/v1/platform/overview (platform_admin only). Every tile shows the backend value; a field the
 * backend left out is "not reported", never 0. Governance flags are shown exactly as reported.
 * Mission 38: the KPIs are followed by the client list (GET /platform/clients?limit=10), rendered defensively so a
 * narrower admin-only response (fewer fields) still works: an absent field is "not reported".
 */
import { usdText } from "../../lib/executions-client";
import Link from "next/link";
import { useCallback } from "react";
import { actionText } from "../../lib/command";
import type { ApiMode } from "../../lib/mode";
import { platformApi, microcredits, type PlatformOverview } from "../../lib/multiclient-client";
import { NOT_REPORTED, countText, flagText, reported } from "../../lib/reported";
import { formatUtc } from "../../lib/format";
import { useSandbox } from "../../lib/use-sandbox";
import { KpiCard, PageHeader, StatusBadge } from "../ui/primitives";
import { ResourceGate, SectionState } from "../ui/resource";
import { AgencyFigures } from "../m45/AgencyFigures";
import { MineList } from "../m45/MineList";
import { WorkMap } from "../m45/WorkMap";
import { StopPanel } from "../m45/WorkStops";
import { ConnectedOnly, clientLabel } from "./common";

function Header() {
  return (
    <PageHeader
      eyebrow="Platform"
      title="Platform overview"
      subtitle="All clients, brands, connected accounts, automations and runs on this platform."
      actions={<PlatformTabs current="/platform" />}
    />
  );
}

export function PlatformTabs({ current }: { current: "/platform" | "/platform/clients" | "/platform/plans" | "/platform/readiness" }) {
  const tabs = [
    ["/platform", "Overview"],
    ["/platform/clients", "Clients"],
    ["/platform/plans", "Plans"],
    // Mission 39 lane G: provider, YouTube and infrastructure readiness.
    ["/platform/readiness", "Readiness"],
  ] as const;
  return (
    <nav className="tabs" aria-label="Platform administration">
      {tabs.map(([href, label]) => (
        <Link key={href} href={href} className="tab" aria-current={current === href ? "page" : undefined} data-testid={`platform-tab-${label.toLowerCase()}`}>
          {label}
        </Link>
      ))}
    </nav>
  );
}

/** So many events are open next to the machines; the earlier ones unfold. */
const SHOWN = 6;
const auditRow = (a: Record<string, unknown>, i: number) => (
  <li key={i} className="list-row" data-testid="audit-row">
    <div>
      <div className="list-title">{typeof a.event_type === "string" ? actionText(a.event_type) : NOT_REPORTED}</div>
      <div className="list-sub">
        {reported(a.tenant_id as string | undefined)} · {reported(a.actor_id as string | undefined)} · {typeof a.created_at === "string" ? formatUtc(a.created_at) : NOT_REPORTED}
      </div>
    </div>
  </li>
);

function num(o: Record<string, unknown> | null | undefined, k: string): number | null {
  const v = o?.[k];
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}
function str(o: Record<string, unknown> | null | undefined, k: string): string {
  const v = o?.[k];
  if (typeof v === "boolean") return flagText(v);
  return typeof v === "string" || typeof v === "number" ? reported(v) : NOT_REPORTED;
}

export function PlatformOverviewView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo")
    return (
      <>
        <Header />
        <ConnectedOnly what="The platform overview" />
      </>
    );
  return <Connected mode={mode} />;
}

function Connected({ mode }: { mode: ApiMode }) {
  const ov = useSandbox<PlatformOverview>(mode, platformApi.overview);
  return (
    <ResourceGate resources={[ov]} header={<Header />} loadingLabel="Loading the platform overview…" kpis={8}>
      {() => (
        <>
          <Header />
          <div className="stack">
            <MineList mode={mode} admin />
            <WorkMap mode={mode} />
            <StopPanel mode={mode} />
            <AgencyFigures mode={mode} />
          </div>
          <Body o={ov.state.data as PlatformOverview} />
          <ClientsPreview mode={mode} />
        </>
      )}
    </ResourceGate>
  );
}

function Body({ o }: { o: PlatformOverview }) {
  const c = o.clients as Record<string, unknown> | undefined;
  const t = o.totals as Record<string, unknown> | undefined;
  const pr = o.provider_requests as Record<string, unknown> | undefined;
  const cr = o.credits as Record<string, unknown> | undefined;
  const infra = o.infrastructure as Record<string, unknown> | undefined;
  const gov = o.governance as Record<string, unknown> | undefined;
  const audit = Array.isArray(o.recent_audit) ? o.recent_audit : [];
  const realReq = num(pr, "real");
  return (
    <>
      <section aria-label="Clients" className="grid grid-kpi mt-2" data-testid="platform-kpis">
        <KpiCard testId="kpi-clients-total" label="Clients" icon="users" value={countText(num(c, "total"))} note={<Link href="/platform/clients">{`${countText(num(c, "active"))} active · ${countText(num(c, "onboarding"))} onboarding · ${countText(num(c, "suspended"))} suspended · ${countText(num(c, "archived"))} archived`}</Link>} />
        <KpiCard testId="kpi-brands" label="Brands" icon="brand" value={countText(num(t, "brands"))} note={<Link href="/platform/plans">{`${countText(o.active_plans)} active plans`}</Link>} />
        <KpiCard testId="kpi-accounts" label="Social accounts" icon="platforms" value={countText(num(t, "accounts"))} note={<Link href="/platform/guardian/connections">{`${countText(num(t, "connected_accounts"))} with a test connection`}</Link>} />
        <KpiCard testId="kpi-automations" label="Automations" icon="workflows" value={countText(num(t, "automations"))} note={<Link href="/automations">{`${countText(num(t, "members"))} people in all teams`}</Link>} />
        <KpiCard testId="kpi-failed" label="Failed runs" icon="alert" tone={num(t, "failed_runs") ? "red" : ""} value={countText(num(t, "failed_runs"))} note={<Link href="/platform/clients">Failed runs per client</Link>} />
        <KpiCard testId="kpi-approvals" label="Open approval requests" icon="approvals" tone="amber" value={countText(num(t, "pending_approvals"))} note={<Link href="/content?status=awaiting_approval">With working steps · content that waits</Link>} />
        <KpiCard
          testId="kpi-provider"
          label="Orders at AI services"
          icon="plug"
          tone={realReq === null ? "" : realReq > 0 ? "red" : "green"}
          value={countText(realReq)}
          unit="real"
          note={`cost ${usdText(num(pr, "cost_microcredits_real"))} · ${countText(num(pr, "mock"))} for tests, free`}
        />
      </section>

      <div className="grid grid-2 mt-2">
        <section className="card" aria-labelledby="credits-h" data-testid="platform-credits">
          <div className="card-head">
            <h2 id="credits-h">Credits</h2>
          </div>
          <div className="card-body">
            <dl className="kv">
              <dt>Given per month (all clients)</dt>
              <dd data-testid="credits-allocated">{microcredits(num(cr, "allocated_microcredits"))}</dd>
              <dt>Spending limits per month (all clients)</dt>
              <dd data-testid="credits-limit">{microcredits(num(cr, "spend_limit_microcredits"))}</dd>
            </dl>
            <p className="small muted">Credits are limits for planned work, not money and not prices. A run that would go over them does not start.</p>
          </div>
        </section>
        <section className="card" aria-labelledby="gov-h" data-testid="platform-governance">
          <div className="card-head">
            <h2 id="gov-h">Governance</h2>
          </div>
          <div className="card-body">
            <dl className="kv">
              <dt>Production</dt>
              <dd data-testid="gov-production">{str(gov, "production")}</dd>
              <dt>Live publishing</dt>
              <dd data-testid="gov-live">{str(gov, "live_publishing")}</dd>
              <dt>Paid execution</dt>
              <dd data-testid="gov-paid">{str(gov, "paid_execution")}</dd>
              <dt>Commercial activation</dt>
              <dd data-testid="gov-commercial">{str(gov, "commercial_activation")}</dd>
            </dl>
          </div>
        </section>
        <section className="card" aria-labelledby="infra-h" data-testid="platform-infra">
          <div className="card-head">
            <h2 id="infra-h">The machines behind it</h2>
          </div>
          <div className="card-body">
            <dl className="kv">
              {([["status", "All together"], ["database", "Database"], ["temporal", "Clock and order of the work"], ["objectstore", "Store of the files"], ["worker_heartbeat", "Programs that do the work"]] as const).map(([k, word]) => (
                <div key={k} style={{ display: "contents" }}>
                  <dt>{word}</dt>
                  <dd data-testid={`infra-${k}`}>{typeof infra?.[k] === "string" ? <StatusBadge value={k === "worker_heartbeat" && infra[k] === "sandbox-in-api" ? "inside the application" : (infra[k] as string)} /> : NOT_REPORTED}</dd>
                </div>
              ))}
              <dt>Last look of the watch</dt>
              <dd data-testid="infra-watchdog">{typeof infra?.watchdog_last_seen === "string" ? formatUtc(infra.watchdog_last_seen) : NOT_REPORTED}</dd>
            </dl>
          </div>
        </section>
        <section className="card" aria-labelledby="audit-h" data-testid="platform-audit">
          <div className="card-head">
            <h2 id="audit-h">Recent audit events</h2>
          </div>
          <div className="card-body">
            {audit.length === 0 ? (
              <p className="muted" data-testid="audit-empty">
                No audit events reported.
              </p>
            ) : (
              <>
                <ul className="list">{audit.slice(0, SHOWN).map(auditRow)}</ul>
                {audit.length > SHOWN ? (
                  <details data-testid="audit-more">
                    <summary className="small">{Math.min(audit.length, 15) - SHOWN} earlier</summary>
                    <ul className="list">{audit.slice(SHOWN, 15).map(auditRow)}</ul>
                  </details>
                ) : null}
              </>
            )}
          </div>
        </section>
      </div>
    </>
  );
}

function ClientsPreview({ mode }: { mode: ApiMode }) {
  const load = useCallback(() => platformApi.clients({ limit: 10 }).then((data) => ({ available: true as const, data })), []);
  const list = useSandbox(mode, load);
  return (
    <section className="card mt-2" aria-labelledby="ov-clients-h" data-testid="platform-clients-preview">
      <div className="card-head">
        <h2 id="ov-clients-h">Clients</h2>
        <Link href="/platform/clients" className="btn btn-sm" data-testid="ov-clients-all">
          All clients and onboarding
        </Link>
      </div>
      <div className="card-body">
        <SectionState state={list.state} retry={list.retry} what="Client list" contract="GET /sandbox/v1/platform/clients" testId="ov-clients-state">
          {(l) => {
            const items = Array.isArray(l.items) ? l.items : [];
            return items.length === 0 ? (
              <p className="muted" data-testid="ov-clients-empty">
                No clients reported.
              </p>
            ) : (
              <div className="table-wrap">
                <table data-testid="ov-clients-table">
                  <thead>
                    <tr>
                      <th scope="col">Client</th>
                      <th scope="col">Status</th>
                      <th scope="col">Plan</th>
                      <th scope="col" className="num">Brands</th>
                      <th scope="col" className="num">Failed runs</th>
                      <th scope="col">Updated</th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((c) => {
                      const r = c as unknown as Record<string, unknown>;
                      const counts = (r.counts && typeof r.counts === "object" ? r.counts : null) as Record<string, unknown> | null;
                      return (
                        <tr key={c.tenant_id} data-testid="ov-client-row" data-tenant={c.tenant_id}>
                          <td>
                            <Link href={`/platform/clients/${encodeURIComponent(c.tenant_id)}`} className="cell-title">
                              {clientLabel(c)}
                            </Link>
                            <div className="cell-sub">
                              <code>{c.tenant_id}</code>
                            </div>
                          </td>
                          <td>{typeof c.status === "string" ? <StatusBadge value={c.status} /> : NOT_REPORTED}</td>
                          <td data-testid="ov-client-plan">{"plan_id" in r ? (c.plan_id ?? "no plan") : NOT_REPORTED}</td>
                          <td className="num" data-testid="ov-client-brands">
                            {countText(num(counts, "brands"))}
                          </td>
                          <td className="num">{countText(num(counts, "failed_runs"))}</td>
                          <td className="small">{typeof c.updated_at === "string" ? formatUtc(c.updated_at) : NOT_REPORTED}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            );
          }}
        </SectionState>
        {list.state.data && typeof list.state.data.data.total === "number" && list.state.data.data.total > list.state.data.data.items.length ? (
          <p className="small" data-testid="ov-clients-partial">
            Showing {list.state.data.data.items.length} of {list.state.data.data.total} clients.
          </p>
        ) : null}
        <p className="small muted">This list shows administration fields only; open a client for its lifecycle, limits and brands.</p>
      </div>
    </section>
  );
}
