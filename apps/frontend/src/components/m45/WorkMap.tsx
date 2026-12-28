"use client";

/**
 * Where all the work is (Mission 45, UI 17/18): one path from all clients, or one subject, down to one piece, its steps and the
 * orders at the providers, with the twelve kinds of demand beside it. The place stands in the address, so back, forward and a link work. Everything shown was read from stored work at
 * the time named; when the page cannot read again, it says so and nothing counts as current any more.
 */
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useMemo } from "react";
import type { MapNode, MapPlatform, MapStream, WorkMapOut } from "../../contracts/generated";
import { contentHref } from "../../lib/content-client";
import { usdText } from "../../lib/executions-client";
import { humanize, relativeTime } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { LEVELS_WORD, LEVEL_WORD, STATE_TONE, STATE_WORD, decisionHref, localText, placeAt, placeFrom, placeOf, placeQuery, workApi, type Place, type WorkState } from "../../lib/work-client";
import { SectionGate } from "../m41/common";
import { useShellStatus } from "../shell/ShellStatus";
import { incidentHref } from "./IncidentsView";
import { EmptyState, Notice, StatusBadge } from "../ui/primitives";
import "./map.css";

const OLD_MS = 120_000;
const COUNT: [keyof MapNode["counts"], string][] = [
  ["wrong", "failed"], ["silent", "without news"], ["person", "need a person"], ["decision", "wait for a decision"], ["working", "at work"], ["approved", "approved"], ["scheduled", "with a date"], ["published", "published"],
];

function StateWord({ state, old = false }: { state: WorkState; old?: boolean }) {
  return (
    <span className={`badge ${old ? "badge-neutral" : STATE_TONE[state]}`} data-testid="map-state" data-state={old ? "old" : state}>
      {old ? `Was: ${STATE_WORD[state].toLowerCase()}` : STATE_WORD[state]}
    </span>
  );
}

/** A step in plain words; a word that is not known here is shown as it is stored. */
const STEP_WORD: Record<string, string> = { PASS: "Done", HELD: "On hold", BLOCKED: "Stopped", FAILED: "Failed", RUNNING: "At work", PENDING: "Not begun", NOT_APPLICABLE: "Not needed" };

const countText = (c: MapNode["counts"]): string => COUNT.filter(([k]) => c[k]).map(([k, w]) => `${c[k]} ${w}`).join(" · ") || "no piece of work";

export function WorkMap({ mode }: { mode: ApiMode }) {
  const query = useSearchParams();
  const router = useRouter();
  const pathname = usePathname() ?? "/platform";
  const text = query?.toString() ?? "";
  const admin = useShellStatus().portal.data?.platform_role === "platform_admin";
  const place = useMemo(() => placeOf(placeFrom(new URLSearchParams(text)), admin), [text, admin]);
  const load = useCallback(() => workApi.map(place), [place]);
  const map = useSandbox<WorkMapOut>(mode, load);
  usePoll(map.poll, 20_000, mode === "connected-sandbox");
  const go = (p: Place) => router.push(`${pathname}${placeQuery(p)}`, { scroll: false });
  return (
    <section className="card" aria-labelledby="map-h" data-testid="work-map">
      <div className="card-head">
        <h2 id="map-h">Where the work is</h2>
        {map.state.data ? <span className="small muted" data-testid="map-read-at">Read {localText(map.state.data.read_at)}</span> : null}
      </div>
      <div className="card-body stack">
        <SectionGate state={map.state} retry={map.retry} what="The map of the work" testId="map-gate" rows={3}>
          {(d) => <Level d={d} old={map.lost !== null && map.lost.since > 0 && map.lost.tries * 20_000 >= OLD_MS} lost={map.lost !== null} place={place} go={go} />}
        </SectionGate>
      </div>
    </section>
  );
}

