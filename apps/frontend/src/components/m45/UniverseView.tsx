"use client";

/**
 * The universe (Mission 45, RC4 criterion 18): every client, a client's brands, a brand's channels, a channel's pieces and
 * from there the piece itself. One level is shown at a time; the address names the place, so the browser's back button and
 * a link lead to the same view. A client's people start at their own brands. The map and the list say the same.
 */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import type { Place, UniverseOut, UniversePart } from "../../contracts/generated";
import { commandApi, countLine, platformName } from "../../lib/command";
import { contentHref } from "../../lib/content-client";
import { formatUtc, relativeTime } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { pollMs, usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { usePeriod } from "../../lib/view-choice";
import { LifecycleBadge } from "../m44/LifecycleBadge";
import { ConnectedOnly } from "../m37/common";
import { SectionGate } from "../m41/common";
import { useShellStatus } from "../shell/ShellStatus";
import { DataTable, FilterRow, type Column } from "../ui/kit";
import { PageHeader } from "../ui/primitives";
import { UniverseMap, type Channel } from "../ui/surface";
import { ScopeBar } from "./ScopeBar";

export type Spot = { client: string | null; brand: string | null; channel: string | null };
const ON_MAP = 10; // more would touch each other; the list has them all
const LIST = 50; // rows shown at first; a search looks through all of them
const NOUN: Record<UniverseOut["level"], [string, string]> = { client: ["client", "clients"], brand: ["brand", "brands"], channel: ["channel", "channels"], piece: ["piece", "pieces"] };

export const spotHref = (s: Spot): string => {
  const u = new URLSearchParams();
  if (s.client) u.set("client", s.client);
  if (s.brand) u.set("brand", s.brand);
  if (s.channel) u.set("channel", s.channel);
  return `/universe${u.size ? `?${u}` : ""}`;
};
export const nameOf = (p: { kind: string; id: string | null; name: string | null }): string =>
  p.name ?? (p.kind === "all" ? "All clients" : p.id === "other" ? "Other" : platformName(p.id ?? ""));

/** Where one part leads: one level deeper, or the piece itself. */
export function deeper(p: UniversePart, at: Spot, admin: boolean): string {
  const client = admin ? p.tenant_id : null;
  if (p.kind === "piece") return contentHref(p.id, client);
  return spotHref({ client, brand: p.kind === "brand" ? p.id : p.kind === "channel" ? at.brand : null, channel: p.kind === "channel" ? p.id : null });
}

const short = (name: string) => name.split(/\s+/).filter((w) => /^[\p{L}\p{N}]/u.test(w)).slice(0, 2).map((w) => w[0].toUpperCase()).join("") || "·";
const cut = (s: string, n: number) => (s.length > n ? `${s.slice(0, n - 1).trimEnd()}…` : s);
const said = (p: UniversePart): string =>
  p.kind === "piece"
    ? (p.status_label ?? "state not reported")
    : countLine([[p.running, "running"], [p.stuck, "stopped"], [p.waiting, "to decide"], [p.made, "made"]]) || (p.accounts === 0 ? "no account" : "nothing in this period");
const bubble = (p: UniversePart): Channel => ({
  id: p.id, label: cut(nameOf(p), 18), short: short(nameOf(p)), active: p.running, note: said(p),
  tone: p.stuck ? "warn" : p.kind === "channel" && !p.accounts && !p.made ? "off" : "ok",
});

function Path({ path, at }: { path: Place[]; at: Spot }) {
  const href = (p: Place) => spotHref({ client: p.kind === "all" ? null : at.client, brand: p.kind === "all" || p.kind === "client" ? null : at.brand, channel: null });
  return (
    <nav aria-label="Place in the universe" className="universe-path" data-testid="universe-path">
      <ol>
        {path.map((p, i) => <li key={p.kind} aria-current={i === path.length - 1 ? "location" : undefined}>{i === path.length - 1 ? nameOf(p) : <Link href={href(p)}>{nameOf(p)}</Link>}</li>)}
      </ol>
      {path.length > 1 ? <Link className="btn btn-sm" href={href(path[path.length - 2])} data-testid="universe-out">− One level up</Link> : null}
    </nav>
  );
}

function Level({ d, at, admin }: { d: UniverseOut; at: Spot; admin: boolean }) {
  const router = useRouter();
  const here = d.path[d.path.length - 1];
  const [one, many] = NOUN[d.level];
  const [search, setSearch] = useState("");
  const [all, setAll] = useState(false);
  const wanted = search.trim().toLowerCase();
  const found = wanted ? d.parts.filter((p) => `${nameOf(p)} ${p.id}`.toLowerCase().includes(wanted)) : d.parts;
  const rows = all ? found : found.slice(0, LIST);
  const open = (id: string) => { const p = d.parts.find((x) => x.id === id); if (p) router.push(deeper(p, at, admin)); };
  const columns: Column<UniversePart>[] = [
    { id: "name", head: one[0].toUpperCase() + one.slice(1), cell: (p) => <><Link className="cell-title" href={deeper(p, at, admin)}>{nameOf(p)}</Link>{p.test_fixture ? <span className="pill">Test piece</span> : null}</> },
    ...(d.level === "piece"
      ? [{ id: "status", head: "State", cell: (p: UniversePart) => (p.status ? <LifecycleBadge status={p.status} label={p.status_label ?? p.status} /> : "not reported") }]
      : ([["running", "Running"], ["waiting", "To decide"], ["stuck", "Stopped"], ["made", "Made"]] as const).map(([k, head]) => ({ id: k, head, num: true, cell: (p: UniversePart) => p[k] }))),
    { id: "at", head: "Last change", wide: true, cell: (p) => (p.at ? <span title={formatUtc(p.at)}>{relativeTime(p.at)}</span> : "—") },
  ];
  return (
    <>
      <Path path={d.path} at={at} />
      <UniverseMap title={here ? nameOf(here) : "Your brands"} subtitle={`${d.total} ${d.total === 1 ? one : many}${d.total > ON_MAP ? `, the first ${ON_MAP} on the map` : ""}. Open one to go deeper.`} center={!here ? "You" : here.kind === "all" ? "All" : short(nameOf(here))} channels={d.parts.slice(0, ON_MAP).map(bubble)} onOpen={open} none={`No ${one} here yet.`} />
      {d.truncated ? <p className="small muted">There are more records than can be counted at once; the oldest are not in these figures.</p> : null}
      <section className="card" aria-labelledby="parts-h">
        <div className="card-head"><div><h2 id="parts-h">{many[0].toUpperCase() + many.slice(1)}</h2><p>{d.level === "piece" ? `The ${d.parts.length} newest of ${d.total}` : `Made in the last ${d.days === 1 ? "24 hours" : `${d.days} days`}; everything else as it stands now`}</p></div>
          {d.level === "piece" && d.total > d.parts.length ? <Link className="btn btn-sm" href={`/content?${new URLSearchParams({ ...(at.client ? { client: at.client } : {}), ...(at.brand ? { brand: at.brand } : {}), ...(at.channel && at.channel !== "other" ? { platform: at.channel } : {}) })}`}>All pieces</Link> : null}
        </div>
        {d.level !== "piece" && d.parts.length > ON_MAP ? <FilterRow search={search} onSearch={setSearch} searchLabel={`Search ${many}`} count={wanted ? `${found.length} found` : rows.length < found.length ? `${rows.length} of ${found.length}` : undefined} testId="universe-find" /> : null}
        <DataTable caption={`${many} of ${here ? nameOf(here) : "your organization"}`} columns={columns} rows={rows} rowKey={(p) => `${p.tenant_id}-${p.id}`} none={<p className="muted">{wanted ? `No ${one} has this name.` : `No ${one} here yet.`}</p>} testId="universe-parts" />
        {rows.length < found.length ? <div className="card-body"><button type="button" className="btn" onClick={() => setAll(true)} data-testid="universe-all">Show all {found.length}</button></div> : null}
      </section>
    </>
  );
}

/** An address that names a brand but no client means something else for the platform team than for a client's people, so
 *  nothing is asked before it is known who is looking. */
function Asked({ mode, at }: { mode: ApiMode; at: Spot }) {
  const { portal } = useShellStatus();
  if (at.brand && !at.client && portal.status === "loading") return <SectionGate state={portal} retry={() => undefined} what="Universe" testId="universe-state" rows={3}>{() => null}</SectionGate>;
  return <Connected mode={mode} at={at} />;
}

function Connected({ mode, at }: { mode: ApiMode; at: Spot }) {
  const router = useRouter();
  const { portal } = useShellStatus();
  const admin = portal.data?.platform_role === "platform_admin";
  const [days] = usePeriod();
  // for the platform team a place begins with the client; an address that names a brand alone says nothing
  const { client, brand, channel } = admin && !at.client ? { client: null, brand: null, channel: null } : at;
  const r = useSandbox<UniverseOut>(mode, useCallback(() => commandApi.universe({ days, tenant_id: client, brand_id: brand, channel }), [days, client, brand, channel]));
  usePoll(r.poll, pollMs(admin), !!r.state.data);
  // an organization with one brand starts at that brand: a level with one part is no choice
  const d = r.state.data;
  const only = d && !admin && d.level === "brand" && d.parts.length === 1 ? d.parts[0].id : null;
  useEffect(() => { if (only) router.replace(spotHref({ client: null, brand: only, channel: null })); }, [only, router]);
  return (
    <SectionGate state={r.state} retry={r.retry} what="Universe" testId="universe-state" rows={3}>
      {(x) => <Level key={spotHref({ client, brand, channel })} d={x} at={{ client, brand, channel }} admin={admin} />}
    </SectionGate>
  );
}

export function UniverseView({ mode, at }: { mode: ApiMode; at: Spot }) {
  return (
    <div className="stack" data-testid="universe-page">
      <PageHeader eyebrow="One level at a time" title="Universe" subtitle="From everything down to a single piece. A light moves where something is being made." actions={mode === "connected-sandbox" ? <ScopeBar mode={mode} admin={false} brand={false} /> : undefined} />
      {mode === "connected-sandbox" ? <Asked mode={mode} at={at} /> : <ConnectedOnly what="The universe" />}
    </div>
  );
}
