"use client";

/**
 * Workspace → Publishing history (Mission 39 lane G; sandbox, pre-T00). Universal publishing engine jobs:
 * GET /publishing/jobs?brand_id&account_id&state · GET /publishing/jobs/{id} · GET …/history ·
 * POST …/execute (one attempt; the sole gateway decides; sandbox mock delivery only) · POST …/reconcile ·
 * POST …/resolve {published, platform_ref?, reason} (human publisher, RECONCILE_REQUIRED only) · POST …/cancel {reason}.
 * POST …/hold {reason} (human publisher, DELIVERING only: its result counts as unknown).
 * An ambiguous outcome (RECONCILE_REQUIRED) is shown as "outcome unknown", never as published or failed; the
 * human "resolve" action is offered only where the backend allows it. Every receipt in this build is synthetic.
 */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import { ERROR_TEXT } from "../../lib/multiclient-client";
import { isChannelPlatform, postText } from "../../lib/channels-client";
import { ChannelPackage } from "../channels/ChannelPackage";
import { MadePublic } from "./MadePublic";
import { ManualRelease } from "./ManualRelease";
import { WhatsAppPackage } from "./WhatsAppPackage";
import { WhatsAppReceipt } from "./WhatsAppReceipt";
import { YouTubePackage } from "./YouTubePackage";
import { ProgressBadge } from "../m44/ProgressBadge";
import { HandOvers } from "../m47/HandOvers";
import { AfterRestore } from "../m45/AfterRestore";
import { PUBLICATION_STATES, PUBLISH_ROLES, STATE_TEXT, jobActions, publishingApi, type PublicationJobView } from "../../lib/publishing-client";
import { formatUtc, humanize, shortId } from "../../lib/format";
import { NOT_REPORTED, reported } from "../../lib/reported";
import { roleBlock } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { EmptyState, Notice } from "../ui/primitives";
import { SectionState } from "../ui/resource";
import { ActionStatus, ReasonDialog, RoleNote, useAction, type WorkspaceScope } from "../m37/common";

function avail<T>(p: Promise<T>) {
  return p.then((data) => ({ available: true as const, data }));
}

const ROLE = {
  execute: { anyOf: PUBLISH_ROLES.execute, what: "Running a publication attempt" },
  cancel: { anyOf: PUBLISH_ROLES.cancel, what: "Cancelling a publication job" },
  resolve: { anyOf: PUBLISH_ROLES.resolve, what: "Resolving a reconciliation (a human publisher action)" },
};

/** What a code means; for a post on Telegram or Facebook in the words of a post. */
const codeText = (j: PublicationJobView): string | undefined => (j.last_code ? ((isChannelPlatform(j.platform) ? postText(j.last_code) : null) ?? ERROR_TEXT[j.last_code]) : undefined);

/** The technical state. A delivery to the stand-in is never called published. */
function stateText(j: PublicationJobView): string {
  if (j.state === "PUBLISHED" && j.synthetic) return "Delivered to the stand-in";
  return j.state === "RECONCILE_REQUIRED" ? "Outcome unknown · reconcile" : humanize(j.state);
}

function stateBadge(j: PublicationJobView) {
  const s = j.state;
  const cls =
    s === "PUBLISHED" ? (j.synthetic ? "badge-neutral" : "badge-ok") : s === "RECONCILE_REQUIRED" ? "badge-warn" : ["FAILED_TERMINAL", "DENIED"].includes(s) ? "badge-bad" : ["HELD", "FAILED_RETRYABLE", "DELIVERING"].includes(s) ? "badge-warn" : "badge-neutral";
  return (
    <span className={`badge ${cls}`} data-testid="pub-state" data-state={s}>
      {stateText(j)}
    </span>
  );
}