function Level({ d, old, lost, place, go }: { d: WorkMapOut; old: boolean; lost: boolean; place: Place; go: (p: Place) => void }) {
  const admin = d.path[0]?.level === "agency";
  const here = d.path[d.path.length - 1];
  return (
    <div className={`stack${lost ? " map-old" : ""}`} data-level={d.level} data-state={d.state} data-old={lost}>
      <nav aria-label="Path">
        <ol className="map-path" data-testid="map-path">
          {d.path.map((s, i) => (
            <li key={`${s.level}:${s.id}`}>
              {i === d.path.length - 1 ? (
                <span aria-current="location"><span className="small muted">{LEVEL_WORD[s.level]}</span> {s.label}</span>
              ) : (
                <button type="button" onClick={() => go(placeAt(d.path.slice(0, i + 1)))} data-testid={`map-up-${s.level}`}>
                  <span className="small muted">{LEVEL_WORD[s.level]}</span> {s.label}
                </button>
              )}
            </li>
          ))}
        </ol>
      </nav>
      {lost ? (
        <Notice tone="warn">
          <span data-testid="map-lost">No connection. This is what was read {relativeTime(d.read_at)}; {old ? "it is too old to go by" : "it may have changed"}.</span>
        </Notice>
      ) : null}
      <div className="row" style={{ gap: "0.6rem", flexWrap: "wrap" }}>
        <StateWord state={d.state} old={lost} />
        <strong data-testid="map-advice" data-go={!lost && d.advice.may_go_on}>{lost ? "Read again before you decide anything" : d.advice.headline}</strong>
        <span className="small">{lost ? null : d.advice.text}</span>
      </div>
      <p className="small muted" style={{ margin: 0 }}>{countText(d.counts)}{d.last_news ? ` · last news ${relativeTime(d.last_news)}` : " · no news recorded"}</p>
      {d.stop ? <Notice tone="bad" icon="ban">Stopped{d.stop.message ? `: ${d.stop.message}` : "."}</Notice> : null}
      {d.alerts?.total ? <Alerts a={d.alerts} admin={admin} old={lost} /> : null}
      {!d.complete && !d.piece ? <Notice tone="warn">The list of the work is still being put together. Until then nothing here counts as complete.</Notice> : null}
      {d.platforms.length ? <Orbit nodes={d.platforms} centre={here.label} state={d.state} old={lost} current={place.platform} onOpen={(n) => go(placeAt(d.path.filter((s) => s.level !== "platform"), n))} /> : null}
      {d.piece ? <Piece d={d} admin={admin} /> : <Children d={d} old={lost} go={go} />}
      {d.subjects?.length ? <Nodes rows={d.subjects} title="Subjects" note="the same work by the main subject of each brand" name="map-subject" old={lost} open={(n) => go(placeAt(d.path, n))} /> : null}
      {d.streams?.length ? <Streams rows={d.streams} old={lost} /> : null}
      {d.plan?.length ? <Plan rows={d.plan} /> : null}
      {d.basis?.length ? <Basis rows={d.basis} old={lost} /> : null}
      {d.money ? <Money m={d.money} /> : null}
    </div>
  );
}

const SEVERITY = { critical: ["badge-bad", "Serious"], warning: ["badge-warn", "Warning"], info: ["badge-neutral", "Note"] } as const;

/** What is open here, the worst first. Having seen an alert is not the end of it: it stays until the trouble is gone. */
function Alerts({ a, admin, old }: { a: NonNullable<WorkMapOut["alerts"]>; admin: boolean; old: boolean }) {
  return (
    <div className="stack" style={{ gap: "0.4rem" }} data-testid="map-alerts" data-serious={a.serious}>
      <h3 style={{ margin: 0 }}>Open alerts and incidents ({a.total})</h3>
      <ul className="list">
        {a.items.map((x) => (
          <li key={`${x.kind}:${x.ref}`} className="list-row" data-testid="map-alert" data-kind={x.kind} data-severity={x.severity} style={{ flexWrap: "wrap" }}>
            <span className={`badge ${old ? "badge-neutral" : SEVERITY[x.severity][0]}`}>{SEVERITY[x.severity][1]}</span>
            <span className="grow" style={{ minWidth: 200 }}>
              <span className="list-title">{x.title}</span>
              <span className="list-sub" style={{ whiteSpace: "normal", display: "block" }}>
                {x.client_name ? `${x.client_name} · ` : ""}{x.state === "repaired" ? "Repaired, waits for a second person to confirm" : x.detail}
                {x.action ? <> <strong>Next:</strong> {x.action}</> : null}
              </span>
            </span>
            <span className="small muted nowrap">{relativeTime(x.at)}{x.kind === "alert" && x.seen ? " · seen, still open" : ""}</span>
            {admin && x.kind === "incident" ? <Link className="btn btn-sm" href={incidentHref({ incident_id: x.ref, tenant_id: x.tenant_id })}>Open the incident</Link> : null}
            {x.kind === "alert" && x.link ? <Link className="btn btn-sm" href={x.link}>See the cause</Link> : null}
          </li>
        ))}
      </ul>
      {a.total > a.items.length ? <p className="small muted" style={{ margin: 0 }}>{a.total - a.items.length} more {admin ? <Link href="/platform/guardian#alerts">with all alerts</Link> : "are not shown here"}.</p> : null}
    </div>
  );
}

