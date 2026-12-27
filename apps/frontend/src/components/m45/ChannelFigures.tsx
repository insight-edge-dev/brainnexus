"use client";

/**
 * /analytics: what the connected channels report for the last 7, 28 or 90 whole days, beside the same number of days before
 * (Mission 45; GET /youtube/connections and …/analytics/compare, POST …/analytics/ingest). Figures are stored per channel and
 * never added up. Without a stored answer for exactly these days nothing is shown in its place.
 */
import Link from "next/link";
import { useCallback, useState } from "react";
import type { YouTubeCompareView, YouTubeConnectionView } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { PUBLISH_ROLES, YT_METRIC_LABEL, comparePeriods, figureAge, youtubeApi } from "../../lib/publishing-client";
import { roleBlock } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { useActorRoles } from "../forms/shared";
import { ActionStatus, RoleNote, useAction } from "../m37/common";
import { deltaText, metricText } from "../m39/YouTubeAnalyticsPanel";
import { DataTable, type Column } from "../ui/kit";
import { SectionState } from "../ui/resource";

const DAYS = [7, 28, 90] as const;
const SHOWN = ["views", "estimated_minutes_watched", "likes", "subscribers_gained"];
type Row = { channel: YouTubeConnectionView; figures: YouTubeCompareView | null };

export function ChannelFigures({ mode, brandId }: { mode: ApiMode; brandId: string }) {
  const [days, setDays] = useState<(typeof DAYS)[number]>(28);
  const [today] = useState(() => new Date());
  const p = comparePeriods(days, today);
  const key = `${p.current_start}|${p.current_end}`;
  const load = useCallback(async () => {
    const periods = comparePeriods(days, today);
    const { items } = await youtubeApi.connections(brandId);
    // one channel that cannot be read must not hide the others
    const data = await Promise.all(items.map(async (channel): Promise<Row> => ({ channel, figures: await youtubeApi.compare(channel.account_id, periods).catch(() => null) })));
    return { available: true as const, data };
  }, [brandId, days, today]);
  const r = useSandbox(mode, load);
  const act = useAction();
  const block = roleBlock(useActorRoles(mode), { anyOf: PUBLISH_ROLES.ytAnalyst, what: "Fetching figures" });
  const rows = r.state.data?.data ?? [];
  const missing = rows.filter((x) => x.channel.status === "connected" && x.figures && (!x.figures.current || !x.figures.previous));
  const fetchMissing = () =>
    act
      .run(async () => {
        for (const { channel } of missing) {
          await youtubeApi.ingest(channel.account_id, { start: p.current_start, end: p.current_end });
          await youtubeApi.ingest(channel.account_id, { start: p.previous_start, end: p.previous_end });
        }
        return `The figures of ${missing.length} ${missing.length === 1 ? "channel" : "channels"} are stored.`;
      })
      .then(r.refresh);
  const columns: Column<Row>[] = [
    { id: "channel", head: "Channel", cell: ({ channel: c, figures: f }) => <span>{c.channel_title ?? c.youtube_channel_id} {f?.synthetic ? <span className="badge badge-warn">test data</span> : null}</span> },
    ...SHOWN.map((m): Column<Row> => ({
      id: m, head: YT_METRIC_LABEL[m], num: true, wide: m === "estimated_minutes_watched",
      cell: ({ figures: f }) => {
        const x = f?.current ? f.metrics.find((y) => y.metric === m) : undefined;
        return !f?.current ? "–" : <span>{metricText(m, x?.current)}{f.previous && x?.delta != null ? <span className="cell-sub" style={{ display: "block" }}>{deltaText(x.delta, x.delta_pct)}</span> : null}</span>;
      },
    })),
    { id: "age", head: "Figures", cell: ({ channel: c, figures: f }) => (!f ? "Could not be read" : f.current_figures ? figureAge(f.current_figures) : c.status === "connected" ? "Nobody has fetched these days yet" : "Not connected") },
  ];
  return (
    <section className="card" aria-labelledby="channel-figures-h" data-testid="channel-figures" data-days={days} data-period={key}>
      <div className="card-head">
        <div>
          <h2 id="channel-figures-h">What the channels report</h2>
          <p>{p.current_start} to {p.current_end}, with the change against the {days} days before. Every channel for itself, never added up.</p>
        </div>
        <div className="tabs" role="group" aria-label="Period of the figures">
          {DAYS.map((d) => (
            <button key={d} type="button" className="tab" aria-pressed={d === days} onClick={() => { act.reset(); setDays(d); }} data-testid={`figures-${d}`}>{d} days</button>
          ))}
        </div>
      </div>
      <div className="card-body stack">
        <SectionState state={r.state} retry={r.retry} what="Figures of the channels" contract="GET /sandbox/v1/youtube/connections" testId="channel-figures-state">
          {(v) => <DataTable caption={`Figures of the last ${days} days`} columns={columns} rows={v} rowKey={(x) => x.channel.account_id} none={<p data-testid="channel-figures-none">No YouTube channel is connected yet. <Link href="/workspace?tab=connections">Connect a channel</Link></p>} testId="channel-figures-table" />}
        </SectionState>
        {missing.length ? (
          <div className="btn-row">
            <button type="button" className="btn btn-sm" disabled={act.busy || !!block} onClick={() => void fetchMissing()} data-testid="channel-figures-fetch">{act.busy ? "Fetching…" : "Fetch missing figures"}</button>
          </div>
        ) : null}
        {missing.length ? <RoleNote reason={block} testId="channel-figures-role-note" /> : null}
        <ActionStatus a={act} testId="channel-figures-action" />
        <p className="small muted" style={{ margin: 0 }}>
          WhatsApp gives its figures only to people: enter them under <Link href="/platforms">Platforms &amp; Channels</Link>. Each video beside comparable ones stands under <Link href="/workspace?tab=analytics">figures of a channel</Link>.
        </p>
      </div>
    </section>
  );
}
