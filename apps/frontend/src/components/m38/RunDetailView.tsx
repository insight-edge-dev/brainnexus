"use client";

/**
 * /automations/[id]/runs/[runId]: one automation run (Mission 38; PROPOSED beyond RC4; sandbox, pre-T00).
 * GET /automations/runs/{run_id} (RunDetailOut: run, status, stages[{stage, status, started_at, finished_at,
 * error_code, explanation}], progress.waiting_for, failure, fire, timing; flattened by runDetailFromWire), polled while
 * the run is still moving · POST /automations/runs/{run_id}/cancel {reason} · POST /automations/runs/{run_id}/retry.
 * Mission 40 PB: the approval it waits for (decided in Approvals), the scheduler fire (slot, attempts, queueing delay,
 * deferrals) and "started N min late". Runs are synthetic (mock providers); publication is always held.
 */
import Link from "next/link";
import { useCallback, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import {
  CANCELLABLE_RUN_STATUSES,
  ERROR_TEXT,
  RETRYABLE_RUN_STATUSES,
  automationHref,
  automationsApi,
  inWords,
  isRunMoving,
  microcredits,
  secondsText,
  startDelayText,
  type RunDetail,
  type RunStage,
} from "../../lib/multiclient-client";
import { executionHref } from "../../lib/executions-client";
import { decisionHref } from "../../lib/work-client";
import { contentHref } from "../../lib/content-client";
import { formatUtc, humanize, shortId } from "../../lib/format";
import { NOT_REPORTED, reported } from "../../lib/reported";
import { roleBlock, ROLE_REQUIREMENTS } from "../../lib/roles";
import { usePoll } from "../../lib/use-poll";
import { useClientAudience } from "../../lib/use-audience";
import { useSandbox } from "../../lib/use-sandbox";
import type { SpendingMissing } from "../../contracts/generated";
import { MissingList } from "../m45/parts";
import { EmptyState, PageHeader, StatusBadge } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { ActionStatus, ConnectedOnly, ReasonDialog, RoleNote, ScopeOnNotFound, useAction, useWorkspaceScope, type WorkspaceScope } from "../m37/common";

/** Poll interval while a run is moving (ms). Exported for the tests. */
export const RUN_POLL_MS = 1500;

function Header({ automationId, run, tenant = null }: { automationId: string; run?: RunDetail; tenant?: string | null }) {
  return (
    <PageHeader
      eyebrow="Automation Studio · Run"
      title={run ? `Run of ${run.created_at ? formatUtc(run.created_at) : "an unknown time"}` : "Run"}
      subtitle="The progress of one run, stage by stage. Its result waits for the approval of an independent person, and nothing is published."
      actions={
        <>
          {run ? (
            <Link href={executionHref("automation", run.run_id, tenant)} className="btn" data-testid="run-canvas">
              View as workflow
            </Link>
          ) : null}
          <Link href={automationHref(automationId, tenant, run?.brand_id)} className="btn" data-testid="run-back">
            Back to automation
          </Link>
        </>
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

const isMoving = isRunMoving;

function Connected({ mode, automationId, runId }: { mode: ApiMode; automationId: string; runId: string }) {
  const scope = useWorkspaceScope(mode);
  const tp = scope.tenantParam;
  const ready = scope.settled;
  const load = useCallback(() => automationsApi.run(tp, runId), [tp, runId]);
  const run = useSandbox<RunDetail>(ready ? mode : "offline-demo", load);
  const moving = isMoving(run.state.data);
  usePoll(run.poll, RUN_POLL_MS, moving);
  return (
    <ResourceGate
      resources={[scope.ctx, run]}
      header={
        <>
          <Header automationId={automationId} />
          <ScopeOnNotFound scope={scope} error={run.state.error} />
        </>
      }
      loadingLabel="Loading the run…"
      rows={2}
    >
      {() => <Body scope={scope} automationId={automationId} r={run.state.data as RunDetail} moving={moving} onChanged={run.refresh} />}
    </ResourceGate>
  );
}

function duration(a?: string | null, b?: string | null): string | null {
  if (!a || !b) return null;
  const ms = new Date(b).getTime() - new Date(a).getTime();
  if (!Number.isFinite(ms) || ms < 0) return null;
  return ms < 1000 ? `${ms} ms` : ms < 60_000 ? `${(ms / 1000).toFixed(1)} s` : `${Math.round(ms / 60_000)} min`;
}

const DONE = new Set(["succeeded", "completed"]);
const WAITING = new Set(["awaiting_approval", "held"]);

/** Mission 40 PB: the scheduler fire behind a scheduled run: slot, attempts, queueing delay and earlier attempts. */
function FireCard({ fire }: { fire: NonNullable<RunDetail["fire"]> }) {
  const t = fire.timing ?? null;
  const history = Array.isArray(fire.history) ? fire.history : [];
  return (
    <section className="card mt-2" aria-labelledby="fire-h" data-testid="run-fire" data-outcome={fire.outcome ?? ""}>
      <div className="card-head">
        <h2 id="fire-h">Started by the schedule</h2>
        <StatusBadge value={fire.outcome ?? "not_reported"} label={humanize(fire.outcome ?? "not_reported")} />
      </div>
      <div className="card-body stack">
        <dl className="kv">
          <dt>Planned for</dt>
          <dd>
            {fire.slot ? formatUtc(fire.slot) : NOT_REPORTED} · {reported(fire.source)}
          </dd>
          <dt>Attempts</dt>
          <dd data-testid="run-fire-attempts">{reported(fire.attempts)}</dd>
          <dt>Waited</dt>
          <dd data-testid="run-fire-delay">{t ? `${secondsText(t.queue_delay_s)} after the planned time (attempt ${reported(t.attempt)})` : NOT_REPORTED}</dd>
          <dt>Reason</dt>
          <dd>
            {fire.reason ? (
              <>
                {fire.explanation ?? inWords(fire.reason)}
              </>
            ) : (
              "none"
            )}
          </dd>
        </dl>
        {history.length ? (
          <ol className="small" data-testid="run-fire-history" style={{ margin: 0, paddingLeft: "1.1rem" }}>
            {history.map((h, i) => (
              <li key={`${h.at ?? i}-${i}`} data-testid="run-fire-history-row" data-reason={h.reason ?? ""}>
                {h.at ? formatUtc(h.at) : NOT_REPORTED}: {humanize(h.outcome ?? "not_reported")}
                {h.reason ? (
                  <>
                    {" "}
                    ({h.explanation ?? inWords(h.reason)})
                  </>
                ) : null}
              </li>
            ))}
          </ol>
        ) : null}
        <p className="small muted">One scheduled start of a client works at a time; the next one waits its turn. If it cannot start in time, that is recorded here.</p>
      </div>
    </section>
  );
}

function Body({ scope, automationId, r, moving, onChanged }: { scope: WorkspaceScope; automationId: string; r: RunDetail; moving: boolean; onChanged: () => void }) {
  const client = useClientAudience();
  const tp = scope.tenantParam;
  const act = useAction();
  const [cancelling, setCancelling] = useState(false);
  const [taking, setTaking] = useState(false);
  const own = (r.detail as { own_hands?: { by?: string; reason?: string; at?: string } } | null | undefined)?.own_hands ?? null; // Mission 45: a person carries it on
  const block = roleBlock(scope.roles, ROLE_REQUIREMENTS.automationAuthor) ?? r.not_yours ?? null;
  const stages: RunStage[] | null = Array.isArray(r.stages) ? r.stages : null;
  const count = (f: (s: RunStage) => boolean) => (stages ?? []).filter(f).length;
  const done = count((s) => DONE.has(s.status)), waits = count((s) => WAITING.has(s.status)), left = count((s) => s.status === "skipped");
  const failedStage = stages?.find((s) => s.status === "failed") ?? null;
  const detailErr = r.failure?.message ?? (typeof r.detail?.error === "string" ? (r.detail.error as string) : null);
  const passed = ((r.detail?.plan as { topics_passed_over?: { topic: string; planned: string }[] } | undefined) ?? {}).topics_passed_over ?? [];
  const failCode = r.failure?.error_code ?? r.error_code ?? null;
  const approvalId = typeof r.waiting_for?.approval_id === "string" ? r.waiting_for.approval_id : null;
  const fire = r.fire ?? null;
  const lateness = r.trigger === "schedule" ? startDelayText(r.timing?.start_delay_s) : null;
  const cancellable = (CANCELLABLE_RUN_STATUSES as readonly string[]).includes(r.status);
  // Mission 45: why a run of this automation was not made for real
  const why = ((r.detail as { result?: { simulated_because?: SpendingMissing[] } } | null | undefined)?.result?.simulated_because ?? []).filter((x) => typeof x?.detail === "string");
  const retryable = (RETRYABLE_RUN_STATUSES as readonly string[]).includes(r.status);
  const wrongAutomation = r.automation_id !== automationId;
  return (
    <>
      <Header automationId={automationId} run={r} tenant={scope.tenantParam} />
      {wrongAutomation ? (
        <div className="notice warn" data-testid="run-other-automation">
          <div>
            This run belongs to another automation.{" "}
            <Link href={automationHref(r.automation_id, scope.tenantParam, r.brand_id, `/runs/${encodeURIComponent(r.run_id)}`)}>Open it there</Link>.
          </div>
        </div>
      ) : null}
      <section className={wrongAutomation ? "card mt-2" : "card"} aria-labelledby="run-h" data-testid="run-detail" data-status={r.status} data-polling={moving ? "true" : "false"}>
        <div className="card-head">
          <h2 id="run-h">
            <StatusBadge value={r.status} label={humanize(r.status)} /> <span className="small muted">{humanize(r.trigger)} · v{r.automation_version} · attempt {reported(r.attempt)}</span>
          </h2>
          <div className="btn-row" data-testid="run-recovery">
            {["queued", "running", "awaiting_approval"].includes(r.status) && !own ? (
              <button type="button" className="btn btn-sm" data-testid="run-take-over" disabled={!!block || act.busy} onClick={() => setTaking(true)}>
                Carry on by hand
              </button>
            ) : null}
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
            <dt>Piece</dt>
            <dd data-testid="run-piece">{r.production_run_id ? <Link href={contentHref(`pr-${r.production_run_id}`, tp)}>Open the piece</Link> : "None was made in this run so far."}</dd>
            {passed.length ? (
              <>
                <dt>Subject</dt>
                <dd data-testid="run-passed-over">
                  {passed.map((x) => (
                    <div key={x.topic}>
                      Passed over: “{x.topic}”, because “{x.planned}” is already planned on this channel.
                    </div>
                  ))}
                </dd>
              </>
            ) : null}
            <dt>Created · started · finished</dt>
            <dd>
              {r.created_at ? formatUtc(r.created_at) : NOT_REPORTED} · {r.started_at ? formatUtc(r.started_at) : NOT_REPORTED} · {r.finished_at ? formatUtc(r.finished_at) : NOT_REPORTED}
            </dd>
            <dt>Planned for</dt>
            <dd data-testid="run-slot">
              {r.scheduled_for ? formatUtc(r.scheduled_for) : r.trigger === "schedule" ? NOT_REPORTED : "not scheduled (manual or test run)"}
              {lateness ? (
                <span className="small muted" data-testid="run-late" data-delay={r.timing?.start_delay_s ?? ""}>
                  {" "}
                  · {lateness}
                </span>
              ) : null}
            </dd>
            <dt>Duration</dt>
            <dd data-testid="run-duration">{secondsText(r.timing?.duration_s)}</dd>
            <dt>Approval</dt>
            <dd data-testid="run-approval">
              {approvalId ? (
                <>
                  A second person decides about it, never this page.{" "}
                  <Link href={decisionHref(approvalId, tp)} data-testid="run-approval-link">
                    Open the decision
                  </Link>
                </>
              ) : r.status === "awaiting_approval" ? (
                "It waits for an approval; the request is not reported."
              ) : (
                "No approval was asked for in this run."
              )}
            </dd>
            <dt>Cost</dt>
            <dd data-testid="run-cost">
              at most {microcredits(r.estimated_cost_microcredits)}{client ? null : ` · used ${microcredits(r.actual_cost_microcredits)}`}
            </dd>
            <dt>Account</dt>
            <dd>{reported(r.account_id)}</dd>
            <dt>Simulated</dt>
            <dd data-testid="run-simulated">
              {r.synthetic === true ? "yes: no real provider was used" : r.synthetic === false ? "no: real AI providers make this piece, under the standing approval of a named person" : NOT_REPORTED}
              {why.length ? <MissingList items={why} testId="run-simulated-why" /> : null}
            </dd>
          </dl>
          <details className="support small">
            <summary>Details for support</summary>
            <p>
              Run: <code>{r.run_id}</code>
              {" · Piece: "}{r.production_run_id ? <code data-testid="run-production-id">{r.production_run_id}</code> : <span data-testid="run-production-id">not reported</span>}
            </p>
          </details>
          {own ? (
            <div className="notice" data-testid="run-own-hands">
              <div>
                <strong>{own.by ?? "A person"} carries this run on by hand</strong>
                {own.at ? ` since ${formatUtc(own.at)}` : ""}: {own.reason ?? "no reason reported"}. {r.status === "running" ? "The step under way ends first; nothing goes further after it." : "Nothing of it goes further by itself. To hand it back, retry the run."}{" "}
                {r.production_run_id ? <Link href={contentHref(`pr-${r.production_run_id}`, tp)} data-testid="run-own-piece">Open the piece</Link> : null}
              </div>
            </div>
          ) : null}
          {(failCode || r.status === "failed") && !(own && failCode === "TAKEOVER_FENCED") ? (
            <div className="notice bad" role="alert" data-testid="run-detail-failure" data-code={failCode ?? ""}>
              <div>
                <strong>
                  {failCode ? ERROR_TEXT[failCode] ?? r.failure?.explanation ?? inWords(failCode) : "The reason was not reported."}
                </strong>
                {r.failure?.explanation && ERROR_TEXT[failCode ?? ""] && r.failure.explanation !== ERROR_TEXT[failCode ?? ""] ? (
                  <div className="small" data-testid="run-failure-explanation">
                    {r.failure.explanation}
                  </div>
                ) : null}
                {failedStage ? <div>Failed at stage {humanize(failedStage.stage)}{failedStage.explanation ? `: ${failedStage.explanation}` : ""}</div> : null}
                {detailErr ? <div>{detailErr}</div> : null}
                {failCode === "NO_KNOWLEDGE_TOPIC" || failCode === "NO_APPROVED_FACTS" ? (
                  <div data-testid="run-no-subject">
                    <Link href="/intelligence/sources#ai-use-h">May AI read it?</Link> · <Link href="/intelligence/feed">Add notes</Link>
                  </div>
                ) : null}
                {retryable ? <div className="small">Retry records a new attempt (at most 3; after that a person decides).{r.synthetic === false ? " It can cost money again, inside the standing approval." : ""}</div> : null}
              </div>
            </div>
          ) : null}
          <RoleNote reason={block} testId="run-detail-role-note" />
          <ActionStatus a={act} testId="run-detail" />
        </div>
      </section>
      {fire ? <FireCard fire={fire} /> : null}
      <section className="card mt-2" aria-labelledby="stages-h" data-testid="run-stages">
        <div className="card-head">
          <h2 id="stages-h">Stages</h2>
          {stages && stages.length ? (
            <span className="small muted" data-testid="run-stage-progress-text">
              {`${done} of ${stages.length - left} done${waits ? ` · ${waits} waiting` : ""}${left ? ` · ${left} left out` : ""}`}
            </span>
          ) : null}
        </div>
        {stages === null ? (
          <p className="card-body muted" data-testid="run-stages-missing">
            Stage progress not reported by the system.
          </p>
        ) : stages.length === 0 ? (
          <EmptyState title="No stages yet" testId="run-stages-empty">
            The run has not started a stage.
          </EmptyState>
        ) : (
          <div className="card-body stack">
            <progress max={Math.max(1, stages.length - left)} value={done} aria-label="Stages done" data-testid="run-stage-progress" style={{ width: "100%" }} />
            <ol className="list" data-testid="run-stage-list">
              {stages.map((s, i) => (
                <li key={`${s.stage}-${i}`} className="list-row" data-testid="run-stage" data-stage={s.stage} data-status={s.status}>
                  <span className="small muted" aria-hidden="true" style={{ width: "1.5rem" }}>
                    {i + 1}
                  </span>
                  <div className="grow">
                    <div className="list-title">
                      {humanize(s.stage)} <StatusBadge value={s.status} label={humanize(s.status)} />
                    </div>
                    {s.status !== "skipped" && s.started_at ? (
                      <div className="list-sub">
                        started {formatUtc(s.started_at)}
                        {s.finished_at ? ` · finished ${formatUtc(s.finished_at)}` : DONE.has(s.status) ? ` · finished ${NOT_REPORTED}` : ""}
                        {duration(s.started_at, s.finished_at) ? ` · ${duration(s.started_at, s.finished_at)}` : ""}
                      </div>
                    ) : null}
                    {s.error_code ? (
                      <div className="small" data-testid="run-stage-error" data-code={s.error_code}>
                        {inWords(s.error_code)}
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
      {taking ? (
        <ReasonDialog
          title="Carry this run on by hand?"
          confirmLabel="Carry on by hand"
          busy={act.busy}
          testId="run-take-over-dialog"
          onCancel={() => setTaking(false)}
          onConfirm={(reason) =>
            void act.run(async () => (await automationsApi.takeRunOver(tp, r.run_id, reason)).message).then(() => {
              setTaking(false);
              onChanged();
            })
          }
        >
          <p>Only this run stops working by itself: its open request for approval is withdrawn and you work on the piece. The automation and its other runs go on. To hand it back, retry the run.</p>
        </ReasonDialog>
      ) : null}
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
