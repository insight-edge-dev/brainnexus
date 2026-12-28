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
import { optionalGet } from "../../lib/optional";
import { providersApi } from "../../lib/providers-client";
import { pollMs, usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { useChosen, usePeriod } from "../../lib/view-choice";
import { waitingLabel, whoDecides } from "../../lib/who-decides";
import { WATCHDOG_MEANS, onlyToClose } from "../../lib/watchdog-words";
import { workApi } from "../../lib/work-client";
import { changeOf } from "../../lib/trend";
import { SectionGate } from "../m41/common";
import { ContentOverviewPanel } from "../m41/ContentOverviewPanel";
import { useShellStatus } from "../shell/ShellStatus";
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

const MINE = { title: "Waits for your decision", action: "Review and decide" };
const DECIDE: Record<string, { title: string; action: string }> = {
  awaiting_approval: { title: "Waits for an approver", action: "Look at it" },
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
            actions={<Link className={`btn btn-sm ${w.may_decide ? "btn-primary" : ""}`} href={contentHref(w.content_id, admin ? w.tenant_id : null)}>{(w.may_decide ? MINE : DECIDE[w.status])?.action ?? "Open"}</Link>}>
            {(w.may_decide ? MINE : DECIDE[w.status])?.title ?? "Waits"}
            {w.since ? <span title={formatUtc(w.since)}> · {relativeTime(w.since)}</span> : null}
            {[admin ? w.client_name : null, w.brand_name].filter(Boolean).map((x) => ` · ${x}`)}
          </PriorityItem>
        ))}
        {!d.deciding.may_decide && d.now.waiting ? <p className="small muted" data-testid="who-decides">{whoDecides(d.deciding, admin ? "the client's team" : "your team")}</p> : null}
      </div>
    </section>
  );
}

