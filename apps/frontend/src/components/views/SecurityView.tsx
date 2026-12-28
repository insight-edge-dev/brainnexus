"use client";

import { useCallback, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import type { BrandList, CredentialEventList, CredentialEventResult, CredentialRegistryOut, SecurityControlsOut } from "../../contracts/generated";
import { MOCK_SECURITY_CONTROLS, MOCK_SECURITY_CREDENTIALS, MOCK_SECURITY_EVENTS, MOCK_WORKFLOW_BRANDS } from "../../mock/workflows";
import { sandboxApi } from "../../lib/sandbox-client";
import { useRetryAll } from "../../lib/use-sandbox";
import { pickBrand, useConsoleResource } from "../../lib/use-workflow";
import { formatUtc, humanize } from "../../lib/format";
import { countText } from "../../lib/reported";
import { PlatformStart, useClientRead } from "../ClientReadGate";
import { ConnectionError } from "../ConnectionError";
import { isPlatformAdmin } from "../m37/common";
import { useShellStatus } from "../shell/ShellStatus";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, KpiCard, LoadingState, Notice, PageHeader, StatusBadge } from "../ui/primitives";
import { CredentialEventForm } from "../forms/CredentialEventForm";
import { useActor } from "../forms/shared";
import { ItemList, KindBadge, OfflineSampleNotice, RunCard } from "../ui/workflow";

