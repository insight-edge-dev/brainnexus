/**
 * Reusable pieces for the Central Brain workflow consoles (W07, W21, W22, W23; also for the Batch 2
 * workflows W01, W06, W11, W19, W24). They only render what the backend returned: no derived metrics,
 * no inferred approvals. Every label says what a thing IS: a proposal, a synthetic output, a pending
 * human approval, a hold, or an action this console can actually execute.
 */
import Link from "next/link";
import type { ReactNode } from "react";
import { humanize, shortId } from "../../lib/format";
import { Icon, type IconName } from "./Icon";

export type Kind = "PROPOSAL" | "SYNTHETIC" | "PENDING_APPROVAL" | "HELD" | "EXECUTABLE" | "NOT_ACTIVE";

const KIND: Record<Kind, { cls: string; label: string; title: string }> = {
  PROPOSAL: { cls: "badge-accent", label: "Proposal", title: "A recommendation for a named human. Nothing has been applied." },
  SYNTHETIC: { cls: "badge-info", label: "Synthetic output", title: "Sandbox output from fixtures or deterministic lenses. Never gate evidence." },
  PENDING_APPROVAL: { cls: "badge-warn", label: "Pending approval", title: "Waits for an independent human decision in Approvals." },
  HELD: { cls: "badge-hold", label: "Held", title: "Stopped by a deterministic gate. No approval was created." },
  EXECUTABLE: { cls: "badge-ok", label: "Executable action", title: "This console can perform this action through the sandbox backend." },
  NOT_ACTIVE: { cls: "badge-neutral", label: "Not active", title: "Registry and runtime are unchanged. Nothing was activated." },
};

/** One badge per kind; data-kind lets tests assert the distinction. */
export function KindBadge({ kind, label }: { kind: Kind; label?: string }) {
  const k = KIND[kind];
  return (
    <span className={`badge ${k.cls}`} data-testid="kind-badge" data-kind={kind} title={k.title}>
      {label ?? k.label}
    </span>
  );
}

/** Classifies a summary's lifecycle into the kind badges it deserves. */
export function runKinds(status: string, approvalId: string | null | undefined, decision: string | null | undefined): Kind[] {
  const kinds: Kind[] = ["SYNTHETIC"];
  if (status === "HELD" || status === "FAILED" || status === "DENIED") kinds.unshift("HELD");
  else if (approvalId && (!decision || decision === "PENDING")) kinds.unshift("PENDING_APPROVAL", "PROPOSAL");
  else if (approvalId) kinds.unshift("PROPOSAL");
  return kinds;
}

export interface StepRow {
  step_id: string;
  role_id: string;
  capability_id: string;
  status: string;
  attempt?: number | null;
}

function stepTone(status: string): { cls: string; icon: IconName } {
  const s = status.toUpperCase();
  if (s === "COMPLETED") return { cls: "ok", icon: "check" };
  if (s === "HELD" || s === "AWAITING_APPROVAL" || s === "RUNNING") return { cls: "wait", icon: "clock" };
  if (s === "FAILED" || s === "DENIED") return { cls: "bad", icon: "x" };
  return { cls: "", icon: "ban" };
}

/** Timeline of the planned steps with the registry role and capability each one ran under. */
export function ExecutionSteps({ steps, roleNames, testId = "execution-steps" }: { steps: StepRow[]; roleNames?: Record<string, string>; testId?: string }) {
  if (steps.length === 0) return <p className="muted">No step trace was recorded for this run.</p>;
  return (
    <ol className="steps" data-testid={testId}>
      {steps.map((s, i) => {
        const t = stepTone(s.status);
        return (
          <li key={s.step_id || i} className="step" data-testid="execution-step" data-status={s.status}>
            <span className={`step-icon ${t.cls}`}>
              <Icon name={t.icon} size={14} />
            </span>
            <div>
              <div className="step-name">
                {s.role_id}
                {roleNames?.[s.role_id] ? ` · ${roleNames[s.role_id]}` : ""} / {s.capability_id || "no capability"}
              </div>
              <div className="step-meta">
                Step {s.step_id || i + 1}
                {s.attempt ? ` · attempt ${s.attempt}` : ""}
              </div>
            </div>
            <span className="step-meta">{s.status === "NOT_RUN" ? "not reached" : humanize(s.status)}</span>
          </li>
        );
      })}
    </ol>
  );
}

