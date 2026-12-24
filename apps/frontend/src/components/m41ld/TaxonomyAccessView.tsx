"use client";

/**
 * /platform/taxonomy/authorizations: the Super Admin client authorization matrix (Mission 41 Lane D,
 * operator-approved beyond RC4; sandbox, pre-T00). Rows are client organizations, columns the industries and
 * categories; a client may use a node only inside a subtree the platform authorized for it (enforced by the backend
 * and by row-level security, never by this page). GET /platform/taxonomy/authorizations · GET /platform/taxonomy/nodes
 * · POST /platform/clients/{tenant_id}/taxonomy · POST /platform/clients/{tenant_id}/taxonomy/{authorization_id}/revoke.
 * Each client's rows are read in that client's own RLS scope and the read is audited.
 */
import { useCallback, useId, useState } from "react";
import type { TaxonomyAuthorizationCell, TaxonomyMatrix, TaxonomyNodeList, TaxonomyNodeOut } from "../../contracts/generated";
import { CELL_TEXT, ldKey, matrixCell, taxonomyAdminApi } from "../../lib/category-intel";
import { formatUtc, humanize } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { countText } from "../../lib/reported";
import { roleBlock } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { useActorRoles } from "../forms/shared";
import { ConnectedOnly, ReasonDialog, RoleNote, useAction } from "../m37/common";
import { EmptyState, KpiCard } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { LabelLine, LdHeader, LdStatus, LdTabs, ToneBadge } from "./common";

const ADMIN = { anyOf: ["platform_admin"], what: "Authorizing taxonomy for a client" } as const;

function Header() {
  return (
    <LdHeader
      area="platform"
      title="Client taxonomy access"
      subtitle="Which part of the taxonomy each client organization may use. Authorizing a node authorizes its whole subtree; brands of the client then pick their niches inside it. Revoking stops brand use, collection and retrieval for that subtree."
      actions={<LdTabs area="platform" current="/platform/taxonomy/authorizations" />}
    />
  );
}

export function TaxonomyAccessView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo")
    return (
      <>
        <Header />
        <ConnectedOnly what="Client taxonomy authorization" />
      </>
    );
  return <Connected mode={mode} />;
}

interface ClientRow {
  tenant_id: string;
  label: string;
  status: string | null;
}

function clientRows(m: TaxonomyMatrix): ClientRow[] {
  return m.clients
    .map((c) => {
      const s = (k: string) => (typeof c[k] === "string" && c[k] ? (c[k] as string) : null);
      const tenant = s("tenant_id") ?? "";
      return { tenant_id: tenant, label: s("display_name") ?? s("name") ?? tenant, status: s("status") };
    })
    .filter((c) => c.tenant_id)
    .sort((a, b) => a.label.toLowerCase().localeCompare(b.label.toLowerCase()));
}

type Pending = { kind: "authorize"; client: ClientRow; node: TaxonomyNodeOut } | { kind: "revoke"; client: ClientRow; auth: TaxonomyAuthorizationCell };

