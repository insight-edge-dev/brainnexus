"use client";

/**
 * W02 backfill and W03 signals submission forms. Sources, records and signals are typed in a structured editor as
 * manual or synthetic entries; only the admitted connectors (manual export, synthetic fixture) can be chosen and
 * nothing is fetched. Client validation mirrors the backend request models (lib/research-client); the backend
 * re-validates and decides source admission. Each submission uses a fresh Idempotency-Key and ends PENDING an
 * independent human or HELD with its reason (e.g. SOURCE_NOT_AUTHORIZED routed to W04). Offline the fields stay
 * editable so validation can be rehearsed, but nothing can be submitted.
 */
import { useId, useState } from "react";
import type { ResearchRunResult } from "../../contracts/generated";
import {
  RECORD_FIELDS,
  SIGNAL_FIELDS,
  SOURCE_FIELDS,
  W02_TRIGGERS,
  W02_VARIANTS,
  W03_TRIGGERS,
  W03_VARIANTS,
  backfillBody,
  backfillErrors,
  recordRow,
  researchApi,
  signalRow,
  signalsBody,
  signalsErrors,
  sourceRow,
} from "../../lib/research-client";
import { humanize } from "../../lib/format";
import { Icon } from "../ui/Icon";
import { Notice } from "../ui/primitives";
import { KindBadge } from "../ui/workflow";
import { RowEditor, type Row } from "../forms/RowEditor";
import { FormErrors, RequesterNotice, SubmissionOutcome, errText, newKey } from "../forms/shared";

interface FormProps {
  brandId: string;
  offline: boolean;
  actorId: string | null;
  onDone: () => void;
}

function Outcome({ result, testId }: { result: ResearchRunResult; testId: string }) {
  return (
    <SubmissionOutcome run={{ ...result, approval_id: result.approval_id ?? null }} actorId={null} testId={testId} what="whether this research run is accepted (nothing is fetched or published)">
      <p className="muted" data-testid={`${testId}-detail`} data-failure-code={result.failure_code ?? ""}>
        {result.failure_code ? `Held: ${humanize(result.failure_code)}${result.route_to ? ` (routed to ${result.route_to} manual evidence)` : ""}. ` : ""}
        Evidence {result.evidence_status ? humanize(result.evidence_status) : "not assessed"}
        {typeof result.queued === "number" ? ` · ${result.queued} queued` : ""}.
      </p>
    </SubmissionOutcome>
  );
}

function useSubmit<B>(call: (body: B, key: string) => Promise<ResearchRunResult>, onDone: () => void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ResearchRunResult | null>(null);
  async function submit(body: B) {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      setResult(await call(body, newKey()));
      onDone();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, result, submit };
}

function TextField({ id, label, value, onChange, testId, maxLength = 24 }: { id: string; label: string; value: string; onChange: (v: string) => void; testId?: string; maxLength?: number }) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input id={id} className="input" maxLength={maxLength} value={value} onChange={(e) => onChange(e.target.value)} data-testid={testId} />
    </div>
  );
}

function VariantField({ id, options, value, onChange, testId }: { id: string; options: readonly string[]; value: string; onChange: (v: string) => void; testId: string }) {
  return (
    <div className="field">
      <label htmlFor={id}>Result</label>
      <select id={id} className="select" value={value} onChange={(e) => onChange(e.target.value)} data-testid={testId}>
        <option value="">Standard</option>
        {options.map((o) => (
          <option key={o} value={o}>
            {humanize(o)}
          </option>
        ))}
      </select>
    </div>
  );
}

