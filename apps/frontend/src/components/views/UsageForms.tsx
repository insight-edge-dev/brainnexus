"use client";

/**
 * W29 usage line + W29 run submission (/usage) and the W30 synthetic credit run (/credits). Client validation mirrors
 * the backend request models and router refusals (TRACE_REQUIRED, SYNTHETIC_REQUIRED, REAL_SPEND_DENIED: a
 * non-synthetic line needs an explicit zero quantity because the real spend cap is 0). Nothing here charges, bills,
 * tops up or activates anything; W30 moves synthetic test credits only and every run waits for a named human. A fresh
 * Idempotency-Key per submission. Offline the fields stay editable so validation can be checked; submit is disabled.
 */
import { useEffect, useId, useState } from "react";
import type { CreditRunResult, UsageRecordOut, UsageRunResult, UsageStoredSizeOut } from "../../contracts/generated";
import {
  CREDIT_TRIGGERS,
  OP_FIELDS,
  PRICE_FIELDS,
  USAGE_FORM_SOURCES,
  USAGE_OUTCOMES,
  USAGE_RUN_TRIGGERS,
  WEIGHT_FIELDS,
  creditRunBody,
  creditRunErrors,
  opRow,
  priceRow,
  usageApi,
  usageRecordBody,
  usageRecordErrors,
  usageRunBody,
  usageRunErrors,
  usageWriteApi,
  weightRow,
} from "../../lib/usage-client";
import { formatUtc, humanize } from "../../lib/format";
import { bytesText } from "../../lib/media-library-client";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { Notice } from "../ui/primitives";
import { RowEditor, type Row } from "../forms/RowEditor";
import { FormErrors, RequesterNotice, SubmissionOutcome, errText, newKey } from "../forms/shared";

interface FormProps {
  brandId: string;
  offline: boolean;
  actorId: string | null;
  onDone: () => void;
}

const OFFLINE = "Offline Demo Mode: nothing can be sent. The fields stay editable so the validation can be checked.";

function Field({ id, label, value, onChange, maxLength = 120, testId }: { id: string; label: string; value: string; onChange: (v: string) => void; maxLength?: number; testId?: string }) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input id={id} className="input" maxLength={maxLength} value={value} onChange={(e) => onChange(e.target.value)} data-testid={testId} />
    </div>
  );
}

function Select({ id, label, value, options, onChange, testId }: { id: string; label: string; value: string; options: readonly string[]; onChange: (v: string) => void; testId?: string }) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <select id={id} className="select" value={value} onChange={(e) => onChange(e.target.value)} data-testid={testId}>
        {options.map((o) => (
          <option key={o} value={o}>
            {o}
          </option>
        ))}
      </select>
    </div>
  );
}

