"use client";

import type { ApiMode } from "../../lib/mode";
import type { AuditResponse, HealthResponse, ReceiptList } from "../../contracts/generated";
import { ConnectionError } from "../ConnectionError";
import { SyntheticLabel } from "../SyntheticLabel";
import { sandboxApi } from "../../lib/sandbox-client";
import { useRetryAll, useSandbox } from "../../lib/use-sandbox";
import { formatUtc, humanize, platformLabel, shortId } from "../../lib/format";
import { Icon } from "../ui/Icon";
import { EmptyState, LoadingState, Notice, PageHeader } from "../ui/primitives";
import { HealthPanel } from "../dashboard/sections";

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
                <dt>Events in scope</dt>
                <dd>{a.items.length}</dd>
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
              <span className="pill bad">Production {h.production}</span>
              <span className="pill warn">Live publishing {h.live_publishing ? "ON" : "OFF"}</span>
              <span className="pill warn">Paid usage {h.paid_usage ? "ON" : "OFF"}</span>
              <span className="pill warn">Spend cap {h.spend_cap_minor} INR</span>
            </div>
          </section>
        </div>
      </div>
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
                <span className="badge badge-neutral">{x.delivery ?? "SANDBOX_NO_EXTERNAL_CALL"}</span>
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
