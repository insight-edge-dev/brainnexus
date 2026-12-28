"use client";

/** Whose knowledge a page shows: the platform's own, or one client's. Shared by the feed, the library and the question page (Mission 45). */
import Link from "next/link";
import { useCallback, useId, useState, type ReactNode } from "react";
import type { LibraryAgent, LibraryEntries, LibraryEntry } from "../../contracts/generated";
import { clientKnowledgeApi, ldKey, taxonomyAdminApi } from "../../lib/category-intel";
import { BASIS_TEXT, TRUST_TEXT, basesFor, libraryOptions, type Owner } from "../../lib/library-client";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { WHOLE_BRAND, usePropertyLimit } from "../forms/shared";
import { ActionStatus, ConnectedOnly, ScopeBar, useAction, useWorkspaceScope } from "../m37/common";
import { EmptyState, LoadingState, Notice, PageHeader } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";

export type Area = "platform" | "client";

/** Why this person only reads here: the reason of somebody limited to one property goes first. The backend decides (`Library._write`). */
export function OnlyReads({ mode, children }: { mode: ApiMode; children: ReactNode }) {
  const limit = usePropertyLimit(mode, WHOLE_BRAND);
  return limit ? <Notice><span data-testid="knowledge-limit">{limit}</span></Notice> : <Notice>{children}</Notice>;
}
export interface KnowledgePlace {
  owner: Owner;
  /** the brand chosen above the page (client pages only) */
  brandId: string | null;
  brands: { brand_id: string; name: string }[];
  nodes: { node_id: string; path_label: string }[];
  agents: LibraryAgent[];
  options: NonNullable<Awaited<ReturnType<typeof libraryOptions>>>;
  /** changes when another client is chosen, so that nothing of the client before it stays on the page */
  key: string;
}

export function KnowledgePage({ mode, area, title, subtitle, testId, children }: { mode: ApiMode; area: Area; title: string; subtitle: string; testId: string; children: (p: KnowledgePlace) => ReactNode }) {
  const header = <PageHeader eyebrow="Knowledge" title={title} subtitle={subtitle} />;
  if (mode === "offline-demo")
    return (
      <>
        {header}
        <ConnectedOnly what={title} />
      </>
    );
  return (
    <Connected mode={mode} area={area} header={header} testId={testId}>
      {children}
    </Connected>
  );
}

function Connected({ mode, area, header, testId, children }: { mode: ApiMode; area: Area; header: ReactNode; testId: string; children: (p: KnowledgePlace) => ReactNode }) {
  const scope = useWorkspaceScope(mode);
  const id = useId();
  const [client, setClient] = useState(false);
  const own = scope.ctx.state.data?.scopes.map((s) => s.tenant_id) ?? [];
  const clients = scope.options.filter((o) => !own.includes(o.tenant_id));
  const owner: Owner = area === "platform" ? (client && scope.tenantId && !own.includes(scope.tenantId) ? scope.tenantId : null) : scope.tenantId;
  const ready = scope.ctx.state.status === "ok" && (area === "platform" || !!owner) && !(area === "client" && scope.admin && own.includes(owner ?? ""));
  const loadNodes = useCallback(
    async () => (!ready ? [] : (owner === null ? await taxonomyAdminApi.nodes(false) : await clientKnowledgeApi.taxonomy(owner)).nodes.filter((n) => n.effective_status === "active").map((n) => ({ node_id: n.node_id, path_label: n.path_label }))),
    [owner, ready],
  );
  const nodes = useSandbox(mode, loadNodes);
  const options = useSandbox(mode, libraryOptions);
  return (
    <ResourceGate resources={[scope.ctx]} header={header} loadingLabel="Loading your memberships…" rows={1}>
      {() =>
        area === "platform" && !scope.admin ? (
          <>
            {header}
            <Notice tone="warn">Only an administrator of the platform works with the knowledge of all clients.</Notice>
          </>
        ) : (
          <>
            {header}
            {area === "platform" ? (
              <div className="toolbar">
                <div className="field">
                  <label htmlFor={id}>Whose knowledge</label>
                  <select
                    id={id}
                    className="select"
                    value={owner ?? ""}
                    onChange={(e) => {
                      setClient(!!e.target.value);
                      if (e.target.value) scope.select(e.target.value, null);
                    }}
                    data-testid={`${testId}-owner`}
                  >
                    <option value="">Shared: the platform and its subject areas</option>
                    {clients.map((c) => (
                      <option key={c.tenant_id} value={c.tenant_id}>
                        Private: {c.label}
                      </option>
                    ))}
                  </select>
                </div>
                <p className="small muted" style={{ alignSelf: "end", margin: 0 }}>
                  {owner ? "Only this client reads its private knowledge. Each look into it is recorded." : "Every client that works in the subject area can read this."}
                </p>
              </div>
            ) : (
              <ScopeBar scope={scope} testId={`${testId}-scope`} />
            )}
            {!ready && !scope.settled ? (
              <LoadingState label="Loading the clients…" rows={2} />
            ) : !ready ? (
              <EmptyState icon="users" title={scope.admin ? "Choose a client." : "You are not a member of an organization yet."} testId={`${testId}-no-client`} />
            ) : (
              <ResourceGate resources={[nodes, options]} header={null} loadingLabel="Loading subject areas…" rows={2}>
                {() => <div data-testid={testId}>{children({ owner, brandId: scope.brandId, brands: owner === null ? [] : scope.brands, nodes: nodes.state.data!, agents: options.state.data!.agents, options: options.state.data!, key: owner ?? "platform" })}</div>}
              </ResourceGate>
            )}
          </>
        )
      }
    </ResourceGate>
  );
}

