"use client";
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
import { EmptyState, LoadingState, Notice, PageHeader } from "../ui/primitives";
import { APPROVED_SCOPE, platformCounts } from "../dashboard/sections";
import { PlatformsOps } from "./PlatformsOps";

const STATE_TEXT: Record<PlatformState, string> = {
  PLANNING_SCOPE_LIVE_OFF: "Planning scope / live OFF",
  OFF: "OFF",
  PENDING_OWNER_DECISION: "Pending owner decision",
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

function Header({ source }: { source: string }) {
  return (
    <PageHeader
      eyebrow="Distribution"
      title="Platforms & Channels"
      subtitle={
        <>
          {source} Approved planning scope: 7 WhatsApp + 3 YouTube channels. Every other platform is OFF. Live publishing
          is OFF for all rows. <SyntheticLabel />
        </>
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
                <span className="cell-sub">Authorized for planning · {APPROVED_SCOPE[p]} approved</span>
              </div>
            </div>
            <dl className="platform-stats">
              <div className="platform-stat">
                <dt>Configured</dt>
                <dd>{s.configured}</dd>
              </div>
              <div className="platform-stat">
                <dt>In scope</dt>
                <dd>{s.inScope}</dd>
              </div>
              <div className="platform-stat">
                <dt>Live</dt>
                <dd>{s.live}</dd>
              </div>
            </dl>
            <div className="chip-row">
              <span className="badge badge-warn">Live OFF</span>
              <span className="badge badge-neutral">Sandbox delivery only</span>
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
            <span className="cell-sub">Not authorized · cannot deliver</span>
          </div>
        </div>
        <div className="chip-row">
          {off.map((r) => (
            <span key={r.id} className={`badge ${r.state === "OFF" ? "badge-neutral" : "badge-warn"}`}>
              {platformLabel(r.platform)} · {r.state === "OFF" ? "Off" : "Owner decision"}
            </span>
          ))}
        </div>
        <p className="small muted">
          {c.disabled} disabled · {c.pendingDecision} pending owner decision. The publish gate denies every disabled
          platform server-side.
        </p>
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
              ["scope", "Authorized"],
              ["disabled", "Not authorized"],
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
                <th scope="col">Channel / platform</th>
                <th scope="col">Platform</th>
                <th scope="col">Status</th>
                <th scope="col">Authorization</th>
                <th scope="col">Live publishing</th>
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
                        <span className="cell-sub mono">{r.id}</span>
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
                      {r.planning_scope ? (
                        <span className="row small">
                          <span className="dot ok" aria-hidden="true" /> Authorized (sandbox)
                        </span>
                      ) : (
                        <span className="row small muted">
                          <span className="dot idle" aria-hidden="true" /> Not authorized
                        </span>
                      )}
                    </td>
                    <td>
                      <button
                        type="button"
                        className="btn btn-sm"
                        disabled
                        aria-label={`Enable live publishing for ${r.label} (disabled: live publishing OFF)`}
                        data-testid="live-publish-control"
                      >
                        <Icon name="lock" size={13} /> Enable live
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <div className="card-foot">
        Showing {shown.length} of {rows.length} channel records. Channel records are not authorizations: only the
        planning-scope rows may receive sandbox deliveries.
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
      <Header source="Offline demo rows (mock)." />
      <PlatformSummary rows={rows} />
      <ChannelTable rows={rows} caption="Platform and channel status (synthetic placeholders)" />
    </>
  );
}

function ConnectedPlatforms({ after }: { after: ReactNode }) {
  const { state, retry } = useSandbox<ChannelList>("connected-sandbox", sandboxApi.channels);
  const brands = useSandbox<BrandList>("connected-sandbox", sandboxApi.brands);
  if (state.status === "error" && state.error) {
    return (
      <>
        <Header source="Channels from the local sandbox backend." />
        <ConnectionError error={state.error} onRetry={retry} />
      </>
    );
  }
  if (state.status !== "ok" || !state.data) {
    return (
      <>
        <Header source="Channels from the local sandbox backend." />
        <LoadingState label="Loading channels from the connected sandbox…" rows={2} />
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
      <Header source="Channels from the local sandbox backend for the authenticated scope." />
      {rows.length === 0 && brands.state.data?.items.length === 0 ? null : rows.length === 0 ? ( // no brand selected: the selector below says so
        <section className="card">
          <EmptyState icon="platforms" title="No channels in scope (empty state).">
            The backend returned no channel records for this operator scope.
          </EmptyState>
        </section>
      ) : (
        <>
          <PlatformSummary rows={rows} />
          <Notice tone="info" icon="lock">
            Sandbox delivery restrictions: deliveries produce synthetic receipts (<code>SANDBOX_NO_EXTERNAL_CALL</code>) and
            never call a platform API. Enabling live publishing is not possible from this console.
          </Notice>
          <div className="mt-2">
            <ChannelTable rows={rows} caption="Platform and channel status (connected sandbox, synthetic)" />
          </div>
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
