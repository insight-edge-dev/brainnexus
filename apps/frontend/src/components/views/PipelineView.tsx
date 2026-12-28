"use client";

import Link from "next/link";
import { useCallback, useEffect, useId, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import type { BrandList, CalendarEntryList, PipelineRunList, PipelineRunOut, PipelineRunResult, PipelineScheduleResult } from "../../contracts/generated";
import { MOCK_WORKFLOW_BRANDS } from "../../mock/workflows";
import { MOCK_PIPELINE_RUNS } from "../../mock/operations";
import { sandboxApi } from "../../lib/sandbox-client";
import { dayFromNow } from "../../lib/calendar-days";
import { useRetryAll, useSandbox } from "../../lib/use-sandbox";
import { pickBrand, useConsoleResource } from "../../lib/use-workflow";
import { humanize, platformLabel, shortId } from "../../lib/format";
import { practiceText } from "../../lib/plain-text";
import { roleText } from "../../lib/role-names";
import { setOpenBrand } from "../../lib/open-brand";
import { ROLE_REQUIREMENTS, roleBlock } from "../../lib/roles";
import { OwnRecordsOnly } from "../ClientReadGate";
import { ConnectionError } from "../ConnectionError";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, LoadingState, Notice, PageHeader } from "../ui/primitives";
import { ItemList, OfflineSampleNotice, RunCard, type StepRow } from "../ui/workflow";
import { BrandSelect, FormErrors, SubmissionOutcome, errText, newKey, useActor, useActorRoles } from "../forms/shared";

const LEVEL: Record<string, string> = { sandbox_review: "An independent person", L4_qualified_human: "A qualified person" };

