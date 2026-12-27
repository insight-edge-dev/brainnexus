"use client";

/**
 * /analytics: W16 performance metrics, W17 first-party attribution and W18 optimization proposals.
 * Read-only console over GET /sandbox/v1/analytics/runs and /proposals. It renders what the backend
 * returned (missing stays "Missing", conflicts stay annotated, synthetic stays labelled) and computes no
 * performance number. There is no approve, apply, publish or activate control: a named human other than the
 * requester decides each report and proposal in Approvals, and an approved proposal is recorded, never applied.
 */
import { useSearchParams } from "next/navigation";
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
import { ChannelFigures } from "../m45/ChannelFigures";
import { LookBacks } from "../m45/LookBacks";
import { PeriodResults } from "../m45/PeriodResults";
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
  "These reports use exports, figures entered by hand and test data; nothing is fetched from a platform.",
  "A missing value is shown as Missing with its reason: never as 0 and never interpolated.",
  "Conflicting sources are annotated with every reported value: never averaged or picked.",
  "Reported per platform and channel: no totals, no cross-platform rank, no summed reach or followers.",
  "Figures of Telegram are only reported and never learned from; the website is not connected (entries by hand or test data only).",
  "Attribution is correlation, not causation; every claim carries a confidence and its evidence ids. Comparisons are like-for-like periods only.",
  "Proposals use only reports that a person approved. An idea stays UNTESTED, and an approved proposal is recorded, not carried out.",
];

function Header({ onRefresh }: { onRefresh?: () => void }) {
  return (
    <PageHeader
      eyebrow="Insights"
      title="Analytics"
      subtitle="How published pieces performed, which visits and enquiries they brought, and what to improve next. A report counts only after a second person has approved it in Approvals. Figures nobody reported stay marked as missing."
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
        {r.insufficient_evidence ? "Insufficient evidence (nothing estimated)" : r.evidence_synthetic_only ? "Test data only (cannot be used as real evidence)" : r.verdict ? "Includes recorded or manual evidence" : "not assessed"}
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
          Metric report <SyntheticLabel />
        </>
      }
      approvalWhat="whether this performance report may be used for improvement proposals (approval changes nothing else)"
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
          Attribution report <SyntheticLabel />
        </>
      }
      approvalWhat="whether this attribution report may be used for improvement proposals (approval changes nothing else)"
      stepsFallback={NO_STEPS}
    >
      <RunMeta r={r} />
      <p className="small" data-testid="w17-basis">{r.from_records ? "Based on the stored visits and results." : "Based on events somebody typed."}</p>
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

/** The forms stand behind the results. A link that asks for one result of a form opens them. */
function ByHand({ summary, children }: { summary: string; children: ReactNode }) {
  const asked = useSearchParams().get("variant") !== null;
  return (
    <OwnRecordsOnly>
      <details className="fold" open={asked || undefined} data-testid="by-hand">
        <summary>{summary}</summary>
        <div className="mt-1">{children}</div>
      </details>
    </OwnRecordsOnly>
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

/** `part`: inside a page that has its own title and its own figures of the period. */
export function AnalyticsView({ mode, part = false }: { mode: ApiMode; part?: boolean }) {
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
        {part ? null : <Header />}
        {part ? null : <PeriodResults mode={mode} />}
        <ConnectionError error={failed.state.error} onRetry={retryAll} />
      </>
    );
  }
  if (!brands.state.data || !runs.state.data || !proposals.state.data) {
    return (
      <>
        {part ? null : <Header />}
        {part ? null : <PeriodResults mode={mode} />}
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
      {part ? null : <Header onRefresh={offline ? undefined : refresh} />}
      {part ? null : <PeriodResults mode={mode} />}
      <div className="stack mt-2">
        {offline && <OfflineSampleNotice what="analytics runs" />}
        <BrandSelect id="analytics-brand" brands={brands.state.data.items} value={brand} onChange={setChosen} />
        {!offline && brand && !part ? <OwnRecordsOnly><ChannelFigures key={brand} mode={mode} brandId={brand} /></OwnRecordsOnly> : null}
        {!offline && brand && !part ? <JourneyResults key={brand} brandId={brand} /> : null}
        {!offline && brand && !part ? <OwnRecordsOnly><LookBacks key={brand} brandId={brand} /></OwnRecordsOnly> : null}
        <Group testId="analytics-w16" title="Performance metrics" note="Per platform and channel, with the source of every figure. What is missing or does not agree is named.">
          <ByHand summary="Enter figures by hand">
            <MetricsForm brandId={brand} offline={offline} actorId={actorId} onDone={refresh} />
          </ByHand>
          {w16.length === 0 ? (
            <EmptyState icon="analytics" title="No metric reports yet" testId="w16-empty">
              Enter the figures of one period, from an export or by hand.
            </EmptyState>
          ) : (
            w16.map((r) => <MetricRun key={r.execution_id} r={r} />)
          )}
        </Group>
        <Group testId="analytics-w17" title="First-party attribution" note="From the visit to the enquiry, how sure a connection is and what it rests on. Only equal periods are compared.">
          <ByHand summary="Enter visits and enquiries by hand">
            <AttributionForm brandId={brand} offline={offline} actorId={actorId} onDone={refresh} />
          </ByHand>
          {w17.length === 0 ? (
            <EmptyState icon="analytics" title="No attribution reports yet" testId="w17-empty">
              Enter visits and enquiries by hand; the website is not connected.
            </EmptyState>
          ) : (
            w17.map((r) => <AttributionRun key={r.execution_id} r={r} />)
          )}
        </Group>
        <Group testId="analytics-w18" title="Optimization proposals" note="An idea is not tested yet. Every proposal waits for a person in Approvals; nothing changes by itself.">
          <ByHand summary="Ask for a proposal">
            <AnalyticsOptimizationForm brandId={brand} offline={offline} actorId={actorId} onDone={refresh} />
          </ByHand>
          {w18.length === 0 ? (
            <EmptyState icon="analytics" title="No optimization proposals yet" testId="w18-empty">
              Choose the reports a person approved.
            </EmptyState>
          ) : (
            w18.map((r) => <ProposalRun key={r.execution_id} r={r} />)
          )}
        </Group>
        <details className="card fold" data-testid="analytics-rules">
          <summary>How these reports are made</summary>
          <div className="card-body">
            <ItemList none="" items={RULES} />
          </div>
        </details>
      </div>
    </>
  );
}
