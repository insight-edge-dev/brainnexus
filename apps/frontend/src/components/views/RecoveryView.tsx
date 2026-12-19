"use client";

import { useCallback, useId, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import type { BrandList, RecoveryControlsOut, RecoveryEventCreate, RecoveryEventList, RecoveryEventResult, RecoveryResumeResult } from "../../contracts/generated";
import { MOCK_WORKFLOW_BRANDS } from "../../mock/workflows";
import { MOCK_RECOVERY_CONTROLS, MOCK_RECOVERY_EVENTS } from "../../mock/operations";
import { sandboxApi } from "../../lib/sandbox-client";
import { useRetryAll } from "../../lib/use-sandbox";
import { pickBrand, useConsoleResource } from "../../lib/use-workflow";
import { humanize, shortId } from "../../lib/format";
import { ConnectionError } from "../ConnectionError";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, LoadingState, Notice, PageHeader } from "../ui/primitives";
import { ItemList, KindBadge, OfflineSampleNotice, RunCard } from "../ui/workflow";
import { BrandSelect, FormErrors, PATTERNS, SubmissionOutcome, errText, lenErr, newKey, useActor } from "../forms/shared";

type Trigger = RecoveryEventCreate["trigger"];
const ACTIONS: NonNullable<RecoveryEventCreate["requested_action"]>[] = ["assess", "resume", "rollback"];

function Header({ onRefresh }: { onRefresh?: () => void }) {
  return (
    <PageHeader
      eyebrow="Operations · W24"
      title="Failure Recovery"
      subtitle="For one failed or held execution: A45 claims the failure event idempotently (a duplicate is a no-op), A03 checkpoints the subject, A47 classifies it (bounded backoff for transient failures only, dead-letter when repeated, block when permanent, reconcile when a side effect is possible), A29 reconciles receipts (never a re-publish), A47 plans the resume or rollback and A44 writes the incident report. A named human other than the requester decides in Approvals; nothing is retried automatically."
      actions={
        onRefresh ? (
          <button type="button" className="btn btn-sm" onClick={onRefresh}>
            <Icon name="refresh" size={14} /> Refresh
          </button>
        ) : undefined
      }
    />
  );
}

