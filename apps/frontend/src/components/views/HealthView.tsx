"use client";

import type { ApiMode } from "../../lib/mode";
import type { AuditResponse, HealthResponse, ReceiptList } from "../../contracts/generated";
import { ConnectionError } from "../ConnectionError";
import { SyntheticLabel } from "../SyntheticLabel";
import { sandboxApi } from "../../lib/sandbox-client";
import { useRetryAll, useSandbox } from "../../lib/use-sandbox";
import { formatInrMinor, formatUtc, humanize, platformLabel, shortId } from "../../lib/format";
import { NOT_REPORTED, flagText, reported } from "../../lib/reported";
import { Icon } from "../ui/Icon";
import { EmptyState, LoadingState, Notice, PageHeader } from "../ui/primitives";
import { HealthPanel } from "../dashboard/sections";
import { SectionState } from "../ui/resource";
import { healthApi, type WatchdogStateOut } from "../../lib/health-client";
import { countText } from "../../lib/reported";

function stateTone(v: string): string {
  const u = v.toUpperCase();
  return u === "OK" ? "ok" : u === "STALE" || u === "MISSING" ? "warn" : "bad";
}

/** Watchdog state exactly as reported by GET /sandbox/v1/watchdog/state (read-only; nothing is acknowledged here). */
function WatchdogPanel({ w }: { w: WatchdogStateOut }) {
  const services = w.services ?? [];
  const incidents = w.open_incidents ?? [];
  const freezes = w.active_freezes ?? [];
  return (
    <div className="stack" data-testid="watchdog" data-status={w.status}>
      <p className="small" style={{ margin: 0 }}>
        <span className={`pill ${stateTone(w.status)}`} data-testid="watchdog-status">
          <span className={`dot ${stateTone(w.status)}`} aria-hidden="true" /> {w.status}
        </span>{" "}
        {w.reason} · checked {formatUtc(w.checked_at)} · last activity {w.last_activity_at ? formatUtc(w.last_activity_at) : "not reported"} · age{" "}
        {typeof w.age_s === "number" ? `${w.age_s.toFixed(1)} s` : "not reported"} (stale after {countText(w.stale_after_s)} s)
        {w.frozen === true ? <strong> · FROZEN</strong> : null}
      </p>
      {services.length === 0 ? (
        <EmptyState icon="activity" title="No service heartbeats reported" testId="watchdog-services-empty" />
      ) : (
        <div className="table-wrap">
          <table data-testid="watchdog-services">
            <caption>Heartbeats (monitoring only; the watchdog never restarts a service)</caption>
            <thead>
              <tr>
                {["Service", "Scope", "State", "Cadence / grace", "Last heartbeat (UTC)"].map((x) => (
                  <th key={x} scope="col">{x}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {services.map((v) => (
                <tr key={`${v.scope}:${v.service_id}`} data-testid="watchdog-service" data-state={v.state}>
                  <th scope="row"><code>{v.service_id}</code></th>
                  <td>{v.scope}</td>
                  <td><span className={`badge badge-${stateTone(v.state) === "ok" ? "ok" : stateTone(v.state) === "warn" ? "warn" : "bad"}`}>{v.state}</span></td>
                  <td>{v.cadence_s} s / {v.grace_s} s</td>
                  <td>{v.last_heartbeat_at ? formatUtc(v.last_heartbeat_at) : "never"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div data-testid="watchdog-incidents" data-count={incidents.length}>
        <h3 style={{ margin: "4px 0" }}>Open incidents ({incidents.length})</h3>
        {incidents.length === 0 ? (
          <p className="small muted" style={{ margin: 0 }}>No open incident reported.</p>
        ) : (
          <ul className="list">
            {incidents.map((i) => (
              <li key={i.incident_id} className="list-row" data-testid="watchdog-incident" data-severity={i.severity}>
                <span className="svc-icon"><Icon name="alert" size={16} /></span>
                <div className="grow">
                  <div className="list-title">
                    {i.severity} · {humanize(i.kind)} · <code>{i.service_id}</code>
                  </div>
                  <div className="list-sub">
                    {i.status} · escalation level {i.escalation_level} · {i.acknowledged ? "acknowledged" : "not acknowledged"} ·{" "}
                    {i.service_recovered ? "service has recovered since" : "service not recovered"} · opened {formatUtc(i.opened_at)}
                  </div>
                </div>
              </li>
            ))}
          </ul>
        )}
        <p className="small muted" style={{ margin: "4px 0 0" }}>
          Acknowledging an incident is an operator action outside this console; this page only reads the state.
        </p>
      </div>
      {freezes.length > 0 && (
        <Notice tone="bad" icon="lock">
          <span data-testid="watchdog-freezes">
            Active freezes: {freezes.map((f) => `${f.scope} (${f.actions.join(", ") || "no actions listed"}) since ${formatUtc(f.frozen_at)}`).join(" · ")}
          </span>
        </Notice>
      )}
    </div>
  );
}

function Header({ onRefresh }: { onRefresh?: () => void }) {
  return (
    <PageHeader
      eyebrow="Operations"
      title="System Health"
      subtitle="Service status, audit-chain integrity and sandbox delivery receipts, all read live from the backend."
      actions={
        onRefresh ? (
          <button type="button" className="btn btn-sm" onClick={onRefresh}>
            <Icon name="refresh" size={14} /> Re-check
          </button>
        ) : undefined
      }
    />
  );
}

function ConnectedHealth() {
  const health = useSandbox<HealthResponse>("connected-sandbox", sandboxApi.systemHealth);
  const audit = useSandbox<AuditResponse>("connected-sandbox", sandboxApi.audit);
  const receipts = useSandbox<ReceiptList>("connected-sandbox", sandboxApi.receipts);
  const watchdog = useSandbox("connected-sandbox", healthApi.watchdog);
  const retryAll = useRetryAll(health.retry, audit.retry, receipts.retry);
  const refreshAll = useRetryAll(health.refresh, audit.refresh, receipts.refresh);
  const failed = [health, audit, receipts].find((s) => s.state.status === "error");
  if (failed?.state.error) {
    return (
      <>
        <Header />
        <ConnectionError error={failed.state.error} onRetry={retryAll} />
      </>
    );
  }
  if (!health.state.data || !audit.state.data || !receipts.state.data) {
    return (
      <>
        <Header />
        <LoadingState label="Checking backend services…" rows={2} />
      </>
    );
  }
  const h = health.state.data;
  const a = audit.state.data;
  const r = receipts.state.data;
  return (
    <>
      <Header onRefresh={refreshAll} />
      <div className="grid grid-2">
        <HealthPanel health={h} testId="health-services" />
        <div className="stack">
          <section className="card">
            <div className="card-head">
              <div>
                <h2>Audit chain</h2>
                <p>Hash-chained, HMAC-keyed audit log</p>
              </div>
              <span className={`pill ${a.chain_valid ? "ok" : "bad"}`}>
                <span className={`dot ${a.chain_valid ? "ok" : "bad"}`} aria-hidden="true" />
                {a.chain_valid ? "Chain valid" : "Chain invalid"}
              </span>
            </div>
            <div className="card-body">
              <dl className="kv">
                <dt>Verification</dt>
                <dd>{a.chain_reason}</dd>
                <dt>Events loaded</dt>
                <dd data-testid="audit-loaded">{a.items.length}{a.next_cursor ? " (first page; more exist and are not counted here)" : ""}</dd>
                <dt>Latest</dt>
                <dd>{a.items.length ? `${humanize(a.items[a.items.length - 1].event_type)} · ${formatUtc(a.items[a.items.length - 1].created_at)}` : "—"}</dd>
              </dl>
            </div>
          </section>
          <section className="card">
            <div className="card-head">
              <div>
                <h2>Safety flags (backend)</h2>
                <p>Reported by the health endpoint; not configurable here</p>
              </div>
            </div>
            <div className="card-body chip-row">
              <span className="pill bad" data-testid="flag-production">Production {reported(h.production)}</span>
              <span className="pill warn" data-testid="flag-live-publishing">Live publishing {flagText(h.live_publishing)}</span>
              <span className="pill warn" data-testid="flag-paid-usage">Paid usage {flagText(h.paid_usage)}</span>
              <span className="pill warn" data-testid="flag-spend-cap">Spend cap {formatInrMinor(h.spend_cap_minor)}</span>
            </div>
          </section>
        </div>
      </div>
      <section className="card section">
        <div className="card-head">
          <div>
            <h2>Independent watchdog</h2>
            <p>GET /sandbox/v1/watchdog/state · heartbeats, open incidents and freezes</p>
          </div>
          <button type="button" className="btn btn-sm" onClick={watchdog.refresh}>
            <Icon name="refresh" size={14} /> Re-check watchdog
          </button>
        </div>
        <div className="card-body">
          <SectionState state={watchdog.state} retry={watchdog.retry} what="Watchdog state" contract="GET /sandbox/v1/watchdog/state" testId="watchdog-state">
            {(w) => <WatchdogPanel w={w} />}
          </SectionState>
        </div>
      </section>
      <section className="card section">
        <div className="card-head">
          <div>
            <h2>
              Sandbox delivery receipts <SyntheticLabel />
            </h2>
            <p>Issued after sandbox approvals; every receipt records that no external call was made</p>
          </div>
        </div>
        {r.items.length === 0 ? (
          <EmptyState icon="receipt" title="No receipts yet">Approving a sandbox item issues a synthetic receipt.</EmptyState>
        ) : (
          <ul className="list">
            {r.items.map((x) => (
              <li key={x.receipt_id} className="list-row">
                <span className="svc-icon"><Icon name="receipt" size={16} /></span>
                <div className="grow">
                  <div className="list-title mono">{x.receipt_id}</div>
                  <div className="list-sub">
                    {platformLabel(x.platform)} · approval {shortId(x.approval_id)} · asset {shortId(x.asset_sha256, 12)}
                  </div>
                </div>
                <span className="badge badge-neutral">{x.delivery ?? `delivery ${NOT_REPORTED}`}</span>
                <span className="list-sub nowrap">{formatUtc(x.created_at)}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}

export function HealthView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo") {
    return (
      <>
        <Header />
        <Notice tone="warn">Offline Demo Mode: the backend is not connected, so no service health can be reported.</Notice>
      </>
    );
  }
  return <ConnectedHealth />;
}
