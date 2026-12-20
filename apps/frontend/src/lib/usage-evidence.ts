/**
 * Final mission FM-6: W29 supplied evidence — rate-card versions, FX records (to INR) and provider invoice entries
 * (POST /sandbox/v1/usage/rate-cards | fx-records | invoices; Idempotency-Key; writer role publisher/brand_editor).
 * Nothing is fetched from a provider, reserved, paid or committed. Validation mirrors UsageRateCardCreate,
 * UsageFxCreate, UsageInvoiceEntryCreate and the router refusals (SYNTHETIC_REQUIRED, rate > 0, period order);
 * the backend re-validates. A blank optional amount/quantity stays absent (UNKNOWN), never 0.
 */
import type {
  UsageFxCreate,
  UsageFxOut,
  UsageInvoiceEntryCreate,
  UsageInvoiceEntryOut,
  UsageRateCardCreate,
  UsageRateCardOut,
} from "../contracts/generated";
import { sandboxPost } from "./sandbox-client";
import { DECIMAL, TS_MS, USAGE_TEXT } from "./validators";

export const usageEvidenceApi = {
  rateCard: (body: UsageRateCardCreate, key: string) => sandboxPost<UsageRateCardOut>("usage/rate-cards", body, key),
  fx: (body: UsageFxCreate, key: string) => sandboxPost<UsageFxOut>("usage/fx-records", body, key),
  invoice: (body: UsageInvoiceEntryCreate, key: string) => sandboxPost<UsageInvoiceEntryOut>("usage/invoices", body, key),
};

const CCY = /^[A-Z]{3}$/;
const SIGNED_AMOUNT = /^-?\d{1,15}(\.\d{1,6})?$/;

function id(label: string, v: string, e: string[]) {
  if (!USAGE_TEXT.test(v.trim())) e.push(`${label}: 1-120 characters, letters/digits then _ . : / - only.`);
}
function ts(label: string, v: string, e: string[]) {
  if (!TS_MS.test(v.trim()) || Number.isNaN(Date.parse(v.trim()))) e.push(`${label}: UTC timestamp like 2026-12-18T09:00:00.000Z.`);
}
function ref(v: string, e: string[]) {
  const n = v.trim().length;
  if (n < 3 || n > 300) e.push("Source reference: 3-300 characters (where this evidence comes from).");
}
function synth(source: string, synthetic: boolean, e: string[]) {
  if (source === "SYNTHETIC" && !synthetic) e.push("Synthetic evidence is always marked synthetic (SYNTHETIC_REQUIRED).");
}

export interface RateDraft {
  rateCardId: string;
  providerId: string;
  meter: string;
  unit: string;
  version: string;
  rate: string;
  currency: string;
  effectiveFrom: string;
  source: "RECORDED" | "SYNTHETIC";
  sourceRef: string;
  synthetic: boolean;
}

export function rateErrors(d: RateDraft): string[] {
  const e: string[] = [];
  id("Rate card id", d.rateCardId, e);
  id("Provider id", d.providerId, e);
  id("Meter", d.meter, e);
  id("Unit", d.unit, e);
  const v = Number(d.version);
  if (!/^\d+$/.test(d.version.trim()) || v < 1 || v > 100000) e.push("Version: a whole number 1-100000.");
  if (!DECIMAL.test(d.rate.trim())) e.push("Rate per unit: a non-negative decimal (up to 9 decimals).");
  if (!CCY.test(d.currency.trim())) e.push("Currency: three capital letters (ISO 4217).");
  ts("Effective from", d.effectiveFrom, e);
  ref(d.sourceRef, e);
  synth(d.source, d.synthetic, e);
  return e;
}

export function rateBody(d: RateDraft): UsageRateCardCreate {
  return {
    rate_card_id: d.rateCardId.trim(),
    provider_id: d.providerId.trim(),
    meter: d.meter.trim(),
    unit: d.unit.trim(),
    version: Number(d.version),
    rate_per_unit: d.rate.trim(),
    currency: d.currency.trim(),
    effective_from: d.effectiveFrom.trim(),
    source: d.source,
    source_ref: d.sourceRef.trim(),
    synthetic: d.synthetic,
  };
}

export interface FxDraft {
  fromCurrency: string;
  rate: string;
  asOf: string;
  source: "RECORDED" | "SYNTHETIC";
  sourceRef: string;
  synthetic: boolean;
}

export function fxErrors(d: FxDraft): string[] {
  const e: string[] = [];
  if (!CCY.test(d.fromCurrency.trim())) e.push("From currency: three capital letters (converted to INR).");
  if (!DECIMAL.test(d.rate.trim()) || Number(d.rate) <= 0) e.push("Rate: a decimal greater than 0.");
  ts("As of", d.asOf, e);
  ref(d.sourceRef, e);
  synth(d.source, d.synthetic, e);
  return e;
}

export function fxBody(d: FxDraft): UsageFxCreate {
  return { from_currency: d.fromCurrency.trim(), rate: d.rate.trim(), as_of: d.asOf.trim(), source: d.source, source_ref: d.sourceRef.trim(), synthetic: d.synthetic };
}

export interface InvoiceDraft {
  providerId: string;
  invoiceId: string;
  lineId: string;
  meter: string;
  quantity: string;
  amount: string;
  currency: string;
  periodStart: string;
  periodEnd: string;
  revision: string;
  source: "RECORDED_EXPORT" | "SYNTHETIC";
  synthetic: boolean;
}

export function invoiceErrors(d: InvoiceDraft): string[] {
  const e: string[] = [];
  id("Provider id", d.providerId, e);
  id("Invoice id", d.invoiceId, e);
  id("Line id", d.lineId, e);
  id("Meter", d.meter, e);
  if (d.quantity.trim() && !DECIMAL.test(d.quantity.trim())) e.push("Quantity: a non-negative decimal, or blank for Unknown.");
  if (d.amount.trim() && !SIGNED_AMOUNT.test(d.amount.trim())) e.push("Amount: a decimal (credits may be negative), or blank for Unknown.");
  if (!CCY.test(d.currency.trim())) e.push("Currency: three capital letters (ISO 4217).");
  ts("Period start", d.periodStart, e);
  ts("Period end", d.periodEnd, e);
  if (TS_MS.test(d.periodStart.trim()) && TS_MS.test(d.periodEnd.trim()) && Date.parse(d.periodEnd) <= Date.parse(d.periodStart)) {
    e.push("Period end must be after period start.");
  }
  const r = Number(d.revision);
  if (!/^\d+$/.test(d.revision.trim()) || r < 1 || r > 1000) e.push("Revision: a whole number 1-1000 (a correction is a new revision).");
  synth(d.source, d.synthetic, e);
  return e;
}

export function invoiceBody(d: InvoiceDraft): UsageInvoiceEntryCreate {
  return {
    provider_id: d.providerId.trim(),
    invoice_id: d.invoiceId.trim(),
    line_id: d.lineId.trim(),
    meter: d.meter.trim(),
    quantity: d.quantity.trim() || null,
    amount: d.amount.trim() || null,
    currency: d.currency.trim(),
    period_start: d.periodStart.trim(),
    period_end: d.periodEnd.trim(),
    revision: Number(d.revision),
    source: d.source,
    synthetic: d.synthetic,
  };
}
