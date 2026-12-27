"use client";

/**
 * Mission 40 recovery PA: deterministic, explainable insights over the brand's own research: trends (two windows,
 * insufficient history reported as such), opportunities (every score component shown; the own-coverage gap is "not
 * reported" without an own-property source), creative references (patterns only) and the daily brief (sections
 * with evidence, a person reviews it). No model and no network: the formulas are shown next to the numbers.
 */
import { useCallback, useEffect, useState } from "react";
import type { BriefOut, CreativeReferenceReport, OpportunityReport, TrendReport, TrendSignalOut } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { sandboxApi } from "../../lib/sandbox-client";
import { useSandbox } from "../../lib/use-sandbox";
import { formatUtc, humanize } from "../../lib/format";
import { briefSections, num, pct, records, str, type BriefSection } from "../../lib/intelligence";
import { errText, newKey } from "../forms/shared";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, LoadingState, Notice, StatusBadge } from "../ui/primitives";
import { SeasonMark, useSeasons } from "../m45/Season";

function useReload(rev: number, refresh: () => void) {
  useEffect(() => {
    if (rev > 0) refresh();
  }, [rev, refresh]);
}

function Window({ value, onChange, options, label }: { value: number; onChange: (n: number) => void; options: number[]; label: string }) {
  return (
    <select className="select" aria-label={label} value={value} onChange={(e) => onChange(Number(e.target.value))}>
      {options.map((d) => (
        <option key={d} value={d}>{d}-day window</option>
      ))}
    </select>
  );
}

const DIRECTION_TONE: Record<string, string> = { new: "badge-info", rising: "badge-ok", falling: "badge-warn", steady: "badge-neutral", insufficient_history: "badge-neutral" };

