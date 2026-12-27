"use client";

/**
 * /continuity (W27 business continuity) and /lifecycle (W28 asset & provider lifecycle): NEXUS Guardian consoles.
 *
 * Lists the brand's Guardian runs exactly as the backend returned them (status, Guardian status, P0 findings, the
 * backend-written summary and each report section) and can start one check: of what the system itself has recorded for the
 * brand (Mission 45), or, for technicians and tests, of observations somebody types.
 * A check never retries, restores, recharges, switches, probes, renews, grants or publishes: it ends pending an
 * independent human in Approvals, or HELD. This page has no approve, acknowledge, reset or restore control.
 */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import type { BrandList } from "../../contracts/generated";
import { GUARDIAN_PREFIX, OBSERVATION_FIELDS, guardianApi, parseObservations, type GuardianRunList, type GuardianRunResult, type GuardianWorkflow } from "../../lib/guardian-client";
import { sandboxApi } from "../../lib/sandbox-client";
import { pickBrand, useConsoleResource } from "../../lib/use-workflow";
import { humanize } from "../../lib/format";
import { MOCK_CONTINUITY_RUNS, MOCK_LIFECYCLE_RUNS } from "../../mock/guardian";
import { MOCK_WORKFLOW_BRANDS } from "../../mock/workflows";
import { OwnRecordsOnly } from "../ClientReadGate";
import { BrandSelect, FormErrors, errText, lenErr, newKey, SubmissionOutcome, useActor } from "../forms/shared";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, Notice, PageHeader } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { ItemList, OfflineSampleNotice, RunCard } from "../ui/workflow";

const COPY: Record<GuardianWorkflow, { title: string; eyebrow: string; subtitle: string; nothing: string; what: string }> = {
  W27: {
    title: "Business Continuity",
    eyebrow: "System",
    subtitle:
      "Is the platform prepared for a failure? Errors of the AI services, how long the credit lasts, the watchdog and the backups. This page records checks; it repairs, restores and buys nothing.",
    nothing: "Nothing was retried, restored, recharged or switched",
    what: "whether this continuity evidence is accepted",
  },
  W28: {
    title: "Asset & Provider Lifecycle",
    eyebrow: "System",
    subtitle:
      "What runs out and when: certificates, domains, access keys, subscriptions and capacity. Only references are shown, never a key. This page renews nothing.",
    nothing: "Nothing was probed, renewed, granted or published",
    what: "whether this lifecycle evidence is accepted",
  },
};

const EMPTY: GuardianRunList = { items: [], next_cursor: null, synthetic: true };

function Header({ wf, onRefresh }: { wf: GuardianWorkflow; onRefresh?: () => void }) {
  const c = COPY[wf];
  return (
    <>
    <PageHeader
      eyebrow={c.eyebrow}
      title={c.title}
      subtitle={c.subtitle}
      actions={
        onRefresh ? (
          <button type="button" className="btn btn-sm" onClick={onRefresh}>
            <Icon name="refresh" size={14} /> Refresh
          </button>
        ) : undefined
      }
    />
    <Notice tone="info">What the system itself measures, what ends soon and what warns stands on <Link href={wf === "W27" ? "/platform/guardian" : "/platform/guardian/renewals"}>{wf === "W27" ? "Watch & Alerts" : "What ends when"}</Link>. Here somebody enters observations by hand and lets them be checked.</Notice>
    </>
  );
}

/** The flags the backend always returns false; shown so a reader can see nothing was done. Missing is Unknown. */
function NoEffects({ r }: { r: GuardianRunResult }) {
  const flags: [string, boolean | undefined][] = [
    ["probed", r.probed],
    ["restored", r.restored],
    ["recharged", r.recharged],
    ["applied", r.applied],
    ["published", r.published],
  ];
  return (
    <div className="chip-row" data-testid="guardian-effects">
      {flags.map(([k, v]) => (
        <span key={k} className="pill" data-testid="guardian-effect" data-flag={k} data-value={v === undefined ? "UNKNOWN" : String(v)}>
          {humanize(k)}: {v === undefined ? "Unknown" : v ? "Yes" : "No"}
        </span>
      ))}
    </div>
  );
}

function GuardianRun({ wf, r }: { wf: GuardianWorkflow; r: GuardianRunResult }) {
  const lines = (r.payload ?? "").split("\n").filter((l) => l.trim() !== "");
  const report = r.report ?? null;
  return (
    <RunCard run={{ ...r, approval_id: r.approval_id ?? null }} title={<>Guardian run · {r.guardian_status ? humanize(r.guardian_status) : "status not reached"}</>} approvalWhat={COPY[wf].what} testId="guardian-run" stepsFallback={<p className="muted">The Guardian run list carries no step trace; open the execution in Workflows for it.</p>}>
      <div className="stack" data-testid="guardian-detail" data-guardian-status={r.guardian_status ?? "UNKNOWN"}>
        <p className="small" data-testid="guardian-basis">{r.from_records ? "Based on what the system had recorded." : "Based on observations somebody typed."}</p>
        <NoEffects r={r} />
        {(r.p0 ?? []).length > 0 ? (
          <div className="notice bad" data-testid="guardian-p0">
            <Icon name="alert" size={16} />
            <div>
              <strong>P0 open ({(r.p0 ?? []).length}).</strong> A P0 finding holds the run; it is never shown as green.
              <ItemList items={r.p0 ?? []} none="" />
            </div>
          </div>
        ) : null}
        <div className="stack">
          <h3>System summary</h3>
          <ItemList items={lines} none="No summary was produced (the run stopped before final validation)." testId="guardian-summary" />
        </div>
        {report ? (
          <div className="stack" data-testid="guardian-report">
            <h3>
              Report sections <SyntheticLabel />
            </h3>
            {Object.entries(report).map(([k, v]) => (
              <details key={k} data-testid="guardian-section" data-section={k}>
                <summary>{humanize(k)}</summary>
                <pre className="small" style={{ whiteSpace: "pre-wrap", overflowX: "auto" }}>
                  {v === null || v === undefined ? "Not reached" : JSON.stringify(v, null, 2)}
                </pre>
              </details>
            ))}
          </div>
        ) : null}
      </div>
    </RunCard>
  );
}

