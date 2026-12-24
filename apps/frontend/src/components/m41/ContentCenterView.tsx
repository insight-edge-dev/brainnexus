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
import type { ContentFacet, ContentItemList, ContentOverview } from "../../contracts/generated";
import { CONTENT_STATUSES, contentApi, contentHref, contentMediaUrl, statusBadgeClass, type ContentStatus } from "../../lib/content-client";
import { formatUtc, relativeTime, shortId } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { ConnectedOnly, Pager } from "../m37/common";
import { useShellStatus } from "../shell/ShellStatus";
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
      eyebrow={admin ? "Super Admin · every client" : "Client portal"}
      title="Content Command Center"
      subtitle="Every piece of content from research to publication: its lifecycle, versions, previews, approvals and schedule. Live publishing is OFF, so nothing here is published; scheduled content stays scheduled until a verified platform receipt exists."
      actions={
        <Link className="btn" href="/content/published" data-testid="content-published-link">
          <Icon name="check" size={15} /> Published library
        </Link>
      }
    />
  );
}

/** `initialStatuses` / `initialClient` come from the URL (`?status=…&client=…`, links from the overview). */
export function ContentCenterView({
  mode,
  initialStatuses = [],
  initialClient = null,
}: {
  mode: ApiMode;
  initialStatuses?: readonly ContentStatus[];
  initialClient?: string | null;
}) {
  if (mode !== "connected-sandbox") {
    return (
      <>
        <Header admin={false} />
        <ConnectedOnly what="The Content Command Center" />
      </>
    );
  }
  return <ConnectedCenter mode={mode} initialStatuses={initialStatuses} initialClient={initialClient} />;
}

