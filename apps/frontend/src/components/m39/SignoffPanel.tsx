"use client";

/**
 * Approval sign-offs (Mission 39 lane G, lane H routes): GET /approvals/{id}/signoffs and
 * POST /approvals/{id}/revision {asset_hash, expected_content_version, reason}.
 * Shows the policy (single / dual independent), the "N of M" progress of distinct human signers, whether a
 * financial_reviewer sign-off is required and collected, what is still missing, the publish authorization as the
 * sole gate would see it, and every sign-off record — the ones that no longer count (content revised, asset
 * changed, expired) are marked as invalidated. The backend decides all of it; this panel only shows it.
 */
import { useCallback, useId, useState } from "react";
import { ONBOARDING_ERROR_TEXT, policyLabel, signoffInvalidation, signoffProgress, signoffsApi, type SignoffView } from "../../lib/onboarding-client";
import { formatUtc, humanize, shortId } from "../../lib/format";
import { NOT_REPORTED, reported } from "../../lib/reported";
import { useSandbox } from "../../lib/use-sandbox";
import { Notice } from "../ui/primitives";
import { SectionState } from "../ui/resource";
import { ActionStatus, ReasonDialog, RoleNote, type Action } from "../m37/common";
import { roleBlock } from "../../lib/roles";
import { absentReason } from "../../lib/optional";

const REVISE = { anyOf: ["brand_editor", "publisher", "tenant_admin"], what: "Recording a content revision" };
const ASK = { anyOf: ["brand_editor", "publisher", "tenant_admin", "sandbox_approver", "financial_reviewer"], what: "Asking for the financial review" };
const SHA = /^[0-9a-f]{64}$/;

/** An older backend without the sign-off route answers a plain 404: shown as unavailable, not as an error. */
function optional<T>(p: Promise<T>): Promise<{ available: true; data: T } | { available: false; reason: string }> {
  return p.then(
    (data) => ({ available: true as const, data }),
    (e: unknown) => {
      const reason = absentReason(e, "approval sign-off");
      if (reason) return { available: false as const, reason };
      throw e;
    },
  );
}

/** `revision` is held by the parent: a revision changes the content version, which remounts this panel (Mission 42). */
export function SignoffPanel({ approvalId, roles, revision, onChanged }: { approvalId: string; roles: string[] | null; revision: Action; onChanged?: () => void }) {
  const load = useCallback(() => optional(signoffsApi.get(approvalId)), [approvalId]);
  const st = useSandbox("connected-sandbox", load);
  return (
    <section className="card card-pad stack" aria-labelledby={`so-${approvalId}`} data-testid="signoffs">
      <h3 id={`so-${approvalId}`}>Independent sign-offs</h3>
      <SectionState state={st.state} retry={st.retry} what="Sign-offs" contract="GET /sandbox/v1/approvals/{approval_id}/signoffs" testId="signoffs-state">
        {(v) => (
          <Body
            v={v}
            roles={roles}
            revision={revision}
            onRevised={() => {
              st.refresh();
              onChanged?.();
            }}
          />
        )}
      </SectionState>
    </section>
  );
}

