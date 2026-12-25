"use client";

/**
 * /intelligence/knowledge: the three knowledge levels of one brand (Mission 41 Lane D, operator-approved beyond RC4;
 * sandbox, pre-T00): shared industry knowledge (independently approved), private client intelligence (per-brand
 * grant only) and brand memory, plus the deterministic, authorization-first composer that the Central Brain uses.
 * The composer preview calls POST /category-knowledge/compose: authorization and scope are applied before any
 * vector search, every item carries its provenance, and synthetic embeddings are labelled. Brand memory stays
 * internal: client viewers compose the shared and client levels only. Tabs: overview + composer, private
 * intelligence and promotions, brand grants, shared knowledge, client sources.
 */
import { useCallback, useId, useState } from "react";
import type { BrandNiches, ClientTaxonomy, ComposeOut } from "../../contracts/generated";
import { KNOWLEDGE_LEVELS, LEVEL_TEXT, candidateText, clientKnowledgeApi, knowledgeFreshnessText, knowledgeFreshnessTone, ldKey, usageText, type KnowledgeLevel } from "../../lib/category-intel";
import { humanize } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { countText } from "../../lib/reported";
import { roleBlock, ROLE_REQUIREMENTS } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { FormErrors } from "../forms/shared";
import { ConnectedOnly, ScopeBar, useAction, useWorkspaceScope } from "../m37/common";
import { EmptyState, KpiCard } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { InsightsPanel, QuarantinePanel, SourceHealthPanel } from "../m43/KnowledgeOps";
import { BrandGrantsPanel, ClientIntelPanel, ClientSharedPanel } from "./ClientKnowledgePanels";
import { KnowledgeSourcesPanel } from "./KnowledgeSources";
import { MeaningPanel, SearchModeLine } from "./SearchByMeaning";
import { LabelLine, LdHeader, LdStatus, LdTabs, LevelBadge, NoBrandInScope, ScopeNote, SyntheticMark, ToneBadge } from "./common";

type Tab = "overview" | "private" | "grants" | "shared" | "sources" | "insights" | "review";
const TABS: { key: Tab; label: string }[] = [
  { key: "overview", label: "Overview & composer" },
  { key: "private", label: "Private intelligence" },
  { key: "grants", label: "Brand grants" },
  { key: "shared", label: "Shared knowledge" },
  { key: "sources", label: "Client sources" },
  { key: "insights", label: "Insights" },
  { key: "review", label: "Review & health" },
];

function Header() {
  return (
    <LdHeader
      area="client"
      title="Knowledge levels"
      subtitle="What the Central Brain may know about this brand's category, level by level, and exactly which items the deterministic composer would hand it for a query."
      actions={<LdTabs area="client" current="/intelligence/knowledge" />}
    />
  );
}

export function KnowledgeLevelsView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo")
    return (
      <>
        <Header />
        <ConnectedOnly what="The knowledge levels view" />
      </>
    );
  return <Connected mode={mode} />;
}

