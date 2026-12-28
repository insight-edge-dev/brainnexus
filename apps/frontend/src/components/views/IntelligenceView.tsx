"use client";

/**
 * Mission 40 recovery PA: the Client Intelligence Hub console (per brand). Sources and their permission basis,
 * collection (Collect now / Backfill / Temporal schedules), the run history, research items with raw evidence and
 * promotion to brand knowledge, competitor analysis, trends, opportunities, creative references and the daily brief.
 * Every control calls the generated client; the backend decides scope, roles, policy and cadence. Collection serves
 * SYNTHETIC fixture data only (no network): every synthetic record carries a visible label.
 */
import { useCallback, useEffect, useState, type ReactNode } from "react";
import type { AnalysisRunResult, BrandList, FreshnessReport, IntelligenceDashboard, ReconcileReport, RetentionResult, SourceOut } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { sandboxApi } from "../../lib/sandbox-client";
import { useRetryAll, useSandbox } from "../../lib/use-sandbox";
import { pickBrand } from "../../lib/use-workflow";
import { formatUtc, humanize } from "../../lib/format";
import { roleBlock, type RoleRequirement } from "../../lib/roles";
import { num, records, str } from "../../lib/intelligence";
import { BrandSelect, errText, newKey, useActorRoles, usePropertyLimit, WHOLE_BRAND } from "../forms/shared";
import { ConnectionError } from "../ConnectionError";
import { ConnectedOnly } from "../m37/common";
import { SyntheticLabel } from "../SyntheticLabel";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Icon } from "../ui/Icon";
import { EmptyState, KpiCard, LoadingState, Notice, PageHeader } from "../ui/primitives";
import { CollectionsPanel, FreshnessBadge, SourcesPanel } from "./IntelligenceSources";
import { CompetitorsPanel, ItemsPanel } from "./IntelligenceResearch";
import { BriefsPanel, CreativePanel, OpportunitiesPanel, TrendsPanel } from "./IntelligenceInsights";

/** sandbox/intelligence_service.py WRITE_ROLES (the backend is authoritative; it also requires a person to promote
 * an item or review a brief, and the brand_editor role to revoke a source whose items became knowledge). */
const INTEL_WRITE: RoleRequirement = { anyOf: ["publisher", "brand_editor", "tenant_admin", "platform_admin"], what: "Changing Intelligence Hub data" };

type Tab = "overview" | "sources" | "collections" | "items" | "competitors" | "trends" | "opportunities" | "creative" | "briefs";

function Header({ actions }: { actions?: ReactNode }) {
  return (
    <PageHeader
      eyebrow="Brand intelligence"
      title={
        <>
          Intelligence Hub <SyntheticLabel />
        </>
      }
      subtitle="What is known about the market of this brand: sources and permission to use them, collected items, competitors, trends, opportunities and a daily brief. This installation works with test data and fetches nothing from the internet."
      actions={actions}
    />
  );
}

function Value({ v }: { v: number | undefined | null }) {
  return v == null ? <span className="muted small">not reported</span> : <>{v}</>;
}