export function PublishingTab({ mode, scope, brandId }: { mode: ApiMode; scope: WorkspaceScope; brandId: string }) {
  const ids = { s: useId(), a: useId() };
  const [state, setState] = useState("");
  const [account, setAccount] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const load = useCallback(() => avail(publishingApi.jobs({ brand_id: brandId, state: state || null, account_id: account.trim() || null, limit: 100 })), [brandId, state, account]);
  const jobs = useSandbox(mode, load);
  if (scope.tenantParam)
    return (
      <div data-testid="pub-foreign-tenant">
        <Notice tone="warn" icon="lock">
          These are the publication orders of your own organization only. The orders of another client are not shown here.
        </Notice>
      </div>
    );
  return (
    <div className="stack" data-testid="ws-publishing">
      <AfterRestore mode={mode} part="posts" />
      {scope.roles?.some((r) => r.startsWith("client_")) ? null : <HandOvers mode={mode} brandId={brandId} roles={scope.roles} onDone={jobs.refresh} />}
      <section className="card" aria-labelledby="pub-h">
        <div className="card-head">
          <div>
            <h2 id="pub-h">Publishing history</h2>
            <p>Automatic publishing is switched off: a job goes to a stand-in and never counts as published. A real post is made by a person, after its release.</p>
          </div>
          <span className="badge badge-hold">Live publishing OFF</span>
        </div>
        <div className="card-body stack">
          <div className="toolbar" role="group" aria-label="Filter publication jobs">
            <div className="field">
              <label htmlFor={ids.s}>State</label>
              <select id={ids.s} className="select" data-testid="pub-filter-state" value={state} onChange={(e) => setState(e.target.value)}>
                <option value="">All states</option>
                {PUBLICATION_STATES.map((s) => (
                  <option key={s} value={s}>
                    {humanize(s)}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor={ids.a}>Account id</label>
              <input id={ids.a} className="input" data-testid="pub-filter-account" value={account} maxLength={64} placeholder="any account" onChange={(e) => setAccount(e.target.value)} />
            </div>
          </div>
          <SectionState state={jobs.state} retry={jobs.retry} what="Publication jobs" contract="GET /sandbox/v1/publishing/jobs" testId="pub-jobs-state">
            {(d) =>
              d.items.length === 0 ? (
                <EmptyState title="No publication jobs reported" testId="pub-empty">
                  Jobs appear here when an approved item is queued for an account.
                </EmptyState>
              ) : (
                <div className="table-wrap">
                  <table data-testid="pub-table">
                    <thead>
                      <tr>
                        <th scope="col">Job</th>
                        <th scope="col">Account · format</th>
                        <th scope="col">State</th>
                        <th scope="col">Attempts</th>
                        <th scope="col">Updated</th>
                        <th scope="col">
                          <span className="sr-only">Details</span>
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {d.items.map((j) => (
                        <tr key={j.job_id} data-testid="pub-row" data-job={j.job_id} data-state={j.state}>
                          <td>
                            <div className="cell-title mono">{shortId(j.job_id, 12)}</div>
                            <div className="cell-sub">
                              {humanize(j.platform)} · {j.automated ? "automated" : "manual"} · v{j.content_version}
                            </div>
                          </td>
                          <td className="small">
                            <code>{j.account_id}</code> · {j.format}
                          </td>
                          <td>
                            <ProgressBadge p={j.progress} />
                            <div className="cell-sub">
                              <span data-testid="pub-state">{stateText(j)}</span>
                              {j.last_code ? ` · ${j.last_code}` : ""}
                            </div>
                          </td>
                          <td className="num">
                            {j.attempts}/{j.max_attempts}
                          </td>
                          <td className="small">{formatUtc(j.updated_at)}</td>
                          <td>
                            <button type="button" className="btn btn-sm" data-testid="pub-open" aria-expanded={open === j.job_id} onClick={() => setOpen(open === j.job_id ? null : j.job_id)}>
                              {open === j.job_id ? "Close" : "Details"}
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )
            }
          </SectionState>
        </div>
      </section>
      {open ? <JobDetail key={open} mode={mode} scope={scope} jobId={open} onChanged={jobs.refresh} /> : null}
    </div>
  );
}

function JobDetail({ mode, scope, jobId, onChanged }: { mode: ApiMode; scope: WorkspaceScope; jobId: string; onChanged: () => void }) {
  const loadJob = useCallback(() => avail(publishingApi.job(jobId)), [jobId]);
  const job = useSandbox(mode, loadJob);
  const loadHist = useCallback(() => avail(publishingApi.history(jobId)), [jobId]);
  const hist = useSandbox(mode, loadHist);
  const act = useAction();
  const [dialog, setDialog] = useState<"cancel" | "resolve" | "unknown" | null>(null);
  const refresh = () => {
    job.refresh();
    hist.refresh();
    onChanged();
  };
  const run = (fn: () => Promise<PublicationJobView>, what: string) =>
    void act
      .run(async () => {
        const r = await fn();
        return `${what}: the job is now ${humanize(r.state)}${r.last_code ? ` (${r.last_code})` : ""}.`;
      })
      .then(refresh);
  return (
    <section className="card" aria-labelledby="pub-d-h" data-testid="pub-detail">
      <div className="card-head">
        <h2 id="pub-d-h">
          Job <code>{shortId(jobId, 16)}</code>
        </h2>
      </div>
      <div className="card-body stack">
        <SectionState state={job.state} retry={job.retry} what="Publication job" contract="GET /sandbox/v1/publishing/jobs/{job_id}" testId="pub-job-state">
          {(j) => {
            const a = jobActions(j);
            const bExec = roleBlock(scope.roles, ROLE.execute);
            const bCancel = roleBlock(scope.roles, ROLE.cancel);
            const bResolve = roleBlock(scope.roles, ROLE.resolve);
            const receipt = j.receipt as Record<string, unknown> | null;
            return (
              <>
                <div className="chip-row">
                  <ProgressBadge p={j.progress} />
                  {stateBadge(j)}
                  {j.synthetic ? <span className="badge badge-warn">test data</span> : null}
                  {["WILL_BE_SENT", "UPLOADED_BY_APP", "KEPT_PRIVATE", "PUBLISHED"].includes(j.progress?.key ?? "") ? null : <span className="badge badge-hold">live OFF</span>}
                </div>
                <p className="small" data-testid="pub-state-text">
                  {j.progress ? `${j.progress.text} ` : ""}
                  {STATE_TEXT[j.state] ?? j.state}
                  {j.content_id ? <> <Link href={`/content/${j.content_id}`} data-testid="pub-piece">Open the piece</Link></> : null}
                </p>
                {j.state === "RECONCILE_REQUIRED" ? (
                  <div role="note" data-testid="pub-ambiguous">
                    <Notice tone="warn">
                      The last attempt&apos;s outcome is unknown (AMBIGUOUS). It is never retried blindly: reconcile first. If the platform cannot confirm either way, a human publisher
                      checks the channel and resolves it.
                    </Notice>
                  </div>
                ) : null}
                <dl className="kv">
                  <dt>Account · platform</dt>
                  <dd>
                    <code>{j.account_id}</code> · {humanize(j.platform)}
                  </dd>
                  <dt>Asset</dt>
                  <dd className="mono">{shortId(j.asset_sha256, 24)}</dd>
                  <dt>Content version</dt>
                  <dd>v{j.content_version}</dd>
                  <dt>Approval</dt>
                  <dd>{j.approval_id ? <code>{j.approval_id}</code> : NOT_REPORTED}</dd>
                  <dt>Not before · next attempt</dt>
                  <dd>
                    {j.not_before ? formatUtc(j.not_before) : NOT_REPORTED} · {j.next_attempt_at ? formatUtc(j.next_attempt_at) : NOT_REPORTED}
                  </dd>
                  <dt>Platform reference</dt>
                  <dd data-testid="pub-platform-ref">{reported(j.platform_ref)}</dd>
                  <dt>Receipt</dt>
                  <dd data-testid="pub-receipt">
                    {receipt
                      ? `${receipt.synthetic === true ? "test data" : receipt.synthetic === false ? "not test data" : "not reported whether test data"}${typeof receipt.delivery_ref === "string" ? ` · ${receipt.delivery_ref}` : ""}${typeof receipt.resolved_by === "string" ? ` · resolved by ${receipt.resolved_by}` : ""}`
                      : NOT_REPORTED}
                  </dd>
                  <dt>Last code</dt>
                  <dd data-testid="pub-last-code" data-code={j.last_code ?? ""}>
                    {j.last_code ? (
                      <>
                        <code>{j.last_code}</code>
                        {codeText(j) ? ` — ${codeText(j)}` : ""}
                      </>
                    ) : (
                      NOT_REPORTED
                    )}
                  </dd>
                  <dt>Takeover fence</dt>
                  <dd>{j.takeover_fence}</dd>
                  <dt>Created</dt>
                  <dd>
                    {formatUtc(j.created_at)} by <code>{j.created_by}</code>
                  </dd>
                </dl>
                <div className="btn-row">
                  <button type="button" className="btn btn-sm btn-primary" data-testid="pub-execute" disabled={act.busy || !!a.execute || !!bExec} title={a.execute ?? undefined} onClick={() => run(() => publishingApi.execute(j.job_id), "Attempt finished")}>
                    Run one practice attempt
                  </button>
                  <button type="button" className="btn btn-sm" data-testid="pub-reconcile" disabled={act.busy || !!a.reconcile} title={a.reconcile ?? undefined} onClick={() => run(() => publishingApi.reconcile(j.job_id), "Reconciled")}>
                    Reconcile
                  </button>
                  {j.state === "DELIVERING" ? (
                    <button type="button" className="btn btn-sm" data-testid="pub-unknown" disabled={act.busy || !!a.unknown || !!bResolve} title={a.unknown ?? undefined} onClick={() => setDialog("unknown")}>
                      The send does not come back
                    </button>
                  ) : null}
                  <button type="button" className="btn btn-sm" data-testid="pub-resolve" disabled={act.busy || !!a.resolve || !!bResolve} title={a.resolve ?? undefined} onClick={() => setDialog("resolve")}>
                    Resolve (human)
                  </button>
                  <button type="button" className="btn btn-sm btn-danger" data-testid="pub-cancel" disabled={act.busy || !!a.cancel || !!bCancel} title={a.cancel ?? undefined} onClick={() => setDialog("cancel")}>
                    Cancel job
                  </button>
                </div>
                <RoleNote reason={bExec ?? bResolve} testId="pub-role-note" />
                <ActionStatus a={act} testId="pub-action" />
                {dialog === "cancel" ? (
                  <ReasonDialog
                    title="Cancel this publication job?"
                    confirmLabel="Cancel job"
                    tone="danger"
                    busy={act.busy}
                    testId="pub-cancel-dialog"
                    onCancel={() => setDialog(null)}
                    onConfirm={(reason) => {
                      setDialog(null);
                      run(() => publishingApi.cancel(j.job_id, reason), "Cancelled");
                    }}
                  >
                    <p>A cancelled job is closed; queue a new one to publish later.</p>
                  </ReasonDialog>
                ) : null}
                {j.platform === "whatsapp" && j.state !== "CANCELLED" ? (
                  <>
                    <WhatsAppPackage jobId={j.job_id} version={j.version} />
                    <ManualRelease platform="whatsapp" jobId={j.job_id} version={j.version} roles={scope.roles} onDone={refresh} />
                  </>
                ) : null}
                {j.platform === "youtube" && j.state !== "CANCELLED" && j.approval_id && j.content.media_sha256 ? (
                  <>
                    <YouTubePackage jobId={j.job_id} version={j.version} />
                    <ManualRelease platform="youtube" jobId={j.job_id} version={j.version} roles={scope.roles} onDone={refresh} />
                  </>
                ) : null}
                {isChannelPlatform(j.platform) && j.state !== "CANCELLED" && j.approval_id ? (
                  <>
                    <ChannelPackage platform={j.platform} jobId={j.job_id} version={j.version} />
                    <ManualRelease platform={j.platform} jobId={j.job_id} version={j.version} roles={scope.roles} onDone={refresh} />
                  </>
                ) : null}
                {j.progress && !isChannelPlatform(j.platform) && ["UPLOADED_PRIVATE", "UPLOADED_BY_APP", "KEPT_PRIVATE", "MADE_PUBLIC"].includes(j.progress.key) ? <MadePublic jobId={j.job_id} brandId={j.brand_id} roles={scope.roles} onDone={refresh} /> : null}
                {j.platform === "whatsapp" && j.synthetic && j.state === "RECONCILE_REQUIRED" ? (
                  <WhatsAppReceipt jobId={j.job_id} assetSha256={j.asset_sha256} roles={scope.roles} onDone={refresh} />
                ) : null}
                {dialog === "unknown" ? (
                  <ReasonDialog
                    title="Mark the result of this send as unknown?"
                    confirmLabel="Mark as unknown"
                    busy={act.busy}
                    testId="pub-unknown-dialog"
                    onCancel={() => setDialog(null)}
                    onConfirm={(reason) => {
                      setDialog(null);
                      run(() => publishingApi.markUnknown(j.job_id, reason), "Marked as unknown");
                    }}
                  >
                    <p>Nothing is sent again until the channel was checked. If nothing is there, another person than the one who started this send has to confirm it.</p>
                  </ReasonDialog>
                ) : null}
                {dialog === "resolve" ? (
                  <ResolveDialog
                    link={isChannelPlatform(j.platform)}
                    busy={act.busy}
                    onCancel={() => setDialog(null)}
                    onConfirm={(v) => {
                      setDialog(null);
                      run(() => publishingApi.resolve(j.job_id, v), "Resolved");
                    }}
                  />
                ) : null}
              </>
            );
          }}
        </SectionState>
        <h3>History</h3>
        <SectionState state={hist.state} retry={hist.retry} what="Job history" contract="GET /sandbox/v1/publishing/jobs/{job_id}/history" testId="pub-history-state">
          {(h) =>
            h.items.length === 0 ? (
              <p className="muted small" data-testid="pub-history-empty">
                No events reported.
              </p>
            ) : (
              <ol className="list" data-testid="pub-history">
                {h.items.map((e) => (
                  <li key={e.seq} className="list-row" data-testid="pub-event" data-event={e.event}>
                    <span>
                      <strong>{humanize(e.event)}</strong> → {e.state ? humanize(e.state) : NOT_REPORTED}
                      {e.code ? (
                        <>
                          {" "}
                          · <code>{e.code}</code>
                        </>
                      ) : null}
                    </span>
                    <span className="small muted">
                      {formatUtc(e.created_at)} · <code>{e.actor_id}</code>
                    </span>
                  </li>
                ))}
              </ol>
            )
          }
        </SectionState>
      </div>
    </section>
  );
}

function ResolveDialog({ link, busy, onCancel, onConfirm }: { link: boolean; busy: boolean; onCancel: () => void; onConfirm: (v: { published: boolean; platform_ref?: string | null; reason: string }) => void }) {
  const id = useId();
  const [published, setPublished] = useState<"" | "yes" | "no">("");
  const [ref, setRef] = useState("");
  const refOk = published !== "yes" || (link ? /^https:\/\/\S+$/ : /^[A-Za-z0-9_-]{6,64}$/).test(ref.trim());
  return (
    <ReasonDialog
      title="Resolve the reconciliation"
      confirmLabel={published === "yes" ? "Confirm published" : published === "no" ? "Confirm not published" : "Choose an outcome"}
      busy={busy}
      confirmDisabled={published === "" || !refOk}
      testId="pub-resolve-dialog"
      reasonLabel="What you checked on the channel (recorded in the audit trail)"
      onCancel={onCancel}
      onConfirm={(reason) => {
        if (published === "" || !refOk) return;
        onConfirm(published === "yes" ? { published: true, platform_ref: ref.trim(), reason } : { published: false, reason });
      }}
    >
      <p className="small">Check the channel yourself first. &quot;Published&quot; still needs the platform to confirm the reference; &quot;not published&quot; allows a new attempt.</p>
      <fieldset className="field" style={{ border: 0, padding: 0, margin: 0 }}>
        <legend className="field-label">Outcome on the platform</legend>
        <label className="check-row">
          <input type="radio" name={`${id}-o`} data-testid="pub-resolve-yes" checked={published === "yes"} onChange={() => setPublished("yes")} /> It is on the channel
        </label>
        <label className="check-row">
          <input type="radio" name={`${id}-o`} data-testid="pub-resolve-no" checked={published === "no"} onChange={() => setPublished("no")} /> It is not on the channel
        </label>
      </fieldset>
      {published === "yes" ? (
        <div className="field">
          <label htmlFor={`${id}-r`}>{link ? "Link of the post" : "Platform reference (video id)"}</label>
          <input id={`${id}-r`} className="input" data-testid="pub-resolve-ref" value={ref} maxLength={link ? 300 : 64} onChange={(e) => setRef(e.target.value)} />
          {!refOk ? <span className="field-hint">{link ? "Copy the link of the post from the platform." : "6–64 letters, digits, _ or -."}</span> : null}
        </div>
      ) : null}
    </ReasonDialog>
  );
}
