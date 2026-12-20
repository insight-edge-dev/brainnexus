"use client";

/**
 * One Central Brain execution as the backend recorded it (GET /sandbox/v1/brain/executions/{id}): the deterministic
 * plan (workflow, steps with role, capability, disposition and gate), each step's outcome, the approval requirement and
 * why the run is held. Read-only: decisions are made only in Approvals. Spend amounts and raw step outputs are not shown
 * (FM-6: the activity summary lists the active role/capability, output field names, tools, approval, holds and cost
 * reservation ids).
 */
import Link from "next/link";
import { useCallback } from "react";
import type { BrainExecutionOut } from "../../contracts/generated";
import { heldReasons, readActivity, readOutcomes, readPlan, runsApi, type AiActivity } from "../../lib/runs-client";
import { humanize, shortId } from "../../lib/format";
import { useSandbox } from "../../lib/use-sandbox";
import { ConnectionError } from "../ConnectionError";
import { SyntheticLabel } from "../SyntheticLabel";
import { LoadingState, StatusBadge } from "../ui/primitives";
import { ApprovalLink, ItemList } from "../ui/workflow";

/** Final mission FM-6: plain-language "what the AI is doing" from the recorded execution (no raw outputs, no amounts). */
export function AiActivityPanel({ a, status }: { a: AiActivity; status: string }) {
  return (
    <section className="stack" data-testid="ai-activity" data-active={a.active ? a.active.step_id : "NONE"}>
      <h3 style={{ margin: 0 }}>What the AI is doing</h3>
      <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }}>
        <li data-testid="ai-activity-now">
          {a.active ? (
            <>
              Now: step {a.active.index} of {a.active.total} — agent role <code>{a.active.role_id}</code>
              {a.active.capability_id ? (
                <>
                  {" "}running capability <code>{a.active.capability_id}</code>
                </>
              ) : null}{" "}
              ({status === "RUNNING" ? "in progress" : "queued"}).
            </>
          ) : (
            <>
              Not running: status {humanize(status)}; {a.steps.length} of {a.total} planned step(s) recorded an outcome.
            </>
          )}
        </li>
        <li data-testid="ai-activity-output">
          Output generated:{" "}
          {a.steps.length === 0
            ? "none yet."
            : a.steps
                .map((x) => `${x.role_id}${x.capability_id ? `/${x.capability_id}` : ""} → ${x.output_fields.length ? x.output_fields.join(", ") : "no output fields"}${x.tools_used.length ? ` (tools: ${x.tools_used.join(", ")})` : ""}${x.confidence !== null ? ` · confidence ${x.confidence}` : ""}`)
                .join(" · ")}
          . Synthetic sandbox output; never published.
        </li>
        <li data-testid="ai-activity-approval">Approval: {a.approval}</li>
        <li data-testid="ai-activity-held">Why held: {a.held.length ? a.held.join("; ") : "nothing recorded."}</li>
        <li data-testid="ai-activity-budget">
          Budget:{" "}
          {a.reservations.length
            ? `${a.reservations.length} cost reservation(s) recorded (${a.reservations.map((r) => r.slice(0, 10)).join(", ")}); amounts and the zero real-spend cap are on `
            : "no cost reservation recorded for these steps; amounts and the zero real-spend cap are on "}
          <Link href="/spend">Spend &amp; Usage</Link>.
        </li>
      </ul>
    </section>
  );
}

