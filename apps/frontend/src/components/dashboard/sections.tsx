import Link from "next/link";
import type { ReactNode } from "react";
import type { HealthResponse } from "../../contracts/generated";
import { formatUtc, parseSubject, platformLabel } from "../../lib/format";
import { Icon, type IconName } from "../ui/Icon";
import { EmptyState, statusTone } from "../ui/primitives";
import { SyntheticLabel } from "../SyntheticLabel";

/* ---------------- Pipeline ---------------- */

type StageState = "live" | "preview" | "held" | "planned";
const STAGES: { name: string; desc: string; state: StageState; tag: string }[] = [
  { name: "Content Request", desc: "Brief, brand and channel captured via the sandbox API", state: "live", tag: "Sandbox" },
  { name: "Ideation", desc: "Topic research and angle suggestions", state: "planned", tag: "Planned" },
  { name: "Generation", desc: "Draft from the mock AI provider inside a Temporal workflow", state: "live", tag: "Sandbox" },
  { name: "Optimization", desc: "Synthetic optimization proposal returned with each draft", state: "preview", tag: "Preview" },
  { name: "Approval", desc: "Human approval queue; signals stay on HOLD", state: "live", tag: "Sandbox" },
  { name: "Publishing", desc: "Live publishing OFF; sandbox receipts only", state: "held", tag: "Held" },
  { name: "Analytics", desc: "Performance feedback loop", state: "planned", tag: "Planned" },
];

export function PipelineCard() {
  return (
    <section className="card" data-testid="pipeline">
      <div className="card-head">
        <div>
          <h2>Content automation pipeline</h2>
          <p>Stages implemented in the sandbox are highlighted. Nothing reaches a real platform.</p>
        </div>
        <div className="chip-row">
          <span className="badge badge-accent">Sandbox</span>
          <span className="badge badge-info">Preview</span>
          <span className="badge badge-bad">Held</span>
          <span className="badge badge-neutral">Planned</span>
        </div>
      </div>
      <div className="card-body">
        <ol className="pipeline">
          {STAGES.map((s, i) => {
            const cls = s.state === "live" ? "is-live" : s.state === "planned" ? "is-planned" : s.state === "held" ? "is-held" : "";
            const badge =
              s.state === "live" ? "badge-accent" : s.state === "preview" ? "badge-info" : s.state === "held" ? "badge-bad" : "badge-neutral";
            return (
              <li key={s.name} className={`stage ${cls}`} data-stage-state={s.state}>
                <span className="stage-num">STEP {i + 1}</span>
                <span className="stage-name">{s.name}</span>
                <span className="stage-desc">{s.desc}</span>
                <span>
                  <span className={`badge ${badge}`}>{s.tag}</span>
                </span>
              </li>
            );
          })}
        </ol>
      </div>
    </section>
  );
}

/* ---------------- Platforms ---------------- */

export interface ChannelLike {
  platform: string;
  planning_scope: boolean;
  state: string;
  live_enabled?: boolean;
}

/** Approved planning scope (owner decision). Shown next to the configured counts returned by the API. */
export const APPROVED_SCOPE: Record<string, number> = { whatsapp: 7, youtube: 3 };

export function platformCounts(rows: ChannelLike[]) {
  const by = (p: string) => rows.filter((r) => r.platform === p);
  const wa = by("whatsapp");
  const yt = by("youtube");
  const others = rows.filter((r) => r.platform !== "whatsapp" && r.platform !== "youtube");
  return {
    total: rows.length,
    inScope: rows.filter((r) => r.planning_scope).length,
    live: rows.filter((r) => r.live_enabled === true).length,
    whatsapp: { configured: wa.length, inScope: wa.filter((r) => r.planning_scope).length, live: wa.filter((r) => r.live_enabled === true).length },
    youtube: { configured: yt.length, inScope: yt.filter((r) => r.planning_scope).length, live: yt.filter((r) => r.live_enabled === true).length },
    disabled: others.filter((r) => r.state === "OFF").length,
    pendingDecision: others.filter((r) => r.state === "PENDING_OWNER_DECISION").length,
  };
}

