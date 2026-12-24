"use client";

/**
 * W18 submission form: names 1-4 earlier W16/W17 executions that a named human approved and asks for a
 * diagnostic and a controlled optimization proposal. Client validation mirrors the backend
 * (AnalyticsOptimizationCreate / AnalyticsParams); the backend re-validates and refuses any source that is not
 * a GO of the exact report hash by someone other than the requester. The run ends PENDING a human or HELD; a
 * proposal is never applied. Fresh Idempotency-Key per submission.
 */
import { useId, useState } from "react";
import type { AnalyticsOptimizationCreate, AnalyticsRunResult } from "../../contracts/generated";
import { W18_VARIANTS, analyticsApi, optimizationErrors, parseSourceIds } from "../../lib/analytics-client";
import { humanize } from "../../lib/format";
import { Icon } from "../ui/Icon";
import { Notice } from "../ui/primitives";
import { KindBadge } from "../ui/workflow";
import { VariantField, VariantOutcome, useVariant } from "../forms/VariantField";
import { FormErrors, RequesterNotice, SubmissionOutcome, errText, newKey } from "../forms/shared";

type Trigger = NonNullable<AnalyticsOptimizationCreate["trigger"]>;
const TRIGGERS: Trigger[] = ["completed_content_cycle", "metric_anomaly", "cohort_review", "missed_objective", "trend_opportunity"];
export function AnalyticsOptimizationForm({ brandId, offline, actorId, onDone }: { brandId: string; offline: boolean; actorId: string | null; onDone: () => void }) {
  const id = useId();
  const [sources, setSources] = useState("");
  const [trigger, setTrigger] = useState<Trigger>("completed_content_cycle");
  const variant = useVariant(W18_VARIANTS);
  const [metric, setMetric] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<AnalyticsRunResult | null>(null);
  const [asked, setAsked] = useState<string | null>(null);
  const ids = parseSourceIds(sources);
  const errors = optimizationErrors(brandId, ids, metric.trim(), note);
  const ready = !offline && errors.length === 0;
  async function submit() {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const body: AnalyticsOptimizationCreate = {
        brand_id: brandId,
        trigger,
        ...(variant.value ? { variant: variant.value as AnalyticsOptimizationCreate["variant"] } : {}),
        source_execution_ids: ids,
        objective_metric: metric.trim() || null,
        note: note.trim() || null,
      };
      setResult(await analyticsApi.submitOptimization(body, newKey()));
      setAsked(body.variant ?? null);
      onDone();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  const dis = busy || offline;
  return (
    <section className="card" data-testid="w18-form">
      <div className="card-head">
        <div>
          <h2>Request an optimization proposal (W18)</h2>
          <p>
            Name the W16/W17 reports a named human approved. The backend refuses unapproved, self-approved, insufficient or synthetic-only sources. The result is a proposal
            pending a human; it is never applied.
          </p>
        </div>
        <KindBadge kind="EXECUTABLE" label="Executable: submit a run" />
      </div>
      <div className="card-body stack">
        {offline && <Notice tone="warn">Offline Demo Mode: submitting is disabled (no backend).</Notice>}
        <div className="form-grid">
          <div className="field span-2">
            <label htmlFor={`${id}-sources`}>Approved source execution IDs (1-4, comma or space separated)</label>
            <input id={`${id}-sources`} className="input" maxLength={200} value={sources} disabled={dis} onChange={(e) => setSources(e.target.value)} data-testid="w18-sources" />
          </div>
          <div className="field">
            <label htmlFor={`${id}-trigger`}>Trigger</label>
            <select id={`${id}-trigger`} className="select" value={trigger} disabled={dis} onChange={(e) => setTrigger(e.target.value as Trigger)}>
              {TRIGGERS.map((t) => (
                <option key={t} value={t}>
                  {humanize(t)}
                </option>
              ))}
            </select>
          </div>
          <VariantField id={`${id}-variant`} options={W18_VARIANTS} choice={variant} testId="w18-variant" disabled={dis} />
          <div className="field">
            <label htmlFor={`${id}-metric`}>Objective metric (optional)</label>
            <input id={`${id}-metric`} className="input" maxLength={48} value={metric} disabled={dis} onChange={(e) => setMetric(e.target.value)} />
          </div>
          <div className="field span-2">
            <label htmlFor={`${id}-note`}>Note (optional; treated as data)</label>
            <input id={`${id}-note`} className="input" maxLength={500} value={note} disabled={dis} onChange={(e) => setNote(e.target.value)} />
          </div>
        </div>
        {!offline && <FormErrors errors={errors} testId="w18-form-errors" />}
        <RequesterNotice actorId={actorId} />
        <div className="btn-row">
          <button type="button" className="btn btn-primary" onClick={submit} disabled={busy || !ready} data-testid="w18-submit">
            <Icon name="analytics" size={14} /> {busy ? "Requesting…" : "Request diagnostics (W18)"}
          </button>
        </div>
        {error && <Notice tone="bad">{error}</Notice>}
        {result && (
          <SubmissionOutcome run={{ ...result, approval_id: result.approval_id ?? null }} actorId={actorId} testId="w18-result" what="whether this proposal is recorded (never applied)">
            <p className="muted">
              Proposal {result.proposal_id ?? "not created"} · data status {humanize(result.data_status) || "not diagnosed"}.
            </p>
            <VariantOutcome variant={asked} executionId={result.execution_id} />
          </SubmissionOutcome>
        )}
      </div>
    </section>
  );
}
