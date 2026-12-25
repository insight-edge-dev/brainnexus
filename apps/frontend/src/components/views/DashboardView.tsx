"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import type { ApiMode } from "../../lib/mode";
import type {
  ApprovalList,
  AuditResponse,
  BrandList,
  ChannelList,
  ContentRequestList,
  ContextResponse,
  HealthResponse,
  ReceiptList,
  SpendResponse,
  WorkflowExecutionList,
} from "../../contracts/generated";
import { ScopeSwitcher } from "../ScopeSwitcher";
import { SyntheticLabel } from "../SyntheticLabel";
import { ConnectionError } from "../ConnectionError";
import { isPlatformAdmin } from "../m37/common";
import { sandboxApi } from "../../lib/sandbox-client";
import { useRetryAll, useSandbox } from "../../lib/use-sandbox";
import { validateScope } from "../../contracts/validate";
import { APPROVAL_QUEUE, PLATFORM_ROWS, SAFETY } from "../../mock/data";
import { formatInrMinor, formatInt, formatUtc, humanize, platformLabel, relativeTime, shortId } from "../../lib/format";
import { NOT_REPORTED, flagText, reported } from "../../lib/reported";
import { Icon } from "../ui/Icon";
import { KpiCard, LoadingState, Notice } from "../ui/primitives";
import {
  ActivityFeed,
  ApprovalPreview,
  HealthPanel,
  PipelineCard,
  PlatformOverview,
  platformCounts,
  serviceStatuses,
  type ActivityItem,
} from "../dashboard/sections";

function Hero({ children }: { children?: ReactNode }) {
  return (
    <div className="hero">
      <div className="hero-title">BRAIN NEXUS</div>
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
          <Icon name="alert" size={13} /> Offline demo: local mock data, backend not connected
        </span>
        <SyntheticLabel />
      </Hero>
      <div className="grid grid-kpi">
        <KpiCard label="Channels in scope" value={counts.inScope} unit={`of ${counts.total}`} note="7 WhatsApp + 3 YouTube (mock rows)" icon="platforms" />
        <KpiCard label="Approvals waiting" value={APPROVAL_QUEUE.length} note="Mock queue" icon="approvals" tone="amber" />
        <KpiCard label="Spend cap" value={`₹${SAFETY.spend_cap}`} note="All real provider calls denied" icon="spend" tone="green" />
        <KpiCard label="System health" value="—" note="Not available offline" icon="health" tone="red" />
      </div>

      <div className="section">
        <PipelineCard />
      </div>

      <div className="grid grid-main section">
        <div className="stack">
          <PlatformOverview rows={PLATFORM_ROWS.map((r) => ({ ...r, planning_scope: r.state === "PLANNING_SCOPE_LIVE_OFF" }))} connection={<span className="pill">Offline</span>} />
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
                <dt>Backend health</dt>
                <dd>ok · backend-prototype (mock) · API mode offline-demo</dd>
                <dt>Client Studio</dt>
                <dd>Separate product; not part of this console (ADR-0019, PROPOSED)</dd>
              </dl>
            </div>
          </section>
        </div>
      </div>
    </>
  );
}

function buildActivity(
  wf: WorkflowExecutionList,
  cr: ContentRequestList,
  rc: ReceiptList,
  au: AuditResponse,
): ActivityItem[] {
  const items: ActivityItem[] = [];
  for (const w of wf.items) {
    const at = w.closed_at ?? w.started_at;
    if (!at) continue;
    items.push({ id: `wf-${w.id}`, at, title: `${w.type} run`, detail: `Workflow ${shortId(w.id, 24)} · attempt ${w.attempt}`, icon: "workflows", status: w.status });
  }
  for (const r of cr.items) {
    items.push({
      id: `cr-${r.request_id}`,
      at: r.created_at,
      title: `Content request · ${platformLabel(r.platform)} ${humanize(r.format).toLowerCase()}`,
      detail: `${r.brief.slice(0, 80)}${r.brief.length > 80 ? "…" : ""}`,
      icon: "studio",
      status: r.status,
    });
  }
  for (const r of rc.items) {
    items.push({ id: `rc-${r.receipt_id}`, at: r.created_at, title: "Sandbox receipt issued", detail: `${r.delivery ?? `delivery ${NOT_REPORTED}`} · ${shortId(r.receipt_id)}`, icon: "receipt", status: "synthetic" });
  }
  for (const a of au.items) {
    items.push({ id: `au-${a.chain_index}`, at: a.created_at, title: humanize(a.event_type), detail: `Audit · ${a.actor_id} · #${a.chain_index}`, icon: "shield" });
  }
  // Content requests and their workflow runs describe the same event; keep both but newest first.
  return items.sort((x, y) => (x.at < y.at ? 1 : x.at > y.at ? -1 : 0));
}

