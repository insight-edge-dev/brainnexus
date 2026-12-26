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
import { useCallback, useEffect, useId, useMemo, useState, type FormEvent } from "react";
import type { ContentFacet, ContentItemList, ContentItemSummary, ContentOverview } from "../../contracts/generated";
import { CONTENT_STATUSES, contentApi, type ContentStatus } from "../../lib/content-client";
import type { ApiMode } from "../../lib/mode";
import { pollMs, usePoll } from "../../lib/use-poll";
import { ORIGIN_OPTIONS, RELEASE_OPTIONS } from "../../lib/media-status";
import { useSandbox } from "../../lib/use-sandbox";
import { ConnectedOnly, Pager } from "../m37/common";
import { ContentItems, ViewSwitch, type ItemsView } from "../m43/ContentItems";
import { QuickView } from "../m43/QuickView";
import { useShellStatus } from "../shell/ShellStatus";
import { useChosen } from "../../lib/view-choice";
import { Icon } from "../ui/Icon";
import { EmptyState, PageHeader } from "../ui/primitives";
import { SectionGate } from "./common";
import { ContentOverviewPanel } from "./ContentOverviewPanel";
import { ContentTruncated } from "./ContentTruncated";

const LIMIT = 25;
type FacetKey = keyof ContentItemList["facets"];

function Header({ admin }: { admin: boolean }) {
  return (
    <PageHeader
      eyebrow={admin ? "Every client" : "Your content"}
      title="Content"
      subtitle="Every piece of content from research to publication, with its versions, previews, approvals and planned time. Publishing is switched off: planned pieces stay planned."
      actions={
        <Link className="btn" href="/content/published" data-testid="content-published-link">
          <Icon name="check" size={15} /> Published library
        </Link>
      }
    />
  );
}

/** The initial values come from the URL (`?status=…&client=…&brand=…&platform=…`, links from the overview). */
export function ContentCenterView({
  mode,
  initialStatuses = [],
  ...initial
}: { mode: ApiMode; initialStatuses?: readonly ContentStatus[] } & Start) {
  if (mode !== "connected-sandbox") {
    return (
      <>
        <Header admin={false} />
        <ConnectedOnly what="The Content Command Center" />
      </>
    );
  }
  return <ConnectedCenter mode={mode} initialStatuses={initialStatuses} {...initial} />;
}

type Start = { initialClient?: string | null; initialBrand?: string | null; initialPlatform?: string | null };

