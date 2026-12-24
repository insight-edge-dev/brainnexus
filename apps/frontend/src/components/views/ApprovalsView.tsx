"use client";

import { useCallback, useId, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import type {
  ApprovalDecisionResponse,
  ApprovalItem as ApiApproval,
  ApprovalList,
  ContentRequestList,
  ContentRequestOut,
  ContextResponse,
} from "../../contracts/generated";
import { SyntheticLabel } from "../SyntheticLabel";
import { ConnectionError } from "../ConnectionError";
import { SandboxApiError, sandboxApi } from "../../lib/sandbox-client";
import { useRetryAll, useSandbox } from "../../lib/use-sandbox";
import { approvalDecision, configuredApprover } from "../../lib/policy";
import { APPROVAL_QUEUE } from "../../mock/data";
import { formatUtc, humanize, parseSubject, platformLabel, shortId } from "../../lib/format";
import { NOT_REPORTED } from "../../lib/reported";
import { Icon } from "../ui/Icon";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { EmptyState, LoadingState, Notice, PageHeader } from "../ui/primitives";
import { ApproverMfaNotice } from "../ui/auth";
import { CreativePackage, isCreativeMedia } from "./CreativePackage";
import { SignoffPanel } from "../m39/SignoffPanel";
import { useAction } from "../m37/common";

function Classification({ kind }: { kind: "content" | "regulated" | "signal" }) {
  if (kind === "regulated") return <span className="badge badge-regulated">REGULATED</span>;
  if (kind === "signal")
    return (
      <span className="chip-row">
        <span className="badge badge-regulated">REGULATED</span>
        <span className="badge badge-hold" data-testid="hold-badge">HOLD</span>
      </span>
    );
  return <span className="badge badge-neutral">Standard</span>;
}

function DecisionBadge({ decision }: { decision: string }) {
  if (decision === "GO") return <span className="badge badge-ok">Approved</span>;
  if (decision === "REJECTED") return <span className="badge badge-bad">Rejected</span>;
  if (decision === "REVOKED") return <span className="badge badge-bad" data-testid="revoked-badge">Revoked by policy</span>;
  return <span className="badge badge-warn">Pending</span>;
}

/* ---------------- Offline demo ---------------- */

function OfflineApprovals() {
  const approver = configuredApprover();
  return (
    <>
      <PageHeader eyebrow="Governance" title="Approvals" subtitle="Human approval queue for drafted content. Offline demo data." />
      <div className="stack">
        <Notice tone="warn" icon="user">
          <span data-testid="approver-status">
            Named human approver: <strong>{approver ?? "not configured (PENDING)"}</strong>. AI review never replaces the
            required independent human review.
          </span>
        </Notice>
        <section className="card">
          <div className="table-wrap">
            <table>
              <caption>
                Approval queue <SyntheticLabel />
              </caption>
              <thead>
                <tr>
                  <th scope="col">Item</th>
                  <th scope="col">Channel</th>
                  <th scope="col">Classification</th>
                  <th scope="col">Requested (UTC)</th>
                  <th scope="col">Action</th>
                </tr>
              </thead>
              <tbody>
                {APPROVAL_QUEUE.map((item) => {
                  const d = approvalDecision(item, approver);
                  const reasonId = `reason-${item.approval_id}`;
                  return (
                    <tr key={item.approval_id} data-testid="approval-row" data-kind={item.kind}>
                      <th scope="row">
                        <span className="cell-title">
                          <span>
                            {item.title} <SyntheticLabel />
                          </span>
                          <span className="cell-sub mono">{item.approval_id}</span>
                        </span>
                      </th>
                      <td>{item.channel_label}</td>
                      <td>
                        <Classification kind={item.kind} />
                      </td>
                      <td>
                        <time dateTime={item.requested_at}>{formatUtc(item.requested_at)}</time>
                      </td>
                      <td>
                        <button
                          type="button"
                          className="btn btn-sm btn-success"
                          // FM-6: offline there is no backend to record a decision, so this is never a dead "enabled" button.
                          disabled
                          aria-describedby={reasonId}
                          aria-label={`Approve ${item.title}`}
                          data-testid="approve-button"
                        >
                          <Icon name="check" size={13} /> Approve
                        </button>
                        <span id={reasonId} className="reason">
                          {d.approvable ? "Offline Demo Mode: decisions are recorded only by the backend in Connected Sandbox Mode" : d.reason}
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </>
  );
}

/* ---------------- Connected sandbox ---------------- */

type Tab = "all" | "PENDING" | "GO" | "REJECTED" | "REVOKED";
interface PendingDecision {
  item: ApiApproval;
  decision: "approve" | "reject";
  key: string;
}

function newKey(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `k-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

function blockReason(item: ApiApproval, canDecide: boolean): string | null {
  if (item.kind === "signal") return "HOLD — buy/sell signal content is not approvable";
  if (item.decision === "REVOKED") return `Revoked by a brand policy change${item.revoked_reason ? ` (${item.revoked_reason})` : ""}; redraft and review again`;
  if (item.decision !== "PENDING") return `Already ${item.decision === "GO" ? "approved" : "rejected"} (synthetic)`;
  if (item.viewer_is_author === true) return "You submitted this item: an independent named approver must decide it (self-approval refused, R16-02)";
  if (!canDecide) return "Your sandbox role cannot decide approvals (sandbox_approver required)";
  if (!item.asset_hash) return "No asset hash recorded; the backend cannot bind a decision";
  return null;
}

function DetailPanel({ item, request, onClose, roles, onChanged }: { item: ApiApproval; request: ContentRequestOut | null; onClose: () => void; roles: string[] | null; onChanged: () => void }) {
  const { title, category } = parseSubject(item.title);
  const revision = useAction();
  return (
    <section className="card" data-testid="approval-detail">
      <div className="card-head">
        <div>
          <h2>{title}</h2>
          <p>Approval details · synthetic sandbox item</p>
        </div>
        <button type="button" className="btn btn-sm btn-ghost" onClick={onClose} aria-label="Close details">
          <Icon name="x" size={15} />
        </button>
      </div>
      <div className="card-body stack">
        <div className="chip-row">
          <DecisionBadge decision={item.decision} />
          <Classification kind={item.kind} />
          {category && <span className="badge badge-neutral">{category}</span>}
        </div>
        <dl className="kv">
          <dt>Approval ID</dt>
          <dd className="mono">{item.approval_id}</dd>
          <dt>Subject</dt>
          <dd className="mono">{item.subject_ref}</dd>
          <dt>Scope</dt>
          <dd>
            {item.brand_id ?? "—"} / {item.property_id ?? "—"}
          </dd>
          <dt>Requested</dt>
          <dd>{formatUtc(item.requested_at)}</dd>
          <dt>Asset hash</dt>
          <dd className="mono">{item.asset_hash ? shortId(item.asset_hash, 24) : "—"}</dd>
          {item.hold_reason && (
            <>
              <dt>Hold reason</dt>
              <dd>{item.hold_reason.replace(/_/g, " ")}</dd>
            </>
          )}
          {item.approver_id && (
            <>
              <dt>Decided by</dt>
              <dd>
                {item.approver_id} ({item.approver_kind ?? "unknown"})
              </dd>
            </>
          )}
          {item.note && (
            <>
              <dt>Note</dt>
              <dd>{item.note}</dd>
            </>
          )}
        </dl>
        <SignoffPanel key={`${item.approval_id}-${item.decision}-${item.content_version ?? ""}`} approvalId={item.approval_id} roles={roles} revision={revision} onChanged={onChanged} />
        <div>
          <div className="field-label" style={{ marginBottom: "0.4rem" }}>Content preview</div>
          {request ? (
            <>
              <p className="small muted" style={{ marginBottom: "0.4rem" }}>
                {platformLabel(request.platform)} · {humanize(request.format)} · request {shortId(request.request_id)}
              </p>
              <div className="draft" data-testid="approval-draft">{request.draft ?? "(no draft text)"}</div>
              {isCreativeMedia(request.media) && (
                <div className="mt-1">
                  <CreativePackage media={request.media} />
                </div>
              )}
            </>
          ) : (
            <p className="small muted">
              This seeded synthetic item has no draft body attached; only its subject and asset hash are recorded. Drafts
              created in Content Studio show their full text here.
            </p>
          )}
        </div>
      </div>
    </section>
  );
}

function ConnectedApprovals() {
  const approvals = useSandbox<ApprovalList>("connected-sandbox", sandboxApi.approvals);
  const ctx = useSandbox<ContextResponse>("connected-sandbox", sandboxApi.context);
  const requests = useSandbox<ContentRequestList>("connected-sandbox", sandboxApi.contentRequests);
  const retryAll = useRetryAll(approvals.retry, ctx.retry, requests.retry);
  const [tab, setTab] = useState<Tab>("all");
  const [selected, setSelected] = useState<string | null>(null);
  const [pending, setPending] = useState<PendingDecision | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [dialogError, setDialogError] = useState<string | null>(null);
  const [result, setResult] = useState<ApprovalDecisionResponse | null>(null);
  const noteId = useId();
  const { refresh: refreshApprovals } = approvals;

  const open = useCallback((item: ApiApproval, decision: "approve" | "reject") => {
    setNote("");
    setDialogError(null);
    setPending({ item, decision, key: newKey() });
  }, []);

  const submit = useCallback(async () => {
    if (!pending || !pending.item.asset_hash) return;
    setBusy(true);
    setDialogError(null);
    try {
      const res = await sandboxApi.decideApproval(
        pending.item.approval_id,
        { decision: pending.decision, asset_hash: pending.item.asset_hash, note: note.trim() || null },
        pending.key,
      );
      setResult(res);
      setPending(null);
      refreshApprovals();
    } catch (e) {
      const msg = e instanceof SandboxApiError ? `${e.message} (${e.errorCode})` : "The decision could not be recorded.";
      setDialogError(msg);
    } finally {
      setBusy(false);
    }
  }, [pending, note, refreshApprovals]);

  const header = (
    <PageHeader
      eyebrow="Governance"
      title="Approvals"
      subtitle="Review drafted content before anything can move toward delivery. Decisions here are sandbox decisions and only produce synthetic receipts."
      actions={
        <button type="button" className="btn btn-sm" onClick={refreshApprovals}>
          <Icon name="refresh" size={14} /> Refresh
        </button>
      }
    />
  );

  const failed = [approvals, ctx, requests].find((s) => s.state.status === "error");
  if (failed?.state.error) {
    return (
      <>
        {header}
        <ConnectionError error={failed.state.error} onRetry={retryAll} />
      </>
    );
  }
  if (!approvals.state.data || !ctx.state.data || !requests.state.data) {
    return (
      <>
        {header}
        <LoadingState label="Loading approvals from the connected sandbox…" rows={2} />
      </>
    );
  }

  const items = approvals.state.data.items;
  const canDecide = ctx.state.data.roles.includes("sandbox_approver");
  const byApproval = new Map<string, ContentRequestOut>();
  for (const r of requests.state.data.items) if (r.approval?.approval_id) byApproval.set(r.approval.approval_id, r);
  const counts: Record<Tab, number> = {
    all: items.length,
    PENDING: items.filter((i) => i.decision === "PENDING").length,
    GO: items.filter((i) => i.decision === "GO").length,
    REJECTED: items.filter((i) => i.decision === "REJECTED").length,
    REVOKED: items.filter((i) => i.decision === "REVOKED").length,
  };
  const shown = tab === "all" ? items : items.filter((i) => i.decision === tab);
  const sel = items.find((i) => i.approval_id === selected) ?? null;

  return (
    <>
      {header}
      <div className="stack">
        <Notice tone="info" icon="user">
          <span data-testid="approver-status">
            Sandbox approver role:{" "}
            <strong>{canDecide ? "sandbox_approver (backend role, synthetic only)" : "not granted to this operator"}</strong>. A
            sandbox approval can only produce a mock receipt; it is never real evidence and does not replace the named
            independent human review.
          </span>
        </Notice>
        <ApproverMfaNotice />
        {result && (
          <div role="status" data-testid="decision-result">
            <Notice tone={result.decision === "GO" ? "ok" : "warn"}>
              {/* Mission 39 lane G: a first sign-off under a dual-independent (or financial) policy leaves the approval
                  PENDING; it was shown as "Rejected" before. */}
              {result.decision === "PENDING" ? (
                <span data-testid="decision-partial">
                  Sign-off recorded{result.capacity ? ` (${result.capacity})` : ""}: the approval is <strong>still pending</strong> until the policy&apos;s other independent sign-off(s) arrive.{" "}
                </span>
              ) : null}
              Decision recorded: <strong>{result.decision === "GO" ? "Approved" : result.decision === "PENDING" ? "Pending (partial)" : "Rejected"}</strong> by {result.approver_id} (
              {result.approver_kind ?? `approver kind ${NOT_REPORTED}`}).{" "}
              {result.receipt ? (
                <>
                  Synthetic receipt issued: <code>{String((result.receipt as Record<string, unknown>).receipt_id ?? "receipt")}</code> —
                  no external call was made.
                </>
              ) : (
                "No receipt issued."
              )}
            </Notice>
          </div>
        )}

        {sel && <DetailPanel key={sel.approval_id} item={sel} request={byApproval.get(sel.approval_id) ?? null} onClose={() => setSelected(null)} roles={ctx.state.data.roles} onChanged={refreshApprovals} />}
        <div>
          <section className="card">
            <div className="toolbar">
              <div className="tabs" role="tablist" aria-label="Approval status">
                {(
                  [
                    ["all", "All"],
                    ["PENDING", "Pending"],
                    ["GO", "Approved"],
                    ["REJECTED", "Rejected"],
                    ["REVOKED", "Revoked"],
                  ] as const
                ).map(([k, label]) => (
                  <button key={k} type="button" role="tab" className="tab" aria-selected={tab === k} onClick={() => setTab(k)}>
                    {label} <span className="tab-count">{counts[k]}</span>
                  </button>
                ))}
              </div>
            </div>
            {items.length === 0 ? (
              <EmptyState icon="approvals" title="No approvals in this scope (empty state).">
                Drafts created in Content Studio enter this queue automatically.
              </EmptyState>
            ) : shown.length === 0 ? (
              <EmptyState icon="inbox" title="No items with this status" testId="tab-empty" />
            ) : (
              <div className="table-wrap">
                <table>
                  <caption>
                    Approval queue (connected sandbox) <SyntheticLabel />
                  </caption>
                  <thead>
                    <tr>
                      <th scope="col">Item</th>
                      <th scope="col">Classification</th>
                      <th scope="col">Requested</th>
                      <th scope="col">Status</th>
                      <th scope="col">Decision</th>
                    </tr>
                  </thead>
                  <tbody>
                    {shown.map((item) => {
                      const { title } = parseSubject(item.title);
                      const reason = blockReason(item, canDecide);
                      const reasonId = `reason-${item.approval_id}`;
                      const req = byApproval.get(item.approval_id);
                      return (
                        <tr key={item.approval_id} data-testid="approval-row" data-kind={item.kind} data-decision={item.decision} data-own={item.viewer_is_author === true ? "true" : "false"}>
                          <th scope="row">
                            <span className="cell-title">
                              <span>
                                {req ? `${platformLabel(req.platform)} ${humanize(req.format).toLowerCase()} draft` : title} <SyntheticLabel />
                              </span>
                              <span className="cell-sub">
                                {item.brand_id ?? "—"} / {item.property_id ?? "—"}
                              </span>
                            </span>
                          </th>
                          <td>
                            <Classification kind={item.kind} />
                          </td>
                          <td className="nowrap">
                            <time dateTime={item.requested_at}>{formatUtc(item.requested_at)}</time>
                          </td>
                          <td>
                            <DecisionBadge decision={item.decision} />
                            {item.separation_of_duties === "VIOLATED_LEGACY" && (
                              <span className="badge badge-warn" data-testid="separation-violation" title="Historical record: the approver is the author. Kept unchanged for audit; synthetic, cannot satisfy a gate.">
                                Self-approved (legacy)
                              </span>
                            )}
                          </td>
                          <td>
                            <div className="btn-row">
                              <button
                                type="button"
                                className="btn btn-sm btn-success"
                                disabled={reason !== null}
                                aria-describedby={reason ? reasonId : undefined}
                                aria-label={`Approve ${item.title}`}
                                data-testid="approve-button"
                                onClick={() => open(item, "approve")}
                              >
                                <Icon name="check" size={13} /> Approve
                              </button>
                              <button
                                type="button"
                                className="btn btn-sm btn-danger"
                                disabled={reason !== null}
                                aria-label={`Reject ${item.title}`}
                                data-testid="reject-button"
                                onClick={() => open(item, "reject")}
                              >
                                <Icon name="x" size={13} /> Reject
                              </button>
                              <button
                                type="button"
                                className="btn btn-sm btn-ghost"
                                aria-label={`Details for ${item.title}`}
                                aria-pressed={selected === item.approval_id}
                                onClick={() => setSelected(selected === item.approval_id ? null : item.approval_id)}
                              >
                                Details
                              </button>
                            </div>
                            {reason && (
                              <span id={reasonId} className="reason">{reason}</span>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>
      </div>

      {pending && (
        <ConfirmDialog
          title={pending.decision === "approve" ? "Approve this sandbox item?" : "Reject this sandbox item?"}
          confirmLabel={pending.decision === "approve" ? "Confirm approval" : "Confirm rejection"}
          confirmTone={pending.decision === "approve" ? "success" : "danger"}
          busy={busy}
          onConfirm={submit}
          onCancel={() => setPending(null)}
        >
          <p>
            <strong>{parseSubject(pending.item.title).title}</strong>
            <br />
            <span className="small mono">{pending.item.approval_id}</span>
          </p>
          <Notice tone="warn" icon="lock">
            This is a <strong>sandbox decision</strong> recorded by the backend (role <code>sandbox_approver</code>).
            {pending.decision === "approve"
              ? " Approval issues a synthetic receipt only. Nothing is published and no provider is called."
              : " Rejection closes the item; no receipt is issued."}
            {pending.item.kind === "regulated" && " Regulated content still requires the named independent human review before any real use."}
          </Notice>
          <div className="field">
            <label htmlFor={noteId}>Decision note (optional)</label>
            <textarea id={noteId} className="textarea" style={{ minHeight: 70 }} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />
          </div>
          {dialogError && (
            <div role="alert">
              <Notice tone="bad">{dialogError}</Notice>
            </div>
          )}
        </ConfirmDialog>
      )}
    </>
  );
}

export function ApprovalsView({ mode }: { mode: ApiMode }) {
  return mode === "offline-demo" ? <OfflineApprovals /> : <ConnectedApprovals />;
}