function useSubmit<B, R>(call: (body: B, key: string) => Promise<R>, onDone: () => void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<R | null>(null);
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

export function UsageRecordForm({ brandId, offline, onDone }: FormProps) {
  const id = useId();
  const [providerId, setProviderId] = useState("mock-llm");
  const [requestId, setRequestId] = useState("req-synthetic-1");
  const [lineId, setLineId] = useState("tokens");
  const [meter, setMeter] = useState("input_tokens");
  const [unit, setUnit] = useState("token");
  const [quantity, setQuantity] = useState("100");
  const [outcome, setOutcome] = useState<string>("SUCCEEDED");
  const [taskId, setTaskId] = useState("task-synthetic-1");
  const [executionId, setExecutionId] = useState("");
  const [roleId, setRoleId] = useState("");
  const [capabilityId, setCapabilityId] = useState("");
  const [source, setSource] = useState<string>("SYNTHETIC");
  const [synthetic, setSynthetic] = useState(true);
  const [occurredAt, setOccurredAt] = useState("2026-12-18T09:00:00.000Z");
  const s = useSubmit(usageWriteApi.submitUsageRecord, onDone);
  const draft = { brandId, providerId, requestId, lineId, meter, unit, quantity, outcome, taskId, executionId, roleId, capabilityId, source, synthetic, occurredAt };
  const errors = usageRecordErrors(draft);
  const r: UsageRecordOut | null = s.result;
  return (
    <section className="card" data-testid="w29-record-form">
      <div className="card-head">
        <div>
          <h2>
            Record made-up usage for a test <SyntheticLabel />
          </h2>
          <p>Supplied usage evidence only: nothing is fetched from a provider. A blank quantity is Unknown, never 0. A non-synthetic line is refused unless its quantity is exactly 0 (the real spend cap is 0).</p>
        </div>
      </div>
      <div className="card-body stack">
        {offline && <Notice tone="warn">{OFFLINE}</Notice>}
        <div className="form-grid">
          <Field id={`${id}-prov`} label="Provider id" value={providerId} onChange={setProviderId} />
          <Field id={`${id}-req`} label="Request id" value={requestId} onChange={setRequestId} />
          <Field id={`${id}-line`} label="Line id" value={lineId} onChange={setLineId} />
          <Field id={`${id}-meter`} label="Meter" value={meter} onChange={setMeter} />
          <Field id={`${id}-unit`} label="Unit" value={unit} onChange={setUnit} />
          <Field id={`${id}-qty`} label="Quantity (blank = Unknown)" value={quantity} onChange={setQuantity} maxLength={26} testId="w29-form-quantity" />
          <Select id={`${id}-out`} label="Outcome" value={outcome} options={USAGE_OUTCOMES} onChange={setOutcome} />
          <Select id={`${id}-src`} label="Source" value={source} options={USAGE_FORM_SOURCES} onChange={setSource} testId="w29-form-source" />
          <Field id={`${id}-task`} label="Task id (trace)" value={taskId} onChange={setTaskId} testId="w29-form-task" />
          <Field id={`${id}-exec`} label="Execution id (trace)" value={executionId} onChange={setExecutionId} />
          <Field id={`${id}-role`} label="Role id (optional)" value={roleId} onChange={setRoleId} />
          <Field id={`${id}-cap`} label="Capability id (optional)" value={capabilityId} onChange={setCapabilityId} />
          <Field id={`${id}-at`} label="Occurred at (UTC)" value={occurredAt} onChange={setOccurredAt} maxLength={24} />
          <div className="field">
            <label htmlFor={`${id}-syn`}>
              <input id={`${id}-syn`} type="checkbox" checked={synthetic} onChange={(e) => setSynthetic(e.target.checked)} data-testid="w29-form-synthetic" /> Synthetic line
            </label>
          </div>
        </div>
        <FormErrors errors={errors} testId="w29-record-form-errors" />
        <div className="btn-row">
          <button type="button" className="btn btn-primary" disabled={offline || s.busy || errors.length > 0} onClick={() => s.submit(usageRecordBody(draft))} data-testid="w29-record-submit">
            <Icon name="activity" size={14} /> {s.busy ? "Recording…" : "Record usage line"}
          </button>
        </div>
        {s.error && <Notice tone="bad">{s.error}</Notice>}
        {r && (
          <div role="status" data-testid="w29-record-result" data-synthetic={String(r.synthetic)} data-duplicate={String(Boolean(r.duplicate))}>
            <Notice tone="ok">
              Usage line <code>{r.usage_record_id}</code> {r.duplicate ? "was already recorded (duplicate ignored)" : "recorded"}: quantity {r.quantity === "UNKNOWN" ? "Unknown" : r.quantity} {r.unit},{" "}
              {r.synthetic ? "synthetic" : "recorded export"}. Nothing was reserved, paid or billed.
            </Notice>
          </div>
        )}
      </div>
    </section>
  );
}

/** The first moment of this month (UTC), or of a later one. */
function monthStart(later: number): string {
  const now = new Date();
  return new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() + later, 1)).toISOString();
}

