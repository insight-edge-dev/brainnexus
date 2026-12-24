"use client";

/**
 * /providers: provider readiness and health, read-only (GET /sandbox/v1/providers). It shows each provider's kind,
 * registry decision, enabled flag, whether a credential REFERENCE is configured (never a value), circuit state,
 * last error kind, supported operations and the approved cap (0). Real execution is DISABLED: there is no enable,
 * disable, configure or test-call control on this page, and nothing here can send a request to a provider.
 */
import { useCallback } from "react";
import type { ApiMode } from "../../lib/mode";
import { providersApi, type ProviderHealthItem, type ProviderHealthList, type ProvidersResult } from "../../lib/providers-client";
import { MOCK_PROVIDERS } from "../../mock/providers";
import { useConsoleResource } from "../../lib/use-workflow";
import { formatUtc, humanize } from "../../lib/format";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, Notice, PageHeader } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { OfflineSampleNotice } from "../ui/workflow";
import { StagingReadiness } from "./StagingReadiness";
import { ProviderReadinessCards } from "./ProviderReadinessCards";
import { BenchmarkReadinessPanel } from "../m41le/BenchmarkReadinessPanel"; // Mission 41 Lane E

const SAMPLE: ProvidersResult = { available: true, data: MOCK_PROVIDERS };

function Header({ onRefresh }: { onRefresh?: () => void }) {
  return (
    <PageHeader
      eyebrow="Insights · Provider gateway"
      title="Provider Readiness"
      subtitle="Read-only health of the provider gateway: which providers exist, their registry decision, circuit state and approved cap. Real provider execution is disabled and the real spend cap is 0; this page cannot enable, configure or call a provider."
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

function yesNo(v: boolean | null | undefined, yes: string, no: string): string {
  return v === true ? yes : v === false ? no : "Unknown";
}

/** The approved cap exactly as returned; absent is Unknown (never shown as 0). A mock provider's cap is the synthetic
 * sandbox allowance (settings.synthetic_cap_microcredits), never money: it is labelled SYNTHETIC, not approved spend. */
function Cap({ v, mock }: { v: number | null | undefined; mock: boolean }) {
  if (typeof v !== "number") return <span data-testid="provider-cap" data-state="UNKNOWN">Unknown</span>;
  if (mock)
    return (
      <span data-testid="provider-cap" data-state="SYNTHETIC">
        {v.toLocaleString("en-US")} µcr (synthetic sandbox credits, not spend)
      </span>
    );
  return (
    <span data-testid="provider-cap" data-state={v === 0 ? "ZERO" : "NONZERO"}>
      {v.toLocaleString("en-US")} µcr{v === 0 ? " (no approved spend)" : ""}
    </span>
  );
}

function ProviderRow({ p }: { p: ProviderHealthItem }) {
  const ops = p.supported_operations ?? [];
  return (
    <tr data-testid="provider-row" data-provider={p.provider_id} data-kind={p.kind} data-enabled={String(p.enabled === true)}>
      <th scope="row">
        <code>{p.provider_id}</code> {p.synthetic !== false ? <SyntheticLabel /> : null}
      </th>
      <td data-testid="provider-kind">{p.kind === "mock" ? "Mock (synthetic)" : p.kind === "real" ? "Real (disabled)" : humanize(p.kind)}</td>
      <td data-testid="provider-decision">{p.decision ? humanize(p.decision) : "Unknown"}</td>
      <td data-testid="provider-enabled">{yesNo(p.enabled, "Enabled", "Disabled")}</td>
      <td data-testid="provider-configured" title="Whether a credential reference exists; the value is never shown">
        {yesNo(p.configured, "Reference present", "No reference")}
      </td>
      <td data-testid="provider-circuit">{p.circuit_state ? humanize(p.circuit_state) : "Unknown"}</td>
      <td data-testid="provider-last-error">{p.last_error_kind ? humanize(p.last_error_kind) : "None recorded"}</td>
      <td data-testid="provider-operations">{ops.length ? ops.join(", ") : "None"}</td>
      <td className="num">
        <Cap v={p.approved_cap_microcredits} mock={p.kind === "mock"} />
      </td>
      <td className="num" data-testid="provider-real-calls">
        {typeof p.real_calls_total === "number" ? p.real_calls_total : "Unknown"}
      </td>
    </tr>
  );
}

function Providers({ d }: { d: ProviderHealthList }) {
  const disabled = d.real_execution !== "ENABLED";
  return (
    <>
      <div className={`notice ${disabled ? "warn" : "bad"}`} data-testid="real-execution" data-state={d.real_execution ?? "UNKNOWN"}>
        <Icon name="lock" size={16} />
        <div>
          Real provider execution: <strong>{d.real_execution ?? "Unknown"}</strong>.{" "}
          {disabled
            ? "No request can reach a real provider: paid usage is OFF, the real spend cap is 0 and every real adapter ships disabled."
            : "The backend reports real execution as enabled; this console still offers no control over it."}
          {d.checked_at ? <> Checked {formatUtc(d.checked_at)}.</> : null}
        </div>
      </div>
      <ProviderReadinessCards list={d} />
      {d.items.length === 0 ? (
        <EmptyState icon="plug" title="No providers registered" testId="providers-empty">
          The provider gateway returned no providers.
        </EmptyState>
      ) : (
        <section className="card" data-testid="providers">
          <div className="card-head">
            <div>
              <h2>
                Providers <SyntheticLabel />
              </h2>
              <p>As returned by the gateway. A credential is shown only as whether a reference exists, never its value.</p>
            </div>
          </div>
          <div className="card-body">
            <div className="table-wrap">
              <table>
                <caption>Provider readiness (read-only)</caption>
                <thead>
                  <tr>
                    {["Provider", "Kind", "Decision", "Enabled", "Credential", "Circuit", "Last error", "Operations", "Approved cap", "Real calls"].map((h) => (
                      <th key={h} scope="col">
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {d.items.map((p) => (
                    <ProviderRow key={p.provider_id} p={p} />
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </section>
      )}
    </>
  );
}

export function ProvidersView({ mode }: { mode: ApiMode }) {
  const offline = mode === "offline-demo";
  const load = useCallback(() => providersApi.health(), []);
  const res = useConsoleResource<ProvidersResult>(mode, load, SAMPLE);
  return (
    <ResourceGate resources={[res]} header={<Header />} loadingLabel="Loading provider readiness…" rows={2}>
      {() => {
        const r = res.state.data as ProvidersResult;
        return (
    <>
      <Header onRefresh={offline ? undefined : res.refresh} />
      <div className="stack">
        {offline && <OfflineSampleNotice what="provider readiness rows" />}
        <p className="muted">
          Rules: no provider is enabled from this console; the approved cap stays 0 until a separately authorized staging usage mode exists; synthetic mock output is never
          real evidence. <SyntheticLabel />
        </p>
        {r.available ? (
          <Providers d={r.data} />
        ) : (
          <div data-testid="providers-unavailable">
            <Notice tone="warn">Provider readiness is not available: {r.reason}. Nothing is assumed; real provider execution stays disabled.</Notice>
          </div>
        )}
        <StagingReadiness mode={mode} />
        {/* ---- Mission 41 Lane E (operator-approved beyond RC4): real-provider benchmark readiness matrix ---- */}
        <BenchmarkReadinessPanel mode={mode} />
        {/* ---- end Mission 41 Lane E ---- */}
      </div>
    </>
        );
      }}
    </ResourceGate>
  );
}
