"use client";

/**
 * One Central Brain execution as the backend recorded it (GET /sandbox/v1/brain/executions/{id}): the plan with its steps by
 * their name, each step's result, the approval and why the run stands still. Read-only: decisions are made on their own page.
 * Amounts and raw step outputs are not shown; codes are in the details for support.
 */
import Link from "next/link";
import { useCallback } from "react";
import type { BrainExecutionOut } from "../../contracts/generated";
import { heldReasons, readActivity, readOutcomes, readPlan, runsApi, type AiActivity } from "../../lib/runs-client";
import { humanize } from "../../lib/format";
import { useClientAudience } from "../../lib/use-audience";
import { useSandbox } from "../../lib/use-sandbox";
import { decisionHref } from "../../lib/work-client";
import { ConnectionError } from "../ConnectionError";
import { SyntheticLabel } from "../SyntheticLabel";
import { LoadingState, StatusBadge } from "../ui/primitives";
import { ApprovalLink, ItemList } from "../ui/workflow";

type Named = (stepId: string) => string;

/** Final mission FM-6: plain-language "what the AI is doing" from the recorded execution (no raw outputs, no amounts). */
function AiActivityPanel({ a, status, named, approvalId, client }: { a: AiActivity; status: string; named: Named; approvalId: string | null; client: boolean }) {
  return (
    <section className="stack" data-testid="ai-activity" data-active={a.active ? a.active.step_id : "NONE"}>
      <h3 style={{ margin: 0 }}>What the AI is doing</h3>
      <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }}>
        <li data-testid="ai-activity-now">
          {a.active
            ? `Now: step ${a.active.index} of ${a.active.total}, ${named(a.active.step_id)} (${status === "RUNNING" ? "in progress" : "waits for its turn"}).`
            : `Not running: ${humanize(status).toLowerCase()}. ${a.steps.length} of ${a.total} planned steps have a result.`}
        </li>
        <li data-testid="ai-activity-output">
          Results so far: {a.steps.length === 0 ? "none yet" : [...new Set(a.steps.map((x) => `${named(x.step_id)}${x.confidence !== null ? ` (its own confidence: ${x.confidence})` : ""}`))].join("; ")}. Nothing of it is published by this run.
        </li>
        <li data-testid="ai-activity-approval">
          {approvalId ? (
            <>A second person decides about it, never this page. <Link href={decisionHref(approvalId, null)}>Open the decision</Link></>
          ) : (
            "No approval was asked for so far."
          )}
        </li>
        <li data-testid="ai-activity-held">Why it stands still: {a.held.length ? a.held.join("; ") : "nothing recorded."}</li>
        <li data-testid="ai-activity-budget">
          Money: {a.reservations.length ? `${a.reservations.length} amount(s) were set aside for it. ` : "nothing was set aside for these steps. "}
          {client ? null : <>The amounts are on <Link href="/spend">Spend &amp; Usage</Link>.</>}
        </li>
      </ul>
    </section>
  );
}

