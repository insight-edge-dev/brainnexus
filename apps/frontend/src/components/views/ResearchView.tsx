"use client";

/**
 * /research: W02 historical source backfill and W03 signal monitoring (GET /sandbox/v1/research/runs and
 * /connectors; POST /backfills and /signals through the forms). It renders what the backend returned: step outcomes,
 * HELD reasons (SOURCE_NOT_AUTHORIZED routed to W04, CONFLICTING_EVIDENCE, PENDING_EVIDENCE, NO_CANDIDATE_SIGNAL),
 * coverage where an unfetched period is Missing (never 0), and the connector registry where only the manual export
 * and synthetic fixture are admitted. Real connectors are disabled with entitlement UNKNOWN_PENDING_OWNER and there is
 * no control to enable them; nothing here approves, fetches, dispatches or publishes.
 */
import { useCallback, useState, type ReactNode } from "react";
import type { ApiMode } from "../../lib/mode";
import type { BrandList, ResearchConnectorList, ResearchRunList, ResearchRunResult } from "../../contracts/generated";
import { MOCK_WORKFLOW_BRANDS } from "../../mock/workflows";
import { MOCK_RESEARCH_CONNECTORS, MOCK_RESEARCH_RUNS } from "../../mock/research";
import { researchApi } from "../../lib/research-client";
import { sandboxApi } from "../../lib/sandbox-client";
import { useRetryAll } from "../../lib/use-sandbox";
import { pickBrand, useConsoleResource } from "../../lib/use-workflow";
import { humanize } from "../../lib/format";
import { ConnectionError } from "../ConnectionError";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, LoadingState, PageHeader } from "../ui/primitives";
import { ItemList, OfflineSampleNotice, RunCard } from "../ui/workflow";
import { BrandSelect, useActor } from "../forms/shared";
import { asArr, asRec } from "./AnalyticsReports";
import { BackfillForm, SignalsForm } from "./ResearchForms";

const EMPTY: ResearchRunList = { items: [], next_cursor: null, synthetic: true };

/** Backend failure codes and what each HOLD means (texts mirror research_pipeline.finalize_w02/w03). */
const HELD_MEANING: Record<string, string> = {
  SOURCE_NOT_AUTHORIZED: "No admissible source: every connector was stopped or refused. The gap is routed to W04 manual evidence.",
  CONFLICTING_EVIDENCE: "Sources disagree: the signal is held and clarification is requested. Nothing is stated as fact.",
  PENDING_EVIDENCE: "No signal could be verified yet: it stays pending evidence and is routed to W04 manual evidence.",
  NO_CANDIDATE_SIGNAL: "No admissible, unexpired candidate signal: nothing was queued.",
};

const RULES = [
  "Nothing is fetched from a network: records and signals are manual exports or explicitly synthetic fixtures supplied with the request.",
  "Only the manual export and synthetic fixture connectors are admitted; real connectors are disabled stubs (entitlement pending an owner) and cannot be enabled here.",
  "No scraping, rank checks or assumed paid connector. A source without an authorization basis becomes a gap routed to W04.",
  "A delayed, unavailable or failed fetch is reported as such: coverage is Missing, never 0, and today's counters never stand for history.",
  "Signal claims are untrusted until verified; conflicting evidence is held. Opportunities are never published or dispatched automatically.",
  "Every run ends pending an independent named human in Approvals (never the requester) or HELD with its reason.",
];