function BrandHealth({ d, admin, onChoose }: { d: CommandOverviewOut; admin: boolean; onChoose: (b: BrandNow) => void }) {
  return (
    <section className="card" aria-labelledby="brands-h" data-testid="brand-health">
      <div className="card-head">
        <div><h2 id="brands-h">Brand health</h2><p>Share of the ended pieces that were made and neither stopped nor refused</p></div>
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

type Tile = { id: string; href: string; tone: "ok" | "warn" | "bad" | "idle"; value: string; what: string; title?: string };

/** The newest backup as the checks of the installation measured it; until they do, it says "not measured". */
type Checks = { measurements: { measure: string; value: number | null; state: "ok" | "warning" | "critical" | "unknown"; old: boolean; detail: Record<string, unknown> }[] };
const loadChecks = () => optionalGet<Checks>("guardian/overview", "checks");
const nothing = async () => null;

const hoursAgo = (h: number) => (h < 1 ? "under an hour ago" : h < 48 ? `${Math.round(h)} h ago` : `${Math.round(h / 24)} d ago`);

/**
 * What the strip above does not say: how long somebody has been waiting, what stands still, what is stopped, and whether
 * the installation behind the work is sound. A source that cannot be read is "not known", never green.
 */
function Pulse({ d, admin, href }: { d: CommandOverviewOut; admin: boolean; href: (status: string[]) => string }) {
  const { watch } = useShellStatus();
  const services = useSandbox(LIVE, admin ? providersApi.health : nothing);
  const checks = useSandbox(LIVE, admin ? loadChecks : nothing);
  const w = watch.data?.available && watch.data.data.status === "OK" ? watch.data.data : null;
  const open = w?.open_incidents ?? [];
  const stopped = useSandbox(LIVE, workApi.stops);
  const st = stopped.state.data, stops = st ? st.active.length + st.on_the_server.length : 0;
  const loading = watch.status === "loading";
  const tiles: Tile[] = [
    { id: "oldest", href: href(["awaiting_approval"]), tone: d.oldest_waiting_at ? "warn" : "ok", value: d.oldest_waiting_at ? relativeTime(d.oldest_waiting_at) : "Nothing waits", what: d.oldest_waiting_at ? "the oldest open decision" : "for a decision", title: d.oldest_waiting_at ? formatUtc(d.oldest_waiting_at) : undefined },
    { id: "silent", href: href(MAKING), tone: d.now.silent ? "warn" : "ok", value: String(d.now.silent), what: "in production without news for a day" },
    { id: "manual", href: "/automations", tone: d.now.manual ? "warn" : "idle", value: String(d.now.manual), what: d.now.manual === 1 ? "brand in a person's hands" : "brands in a person's hands" },
    { id: "incidents", href: "/health", tone: w ? (open.length ? (onlyToClose(open) ? "warn" : "bad") : "ok") : "idle", value: loading ? "Checking…" : w ? (open.length ? `${open.length} ${onlyToClose(open) ? "to close" : "open"}` : "None open") : "Not known", what: w ? "incidents, as the watchdog reports" : "incidents: the watchdog gives no current state", title: open.length ? WATCHDOG_MEANS : undefined },
    { id: "stops", href: admin ? "/platform#stops" : "/automations", tone: st ? (stops ? "bad" : "ok") : "idle", value: stopped.state.status === "loading" ? "Checking…" : st ? (stops ? String(stops) : "None") : "Not known", what: "stops of work by a person" },
  ];
  if (admin) {
    const p = services.state.data?.available ? services.state.data.data.items.filter((x) => x.kind === "real") : null;
    const set = p?.filter((x) => x.configured).length ?? 0, off = p?.filter((x) => x.configured && x.circuit_state === "OPEN").length ?? 0;
    tiles.push({ id: "services", href: "/providers", tone: !p?.length ? "idle" : off ? "bad" : set ? "ok" : "warn", value: services.state.status === "loading" ? "Checking…" : !p ? "Not known" : off ? `${off} of ${set} paused` : `${set} of ${p.length}`, what: off ? "AI services, after errors" : "AI services set up" });
    const b = checks.state.data?.available ? checks.state.data.data.measurements.find((m) => m.measure === "backup_age") : undefined;
    const known = b && !b.old && b.value !== null;
    tiles.push({ id: "backup", href: "/health", tone: !b || b.old || b.state === "unknown" ? "idle" : b.state === "ok" ? "ok" : b.state === "warning" ? "warn" : "bad", value: checks.state.status === "loading" ? "Checking…" : known ? hoursAgo(b.value!) : b?.state === "critical" ? "None found" : "Not measured", what: "last backup", title: typeof b?.detail.text === "string" ? b.detail.text : undefined });
  }
  return (
    <section className="card" aria-labelledby="pulse-h" data-testid="operational-pulse">
      <div className="card-head"><div><h2 id="pulse-h">Behind the work</h2><p>As of {formatUtc(d.to)}</p></div></div>
      <div className="card-body pulse-tiles">
        {tiles.map((t) => (
          <Link key={t.id} href={t.href} className="pulse-tile" data-testid={`pulse-${t.id}`} data-tone={t.tone} title={t.title}>
            <span className={`dot ${t.tone}`} aria-hidden="true" />
            <span><strong>{t.value}</strong><span className="cell-sub">{t.what}</span></span>
          </Link>
        ))}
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
          { value: d.now.running, label: "running" }, { value: d.now.waiting, label: waitingLabel(d.deciding), warn: d.deciding.may_decide }, { value: d.now.scheduled, label: "planned for publishing" }, { value: d.now.stuck, label: "stopped", warn: true },
        ]} />
      ),
      trend: (
        <section key="trend" className="card" aria-labelledby="trend-h" data-testid="made-trend">
          <div className="card-head"><div><h2 id="trend-h">Made over time</h2><p>{about}, last {span} beside the {span} before</p></div></div>
          <div className="card-body">
            <TrendChart label="Pieces made" unit="pieces" now={d.made.series} before={d.made.series_before} days={d.buckets.map((b) => bucketLabel(b, d.bucket))} step={d.bucket === "hour" ? "Hour" : "Day"} />
          </div>
        </section>
      ),
      queue: <Decisions key="queue" d={d} admin={admin} all={href(["failed", "held", "revision_required", "awaiting_approval"])} />,
      brands: <BrandHealth key="brands" d={d} admin={admin} onChoose={(b) => choose({ tenant: admin ? b.tenant_id : null, client: b.client_name, brand: b.brand_id, brandName: b.brand_name })} />,
      map: <UniverseMap key="map" title="Live map" subtitle="A light moves where something is being made" center={brand ? "Brand" : tenant ? "Client" : "All"} channels={channelsOf(d.channels)} onOpen={(id) => router.push(href([], id))} />,
      pulse: <Pulse key="pulse" d={d} admin={admin} href={(s) => href(s)} />,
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
                <>{p.figures}{p.strip}<div className="grid grid-main side-first"><div className="stack">{p.queue}{p.map}</div><div className="stack">{p.trend}{p.brands}{p.pulse}</div></div></>
              ) : (
                <>{p.strip}<div className="grid grid-main side-first"><div className="stack">{p.queue}{p.map}</div><div className="stack">{p.pulse}{p.trend}{p.brands}</div></div>{p.figures}</>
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
