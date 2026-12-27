"use client";

import Link from "next/link";
import { useState, type ReactNode } from "react";
import type { ApiMode } from "../../lib/mode";
import type {
  ApprovalList,
  BrandList,
  ChannelList,
  ContentRequestList,
  ContextResponse,
  HealthResponse,
  ReceiptList,
  WorkflowExecutionList,
} from "../../contracts/generated";
import { ScopeSwitcher } from "../ScopeSwitcher";
import { SyntheticLabel } from "../SyntheticLabel";
import { ConnectionError } from "../ConnectionError";
import { isPlatformAdmin } from "../m37/common";
import { accountsApi } from "../../lib/multiclient-client";
import { sandboxApi } from "../../lib/sandbox-client";
import { useSandbox, type SandboxState } from "../../lib/use-sandbox";
import { SectionGate } from "../m41/common";
import { APPROVAL_QUEUE, PLATFORM_ROWS, SAFETY } from "../../mock/data";
import { formatInrMinor, formatUtc, humanize, platformLabel, relativeTime, shortId } from "../../lib/format";
import { flagText, reported } from "../../lib/reported";
import { Icon } from "../ui/Icon";
import { AppName } from "../shell/Look";
import { KpiCard, LoadingState, PageHeader } from "../ui/primitives";
import {
  ActivityFeed,
  ApprovalPreview,
  PlatformOverview,
  platformCounts,
  type ActivityItem,
} from "../dashboard/sections";

function Hero({ children }: { children?: ReactNode }) {
  return (
    <div className="hero">
      <div className="hero-title" style={{ textTransform: "uppercase" }}><AppName /></div>
      <h1>AI Content Automation Command Center</h1>
      <p className="page-sub">
        Manage content workflows, distribution channels, approvals and operational intelligence from one centralized
        workspace.
      </p>
      <div className="hero-meta">{children}</div>
    </div>
  );
}

function OfflineDashboard() {
  const counts = platformCounts(PLATFORM_ROWS.map((r) => ({ ...r, planning_scope: r.state === "PLANNING_SCOPE_LIVE_OFF" })));
  return (
    <>
      <Hero>
        <span className="pill warn">
          <Icon name="alert" size={13} /> Offline demonstration: sample data, system not connected
        </span>
        <SyntheticLabel />
      </Hero>
      <div className="grid grid-kpi">
        <KpiCard label="Channels planned" value={counts.inScope} unit={`of ${counts.total}`} note="7 WhatsApp + 3 YouTube (simulated rows)" icon="platforms" />
        <KpiCard label="Approvals waiting" value={APPROVAL_QUEUE.length} note="Simulated queue" icon="approvals" tone="amber" />
        <KpiCard label="Paid AI services" value={SAFETY.paid_usage} note="The demonstration orders nothing" icon="spend" tone="green" />
        <KpiCard label="System health" value="—" note="Not available offline" icon="health" tone="red" />
      </div>

      <div className="grid grid-main section">
        <div className="stack">
          <PlatformOverview rows={PLATFORM_ROWS.map((r) => ({ ...r, planning_scope: r.state === "PLANNING_SCOPE_LIVE_OFF" }))} connection={() => <span className="pill">Offline</span>} />
          <ApprovalPreview
            items={APPROVAL_QUEUE.map((a) => ({ ...a, context: a.channel_label }))}
            total={APPROVAL_QUEUE.length}
          />
        </div>
        <div className="stack">
          <section className="card card-pad">
            <ScopeSwitcher />
          </section>
          <section className="card">
            <div className="card-head">
              <div>
                <h2>
                  Summary <SyntheticLabel />
                </h2>
              </div>
            </div>
            <div className="card-body">
              <dl className="kv">
                <dt>Planning scope</dt>
                <dd>Premium · 7 WhatsApp + 3 YouTube channels · all other platforms OFF</dd>
                <dt>Website / builder</dt>
                <dd>Pending owner decision (not built)</dd>
                <dt>System health</dt>
                <dd>Offline demonstration with sample data</dd>
                <dt>Client Studio</dt>
                <dd>Separate product; not part of this console</dd>
              </dl>
            </div>
          </section>
        </div>
      </div>
    </>
  );
}