function ConnectedCenter({ mode, initialStatuses, initialClient }: { mode: ApiMode; initialStatuses: readonly ContentStatus[]; initialClient: string | null }) {
  const { portal } = useShellStatus();
  const admin = portal.data?.platform_role === "platform_admin";
  const ids = { client: useId(), brand: useId(), platform: useId(), format: useId(), dest: useId(), auto: useId(), from: useId(), to: useId(), q: useId() };
  // The client filter is a platform administrator's choice; the backend pins anyone else to their own client.
  const [client, setClient] = useState(initialClient ?? "");
  const [brand, setBrand] = useState("");
  const [platform, setPlatform] = useState("");
  const [format, setFormat] = useState("");
  const [destination, setDestination] = useState("");
  const [automation, setAutomation] = useState("");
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
        destination: destination || undefined, automation_id: automation || undefined, created_from: from || undefined,
        created_to: to || undefined, q: query || undefined, status: statuses, limit: LIMIT, offset,
      }),
    [tenantParam, brand, platform, format, destination, automation, from, to, query, statuses, offset],
  );
  const list = useSandbox<ContentItemList>(mode, load);
  const loadOverview = useCallback(() => contentApi.overview(tenantParam), [tenantParam]);
  const overview = useSandbox<ContentOverview>(mode, loadOverview);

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
    setFrom("");
    setTo("");
    setQuery("");
    setDraftQuery("");
    setStatuses([]);
    setOffset(0);
  };
  const filtered = !!(brand || platform || format || destination || automation || from || to || query || statuses.length);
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

  function select(id: string, label: string, value: string, set: (v: string) => void, key: FacetKey, testId: string) {
    const opts = [...known[key].entries()].sort((a, b) => a[1].localeCompare(b[1]));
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
          <span className="small muted">Status, reason and next action are derived by the backend from the run, approval, schedule and publication records.</span>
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
                  setClient(e.target.value);
                  setKnown((prev) => ({ ...emptyFacets(), clients: prev.clients }));
                  reset();
                }}
              >
                <option value="">All clients</option>
                {[...known.clients.entries()].map(([v, l]) => (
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
        <div className="chip-row" role="group" aria-label="Lifecycle status" data-testid="content-status-chips" style={{ padding: "0 1.25rem 0.75rem" }}>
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
                <div className="table-wrap">
                  <table data-testid="content-table">
                    <thead>
                      <tr>
                        <th scope="col">Content</th>
                        {admin ? <th scope="col">Client</th> : null}
                        <th scope="col">Brand · destination</th>
                        <th scope="col">Status</th>
                        <th scope="col">Version</th>
                        <th scope="col">Updated</th>
                      </tr>
                    </thead>
                    <tbody>
                      {d.items.map((it) => {
                        const t = admin ? it.tenant_id : null;
                        const thumb = it.thumbnail_sha256 ? contentMediaUrl(it.content_id, it.thumbnail_sha256, "preview", t) : null;
                        return (
                          <tr key={it.content_id} data-testid="content-row" data-content-id={it.content_id} data-status={it.status}>
                            <td>
                              <div className="row" style={{ gap: "0.6rem", alignItems: "flex-start" }}>
                                <div className="media-thumb" style={{ width: 64, minWidth: 64, height: 40, aspectRatio: "auto", borderRadius: 6 }}>
                                  {thumb ? (
                                    // eslint-disable-next-line @next/next/no-img-element -- same-origin BFF preview, authorized per item
                                    <img src={thumb} alt="" loading="lazy" />
                                  ) : (
                                    <Icon name="file" size={16} />
                                  )}
                                </div>
                                <div>
                                  <Link href={contentHref(it.content_id, t)} className="cell-title" data-testid="content-row-link">
                                    {it.title}
                                  </Link>
                                  <div className="cell-sub">
                                    {it.format_label ?? "format not reported"}
                                    {it.automation ? ` · automation ${it.automation.name ?? shortId(it.automation.automation_id)}` : " · started manually"}
                                    {it.synthetic ? (
                                      <>
                                        {" "}
                                        · <span className="badge badge-neutral">synthetic</span>
                                      </>
                                    ) : null}
                                  </div>
                                </div>
                              </div>
                            </td>
                            {admin ? (
                              <td>
                                <div className="cell-title">{it.client_name ?? it.tenant_id}</div>
                                <div className="cell-sub mono">{it.tenant_id}</div>
                              </td>
                            ) : null}
                            <td>
                              <div className="cell-title">{it.brand_name ?? it.brand_id ?? "not reported"}</div>
                              <div className="cell-sub">{it.destination ? `${it.destination.label ?? it.destination.id} (${it.destination.platform ?? "platform not reported"})` : "destination not reported"}</div>
                            </td>
                            <td style={{ maxWidth: 340 }}>
                              <span className={`badge ${statusBadgeClass(it.status)}`} data-testid="content-row-status">
                                {it.status_label}
                              </span>
                              {it.stalled ? <span className="badge badge-warn" style={{ marginLeft: 4 }}>stalled</span> : null}
                              <div className="cell-sub">{it.status_reason}</div>
                              {it.required_action ? (
                                <div className="cell-sub" data-testid="content-row-action">
                                  <Icon name="arrow" size={12} /> {it.required_action}
                                </div>
                              ) : null}
                            </td>
                            <td className="nowrap">
                              v{it.version}
                              {it.versions_count > 1 ? <div className="cell-sub">{it.versions_count} versions</div> : null}
                            </td>
                            <td className="nowrap" title={formatUtc(it.updated_at)}>
                              {relativeTime(it.updated_at)}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
                <div style={{ padding: "0.75rem 1.25rem" }}>
                  <Pager total={d.total} limit={d.limit} offset={d.offset} onChange={setOffset} testId="content-pager" />
                </div>
              </>
            )
          }
        </SectionGate>
      </section>
    </div>
  );
}

function emptyFacets(): Record<FacetKey, Map<string, string>> {
  return { clients: new Map(), brands: new Map(), platforms: new Map(), formats: new Map(), destinations: new Map(), automations: new Map() };
}
