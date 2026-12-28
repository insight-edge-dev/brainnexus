"use client";

/**
 * /research: W02 historical source backfill and W03 signal monitoring (GET /sandbox/v1/research/runs and
 * /connectors; POST /backfills and /signals through the forms). It renders what the backend returned: step outcomes,
 * HELD reasons (SOURCE_NOT_AUTHORIZED routed to W04, CONFLICTING_EVIDENCE, PENDING_EVIDENCE, NO_CANDIDATE_SIGNAL),
 * coverage where an unfetched period is Missing (never 0), and the connector registry where only the manual export
 * and synthetic fixture are admitted. Real connectors are disabled with entitlement UNKNOWN_PENDING_OWNER and there is
 * no control to enable them; nothing here approves, fetches, dispatches or publishes.
 */
import Link from "next/link";
import { useCallback, useState, type ReactNode } from "react";
import type { ApiMode } from "../../lib/mode";
import type { BrandList, ResearchConnectorList, ResearchRunList, ResearchRunResult } from "../../contracts/generated";
import { MOCK_WORKFLOW_BRANDS } from "../../mock/workflows";
import { MOCK_RESEARCH_CONNECTORS, MOCK_RESEARCH_RUNS } from "../../mock/research";
import { W02_VARIANTS, W03_VARIANTS, researchApi } from "../../lib/research-client";
import { sandboxApi } from "../../lib/sandbox-client";
import { useRetryAll } from "../../lib/use-sandbox";
import { pickBrand, useConsoleResource } from "../../lib/use-workflow";
import { humanize } from "../../lib/format";
import { practiceText } from "../../lib/plain-text";
import { OwnRecordsOnly } from "../ClientReadGate";
import { ConnectionError } from "../ConnectionError";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, LoadingState, PageHeader } from "../ui/primitives";
import { ItemList, OfflineSampleNotice, RunCard } from "../ui/workflow";
import { BrandSelect, useActor } from "../forms/shared";
import { useLinkedVariant } from "../forms/VariantField";
import { SEEN_AS } from "../../lib/research-entry";
import { ResearchEntry } from "../m45/ResearchEntry";
import { ObservationResults } from "../m45/ObservationResults";
import { ResearchHistory } from "../m45/ResearchHistory";
import { SubjectsFound } from "../m45/SubjectsFound";
import { asArr, asRec } from "./AnalyticsReports";
import { BackfillForm, SignalsForm } from "./ResearchForms";

const EMPTY: ResearchRunList = { items: [], next_cursor: null, synthetic: true };

/** Backend failure codes and what each HOLD means (texts mirror research_pipeline.finalize_w02/w03). */
const HELD_MEANING: Record<string, string> = {
  SOURCE_NOT_AUTHORIZED: "No source could be used. A person has to enter it by hand.",
  CONFLICTING_EVIDENCE: "The places say different things, so it waits until somebody clears it up. Nothing is stated as fact.",
  PENDING_EVIDENCE: "Only one place says so. It waits until a person names a second, different place.",
  NO_CANDIDATE_SIGNAL: "The observation is too old or incomplete, so nothing was kept.",
  TRADE_CALL_REFUSED: "It reads like a call to buy or sell. That is never used, so nothing was kept. This check is strict on purpose and sometimes refuses an ordinary sentence: then say it without the words for buying, selling and prices. Write what people ask about instead.",
};

const DECIDED: Record<string, string> = { PENDING: "Waits for a second person", GO: "Approved", REJECTED: "Not approved", REVOKED: "Approval taken back" };
const BASIS: Record<string, string> = { RECORDED: "Recorded figures", SYNTHETIC_ONLY: "Practice data only, no evidence", NO_USABLE_RECORDS: "Nothing that could be used" };

const RULES = [
  "Figures come from your own exports, or are marked as practice. Nothing is fetched from the internet and no page is read automatically.",
  "A period without a figure is shown as Missing, never as 0. A counter read today never stands for an earlier time.",
  "What somebody noticed counts only after a second, different place confirms it. When places disagree, it waits.",
  "Everything counts only after a second person approved it, never the person who entered it. Nothing is published from here.",
];

