"use client";

import type { ApiMode } from "../../lib/mode";
import { SyntheticLabel } from "../SyntheticLabel";
import { ConnectionError } from "../ConnectionError";
import { sandboxApi } from "../../lib/sandbox-client";
import { useSandbox } from "../../lib/use-sandbox";
import { realProviderCallAllowed } from "../../lib/policy";
import { MOCK_USAGE, SAFETY } from "../../mock/data";

function OfflineSpend() {
  const allowed = realProviderCallAllowed(0);
  return (
    <>
      <h1>Spend</h1>
      <section aria-labelledby="cap-heading">
        <h2 id="cap-heading">Spend cap</h2>
        <p data-testid="spend-cap">
          Cap: <strong>{SAFETY.spend_cap} {SAFETY.spend_cap_currency}</strong> · Paid usage{" "}
          <strong>{SAFETY.paid_usage}</strong> → real provider calls:{" "}
          <strong data-testid="real-calls">{allowed ? "ALLOWED" : "ALL DENIED"}</strong>
        </p>
        <p>Zero-spend enforcement is a backend responsibility (ADR-0017, PROPOSED); this page only displays it.</p>
      </section>
      <section aria-labelledby="usage-heading">
        <h2 id="usage-heading">
          Provider usage (mock) <SyntheticLabel />
        </h2>
        <table>
          <caption>Mock provider usage — synthetic, not evidence</caption>
          <thead>
            <tr>
              <th scope="col">Provider</th>
              <th scope="col">Calls attempted</th>
              <th scope="col">Calls denied</th>
              <th scope="col">Real spend</th>
              <th scope="col">Source</th>
            </tr>
          </thead>
          <tbody>
            {MOCK_USAGE.map((u) => (
              <tr key={u.provider_label}>
                <th scope="row">{u.provider_label}</th>
                <td>{u.calls_attempted}</td>
                <td>{u.calls_denied}</td>
                <td>{u.real_spend}</td>
                <td><SyntheticLabel /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </>
  );
}

function ConnectedSpend() {
  const { state, retry } = useSandbox("connected-sandbox", sandboxApi.spend);
  if (state.status === "error" && state.error) {
    return (
      <>
        <h1>Spend</h1>
        <ConnectionError error={state.error} onRetry={retry} />
      </>
    );
  }
  if (state.status !== "ok" || !state.data) {
    return (
      <>
        <h1>Spend</h1>
        <p role="status" data-testid="loading-state">Loading spend data from the connected sandbox…</p>
      </>
    );
  }
  const s = state.data;
  const allowed = (s.real_cap_microcredits ?? 0) > 0 && (s.spend_cap_minor ?? 0) > 0;
  return (
    <>
      <h1>Spend</h1>
      <section aria-labelledby="cap-heading">
        <h2 id="cap-heading">Spend cap</h2>
        <p data-testid="spend-cap">
          Cap: <strong>{s.spend_cap_minor ?? 0} {s.currency}</strong> · Paid usage{" "}
          <strong>OFF</strong> → real provider calls:{" "}
          <strong data-testid="real-calls">{allowed ? "ALLOWED" : "ALL DENIED"}</strong>
        </p>
        <p data-testid="spend-summary">
          Real provider cap: {s.real_cap_microcredits ?? 0} microcredits · mock reserved:{" "}
          {s.reserved_microcredits} · mock settled: {s.settled_microcredits} · denied attempts:{" "}
          {s.denied_attempts}
        </p>
        <p>Zero-spend enforcement is a backend responsibility (ADR-0017, PROPOSED); this page only displays it.</p>
      </section>
      <section aria-labelledby="usage-heading">
        <h2 id="usage-heading">
          Provider usage (connected sandbox, mock) <SyntheticLabel />
        </h2>
        {s.providers.length === 0 ? (
          <p data-testid="empty-state">No provider usage in scope (empty state).</p>
        ) : (
          <table>
            <caption>Sandbox provider usage — synthetic, not evidence</caption>
            <thead>
              <tr>
                <th scope="col">Provider</th>
                <th scope="col">Kind</th>
                <th scope="col">Cap (microcredits)</th>
                <th scope="col">Reserved</th>
                <th scope="col">Settled</th>
                <th scope="col">Denied</th>
                <th scope="col">Real spend</th>
                <th scope="col">Source</th>
              </tr>
            </thead>
            <tbody>
              {s.providers.map((p) => (
                <tr key={p.provider_id} data-testid="provider-row" data-provider={p.provider_id}>
                  <th scope="row">{p.provider_id}</th>
                  <td>{p.kind}</td>
                  <td>{p.cap_microcredits}</td>
                  <td>{p.reserved_microcredits}</td>
                  <td>{p.consumed_microcredits}</td>
                  <td>{p.calls_denied}</td>
                  <td>{p.kind === "real" ? 0 : 0}</td>
                  <td><SyntheticLabel /></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </>
  );
}

export function SpendView({ mode }: { mode: ApiMode }) {
  return mode === "offline-demo" ? <OfflineSpend /> : <ConnectedSpend />;
}