/**
 * What is fed for a whole client is used by a brand only after the client's administrator allowed it. Whoever does not know
 * that would see "in use" and wonder why nobody finds it: said wherever it matters, with the way to allow it.
 */
export function BrandAccess({ place, d, brandId, onChanged }: { place: KnowledgePlace; d: LibraryEntries; brandId?: string; onChanged: () => void }) {
  const a = useAction();
  const shut = (d.brands_without_access ?? []).filter((b) => !brandId || b.brand_id === brandId);
  if (place.owner === null || (!shut.length && !a.done && !a.error)) return null;
  const names = shut.map((b) => b.name).join(", ");
  const allow = (list: typeof shut) =>
    a.run(async () => {
      try {
        for (const b of list) await clientKnowledgeApi.grant(place.owner!, b.brand_id, { node_id: null, reason: "allowed on the knowledge pages" }, ldKey("grant"));
      } finally {
        onChanged();
      }
      return `${list.map((b) => b.name).join(", ")} may use the knowledge of the whole client now.`;
    });
  return (
    <div className="stack" data-testid="brand-access">
      {shut.length ? (
        <Notice tone="warn">
          <div className="stack" style={{ gap: "0.5rem" }}>
            <span>
              {names} {shut.length === 1 ? "does" : "do"} not use what is fed for the whole client{shut.every((b) => b.partly) ? ", except in some subject areas" : ""}. A brand finds it only after the administrator of the client allowed it. What is fed for one brand alone needs no permission.
            </span>
            {d.may_feed.all ? (
              <div className="btn-row">
                {shut.length > 1 ? (
                  <button type="button" className="btn btn-sm btn-primary" disabled={a.busy} onClick={() => allow(shut)} data-testid="brand-access-all">
                    Allow all {shut.length}
                  </button>
                ) : null}
                {shut.slice(0, 8).map((b) => (
                  <button key={b.brand_id} type="button" className="btn btn-sm" disabled={a.busy} onClick={() => allow([b])} data-testid="brand-access-one">
                    Allow {b.name}
                  </button>
                ))}
                <Link className="btn btn-sm btn-ghost" href="/intelligence/knowledge">
                  See and take back permissions
                </Link>
              </div>
            ) : null}
          </div>
        </Notice>
      ) : null}
      <ActionStatus a={a} testId="brand-access" />
    </div>
  );
}

/** What a person states about an entry; the same fields when it is added and when it is changed. */
export interface DetailsForm {
  brand: string;
  node: string;
  tags: string;
  agents: string[];
  owner: string;
  trust: LibraryEntry["trust"];
  basis: LibraryEntry["permission_basis"];
  from: string;
  until: string;
}
export const emptyDetails = (owner: Owner, brand = ""): DetailsForm => ({ brand, node: "", tags: "", agents: [], owner: "", trust: "normal", basis: owner === null ? "own_property" : "client_supplied", from: "", until: "" });

