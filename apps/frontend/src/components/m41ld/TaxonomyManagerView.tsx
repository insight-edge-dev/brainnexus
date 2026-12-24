"use client";

/**
 * /platform/taxonomy: the Super Admin taxonomy manager (Mission 41 Lane D, operator-approved beyond RC4; sandbox,
 * pre-T00). Industry → Category → Subcategory → Niche, fully dynamic: create, rename, edit keywords, move, retire and
 * restore (nothing is ever deleted; every change is a new version with its actor and reason).
 * GET/POST /platform/taxonomy/nodes · GET/PATCH /platform/taxonomy/nodes/{id} · POST …/{id}/move|retire|restore ·
 * POST /platform/taxonomy/seed (the synthetic sandbox seed). Only a human platform_admin may use it; the backend
 * refuses everyone else (PLATFORM_ADMIN_REQUIRED) and records a K01 audit event for every change.
 */
import { useCallback, useId, useState } from "react";
import type { TaxonomyNodeDetail, TaxonomyNodeList, TaxonomyNodeOut, TaxonomyNodeUpdate } from "../../contracts/generated";
import {
  PARENT_LEVEL,
  buildTree,
  childLevel,
  filterNodes,
  flattenTree,
  isLevel,
  ldKey,
  levelCounts,
  moveTargets,
  nodeFormErrors,
  parseKeywords,
  slugify,
  taxonomyAdminApi,
  type TaxonomyLevel,
} from "../../lib/category-intel";
import { formatUtc, humanize } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { countText } from "../../lib/reported";
import { roleBlock } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { FormErrors, useActorRoles } from "../forms/shared";
import { ConnectedOnly, ReasonDialog, RoleNote, useAction, type Action } from "../m37/common";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, KpiCard } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { LabelLine, LdHeader, LdStatus, LdTabs, ToneBadge } from "./common";

const ADMIN = { anyOf: ["platform_admin"], what: "Taxonomy management" } as const;

function Header() {
  return (
    <LdHeader
      area="platform"
      title="Category taxonomy"
      subtitle="The dynamic Industry → Category → Subcategory → Niche taxonomy every client and brand is placed in. Changes are versioned and audited; a retired node stays readable but is no longer usable."
      actions={<LdTabs area="platform" current="/platform/taxonomy" />}
    />
  );
}

export function TaxonomyManagerView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo")
    return (
      <>
        <Header />
        <ConnectedOnly what="Taxonomy management" />
      </>
    );
  return <Connected mode={mode} />;
}