function Connected({ mode }: { mode: ApiMode }) {
  const scope = useWorkspaceScope(mode);
  const tenant = scope.tenantId;
  const brand = scope.brandId;
  const [tab, setTab] = useState<Tab>("overview");
  const loadTax = useCallback(() => (tenant ? clientKnowledgeApi.taxonomy(tenant) : Promise.resolve(null as ClientTaxonomy | null)), [tenant]);
  const tax = useSandbox(mode, loadTax);
  const loadNiches = useCallback(() => (tenant && brand ? clientKnowledgeApi.niches(tenant, brand) : Promise.resolve(null as BrandNiches | null)), [tenant, brand]);
  const niches = useSandbox(mode, loadNiches);
  const block = roleBlock(scope.roles, ROLE_REQUIREMENTS.clientAdmin);
  const clientViewer = !!scope.roles && scope.roles.includes("client_viewer") && !scope.roles.some((r) => r !== "client_viewer");
  return (
    <ResourceGate resources={[scope.ctx]} header={<Header />} loadingLabel="Loading your memberships…" rows={1}>
      {() => (
        <>
          <Header />
          <ScopeBar scope={scope} testId="knowledge-scope" />
          {!tenant || !brand ? (
            <NoBrandInScope loading={scope.client.state.status === "loading"} testId="knowledge-no-brand" />
          ) : (
            <ResourceGate resources={[tax, niches]} header={null} loadingLabel="Loading the brand's category…" rows={2}>
              {() => {
                const t = tax.state.data as ClientTaxonomy;
                const n = niches.state.data as BrandNiches;
                const nodes = t.nodes;
                return (
                  <>
                    <div className="row section" style={{ gap: "0.5rem", flexWrap: "wrap" }} data-testid="knowledge-niches">
                      <span className="small muted">Brand niches:</span>
                      {n.selections.length === 0 ? (
                        <span className="small muted">none selected (category knowledge does not reach this brand)</span>
                      ) : (
                        n.selections.map((s) => (
                          <span key={s.selection_id} className="pill">
                            {s.node?.path_label ?? "node not reported"}
                            {s.is_primary ? " · primary" : ""}
                            {!s.usable ? " · not usable" : ""}
                          </span>
                        ))
                      )}
                    </div>
                    <nav className="tabs section" aria-label="Knowledge sections" role="tablist">
                      {TABS.map((x) => (
                        <button key={x.key} type="button" role="tab" className="tab" aria-selected={tab === x.key} onClick={() => setTab(x.key)} data-testid={`knowledge-tab-${x.key}`}>
                          {x.label}
                        </button>
                      ))}
                    </nav>
                    <div className="section">
                      {tab === "overview" ? <Overview key={`${tenant}|${brand}`} mode={mode} adminBlock={block} tenant={tenant} brand={brand} grants={n.active_knowledge_grants} clientViewer={clientViewer} platform={!!scope.roles?.includes("platform_admin")} /> : null}
                      {tab === "private" ? <ClientIntelPanel key={`${tenant}|${brand}`} mode={mode} tenant={tenant} brand={brand} nodes={nodes} blocked={block} /> : null}
                      {tab === "grants" ? <BrandGrantsPanel key={`${tenant}|${brand}`} mode={mode} tenant={tenant} brand={brand} nodes={nodes} blocked={block} /> : null}
                      {tab === "shared" ? <ClientSharedPanel key={tenant} mode={mode} tenant={tenant} /> : null}
                      {tab === "sources" ? <KnowledgeSourcesPanel key={tenant} mode={mode} target={{ level: "client", tenantId: tenant }} nodes={nodes} blocked={block} /> : null}
                      {tab === "insights" ? <InsightsPanel key={`${tenant}|${brand}`} mode={mode} tenant={tenant} brand={brand} /> : null}
                      {tab === "review" ? (
                        <div className="stack">
                          {clientViewer || block ? (
                            <p className="small muted" data-testid="quarantine-internal">The quarantine is internal: it is reviewed by the client&apos;s administrators.</p>
                          ) : (
                            <QuarantinePanel key={`q|${tenant}`} mode={mode} level="client" tenantKey={tenant} blocked={block} />
                          )}
                          <SourceHealthPanel key={`h|${tenant}`} mode={mode} level="client" tenantKey={tenant} />
                        </div>
                      ) : null}
                    </div>
                  </>
                );
              }}
            </ResourceGate>
          )}
          <LabelLine />
        </>
      )}
    </ResourceGate>
  );
}

function Overview({ mode, adminBlock, tenant, brand, grants, clientViewer, platform }: { mode: ApiMode; adminBlock: string | null; tenant: string; brand: string; grants: number; clientViewer: boolean; platform: boolean }) {
  const id = useId();
  const [query, setQuery] = useState("");
  const [k, setK] = useState(8);
  const [levels, setLevels] = useState<KnowledgeLevel[]>(clientViewer ? ["shared", "client"] : ["shared", "client", "brand"]);
  const [out, setOut] = useState<ComposeOut | null>(null);
  const a = useAction();
  const errors: string[] = [];
  if (query.trim().length < 1 || query.length > 4000) errors.push("Query: 1–4000 characters.");
  if (!Number.isInteger(k) || k < 1 || k > 30) errors.push("Items: a whole number from 1 to 30.");
  if (levels.length === 0) errors.push("Choose at least one level.");
  return (
    <div className="stack">
      <div className="grid grid-3" data-testid="knowledge-levels">
        {KNOWLEDGE_LEVELS.map((lv) => (
          <section key={lv} className="card card-pad stack" data-testid={`level-card-${lv}`}>
            <div>
              <LevelBadge level={lv} />
            </div>
            <p className="small" style={{ margin: 0 }}>
              {LEVEL_TEXT[lv].rule}
            </p>
            {lv === "client" ? <p className="small muted">Active grants for this brand: {countText(grants)}</p> : null}
            {lv === "brand" ? <p className="small muted">{clientViewer ? "Internal: client viewers do not see brand memory text." : "Managed in Brand Memory; trusted items need an independent review."}</p> : null}
          </section>
        ))}
      </div>
      <section className="card" aria-labelledby={`${id}-h`}>
        <div className="card-head">
          <div>
            <h2 id={`${id}-h`}>Composer preview</h2>
            <p className="small muted">The same single, deterministic composer the Central Brain calls: authorization first, then retrieval, then ranking by the active weights.</p>
          </div>
        </div>
        <form
          className="card-body stack"
          onSubmit={(e) => {
            e.preventDefault();
            if (errors.length) return;
            a.run(async () => {
              const r = await clientKnowledgeApi.compose({ tenant_id: tenant, brand_id: brand, query: query.trim(), k, levels }, ldKey("compose"));
              setOut(r);
              return null;
            });
          }}
        >
          <div className="form-grid">
            <div className="field span-2">
              <label htmlFor={`${id}-q`}>Query (for example a topic the brand plans to cover)</label>
              <input id={`${id}-q`} className="input" value={query} maxLength={4000} onChange={(e) => setQuery(e.target.value)} data-testid="compose-query" />
            </div>
            <div className="field">
              <label htmlFor={`${id}-k`}>Items</label>
              <input id={`${id}-k`} className="input" type="number" min={1} max={30} value={k} onChange={(e) => setK(Number(e.target.value))} />
            </div>
            <fieldset className="field" style={{ border: 0, padding: 0, margin: 0 }}>
              <legend className="small">Levels</legend>
              <div className="row" style={{ gap: "0.75rem", flexWrap: "wrap" }}>
                {KNOWLEDGE_LEVELS.map((lv) => (
                  <label key={lv} className="check-row">
                    <input
                      type="checkbox"
                      checked={levels.includes(lv)}
                      disabled={lv === "brand" && clientViewer}
                      onChange={(e) => setLevels((s) => (e.target.checked ? [...s, lv] : s.filter((x) => x !== lv)))}
                      data-testid={`compose-level-${lv}`}
                    />{" "}
                    {LEVEL_TEXT[lv].title}
                  </label>
                ))}
              </div>
            </fieldset>
          </div>
          <FormErrors errors={query ? errors : []} testId="compose-errors" />
          <LdStatus a={a} testId="compose" />
          <button type="submit" className="btn btn-primary btn-sm" disabled={a.busy || errors.length > 0} data-testid="compose-submit">
            {a.busy ? "Composing…" : "Compose"}
          </button>
          <ScopeNote>Nothing is generated: this lists stored knowledge only. A provider is asked only for the search by meaning, and only when the owner has authorized it.</ScopeNote>
        </form>
        {out ? <ComposeResult out={out} /> : null}
      </section>
      {platform ? (
        <p className="small muted" data-testid="meaning-client-team">Preparing this client&apos;s knowledge for the search by meaning is done by the client&apos;s own team.</p>
      ) : clientViewer ? null : <MeaningPanel key={`m|${brand}|${adminBlock ? "b" : "cb"}`} mode={mode} brand={brand} levels={adminBlock ? ["brand"] : ["client", "brand"]} blocked={null} />}
    </div>
  );
}