function ConnectedDashboard({ insights }: { insights?: ReactNode }) {
  const health = useSandbox<HealthResponse>("connected-sandbox", sandboxApi.systemHealth);
  const ctx = useSandbox<ContextResponse>("connected-sandbox", sandboxApi.context);
  const brands = useSandbox<BrandList>("connected-sandbox", sandboxApi.brands);
  const approvals = useSandbox<ApprovalList>("connected-sandbox", sandboxApi.approvals);
  const channels = useSandbox<ChannelList>("connected-sandbox", sandboxApi.channels);
  const spend = useSandbox<SpendResponse>("connected-sandbox", sandboxApi.spend);
  const wf = useSandbox<WorkflowExecutionList>("connected-sandbox", sandboxApi.workflows);
  const cr = useSandbox<ContentRequestList>("connected-sandbox", sandboxApi.contentRequests);
  const rc = useSandbox<ReceiptList>("connected-sandbox", sandboxApi.receipts);
  const au = useSandbox<AuditResponse>("connected-sandbox", sandboxApi.audit);
  const all = [health, ctx, brands, approvals, channels, spend, wf, cr, rc, au];
  const retryAll = useRetryAll(...all.map((s) => s.retry));
  const refreshAll = useRetryAll(...all.map((s) => s.refresh));

  const failed = all.find((s) => s.state.status === "error");
  if (failed?.state.error) {
    return (
      <>
        <Hero />
        <ConnectionError error={failed.state.error} onRetry={retryAll} />
        {/* Mission 42: the content overview has its own source and error state; one failed tile must not hide it. */}
        {insights ? <div className="section">{insights}</div> : null}
      </>
    );
  }
  const h = health.state.data;
  const c = ctx.state.data;
  const b = brands.state.data;
  const a = approvals.state.data;
  const ch = channels.state.data;
  const sp = spend.state.data;
  if (!h || !c || !b || !a || !ch || !sp || !wf.state.data || !cr.state.data || !rc.state.data || !au.state.data) {
    return (
      <>
        <Hero />
        <LoadingState label="Loading connected sandbox data…" kpis={6} rows={2} />
      </>
    );
  }

  const scopesValid = c.scopes.map((s) => validateScope(s)).every((r) => r.ok);
  const pendingItems = a.items.filter((i) => i.decision === "PENDING");
  const counts = platformCounts(ch.items);
  const svc = serviceStatuses(h);
  const svcOk = Object.values(svc).filter((v) => v === "ok").length;
  const svcTotal = Object.values(svc).length;
  const realConsumed = sp.providers.filter((p) => p.kind === "real").reduce((n, p) => n + p.consumed_microcredits, 0);
  const now = Date.parse(h.checked_at); // server clock from the health check (keeps render pure)
  const activity = buildActivity(wf.state.data, cr.state.data, rc.state.data, au.state.data);

  return (
    <>
      <Hero>
        <span className="pill accent" data-testid="connected-mode-label">
          <Icon name="plug" size={13} /> Connected Sandbox Mode — local FastAPI backend (test files are marked TEST FIXTURE)
        </span>
        <span className="pill" data-testid="actor-context">
          <Icon name="user" size={13} /> {c.actor_id} · roles: {c.roles.length ? c.roles.join(", ") : "none"}
        </span>
        <span className={`pill ${scopesValid ? "ok" : "bad"}`} data-testid="scope-validation">
          <Icon name="shield" size={13} /> {c.scopes.length} scope(s) · scope validation: {scopesValid ? "PASSED" : "FAILED"}
        </span>
        <span className="spacer" />
        <button type="button" className="btn btn-sm" onClick={refreshAll}>
          <Icon name="refresh" size={14} /> Refresh data
        </button>
        <Link href="/studio" className="btn btn-sm btn-primary">
          <Icon name="studio" size={14} /> New content request
        </Link>
      </Hero>

      {isPlatformAdmin(c) ? (
        <div data-testid="home-scope-note" style={{ marginBottom: "1rem" }}>
          <Notice tone="info">
            Channels, approvals, brands and spend here cover your own organization only (<code>{c.scopes.find((s) => s.brand_id === null)?.tenant_id}</code>), not your clients.{" "}
            <Link href="/platform">Open the platform overview for all clients</Link>
          </Notice>
        </div>
      ) : null}

      <div className="grid grid-kpi" data-testid="kpi-grid">
        <KpiCard
          label="Channels in scope"
          value={counts.inScope}
          unit={`of ${counts.total} records`}
          note={`${counts.whatsapp.inScope} WhatsApp · ${counts.youtube.inScope} YouTube · ${counts.live} live`}
          icon="platforms"
          testId="kpi-channels"
        />
        <KpiCard
          label="Pending approvals"
          value={pendingItems.length}
          unit={`of ${a.items.length}${a.next_cursor ? "+" : ""}`}
          note={
            <span data-testid="approvals-waiting">
              {pendingItems.length} pending of {a.items.length} loaded{a.next_cursor ? " (first page only; more exist)" : ""} (synthetic sandbox approvals)
            </span>
          }
          icon="approvals"
          tone="amber"
        />
        <KpiCard
          label="Active brands"
          value={b.items.length}
          note={<span data-testid="brand-list">{b.items.length === 0 ? "No brands in scope (empty state)." : b.items.map((x) => x.name).join(" · ")}</span>}
          icon="users"
          tone="cyan"
        />
        <KpiCard
          label="Current spend"
          value={formatInt(realConsumed)}
          unit="real µcredits"
          note={`Cap ${formatInrMinor(sp.spend_cap_minor)} · ${sp.denied_attempts} denied attempts`}
          icon="spend"
          tone="green"
        />
        <KpiCard
          label="System health"
          value={h.status === "ok" ? "Healthy" : "Degraded"}
          note={`Checked ${relativeTime(h.checked_at, now)}`}
          icon="health"
          tone={h.status === "ok" ? "green" : "amber"}
        />
        <KpiCard
          label="Connected services"
          value={svcOk}
          unit={`/ ${svcTotal}`}
          note="FastAPI · PostgreSQL · Temporal · Storage"
          icon="plug"
          tone={svcOk === svcTotal ? "green" : "red"}
        />
      </div>

      {insights ? <div className="section">{insights}</div> : null}

      <div className="section">
        <PipelineCard />
      </div>

      <div className="grid grid-main section">
        <div className="stack">
          <PlatformOverview
            rows={ch.items}
            connection={
              <span className="pill">
                <span className="dot idle" aria-hidden="true" /> Not connected to platform APIs
              </span>
            }
          />
          <ApprovalPreview
            items={pendingItems.map((i) => ({
              approval_id: i.approval_id,
              title: i.title,
              kind: i.kind,
              requested_at: i.requested_at,
              context: i.property_id ? `Property ${i.property_id}` : undefined,
            }))}
            total={a.items.length}
          />
        </div>
        <div className="stack">
          <HealthPanel health={h} />
          <ActivityFeed items={activity} now={(ts) => relativeTime(ts, now)} />
          <Notice tone="warn" icon="lock">
            <span data-testid="dashboard-safety-flags">
              Safety flags from the backend: production <strong>{reported(h.production)}</strong> · live publishing{" "}
              <strong>{flagText(h.live_publishing)}</strong> · paid usage <strong>{flagText(h.paid_usage)}</strong> · spend cap{" "}
              <strong>{formatInrMinor(h.spend_cap_minor)}</strong>. Website / website builder: pending owner decision.
            </span>
          </Notice>
        </div>
      </div>
      <p className="muted small mt-2">Data loaded {formatUtc(h.checked_at)} · Client Studio is a separate product (ADR-0019, PROPOSED).</p>
    </>
  );
}

/** `insights`: an extra connected section after the KPI grid (Mission 41 lane A: the portal's content overview). */
export function DashboardView({ mode, insights }: { mode: ApiMode; insights?: ReactNode }) {
  return mode === "offline-demo" ? <OfflineDashboard /> : <ConnectedDashboard insights={insights} />;
}