function Body({ v, roles, revision, onRevised }: { v: SignoffView; roles: string[] | null; revision: Action; onRevised: () => void }) {
  const r = v.requirement ?? null;
  const prog = signoffProgress(r);
  const auth = v.publish_authorization;
  const history = v.history ?? [];
  const invalidated = history.filter((s) => signoffInvalidation(s, v));
  return (
    <div className="stack">
      <dl className="kv">
        <dt>Policy</dt>
        <dd data-testid="signoffs-policy">
          {policyLabel(r?.policy)}
          {r?.policy_source ? <span className="small muted"> · {r.policy_source === "default" ? "the usual rule" : `set on the ${r.policy_source}`}</span> : null}
        </dd>
        <dt>Progress</dt>
        <dd>
          <strong data-testid="signoffs-progress" data-satisfied={r?.satisfied === true ? "true" : r?.satisfied === false ? "false" : "unknown"}>
            {prog ? prog.text : NOT_REPORTED}
          </strong>{" "}
          independent approvers{r?.human_required ? " · humans only" : ""}{" "}
          {r?.satisfied === true ? <span className="badge badge-ok">complete</span> : r?.satisfied === false ? <span className="badge badge-warn">not complete yet</span> : null}
        </dd>
        <dt>Financial review</dt>
        <dd data-testid="signoffs-financial">
          {r?.financial_review_required === true
            ? r.financial_collected
              ? "required · a financial reviewer has signed"
              : "required · a financial reviewer still has to sign"
            : r?.financial_review_required === false
              ? r.publication_missing?.length
                ? "not needed for a rehearsal, needed for a publication · nobody has signed yet"
                : "not required"
              : NOT_REPORTED}{" "}
          {r?.regulated_content ? <span className="badge badge-regulated">regulated content</span> : null}
        </dd>
        <dt>Content version</dt>
        <dd data-testid="signoffs-version">
          v{reported(v.content_version)} · asset {v.asset_hash ? <code>{shortId(v.asset_hash, 16)}</code> : NOT_REPORTED}
        </dd>
        <dt>May it be planned?</dt>
        <dd data-testid="signoffs-auth" data-authorized={auth?.authorized === true ? "true" : auth?.authorized === false ? "false" : "unknown"}>
          {auth?.authorized === true ? <span className="badge badge-ok">{r?.publication_missing?.length ? "yes, but not released" : "yes"}</span> : auth?.authorized === false ? <><span className="badge badge-hold">no</span> <span className="small">{(auth.reason && ONBOARDING_ERROR_TEXT[auth.reason]) || (auth.reason ? humanize(auth.reason.toLowerCase()) : NOT_REPORTED)}</span></> : NOT_REPORTED}
        </dd>
      </dl>
      {r?.missing?.length ? (
        <p className="small" data-testid="signoffs-missing">
          Still needed: {r.missing.join("; ").replace("a financial_reviewer sign-off", "the signature of a financial reviewer")}.
        </p>
      ) : null}
      {r?.legacy_single_record ? <p className="small muted">This approval was decided before sign-off records existed: its recorded approver counts as one sign-off.</p> : null}
      {invalidated.length ? (
        <div role="note" data-testid="signoffs-invalidated-note">
          <Notice tone="warn">
            {invalidated.length} earlier sign-off(s) no longer count: the content was revised (or the asset changed, or the sign-off expired). The current version needs new
            independent sign-offs.
          </Notice>
        </div>
      ) : null}
      {history.length === 0 ? (
        <p className="small muted" data-testid="signoffs-empty">
          No sign-off recorded yet.
        </p>
      ) : (
        <div className="table-wrap">
          <table data-testid="signoffs-table">
            <thead>
              <tr>
                <th scope="col">Approver</th>
                <th scope="col">Capacity · decision</th>
                <th scope="col">Version</th>
                <th scope="col">Signed · expires</th>
                <th scope="col">Counts?</th>
              </tr>
            </thead>
            <tbody>
              {history.map((s) => {
                const why = signoffInvalidation(s, v);
                return (
                  <tr key={s.signoff_id} data-testid="signoff-row" data-valid={why ? "false" : "true"}>
                    <td>
                      <code>{reported(s.approver_id)}</code>
                      <div className="cell-sub">{s.human === true ? "human" : s.human === false ? "non-human identity" : NOT_REPORTED}</div>
                    </td>
                    <td>
                      {humanize(s.capacity ?? "")} · {reported(s.decision)}
                    </td>
                    <td>v{reported(s.content_version)}</td>
                    <td className="small">
                      {s.signed_at ? formatUtc(s.signed_at) : NOT_REPORTED} · {s.expires_at ? formatUtc(s.expires_at) : NOT_REPORTED}
                    </td>
                    <td data-testid="signoff-validity">{why ? <span className="badge badge-bad">invalidated: {why}</span> : s.decision === "reject" ? <span className="badge badge-bad">rejection (final)</span> : <span className="badge badge-ok">yes</span>}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {r?.publication_missing?.length && v.decision === "PENDING" && !r.financial_review_required ? (
        <p className="small" data-testid="signoffs-publication">For a publication this also needs {r.publication_missing.join("; ")}.</p>
      ) : null}
      {r?.publication_missing?.length && v.decision === "GO" ? <MissingReview v={v} needs={r.publication_missing} roles={roles} act={revision} onAsked={onRevised} /> : null}
      <Revision v={v} roles={roles} act={revision} onRevised={onRevised} />
    </div>
  );
}

/** The server says it in the middle of a sentence. */
const sentence = (s?: string | null): string | null => (s ? `${s[0].toUpperCase()}${s.slice(1)}.` : null);

/** Regulated content that was approved without its financial review: it can never be released like this (Mission 45). */
function MissingReview({ v, needs, roles, act, onAsked }: { v: SignoffView; needs: string[]; roles: string[] | null; act: Action; onAsked: () => void }) {
  const [open, setOpen] = useState(false);
  const block = roleBlock(roles, ASK) ?? sentence(v.not_yours);
  return (
    <div className="stack" style={{ gap: "0.5rem" }} data-testid="missing-review">
      <Notice tone="warn">This is regulated content. It cannot be released without {needs.join("; ")}. You can ask for it without making the piece again.</Notice>
      <div className="row">
        <button type="button" className="btn btn-sm" data-testid="missing-review-open" disabled={!!block || act.busy || typeof v.content_version !== "number"} onClick={() => setOpen(true)}>
          Ask for the financial review
        </button>
      </div>
      <RoleNote reason={block} testId="missing-review-role-note" />
      {open ? (
        <ReasonDialog
          title="Ask for the financial review?"
          confirmLabel="Ask for the review"
          busy={act.busy}
          minLength={5}
          testId="missing-review-dialog"
          onCancel={() => setOpen(false)}
          onConfirm={(reason) =>
            void act
              .run(async () => {
                const x = await signoffsApi.askFinancial(v.approval_id, { expected_content_version: v.content_version as number, reason });
                return x.signatures_kept
                  ? "The approval is open again and waits for a financial reviewer. Signatures already given count while they last."
                  : "The approval is open again. It was a rehearsal, so everybody signs again, a financial reviewer too.";
              })
              .then(() => {
                setOpen(false);
                onAsked();
              })
          }
        >
          <p>The piece stays exactly as it is. Until the financial reviewer has signed, it is not approved.</p>
        </ReasonDialog>
      ) : null}
    </div>
  );
}

function Revision({ v, roles, act, onRevised }: { v: SignoffView; roles: string[] | null; act: Action; onRevised: () => void }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [hash, setHash] = useState("");
  const block = roleBlock(roles, REVISE) ?? sentence(v.not_yours);
  const final = v.decision === "REJECTED" || v.decision === "REVOKED";
  const ok = SHA.test(hash.trim()) && hash.trim() !== v.asset_hash && typeof v.content_version === "number";
  return (
    <div className="stack" style={{ gap: "0.5rem" }}>
      <div className="row" style={{ gap: "0.5rem", flexWrap: "wrap", alignItems: "end" }}>
        <div className="field" style={{ flex: "1 1 320px" }}>
          <label htmlFor={`${id}-h`}>Checksum of the changed content</label>
          <input id={`${id}-h`} className="input mono" data-testid="revision-hash" value={hash} maxLength={64} disabled={!!block || final} onChange={(e) => (setHash(e.target.value.toLowerCase()), act.done && act.reset())} />
        </div>
        <button type="button" className="btn btn-sm" data-testid="revision-open" disabled={!!block || final || !ok || act.busy} onClick={() => setOpen(true)}>
          Record content revision
        </button>
      </div>
      <p className="small muted">A revision sets content version v{typeof v.content_version === "number" ? v.content_version + 1 : "?"}, returns the approval to pending and invalidates every earlier sign-off.</p>
      <RoleNote reason={block} testId="revision-role-note" />
      <ActionStatus a={act} testId="revision" />
      {open ? (
        <ReasonDialog
          title="Record a content revision?"
          confirmLabel="Record revision"
          busy={act.busy}
          testId="revision-dialog"
          onCancel={() => setOpen(false)}
          onConfirm={(reason) =>
            void act
              .run(async () => {
                await signoffsApi.revise(v.approval_id, { asset_hash: hash.trim(), expected_content_version: v.content_version as number, reason });
                setHash("");
                return "Revision recorded: the content version changed and earlier sign-offs no longer count.";
              })
              .then(() => {
                setOpen(false);
                onRevised();
              })
          }
        >
          <p>Earlier sign-offs were bound to the old content and stop counting. Expected current version: v{reported(v.content_version)} (VERSION_CONFLICT if it changed).</p>
        </ReasonDialog>
      ) : null}
    </div>
  );
}
