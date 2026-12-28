"use client";

/**
 * Mission 45: the repair of a failed or stopped run, on the page of that run, for the people who work for the client. An
 * editor has the run checked, another person decides about the plan in Approvals, the editor continues it, and the page
 * leads to the run it goes on as. Every step shown is the stored one (GET /recovery/events of this run); who may do what
 * is decided by the server. A piece is not continued: the page leads to the run of its text and to a new version.
 */
import Link from "next/link";
import { useCallback, useId, useState, type ReactNode } from "react";
import type { ExecutionGraphOut, ProductionRunOut, RecoveryEventCreate, RecoveryEventList, RecoveryEventResult } from "../../contracts/generated";
import { withClient, type ClientRead } from "../../lib/client-read";
import { executionHref, executionsApi } from "../../lib/executions-client";
import type { ApiMode } from "../../lib/mode";
import { sandboxApi, SandboxApiError, sandboxGet } from "../../lib/sandbox-client";
import { usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { decisionHref } from "../../lib/work-client";
import type { Desk } from "../avatar-studio/parts";
import { newKey } from "../forms/shared";
import { ActionStatus, useAction } from "../m37/common";
import { Notice } from "../ui/primitives";

type Props = { mode: ApiMode; g: ExecutionGraphOut; tenant: string | null; desk: Desk };
type Trigger = RecoveryEventCreate["trigger"];

const HAPPENED: Record<Trigger, string> = {
  worker_failure: "The program that worked on it stopped",
  lost_heartbeat: "It gave no sign of life any more",
  timeout: "It took too long",
  connector_error: "A connected service did not answer",
  service_restart: "The platform was started again in the meantime",
  corrupted_job: "What it made is damaged",
  storage_failure: "Its result could not be stored",
};
const CAUSE: Record<string, string> = {
  transient: "a disturbance that can pass",
  permanent: "something that would happen again in the same way",
  unauthorized: "something this run is not allowed to do",
  ambiguous_side_effect: "not certain, because something may have left the platform",
  corrupted: "damaged work, which a person has to look at",
  storage: "a disturbance of the storage",
  systemic: "an incident that concerns the whole platform",
  unknown: "not known; a person has to look at it",
};
const LEFT: Record<string, string> = {
  NO_SIDE_EFFECT: "nothing",
  RECONCILED_NOT_PUBLISHED: "nothing was published",
  RECONCILED_PUBLISHED: "it was published already and is never published twice",
  RECONCILED_PREPARED_ONLY: "a publication was prepared and never sent",
  UNKNOWN_SIDE_EFFECT_HOLD: "not known; a person has to find out first",
};
const WATCH = "Nothing can continue at the moment: the independent watch over the platform is not running or has stopped the work because of an incident. The platform team takes care of it.";
const WORKING = ["RECEIVED", "PLANNED", "RUNNING"];
const ENDED_WITHOUT = ["FAILED", "CANCELLED", "DENIED"]; // the server allows a new check after these

/** Why the plan does not let the run continue, in words. */
export function whyNot(r: Pick<RecoveryEventResult, "category" | "disposition" | "reconcile_state" | "refusals">): string[] {
  const out: string[] = [];
  if (r.disposition === "DEAD_LETTER") out.push("It was tried again several times already.");
  else if (r.disposition !== "RETRY_PROPOSED") out.push(r.category && r.category !== "transient" && CAUSE[r.category] ? `The cause is ${CAUSE[r.category]}.` : "A run of this kind is not simply repeated; a person has to look at it.");
  if (r.reconcile_state && r.reconcile_state !== "NO_SIDE_EFFECT") out.push(`What left the platform: ${LEFT[r.reconcile_state] ?? "not known"}.`);
  if (r.refusals?.some((x) => x.startsWith("watchdog"))) out.push("When it was checked, the independent watch over the platform was not running or had stopped the work.");
  if (r.refusals?.some((x) => x.startsWith("subject approval"))) out.push("The result of this run was not approved.");
  return out.length ? out : ["The plan names no way to continue."];
}

export function RepairRun(p: Props) {
  const { g } = p;
  if ((g.state !== "failed" && g.state !== "held") || g.client_view || g.unfinished || g.provider_hold) return null;
  const piece = g.kind === "production" ? g.id : (g.production_run_id ?? null);
  if (piece) return <StoppedPiece {...p} piece={piece} />;
  return g.kind === "workflow" && g.workflow !== "W24" ? <Repair {...p} /> : null; // a check is not checked itself
}

const reading = (g: ExecutionGraphOut, tenant: string | null): ClientRead | null => (tenant ? { tenant_id: tenant, brand_id: g.brand_id } : null);

/** A piece is made again as a new version; what can be continued is the run that wrote its text, if that one stopped. */
function StoppedPiece({ mode, g, tenant, piece }: Props & { piece: string }) {
  const load = useCallback(async () => {
    const run = await sandboxGet<ProductionRunOut>(withClient(`production/runs/${encodeURIComponent(piece)}`, reading(g, tenant)));
    const text = run.activity?.workflow_execution_id;
    return text ? { text, state: (await executionsApi.graph(tenant, "workflow", text, "workflow")).state } : null;
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the page reads the run again and again; this answer stays the same
  }, [piece, tenant, g.brand_id]);
  const { state } = useSandbox(mode, load);
  const text = state.data && (state.data.state === "failed" || state.data.state === "held") ? state.data.text : null;
  return (
    <Notice tone="warn">
      <span data-testid="repair-piece">
        This piece stopped before it was finished.{" "}
        {g.test_run ? "It was a test: change the draft and test it again." : g.content_id ? "Open the content above and ask for a new version there." : "Start it again where it was started."}
      </span>
      {text ? (
        <>
          {" "}
          The run that wrote its text stopped too. <Link href={executionHref("workflow", text, tenant)} data-testid="repair-text-run">Look at that run and repair it</Link>
        </>
      ) : null}
      {state.status === "error" ? <span data-testid="repair-piece-unknown"> Whether the text itself was finished could not be read now.</span> : null}
    </Notice>
  );
}

function Repair({ mode, g, tenant, desk }: Props) {
  const a = useAction();
  const load = useCallback(
    () => sandboxGet<RecoveryEventList>(withClient(`recovery/events?${new URLSearchParams({ brand_id: g.brand_id, subject_execution_id: g.id })}`, reading(g, tenant))),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only which run it is counts, not each new answer about it
    [g.id, g.brand_id, tenant],
  );
  const res = useSandbox<RecoveryEventList>(mode, load);
  const d = res.state.data;
  const r = d?.items[0] ?? null;
  const open = !r || ENDED_WITHOUT.includes(r.status);
  const working = !!r && WORKING.includes(r.status);
  const waits = r?.status === "AWAITING_APPROVAL" && (!r.approval_decision || r.approval_decision === "PENDING");
  usePoll(res.poll, working ? 3_000 : 15_000, working || waits);
  const now = d?.may_continue_now === true;

  /** The server says no because of a condition: it is named, and the page shows what is stored by now. */
  const ask = (what: () => Promise<string>) =>
    void a.run(async () => {
      try {
        return await what();
      } catch (e) {
        const code = e instanceof SandboxApiError ? e.errorCode : "";
        if (code === "RECOVERY_ALREADY_CLAIMED") return "Somebody has had this run checked already.";
        throw e instanceof SandboxApiError && code.startsWith("WATCHDOG_") ? new SandboxApiError(WATCH, e.status, code, e.correlationId, true) : e;
      } finally {
        res.refresh();
      }
    });
  const check = (body: Pick<RecoveryEventCreate, "trigger" | "suspected_side_effect" | "note">) =>
    ask(async () => {
      await sandboxApi.createRecoveryEvent({ brand_id: g.brand_id, subject_execution_id: g.id, requested_action: "resume", event_ref: null, ...body }, newKey());
      return "The run was checked.";
    });
  const go = (id: string) =>
    ask(async () => {
      await sandboxApi.resumeRecovery(g.brand_id, id, newKey());
      return "The run goes on as a new run. Nothing was published.";
    });

  let step: string, body: ReactNode;
  if (!d) {
    step = res.state.status === "error" ? "unknown" : "loading";
    body = step === "unknown" ? <p className="muted">Whether this run was checked already could not be read. <button type="button" className="btn btn-sm" onClick={res.retry}>Try again</button></p> : <p className="muted">Reading what is known about it…</p>;
  } else if (open) {
    step = "open";
    body = (
      <>
        {r ? <p>The last check did not finish. The run can be checked again.</p> : null}
        {!desk.author ? <Who tenant={tenant} /> : now ? <CheckForm busy={a.busy} onCheck={check} /> : <p data-testid="repair-condition">{WATCH} A run is checked only once, so check it when this is solved.</p>}
      </>
    );
  } else if (working) {
    step = "working";
    body = <p>The run is being checked.</p>;
  } else if (r.resumed_execution_id) {
    step = "continued";
    body = (
      <>
        <p>This run was continued as a new run. It passes every check again and ends where a person decides about its result.</p>
        <p className="btn-row"><Link className="btn btn-primary" href={executionHref("workflow", r.resumed_execution_id, tenant)} data-testid="repair-new-run">Open the new run</Link></p>
      </>
    );
  } else if (waits) {
    step = "waits";
    body = (
      <>
        <Found r={r} g={g} />
        {r.resume_allowed ? <p>The run can continue when this plan is approved.</p> : <WhyNot r={r} />}
        <p>Another person than the one who had it checked decides about the plan.</p>
        <Decision r={r} tenant={tenant} />
      </>
    );
  } else if (r.status !== "AWAITING_APPROVAL") {
    step = "stopped";
    body = <p>The check stopped and made no plan. This run stays as it is; start the work again as a new run.</p>;
  } else if (r.approval_decision !== "GO") {
    step = "refused";
    body = (
      <>
        <p>The plan was not approved. This run stays as it is; start the work again as a new run.</p>
        <Decision r={r} tenant={tenant} />
      </>
    );
  } else if (!r.resume_allowed) {
    step = "no-way";
    body = <><WhyNot r={r} /><p>Start the work again as a new run.</p></>;
  } else {
    step = "approved";
    body = (
      <>
        <Found r={r} g={g} />
        <p>The plan was approved.</p>
        {!desk.author ? <Who tenant={tenant} /> : now ? (
          <p className="btn-row"><button type="button" className="btn btn-primary" disabled={a.busy} onClick={() => go(r.execution_id)} data-testid="repair-continue">{a.busy ? "Continuing… this can take some minutes" : "Continue the run"}</button></p>
        ) : <p data-testid="repair-condition">{WATCH} Then the run can be continued here.</p>}
      </>
    );
  }
  return (
    <section className="card" aria-label="Repair this run" data-testid="repair" data-step={step}>
      <div className="card-head">
        <div>
          <h2>Repair this run</h2>
          <p>First it is checked: what went wrong and whether anything left the platform. Then a second person decides, and only then does it continue. Nothing is published by it.</p>
        </div>
      </div>
      <div className="card-body stack">
        {body}
        <ActionStatus a={a} testId="repair-action" />
      </div>
    </section>
  );
}

function Who({ tenant }: { tenant: string | null }) {
  return <p className="muted" data-testid="repair-who">{tenant ? "You are reading. An editor or publisher of this client has the run checked and continues it." : "An editor or publisher of this brand has the run checked and continues it."}</p>;
}

function Decision({ r, tenant }: { r: RecoveryEventResult; tenant: string | null }) {
  return r.approval_id ? <p className="btn-row"><Link className="btn" href={decisionHref(r.approval_id, tenant)} data-testid="repair-decision">Open the decision</Link></p> : null;
}

function WhyNot({ r }: { r: RecoveryEventResult }) {
  return (
    <div data-testid="repair-why-not">
      <p style={{ margin: 0 }}>This run cannot continue:</p>
      <ul className="as-reasons">{whyNot(r).map((x) => <li key={x}>{x}</li>)}</ul>
    </div>
  );
}

function Found({ r, g }: { r: RecoveryEventResult; g: ExecutionGraphOut }) {
  const failed = r.failed_step ? g.nodes.find((n) => n.id === r.failed_step)?.label : null;
  return (
    <dl className="kv" data-testid="repair-found">
      {failed ? <><dt>Where it stopped</dt><dd>{failed}</dd></> : null}
      <dt>Cause</dt>
      <dd>{CAUSE[r.category ?? "unknown"] ?? CAUSE.unknown}</dd>
      <dt>What left the platform</dt>
      <dd>{LEFT[r.reconcile_state ?? "UNKNOWN_SIDE_EFFECT_HOLD"] ?? "not known"}</dd>
    </dl>
  );
}

function CheckForm({ busy, onCheck }: { busy: boolean; onCheck: (b: Pick<RecoveryEventCreate, "trigger" | "suspected_side_effect" | "note">) => void }) {
  const id = useId();
  const [trigger, setTrigger] = useState<Trigger>("worker_failure");
  const [left, setLeft] = useState(false);
  const [note, setNote] = useState("");
  const short = note.trim().length > 0 && note.trim().length < 3;
  return (
    <>
      <div className="form-grid">
        <div className="field">
          <label htmlFor={`${id}-what`}>What happened</label>
          <select id={`${id}-what`} className="select" value={trigger} disabled={busy} onChange={(e) => setTrigger(e.target.value as Trigger)} data-testid="repair-what">
            {(Object.keys(HAPPENED) as Trigger[]).map((t) => <option key={t} value={t}>{HAPPENED[t]}</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-note`}>Note for the person who decides (optional)</label>
          <input id={`${id}-note`} className="input" maxLength={500} value={note} disabled={busy} aria-invalid={short} onChange={(e) => setNote(e.target.value)} data-testid="repair-note" />
          {short ? <span className="small">At least 3 characters.</span> : null}
        </div>
        <label className="check-row span-2">
          <input type="checkbox" checked={left} disabled={busy} onChange={(e) => setLeft(e.target.checked)} />
          Something may already have left the platform (then it is not simply repeated)
        </label>
      </div>
      <div className="btn-row">
        <button type="button" className="btn btn-primary" disabled={busy || short} onClick={() => onCheck({ trigger, suspected_side_effect: left, note: note.trim() || null })} data-testid="repair-check">
          {busy ? "Checking…" : "Have this run checked"}
        </button>
      </div>
    </>
  );
}
