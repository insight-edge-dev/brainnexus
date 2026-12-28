"use client";

/**
 * Final mission FM-6 (second pass): what a production run's AI is doing (ProductionRunOut.activity, fm-3) and the W24
 * recovery request for a FAILED/HELD run (POST /sandbox/v1/production/runs/{id}/recovery, Idempotency-Key, requester
 * only). Display only: the model has no authority (approve/publish/spend/scope all false); nothing is resumed here.
 */
import Link from "next/link";
import { useId, useState } from "react";
import { usdText } from "../../lib/executions-client";
import type { ProductionRecoveryOut, ProductionRecoveryRequest, ProductionRunActivity, ProductionRunOut } from "../../lib/production-client";
import { RECOVERY_ACTIONS, RECOVERY_TRIGGERS, productionApi, recoveryBlock } from "../../lib/production-client";
import { humanize, shortId } from "../../lib/format";
import { countText } from "../../lib/reported";
import { Notice } from "../ui/primitives";
import { errText, newKey } from "../forms/shared";

const PHASE_TEXT: Record<ProductionRunActivity["phase"], string> = {
  running: "Running",
  waiting_for_human: "Waiting for a human",
  waiting_for_evidence: "Waiting for recorded evidence",
  finished: "Finished",
};

function strList(v: unknown): string[] {
  return Array.isArray(v) ? v.map((x) => String(x)) : [];
}

export function ProductionActivityPanel({ a }: { a: ProductionRunActivity }) {
  const b = a.budget;
  const auth = a.model_authority;
  const anyAuthority = auth.can_approve || auth.can_publish || auth.can_authorize_spend || auth.can_change_scope;
  const mode = a.ai_mode ?? {};
  const refusals = strList(mode.real_gate_refusals);
  return (
    <section className="stack" data-testid="production-activity" data-phase={a.phase}>
      <h3 style={{ margin: 0 }}>What the AI is doing</h3>
      <p className="small" style={{ margin: 0 }} data-testid="production-activity-headline">
        <strong>{PHASE_TEXT[a.phase] ?? humanize(a.phase)}</strong> · {a.headline}
      </p>
      <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }}>
        <li data-testid="production-activity-now">
          Stage: {a.current_stage ? `${a.current_stage.index} ${a.current_stage.name} (${humanize(a.current_stage.status)})` : "none active"} · component <code>{a.active_component}</code>
          {a.active_task_kind ? (
            <>
              {" "}
              · task <code>{a.active_task_kind}</code>
            </>
          ) : null}{" "}
          · workflow {a.workflow_id}
          {a.workflow_execution_id ? ` (execution ${shortId(a.workflow_execution_id)})` : ""}
        </li>
        <li data-testid="production-activity-roles">
          Agent roles:{" "}
          {a.active_roles.length
            ? a.active_roles.map((r) => `${r.role_id ?? "?"}${r.capability_id ? `/${r.capability_id}` : ""}${r.status ? ` ${humanize(r.status)}` : ""}`).join(" · ")
            : "none recorded"}
        </li>
        <li data-testid="production-activity-output">
          Latest output:{" "}
          {a.latest_output ? (
            <>
              stage {a.latest_output.stage_index} {humanize(a.latest_output.stage_key)} — {a.latest_output.summary} · origin <code>{a.latest_output.origin}</code> ·{" "}
              {a.latest_output.ai_generated ? <strong>AI-generated</strong> : "not AI-generated"}
            </>
          ) : (
            "none yet"
          )}{" "}
          · {a.ai_generated_stages} AI-generated stage(s); origins {a.origin_counts.map((o) => `${o.kind} ${o.count}`).join(", ") || "none"}
        </li>
        <li data-testid="production-activity-action">
          Required action:{" "}
          {a.required_action ? (
            <>
              {humanize(a.required_action.kind)} at {humanize(a.required_action.stage_key)} — {a.required_action.rule}.{" "}
              {a.required_action.kind === "independent_approval" ? <Link href="/approvals">Open Approvals</Link> : <Link href="/evidence">Record evidence</Link>}
              {a.required_action.approval_id ? ` (approval ${shortId(a.required_action.approval_id, 12)})` : ""}
            </>
          ) : (
            "none"
          )}
        </li>
        <li data-testid="production-activity-holds">
          Holds: {a.holds.length ? a.holds.map((h) => `${h.stage_index} ${humanize(h.stage_key)} ${h.status}: ${h.reason || "no reason recorded"}`).join(" · ") : "none"}
        </li>
        <li data-testid="production-activity-budget" data-real-authorized={String(b.real_spend_authorized)}>
          Budget: simulated {b.mock_requests} request(s), {b.mock_used_units}/{b.mock_reserved_units} units used/reserved · provider requests {b.provider_requests} · real requests {b.real_requests}{b.real_spent_microcredits == null ? "" : `, real spend ${usdText(b.real_spent_microcredits)}`} · limit of this run{" "}
          {b.run_ceiling_microcredits == null ? "not set" : usdText(b.run_ceiling_microcredits)} · real spend allowed for this run <strong>{b.real_spend_authorized ? "yes" : "no"}</strong> (see <Link href="/spending">Spending approvals</Link>)
        </li>
        <li data-testid="production-activity-authority" data-any={String(!!anyAuthority)}>
          Model authority: approve {String(!!auth.can_approve)}, publish {String(!!auth.can_publish)}, authorize spend {String(!!auth.can_authorize_spend)}, change scope {String(!!auth.can_change_scope)} · guard findings {countText(auth.guard_findings)}
        </li>
        <li data-testid="production-activity-mode">
          AI mode requested {String(mode.requested_mode ?? "not reported")}, effective {String(mode.effective_mode ?? "not reported")} · real-execution gate refusals: {refusals.length ? refusals.join(", ") : "none recorded"}
        </li>
      </ul>
    </section>
  );
}

