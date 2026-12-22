"use client";

/**
 * /automations/[id]/runs/[runId]: one automation run (Mission 38; PROPOSED beyond RC4; sandbox, pre-T00).
 * GET /automations/runs/{run_id} (run + stages[{stage, status, started_at, finished_at, error_code, explanation}] +
 * production_run_id), polled while the run is still moving · POST /automations/runs/{run_id}/cancel {reason} ·
 * POST /automations/runs/{run_id}/retry. Runs are synthetic (mock providers); publication is always held.
 */
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import {
  ACTIVE_RUN_STATUSES,
  CANCELLABLE_RUN_STATUSES,
  ERROR_TEXT,
  RETRYABLE_RUN_STATUSES,
  automationsApi,
  microcredits,
  type RunDetail,
  type RunStage,
} from "../../lib/multiclient-client";
import { formatUtc, humanize, shortId } from "../../lib/format";
import { NOT_REPORTED, reported } from "../../lib/reported";
import { roleBlock, ROLE_REQUIREMENTS } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { EmptyState, PageHeader, StatusBadge } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { ActionStatus, ConnectedOnly, ReasonDialog, RoleNote, useAction, useWorkspaceScope, type WorkspaceScope } from "../m37/common";

/** Poll interval while a run is moving (ms). Exported for the tests. */
export const RUN_POLL_MS = 1500;

function Header({ automationId, run }: { automationId: string; run?: RunDetail }) {
  return (
    <PageHeader
      eyebrow="Automation Studio · Run"
      title={run ? `Run ${shortId(run.run_id)}` : "Run"}
      subtitle="Stage-by-stage progress of one synthetic run. The backend executes it through the production pipeline in mock mode; every output waits for an independent human approval and publication is held."
      actions={
        <Link href={`/automations/${encodeURIComponent(automationId)}`} className="btn" data-testid="run-back">
          Back to automation
        </Link>
      }
    />
  );
}

export function RunDetailView({ mode, automationId, runId }: { mode: ApiMode; automationId: string; runId: string }) {
  if (mode === "offline-demo")
    return (
      <>
        <Header automationId={automationId} />
        <ConnectedOnly what="Run details" />
      </>
    );
  return <Connected mode={mode} automationId={automationId} runId={runId} />;
}

export function isMoving(r: RunDetail | null | undefined): boolean {
  if (!r) return false;
  if ((ACTIVE_RUN_STATUSES as readonly string[]).includes(r.status)) return true;
  return (r.stages ?? []).some((s) => s.status === "running");
}

function Connected({ mode, automationId, runId }: { mode: ApiMode; automationId: string; runId: string }) {
  const scope = useWorkspaceScope(mode);
  const tp = scope.tenantParam;
  const ready = scope.ctx.state.status === "ok";
  const load = useCallback(() => automationsApi.run(tp, runId), [tp, runId]);
  const run = useSandbox<RunDetail>(ready ? mode : "offline-demo", load);
  const moving = isMoving(run.state.data);
  const { refresh } = run;
  useEffect(() => {
    if (!moving) return;
    const t = window.setInterval(refresh, RUN_POLL_MS);
    return () => window.clearInterval(t);
  }, [moving, refresh]);
  return (
    <ResourceGate resources={[scope.ctx, run]} header={<Header automationId={automationId} />} loadingLabel="Loading the run…" rows={2}>
      {() => <Body scope={scope} automationId={automationId} r={run.state.data as RunDetail} moving={moving} onChanged={refresh} />}
    </ResourceGate>
  );
}

function duration(a?: string | null, b?: string | null): string | null {
  if (!a || !b) return null;
  const ms = new Date(b).getTime() - new Date(a).getTime();
  if (!Number.isFinite(ms) || ms < 0) return null;
  return ms < 1000 ? `${ms} ms` : ms < 60_000 ? `${(ms / 1000).toFixed(1)} s` : `${Math.round(ms / 60_000)} min`;
}

const DONE = new Set(["succeeded", "completed", "skipped", "awaiting_approval", "held"]);

