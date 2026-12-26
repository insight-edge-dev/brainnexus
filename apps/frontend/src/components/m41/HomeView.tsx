"use client";

/**
 * Mission 41 lane A (operator-approved, beyond RC4: OP-02/OP-03): the overview ("/") of both portals.
 *
 * - Offline, or a backend that does not report a portal: the existing console dashboard, unchanged.
 * - Super Admin and a client's team: the content overview (real counts in the caller's scope; per client for a
 *   platform administrator, each read audited) and the latest content, inside the console dashboard.
 * - Read-only client accounts: a client home built only from endpoints that accept client principals (the console
 *   dashboard reads endpoints that refuse them).
 */
import Link from "next/link";
import type { ContentItemList, ContentOverview } from "../../contracts/generated";
import { LifecycleBadge } from "../m44/LifecycleBadge";
import { contentApi, contentHref } from "../../lib/content-client";
import { formatUtc, relativeTime } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { PORTAL_LABEL, portalKind } from "../../lib/portal";
import { useSandbox } from "../../lib/use-sandbox";
import { useShellStatus } from "../shell/ShellStatus";
import { Icon, type IconName } from "../ui/Icon";
import { EmptyState, LoadingState, PageHeader } from "../ui/primitives";
import { DashboardView } from "../views/DashboardView";
import { ClientActivity } from "../m43/ClientActivity";
import { ContentMode } from "../m45/ContentMode";
import { SectionGate } from "./common";
import { ContentOverviewPanel } from "./ContentOverviewPanel";

const loadOverview = () => contentApi.overview(null);
const loadRecent = () => contentApi.list({ limit: 5, offset: 0 });

export function HomeView({ mode }: { mode: ApiMode }) {
  if (mode !== "connected-sandbox") return <DashboardView mode={mode} />;
  return <ConnectedHome />;
}

function ConnectedHome() {
  const { portal } = useShellStatus();
  if (portal.status === "loading" || portal.status === "idle") return <LoadingState label="Loading your portal…" kpis={6} rows={2} />;
  const kind = portalKind(portal.status === "ok" ? portal.data : null);
  if (!kind) return <DashboardView mode="connected-sandbox" />;
  if (kind === "client_viewer") return <ViewerHome />;
  return <DashboardView mode="connected-sandbox" insights={<ContentHome admin={portal.data?.platform_role === "platform_admin"} />} />;
}

/** The content overview and the latest items of the caller's scope. */
function ContentHome({ admin }: { admin: boolean }) {
  const overview = useSandbox<ContentOverview>("connected-sandbox", loadOverview);
  const recent = useSandbox<ContentItemList>("connected-sandbox", loadRecent);
  return (
    <div className="stack" data-testid="home-content">
      <div className="card-head" style={{ padding: 0 }}>
        <h2>{admin ? "Content of all clients" : "Your content"}</h2>
        <Link href="/content" className="btn btn-sm" data-testid="home-content-link">
          <Icon name="inbox" size={14} /> All content
        </Link>
      </div>
      {admin ? null : <ContentMode tenant={null} />}
      <ContentOverviewPanel state={overview.state} retry={overview.retry} admin={admin} quickLinks />
      {admin ? null : <ClientActivity />}
      <section className="card" aria-labelledby="home-recent-h">
        <div className="card-head">
          <h2 id="home-recent-h">Latest content</h2>
          <span className="small muted">Most recently updated first</span>
        </div>
        <SectionGate state={recent.state} retry={recent.retry} what="Latest content" testId="home-recent-state" rows={2}>
          {(d) =>
            d.items.length === 0 ? (
              <div className="card-body">
                <EmptyState title="No content yet" testId="home-recent-empty">
                  Content appears here as soon as a production run or an automation run starts.
                </EmptyState>
              </div>
            ) : (
              <ul className="list" data-testid="home-recent">
                {d.items.map((it) => (
                  <li key={it.content_id} className="list-row" data-testid="home-recent-row" data-status={it.status}>
                    <div className="grow">
                      <Link href={contentHref(it.content_id, admin ? it.tenant_id : null)} className="cell-title">
                        {it.title}
                      </Link>
                      <div className="cell-sub">
                        {admin ? `${it.client_name ?? it.tenant_id} · ` : ""}
                        {it.brand_name ?? it.brand_id ?? "brand not reported"} · {it.format_label ?? "format not reported"} · v{it.version}
                      </div>
                    </div>
                    <div style={{ textAlign: "right" }}>
                      <LifecycleBadge status={it.status} label={it.status_label} />
                      <div className="cell-sub" title={formatUtc(it.updated_at)}>
                        {relativeTime(it.updated_at)}
                      </div>
                    </div>
                  </li>
                ))}
              </ul>
            )
          }
        </SectionGate>
      </section>
    </div>
  );
}

const VIEWER_LINKS: { href: string; icon: IconName; title: string; body: string }[] = [
  { href: "/content", icon: "inbox", title: "Content Command Center", body: "Every item with its status, previews, versions and schedule." },
  { href: "/content/published", icon: "check", title: "Published Library", body: "What a platform has confirmed as published." },
  { href: "/workspace", icon: "users", title: "Workspace", body: "Your organization, brands and properties." },
  { href: "/automations", icon: "workflows", title: "Automations", body: "Your automations and their runs." },
  { href: "/cockpit", icon: "analytics", title: "Report", body: "The approved client view of your brand." },
];

/** Read-only client accounts: content overview, latest items and the pages of the read-only client portal. */
function ViewerHome() {
  return (
    <div className="stack" data-testid="viewer-home">
      <PageHeader
        eyebrow={PORTAL_LABEL.client_viewer}
        title="Overview"
        subtitle="What your team is producing, what waits for a decision and what is scheduled. This account can read; decisions are made by your team's approvers."
      />
      <ContentHome admin={false} />
      <section className="card" aria-labelledby="viewer-links-h">
        <div className="card-head">
          <h2 id="viewer-links-h">Your portal</h2>
        </div>
        <div className="card-body grid grid-2" data-testid="viewer-links">
          {VIEWER_LINKS.map((l) => (
            <Link key={l.href} href={l.href} className="list-row" style={{ textDecoration: "none" }}>
              <span className="row" style={{ gap: "0.6rem", alignItems: "flex-start" }}>
                <Icon name={l.icon} size={18} />
                <span>
                  <span className="cell-title">{l.title}</span>
                  <span className="cell-sub" style={{ display: "block" }}>
                    {l.body}
                  </span>
                </span>
              </span>
            </Link>
          ))}
        </div>
      </section>
    </div>
  );
}
