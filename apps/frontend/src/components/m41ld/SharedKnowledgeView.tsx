"use client";

/**
 * /platform/knowledge: shared industry knowledge for the Super Admin (Mission 41 Lane D, operator-approved beyond
 * RC4; sandbox, pre-T00). Shared knowledge comes only from curated platform sources or from a client promotion that
 * the client consented to; either way an independent platform reviewer (never the person who added it) approves it
 * before any client can read it. GET /platform/knowledge/promotions · POST /platform/clients/{t}/promotions/{id}/review
 * · GET/POST /platform/knowledge/shared · POST …/shared/{id}/review|revoke · the platform knowledge sources.
 */
import { useCallback, useId, useState } from "react";
import type { KnowledgeSourceList, PromotionQueue, PromotionRow, SharedKnowledgeItem, SharedKnowledgeList, TaxonomyNodeList } from "../../contracts/generated";
import { ldKey, reviewTone, sharedKnowledgeAdminApi, sourcesApi, strippedText, taxonomyAdminApi } from "../../lib/category-intel";
import { formatUtc, humanize } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { countText } from "../../lib/reported";
import { roleBlock } from "../../lib/roles";
import { trustApi } from "../../lib/trust-client";
import { useSandbox } from "../../lib/use-sandbox";
import { FormErrors, useActorRoles } from "../forms/shared";
import { ConnectedOnly, ReasonDialog, RoleNote, useAction } from "../m37/common";
import { EmptyState, KpiCard } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { QuarantinePanel, SourceHealthPanel } from "../m43/KnowledgeOps";
import { KnowledgeSourcesPanel } from "./KnowledgeSources";
import { MeaningPanel, SearchTermsPanel } from "./SearchByMeaning";
import { LabelLine, LdHeader, LdStatus, LdTabs, SyntheticMark, ToneBadge } from "./common";

const ADMIN = { anyOf: ["platform_admin"], what: "Reviewing shared knowledge" } as const;

function Header() {
  return (
    <LdHeader
      area="platform"
      title="Shared industry knowledge"
      subtitle="Curated platform sources and consented client promotions, each approved by an independent platform reviewer before any client can read it. No client's private data is shared without its consent."
      actions={<LdTabs area="platform" current="/platform/knowledge" />}
    />
  );
}

export function SharedKnowledgeView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo")
    return (
      <>
        <Header />
        <ConnectedOnly what="Shared knowledge review" />
      </>
    );
  return <Connected mode={mode} />;
}

