"use client";

/**
 * Mission 41 lane A (operator-approved, beyond RC4: OP-03/OP-04): the Content Command Center list, in both portals.
 *
 * One row per content item (a production run, or an automation run with its retries, plus its regenerations), with
 * the lifecycle status the backend derives from the authoritative records. A platform administrator reads every
 * client (each read is audited in the operator chain); a client's team reads only its own scope. Scheduled is never
 * published: nothing is published until a verified platform receipt exists, and live publishing is OFF here.
 */
import Link from "next/link";
import { useCallback, useEffect, useId, useMemo, useState } from "react";
import type { ContentBoard, ContentFacet, ContentItemList, ContentItemSummary, ContentOverview } from "../../contracts/generated";
import { CONTENT_STATUSES, contentApi, type ContentStatus } from "../../lib/content-client";
import { CONTENT_VIEWS, EMPTY_VIEW, filtersOf, hasMore, isFiltered, viewQuery, type ContentView } from "../../lib/content-view";
import { humanize, platformLabel } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { useLive } from "../../lib/use-live";
import { pollMs, usePoll } from "../../lib/use-poll";
import { ORIGIN_OPTIONS, RELEASE_OPTIONS } from "../../lib/media-status";
import { useSandbox } from "../../lib/use-sandbox";
import { useChosen } from "../../lib/view-choice";
import { ConnectedOnly, Pager } from "../m37/common";
import { ContentItems } from "../m43/ContentItems";
import { QuickView } from "../m43/QuickView";
import { portalKind } from "../../lib/portal";
import { ContentBoard as Board, stepName } from "../m45/ContentBoard";
import { ContentMode } from "../m45/ContentMode";
import { useShellStatus } from "../shell/ShellStatus";
import { Icon } from "../ui/Icon";
import { EmptyState, PageHeader } from "../ui/primitives";
import { Segments } from "../ui/surface";
import { SectionGate } from "./common";
import { ContentOverviewPanel } from "./ContentOverviewPanel";
import { ContentTruncated } from "./ContentTruncated";

const LIMIT = 25;
type FacetKey = keyof ContentItemList["facets"];
type SelectKey = "brand" | "platform" | "format" | "destination" | "automation" | "language" | "provider" | "origin" | "release";

function Header({ admin }: { admin: boolean }) {
  return (
    <PageHeader
      eyebrow={admin ? "Every client" : "Your content"}
      title="Content"
      subtitle="Every piece from research to publication. Publishing is switched off: planned pieces stay planned."
      actions={
        <Link className="btn" href="/content/published" data-testid="content-published-link">
          <Icon name="check" size={15} /> Published library
        </Link>
      }
    />
  );
}

/** `initial` comes from the address, so a reload and a link show the same view and filters again. */
export function ContentCenterView({ mode, initial = EMPTY_VIEW }: { mode: ApiMode; initial?: ContentView }) {
  if (mode !== "connected-sandbox") {
    return (
      <>
        <Header admin={false} />
        <ConnectedOnly what="The Content Command Center" />
      </>
    );
  }
  return <ConnectedCenter mode={mode} initial={initial} />;
}

const nothing = () => Promise.resolve(null);

