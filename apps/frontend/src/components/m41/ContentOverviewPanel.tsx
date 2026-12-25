"use client";

/**
 * Mission 41 lane A (operator-approved, beyond RC4): overview metrics of both portals from GET /content/overview.
 * Every number is a count of real records in the caller's scope; performance is "not reported" (no verified platform
 * analytics exist while publishing and analytics are OFF), never 0.
 */
import Link from "next/link";
import type { ContentOverview } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import { countText } from "../../lib/reported";
import type { SandboxState } from "../../lib/use-sandbox";
import { Icon } from "../ui/Icon";
import { KpiCard } from "../ui/primitives";
import { SectionGate } from "./common";
import { ContentTruncated } from "./ContentTruncated";

/** A test fixture is not produced content: the number of pieces always says how many of them are. */
export function madeOf(b: ContentOverview["by_origin"]): string {
  const say: [number, string][] = [
    [b.real_ai_generated, "real AI"], [b.own_render, "own render"], [b.uploaded, "uploaded"], [b.test_fixture, "TEST FIXTURE"], [b.unknown, "of unknown origin"], [b.no_media, "without media"],
  ];
  return say.filter(([n]) => n > 0).map(([n, w]) => `${n} ${w}`).join(" · ") || "in this scope";
}

/** `quickLinks`: links into the Content Command Center filtered by lifecycle status (the overview page). */
export function ContentOverviewPanel({
  state,
  retry,
  admin,
  quickLinks = false,
}: {
  state: SandboxState<ContentOverview>;
  retry: () => void;
  admin: boolean;
  quickLinks?: boolean;
}) {
  return (
    <section aria-label="Content overview" data-testid="content-overview">
      <SectionGate state={state} retry={retry} what="Content overview" testId="content-overview-state" rows={1}>
        {(o) => {
          // Mission 42: a status the backend left out is "not reported", never 0.
          const n = (s: string) => o.status_counts.find((c) => c.status === s)?.count ?? null;
          const count = (s: string) => countText(n(s));
          const parts = [n("revision_required"), n("failed"), n("held")];
          const attention = countText(parts.some((x) => x === null) ? null : parts.reduce<number>((a, x) => a + (x ?? 0), 0));
          return (
            <div className="stack">
              {o.truncated ? <ContentTruncated testId="content-overview-truncated" /> : null}
              <div className="grid grid-kpi" data-testid="content-kpis">
                <KpiCard label="Content items" value={o.items} icon="inbox" note={madeOf(o.by_origin)} testId="content-kpi-items" />
                <KpiCard label="In production" value={o.in_production} icon="activity" tone="cyan" note="researching → quality review" testId="content-kpi-production" />
                <KpiCard
                  label="Awaiting approval"
                  value={count("awaiting_approval")}
                  icon="approvals"
                  tone="amber"
                  note={`${o.pending_approvals} open approval request(s), working steps included`}
                  testId="content-kpi-approval"
                />
                <KpiCard label="Needs attention" value={attention} icon="alert" tone="red" note="revision required, failed or held" testId="content-kpi-attention" />
                <KpiCard label="Scheduled" value={count("scheduled")} icon="calendar" note={`${o.scheduled_next_7_days} in the next 7 days · not published`} testId="content-kpi-scheduled" />
                <KpiCard
                  label="Published (verified)"
                  value={o.published_verified}
                  icon="check"
                  tone="green"
                  note={o.live_publishing === "OFF" ? "live publishing is OFF" : "verified platform receipts"}
                  testId="content-kpi-published"
                />
              </div>
              <p className="small muted" style={{ margin: 0 }} data-testid="content-kpi-performance">
                Performance: {o.performance.reported ? "reported" : "not reported"} ({o.performance.reason}).
              </p>
              {quickLinks ? (
                <div className="btn-row" data-testid="content-quick-links">
                  <Link className="btn btn-sm" href="/content?status=awaiting_approval" data-testid="content-quick-approval">
                    <Icon name="approvals" size={14} /> Review awaiting approval ({count("awaiting_approval")})
                  </Link>
                  <Link className="btn btn-sm" href="/content?status=revision_required&status=failed&status=held" data-testid="content-quick-attention">
                    <Icon name="alert" size={14} /> Needs attention ({attention})
                  </Link>
                  <Link className="btn btn-sm" href="/content?status=scheduled" data-testid="content-quick-scheduled">
                    <Icon name="calendar" size={14} /> Scheduled ({count("scheduled")})
                  </Link>
                </div>
              ) : null}
              {admin && o.clients.length > 0 ? (
                <div className="card" data-testid="content-clients">
                  <div className="card-head">
                    <h2>Clients</h2>
                    <span className="small muted">Counts per client; each platform read is audited in the operator chain. As of {formatUtc(o.generated_at)}.</span>
                  </div>
                  <div className="table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th scope="col">Client</th>
                          <th scope="col">Items</th>
                          <th scope="col">Awaiting approval</th>
                          <th scope="col">Revision required</th>
                          <th scope="col">Failed</th>
                          <th scope="col">Held</th>
                          <th scope="col">Scheduled</th>
                          <th scope="col">Published</th>
                          <th scope="col">
                            <span className="sr-only">Open</span>
                          </th>
                        </tr>
                      </thead>
                      <tbody>
                        {o.clients.map((c) => (
                          <tr key={c.tenant_id} data-testid="content-client-row" data-tenant={c.tenant_id}>
                            <td>
                              <Link href={`/platform/clients/${encodeURIComponent(c.tenant_id)}`} className="cell-title">
                                {c.name ?? c.tenant_id}
                              </Link>
                              <div className="cell-sub mono">{c.tenant_id}</div>
                            </td>
                            <td>{c.items}</td>
                            <td>{c.awaiting_approval}</td>
                            <td>{c.revision_required}</td>
                            <td>{c.failed}</td>
                            <td>{c.held}</td>
                            <td>{c.scheduled}</td>
                            <td>{c.published}</td>
                            <td className="nowrap">
                              <Link href={`/content?client=${encodeURIComponent(c.tenant_id)}`} className="btn btn-sm" data-testid="content-client-open">
                                Open content
                              </Link>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              ) : null}
            </div>
          );
        }}
      </SectionGate>
    </section>
  );
}