function Connected({ mode }: { mode: ApiMode }) {
  const loadMatrix = useCallback(() => taxonomyAdminApi.matrix(), []);
  const matrix = useSandbox<TaxonomyMatrix>(mode, loadMatrix);
  const loadNodes = useCallback(() => taxonomyAdminApi.nodes(true), []);
  const nodes = useSandbox<TaxonomyNodeList>(mode, loadNodes);
  const roles = useActorRoles(mode);
  const block = roleBlock(roles, ADMIN);
  const [pending, setPending] = useState<Pending | null>(null);
  const a = useAction();
  const refreshMatrix = matrix.refresh;
  const ids = { c: useId(), n: useId() };
  const [pickClient, setPickClient] = useState("");
  const [pickNode, setPickNode] = useState("");

  return (
    <ResourceGate resources={[matrix, nodes]} header={<Header />} loadingLabel="Loading the client authorization matrix…" rows={2} kpis={3}>
      {() => {
        const m = matrix.state.data as TaxonomyMatrix;
        const all = (nodes.state.data as TaxonomyNodeList).nodes;
        const byId = new Map(all.map((n) => [n.node_id, n]));
        const clients = clientRows(m);
        const columns = [...m.nodes].sort((x, y) => x.path_label.toLowerCase().localeCompare(y.path_label.toLowerCase()));
        const authsOf = (t: string) => m.authorizations.filter((x) => x.tenant_id === t);
        const active = all.filter((n) => n.effective_status === "active").sort((x, y) => x.path_label.toLowerCase().localeCompare(y.path_label.toLowerCase()));
        const chosenClient = clients.find((c) => c.tenant_id === pickClient) ?? null;
        const chosenNode = active.find((n) => n.node_id === pickNode) ?? null;
        return (
          <>
            <Header />
            <div className="grid grid-kpi">
              <KpiCard icon="users" label="Client organizations" value={countText(clients.length)} />
              <KpiCard icon="lock" label="Active authorizations" value={countText(m.authorizations.length)} note="authorized subtrees" />
              <KpiCard icon="layers" label="Industries and categories" value={countText(columns.length)} note="matrix columns" />
            </div>
            <RoleNote reason={block} testId="access-role-note" />
            <LdStatus a={a} testId="access" />
            <section className="card section" aria-labelledby="matrix-h">
              <div className="card-head">
                <div>
                  <h2 id="matrix-h">Authorization matrix</h2>
                  <p className="small muted">Authorized: the node itself. Inherited: its industry is authorized. Part: only nodes below it are. Select a cell to authorize or revoke.</p>
                </div>
              </div>
              {clients.length === 0 || columns.length === 0 ? (
                <EmptyState icon="users" title={clients.length === 0 ? "No client organization yet." : "No industry or category yet."} testId="matrix-empty">
                  {clients.length === 0 ? "Onboard a client in Platform → Clients first." : "Create the taxonomy (or load the sandbox seed) in the Taxonomy tab."}
                </EmptyState>
              ) : (
                <div className="table-wrap">
                  <table data-testid="taxonomy-matrix">
                    <thead>
                      <tr>
                        <th scope="col">Client</th>
                        {columns.map((c) => (
                          <th key={c.node_id} scope="col" title={c.path_label} style={{ minWidth: 120 }}>
                            {c.level === "industry" ? <strong>{c.name}</strong> : <span className="small">↳ {c.name}</span>}
                            {c.effective_status !== "active" ? <div className="cell-sub">retired</div> : null}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {clients.map((cl) => {
                        const auths = authsOf(cl.tenant_id);
                        return (
                          <tr key={cl.tenant_id} data-testid="matrix-row" data-tenant={cl.tenant_id}>
                            <th scope="row" className="cell-title">
                              {cl.label}
                              <div className="cell-sub">
                                <code>{cl.tenant_id}</code> · {cl.status ? humanize(cl.status) : "status not reported"}
                              </div>
                            </th>
                            {columns.map((col) => {
                              const cell = matrixCell(col.node_id, auths, byId);
                              const auth = cell.direct ? auths.find((x) => x.authorization_id === cell.direct) ?? null : null;
                              const retired = col.effective_status !== "active";
                              return (
                                <td key={col.node_id} data-testid="matrix-cell" data-state={cell.state}>
                                  {cell.state === "inherited" ? (
                                    <ToneBadge tone="ok">{CELL_TEXT.inherited}</ToneBadge>
                                  ) : cell.state === "direct" && auth ? (
                                    <button type="button" className="btn btn-sm btn-success" disabled={!!block || a.busy} onClick={() => setPending({ kind: "revoke", client: cl, auth })} title="Authorized: select to revoke">
                                      {CELL_TEXT.direct}
                                    </button>
                                  ) : (
                                    <button
                                      type="button"
                                      className="btn btn-sm btn-ghost"
                                      disabled={!!block || a.busy || retired}
                                      onClick={() => setPending({ kind: "authorize", client: cl, node: col })}
                                      title={retired ? "A retired node cannot be authorized" : "Select to authorize this subtree"}
                                    >
                                      {cell.state === "partial" ? `${CELL_TEXT.partial} (${cell.below})` : CELL_TEXT.none}
                                    </button>
                                  )}
                                </td>
                              );
                            })}
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
            <div className="grid grid-2 section" style={{ alignItems: "start" }}>
              <section className="card" aria-labelledby="authz-form-h">
                <div className="card-head">
                  <div>
                    <h2 id="authz-form-h">Authorize any node</h2>
                    <p className="small muted">Subcategories and niches can be authorized on their own too.</p>
                  </div>
                </div>
                <form
                  className="card-body stack"
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (chosenClient && chosenNode) setPending({ kind: "authorize", client: chosenClient, node: chosenNode });
                  }}
                >
                  <div className="field">
                    <label htmlFor={ids.c}>Client</label>
                    <select id={ids.c} className="select" value={pickClient} onChange={(e) => setPickClient(e.target.value)} data-testid="authz-client">
                      <option value="">Choose a client…</option>
                      {clients.map((c) => (
                        <option key={c.tenant_id} value={c.tenant_id}>
                          {c.label} ({c.tenant_id})
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="field">
                    <label htmlFor={ids.n}>Taxonomy node (its whole subtree)</label>
                    <select id={ids.n} className="select" value={pickNode} onChange={(e) => setPickNode(e.target.value)} data-testid="authz-node">
                      <option value="">Choose a node…</option>
                      {active.map((n) => (
                        <option key={n.node_id} value={n.node_id}>
                          {n.path_label} ({n.level})
                        </option>
                      ))}
                    </select>
                  </div>
                  <button type="submit" className="btn btn-primary" disabled={!!block || a.busy || !chosenClient || !chosenNode} data-testid="authz-open">
                    Authorize…
                  </button>
                </form>
              </section>
              <section className="card" aria-labelledby="authz-list-h">
                <div className="card-head">
                  <h2 id="authz-list-h">Authorized subtrees by client</h2>
                </div>
                <div className="card-body stack" data-testid="authz-list">
                  {clients.map((cl) => {
                    const auths = authsOf(cl.tenant_id);
                    return (
                      <div key={cl.tenant_id} className="stack" style={{ gap: "0.35rem" }}>
                        <strong className="small">{cl.label}</strong>
                        {auths.length === 0 ? (
                          <span className="small muted">No authorized subtree: the client cannot use any taxonomy node.</span>
                        ) : (
                          <ul className="list">
                            {auths.map((x) => (
                              <li key={x.authorization_id} className="list-row" style={{ padding: "0.4rem 0" }} data-testid="authz-item">
                                <div className="grow">
                                  <div className="list-title">{x.path_label ?? "node not reported"}</div>
                                  <div className="list-sub">
                                    by {x.granted_by} · {formatUtc(x.granted_at)}
                                    {x.reason ? <> · {x.reason}</> : null}
                                    {x.effective_status && x.effective_status !== "active" ? <> · node {x.effective_status}</> : null}
                                  </div>
                                </div>
                                <button type="button" className="btn btn-sm btn-danger" disabled={!!block || a.busy} onClick={() => setPending({ kind: "revoke", client: cl, auth: x })} data-testid="authz-revoke">
                                  Revoke
                                </button>
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                    );
                  })}
                  {clients.length === 0 ? <span className="small muted">No client organization.</span> : null}
                </div>
              </section>
            </div>
            <LabelLine />
            {pending ? (
              <ReasonDialog
                title={pending.kind === "authorize" ? `Authorize ${pending.node.path_label} for ${pending.client.label}?` : `Revoke ${pending.auth.path_label ?? "this subtree"} from ${pending.client.label}?`}
                confirmLabel={pending.kind === "authorize" ? "Authorize" : "Revoke access"}
                tone={pending.kind === "authorize" ? "success" : "danger"}
                busy={a.busy}
                testId="authz-dialog"
                onCancel={() => setPending(null)}
                onConfirm={(reason) => {
                  const p = pending;
                  setPending(null);
                  a.run(async () => {
                    if (p.kind === "authorize") {
                      const r = await taxonomyAdminApi.authorize(p.client.tenant_id, { node_id: p.node.node_id, reason }, ldKey("authz"));
                      refreshMatrix();
                      return r.created ? `Authorized ${r.node.path_label} for ${p.client.label}.` : `${r.node.path_label} was already authorized for ${p.client.label} (no change).`;
                    }
                    await taxonomyAdminApi.revoke(p.client.tenant_id, p.auth.authorization_id, { reason }, ldKey("authz-revoke"));
                    refreshMatrix();
                    return `Revoked ${p.auth.path_label ?? "the subtree"} from ${p.client.label}.`;
                  });
                }}
              >
                {pending.kind === "authorize" ? (
                  <p>The client&apos;s brands may then select niches inside this subtree, add private intelligence for it and read the shared knowledge approved for it.</p>
                ) : (
                  <p>Brand niches inside this subtree stop being usable, its client sources stop collecting and the composer stops reading its knowledge for this client. Records are kept, never deleted.</p>
                )}
              </ReasonDialog>
            ) : null}
          </>
        );
      }}
    </ResourceGate>
  );
}