function Resume({ brandId, r, offline, onDone }: { brandId: string; r: RecoveryEventResult; offline: boolean; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [out, setOut] = useState<RecoveryResumeResult | null>(null);
  const [key] = useState(newKey);
  const approved = r.status === "AWAITING_APPROVAL" && r.approval_decision === "GO";
  if (!approved || !r.resume_allowed) {
    return (
      <p className="muted" data-testid="w24-resume-state" data-state={approved ? "NOT_ALLOWED" : "WAITING"}>
        {approved
          ? `The approved plan does not allow a resume${r.refusals?.length ? `: ${r.refusals.join("; ")}` : ""}.`
          : "A resume is possible only after an independent human GO of a plan that allows it (watchdog re-checked, fail closed)."}
      </p>
    );
  }
  async function resume() {
    setBusy(true);
    setError(null);
    try {
      setOut(await sandboxApi.resumeRecovery(brandId, r.execution_id, key));
      onDone();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="stack" data-testid="w24-resume-state" data-state="APPROVED">
      <div className="btn-row">
        <button type="button" className="btn" disabled={busy || offline || !!out} onClick={resume} data-testid="w24-resume-button">
          <Icon name="refresh" size={14} /> {busy ? "Resuming…" : "Resume the subject run (new key; ends at its own human decision)"}
        </button>
      </div>
      {error && <Notice tone="bad">{error}</Notice>}
      {out && (
        <Notice tone="ok">
          Resumed as <code>{shortId(out.resumed_execution_id)}</code> ({humanize(out.resumed_status)}){out.created ? "" : " — already resumed earlier with this key"}. Nothing was published.
        </Notice>
      )}
    </div>
  );
}

function EventDetail({ r, brandId, offline, onDone }: { r: RecoveryEventResult; brandId: string; offline: boolean; onDone: () => void }) {
  return (
    <RunCard
      run={{ ...r, approval_id: r.approval_id ?? null }}
      testId="w24-run"
      title={<>Recovery of {r.subject_workflow_id ?? "execution"} <code>{shortId(r.subject_execution_id)}</code> <SyntheticLabel /></>}
      approvalWhat="whether this recovery plan goes ahead (approval applies nothing by itself)"
      stepsFallback={<p className="muted">The W24 summary carries the claim, checkpoint, disposition, reconciliation, plan and incident below, not a per-step trace.</p>}
    >
      <dl className="kv">
        <dt>Trigger</dt>
        <dd>{humanize(r.trigger) || "—"}</dd>
        <dt>Claim</dt>
        <dd>
          {humanize(r.claim_decision) || "not reached"}
          {r.duplicate_of ? ` · duplicate of ${shortId(r.duplicate_of)} (no-op)` : ""}
        </dd>
        <dt>Checkpoint</dt>
        <dd>
          {humanize(r.checkpoint_decision) || "not reached"}
          {r.failed_step ? ` · failed step ${r.failed_step}` : ""}
        </dd>
        <dt>Disposition</dt>
        <dd data-testid="w24-disposition">
          {humanize(r.disposition) || "not reached"}
          {r.category ? ` · ${humanize(r.category)}` : ""}
          {r.retry_attempt != null ? ` · attempt ${r.retry_attempt}` : ""}
          {(r.retry_schedule_s ?? []).length ? ` · backoff ${(r.retry_schedule_s ?? []).join("s, ")}s` : ""}
        </dd>
        <dt>Reconciliation</dt>
        <dd data-testid="w24-reconcile">{humanize(r.reconcile_state) || "not reached"}</dd>
        <dt>Plan</dt>
        <dd>
          {humanize(r.plan_kind) || "none"} · resume allowed: {r.resume_allowed == null ? "not decided" : r.resume_allowed ? "yes" : "no"}
        </dd>
        <dt>Incident</dt>
        <dd>{r.incident_id ? `${r.incident_id} · severity ${r.severity ?? "unknown"}` : "not written"}</dd>
        <dt>Watchdog</dt>
        <dd>{r.watchdog_available == null ? "unknown" : r.watchdog_available ? (r.watchdog_frozen ? "frozen" : "available, not frozen") : "unavailable (fail closed)"}</dd>
        <dt>Applied</dt>
        <dd>applied: {r.applied ? "yes" : "no"} · published: {r.published ? "yes" : "no"}</dd>
      </dl>
      <div className="grid grid-2">
        <div className="stack">
          <h3>Corrective actions (proposals, not applied)</h3>
          <ItemList
            testId="w24-actions"
            none="None proposed."
            items={(r.corrective_actions ?? []).map((a) => `${a.action} · ${a.owner_role} · ${humanize(a.status)}${a.requires_human ? " · needs a human" : ""}${a.irreversible ? " · irreversible" : ""}`)}
          />
        </div>
        <div className="stack">
          <h3>Refusals and checkpoint problems</h3>
          <ItemList none="None." items={[...(r.refusals ?? []), ...(r.checkpoint_problems ?? [])]} />
        </div>
      </div>
      <Resume brandId={brandId} r={r} offline={offline} onDone={onDone} />
    </RunCard>
  );
}

function RecoveryForm({ brandId, offline, triggers, actorId, onDone }: { brandId: string; offline: boolean; triggers: string[]; actorId: string | null; onDone: () => void }) {
  const id = useId();
  const [subject, setSubject] = useState("");
  const [trigger, setTrigger] = useState<Trigger>("worker_failure");
  const [action, setAction] = useState<(typeof ACTIONS)[number]>("assess");
  const [eventRef, setEventRef] = useState("");
  const [sideEffect, setSideEffect] = useState(false);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<RecoveryEventResult | null>(null);
  const errors: string[] = [];
  if (!brandId) errors.push("No brand in scope");
  if (!PATTERNS.uuid.test(subject.trim())) errors.push("Subject execution ID: a lowercase UUID of a failed or held run");
  if (eventRef && !PATTERNS.eventRef.test(eventRef)) errors.push("Event reference: letters, digits, _ . : - (up to 120)");
  if (note) {
    const e = lenErr("Note", note, 3, 500);
    if (e) errors.push(e);
  }
  const ready = !offline && errors.length === 0;
  async function submit() {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const body: RecoveryEventCreate = {
        brand_id: brandId,
        subject_execution_id: subject.trim(),
        trigger,
        requested_action: action,
        event_ref: eventRef || null,
        suspected_side_effect: sideEffect,
        note: note.trim() || null,
      };
      setResult(await sandboxApi.createRecoveryEvent(body, newKey()));
      onDone();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  const dis = busy || offline;
  return (
    <section className="card" data-testid="w24-form">
      <div className="card-head">
        <div>
          <h2>Report a failure event</h2>
          <p>Runs W24 once for a failed or held execution of this brand. The same event twice is a recorded no-op. The outcome is a plan pending a human; nothing is retried here.</p>
        </div>
        <KindBadge kind="EXECUTABLE" label="Executable: submit a run" />
      </div>
      <div className="card-body stack">
        {offline && <Notice tone="warn">Offline Demo Mode: submitting is disabled (no backend).</Notice>}
        <div className="form-grid">
          <div className="field span-2">
            <label htmlFor={`${id}-subject`}>Subject execution ID</label>
            <input id={`${id}-subject`} className="input" maxLength={36} value={subject} disabled={dis} onChange={(e) => setSubject(e.target.value)} data-testid="w24-subject" />
          </div>
          <div className="field">
            <label htmlFor={`${id}-trigger`}>Trigger</label>
            <select id={`${id}-trigger`} className="select" value={trigger} disabled={dis} onChange={(e) => setTrigger(e.target.value as Trigger)}>
              {triggers.map((t) => (
                <option key={t} value={t}>
                  {humanize(t)}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor={`${id}-action`}>Requested action</label>
            <select id={`${id}-action`} className="select" value={action} disabled={dis} onChange={(e) => setAction(e.target.value as (typeof ACTIONS)[number])}>
              {ACTIONS.map((a) => (
                <option key={a} value={a}>
                  {humanize(a)}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor={`${id}-ref`}>Failure event reference (optional)</label>
            <input id={`${id}-ref`} className="input" maxLength={120} value={eventRef} disabled={dis} onChange={(e) => setEventRef(e.target.value)} />
          </div>
          <label className="check-row">
            <input type="checkbox" checked={sideEffect} disabled={dis} onChange={(e) => setSideEffect(e.target.checked)} />
            Signs of a partial external effect (reconcile, never retry)
          </label>
          <div className="field span-2">
            <label htmlFor={`${id}-note`}>Note (optional; treated as data)</label>
            <input id={`${id}-note`} className="input" maxLength={500} value={note} disabled={dis} onChange={(e) => setNote(e.target.value)} />
          </div>
        </div>
        {!offline && <FormErrors errors={errors} testId="w24-form-errors" />}
        <div className="btn-row">
          <button type="button" className="btn btn-primary" onClick={submit} disabled={busy || !ready} data-testid="w24-submit">
            <Icon name="activity" size={14} /> {busy ? "Running recovery…" : "Run recovery assessment (W24)"}
          </button>
        </div>
        {error && <Notice tone="bad">{error}</Notice>}
        {result && (
          <SubmissionOutcome run={result} actorId={actorId} testId="w24-result" what="whether this recovery plan goes ahead">
            <p className="muted">
              Disposition {humanize(result.disposition) || "not reached"} · reconciliation {humanize(result.reconcile_state) || "not reached"}
              {result.duplicate_of ? ` · duplicate of ${shortId(result.duplicate_of)} (no-op)` : ""}.
            </p>
          </SubmissionOutcome>
        )}
      </div>
    </section>
  );
}

export function RecoveryView({ mode }: { mode: ApiMode }) {
  const offline = mode === "offline-demo";
  const actorId = useActor(mode);
  const brands = useConsoleResource<BrandList>(mode, sandboxApi.brands, MOCK_WORKFLOW_BRANDS);
  const controls = useConsoleResource<RecoveryControlsOut>(mode, sandboxApi.recoveryControls, MOCK_RECOVERY_CONTROLS);
  const [chosen, setChosen] = useState("");
  const brand = pickBrand(brands.state.data?.items, chosen);
  const load = useCallback(() => (brand ? sandboxApi.recoveryEvents(brand) : Promise.resolve<RecoveryEventList>({ items: [], next_cursor: null, synthetic: true })), [brand]);
  const runs = useConsoleResource<RecoveryEventList>(mode, load, MOCK_RECOVERY_EVENTS);
  const retryAll = useRetryAll(brands.retry, controls.retry, runs.retry);
  const failed = [brands, controls, runs].find((x) => x.state.status === "error");
  if (failed?.state.error) {
    return (
      <>
        <Header />
        <ConnectionError error={failed.state.error} onRetry={retryAll} />
      </>
    );
  }
  if (!brands.state.data || !controls.state.data || !runs.state.data) {
    return (
      <>
        <Header />
        <LoadingState label="Loading recovery events…" rows={3} />
      </>
    );
  }
  const c = controls.state.data;
  const items = runs.state.data.items;
  return (
    <>
      <Header onRefresh={offline ? undefined : runs.refresh} />
      <div className="stack">
        {offline && <OfflineSampleNotice what="recovery runs" />}
        <BrandSelect id="w24-brand" brands={brands.state.data.items} value={brand} onChange={setChosen} />
        <section className="card" data-testid="w24-controls">
          <div className="card-head">
            <div>
              <h2>
                Classification and backoff (sandbox configuration) <SyntheticLabel />
              </h2>
              <p>{c.note}</p>
            </div>
          </div>
          <div className="card-body stack">
            <dl className="kv" data-testid="w24-backoff">
              {Object.entries(c.backoff).map(([k, v]) => (
                <div key={k} style={{ display: "contents" }}>
                  <dt>{humanize(k)}</dt>
                  <dd>{String(v)}</dd>
                </div>
              ))}
            </dl>
            <div className="chip-row">
              {c.dispositions.map((d) => (
                <span key={d} className="pill">
                  {humanize(d)}
                </span>
              ))}
            </div>
            <ItemList none="No gates." items={c.gates} />
            <p className="muted">Exceptions: {c.exceptions}</p>
          </div>
        </section>
        <RecoveryForm brandId={brand} offline={offline} triggers={c.triggers} actorId={actorId} onDone={runs.refresh} />
        {items.length === 0 ? (
          <EmptyState icon="activity" title="No recovery runs yet" testId="w24-empty">
            Report a failure above. An unknown or in-flight subject is refused before any approval is created.
          </EmptyState>
        ) : (
          items.map((r) => <EventDetail key={r.execution_id} r={r} brandId={brand} offline={offline} onDone={runs.refresh} />)
        )}
      </div>
    </>
  );
}
