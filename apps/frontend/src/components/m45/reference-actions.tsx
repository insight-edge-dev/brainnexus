"use client";

/** What a person does with a reference or a logo: approve, refuse, archive (Mission 45). */
import { useId, useState } from "react";
import { referencesApi, type ReferenceOut } from "../../lib/references-client";
import { errText, newKey } from "../forms/shared";
import { Notice } from "../ui/primitives";

export function useAction(changed: () => void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function run(what: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await what();
      changed();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, run };
}

export function Decide({ r, d, brand, changed }: { r: ReferenceOut; d: { may_add: boolean; may_decide: boolean }; brand: string; changed: () => void }) {
  const id = useId();
  const [reason, setReason] = useState("");
  const { busy, error, run } = useAction(changed);
  const ready = reason.trim().length >= 3 && !busy;
  const decide = (verdict: "approved" | "rejected") => run(() => referencesApi.decide(r.reference_id, { brand_id: brand, verdict, reason: reason.trim() }, newKey()));
  return (
    <div className="stack">
      {d.may_decide ? (
        <>
          <div className="field">
            <label htmlFor={`${id}-why`}>{r.verdict === "pending" ? "What is good or bad about it" : "Decide again, because"}</label>
            <input id={`${id}-why`} className="input" value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} />
          </div>
          <div className="row" style={{ flexWrap: "wrap" }}>
            <button type="button" className="btn btn-primary btn-sm" disabled={!ready || r.verdict === "approved"} onClick={() => decide("approved")}>
              Approve
            </button>
            <button type="button" className="btn btn-sm" disabled={!ready || r.verdict === "rejected"} onClick={() => decide("rejected")}>
              Refuse
            </button>
            {reason.trim().length < 3 ? <span className="small muted">Write the reason first.</span> : null}
          </div>
        </>
      ) : r.verdict === "pending" ? (
        <p className="small muted" style={{ margin: 0 }}>The decision needs the approver or administrator role.</p>
      ) : null}
      {d.may_add || d.may_decide ? (
        <button type="button" className="btn btn-sm" style={{ justifySelf: "start" }} disabled={busy} onClick={() => run(() => referencesApi.archive(r.reference_id, brand, newKey()))}>
          Archive
        </button>
      ) : null}
      {error ? <Notice tone="bad">Not done: {error}</Notice> : null}
    </div>
  );
}