function Header({ onRefresh }: { onRefresh?: () => void }) {
  return (
    <PageHeader
      eyebrow="System"
      title="Security & Credentials"
      subtitle="Changes of access keys: new, renewed, withdrawn or possibly leaked, each checked against the least access needed. Only fingerprints are shown, never a key. A second person decides; nothing is changed at a provider from here."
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

function EventDetail({ e }: { e: CredentialEventResult }) {
  return (
    <RunCard
      run={e}
      testId="w23-run"
      title={<>{humanize(e.event) || "Credential event"} · {e.connector_id} <SyntheticLabel /></>}
      approvalWhat="this credential change (an independent approver; nothing is applied to a real system)"
    >
      <dl className="kv">
        <dt>Grant</dt>
        <dd data-testid="w23-grant">
          {humanize(e.grant_action) || "—"} → {e.grant_decision ?? "—"} for {e.grantee_role_id ?? "—"}
          {e.denied_attempt ? " · denied attempt logged" : ""}
          {e.privilege_expansion ? " · privilege expansion (independent approver required)" : ""}
        </dd>
        <dt>Credential</dt>
        <dd>
          vault reference fingerprint <code data-testid="w23-fingerprint">{e.ref_fingerprint ?? "none"}</code> · status {humanize(e.credential_status) || "not reached"}
          {(e.credential_flags ?? []).length ? ` · flags ${(e.credential_flags ?? []).join(", ")}` : ""}
        </dd>
        <dt>Operations</dt>
        <dd>{(e.operations ?? []).join(", ") || "none"}{(e.tools ?? []).length ? ` · tools ${(e.tools ?? []).join(", ")}` : ""}</dd>
        <dt>Isolation probes</dt>
        <dd data-testid="w23-isolation">
          {e.isolation_verdict ? (
            <>
              <StatusBadge value={e.isolation_verdict === "PASS" ? "ok" : "failed"} label={e.isolation_verdict} /> {countText(e.probes_passed)} / {countText(e.probes_total)} passed
            </>
          ) : (
            "not run"
          )}
        </dd>
        <dt>Recovery</dt>
        <dd>{humanize(e.restore_state) || "not reached"} · applied to a real system: {e.applied_to_real_system ? "yes" : "no"}</dd>
      </dl>
      {(e.reasons ?? []).length > 0 && (
        <div className="stack">
          <h3>Reasons</h3>
          <ItemList none="" items={e.reasons ?? []} />
        </div>
      )}
      {e.incident_id && (
        <div className="stack" data-testid="w23-containment">
          <h3>
            Containment plan for incident <code>{e.incident_id}</code> ({e.incident_severity}) <KindBadge kind="PROPOSAL" label="Plan — not applied" />
          </h3>
          <ItemList
            none="No containment actions."
            items={(e.containment_actions ?? []).map(
              (a) => `${a.action} → ${a.target}: ${humanize(a.status)}${a.requires_human ? ", needs a human" : ""}${a.irreversible ? ", irreversible" : ""}; applied: ${a.applied ? "yes" : "no"}`,
            )}
          />
        </div>
      )}
      {(e.refused_overrides ?? []).length > 0 && (
        <Notice tone="warn">Refused availability overrides (controls are never weakened): {(e.refused_overrides ?? []).map(humanize).join(", ")}.</Notice>
      )}
    </RunCard>
  );
}

export function SecurityView({ mode }: { mode: ApiMode }) {
  const offline = mode === "offline-demo";
  const actorId = useActor(mode);
  // an administrator of the platform records it for the client they are reading; the server decides and names them
  const reading = useClientRead();
  const forClient = isPlatformAdmin(useShellStatus().context.data) && !!reading;
  const brands = useConsoleResource<BrandList>(mode, sandboxApi.brands, MOCK_WORKFLOW_BRANDS);
  const controls = useConsoleResource<SecurityControlsOut>(mode, sandboxApi.securityControls, MOCK_SECURITY_CONTROLS);
  const [chosen, setChosen] = useState("");
  const brand = pickBrand(brands.state.data?.items, chosen);
  const loadCreds = useCallback(
    () =>
      brand
        ? sandboxApi.securityCredentials(brand)
        : Promise.resolve<CredentialRegistryOut>({ brand_id: "", connectors: [], rotation_max_days: 0, note: "", synthetic: true }),
    [brand],
  );
  const loadEvents = useCallback(
    () => (brand ? sandboxApi.securityEvents(brand) : Promise.resolve<CredentialEventList>({ items: [], next_cursor: null, synthetic: true })),
    [brand],
  );
  const creds = useConsoleResource<CredentialRegistryOut>(mode, loadCreds, MOCK_SECURITY_CREDENTIALS);
  const events = useConsoleResource<CredentialEventList>(mode, loadEvents, MOCK_SECURITY_EVENTS);
  const retryAll = useRetryAll(brands.retry, controls.retry, creds.retry, events.retry);
  const failed = [brands, controls, creds, events].find((x) => x.state.status === "error");
  if (failed?.state.error) {
    return (
      <>
        <Header />
        <ConnectionError error={failed.state.error} onRetry={retryAll} />
      </>
    );
  }
  if (!brands.state.data || !controls.state.data || !creds.state.data || !events.state.data) {
    return (
      <>
        <Header />
        <LoadingState label="Loading security and credentials…" rows={3} kpis={3} />
      </>
    );
  }
  const c = controls.state.data;
  const conns = creds.state.data.connectors;
  const items = events.state.data.items;
  const pending = items.filter((i) => i.approval_id && (!i.approval_decision || i.approval_decision === "PENDING")).length;
  const refresh = () => {
    creds.refresh();
    events.refresh();
  };
  return (
    <>
      <Header onRefresh={offline ? undefined : refresh} />
      <div className="stack">
        {offline && <OfflineSampleNotice what="credential records and lifecycle events" />}
        {brands.state.data.items.length > 1 && (
          <div className="field">
            <label htmlFor="w23-brand">Brand</label>
            <select id="w23-brand" className="select" value={brand} onChange={(e) => setChosen(e.target.value)}>
              {brands.state.data.items.map((b) => <option key={b.brand_id} value={b.brand_id}>{b.name ?? b.brand_id}</option>)}
            </select>
          </div>
        )}
        <div className="grid grid-kpi">
          <KpiCard label="Connectors with a record" value={conns.length} note="Vault references only" icon="lock" />
          <KpiCard label="Events pending a human" value={pending} note="Independent approver in Approvals" icon="clock" tone={pending ? "amber" : ""} testId="kpi-w23-pending" />
          <KpiCard label="Denied or held" value={items.filter((i) => i.status === "HELD" || i.denied_attempt).length} note="Logged, never applied" icon="ban" />
        </div>
        <Notice tone="info">
          Lifecycle events are submitted with a vault reference, never a secret. {c.note}
        </Notice>
        <section className="card" data-testid="w23-credentials">
          <div className="card-head">
            <div>
              <h2>Credential status (vault references) <SyntheticLabel /></h2>
              <p>Rotation at most every {creds.state.data.rotation_max_days} days; expiry warning {c.expiry_warning_days} days ahead. Fingerprints only: no reference or secret is shown.</p>
            </div>
          </div>
          <div className="card-body">
            {conns.length === 0 ? (
              <EmptyState icon="lock" title="No credential records for this brand" testId="w23-credentials-empty">
                A connector gets a record after its first lifecycle event.
              </EmptyState>
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th scope="col">Connector</th>
                      <th scope="col">State</th>
                      <th scope="col">Fingerprint</th>
                      <th scope="col">Grantee / operations</th>
                      <th scope="col">Rotation due</th>
                      <th scope="col">Flags</th>
                    </tr>
                  </thead>
                  <tbody>
                    {conns.map((x) => (
                      <tr key={x.connector_id} data-testid="w23-credential-row" data-state={x.state}>
                        <td>{x.connector_id}{x.platform ? ` (${x.platform})` : ""}</td>
                        <td><StatusBadge value={x.state === "ACTIVE" ? "ok" : x.state === "REVOKED" ? "failed" : "idle"} label={humanize(x.state)} /></td>
                        <td><code>{x.ref_fingerprint ?? "none"}</code></td>
                        <td className="muted">{x.grantee_role_id ?? "—"} · {(x.operations ?? []).join(", ") || "none"}</td>
                        <td className="nowrap">{x.rotation_due_at ? formatUtc(x.rotation_due_at) : "unknown"}</td>
                        <td>{(x.flags ?? []).join(", ") || "none"}{x.pending_events ? ` · ${x.pending_events} pending` : ""}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </section>
        <section className="card" data-testid="w23-controls">
          <div className="card-head">
            <div>
              <h2>Operations registry and kept controls <SyntheticLabel /></h2>
              <p>Gates: {c.gates.join("; ")}. Controls that are never weakened: {c.controls_kept.join(", ")}.</p>
            </div>
          </div>
          <div className="card-body chip-row">
            {c.operations.map((o) => (
              <span key={o.operation} className={`pill ${o.grantable ? "" : "bad"}`} title={o.description} data-testid="w23-operation" data-grantable={String(o.grantable)}>
                {humanize(o.operation)}: {o.grantable ? "grantable" : "never granted"}
              </span>
            ))}
          </div>
        </section>
        {forClient ? (
          <CredentialEventForm brandId={brand} offline={offline} actorId={actorId} onDone={refresh} forClient />
        ) : (
          <PlatformStart><CredentialEventForm brandId={brand} offline={offline} actorId={actorId} onDone={refresh} /></PlatformStart>
        )}
        {items.length === 0 ? (
          <EmptyState icon="shield" title="No credential lifecycle events yet" testId="w23-empty">
            A raw secret, an out-of-scope reference or a refused operation is denied and logged before anything else runs.
          </EmptyState>
        ) : (
          items.map((e) => <EventDetail key={e.execution_id} e={e} />)
        )}
      </div>
    </>
  );
}
