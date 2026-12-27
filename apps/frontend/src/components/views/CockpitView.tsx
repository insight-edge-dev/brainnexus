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
import { formatInt, formatUtc, humanize, relativeTime, shortId } from "../../lib/format";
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
        MISSING
      </span>
    );
  }
  return <>{formatInt(m.value)}</>;
}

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
          <h2>Scoped measures</h2>
          <p>Counts of recorded rows only. No score and no ranking; a missing value stays MISSING and is never shown as zero.</p>
        </div>
      </div>
      <div className="card-body">
        <div className="grid grid-kpi">
          {ordered.map(({ id, icon, tone, m }) => (
            <KpiCard
              key={id}
              label={m.label}
              value={<MeasureValue m={m} />}
              icon={icon}
              tone={m.status === "MISSING" ? "" : tone}
              testId={`measure-${id}`}
              note={m.status === "MISSING" ? m.missing_reason : m.last_seen_at ? `last seen ${relativeTime(m.last_seen_at)}` : m.source}
            />
          ))}
        </div>
      </div>
    </section>
  );
}

function WorkflowStatus({ measure }: { measure: CockpitMeasure | undefined }) {
  if (!measure) return null;
  return (
    <section className="card" data-testid="cockpit-workflow-status">
      <div className="card-head">
        <div>
          <h2>Workflow status</h2>
          <p>{measure.definition}.</p>
        </div>
      </div>
      <div className="card-body">
        {measure.status === "MISSING" ? (
          <Notice tone="warn">{measure.missing_reason}</Notice>
        ) : measure.breakdown.length === 0 ? (
          <EmptyState icon="workflows" title="No workflow runs in this window" testId="cockpit-workflow-empty" />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">Workflow</th>
                  <th scope="col">Status</th>
                  <th scope="col">Runs</th>
                </tr>
              </thead>
              <tbody>
                {measure.breakdown.map((b) => (
                  <tr key={`${b.workflow_id}-${b.status}`} data-testid="cockpit-workflow-row">
                    <td>
                      <code>{String(b.workflow_id)}</code>
                    </td>
                    <td>
                      <StatusBadge value={String(b.status).toLowerCase()} label={humanize(String(b.status))} />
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

function DecisionCards({ snap }: { snap: CockpitSnapshot }) {
  const cards = snap.decision_cards;
  return (
    <section className="card" data-testid="cockpit-cards">
      <div className="card-head">
        <div>
          <h2>Decision cards</h2>
          <p>
            Each card links a real record and names the human action. {snap.cards_meta?.order_rule ? `Order: ${snap.cards_meta.order_rule}.` : ""}
          </p>
        </div>
      </div>
      <div className="card-body stack">
        {snap.cards_meta && snap.cards_meta.truncated > 0 && <Notice tone="info">{snap.cards_meta.truncated} more cards not shown.</Notice>}
        {cards.length === 0 ? (
          <EmptyState icon="check" title="Nothing needs a decision" testId="cockpit-cards-empty">
            No pending approval, policy hold, failure, evidence gap or planned entry in this scope and window.
          </EmptyState>
        ) : (
          <ul className="list" aria-label="Decision cards">
            {cards.map((c) => (
              <li key={c.card_id} className="list-row" data-testid="cockpit-card" data-kind={c.kind}>
                <div className="grow stack">
                  <div>
                    <StatusBadge value={SEVERITY_BADGE[c.severity]} label={humanize(c.severity)} /> <strong>{c.title}</strong>{" "}
                    <span className="muted">· {humanize(c.kind)}</span>
                  </div>
                  <span className="muted small">{c.detail}</span>
                  <span className="small">
                    <Icon name="user" size={13} /> {c.required_human_action}
                  </span>
                  <span className="muted small">
                    Basis: {c.basis} · {humanize(c.record.kind)} <code title={c.record.id}>{shortId(c.record.id)}</code>
                    {c.record_at ? <> · <time dateTime={c.record_at}>{formatUtc(c.record_at)}</time></> : null}
                  </span>
                </div>
                <Link className="btn btn-ghost" href={c.console_path} data-testid="cockpit-card-link">
                  Open <Icon name="arrow" size={14} />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}

function ActivityStream({ stream }: { stream: CockpitStream }) {
  return (
    <section className="card" data-testid="cockpit-stream" data-stream-status={stream.stream_status}>
      <div className="card-head">
        <div>
          <h2>
            Verified activity stream <StatusBadge value={STREAM_BADGE[stream.stream_status]} label={humanize(stream.stream_status)} />
          </h2>
          <p>
            {stream.label}
            {stream.last_seen_at ? ` · last seen ${formatUtc(stream.last_seen_at)}` : ""}. No live nodes are shown; this is not a telemetry feed.
          </p>
        </div>
      </div>
      <div className="card-body stack">
        {stream.stream_status === "STALE" && (
          <Notice tone="warn" icon="clock">
            Stale: the last recorded activity is older than {Math.round(stream.stale_after_s / 3600)} h.
          </Notice>
        )}
        {stream.stream_status === "DISCONNECTED" && <Notice tone="bad">Disconnected: the execution store could not be read. Nothing is shown.</Notice>}
        {(stream.silent_traces ?? []).length > 0 && (
          <Notice tone="warn" icon="clock">
            <span data-testid="cockpit-silent-runs">
              No news from {stream.silent_traces?.length} unfinished run(s):{" "}
              {stream.silent_traces
                ?.map((t) => `${t.workflow_id ?? "run"} ${shortId(t.execution_id)}, last record ${formatUtc(t.last_seen_at)}`)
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
                  <th scope="col">Workflow</th>
                  <th scope="col">Event</th>
                  <th scope="col">Step</th>
                  <th scope="col">Execution</th>
                </tr>
              </thead>
              <tbody>
                {stream.items.map((i) => (
                  <tr key={i.event_ref} data-testid="cockpit-stream-row">
                    <td className="nowrap">
                      <time dateTime={i.created_at}>{formatUtc(i.created_at)}</time>
                    </td>
                    <td>
                      <code>{i.workflow_id ?? "—"}</code>
                    </td>
                    <td>
                      {humanize(i.kind)}
                      {i.to_status ? ` → ${humanize(i.to_status)}` : ""}
                    </td>
                    <td className="muted">{[i.step_id, i.role_id, i.capability_id].filter(Boolean).join(" · ") || "—"}</td>
                    <td>
                      <code title={i.execution_id}>{shortId(i.execution_id)}</code>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <div className="table-wrap">
          <table className="table" aria-label="Data freshness">
            <thead>
              <tr>
                <th scope="col">Source</th>
                <th scope="col">Readable</th>
                <th scope="col">Rows</th>
                <th scope="col">Last seen</th>
              </tr>
            </thead>
            <tbody>
              {stream.sources.map((s) => (
                <tr key={s.source} data-testid="cockpit-source-row">
                  <td>
                    <code>{s.source}</code>
                  </td>
                  <td>
                    <StatusBadge value={s.readable ? "ok" : "unavailable"} label={s.readable ? "readable" : "unreadable"} />
                  </td>
                  <td>{formatInt(s.rows)}</td>
                  <td className="nowrap">{s.last_seen_at ? <time dateTime={s.last_seen_at}>{formatUtc(s.last_seen_at)}</time> : <span className="muted">MISSING</span>}</td>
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
            Client reporting view{" "}
            <StatusBadge value={status === "APPROVED" ? "approved" : "pending"} label={status === "APPROVED" ? "approved by a human" : status === "PREVIEW_NOT_APPROVED" ? "preview · not approved" : "none approved"} />
          </h2>
          <p>
            {status === "PREVIEW_NOT_APPROVED"
              ? "What a client would see after a human approves it. Not shared: prepare it for approval below."
              : "The approved subset only: no failure messages, hold rationale, identifiers or other brands."}
          </p>
        </div>
      </div>
      <div className="card-body stack">
        {!view ? (
          <EmptyState icon="lock" title="No approved reporting view yet" testId="cockpit-client-empty">
            A team member prepares the view and an independent human approves it before it is visible here.
          </EmptyState>
        ) : (
          <>
            <ul className="list" aria-label="Client measures">
              {view.measures.map((m) => (
                <li key={m.measure_id} className="list-row" data-testid="cockpit-client-measure">
                  <span className="grow">
                    {m.label}
                    {m.status === "MISSING" && m.missing_reason ? <span className="muted small"> · {m.missing_reason}</span> : null}
                  </span>
                  <strong>
                    <MeasureValue m={m} />
                  </strong>
                </li>
              ))}
            </ul>
            <p className="muted small">
              As of {view.as_of ? formatUtc(view.as_of) : "MISSING"} · window {view.window_days ?? "—"} days · excluded: {view.excluded.join(", ")}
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
          <Icon name="file" size={15} /> {busy ? "Preparing…" : "Prepare reporting view for approval"}
        </button>
      </div>
      {error && <Notice tone="bad">{error}</Notice>}
      {result && (
        <Notice tone={result.status === "AWAITING_APPROVAL" ? "info" : "warn"}>
          Report <code>{shortId(result.execution_id)}</code> ended <strong>{humanize(result.status)}</strong>
          {result.status === "AWAITING_APPROVAL" ? (
            <>
              : pending an independent human in <Link href="/approvals">Approvals</Link>. Nothing was shared or published.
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
          {humanize(snap.audience ?? "no audience")} view of <code>{snap.brand_id}</code> · as of <time dateTime={snap.as_of}>{formatUtc(snap.as_of)}</time> ·{" "}
          {snap.scope.decision === "ALLOW" ? `scope enforced by the ${snap.scope.enforced_by}` : `refused: ${snap.scope.reasons.join("; ")}`}
        </Notice>}
        {internal && snap.scope.decision === "ALLOW" && (
          <>
            <Measures measures={snap.measures} />
            <DecisionCards snap={snap} />
            <WorkflowStatus measure={snap.measures.find((m) => m.measure_id === "executions_by_workflow_status")} />
            {snap.activity_stream && <ActivityStream stream={snap.activity_stream} />}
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
                <h2>Reporting run</h2>
                <p>
                  Makes the report from the same figures; the view for the client waits for the approval of a second person.
                  {snap.last_report ? ` Last run ${humanize(snap.last_report.status)}${snap.last_report.approval_decision ? ` · approval ${humanize(snap.last_report.approval_decision)}` : ""}.` : ""}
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