function buildActivity(wf: WorkflowExecutionList | null, cr: ContentRequestList | null, rc: ReceiptList | null): ActivityItem[] {
  const items: ActivityItem[] = [];
  for (const w of wf?.items ?? []) {
    const at = w.closed_at ?? w.started_at;
    if (!at) continue;
    items.push({ id: `wf-${w.id}`, at, title: "Content run", detail: `Run ${shortId(w.id, 16)}${w.attempt > 1 ? ` · attempt ${w.attempt}` : ""}`, icon: "workflows", status: w.status });
  }
  for (const r of cr?.items ?? []) {
    items.push({
      id: `cr-${r.request_id}`,
      at: r.created_at,
      title: `New draft for ${platformLabel(r.platform)}: ${humanize(r.format).toLowerCase()}`,
      detail: `${r.subject.slice(0, 80)}${r.subject.length > 80 ? "…" : ""}`,
      icon: "studio",
      status: r.status,
    });
  }
  for (const r of rc?.items ?? []) {
    items.push({ id: `rc-${r.receipt_id}`, at: r.created_at, title: "Simulated delivery recorded", detail: "Nothing was sent to a platform", icon: "receipt", status: "synthetic" });
  }
  return items.sort((x, y) => (x.at < y.at ? 1 : x.at > y.at ? -1 : 0));
}

const LIVE = "connected-sandbox" as const;
const loadAccounts = () => accountsApi.list(null, { limit: 100 });

/** One part of the start page: its own loading and its own error, so that one failed answer never hides the others. */
function Part<T>({ of, what, testId, children }: { of: { state: SandboxState<T>; retry: () => void }; what: string; testId: string; children: (d: T) => ReactNode }) {
  return (
    <SectionGate state={of.state} retry={of.retry} what={what} testId={testId} rows={1}>
      {children}
    </SectionGate>
  );
}

/** What the account's own organization has: channels, brands, services, what happened. Not for the platform's administrator. */
function OwnOrganization({ approvals: showApprovals, health }: { approvals: boolean; health: { state: SandboxState<HealthResponse>; retry: () => void } }) {
  const brands = useSandbox<BrandList>(LIVE, sandboxApi.brands);
  const channels = useSandbox<ChannelList>(LIVE, sandboxApi.channels);
  const accounts = useSandbox(LIVE, loadAccounts);
  const wf = useSandbox<WorkflowExecutionList>(LIVE, sandboxApi.workflows);
  const cr = useSandbox<ContentRequestList>(LIVE, sandboxApi.contentRequests);
  const rc = useSandbox<ReceiptList>(LIVE, sandboxApi.receipts);
  const activity = [wf, cr, rc];
  const activityError = activity.find((x) => x.state.status === "error");
  const activityReady = activity.every((x) => x.state.data);
  return (
    <>
      <div className="grid grid-kpi" data-testid="kpi-grid">
        <Part of={channels} what="Channels" testId="home-channels">
          {(d) => {
            const c = platformCounts(d.items);
            return (
              <KpiCard label="Channels" value={c.inScope} note={`${c.whatsapp.inScope} WhatsApp · ${c.youtube.inScope} YouTube${d.next_cursor ? " · more exist" : ""}`} icon="platforms" testId="kpi-channels" />
            );
          }}
        </Part>
        {showApprovals ? <PendingApprovals /> : null}
        <Part of={brands} what="Brands" testId="home-brands">
          {(d) => (
            <KpiCard label="Brands" value={d.items.length} note={<span data-testid="brand-list">{d.items.length === 0 ? "No brand yet" : d.items.map((x) => x.name).join(" · ")}</span>} icon="users" tone="cyan" />
          )}
        </Part>
        <Part of={health} what="Services" testId="home-services">
          {(d) => (
            <KpiCard label="Services" value={d.status === "ok" ? "All work" : "Partly working"} note={`Checked ${relativeTime(d.checked_at)}`} icon="health" tone={d.status === "ok" ? "green" : "amber"} testId="kpi-services" />
          )}
        </Part>
      </div>
      <div className="grid grid-main section">
        <Part of={channels} what="Channels" testId="home-channel-cards">
          {(d) => {
            const byPlatform = accounts.state.data ? accounts.state.data.items : null;
            return (
              <PlatformOverview
                rows={d.items}
                connection={(p) => {
                  if (!byPlatform) return null;
                  const n = byPlatform.filter((a) => a.platform === p && a.status !== "archived").length;
                  return <Link href="/workspace?tab=connections" className="pill">{n === 0 ? "No account added" : `${n} account${n === 1 ? "" : "s"} added`}</Link>;
                }}
              />
            );
          }}
        </Part>
        {activityError?.state.error ? (
          <ConnectionError error={activityError.state.error} onRetry={() => activity.forEach((x) => x.retry())} />
        ) : activityReady ? (
          <ActivityFeed items={buildActivity(wf.state.data, cr.state.data, rc.state.data)} now={(ts) => relativeTime(ts)} />
        ) : (
          <LoadingState label="Loading what happened…" rows={1} />
        )}
      </div>
    </>
  );
}