function ComposeResult({ out }: { out: ComposeOut }) {
  return (
    <div className="card-body stack" data-testid="compose-result" style={{ borderTop: "1px solid var(--border)" }}>
      <div className="grid grid-kpi">
        {KNOWLEDGE_LEVELS.map((lv) => (
          <KpiCard key={lv} icon="database" label={`${LEVEL_TEXT[lv].title} candidates`} value={candidateText(out.candidates, lv)} testId={`compose-candidates-${lv}`} />
        ))}
        <KpiCard icon="shield" label="Quarantined" value={countText(out.quarantined.length)} note="instruction-like text, never handed to an agent" />
      </div>
      <SearchModeLine search={out.search} />
      <p className="small muted" style={{ margin: 0 }} data-testid="compose-meta">
        Composer <code>{out.composer_version}</code> · weights from <code>{out.weights_source}</code> ({Object.entries(out.weights).map(([key, v]) => `${key} ${v}`).join(", ")}) · niches {out.niches.length} · grants {out.grants.length}
      </p>
      {out.items.length === 0 ? (
        <EmptyState icon="search" title="No item in scope for this query." testId="compose-empty">
          Nothing is shown in its place: the brand has no niche, no grant or no approved knowledge for these levels.
        </EmptyState>
      ) : (
        <ol className="list" data-testid="compose-items">
          {out.items.map((i, idx) => (
            <li key={i.item_ref} className="list-row" style={{ alignItems: "flex-start" }} data-testid="compose-item" data-level={i.level} data-usage={i.usage}>
              <span className="badge badge-neutral">{idx + 1}</span>
              <div className="grow stack" style={{ gap: "0.25rem" }}>
                <div className="list-title">
                  {i.title ?? "untitled"} <LevelBadge level={i.level} /> <SyntheticMark synthetic={i.synthetic} />
                </div>
                <div className="small muted">{i.content.slice(0, 260)}</div>
                <div className="small" data-testid="compose-found-by">
                  {i.found_by?.length ? `Found by: ${i.found_by.join(", ")}` : i.meaning ? "" : "No word of the question is in it: only here because nothing better is stored."}
                  {i.meaning ? ` ${i.found_by?.length ? "· " : ""}Close in meaning` : ""}
                </div>
                <div className="list-sub">
                  score {i.score.toFixed(3)} · relevance {i.relevance.toFixed(3)} · <ToneBadge tone={knowledgeFreshnessTone(i.provenance.freshness)}>{knowledgeFreshnessText(i.provenance.freshness)}</ToneBadge> · {usageText(i.usage)}
                </div>
                <div className="list-sub">
                  {i.provenance.node_path ?? "no node"} · {i.provenance.source_label ?? "source not reported"} ({humanize(i.provenance.source_kind ?? "")}) · permission {humanize(i.provenance.permission_basis ?? "not reported")} · access{" "}
                  <code>{i.provenance.access_basis}</code>
                </div>
              </div>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