export function BrainExecutionBody({ e, approvalDecision }: { e: BrainExecutionOut; approvalDecision?: string | null }) {
  const plan = readPlan(e.plan);
  const outcomes = readOutcomes(e.steps);
  const held = heldReasons(e);
  const activity = readActivity(e);
  return (
    <div className="stack" data-testid="brain-execution" data-status={e.status} data-execution-id={e.execution_id}>
      <AiActivityPanel a={activity} status={e.status} />
      <dl className="kv">
        <dt>Status</dt>
        <dd>
          <StatusBadge value={e.status} /> <SyntheticLabel />
        </dd>
        <dt>Workflow</dt>
        <dd data-testid="brain-plan-workflow">
          {plan?.workflow_id ?? e.spec_workflow_id ?? "Not planned"}
          {plan?.workflow_name ? ` · ${plan.workflow_name}` : ""}
        </dd>
        <dt>Execution</dt>
        <dd>
          <code title={e.execution_id}>{shortId(e.execution_id, 12)}</code> · Temporal <code title={e.temporal_workflow_id}>{shortId(e.temporal_workflow_id, 18)}</code>
        </dd>
      </dl>
      <div>
        <h3>Central Brain plan</h3>
        {!plan || plan.steps.length === 0 ? (
          <p className="muted" data-testid="brain-plan-empty">
            No plan was recorded (the objective stopped before planning).
          </p>
        ) : (
          <div className="table-wrap">
            <table data-testid="brain-plan">
              <caption>Planned steps and their outcomes</caption>
              <thead>
                <tr>
                  <th scope="col">Step</th>
                  <th scope="col">Role / capability</th>
                  <th scope="col">Action</th>
                  <th scope="col">Disposition</th>
                  <th scope="col">Outcome</th>
                </tr>
              </thead>
              <tbody>
                {plan.steps.map((p) => {
                  const o = outcomes.get(p.step_id);
                  return (
                    <tr key={p.step_id} data-testid="brain-plan-step" data-disposition={p.disposition ?? "UNKNOWN"} data-outcome={o?.status ?? "NOT_RUN"}>
                      <th scope="row" className="mono">{p.step_id}</th>
                      <td>
                        <code>{p.role_id}</code> / {p.capability_id ? <code>{p.capability_id}</code> : "no capability"}
                      </td>
                      <td>
                        {p.action ?? "—"}
                        {p.gate ? <div className="cell-sub">gate: {p.gate}</div> : null}
                      </td>
                      <td>{p.disposition ? humanize(p.disposition) : "Unknown"}</td>
                      <td>
                        {o ? (
                          <>
                            <StatusBadge value={o.status} />
                            {o.attempt ? <span className="cell-sub"> attempt {o.attempt}</span> : null}
                            {o.failure ? <div className="cell-sub">{o.failure}</div> : null}
                            {o.warnings.length ? <div className="cell-sub">{o.warnings.join("; ")}</div> : null}
                          </>
                        ) : (
                          <span className="muted">Not reached</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
      {plan?.approval && (
        <p className="small" data-testid="brain-approval-requirement">
          Approval required: {plan.approval.level ? humanize(plan.approval.level) : "level not recorded"} by{" "}
          {plan.approval.approver_role ?? "an approver"} (never automatic)
          {plan.approval.reasons.length ? ` · ${plan.approval.reasons.join("; ")}` : ""}.
        </p>
      )}
      <div>
        <h3>Held reasons</h3>
        <ItemList items={held} none="No hold, pending gate or failure was recorded." testId="brain-held-reasons" />
      </div>
      {e.sanitization_notes.length > 0 && (
        <div>
          <h3>Input sanitization</h3>
          <ItemList items={e.sanitization_notes} none="" />
        </div>
      )}
      {approvalDecision !== undefined ? (
        <ApprovalLink approvalId={e.approval_id} decision={approvalDecision} what="whether this output may proceed" />
      ) : (
        <p className="small" data-testid="brain-approval" data-state={e.approval_id ? "LINKED" : "NONE"}>
          {e.approval_id ? (
            <>
              Approval <code title={e.approval_id}>{shortId(e.approval_id)}</code>: its decision is made and shown only in <Link href="/approvals">Approvals</Link> (a named human other than the requester).
            </>
          ) : (
            "No approval was requested for this execution."
          )}
        </p>
      )}
    </div>
  );
}

/** Loads one execution in Connected Sandbox Mode. */
export function BrainExecutionLoader({ executionId }: { executionId: string }) {
  const load = useCallback(() => runsApi.brainExecution(executionId), [executionId]);
  const ex = useSandbox<BrainExecutionOut>("connected-sandbox", load);
  if (ex.state.status === "error" && ex.state.error) return <ConnectionError error={ex.state.error} onRetry={ex.retry} />;
  if (!ex.state.data) return <LoadingState label="Loading the Central Brain execution…" rows={1} />;
  return <BrainExecutionBody e={ex.state.data} />;
}
