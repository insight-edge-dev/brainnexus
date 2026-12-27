"use client";

/** A price, a rate or a shared cost counts only after another named administrator approved it (Mission 45, T32, T37). */
import { useState } from "react";
import type { Second } from "../../../contracts/generated";
import { commercialApi } from "../../../lib/commercial-client";
import { formatUtc } from "../../../lib/format";
import { AskDialog, PERSON, REASON } from "./kit";

export function SecondPerson({ s, what, onDone }: { s: Second; what: string; onDone: () => Promise<void> }) {
  const [asking, setAsking] = useState<"APPROVED" | "REFUSED" | null>(null);
  if (s.state === "not_needed") return null;
  if (s.state !== "waiting")
    return (
      <div className="cell-sub" data-testid="second-done">
        {s.state === "refused" ? <span className="badge badge-bad">Refused, does not count</span> : "Approved"} by {s.person_name}
        {s.decided_at ? `, ${formatUtc(s.decided_at)}` : ""}
        {s.state === "refused" ? `: ${s.reason}` : ""}
      </div>
    );
  return (
    <div data-testid="second-waiting">
      <span className="badge badge-warn">Does not count yet</span>
      {s.own ? (
        <div className="cell-sub">You entered it. Another administrator has to approve it.</div>
      ) : (
        <div className="btn-row">
          <button type="button" className="btn btn-sm btn-primary" data-testid="second-approve" onClick={() => setAsking("APPROVED")}>
            Approve
          </button>
          <button type="button" className="btn btn-sm" data-testid="second-refuse" onClick={() => setAsking("REFUSED")}>
            Refuse
          </button>
        </div>
      )}
      {asking ? (
        <AskDialog
          title={asking === "APPROVED" ? `Approve ${what}?` : `Refuse ${what}?`}
          confirmLabel={asking === "APPROVED" ? "Approve" : "Refuse"}
          tone={asking === "APPROVED" ? "primary" : "danger"}
          testId="second-dialog"
          onClose={() => setAsking(null)}
          asks={[PERSON, REASON]}
          onSubmit={async (v) => {
            await commercialApi.second({ kind: s.kind, ref: s.ref, outcome: asking, person_name: v.person_name.trim(), reason: v.reason.trim() });
            await onDone();
          }}
        >
          <p>{asking === "APPROVED" ? "From then on it counts. What was counted before stays as it is." : "It stays in the list and never counts."} The decision cannot be taken back.</p>
        </AskDialog>
      ) : null}
    </div>
  );
}
