"use client";

/**
 * W16 metrics and W17 attribution submission forms. Observations and first-party events are typed in a structured
 * editor; the synthetic flag always follows the chosen source (never presented as recorded) and a blank value is
 * Missing with its reason (never 0). Client validation mirrors AnalyticsMetricsCreate / AnalyticsAttributionCreate
 * (lib/analytics-client); the backend re-validates. Fresh Idempotency-Key per submission. Each run ends PENDING an
 * independent human or HELD; nothing is applied or published. Offline the fields stay editable, submit is disabled.
 */
import { useId, useState } from "react";
import type { AnalyticsRunResult } from "../../contracts/generated";
import {
  EVENT_FIELDS,
  OBS_FIELDS,
  W16_TRIGGERS,
  W16_VARIANTS,
  W17_TRIGGERS,
  W17_VARIANTS,
  analyticsApi,
  attributionBody,
  attributionErrors,
  eventRow,
  metricsBody,
  metricsErrors,
  obsRow,
} from "../../lib/analytics-client";
import { humanize } from "../../lib/format";
import { Icon } from "../ui/Icon";
import { Notice } from "../ui/primitives";
import { RowEditor, type Row } from "../forms/RowEditor";
import { VariantField, VariantOutcome, useVariant } from "../forms/VariantField";
import { FormErrors, RequesterNotice, SubmissionOutcome, errText, newKey } from "../forms/shared";

interface FormProps {
  brandId: string;
  offline: boolean;
  actorId: string | null;
  onDone: () => void;
}

function Field({ id, label, value, onChange, maxLength = 24 }: { id: string; label: string; value: string; onChange: (v: string) => void; maxLength?: number }) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input id={id} className="input" maxLength={maxLength} value={value} onChange={(e) => onChange(e.target.value)} />
    </div>
  );
}

function useSubmit<B extends { variant?: string | null }>(call: (body: B, key: string) => Promise<AnalyticsRunResult>, onDone: () => void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<AnalyticsRunResult | null>(null);
  const [asked, setAsked] = useState<string | null>(null); // the variant of the recorded run, not of the form
  async function submit(body: B) {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      setResult(await call(body, newKey()));
      setAsked(body.variant ?? null);
      onDone();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, result, asked, submit };
}

const OFFLINE = "This is not possible in the offline demonstration. The fields stay editable so the validation can be checked.";

export function MetricsForm({ brandId, offline, actorId, onDone }: FormProps) {
  const id = useId();
  const [trigger, setTrigger] = useState<string>("manual_import");
  const variant = useVariant(W16_VARIANTS);
  const [start, setStart] = useState("2026-12-01T00:00:00.000Z");
  const [end, setEnd] = useState("2026-12-08T00:00:00.000Z");
  const [observations, setObservations] = useState<Row[]>([{ ...obsRow(0), value: "12", channel_id: `${brandId || "brand"}-youtube-1` }]);
  const [note, setNote] = useState("");
  const s = useSubmit(analyticsApi.submitMetrics, onDone);
  const draft = { brandId, trigger, variant: variant.value, start, end, observations, note };
  const errors = metricsErrors(draft);
  return (
    <section className="card" data-testid="w16-form">
      <div className="card-head">
        <div>
          <h2>Submit metric observations</h2>
          <p>Recorded export, manual evidence or test observations for one reporting window. Nothing is fetched from a platform.</p>
        </div>
      </div>
      <div className="card-body stack">
        {offline && <Notice tone="warn">{OFFLINE}</Notice>}
        <div className="form-grid">
          <div className="field">
            <label htmlFor={`${id}-trigger`}>Why now</label>
            <select id={`${id}-trigger`} className="select" value={trigger} onChange={(e) => setTrigger(e.target.value)}>
              {W16_TRIGGERS.map((t) => (
                <option key={t} value={t}>
                  {humanize(t)}
                </option>
              ))}
            </select>
          </div>
          <VariantField id={`${id}-variant`} options={W16_VARIANTS} choice={variant} testId="w16-variant" />
          <Field id={`${id}-ws`} label="Reporting window start (UTC)" value={start} onChange={setStart} />
          <Field id={`${id}-we`} label="Reporting window end (UTC)" value={end} onChange={setEnd} />
        </div>
        <RowEditor title="Observations" noun="Observation" fields={OBS_FIELDS} rows={observations} onChange={setObservations} makeRow={obsRow} max={200} testId="w16-observations" />
        <Field id={`${id}-note`} label="Metrics note (optional; treated as data)" value={note} onChange={setNote} maxLength={500} />
        <FormErrors errors={errors} testId="w16-form-errors" />
        <RequesterNotice actorId={actorId} />
        <div className="btn-row">
          <button type="button" className="btn btn-primary" disabled={offline || s.busy || errors.length > 0} onClick={() => s.submit(metricsBody(draft))} data-testid="w16-submit">
            <Icon name="analytics" size={14} /> {s.busy ? "Submitting…" : "Submit metrics"}
          </button>
        </div>
        {s.error && <Notice tone="bad">{s.error}</Notice>}
        {s.result && (
          <SubmissionOutcome run={{ ...s.result, approval_id: s.result.approval_id ?? null }} actorId={actorId} testId="w16-result" what="whether this metric report is verified (approval applies nothing)">
            <VariantOutcome variant={s.asked} executionId={s.result.execution_id} />
          </SubmissionOutcome>
        )}
      </div>
    </section>
  );
}

