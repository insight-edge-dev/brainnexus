"use client";

import Link from "next/link";
import { useCallback, useState } from "react";
import type { BrandList } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import {
  cockpitApi,
  type CockpitCard,
  type CockpitClientView,
  type CockpitMeasure,
  type CockpitReportResult,
  type CockpitSnapshot,
  type CockpitStream,
} from "../../lib/cockpit-client";
import { SandboxApiError, sandboxApi } from "../../lib/sandbox-client";
import { useSandbox } from "../../lib/use-sandbox";
import { formatInt, formatUtc, relativeTime, shortId } from "../../lib/format";
import { SEVERITY, STREAM, eventWord, groupCards, groupStream, measureLabel, measureMissing, sourceWord, statusWord, workName } from "../../lib/cockpit-words";
import { workRegistry } from "../../lib/work-registry";
import { StoredSpendKpi, useStoredSpend } from "../m45/commercial/StoredSpend";
import { SyntheticLabel } from "../SyntheticLabel";
import { OwnRecordsOnly } from "../ClientReadGate";
import { ConnectionError } from "../ConnectionError";
import { BrandSelect } from "../forms/shared";
import { Icon, type IconName } from "../ui/Icon";
import { useShellStatus } from "../shell/ShellStatus";
import { EmptyState, KpiCard, LoadingState, Notice, PageHeader, StatusBadge } from "../ui/primitives";
// Mission 41 lane H (RC4 QA501-Q03-03, T15): owner toggles, four distinct states per governed scope
import { OwnerTogglesPanel } from "../m41lh/OwnerTogglesPanel";

const WINDOWS = [7, 30, 90] as const;
const KPI_ORDER: { id: string; icon: IconName; tone: "" | "cyan" | "green" | "amber" | "red" }[] = [
  { id: "executions_by_workflow_status", icon: "workflows", tone: "cyan" },
  { id: "pending_approvals", icon: "approvals", tone: "amber" },
  { id: "policy_holds", icon: "shield", tone: "red" },
  { id: "failed_executions", icon: "alert", tone: "red" },
  { id: "held_executions", icon: "clock", tone: "amber" },
  { id: "thin_knowledge_holds", icon: "database", tone: "amber" },
  { id: "evidence_gaps", icon: "search", tone: "amber" },
  { id: "calendar_entries_by_status", icon: "calendar", tone: "green" },
  { id: "approved_items", icon: "check", tone: "green" },
  { id: "platform_reach", icon: "analytics", tone: "" },
  { id: "platform_engagement", icon: "analytics", tone: "" },
];
const SEVERITY_BADGE: Record<CockpitCard["severity"], string> = { BLOCKING: "rejected", ATTENTION: "pending", INFO: "planned" };
const STREAM_BADGE: Record<CockpitStream["stream_status"], string> = {
  VERIFIED: "ok",
  STALE: "degraded",
  EMPTY: "idle",
  DISCONNECTED: "unavailable",
  NOT_PERMITTED: "idle",
};

function Header({ actions }: { actions?: React.ReactNode }) {
  const client = useShellStatus().portal.data?.portal === "client";
  if (client) return <PageHeader eyebrow="Performance" title="Reports" subtitle="What was prepared from the stored figures and approved by a second person." actions={actions} />;
  return (
    <PageHeader
      eyebrow="Insights"
      title={
        <>
          Decision cockpit <SyntheticLabel />
        </>
      }
      subtitle="The numbers of this brand, what needs a decision now, and the report a person approves before the client sees it. The page recommends; it never approves or publishes."
      actions={actions}
    />
  );
}

function MeasureValue({ m }: { m: Pick<CockpitMeasure, "value" | "status"> }) {
  if (m.value === null || m.status === "MISSING") {
    return (
      <span className="muted" data-testid="measure-missing">
        Not known
      </span>
    );
  }
  return <>{formatInt(m.value)}</>;
}

const sentenceOf = (s: string) => s[0].toUpperCase() + s.slice(1);
type Names = Record<string, string>;

