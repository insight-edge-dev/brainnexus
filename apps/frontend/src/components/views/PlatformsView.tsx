"use client";
import Link from "next/link";
import type { ReactNode } from "react";
import { useId, useMemo, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import type { BrandList, ChannelList } from "../../contracts/generated";
import { SyntheticLabel } from "../SyntheticLabel";
import { ConnectionError } from "../ConnectionError";
import { sandboxApi } from "../../lib/sandbox-client";
import { useSandbox } from "../../lib/use-sandbox";
import { PLATFORM_ROWS, type PlatformState } from "../../mock/data";
import { platformLabel } from "../../lib/format";
import { Icon } from "../ui/Icon";
import { EmptyState, LoadingState, PageHeader } from "../ui/primitives";
import { platformCounts } from "../dashboard/sections";
import { WebsiteContract } from "../m45/WebsiteContract";
import { PlatformSwitches } from "../m47/PlatformSwitches";
import { useShellStatus } from "../shell/ShellStatus";
import { PlatformsOps } from "./PlatformsOps";

const STATE_TEXT: Record<PlatformState, string> = {
  PLANNING_SCOPE_LIVE_OFF: "Can be planned",
  OFF: "Not available",
  PENDING_OWNER_DECISION: "Waits for a decision",
};

interface Row {
  id: string;
  platform: string;
  label: string;
  state: string;
  planning_scope: boolean;
  live_enabled: boolean;
  brand_id: string | null;
}

type Filter = "all" | "scope" | "disabled";

function Header({ offline = false }: { offline?: boolean }) {
  return (
    <PageHeader
      eyebrow="Brand"
      title="Platforms & Channels"
      subtitle={<>The channels content can be planned for. Publishing is switched off everywhere. {offline ? <SyntheticLabel /> : null}</>}
      actions={
        offline ? undefined : (
          <Link href="/workspace?tab=connections" className="btn btn-primary" data-testid="platforms-connect">
            <Icon name="plug" size={14} /> Connect a channel
          </Link>
        )
      }
    />
  );
}

function PlatformSummary({ rows }: { rows: Row[] }) {
  const c = platformCounts(rows);
  const off = rows.filter((r) => r.platform !== "whatsapp" && r.platform !== "youtube");
  return (
    <div className="grid grid-3" style={{ marginBottom: "1.25rem" }}>
      {(["whatsapp", "youtube"] as const).map((p) => {
        const s = c[p];
        return (
          <div key={p} className="card platform-card is-interactive" data-testid={`platform-card-${p}`}>
            <div className="platform-id">
              <span className={`platform-logo ${p}`}>
                <Icon name={p} size={22} />
              </span>
              <div>
                <h2 style={{ fontSize: "0.98rem" }}>{platformLabel(p)}</h2>
                <span className="cell-sub">{s.configured} channel{s.configured === 1 ? "" : "s"}</span>
              </div>
            </div>
            <dl className="platform-stats">
              <div className="platform-stat">
                <dt>Channels</dt>
                <dd>{s.configured}</dd>
              </div>
              <div className="platform-stat">
                <dt>Can be planned</dt>
                <dd>{s.inScope}</dd>
              </div>
              <div className="platform-stat">
                <dt>Publishing</dt>
                <dd>{s.live}</dd>
              </div>
            </dl>
            <div className="chip-row">
              <span className="badge badge-neutral">Publishing off</span>
            </div>
          </div>
        );
      })}
      <div className="card platform-card">
        <div className="platform-id">
          <span className="platform-logo off">
            <Icon name="ban" size={20} />
          </span>
          <div>
            <h2 style={{ fontSize: "0.98rem" }}>Other platforms</h2>
            <span className="cell-sub">Not available yet</span>
          </div>
        </div>
        <div className="chip-row">
          {off.map((r) => (
            <span key={r.id} className={`badge ${r.state === "OFF" ? "badge-neutral" : "badge-warn"}`}>
              {platformLabel(r.platform)} · {r.state === "OFF" ? "off" : "waits for a decision"}
            </span>
          ))}
        </div>
        <p className="small muted">Nothing can be planned or published there.</p>
      </div>
    </div>
  );
}

function ChannelTable({ rows, caption }: { rows: Row[]; caption: string }) {
  const [q, setQ] = useState("");
  const [platform, setPlatform] = useState("all");
  const [filter, setFilter] = useState<Filter>("all");
  const ids = { q: useId(), p: useId() };
  const platforms = useMemo(() => Array.from(new Set(rows.map((r) => r.platform))), [rows]);
  const shown = rows.filter((r) => {
    if (platform !== "all" && r.platform !== platform) return false;
    if (filter === "scope" && !r.planning_scope) return false;
    if (filter === "disabled" && r.planning_scope) return false;
    if (q.trim()) {
      const s = q.trim().toLowerCase();
      if (!`${r.label} ${r.platform} ${r.id}`.toLowerCase().includes(s)) return false;
    }
    return true;
  });
  const counts = { all: rows.length, scope: rows.filter((r) => r.planning_scope).length, disabled: rows.filter((r) => !r.planning_scope).length };

  return (
    <section className="card">
      <div className="toolbar">
        <div className="search">
          <Icon name="search" size={15} />
          <label htmlFor={ids.q} className="sr-only">Search channels</label>
          <input id={ids.q} className="input" type="search" placeholder="Search channels…" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <label htmlFor={ids.p} className="sr-only">Filter by platform</label>
        <select id={ids.p} className="select" value={platform} onChange={(e) => setPlatform(e.target.value)}>
          <option value="all">All platforms</option>
          {platforms.map((p) => (
            <option key={p} value={p}>{platformLabel(p)}</option>
          ))}
        </select>
        <span className="spacer" />
        <div className="tabs" role="tablist" aria-label="Channel authorization">
          {(
            [
              ["all", "All"],
              ["scope", "Can be planned"],
              ["disabled", "Not available"],
            ] as const
          ).map(([k, label]) => (
            <button key={k} type="button" role="tab" className="tab" aria-selected={filter === k} onClick={() => setFilter(k)}>
              {label} <span className="tab-count">{counts[k]}</span>
            </button>
          ))}
        </div>
      </div>
      {shown.length === 0 ? (
        <EmptyState icon="search" title="No channels match these filters" testId="filter-empty">
          Clear the search or choose another platform.
        </EmptyState>
      ) : (
        <div className="table-wrap">
          <table data-testid="platform-table">
            <caption>{caption}</caption>
            <thead>
              <tr>
                <th scope="col">Channel</th>
                <th scope="col">Platform</th>
                <th scope="col">Status</th>
                <th scope="col">Publishing</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((r) => {
                const st = r.state as PlatformState;
                const icon = r.platform === "whatsapp" || r.platform === "youtube" ? r.platform : r.platform === "website" ? "globe" : "ban";
                const badge = st === "PLANNING_SCOPE_LIVE_OFF" ? "badge-accent" : st === "PENDING_OWNER_DECISION" ? "badge-warn" : "badge-neutral";
                return (
                  <tr key={r.id} data-testid="platform-row" data-platform={r.platform} data-state={r.state}>
                    <th scope="row">
                      <span className="cell-title">
                        {r.label}
                      </span>
                    </th>
                    <td>
                      <span className="row">
                        <span className={`platform-logo ${r.planning_scope ? r.platform : "off"}`} style={{ width: 26, height: 26, borderRadius: 7 }}>
                          <Icon name={icon} size={14} />
                        </span>
                        {platformLabel(r.platform)}
                      </span>
                    </td>
                    <td>
                      <span className={`badge ${badge}`}>{STATE_TEXT[st] ?? r.state}</span>
                    </td>
                    <td>
                      <span className="row small muted" data-testid="live-publish-state">
                        <Icon name="lock" size={13} /> Off
                      </span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <div className="card-foot">
        {shown.length} of {rows.length} channels shown.
      </div>
    </section>
  );
}

function OfflinePlatforms() {
  const rows: Row[] = PLATFORM_ROWS.map((r) => ({
    id: r.id,
    platform: r.platform,
    label: r.label,
    state: r.state,
    planning_scope: r.state === "PLANNING_SCOPE_LIVE_OFF",
    live_enabled: r.live_enabled,
    brand_id: null,
  }));
  return (
    <>
      <Header offline />
      <PlatformSummary rows={rows} />
      <ChannelTable rows={rows} caption="Channels (made-up examples)" />
    </>
  );
}

function ConnectedPlatforms({ after }: { after: ReactNode }) {
  const boss = useShellStatus().portal.data?.platform_role === "platform_admin";
  const { state, retry } = useSandbox<ChannelList>("connected-sandbox", sandboxApi.channels);
  const brands = useSandbox<BrandList>("connected-sandbox", sandboxApi.brands);
  if (state.status === "error" && state.error) {
    return (
      <>
        <Header />
        <ConnectionError error={state.error} onRetry={retry} />
      </>
    );
  }
  if (state.status !== "ok" || !state.data) {
    return (
      <>
        <Header />
        <LoadingState label="Loading channels…" rows={2} />
      </>
    );
  }
  const rows: Row[] = state.data.items.map((r) => ({
    id: r.channel_id,
    platform: r.platform,
    label: r.label,
    state: r.state,
    planning_scope: r.planning_scope,
    live_enabled: Boolean(r.live_enabled as boolean | undefined),
    brand_id: r.brand_id,
  }));
  return (
    <>
      <Header />
      {boss ? <div className="mb-2"><PlatformSwitches /></div> : null}
      {rows.length === 0 && brands.state.data?.items.length === 0 ? null : rows.length === 0 ? ( // no brand selected: the selector below says so
        <section className="card">
          <EmptyState icon="platforms" title="No channel yet">
            Channels appear here when an administrator adds them to the brand.
          </EmptyState>
        </section>
      ) : (
        <>
          <PlatformSummary rows={rows} />
          <div className="mt-2">
            <ChannelTable rows={rows} caption="All channels" />
          </div>
          {rows.some((r) => r.platform === "website") ? <div className="mt-2"><WebsiteContract /></div> : null}
        </>
      )}
      {after}
    </>
  );
}

export function PlatformsView({ mode }: { mode: ApiMode }) {
  return (
    <>
      {/* the connector panel renders only once the page reached the backend: one connection error, not two */}
      {mode === "offline-demo" ? (
        <>
          <OfflinePlatforms />
          <div className="mt-2">
            <PlatformsOps mode={mode} />
          </div>
        </>
      ) : (
        <ConnectedPlatforms after={<div className="mt-2"><PlatformsOps mode={mode} /></div>} />
      )}
    </>
  );
}