function ConnectedCenter({ mode, initial }: { mode: ApiMode; initial: ContentView }) {
  const { portal } = useShellStatus();
  const admin = portal.data?.platform_role === "platform_admin";
  const id = useId();
  // A link names what it shows; without one the page keeps the client and brand chosen on the page before.
  const [chosen, choose] = useChosen();
  const [picked, setPicked] = useState(!!(initial.client || initial.brand));
  const [own, setOwn] = useState<ContentView>(initial);
  const v = useMemo<ContentView>(() => (picked ? own : { ...own, client: chosen.tenant ?? "", brand: chosen.brand ?? "" }), [picked, own, chosen.tenant, chosen.brand]);
  const [draftQuery, setDraftQuery] = useState(initial.q);
  const [offset, setOffset] = useState(0);
  const [known, setKnown] = useState<Record<FacetKey, Map<string, string>>>(() => emptyFacets());
  const [moreOpen, setMoreOpen] = useState(() => hasMore(initial));
  const change = (part: Partial<ContentView>) => {
    const next = { ...v, ...part };
    setOffset(0);
    setOwn(next);
    if (next.client === v.client && next.brand === v.brand) return;
    setPicked(true);
    choose({
      tenant: next.client || null,
      client: known.clients.get(next.client) ?? (next.client === chosen.tenant ? chosen.client : null),
      brand: next.brand || null,
      brandName: known.brands.get(next.brand) ?? null,
    });
  };
  useEffect(() => {
    window.history.replaceState(window.history.state, "", `${window.location.pathname}${viewQuery(v)}`);
  }, [v]);

  // The client filter is a platform administrator's choice; the backend pins anyone else to their own client.
  const tenantParam = admin && v.client ? v.client : null;
  const steps = v.view === "steps";
  const loadList = useCallback(() => (steps ? nothing() : contentApi.list({ ...filtersOf(v), tenant_id: tenantParam, limit: LIMIT, offset })), [steps, v, tenantParam, offset]);
  const loadBoard = useCallback(() => (steps ? contentApi.board({ ...filtersOf(v), tenant_id: tenantParam }) : nothing()), [steps, v, tenantParam]);
  const list = useSandbox<ContentItemList | null>(mode, loadList);
  const board = useSandbox<ContentBoard | null>(mode, loadBoard);
  const loadOverview = useCallback(() => contentApi.overview(tenantParam), [tenantParam]);
  const overview = useSandbox<ContentOverview>(mode, loadOverview);

  const [everyState, setEveryState] = useState(false); // states without a piece are left out until somebody asks
  const [quick, setQuick] = useState<ContentItemSummary | null>(null);
  // New deliverables appear by themselves.
  usePoll(list.poll, pollMs(admin), !!list.state.data && !quick);
  usePoll(board.poll, pollMs(admin), !!board.state.data && !quick);
  usePoll(overview.poll, pollMs(admin), !!overview.state.data && !quick);
  const pollAll = useCallback(() => (list.poll(), board.poll(), overview.poll()), [list.poll, board.poll, overview.poll]);
  useLive(pollAll, ["runs", "content", "approvals", "publications"], !admin && !!overview.state.data && !quick);

  // Filter options stay available while a filter narrows the result (facets are unioned per client scope).
  const data = list.state.data;
  const now = steps ? board.state.data : data;
  const [read, setRead] = useState<ContentItemList["facets"] | null>(null);
  if (now && now.facets !== read) {
    setRead(now.facets);
    const next = { ...known };
    for (const k of Object.keys(now.facets) as FacetKey[]) next[k] = new Map([...known[k], ...(now.facets[k] as ContentFacet[]).map((f) => [f.id, f.label] as const)]);
    setKnown(next);
  }

  const reset = () => {
    setDraftQuery("");
    change({ ...EMPTY_VIEW, view: v.view, client: v.client });
  };
  const filtered = isFiltered(v);
  const toggle = (s: ContentStatus) => change({ status: v.status.includes(s) ? v.status.filter((x) => x !== s) : [...v.status, s] });
  const counts = useMemo(() => new Map((data?.status_counts ?? []).map((c) => [c.status, c])), [data]);
  const archivedCount = now?.archived_count ?? 0;

  function choice(name: SelectKey, label: string, opts: readonly (readonly [string, string])[]) {
    return (
      <div className="field">
        <label htmlFor={`${id}-${name}`}>{label}</label>
        <select id={`${id}-${name}`} className="select" value={v[name]} data-testid={`content-filter-${name}`} onChange={(e) => change({ [name]: e.target.value })}>
          {opts.map(([o, l]) => (
            <option key={o} value={o}>
              {l}
            </option>
          ))}
        </select>
      </div>
    );
  }
  const from = (name: SelectKey, label: string, key: FacetKey) =>
    choice(name, label, [["", "All"], ...withChosen(known[key], v[name], name === "brand" ? chosen.brandName : null).map(([i, l]): [string, string] => [i, name === "platform" ? platformLabel(l) : l]).sort((a, b) => a[1].localeCompare(b[1]))]);
  const day = (name: "from" | "to", label: string) => (
    <div className="field">
      <label htmlFor={`${id}-${name}`}>{label}</label>
      <input id={`${id}-${name}`} type="date" className="input" value={v[name]} data-testid={`content-filter-${name}`} onChange={(e) => change({ [name]: e.target.value })} />
    </div>
  );

  return (
    <div className="stack" data-testid="content-center" data-portal={admin ? "super_admin" : "client"}>
      <Header admin={admin} />
      {portal.data && portalKind(portal.data) !== "client_viewer" && (!admin || v.client) ? <ContentMode tenant={tenantParam} /> : null}
      <ContentOverviewPanel state={overview.state} retry={overview.retry} admin={admin && !v.client} />
      <section className="card" aria-labelledby="content-list-h">
        <div className="card-head">
          <h2 id="content-list-h">{v.archived ? "Archived content" : "Content"}</h2>
          <Segments label="View" value={v.view} options={CONTENT_VIEWS} onChange={(view) => change(view === "steps" ? { view, status: [], archived: false } : { view })} testId="view" />
        </div>
        <div className="toolbar" data-testid="content-filters">
          <form className="field" onSubmit={(e) => (e.preventDefault(), change({ q: draftQuery.trim() }))} role="search">
            <label htmlFor={`${id}-q`}>Title or topic</label>
            <span className="row" style={{ gap: "0.35rem" }}>
              <input id={`${id}-q`} className="input" maxLength={200} value={draftQuery} placeholder="Search" data-testid="content-filter-q" onChange={(e) => setDraftQuery(e.target.value)} />
              <button type="submit" className="btn btn-sm" data-testid="content-filter-search">
                <Icon name="search" size={14} /> Search
              </button>
            </span>
          </form>
          {admin ? (
            <div className="field">
              <label htmlFor={`${id}-client`}>Client</label>
              <select
                id={`${id}-client`}
                className="select"
                value={v.client}
                data-testid="content-filter-client"
                onChange={(e) => {
                  setKnown((prev) => ({ ...emptyFacets(), clients: prev.clients }));
                  setDraftQuery("");
                  change({ ...EMPTY_VIEW, view: v.view, client: e.target.value });
                }}
              >
                <option value="">All clients</option>
                {withChosen(known.clients, v.client, chosen.client).map(([c, l]) => (
                  <option key={c} value={c}>
                    {l} ({c})
                  </option>
                ))}
              </select>
            </div>
          ) : null}
          {from("brand", "Brand", "brands")}
          {from("platform", "Platform", "platforms")}
          {from("format", "Type", "formats")}
          {filtered ? (
            <button type="button" className="btn btn-sm btn-ghost" style={{ alignSelf: "end" }} onClick={reset} data-testid="content-filter-reset">
              Clear filters
            </button>
          ) : null}
          <details className="more-filters" open={moreOpen} onToggle={(e) => setMoreOpen(e.currentTarget.open)} data-testid="content-more-filters">
            <summary>More filters{hasMore(v) ? " (in use)" : ""}</summary>
            <div className="more-filters-body">
              {from("destination", "Destination", "destinations")}
              {from("automation", "Automation", "automations")}
              {from("language", "Language", "languages")}
              {known.providers.size || v.provider ? from("provider", "Made with", "providers") : null}
              {choice("origin", "Origin", ORIGIN_OPTIONS)}
              {choice("release", "Release", RELEASE_OPTIONS)}
              {day("from", "Created from")}
              {day("to", "Created before")}
            </div>
          </details>
        </div>
        {steps ? null : (
          <div className="chip-row" role="group" aria-label="Lifecycle status" data-testid="content-status-chips" style={{ padding: "0.75rem 1.25rem" }}>
            {CONTENT_STATUSES.filter((s) => !data || everyState || v.status.includes(s) || (counts.get(s)?.count ?? 1) > 0).map((s) => {
              const c = counts.get(s);
              const on = v.status.includes(s);
              return (
                <button key={s} type="button" className={`btn btn-sm ${on ? "btn-primary" : ""}`} aria-pressed={on} data-testid={`content-status-${s}`} onClick={() => toggle(s)}>
                  {c?.label ?? humanize(s)} <span className="tab-count">{c ? c.count : "…"}</span>
                </button>
              );
            })}
            {data && !everyState ? <button type="button" className="btn btn-sm btn-ghost" onClick={() => setEveryState(true)} data-testid="content-status-all">Every state</button> : null}
            {v.step ? (
              <button type="button" className="btn btn-sm btn-primary" aria-pressed onClick={() => change({ step: "" })} data-testid="content-step-chip">
                Only the step: {stepName(v.step, humanize(v.step))} ✕
              </button>
            ) : null}
          </div>
        )}
        {archivedCount > 0 || v.archived ? (
          <div style={{ padding: "0 1.25rem 0.75rem" }}>
            <button type="button" className="btn btn-sm" aria-pressed={v.archived} onClick={() => change(v.archived ? { archived: false } : { archived: true, view: steps ? "list" : v.view })} data-testid="content-archived-toggle">
              {v.archived ? "Back to the current content" : `Archived (${archivedCount})`}
            </button>
          </div>
        ) : null}
        {now?.truncated ? <ContentTruncated testId="content-truncated" /> : null}
        {steps ? (
          <SectionGate state={board.state} retry={board.retry} what="Content" testId="content-board-state">
            {(d) => (d ? <Board d={d} admin={admin} step={v.step} onStep={(step) => change({ step })} onQuick={setQuick} onAll={(step) => change({ step, view: "list" })} filtered={isFiltered({ ...v, step: "" })} onReset={reset} /> : null)}
          </SectionGate>
        ) : (
          <SectionGate state={list.state} retry={list.retry} what="Content items" testId="content-list-state">
            {(d) =>
              !d ? null : d.items.length === 0 ? (
                <EmptyState title={filtered ? "Nothing matches these filters" : "No content yet"} testId="content-empty">
                  {filtered ? (
                    <>
                      Clear the filters to see every piece.{" "}
                      <button type="button" className="btn btn-sm" onClick={reset}>
                        Clear filters
                      </button>
                    </>
                  ) : (
                    "Content appears here as soon as somebody starts a piece or an automation runs."
                  )}
                </EmptyState>
              ) : (
                <>
                  <ContentItems items={d.items} admin={admin} view={v.view === "grid" ? "grid" : "list"} onQuick={setQuick} />
                  <div style={{ padding: "0.75rem 1.25rem" }}>
                    <Pager total={d.total} limit={d.limit} offset={d.offset} onChange={setOffset} testId="content-pager" />
                  </div>
                </>
              )
            }
          </SectionGate>
        )}
      </section>
      {quick ? <QuickView key={quick.content_id} contentId={quick.content_id} title={quick.title} tenant={admin ? quick.tenant_id : null} onClose={() => (setQuick(null), list.refresh(), board.refresh(), overview.refresh())} /> : null}
    </div>
  );
}

/** What is filtered by always stands in its list, also before (or without) a record of it. */
const withChosen = (m: Map<string, string>, id: string, name: string | null): [string, string][] => (!id || m.has(id) ? [...m] : [[id, name ?? id], ...m]);

function emptyFacets(): Record<FacetKey, Map<string, string>> {
  return { clients: new Map(), brands: new Map(), platforms: new Map(), formats: new Map(), destinations: new Map(), automations: new Map(), languages: new Map(), providers: new Map() };
}