function PlatformCard({
  platform,
  configured,
  inScope,
  live,
  connection,
}: {
  platform: "whatsapp" | "youtube";
  configured: number;
  inScope: number;
  live: number;
  connection: ReactNode;
}) {
  const approved = APPROVED_SCOPE[platform];
  return (
    <div className="card platform-card is-interactive" data-testid={`platform-card-${platform}`}>
      <div className="platform-id">
        <span className={`platform-logo ${platform}`}>
          <Icon name={platform} size={22} />
        </span>
        <div>
          <h3>{platformLabel(platform)}</h3>
          <span className="cell-sub">Approved scope · {approved} channels</span>
        </div>
        <span className="spacer" />
        {/* derived from the returned records, not assumed */}
        {live > 0 ? (
          <span className="badge badge-bad" data-testid={`platform-live-${platform}`}>{live} live (unexpected)</span>
        ) : (
          <span className="badge badge-warn" data-testid={`platform-live-${platform}`}>Live OFF</span>
        )}
      </div>
      <dl className="platform-stats">
        <div className="platform-stat">
          <dt>Configured</dt>
          <dd>{configured}</dd>
        </div>
        <div className="platform-stat">
          <dt>In scope</dt>
          <dd>
            {inScope}
            <span className="muted small"> / {approved}</span>
          </dd>
        </div>
        <div className="platform-stat">
          <dt>Live enabled</dt>
          <dd>{live}</dd>
        </div>
      </dl>
      <div className="chip-row small">
        <span className="pill">
          <Icon name="lock" size={13} /> Sandbox delivery only
        </span>
        {connection}
      </div>
    </div>
  );
}

export function PlatformOverview({ rows, connection }: { rows: ChannelLike[]; connection: ReactNode }) {
  const c = platformCounts(rows);
  return (
    <section className="card" data-testid="platform-overview">
      <div className="card-head">
        <div>
          <h2>Platform overview</h2>
          <p>
            {c.total} channel records returned · {c.inScope} in the approved planning scope · {c.live} live
          </p>
        </div>
        <Link href="/platforms" className="btn btn-sm">
          View channels <Icon name="arrow" size={14} />
        </Link>
      </div>
      <div className="card-body stack">
        <div className="grid grid-2">
          <PlatformCard platform="whatsapp" {...c.whatsapp} connection={connection} />
          <PlatformCard platform="youtube" {...c.youtube} connection={connection} />
        </div>
        <div className="notice">
          <Icon name="ban" size={16} />
          <div>
            <strong>{c.disabled} other platforms disabled</strong> (Instagram, Facebook, X, LinkedIn, Telegram, TikTok,
            Pinterest, Threads) · {c.pendingDecision} awaiting owner decision. Disabled platforms are listed for
            completeness and are not authorized channels.
          </div>
        </div>
      </div>
    </section>
  );
}

/* ---------------- Approvals preview ---------------- */

export interface ApprovalLike {
  approval_id: string;
  title: string;
  kind: "content" | "regulated" | "signal";
  requested_at: string;
  decision?: string;
  context?: string;
}