/** What each brand of the client stores now, as the server measures it; the run measures it again itself. */
function StoredSizes() {
  const [sizes, setSizes] = useState<UsageStoredSizeOut | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let on = true;
    usageApi.storedSizes().then(
      (x) => on && setSizes(x),
      (e) => on && setError(errText(e)),
    );
    return () => {
      on = false;
    };
  }, []);
  if (error) return <Notice tone="warn">{error}</Notice>;
  if (!sizes) return <p className="small muted">Measuring what each brand stores…</p>;
  if (!sizes.total_bytes) return <p className="small muted" data-testid="w29-stored-empty">No brand of this client stores a file, so there is nothing to share a cost by.</p>;
  return (
    <div className="table-wrap">
      <table data-testid="w29-stored">
        <caption>What each brand stores now ({formatUtc(sizes.measured_at)}). The run measures it again.</caption>
        <thead>
          <tr>
            <th scope="col">Brand</th>
            <th scope="col" className="num">Files</th>
            <th scope="col" className="num">Stored</th>
            <th scope="col" className="num">Share</th>
          </tr>
        </thead>
        <tbody>
          {sizes.brands.map((b) => (
            <tr key={b.brand_id} data-testid="w29-stored-row">
              <th scope="row">{b.brand_name}</th>
              <td className="num">{b.files}</td>
              <td className="num">{bytesText(b.bytes)}</td>
              <td className="num">{b.share_percent === null ? "—" : `${b.share_percent}%`}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** `forClient`: a platform administrator starts the run for this client; the page names client and brand before it starts. */
export function UsageRunForm({ brandId, offline, actorId, onDone, forClient }: FormProps & { forClient?: { tenantId: string; client: string; brand: string } }) {
  const id = useId();
  const [trigger, setTrigger] = useState<string>("authorized_request");
  const [start, setStart] = useState(() => monthStart(0));
  const [end, setEnd] = useState(() => monthStart(1));
  const [traceTaskId, setTraceTaskId] = useState("");
  const [traceExecutionId, setTraceExecutionId] = useState("");
  const [weights, setWeights] = useState<Row[]>([]);
  const [storedSize, setStoredSize] = useState(false);
  const s = useSubmit(forClient ? usageWriteApi.submitUsageRunFor(forClient.tenantId) : usageWriteApi.submitUsageRun, onDone);
  const draft = { brandId, trigger, start, end, traceTaskId, traceExecutionId, weights, storedSize };
  const errors = usageRunErrors(draft);
  const r: UsageRunResult | null = s.result;
  return (
    <section className="card" data-testid="w29-run-form">
      <div className="card-head">
        <div>
          <h2>Count the use and what it cost</h2>
          <p>Captures the lines of the window, applies supplied rate-card versions and FX, allocates shared usage and reconciles invoices. Nothing is reserved, paid or committed; the run waits for a named human.</p>
        </div>
      </div>
      <div className="card-body stack">
        {offline && <Notice tone="warn">{OFFLINE}</Notice>}
        {forClient && (
          <p style={{ margin: 0 }} data-testid="w29-for-client">
            For the brand <strong>{forClient.brand}</strong> of the client <strong>{forClient.client}</strong>. The result stays in the records of this client, says that you started it, and another person approves it.
          </p>
        )}
        <div className="form-grid">
          <Select id={`${id}-trig`} label="Reason of the run" value={trigger} options={USAGE_RUN_TRIGGERS} onChange={setTrigger} />
          <Field id={`${id}-ps`} label="Period start (UTC)" value={start} onChange={setStart} maxLength={24} />
          <Field id={`${id}-pe`} label="Period end (UTC)" value={end} onChange={setEnd} maxLength={24} />
          <Field id={`${id}-tt`} label="Trace task id (optional)" value={traceTaskId} onChange={setTraceTaskId} />
          <Field id={`${id}-te`} label="Trace execution id (optional)" value={traceExecutionId} onChange={setTraceExecutionId} maxLength={64} />
        </div>
        <label className="row small" style={{ gap: "0.35rem" }}>
          <input type="checkbox" checked={storedSize} disabled={offline} onChange={(e) => setStoredSize(e.target.checked)} data-testid="w29-stored-size" /> Share the common cost by what each brand stores
        </label>
        {storedSize && forClient ? (
          <p className="small muted" style={{ margin: 0 }} data-testid="w29-stored-later">The server measures what each brand of {forClient.client} stores when the run starts. The result shows the share of {forClient.brand} only.</p>
        ) : storedSize ? (
          <StoredSizes />
        ) : (
          <RowEditor title="Shared-usage allocation basis (optional)" noun="Weight" fields={WEIGHT_FIELDS} rows={weights} onChange={setWeights} makeRow={weightRow} max={20} testId="w29-weights" />
        )}
        <FormErrors errors={errors} testId="w29-run-form-errors" />
        <RequesterNotice actorId={actorId} />
        <div className="btn-row">
          <button type="button" className="btn btn-primary" disabled={offline || s.busy || errors.length > 0} onClick={() => s.submit(usageRunBody(draft))} data-testid="w29-run-submit">
            <Icon name="activity" size={14} /> {s.busy ? "Submitting…" : "Add up the usage"}
          </button>
        </div>
        {s.error && <Notice tone="bad">{s.error}</Notice>}
        {r && (
          <SubmissionOutcome run={{ ...r, approval_id: r.approval_id ?? null }} actorId={actorId} testId="w29-run-result" what="whether this cost DNA run is accepted (nothing is committed)">
            <p className="muted">Total {r.total_inr === "UNKNOWN" || r.total_inr == null ? "Unknown" : `₹${r.total_inr}`} · spend committed: no.</p>
          </SubmissionOutcome>
        )}
      </div>
    </section>
  );
}

export function CreditRunForm({ brandId, offline, actorId, onDone }: FormProps) {
  const id = useId();
  const [trigger, setTrigger] = useState<string>("authorized_request");
  const [operations, setOperations] = useState<Row[]>([opRow(0)]);
  const [prices, setPrices] = useState<Row[]>([]);
  const [note, setNote] = useState("");
  const s = useSubmit(usageWriteApi.submitCreditRun, onDone);
  const draft = { brandId, trigger, operations, prices, note };
  const errors = creditRunErrors(draft);
  const r: CreditRunResult | null = s.result;
  return (
    <section className="card" data-testid="w30-run-form">
      <div className="card-head">
        <div>
          <h2>
            Test credits: book and settle <SyntheticLabel />
          </h2>
          <p>
            Grant (founder only), reserve, settle or release synthetic test credits and propose price-book entries. Test credits are not money; no price takes effect
            automatically and the run waits for an independent pricing review.
          </p>
        </div>
      </div>
      <div className="card-body stack">
        {offline && <Notice tone="warn">{OFFLINE}</Notice>}
        <div className="form-grid">
          <Select id={`${id}-trig`} label="Reason of the run" value={trigger} options={CREDIT_TRIGGERS} onChange={setTrigger} />
        </div>
        <RowEditor title="Synthetic credit operations" noun="Operation" fields={OP_FIELDS} rows={operations} onChange={setOperations} makeRow={opRow} max={20} testId="w30-operations" />
        <RowEditor title="Proposed price-book entries (synthetic or pending owner)" noun="Price entry" fields={PRICE_FIELDS} rows={prices} onChange={setPrices} makeRow={priceRow} max={10} testId="w30-prices" />
        <Field id={`${id}-note`} label="Credit run note (optional; treated as data)" value={note} onChange={setNote} maxLength={500} />
        <FormErrors errors={errors} testId="w30-run-form-errors" />
        <RequesterNotice actorId={actorId} />
        <div className="btn-row">
          <button type="button" className="btn btn-primary" disabled={offline || s.busy || errors.length > 0} onClick={() => s.submit(creditRunBody(draft))} data-testid="w30-run-submit">
            <Icon name="receipt" size={14} /> {s.busy ? "Submitting…" : "Submit the test credit run"}
          </button>
        </div>
        {s.error && <Notice tone="bad">{s.error}</Notice>}
        {r && (
          <SubmissionOutcome run={{ ...r, approval_id: r.approval_id ?? null }} actorId={actorId} testId="w30-run-result" what="the pricing review of this synthetic credit run">
            <p className="muted">
              {(r.ledger_results ?? []).length} ledger result(s) · reconciliation {r.reconciliation_state ? humanize(r.reconciliation_state) : "not run"}. Synthetic test credits only.
            </p>
          </SubmissionOutcome>
        )}
      </div>
    </section>
  );
}
