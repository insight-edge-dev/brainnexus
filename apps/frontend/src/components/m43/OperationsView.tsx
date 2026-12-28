"use client";

/**
 * Mission 43 (operator OP-02/OP-03, beyond RC4): the operations center. What waits, what is stuck, what is scheduled and
 * what is published, for one client, brand and account or for all of them, with the usage of storage and providers.
 *
 * Every action goes through an existing guarded route: the quick view offers the item's own actions, automations are
 * paused and activated through their status route. A Super Admin reads every client; only the client's team acts.
 */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { ContentFacet, ContentItemList, ContentItemSummary, ContentOverview } from "../../contracts/generated";
import { IN_PRODUCTION, contentApi, type ContentStatus } from "../../lib/content-client";
import { formatInt } from "../../lib/format";
import { bytesText, mediaLibraryApi, type LibraryUsage } from "../../lib/media-library-client";
import type { ApiMode } from "../../lib/mode";
import { automationsApi, clientsApi, microcredits, type AutomationRow } from "../../lib/multiclient-client";
import { pollMs, usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, ConnectedOnly, Pager, useAction } from "../m37/common";
import { Kv, SectionGate } from "../m41/common";
import { ContentTruncated } from "../m41/ContentTruncated";
import { useShellStatus } from "../shell/ShellStatus";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { EmptyState, LoadingState, PageHeader } from "../ui/primitives";
import { HoldsList } from "../m45/HoldsList";
import { MineList } from "../m45/MineList";
import { TeamMap } from "../m45/WorkMap";
import { ContentItems, ViewSwitch, type ItemsView } from "./ContentItems";
import { QuickView } from "./QuickView";

const LIMIT = 12;
/** Who may pause or activate an automation (workflows/automation/store.py AUTHOR_ROLES); the backend checks it again. */
const AUTHORS = ["tenant_admin", "brand_editor", "publisher", "platform_admin"];
type QueueKey = "review" | "quality" | "failed" | "production" | "schedule" | "published";
const QUEUES: { key: QueueKey; label: string; statuses: readonly ContentStatus[]; empty: string }[] = [
  { key: "review", label: "Awaiting review", statuses: ["awaiting_approval"], empty: "Nothing waits for a review." },
  { key: "quality", label: "Quality and holds", statuses: ["held", "revision_required"], empty: "Nothing is held, and no revision is requested." },
  { key: "failed", label: "Failed", statuses: ["failed"], empty: "No execution has failed." },
  { key: "production", label: "In production", statuses: IN_PRODUCTION, empty: "Nothing is in production." },
  { key: "schedule", label: "Approved and scheduled", statuses: ["approved", "scheduled", "publishing"], empty: "Nothing is approved or scheduled." },
  { key: "published", label: "Published", statuses: ["published"], empty: "Nothing is published. Live publishing is OFF." },
];

const loadEverything = () => contentApi.list({ limit: 1 });

function Header({ admin }: { admin: boolean }) {
  return (
    <PageHeader
      eyebrow={admin ? "Every client" : "Your content"}
      title="Operations Center"
      subtitle="What waits for a decision, what is stuck, what is scheduled and what is published. Open an item to see its files and its actions."
      actions={
        <span className="btn-row">
          <Link className="btn" href="/content/requests">
            Content requests
          </Link>
          <Link className="btn" href="/calendar">
            Calendar
          </Link>
          {admin ? null : (
            <Link className="btn btn-primary" href="/production" data-testid="operations-generate">
              Generate content
            </Link>
          )}
        </span>
      }
    />
  );
}

export function OperationsView({ mode }: { mode: ApiMode }) {
  const { portal } = useShellStatus();
  if (mode !== "connected-sandbox")
    return (
      <>
        <Header admin={false} />
        <ConnectedOnly what="The operations center" />
      </>
    );
  if (portal.status === "loading" || portal.status === "idle") return <LoadingState label="Loading your portal…" rows={2} />;
  const me = portal.data;
  const admin = me?.platform_role === "platform_admin";
  return <Connected mode={mode} admin={admin} ownTenant={admin ? null : (me?.tenant_id ?? null)} readOnly={me?.client_role === "client_viewer"} mayChange={!admin && !!me?.human && me.roles.some((r) => AUTHORS.includes(r))} />;
}

