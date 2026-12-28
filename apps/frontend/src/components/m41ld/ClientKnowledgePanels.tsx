"use client";

/**
 * Mission 41 Lane D (operator-approved beyond RC4; sandbox, pre-T00): the client-side knowledge panels used by
 * /intelligence/knowledge: private client intelligence (add, independent review, revoke), its consented promotion
 * to shared knowledge (propose → client consent → independent platform review), per-brand grants and the shared
 * knowledge this client may read. The backend decides every role, scope and state; nothing here widens access.
 * GET/POST /clients/{t}/client-intelligence · POST …/{item_id}/review|revoke · GET/POST /clients/{t}/promotions ·
 * POST …/{promotion_id}/consent|withdraw · GET/POST /clients/{t}/brands/{b}/knowledge-grants · POST …/{id}/revoke ·
 * GET /clients/{t}/shared-knowledge.
 */
import { useCallback, useId, useState } from "react";
import type { ClientIntelItem, ClientIntelList, KnowledgeGrantList, PromotionCreated, PromotionList, SharedKnowledgeList, TaxonomyNodeOut } from "../../contracts/generated";
import { KNOWLEDGE_PERMISSION_BASES, clientKnowledgeApi, ldKey, reviewTone, strippedText, type KnowledgePermissionBasis } from "../../lib/category-intel";
import { formatUtc, humanize } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { trustApi } from "../../lib/trust-client";
import { useSandbox } from "../../lib/use-sandbox";
import { FormErrors } from "../forms/shared";
import { ReasonDialog, RoleNote, useAction } from "../m37/common";
import { EmptyState } from "../ui/primitives";
import { LdStatus, SyntheticMark, ToneBadge } from "./common";
import { NO_AI_ANSWER, aiUseBody } from "../../lib/library-client";
import { AiUseField } from "../m45/AiUse";

function LoadLine({ what, state, retry }: { what: string; state: { status: string; error: { message: string; error_code: string } | null }; retry: () => void }) {
  if (state.status === "error" && state.error)
    return (
      <div className="notice bad" data-testid="ld-load-error">
        <div>
          {what} could not be loaded: {state.error.message} (<code>{state.error.error_code}</code>){" "}
          <button type="button" className="btn btn-sm" onClick={retry}>
            Retry
          </button>
        </div>
      </div>
    );
  return (
    <p className="muted" role="status">
      <span className="spinner" aria-hidden="true" /> Loading {what.toLowerCase()}…
    </p>
  );
}