function ConnectedCenter({ mode, initialStatuses, initialClient, initialBrand, initialPlatform }: { mode: ApiMode; initialStatuses: readonly ContentStatus[] } & Start) {
  const { portal } = useShellStatus();
  const admin = portal.data?.platform_role === "platform_admin";
  const ids = { client: useId(), brand: useId(), platform: useId(), format: useId(), dest: useId(), auto: useId(), from: useId(), to: useId(), q: useId(), origin: useId(), release: useId(), language: useId(), provider: useId() };
  // The client filter is a platform administrator's choice; the backend pins anyone else to their own client.
  // A link names what it shows; without one the list keeps the client and brand chosen on the page before.
  const [chosen, choose] = useChosen();
  const named = !!(initialClient || initialBrand);
  const [picked, setPicked] = useState<{ client: string; brand: string } | null>(null);
  const client = picked?.client ?? (named ? initialClient : chosen.tenant) ?? "";
  const brand = picked?.brand ?? (named ? initialBrand : chosen.brand) ?? "";
  const pick = (c: string, b: string) => {
    setPicked({ client: c, brand: b });
    choose({ tenant: c || null, client: known.clients.get(c) ?? null, brand: b || null, brandName: known.brands.get(b) ?? null });
  };
  const setBrand = (b: string) => pick(client, b);
  const [platform, setPlatform] = useState(initialPlatform ?? "");
  const [format, setFormat] = useState("");
  const [destination, setDestination] = useState("");
  const [automation, setAutomation] = useState("");
  const [origin, setOrigin] = useState("");
  const [release, setRelease] = useState("");
  const [language, setLanguage] = useState("");
  const [provider, setProvider] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [query, setQuery] = useState("");
  const [draftQuery, setDraftQuery] = useState("");
  const [statuses, setStatuses] = useState<ContentStatus[]>(() => [...initialStatuses]);
  const [offset, setOffset] = useState(0);
  const [known, setKnown] = useState<Record<FacetKey, Map<string, string>>>(() => emptyFacets());

  const tenantParam = admin && client ? client : null;
  const load = useCallback(
    () =>
      contentApi.list({
        tenant_id: tenantParam, brand_id: brand || undefined, platform: platform || undefined, format: format || undefined,
        destination: destination || undefined, automation_id: automation || undefined, origin: origin || undefined, release: release || undefined,
        language: language || undefined, provider: provider || undefined, created_from: from || undefined,
        created_to: to || undefined, q: query || undefined, status: statuses, limit: LIMIT, offset,
      }),
    [tenantParam, brand, platform, format, destination, automation, origin, release, language, provider, from, to, query, statuses, offset],
  );
  const list = useSandbox<ContentItemList>(mode, load);
  const loadOverview = useCallback(() => contentApi.overview(tenantParam), [tenantParam]);
  const overview = useSandbox<ContentOverview>(mode, loadOverview);

  const [view, setView] = useState<ItemsView>("list");
  const [quick, setQuick] = useState<ContentItemSummary | null>(null);
  // New deliverables appear by themselves.
  usePoll(list.poll, pollMs(admin), !!list.state.data && !quick);
  usePoll(overview.poll, pollMs(admin), !!overview.state.data && !quick);

  // Filter options stay available while a filter narrows the result (facets are unioned per client scope).
  const data = list.state.data;
  useEffect(() => {
    if (!data) return;
    setKnown((prev) => {
      const next = { ...prev };
      for (const k of Object.keys(data.facets) as FacetKey[]) {
        const m = new Map(prev[k]);
        for (const f of data.facets[k] as ContentFacet[]) m.set(f.id, f.label);
        next[k] = m;
      }
      return next;
    });
  }, [data]);

  const reset = () => {
    setBrand("");
    setPlatform("");
    setFormat("");
    setDestination("");
    setAutomation("");
    setOrigin("");
    setRelease("");
    setLanguage("");
    setProvider("");
    setFrom("");
    setTo("");
    setQuery("");
    setDraftQuery("");
    setStatuses([]);
    setOffset(0);
  };
  const filtered = !!(brand || platform || format || destination || automation || origin || release || language || provider || from || to || query || statuses.length);
  const onSearch = (e: FormEvent) => {
    e.preventDefault();
    setOffset(0);
    setQuery(draftQuery.trim());
  };
  const toggle = (s: ContentStatus) => {
    setOffset(0);
    setStatuses((cur) => (cur.includes(s) ? cur.filter((x) => x !== s) : [...cur, s]));
  };
  const counts = useMemo(() => new Map((data?.status_counts ?? []).map((c) => [c.status, c])), [data]);

  function fixed(id: string, label: string, value: string, set: (v: string) => void, opts: readonly [string, string][], testId: string) {
    return (
      <div className="field">
        <label htmlFor={id}>{label}</label>
        <select id={id} className="select" value={value} data-testid={testId} onChange={(e) => (setOffset(0), set(e.target.value))}>
          {opts.map(([v, l]) => (
            <option key={v} value={v}>
              {l}
            </option>
          ))}
        </select>
      </div>
    );
  }

  function select(id: string, label: string, value: string, set: (v: string) => void, key: FacetKey, testId: string) {
    const opts = withChosen(known[key], value, key === "brands" ? chosen.brandName : null).sort((a, b) => a[1].localeCompare(b[1]));
    return (
      <div className="field">
        <label htmlFor={id}>{label}</label>
        <select id={id} className="select" value={value} data-testid={testId} onChange={(e) => (setOffset(0), set(e.target.value))}>
          <option value="">All</option>
          {opts.map(([v, l]) => (
            <option key={v} value={v}>
              {l}
            </option>
          ))}
        </select>
      </div>
    );
  }

  return (
    <div className="stack" data-testid="content-center" data-portal={admin ? "super_admin" : "client"}>
      <Header admin={admin} />
      <ContentOverviewPanel state={overview.state} retry={overview.retry} admin={admin && !client} />
      <section className="card" aria-labelledby="content-list-h">
        <div className="card-head">
          <h2 id="content-list-h">Content</h2>
          <span className="small muted">Every piece shows its status, the reason and what comes next.</span>
          <ViewSwitch view={view} onChange={setView} />
        </div>
        <div className="toolbar" data-testid="content-filters" style={{ flexWrap: "wrap" }}>
          {admin ? (
            <div className="field">
              <label htmlFor={ids.client}>Client</label>
              <select
                id={ids.client}
                className="select"
                value={client}
                data-testid="content-filter-client"
                onChange={(e) => {
                  setKnown((prev) => ({ ...emptyFacets(), clients: prev.clients }));
                  reset();
                  pick(e.target.value, "");
                }}
              >
                <option value="">All clients</option>
                {withChosen(known.clients, client, chosen.client).map(([v, l]) => (
                  <option key={v} value={v}>
                    {l} ({v})
                  </option>
                ))}
              </select>
            </div>
          ) : null}
          {select(ids.brand, "Brand", brand, setBrand, "brands", "content-filter-brand")}
          {select(ids.platform, "Platform", platform, setPlatform, "platforms", "content-filter-platform")}
          {select(ids.format, "Format", format, setFormat, "formats", "content-filter-format")}
          {select(ids.dest, "Destination", destination, setDestination, "destinations", "content-filter-destination")}
          {select(ids.auto, "Automation", automation, setAutomation, "automations", "content-filter-automation")}
          {select(ids.language, "Language", language, setLanguage, "languages", "content-filter-language")}
          {known.providers.size ? select(ids.provider, "Made with", provider, setProvider, "providers", "content-filter-provider") : null}
          {fixed(ids.origin, "Origin", origin, setOrigin, ORIGIN_OPTIONS, "content-filter-origin")}
          {fixed(ids.release, "Release", release, setRelease, RELEASE_OPTIONS, "content-filter-release")}
          <div className="field">
            <label htmlFor={ids.from}>Created from</label>
            <input id={ids.from} type="date" className="input" value={from} data-testid="content-filter-from" onChange={(e) => (setOffset(0), setFrom(e.target.value))} />
          </div>
          <div className="field">
            <label htmlFor={ids.to}>Created before</label>
            <input id={ids.to} type="date" className="input" value={to} data-testid="content-filter-to" onChange={(e) => (setOffset(0), setTo(e.target.value))} />
          </div>
          <form className="field" onSubmit={onSearch} role="search">
            <label htmlFor={ids.q}>Title or topic</label>
            <span className="row" style={{ gap: "0.35rem" }}>
              <input id={ids.q} className="input" maxLength={200} value={draftQuery} placeholder="Search" data-testid="content-filter-q" onChange={(e) => setDraftQuery(e.target.value)} />
              <button type="submit" className="btn btn-sm" data-testid="content-filter-search">
                <Icon name="search" size={14} /> Search
              </button>
            </span>
          </form>
          {filtered ? (
            <button type="button" className="btn btn-sm btn-ghost" style={{ alignSelf: "end" }} onClick={reset} data-testid="content-filter-reset">
              Clear filters
            </button>
          ) : null}
        </div>
        <div className="chip-row" role="group" aria-label="Lifecycle status" data-testid="content-status-chips" style={{ padding: "0.75rem 1.25rem" }}>
          {CONTENT_STATUSES.map((s) => {
            const c = counts.get(s);
            const on = statuses.includes(s);
            return (
              <button key={s} type="button" className={`btn btn-sm ${on ? "btn-primary" : ""}`} aria-pressed={on} data-testid={`content-status-${s}`} onClick={() => toggle(s)}>
                {c?.label ?? s} <span className="tab-count">{c ? c.count : "…"}</span>
              </button>
            );
          })}
        </div>
        {data?.truncated ? <ContentTruncated testId="content-truncated" /> : null}
        <SectionGate state={list.state} retry={list.retry} what="Content items" testId="content-list-state">
          {(d) =>
            d.items.length === 0 ? (
              <EmptyState title={filtered ? "Nothing matches these filters" : "No content yet"} testId="content-empty">
                {filtered ? (
                  <>
                    Clear the filters to see every item in scope.{" "}
                    <button type="button" className="btn btn-sm" onClick={reset}>
                      Clear filters
                    </button>
                  </>
                ) : (
                  "Content appears here as soon as a production run or an automation run starts (Content Studio, Production Runs or Automation Studio)."
                )}
              </EmptyState>
            ) : (
              <>
                <ContentItems items={d.items} admin={admin} view={view} onQuick={setQuick} />
                <div style={{ padding: "0.75rem 1.25rem" }}>
                  <Pager total={d.total} limit={d.limit} offset={d.offset} onChange={setOffset} testId="content-pager" />
                </div>
              </>
            )
          }
        </SectionGate>
      </section>
      {quick ? <QuickView key={quick.content_id} contentId={quick.content_id} title={quick.title} tenant={admin ? quick.tenant_id : null} onClose={() => (setQuick(null), list.refresh(), overview.refresh())} /> : null}
    </div>
  );
}

/** What is filtered by always stands in its list, also before (or without) a record of it. */
const withChosen = (m: Map<string, string>, id: string, name: string | null): [string, string][] => (!id || m.has(id) ? [...m] : [[id, name ?? id], ...m]);

function emptyFacets(): Record<FacetKey, Map<string, string>> {
  return { clients: new Map(), brands: new Map(), platforms: new Map(), formats: new Map(), destinations: new Map(), automations: new Map(), languages: new Map(), providers: new Map() };
}