function Connected({ mode, admin, ownTenant, readOnly, mayChange }: { mode: ApiMode; admin: boolean; ownTenant: string | null; readOnly: boolean; mayChange: boolean }) {
  const ids = { client: useId(), brand: useId(), account: useId() };
  const [client, setClient] = useState("");
  const [brand, setBrand] = useState("");
  const [account, setAccount] = useState("");
  const [queue, setQueue] = useState<QueueKey>("review");
  const [offset, setOffset] = useState(0);
  const [view, setView] = useState<ItemsView>("list");
  const [quick, setQuick] = useState<ContentItemSummary | null>(null);
  const tenant = admin && client ? client : null;
  const usageTenant = tenant ?? ownTenant;
  const q = QUEUES.find((x) => x.key === queue) ?? QUEUES[0];
  const load = useCallback(
    () => contentApi.list({ tenant_id: tenant, brand_id: brand || undefined, destination: account || undefined, status: q.statuses, limit: LIMIT, offset }),
    [tenant, brand, account, q, offset],
  );
  const list = useSandbox<ContentItemList>(mode, load);
  const loadOverview = useCallback(() => contentApi.overview(tenant), [tenant]);
  const overview = useSandbox<ContentOverview>(mode, loadOverview);
  usePoll(list.poll, pollMs(admin), !!list.state.data && !quick);
  const data = list.state.data;
  // the pickers offer everything in scope, whatever the list below is narrowed to
  const all = useSandbox<ContentItemList>(mode, loadEverything);
  const loadClient = useCallback(() => (tenant ? contentApi.list({ tenant_id: tenant, limit: 1 }) : Promise.resolve(null)), [tenant]);
  const ofClient = useSandbox<ContentItemList | null>(mode, loadClient);
  const options = (tenant ? ofClient : all).state.data?.facets;
  const count = (x: (typeof QUEUES)[number]) => {
    const parts = x.statuses.map((s) => data?.status_counts.find((c) => c.status === s)?.count);
    return parts.some((n) => n === undefined) ? "…" : parts.reduce<number>((a, n) => a + (n ?? 0), 0);
  };
  const pick = (id: string, label: string, value: string, set: (v: string) => void, opts: readonly ContentFacet[] | undefined, everything: string, testId: string) => (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <select id={id} className="select" value={value} onChange={(e) => (setOffset(0), set(e.target.value))} data-testid={testId}>
        <option value="">{everything}</option>
        {(opts ?? []).map((o) => (
          <option key={o.id} value={o.id}>
            {o.label}
          </option>
        ))}
      </select>
    </div>
  );
  const chooseClient = (v: string) => {
    setClient(v);
    setBrand("");
    setAccount("");
  };
  return (
    <div className="stack" data-testid="operations" data-portal={admin ? "super_admin" : "client"}>
      <Header admin={admin} />
      {admin ? null : <MineList mode={mode} admin={false} />}
      <TeamMap mode={mode} />
      <section className="card" aria-label="Work queues">
        <div className="toolbar" style={{ flexWrap: "wrap" }} data-testid="operations-pickers">
          {admin ? pick(ids.client, "Client", client, chooseClient, all.state.data?.facets.clients, "All clients", "operations-client") : null}
          {pick(ids.brand, "Brand", brand, setBrand, options?.brands, "All brands", "operations-brand")}
          {pick(ids.account, "Account", account, setAccount, options?.destinations, "All accounts", "operations-account")}
          <span style={{ alignSelf: "end" }}>
            <ViewSwitch view={view} onChange={setView} />
          </span>
        </div>
        <div style={{ padding: "0 1.25rem 0.75rem" }}>
          <div className="tabs" role="tablist" aria-label="Queues" style={{ flexWrap: "wrap" }}>
            {QUEUES.map((x) => (
              <button key={x.key} type="button" role="tab" className="tab" aria-selected={queue === x.key} onClick={() => (setOffset(0), setQueue(x.key))} data-testid={`operations-queue-${x.key}`}>
                {x.label} <span className="tab-count">{count(x)}</span>
              </button>
            ))}
          </div>
        </div>
        {data?.truncated ? <ContentTruncated testId="operations-truncated" /> : null}
        <div role="tabpanel" data-testid={`operations-panel-${queue}`}>
          <SectionGate state={list.state} retry={list.retry} what={q.label} testId="operations-list-state">
            {(d) =>
              d.items.length === 0 ? (
                <EmptyState title={q.empty} testId="operations-empty">
                  {brand || account || client ? "Only the chosen client, brand and account are shown." : "New items appear here by themselves."}
                </EmptyState>
              ) : (
                <>
                  <ContentItems items={d.items} admin={admin} view={view} onQuick={setQuick} />
                  <div style={{ padding: "0.75rem 1.25rem" }}>
                    <Pager total={d.total} limit={d.limit} offset={d.offset} onChange={setOffset} testId="operations-pager" />
                  </div>
                </>
              )
            }
          </SectionGate>
        </div>
      </section>
      {readOnly ? null : <HoldsList mode={mode} tenant={tenant} brand={brand} admin={admin} />}
      <div className="grid grid-3">
        {admin && !tenant ? (
          <section className="card">
            <EmptyState title="Choose a client" testId="operations-choose-client">
              Storage use, provider use and automations are shown for one client.
            </EmptyState>
          </section>
        ) : (
          <>
            <StorageCard mode={mode} tenant={tenant} />
            {usageTenant ? <ProviderCard mode={mode} tenant={usageTenant} admin={admin} /> : null}
            <AutomationsCard key={`${tenant}/${brand}`} mode={mode} tenant={tenant} brand={brand} mayChange={mayChange} />
          </>
        )}
        <section className="card" aria-labelledby="ops-performance-h">
          <div className="card-head">
            <h2 id="ops-performance-h">Performance</h2>
            <Link className="btn btn-sm" href={admin ? "/platform/clients" : "/analytics"}>
              {admin ? "Clients" : "Analytics"}
            </Link>
          </div>
          <SectionGate state={overview.state} retry={overview.retry} what="Performance" testId="operations-performance-state" rows={1}>
            {(o) => (
              <div className="card-body" data-testid="operations-performance">
                <dl className="kv">
                  <Kv label="Published (verified)" value={o.published_verified} />
                  <Kv label="Views" value={o.performance.views} />
                  <Kv label="Engagement rate" value={o.performance.engagement_rate} />
                </dl>
                <p className="small muted">{o.performance.reason}</p>
              </div>
            )}
          </SectionGate>
        </section>
      </div>
      {quick ? <QuickView key={quick.content_id} contentId={quick.content_id} title={quick.title} tenant={admin ? quick.tenant_id : null} onClose={() => (setQuick(null), list.refresh(), overview.refresh())} /> : null}
    </div>
  );
}

