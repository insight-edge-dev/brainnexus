"use client";

/**
 * Final mission FM-6: W29 supplied-evidence forms on /usage — rate-card version, FX record (to INR) and provider invoice
 * entry. Each submit is one POST with a fresh Idempotency-Key and shows exactly what the backend stored (or that it was
 * a duplicate). Disabled with the reason offline or when this principal lacks the writer role (publisher/brand_editor);
 * the backend still authorizes. Nothing is fetched from a provider, reserved, paid or committed.
 */
import { useId, useState, type FormEvent } from "react";
import type { ApiMode } from "../../lib/mode";
import {
  fxBody,
  fxErrors,
  invoiceBody,
  invoiceErrors,
  rateBody,
  rateErrors,
  usageEvidenceApi,
  type FxDraft,
  type InvoiceDraft,
  type RateDraft,
} from "../../lib/usage-evidence";
import { ROLE_REQUIREMENTS, roleBlock } from "../../lib/roles";
import { SyntheticLabel } from "../SyntheticLabel";
import { Notice } from "../ui/primitives";
import { FormErrors, errText, newKey, useActorRoles } from "../forms/shared";

type Field<D> = { key: keyof D; label: string; options?: readonly string[]; check?: boolean; hint?: string };

function EvidenceForm<D extends object, R>({
  title,
  intro,
  testId,
  initial,
  fields,
  errorsOf,
  send,
  describe,
  blocked,
}: {
  title: string;
  intro: string;
  testId: string;
  initial: D;
  fields: Field<D>[];
  errorsOf: (d: D) => string[];
  send: (d: D, key: string) => Promise<R>;
  describe: (r: R) => string;
  blocked: string | null;
}) {
  const id = useId();
  const [d, setD] = useState<D>(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const errors = errorsOf(d);
  async function submit(ev: FormEvent) {
    ev.preventDefault();
    if (errors.length || blocked) return;
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      setDone(describe(await send(d, newKey())));
    } catch (x) {
      setError(errText(x));
    } finally {
      setBusy(false);
    }
  }
  const rec = d as Record<keyof D, unknown>;
  return (
    <section className="card" data-testid={testId}>
      <div className="card-head">
        <div>
          <h2>
            {title} <SyntheticLabel />
          </h2>
          <p>{intro}</p>
        </div>
      </div>
      <form className="card-body stack" onSubmit={submit}>
        <div className="grid grid-2">
          {fields.map((f) => {
            const fid = `${id}-${String(f.key)}`;
            const set = (v: unknown) => setD((x) => ({ ...x, [f.key]: v }));
            if (f.check)
              return (
                <label key={fid} className="row">
                  <input type="checkbox" checked={rec[f.key] === true} onChange={(e) => set(e.target.checked)} data-testid={`${testId}-${String(f.key)}`} /> {f.label}
                </label>
              );
            return (
              <div className="field" key={fid}>
                <label htmlFor={fid}>{f.label}</label>
                {f.options ? (
                  <select id={fid} className="select" value={String(rec[f.key])} onChange={(e) => set(e.target.value)} data-testid={`${testId}-${String(f.key)}`}>
                    {f.options.map((o) => (
                      <option key={o} value={o}>
                        {o}
                      </option>
                    ))}
                  </select>
                ) : (
                  <input id={fid} className="input" maxLength={300} value={String(rec[f.key])} placeholder={f.hint} onChange={(e) => set(e.target.value)} data-testid={`${testId}-${String(f.key)}`} />
                )}
              </div>
            );
          })}
        </div>
        <FormErrors errors={errors} testId={`${testId}-errors`} />
        <div className="btn-row">
          <button type="submit" className="btn btn-primary" disabled={busy || errors.length > 0 || blocked !== null} data-testid={`${testId}-submit`}>
            {busy ? "Recording…" : "Record evidence"}
          </button>
        </div>
        {blocked && (
          <p className="muted small" data-testid={`${testId}-block`}>
            {blocked}
          </p>
        )}
        {error && <Notice tone="bad">{error}</Notice>}
        {done && (
          <Notice tone="ok">
            <span role="status" data-testid={`${testId}-done`}>
              {done}
            </span>
          </Notice>
        )}
      </form>
    </section>
  );
}

const RATE0: RateDraft = { rateCardId: "rc-synthetic-1", providerId: "mock-llm", meter: "input_tokens", unit: "token", version: "1", rate: "0.000001", currency: "USD", effectiveFrom: "2026-12-01T00:00:00.000Z", source: "SYNTHETIC", sourceRef: "synthetic fixture", synthetic: true };
const FX0: FxDraft = { fromCurrency: "USD", rate: "", asOf: "2026-12-01T00:00:00.000Z", source: "SYNTHETIC", sourceRef: "synthetic fixture", synthetic: true };
const INV0: InvoiceDraft = { providerId: "mock-llm", invoiceId: "inv-synthetic-1", lineId: "line-1", meter: "input_tokens", quantity: "", amount: "", currency: "USD", periodStart: "2026-12-01T00:00:00.000Z", periodEnd: "2026-12-31T23:59:59.000Z", revision: "1", source: "SYNTHETIC", synthetic: true };