export function ApprovalPreview({ items, total }: { items: ApprovalLike[]; total: number }) {
  return (
    <section className="card" data-testid="approval-preview">
      <div className="card-head">
        <div>
          <h2>Approval queue</h2>
          <p>
            {items.length} pending of {total} · synthetic sandbox items <SyntheticLabel />
          </p>
        </div>
        <Link href="/approvals" className="btn btn-sm">
          Review queue <Icon name="arrow" size={14} />
        </Link>
      </div>
      {items.length === 0 ? (
        <EmptyState icon="approvals" title="Nothing waiting for approval" testId="approval-preview-empty">
          New drafts from Content Studio appear here automatically.
        </EmptyState>
      ) : (
        <ul className="list">
          {items.slice(0, 5).map((a) => {
            const { title, category } = parseSubject(a.title);
            return (
              <li key={a.approval_id} className="list-row">
                <span className="svc-icon">
                  <Icon name={a.kind === "signal" ? "ban" : "file"} size={16} />
                </span>
                <div className="grow">
                  <div className="list-title">{title}</div>
                  <div className="list-sub">
                    {a.context ?? (category ? `Category: ${category}` : "Content")} · {formatUtc(a.requested_at)}
                  </div>
                </div>
                {a.kind === "signal" ? (
                  <span className="badge badge-hold">HOLD</span>
                ) : a.kind === "regulated" ? (
                  <span className="badge badge-regulated">Reg.</span>
                ) : (
                  <span className="badge badge-warn">Pending</span>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

/* ---------------- Health ---------------- */

const SERVICES: { key: "api" | "database" | "temporal" | "objectstore"; name: string; desc: string; icon: IconName }[] = [
  { key: "api", name: "FastAPI", desc: "Sandbox API /sandbox/v1", icon: "server" },
  { key: "database", name: "PostgreSQL", desc: "Forced RLS · pgvector", icon: "database" },
  { key: "temporal", name: "Temporal", desc: "Durable workflow engine", icon: "workflows" },
  { key: "objectstore", name: "Object storage", desc: "S3-compatible (Garage)", icon: "box" },
];

export function serviceStatuses(h: HealthResponse): Record<string, string> {
  return { api: "ok", database: h.database, temporal: h.temporal, objectstore: h.objectstore };
}

export function HealthPanel({ health, testId = "backend-health" }: { health: HealthResponse; testId?: string }) {
  const st = serviceStatuses(health);
  return (
    <section className="card" data-testid={testId}>
      <div className="card-head">
        <div>
          <h2>System health</h2>
          <p>Live from GET /sandbox/v1/system/health</p>
        </div>
        <span className={`pill ${health.status === "ok" ? "ok" : "warn"}`}>
          <span className={`dot ${health.status === "ok" ? "ok" : "warn"}`} aria-hidden="true" />
          {health.status === "ok" ? "Operational" : "Degraded"}
        </span>
      </div>
      <ul className="list">
        {SERVICES.map((s) => {
          const v = st[s.key];
          const tone = statusTone(v);
          return (
            <li key={s.key} className="list-row" data-service={s.key}>
              <span className="svc-icon">
                <Icon name={s.icon} size={16} />
              </span>
              <div className="grow">
                <div className="list-title">{s.name}</div>
                <div className="list-sub">{s.desc}</div>
              </div>
              <span className={`pill ${tone === "idle" ? "" : tone}`}>
                <span className={`dot ${tone}`} aria-hidden="true" />
                {v}
              </span>
            </li>
          );
        })}
        <li className="list-row">
          <span className="svc-icon">
            <Icon name="activity" size={16} />
          </span>
          <div className="grow">
            <div className="list-title">Watchdog</div>
            <div className="list-sub">Worker heartbeat: {health.worker_heartbeat}</div>
          </div>
          <span className={`pill ${health.watchdog_last_seen ? "ok" : ""}`}>
            <span className={`dot ${health.watchdog_last_seen ? "ok" : "idle"}`} aria-hidden="true" />
            {health.watchdog_last_seen ? "seen" : "not running"}
          </span>
        </li>
      </ul>
      <div className="card-foot">
        Overall {health.status} · database {health.database} · Temporal {health.temporal} · object store {health.objectstore} ·
        checked {formatUtc(health.checked_at)}
      </div>
    </section>
  );
}

/* ---------------- Activity ---------------- */

export interface ActivityItem {
  id: string;
  at: string;
  title: string;
  detail: string;
  icon: IconName;
  status?: string;
}

export function ActivityFeed({ items, now }: { items: ActivityItem[]; now?: (ts: string) => string }) {
  return (
    <section className="card" data-testid="recent-activity">
      <div className="card-head">
        <div>
          <h2>Recent activity</h2>
          <p>Workflow executions, content requests, sandbox receipts and audit events</p>
        </div>
      </div>
      {items.length === 0 ? (
        <EmptyState icon="activity" title="No activity recorded yet" testId="activity-empty">
          The sandbox has no workflow runs, receipts or audit events in this scope. Create a draft in Content Studio to
          start one.
        </EmptyState>
      ) : (
        <ul className="list">
          {items.slice(0, 8).map((a) => (
            <li key={a.id} className="list-row">
              <span className="svc-icon">
                <Icon name={a.icon} size={16} />
              </span>
              <div className="grow">
                <div className="list-title">{a.title}</div>
                <div className="list-sub">{a.detail}</div>
              </div>
              <div style={{ textAlign: "right" }}>
                {a.status && (
                  <div>
                    <span className={`badge ${statusTone(a.status) === "ok" ? "badge-ok" : statusTone(a.status) === "bad" ? "badge-bad" : statusTone(a.status) === "warn" ? "badge-warn" : "badge-neutral"}`}>
                      {a.status.replace(/_/g, " ")}
                    </span>
                  </div>
                )}
                <time className="list-sub nowrap" dateTime={a.at}>
                  {now ? now(a.at) : formatUtc(a.at)}
                </time>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