function Header({ onRefresh }: { onRefresh?: () => void }) {
  return (
    <PageHeader
      eyebrow="Operations"
      title="Research"
      subtitle="Older material and new signals for a brand: which sources were accepted, what they cover, and what waits for a decision of a person. Nothing is fetched or published from here."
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

const RIGHT: Record<string, string> = { owner_export: "Your own export", platform_entitlement: "Allowed by the platform", synthetic_fixture: "Practice data", none: "No right was given" };
const CAME_AS: Record<string, string> = { manual_import: "Your own export", synthetic_fixture: "Practice data" };

const MAY: Record<string, string> = { OWNER_EXPORT: "Yes, it is yours", SYNTHETIC: "For practice only" };
const capital = (s: string): string => s.charAt(0).toUpperCase() + s.slice(1);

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
        <strong>Does not count.</strong> {HELD_MEANING[r.failure_code] ?? r.failure_message ?? "No reason was recorded."}
        {r.route_to ? (
          <>
            {" "}
            <span data-testid="research-route">The evidence has to be entered by hand.</span>
          </>
        ) : null}
      </div>
    </div>
  );
}

function Meta({ r }: { r: ResearchRunResult }) {
  return (
    <dl className="kv">
      <dt>Decision</dt>
      <dd data-testid="research-approval">{r.status === "HELD" ? "None, it does not count" : r.approval_decision ? DECIDED[r.approval_decision] ?? humanize(r.approval_decision) : r.approval_id ? "Waits for a second person" : "None"}</dd>
      <dt>Based on</dt>
      <dd data-testid="research-evidence">
        {r.evidence_synthetic_only ? "Practice data only, no evidence" : r.evidence_status ? BASIS[r.evidence_status] ?? humanize(r.evidence_status) : "Not looked at"}
      </dd>
      {r.spec_workflow_id === "W03" ? (
        <>
          <dt>Subjects found</dt>
          <dd>
            <Count v={r.queued} testId="research-queued" />
          </dd>
        </>
      ) : null}
      {r.route_to_w04?.length ? (
        <>
          <dt>To be entered by hand</dt>
          <dd data-testid="research-route-w04">{r.route_to_w04.join(", ")}</dd>
        </>
      ) : null}
    </dl>
  );
}

