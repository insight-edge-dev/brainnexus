"use client";

/**
 * /runs: workflow execution tracking across workflows (Batch 7 lane G).
 *
 * - Central Brain executions (GET /sandbox/v1/brain/executions; detail GET …/{id}): plan, step outcomes, held reasons.
 * - W13 / W15 / W31–W34 evidence runs (GET|POST /sandbox/v1/<prefix>/runs, Batch 6 lane F): list per brand and start
 *   one run with caller-supplied JSON input (Idempotency-Key per click). Each run ends pending an independent named
 *   human in Approvals, or HELD; nothing is applied, billed, deployed or published. This page cannot approve.
 * Other workflow consoles keep their own pages (linked below). Offline Demo Mode shows synthetic samples only.
 */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import type { B6FRunList, B6FRunResult, BrainExecutionList, BrandList } from "../../contracts/generated";
import { EVIDENCE_WORKFLOWS, parseRunInput, runsApi, type EvidenceWorkflow } from "../../lib/runs-client";
import { contentHref } from "../../lib/content-client";
import { sandboxApi } from "../../lib/sandbox-client";
import { pickBrand, useConsoleResource } from "../../lib/use-workflow";
import { formatUtc, humanize, workTitle } from "../../lib/format";
import { MOCK_BRAIN_EXECUTIONS, MOCK_EVIDENCE_RUNS } from "../../mock/runs";
import { MOCK_WORKFLOW_BRANDS } from "../../mock/workflows";
import { portalKind, routeBlock } from "../../lib/portal";
import { OwnRecordsOnly } from "../ClientReadGate";
import { useShellStatus } from "../shell/ShellStatus";
import { BrandSelect, FormErrors, errText, lenErr, newKey, SubmissionOutcome, useActor } from "../forms/shared";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, Notice, PageHeader, StatusBadge } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { ItemList, OfflineSampleNotice, RunCard } from "../ui/workflow";
import { BrainExecutionBody, BrainExecutionLoader } from "./BrainExecutionDetail";

const OTHER_CONSOLES: { href: string; label: string }[] = [
  { href: "/studio", label: "Content Studio (content requests)" },
  { href: "/pipeline", label: "Content Pipeline" },
  { href: "/onboarding", label: "Brand Onboarding" },
  { href: "/research", label: "Research & Signals" },
  { href: "/recovery", label: "Failure recovery" },
  { href: "/continuity", label: "Business continuity" },
  { href: "/lifecycle", label: "Asset lifecycle" },
  { href: "/workflows", label: "Technical runs" },
];