function Overview({ mode, brandId, rev }: { mode: ApiMode; brandId: string; rev: number }) {
  const dashLoader = useCallback(() => sandboxApi.intelligenceDashboard(brandId), [brandId]);
  const { state: dashState, refresh: refreshDash, retry: retryDash } = useSandbox<IntelligenceDashboard>(mode, dashLoader);
  const freshLoader = useCallback(() => sandboxApi.intelligenceFreshness(brandId), [brandId]);
  const { state: freshState, refresh: refreshFresh } = useSandbox<FreshnessReport>(mode, freshLoader);
  useEffect(() => {
    if (rev > 0) {
      refreshDash();
      refreshFresh();
    }
  }, [rev, refreshDash, refreshFresh]);
  const d = dashState.data;
  const f = freshState.data;
  if (dashState.status === "loading") return <LoadingState label="Loading the brand's intelligence summary" kpis={4} />;
  if (dashState.status === "error" && dashState.error) return <ConnectionError error={dashState.error} onRetry={retryDash} />;
  if (!d) return <EmptyState icon="analytics" title="Open the connected application to see this brand's trends." />;
  const topics = records(d.top_topics);
  const health = records(d.source_health);
  return (
    <div className="stack" data-testid="intelligence-overview">
      <div className="grid grid-kpi" data-testid="intelligence-kpis">
        <KpiCard icon="users" label="Competitors" value={<Value v={d.competitor_count} />} />
        <KpiCard icon="database" label="Sources" value={<Value v={d.source_count} />} note={<>{d.active_sources ?? "not reported"} active</>} />
        <KpiCard icon="file" label="Research items" value={<Value v={d.items_total} />} note={<>{d.items_last_24h ?? "—"} in 24 h · {d.items_last_7d ?? "—"} in 7 days</>} />
        <KpiCard icon="refresh" label="Collection runs (24 h)" value={<Value v={d.collections_last_24h} />} note={<>{d.failed_collections_last_7d ?? "not reported"} failed in 7 days</>} tone={(d.failed_collections_last_7d ?? 0) > 0 ? "amber" : ""} />
        <KpiCard icon="shield" label="Quarantined" value={<Value v={d.quarantined_items} />} note="instruction-like text, kept out of analysis" tone={(d.quarantined_items ?? 0) > 0 ? "amber" : ""} />
        <KpiCard icon="zap" label="Active signals" value={<Value v={d.active_trends} />} note={<>{d.briefs_generated ?? "not reported"} briefs generated</>} />
        <KpiCard icon="box" label="Test items" value={<Value v={d.synthetic_items} />} note="fixture data, never real evidence" />
      </div>
      <div className="grid grid-2">
        <section className="card">
          <div className="card-head">
            <div>
              <h2>Source freshness</h2>
              <p>{f?.rule ?? "fresh within 1.5 collection intervals, aging within 3, stale beyond."}</p>
            </div>
          </div>
          <div className="card-body stack">
            <div className="chip-row" data-testid="freshness-summary">
              {(f?.summary ?? Object.entries(d.freshness_counts ?? {}).map(([freshness, count]) => ({ freshness, count }))).map((c) => (
                <span key={c.freshness} className="pill">
                  <FreshnessBadge value={c.freshness} /> {c.count}
                </span>
              ))}
              {(f?.summary ?? []).length === 0 && Object.keys(d.freshness_counts ?? {}).length === 0 && <span className="muted small">No source registered: not reported.</span>}
            </div>
            {health.length > 0 && (
              <div className="table-wrap">
                <table data-testid="source-health">
                  <thead>
                    <tr>
                      <th scope="col">Source</th>
                      <th scope="col">Freshness</th>
                      <th scope="col">Last collected</th>
                      <th scope="col">Schedule</th>
                      <th scope="col">Errors</th>
                    </tr>
                  </thead>
                  <tbody>
                    {health.map((h) => (
                      <tr key={String(h.source_id)}>
                        <td className="cell-title">
                          {str(h.name)}
                          <div className="cell-sub">{humanize(str(h.source_type))} · {humanize(str(h.collector))}</div>
                        </td>
                        <td><FreshnessBadge value={str(h.freshness)} /></td>
                        <td className="small">{formatUtc(str(h.last_collected_at))}</td>
                        <td className="small">{str(h.schedule_state) ? humanize(str(h.schedule_state)) : "not reported"}</td>
                        <td>{num(h.error_count) ?? "not reported"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </section>
        <section className="card">
          <div className="card-head">
            <div>
              <h2>Top topics (7 days)</h2>
              <p>Deterministic keyword topics over research items that passed screening.</p>
            </div>
          </div>
          {topics.length === 0 ? (
            <EmptyState icon="search" title="No topic recorded in the last 7 days." />
          ) : (
            <ul className="list" data-testid="top-topics">
              {topics.map((t) => (
                <li key={String(t.topic)} className="list-row">
                  <div className="grow">
                    <div className="list-title">{str(t.label) ?? str(t.topic)}</div>
                  </div>
                  <span className="pill">{num(t.count) ?? "not reported"} items</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}

type ActionResult =
  | { kind: "analysis"; r: AnalysisRunResult }
  | { kind: "reconcile"; r: ReconcileReport }
  | { kind: "retention"; r: RetentionResult };

function ActionOutcome({ res }: { res: ActionResult }) {
  if (res.kind === "analysis") {
    const r = res.r;
    return (
      <Notice tone="ok">
        Analysis at {formatUtc(r.generated_at)}: {r.items_analyzed} items over two {r.window_days}-day windows · {r.signals_created} signals written, {r.signals_expired} replaced ·
        trends {r.trends.status === "ok" ? `${r.trends.topics.length} topics` : `insufficient history (${r.trends.history_days} of ${r.trends.required_history_days} days)`} · {r.opportunities.opportunities.length} opportunities.
      </Notice>
    );
  }
  if (res.kind === "reconcile") {
    const r = res.r;
    if (!r.sync_enabled) {
      return <Notice tone="warn">Timetables are switched off in this installation: nothing was created or deleted ({r.absent} sources without a schedule).</Notice>;
    }
    return (
      <Notice tone={r.errors > 0 ? "warn" : "ok"}>
        Schedules reconciled: {r.created} created · {r.updated} updated · {r.deleted} deleted · {r.absent} absent · {r.errors} errors.
        {r.items.filter((i) => i.error).map((i) => ` ${i.source_id}: ${i.error}`).join(";")}
      </Notice>
    );
  }
  const r = res.r;
  return (
    <Notice tone="ok">
      Retention applied at {formatUtc(r.applied_at)}: {r.items_deleted} expired items and {r.raw_evidence_deleted} raw evidence records deleted, {r.promoted_items_kept} promoted items kept, {r.signals_expired} signals expired.
    </Notice>
  );
}

function Toolbar({ brandId, canWrite, canRule, onChanged }: { brandId: string; canWrite: string | null; canRule: string | null; onChanged: () => void }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [res, setRes] = useState<ActionResult | null>(null);
  const [confirmRetention, setConfirmRetention] = useState(false);
  const act = async (name: string, fn: () => Promise<ActionResult>) => {
    setBusy(name);
    setErr(null);
    try {
      setRes(await fn());
      onChanged();
    } catch (e) {
      setErr(`${humanize(name)} refused: ${errText(e)}`);
    } finally {
      setBusy(null);
    }
  };
  return (
    <div className="stack" data-testid="intelligence-actions">
      <div className="btn-row">
        <button type="button" className="btn btn-primary btn-sm" disabled={!!canWrite || !!busy} data-testid="run-analysis"
          onClick={() => act("analysis", async () => ({ kind: "analysis", r: await sandboxApi.runAnalysis(brandId, { window_days: 7 }, newKey()) }))}>
          <Icon name="activity" size={13} /> {busy === "analysis" ? "Analysing…" : "Run analysis"}
        </button>
        <button type="button" className="btn btn-sm" disabled={!!canRule || !!busy} data-testid="reconcile-schedules"
          onClick={() => act("reconcile", async () => ({ kind: "reconcile", r: await sandboxApi.reconcileSchedules(brandId, newKey()) }))}>
          <Icon name="calendar" size={13} /> {busy === "reconcile" ? "Reconciling…" : "Reconcile schedules"}
        </button>
        <button type="button" className="btn btn-ghost btn-sm" disabled={!!canRule || !!busy} data-testid="apply-retention" onClick={() => setConfirmRetention(true)}>
          <Icon name="clock" size={13} /> Apply retention
        </button>
      </div>
      {canRule && <p className="muted small" data-testid="intelligence-rule">{canRule}</p>}
      {err && <Notice tone="bad">{err}</Notice>}
      {res && <ActionOutcome res={res} />}
      {confirmRetention && (
        <ConfirmDialog
          title="Apply the retention rules now?"
          confirmLabel="Apply retention"
          confirmTone="danger"
          busy={busy === "retention"}
          testId="retention-dialog"
          onCancel={() => setConfirmRetention(false)}
          onConfirm={() => {
            setConfirmRetention(false);
            void act("retention", async () => ({ kind: "retention", r: await sandboxApi.applyRetention(brandId, newKey()) }));
          }}
        >
          <p>Research items past their source&apos;s retention period are deleted with their raw evidence. Items promoted to brand knowledge are kept. Revoked sources were already purged.</p>
        </ConfirmDialog>
      )}
    </div>
  );
}

export function IntelligenceView({ mode }: { mode: ApiMode }) {
  const [brandId, setBrandId] = useState("");
  const [tab, setTab] = useState<Tab>("overview");
  const [rev, setRev] = useState(0);
  const bump = useCallback(() => setRev((n) => n + 1), []);

  const brandsLoader = useCallback(() => sandboxApi.brands(), []);
  const { state: brandsState, retry: retryBrands } = useSandbox<BrandList>(mode, brandsLoader);
  const bid = pickBrand(brandsState.data?.items, brandId);

  const srcLoader = useCallback(() => (bid ? sandboxApi.intelligenceSources(bid) : Promise.resolve([] as SourceOut[])), [bid]);
  const { state: srcState, refresh: refreshSrc, retry: retrySrc } = useSandbox<SourceOut[]>(mode, srcLoader);
  useEffect(() => {
    if (rev > 0) refreshSrc();
  }, [rev, refreshSrc]);
  const retryAll = useRetryAll(retryBrands, retrySrc);
  const roles = useActorRoles(mode);
  const canWrite = roleBlock(roles, INTEL_WRITE);
  const limit = usePropertyLimit(mode, WHOLE_BRAND);
  const canRule = canWrite ?? limit; // sources, their timetable and what becomes knowledge hold for the whole brand

  // Offline Demo Mode has no sample research: nothing is shown in its place (research is per client and per brand).
  if (mode !== "connected-sandbox") return <><Header /><ConnectedOnly what="The Intelligence Hub" /></>;
  if (brandsState.status === "error") return <><Header /><ConnectionError error={brandsState.error!} onRetry={retryAll} /></>;
  if (brandsState.status === "loading" || !brandsState.data) return <><Header /><LoadingState label="Loading brands" /></>;

  const sources = srcState.data ?? [];
  const tabs: { id: Tab; label: string; count?: number }[] = [
    { id: "overview", label: "Overview" },
    { id: "sources", label: "Sources", count: sources.length },
    { id: "collections", label: "Collection history" },
    { id: "items", label: "Research items" },
    { id: "competitors", label: "Competitors" },
    { id: "trends", label: "Trends" },
    { id: "opportunities", label: "Opportunities" },
    { id: "creative", label: "Creative references" },
    { id: "briefs", label: "Daily brief" },
  ];

  return (
    <>
      <Header
        actions={
          <button type="button" className="btn" onClick={bump} data-testid="refresh-btn">
            <Icon name="refresh" /> Refresh
          </button>
        }
      />
      <div className="stack">
        <div className="toolbar" data-testid="intelligence-toolbar">
          <BrandSelect id="intel-brand" brands={brandsState.data.items} value={bid} onChange={(v) => setBrandId(v)} />
          {bid && <Toolbar brandId={bid} canWrite={canWrite} canRule={canRule} onChanged={bump} />}
        </div>
        {!bid ? (
          <EmptyState icon="brand" title="No brand yet" />
        ) : (
          <>
            <div className="tabs" role="tablist" aria-label="Intelligence Hub sections" data-testid="intelligence-tabs" style={{ flexWrap: "wrap" }}>
              {tabs.map((t) => (
                <button key={t.id} type="button" role="tab" className="tab" aria-selected={tab === t.id} onClick={() => setTab(t.id)} data-testid={`tab-${t.id}`}>
                  {t.label}
                  {t.count != null && t.count > 0 && <span className="tab-count">{t.count}</span>}
                </button>
              ))}
            </div>
            <div role="tabpanel" aria-label={tabs.find((t) => t.id === tab)?.label}>
              {tab === "overview" && <Overview mode={mode} brandId={bid} rev={rev} />}
              {tab === "sources" && <SourcesPanel mode={mode} brandId={bid} rev={rev} canWrite={canWrite} canRule={canRule} platform={!!roles?.includes("platform_admin")} onChanged={bump} />}
              {tab === "collections" && <CollectionsPanel mode={mode} brandId={bid} rev={rev} sources={sources} />}
              {tab === "items" && <ItemsPanel mode={mode} brandId={bid} rev={rev} sources={sources} canPromote={canRule} onChanged={bump} />}
              {tab === "competitors" && <CompetitorsPanel mode={mode} brandId={bid} rev={rev} canWrite={canWrite} onChanged={bump} />}
              {tab === "trends" && <TrendsPanel mode={mode} brandId={bid} rev={rev} />}
              {tab === "opportunities" && <OpportunitiesPanel mode={mode} brandId={bid} rev={rev} />}
              {tab === "creative" && <CreativePanel mode={mode} brandId={bid} rev={rev} />}
              {tab === "briefs" && <BriefsPanel mode={mode} brandId={bid} rev={rev} canWrite={canWrite} onChanged={bump} />}
            </div>
          </>
        )}
      </div>
    </>
  );
}