/** The human decision this run waits on (or received). Decisions are made only on the Approvals page. */
export function ApprovalLink({ approvalId, decision, what }: { approvalId: string | null | undefined; decision: string | null | undefined; what: string }) {
  if (!approvalId) {
    return (
      <div className="notice warn" data-testid="approval-link" data-state="none">
        <Icon name="alert" size={16} />
        <div>No approval was created: the run stopped before a human decision was needed. Nothing was applied.</div>
      </div>
    );
  }
  const pending = !decision || decision === "PENDING";
  return (
    <div className={`notice ${pending ? "warn" : decision === "GO" ? "ok" : "bad"}`} data-testid="approval-link" data-state={pending ? "PENDING" : decision}>
      <Icon name="approvals" size={16} />
      <div>
        {pending ? (
          <>
            Approval <code title={approvalId}>{shortId(approvalId)}</code> is pending: a named human other than the requester decides {what}.{" "}
            <Link href="/approvals">Open Approvals</Link>. This page cannot approve.
          </>
        ) : (
          <>
            Approval <code title={approvalId}>{shortId(approvalId)}</code>: {humanize(decision)} by a human in Approvals. <Link href="/approvals">View in Approvals</Link>.
          </>
        )}
      </div>
    </div>
  );
}

/** Compact list of string items, or a muted "none" line. */
export function ItemList({ items, none, testId }: { items: ReactNode[]; none: string; testId?: string }) {
  if (items.length === 0) return <p className="muted" data-testid={testId}>{none}</p>;
  return (
    <ul className="stack" style={{ margin: 0, paddingLeft: "1.1rem" }} data-testid={testId}>
      {items.map((x, i) => (
        <li key={i}>{x}</li>
      ))}
    </ul>
  );
}

/** Offline Demo Mode notice shared by the workflow consoles. */
export function OfflineSampleNotice({ what }: { what: string }) {
  return (
    <div className="notice warn" data-testid="offline-sample-notice">
      <Icon name="info" size={16} />
      <div>
        Offline Demo Mode: the {what} below are synthetic sample records bundled with the console, validated against the wire contract. They are not stored anywhere and
        nothing can be submitted. Connect the sandbox backend to see real sandbox runs.
      </div>
    </div>
  );
}

export interface RunLike {
  execution_id: string;
  status: string;
  spec_workflow_id?: string | null;
  approval_id: string | null;
  approval_decision?: string | null;
  failure_code?: string | null;
  failure_message?: string | null;
  steps?: StepRow[];
  created_at?: string | null;
}

/** One workflow execution: lifecycle badges, the stop reason, the step trace and the linked approval. */
export function RunCard({
  run,
  title,
  extraKinds = [],
  approvalWhat,
  children,
  testId = "run-card",
  stepsFallback,
}: {
  run: RunLike;
  title: ReactNode;
  extraKinds?: Kind[];
  approvalWhat: string;
  children?: ReactNode;
  testId?: string;
  /** Shown instead of the step trace when the summary carries no `steps` (the backend omits them). */
  stepsFallback?: ReactNode;
}) {
  const kinds = [...runKinds(run.status, run.approval_id, run.approval_decision), ...extraKinds];
  return (
    <section className="card" data-testid={testId} data-status={run.status} data-execution-id={run.execution_id}>
      <div className="card-head">
        <div>
          <h2>{title}</h2>
          <p>
            {run.spec_workflow_id ?? "workflow"} run <code title={run.execution_id}>{shortId(run.execution_id)}</code> · status {humanize(run.status)}
            {run.created_at ? (
              <>
                {" "}· recorded <time dateTime={run.created_at}>{run.created_at.replace("T", " ").slice(0, 16)} UTC</time>
              </>
            ) : null}
          </p>
        </div>
        <div className="chip-row">
          {kinds.map((k) => (
            <KindBadge key={k} kind={k} />
          ))}
        </div>
      </div>
      <div className="card-body stack">
        {run.status === "HELD" || run.failure_code ? (
          <div className="notice warn" data-testid="run-stop-reason">
            <Icon name="alert" size={16} />
            <div>
              Stopped{run.failure_code ? ` (${humanize(run.failure_code)})` : ""}: {run.failure_message ?? "no reason recorded"}. Nothing after this point ran.
            </div>
          </div>
        ) : null}
        {children}
        <div className="stack">
          <h3>Workflow steps</h3>
          {run.steps === undefined && stepsFallback ? stepsFallback : <ExecutionSteps steps={run.steps ?? []} />}
        </div>
        <ApprovalLink approvalId={run.approval_id} decision={run.approval_decision} what={approvalWhat} />
      </div>
    </section>
  );
}
