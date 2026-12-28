"use client";

/**
 * The start page of a client's own portal (Mission 45): what is being made for them, what needs their decision, what
 * comes next, what came out and what it used of their credits. It is a page of its own, not the platform's overview with
 * parts taken away: it reads only this organization and never names suppliers, their costs or their settings.
 */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback } from "react";
import type { CommandOverviewOut, ContentOverview, PortalMe, UsageOut } from "../../contracts/generated";
import { useCalendarWeek } from "../../lib/calendar-week";
import { bucketLabel, commandApi, shareChange, testNote } from "../../lib/command";
import { contentApi } from "../../lib/content-client";
import { formatInt } from "../../lib/format";
import { clientsApi, microcredits } from "../../lib/multiclient-client";
import { changeOf } from "../../lib/trend";
import { pollMs, usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { useChosen, usePeriod } from "../../lib/view-choice";
import { waitingLabel } from "../../lib/who-decides";
import { SectionGate } from "../m41/common";
import { ClientActivity } from "../m43/ClientActivity";
import { PageHeader } from "../ui/primitives";
import { Headline, PulseStrip, TrendChart, UniverseMap } from "../ui/surface";
import { MAKING, STUCK, channelsOf, listHref } from "./CommandHome";
import { ContentMode } from "./ContentMode";
import { ScopeBar } from "./ScopeBar";

const LIVE = "connected-sandbox" as const;
const loadContent = () => contentApi.overview(null);

/** What this month's work has set aside of the agreed credits. Without an agreed amount there is no bar and no percentage. */
function Credits({ tenant }: { tenant: string }) {
  const r = useSandbox<UsageOut>(LIVE, useCallback(() => clientsApi.usage(tenant), [tenant]));
  return (
    <section className="card" aria-labelledby="credits-h" data-testid="client-credits">
      <div className="card-head"><div><h2 id="credits-h">Your credits</h2><p>This month</p></div><Link className="btn btn-sm" href="/workspace?tab=usage">Details</Link></div>
      <SectionGate state={r.state} retry={r.retry} what="Credits" testId="client-credits-state" rows={1}>
        {(u) => {
          const of = u.credit_allocation_microcredits, used = u.reserved_ceiling_microcredits;
          const share = of ? Math.min(100, Math.round((100 * used) / of)) : null;
          return (
            <div className="card-body stack">
              <p style={{ margin: 0 }}><strong className="figure">{microcredits(used)}</strong> {of ? `of ${microcredits(of)} set aside for work` : "set aside for work; no monthly amount is agreed yet"}</p>
              {share === null ? null : <span className="meter" role="img" aria-label={`${share} percent of this month's credits`}><span style={{ width: `${share}%` }} /></span>}
            </div>
          );
        }}
      </SectionGate>
    </section>
  );
}

export function ClientHome({ me }: { me: PortalMe }) {
  const router = useRouter();
  const readOnly = me.client_role === "client_viewer";
  const [days] = usePeriod();
  const [chosen] = useChosen();
  const brand = me.brand_id ? null : chosen.brand;
  const r = useSandbox<CommandOverviewOut>(LIVE, useCallback(() => commandApi.overview({ days, brand_id: brand }), [days, brand]));
  const content = useSandbox<ContentOverview>(LIVE, loadContent);
  const week = useCalendarWeek(me.brand_id ?? brand, !readOnly); // an account that only reads has no calendar
  usePoll(r.poll, pollMs(false), !!r.state.data);
  const href = (status: string[], platform?: string) => listHref({ status, platform, brand });
  const span = days === 1 ? "24 hours" : `${days} days`;
  const out = content.state.data?.published_verified;
  const only = r.state.data?.brands.length === 1 ? r.state.data.brands[0].brand_name : null;
  const trend = (d: CommandOverviewOut) => (
    <section className="card" aria-labelledby="trend-h" data-testid="made-trend">
      <div className="card-head"><div><h2 id="trend-h">Delivery over time</h2><p>Pieces made in the last {span}, beside the {span} before</p></div></div>
      <div className="card-body"><TrendChart label="Pieces made" unit="pieces" now={d.made.series} before={d.made.series_before} days={d.buckets.map((b) => bucketLabel(b, d.bucket))} step={d.bucket === "hour" ? "Hour" : "Day"} /></div>
    </section>
  );
  const finished = (d: CommandOverviewOut) => {
    const change = shareChange(d.health.value, d.health.before);
    return (
      <section className="card card-pad" data-testid="client-quality">
        <h2>Finished without a problem</h2>
        <p style={{ margin: "6px 0 0" }}><strong className="figure">{d.health.value === null ? "—" : `${d.health.value} %`}</strong> <span className="muted">{d.health.value === null ? "no piece has ended in this period" : `${d.health.good} of ${d.health.ended}${change ? ` · ${change.text}` : ""}`}</span></p>
        {d.now.stuck ? <Link className="btn btn-sm" href={href(STUCK)} style={{ marginTop: 10 }}>See what stopped</Link> : null}
      </section>
    );
  };
  return (
    <div className="stack" data-testid="client-home" data-read-only={readOnly}>
      <PageHeader eyebrow={(brand ? chosen.brandName : null) ?? only ?? "Your brands"} title="Your content at a glance"
        subtitle={readOnly ? "What is being made, what is planned and what is out. You can read everything here; decisions are made by your team." : "What is being made, what waits for a decision, what is planned and what is out."}
        actions={<ScopeBar mode={LIVE} admin={false} />} />
      {readOnly ? null : <ContentMode tenant={null} />}
      <SectionGate state={r.state} retry={r.retry} what="Overview" testId="command-state" rows={3}>
        {(d) => (
          <>
            <div className="grid headline" data-testid="headline">
              <Headline testId="figure-made" label="Made for you" value={String(d.made.value)} trend={changeOf(d.made.value, d.made.before)} note={testNote(d.made.test_fixture)} series={d.made.series} href={href([])} />
              <Headline testId="figure-published" label="Published" value={out === undefined ? null : formatInt(out)} note={out === undefined ? "could not be read" : content.state.data?.live_publishing === "OFF" ? "since the start · publishing is switched off" : "since the start, confirmed by the channel"} href="/content/published" />
              <Headline testId="figure-reach" label="Reach" value={d.reach.value === null ? null : formatInt(d.reach.value)} trend={changeOf(d.reach.value, d.reach.before)} note={d.reach.value === null ? d.reach.reason : undefined} href="/analytics" />
            </div>
            <PulseStrip testId="pulse-strip" href={href(MAKING)} link="See the work" items={[
              { value: d.now.running + d.now.silent, label: "in production" }, { value: d.now.waiting, label: readOnly ? "with your team" : waitingLabel(d.deciding), warn: d.deciding.may_decide }, ...(week ? [{ value: week.entries, label: "in the calendar, next 7 days" }] : []), { value: d.now.scheduled, label: "planned for publishing" }, { value: d.now.stuck, label: "stopped", warn: true },
            ]} />
          </>
        )}
      </SectionGate>
      <ClientActivity readOnly={readOnly} week={week} deciding={r.state.data?.deciding ?? null}>
        {(a) => {
          const d = r.state.data;
          return (
            <>
              <div className="grid grid-main">
                <div className="stack">{a.review}{d ? trend(d) : null}{a.runs}{a.requests}</div>
                <div className="stack">{a.scheduled}{a.published}<Credits tenant={me.tenant_id} />{d ? finished(d) : null}</div>
              </div>
              {d ? <UniverseMap title="Your channels" subtitle="A light moves where something is being made" center="You" channels={channelsOf(d.channels)} onOpen={(id) => router.push(href([], id))} /> : null}
            </>
          );
        }}
      </ClientActivity>
    </div>
  );
}