function Orbit({ nodes, centre, state, old, current, onOpen }: { nodes: MapPlatform[]; centre: string; state: WorkState; old: boolean; current?: string; onOpen: (n: MapPlatform) => void }) {
  const at = (i: number) => {
    const angle = -Math.PI / 2 + (2 * Math.PI * i) / nodes.length + (nodes.length === 2 ? Math.PI / 2 : 0);
    return { x: 50 + 37 * Math.cos(angle), y: 50 + 36 * Math.sin(angle) };
  };
  return (
    <div className="orbit-box">
      <div className="orbit" data-testid="map-orbit">
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
          <ellipse cx="50" cy="50" rx="37" ry="36" fill="none" stroke="var(--border-strong)" strokeWidth="1" vectorEffect="non-scaling-stroke" strokeDasharray="4 5" />
          {nodes.map((n, i) => (
            <line key={n.id} x1="50" y1="50" x2={at(i).x} y2={at(i).y} className={old ? "" : `tone-${n.state}`} stroke="var(--tone, var(--border-strong))" strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
          ))}
        </svg>
        <div className={`orbit-centre ${old ? "" : `tone-${state}`}`} aria-hidden="true"><strong>{centre}</strong></div>
        <ul className="orbit-list" aria-label="Platforms">
          {nodes.map((n, i) => (
            <li key={n.id} style={{ left: `${at(i).x}%`, top: `${at(i).y}%` }}>
              <button type="button" className={`orbit-node ${old ? "" : `tone-${n.state}`}`} aria-current={current === n.id} onClick={() => onOpen(n)} data-testid="map-platform" data-platform={n.id} data-state={n.state}>
                <span>
                  <strong>{n.label}</strong>
                  <small>{old ? "not current" : STATE_WORD[n.state]}{n.accounts ? ` · ${n.accounts} ${n.accounts === 1 ? "account" : "accounts"}` : ""}</small>
                </span>
              </button>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

function Children({ d, old, go }: { d: WorkMapOut; old: boolean; go: (p: Place) => void }) {
  if (!d.below) return null;
  if (!d.children.length) return <EmptyState title={`No ${LEVELS_WORD[d.below].toLowerCase()} here yet`} testId="map-empty">What is made or connected appears here by itself.</EmptyState>;
  return <Nodes rows={d.children} title={LEVELS_WORD[d.below]} note="the ones that need you first" name="map-child" list="map-children" old={old} open={(c) => go(placeAt(d.path, c))} />;
}

/** One line per place, each a way further down. */
function Nodes({ rows, title, note, name, list, old, open }: { rows: MapNode[]; title: string; note: string; name: string; list?: string; old: boolean; open: (n: MapNode) => void }) {
  return (
    <div className="table-wrap" tabIndex={0} role="region" aria-label={title}>
      <table data-testid={list ?? `${name}s`}>
        <caption>{title} · {note}</caption>
        <thead>
          <tr>
            <th scope="col">Name</th>
            <th scope="col">State</th>
            <th scope="col">Work</th>
            <th scope="col">Last news</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((c) => (
            <tr key={c.id} data-testid={name} data-id={c.id} data-state={c.state}>
              <th scope="row">
                <button type="button" className="map-name" onClick={() => open(c)} data-testid={name === "map-child" ? "map-open" : `${name}-open`}>
                  {c.label}
                </button>
              </th>
              <td>{c.standing && !old ? <span className="badge badge-neutral" data-testid="map-standing">{c.standing === "suspended" ? "Suspended" : "Archived"}</span> : <StateWord state={c.state} old={old} />}</td>
              <td className="small">{c.status ? humanize(c.status) : countText(c.counts)}</td>
              <td className="small nowrap">{c.last_news ? relativeTime(c.last_news) : "none"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const REACHED = { reported: "reported by the website", by_hand: "recorded by a person", practice: "practice, not real" } as const;

/** The twelve kinds of demand, each from the opportunity to what a piece reached. What nobody reported is said with its reason. */
function Streams({ rows, old }: { rows: MapStream[]; old: boolean }) {
  return (
    <div className="stack" style={{ gap: "0.4rem" }} data-testid="map-streams" data-old={old}>
      <h3 style={{ margin: 0 }}>Kinds of demand</h3>
      <div className="table-wrap" tabIndex={0} role="region" aria-label="Kinds of demand">
        <table>
          <thead><tr><th scope="col">Kind</th><th scope="col" className="num">Open opportunities</th><th scope="col" className="num">Pieces</th><th scope="col" className="num">Published</th><th scope="col">Visits and results</th></tr></thead>
          <tbody>
            {rows.map((s) => (
              <tr key={s.key} data-testid="map-stream" data-key={s.key} data-reported={s.figures !== null}>
                <th scope="row">{s.label}<div className="small muted" style={{ fontWeight: 400 }}>{s.meaning}</div></th>
                <td className="num">{s.found ? s.open : "none found"}{s.found > s.open ? <div className="small muted">{s.found - s.open} ran out</div> : null}{s.practice ? <div className="small muted">{s.practice} from test material</div> : null}</td>
                <td className="num">{s.found ? s.pieces : "none"}</td>
                <td className="num">{s.found ? s.published : "none"}</td>
                <td className="small">
                  {s.figures?.map((f) => <div key={f.how}>{f.visits} {f.visits === 1 ? "visit" : "visits"}, {f.results} {f.results === 1 ? "result" : "results"} <span className="muted">({REACHED[f.how]})</span></div>) ?? <><strong>Not reported.</strong> <span className="muted">{s.why}</span></>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="small muted" style={{ margin: 0 }}>A piece counts for a kind when it is about the same subject as an opportunity research has found for the brand.</p>
    </div>
  );
}

function Piece({ d, admin }: { d: WorkMapOut; admin: boolean }) {
  const p = d.piece;
  if (!p) return null;
  const tenant = admin ? (d.path.find((s) => s.level === "client")?.id ?? null) : null;
  return (
    <div className="stack" data-testid="map-piece">
      {p.broken ? <Notice tone="bad"><span data-testid="map-broken">The stored steps contradict each other: {p.broken}. Do not rely on this piece before somebody has looked at it.</span></Notice> : null}
      <p style={{ margin: 0 }}><strong>{p.status_label}</strong>. {p.reason}{p.required_action ? <> <strong>Next:</strong> {p.required_action}.</> : null}</p>
      {p.people?.length ? <dl className="kv" data-testid="map-people">{p.people.map((x) => (<div key={x.part} style={{ display: "contents" }}><dt>{x.part}</dt><dd>{x.who}</dd></div>))}</dl> : null}
      <span className="btn-row">
        <Link className="btn btn-sm btn-primary" href={contentHref(p.content_id, tenant)}>Open the content</Link>
        {p.approval_id ? <Link className="btn btn-sm" href={decisionHref(p.approval_id, tenant)}>Open the decision</Link> : null}
        {p.execution ? <Link className="btn btn-sm" href={`${p.execution}${tenant ? `?tenant=${encodeURIComponent(tenant)}` : ""}`}>See how it was made</Link> : null}
      </span>
      <h3 style={{ margin: 0 }}>Steps</h3>
      <ul className="list" data-testid="map-steps">
        {p.steps.map((s) => (
          <li key={s.key} className="list-row" data-testid="map-step" data-status={s.status} style={{ flexWrap: "wrap" }}>
            <StatusBadge value={s.status} label={STEP_WORD[s.status]} />
            <span className="grow" style={{ minWidth: 180 }}>
              <span className="list-title">{s.label}</span>
              <span className="list-sub" style={{ whiteSpace: "normal", display: "block" }}>{s.reason}</span>
            </span>
            <span className="small muted">{s.at ? localText(s.at) : "no time"}</span>
          </li>
        ))}
      </ul>
      {p.requests ? (
        <>
          <h3 style={{ margin: 0 }}>Orders at the providers</h3>
          {p.requests.length === 0 ? (
            <p className="small muted" style={{ margin: 0 }} data-testid="map-no-requests">No provider was asked for this piece.</p>
          ) : (
            <div className="table-wrap" tabIndex={0} role="region" aria-label="Orders at the providers">
              <table data-testid="map-requests">
                <thead><tr><th scope="col">For</th><th scope="col">Provider</th><th scope="col">State</th><th scope="col">When</th><th scope="col" className="num">Reserved</th><th scope="col" className="num">Cost</th></tr></thead>
                <tbody>
                  {p.requests.map((r, i) => (
                    <tr key={`${r.what}-${i}`}>
                      <td>{r.what ? humanize(r.what) : "not reported"}</td>
                      <td>{r.provider}{r.model ? <div className="small muted">{r.model}</div> : null}</td>
                      <td>{humanize(r.state)}{r.real ? "" : " (test, no real order)"}{r.note ? <div className="small muted">{r.note}</div> : null}</td>
                      <td className="small">{r.at ? localText(r.at) : "not reported"}</td>
                      <td className="num">{p.costs_visible ? usdText(r.reserved_microcredits) : "not shown"}</td>
                      <td className="num">{p.costs_visible ? usdText(r.cost_microcredits) : "not shown"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      ) : null}
    </div>
  );
}

function Plan({ rows }: { rows: NonNullable<WorkMapOut["plan"]> }) {
  return (
    <div className="stack" data-testid="map-plan">
      <h3 style={{ margin: 0 }}>This month, planned and reached</h3>
      <div className="table-wrap" tabIndex={0} role="region" aria-label="Planned and reached">
        <table>
          <thead><tr><th scope="col">Brand</th><th scope="col" className="num">Planned</th><th scope="col" className="num">Accepted</th><th scope="col" className="num">In progress</th><th scope="col" className="num">Approved</th><th scope="col" className="num">With a date</th><th scope="col" className="num">Published</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.brand_id}>
                <th scope="row">{r.brand_name}</th>
                <td className="num">{r.planned ?? "nothing planned"}</td>
                <td className="num">{r.accepted}</td>
                <td className="num">{r.proposed}</td>
                <td className="num">{r.approved}</td>
                <td className="num">{r.staged}</td>
                <td className="num">{r.live}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="small muted" style={{ margin: 0 }}>Accepted: approved by a person, with or without a date, or published. With a date is not published.</p>
    </div>
  );
}

const BASIS = { good: ["badge-ok", "Good"], attention: ["badge-warn", "Needs a person"], unknown: ["badge-neutral", "Not known"] } as const;

/** What the work stands on. It has its own state: a missing figure stops nothing, and nothing unknown looks good. */
function Basis({ rows, old }: { rows: NonNullable<WorkMapOut["basis"]>; old: boolean }) {
  return (
    <div className="stack" style={{ gap: "0.4rem" }} data-testid="map-basis">
      <h3 style={{ margin: 0 }}>What this work stands on</h3>
      <ul className="list">
        {rows.map((r) => (
          <li key={r.key} className="list-row" data-testid="map-basis-row" data-key={r.key} data-state={old ? "old" : r.state} style={{ flexWrap: "wrap" }}>
            <span className={`badge ${old ? "badge-neutral" : BASIS[r.state][0]}`}>{old ? "Not current" : BASIS[r.state][1]}</span>
            <span className="grow" style={{ minWidth: 200 }}>
              <span className="list-title">{r.label}</span>
              <span className="list-sub" style={{ whiteSpace: "normal", display: "block" }}>{r.text}</span>
            </span>
            <span className="small muted nowrap">{r.at ? localText(r.at) : "no date"}</span>
            {r.link ? <Link className="btn btn-sm" href={r.link} aria-label={`Open: ${r.label}`}>Open</Link> : null}
          </li>
        ))}
      </ul>
    </div>
  );
}

function Money({ m }: { m: NonNullable<WorkMapOut["money"]> }) {
  return (
    <dl className="kv" data-testid="map-money">
      <dt>Estimated for this month&apos;s automated work</dt>
      <dd>{m.runs ? usdText(m.estimated_microcredits) : "no automated work"}{m.runs_without_estimate ? ` · ${m.runs_without_estimate} without an estimate` : ""}</dd>
      <dt>Used at real providers this month</dt>
      <dd>{m.real_requests ? usdText(m.used_microcredits) : "no real order"}{m.requests_without_cost ? ` · ${m.requests_without_cost} order(s) whose cost is not reported` : ""}</dd>
    </dl>
  );
}

/** For the operations page: a client's own part of the map; the administrator has it on the platform page. */
export function TeamMap({ mode }: { mode: ApiMode }) {
  const { portal } = useShellStatus();
  return portal.data && portal.data.platform_role !== "platform_admin" ? <WorkMap mode={mode} /> : null;
}
