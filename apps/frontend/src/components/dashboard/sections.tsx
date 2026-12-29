import Link from "next/link";
import type { ReactNode } from "react";
import type { HealthResponse } from "../../contracts/generated";
import { formatUtc, parseSubject, platformLabel } from "../../lib/format";
import { Icon, type IconName } from "../ui/Icon";
import { EmptyState, statusTone } from "../ui/primitives";
import { SyntheticLabel } from "../SyntheticLabel";

/* ---------------- Platforms ---------------- */

export interface ChannelLike {
  platform: string;
  planning_scope: boolean;
  state: string;
  live_enabled?: boolean;
}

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
  return (
    <div className="card platform-card is-interactive" data-testid={`platform-card-${platform}`}>
      <div className="platform-id">
        <span className={`platform-logo ${platform}`}>
          <Icon name={platform} size={22} />
        </span>
        <div>
          <h3>{platformLabel(platform)}</h3>
          <span className="cell-sub">{configured} channel{configured === 1 ? "" : "s"}</span>
        </div>
        <span className="spacer" />
        {/* derived from the returned records, not assumed */}
        {live > 0 ? (
          <span className="badge badge-bad" data-testid={`platform-live-${platform}`}>{live} live (unexpected)</span>
        ) : (
          <span className="badge badge-neutral" data-testid={`platform-live-${platform}`}>Publishing off</span>
        )}
      </div>
      <dl className="platform-stats">
        <div className="platform-stat">
          <dt>Channels</dt>
          <dd>{configured}</dd>
        </div>
        <div className="platform-stat">
          <dt>Can be planned</dt>
          <dd>
            {inScope}
          </dd>
        </div>
        <div className="platform-stat">
          <dt>Publishing</dt>
          <dd>{live}</dd>
        </div>
      </dl>
      <div className="chip-row small">
        {connection}
      </div>
    </div>
  );
}

export function PlatformOverview({ rows, connection }: { rows: ChannelLike[]; connection: (platform: "whatsapp" | "youtube") => ReactNode }) {
  const c = platformCounts(rows);
  return (
    <section className="card" data-testid="platform-overview">
      <div className="card-head">
        <div>
          <h2>Your channels</h2>
          <p>
            {c.inScope} channel{c.inScope === 1 ? "" : "s"} can be planned{c.live ? ` · ${c.live} publishing` : ""}
          </p>
        </div>
        <Link href="/platforms" className="btn btn-sm">
          All channels <Icon name="arrow" size={14} />
        </Link>
      </div>
      <div className="card-body stack">
        <div className="grid grid-2">
          <PlatformCard platform="whatsapp" {...c.whatsapp} connection={connection("whatsapp")} />
          <PlatformCard platform="youtube" {...c.youtube} connection={connection("youtube")} />
        </div>
        {c.disabled + c.pendingDecision > 0 ? <p className="small muted" style={{ margin: 0 }}>Other platforms cannot be used yet.</p> : null}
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
            {items.length} of {total} wait <SyntheticLabel />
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
  { key: "api", name: "Application", desc: "Answers every page", icon: "server" },
  { key: "database", name: "Database", desc: "Keeps every record", icon: "database" },
  { key: "temporal", name: "Workflow engine", desc: "Runs the production steps", icon: "workflows" },
  { key: "objectstore", name: "File storage", desc: "Keeps pictures, sound and video", icon: "box" },
];

/** A part is null for everybody but a platform administrator (Mission 45). */
export function serviceStatuses(h: HealthResponse): Record<string, string | null> {
  return { api: "ok", database: h.database, temporal: h.temporal, objectstore: h.objectstore };
}

export function HealthPanel({ health, testId = "backend-health" }: { health: HealthResponse; testId?: string }) {
  const st = serviceStatuses(health);
  return (
    <section className="card" data-testid={testId}>
      <div className="card-head">
        <div>
          <h2>System health</h2>
          <p>Asked from each service a moment ago</p>
        </div>
        <span className={`pill ${health.status === "ok" ? "ok" : "warn"}`}>
          <span className={`dot ${health.status === "ok" ? "ok" : "warn"}`} aria-hidden="true" />
          {health.status === "ok" ? "All work" : "Partly working"}
        </span>
      </div>
      <ul className="list">
        {SERVICES.map((s) => {
          const v = st[s.key];
          if (v == null || v === "not used") return null;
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
            <div className="list-sub">Looks after the services and reports failures</div>
          </div>
          <span className={`pill ${health.watchdog_last_seen ? "ok" : ""}`}>
            <span className={`dot ${health.watchdog_last_seen ? "ok" : "idle"}`} aria-hidden="true" />
            {health.watchdog_last_seen ? "seen" : "not running"}
          </span>
        </li>
      </ul>
      <div className="card-foot">
        Checked {formatUtc(health.checked_at)}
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
          <p>Newest first</p>
        </div>
      </div>
      {items.length === 0 ? (
        <EmptyState icon="activity" title="No activity recorded yet" testId="activity-empty">
          Runs, drafts and deliveries appear here as soon as there are some.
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