function Header({ onRefresh }: { onRefresh?: () => void }) {
  return (
    <PageHeader
      eyebrow="Operations"
      title="Workflow Runs"
      subtitle="Every run of the Central Brain: its plan, the result of each step, and why a run is held. Decisions are made in Approvals."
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

/** What a run was asked for, in one line. */
function subject(e: BrainExecutionList["items"][number]): string {
  const said = [e.objective.topic, e.objective.objective].find((x): x is string => typeof x === "string" && !!x.trim());
  return workTitle(said).slice(0, 140);
}
/** The production of a piece has steps of its own, shown on the page of the piece. */
const isPiece = (e: BrainExecutionList["items"][number]): boolean => e.objective.kind === "production_run_b9c";
const nameOfWork = (e: BrainExecutionList["items"][number]): string =>
  typeof e.plan?.workflow_name === "string" ? e.plan.workflow_name : isPiece(e) ? `Production: ${humanize(String(e.objective.pipeline ?? "piece"))}` : "Not planned";

function BrainExecutions({ offline, data, brand }: { offline: boolean; data: BrainExecutionList; brand: string }) {
  const [open, setOpen] = useState<string | null>(null);
  const items = data.items.filter((e) => !brand || e.brand_id === brand);
  return (
    <section className="card" data-testid="runs-brain">
      <div className="card-head">
        <div>
          <h2>
            Runs of the Central Brain <SyntheticLabel />
          </h2>
          <p>The newest 50 you may see, of the chosen brand.</p>
        </div>
      </div>
      {items.length === 0 ? (
        <EmptyState icon="cpu" title="No run for this brand yet" testId="runs-brain-empty">
          Start one in <Link href="/studio">Content Studio</Link>.
        </EmptyState>
      ) : (
        <div className="card-body stack">
          <div className="table-wrap">
            <table className="data-table">
              <caption className="sr-only">Runs of the Central Brain</caption>
              <thead>
                <tr>
                  <th scope="col">Subject</th>
                  <th scope="col">Kind of work</th>
                  <th scope="col">Status</th>
                  <th scope="col">Updated</th>
                  <th scope="col">Detail</th>
                </tr>
              </thead>
              <tbody>
                {items.map((e) => (
                  <tr key={e.execution_id} data-testid="runs-brain-row" data-status={e.status}>
                    <th scope="row" title={e.execution_id}>
                      <span className="cell-title">{subject(e)}</span>
                    </th>
                    <td data-label="Kind of work"><span>{nameOfWork(e)}</span></td>
                    <td data-label="Status">
                      <StatusBadge value={e.status} label={humanize(e.status)} />
                    </td>
                    <td className="nowrap" data-label="Updated">{formatUtc(e.updated_at)}</td>
                    <td>
                      {isPiece(e) ? (
                        <Link className="btn btn-sm" href={contentHref(`pr-${e.execution_id}`, null)} data-testid="runs-brain-piece">
                          Open the piece
                        </Link>
                      ) : (
                        <button
                          type="button"
                          className="btn btn-sm"
                          aria-expanded={open === e.execution_id}
                          onClick={() => setOpen(open === e.execution_id ? null : e.execution_id)}
                          data-testid="runs-brain-toggle"
                        >
                          {open === e.execution_id ? "Hide plan" : "Show plan"}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {open &&
            (offline ? (
              <BrainExecutionBody e={items.find((x) => x.execution_id === open) ?? items[0]} />
            ) : (
              <BrainExecutionLoader key={open} executionId={open} />
            ))}
        </div>
      )}
    </section>
  );
}

function EvidenceRun({ r }: { r: B6FRunResult }) {
  const { steps: rawSteps, ...rest } = r;
  const steps = rawSteps ?? [];
  return (
    <RunCard
      run={{ ...rest, approval_id: r.approval_id ?? null }}
      title={<>{r.workflow ?? r.spec_workflow_id ?? "Evidence"} run · {r.evidence_status ? humanize(r.evidence_status) : humanize(r.status)}</>}
      approvalWhat="whether this evidence is accepted"
      testId="evidence-run"
      stepsFallback={<p className="muted">Step outcomes, findings and holds are listed above.</p>}
    >
      <div className="stack">
        {EVIDENCE_WORKFLOWS.find((w) => w.id === r.workflow)?.recorded && (
          <p className="small" data-testid="evidence-basis">{r.from_records ? "Based on what the system had recorded." : "Based on observations somebody typed."}</p>
        )}
        {r.engine_change ? <p className="small" data-testid="evidence-engine">{r.engine_change}</p> : null}
        <div className="chip-row">
          {(["acceptance_evidence", "applied", "published"] as const).map((k) => (
            <span key={k} className="pill" data-testid="evidence-effect" data-flag={k} data-value={r[k] === undefined ? "UNKNOWN" : String(r[k])}>
              {humanize(k)}: {r[k] === undefined ? "Unknown" : r[k] ? "Yes" : "No"}
            </span>
          ))}
        </div>
        {steps.length === 0 ? (
          <p className="muted">No step outcomes were recorded.</p>
        ) : (
          <ol className="steps" data-testid="evidence-steps">
            {steps.map((st) => (
              <li key={st.step} className="step" data-testid="evidence-step" data-status={st.status}>
                <span className={`step-icon ${st.status === "COMPLETED" ? "ok" : st.status === "FAILED" ? "bad" : "wait"}`}>
                  <Icon name={st.status === "COMPLETED" ? "check" : st.status === "FAILED" ? "x" : "clock"} size={14} />
                </span>
                <div>
                  <div className="step-name">
                    Step {st.step} · <code>{st.capability_id}</code>
                  </div>
                  {(st.checks ?? []).length > 0 && <div className="step-meta" data-testid="evidence-checks">Found in order: {(st.checks ?? []).join("; ")}</div>}
                  {(st.compared ?? []).length > 0 && (
                    <ul className="step-meta" style={{ margin: 0, paddingLeft: "1.1rem" }} data-testid="evidence-compared" aria-label="Engines that were compared">
                      {(st.compared ?? []).map((t) => <li key={t}>{t}</li>)}
                    </ul>
                  )}
                  {(st.findings ?? []).length > 0 && <div className="step-meta">Findings: {(st.findings ?? []).join("; ")}</div>}
                  {(st.holds ?? []).length > 0 && <div className="step-meta">Holds: {(st.holds ?? []).join("; ")}</div>}
                </div>
                <span className="step-meta">{humanize(st.status)}</span>
              </li>
            ))}
          </ol>
        )}
        <div>
          <h3>Held reasons</h3>
          <ItemList
            items={[...(r.holds ?? []).map((h) => `Hold: ${h}`), ...(r.gates_pending ?? []).map((g) => `Gate pending: ${g}`)]}
            none="No hold or pending gate was recorded."
            testId="evidence-held-reasons"
          />
        </div>
        {r.payload ? (
          <details>
            <summary>Backend summary</summary>
            <pre className="small" style={{ whiteSpace: "pre-wrap", overflowX: "auto" }}>
              {r.payload}
            </pre>
          </details>
        ) : null}
      </div>
    </RunCard>
  );
}

function StartRunForm({ wf, brandId, offline, actorId, onDone }: { wf: EvidenceWorkflow; brandId: string; offline: boolean; actorId: string | null; onDone: () => void }) {
  const id = useId();
  const [input, setInput] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<B6FRunResult | null>(null);
  const meta = EVIDENCE_WORKFLOWS.find((w) => w.id === wf);
  const parsed = parseRunInput(wf, input);
  const recorded = meta?.recorded === true && input.trim() === "";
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
      setResult(await runsApi.startEvidenceRun(wf, { ...parsed.value, ...(recorded ? { from_records: true } : {}), brand_id: brandId, note: note.trim() || null }, newKey()));
      onDone();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  const dis = busy || offline;
  return (
    <section className="card" data-testid="evidence-form" data-workflow={wf}>
      <div className="card-head">
        <div>
          <h2>Start this work</h2>
          <p>
            {meta?.reads ?? `${meta?.title}. The server checks what you enter.`} It needs the role Publisher or Editor.
          </p>
        </div>
      </div>
      <div className="card-body stack">
        {offline && <Notice tone="warn">Offline demonstration: no run can be started.</Notice>}
        <div className="form-grid">
          <div className="field span-2">
            <label htmlFor={`${id}-input`}>
              {meta?.recorded ? "For technicians: typed observations instead; then nothing recorded is used" : "Input"} (JSON object{meta?.required.length ? `; required: ${meta.required.join(", ")}` : "; optional"})
            </label>
            <textarea id={`${id}-input`} className="input" rows={4} value={input} disabled={dis} onChange={(e) => setInput(e.target.value)} data-testid="evidence-input" placeholder="{}" />
          </div>
          <div className="field span-2">
            <label htmlFor={`${id}-note`}>Note (optional; treated as data)</label>
            <input id={`${id}-note`} className="input" maxLength={500} value={note} disabled={dis} onChange={(e) => setNote(e.target.value)} data-testid="evidence-note" />
          </div>
        </div>
        {!offline && <FormErrors errors={errors} testId="evidence-form-errors" />}
        <div className="btn-row">
          <button type="button" className="btn btn-primary" onClick={submit} disabled={busy || !ready} data-testid="evidence-submit">
            <Icon name="activity" size={14} /> {busy ? "Starting run…" : "Start"}
          </button>
        </div>
        {error && <Notice tone="bad">{error}</Notice>}
        {result && <SubmissionOutcome run={{ ...result, approval_id: result.approval_id ?? null }} actorId={actorId} testId="evidence-result" what="whether this evidence is accepted" />}
      </div>
    </section>
  );
}

const loadExecutions = () => runsApi.brainExecutions();
const EMPTY: B6FRunList = { items: [], next_cursor: null, synthetic: true };

function EvidenceRuns({ mode, brand, actorId }: { mode: ApiMode; brand: string; actorId: string | null }) {
  const offline = mode === "offline-demo";
  const id = useId();
  const [wf, setWf] = useState<EvidenceWorkflow>("W34");
  const pages = EVIDENCE_WORKFLOWS.find((w) => w.id === wf)?.pages;
  const { portal } = useShellStatus();
  const kind = portalKind(portal.status === "ok" ? portal.data : null);
  const load = useCallback(() => (brand ? runsApi.evidenceRuns(wf, brand) : Promise.resolve(EMPTY)), [brand, wf]);
  const runs = useConsoleResource<B6FRunList>(mode, load, MOCK_EVIDENCE_RUNS);
  return (
    <div className="stack" data-testid="runs-evidence" data-workflow={wf}>
      <section className="card card-pad">
        <div className="field">
          <label htmlFor={`${id}-wf`}>Kind of work</label>
          <select id={`${id}-wf`} className="select" value={wf} onChange={(e) => setWf(e.target.value as EvidenceWorkflow)} data-testid="evidence-workflow-select">
            {EVIDENCE_WORKFLOWS.map((w) => (
              <option key={w.id} value={w.id}>
                {w.title}
              </option>
            ))}
          </select>
        </div>
      </section>
      {pages ? (
        <Notice tone="info">
          <span data-testid="evidence-pages">
            The Super Admin works on this on its own pages:{" "}
            {pages.map((p, i) => (
              <span key={p.href}>
                {i ? ", " : ""}
                {routeBlock(kind, p.href) ? p.label : <Link href={p.href}>{p.label}</Link>}
              </span>
            ))}
            . Here it is checked against the records.
          </span>
        </Notice>
      ) : null}
      <OwnRecordsOnly><StartRunForm key={wf} wf={wf} brandId={brand} offline={offline} actorId={actorId} onDone={runs.refresh} /></OwnRecordsOnly>
      <ResourceGate resources={[runs]} header={null} loadingLabel="Loading the runs…" rows={2}>
        {() => {
          const items = runs.state.data?.items ?? [];
          return items.length === 0 ? (
            <EmptyState icon="workflows" title="No run yet" testId="evidence-empty">
              A run without evidence is held; it is never reported as in order.
            </EmptyState>
          ) : (
            <>
              {items.map((r) => (
                <EvidenceRun key={r.execution_id} r={r} />
              ))}
            </>
          );
        }}
      </ResourceGate>
    </div>
  );
}

export function RunsView({ mode }: { mode: ApiMode }) {
  const { portal } = useShellStatus();
  const kind = portalKind(portal.status === "ok" ? portal.data : null);
  const closed = OTHER_CONSOLES.filter((c) => routeBlock(kind, c.href));
  const offline = mode === "offline-demo";
  const actorId = useActor(mode);
  const brands = useConsoleResource<BrandList>(mode, sandboxApi.brands, MOCK_WORKFLOW_BRANDS);
  const brain = useConsoleResource<BrainExecutionList>(mode, loadExecutions, MOCK_BRAIN_EXECUTIONS);
  const [chosen, setChosen] = useState("");
  const brand = pickBrand(brands.state.data?.items, chosen);
  return (
    <ResourceGate resources={[brands, brain]} header={<Header />} loadingLabel="Loading workflow runs…" rows={3}>
      {() => (
        <>
          <Header onRefresh={offline ? undefined : brain.refresh} />
          <div className="stack" data-testid="runs">
            {offline && <OfflineSampleNotice what="workflow runs" />}
            <BrandSelect id="runs-brand" brands={brands.state.data?.items ?? []} value={brand} onChange={setChosen} />
            <BrainExecutions offline={offline} data={brain.state.data as BrainExecutionList} brand={brand} />
            <EvidenceRuns mode={mode} brand={brand} actorId={actorId} />
            <section className="card card-pad" data-testid="runs-other-consoles">
              <h2>Other workflow consoles</h2>
              <ul style={{ margin: 0, paddingLeft: "1.1rem" }}>
                {OTHER_CONSOLES.filter((c) => !routeBlock(kind, c.href)).map((c) => (
                  <li key={c.href}>
                    <Link href={c.href}>{c.label}</Link>
                  </li>
                ))}
              </ul>
              {closed.length ? (
                <p className="small muted" data-testid="runs-kept-by-platform">
                  Kept by the platform team: {closed.map((c) => c.label).join(", ")}.
                </p>
              ) : null}
            </section>
          </div>
        </>
      )}
    </ResourceGate>
  );
}
