"use client";

import { useCallback, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import type { AgentFactoryList, AgentFactoryResult, BrandList, FactoryRolesOut } from "../../contracts/generated";
import { MOCK_FACTORY_PROPOSALS, MOCK_FACTORY_ROLES, MOCK_WORKFLOW_BRANDS } from "../../mock/workflows";
import { sandboxApi } from "../../lib/sandbox-client";
import { useRetryAll } from "../../lib/use-sandbox";
import { pickBrand, useConsoleResource } from "../../lib/use-workflow";
import { humanize } from "../../lib/format";
import { countText, reported } from "../../lib/reported";
import { OwnRecordsOnly } from "../ClientReadGate";
import { ConnectionError } from "../ConnectionError";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, KpiCard, LoadingState, Notice, PageHeader } from "../ui/primitives";
import { BrandPlacesView } from "../m45/BrandPlacesView";
import { FactoryProposalForm } from "../forms/FactoryProposalForm";
import { useActor } from "../forms/shared";
import { ItemList, KindBadge, OfflineSampleNotice, RunCard } from "../ui/workflow";

function Header({ onRefresh }: { onRefresh?: () => void }) {
  return (
    <PageHeader
      eyebrow="System"
      title="Agent Factory"
      subtitle="How busy each agent role is, and proposals for more capacity or a new role. A proposal changes nothing by itself: a person decides in Approvals."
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

function fmt(v: unknown): string {
  if (v === null || v === undefined) return "not measured";
  return typeof v === "number" || typeof v === "string" || typeof v === "boolean" ? String(v) : JSON.stringify(v);
}

function ProposalDetail({ p }: { p: AgentFactoryResult }) {
  const measured = Object.entries(p.measured ?? {});
  return (
    <RunCard
      run={p}
      testId="w22-run"
      title={<>Capacity review for {p.target_role_id} <SyntheticLabel /></>}
      approvalWhat="whether this capacity proposal goes ahead (approval activates nothing here)"
      extraKinds={["NOT_ACTIVE"]}
    >
      <dl className="kv">
        <dt>Trigger</dt>
        <dd>{humanize(p.trigger) || "—"}</dd>
        <dt>Diagnosis</dt>
        <dd data-testid="w22-diagnosis">
          {humanize(p.load_pattern) || "not reached"} · bottleneck {humanize(p.bottleneck) || "—"} · action {humanize(p.action) || "—"}
          {p.current_workers != null ? ` · workers ${p.current_workers} → ${p.recommended_workers ?? p.current_workers}` : ""}
        </dd>
        <dt>Proposal</dt>
        <dd>{p.proposal_kind ? `${humanize(p.proposal_kind)} (${humanize(p.proposal_decision)})` : "no expansion proposed"}</dd>
        <dt>Candidate</dt>
        <dd data-testid="w22-candidate">
          {p.candidate_id ? (
            <>
              <code>{p.candidate_id}</code> {humanize(p.candidate_status)} <KindBadge kind="PROPOSAL" label="Proposal — not active" />
            </>
          ) : (
            "no candidate built"
          )}
        </dd>
        <dt>Evaluation</dt>
        <dd>{p.recommendation ? humanize(p.recommendation) : "not reached"}</dd>
        <dt>Lifecycle</dt>
        <dd>
          {humanize(p.lifecycle_state) || "not reached"}
          {p.approval_requirement ? ` · ${p.approval_requirement}` : ""} · activated: {p.activated ? "yes" : "no"} · registry changed: {p.registry_changed ? "yes" : "no"}
        </dd>
      </dl>
      {measured.length > 0 && (
        <div className="stack">
          <h3>Measured workload (caller-supplied windows; checked, never evidence)</h3>
          <dl className="kv" data-testid="w22-measured">
            {measured.map(([k, v]) => (
              <div key={k} style={{ display: "contents" }}>
                <dt>{humanize(k)}</dt>
                <dd>{fmt(v)}</dd>
              </div>
            ))}
          </dl>
        </div>
      )}
      <div className="grid grid-2">
        <div className="stack">
          <h3>Alternatives considered</h3>
          <ItemList
            testId="w22-alternatives"
            none="No alternatives recorded."
            items={(p.alternatives ?? []).map((a) => `${humanize(a.option)} — ${a.feasible ? "feasible" : "not feasible"}: ${a.reason} (needs ${a.requires})`)}
          />
        </div>
        <div className="stack">
          <h3>Independent evaluation checks</h3>
          <ItemList
            testId="w22-checks"
            none="No evaluation ran."
            items={(p.evaluation_checks ?? []).map((c) => `${c.result} ${humanize(c.test)} (${c.severity}): ${c.detail}`)}
          />
        </div>
        <div className="stack">
          <h3>Problems, denials and holds</h3>
          <ItemList none="None." items={[...(p.problems ?? []), ...(p.denials ?? []), ...(p.holds ?? []), ...(p.rejected_duplicative_roles ?? []).map((r) => `duplicates existing role ${r}`)]} />
        </div>
      </div>
    </RunCard>
  );
}

/** Connected: only stored figures (Mission 45). The sample below stays for the offline demonstration. */
export function FactoryView({ mode }: { mode: ApiMode }) {
  return mode === "connected-sandbox" ? <BrandPlacesView mode={mode} /> : <OfflineFactory mode={mode} />;
}

function OfflineFactory({ mode }: { mode: ApiMode }) {
  const offline = mode === "offline-demo";
  const actorId = useActor(mode);
  const brands = useConsoleResource<BrandList>(mode, sandboxApi.brands, MOCK_WORKFLOW_BRANDS);
  const roles = useConsoleResource<FactoryRolesOut>(mode, sandboxApi.factoryRoles, MOCK_FACTORY_ROLES);
  const [chosen, setChosen] = useState("");
  const brand = pickBrand(brands.state.data?.items, chosen);
  const load = useCallback(
    () => (brand ? sandboxApi.factoryProposals(brand) : Promise.resolve<AgentFactoryList>({ items: [], next_cursor: null, synthetic: true })),
    [brand],
  );
  const runs = useConsoleResource<AgentFactoryList>(mode, load, MOCK_FACTORY_PROPOSALS);
  const retryAll = useRetryAll(brands.retry, roles.retry, runs.retry);
  const failed = [brands, roles, runs].find((x) => x.state.status === "error");
  if (failed?.state.error) {
    return (
      <>
        <Header />
        <ConnectionError error={failed.state.error} onRetry={retryAll} />
      </>
    );
  }
  if (!brands.state.data || !roles.state.data || !runs.state.data) {
    return (
      <>
        <Header />
        <LoadingState label="Loading agent factory…" rows={3} kpis={3} />
      </>
    );
  }
  const r = roles.state.data;
  const items = runs.state.data.items;
  const pending = items.filter((i) => i.approval_id && (!i.approval_decision || i.approval_decision === "PENDING")).length;
  return (
    <>
      <Header onRefresh={offline ? undefined : runs.refresh} />
      <div className="stack">
        {offline && <OfflineSampleNotice what="factory proposals" />}
        {brands.state.data.items.length > 1 && (
          <div className="field">
            <label htmlFor="w22-brand">Brand</label>
            <select id="w22-brand" className="select" value={brand} onChange={(e) => setChosen(e.target.value)}>
              {brands.state.data.items.map((b) => <option key={b.brand_id} value={b.brand_id}>{b.name ?? b.brand_id}</option>)}
            </select>
          </div>
        )}
        <div className="grid grid-kpi">
          <KpiCard label="Executable roles" value={`${countText(r.counts.executable)} / ${r.counts.defined ?? r.roles.length}`} note={r.label} icon="cpu" testId="kpi-w22-executable" />
          <KpiCard label="Proposals pending a human" value={pending} note="Approval activates nothing" icon="clock" tone={pending ? "amber" : ""} />
          <KpiCard label="Real spend cap" value={reported(r.envelope.real_spend_cap as number | null | undefined)} note="Only for tests" icon="spend" />
        </div>
        <Notice tone="info">
          Submitting a capacity review needs measured queue windows (form below). A candidate role is a{" "}
          <KindBadge kind="PROPOSAL" label="proposal — not active" /> until a separate, human-approved process exists (production HOLD).
        </Notice>
        <section className="card" data-testid="w22-roles">
          <div className="card-head">
            <div>
              <h2>Role status ladder <SyntheticLabel /></h2>
              <p>
                Envelope: up to {r.envelope.sandbox_max_workers} workers; scale up at utilization ≥ {r.envelope.scale_up_utilization}, down at ≤ {r.envelope.scale_down_utilization}; at least{" "}
                {r.envelope.min_windows} windows over {r.envelope.min_evidence_minutes} minutes. Gates: {r.gates.join("; ")}.
              </p>
            </div>
          </div>
          <div className="card-body">
            <div className="chip-row">
              {Object.entries(r.counts).map(([k, v]) => (
                <span key={k} className="pill">
                  {humanize(k)}: {v}
                </span>
              ))}
            </div>
          </div>
        </section>
        <OwnRecordsOnly><FactoryProposalForm brandId={brand} offline={offline} actorId={actorId} onDone={runs.refresh} /></OwnRecordsOnly>
        {items.length === 0 ? (
          <EmptyState icon="cpu" title="No factory proposals yet" testId="w22-empty">
            A short spike, a duplicate role or a request for credentials stops before any approval is created.
          </EmptyState>
        ) : (
          items.map((p) => <ProposalDetail key={p.execution_id} p={p} />)
        )}
      </div>
    </>
  );
}
