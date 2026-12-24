"use client";

/**
 * /workspace/niches: brand niche selection (Mission 41 Lane D, operator-approved beyond RC4; sandbox, pre-T00).
 * A brand selects up to the backend's maximum of niches inside the taxonomy subtrees the platform authorized for its
 * client; one is primary. GET /clients/{tenant_id}/taxonomy · GET/PUT /clients/{tenant_id}/brands/{brand_id}/niches.
 * Reading needs a principal of the client (a brand-scoped principal sees only its own brand); changing needs a human
 * tenant_admin of the client. The backend re-checks every node against the authorized subtrees
 * (NICHE_NOT_AUTHORIZED) and row-level security pins every row to its client and brand.
 */
import { useCallback, useState } from "react";
import type { BrandNiches, ClientTaxonomy, TaxonomyNodeOut } from "../../contracts/generated";
import { buildTree, clientKnowledgeApi, flattenTree, nicheErrors, sameDraft, toggleNiche, type NicheDraft } from "../../lib/category-intel";
import { formatUtc, humanize } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { countText } from "../../lib/reported";
import { roleBlock, ROLE_REQUIREMENTS } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { FormErrors } from "../forms/shared";
import { ConnectedOnly, RoleNote, ScopeBar, useAction, useWorkspaceScope } from "../m37/common";
import { SyntheticLabel } from "../SyntheticLabel";
import { EmptyState, KpiCard } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { LabelLine, LdHeader, LdStatus, LdTabs, NoBrandInScope, ScopeNote, ToneBadge } from "./common";

function Header() {
  return (
    <LdHeader
      area="client"
      title="Brand niches"
      subtitle="Place each brand in the category taxonomy: pick its niches inside the subtrees your platform administrator authorized for your organization, and mark one as primary. Category knowledge, collection and the Central Brain follow this selection."
      actions={<LdTabs area="client" current="/workspace/niches" />}
    />
  );
}

export function BrandNichesView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo")
    return (
      <>
        <Header />
        <ConnectedOnly what="Brand niche selection" />
      </>
    );
  return <Connected mode={mode} />;
}