function Measures({ measures }: { measures: CockpitMeasure[] }) {
  const byId = new Map(measures.map((m) => [m.measure_id, m]));
  const ordered = [
    ...KPI_ORDER.filter((k) => byId.has(k.id)).map((k) => ({ ...k, m: byId.get(k.id)! })),
    ...measures.filter((m) => !KPI_ORDER.some((k) => k.id === m.measure_id)).map((m) => ({ id: m.measure_id, icon: "activity" as IconName, tone: "" as const, m })),
  ];
  return (
    <section className="card" data-testid="cockpit-measures">
      <div className="card-head">
        <div>
          <h2>Figures</h2>
          <p>Counted from stored records. What nobody measured says so; it is never shown as zero.</p>
        </div>
      </div>
      <div className="card-body">
        <div className="grid grid-kpi">
          {ordered.map(({ id, icon, tone, m }) => (
            <KpiCard
              key={id}
              label={measureLabel(m)}
              value={<MeasureValue m={m} />}
              icon={icon}
              tone={m.status === "MISSING" ? "" : tone}
              testId={`measure-${id}`}
              note={m.status === "MISSING" ? sentenceOf(measureMissing(m)) : m.last_seen_at ? `newest ${relativeTime(m.last_seen_at)}` : "none in this period"}
            />
          ))}
        </div>
      </div>
    </section>
  );
}

