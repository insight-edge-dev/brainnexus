"use client";

import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import type {
  ApprovalDecisionResponse,
  ApprovalItem as ApiApproval,
  ApprovalList,
  ContentItemDetail,
  ContentRequestList,
  ContentRequestLine,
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
import { WHY_NOT_DECIDE, whoCan } from "../../lib/who-decides";
import { decisionHref } from "../../lib/work-client";
import { RECORD_NOTE, reasonText, recordText } from "../../lib/plain-text";
import { contentApi, contentHref, contentMediaUrl } from "../../lib/content-client";
import { executionHref } from "../../lib/executions-client";
import { STAND_IN } from "../../lib/studio-words";
import { SectionGate } from "../m41/common";
import { PreviewPanel } from "../m41/ContentDetailView";
import { MediaBadge } from "../m44/MediaBadge";
import { ClientsWaiting } from "../m45/ClientsWaiting";
import { StoppedNote } from "../m45/StoppedNote";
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

function DecisionBadge({ decision, kind }: { decision: string; kind?: string | null }) {
  if (decision === "GO") return <span className="badge badge-ok">{kind === "HUMAN_PUBLICATION" ? "Approved for publication" : "Approved in the rehearsal"}</span>;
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
                          {d.approvable ? "Decisions are not possible in the offline demonstration" : d.reason}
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

const GROUP: Record<string, string> = { content: "Content", draft: "Draft", working_step: "Working step" };

/** The title a person knows; the stored reference stays in the details. */
const titleOf = (i: ApiApproval): string => {
  const title = i.display_title ?? parseSubject(i.title).title;
  return i.group === "working_step" ? reasonText(title) : title;
};

/** The files of the content item this approval is about, in the viewer every page uses. */
function ItemPreview({ contentId }: { contentId: string }) {
  const load = useCallback(() => contentApi.get(contentId, null), [contentId]);
  const item = useSandbox<ContentItemDetail>("connected-sandbox", load);
  return (
    <SectionGate state={item.state} retry={item.retry} what="Content item" testId="approval-content-state" rows={1}>
      {(d) => <PreviewPanel key={`${d.content_id}:${d.selected_version}`} mode="connected-sandbox" d={d} tenant={null} />}
    </SectionGate>
  );
}

function Thumb({ item }: { item: ApiApproval }) {
  const a = item.about;
  const url = a?.content_id && a.thumbnail_sha256 ? contentMediaUrl(a.content_id, a.thumbnail_sha256, "preview", null) : null;
  // eslint-disable-next-line @next/next/no-img-element -- same-origin preview, authorized on each request
  return <span className="media-thumb approval-thumb">{url ? <img src={url} alt="" loading="lazy" /> : <Icon name={item.group === "working_step" ? "database" : "file"} size={16} />}</span>;
}

type Tab = "all" | "PENDING" | "GO" | "REJECTED" | "REVOKED";
interface PendingDecision {
  item: ApiApproval;
  decision: "approve" | "reject";
  key: string;
}

function newKey(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `k-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

function blockReason(item: ApiApproval): string | null {
  if (item.kind === "signal") return "HOLD — buy/sell signal content is not approvable";
  if (item.decision === "REVOKED") return `Withdrawn${item.revoked_reason ? `: ${item.revoked_reason.split(": ").slice(1).join(": ") || item.revoked_reason}` : ""}. A new version has its own request`;
  if (item.decision !== "PENDING") return `Already ${item.decision === "GO" ? (item.approver_kind === "HUMAN_PUBLICATION" ? "approved for publication" : "approved in the rehearsal") : "rejected"}`;
  if (item.why_not !== null) return WHY_NOT_DECIDE[item.why_not ?? "ROLE"] ?? WHY_NOT_DECIDE.ROLE;
  if (!item.asset_hash) return "The content of this version is not stored, so nobody can decide about it";
  return null;
}

/** The text of an order of the Content Studio: read when it is opened, because the list has no texts. */
function StudioDraft({ requestId }: { requestId: string }) {
  const load = useCallback(() => sandboxApi.contentRequest(requestId), [requestId]);
  const one = useSandbox<ContentRequestOut>("connected-sandbox", load);
  return (
    <SectionGate state={one.state} retry={one.retry} what="the text" testId="approval-draft-state" rows={1}>
      {(r) => (
        <div>
          <div className="field-label" style={{ marginBottom: "0.4rem" }}>The stand-in text</div>
          <p className="small muted" style={{ marginBottom: "0.4rem" }}>
            {platformLabel(r.platform)} · {humanize(r.format)}. {STAND_IN}
          </p>
          <div className="draft" data-testid="approval-draft">{r.draft ?? "No text was made."}</div>
          {isCreativeMedia(r.media) && (
            <div className="mt-1">
              <CreativePackage media={r.media} />
            </div>
          )}
        </div>
      )}
    </SectionGate>
  );
}

function DetailPanel({ item, request, onClose, roles, onChanged }: { item: ApiApproval; request: ContentRequestLine | null; onClose: () => void; roles: string[] | null; onChanged: () => void }) {
  const { category } = parseSubject(item.title);
  const title = titleOf(item);
  const about = item.about;
  const revision = useAction();
  return (
    <section className="card" data-testid="approval-detail">
      <div className="card-head">
        <div>
          <h2>{title}</h2>
          <p>
            {[item.group ? GROUP[item.group] : null, about?.workflow, about?.format_label, about?.status_label].filter(Boolean).join(" · ") || "Approval details"} {about?.media_status ? <MediaBadge of={about} long /> : <SyntheticLabel />}
          </p>
          <p className="btn-row mt-1">
            <Link className="btn btn-sm btn-primary" href={decisionHref(item.approval_id, null)} data-testid="approval-open-decision">
              Evidence, options and time limit
            </Link>
            {about?.content_id ? (
              <Link className="btn btn-sm" href={contentHref(about.content_id, null, null, item.subject_ref.startsWith("native:") ? "platforms" : undefined)} data-testid="approval-open-content">
                Open the content
              </Link>
            ) : null}
            {about?.execution ? (
              <Link className="btn btn-sm" href={executionHref(about.execution.kind, about.execution.id)} data-testid="approval-open-execution">
                See how it was made
              </Link>
            ) : null}
          </p>
        </div>
        <button type="button" className="btn btn-sm btn-ghost" onClick={onClose} aria-label="Close details">
          <Icon name="x" size={15} />
        </button>
      </div>
      <div className="card-body stack">
        <div className="chip-row">
          <DecisionBadge decision={item.decision} kind={item.approver_kind} />
          <Classification kind={item.kind} />
          {category && <span className="badge badge-neutral">{category}</span>}
        </div>
        {about?.content_id ? <ItemPreview contentId={about.content_id} /> : null}
        <dl className="kv">
          <dt>Brand and property</dt>
          <dd>
            {item.brand_name ?? item.brand_id ?? "—"} / {item.property_name ?? item.property_id ?? "—"}
          </dd>
          <dt>Requested</dt>
          <dd>{formatUtc(item.requested_at)}</dd>
          {item.hold_reason && (
            <>
              <dt>Why it is held</dt>
              <dd>{item.hold_reason.replace(/_/g, " ")}</dd>
            </>
          )}
          {item.approver_id && (
            <>
              <dt>Decided by</dt>
              <dd>
                {item.approver_id}{item.decision === "GO" ? (item.approver_kind === "HUMAN_PUBLICATION" ? ", for publication" : ", for the rehearsal") : ""}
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
        <details className="support small">
          <summary>Details for support</summary>
          <p style={{ overflowWrap: "anywhere" }}>
            Request: <code>{item.approval_id}</code> · Subject: <code>{item.subject_ref}</code> · Fingerprint: <code>{item.asset_hash ? shortId(item.asset_hash, 24) : "none"}</code>
          </p>
        </details>
        <SignoffPanel key={`${item.approval_id}-${item.decision}-${item.content_version ?? ""}`} approvalId={item.approval_id} roles={roles} revision={revision} onChanged={onChanged} />
        {request ? (
          <StudioDraft key={request.request_id} requestId={request.request_id} />
        ) : about?.words ? (
          <div>
            <div className="field-label" style={{ marginBottom: "0.4rem" }}>{item.group === "working_step" ? "What is decided" : "The words"}</div>
            <div className="draft" data-testid="approval-draft">{item.group === "working_step" ? recordText(about.words) : about.words}</div>
            {item.group === "working_step" ? <p className="small muted mt-1">{RECORD_NOTE}</p> : null}
          </div>
        ) : about?.content_id ? null : (
          <p className="small muted" data-testid="approval-no-preview">
            {item.group === "working_step" ? "A working step of the Central Brain: a source, a record or a report. It has no files to look at." : "Only the subject and the asset hash of this item are recorded; it has no draft text."}
          </p>
        )}
      </div>
    </section>
  );
}

function ConnectedApprovals() {
  const [tab, setTab] = useState<Tab>("PENDING");
  const [workingSteps, setWorkingSteps] = useState(false);
  const [trail, setTrail] = useState<string[]>([]);
  const cursor = trail.at(-1) ?? null;
  const loadQueue = useCallback(() => sandboxApi.approvalQueue({ decision: tab === "all" ? null : tab, workingSteps, cursor }), [tab, workingSteps, cursor]);
  const approvals = useSandbox<ApprovalList>("connected-sandbox", loadQueue);
  const ctx = useSandbox<ContextResponse>("connected-sandbox", sandboxApi.context);
  const requests = useSandbox<ContentRequestList>("connected-sandbox", sandboxApi.contentRequests);
  const retryAll = useRetryAll(approvals.retry, ctx.retry, requests.retry);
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
        { decision: pending.decision, asset_hash: pending.item.asset_hash, content_version: pending.item.content_version ?? null, note: note.trim() || null },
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
      subtitle="Look at the finished content, then approve or reject it. Nothing is published by an approval."
      actions={
        <button type="button" className="btn btn-sm" onClick={refreshApprovals}>
          <Icon name="refresh" size={14} /> Refresh
        </button>
      }
    />
  );

  // the requests only add the words of the draft to a row: the queue does not wait for them
  const failed = [approvals, ctx].find((s) => s.state.status === "error");
  if (failed?.state.error) {
    return (
      <>
        {header}
        <ConnectionError error={failed.state.error} onRetry={retryAll} />
      </>
    );
  }
  if (!approvals.state.data || !ctx.state.data) {
    return (
      <>
        {header}
        <LoadingState label="Loading approvals…" rows={2} />
      </>
    );
  }

  const items = approvals.state.data.items;
  const deciding = approvals.state.data.deciding;
  const byApproval = new Map<string, ContentRequestLine>();
  for (const r of requests.state.data?.items ?? []) if (r.approval_id) byApproval.set(r.approval_id, r);
  const c = approvals.state.data.counts;
  const counts: Record<Tab, number> | null = c ? { all: c.pending + c.approved + c.rejected + c.revoked, PENDING: c.pending, GO: c.approved, REJECTED: c.rejected, REVOKED: c.revoked } : null;
  // a backend that does not filter yet still shows only what was asked for
  const shown = tab === "all" ? items : items.filter((i) => i.decision === tab);
  const next = approvals.state.data.next_cursor ?? null;
  const choose = (k: Tab, steps: boolean) => {
    setTab(k);
    setWorkingSteps(steps);
    setTrail([]);
  };
  const sel = items.find((i) => i.approval_id === selected) ?? null;
  // The queue of a platform administrator is their own; what waits at the clients stands above it, and an empty queue is not shown.
  const platform = ctx.state.data.roles.includes("platform_admin");
  const none = items.length === 0 && (tab === "all" || counts?.all === 0);

  return (
    <>
      {header}
      <div className="stack">
        <Notice tone="info" icon="user">
          <span data-testid="approver-status">
            May you decide?{" "}
            <strong>{deciding.may_decide ? "Yes." : "No."}</strong> {deciding.may_decide ? "Nobody can approve a piece they made or asked for." : platform ? "The approvers of each client decide about its content. You can read all of it, and every look is recorded." : whoCan(deciding, "your team")}
          </span>
        </Notice>
        <ApproverMfaNotice />
        {platform ? <ClientsWaiting /> : null}
        {result && (
          <div role="status" data-testid="decision-result">
            <Notice tone={result.decision === "GO" ? "ok" : "warn"}>
              {/* Mission 39 lane G: a first sign-off under a dual-independent (or financial) policy leaves the approval
                  PENDING; it was shown as "Rejected" before. */}
              {result.decision === "PENDING" ? (
                <span data-testid="decision-partial">
                  Your signature is recorded. The approval is <strong>still pending</strong>: another person has to sign as well.{" "}
                </span>
              ) : null}
              Decision recorded: <strong>{result.decision === "GO" ? "Approved in the rehearsal" : result.decision === "PENDING" ? "Waits for the other signature" : "Rejected"}</strong> by {result.approver_id}.{" "}
              {result.receipt ? (
                <>
                  A practice receipt was written. Nothing was sent anywhere.
                </>
              ) : (
                "Nothing was sent anywhere."
              )}
            </Notice>
          </div>
        )}

        {sel && <DetailPanel key={sel.approval_id} item={sel} request={byApproval.get(sel.approval_id) ?? null} onClose={() => setSelected(null)} roles={ctx.state.data.roles} onChanged={refreshApprovals} />}
        {platform && none && !c?.working_steps ? null : <div>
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
                  <button key={k} type="button" role="tab" className="tab" aria-selected={tab === k} onClick={() => choose(k, workingSteps)} data-testid={`approvals-tab-${k}`}>
                    {label} {counts ? <span className="tab-count">{counts[k]}</span> : null}
                  </button>
                ))}
              </div>
              <label className="row small" style={{ gap: "0.35rem" }}>
                <input type="checkbox" checked={workingSteps} onChange={(e) => choose(tab, e.target.checked)} data-testid="approvals-working-steps" /> Show working steps of the Central Brain{c ? ` (${c.working_steps})` : ""}
              </label>
            </div>
            <StoppedNote n={c?.stopped} />
            {none ? (
              <EmptyState icon="approvals" title={platform ? "Your own queue is empty." : "Nothing waits for a decision."}>
                {platform ? "What waits at the clients stands above." : "Finished content and drafts from Content Studio enter this queue automatically."}
              </EmptyState>
            ) : shown.length === 0 ? (
              <EmptyState icon="inbox" title="No items with this status" testId="tab-empty" />
            ) : (
              <div className="table-wrap">
                <table className="data-table">
                  <caption>
                    Approval queue <SyntheticLabel />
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
                      const reason = blockReason(item);
                      const reasonId = `reason-${item.approval_id}`;
                      const req = byApproval.get(item.approval_id);
                      return (
                        <tr key={item.approval_id} data-testid="approval-row" data-kind={item.kind} data-decision={item.decision} data-own={item.viewer_is_author === true ? "true" : "false"}>
                          <th scope="row">
                            <span className="row" style={{ gap: "0.6rem", alignItems: "flex-start", flexWrap: "nowrap" }}>
                              <Thumb item={item} />
                              <span className="cell-title">
                                <button type="button" className="btn btn-ghost btn-sm" style={{ padding: 0, textAlign: "left", whiteSpace: "normal", justifyContent: "flex-start" }} onClick={() => setSelected(selected === item.approval_id ? null : item.approval_id)} data-testid="approval-title">
                                  {req ? `${platformLabel(req.platform)} ${humanize(req.format).toLowerCase()} draft` : titleOf(item)}
                                </button>
                                <span className="cell-sub">
                                  {[item.group && item.group !== "content" ? GROUP[item.group] : null, item.about?.format_label ?? item.about?.workflow, item.about?.status_label, item.brand_name ?? item.brand_id ?? "no brand"].filter(Boolean).join(" · ")}
                                </span>
                                {item.decision === "PENDING" && item.urgent_until ? (
                                  <span className={`badge ${new Date(item.urgent_until) > new Date() ? "badge-warn" : "badge-bad"}`} data-testid="approval-urgent">
                                    {new Date(item.urgent_until) > new Date() ? `Urgent, true until ${formatUtc(item.urgent_until)}` : `Its news ran out on ${formatUtc(item.urgent_until)}`}
                                  </span>
                                ) : null}
                                <span>{item.about?.media_status ? <MediaBadge of={item.about} /> : <SyntheticLabel />}</span>
                              </span>
                            </span>
                          </th>
                          <td data-label="Classification">
                            <Classification kind={item.kind} />
                          </td>
                          <td className="nowrap" data-label="Requested">
                            <time dateTime={item.requested_at}>{formatUtc(item.requested_at)}</time>
                          </td>
                          <td data-label="Status">
                            <DecisionBadge decision={item.decision} kind={item.approver_kind} />
                            {item.separation_of_duties === "VIOLATED_LEGACY" && (
                              <span className="badge badge-warn" data-testid="separation-violation" title="Historical record: the approver is the author. Kept unchanged; it does not count as an approval.">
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
                                aria-label={`Approve ${titleOf(item)}`}
                                data-testid="approve-button"
                                onClick={() => open(item, "approve")}
                              >
                                <Icon name="check" size={13} /> Approve
                              </button>
                              <button
                                type="button"
                                className="btn btn-sm btn-danger"
                                disabled={reason !== null}
                                aria-label={`Reject ${titleOf(item)}`}
                                data-testid="reject-button"
                                onClick={() => open(item, "reject")}
                              >
                                <Icon name="x" size={13} /> Reject
                              </button>
                              <button
                                type="button"
                                className="btn btn-sm btn-ghost"
                                aria-label={`Details for ${titleOf(item)}`}
                                aria-pressed={selected === item.approval_id}
                                onClick={() => setSelected(selected === item.approval_id ? null : item.approval_id)}
                              >
                                Details
                              </button>
                              <Link className="btn btn-sm btn-ghost" href={decisionHref(item.approval_id, null)} aria-label={`Evidence and options for ${titleOf(item)}`} data-testid="approval-decision-link">
                                Evidence
                              </Link>
                            </div>
                            {reason && (
                              <span id={reasonId} className="reason">{reason}</span>
                            )}
                            {!reason && item.group === "content" && item.why_not_publish ? (
                              <span className="reason" data-testid="approval-no-publish">{WHY_NOT_DECIDE[item.why_not_publish] ?? WHY_NOT_DECIDE.ROLE}. Here you can approve it in the rehearsal or reject it.</span>
                            ) : null}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
            {trail.length || next ? (
              <div className="btn-row" style={{ padding: "0.75rem 1.25rem" }}>
                <button type="button" className="btn btn-sm" disabled={!trail.length} onClick={() => setTrail(trail.slice(0, -1))} data-testid="approvals-newer">
                  Newer
                </button>
                <button type="button" className="btn btn-sm" disabled={!next} onClick={() => next && setTrail([...trail, next])} data-testid="approvals-older">
                  Older
                </button>
              </div>
            ) : null}
          </section>
        </div>}
      </div>

      {pending && (
        <ConfirmDialog
          title={pending.decision === "approve" ? "Approve this piece?" : "Reject this piece?"}
          confirmLabel={pending.decision === "approve" ? "Confirm approval" : "Confirm rejection"}
          confirmTone={pending.decision === "approve" ? "success" : "danger"}
          busy={busy}
          onConfirm={submit}
          onCancel={() => setPending(null)}
        >
          <p>
            <strong>{titleOf(pending.item)}</strong>
            <br />
            <span className="small mono">{pending.item.approval_id}</span>
          </p>
          <Notice tone="warn" icon="lock">
            Your decision is recorded with your name.
            {pending.decision === "approve"
              ? " Nothing is published by it."
              : " A rejected piece is closed; a new version gets its own request."}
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
