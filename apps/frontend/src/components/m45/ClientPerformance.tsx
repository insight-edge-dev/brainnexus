"use client";

/**
 * How a client's content did (Mission 45): what was made and how it ended in the chosen days, channel by channel, what
 * published pieces led to, and the reports a second person approved. Figures of the platforms appear when a channel reports
 * them; until then the page says so. Entering figures by hand is kept apart, folded, for the people who may do it.
 */
import Link from "next/link";
import { useCallback, useState } from "react";
import type { BrandList, ChannelNow, CommandOverviewOut, PortalMe } from "../../contracts/generated";
import { bucketLabel, commandApi, platformName, shareChange, testNote } from "../../lib/command";
import type { ApiMode } from "../../lib/mode";
import { sandboxApi } from "../../lib/sandbox-client";
import { changeOf } from "../../lib/trend";
import { pollMs, usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { useChosen, usePeriod } from "../../lib/view-choice";
import { SectionGate } from "../m41/common";
import { JourneyResults } from "../m44/JourneyResults";
import { useShellStatus } from "../shell/ShellStatus";
import { DataTable, type Column } from "../ui/kit";
import { LoadingState, PageHeader } from "../ui/primitives";
import { Headline, TrendChart } from "../ui/surface";
import { AnalyticsView } from "../views/AnalyticsView";
import { STUCK, listHref } from "./CommandHome";
import { ChannelFigures } from "./ChannelFigures";
import { LookBacks } from "./LookBacks";
import { ScopeBar } from "./ScopeBar";

const LIVE = "connected-sandbox" as const;

export function ClientPerformance({ me }: { me: PortalMe }) {
  const readOnly = me.client_role === "client_viewer";
  const [days] = usePeriod();
  const [chosen] = useChosen();
  const picked = me.brand_id ? null : chosen.brand;
  const brands = useSandbox<BrandList>(LIVE, sandboxApi.brands);
  const [byHand, setByHand] = useState(false);
  const r = useSandbox<CommandOverviewOut>(LIVE, useCallback(() => commandApi.overview({ days, brand_id: picked }), [days, picked]));
  usePoll(r.poll, pollMs(false), !!r.state.data);
  const list = brands.state.data?.items ?? [];
  const brand = me.brand_id ?? picked ?? (list.length === 1 ? list[0].brand_id : null);
  const name = list.find((b) => b.brand_id === brand)?.name;
  const span = days === 1 ? "24 hours" : `${days} days`;
  const href = (o: { status?: string[]; platform?: string }) => listHref({ ...o, brand: picked });
  const columns: Column<ChannelNow>[] = [
    { id: "platform", head: "Channel", cell: (c) => <Link className="cell-title" href={href({ platform: c.platform })}>{platformName(c.platform)}</Link> },
    { id: "made", head: "Made", num: true, cell: (c) => c.made },
    { id: "active", head: "In production", num: true, cell: (c) => c.active },
    { id: "stuck", head: "Stopped", num: true, cell: (c) => c.stuck },
  ];
  return (
    <div className="stack" data-testid="client-performance">
      <PageHeader eyebrow={name ?? "Your brands"} title="Performance" subtitle="What was made for you, how it ended and what it led to." actions={<ScopeBar mode={LIVE} admin={false} />} />
      <SectionGate state={r.state} retry={r.retry} what="Performance" testId="performance-state" rows={3}>
        {(d) => (
          <>
            <div className="grid headline">
              <Headline testId="figure-made" label="Made for you" value={String(d.made.value)} trend={changeOf(d.made.value, d.made.before)} note={testNote(d.made.test_fixture)} series={d.made.series} href={href({})} />
              <Headline testId="figure-health" label="Finished without a problem" value={d.health.value === null ? null : `${d.health.value} %`} trend={shareChange(d.health.value, d.health.before)} note={d.health.ended ? `${d.health.good} of ${d.health.ended}` : "no piece has ended in this period"} href={href({ status: STUCK })} />
              <Headline testId="figure-reach" label="Reach" value={d.reach.value === null ? null : d.reach.value.toLocaleString("en")} trend={changeOf(d.reach.value, d.reach.before)} note={d.reach.value === null ? d.reach.reason : undefined} />
            </div>
            <div className="grid grid-main">
              <section className="card" aria-labelledby="trend-h" data-testid="made-trend">
                <div className="card-head"><div><h2 id="trend-h">Delivery over time</h2><p>Pieces made in the last {span}, beside the {span} before</p></div></div>
                <div className="card-body"><TrendChart label="Pieces made" unit="pieces" now={d.made.series} before={d.made.series_before} days={d.buckets.map((b) => bucketLabel(b, d.bucket))} step={d.bucket === "hour" ? "Hour" : "Day"} /></div>
              </section>
              <section className="card" aria-labelledby="channels-h">
                <div className="card-head"><div><h2 id="channels-h">By channel</h2><p>Made in the last {span}; the other figures as they stand now</p></div></div>
                <DataTable caption="Pieces by channel" columns={columns} rows={d.channels.filter((c) => c.accounts || c.made || c.active || c.stuck)} rowKey={(c) => c.platform} none={<p className="muted">No channel is set up and nothing was made in this period.</p>} testId="performance-channels" />
              </section>
            </div>
          </>
        )}
      </SectionGate>
      {brand && !readOnly ? <ChannelFigures key={`figures-${brand}`} mode={LIVE} brandId={brand} /> : null}
      {brand ? <JourneyResults key={brand} brandId={brand} /> : brands.state.data ? <p className="card card-pad muted" data-testid="performance-brand">Choose a brand above to see the clicks and results of its published pieces.</p> : null}
      {brand && !readOnly ? <LookBacks key={`look-back-${brand}`} brandId={brand} /> : null}
      <p className="small muted">Reports that were approved for you stand under <Link href="/cockpit">Reports</Link>.</p>
      {readOnly ? null : (
        <details className="card fold" data-testid="performance-by-hand" onToggle={(e) => e.currentTarget.open && setByHand(true)}>
          <summary>Enter figures by hand, and earlier reports</summary>
          {byHand ? <div className="card-body"><AnalyticsView mode={LIVE} part /></div> : null}
        </details>
      )}
    </div>
  );
}

/** A client's own people get their own page; everybody else the page of the analysts. */
export function PerformanceEntry({ mode }: { mode: ApiMode }) {
  const { portal } = useShellStatus();
  if (mode === LIVE && (portal.status === "loading" || portal.status === "idle")) return <LoadingState label="Loading…" rows={3} />;
  return mode === LIVE && portal.data?.portal === "client" ? <ClientPerformance me={portal.data} /> : <AnalyticsView mode={mode} />;
}