function Body({ scope, automationId, r, moving, onChanged }: { scope: WorkspaceScope; automationId: string; r: RunDetail; moving: boolean; onChanged: () => void }) {
  const tp = scope.tenantParam;
  const act = useAction();
  const [cancelling, setCancelling] = useState(false);
  const block = roleBlock(scope.roles, ROLE_REQUIREMENTS.automationAuthor);
  const stages: RunStage[] | null = Array.isArray(r.stages) ? r.stages : null;
  const done = stages ? stages.filter((s) => DONE.has(s.status)).length : 0;
  const failedStage = stages?.find((s) => s.status === "failed") ?? null;
  const detailErr = typeof r.detail?.error === "string" ? (r.detail.error as string) : null;
  const cancellable = (CANCELLABLE_RUN_STATUSES as readonly string[]).includes(r.status);
  const retryable = (RETRYABLE_RUN_STATUSES as readonly string[]).includes(r.status);
  const wrongAutomation = r.automation_id !== automationId;
  return (
    <>
      <Header automationId={automationId} run={r} />
      {wrongAutomation ? (
        <div className="notice warn" data-testid="run-other-automation">
          <div>
            This run belongs to automation <code>{r.automation_id}</code>.{" "}
            <Link href={`/automations/${encodeURIComponent(r.automation_id)}/runs/${encodeURIComponent(r.run_id)}`}>Open it there</Link>.
          </div>
        </div>
      ) : null}
      <section className="card" aria-labelledby="run-h" data-testid="run-detail" data-status={r.status} data-polling={moving ? "true" : "false"}>
        <div className="card-head">
          <h2 id="run-h">
            <StatusBadge value={r.status} /> <span className="small muted">{humanize(r.trigger)} · v{r.automation_version} · attempt {reported(r.attempt)}</span>
          </h2>
          <div className="btn-row" data-testid="run-recovery">
            {cancellable ? (
              <button type="button" className="btn btn-sm btn-danger" data-testid="run-detail-cancel" disabled={!!block || act.busy} onClick={() => setCancelling(true)}>
                Cancel run
              </button>
            ) : null}
            {retryable ? (
              <button
                type="button"
                className="btn btn-sm"
                data-testid="run-detail-retry"
                disabled={!!block || act.busy}
                onClick={() =>
                  void act.run(async () => {
                    const x = await automationsApi.retryRun(tp, r.run_id);
                    onChanged();
                    return `Retry recorded: ${humanize(x.status)} (attempt ${reported(x.attempt)}).`;
                  })
                }
              >
                Retry run
              </button>
            ) : null}
          </div>
        </div>
        <div className="card-body stack">
          {moving ? (
            <p className="small muted" role="status" data-testid="run-polling">
              <span className="spinner" aria-hidden="true" /> In progress: refreshing every {RUN_POLL_MS / 1000} s.
            </p>
          ) : null}
          <dl className="kv">
            <dt>Run</dt>
            <dd>
              <code>{r.run_id}</code>
            </dd>
            <dt>Production run</dt>
            <dd data-testid="run-production-id">{r.production_run_id ? <code>{r.production_run_id}</code> : NOT_REPORTED}</dd>
            <dt>Created · started · finished</dt>
            <dd>
              {r.created_at ? formatUtc(r.created_at) : NOT_REPORTED} · {r.started_at ? formatUtc(r.started_at) : NOT_REPORTED} · {r.finished_at ? formatUtc(r.finished_at) : NOT_REPORTED}
            </dd>
            <dt>Scheduled slot</dt>
            <dd>{r.scheduled_for ? formatUtc(r.scheduled_for) : r.trigger === "schedule" ? NOT_REPORTED : "not scheduled (manual or test run)"}</dd>
            <dt>Cost (synthetic)</dt>
            <dd data-testid="run-cost">
              estimated {microcredits(r.estimated_cost_microcredits)} · actual {microcredits(r.actual_cost_microcredits)}
            </dd>
            <dt>Account</dt>
            <dd>{reported(r.account_id)}</dd>
            <dt>Synthetic</dt>
            <dd>{r.synthetic === true ? "yes (mock providers; not evidence)" : NOT_REPORTED}</dd>
          </dl>
          {r.error_code || r.status === "failed" ? (
            <div className="notice bad" role="alert" data-testid="run-detail-failure" data-code={r.error_code ?? ""}>
              <div>
                <strong>
                  <code>{r.error_code ?? "error not reported"}</code>
                </strong>
                {r.error_code && ERROR_TEXT[r.error_code] ? ` — ${ERROR_TEXT[r.error_code]}` : ""}
                {failedStage ? <div>Failed at stage {humanize(failedStage.stage)}{failedStage.explanation ? `: ${failedStage.explanation}` : ""}</div> : null}
                {detailErr ? <div>{detailErr}</div> : null}
                {retryable ? <div className="small">Retry records a new attempt (at most 3; after that the backend refuses with RETRY_EXHAUSTED and a human decides).</div> : null}
              </div>
            </div>
          ) : null}
          <RoleNote reason={block} testId="run-detail-role-note" />
          <ActionStatus a={act} testId="run-detail" />
        </div>
      </section>
      <section className="card mt-2" aria-labelledby="stages-h" data-testid="run-stages">
        <div className="card-head">
          <h2 id="stages-h">Stages</h2>
          {stages && stages.length ? (
            <span className="small muted" data-testid="run-stage-progress-text">
              {done} of {stages.length} done
            </span>
          ) : null}
        </div>
        {stages === null ? (
          <p className="card-body muted" data-testid="run-stages-missing">
            Stage progress not reported by the backend.
          </p>
        ) : stages.length === 0 ? (
          <EmptyState title="No stages yet" testId="run-stages-empty">
            The run has not started a stage.
          </EmptyState>
        ) : (
          <div className="card-body stack">
            <progress max={stages.length} value={done} aria-label="Stages done" data-testid="run-stage-progress" style={{ width: "100%" }} />
            <ol className="list" data-testid="run-stage-list">
              {stages.map((s, i) => (
                <li key={`${s.stage}-${i}`} className="list-row" data-testid="run-stage" data-stage={s.stage} data-status={s.status}>
                  <span className="small muted" aria-hidden="true" style={{ width: "1.5rem" }}>
                    {i + 1}
                  </span>
                  <div className="grow">
                    <div className="list-title">
                      {humanize(s.stage)} <StatusBadge value={s.status} />
                    </div>
                    <div className="list-sub">
                      started {s.started_at ? formatUtc(s.started_at) : NOT_REPORTED} · finished {s.finished_at ? formatUtc(s.finished_at) : NOT_REPORTED}
                      {duration(s.started_at, s.finished_at) ? ` · ${duration(s.started_at, s.finished_at)}` : ""}
                    </div>
                    {s.error_code ? (
                      <div className="small" data-testid="run-stage-error" data-code={s.error_code}>
                        <code>{s.error_code}</code>
                        {ERROR_TEXT[s.error_code] ? ` — ${ERROR_TEXT[s.error_code]}` : ""}
                      </div>
                    ) : null}
                    {s.explanation ? (
                      <div className="small muted" data-testid="run-stage-explanation">
                        {s.explanation}
                      </div>
                    ) : null}
                  </div>
                </li>
              ))}
            </ol>
          </div>
        )}
      </section>
      {cancelling ? (
        <ReasonDialog
          title={`Cancel run ${shortId(r.run_id)}?`}
          confirmLabel="Cancel run"
          tone="danger"
          busy={act.busy}
          testId="run-detail-cancel-dialog"
          onCancel={() => setCancelling(false)}
          onConfirm={(reason) =>
            void act
              .run(async () => {
                const x = await automationsApi.cancelRun(tp, r.run_id, reason);
                return `Run ${shortId(x.run_id)} ${humanize(x.status)}.`;
              })
              .then(() => {
                setCancelling(false);
                onChanged();
              })
          }
        >
          <p>Cancelling stops the run before its next stage. Content already produced stays in the approval queue history; nothing is published.</p>
        </ReasonDialog>
      ) : null}
    </>
  );
}
