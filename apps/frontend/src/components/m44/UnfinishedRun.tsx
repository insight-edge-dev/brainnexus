"use client";

/** A Central Brain run that has not ended (Mission 44, D-19): why it stands still, and the two things a person can do. */
import { useState } from "react";
import type { ExecutionGraphOut } from "../../contracts/generated";
import { runDecision } from "../../lib/executions-client";
import { ActionStatus, ReasonDialog, useAction } from "../m37/common";
import { Notice } from "../ui/primitives";

export function UnfinishedRun({ g, tenant, onDone }: { g: ExecutionGraphOut; tenant: string | null; onDone: () => void }) {
  const a = useAction();
  const [asking, setAsking] = useState(false);
  const u = g.unfinished;
  if (!u) return null;
  const run = (what: () => Promise<{ status: string }>) =>
    void a.run(async () => {
      const r = await what();
      setAsking(false);
      onDone();
      return `The run is now: ${r.status.replaceAll("_", " ").toLowerCase()}.`;
    });
  return (
    <Notice tone={u.can_continue ? "warn" : "info"} icon="clock">
      <span data-testid="run-unfinished">{u.text}</span>{" "}
      <span className="row" style={{ display: "inline-flex", gap: 8, marginInlineStart: 8 }}>
        {u.can_continue ? (
          <button type="button" className="btn btn-sm btn-primary" disabled={a.busy} onClick={() => run(() => runDecision.go(tenant, g.id))} data-testid="run-continue">
            {a.busy ? "Working…" : "Continue the run"}
          </button>
        ) : null}
        <button type="button" className="btn btn-sm" disabled={a.busy} onClick={() => setAsking(true)} data-testid="run-end">
          End the run
        </button>
      </span>
      <ActionStatus a={a} testId="run-decision" />
      {asking ? (
        <ReasonDialog title="End this run" confirmLabel="End the run" tone="danger" busy={a.busy} onCancel={() => setAsking(false)} onConfirm={(reason: string) => run(() => runDecision.end(tenant, g.id, reason))} testId="run-end-dialog">
          <p>What was made so far stays readable. A planned item that this run was drafting goes back to “planned”.</p>
        </ReasonDialog>
      ) : null}
    </Notice>
  );
}