function Connected({ mode }: { mode: ApiMode }) {
  const load = useCallback(() => taxonomyAdminApi.nodes(true), []);
  const list = useSandbox<TaxonomyNodeList>(mode, load);
  const roles = useActorRoles(mode);
  const block = roleBlock(roles, ADMIN);
  const [q, setQ] = useState("");
  const [showRetired, setShowRetired] = useState(true);
  const [collapsed, setCollapsed] = useState<Set<string>>(() => new Set());
  const [selected, setSelected] = useState<string | null>(null);
  const [creating, setCreating] = useState<{ level: TaxonomyLevel; parent: TaxonomyNodeOut | null } | null>(null);
  const [rev, setRev] = useState(0);
  const seed = useAction();
  // Mission 42: held here, not in CreateNodeForm: creating closes the form, which would discard its confirmation.
  const create = useAction();
  const startCreate = (c: { level: TaxonomyLevel; parent: TaxonomyNodeOut | null } | null) => {
    create.reset();
    setCreating(c);
  };
  const ids = { q: useId(), r: useId() };
  const refreshList = list.refresh;
  const changed = useCallback(() => {
    refreshList();
    setRev((n) => n + 1);
  }, [refreshList]);

  return (
    <ResourceGate resources={[list]} header={<Header />} loadingLabel="Loading the taxonomy…" rows={2} kpis={4}>
      {() => {
        const l = list.state.data as TaxonomyNodeList;
        const shown = filterNodes(l.nodes, q, showRetired);
        const rows = flattenTree(buildTree(shown), q ? new Set() : collapsed);
        return (
          <>
            <Header />
            <div className="grid grid-kpi" data-testid="taxonomy-counts">
              {levelCounts(l.counts).map((c) => (
                <KpiCard key={c.level} icon="layers" label={humanize(c.level)} value={countText(c.count)} note="active and retired nodes" testId={`taxonomy-count-${c.level}`} />
              ))}
              <KpiCard icon="box" label="Sandbox seed nodes" value={countText(l.sandbox_seed_nodes)} note="synthetic seed, never client data" />
            </div>
            <LdStatus a={{ done: create.done, error: null }} testId="taxonomy-create" />
            <div className="grid grid-2 section" style={{ alignItems: "start" }}>
              <section className="card" aria-labelledby="tax-tree-h">
                <div className="card-head">
                  <div>
                    <h2 id="tax-tree-h">Taxonomy tree</h2>
                    <p className="small muted">{countText(l.nodes.length)} nodes. Select a node to edit, move, retire or add a child.</p>
                  </div>
                  <div className="btn-row">
                    <button type="button" className="btn btn-primary btn-sm" disabled={!!block} data-testid="taxonomy-new-industry" onClick={() => startCreate({ level: "industry", parent: null })}>
                      New industry
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={!!block || seed.busy}
                      data-testid="taxonomy-seed"
                      title="Loads the synthetic sandbox seed (idempotent): existing nodes are kept."
                      onClick={() =>
                        seed.run(async () => {
                          const r = await taxonomyAdminApi.seed(ldKey("seed"));
                          changed();
                          return `Sandbox seed ${r.seed_id}: ${r.created} created, ${r.existing} already present (synthetic).`;
                        })
                      }
                    >
                      {seed.busy ? "Loading…" : "Load sandbox seed"}
                    </button>
                  </div>
                </div>
                <div className="toolbar">
                  <div className="search">
                    <Icon name="search" size={14} />
                    <label htmlFor={ids.q} className="sr-only">
                      Search nodes
                    </label>
                    <input id={ids.q} className="input" placeholder="Search name, slug, keyword" value={q} onChange={(e) => setQ(e.target.value)} data-testid="taxonomy-search" />
                  </div>
                  <label className="check-row" htmlFor={ids.r}>
                    <input id={ids.r} type="checkbox" checked={showRetired} onChange={(e) => setShowRetired(e.target.checked)} /> Show retired
                  </label>
                </div>
                <div className="card-body stack">
                  <RoleNote reason={block} testId="taxonomy-role-note" />
                  <LdStatus a={seed} testId="taxonomy-seed" />
                  {rows.length === 0 ? (
                    <EmptyState icon="layers" title={l.nodes.length === 0 ? "No taxonomy node yet." : "No node matches."} testId="taxonomy-empty">
                      {l.nodes.length === 0 ? "Create an industry, or load the synthetic sandbox seed." : "Clear the search or show retired nodes."}
                    </EmptyState>
                  ) : (
                    <ul className="list" data-testid="taxonomy-tree" aria-label="Taxonomy nodes">
                      {rows.map((r) => (
                        <li key={r.node.node_id} className="list-row" style={{ paddingLeft: `${0.75 + r.depth * 1.2}rem` }} data-testid="taxonomy-row" data-level={r.node.level} data-status={r.node.effective_status}>
                          {r.childCount > 0 && !q ? (
                            <button
                              type="button"
                              className="btn btn-ghost btn-sm"
                              aria-label={collapsed.has(r.node.node_id) ? `Expand ${r.node.name}` : `Collapse ${r.node.name}`}
                              aria-expanded={!collapsed.has(r.node.node_id)}
                              onClick={() =>
                                setCollapsed((s) => {
                                  const n = new Set(s);
                                  if (n.has(r.node.node_id)) n.delete(r.node.node_id);
                                  else n.add(r.node.node_id);
                                  return n;
                                })
                              }
                            >
                              {collapsed.has(r.node.node_id) ? "+" : "−"}
                            </button>
                          ) : (
                            <span style={{ width: 30 }} aria-hidden="true" />
                          )}
                          <button
                            type="button"
                            className="btn btn-ghost btn-sm grow"
                            style={{ justifyContent: "flex-start", textAlign: "left" }}
                            aria-pressed={selected === r.node.node_id}
                            onClick={() => {
                              setSelected(r.node.node_id);
                              setCreating(null);
                            }}
                            data-testid="taxonomy-select"
                          >
                            <span className="list-title">{r.node.name}</span>
                          </button>
                          <span className="badge badge-neutral">{humanize(r.node.level)}</span>
                          {r.node.effective_status !== "active" ? <ToneBadge tone="bad">{humanize(r.node.effective_status)}</ToneBadge> : null}
                          {r.node.sandbox_seed ? <SyntheticLabel /> : null}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </section>
              <div className="stack">
                {creating ? (
                  <CreateNodeForm
                    level={creating.level}
                    parent={creating.parent}
                    a={create}
                    blocked={block}
                    onCancel={() => startCreate(null)}
                    onCreated={(n) => {
                      setCreating(null);
                      setSelected(n.node_id);
                      changed();
                    }}
                  />
                ) : null}
                {selected ? (
                  <NodeDetail
                    key={selected}
                    mode={mode}
                    nodeId={selected}
                    rev={rev}
                    nodes={l.nodes}
                    blocked={block}
                    onChanged={changed}
                    onAddChild={(parent) => {
                      const lv = childLevel(parent.level);
                      if (lv) startCreate({ level: lv, parent });
                    }}
                  />
                ) : creating ? null : (
                  <section className="card card-pad">
                    <EmptyState icon="info" title="Select a node" testId="taxonomy-detail-empty">
                      Its path, keywords, children and full version history appear here.
                    </EmptyState>
                  </section>
                )}
              </div>
            </div>
            <LabelLine />
          </>
        );
      }}
    </ResourceGate>
  );
}

function CreateNodeForm({ level, parent, a, blocked, onCancel, onCreated }: { level: TaxonomyLevel; parent: TaxonomyNodeOut | null; a: Action; blocked: string | null; onCancel: () => void; onCreated: (n: TaxonomyNodeOut) => void }) {
  const id = useId();
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [slugTouched, setSlugTouched] = useState(false);
  const [description, setDescription] = useState("");
  const [keywords, setKeywords] = useState("");
  const [reason, setReason] = useState("");
  const effSlug = slugTouched ? slug : slugify(name);
  const kw = parseKeywords(keywords);
  const errors = [...nodeFormErrors({ level, parent_id: parent?.node_id ?? null, slug: effSlug, name, description }, parent), ...kw.errors];
  return (
    <section className="card" aria-labelledby={`${id}-h`} data-testid="taxonomy-create">
      <div className="card-head">
        <div>
          <h2 id={`${id}-h`}>New {level}</h2>
          <p className="small muted">{parent ? <>Under {parent.path_label}</> : "A top-level industry."}</p>
        </div>
      </div>
      <form
        className="card-body stack"
        onSubmit={(e) => {
          e.preventDefault();
          if (errors.length || blocked) return;
          a.run(async () => {
            const n = await taxonomyAdminApi.create(
              { level, parent_id: parent?.node_id ?? null, slug: effSlug, name: name.trim(), description: description.trim() || null, keywords: kw.keywords, reason: reason.trim() || null },
              ldKey("node"),
            );
            onCreated(n);
            return `Created ${n.path_label} (version ${n.version}).`;
          });
        }}
      >
        <div className="form-grid">
          <div className="field">
            <label htmlFor={`${id}-name`}>Name</label>
            <input id={`${id}-name`} className="input" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} data-testid="taxonomy-create-name" />
          </div>
          <div className="field">
            <label htmlFor={`${id}-slug`}>Slug</label>
            <input
              id={`${id}-slug`}
              className="input"
              value={effSlug}
              maxLength={63}
              onChange={(e) => {
                setSlugTouched(true);
                setSlug(e.target.value);
              }}
              data-testid="taxonomy-create-slug"
            />
            <span className="field-hint">Unique among siblings; proposed from the name.</span>
          </div>
          <div className="field span-2">
            <label htmlFor={`${id}-desc`}>Description (optional)</label>
            <textarea id={`${id}-desc`} className="textarea" value={description} maxLength={2000} onChange={(e) => setDescription(e.target.value)} />
          </div>
          <div className="field span-2">
            <label htmlFor={`${id}-kw`}>Keywords (comma or new line separated, optional)</label>
            <textarea id={`${id}-kw`} className="textarea" value={keywords} onChange={(e) => setKeywords(e.target.value)} data-testid="taxonomy-create-keywords" />
            <span className="field-hint">{kw.keywords.length} keyword(s); they guide collection and retrieval for this node.</span>
          </div>
          <div className="field span-2">
            <label htmlFor={`${id}-reason`}>Reason (optional, kept in the version history)</label>
            <input id={`${id}-reason`} className="input" value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} />
          </div>
        </div>
        <FormErrors errors={errors} testId="taxonomy-create-errors" />
        <RoleNote reason={blocked} />
        <LdStatus a={{ done: null, error: a.error }} testId="taxonomy-create" />
        <div className="btn-row">
          <button type="submit" className="btn btn-primary" disabled={!!blocked || a.busy || errors.length > 0} data-testid="taxonomy-create-submit">
            {a.busy ? "Creating…" : `Create ${level}`}
          </button>
          <button type="button" className="btn" onClick={onCancel}>
            Cancel
          </button>
        </div>
      </form>
    </section>
  );
}

function NodeDetail({
  mode,
  nodeId,
  rev,
  nodes,
  blocked,
  onChanged,
  onAddChild,
}: {
  mode: ApiMode;
  nodeId: string;
  rev: number;
  nodes: TaxonomyNodeOut[];
  blocked: string | null;
  onChanged: () => void;
  onAddChild: (parent: TaxonomyNodeOut) => void;
}) {
  const load = useCallback(() => {
    void rev; // part of the loader identity: a change anywhere (rev) reloads this node's latest version
    return taxonomyAdminApi.node(nodeId);
  }, [nodeId, rev]);
  const detail = useSandbox<TaxonomyNodeDetail>(mode, load);
  const [panel, setPanel] = useState<"none" | "edit" | "move">("none");
  const [statusDialog, setStatusDialog] = useState<"retire" | "restore" | null>(null);
  const a = useAction();
  const d = detail.state.data;
  if (detail.state.status === "error" && detail.state.error)
    return (
      <section className="card card-pad">
        <p className="small" data-testid="taxonomy-detail-error">
          {detail.state.error.message} (<code>{detail.state.error.error_code}</code>){" "}
          <button type="button" className="btn btn-sm" onClick={detail.retry}>
            Retry
          </button>
        </p>
      </section>
    );
  if (!d)
    return (
      <section className="card card-pad">
        <p className="muted" role="status">
          <span className="spinner" aria-hidden="true" /> Loading the node…
        </p>
      </section>
    );
  const next = childLevel(d.level);
  const retired = d.status === "retired";
  return (
    <section className="card" aria-labelledby="tax-node-h" data-testid="taxonomy-detail" data-node-id={d.node_id} data-version={d.version}>
      <div className="card-head">
        <div>
          <h2 id="tax-node-h">{d.name}</h2>
          <p className="small muted">{d.path_label}</p>
        </div>
        <div className="btn-row">
          {next && d.effective_status === "active" ? (
            <button type="button" className="btn btn-sm btn-primary" disabled={!!blocked} onClick={() => onAddChild(d)} data-testid="taxonomy-add-child">
              Add {next}
            </button>
          ) : null}
          <button type="button" className="btn btn-sm" disabled={!!blocked} aria-pressed={panel === "edit"} onClick={() => setPanel(panel === "edit" ? "none" : "edit")} data-testid="taxonomy-edit-open">
            Edit
          </button>
          {d.level !== "industry" ? (
            <button type="button" className="btn btn-sm" disabled={!!blocked || retired} aria-pressed={panel === "move"} onClick={() => setPanel(panel === "move" ? "none" : "move")} data-testid="taxonomy-move-open">
              Move
            </button>
          ) : null}
          {retired ? (
            <button type="button" className="btn btn-sm btn-success" disabled={!!blocked} onClick={() => setStatusDialog("restore")} data-testid="taxonomy-restore">
              Restore
            </button>
          ) : (
            <button type="button" className="btn btn-sm btn-danger" disabled={!!blocked} onClick={() => setStatusDialog("retire")} data-testid="taxonomy-retire">
              Retire
            </button>
          )}
        </div>
      </div>
      <div className="card-body stack">
        <dl className="kv">
          <dt>Level</dt>
          <dd>{humanize(d.level)}</dd>
          <dt>Slug</dt>
          <dd>
            <code>{d.slug}</code>
          </dd>
          <dt>Status</dt>
          <dd>
            <ToneBadge tone={d.effective_status === "active" ? "ok" : "bad"} testId="taxonomy-detail-status">
              {humanize(d.effective_status)}
            </ToneBadge>
            {d.effective_status !== d.status ? <span className="small muted"> (an ancestor is retired)</span> : null}
          </dd>
          <dt>Version</dt>
          <dd>{d.version}</dd>
          <dt>Keywords</dt>
          <dd>{(d.keywords ?? []).length ? (d.keywords ?? []).join(", ") : <span className="muted">none</span>}</dd>
          <dt>Description</dt>
          <dd>{d.description || <span className="muted">none</span>}</dd>
          <dt>Children</dt>
          <dd>{(d.children ?? []).length ? (d.children ?? []).map((c) => c.name).join(", ") : <span className="muted">none</span>}</dd>
          <dt>Updated</dt>
          <dd>
            {formatUtc(d.updated_at ?? d.created_at)} {d.updated_by || d.created_by ? <span className="muted">by {d.updated_by ?? d.created_by}</span> : null}
          </dd>
          {d.sandbox_seed ? (
            <>
              <dt>Origin</dt>
              <dd>
                <SyntheticLabel /> sandbox seed <code>{d.sandbox_seed}</code>
              </dd>
            </>
          ) : null}
        </dl>
        <LdStatus a={a} testId="taxonomy-node" />
        {panel === "edit" ? (
          <EditNodeForm
            node={d}
            busy={a.busy}
            onCancel={() => setPanel("none")}
            onSave={(body) =>
              a.run(async () => {
                const n = await taxonomyAdminApi.update(d.node_id, body);
                setPanel("none");
                onChanged();
                return `Saved ${n.name} as version ${n.version}.`;
              })
            }
          />
        ) : null}
        {panel === "move" ? (
          <MoveNodeForm
            node={d}
            targets={moveTargets(nodes, d)}
            busy={a.busy}
            onCancel={() => setPanel("none")}
            onMove={(parentId, reason) =>
              a.run(async () => {
                const n = await taxonomyAdminApi.move(d.node_id, { expected_version: d.version, parent_id: parentId, reason: reason || null }, ldKey("move"));
                setPanel("none");
                onChanged();
                return `Moved to ${n.path_label} (version ${n.version}).`;
              })
            }
          />
        ) : null}
        <h3 className="small" style={{ margin: "0.5rem 0 0" }}>
          Version history
        </h3>
        <div className="table-wrap">
          <table data-testid="taxonomy-versions">
            <thead>
              <tr>
                <th scope="col">Version</th>
                <th scope="col">Change</th>
                <th scope="col">Name / slug</th>
                <th scope="col">Actor</th>
                <th scope="col">Reason</th>
                <th scope="col">When</th>
              </tr>
            </thead>
            <tbody>
              {(d.versions ?? []).map((v) => (
                <tr key={v.version}>
                  <td>{v.version}</td>
                  <td>{humanize(v.action)}</td>
                  <td>
                    {v.name}
                    <div className="cell-sub">
                      <code>{v.slug}</code> · {humanize(v.status)}
                    </div>
                  </td>
                  <td className="small">{v.actor_id}</td>
                  <td className="small">{v.reason || <span className="muted">none</span>}</td>
                  <td className="small">{formatUtc(v.created_at)}</td>
                </tr>
              ))}
              {(d.versions ?? []).length === 0 ? (
                <tr>
                  <td colSpan={6} className="muted">
                    Version history not reported.
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
      </div>
      {statusDialog ? (
        <ReasonDialog
          title={statusDialog === "retire" ? `Retire ${d.name}?` : `Restore ${d.name}?`}
          confirmLabel={statusDialog === "retire" ? "Retire node" : "Restore node"}
          tone={statusDialog === "retire" ? "danger" : "success"}
          busy={a.busy}
          testId="taxonomy-status-dialog"
          onCancel={() => setStatusDialog(null)}
          onConfirm={(reason) => {
            const action = statusDialog;
            setStatusDialog(null);
            a.run(async () => {
              const body = { expected_version: d.version, reason };
              const n = action === "retire" ? await taxonomyAdminApi.retire(d.node_id, body, ldKey("retire")) : await taxonomyAdminApi.restore(d.node_id, body, ldKey("restore"));
              onChanged();
              return `${n.name} is now ${humanize(n.status).toLowerCase()} (version ${n.version}).`;
            });
          }}
        >
          {statusDialog === "retire" ? (
            <p>
              A retired node is kept (never deleted) but is no longer usable: brands lose it as a usable niche, its sources stop collecting and the composer no longer reads its knowledge. A node with active
              children cannot be retired (retire the children first).
            </p>
          ) : (
            <p>The node becomes usable again inside the authorized subtrees of each client.</p>
          )}
        </ReasonDialog>
      ) : null}
    </section>
  );
}

function EditNodeForm({ node, busy, onCancel, onSave }: { node: TaxonomyNodeDetail; busy: boolean; onCancel: () => void; onSave: (b: TaxonomyNodeUpdate) => void }) {
  const id = useId();
  const [name, setName] = useState(node.name);
  const [slug, setSlug] = useState(node.slug);
  const [description, setDescription] = useState(node.description ?? "");
  const [keywords, setKeywords] = useState((node.keywords ?? []).join(", "));
  const [reason, setReason] = useState("");
  const kw = parseKeywords(keywords);
  const body: TaxonomyNodeUpdate = { expected_version: node.version };
  if (name.trim() !== node.name) body.name = name.trim();
  if (slug !== node.slug) body.slug = slug;
  if ((description.trim() || null) !== (node.description ?? null)) body.description = description.trim() || null;
  if (kw.keywords.join("\n") !== (node.keywords ?? []).join("\n")) body.keywords = kw.keywords;
  if (reason.trim()) body.reason = reason.trim();
  const changed = Object.keys(body).some((k) => k !== "expected_version" && k !== "reason");
  const errors = [...nodeFormErrors({ level: node.level, parent_id: node.parent_id ?? null, slug, name, description }, null), ...kw.errors];
  return (
    <form
      className="stack"
      data-testid="taxonomy-edit"
      onSubmit={(e) => {
        e.preventDefault();
        if (changed && errors.length === 0) onSave(body);
      }}
    >
      <div className="form-grid">
        <div className="field">
          <label htmlFor={`${id}-n`}>Name</label>
          <input id={`${id}-n`} className="input" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} data-testid="taxonomy-edit-name" />
        </div>
        <div className="field">
          <label htmlFor={`${id}-s`}>Slug</label>
          <input id={`${id}-s`} className="input" value={slug} maxLength={63} onChange={(e) => setSlug(e.target.value)} />
        </div>
        <div className="field span-2">
          <label htmlFor={`${id}-d`}>Description</label>
          <textarea id={`${id}-d`} className="textarea" value={description} maxLength={2000} onChange={(e) => setDescription(e.target.value)} />
        </div>
        <div className="field span-2">
          <label htmlFor={`${id}-k`}>Keywords</label>
          <textarea id={`${id}-k`} className="textarea" value={keywords} onChange={(e) => setKeywords(e.target.value)} />
        </div>
        <div className="field span-2">
          <label htmlFor={`${id}-r`}>Reason (optional)</label>
          <input id={`${id}-r`} className="input" value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} />
        </div>
      </div>
      <FormErrors errors={errors} testId="taxonomy-edit-errors" />
      <p className="small muted">Saved against version {node.version}: if someone changed the node meanwhile, the backend refuses (VERSION_CONFLICT) and nothing is overwritten.</p>
      <div className="btn-row">
        <button type="submit" className="btn btn-primary btn-sm" disabled={busy || !changed || errors.length > 0} data-testid="taxonomy-edit-save">
          {busy ? "Saving…" : changed ? "Save changes" : "No changes"}
        </button>
        <button type="button" className="btn btn-sm" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function MoveNodeForm({ node, targets, busy, onCancel, onMove }: { node: TaxonomyNodeDetail; targets: TaxonomyNodeOut[]; busy: boolean; onCancel: () => void; onMove: (parentId: string, reason: string) => void }) {
  const id = useId();
  const [parent, setParent] = useState("");
  const [reason, setReason] = useState("");
  const want = isLevel(node.level) ? PARENT_LEVEL[node.level] : null;
  return (
    <form
      className="stack"
      data-testid="taxonomy-move"
      onSubmit={(e) => {
        e.preventDefault();
        if (parent) onMove(parent, reason.trim());
      }}
    >
      <div className="field">
        <label htmlFor={`${id}-p`}>New parent {want ? `(${want})` : ""}</label>
        <select id={`${id}-p`} className="select" value={parent} onChange={(e) => setParent(e.target.value)} data-testid="taxonomy-move-parent">
          <option value="">Choose…</option>
          {targets.map((t) => (
            <option key={t.node_id} value={t.node_id}>
              {t.path_label}
            </option>
          ))}
        </select>
        {targets.length === 0 ? <span className="field-hint">No other active {want ?? "parent"} exists.</span> : null}
      </div>
      <div className="field">
        <label htmlFor={`${id}-r`}>Reason (optional)</label>
        <input id={`${id}-r`} className="input" value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} />
      </div>
      <p className="small muted">The whole subtree moves with the node. Client authorizations follow the tree: a client keeps access only where its authorized subtrees now reach.</p>
      <div className="btn-row">
        <button type="submit" className="btn btn-primary btn-sm" disabled={busy || !parent} data-testid="taxonomy-move-submit">
          {busy ? "Moving…" : "Move"}
        </button>
        <button type="button" className="btn btn-sm" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}