// ---- private client intelligence + promotions ------------------------------------------------------------------
export function ClientIntelPanel({ mode, tenant, brand, nodes, blocked }: { mode: ApiMode; tenant: string; brand: string; nodes: TaxonomyNodeOut[]; blocked: string | null }) {
  const [brandView, setBrandView] = useState(false);
  const load = useCallback(() => clientKnowledgeApi.items(tenant, brandView ? brand : undefined), [tenant, brand, brandView]);
  const items = useSandbox<ClientIntelList>(mode, load);
  const loadPromos = useCallback(() => clientKnowledgeApi.promotions(tenant), [tenant]);
  const promos = useSandbox<PromotionList>(mode, loadPromos);
  const refreshItems = items.refresh;
  const refreshPromos = promos.refresh;
  const [adding, setAdding] = useState(false);
  const [dialog, setDialog] = useState<{ kind: "reject" | "revoke" | "restore"; item: ClientIntelItem } | { kind: "consent"; promotionId: string; title: string } | null>(null);
  const [proposal, setProposal] = useState<PromotionCreated | null>(null);
  const a = useAction();
  const l = items.state.data;
  return (
    <div className="stack" data-testid="client-intel">
      <section className="card" aria-labelledby="ci-h">
        <div className="card-head">
          <div>
            <h2 id="ci-h">Private client intelligence</h2>
            <p className="small muted">
              Owned by this organization. An item reaches a brand only through an explicit brand grant, and only after a human other than its author approves it. Visibility of this list:{" "}
              <strong>{l?.visibility ?? "not reported"}</strong>.
            </p>
          </div>
          <div className="btn-row">
            <label className="check-row small">
              <input type="checkbox" checked={brandView} onChange={(e) => setBrandView(e.target.checked)} data-testid="ci-brand-view" /> Only what this brand may read
            </label>
            <button type="button" className="btn btn-primary btn-sm" disabled={!!blocked} aria-expanded={adding} onClick={() => setAdding((v) => !v)} data-testid="ci-add-open">
              {adding ? "Close" : "Add intelligence"}
            </button>
          </div>
        </div>
        <div className="card-body stack">
          <RoleNote reason={blocked} />
          {adding ? (
            <AddClientItem
              nodes={nodes}
              blocked={blocked}
              busy={a.busy}
              onAdd={(body) =>
                a.run(async () => {
                  const r = await clientKnowledgeApi.addItem(tenant, body, ldKey("ci"));
                  setAdding(false);
                  refreshItems();
                  return `Added (${humanize(r.status)}, review ${humanize(r.review_state).toLowerCase()}). A different human must approve it before any brand can read it.`;
                })
              }
            />
          ) : null}
          <LdStatus a={a} testId="ci" />
          {proposal ? (
            <div className="notice info" data-testid="ci-proposal">
              <div>
                <strong>Promotion proposed (anonymised preview).</strong> {strippedText(proposal.stripped)}. Next: {proposal.next}
                <p className="small" style={{ margin: "0.35rem 0 0" }}>
                  <strong>{proposal.title}</strong> — {proposal.content.slice(0, 400)}
                </p>
              </div>
            </div>
          ) : null}
          {!l ? (
            <LoadLine what="Client intelligence" state={items.state} retry={items.retry} />
          ) : l.items.length === 0 ? (
            <EmptyState icon="database" title={brandView ? "This brand can read no client intelligence." : "No client intelligence yet."} testId="ci-empty">
              {brandView ? "Without an active grant, a brand reads no client-level intelligence (the default)." : "Add an item, or collect it from a private client source."}
            </EmptyState>
          ) : (
            <div className="table-wrap">
              <table data-testid="ci-table">
                <thead>
                  <tr>
                    <th scope="col">Item</th>
                    <th scope="col">Node</th>
                    <th scope="col">Review</th>
                    <th scope="col">Origin</th>
                    <th scope="col">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {l.items.map((i) => (
                    <tr key={i.item_id} data-testid="ci-row" data-review={i.review_state} data-status={i.status}>
                      <td className="cell-title">
                        {i.title} <SyntheticMark synthetic={i.synthetic} />
                        <div className="cell-sub">{i.content.slice(0, 160)}</div>
                      </td>
                      <td className="small">{i.node_path ?? "whole client"}</td>
                      <td>
                        <ToneBadge tone={reviewTone(i.review_state)}>{humanize(i.review_state)}</ToneBadge>
                        {i.status !== "active" ? (
                          <>
                            {" "}
                            <ToneBadge tone={reviewTone(i.status)}>{humanize(i.status)}</ToneBadge>
                          </>
                        ) : null}
                        <div className="cell-sub">{i.reviewed_at ? `reviewed ${formatUtc(i.reviewed_at)}` : "not reviewed"}</div>
                      </td>
                      <td className="small">
                        {humanize(i.origin)} · {i.source_label}
                        <div className="cell-sub">
                          {humanize(i.permission_basis)} · by {i.created_by} · {formatUtc(i.created_at)}
                        </div>
                      </td>
                      <td>
                        <div className="btn-row">
                          {i.review_state === "unreviewed" && i.status === "active" ? (
                            <>
                              <button
                                type="button"
                                className="btn btn-sm btn-success"
                                disabled={!!blocked || a.busy}
                                onClick={() =>
                                  a.run(async () => {
                                    await clientKnowledgeApi.reviewItem(tenant, i.item_id, { decision: "approve" }, ldKey("ci-approve"));
                                    refreshItems();
                                    return `Approved "${i.title}". Brands read it only through a grant.`;
                                  })
                                }
                                data-testid="ci-approve"
                              >
                                Approve
                              </button>
                              <button type="button" className="btn btn-sm" disabled={!!blocked || a.busy} onClick={() => setDialog({ kind: "reject", item: i })}>
                                Reject
                              </button>
                            </>
                          ) : null}
                          {i.review_state === "approved" && i.status === "active" ? (
                            <button
                              type="button"
                              className="btn btn-sm"
                              disabled={!!blocked || a.busy || !i.node_id}
                              title={i.node_id ? "Propose an anonymised copy for shared industry knowledge" : "Only an item placed on a node can be proposed"}
                              onClick={() =>
                                a.run(async () => {
                                  if (!i.node_id) return null;
                                  const r = await clientKnowledgeApi.propose(tenant, { client_item_id: i.item_id, node_id: i.node_id }, ldKey("promote"));
                                  setProposal(r);
                                  refreshPromos();
                                  return "Promotion proposed. Nothing is shared until this organization consents and an independent platform reviewer approves.";
                                })
                              }
                              data-testid="ci-propose"
                            >
                              Propose for sharing
                            </button>
                          ) : null}
                          {i.status === "active" ? (
                            <button type="button" className="btn btn-sm btn-danger" disabled={!!blocked || a.busy} onClick={() => setDialog({ kind: "revoke", item: i })} data-testid="ci-revoke">
                              Revoke
                            </button>
                          ) : null}
                          {i.status === "revoked" && i.revoked_by ? (
                            <button type="button" className="btn btn-sm" disabled={!!blocked || a.busy} onClick={() => setDialog({ kind: "restore", item: i })} title={`Withdrawn by ${i.revoked_by}: ${i.revoke_reason ?? ""}`} data-testid="ci-restore">
                              Put back
                            </button>
                          ) : null}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </section>
      <section className="card" aria-labelledby="promo-h">
        <div className="card-head">
          <div>
            <h2 id="promo-h">Promotions to shared knowledge</h2>
            <p className="small muted">Identifiers (e-mail, URLs, phone numbers, handles, this client&apos;s names) are stripped first. Sharing needs this organization&apos;s recorded consent and an independent platform reviewer.</p>
          </div>
        </div>
        <div className="card-body">
          {!promos.state.data ? (
            <LoadLine what="Promotions" state={promos.state} retry={promos.retry} />
          ) : promos.state.data.promotions.length === 0 ? (
            <p className="small muted" data-testid="promo-empty">
              No promotion proposed.
            </p>
          ) : (
            <ul className="list" data-testid="promo-list">
              {promos.state.data.promotions.map((p) => (
                <li key={p.promotion_id} className="list-row" style={{ padding: "0.5rem 0" }} data-testid="promo-row" data-status={p.status}>
                  <div className="grow">
                    <div className="list-title">
                      {p.title} <ToneBadge tone={reviewTone(p.status)}>{humanize(p.status)}</ToneBadge>
                    </div>
                    <div className="list-sub">
                      {p.node_path ?? "node not reported"} · {strippedText(p.stripped)} · proposed by {p.proposed_by} {formatUtc(p.proposed_at)}
                      {p.consent_by ? <> · consent by {p.consent_by} {formatUtc(p.consent_at)}</> : null}
                    </div>
                  </div>
                  {p.status === "proposed" ? (
                    <button type="button" className="btn btn-sm btn-success" disabled={!!blocked || a.busy} onClick={() => setDialog({ kind: "consent", promotionId: p.promotion_id, title: p.title })} data-testid="promo-consent">
                      Record consent
                    </button>
                  ) : null}
                  {p.status === "proposed" || p.status === "consented" ? (
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={!!blocked || a.busy}
                      onClick={() =>
                        a.run(async () => {
                          await clientKnowledgeApi.withdraw(tenant, p.promotion_id, ldKey("withdraw"));
                          refreshPromos();
                          return "Promotion withdrawn: nothing is shared.";
                        })
                      }
                      data-testid="promo-withdraw"
                    >
                      Withdraw
                    </button>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>
      {dialog ? (
        <ReasonDialog
          title={dialog.kind === "consent" ? `Consent to share "${dialog.title}"?` : dialog.kind === "reject" ? `Reject "${dialog.item.title}"?` : dialog.kind === "restore" ? `Put "${dialog.item.title}" back?` : `Revoke "${dialog.item.title}"?`}
          confirmLabel={dialog.kind === "consent" ? "Record consent" : dialog.kind === "reject" ? "Reject item" : dialog.kind === "restore" ? "Put back" : "Revoke item"}
          tone={dialog.kind === "consent" || dialog.kind === "restore" ? "success" : "danger"}
          busy={a.busy}
          minLength={dialog.kind === "consent" ? 10 : 3}
          reasonLabel={dialog.kind === "consent" ? "Consent statement (recorded with your identity)" : "Reason (recorded in the audit trail)"}
          testId="ci-dialog"
          onCancel={() => setDialog(null)}
          onConfirm={(text) => {
            const d = dialog;
            setDialog(null);
            a.run(async () => {
              if (d.kind === "consent") {
                await clientKnowledgeApi.consent(tenant, d.promotionId, { statement: text }, ldKey("consent"));
                refreshPromos();
                return "Consent recorded. An independent platform reviewer decides next; nothing is shared before that.";
              }
              if (d.kind === "reject") {
                await clientKnowledgeApi.reviewItem(tenant, d.item.item_id, { decision: "reject", note: text }, ldKey("ci-reject"));
                refreshItems();
                return `Rejected "${d.item.title}".`;
              }
              if (d.kind === "restore") {
                await trustApi.restoreClient(tenant, d.item.item_id, text, ldKey("ci-restore"));
                refreshItems();
                return `"${d.item.title}" is back and the pieces that waited go on. It needs a new review before it supports a statement.`;
              }
              const r = await clientKnowledgeApi.revokeItem(tenant, d.item.item_id, { reason: text }, ldKey("ci-revoke"));
              refreshItems();
              return `Revoked "${d.item.title}": no brand reads it any more.${r.held ? ` ${r.held} runs and approvals made from it now wait; see "Withdrawn".` : ""}`;
            });
          }}
        >
          {dialog.kind === "consent" ? (
            <p>The anonymised copy may become shared industry knowledge for every client authorized for its node, after an independent platform reviewer approves it. You can withdraw until then. After that the copy stays shared even when the text is archived or gets a newer version. It ends when you revoke or delete the text, or say that AI may not read it.</p>
          ) : null}
        </ReasonDialog>
      ) : null}
    </div>
  );
}

function AddClientItem({ nodes, blocked, busy, onAdd }: { nodes: TaxonomyNodeOut[]; blocked: string | null; busy: boolean; onAdd: (b: Parameters<typeof clientKnowledgeApi.addItem>[1]) => void }) {
  const id = useId();
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [node, setNode] = useState("");
  const [label, setLabel] = useState("");
  const [basis, setBasis] = useState<KnowledgePermissionBasis>("client_supplied");
  const [synthetic, setSynthetic] = useState(true);
  const [ai, setAi] = useState(NO_AI_ANSWER);
  const errors: string[] = [];
  if (title.trim().length < 1 || title.length > 300) errors.push("Title: 1–300 characters.");
  if (content.trim().length < 1 || content.length > 20000) errors.push("Content: 1–20000 characters.");
  if (label.length > 200) errors.push("Source label: at most 200 characters.");
  const active = nodes.filter((n) => n.effective_status === "active");
  return (
    <form
      className="stack"
      data-testid="ci-add"
      onSubmit={(e) => {
        e.preventDefault();
        if (errors.length || blocked) return;
        onAdd({ title: title.trim(), content: content.trim(), node_id: node || null, source_label: label.trim() || null, permission_basis: basis, synthetic, ...aiUseBody(ai) });
      }}
    >
      <div className="form-grid">
        <div className="field">
          <label htmlFor={`${id}-t`}>Title</label>
          <input id={`${id}-t`} className="input" value={title} maxLength={300} onChange={(e) => setTitle(e.target.value)} data-testid="ci-title" />
        </div>
        <div className="field">
          <label htmlFor={`${id}-n`}>Taxonomy node (optional)</label>
          <select id={`${id}-n`} className="select" value={node} onChange={(e) => setNode(e.target.value)} data-testid="ci-node">
            <option value="">Whole client (no node)</option>
            {active.map((n) => (
              <option key={n.node_id} value={n.node_id}>
                {n.path_label}
              </option>
            ))}
          </select>
        </div>
        <div className="field span-2">
          <label htmlFor={`${id}-c`}>Content</label>
          <textarea id={`${id}-c`} className="textarea" value={content} maxLength={20000} onChange={(e) => setContent(e.target.value)} data-testid="ci-content" />
        </div>
        <div className="field">
          <label htmlFor={`${id}-l`}>Source label (optional)</label>
          <input id={`${id}-l`} className="input" value={label} maxLength={200} onChange={(e) => setLabel(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-b`}>Permission basis</label>
          <select id={`${id}-b`} className="select" value={basis} onChange={(e) => setBasis(e.target.value as KnowledgePermissionBasis)}>
            {KNOWLEDGE_PERMISSION_BASES.map((b) => (
              <option key={b.value} value={b.value}>
                {b.label}
              </option>
            ))}
          </select>
        </div>
        <AiUseField value={ai} onChange={setAi} />
        <label className="check-row span-2">
          <input type="checkbox" checked={synthetic} onChange={(e) => setSynthetic(e.target.checked)} data-testid="ci-synthetic" /> Test data (never real evidence)
        </label>
      </div>
      <p className="small muted">Text that looks like a credential is refused; instruction-like text is quarantined and never reaches an agent.</p>
      <FormErrors errors={errors} testId="ci-add-errors" />
      <button type="submit" className="btn btn-primary btn-sm" disabled={!!blocked || busy || errors.length > 0} data-testid="ci-add-submit">
        Add intelligence
      </button>
    </form>
  );
}

// ---- per-brand grants -------------------------------------------------------------------------------------------
export function BrandGrantsPanel({ mode, tenant, brand, nodes, blocked }: { mode: ApiMode; tenant: string; brand: string; nodes: TaxonomyNodeOut[]; blocked: string | null }) {
  const load = useCallback(() => clientKnowledgeApi.grants(tenant, brand), [tenant, brand]);
  const grants = useSandbox<KnowledgeGrantList>(mode, load);
  const refresh = grants.refresh;
  const [node, setNode] = useState("");
  const [dialog, setDialog] = useState<{ kind: "grant" } | { kind: "revoke"; grantId: string; label: string } | null>(null);
  const a = useAction();
  const id = useId();
  const g = grants.state.data;
  const active = nodes.filter((n) => n.effective_status === "active");
  const nodeLabel = active.find((n) => n.node_id === node)?.path_label ?? "all of this client's intelligence";
  return (
    <section className="card" aria-labelledby="grants-h" data-testid="brand-grants">
      <div className="card-head">
        <div>
          <h2 id="grants-h">Brand grants for private client intelligence</h2>
          <p className="small muted">Default: {g?.default ?? "not reported"}.</p>
        </div>
      </div>
      <div className="card-body stack">
        <form
          className="row"
          style={{ gap: "0.5rem", flexWrap: "wrap", alignItems: "end" }}
          onSubmit={(e) => {
            e.preventDefault();
            setDialog({ kind: "grant" });
          }}
        >
          <div className="field" style={{ minWidth: 260 }}>
            <label htmlFor={`${id}-n`}>Grant this brand</label>
            <select id={`${id}-n`} className="select" value={node} onChange={(e) => setNode(e.target.value)} data-testid="grant-node">
              <option value="">All of this client&apos;s intelligence</option>
              {active.map((n) => (
                <option key={n.node_id} value={n.node_id}>
                  {n.path_label} (subtree)
                </option>
              ))}
            </select>
          </div>
          <button type="submit" className="btn btn-primary btn-sm" disabled={!!blocked || a.busy} data-testid="grant-open">
            Grant…
          </button>
        </form>
        <RoleNote reason={blocked} />
        <LdStatus a={a} testId="grants" />
        {!g ? (
          <LoadLine what="Grants" state={grants.state} retry={grants.retry} />
        ) : g.grants.length === 0 ? (
          <p className="small muted" data-testid="grants-empty">
            No grant: this brand reads no private client intelligence.
          </p>
        ) : (
          <ul className="list" data-testid="grants-list">
            {g.grants.map((x) => (
              <li key={x.grant_id} className="list-row" style={{ padding: "0.45rem 0" }} data-testid="grant-row" data-status={x.status}>
                <div className="grow">
                  <div className="list-title">
                    {x.node_path ?? "All client intelligence"} <ToneBadge tone={x.status === "active" ? "ok" : "bad"}>{humanize(x.status)}</ToneBadge>
                  </div>
                  <div className="list-sub">
                    {humanize(x.scope)} · granted by {x.granted_by} {formatUtc(x.granted_at)} · {x.reason}
                    {x.revoked_at ? <> · revoked by {x.revoked_by ?? "not reported"} {formatUtc(x.revoked_at)}</> : null}
                  </div>
                </div>
                {x.status === "active" ? (
                  <button type="button" className="btn btn-sm btn-danger" disabled={!!blocked || a.busy} onClick={() => setDialog({ kind: "revoke", grantId: x.grant_id, label: x.node_path ?? "all client intelligence" })} data-testid="grant-revoke">
                    Revoke
                  </button>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </div>
      {dialog ? (
        <ReasonDialog
          title={dialog.kind === "grant" ? `Grant ${nodeLabel} to this brand?` : `Revoke the grant for ${dialog.label}?`}
          confirmLabel={dialog.kind === "grant" ? "Grant" : "Revoke grant"}
          tone={dialog.kind === "grant" ? "success" : "danger"}
          busy={a.busy}
          testId="grant-dialog"
          onCancel={() => setDialog(null)}
          onConfirm={(reason) => {
            const d = dialog;
            setDialog(null);
            a.run(async () => {
              if (d.kind === "grant") {
                const r = await clientKnowledgeApi.grant(tenant, brand, { node_id: node || null, reason }, ldKey("grant"));
                refresh();
                return r.created ? "Granted. The brand reads only approved, active items in scope." : "That grant already exists (no change).";
              }
              const r = await clientKnowledgeApi.revokeGrant(tenant, brand, d.grantId, { reason }, ldKey("grant-revoke"));
              refresh();
              return `Grant revoked: the brand no longer reads that intelligence.${r.held ? ` ${r.held} runs and approvals made from it now wait; see "Withdrawn".` : ""}`;
            });
          }}
        />
      ) : null}
    </section>
  );
}

// ---- shared knowledge visible to this client -------------------------------------------------------------------
export function ClientSharedPanel({ mode, tenant }: { mode: ApiMode; tenant: string }) {
  const load = useCallback(() => clientKnowledgeApi.shared(tenant), [tenant]);
  const shared = useSandbox<SharedKnowledgeList>(mode, load);
  const s = shared.state.data;
  return (
    <section className="card" aria-labelledby="shared-h" data-testid="client-shared">
      <div className="card-head">
        <div>
          <h2 id="shared-h">Shared industry knowledge for this client</h2>
          <p className="small muted">Only approved, active items on nodes inside this client&apos;s authorized taxonomy. Scope: {s?.scope ?? "not reported"}.</p>
        </div>
      </div>
      <div className="card-body">
        {!s ? (
          <LoadLine what="Shared knowledge" state={shared.state} retry={shared.retry} />
        ) : s.items.length === 0 ? (
          <EmptyState icon="globe" title="No shared knowledge for this client's taxonomy yet." testId="shared-empty" />
        ) : (
          <ul className="list" data-testid="shared-list">
            {s.items.map((i) => (
              <li key={i.item_id} className="list-row" style={{ padding: "0.5rem 0" }} data-testid="shared-row">
                <div className="grow">
                  <div className="list-title">
                    {i.title} <SyntheticMark synthetic={i.synthetic} /> <ToneBadge tone={reviewTone(i.review_state)}>{humanize(i.review_state)}</ToneBadge>
                  </div>
                  <div className="list-sub">
                    {i.node_path ?? "node not reported"} · {humanize(i.source_kind)} · {i.source_label} · {humanize(i.permission_basis)} · published {formatUtc(i.published_at)}
                  </div>
                  <div className="small muted">{i.content.slice(0, 220)}</div>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