function BackfillReport({ report }: { report: Record<string, unknown> }) {
  return (
    <div className="stack">
      <h3>What is usual</h3>
      <Table
        testId="w02-baselines-table"
        caption="The middle value, lowest and highest of each figure"
        none="No figure could be used yet."
        head={["Figure", "Counted", "Middle", "Lowest", "Highest"]}
        rows={asArr(report.baselines).map((b) => [
          <span key="f">{`${humanize(txt(b.metric))}${b.region ? `, ${txt(b.region)}` : ""}${b.covers ? `, per ${txt(b.covers)}` : ""}, ${txt(b.source_id)}`} <Syn v={b.evidence_class === "synthetic"} /></span>,
          txt(b.periods),
          ...(typeof b.median === "number" ? [b.median, b.minimum, b.maximum].map((v) => txt(v)) : ["Too few figures yet", "", ""]),
        ])}
      />
      <details className="stack">
        <summary>How the figures were checked</summary>
        <h3>Sources</h3>
        <Table
          testId="w02-sources-table"
          caption="Each source, whether it was accepted, and why"
          none="No sources recorded."
          head={["Source", "Came as", "Right to use it", "Accepted", "Why"]}
          rows={asArr(report.sources).map((s) => [
            txt(s.source_id),
            CAME_AS[txt(s.connector_id)] ?? humanize(txt(s.connector_id)),
            s.authorization_ref ? `${RIGHT[txt(s.authorization)] ?? humanize(txt(s.authorization))}: ${txt(s.authorization_ref)}` : s.synthetic ? "Practice data" : "—",
            <span key="st" data-testid="source-status" data-state={txt(s.status)}>
              {humanize(txt(s.status))} <Syn v={s.synthetic} />
            </span>,
            <span key="why" data-testid="source-why">
              {practiceText(txt(s.reason))}
              {s.route_to ? " (has to be entered by hand)" : ""}
              {s.code === "AI_USE_NOT_RECORDED" ? (
                <>
                  . <a href="#research-entry-h">Enter it again</a> and answer &quot;May AI read it?&quot; there. What is read again and again is answered under{" "}
                  <Link href="/intelligence/sources#ai-use-h">Knowledge Sources</Link>.
                </>
              ) : null}
            </span>,
          ])}
        />
        <h3>Time covered</h3>
        <Table
          testId="w02-coverage"
          caption="Time covered by each source. A period without a figure is Missing, never 0"
          none="Nothing is covered yet."
          head={["Source", "About", "Covered", "Periods with a figure", "Months", "No figure for"]}
          rows={asArr(report.coverage).map((c) => [
            txt(c.source_id),
            c.window_kind === "content" ? "Our own content" : "What people look for",
            <span key="st" data-testid="coverage-status" data-state={txt(c.status)}>
              {humanize(txt(c.status))}
              {c.route_to ? " (has to be entered by hand)" : ""}
            </span>,
            <Count key="p" v={c.periods_usable} testId={typeof c.periods_usable === "number" ? "coverage-periods" : undefined} />,
            <Count key="m" v={c.months_covered} testId={typeof c.months_covered === "number" ? "coverage-months" : undefined} />,
            <span key="g" data-testid="coverage-missing">{Array.isArray(c.missing) ? asArr(c.missing).map((m) => `${txt(m.start_at).slice(0, 10)} until before ${txt(m.end_at).slice(0, 10)}`).join(", ") || "Nothing is missing" : "Not reported"}</span>,
          ])}
        />
        <h3>Every figure</h3>
        <Table
          testId="w02-records-table"
          caption="Every figure and whether it counts"
          none="No figures."
          head={["Figure", "From", "Until before", "Read on", "Value", "Counts", "Where to look it up"]}
          rows={asArr(report.records).map((x) => [
            `${humanize(txt(x.metric))}, ${x.kind === "content" ? "our own content" : "what people look for"}${x.region ? `, ${txt(x.region)}` : ""}`,
            txt(x.period_start_at).slice(0, 10),
            txt(x.period_end_at).slice(0, 10),
            x.observed_at ? txt(x.observed_at).slice(0, 10) : "Not reported",
            typeof x.value === "number" ? (
              `${x.value}${x.unit === "percent" ? " %" : ""}`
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
        <h3>What is missing</h3>
        <ItemList none="Nothing is missing." testId="w02-gaps" items={Array.isArray(report.coverage_gaps) ? report.coverage_gaps.map(String) : []} />
      </details>
    </div>
  );
}

const REASONS: [RegExp, string][] = [
  [/^source fetch did not return this signal/, "The source gave no answer for it. That is not the same as zero."],
  [/^polling target not allowed by actual entitlement/, "This source may not be read."],
  [/^duplicate signal id/, "It was noticed before and counts once."],
  [/^expired trend/, "It is too old. Look again before it is used."],
];
const inWords = (s: string): string => REASONS.find(([k]) => k.test(s))?.[1] ?? s;

function SignalsReport({ report }: { report: Record<string, unknown> }) {
  const held = Array.isArray(report.held_for_clarification) ? report.held_for_clarification.map(String) : [];
  const seen = new Map([...asArr(report.candidates), ...asArr(report.dossiers)].map((x) => [txt(x.signal_id), txt(x.topic)]));
  const topicOf = (id: unknown) => seen.get(txt(id)) ?? txt(id);
  const opportunities = asArr(report.opportunities);
  return (
    <div className="stack">
      <h3>What was seen</h3>
      <Table
        testId="w03-candidates"
        caption="What was seen and whether it can be used"
        none="Nothing was seen."
        head={["Subject", "What it is", "Can be used", "Why"]}
        rows={asArr(report.candidates).map((c) => [
          txt(c.topic),
          SEEN_AS.find((k) => k.value === c.kind)?.label ?? humanize(txt(c.kind)),
          <span key="st" data-testid="candidate-status" data-state={txt(c.status)}>
            {humanize(txt(c.status))} <Syn v={c.synthetic} />
          </span>,
          Array.isArray(c.reasons) && c.reasons.length ? c.reasons.map((x) => inWords(String(x))).join("; ") : "—",
        ])}
      />
      <h3>Is it confirmed</h3>
      <Table
        testId="w03-dossiers"
        caption="Which places confirm it and which say otherwise"
        none="Nothing was checked."
        head={["Subject", "Confirmed", "Places that say so", "Came in through", "Places that say otherwise", "Next"]}
        rows={asArr(report.dossiers).map((d) => [
          topicOf(d.signal_id),
          <span key="st" data-testid="dossier-status" data-state={txt(d.status)}>
            {humanize(txt(d.status))} <Syn v={d.synthetic} />
          </span>,
          Array.isArray(d.supporting_sources) ? d.supporting_sources.join(", ") || "—" : "—",
          <span key="in" data-testid="dossier-came-through">{[...new Set(asArr(d.source_refs).map((r) => txt(r.source_id)))].join(", ") || "—"}</span>,
          Array.isArray(d.contradicting) ? d.contradicting.join(", ") || "—" : "—",
          humanize(txt(d.next_action)),
        ])}
      />
      {held.length ? <p data-testid="w03-held-clarification">Has to be cleared up: {held.map(topicOf).join(", ")}</p> : null}
      <h3>Subjects that wait for a decision</h3>
      <Table
        testId="w03-queue"
        caption="Subjects found, by urgency. Nothing starts by itself"
        none="No subject waits."
        head={["Subject", "Urgency", "Decide within", "Started"]}
        rows={asArr(report.queue).map((q) => [
          txt(opportunities.find((o) => o.opportunity_id === q.opportunity_id)?.topic, "A subject"),
          humanize(txt(q.priority)),
          typeof q.sla_hours === "number" ? `${q.sla_hours} hours` : "—",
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
          {wf === "W02" ? "Older figures" : "Observed demand"} {r.evidence_synthetic_only ? <SyntheticLabel /> : null}
        </>
      }
      approvalWhat={wf === "W02" ? "whether these figures count for the brand" : "whether these subjects count for the brand"}
      stopText={r.failure_code && HELD_MEANING[r.failure_code] ? "Stopped." : undefined}
      stepsFallback={<p className="muted">The single steps are not listed here; the result is below.</p>}
    >
      <HeldReason r={r} />
      <Meta r={r} />
      {report ? wf === "W02" ? <BackfillReport report={report} /> : <SignalsReport report={report} /> : <p className="muted">There is no result: it stopped before.</p>}
    </RunCard>
  );
}

/** The newest run in full; the ones before it are one step away, so the page stays short. */
function Runs({ items, open }: { items: ResearchRunResult[]; open: boolean }) {
  const [first, ...rest] = items;
  return (
    <>
      <ResearchRun r={first} />
      {rest.length ? (
        <details open={open} data-testid="research-earlier">
          <summary>Earlier ones ({rest.length})</summary>
          <div className="stack" style={{ marginTop: "0.75rem" }}>
            {rest.map((r) => (
              <ResearchRun key={r.execution_id} r={r} />
            ))}
          </div>
        </details>
      ) : null}
    </>
  );
}

function Connectors({ d }: { d: ResearchConnectorList }) {
  return (
    <section className="card" data-testid="research-connectors" data-real-enabled={String(Boolean(d.real_adapters_enabled))}>
      <div className="card-head">
        <div>
          <h2>
            Where figures can come from
          </h2>
          <p>{d.real_adapters_enabled ? "Connected sources are switched on." : "Today: your own exports, and practice data. The other sources stay off until the owner has an account there and says what it may be used for."}</p>
        </div>
      </div>
      <div className="card-body">
        <div className="table-wrap">
          <table>
            <caption>Each source and whether it can be used now</caption>
            <thead>
              <tr>
                {["Source", "What it is", "Allowed", "Costs money", "Now"].map((h) => (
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
                    {CAME_AS[c.connector_id] ?? capital(c.provider_category)}
                  </th>
                  <td>{c.kind === "real" ? "Outside source, not connected" : c.kind === "mock" ? "Practice data" : "Entered by a person"}</td>
                  <td data-testid="connector-entitlement">{c.entitlement === "UNKNOWN_PENDING_OWNER" ? "The owner has to decide" : (MAY[c.entitlement] ?? humanize(c.entitlement))}</td>
                  <td>{c.paid === true ? "Yes" : c.paid === false ? "No" : "Not known"}</td>
                  <td data-testid="connector-admitted">{c.admitted_now ? "Can be used" : "Switched off"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}

/** The full form for somebody who knows every field; open when a link leads to it. */
function EveryField({ title, open, children }: { title: string; open: boolean; children: ReactNode }) {
  return (
    <details open={open}>
      <summary>{title}</summary>
      {children}
    </details>
  );
}

export function ResearchView({ mode }: { mode: ApiMode }) {
  const offline = mode === "offline-demo";
  const actorId = useActor(mode);
  const linkedW02 = useLinkedVariant(W02_VARIANTS);
  const linkedW03 = useLinkedVariant(W03_VARIANTS);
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
        <LoadingState label="Loading…" rows={3} />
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
        {offline || !brand ? null : <ResearchEntry key={`entry|${brand}`} mode={mode} brand={brand} onDone={refresh} />}
        {offline || !brand ? null : <ResearchHistory key={`${brand}|${items.map((r) => `${r.execution_id}${r.approval_decision ?? ""}`).join()}`} mode={mode} brand={brand} />}
        {offline || !brand ? null : <SubjectsFound key={`subjects|${brand}|${items.map((r) => `${r.execution_id}${r.approval_decision ?? ""}`).join()}`} mode={mode} brand={brand} />}
        {offline || !brand ? null : <ObservationResults key={`observations|${brand}|${items.map((r) => `${r.execution_id}${r.approval_decision ?? ""}`).join()}`} mode={mode} brand={brand} />}
        <section className="stack" data-testid="research-w02" aria-label="Older figures">
          <h2>Older figures</h2>
          <OwnRecordsOnly>
            <EveryField open={offline || !!linkedW02} title="Enter figures with every field, or practice data">
              <BackfillForm brandId={brand} offline={offline} actorId={actorId} onDone={refresh} />
            </EveryField>
          </OwnRecordsOnly>
          {w02.length === 0 ? (
            <EmptyState icon="database" title="No figures yet" testId="w02-empty">
              Enter figures you already have, above.
            </EmptyState>
          ) : (
            <Runs items={w02} open={offline} />
          )}
        </section>
        <section className="stack" data-testid="research-w03" aria-label="Observed demand">
          <h2>Observed demand</h2>
          <OwnRecordsOnly>
            <EveryField open={offline || !!linkedW03} title="Enter signals with every field, or practice data">
              <SignalsForm brandId={brand} offline={offline} actorId={actorId} onDone={refresh} />
            </EveryField>
          </OwnRecordsOnly>
          {w03.length === 0 ? (
            <EmptyState icon="search" title="Nothing noticed yet" testId="w03-empty">
              Enter what you noticed, above.
            </EmptyState>
          ) : (
            <Runs items={w03} open={offline} />
          )}
        </section>
        <Connectors d={connectors.state.data} />
        <section className="card" data-testid="research-rules">
          <div className="card-head">
            <div>
              <h2>How this page reports</h2>
              <p>Practice data is marked as such everywhere and is no evidence.</p>
            </div>
          </div>
          <div className="card-body">
            <ItemList none="" items={RULES} />
          </div>
        </section>
      </div>
    </>
  );
}