function CheckForm({ wf, brandId, offline, actorId, onDone }: { wf: GuardianWorkflow; brandId: string; offline: boolean; actorId: string | null; onDone: () => void }) {
  const id = useId();
  const [note, setNote] = useState("");
  const [obs, setObs] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<GuardianRunResult | null>(null);
  const parsed = parseObservations(wf, obs);
  const typed = obs.trim() !== "";
  const errors: string[] = [];
  if (!brandId) errors.push("Choose a brand first");
  if (note) {
    const e = lenErr("Note", note, 3, 500);
    if (e) errors.push(e);
  }
  if (!parsed.ok) errors.push(...parsed.errors);
  const ready = !offline && errors.length === 0;
  async function submit() {
    if (!parsed.ok) return;
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const body = { brand_id: brandId, trigger: "authorized_request" as const, note: note.trim() || null, from_records: typed === false, ...parsed.value };
      setResult(await guardianApi.check(wf, body, newKey()));
      onDone();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  const dis = busy || offline;
  const keys = OBSERVATION_FIELDS[wf].map((f) => f.key);
  return (
    <section className="card" data-testid="guardian-form" data-workflow={wf}>
      <div className="card-head">
        <div>
          <h2>Run a {wf} check</h2>
          <p>
            Looks at what the system has recorded for this brand: {wf === "W27" ? "errors of the AI services, open incidents, the watchdog and the backups" : "what ends when, the approved links, the connected accounts, waiting work and automations that did not start"}. The result waits for a second person, or is stopped. {COPY[wf].nothing}.
          </p>
        </div>
      </div>
      <div className="card-body stack">
        {offline && <Notice tone="warn">This is not possible in the offline demonstration.</Notice>}
        <div className="form-grid">
          <div className="field span-2">
            <details>
              <summary>For technicians: check typed observations instead</summary>
              <label htmlFor={`${id}-obs`}>Observations (names: {keys.join(", ")}). Then nothing recorded is used.</label>
              <textarea id={`${id}-obs`} className="input" rows={4} value={obs} disabled={dis} onChange={(e) => setObs(e.target.value)} data-testid="guardian-observations" placeholder={`{"${keys[0]}": []}`} />
            </details>
          </div>
          <div className="field span-2">
            <label htmlFor={`${id}-note`}>Note (optional; treated as data)</label>
            <input id={`${id}-note`} className="input" maxLength={500} value={note} disabled={dis} onChange={(e) => setNote(e.target.value)} data-testid="guardian-note" />
          </div>
        </div>
        {!offline && <FormErrors errors={errors} testId="guardian-form-errors" />}
        <div className="btn-row">
          <button type="button" className="btn btn-primary" onClick={submit} disabled={busy || !ready} data-testid="guardian-submit">
            <Icon name="activity" size={14} /> {busy ? "Running check…" : `Run ${wf} check`}
          </button>
        </div>
        {error && <Notice tone="bad">{error}</Notice>}
        {result && <SubmissionOutcome run={result} actorId={actorId} testId="guardian-result" what={COPY[wf].what} />}
      </div>
    </section>
  );
}

export function GuardianView({ mode, workflow }: { mode: ApiMode; workflow: GuardianWorkflow }) {
  const offline = mode === "offline-demo";
  const actorId = useActor(mode);
  const brands = useConsoleResource<BrandList>(mode, sandboxApi.brands, MOCK_WORKFLOW_BRANDS);
  const [chosen, setChosen] = useState("");
  const brand = pickBrand(brands.state.data?.items, chosen);
  const load = useCallback(() => (brand ? guardianApi.runs(workflow, brand) : Promise.resolve(EMPTY)), [brand, workflow]);
  const runs = useConsoleResource<GuardianRunList>(mode, load, workflow === "W27" ? MOCK_CONTINUITY_RUNS : MOCK_LIFECYCLE_RUNS);
  return (
    <ResourceGate resources={[brands, runs]} header={<Header wf={workflow} />} loadingLabel={`Loading ${GUARDIAN_PREFIX[workflow]} runs…`} rows={3}>
      {() => {
        const items = runs.state.data?.items ?? [];
        return (
          <>
            <Header wf={workflow} onRefresh={offline ? undefined : runs.refresh} />
            <div className="stack" data-testid="guardian-console" data-workflow={workflow}>
              {offline && <OfflineSampleNotice what={`${workflow} Guardian runs`} />}
              <BrandSelect id={`${workflow}-brand`} brands={brands.state.data?.items ?? []} value={brand} onChange={setChosen} />
              <OwnRecordsOnly><CheckForm wf={workflow} brandId={brand} offline={offline} actorId={actorId} onDone={runs.refresh} /></OwnRecordsOnly>
              {items.length === 0 ? (
                <EmptyState icon="shield" title={`No ${workflow} runs yet`} testId="guardian-empty">
                  Run a check above. What was never recorded counts as not known, never as good.
                </EmptyState>
              ) : (
                items.map((r) => <GuardianRun key={r.execution_id} wf={workflow} r={r} />)
              )}
            </div>
          </>
        );
      }}
    </ResourceGate>
  );
}