export function DetailsFields({ place, value, onChange, fixedBrand, disabled, short }: { place: KnowledgePlace; value: DetailsForm; onChange: (v: DetailsForm) => void; fixedBrand?: string | null; disabled?: boolean; /** only for whom and which subject stand open; the rest has a good answer already */ short?: boolean }) {
  const id = useId();
  const set = <K extends keyof DetailsForm>(k: K, v: DetailsForm[K]) => onChange({ ...value, [k]: v });
  const shared = place.owner === null;
  const first = (
    <>
      {shared ? null : (
        <div className="field">
          <label htmlFor={`${id}-b`}>For whom</label>
          <select id={`${id}-b`} className="select" value={value.brand} disabled={disabled} onChange={(e) => set("brand", e.target.value)} data-testid="details-brand">
            {fixedBrand ? null : <option value="">The whole client, all its brands</option>}
            {place.brands.filter((b) => !fixedBrand || b.brand_id === fixedBrand).map((b) => (
              <option key={b.brand_id} value={b.brand_id}>
                Only {b.name}
              </option>
            ))}
          </select>
        </div>
      )}
      <div className="field">
        <label htmlFor={`${id}-n`}>Subject area</label>
        <select id={`${id}-n`} className="select" value={value.node} disabled={disabled} onChange={(e) => set("node", e.target.value)} data-testid="details-node">
          <option value="">{shared ? "Every subject (for all clients)" : "No particular subject"}</option>
          {place.nodes.map((n) => (
            <option key={n.node_id} value={n.node_id}>
              {n.path_label}
            </option>
          ))}
        </select>
      </div>
    </>
  );
  const more = (
    <>
      <div className="field">
        <label htmlFor={`${id}-t`}>How far do you trust it?</label>
        <select id={`${id}-t`} className="select" value={value.trust} disabled={disabled} onChange={(e) => set("trust", e.target.value as DetailsForm["trust"])} data-testid="details-trust">
          {Object.entries(TRUST_TEXT).map(([k, t]) => (
            <option key={k} value={k}>
              {t}
            </option>
          ))}
        </select>
      </div>
      <div className="field">
        <label htmlFor={`${id}-p`}>Why may we use it?</label>
        <select id={`${id}-p`} className="select" value={value.basis} disabled={disabled} onChange={(e) => set("basis", e.target.value as DetailsForm["basis"])} data-testid="details-basis">
          {basesFor(place.owner).map((k) => (
            <option key={k} value={k}>
              {BASIS_TEXT[k]}
            </option>
          ))}
        </select>
      </div>
      <div className="field">
        <label htmlFor={`${id}-g`}>Keywords (separated by commas)</label>
        <input id={`${id}-g`} className="input" value={value.tags} maxLength={600} disabled={disabled} onChange={(e) => set("tags", e.target.value)} data-testid="details-tags" />
      </div>
      <div className="field">
        <label htmlFor={`${id}-o`}>Who looks after it (empty: you)</label>
        <input id={`${id}-o`} className="input" value={value.owner} maxLength={200} disabled={disabled} onChange={(e) => set("owner", e.target.value)} data-testid="details-owner" />
      </div>
      <div className="field">
        <label htmlFor={`${id}-f`}>Valid from</label>
        <input id={`${id}-f`} type="date" className="input" value={value.from} disabled={disabled} onChange={(e) => set("from", e.target.value)} data-testid="details-from" />
      </div>
      <div className="field">
        <label htmlFor={`${id}-u`}>Valid until (the last day)</label>
        <input id={`${id}-u`} type="date" className="input" value={value.until} min={value.from || undefined} disabled={disabled} onChange={(e) => set("until", e.target.value)} data-testid="details-until" />
        <span className="field-hint">After this day it is not used any more.</span>
      </div>
      <div className="span-2">
        <AgentChoice agents={place.agents} chosen={value.agents} disabled={disabled} onChange={(a) => set("agents", a)} />
      </div>
    </>
  );
  if (!short)
    return (
      <div className="form-grid">
        {first}
        {more}
      </div>
    );
  return (
    <div className="stack">
      <div className="form-grid">{first}</div>
      <details className="card fold" data-testid="details-more">
        <summary>
          More, if you want: {TRUST_TEXT[value.trust].split(":")[0].toLowerCase()} trust, {value.until ? `valid until ${value.until}` : "always valid"}, {value.agents.length ? "for some agents" : "for all agents"}
        </summary>
        <div className="card-body">
          <div className="form-grid">{more}</div>
        </div>
      </details>
    </div>
  );
}

function AgentChoice({ agents, chosen, disabled, onChange }: { agents: LibraryAgent[]; chosen: string[]; disabled?: boolean; onChange: (a: string[]) => void }) {
  const [q, setQ] = useState("");
  const names = agents.filter((a) => chosen.includes(a.role_id)).map((a) => a.name);
  const shown = agents.filter((a) => `${a.name} ${a.department}`.toLowerCase().includes(q.trim().toLowerCase()));
  return (
    <details className="card fold" data-testid="details-agents">
      <summary>{chosen.length ? `Only for: ${names.slice(0, 3).join(", ")}${names.length > 3 ? ` and ${names.length - 3} more` : ""}` : "For all agents"}</summary>
      <div className="card-body stack">
        <div className="row">
          <input className="input" style={{ flex: 1 }} type="search" aria-label="Search an agent" placeholder="Search an agent" value={q} onChange={(e) => setQ(e.target.value)} />
          <button type="button" className="btn btn-sm" disabled={disabled || !chosen.length} onClick={() => onChange([])} data-testid="details-agents-all">
            For all agents
          </button>
        </div>
        <div className="form-grid" style={{ maxHeight: 220, overflowY: "auto" }}>
          {shown.map((a) => (
            <label key={a.role_id} className="check-row">
              <input type="checkbox" checked={chosen.includes(a.role_id)} disabled={disabled} onChange={(e) => onChange(e.target.checked ? [...chosen, a.role_id] : chosen.filter((x) => x !== a.role_id))} />
              <span>
                {a.name} <span className="muted">· {a.department}</span>
              </span>
            </label>
          ))}
          {shown.length === 0 ? <p className="muted small">No agent has this name.</p> : null}
        </div>
      </div>
    </details>
  );
}
