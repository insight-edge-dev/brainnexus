"use client";

/**
 * /analytics: W16 performance metrics, W17 first-party attribution and W18 optimization proposals.
 * Read-only console over GET /sandbox/v1/analytics/runs and /proposals. It renders what the backend
 * returned (missing stays "Missing", conflicts stay annotated, synthetic stays labelled) and computes no
 * performance number. There is no approve, apply, publish or activate control: a named human other than the
 * requester decides each report and proposal in Approvals, and an approved proposal is recorded, never applied.
 */
import { useCallback, useState, type ReactNode } from "react";
import type { ApiMode } from "../../lib/mode";
import type { AnalyticsRunList, AnalyticsRunResult, BrandList } from "../../contracts/generated";
import { MOCK_WORKFLOW_BRANDS } from "../../mock/workflows";
import { MOCK_ANALYTICS_PROPOSALS, MOCK_ANALYTICS_RUNS } from "../../mock/analytics";
import { analyticsApi } from "../../lib/analytics-client";
import { sandboxApi } from "../../lib/sandbox-client";
import { useRetryAll } from "../../lib/use-sandbox";
import { pickBrand, useConsoleResource } from "../../lib/use-workflow";
import { humanize } from "../../lib/format";
import { OwnRecordsOnly } from "../ClientReadGate";
import { JourneyResults } from "../m44/JourneyResults";
import { ConnectionError } from "../ConnectionError";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, LoadingState, PageHeader } from "../ui/primitives";
import { ItemList, OfflineSampleNotice, RunCard } from "../ui/workflow";
import { BrandSelect, useActor } from "../forms/shared";
import { AnalyticsOptimizationForm } from "./AnalyticsOptimizationForm";
import { AttributionForm, MetricsForm } from "./AnalyticsEvidenceForms";
import { ApprovalStatus, AttributionReport, MetricReport, OptimizationProposal, asRec, sourceList } from "./AnalyticsReports";

const EMPTY: AnalyticsRunList = { items: [], next_cursor: null, synthetic: true };

const RULES = [
  "Only recorded exports, manual evidence or explicitly synthetic observations are reported; nothing is fetched from a platform.",
  "A missing value is shown as Missing with its reason: never as 0 and never interpolated.",
  "Conflicting sources are annotated with every reported value: never averaged or picked.",
  "Reported per platform and channel: no totals, no cross-platform rank, no summed reach or followers.",
  "Telegram metrics are reporting-only and never AI-memory eligible; the website scope is PENDING (manual evidence or synthetic only).",
  "Attribution is correlation, not causation; every claim carries a confidence and its evidence ids. Comparisons are like-for-like periods only.",
  "W18 uses only W16/W17 reports a named human approved; hypotheses stay UNTESTED and an approved proposal is recorded, never applied.",
];