export function AttributionForm({ brandId, offline, actorId, onDone }: FormProps) {
  const id = useId();
  const [trigger, setTrigger] = useState<string>("verified_outcome");
  const variant = useVariant(W17_VARIANTS);
  const [start, setStart] = useState("2026-12-01T00:00:00.000Z");
  const [end, setEnd] = useState("2026-12-08T00:00:00.000Z");
  const [compStart, setCompStart] = useState("");
  const [compEnd, setCompEnd] = useState("");
  const [events, setEvents] = useState<Row[]>([eventRow(0)]);
  const [fromRecords, setFromRecords] = useState(false);
  const [note, setNote] = useState("");
  const s = useSubmit(analyticsApi.submitAttribution, onDone);
  const draft = { brandId, trigger, variant: variant.value, start, end, compStart, compEnd, events, note, fromRecords };
  const errors = attributionErrors(draft);
  return (
    <section className="card" data-testid="w17-form">
      <div className="card-head">
        <div>
          <h2>Attribution report</h2>
          <p>Made from the visits and results already stored for this brand, or from events typed here (manual evidence or test events). Events carry no identity; attribution is correlation, not causation.</p>
        </div>
      </div>
      <div className="card-body stack">
        {offline && <Notice tone="warn">{OFFLINE}</Notice>}
        <div className="form-grid">
          <div className="field">
            <label htmlFor={`${id}-trigger`}>Why now</label>
            <select id={`${id}-trigger`} className="select" value={trigger} onChange={(e) => setTrigger(e.target.value)}>
              {W17_TRIGGERS.map((t) => (
                <option key={t} value={t}>
                  {humanize(t)}
                </option>
              ))}
            </select>
          </div>
          <VariantField id={`${id}-variant`} options={W17_VARIANTS} choice={variant} testId="w17-variant" />
          <Field id={`${id}-ws`} label="Attribution window start (UTC)" value={start} onChange={setStart} />
          <Field id={`${id}-we`} label="Attribution window end (UTC)" value={end} onChange={setEnd} />
          <Field id={`${id}-cs`} label="Comparison window start (UTC, optional)" value={compStart} onChange={setCompStart} />
          <Field id={`${id}-ce`} label="Comparison window end (UTC, optional)" value={compEnd} onChange={setCompEnd} />
        </div>
        <label className="row small" style={{ gap: "0.35rem" }}>
          <input type="checkbox" checked={fromRecords} onChange={(e) => setFromRecords(e.target.checked)} data-testid="w17-from-records" /> Use the stored visits and results of this brand
        </label>
        {fromRecords ? (
          <p className="small muted" data-testid="w17-records-note">
            The server reads the stored visits and results of both windows itself. Signed reports, entries by hand and practice data stay apart in the report.
          </p>
        ) : (
          <RowEditor title="First-party events" noun="Event" fields={EVENT_FIELDS} rows={events} onChange={setEvents} makeRow={eventRow} max={200} testId="w17-events" />
        )}
        <Field id={`${id}-note`} label="Attribution note (optional; treated as data)" value={note} onChange={setNote} maxLength={500} />
        <FormErrors errors={errors} testId="w17-form-errors" />
        <RequesterNotice actorId={actorId} />
        <div className="btn-row">
          <button type="button" className="btn btn-primary" disabled={offline || s.busy || errors.length > 0} onClick={() => s.submit(attributionBody(draft))} data-testid="w17-submit">
            <Icon name="analytics" size={14} /> {s.busy ? "Submitting…" : fromRecords ? "Make the report" : "Submit events"}
          </button>
        </div>
        {s.error && <Notice tone="bad">{s.error}</Notice>}
        {s.result && (
          <SubmissionOutcome run={{ ...s.result, approval_id: s.result.approval_id ?? null }} actorId={actorId} testId="w17-result" what="whether this attribution report is verified (approval applies nothing)">
            <VariantOutcome variant={s.asked} executionId={s.result.execution_id} />
          </SubmissionOutcome>
        )}
      </div>
    </section>
  );
}