function Connected({ mode }: { mode: ApiMode }) {
  const scope = useWorkspaceScope(mode);
  const tenant = scope.tenantId;
  const brand = scope.brandId;
  const loadTax = useCallback(() => (tenant ? clientKnowledgeApi.taxonomy(tenant) : Promise.resolve(null as ClientTaxonomy | null)), [tenant]);
  const tax = useSandbox(mode, loadTax);
  const loadNiches = useCallback(() => (tenant && brand ? clientKnowledgeApi.niches(tenant, brand) : Promise.resolve(null as BrandNiches | null)), [tenant, brand]);
  const niches = useSandbox(mode, loadNiches);
  const refreshNiches = niches.refresh;
  const block = roleBlock(scope.roles, ROLE_REQUIREMENTS.clientAdmin);
  return (
    <ResourceGate resources={[scope.ctx]} header={<Header />} loadingLabel="Loading your memberships…" rows={1}>
      {() => (
        <>
          <Header />
          <ScopeBar scope={scope} testId="niches-scope" />
          {!tenant || !brand ? (
            <NoBrandInScope loading={scope.client.state.status === "loading"} testId="niches-no-brand">
              This principal holds no membership with a brand. A client administrator adds brands in the workspace.
            </NoBrandInScope>
          ) : (
            <ResourceGate resources={[tax, niches]} header={null} loadingLabel="Loading the brand's niches…" rows={2}>
              {() => {
                const t = tax.state.data as ClientTaxonomy;
                const n = niches.state.data as BrandNiches;
                return (
                  <>
                    <div className="grid grid-kpi section">
                      <KpiCard icon="lock" label="Authorized subtrees" value={countText(t.authorizations.length)} note="granted by the platform" />
                      <KpiCard icon="layers" label="Usable nodes" value={countText(n.available.length)} note="inside the authorized subtrees" />
                      <KpiCard icon="brand" label="Selected niches" value={countText(n.selections.length)} note={`at most ${n.max_selections}`} />
                      <KpiCard icon="database" label="Client-knowledge grants" value={countText(n.active_knowledge_grants)} note="active grants for this brand" />
                    </div>
                    <NicheEditor key={`${tenant}|${brand}`} tenant={tenant} brand={brand} data={n} blocked={block} onSaved={refreshNiches} />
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

function NicheEditor({ tenant, brand, data, blocked, onSaved }: { tenant: string; brand: string; data: BrandNiches; blocked: string | null; onSaved: () => void }) {
  const initial: NicheDraft = {
    node_ids: data.selections.map((s) => s.node_id),
    primary_node_id: data.selections.find((s) => s.is_primary)?.node_id ?? null,
  };
  const [draft, setDraft] = useState<NicheDraft>(initial);
  const [last, setLast] = useState<BrandNiches["changes"] | null>(null);
  const a = useAction();
  const usable = new Set(data.available.map((x) => x.node_id));
  // Selections that are no longer usable (node retired or authorization revoked) can only be removed.
  const errors = nicheErrors({ ...draft, node_ids: draft.node_ids.filter((id) => usable.has(id)) }, data.max_selections, usable);
  const keptUnusable = draft.node_ids.filter((id) => !usable.has(id));
  const rows = flattenTree(buildTree(data.available));
  const dirty = !sameDraft(draft, initial);
  const byId = new Map<string, TaxonomyNodeOut>(data.available.map((x) => [x.node_id, x]));
  for (const s of data.selections) if (s.node) byId.set(s.node_id, s.node);
  return (
    <div className="grid grid-2 section" style={{ alignItems: "start" }}>
      <section className="card" aria-labelledby="niche-pick-h">
        <div className="card-head">
          <div>
            <h2 id="niche-pick-h">Authorized taxonomy</h2>
            <p className="small muted">Tick the nodes this brand works in. Niche-level nodes give the sharpest knowledge; broader nodes include everything below them.</p>
          </div>
        </div>
        <div className="card-body">
          {rows.length === 0 ? (
            <EmptyState icon="lock" title="Nothing is authorized for this client yet." testId="niches-none-authorized">
              A platform administrator authorizes taxonomy subtrees per client (Platform → Client taxonomy access).
            </EmptyState>
          ) : (
            <ul className="list" data-testid="niche-options">
              {rows.map((r) => {
                const on = draft.node_ids.includes(r.node.node_id);
                return (
                  <li key={r.node.node_id} className="list-row" style={{ paddingLeft: `${0.75 + r.depth * 1.2}rem` }} data-testid="niche-option" data-level={r.node.level}>
                    <label className="check-row grow">
                      <input type="checkbox" checked={on} disabled={!!blocked} onChange={() => setDraft((d) => toggleNiche(d, r.node.node_id))} aria-label={`Select ${r.node.path_label}`} />
                      <span>
                        <span className="list-title">{r.node.name}</span> <span className="badge badge-neutral">{humanize(r.node.level)}</span>
                        {r.node.sandbox_seed ? <> <SyntheticLabel /></> : null}
                      </span>
                    </label>
                    {on ? (
                      <label className="check-row small">
                        <input type="radio" name={`primary-${brand}`} checked={draft.primary_node_id === r.node.node_id} disabled={!!blocked} onChange={() => setDraft((d) => ({ ...d, primary_node_id: r.node.node_id }))} /> primary
                      </label>
                    ) : null}
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </section>
      <section className="card" aria-labelledby="niche-sel-h">
        <div className="card-head">
          <h2 id="niche-sel-h">This brand&apos;s selection</h2>
        </div>
        <form
          className="card-body stack"
          onSubmit={(e) => {
            e.preventDefault();
            if (blocked || errors.length || !dirty) return;
            a.run(async () => {
              const keep = draft.node_ids.filter((id) => usable.has(id));
              const primary = draft.primary_node_id && keep.includes(draft.primary_node_id) ? draft.primary_node_id : (keep[0] ?? null);
              const out = await clientKnowledgeApi.setNiches(tenant, brand, { node_ids: keep, primary_node_id: primary });
              setDraft({ node_ids: keep, primary_node_id: primary });
              setLast(out.changes ?? null);
              onSaved();
              return `Saved: ${out.changes?.added.length ?? 0} added, ${out.changes?.removed.length ?? 0} removed.`;
            });
          }}
        >
          {draft.node_ids.length === 0 ? (
            <p className="muted small" data-testid="niches-empty">
              No niche selected: category knowledge does not reach this brand.
            </p>
          ) : (
            <ul className="list" data-testid="niche-selected">
              {draft.node_ids.map((id) => {
                const node = byId.get(id);
                const sel = data.selections.find((s) => s.node_id === id);
                return (
                  <li key={id} className="list-row" style={{ padding: "0.45rem 0" }} data-testid="niche-selected-item" data-usable={usable.has(id) ? "true" : "false"}>
                    <div className="grow">
                      <div className="list-title">
                        {node?.path_label ?? "node not reported"} {draft.primary_node_id === id ? <ToneBadge tone="ok">Primary</ToneBadge> : null}
                      </div>
                      <div className="list-sub">
                        {sel ? <>selected by {sel.selected_by} · {formatUtc(sel.selected_at)}</> : "new (not saved yet)"}
                        {!usable.has(id) ? <> · not usable: {sel?.unusable_reason ?? "outside the authorized subtrees"}</> : null}
                      </div>
                    </div>
                    <button type="button" className="btn btn-sm" disabled={!!blocked} onClick={() => setDraft((d) => toggleNiche(d, id))}>
                      Remove
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
          {keptUnusable.length ? (
            <p className="small muted" data-testid="niches-unusable-note">
              {keptUnusable.length} selection(s) are no longer usable (retired node or revoked authorization). Remove them; saving keeps no unusable selection.
            </p>
          ) : null}
          <FormErrors errors={errors} testId="niches-errors" />
          <RoleNote reason={blocked} testId="niches-role-note" />
          <LdStatus a={a} testId="niches" />
          {last && (last.added.length || last.removed.length) ? (
            <p className="small muted" data-testid="niches-changes">
              Recorded in the audit trail: {last.added.length} added, {last.removed.length} removed.
            </p>
          ) : null}
          <div className="btn-row">
            <button type="submit" className="btn btn-primary" disabled={!!blocked || a.busy || errors.length > 0 || !dirty} data-testid="niches-save">
              {a.busy ? "Saving…" : "Save niches"}
            </button>
            <button type="button" className="btn" disabled={!dirty || a.busy} onClick={() => setDraft(initial)}>
              Undo changes
            </button>
          </div>
          <ScopeNote>Changing the niches needs a human tenant_admin of the client; the backend re-checks every node against the authorized subtrees.</ScopeNote>
        </form>
      </section>
    </div>
  );
}