function StorageCard({ mode, tenant }: { mode: ApiMode; tenant: string | null }) {
  const load = useCallback(() => mediaLibraryApi.usage(tenant), [tenant]);
  const usage = useSandbox<LibraryUsage>(mode, load);
  return (
    <section className="card" aria-labelledby="ops-storage-h">
      <div className="card-head">
        <h2 id="ops-storage-h">Storage</h2>
        <Link className="btn btn-sm" href="/media/library">
          Media library
        </Link>
      </div>
      <SectionGate state={usage.state} retry={usage.retry} what="Storage" testId="operations-storage-state" rows={1}>
        {(u) => (
          <dl className="kv card-body" data-testid="operations-storage">
            <Kv label="Files" value={`${formatInt(u.total.files)} (${bytesText(u.total.bytes)})`} />
            <Kv label="Managed store" value={`${formatInt(u.managed.files)} (${bytesText(u.managed.bytes)})`} />
            <Kv label="Failed uploads" value={formatInt(u.brands.reduce((n, b) => n + b.uploads_failed, 0))} />
          </dl>
        )}
      </SectionGate>
    </section>
  );
}

/** What this month used. The services themselves are a page of the platform; the people of a client go to their plan and credits. */
function ProviderCard({ mode, tenant, admin }: { mode: ApiMode; tenant: string; admin: boolean }) {
  const load = useCallback(() => clientsApi.usage(tenant), [tenant]);
  const usage = useSandbox(mode, load);
  return (
    <section className="card" aria-labelledby="ops-provider-h">
      <div className="card-head">
        <h2 id="ops-provider-h">{admin ? "Provider use" : "Use this month"}</h2>
        <Link className="btn btn-sm" href={admin ? "/providers" : "/plan"} data-testid="operations-provider-link">
          {admin ? "Providers" : "Plan and credits"}
        </Link>
      </div>
      <SectionGate state={usage.state} retry={usage.retry} what={admin ? "Provider use" : "Use this month"} testId="operations-provider-state" rows={1}>
        {(u) => (
          <dl className="kv card-body" data-testid="operations-provider">
            <Kv label="Month" value={u.month} />
            <Kv label="Reserved" value={microcredits(u.reserved_ceiling_microcredits)} />
            <Kv label="Monthly limit" value={u.spend_limit_microcredits === null ? null : microcredits(u.spend_limit_microcredits)} />
            <Kv label="Real AI content" value={<Link href="/spending">{u.real_spend_authorized ? "money is allowed" : "no money is allowed"}</Link>} />
          </dl>
        )}
      </SectionGate>
    </section>
  );
}