function WorkflowStatus({ measure, names }: { measure: CockpitMeasure | undefined; names: Names }) {
  if (!measure) return null;
  return (
    <section className="card" data-testid="cockpit-workflow-status">
      <div className="card-head">
        <div>
          <h2>Runs by area of work</h2>
          <p>Every run with news in this period.</p>
        </div>
      </div>
      <div className="card-body">
        {measure.status === "MISSING" ? (
          <Notice tone="warn">The runs could not be read.</Notice>
        ) : measure.breakdown.length === 0 ? (
          <EmptyState icon="workflows" title="No runs in this period" testId="cockpit-workflow-empty" />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">Area of work</th>
                  <th scope="col">State</th>
                  <th scope="col">Runs</th>
                </tr>
              </thead>
              <tbody>
                {measure.breakdown.map((b) => (
                  <tr key={`${b.workflow_id}-${b.status}`} data-testid="cockpit-workflow-row">
                    <td>
                      {workName(b.workflow_id, names)}
                    </td>
                    <td>
                      <StatusBadge value={String(b.status).toLowerCase()} label={statusWord(String(b.status))} />
                    </td>
                    <td>{formatInt(b.count)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </section>
  );
}

function DecisionCards({ snap, names }: { snap: CockpitSnapshot; names: Names }) {
  const [shown, setShown] = useState(8);
  const cards = groupCards(snap.decision_cards, names);
  return (
    <section className="card" data-testid="cockpit-cards">
      <div className="card-head">
        <div>
          <h2>What needs a person</h2>
          <p>What stands still comes first, then what needs a look, then what is planned; the oldest first.</p>
        </div>
      </div>
      <div className="card-body stack">
        {snap.cards_meta && snap.cards_meta.truncated > 0 && <Notice tone="info">{snap.cards_meta.truncated} more records are not in this list.</Notice>}
        {cards.length === 0 ? (
          <EmptyState icon="check" title="Nothing needs a decision" testId="cockpit-cards-empty">
            No open approval, no stop by a rule, no failure and no planned piece in this period.
          </EmptyState>
        ) : (
          <ul className="list" aria-label="What needs a person">
            {cards.slice(0, shown).map(({ words, card: c, count }) => (
              <li key={c.card_id} className="list-row" data-testid="cockpit-card" data-kind={c.kind}>
                <div className="grow stack">
                  <div>
                    <StatusBadge value={SEVERITY_BADGE[c.severity]} label={SEVERITY[c.severity]} /> <strong>{words.title}</strong>{" "}
                    <span className="muted">· {words.kind}{count > 1 ? ` · ${count} times` : ""}</span>
                  </div>
                  <span className="muted small">{words.detail}</span>
                  <span className="small">
                    <Icon name="user" size={13} /> {words.action}
                  </span>
                  <span className="muted small">
                    {c.record_at ? <>{count > 1 ? "Newest: " : ""}<time dateTime={c.record_at} title={c.record.id}>{formatUtc(c.record_at)}</time></> : null}
                  </span>
                </div>
                <Link className="btn btn-ghost" href={c.console_path} data-testid="cockpit-card-link">
                  Open <Icon name="arrow" size={14} />
                </Link>
              </li>
            ))}
          </ul>
        )}
        {cards.length > shown ? (
          <div className="btn-row">
            <span className="small muted">{shown} of {cards.length}</span>
            <button type="button" className="btn btn-sm" onClick={() => setShown(shown + 25)} data-testid="cockpit-cards-more">Show more</button>
          </div>
        ) : null}
      </div>
    </section>
  );
}

function ActivityStream({ stream, names }: { stream: CockpitStream; names: Names }) {
  const [shown, setShown] = useState(12);
  const lines = groupStream(stream.items);
  return (
    <section className="card" data-testid="cockpit-stream" data-stream-status={stream.stream_status}>
      <div className="card-head">
        <div>
          <h2>
            What happened last <StatusBadge value={STREAM_BADGE[stream.stream_status]} label={STREAM[stream.stream_status]} />
          </h2>
          <p>
            From the stored records{stream.last_seen_at ? `, the newest of ${formatUtc(stream.last_seen_at)}` : ""}. It is not a live picture.
          </p>
        </div>
      </div>
      <div className="card-body stack">
        {stream.stream_status === "STALE" && (
          <Notice tone="warn" icon="clock">
            Nothing was recorded for more than {Math.round(stream.stale_after_s / 3600)} h.
          </Notice>
        )}
        {stream.stream_status === "DISCONNECTED" && <Notice tone="bad">The records of the runs could not be read. Nothing is shown.</Notice>}
        {(stream.silent_traces ?? []).length > 0 && (
          <Notice tone="warn" icon="clock">
            <span data-testid="cockpit-silent-runs">
              No news from {stream.silent_traces?.length} unfinished run(s):{" "}
              {stream.silent_traces
                ?.map((t) => `${workName(t.workflow_id, names)}, last record ${formatUtc(t.last_seen_at)}`)
                .join("; ")}
              . Their progress is unknown.
            </span>
          </Notice>
        )}
        {stream.items.length > 0 && (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">When</th>
                  <th scope="col">Area of work</th>
                  <th scope="col">What happened</th>
                  <th scope="col">Run</th>
                </tr>
              </thead>
              <tbody>
                {lines.slice(0, shown).map(({ item: i, count }) => (
                  <tr key={i.event_ref} data-testid="cockpit-stream-row">
                    <td className="nowrap">
                      <time dateTime={i.created_at}>{formatUtc(i.created_at)}</time>
                    </td>
                    <td>
                      {workName(i.workflow_id, names)}
                    </td>
                    <td>
                      {eventWord(i)}
                      {count > 1 ? <span className="muted"> · {count} times</span> : null}
                    </td>
                    <td>
                      <code title={i.execution_id}>{shortId(i.execution_id)}</code>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {lines.length > shown ? (
          <div className="btn-row">
            <span className="small muted">{shown} of {lines.length}</span>
            <button type="button" className="btn btn-sm" onClick={() => setShown(shown + 25)} data-testid="cockpit-stream-more">Show more</button>
          </div>
        ) : null}
        <div className="table-wrap">
          <table className="table" aria-label="Where the figures come from">
            <thead>
              <tr>
                <th scope="col">Where the figures come from</th>
                <th scope="col">State</th>
                <th scope="col">Records</th>
                <th scope="col">Newest</th>
              </tr>
            </thead>
            <tbody>
              {stream.sources.map((s) => (
                <tr key={s.source} data-testid="cockpit-source-row">
                  <td>
                    {sourceWord(s.source)}
                  </td>
                  <td>
                    <StatusBadge value={s.readable ? "ok" : "unavailable"} label={s.readable ? "read" : "could not be read"} />
                  </td>
                  <td>{formatInt(s.rows)}</td>
                  <td className="nowrap">{s.last_seen_at ? <time dateTime={s.last_seen_at}>{formatUtc(s.last_seen_at)}</time> : <span className="muted">none</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}

function ClientView({ view, status }: { view: CockpitClientView | null; status: CockpitSnapshot["client_view_status"] }) {
  return (
    <section className="card" data-testid="cockpit-client-view" data-status={status}>
      <div className="card-head">
        <div>
          <h2>
            The report the client sees{" "}
            <StatusBadge value={status === "APPROVED" ? "approved" : "pending"} label={status === "APPROVED" ? "approved by a person" : status === "PREVIEW_NOT_APPROVED" ? "preview, not approved" : "none approved"} />
          </h2>
          <p>
            {status === "PREVIEW_NOT_APPROVED"
              ? "What the client would see after a second person approves it. It is not shared yet; prepare it for approval below."
              : "Only what was approved: no internal reasons, no names of people and no other brands."}
          </p>
        </div>
      </div>
      <div className="card-body stack">
        {!view ? (
          <EmptyState icon="lock" title="No approved report yet" testId="cockpit-client-empty">
            A person of the team prepares the report and a second person approves it; then it is here.
          </EmptyState>
        ) : (
          <>
            <ul className="list" aria-label="Client measures">
              {view.measures.map((m) => (
                <li key={m.measure_id} className="list-row" data-testid="cockpit-client-measure">
                  <span className="grow">
                    {measureLabel(m)}
                    {m.status === "MISSING" ? <span className="muted small"> · {measureMissing(m)}</span> : null}
                  </span>
                  <strong>
                    <MeasureValue m={m} />
                  </strong>
                </li>
              ))}
            </ul>
            <p className="muted small">
              As of {view.as_of ? formatUtc(view.as_of) : "a time nobody stored"}{view.window_days ? `, the last ${view.window_days} days` : ""}. Not shown to a client: why something failed or was stopped, what needs a decision, names of people, other brands.
            </p>
          </>
        )}
      </div>
    </section>
  );
}

function PrepareReport({ windowDays, brandId, onDone, disabled }: { windowDays: number; brandId?: string | null; onDone: () => void; disabled?: boolean }) {
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<CockpitReportResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      const r = await cockpitApi.createReport({ brand_id: brandId ?? null, trigger: "user_review", window_days: windowDays }, `cockpit-report-${crypto.randomUUID()}`);
      setResult(r);
      onDone();
    } catch (e) {
      setError(e instanceof SandboxApiError ? `${e.message} (${e.errorCode})` : "The report could not be prepared.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="stack" data-testid="cockpit-prepare">
      <div>
        <button type="button" className="btn btn-primary" onClick={submit} disabled={busy || disabled} data-testid="cockpit-prepare-button">
          <Icon name="file" size={15} /> {busy ? "Preparing…" : "Prepare the report for approval"}
        </button>
      </div>
      {error && <Notice tone="bad">{error}</Notice>}
      {result && (
        <Notice tone={result.status === "AWAITING_APPROVAL" ? "info" : "warn"}>
          The report: <strong>{statusWord(result.status).toLowerCase()}</strong>
          {result.status === "AWAITING_APPROVAL" ? (
            <>
              ; a second person decides under <Link href="/approvals">Approvals</Link>. Nothing was shared or published.
            </>
          ) : (
            <>: {result.failure_message ?? result.failure_code ?? "no reporting view"}.</>
          )}
        </Notice>
      )}
    </div>
  );
}

function ConnectedCockpit() {
  const client = useShellStatus().portal.data?.portal === "client";
  const [windowDays, setWindowDays] = useState<number>(7);
  // Mission 42: the cockpit reads one brand. A tenant-wide account names it (GET /brands lists only authorized
  // brands); without one the request goes out unscoped and the backend's own answer is shown.
  const brands = useSandbox<BrandList>("connected-sandbox", sandboxApi.brands);
  const [chosen, setChosen] = useState("");
  const brandsSettled = brands.state.status === "ok" || brands.state.status === "error";
  const brandItems = brands.state.data?.items ?? [];
  const brand = brandItems.find((b) => b.brand_id === chosen)?.brand_id ?? brandItems[0]?.brand_id ?? null;
  const load = useCallback(() => cockpitApi.snapshot(windowDays, brand), [windowDays, brand]);
  const { state, retry, refresh } = useSandbox<CockpitSnapshot>(brandsSettled ? "connected-sandbox" : "offline-demo", load);
  const spend = useStoredSpend("connected-sandbox");
  const team = !!state.data && state.data.audience !== "client" && state.data.scope.decision === "ALLOW";
  const about = state.data?.brand_id ?? null;
  // the plain names of the areas of work; without them the page says "a run"
  const loadNames = useCallback(async (): Promise<Names> => {
    if (!team || !about) return {};
    const list = await workRegistry(about, new URLSearchParams(window.location.search).get("tenant"));
    return Object.fromEntries(list.workflows.map((w) => [w.id, w.name]));
  }, [team, about]);
  const names = useSandbox<Names>("connected-sandbox", loadNames).state.data ?? {};
  const controls = (
    <div className="row">
      {brandItems.length > 1 ? <BrandSelect id="cockpit-brand" brands={brandItems} value={brand ?? ""} onChange={setChosen} /> : null}
      <label className="small" htmlFor="cockpit-window">
        Period
      </label>{" "}
      <select id="cockpit-window" className="select" style={{ width: "auto" }} value={windowDays} onChange={(e) => setWindowDays(Number(e.target.value))} data-testid="cockpit-window">
        {WINDOWS.map((w) => (
          <option key={w} value={w}>
            {w} days
          </option>
        ))}
      </select>{" "}
      <button type="button" className="btn btn-ghost" onClick={refresh} data-testid="cockpit-refresh">
        <Icon name="refresh" size={15} /> Refresh
      </button>
    </div>
  );
  if (state.status === "error" && state.error) {
    return (
      <>
        <Header actions={controls} />
        <ConnectionError error={state.error} onRetry={retry} />
      </>
    );
  }
  const snap = state.data;
  if (!snap) {
    return (
      <>
        <Header actions={controls} />
        <LoadingState label="Reading the cockpit for your scope…" kpis={4} rows={2} />
      </>
    );
  }
  const internal = snap.audience === "founder" || snap.audience === "team";
  return (
    <>
      <Header actions={controls} />
      <div className="stack" data-testid="cockpit" data-audience={snap.audience ?? "none"}>
        {client && snap.scope.decision !== "ALLOW" ? null : <Notice tone={snap.scope.decision === "ALLOW" ? "info" : "bad"} icon="lock">
          {snap.scope.decision === "ALLOW" ? (
            <>Only {brandItems.find((b) => b.brand_id === snap.brand_id)?.name ?? "this brand"}, as of <time dateTime={snap.as_of}>{formatUtc(snap.as_of)}</time>. The server gives this page no figures of another brand.</>
          ) : "This page is not open to you for this brand."}
          <details className="small" data-technical>
            <summary>Technical details</summary>
            Brand <code>{snap.brand_id}</code>{snap.scope.decision === "ALLOW" ? "" : `: ${snap.scope.reasons.join("; ")}`}
          </details>
        </Notice>}
        {internal && snap.scope.decision === "ALLOW" && (
          <>
            <Measures measures={snap.measures} />
            {spend.state === "elsewhere" ? null : (
              <section aria-label="Money" className="stack" style={{ gap: "0.4rem" }}>
                <StoredSpendKpi s={spend} label="Spent on real AI content, all clients" testId="cockpit-spend" />
                <p className="small muted" style={{ margin: 0 }}>From the records of the real orders, as on <Link href="/spend">Spend and usage</Link>.</p>
              </section>
            )}
            <DecisionCards snap={snap} names={names} />
            <WorkflowStatus names={names} measure={snap.measures.find((m) => m.measure_id === "executions_by_workflow_status")} />
            {snap.activity_stream && <ActivityStream stream={snap.activity_stream} names={names} />}
            {/* Mission 41 lane H: internal audiences only; the backend refuses client principals anyway */}
            <OwnRecordsOnly>
              <OwnerTogglesPanel brandId={snap.brand_id} />
            </OwnRecordsOnly>
          </>
        )}
        <ClientView view={snap.client_view} status={snap.client_view_status} />
        {internal && snap.scope.decision === "ALLOW" && (
          <section className="card" data-testid="cockpit-reporting">
            <div className="card-head">
              <div>
                <h2>Prepare the report</h2>
                <p>
                  Makes the report from the same figures; the view for the client waits for the approval of a second person.
                  {snap.last_report ? ` The last one: ${statusWord(snap.last_report.status).toLowerCase()}${snap.last_report.created_at ? `, ${formatUtc(snap.last_report.created_at)}` : ""}.` : ""}
                </p>
              </div>
            </div>
            <div className="card-body">
              <OwnRecordsOnly>
                <PrepareReport key={snap.brand_id} windowDays={windowDays} brandId={snap.brand_id} onDone={refresh} />
              </OwnRecordsOnly>
            </div>
          </section>
        )}
      </div>
    </>
  );
}

export function CockpitView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo") {
    return (
      <>
        <Header />
        <div className="stack" data-testid="cockpit-demo">
          <Notice tone="warn">
            Demonstration only. This page shows stored figures and never invents any, so it is empty here and its buttons do nothing.
          </Notice>
          <PrepareReport windowDays={7} onDone={() => undefined} disabled />
        </div>
      </>
    );
  }
  return <ConnectedCockpit />;
}
