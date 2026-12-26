"use client";

/**
 * The overview of the owner and of the platform team (Mission 45), from GET /command-overview: what was made against the
 * days before, what runs and what is stuck now, what waits for a person, how every brand and every channel is doing. The
 * owner reads results first, the team reads work first. Every figure is counted from stored records; what nobody measures
 * says so with its reason.
 */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, type ReactNode } from "react";
import type { BrandNow, ChannelNow, CommandOverviewOut, WaitingDecision } from "../../contracts/generated";
import { contentApi, contentHref } from "../../lib/content-client";
import { bucketLabel, commandApi, countLine, platformName, shareChange, testNote } from "../../lib/command";
import { formatUtc, relativeTime } from "../../lib/format";
import { healthApi } from "../../lib/health-client";
import { pollMs, usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { useChosen, usePeriod } from "../../lib/view-choice";
import { changeOf } from "../../lib/trend";
import { SectionGate } from "../m41/common";
import { ContentOverviewPanel } from "../m41/ContentOverviewPanel";
import { PageHeader } from "../ui/primitives";
import { Headline, PriorityItem, PulseStrip, TrendChart, UniverseMap, type Channel } from "../ui/surface";
import { ScopeBar } from "./ScopeBar";

const LIVE = "connected-sandbox" as const;
const SHORT: Record<ChannelNow["platform"], string> = { youtube: "YT", instagram: "IG", x: "X", whatsapp: "WA", telegram: "TG", google: "G" };

/** Where a figure of the overview leads: the list of exactly those pieces. */
export const listHref = (q: { status?: string[]; platform?: string; tenant?: string | null; brand?: string | null }) => {
  const u = new URLSearchParams();
  if (q.tenant) u.set("client", q.tenant);
  if (q.brand) u.set("brand", q.brand);
  if (q.platform) u.set("platform", q.platform);
  for (const s of q.status ?? []) u.append("status", s);
  return `/content${u.size ? `?${u}` : ""}`;
};
export const MAKING = ["researching", "planning", "generating", "rendering", "quality_review"], STUCK = ["failed", "held"];

export const channelsOf = (list: ChannelNow[]): Channel[] => list.map((c) => ({
  id: c.platform, label: platformName(c.platform), short: SHORT[c.platform], active: c.active,
  tone: c.stuck ? "warn" : c.active ? "ok" : c.made || c.accounts ? "ok" : "off",
  note: countLine([[c.active, "running"], [c.stuck, "stopped"], [c.made, "made"]]) || (c.accounts ? "nothing running" : "no account"),
}));

const DECIDE: Record<string, { title: string; action: string }> = {
  awaiting_approval: { title: "Waits for your decision", action: "Review and decide" },
  revision_required: { title: "Was sent back", action: "See what to change" },
  failed: { title: "Stopped with an error", action: "See what happened" },
  held: { title: "Is on hold", action: "See why" },
};

function Decisions({ d, admin, all }: { d: CommandOverviewOut; admin: boolean; all: string }) {
  return (
    <section className="card" aria-labelledby="queue-h" data-testid="decision-queue" data-total={d.decisions_total}>
      <div className="card-head">
        <div><h2 id="queue-h">Waiting for a person</h2><p>{d.decisions_total === 0 ? "Nothing waits" : `${d.decisions.length} of ${d.decisions_total}, what stopped comes first`}</p></div>
        <Link className="btn btn-sm" href={all}>All</Link>
      </div>
      <div className="card-body">
        {d.decisions.length === 0 ? <p className="muted">No piece waits for a decision and none has stopped.</p> : d.decisions.slice(0, 4).map((w: WaitingDecision) => (
          <PriorityItem key={`${w.tenant_id}-${w.content_id}`} testId="decision-item" level={w.level} title={w.title} state={w.test_fixture ? "Test piece" : undefined}
            actions={<Link className={`btn btn-sm ${w.status === "awaiting_approval" ? "btn-primary" : ""}`} href={contentHref(w.content_id, admin ? w.tenant_id : null)}>{DECIDE[w.status]?.action ?? "Open"}</Link>}>
            {DECIDE[w.status]?.title ?? "Waits"}
            {w.since ? <span title={formatUtc(w.since)}> · {relativeTime(w.since)}</span> : null}
            {[admin ? w.client_name : null, w.brand_name].filter(Boolean).map((x) => ` · ${x}`)}
          </PriorityItem>
        ))}
      </div>
    </section>
  );
}

function BrandHealth({ d, admin, onChoose }: { d: CommandOverviewOut; admin: boolean; onChoose: (b: BrandNow) => void }) {
  return (
    <section className="card" aria-labelledby="brands-h" data-testid="brand-health">
      <div className="card-head">
        <div><h2 id="brands-h">Brand health</h2><p>Share of the ended pieces that neither failed nor were stopped</p></div>
        {admin ? <Link className="btn btn-sm" href="/platform/clients">All clients</Link> : null}
      </div>
      {d.brands.length === 0 ? <p className="card-body muted">No brand yet.</p> : (
        <ul className="list">
          {d.brands.map((b) => (
            <li key={`${b.tenant_id}-${b.brand_id}`} className="list-row brand-row" data-testid="brand-health-row" data-brand={b.brand_id}>
              <div className="grow">
                <button type="button" className="link-btn cell-title" onClick={() => onChoose(b)} title="Show only this brand">{b.brand_name}</button>
                <div className="cell-sub">
                  {admin && b.client_name ? `${b.client_name} · ` : ""}
                  {countLine([[b.running, "running"], [b.stuck, "stopped"], [b.waiting, "waiting"], [b.made, "made"]]) || "nothing made in this period"}
                </div>
                {b.manual_by ? <span className="pill warn">In the hands of {b.manual_by}</span> : null}
              </div>
              <div className="brand-share">
                <strong>{b.health === null ? "—" : `${b.health} %`}</strong>
                {b.health === null ? <span className="cell-sub">not measured</span> : <span className="meter" role="img" aria-label={`${b.health} percent of ${b.ended} ended pieces`}><span style={{ width: `${b.health}%` }} /></span>}
              </div>
            </li>
          ))}
        </ul>
      )}
      {d.brands_total > d.brands.length ? <p className="card-body small muted">{d.brands_total - d.brands.length} more brands. Choose a client above to see its brands.</p> : null}
    </section>
  );
}

/** The state of the independent watchdog in one line; a watchdog nobody can read is never "all well". */
function Watch() {
  const w = useSandbox(LIVE, healthApi.watchdog);
  usePoll(w.poll, 60_000, !!w.state.data);
  const s = w.state.data?.available ? w.state.data.data : null;
  const open = s?.open_incidents?.length ?? 0;
  const say = w.state.status === "loading" ? "Checking…" : s?.status === "OK" ? (open ? `${open} open` : "None open") : "Not known";
  return (
    <Link href="/health" className="pulse-tile" data-testid="pulse-incidents" data-state={s?.status ?? "UNKNOWN"}>
      <span className={`dot ${s?.status === "OK" ? (open ? "warn" : "ok") : "idle"}`} aria-hidden="true" />
      <span><strong>{say}</strong><span className="cell-sub">{s?.status === "OK" ? "incidents, as the watchdog reports" : "incidents: the watchdog gives no current state"}</span></span>
    </Link>
  );
}

function Pulse({ d, href }: { d: CommandOverviewOut; href: (status: string[]) => string }) {
  const tile = (to: string, n: number, what: string, tone: string, id: string) => (
    <Link href={to} className="pulse-tile" data-testid={`pulse-${id}`}><span className={`dot ${tone}`} aria-hidden="true" /><span><strong>{n}</strong><span className="cell-sub">{what}</span></span></Link>
  );
  return (
    <section className="card" aria-labelledby="pulse-h" data-testid="operational-pulse">
      <div className="card-head"><div><h2 id="pulse-h">Operation now</h2><p>As of {formatUtc(d.to)}</p></div></div>
      <div className="card-body pulse-tiles">
        {tile(href(MAKING), d.now.running, d.now.silent ? `running · ${d.now.silent} without news for a day` : "running", d.now.silent ? "warn" : d.now.running ? "ok" : "idle", "running")}
        {tile(href(STUCK), d.now.stuck, "stopped or on hold", d.now.stuck ? "bad" : "ok", "stuck")}
        {tile("/automations", d.now.manual, d.now.manual === 1 ? "brand in a person's hands" : "brands in a person's hands", d.now.manual ? "warn" : "idle", "manual")}
        <Watch />
      </div>
    </section>
  );
}

export function CommandHome({ view, admin }: { view: "owner" | "team"; admin: boolean }) {
  const router = useRouter();
  const [days] = usePeriod();
  const [chosen, choose] = useChosen();
  const tenant = admin ? chosen.tenant : null, brand = admin && !tenant ? null : chosen.brand;
  const r = useSandbox<CommandOverviewOut>(LIVE, useCallback(() => commandApi.overview({ days, tenant_id: tenant, brand_id: brand }), [days, tenant, brand]));
  const content = useSandbox(LIVE, useCallback(() => contentApi.overview(tenant), [tenant]));
  usePoll(r.poll, pollMs(admin), !!r.state.data);
  const href = (status: string[], platform?: string) => listHref({ status, platform, tenant, brand });
  const about = chosen.brandName && brand ? chosen.brandName : tenant ? (chosen.client ?? tenant) : admin ? "All clients" : "Your organization";
  const parts = (d: CommandOverviewOut): Record<string, ReactNode> => {
    const span = days === 1 ? "24 hours" : `${days} days`;
    return {
      figures: (
        <div key="figures" className="grid headline" data-testid="headline">
          <Headline testId="figure-made" label="Made" value={String(d.made.value)} trend={changeOf(d.made.value, d.made.before)} note={testNote(d.made.test_fixture)} series={d.made.series} href={href([])} />
          <Headline testId="figure-health" label="Without failure" value={d.health.value === null ? null : `${d.health.value} %`} trend={shareChange(d.health.value, d.health.before)} note={d.health.ended ? `${d.health.good} of ${d.health.ended} ended` : "no piece has ended"} href={href(STUCK)} />
          <Headline testId="figure-reach" label="Reach" value={d.reach.value === null ? null : d.reach.value.toLocaleString("en")} trend={changeOf(d.reach.value, d.reach.before)} note={d.reach.value === null ? d.reach.reason : undefined} href="/analytics" />
        </div>
      ),
      strip: (
        <PulseStrip key="strip" testId="pulse-strip" href="/operations" link="Live work" items={[
          { value: d.now.running, label: "running" }, { value: d.now.waiting, label: "to decide", warn: true }, { value: d.now.scheduled, label: "planned" }, { value: d.now.stuck, label: "stopped", warn: true },
        ]} />
      ),
      trend: (
        <section key="trend" className="card" aria-labelledby="trend-h" data-testid="made-trend">
          <div className="card-head"><div><h2 id="trend-h">Made over time</h2><p>{about}, last {span} beside the {span} before</p></div></div>
          <div className="card-body">
            <TrendChart label="Pieces made" unit="pieces" now={d.made.series} before={d.made.series_before} days={d.buckets.map((b) => bucketLabel(b, d.bucket))} />
          </div>
        </section>
      ),
      queue: <Decisions key="queue" d={d} admin={admin} all={href(["failed", "held", "revision_required", "awaiting_approval"])} />,
      brands: <BrandHealth key="brands" d={d} admin={admin} onChoose={(b) => choose({ tenant: admin ? b.tenant_id : null, client: b.client_name, brand: b.brand_id, brandName: b.brand_name })} />,
      map: <UniverseMap key="map" title="Live map" subtitle="A light moves where something is being made" center={brand ? "Brand" : tenant ? "Client" : "All"} channels={channelsOf(d.channels)} onOpen={(id) => router.push(href([], id))} />,
      pulse: <Pulse key="pulse" d={d} href={(s) => href(s)} />,
    };
  };
  return (
    <div className="stack" data-testid="command-home" data-view={view}>
      <PageHeader eyebrow={about} title={view === "owner" ? "Overview" : "Today's work"} subtitle={view === "owner" ? "Results, risks and what needs you." : "What runs, what stopped and what waits for a person."} actions={<ScopeBar mode={LIVE} admin={admin} />} />
      <SectionGate state={r.state} retry={r.retry} what="Overview" testId="command-state" rows={4}>
        {(d) => {
          const p = parts(d);
          return (
            <>
              {d.truncated ? <p className="small muted" data-testid="command-truncated">There are more records than can be counted at once; the oldest are not in these figures.</p> : null}
              {view === "owner" ? (
                <>{p.figures}{p.strip}<div className="grid grid-main"><div className="stack">{p.trend}{p.brands}</div><div className="stack">{p.queue}{p.map}</div></div>{p.pulse}</>
              ) : (
                <>{p.strip}<div className="grid grid-2">{p.map}{p.queue}</div>{p.pulse}{p.figures}<div className="grid grid-main">{p.trend}{p.brands}</div></>
              )}
            </>
          );
        }}
      </SectionGate>
      <details className="card fold" data-testid="all-states" open={false}>
        <summary>All records by state{admin && !tenant ? " and client" : ""}</summary>
        <div className="card-body"><ContentOverviewPanel state={content.state} retry={content.retry} admin={admin} quickLinks /></div>
      </details>
    </div>
  );
}
