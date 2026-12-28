"use client";

/**
 * Workspace → Analytics → YouTube channel analytics (Mission 39 lane G; sandbox, pre-T00).
 * GET /youtube/connections?brand_id (channel picker) · GET /youtube/accounts/{id}/analytics/snapshots ·
 * GET …/analytics/compare and …/analytics/proposals (two adjacent periods) · POST …/analytics/ingest {start, end} and
 * POST …/analytics/reach (publisher / brand_editor; mock Google APIs in this build, so snapshots are synthetic).
 * A missing metric is "not reported", never 0. Proposals are PROPOSED only (applied: false, human approval required).
 */
import { useCallback, useId, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import { PUBLISH_ROLES, YT_METRIC_LABEL, comparePeriods, figureAge, youtubeApi, type YouTubeSnapshotView } from "../../lib/publishing-client";
import { formatInt, humanize } from "../../lib/format";
import { NOT_REPORTED } from "../../lib/reported";
import { roleBlock } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { PiecePerformance } from "../m45/PiecePerformance";
import { WeeklyCourse } from "../m45/WeeklyCourse";
import { AppName } from "../shell/Look";
import { EmptyState, Notice } from "../ui/primitives";
import { SectionState } from "../ui/resource";
import { ActionStatus, RoleNote, useAction, type WorkspaceScope } from "../m37/common";

function avail<T>(p: Promise<T>) {
  return p.then((data) => ({ available: true as const, data }));
}

/** A metric value as reported; null/absent → not reported. Ratios (CTR) as a percentage. */
export function metricText(key: string, v: unknown): string {
  if (typeof v !== "number" || !Number.isFinite(v)) return NOT_REPORTED;
  if (key.endsWith("_ctr")) return `${(v * 100).toFixed(2)}%`;
  return Number.isInteger(v) ? formatInt(v) : v.toFixed(1);
}

export function deltaText(delta: number | null | undefined, pct: number | null | undefined): string {
  if (typeof delta !== "number" || !Number.isFinite(delta)) return NOT_REPORTED;
  const sign = delta > 0 ? "+" : "";
  const p = typeof pct === "number" && Number.isFinite(pct) ? ` (${pct > 0 ? "+" : ""}${pct.toFixed(1)}%)` : "";
  return `${sign}${Number.isInteger(delta) ? formatInt(delta) : delta.toFixed(1)}${p}`;
}

const ANALYST = { anyOf: PUBLISH_ROLES.ytAnalyst, what: "Ingesting YouTube analytics" };
const PERIODS = [7, 28, 90] as const;

export function YouTubeAnalyticsPanel({ mode, scope, brandId }: { mode: ApiMode; scope: WorkspaceScope; brandId: string }) {
  const id = useId();
  const loadConns = useCallback(() => avail(youtubeApi.connections(brandId)), [brandId]);
  const conns = useSandbox(scope.tenantParam ? "offline-demo" : mode, loadConns);
  const [account, setAccount] = useState("");
  const [days, setDays] = useState<number>(28);
  if (scope.tenantParam) return null;
  return (
    <section className="card mt-2" aria-labelledby="yta-h" data-testid="yt-analytics">
      <div className="card-head">
        <div>
          <h2 id="yta-h">YouTube channel analytics</h2>
          <p>Figures as YouTube reports them. While publishing is off they come from a stand-in and are marked test data. Comparisons only make proposals; a person decides.</p>
        </div>
      </div>
      <div className="card-body stack">
        <SectionState state={conns.state} retry={conns.retry} what="YouTube connections" contract="GET /sandbox/v1/youtube/connections" testId="yta-conns-state">
          {(c) => {
            if (c.items.length === 0)
              return (
                <EmptyState title="No connected YouTube channel" testId="yta-empty">
                  Connect a channel in the Channel connections tab; analytics are read per connected account.
                </EmptyState>
              );
            const sel = c.items.find((x) => x.account_id === account) ?? c.items[0];
            return (
              <>
                <div className="toolbar" role="group" aria-label="Channel and period">
                  <div className="field">
                    <label htmlFor={`${id}-a`}>Channel</label>
                    <select id={`${id}-a`} className="select" data-testid="yta-account" value={sel.account_id} onChange={(e) => setAccount(e.target.value)}>
                      {c.items.map((x) => (
                        <option key={x.account_id} value={x.account_id}>
                          {x.channel_title ?? x.youtube_channel_id} ({x.account_id}){x.status !== "connected" ? ` · ${x.status}` : ""}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="field">
                    <label htmlFor={`${id}-p`}>Compare periods of</label>
                    <select id={`${id}-p`} className="select" data-testid="yta-days" value={String(days)} onChange={(e) => setDays(Number(e.target.value))}>
                      {PERIODS.map((d) => (
                        <option key={d} value={d}>
                          {d} days
                        </option>
                      ))}
                    </select>
                  </div>
                </div>
                <PiecePerformance key={sel.account_id} mode={mode} accountId={sel.account_id} roles={scope.roles} />
                <AccountAnalytics key={`${sel.account_id}-${days}`} mode={mode} scope={scope} accountId={sel.account_id} days={days} />
              </>
            );
          }}
        </SectionState>
      </div>
    </section>
  );
}

function AccountAnalytics({ mode, scope, accountId, days }: { mode: ApiMode; scope: WorkspaceScope; accountId: string; days: number }) {
  const [periods] = useState(() => comparePeriods(days));
  const loadCmp = useCallback(() => avail(youtubeApi.compare(accountId, periods)), [accountId, periods]);
  const cmp = useSandbox(mode, loadCmp);
  const loadProp = useCallback(() => avail(youtubeApi.proposals(accountId, periods)), [accountId, periods]);
  const prop = useSandbox(mode, loadProp);
  const loadSnap = useCallback(() => avail(youtubeApi.snapshots(accountId, 500)), [accountId]);
  const snaps = useSandbox(mode, loadSnap);
  const act = useAction();
  const block = roleBlock(scope.roles, ANALYST);
  const refresh = () => {
    cmp.refresh();
    prop.refresh();
    snaps.refresh();
  };
  return (
    <div className="stack" data-testid="yta-account-panel" data-account={accountId}>
      <p className="small muted" data-testid="yta-periods">
        Current {periods.current_start} → {periods.current_end} · previous {periods.previous_start} → {periods.previous_end} (UTC dates)
      </p>
      <div className="btn-row">
        <button
          type="button"
          className="btn btn-sm"
          data-testid="yta-ingest"
          disabled={!!block || act.busy}
          onClick={() =>
            void act
              .run(async () => {
                const a = await youtubeApi.ingest(accountId, { start: periods.current_start, end: periods.current_end });
                const b = await youtubeApi.ingest(accountId, { start: periods.previous_start, end: periods.previous_end });
                return `The figures of both periods are stored${a.synthetic && b.synthetic ? " (test data)" : ""}.`;
              })
              .then(refresh)
          }
        >
          Ingest both periods
        </button>
        <button
          type="button"
          className="btn btn-sm"
          data-testid="yta-reach"
          disabled={!!block || act.busy}
          onClick={() =>
            void act
              .run(async () => {
                const r = await youtubeApi.reach(accountId);
                return `Reach report: job ${r.job_created ? "created" : "already exists"}, ${r.reports} report(s), ${r.snapshots.length} snapshot(s)${r.note ? ` · ${r.note}` : ""}.`;
              })
              .then(refresh)
          }
        >
          Ingest reach (Reporting API)
        </button>
      </div>
      <RoleNote reason={block} testId="yta-role-note" />
      <ActionStatus a={act} testId="yta-action" />
      <SectionState state={cmp.state} retry={cmp.retry} what="Period comparison" contract="GET /sandbox/v1/youtube/accounts/{account_id}/analytics/compare" testId="yta-compare-state">
        {(d) => (
          <div className="stack">
            <p className="small" data-testid="yta-compare-coverage">
              Current period {d.current_figures ? figureAge(d.current_figures) : "has no snapshot (not reported)"} · previous period {d.previous_figures ? figureAge(d.previous_figures) : "has no snapshot (not reported)"}
              {d.synthetic ? <span className="badge badge-warn"> test data</span> : null}
            </p>
            <div className="table-wrap">
              <table data-testid="yta-compare">
                <caption className="sr-only">Metrics, current versus previous period</caption>
                <thead>
                  <tr>
                    <th scope="col">Metric</th>
                    <th scope="col" className="num">Current</th>
                    <th scope="col" className="num">Previous</th>
                    <th scope="col" className="num">Change</th>
                  </tr>
                </thead>
                <tbody>
                  {d.metrics.map((m) => (
                    <tr key={m.metric} data-testid="yta-metric" data-metric={m.metric}>
                      <th scope="row">{YT_METRIC_LABEL[m.metric] ?? humanize(m.metric)}</th>
                      <td className="num" data-testid="yta-current">
                        {metricText(m.metric, m.current)}
                      </td>
                      <td className="num" data-testid="yta-previous">
                        {metricText(m.metric, m.previous)}
                      </td>
                      <td className="num" data-testid="yta-delta">
                        {deltaText(m.delta, m.delta_pct)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </SectionState>
      <SectionState state={prop.state} retry={prop.retry} what="Proposals" contract="GET /sandbox/v1/youtube/accounts/{account_id}/analytics/proposals" testId="yta-proposals-state">
        {(p) => (
          <div className="stack" data-testid="yta-proposals">
            <Notice tone="info">
              <strong>PROPOSED only.</strong> Nothing is applied automatically (applied: {String(p.applied)}); every proposal needs a human decision. {p.note}
            </Notice>
            {p.proposals.length === 0 ? (
              <p className="small muted" data-testid="yta-proposals-empty">
                No proposal for these periods.
              </p>
            ) : (
              <ul className="list">
                {p.proposals.map((x, i) => (
                  <li key={`${x.kind}-${i}`} className="list-row" data-testid="yta-proposal">
                    <span>
                      <span className="badge badge-accent">PROPOSED</span> <strong>{humanize(x.kind)}</strong> · {YT_METRIC_LABEL[x.metric] ?? x.metric}: {x.proposal}
                    </span>
                  </li>
                ))}
              </ul>
            )}
            {p.not_reported.length ? (
              <p className="small muted" data-testid="yta-not-reported">
                Not reported for these periods: {p.not_reported.map((m) => YT_METRIC_LABEL[m] ?? m).join(", ")}.
              </p>
            ) : null}
          </div>
        )}
      </SectionState>
      <SectionState state={snaps.state} retry={snaps.retry} what="Snapshots" contract="GET /sandbox/v1/youtube/accounts/{account_id}/analytics/snapshots" testId="yta-snapshots-state">
        {(s) => (
          <>
            <WeeklyCourse accountId={accountId} items={s.items} block={block} onDone={refresh} />
            <Snapshots items={s.items.slice(0, 20)} />
          </>
        )}
      </SectionState>
    </div>
  );
}

function Snapshots({ items }: { items: YouTubeSnapshotView[] }) {
  if (items.length === 0)
    return (
      <p className="small muted" data-testid="yta-snapshots-empty">
        No snapshots stored for this channel yet.
      </p>
    );
  return (
    <details data-testid="yta-snapshots">
      <summary>Stored snapshots ({items.length})</summary>
      <ul className="list">
        {items.map((s) => (
          <li key={s.snapshot_id} className="list-row" data-testid="yta-snapshot" style={{ alignItems: "flex-start" }}>
            <span>
              <strong>
                {s.period_start} → {s.period_end}
              </strong>{" "}
              · {s.superseded ? "replaced by a newer answer" : figureAge(s)} · {s.level}
              {s.video_id ? ` ${s.title ? `“${s.title}”` : s.video_id}` : ""}{s.video_id && !s.job_id ? <> (not published by <AppName />)</> : null} · {humanize(s.source)}
              {s.synthetic ? <span className="badge badge-warn"> test data</span> : null}
              <span className="cell-sub">
                {Object.entries(s.metrics as Record<string, unknown>)
                  .map(([k, v]) => `${YT_METRIC_LABEL[k] ?? k}: ${metricText(k, v)}`)
                  .join(" · ")}
              </span>
            </span>
          </li>
        ))}
      </ul>
    </details>
  );
}