function PendingApprovals() {
  const approvals = useSandbox<ApprovalList>(LIVE, sandboxApi.approvals);
  return (
    <Part of={approvals} what="Approvals" testId="home-approvals">
      {(a) => {
        const n = a.items.filter((i) => i.decision === "PENDING").length;
        return (
          <KpiCard
            label="Approvals"
            value={n}
            note={<span data-testid="approvals-waiting">{n} wait for a decision{a.next_cursor ? " (first page only; more exist)" : ""}</span>}
            icon="approvals"
            tone="amber"
          />
        );
      }}
    </Part>
  );
}

function ConnectedDashboard({ insights }: { insights?: ReactNode }) {
  const health = useSandbox<HealthResponse>(LIVE, sandboxApi.systemHealth);
  const ctx = useSandbox<ContextResponse>(LIVE, sandboxApi.context);
  const [turn, setTurn] = useState(0);
  const c = ctx.state.data;
  const admin = isPlatformAdmin(c);
  const h = health.state.data;
  return (
    <>
      <PageHeader
        eyebrow={admin ? "Super Admin" : "Overview"}
        title={admin ? "Your clients today" : "Your content today"}
        subtitle={admin ? "What waits for a decision, what needs attention and what comes next, for every client." : "What waits for a decision, what needs attention and what comes next."}
        actions={
          <>
            <button type="button" className="btn" onClick={() => (setTurn((n) => n + 1), health.refresh(), ctx.refresh())}>
              <Icon name="refresh" size={14} /> Refresh
            </button>
            {admin ? (
              <Link href="/platform/clients" className="btn btn-primary" data-testid="home-clients">
                <Icon name="users" size={14} /> Clients
              </Link>
            ) : (
              <Link href="/content/requests" className="btn btn-primary" data-testid="home-ask">
                <Icon name="studio" size={14} /> Ask for content
              </Link>
            )}
          </>
        }
      />
      <div key={turn} className="stack">
        {insights}
        {ctx.state.error ? <ConnectionError error={ctx.state.error} onRetry={ctx.retry} /> : c && !admin ? <OwnOrganization approvals={!insights} health={health} /> : null}
        {admin ? (
          <p className="small" data-testid="home-scope-note">
            Looking for plans, limits and running automations? <Link href="/platform">Open the platform overview</Link>
          </p>
        ) : null}
        {h ? (
          <p className="small muted" data-testid="dashboard-safety-flags">
            Reported by the server {formatUtc(h.checked_at)}: production {reported(h.production)} · live publishing {flagText(h.live_publishing)} · paid usage {flagText(h.paid_usage)} · spend cap {formatInrMinor(h.spend_cap_minor)}.
          </p>
        ) : null}
      </div>
    </>
  );
}

/** `insights`: the content overview of the portal (Mission 41 lane A), first on the page. */
export function DashboardView({ mode, insights }: { mode: ApiMode; insights?: ReactNode }) {
  return mode === "offline-demo" ? <OfflineDashboard /> : <ConnectedDashboard insights={insights} />;
}
