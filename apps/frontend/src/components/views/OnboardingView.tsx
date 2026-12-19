"use client";

import { useCallback, useId, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import type { BrandList, OnboardingCreate, OnboardingGatesOut, OnboardingList, OnboardingResult } from "../../contracts/generated";
import { MOCK_WORKFLOW_BRANDS } from "../../mock/workflows";
import { MOCK_ONBOARDING_GATES, MOCK_ONBOARDING_RUNS } from "../../mock/operations";
import { sandboxApi } from "../../lib/sandbox-client";
import { useRetryAll } from "../../lib/use-sandbox";
import { pickBrand, useConsoleResource } from "../../lib/use-workflow";
import { humanize } from "../../lib/format";
import { ConnectionError } from "../ConnectionError";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, LoadingState, Notice, PageHeader, StatusBadge } from "../ui/primitives";
import { ItemList, KindBadge, OfflineSampleNotice, RunCard } from "../ui/workflow";
import { BrandSelect, FormErrors, PATTERNS, SubmissionOutcome, errText, lenErr, newKey, numOrNull, useActor } from "../forms/shared";

function Header({ onRefresh }: { onRefresh?: () => void }) {
  return (
    <PageHeader
      eyebrow="Operations · W01"
      title="Brand Onboarding"
      subtitle="A02 proposes the universe and measurable objectives (no commercial destination assumed), A46 the deny-by-default namespace and access manifest with an isolation test, A41 the versioned policy manifest, A45 the operational environment (vault references only; connection tests not run), A48 the memory namespaces and A01 the launch preparation plan with a readiness checklist. Everything is a proposal: a named human other than the requester decides in Approvals. Nothing is written to memory, activated or published."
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

const CHECK_TONE: Record<string, string> = { PASS: "ok", MISSING: "pending", HELD: "hold", BLOCKED: "denied" };

function str(v: unknown): string {
  if (v === null || v === undefined || v === "") return "—";
  return typeof v === "object" ? JSON.stringify(v) : String(v);
}

function RunDetail({ r }: { r: OnboardingResult }) {
  return (
    <RunCard
      run={{ ...r, approval_id: r.approval_id ?? null }}
      testId="w01-run"
      title={<>{r.mode === "new_brand_proposal" ? `New brand proposal: ${r.proposed_brand_name ?? "unnamed"}` : `Onboarding ${r.brand_id ?? "brand"}`} <SyntheticLabel /></>}
      approvalWhat="whether these onboarding manifests are accepted (approval writes no memory and activates nothing)"
      extraKinds={["NOT_ACTIVE"]}
      stepsFallback={<p className="muted">The W01 summary carries the six manifests below, not a per-step trace. See the step gates above.</p>}
    >
      <dl className="kv">
        <dt>Readiness</dt>
        <dd data-testid="w01-readiness">{r.readiness ? humanize(r.readiness) : "not reached"}</dd>
        <dt>Niche</dt>
        <dd>{r.niche ?? "—"}</dd>
        <dt>Isolation</dt>
        <dd data-testid="w01-isolation">
          {r.isolation_verdict ?? "not run"}
          {(r.isolation_findings ?? []).length ? ` · ${(r.isolation_findings ?? []).join("; ")}` : ""}
        </dd>
        <dt>Commercial destination</dt>
        <dd>{r.commercial_destination ? str(r.commercial_destination) : "none assumed"}</dd>
        <dt>Approval needed</dt>
        <dd>{r.approval_level ? `${r.approval_level} (${r.approver_role ?? "approver"})` : "—"}</dd>
        <dt>Applied</dt>
        <dd>
          memory written: {r.memory_written ? "yes" : "no"} · policy version created: {r.policy_version_created ? "yes" : "no"} · activated: {r.activated ? "yes" : "no"} · published:{" "}
          {r.published ? "yes" : "no"}
        </dd>
      </dl>
      {(r.checklist ?? []).length > 0 && (
        <div className="table-wrap">
          <table className="table" data-testid="w01-checklist">
            <thead>
              <tr>
                <th scope="col">Readiness check</th>
                <th scope="col">Status</th>
                <th scope="col">Detail</th>
              </tr>
            </thead>
            <tbody>
              {(r.checklist ?? []).map((c) => (
                <tr key={c.check_id} data-testid="w01-check" data-status={c.status}>
                  <td>{c.label}</td>
                  <td>
                    <StatusBadge value={CHECK_TONE[c.status] ?? "unknown"} label={c.status} />
                  </td>
                  <td className="muted">{c.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="grid grid-2">
        <div className="stack">
          <h3>Objectives (a missing baseline stays missing)</h3>
          <ItemList
            testId="w01-objectives"
            none="No objectives recorded."
            items={(r.objectives ?? []).map((o) => `${str(o.metric)}: target ${str(o.target)} ${str(o.unit)} in ${str(o.horizon_days)} days · baseline ${o.baseline == null ? "MISSING" : str(o.baseline)}`)}
          />
        </div>
        <div className="stack">
          <h3>Connectors (connection tests not run)</h3>
          <ItemList none="No connectors recorded." items={(r.connectors ?? []).map((c) => str(c))} />
        </div>
        <div className="stack">
          <h3>Proposed and quarantined knowledge</h3>
          <ItemList
            none="No knowledge supplied."
            items={[
              ...(r.proposed_knowledge ?? []).map((k) => `proposed: ${str(k.title ?? k)}`),
              ...(r.quarantined_knowledge ?? []).map((k) => `quarantined: ${str(k.title ?? k)}`),
            ]}
          />
        </div>
        <div className="stack">
          <h3>Held routes, blocked rules and rejected references</h3>
          <ItemList
            none="None."
            items={[...(r.held_routes ?? []).map((x) => `held route: ${str(x)}`), ...(r.policy_blocked ?? []).map((x) => `blocked rule: ${str(x)}`), ...(r.rejected_refs ?? []).map((x) => `rejected: ${str(x)}`)]}
          />
        </div>
        <div className="stack">
          <h3>Launch actions (for humans)</h3>
          <ItemList none="None proposed." items={(r.actions ?? []).map((a) => Object.values(a).join(" · "))} />
        </div>
      </div>
    </RunCard>
  );
}

interface ObjectiveRow {
  metric: string;
  target: string;
  unit: string;
  horizon: string;
  baseline: string;
}

const EMPTY_OBJECTIVE: ObjectiveRow = { metric: "", target: "", unit: "", horizon: "", baseline: "" };

function OnboardingForm({ brandId, offline, actorId, onDone }: { brandId: string; offline: boolean; actorId: string | null; onDone: () => void }) {
  const id = useId();
  const [mode, setMode] = useState<OnboardingCreate["mode"]>("existing_brand");
  const [name, setName] = useState("");
  const [niche, setNiche] = useState("");
  const [description, setDescription] = useState("");
  const [objectives, setObjectives] = useState<ObjectiveRow[]>([{ ...EMPTY_OBJECTIVE }]);
  const [jurisdiction, setJurisdiction] = useState("");
  const [destination, setDestination] = useState("");
  const [connector, setConnector] = useState("");
  const [vaultRef, setVaultRef] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<OnboardingResult | null>(null);

  const errors: string[] = [];
  if (!brandId) errors.push("No brand in scope");
  if (mode === "new_brand_proposal") {
    const e = lenErr("Proposed brand name", name, 2, 120);
    if (e) errors.push(e);
  }
  for (const e of [lenErr("Niche", niche, 3, 160), lenErr("Description", description, 3, 1000)]) if (e) errors.push(e);
  objectives.forEach((o, i) => {
    const n = i + 1;
    const m = lenErr(`Objective ${n} metric`, o.metric, 3, 120);
    if (m) errors.push(m);
    const t = numOrNull(o.target);
    if (t === null || t < 0) errors.push(`Objective ${n} target: a number ≥ 0`);
    const u = lenErr(`Objective ${n} unit`, o.unit, 1, 32);
    if (u) errors.push(u);
    const h = numOrNull(o.horizon);
    if (h === null || !Number.isInteger(h) || h < 7 || h > 365) errors.push(`Objective ${n} horizon: whole days 7–365`);
    if (o.baseline.trim() !== "") {
      const b = numOrNull(o.baseline);
      if (b === null || b < 0) errors.push(`Objective ${n} baseline: a number ≥ 0, or leave empty (MISSING)`);
    }
  });
  if (jurisdiction && !PATTERNS.jurisdiction.test(jurisdiction)) errors.push("Jurisdiction: ISO code such as IN or IN-MH");
  if (destination) {
    const e = lenErr("Commercial destination", destination, 3, 200);
    if (e) errors.push(e);
  }
  if (connector || vaultRef) {
    if (!PATTERNS.connector.test(connector)) errors.push("Connector ID: letters, digits, _ . - only");
    if (!PATTERNS.vaultRef.test(vaultRef)) errors.push("Credential: a sandbox vault reference (sandbox/<tenant>/<brand>/<connector>/<name> under the vault scheme), never a secret");
  }
  const ready = !offline && errors.length === 0;

  async function submit() {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const body: OnboardingCreate = {
        brand_id: brandId,
        mode,
        proposed_brand_name: mode === "new_brand_proposal" ? name.trim() : null,
        niche: niche.trim(),
        description: description.trim(),
        objectives: objectives.map((o) => ({
          metric: o.metric.trim(),
          target: Number(o.target),
          unit: o.unit.trim(),
          horizon_days: Number(o.horizon),
          baseline: numOrNull(o.baseline),
        })),
        jurisdiction: jurisdiction || null,
        commercial_destination: destination.trim() || null,
        credential_refs: connector ? [{ connector_id: connector, credential_ref: vaultRef }] : [],
      };
      const out = await sandboxApi.createOnboardingRun(body, newKey());
      setResult(out);
      onDone();
    } catch (err) {
      setError(errText(err));
    } finally {
      setBusy(false);
    }
  }

  const dis = busy || offline;
  const setObj = (i: number, k: keyof ObjectiveRow, v: string) => setObjectives((cur) => cur.map((o, j) => (j === i ? { ...o, [k]: v } : o)));
  return (
    <section className="card" data-testid="w01-form">
      <div className="card-head">
        <div>
          <h2>Request onboarding</h2>
          <p>Runs W01 once in the sandbox. Credentials are vault references only (a secret-looking value is refused). Preferences and policy rules can be sent through the API; W26 applies policy changes.</p>
        </div>
        <KindBadge kind="EXECUTABLE" label="Executable: submit a run" />
      </div>
      <div className="card-body stack">
        {offline && <Notice tone="warn">Offline Demo Mode: submitting is disabled (no backend).</Notice>}
        <div className="form-grid">
          <div className="field">
            <label htmlFor={`${id}-mode`}>Mode</label>
            <select id={`${id}-mode`} className="select" value={mode} disabled={dis} onChange={(e) => setMode(e.target.value as OnboardingCreate["mode"])} data-testid="w01-mode">
              <option value="existing_brand">Existing brand in my scope</option>
              <option value="new_brand_proposal">New brand proposal (L4 human; nothing is created)</option>
            </select>
          </div>
          {mode === "new_brand_proposal" && (
            <div className="field">
              <label htmlFor={`${id}-name`}>Proposed brand name</label>
              <input id={`${id}-name`} className="input" maxLength={120} value={name} disabled={dis} onChange={(e) => setName(e.target.value)} />
            </div>
          )}
          <div className="field">
            <label htmlFor={`${id}-niche`}>Niche</label>
            <input id={`${id}-niche`} className="input" maxLength={160} value={niche} disabled={dis} onChange={(e) => setNiche(e.target.value)} data-testid="w01-niche" />
          </div>
          <div className="field span-2">
            <label htmlFor={`${id}-desc`}>Description</label>
            <textarea id={`${id}-desc`} className="textarea" maxLength={1000} value={description} disabled={dis} onChange={(e) => setDescription(e.target.value)} data-testid="w01-description" />
          </div>
          {objectives.map((o, i) => (
            <fieldset key={i} className="field span-2" disabled={dis} data-testid="w01-objective">
              <legend>Objective {i + 1} (leave the baseline empty if it is not known)</legend>
              <div className="form-grid">
                <input aria-label={`Objective ${i + 1} metric`} className="input" placeholder="Metric" maxLength={120} value={o.metric} onChange={(e) => setObj(i, "metric", e.target.value)} data-testid={`w01-obj-${i + 1}-metric`} />
                <input aria-label={`Objective ${i + 1} target`} className="input" placeholder="Target" inputMode="decimal" value={o.target} onChange={(e) => setObj(i, "target", e.target.value)} data-testid={`w01-obj-${i + 1}-target`} />
                <input aria-label={`Objective ${i + 1} unit`} className="input" placeholder="Unit" maxLength={32} value={o.unit} onChange={(e) => setObj(i, "unit", e.target.value)} data-testid={`w01-obj-${i + 1}-unit`} />
                <input aria-label={`Objective ${i + 1} horizon in days`} className="input" placeholder="Horizon (days, 7–365)" inputMode="numeric" value={o.horizon} onChange={(e) => setObj(i, "horizon", e.target.value)} data-testid={`w01-obj-${i + 1}-horizon`} />
                <input aria-label={`Objective ${i + 1} baseline`} className="input" placeholder="Baseline (optional)" inputMode="decimal" value={o.baseline} onChange={(e) => setObj(i, "baseline", e.target.value)} />
                {objectives.length > 1 && (
                  <button type="button" className="btn btn-sm" onClick={() => setObjectives((cur) => cur.filter((_, j) => j !== i))}>
                    Remove objective {i + 1}
                  </button>
                )}
              </div>
            </fieldset>
          ))}
          <div className="btn-row span-2">
            <button type="button" className="btn btn-sm" disabled={dis || objectives.length >= 6} onClick={() => setObjectives((cur) => [...cur, { ...EMPTY_OBJECTIVE }])}>
              Add objective
            </button>
          </div>
          <div className="field">
            <label htmlFor={`${id}-jur`}>Jurisdiction (optional)</label>
            <input id={`${id}-jur`} className="input" maxLength={6} value={jurisdiction} disabled={dis} onChange={(e) => setJurisdiction(e.target.value.toUpperCase())} />
          </div>
          <div className="field">
            <label htmlFor={`${id}-dest`}>Commercial destination (optional; never assumed)</label>
            <input id={`${id}-dest`} className="input" maxLength={200} value={destination} disabled={dis} onChange={(e) => setDestination(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor={`${id}-conn`}>Connector ID (optional)</label>
            <input id={`${id}-conn`} className="input" maxLength={120} value={connector} disabled={dis} onChange={(e) => setConnector(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor={`${id}-vault`}>Credential vault reference (never a secret)</label>
            <input id={`${id}-vault`} className="input" autoComplete="off" value={vaultRef} disabled={dis} onChange={(e) => setVaultRef(e.target.value)} />
          </div>
        </div>
        {!offline && <FormErrors errors={errors} testId="w01-form-errors" />}
        <div className="btn-row">
          <button type="button" className="btn btn-primary" onClick={submit} disabled={busy || !ready} data-testid="w01-submit">
            <Icon name="brand" size={14} /> {busy ? "Running onboarding…" : "Run onboarding (W01)"}
          </button>
        </div>
        {error && <Notice tone="bad">{error}</Notice>}
        {result && (
          <SubmissionOutcome run={result} actorId={actorId} testId="w01-result" what="whether these onboarding manifests are accepted">
            <p className="muted">Readiness: {result.readiness ? humanize(result.readiness) : "not reached"} · isolation {result.isolation_verdict ?? "not run"}.</p>
          </SubmissionOutcome>
        )}
      </div>
    </section>
  );
}

export function OnboardingView({ mode }: { mode: ApiMode }) {
  const offline = mode === "offline-demo";
  const actorId = useActor(mode);
  const brands = useConsoleResource<BrandList>(mode, sandboxApi.brands, MOCK_WORKFLOW_BRANDS);
  const gates = useConsoleResource<OnboardingGatesOut>(mode, sandboxApi.onboardingGates, MOCK_ONBOARDING_GATES);
  const [chosen, setChosen] = useState("");
  const brand = pickBrand(brands.state.data?.items, chosen);
  const load = useCallback(() => (brand ? sandboxApi.onboardingRuns(brand) : Promise.resolve<OnboardingList>({ items: [], next_cursor: null, synthetic: true })), [brand]);
  const runs = useConsoleResource<OnboardingList>(mode, load, MOCK_ONBOARDING_RUNS);
  const retryAll = useRetryAll(brands.retry, gates.retry, runs.retry);
  const failed = [brands, gates, runs].find((x) => x.state.status === "error");
  if (failed?.state.error) {
    return (
      <>
        <Header />
        <ConnectionError error={failed.state.error} onRetry={retryAll} />
      </>
    );
  }
  if (!brands.state.data || !gates.state.data || !runs.state.data) {
    return (
      <>
        <Header />
        <LoadingState label="Loading onboarding runs…" rows={3} />
      </>
    );
  }
  const g = gates.state.data;
  const items = runs.state.data.items;
  return (
    <>
      <Header onRefresh={offline ? undefined : runs.refresh} />
      <div className="stack">
        {offline && <OfflineSampleNotice what="onboarding runs" />}
        <BrandSelect id="w01-brand" brands={brands.state.data.items} value={brand} onChange={setChosen} />
        <section className="card" data-testid="w01-gates">
          <div className="card-head">
            <div>
              <h2>
                Steps and gates <SyntheticLabel />
              </h2>
              <p>{g.note}</p>
            </div>
          </div>
          <div className="card-body stack">
            <ol className="stack" style={{ margin: 0, paddingLeft: "1.1rem" }}>
              {g.steps.map((s) => (
                <li key={s.index} data-testid="w01-gate-step">
                  <strong>
                    {s.role_id} / {s.capability_id}
                  </strong>{" "}
                  {s.output}. <span className="muted">Gate: {s.gate}</span>
                </li>
              ))}
            </ol>
            <p className="muted">Exceptions: {g.exceptions}</p>
            <div className="chip-row">
              {g.mandatory_rules.map((m) => (
                <span key={m.rule} className="pill" title={m.detail}>
                  {humanize(m.rule)}
                </span>
              ))}
            </div>
            <p className="muted">Planning operations only: {g.planning_operations.join(", ")} (never publish or account administration).</p>
          </div>
        </section>
        <OnboardingForm brandId={brand} offline={offline} actorId={actorId} onDone={runs.refresh} />
        {items.length === 0 ? (
          <EmptyState icon="brand" title="No onboarding runs yet" testId="w01-empty">
            Request one above. A failed isolation test or a raw secret stops the run before any approval is created.
          </EmptyState>
        ) : (
          items.map((r) => <RunDetail key={r.execution_id} r={r} />)
        )}
      </div>
    </>
  );
}