export function UsageEvidenceForms({ mode }: { mode: ApiMode }) {
  const offline = mode === "offline-demo";
  const roles = useActorRoles(mode);
  const blocked = offline ? "Offline Demo Mode: submitting is disabled (no backend). The fields stay editable so the validation can be checked." : roleBlock(roles, ROLE_REQUIREMENTS.usageEvidence);
  const dup = (d?: boolean) => (d ? " (duplicate: the identical record already existed; nothing new stored)" : "");
  return (
    <>
      <EvidenceForm
        title="Record a rate-card version (W29)"
        intro="A supplied price for one provider meter. Versions are append-only: a correction is a new version. Without a rate card, cost stays Unknown, never 0."
        testId="w29-rate-form"
        initial={RATE0}
        blocked={blocked}
        errorsOf={rateErrors}
        send={(d, k) => usageEvidenceApi.rateCard(rateBody(d), k)}
        describe={(r) => `Stored rate card ${r.rate_card_id} v${r.version}: ${r.rate_per_unit} ${r.currency} per ${r.unit}${r.synthetic ? " (synthetic)" : ""}${dup(r.duplicate)}.`}
        fields={[
          { key: "rateCardId", label: "Rate card id" },
          { key: "providerId", label: "Provider id" },
          { key: "meter", label: "Meter" },
          { key: "unit", label: "Unit" },
          { key: "version", label: "Version" },
          { key: "rate", label: "Rate per unit" },
          { key: "currency", label: "Currency" },
          { key: "effectiveFrom", label: "Effective from (UTC)" },
          { key: "source", label: "Source", options: ["SYNTHETIC", "RECORDED"] },
          { key: "sourceRef", label: "Source reference" },
          { key: "synthetic", label: "Synthetic", check: true },
        ]}
      />
      <EvidenceForm
        title="Record an FX rate to INR (W29)"
        intro="One currency conversion at one time. A missing FX keeps the converted total Unknown; no rate is ever assumed."
        testId="w29-fx-form"
        initial={FX0}
        blocked={blocked}
        errorsOf={fxErrors}
        send={(d, k) => usageEvidenceApi.fx(fxBody(d), k)}
        describe={(r) => `Stored FX ${r.from_currency}→${r.to_currency} ${r.rate}${r.synthetic ? " (synthetic)" : ""}${dup(r.duplicate)}.`}
        fields={[
          { key: "fromCurrency", label: "From currency" },
          { key: "rate", label: "Rate (INR per unit)", hint: "required, > 0" },
          { key: "asOf", label: "As of (UTC)" },
          { key: "source", label: "Source", options: ["SYNTHETIC", "RECORDED"] },
          { key: "sourceRef", label: "Source reference" },
          { key: "synthetic", label: "Synthetic", check: true },
        ]}
      />
      <EvidenceForm
        title="Record a provider invoice line (W29)"
        intro="A line from a provider invoice export, used for reconciliation. Blank quantity or amount stays Unknown. Nothing is paid."
        testId="w29-invoice-form"
        initial={INV0}
        blocked={blocked}
        errorsOf={invoiceErrors}
        send={(d, k) => usageEvidenceApi.invoice(invoiceBody(d), k)}
        describe={(r) => `Stored invoice ${r.invoice_id} line ${r.line_id} rev ${r.revision}: ${r.quantity} ${r.meter}, ${r.amount} ${r.currency}${r.synthetic ? " (synthetic)" : ""}${dup(r.duplicate)}.`}
        fields={[
          { key: "providerId", label: "Provider id" },
          { key: "invoiceId", label: "Invoice id" },
          { key: "lineId", label: "Line id" },
          { key: "meter", label: "Meter" },
          { key: "quantity", label: "Quantity", hint: "blank = Unknown" },
          { key: "amount", label: "Amount", hint: "blank = Unknown" },
          { key: "currency", label: "Currency" },
          { key: "periodStart", label: "Period start (UTC)" },
          { key: "periodEnd", label: "Period end (UTC)" },
          { key: "revision", label: "Revision" },
          { key: "source", label: "Source", options: ["SYNTHETIC", "RECORDED_EXPORT"] },
          { key: "synthetic", label: "Synthetic", check: true },
        ]}
      />
    </>
  );
}