function AutomationsCard({ mode, tenant, brand, mayChange }: { mode: ApiMode; tenant: string | null; brand: string; mayChange: boolean }) {
  const load = useCallback(() => automationsApi.list(tenant, { brand_id: brand || undefined, limit: 8 }), [tenant, brand]);
  const list = useSandbox(mode, load);
  const a = useAction();
  const [ask, setAsk] = useState<AutomationRow | null>(null);
  const to = ask?.status === "active" ? "paused" : "active";
  return (
    <section className="card" aria-labelledby="ops-automations-h">
      <div className="card-head">
        <h2 id="ops-automations-h">Automations</h2>
        <Link className="btn btn-sm" href="/automations">
          Automation Studio
        </Link>
      </div>
      <SectionGate state={list.state} retry={list.retry} what="Automations" testId="operations-automations-state" rows={1}>
        {(d) =>
          d.items.length === 0 ? (
            <p className="card-body small muted">No automation yet.</p>
          ) : (
            <ul className="list" data-testid="operations-automations">
              {d.items.map((x) => (
                <li key={x.automation_id} className="list-row">
                  <span className="grow">
                    <span className="cell-title">{x.name}</span>
                    <span className="cell-sub">{x.status}</span>
                  </span>
                  {mayChange && (x.status === "active" || (x.status === "paused" && x.approved_version !== null)) ? (
                    <button type="button" className="btn btn-sm" disabled={a.busy} onClick={() => (a.reset(), setAsk(x))} data-testid="operations-automation-toggle">
                      {x.status === "active" ? "Pause" : "Activate"}
                    </button>
                  ) : null}
                </li>
              ))}
            </ul>
          )
        }
      </SectionGate>
      <ActionStatus a={a} testId="operations-automation" />
      {ask ? (
        <ConfirmDialog
          title={`${to === "paused" ? "Pause" : "Activate"} ${ask.name}?`}
          confirmLabel={to === "paused" ? "Pause" : "Activate"}
          busy={a.busy}
          onCancel={() => setAsk(null)}
          onConfirm={() =>
            void a
              .run(async () => `${ask.name} is now ${(await automationsApi.setStatus(tenant, ask.automation_id, to, ask.version)).status}.`)
              .then(() => {
                setAsk(null);
                list.refresh();
              })
          }
        >
          <p>{to === "paused" ? "A paused automation keeps its schedules but starts no runs." : "The approved version runs on its schedules again. Every output still waits for an independent approval."}</p>
        </ConfirmDialog>
      ) : null}
    </section>
  );
}