export function ProductionRecovery({ run, actorId, offline }: { run: ProductionRunOut; actorId: string | null; offline: boolean }) {
  const id = useId();
  const [trigger, setTrigger] = useState<NonNullable<ProductionRecoveryRequest["trigger"]>>("worker_failure");
  const [action, setAction] = useState<NonNullable<ProductionRecoveryRequest["requested_action"]>>("assess");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [out, setOut] = useState<ProductionRecoveryOut | null>(null);
  const block = recoveryBlock(run, actorId, offline);
  if (run.status !== "FAILED" && run.status !== "HELD" && !run.activity?.recovery_endpoint) return null;
  async function submit() {
    setBusy(true);
    setError(null);
    setOut(null);
    try {
      setOut(await productionApi.recover(run.run_id, { trigger, requested_action: action, note: null }, newKey()));
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  const r = out?.recovery;
  return (
    <section className="stack" data-testid="production-recovery">
      <h3 style={{ margin: 0 }}>Recovery</h3>
      <p className="small muted" style={{ margin: 0 }}>
        Asks the failure-recovery workflow to assess this run. The result is a proposal for a named human; nothing is retried, resumed or published here.
      </p>
      <div className="row">
        <div className="field">
          <label htmlFor={`${id}-t`}>Trigger</label>
          <select id={`${id}-t`} className="select" value={trigger} onChange={(e) => setTrigger(e.target.value as typeof trigger)}>
            {RECOVERY_TRIGGERS.map((t) => (
              <option key={t} value={t}>
                {humanize(t)}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-a`}>Requested action</label>
          <select id={`${id}-a`} className="select" value={action} onChange={(e) => setAction(e.target.value as typeof action)}>
            {RECOVERY_ACTIONS.map((t) => (
              <option key={t} value={t}>
                {humanize(t)}
              </option>
            ))}
          </select>
        </div>
      </div>
      <div className="btn-row">
        <button type="button" className="btn" disabled={busy || block !== null} onClick={submit} data-testid="production-recovery-submit">
          {busy ? "Requesting…" : "Request recovery assessment"}
        </button>
      </div>
      {block && (
        <p className="small muted" data-testid="production-recovery-block">
          {block}.
        </p>
      )}
      {error && <Notice tone="bad">{error}</Notice>}
      {r && (
        <Notice tone="ok">
          <span role="status" data-testid="production-recovery-result">
            W24 {humanize(r.status)}
            {r.category ? ` · ${r.category}` : ""}
            {r.disposition ? ` · ${humanize(r.disposition)}` : ""}
            {r.resume_allowed === false ? " · resume not allowed" : ""}
            {r.refusals?.length ? ` · refusals: ${r.refusals.join(", ")}` : ""}
            {r.approval_id ? ` · waits for approval ${shortId(r.approval_id, 12)} in Approvals` : ""}. Applied: no.
          </span>
        </Notice>
      )}
    </section>
  );
}