export function BrainExecutionBody({ e, approvalDecision }: { e: BrainExecutionOut; approvalDecision?: string | null }) {
  const client = useClientAudience();
  const plan = readPlan(e.plan);
  const outcomes = readOutcomes(e.steps);
  const held = heldReasons(e);
  const activity = readActivity(e);
  const steps = plan?.steps ?? [];
  const named: Named = (id) => steps.find((p) => p.step_id === id)?.action ?? "a step without a name";
  return (
    <div className="stack" data-testid="brain-execution" data-status={e.status} data-execution-id={e.execution_id}>
      <AiActivityPanel a={activity} status={e.status} named={named} approvalId={e.approval_id} client={client} />
      <dl className="kv">
        <dt>Status</dt>
        <dd>
          <StatusBadge value={e.status} label={humanize(e.status)} /> <SyntheticLabel />
        </dd>
        <dt>Kind of work</dt>
        <dd data-testid="brain-plan-workflow">{plan?.workflow_name ?? "Not planned"}</dd>
      </dl>
      <div>
        <h3>The plan</h3>
        {steps.length === 0 ? (
          <p className="muted" data-testid="brain-plan-empty">
            No plan was recorded: it stopped before planning, or it is a production with steps of its own.
          </p>
        ) : (
          <div className="table-wrap">
            <table className="data-table" data-testid="brain-plan">
              <caption className="sr-only">Planned steps and their results</caption>
              <thead>
                <tr>
                  <th scope="col">Step</th>
                  <th scope="col">In this run</th>
                  <th scope="col">Result</th>
                </tr>
              </thead>
              <tbody>
                {steps.map((p, n) => {
                  const o = outcomes.get(p.step_id);
                  return (
                    <tr key={p.step_id} data-testid="brain-plan-step" data-disposition={p.disposition ?? "UNKNOWN"} data-outcome={o?.status ?? "NOT_RUN"} title={client ? undefined : [p.role_id, p.capability_id].filter(Boolean).join(" / ")}>
                      <th scope="row">
                        {n + 1}. {p.action ?? "A step without a name"}
                      </th>
                      <td data-label="In this run">
                        <span>{p.disposition ? humanize(p.disposition) : "Not known"}{p.gate && p.gate !== "none" ? `, needs: ${humanize(p.gate).toLowerCase()}` : ""}</span>
                      </td>
                      <td data-label="Result">
                        {o ? (
                          <div>
                            <StatusBadge value={o.status} label={humanize(o.status)} />
                            {o.attempt && o.attempt > 1 ? <span className="cell-sub"> attempt {o.attempt}</span> : null}
                            {o.failure ? <div className="cell-sub">{o.failure}</div> : null}
                            {o.warnings.length ? <div className="cell-sub">{o.warnings.join("; ")}</div> : null}
                          </div>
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
          A person has to approve the result, never a program{plan.approval.reasons.length ? `: ${plan.approval.reasons.join("; ")}` : ""}.
        </p>
      )}
      <div>
        <h3>Why it stands still</h3>
        <ItemList items={held} none="No stop, open condition or failure was recorded." testId="brain-held-reasons" />
      </div>
      {e.sanitization_notes.length > 0 && (
        <div>
          <h3>What was taken out of the request</h3>
          <ItemList items={e.sanitization_notes} none="" />
        </div>
      )}
      {approvalDecision !== undefined ? (
        <ApprovalLink approvalId={e.approval_id} decision={approvalDecision} what="whether this output may proceed" />
      ) : (
        <p className="small" data-testid="brain-approval" data-state={e.approval_id ? "LINKED" : "NONE"}>
          {e.approval_id ? (
            <>
              The decision is made on <Link href={decisionHref(e.approval_id, null)}>its own page</Link>, by another person than the one who asked for it.
            </>
          ) : (
            "No approval was asked for in this run."
          )}
        </p>
      )}
      {client ? null : <details className="support small">
        <summary>Details for support</summary>
        <p>
          Run: <code>{e.execution_id}</code> · Queue: <code>{e.temporal_workflow_id}</code>
          {e.spec_workflow_id ? <> · Workflow: <code>{e.spec_workflow_id}</code></> : null}
        </p>
      </details>}
    </div>
  );
}

/** Loads one execution in Connected Sandbox Mode. */
export function BrainExecutionLoader({ executionId }: { executionId: string }) {
  const load = useCallback(() => runsApi.brainExecution(executionId), [executionId]);
  const ex = useSandbox<BrainExecutionOut>("connected-sandbox", load);
  if (ex.state.status === "error" && ex.state.error) return <ConnectionError error={ex.state.error} onRetry={ex.retry} />;
  if (!ex.state.data) return <LoadingState label="Loading the run…" rows={1} />;
  return <BrainExecutionBody e={ex.state.data} />;
}