function Header({ onRefresh }: { onRefresh?: () => void }) {
  return (
    <PageHeader
      eyebrow="Operations"
      title="Standard Content Pipeline"
      subtitle="Takes one approved calendar entry through strategy, draft, fact check and creative work to a finished piece. The run stops there and waits for the approval of a second person. Nothing is published."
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

function stepRows(r: PipelineRunOut): StepRow[] {
  return r.steps.map((s) => ({ step_id: s.step_id, role_id: s.role_id, capability_id: s.capability_id ?? "", status: s.status }));
}

function SchedulePrepare({ brandId, run, offline, block, onDone }: { brandId: string; run: PipelineRunOut; offline: boolean; block: string | null; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [out, setOut] = useState<PipelineScheduleResult | null>(null);
  const [key] = useState(newKey); // one key per intent: a double click cannot prepare twice
  const approved = run.status === "AWAITING_APPROVAL" && run.approval_decision === "GO";
  if (!approved) {
    return (
      <p className="muted" data-testid="w06-schedule-state" data-state="WAITING">
        Scheduling preparation (step 8) unlocks only after an independent human GO of the exact hash in Approvals. Live publishing stays OFF.
      </p>
    );
  }
  async function prepare() {
    setBusy(true);
    setError(null);
    try {
      setOut(await sandboxApi.preparePipelineSchedule(brandId, run.execution_id, key));
      onDone();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="stack" data-testid="w06-schedule-state" data-state="APPROVED">
      <div className="btn-row">
        <button type="button" className="btn" disabled={busy || offline || !!block || !!out} onClick={prepare} data-testid="w06-schedule-button">
          <Icon name="calendar" size={14} /> {busy ? "Preparing…" : "Prepare the date (never sent)"}
        </button>
      </div>
      {block && <p className="small muted">{block}</p>}
      {error && <Notice tone="bad">{error}</Notice>}
      {out && (
        <Notice tone={out.failure_code ? "warn" : "ok"}>
          Schedule run <code>{shortId(out.schedule_execution_id)}</code>: {humanize(out.schedule_status)}
          {out.intent_id ? ` · intent ${shortId(out.intent_id)}` : ""}
          {out.failure_message ? ` · ${out.failure_message}` : ""} · publish state {humanize(out.publish_state)}.
        </Notice>
      )}
    </div>
  );
}

function RunDetail({ r, brandId, offline, block, onDone }: { r: PipelineRunOut; brandId: string; offline: boolean; block: string | null; onDone: () => void }) {
  return (
    <RunCard
      run={{ ...r, approval_id: r.approval_id ?? null, steps: stepRows(r) }}
      testId="w06-run"
      title={<>{r.title ?? `Entry ${r.entry_id ?? "unknown"}`} · revision {r.revision} <SyntheticLabel /></>}
      approvalWhat="the exact asset hash of this publish candidate (approval does not publish)"
    >
      <dl className="kv">
        <dt>Calendar entry</dt>
        <dd>
          <code>{r.entry_id ?? "—"}</code> · <Link href="/calendar">Content Calendar</Link>
        </dd>
        <dt>Asset hash</dt>
        <dd data-testid="w06-hash">{r.asset_sha256 ? <code title={r.asset_sha256}>{shortId(r.asset_sha256, 16)}</code> : "no candidate produced"}</dd>
        <dt>Fact-check</dt>
        <dd>{humanize(r.fact_check_decision) || "not reached"}</dd>
        <dt>Compliance</dt>
        <dd>{humanize(r.compliance_decision) || "not reached"}</dd>
        <dt>Redraft</dt>
        <dd>
          {r.redraft_of ? <>of <code>{shortId(r.redraft_of)}</code></> : "first draft"}
          {r.excluded_item_ids.length ? ` · excluded ${r.excluded_item_ids.join(", ")}` : ""}
        </dd>
        <dt>Approval needed</dt>
        <dd>{r.approval_level ? `${LEVEL[r.approval_level] ?? practiceText(humanize(r.approval_level))} (${r.approver_role ? roleText(r.approver_role) : "Approver"})` : "—"}</dd>
        <dt>Performance record</dt>
        <dd>not produced (needs a real publication; never estimated)</dd>
      </dl>
      {r.payload && (
        <div className="stack">
          <h3>Candidate text (test data)</h3>
          <p className="muted" style={{ whiteSpace: "pre-wrap" }}>{r.payload}</p>
        </div>
      )}
      <div className="grid grid-2">
        <div className="stack">
          <h3>Claims returned to the draft owner</h3>
          <ItemList testId="w06-returned-claims" none="None." items={r.returned_claims.map((c) => `${String(c.claim_id ?? "")} ${String(c.statement ?? "")} [${String(c.status ?? "")}]`)} />
        </div>
        <div className="stack">
          <h3>Mandatory reviews and findings</h3>
          <ItemList none="None recorded." items={[...r.mandatory_reviews, ...r.findings].map((f) => Object.values(f).join(" · "))} />
        </div>
      </div>
      <div className="stack">
        <h3>Step gates</h3>
        <ItemList
          testId="w06-gates"
          none="No steps planned."
          items={r.steps.map((s) => `Step ${s.index}, ${humanize(s.status)}: ${practiceText(s.gate)}${s.note ? ` — ${practiceText(s.note)}` : ""}`)}
        />
      </div>
      <OwnRecordsOnly><SchedulePrepare brandId={brandId} run={r} offline={offline} block={block} onDone={onDone} /></OwnRecordsOnly>
    </RunCard>
  );
}

function PipelineForm({ brandId, offline, actorId, onDone }: { brandId: string; offline: boolean; actorId: string | null; onDone: () => void }) {
  const id = useId();
  const [entryId, setEntryId] = useState("");
  const load = useCallback(() => (brandId && !offline ? sandboxApi.calendarEntries(brandId, dayFromNow(-14), dayFromNow(90)) : Promise.resolve<CalendarEntryList>({ counts: {}, items: [] })), [brandId, offline]);
  const entries = useSandbox<CalendarEntryList>(offline ? "offline-demo" : "connected-sandbox", load);
  // only these can be made: planned and approved, or sent back
  const open = (entries.state.data?.items ?? []).filter((e) => e.status === "PLANNED" || e.status === "REJECTED").sort((a, b) => a.planned_date.localeCompare(b.planned_date));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<PipelineRunResult | null>(null);
  const errors: string[] = [];
  if (!brandId) errors.push("Choose a brand first");
  if (!open.some((e) => e.entry_id === entryId)) errors.push("Choose an entry of the calendar");
  const ready = !offline && errors.length === 0;
  async function submit() {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      setResult(await sandboxApi.createPipelineRun({ brand_id: brandId, entry_id: entryId }, newKey()));
      onDone();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="card" data-testid="w06-form">
      <div className="card-head">
        <div>
          <h2>Run the pipeline for a calendar entry</h2>
          <p>
            The entry must be approved (planned from an approved month plan, or entered by a person). Find it in the <Link href="/calendar">Content Calendar</Link>.
          </p>
        </div>
      </div>
      <div className="card-body stack">
        {offline && <Notice tone="warn">This is not possible in the offline demonstration.</Notice>}
        <div className="field">
          <label htmlFor={`${id}-entry`}>Calendar entry</label>
          <select id={`${id}-entry`} className="select" value={open.some((e) => e.entry_id === entryId) ? entryId : ""} disabled={busy || offline || !open.length} onChange={(e) => setEntryId(e.target.value)} data-testid="w06-entry">
            <option value="">{entries.state.status === "loading" ? "Loading entries…" : entries.state.status === "error" ? "The calendar could not be read" : open.length ? "Choose an entry" : "No planned entry from two weeks ago to 90 days ahead"}</option>
            {open.map((e) => <option key={e.entry_id} value={e.entry_id}>{e.planned_date} · {platformLabel(e.platform)} · {e.topic}{e.status === "REJECTED" ? " (sent back)" : ""}</option>)}
          </select>
        </div>
        {!offline && <FormErrors errors={errors} testId="w06-form-errors" />}
        <div className="btn-row">
          <button type="button" className="btn btn-primary" onClick={submit} disabled={busy || !ready} data-testid="w06-submit">
            <Icon name="workflows" size={14} /> {busy ? "Running pipeline…" : "Make the content"}
          </button>
        </div>
        {error && <Notice tone="bad">{error}</Notice>}
        {result && (
          <SubmissionOutcome run={{ ...result.final }} actorId={actorId} testId="w06-result" what="the exact asset hash of this publish candidate">
            <p className="muted">
              {result.executions.length} execution(s) for entry <code>{result.entry_id}</code> (entry status {humanize(result.entry_status) || "unknown"}); redraft rounds used {result.redraft.rounds_used} of {result.redraft.max_rounds}
              {result.redraft.reason ? ` (${result.redraft.reason})` : ""}.
            </p>
          </SubmissionOutcome>
        )}
      </div>
    </section>
  );
}

export function PipelineView({ mode }: { mode: ApiMode }) {
  const offline = mode === "offline-demo";
  const block = roleBlock(useActorRoles(mode), ROLE_REQUIREMENTS.pipelineRun);
  const actorId = useActor(mode);
  const brands = useConsoleResource<BrandList>(mode, sandboxApi.brands, MOCK_WORKFLOW_BRANDS);
  const [chosen, setChosen] = useState("");
  const brand = pickBrand(brands.state.data?.items, chosen);
  // a run names its brand in the body only: for a person of several chosen brands the page says which one is open
  useEffect(() => {
    setOpenBrand(brand || null);
    return () => setOpenBrand(null);
  }, [brand]);
  const load = useCallback(() => (brand ? sandboxApi.pipelineRuns(brand) : Promise.resolve<PipelineRunList>({ items: [], next_cursor: null, synthetic: true })), [brand]);
  const runs = useConsoleResource<PipelineRunList>(mode, load, MOCK_PIPELINE_RUNS);
  const retryAll = useRetryAll(brands.retry, runs.retry);
  const failed = [brands, runs].find((x) => x.state.status === "error");
  if (failed?.state.error) {
    return (
      <>
        <Header />
        <ConnectionError error={failed.state.error} onRetry={retryAll} />
      </>
    );
  }
  if (!brands.state.data || !runs.state.data) {
    return (
      <>
        <Header />
        <LoadingState label="Loading pipeline runs…" rows={3} />
      </>
    );
  }
  const items = runs.state.data.items;
  return (
    <>
      <Header onRefresh={offline ? undefined : runs.refresh} />
      <div className="stack">
        {offline && <OfflineSampleNotice what="pipeline runs" />}
        <BrandSelect id="w06-brand" brands={brands.state.data.items} value={brand} onChange={setChosen} />
        <Notice tone="info">
          <SyntheticLabel /> The result is test data; no AI service is used and nothing is published.
        </Notice>
        <OwnRecordsOnly>
          {block ? <Notice tone="info"><span data-testid="w06-missing">{block}</span></Notice> : <PipelineForm brandId={brand} offline={offline} actorId={actorId} onDone={runs.refresh} />}
        </OwnRecordsOnly>
        {items.length === 0 ? (
          <EmptyState icon="workflows" title="No pipeline runs yet" testId="w06-empty">
            Run one above for an approved calendar entry. A critical unsupported claim holds the run before any approval is created.
          </EmptyState>
        ) : (
          items.map((r) => <RunDetail key={r.execution_id} r={r} brandId={brand} offline={offline} block={block} onDone={runs.refresh} />)
        )}
      </div>
    </>
  );
}