export function TrendsPanel({ mode, brandId, rev }: { mode: ApiMode; brandId: string; rev: number }) {
  const [days, setDays] = useState(7);
  const loader = useCallback(() => sandboxApi.trendReport(brandId, days), [brandId, days]);
  const { state, refresh } = useSandbox<TrendReport>(mode, loader);
  const sigLoader = useCallback(() => sandboxApi.intelligenceTrends(brandId), [brandId]);
  const sig = useSandbox<TrendSignalOut[]>(mode, sigLoader);
  useReload(rev, refresh);
  useReload(rev, sig.refresh);
  const t = state.data;
  const seasons = useSeasons(mode, brandId, (t?.topics ?? []).map((x) => x.label));
  return (
    <div className="stack" data-testid="trends-panel">
      <section className="card">
        <div className="card-head">
          <div>
            <h2>Topic trends {t?.topics.some((x) => x.synthetic) && <SyntheticLabel />}</h2>
            <p>Current {days} days vs the previous {days} days; a topic needs {t?.min_items ?? 3} items in a window.</p>
            {t?.formula && <details className="small muted"><summary>How is this calculated?</summary><code>{t.formula}</code></details>}
          </div>
          <Window value={days} onChange={setDays} options={[7, 14, 30]} label="Trend window" />
        </div>
        <div className="card-body stack">
          {state.status === "loading" && <LoadingState label="Computing trends" rows={1} />}
          {state.status === "error" && <Notice tone="bad">Trends unavailable: {state.error?.message}</Notice>}
          {t && t.status === "INSUFFICIENT_HISTORY" && (
            <Notice tone="warn">
              Insufficient history: {t.history_days} days collected, {t.required_history_days} needed to compare two windows. Counts are shown; no direction or confidence is claimed.
            </Notice>
          )}
          {t && t.topics.length === 0 && <EmptyState icon="activity" title="No topic reaches the minimum in either window." />}
          {t && t.topics.length > 0 && (
            <div className="table-wrap">
              <table data-testid="trend-table">
                <thead>
                  <tr>
                    <th scope="col">Topic</th>
                    <th scope="col">Direction</th>
                    <th scope="col">Current</th>
                    <th scope="col">Previous</th>
                    <th scope="col">Sources / competitors</th>
                    <th scope="col">Confidence</th>
                  </tr>
                </thead>
                <tbody>
                  {t.topics.map((x) => (
                    <tr key={x.topic} data-testid="trend-row">
                      <td className="cell-title">{x.label} <SeasonMark seasons={seasons} subject={x.label} /></td>
                      <td><span className={`badge ${DIRECTION_TONE[x.direction] ?? "badge-neutral"}`}>{humanize(x.direction)}</span></td>
                      <td>{x.current_count}</td>
                      <td>{x.previous_count ?? <span className="muted">not reported</span>}</td>
                      <td>{x.sources} / {x.competitors}</td>
                      <td title={x.components ? `volume ${x.components.volume} + growth ${x.components.growth} + sources ${x.components.source_breadth} + competitors ${x.components.competitor_breadth}` : "not computed"}>
                        {x.confidence == null ? <span className="muted">not computed</span> : pct(x.confidence)}
                      </td>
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
            <h2>Active signals</h2>
            <p>Written by &quot;Run analysis&quot; (they replace that analyser&apos;s previous active signals; acknowledged ones are kept).</p>
          </div>
        </div>
        {(sig.state.data ?? []).length === 0 ? (
          <EmptyState icon="zap" title="No active signal. Run the analysis to compute them." />
        ) : (
          <ul className="list" data-testid="signal-list">
            {(sig.state.data ?? []).map((s) => (
              <li key={s.signal_id} className="list-row">
                <span className={`badge ${s.signal_type === "opportunity" ? "badge-accent" : "badge-info"}`}>{humanize(s.signal_type)}</span>
                <div className="grow">
                  <div className="list-title">{s.title} {s.synthetic && <SyntheticLabel />}</div>
                  <div className="list-sub">{s.description}</div>
                </div>
                <span className="small muted">{pct(s.confidence)} · expires {formatUtc(s.expires_at ?? null)}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

export function OpportunitiesPanel({ mode, brandId, rev }: { mode: ApiMode; brandId: string; rev: number }) {
  const [days, setDays] = useState(14);
  const loader = useCallback(() => sandboxApi.opportunities(brandId, days), [brandId, days]);
  const { state, refresh } = useSandbox<OpportunityReport>(mode, loader);
  useReload(rev, refresh);
  const o = state.data;
  const seasons = useSeasons(mode, brandId, (o?.opportunities ?? []).map((x) => x.label));
  return (
    <section className="card" data-testid="opportunities-panel">
      <div className="card-head">
        <div>
          <h2>Content opportunities {o?.opportunities.some((x) => x.synthetic) && <SyntheticLabel />}</h2>
          <p>Topics others cover, scored by how much evidence there is, how many competitors cover it, how recent it is, and what your brand has not covered yet.</p>
          {o?.formula && <details className="small muted"><summary>How is this calculated?</summary><code>{o.formula}</code></details>}
        </div>
        <Window value={days} onChange={setDays} options={[7, 14, 30, 60]} label="Opportunity window" />
      </div>
      <div className="card-body stack">
        {state.status === "loading" && <LoadingState label="Scoring opportunities" rows={1} />}
        {state.status === "error" && <Notice tone="bad">Opportunities unavailable: {state.error?.message}</Notice>}
        {o && o.own_coverage_basis === "not_reported" && (
          <Notice tone="warn">The brand&apos;s own coverage is not reported: register its own channel as a source with the &quot;own property&quot; basis to score the gap. Scores below exclude the gap component.</Notice>
        )}
        {o && o.opportunities.length === 0 && <EmptyState icon="search" title="No third-party research in this window." />}
        {o && o.opportunities.length > 0 && (
          <div className="stack" data-testid="opportunity-list">
            {o.opportunities.map((x) => (
              <div key={x.topic} className="card card-pad" data-testid="opportunity">
                <div className="row" style={{ justifyContent: "space-between" }}>
                  <span><strong>{x.label}</strong> <SeasonMark seasons={seasons} subject={x.label} /></span>
                  <span className="pill accent">score {x.score.toFixed(2)}</span>
                </div>
                <div className="meter mt-1" aria-hidden="true"><span style={{ width: `${Math.min(1, x.score) * 100}%` }} /></div>
                <p className="small mt-1">{x.rationale}</p>
                <div className="chip-row small">
                  <span className="pill">evidence {x.components.evidence}</span>
                  <span className="pill">competitors {x.components.competitor_coverage}</span>
                  <span className="pill">recency {x.components.recency}</span>
                  <span className="pill">gap {x.components.gap ?? "not reported"}</span>
                  <span className="pill">{x.external_count} external · own {x.own_count ?? "not reported"}</span>
                  {x.competitors.length > 0 && <span className="pill">{x.competitors.join(", ")}</span>}
                  <span className="pill">latest {formatUtc(x.latest_published_at)}</span>
                </div>
                <p className="muted small mt-1">{x.evidence_item_ids.length} evidence items · plan an original explainer; never reuse third-party text.</p>
              </div>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}

export function CreativePanel({ mode, brandId, rev }: { mode: ApiMode; brandId: string; rev: number }) {
  const [days, setDays] = useState(28);
  const loader = useCallback(() => sandboxApi.creativeReferences(brandId, days), [brandId, days]);
  const { state, refresh } = useSandbox<CreativeReferenceReport>(mode, loader);
  useReload(rev, refresh);
  const c = state.data;
  return (
    <section className="card" data-testid="creative-panel">
      <div className="card-head">
        <div>
          <h2>Creative references</h2>
          <p>Format, length, structure, hook and CTA patterns seen in the research ({c?.item_count ?? 0} items). Patterns only: reference use, never copied.</p>
        </div>
        <Window value={days} onChange={setDays} options={[14, 28, 56, 90]} label="Reference window" />
      </div>
      {state.status === "loading" ? (
        <LoadingState label="Loading references" rows={1} />
      ) : !c || c.formats.length === 0 ? (
        <EmptyState icon="layers" title="No format recorded in this window." />
      ) : (
        <div className="table-wrap">
          <table data-testid="creative-table">
            <thead>
              <tr>
                <th scope="col">Format</th>
                <th scope="col">Items</th>
                <th scope="col">Competitors</th>
                <th scope="col">Median length</th>
                <th scope="col">Hooks</th>
                <th scope="col">Calls to action</th>
              </tr>
            </thead>
            <tbody>
              {c.formats.map((f) => (
                <tr key={f.format}>
                  <td className="cell-title">{humanize(f.format)} {f.synthetic && <SyntheticLabel />}</td>
                  <td>{f.count}</td>
                  <td>{f.competitor_count}</td>
                  <td className="small">
                    {[
                      f.median_duration_seconds != null ? `${f.median_duration_seconds}s` : null,
                      f.median_chapters != null ? `${f.median_chapters} chapters` : null,
                      f.median_slides != null ? `${f.median_slides} slides` : null,
                      f.median_reading_minutes != null ? `${f.median_reading_minutes} min read` : null,
                    ].filter(Boolean).join(" · ") || "not reported"}
                  </td>
                  <td className="small">{f.hook_patterns.map((h) => `${humanize(h.pattern)} ${h.count}`).join(", ") || "—"}</td>
                  <td className="small">{f.cta_kinds.map((k) => `${humanize(k.kind)} ${k.count}`).join(", ") || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function SectionBody({ s }: { s: BriefSection }) {
  const c = s.content as Record<string, unknown> | unknown[] | null;
  if (s.key === "new_since_last_brief" && c && !Array.isArray(c)) {
    return (
      <>
        <p className="small">{num(c.count) ?? 0} new items since {formatUtc(str(c.since))}.</p>
        <ul className="small">
          {records(c.items).map((i) => (
            <li key={String(i.item_id)}>{humanize(str(i.item_type))} · {str(i.title)} <span className="muted">({str(i.source_name) ?? "direct entry"})</span></li>
          ))}
        </ul>
      </>
    );
  }
  if (s.key === "competitor_moves" && Array.isArray(c)) {
    return (
      <ul className="small">
        {records(c).map((m) => (
          <li key={String(m.competitor_id)}>
            <strong>{str(m.name)}</strong>: {num(m.new_items)} new · {records(m.formats).map((f) => `${humanize(str(f.format))} ${num(f.count)}`).join(", ")} · {records(m.topics).map((t) => str(t.label)).join(", ")}
          </li>
        ))}
      </ul>
    );
  }
  if (s.key === "trends" && c && !Array.isArray(c)) {
    return (
      <ul className="small">
        {records(c.topics).map((t) => (
          <li key={String(t.topic)}>{str(t.label)}: {humanize(str(t.direction))} ({num(t.current_count)} now, {num(t.previous_count) ?? "not reported"} before)</li>
        ))}
      </ul>
    );
  }
  if (s.key === "opportunities" && c && !Array.isArray(c)) {
    return (
      <ul className="small">
        {records(c.items).map((o) => (
          <li key={String(o.topic)}>{str(o.label)}: score {num(o.score)} · {str(o.rationale)}</li>
        ))}
      </ul>
    );
  }
  if (s.key === "creative_references" && c && !Array.isArray(c)) {
    return (
      <ul className="small">
        {records(c.formats).map((f) => (
          <li key={String(f.format)}>{humanize(str(f.format))}: {num(f.count)} items{num(f.median_duration_seconds) != null ? `, median ${num(f.median_duration_seconds)}s` : ""}</li>
        ))}
      </ul>
    );
  }
  if (s.key === "data_gaps" && c && !Array.isArray(c)) {
    return (
      <ul className="small">
        {records(c.freshness).map((f) => (
          <li key={String(f.freshness)}>{humanize(str(f.freshness))}: {num(f.count)} sources</li>
        ))}
        <li>{num(c.quarantined_new_items) ?? 0} new items quarantined (instruction-like text)</li>
        {records(c.failed_runs).map((r) => (
          <li key={String(r.collection_id)}>Failed run: {str(r.error_code) ?? "error not reported"}</li>
        ))}
        {records(c.gaps).map((g) => (
          <li key={String(g.source_id)}>Needs attention: {str(g.name)} ({humanize(str(g.freshness))})</li>
        ))}
      </ul>
    );
  }
  return <p className="muted small">No structured content.</p>;
}

function BriefCard({ brandId, b, canReview, onChanged }: { brandId: string; b: BriefOut; canReview: string | null; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const review = async (decision: "reviewed" | "rejected") => {
    setBusy(true);
    setErr(null);
    try {
      await sandboxApi.reviewBrief(brandId, b.brief_id, { decision, note: "" }, newKey());
      onChanged();
    } catch (e) {
      setErr(errText(e));
    } finally {
      setBusy(false);
    }
  };
  const sections = briefSections(b);
  return (
    <section className="card" data-testid="brief-card">
      <div className="card-head">
        <div>
          <h2>{b.title} {b.synthetic && <SyntheticLabel />}</h2>
          <p>{b.summary}</p>
        </div>
        <div className="row">
          <StatusBadge value={b.status} />
          <span className="small muted">{formatUtc(b.generated_at ?? b.created_at)}</span>
        </div>
      </div>
      <div className="card-body stack">
        {sections.length === 0 && <p className="muted small">This brief has no structured sections (generated before the deterministic analyser).</p>}
        <div className="grid grid-2">
          {sections.map((s) => (
            <div key={s.key} className="card card-pad" data-testid="brief-section">
              <div className="row" style={{ justifyContent: "space-between" }}>
                <strong>{s.title}</strong>
                <span className={`badge ${s.status === "ok" ? "badge-ok" : "badge-neutral"}`}>{s.status === "ok" ? `${s.evidence_item_ids.length} evidence` : "no data"}</span>
              </div>
              {s.note && <p className="muted small">{s.note}</p>}
              <SectionBody s={s} />
            </div>
          ))}
        </div>
        {b.status === "generated" && (
          <div className="btn-row">
            <button type="button" className="btn btn-success btn-sm" disabled={!!canReview || busy} onClick={() => review("reviewed")} data-testid="brief-review">
              <Icon name="check" size={13} /> Mark reviewed
            </button>
            <button type="button" className="btn btn-ghost btn-sm" disabled={!!canReview || busy} onClick={() => review("rejected")}>Reject</button>
            {canReview && <span className="muted small">{canReview}</span>}
          </div>
        )}
        {b.requested_by ? (
          <p className="muted small" data-testid="brief-requested-by">
            Requested by {b.requested_by}{b.status === "generated" ? ": someone else with write access reviews or rejects it (separation of duties)" : ""}.
          </p>
        ) : null}
        {b.reviewed_by && <p className="muted small">Reviewed by {b.reviewed_by} at {formatUtc(b.reviewed_at ?? null)}.</p>}
        {err && <Notice tone="bad">Review refused: {err}</Notice>}
      </div>
    </section>
  );
}

export function BriefsPanel({ mode, brandId, rev, canWrite, onChanged }: { mode: ApiMode; brandId: string; rev: number; canWrite: string | null; onChanged: () => void }) {
  const loader = useCallback(() => sandboxApi.intelligenceBriefs(brandId), [brandId]);
  const { state, refresh } = useSandbox<BriefOut[]>(mode, loader);
  useReload(rev, refresh);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const generate = async () => {
    setBusy(true);
    setErr(null);
    try {
      await sandboxApi.generateBrief(brandId, { brief_type: "daily", title: `Daily intelligence brief ${new Date().toISOString().slice(0, 10)}` }, newKey());
      refresh();
      onChanged();
    } catch (e) {
      setErr(errText(e));
    } finally {
      setBusy(false);
    }
  };
  const briefs = state.data ?? [];
  return (
    <div className="stack" data-testid="briefs-panel">
      <div className="row">
        <button type="button" className="btn btn-primary" disabled={!!canWrite || busy} onClick={generate} data-testid="generate-brief">
          <Icon name="receipt" size={14} /> {busy ? "Generating…" : "Generate daily brief"}
        </button>
        <span className="muted small">Deterministic sections with evidence item ids; stays &quot;generated&quot; until a person reviews it.</span>
      </div>
      {canWrite && <p className="muted small">{canWrite}</p>}
      {err && <Notice tone="bad">Brief refused: {err}</Notice>}
      {state.status === "loading" ? (
        <LoadingState label="Loading briefs" rows={1} />
      ) : briefs.length === 0 ? (
        <EmptyState icon="receipt" title="No brief generated for this brand yet." />
      ) : (
        briefs.slice(0, 5).map((b) => <BriefCard key={b.brief_id} brandId={brandId} b={b} canReview={canWrite} onChanged={() => { refresh(); onChanged(); }} />)
      )}
    </div>
  );
}