export function BackfillForm({ brandId, offline, actorId, onDone }: FormProps) {
  const id = useId();
  const [trigger, setTrigger] = useState<string>("missing_coverage");
  const [variant, setVariant] = useState("");
  const [demandStart, setDemandStart] = useState("2025-12-01T00:00:00.000Z");
  const [demandEnd, setDemandEnd] = useState("2026-12-01T00:00:00.000Z");
  const [contentStart, setContentStart] = useState("");
  const [contentEnd, setContentEnd] = useState("");
  const [sources, setSources] = useState<Row[]>([sourceRow(0)]);
  const [records, setRecords] = useState<Row[]>([{ ...recordRow(0), value: "42" }]);
  const [note, setNote] = useState("");
  const s = useSubmit(researchApi.submitBackfill, onDone);
  const draft = { brandId, trigger, variant, demandStart, demandEnd, contentStart, contentEnd, sources, records, note };
  const errors = backfillErrors(draft);
  return (
    <section className="card" data-testid="w02-form">
      <div className="card-head">
        <div>
          <h2>Submit a historical backfill (W02)</h2>
          <p>Manual export or synthetic fixture sources with their historical records. Nothing is fetched; a blank value stays Missing with its reason, never 0.</p>
        </div>
        <KindBadge kind="EXECUTABLE" label="Executable: submit a run" />
      </div>
      <div className="card-body stack">
        {offline && <Notice tone="warn">Offline Demo Mode: submitting is disabled (no backend). The fields stay editable so the validation can be checked.</Notice>}
        <div className="form-grid">
          <div className="field">
            <label htmlFor={`${id}-trigger`}>W02 trigger</label>
            <select id={`${id}-trigger`} className="select" value={trigger} onChange={(e) => setTrigger(e.target.value)}>
              {W02_TRIGGERS.map((t) => (
                <option key={t} value={t}>
                  {humanize(t)}
                </option>
              ))}
            </select>
          </div>
          <VariantField id={`${id}-variant`} options={W02_VARIANTS} value={variant} onChange={setVariant} testId="w02-variant" />
          <TextField id={`${id}-ds`} label="Demand window start (UTC)" value={demandStart} onChange={setDemandStart} testId="w02-demand-start" />
          <TextField id={`${id}-de`} label="Demand window end (UTC)" value={demandEnd} onChange={setDemandEnd} testId="w02-demand-end" />
          <TextField id={`${id}-cs`} label="Content window start (UTC, optional)" value={contentStart} onChange={setContentStart} />
          <TextField id={`${id}-ce`} label="Content window end (UTC, optional)" value={contentEnd} onChange={setContentEnd} />
        </div>
        <RowEditor title="Sources (manual export or synthetic fixture only)" noun="Source" fields={SOURCE_FIELDS} rows={sources} onChange={setSources} makeRow={sourceRow} max={20} min={1} testId="w02-sources" />
        <RowEditor title="Historical records" noun="Record" fields={RECORD_FIELDS} rows={records} onChange={setRecords} makeRow={recordRow} max={300} testId="w02-records" />
        <TextField id={`${id}-note`} label="Note (optional; treated as data)" value={note} onChange={setNote} maxLength={500} />
        <FormErrors errors={errors} testId="w02-form-errors" />
        <RequesterNotice actorId={actorId} />
        <div className="btn-row">
          <button type="button" className="btn btn-primary" disabled={offline || s.busy || errors.length > 0} onClick={() => s.submit(backfillBody(draft))} data-testid="w02-submit">
            <Icon name="database" size={14} /> {s.busy ? "Submitting…" : "Submit backfill (W02)"}
          </button>
        </div>
        {s.error && <Notice tone="bad">{s.error}</Notice>}
        {s.result && <Outcome result={s.result} testId="w02-result" />}
      </div>
    </section>
  );
}

export function SignalsForm({ brandId, offline, actorId, onDone }: FormProps) {
  const id = useId();
  const [trigger, setTrigger] = useState<string>("manual_observation");
  const [variant, setVariant] = useState("");
  const [sources, setSources] = useState<Row[]>([sourceRow(0)]);
  const [signals, setSignals] = useState<Row[]>([{ ...signalRow(0), topic: "synthetic sample topic", claim: "synthetic sample claim" }]);
  const [note, setNote] = useState("");
  const s = useSubmit(researchApi.submitSignals, onDone);
  const draft = { brandId, trigger, variant, sources, signals, note };
  const errors = signalsErrors(draft);
  return (
    <section className="card" data-testid="w03-form">
      <div className="card-head">
        <div>
          <h2>Submit observed signals (W03)</h2>
          <p>
            Candidate signals from manual or synthetic sources. A claim is untrusted until verified; conflicting evidence is held and unverified signals stay pending evidence.
            Nothing is dispatched.
          </p>
        </div>
        <KindBadge kind="EXECUTABLE" label="Executable: submit a run" />
      </div>
      <div className="card-body stack">
        {offline && <Notice tone="warn">Offline Demo Mode: submitting is disabled (no backend). The fields stay editable so the validation can be checked.</Notice>}
        <div className="form-grid">
          <div className="field">
            <label htmlFor={`${id}-trigger`}>W03 trigger</label>
            <select id={`${id}-trigger`} className="select" value={trigger} onChange={(e) => setTrigger(e.target.value)}>
              {W03_TRIGGERS.map((t) => (
                <option key={t} value={t}>
                  {humanize(t)}
                </option>
              ))}
            </select>
          </div>
          <VariantField id={`${id}-variant`} options={W03_VARIANTS} value={variant} onChange={setVariant} testId="w03-variant" />
        </div>
        <RowEditor title="Sources (manual export or synthetic fixture only)" noun="Signal source" fields={SOURCE_FIELDS} rows={sources} onChange={setSources} makeRow={sourceRow} max={20} min={1} testId="w03-sources" />
        <RowEditor title="Candidate signals (one evidence item each in this editor)" noun="Signal" fields={SIGNAL_FIELDS} rows={signals} onChange={setSignals} makeRow={signalRow} max={50} testId="w03-signals" />
        <TextField id={`${id}-note`} label="Signals note (optional; treated as data)" value={note} onChange={setNote} maxLength={500} />
        <FormErrors errors={errors} testId="w03-form-errors" />
        <RequesterNotice actorId={actorId} />
        <div className="btn-row">
          <button type="button" className="btn btn-primary" disabled={offline || s.busy || errors.length > 0} onClick={() => s.submit(signalsBody(draft))} data-testid="w03-submit">
            <Icon name="search" size={14} /> {s.busy ? "Submitting…" : "Submit signals (W03)"}
          </button>
        </div>
        {s.error && <Notice tone="bad">{s.error}</Notice>}
        {s.result && <Outcome result={s.result} testId="w03-result" />}
      </div>
    </section>
  );
}
