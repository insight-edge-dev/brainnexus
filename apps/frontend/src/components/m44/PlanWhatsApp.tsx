"use client";

/**
 * Turns a piece that a person approved for publication into a WhatsApp job with exactly those words and files: one picture or
 * video, a carousel in its order, or text only (Mission 44, 45).
 * Nothing is typed here and nothing is posted: the job waits until a manual release is open. The backend checks everything.
 */
import Link from "next/link";
import { useCallback, useState } from "react";
import type { ContentItemDetail } from "../../contracts/generated";
import { useSandbox } from "../../lib/use-sandbox";
import { accountsApi, intentKey } from "../../lib/multiclient-client";
import { whatsappApi } from "../../lib/whatsapp-client";
import { SandboxApiError } from "../../lib/sandbox-client";
import { ActionError, ActionStatus, useAction } from "../m37/common";

export function PlanWhatsApp({ d, onDone }: { d: ContentItemDetail; onDone: () => void }) {
  const a = d.approval;
  if (!a || a.decision !== "GO") return null;
  if (a.approver_kind !== "HUMAN_PUBLICATION")
    return (
      <p className="small muted" style={{ margin: 0 }} data-testid="content-wa-rehearsal">
        This piece was approved for the rehearsal only. A real WhatsApp post needs an approval for publication.
      </p>
    );
  if (!d.brand_id) return null;
  return <WhatsAppPlan key={a.approval_id} approvalId={a.approval_id} brandId={d.brand_id} onDone={onDone} />;
}

/** The same for any approval, for example the one of a platform version. */
export function WhatsAppPlan({ approvalId, brandId, onDone }: { approvalId: string; brandId: string; onDone: () => void }) {
  const load = useCallback(() => accountsApi.list(null, { brand_id: brandId, platform: "whatsapp" }), [brandId]);
  const { state } = useSandbox<Awaited<ReturnType<typeof accountsApi.list>>>("connected-sandbox", load);
  const [account, setAccount] = useState("");
  const [key, setKey] = useState(() => intentKey("wa-from-approval"));
  const act = useAction();
  const items = state.data?.items ?? [];
  const chosen = account || (items.length === 1 ? items[0].account_id : "");
  const plan = () =>
    act.run(async () => {
      await whatsappApi.fromApproval({ approval_id: approvalId, account_id: chosen }, key);
      setKey(intentKey("wa-from-approval"));
      onDone();
      return "Planned with exactly the approved words and files. Nothing was posted.";
    });
  return (
    <div className="stack" data-testid="content-wa-plan" style={{ gap: "0.4rem" }}>
      <strong className="small">Plan for WhatsApp</strong>
      {state.error ? <ActionError error={state.error} testId="content-wa-channels-error" /> : null}
      {state.data && !items.length ? <p className="small muted">This brand has no WhatsApp channel yet.</p> : null}
      {items.length ? (
        <>
          <label className="small">
            Channel{" "}
            <select className="input" value={chosen} onChange={(e) => setAccount(e.target.value)} data-testid="content-wa-channel">
              <option value="">Choose a channel</option>
              {items.map((i) => (
                <option key={i.account_id} value={i.account_id}>
                  {i.display_name || i.handle || i.account_id}
                </option>
              ))}
            </select>
          </label>
          <div className="btn-row">
            <button type="button" className="btn btn-sm" disabled={!chosen || act.busy} onClick={() => void plan()} data-testid="content-wa-plan-go">
              Plan exactly this piece
            </button>
            <Link className="btn btn-sm" href="/workspace?tab=publishing">
              Publishing history
            </Link>
          </div>
          <span className="small muted">The job waits. A person can post it only after a release, and that is closed by default.</span>
        </>
      ) : null}
      <ActionStatus a={act} testId="content-wa-plan" />
      {act.error instanceof SandboxApiError && act.error.errorCode === "PROPERTY_NOT_CHOSEN" ? (
        <Link className="btn btn-sm" href={`/workspace?tab=accounts&brand=${encodeURIComponent(brandId)}`} data-testid="content-wa-assign">
          Choose the property of the channel
        </Link>
      ) : null}
    </div>
  );
}