function Connected({ mode }: { mode: ApiMode }) {
  const loadQueue = useCallback(() => sharedKnowledgeAdminApi.promotionQueue(), []);
  const queue = useSandbox<PromotionQueue>(mode, loadQueue);
  const loadItems = useCallback(() => sharedKnowledgeAdminApi.items(), []);
  const items = useSandbox<SharedKnowledgeList>(mode, loadItems);
  const loadNodes = useCallback(() => taxonomyAdminApi.nodes(true), []);
  const nodes = useSandbox<TaxonomyNodeList>(mode, loadNodes);
  const roles = useActorRoles(mode);
  const block = roleBlock(roles, ADMIN);
  const refreshQueue = queue.refresh;
  const refreshItems = items.refresh;
  const [dialog, setDialog] = useState<{ kind: "promotion"; p: PromotionRow; tenant: string; decision: "approve" | "reject" } | { kind: "item"; i: SharedKnowledgeItem; decision: "approve" | "reject" | "revoke" | "restore" } | null>(null);
  const a = useAction();
  return (
    <ResourceGate resources={[queue, items, nodes]} header={<Header />} loadingLabel="Loading shared knowledge…" rows={2} kpis={3}>
      {() => {
        const q = (queue.state.data as PromotionQueue).promotions;
        const s = (items.state.data as SharedKnowledgeList).items;
        const all = (nodes.state.data as TaxonomyNodeList).nodes;
        const unreviewed = s.filter((i) => i.review_state === "unreviewed").length;
        return (
          <>
            <Header />
            <div className="grid grid-kpi">
              <KpiCard icon="approvals" label="Promotions awaiting review" value={countText(q.filter((p) => p.status === "consented").length)} note={`${countText(q.filter((p) => p.status === "proposed").length)} waiting for client consent`} />
              <KpiCard icon="database" label="Shared items" value={countText(s.length)} note={`${countText(unreviewed)} unreviewed`} />
              <KpiCard icon="layers" label="Taxonomy nodes" value={countText(all.length)} />
            </div>
            <RoleNote reason={block} />
            <LdStatus a={a} testId="shared-admin" />
            <section className="card section" aria-labelledby="queue-h">
              <div className="card-head">
                <div>
                  <h2 id="queue-h">Client promotions</h2>
                  <p className="small muted">Anonymised copies proposed by a client. Only a consented promotion can be approved, and never by the client&apos;s proposer or consenting admin.</p>
                </div>
              </div>
              <div className="card-body">
                {q.length === 0 ? (
                  <EmptyState icon="inbox" title="No promotion is waiting." testId="queue-empty" />
                ) : (
                  <ul className="list" data-testid="queue-list">
                    {q.map((p) => {
                      const extra = p as PromotionRow & { tenant_id?: unknown; consent_statement?: unknown };
                      const tenant = typeof extra.tenant_id === "string" ? extra.tenant_id : null;
                      return (
                        <li key={p.promotion_id} className="list-row" style={{ alignItems: "flex-start", padding: "0.6rem 0" }} data-testid="queue-row" data-status={p.status}>
                          <div className="grow stack" style={{ gap: "0.2rem" }}>
                            <div className="list-title">
                              {p.title} <ToneBadge tone={reviewTone(p.status)}>{humanize(p.status)}</ToneBadge>
                            </div>
                            <div className="small muted">{p.content.slice(0, 300)}</div>
                            <div className="list-sub">
                              client <code>{tenant ?? "not reported"}</code> · {p.node_path ?? "node not reported"} · {strippedText(p.stripped)} · proposed {formatUtc(p.proposed_at)}
                              {p.consent_by ? <> · consent by {p.consent_by} {formatUtc(p.consent_at)}</> : " · no consent yet"}
                              {typeof extra.consent_statement === "string" ? <> · “{extra.consent_statement}”</> : null}
                            </div>
                          </div>
                          <div className="btn-row">
                            <button type="button" className="btn btn-sm btn-success" disabled={!!block || a.busy || p.status !== "consented" || !tenant} onClick={() => tenant && setDialog({ kind: "promotion", p, tenant, decision: "approve" })} data-testid="queue-approve">
                              Approve
                            </button>
                            <button type="button" className="btn btn-sm" disabled={!!block || a.busy || !tenant} onClick={() => tenant && setDialog({ kind: "promotion", p, tenant, decision: "reject" })} data-testid="queue-reject">
                              Reject
                            </button>
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>
            </section>
            <section className="card section" aria-labelledby="shared-items-h">
              <div className="card-head">
                <div>
                  <h2 id="shared-items-h">Shared knowledge items</h2>
                  <p className="small muted">Collected or entered items stay context-only until a platform reviewer other than the person who added them approves them.</p>
                </div>
              </div>
              <div className="card-body stack">
                <AddSharedItem mode={mode} blocked={block} onAdded={refreshItems} />
                {s.length === 0 ? (
                  <EmptyState icon="database" title="No shared knowledge yet." testId="shared-items-empty" />
                ) : (
                  <div className="table-wrap">
                    <table data-testid="shared-items">
                      <thead>
                        <tr>
                          <th scope="col">Item</th>
                          <th scope="col">Node</th>
                          <th scope="col">Origin</th>
                          <th scope="col">Review</th>
                          <th scope="col">Actions</th>
                        </tr>
                      </thead>
                      <tbody>
                        {s.map((i) => (
                          <tr key={i.item_id} data-testid="shared-item" data-review={i.review_state} data-status={i.status}>
                            <td className="cell-title">
                              {i.title} <SyntheticMark synthetic={i.synthetic} />
                              <div className="cell-sub">{i.content.slice(0, 160)}</div>
                            </td>
                            <td className="small">{i.node_path ?? "node not reported"}</td>
                            <td className="small">
                              {humanize(i.source_kind)} · {i.source_label}
                              <div className="cell-sub">
                                {humanize(i.permission_basis)} · {formatUtc(i.created_at)}
                              </div>
                            </td>
                            <td>
                              <ToneBadge tone={reviewTone(i.review_state)}>{humanize(i.review_state)}</ToneBadge>
                              {i.status !== "active" ? (
                                <>
                                  {" "}
                                  <ToneBadge tone={reviewTone(i.status)}>{humanize(i.status)}</ToneBadge>
                                </>
                              ) : null}
                            </td>
                            <td>
                              <div className="btn-row">
                                {i.review_state === "unreviewed" && i.status === "active" ? (
                                  <>
                                    <button type="button" className="btn btn-sm btn-success" disabled={!!block || a.busy} onClick={() => setDialog({ kind: "item", i, decision: "approve" })} data-testid="shared-approve">
                                      Approve
                                    </button>
                                    <button type="button" className="btn btn-sm" disabled={!!block || a.busy} onClick={() => setDialog({ kind: "item", i, decision: "reject" })}>
                                      Reject
                                    </button>
                                  </>
                                ) : null}
                                {i.status === "active" ? (
                                  <button type="button" className="btn btn-sm btn-danger" disabled={!!block || a.busy} onClick={() => setDialog({ kind: "item", i, decision: "revoke" })} data-testid="shared-revoke">
                                    Revoke
                                  </button>
                                ) : null}
                                {i.status === "revoked" && i.revoked_by ? (
                                  <button type="button" className="btn btn-sm" disabled={!!block || a.busy} onClick={() => setDialog({ kind: "item", i, decision: "restore" })} title={`Withdrawn by ${i.revoked_by}: ${i.revoke_reason ?? ""}`} data-testid="shared-restore">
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
            <div className="section stack">
              <KnowledgeSourcesPanel mode={mode} target={{ level: "shared" }} nodes={all} blocked={block} />
              <SearchTermsPanel mode={mode} blocked={block} />
              {block ? null : <MeaningPanel mode={mode} brand={null} levels={["shared"]} blocked={null} />}
              <QuarantinePanel mode={mode} level="shared" tenantKey="platform" blocked={block} />
              <SourceHealthPanel mode={mode} level="shared" tenantKey="platform" />
            </div>
            <LabelLine />
            {dialog ? (
              <ReasonDialog
                title={
                  dialog.kind === "promotion"
                    ? `${dialog.decision === "approve" ? "Approve" : "Reject"} the promotion "${dialog.p.title}"?`
                    : `${dialog.decision === "restore" ? "Put back" : humanize(dialog.decision)} "${dialog.i.title}"?`
                }
                confirmLabel={dialog.decision === "restore" ? "Put back" : humanize(dialog.decision)}
                tone={dialog.decision === "approve" || dialog.decision === "restore" ? "success" : "danger"}
                busy={a.busy}
                reasonLabel={dialog.decision === "revoke" || dialog.decision === "restore" ? "Reason (recorded in the audit trail)" : "Review note (recorded with your decision)"}
                testId="shared-dialog"
                onCancel={() => setDialog(null)}
                onConfirm={(note) => {
                  const d = dialog;
                  setDialog(null);
                  a.run(async () => {
                    if (d.kind === "promotion") {
                      const r = await sharedKnowledgeAdminApi.reviewPromotion(d.tenant, d.p.promotion_id, { decision: d.decision, note }, ldKey("promo-review"));
                      refreshQueue();
                      refreshItems();
                      return d.decision === "approve" ? `Approved: shared item ${r.shared_item_id ?? "not reported"} is now readable by clients authorized for the node.` : "Promotion rejected: nothing is shared.";
                    }
                    if (d.decision === "revoke") {
                      const r = await sharedKnowledgeAdminApi.revoke(d.i.item_id, { reason: note }, ldKey("shared-revoke"));
                      refreshItems();
                      return `Revoked "${d.i.title}": no client reads it any more.${r.held ? ` ${r.held} runs and approvals of the clients now wait.` : ""}`;
                    }
                    if (d.decision === "restore") {
                      const r = await trustApi.restoreShared(d.i.item_id, note, ldKey("shared-restore"));
                      refreshItems();
                      return `"${d.i.title}" is back and needs a new review. Pieces of ${r.brands_released} brands go on.`;
                    }
                    await sharedKnowledgeAdminApi.review(d.i.item_id, { decision: d.decision, note }, ldKey("shared-review"));
                    refreshItems();
                    return d.decision === "approve" ? `Approved "${d.i.title}": it may now support claims for authorized clients.` : `Rejected "${d.i.title}".`;
                  });
                }}
              >
                {dialog.decision === "approve" ? <p>Your decision is recorded with your identity. The backend refuses it if you added or proposed this knowledge (SELF_APPROVAL).</p> : null}
              </ReasonDialog>
            ) : null}
          </>
        );
      }}
    </ResourceGate>
  );
}

/** A platform admin enters one item from an active MANUAL platform source (the source carries the permission basis). */
function AddSharedItem({ mode, blocked, onAdded }: { mode: ApiMode; blocked: string | null; onAdded: () => void }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const load = useCallback(() => sourcesApi({ level: "shared" }).list(), []);
  const sources = useSandbox<KnowledgeSourceList>(open ? mode : "offline-demo", load);
  const [source, setSource] = useState("");
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [synthetic, setSynthetic] = useState(true);
  const a = useAction();
  const manual = (sources.state.data?.sources ?? []).filter((x) => x.collector === "manual" && x.status === "active");
  const src = manual.find((x) => x.source_id === source) ?? null;
  const errors: string[] = [];
  if (!src) errors.push("Choose an active manual platform source.");
  if (title.trim().length < 1 || title.length > 300) errors.push("Title: 1–300 characters.");
  if (content.trim().length < 1 || content.length > 20000) errors.push("Content: 1–20000 characters.");
  return (
    <div className="stack">
      <div className="btn-row">
        <button type="button" className="btn btn-sm" aria-expanded={open} onClick={() => setOpen((v) => !v)} disabled={!!blocked} data-testid="shared-add-open">
          {open ? "Close" : "Enter a shared item"}
        </button>
      </div>
      <LdStatus a={a} testId="shared-add" />
      {open ? (
        <form
          className="stack"
          data-testid="shared-add"
          onSubmit={(e) => {
            e.preventDefault();
            if (errors.length || blocked || !src) return;
            a.run(async () => {
              const r = await sharedKnowledgeAdminApi.add({ source_id: src.source_id, node_id: src.node_id, title: title.trim(), content: content.trim(), synthetic }, ldKey("shared-add"));
              setOpen(false);
              setTitle("");
              setContent("");
              onAdded();
              return `Added (${humanize(r.review_state).toLowerCase()}). Another platform reviewer must approve it before it can support a claim.`;
            });
          }}
        >
          <div className="form-grid">
            <div className="field">
              <label htmlFor={`${id}-s`}>Manual platform source</label>
              <select id={`${id}-s`} className="select" value={source} onChange={(e) => setSource(e.target.value)} data-testid="shared-add-source">
                <option value="">{sources.state.data ? (manual.length ? "Choose…" : "No active manual source: register one below") : "Loading…"}</option>
                {manual.map((x) => (
                  <option key={x.source_id} value={x.source_id}>
                    {x.name} · {x.node_path ?? "node not reported"}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor={`${id}-t`}>Title</label>
              <input id={`${id}-t`} className="input" value={title} maxLength={300} onChange={(e) => setTitle(e.target.value)} />
            </div>
            <div className="field span-2">
              <label htmlFor={`${id}-c`}>Content</label>
              <textarea id={`${id}-c`} className="textarea" value={content} maxLength={20000} onChange={(e) => setContent(e.target.value)} />
            </div>
            <label className="check-row span-2">
              <input type="checkbox" checked={synthetic} onChange={(e) => setSynthetic(e.target.checked)} /> Synthetic sandbox test data (labelled SYNTHETIC; never real evidence)
            </label>
          </div>
          <FormErrors errors={errors} testId="shared-add-errors" />
          <button type="submit" className="btn btn-primary btn-sm" disabled={!!blocked || a.busy || errors.length > 0}>
            Add shared item
          </button>
        </form>
      ) : null}
    </div>
  );
}
