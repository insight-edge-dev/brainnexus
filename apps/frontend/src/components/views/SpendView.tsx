"use client";

import type { ReactNode } from "react";
import type { ApiMode } from "../../lib/mode";
import type { HealthResponse, SpendResponse } from "../../contracts/generated";
import { SyntheticLabel } from "../SyntheticLabel";
import { ConnectionError } from "../ConnectionError";
import { sandboxApi } from "../../lib/sandbox-client";
import { useRetryAll, useSandbox } from "../../lib/use-sandbox";
import { NOT_REPORTED, flagText, isReported, reported } from "../../lib/reported";
import { realProviderCallAllowed } from "../../lib/policy";
import { MOCK_USAGE, SAFETY } from "../../mock/data";
import { formatInrMinor, formatInt } from "../../lib/format";
import { Icon } from "../ui/Icon";
import { EmptyState, KpiCard, LoadingState, Notice, PageHeader } from "../ui/primitives";

function Header({ onRefresh }: { onRefresh?: () => void }) {
  return (
    <PageHeader
      eyebrow="Cost control"
      title="Spend & Usage"
      subtitle="Zero-spend sandbox: the provider gateway reserves cost before every call and denies any real provider while the cap is ₹0."
      actions={
        onRefresh ? (
          <button type="button" className="btn btn-sm" onClick={onRefresh}>
            <Icon name="refresh" size={14} /> Refresh
          </button>
        ) : undefined
      }
    />
  );
}

/** `allowed` null = the backend did not report enough to decide (shown as such, never as "denied"). */
function CapPanel({
  capMinor,
  currency,
  paidUsage,
  allowed,
  children,
}: {
  capMinor: number | undefined;
  currency: string | undefined;
  paidUsage: string;
  allowed: boolean | null;
  children?: ReactNode;
}) {
  return (
    <section className="card">
      <div className="card-head">
        <div>
          <h2>Spend cap</h2>
          <p>Enforced by the backend provider gateway (ADR-0017, PROPOSED); this page only displays it.</p>
        </div>
        <span className={`pill ${allowed === false ? "ok" : "warn"}`} data-testid="zero-spend-state">
          <Icon name="shield" size={13} /> Zero-spend {allowed === null ? "not reported" : allowed ? "not enforced" : "enforced"}
        </span>
      </div>
      <div className="card-body stack">
        <p data-testid="spend-cap" style={{ fontSize: "0.95rem" }}>
          Cap: <strong>{reported(capMinor)} {currency ?? `(currency ${NOT_REPORTED})`}</strong> ({formatInrMinor(capMinor)}) · Paid usage{" "}
          <strong data-testid="paid-usage">{paidUsage}</strong> → real provider calls:{" "}
          <strong data-testid="real-calls" className={allowed === false ? "badge badge-bad" : ""}>
            {allowed === null ? "NOT REPORTED" : allowed ? "ALLOWED" : "ALL DENIED"}
          </strong>
        </p>
        {children}
      </div>
    </section>
  );
}