function Header({ onRefresh }: { onRefresh?: () => void }) {
  return (
    <PageHeader
      eyebrow="Insights · W16 · W17 · W18"
      title="Analytics"
      subtitle="Recorded performance metrics (W16), first-party attribution (W17) and controlled optimization proposals (W18), exactly as the sandbox backend reported them. Every report and proposal waits for a named human other than the requester in Approvals; this page cannot approve, apply or publish anything."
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

function RunMeta({ r }: { r: AnalyticsRunResult }) {
  return (
    <dl className="kv">
      <dt>Approval status</dt>
      <dd>
        <ApprovalStatus run={r} />
      </dd>
      <dt>Verdict</dt>
      <dd data-testid="run-verdict">{r.verdict ? humanize(r.verdict) : "not reached"}</dd>
      <dt>Evidence</dt>
      <dd data-testid="run-evidence">
        {r.insufficient_evidence ? "Insufficient evidence (nothing estimated)" : r.evidence_synthetic_only ? "Synthetic only (cannot be used as real evidence)" : r.verdict ? "Includes recorded or manual evidence" : "not assessed"}
        {r.evidence_synthetic_only ? (
          <>
            {" "}
            <SyntheticLabel />
          </>
        ) : null}
      </dd>
      <dt>Approval level</dt>
      <dd>{r.approval_level ? humanize(r.approval_level) : "—"}</dd>
      <dt>Applied</dt>
      <dd>
        applied: {r.applied ? "yes" : "no"} · published: {r.published ? "yes" : "no"}
      </dd>
    </dl>
  );
}

const NO_STEPS = <p className="muted">The analytics summary carries the report below, not a per-step trace.</p>;

function MetricRun({ r }: { r: AnalyticsRunResult }) {
  const report = r.report ? asRec(r.report) : null;
  return (
    <RunCard
      run={{ ...r, approval_id: r.approval_id ?? null }}
      testId="w16-run"
      title={
        <>
          Metric report (W16) <SyntheticLabel />
        </>
      }
      approvalWhat="whether this metric report is verified for W18 diagnostics (approval applies nothing)"
      stepsFallback={NO_STEPS}
    >
      <RunMeta r={r} />
      {report ? <MetricReport report={report} /> : <p className="muted">No report was recorded for this run.</p>}
    </RunCard>
  );
}

function AttributionRun({ r }: { r: AnalyticsRunResult }) {
  const report = r.report ? asRec(r.report) : null;
  return (
    <RunCard
      run={{ ...r, approval_id: r.approval_id ?? null }}
      testId="w17-run"
      title={
        <>
          Attribution report (W17) <SyntheticLabel />
        </>
      }
      approvalWhat="whether this attribution report is verified for W18 diagnostics (approval applies nothing)"
      stepsFallback={NO_STEPS}
    >
      <RunMeta r={r} />
      {report ? <AttributionReport report={report} /> : <p className="muted">No report was recorded for this run.</p>}
    </RunCard>
  );
}

function ProposalRun({ r }: { r: AnalyticsRunResult }) {
  const report = r.report ? asRec(r.report) : null;
  return (
    <RunCard
      run={{ ...r, approval_id: r.approval_id ?? null }}
      testId="w18-proposal"
      title={
        <>
          Optimization proposal {r.proposal_id ? <code>{r.proposal_id}</code> : "(not created)"} <SyntheticLabel />
        </>
      }
      approvalWhat="whether this proposal is recorded (it is never applied automatically)"
      stepsFallback={NO_STEPS}
    >
      <dl className="kv">
        <dt>Proposal status</dt>
        <dd>
          <ApprovalStatus run={r} />
        </dd>
        <dt>Data status</dt>
        <dd data-testid="w18-data-status">{r.data_status ? humanize(r.data_status) : "not diagnosed"}</dd>
        <dt>Source runs</dt>
        <dd>{sourceList(r.source_execution_ids)}</dd>
        <dt>Approval level</dt>
        <dd>{r.approval_level ? humanize(r.approval_level) : "—"}</dd>
        <dt>Applied</dt>
        <dd>
          applied: {r.applied ? "yes" : "no"} · published: {r.published ? "yes" : "no"}
        </dd>
      </dl>
      {report ? <OptimizationProposal report={report} /> : <p className="muted">No proposal was recorded: the run stopped before diagnosis.</p>}
    </RunCard>
  );
}

function Group({ title, note, children, testId }: { title: string; note: string; children: ReactNode; testId: string }) {
  return (
    <section className="stack" data-testid={testId} aria-label={title}>
      <h2>{title}</h2>
      <p className="muted">{note}</p>
      {children}
    </section>
  );
}

export function AnalyticsView({ mode }: { mode: ApiMode }) {
  const offline = mode === "offline-demo";
  const actorId = useActor(mode);
  const brands = useConsoleResource<BrandList>(mode, sandboxApi.brands, MOCK_WORKFLOW_BRANDS);
  const [chosen, setChosen] = useState("");
  const brand = pickBrand(brands.state.data?.items, chosen);
  const loadRuns = useCallback(() => (brand ? analyticsApi.runs(brand) : Promise.resolve(EMPTY)), [brand]);
  const loadProposals = useCallback(() => (brand ? analyticsApi.proposals(brand) : Promise.resolve(EMPTY)), [brand]);
  const runs = useConsoleResource<AnalyticsRunList>(mode, loadRuns, MOCK_ANALYTICS_RUNS);
  const proposals = useConsoleResource<AnalyticsRunList>(mode, loadProposals, MOCK_ANALYTICS_PROPOSALS);
  const retryAll = useRetryAll(brands.retry, runs.retry, proposals.retry);
  const failed = [brands, runs, proposals].find((x) => x.state.status === "error");
  if (failed?.state.error) {
    return (
      <>
        <Header />
        <ConnectionError error={failed.state.error} onRetry={retryAll} />
      </>
    );
  }
  if (!brands.state.data || !runs.state.data || !proposals.state.data) {
    return (
      <>
        <Header />
        <LoadingState label="Loading analytics runs…" rows={3} />
      </>
    );
  }
  const items = runs.state.data.items;
  const w16 = items.filter((r) => (r.spec_workflow_id ?? r.workflow) === "W16");
  const w17 = items.filter((r) => (r.spec_workflow_id ?? r.workflow) === "W17");
  const w18 = proposals.state.data.items;
  const refresh = () => {
    runs.refresh();
    proposals.refresh();
  };
  return (
    <>
      <Header onRefresh={offline ? undefined : refresh} />
      <div className="stack">
        {offline && <OfflineSampleNotice what="analytics runs" />}
        <BrandSelect id="analytics-brand" brands={brands.state.data.items} value={brand} onChange={setChosen} />
        {!offline && brand ? <OwnRecordsOnly><JourneyResults key={brand} brandId={brand} /></OwnRecordsOnly> : null}
        <section className="card" data-testid="analytics-rules">
          <div className="card-head">
            <div>
              <h2>
                How this page reports <SyntheticLabel />
              </h2>
              <p>Sandbox runs only: every value below is a sandbox record, and synthetic data can never satisfy a gate.</p>
            </div>
          </div>
          <div className="card-body">
            <ItemList none="" items={RULES} />
          </div>
        </section>
        <Group testId="analytics-w16" title="Performance metrics (W16)" note="Per platform and channel, with entitlement, evidence provenance, missing values and conflicts as recorded.">
          <OwnRecordsOnly>
            <MetricsForm brandId={brand} offline={offline} actorId={actorId} onDone={refresh} />
          </OwnRecordsOnly>
          {w16.length === 0 ? (
            <EmptyState icon="analytics" title="No metric reports yet" testId="w16-empty">
              A W16 run records exported, manual or synthetic observations for one reporting window.
            </EmptyState>
          ) : (
            w16.map((r) => <MetricRun key={r.execution_id} r={r} />)
          )}
        </Group>
        <Group testId="analytics-w17" title="First-party attribution (W17)" note="Funnels, attribution claims with confidence and evidence, and like-for-like period comparisons as returned.">
          <OwnRecordsOnly>
            <AttributionForm brandId={brand} offline={offline} actorId={actorId} onDone={refresh} />
          </OwnRecordsOnly>
          {w17.length === 0 ? (
            <EmptyState icon="analytics" title="No attribution reports yet" testId="w17-empty">
              A W17 run takes manually evidenced or synthetic first-party events (the website scope is PENDING).
            </EmptyState>
          ) : (
            w17.map((r) => <AttributionRun key={r.execution_id} r={r} />)
          )}
        </Group>
        <Group testId="analytics-w18" title="Optimization proposals (W18)" note="Hypotheses stay UNTESTED; each proposal waits for a named human in Approvals and is never applied automatically.">
          <OwnRecordsOnly>
            <AnalyticsOptimizationForm brandId={brand} offline={offline} actorId={actorId} onDone={refresh} />
          </OwnRecordsOnly>
          {w18.length === 0 ? (
            <EmptyState icon="analytics" title="No optimization proposals yet" testId="w18-empty">
              A W18 run names W16/W17 reports that a named human approved.
            </EmptyState>
          ) : (
            w18.map((r) => <ProposalRun key={r.execution_id} r={r} />)
          )}
        </Group>
      </div>
    </>
  );
}