function Header({ onRefresh }: { onRefresh?: () => void }) {
  return (
    <PageHeader
      eyebrow="Operations · W02 · W03"
      title="Research"
      subtitle="Historical source backfill (W02) and signal monitoring (W03) as the sandbox backend reported them: source admission, coverage, verification and the queue waiting for a named human. Nothing is fetched, published or dispatched from here."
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

/** A count as returned; null/absent is Missing (never 0). */
function Count({ v, testId }: { v: unknown; testId?: string }) {
  if (typeof v !== "number") {
    return (
      <span className="pill warn" data-testid={testId ?? "research-missing"} data-state="MISSING">
        Missing
      </span>
    );
  }
  return <span data-testid={testId}>{v}</span>;
}

function txt(v: unknown, none = "—"): string {
  return v === null || v === undefined || v === "" ? none : String(v);
}

function Table({ caption, head, rows, testId, none }: { caption: string; head: string[]; rows: ReactNode[][]; testId: string; none: string }) {
  if (rows.length === 0) return <p className="muted" data-testid={testId}>{none}</p>;
  return (
    <div className="table-wrap">
      <table data-testid={testId}>
        <caption>{caption}</caption>
        <thead>
          <tr>
            {head.map((h) => (
              <th key={h} scope="col">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {r.map((c, j) => (
                <td key={j}>{c}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Syn({ v }: { v: unknown }) {
  return v === true ? <SyntheticLabel /> : null;
}

function HeldReason({ r }: { r: ResearchRunResult }) {
  if (r.status !== "HELD" || !r.failure_code) return null;
  return (
    <div className="notice warn" data-testid="research-held" data-code={r.failure_code} data-route-to={r.route_to ?? ""}>
      <Icon name="alert" size={16} />
      <div>
        <strong>{r.failure_code}</strong>: {HELD_MEANING[r.failure_code] ?? r.failure_message ?? "no reason recorded"}
        {r.route_to ? (
          <>
            {" "}
            <span data-testid="research-route">Routed to {r.route_to} (manual evidence).</span>
          </>
        ) : null}
      </div>
    </div>
  );
}

function Meta({ r }: { r: ResearchRunResult }) {
  return (
    <dl className="kv">
      <dt>Approval</dt>
      <dd data-testid="research-approval">{r.status === "HELD" ? "None (held before approval)" : r.approval_decision ?? (r.approval_id ? "PENDING" : "None")}</dd>
      <dt>Evidence</dt>
      <dd data-testid="research-evidence">
        {r.evidence_status ? humanize(r.evidence_status) : "not assessed"}
        {r.evidence_synthetic_only ? (
          <>
            {" "}
            (synthetic only; cannot be real evidence) <SyntheticLabel />
          </>
        ) : null}
      </dd>
      {r.spec_workflow_id === "W03" ? (
        <>
          <dt>Queued</dt>
          <dd>
            <Count v={r.queued} testId="research-queued" />
          </dd>
        </>
      ) : null}
      <dt>Routed to W04</dt>
      <dd data-testid="research-route-w04">{r.route_to_w04?.length ? r.route_to_w04.join(", ") : "none"}</dd>
      <dt>Outcome</dt>
      <dd>
        applied: {r.applied ? "yes" : "no"} · published: {r.published ? "yes" : "no"} · Day 1 held for missing backfill: {r.day1_hold ? "yes" : "no"}
      </dd>
    </dl>
  );
}

function BackfillReport({ report }: { report: Record<string, unknown> }) {
  return (
    <div className="stack">
      <h3>Source admission</h3>
      <Table
        testId="w02-sources-table"
        caption="Each source with its admission status and reason"
        none="No sources recorded."
        head={["Source", "Connector", "Status", "Code", "Reason"]}
        rows={asArr(report.sources).map((s) => [
          <code key="s">{txt(s.source_id)}</code>,
          txt(s.connector_id),
          <span key="st" data-testid="source-status" data-state={txt(s.status)}>
            {humanize(txt(s.status))} <Syn v={s.synthetic} />
          </span>,
          txt(s.code),
          `${txt(s.reason)}${s.route_to ? ` (routed to ${String(s.route_to)})` : ""}`,
        ])}
      />
      <h3>Coverage (an unfetched period is Missing, never 0)</h3>
      <Table
        testId="w02-coverage"
        caption="Coverage by source and window"
        none="No coverage recorded."
        head={["Source", "Window", "Fetch outcome", "Status", "Usable periods", "Months covered"]}
        rows={asArr(report.coverage).map((c) => [
          <code key="s">{txt(c.source_id)}</code>,
          txt(c.window_kind),
          humanize(txt(c.fetch_outcome)),
          <span key="st" data-testid="coverage-status" data-state={txt(c.status)}>
            {humanize(txt(c.status))}
            {c.route_to ? ` (routed to ${String(c.route_to)})` : ""}
          </span>,
          <Count key="p" v={c.periods_usable} testId={typeof c.periods_usable === "number" ? "coverage-periods" : undefined} />,
          <Count key="m" v={c.months_covered} testId={typeof c.months_covered === "number" ? "coverage-months" : undefined} />,
        ])}
      />
      <h3>Records</h3>
      <Table
        testId="w02-records-table"
        caption="Validated records as returned"
        none="No records."
        head={["Record", "Metric", "Value", "Status", "Evidence"]}
        rows={asArr(report.records).map((x) => [
          <code key="r">{txt(x.record_id)}</code>,
          txt(x.metric),
          typeof x.value === "number" ? (
            `${x.value} ${txt(x.unit, "")}`
          ) : (
            <span key="v" className="pill warn" data-testid="research-missing" data-state="MISSING">
              Missing
            </span>
          ),
          <span key="st">
            {humanize(txt(x.status))} <Syn v={x.synthetic} />
          </span>,
          `${txt(x.evidence_ref)}${(Array.isArray(x.reasons) && x.reasons.length) ? ` · ${(x.reasons as unknown[]).map(String).join("; ")}` : ""}`,
        ])}
      />
      <h3>Coverage gaps</h3>
      <ItemList none="No gaps recorded." testId="w02-gaps" items={Array.isArray(report.coverage_gaps) ? report.coverage_gaps.map(String) : []} />
    </div>
  );
}

function SignalsReport({ report }: { report: Record<string, unknown> }) {
  const held = Array.isArray(report.held_for_clarification) ? report.held_for_clarification.map(String) : [];
  return (
    <div className="stack">
      <h3>Candidates</h3>
      <Table
        testId="w03-candidates"
        caption="Candidate signals as returned"
        none="No candidate signals."
        head={["Signal", "Kind", "Topic", "Status", "Reasons"]}
        rows={asArr(report.candidates).map((c) => [
          <code key="s">{txt(c.signal_id)}</code>,
          humanize(txt(c.kind)),
          txt(c.topic),
          <span key="st" data-testid="candidate-status" data-state={txt(c.status)}>
            {humanize(txt(c.status))} <Syn v={c.synthetic} />
          </span>,
          Array.isArray(c.reasons) && c.reasons.length ? c.reasons.map(String).join("; ") : "—",
        ])}
      />
      <h3>Verification dossiers</h3>
      <Table
        testId="w03-dossiers"
        caption="Dossiers with claim status and evidence"
        none="No dossiers."
        head={["Signal", "Claim status", "Status", "Supporting", "Contradicting", "Next action"]}
        rows={asArr(report.dossiers).map((d) => [
          <code key="s">{txt(d.signal_id)}</code>,
          humanize(txt(d.claim_status)),
          <span key="st" data-testid="dossier-status" data-state={txt(d.status)}>
            {humanize(txt(d.status))} <Syn v={d.synthetic} />
          </span>,
          Array.isArray(d.supporting_sources) ? d.supporting_sources.join(", ") || "—" : "—",
          Array.isArray(d.contradicting) ? d.contradicting.join(", ") || "—" : "—",
          txt(d.next_action),
        ])}
      />
      {held.length ? <p data-testid="w03-held-clarification">Held for clarification: {held.join(", ")}</p> : null}
      <h3>Queue (waits for a named human; never dispatched automatically)</h3>
      <Table
        testId="w03-queue"
        caption="Queued opportunities"
        none="Nothing queued."
        head={["Queue item", "Opportunity", "Priority", "SLA (hours)", "Dispatch"]}
        rows={asArr(report.queue).map((q) => [
          <code key="q">{txt(q.queue_id)}</code>,
          txt(q.opportunity_id),
          humanize(txt(q.priority)),
          txt(q.sla_hours),
          <span key="d" data-testid="queue-dispatch">
            {humanize(txt(q.dispatch))}
          </span>,
        ])}
      />
    </div>
  );
}

function ResearchRun({ r }: { r: ResearchRunResult }) {
  const wf = r.spec_workflow_id ?? r.workflow;
  const report = r.report ? asRec(r.report) : null;
  return (
    <RunCard
      run={{ ...r, approval_id: r.approval_id ?? null }}
      testId={wf === "W02" ? "w02-run" : "w03-run"}
      title={
        <>
          {wf === "W02" ? "Historical backfill (W02)" : "Signal queue (W03)"} <SyntheticLabel />
        </>
      }
      approvalWhat={wf === "W02" ? "whether this evidence becomes searchable for the brand (nothing is fetched)" : "whether this queue is accepted for planning (nothing is dispatched)"}
      stepsFallback={<p className="muted">The research summary carries the report below, not a per-step trace.</p>}
    >
      <HeldReason r={r} />
      <Meta r={r} />
      {report ? wf === "W02" ? <BackfillReport report={report} /> : <SignalsReport report={report} /> : <p className="muted">No report was recorded: the run stopped before it.</p>}
    </RunCard>
  );
}

function Connectors({ d }: { d: ResearchConnectorList }) {
  return (
    <section className="card" data-testid="research-connectors" data-real-enabled={String(Boolean(d.real_adapters_enabled))}>
      <div className="card-head">
        <div>
          <h2>
            Source connector registry <SyntheticLabel />
          </h2>
          <p>Real adapters enabled: {d.real_adapters_enabled ? "yes" : "no"}. Only credential reference names are listed, never a value. This registry is read-only.</p>
        </div>
      </div>
      <div className="card-body">
        <div className="table-wrap">
          <table>
            <caption>Connectors and whether each is admitted now</caption>
            <thead>
              <tr>
                {["Connector", "Kind", "Category", "Entitlement", "Paid", "Admitted now", "Credential reference names"].map((h) => (
                  <th key={h} scope="col">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {d.items.map((c) => (
                <tr key={c.connector_id} data-testid="research-connector" data-kind={c.kind} data-admitted={String(c.admitted_now)} data-entitlement={c.entitlement}>
                  <th scope="row">
                    <code>{c.connector_id}</code>
                  </th>
                  <td>{c.kind === "real" ? "Real (disabled stub)" : c.kind === "mock" ? "Synthetic fixture" : humanize(c.kind)}</td>
                  <td>{c.provider_category}</td>
                  <td data-testid="connector-entitlement">{c.entitlement === "UNKNOWN_PENDING_OWNER" ? "Unknown (pending owner)" : humanize(c.entitlement)}</td>
                  <td>{c.paid === true ? "Paid" : c.paid === false ? "No" : "Unknown"}</td>
                  <td data-testid="connector-admitted">{c.admitted_now ? "Admitted" : "Disabled"}</td>
                  <td>{c.env_var_names?.length ? c.env_var_names.join(", ") : "none"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}

export function ResearchView({ mode }: { mode: ApiMode }) {
  const offline = mode === "offline-demo";
  const actorId = useActor(mode);
  const brands = useConsoleResource<BrandList>(mode, sandboxApi.brands, MOCK_WORKFLOW_BRANDS);
  const [chosen, setChosen] = useState("");
  const brand = pickBrand(brands.state.data?.items, chosen);
  const loadRuns = useCallback(() => (brand ? researchApi.runs(brand) : Promise.resolve(EMPTY)), [brand]);
  const runs = useConsoleResource<ResearchRunList>(mode, loadRuns, MOCK_RESEARCH_RUNS);
  const connectors = useConsoleResource<ResearchConnectorList>(mode, researchApi.connectors, MOCK_RESEARCH_CONNECTORS);
  const retryAll = useRetryAll(brands.retry, runs.retry, connectors.retry);
  const failed = [brands, runs, connectors].find((x) => x.state.status === "error");
  if (failed?.state.error) {
    return (
      <>
        <Header />
        <ConnectionError error={failed.state.error} onRetry={retryAll} />
      </>
    );
  }
  if (!brands.state.data || !runs.state.data || !connectors.state.data) {
    return (
      <>
        <Header />
        <LoadingState label="Loading research runs…" rows={3} />
      </>
    );
  }
  const items = runs.state.data.items;
  const w02 = items.filter((r) => (r.spec_workflow_id ?? r.workflow) === "W02");
  const w03 = items.filter((r) => (r.spec_workflow_id ?? r.workflow) === "W03");
  const refresh = () => runs.refresh();
  return (
    <>
      <Header onRefresh={offline ? undefined : refresh} />
      <div className="stack">
        {offline && <OfflineSampleNotice what="research runs and connector rows" />}
        <BrandSelect id="research-brand" brands={brands.state.data.items} value={brand} onChange={setChosen} />
        <section className="card" data-testid="research-rules">
          <div className="card-head">
            <div>
              <h2>
                How this page reports <SyntheticLabel />
              </h2>
              <p>Sandbox runs only: synthetic data can never satisfy a gate.</p>
            </div>
          </div>
          <div className="card-body">
            <ItemList none="" items={RULES} />
          </div>
        </section>
        <Connectors d={connectors.state.data} />
        <section className="stack" data-testid="research-w02" aria-label="Historical backfill (W02)">
          <h2>Historical backfill (W02)</h2>
          <BackfillForm brandId={brand} offline={offline} actorId={actorId} onDone={refresh} />
          {w02.length === 0 ? (
            <EmptyState icon="database" title="No backfill runs yet" testId="w02-empty">
              A W02 run admits manual or synthetic sources and validates their historical records.
            </EmptyState>
          ) : (
            w02.map((r) => <ResearchRun key={r.execution_id} r={r} />)
          )}
        </section>
        <section className="stack" data-testid="research-w03" aria-label="Signal monitoring (W03)">
          <h2>Signal monitoring (W03)</h2>
          <SignalsForm brandId={brand} offline={offline} actorId={actorId} onDone={refresh} />
          {w03.length === 0 ? (
            <EmptyState icon="search" title="No signal runs yet" testId="w03-empty">
              A W03 run verifies candidate signals and queues opportunities for a named human.
            </EmptyState>
          ) : (
            w03.map((r) => <ResearchRun key={r.execution_id} r={r} />)
          )}
        </section>
      </div>
    </>
  );
}