function OfflineSpend() {
  const allowed = realProviderCallAllowed(0);
  const attempted = MOCK_USAGE.reduce((n, u) => n + u.calls_attempted, 0);
  const denied = MOCK_USAGE.reduce((n, u) => n + u.calls_denied, 0);
  return (
    <>
      <Header />
      <div className="grid grid-kpi">
        <KpiCard label="Current real spend" value={formatInrMinor(0)} note="Mock data" icon="spend" tone="green" />
        <KpiCard label="Approved spend cap" value={`₹${SAFETY.spend_cap}`} note="Paid usage OFF" icon="lock" tone="amber" />
        <KpiCard label="Remaining budget" value={formatInrMinor(0)} note="Cap 0 ⇒ nothing to spend" icon="layers" />
        <KpiCard label="Calls denied" value={denied} unit={`of ${attempted}`} note="Mock provider usage" icon="ban" tone="red" />
      </div>
      <div className="stack section">
        <CapPanel capMinor={SAFETY.spend_cap} currency={SAFETY.spend_cap_currency} paidUsage={SAFETY.paid_usage} allowed={allowed} />
        <section className="card">
          <div className="card-head">
            <div>
              <h2>
                Provider usage (mock) <SyntheticLabel />
              </h2>
            </div>
          </div>
          <div className="table-wrap">
            <table>
              <caption>Mock provider usage — synthetic, not evidence</caption>
              <thead>
                <tr>
                  <th scope="col">Provider</th>
                  <th scope="col" className="num">Calls attempted</th>
                  <th scope="col" className="num">Calls denied</th>
                  <th scope="col" className="num">Real spend</th>
                  <th scope="col">Source</th>
                </tr>
              </thead>
              <tbody>
                {MOCK_USAGE.map((u) => (
                  <tr key={u.provider_label}>
                    <th scope="row">{u.provider_label}</th>
                    <td className="num">{u.calls_attempted}</td>
                    <td className="num">{u.calls_denied}</td>
                    <td className="num">{u.real_spend}</td>
                    <td><SyntheticLabel /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </>
  );
}

function ConnectedSpend() {
  const spend = useSandbox<SpendResponse>("connected-sandbox", sandboxApi.spend);
  // Paid usage is a backend flag (GET /system/health), not the console's own policy constant.
  const health = useSandbox<HealthResponse>("connected-sandbox", sandboxApi.systemHealth);
  const retry = useRetryAll(spend.retry, health.retry);
  const refresh = useRetryAll(spend.refresh, health.refresh);
  const failed = [spend, health].find((r) => r.state.status === "error" && r.state.error);
  if (failed?.state.error) {
    return (
      <>
        <Header />
        <ConnectionError error={failed.state.error} onRetry={retry} />
      </>
    );
  }
  if (!spend.state.data || !health.state.data) {
    return (
      <>
        <Header />
        <LoadingState label="Loading spend data from the connected sandbox…" kpis={4} rows={1} />
      </>
    );
  }
  const s = spend.state.data;
  const h = health.state.data;
  const capMinor: number | undefined = s.spend_cap_minor;
  const realCap: number | undefined = s.real_cap_microcredits;
  // Decided only from reported caps; an absent cap is "not reported", never assumed to be 0.
  const allowed = isReported(realCap) && isReported(capMinor) ? realCap > 0 && capMinor > 0 : null;
  const real = s.providers.filter((p) => p.kind === "real");
  const realConsumed = real.reduce((n, p) => n + p.consumed_microcredits, 0);
  const remaining = isReported(realCap) ? Math.max(0, realCap - realConsumed) : undefined;

  return (
    <>
      <Header onRefresh={refresh} />
      <div className="grid grid-kpi" data-testid="spend-kpis">
        <KpiCard label="Current real spend" value={formatInt(realConsumed)} unit="µcredits" note={`${real.length} real provider(s) metered`} icon="spend" tone="green" testId="kpi-real-spend" />
        <KpiCard
          label="Approved spend cap"
          value={formatInrMinor(capMinor)}
          note={`Real cap ${isReported(realCap) ? `${formatInt(realCap)} µcredits` : NOT_REPORTED}`}
          icon="lock"
          tone="amber"
          testId="kpi-spend-cap"
        />
        <KpiCard
          label="Remaining budget"
          value={isReported(remaining) ? formatInt(remaining) : NOT_REPORTED}
          unit={isReported(remaining) ? "µcredits" : undefined}
          note="Cap minus real spend"
          icon="layers"
          testId="kpi-remaining"
        />
        <KpiCard label="Denied attempts" value={s.denied_attempts} note="Calls blocked by the gateway" icon="ban" tone="red" />
      </div>

      <div className="stack section">
        <CapPanel capMinor={capMinor} currency={s.currency} paidUsage={flagText(h.paid_usage)} allowed={allowed}>
          <p data-testid="spend-summary" className="small muted">
            Real provider cap: {reported(realCap)} microcredits · mock reserved: {s.reserved_microcredits} · mock
            settled: {s.settled_microcredits} · denied attempts: {s.denied_attempts}
          </p>
          {allowed === false && realConsumed === 0 ? (
            <Notice tone="ok" icon="check">
              Sandbox status: <strong>zero spend</strong> (real cap 0 and no real consumption reported). Content generation uses
              the mock AI provider only; it is metered in synthetic microcredits and never bills.
            </Notice>
          ) : (
            <Notice tone="warn" icon="alert">
              <span data-testid="spend-not-zero">
                Zero spend cannot be confirmed from this response: real cap {reported(realCap)}, real consumption {formatInt(realConsumed)} µcredits.
                Nothing is assumed.
              </span>
            </Notice>
          )}
        </CapPanel>

        <section className="card">
          <div className="card-head">
            <div>
              <h2>
                Provider access &amp; usage (connected sandbox, mock) <SyntheticLabel />
              </h2>
              <p>From the spend ledger at GET /sandbox/v1/spend</p>
            </div>
          </div>
          {s.providers.length === 0 ? (
            <EmptyState icon="cpu" title="No provider usage in scope (empty state)." />
          ) : (
            <div className="table-wrap">
              <table>
                <caption>Sandbox provider usage — synthetic, not evidence</caption>
                <thead>
                  <tr>
                    <th scope="col">Provider</th>
                    <th scope="col">Kind</th>
                    <th scope="col">Access</th>
                    <th scope="col" className="num">Cap (µcr)</th>
                    <th scope="col">Utilization</th>
                    <th scope="col" className="num">Reserved</th>
                    <th scope="col" className="num">Settled</th>
                    <th scope="col" className="num">Denied</th>
                    <th scope="col" className="num">Real spend</th>
                    <th scope="col">Source</th>
                  </tr>
                </thead>
                <tbody>
                  {s.providers.map((p) => {
                    const pct = p.cap_microcredits > 0 ? Math.min(100, (p.consumed_microcredits / p.cap_microcredits) * 100) : 0;
                    const blocked = p.kind === "real" && p.cap_microcredits <= 0;
                    return (
                      <tr key={p.provider_id} data-testid="provider-row" data-provider={p.provider_id}>
                        <th scope="row">
                          <span className="row">
                            <span className="svc-icon" style={{ width: 28, height: 28 }}>
                              <Icon name="cpu" size={14} />
                            </span>
                            {p.provider_id}
                          </span>
                        </th>
                        <td>
                          <span className={`badge ${p.kind === "real" ? "badge-warn" : "badge-info"}`}>{p.kind}</span>
                        </td>
                        <td>
                          {blocked ? (
                            <span className="badge badge-bad">Blocked · cap 0</span>
                          ) : (
                            <span className="badge badge-ok">Mock only</span>
                          )}
                        </td>
                        <td className="num">{formatInt(p.cap_microcredits)}</td>
                        <td style={{ minWidth: 120 }}>
                          <div className="meter" aria-hidden="true">
                            <span style={{ width: `${pct}%` }} />
                          </div>
                          <span className="cell-sub">{pct > 0 && pct < 0.01 ? "<0.01" : pct.toFixed(pct > 0 && pct < 1 ? 2 : 0)}% used</span>
                        </td>
                        <td className="num">{formatInt(p.reserved_microcredits)}</td>
                        <td className="num">{formatInt(p.consumed_microcredits)}</td>
                        <td className="num">{p.calls_denied}</td>
                        <td className="num">{p.kind === "real" ? formatInt(p.consumed_microcredits) : 0}</td>
                        <td><SyntheticLabel /></td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    </>
  );
}

export function SpendView({ mode }: { mode: ApiMode }) {
  return mode === "offline-demo" ? <OfflineSpend /> : <ConnectedSpend />;
}
