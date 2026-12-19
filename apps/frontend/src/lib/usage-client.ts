/**
 * Thin read-only client for the W29 usage metering (/sandbox/v1/usage) and W30 credit ledger
 * (/sandbox/v1/credits) consoles. Every call goes through the same-origin BFF proxy via sandboxGet, so
 * the response passes the same snake_case/UTC wire check as every other console resource.
 *
 * Read-only on purpose: this console has no charge, bill, top-up, activate, approve or resolve control.
 * The backend endpoints only record synthetic or supplied evidence; this client does not even submit that.
 */
import type {
  CreditLedgerOut,
  CreditPriceBookOut,
  CreditReconciliationOut,
  CreditRunList,
  CreditWalletOut,
  UsageRateCardList,
  UsageRecordList,
  UsageRunList,
} from "../contracts/generated";
import { sandboxGet } from "./sandbox-client";

/**
 * GET /sandbox/v1/usage/controls has no response_model in the backend, so the generated contract has no
 * type for it. This mirrors the backend dict (usage_router.controls) field by field; every field is
 * optional so an absent field renders nothing instead of a guessed value.
 */
export interface UsageControls {
  outcomes?: string[];
  sources?: string[];
  rate_sources?: string[];
  target_currency?: string;
  unknown?: string;
  real_spend_cap_microcredits?: number;
  billing_owner_role?: string;
  gates?: string[];
  exceptions?: string;
  note?: string;
  synthetic?: boolean;
}

/** One credit reservation as the backend's reservation_fact() returns it (typed loosely in the contract). */
export interface CreditReservationRow {
  reservation_id?: string;
  idempotency_key?: string;
  amount_microcredits?: number;
  state?: string;
  settled_microcredits?: number | null;
  release_reason?: string | null;
  spend_reservation_id?: string | null;
  usage_record_id?: string | null;
  created_at?: string | null;
  closed_at?: string | null;
  synthetic?: boolean;
}

/** The sentinel the backend uses for an unknown quantity, rate, FX or total (usage_meter.UNKNOWN). */
export const UNKNOWN = "UNKNOWN";

function brandQuery(brandId: string): string {
  return new URLSearchParams({ brand_id: brandId }).toString();
}

export const usageApi = {
  // W29 usage metering and cost DNA
  usageControls: () => sandboxGet<UsageControls>("usage/controls"),
  usageRecords: (brandId: string) => sandboxGet<UsageRecordList>(`usage/records?${brandQuery(brandId)}`),
  usageRateCards: () => sandboxGet<UsageRateCardList>("usage/rate-cards"),
  usageRuns: (brandId: string) => sandboxGet<UsageRunList>(`usage/runs?${brandQuery(brandId)}`),
  // W30 credit ledger (synthetic test credits only)
  creditWallet: (brandId: string) => sandboxGet<CreditWalletOut>(`credits/wallet?${brandQuery(brandId)}`),
  creditLedger: (brandId: string) => sandboxGet<CreditLedgerOut>(`credits/ledger?${brandQuery(brandId)}`),
  creditReconciliation: (brandId: string) => sandboxGet<CreditReconciliationOut>(`credits/reconciliation?${brandQuery(brandId)}`),
  creditPriceBook: (brandId: string) => sandboxGet<CreditPriceBookOut>(`credits/price-book?${brandQuery(brandId)}`),
  creditRuns: (brandId: string) => sandboxGet<CreditRunList>(`credits/runs?${brandQuery(brandId)}`),
};

// ---- Batch 5 lane D: W29 usage line / W29 run / W30 synthetic credit run submission (mirror UsageRecordCreate,
// UsageRunCreate, CreditRunCreate and the router refusals; the backend re-validates). Nothing here charges,
// bills, tops up or activates anything: W30 moves synthetic test credits only and every run waits for a human.
import type { CreditRunCreate, CreditRunResult, UsageRecordCreate, UsageRecordOut, UsageRunCreate, UsageRunResult } from "../contracts/generated";
import type { Row } from "../components/forms/RowEditor";
import { sandboxPost } from "./sandbox-client";
import { DECIMAL, OP_KEY, RowCheck, UNIT_KEY, USAGE_TEXT, WEIGHT, isTs, noteErrors, str, windowErrors } from "./validators";

export const usageWriteApi = {
  submitUsageRecord: (body: UsageRecordCreate, idempotencyKey: string) => sandboxPost<UsageRecordOut>("usage/records", body, idempotencyKey),
  submitUsageRun: (body: UsageRunCreate, idempotencyKey: string) => sandboxPost<UsageRunResult>("usage/runs", body, idempotencyKey),
  submitCreditRun: (body: CreditRunCreate, idempotencyKey: string) => sandboxPost<CreditRunResult>("credits/runs", body, idempotencyKey),
};

export const USAGE_OUTCOMES = ["SUCCEEDED", "FAILED", "INCOMPLETE"] as const;
/** MOCK_GATEWAY needs a gateway spend reservation and is not offered; supplied lines are synthetic or a recorded export. */
export const USAGE_FORM_SOURCES = ["SYNTHETIC", "RECORDED_EXPORT"] as const;

export interface UsageRecordDraft {
  brandId: string;
  providerId: string;
  requestId: string;
  lineId: string;
  meter: string;
  unit: string;
  quantity: string;
  outcome: string;
  taskId: string;
  executionId: string;
  roleId: string;
  capabilityId: string;
  source: string;
  synthetic: boolean;
  occurredAt: string;
}

export function usageRecordErrors(d: UsageRecordDraft): string[] {
  const out: string[] = [];
  const text = (label: string, v: string, required = true) => {
    if (!v.trim()) {
      if (required) out.push(`${label} is required`);
    } else if (!USAGE_TEXT.test(v.trim())) out.push(`${label} has an invalid format`);
  };
  text("Provider id", d.providerId);
  text("Request id", d.requestId);
  text("Line id", d.lineId);
  text("Meter", d.meter);
  text("Unit", d.unit);
  text("Task id", d.taskId, false);
  text("Execution id", d.executionId, false);
  text("Role id", d.roleId, false);
  text("Capability id", d.capabilityId, false);
  if (d.quantity.trim() && !DECIMAL.test(d.quantity.trim())) out.push("Quantity: a non-negative decimal (leave blank when unknown; never 0 for unknown)");
  if (!(USAGE_OUTCOMES as readonly string[]).includes(d.outcome)) out.push("Outcome: SUCCEEDED, FAILED or INCOMPLETE");
  if (!(USAGE_FORM_SOURCES as readonly string[]).includes(d.source)) out.push("Source: SYNTHETIC or RECORDED_EXPORT");
  if (!isTs(d.occurredAt.trim())) out.push("Occurred at must be UTC YYYY-MM-DDTHH:MM:SS.mmmZ");
  // TRACE_REQUIRED
  if (!d.taskId.trim() && !d.executionId.trim()) out.push("A usage line must trace to a task id or an execution id (TRACE_REQUIRED)");
  // SYNTHETIC_REQUIRED
  if (d.source !== "RECORDED_EXPORT" && !d.synthetic) out.push("Synthetic usage is always synthetic (SYNTHETIC_REQUIRED)");
  // REAL_SPEND_DENIED: a non-synthetic line must have an explicit zero quantity (spend cap 0)
  if (!d.synthetic) {
    const q = d.quantity.trim();
    if (q === "" || !DECIMAL.test(q) || Number(q) !== 0) out.push("Real (non-synthetic) usage needs an explicit zero quantity: the real spend cap is 0 (REAL_SPEND_DENIED)");
  }
  return out;
}

export function usageRecordBody(d: UsageRecordDraft): UsageRecordCreate {
  const opt = (v: string) => v.trim() || null;
  return {
    brand_id: d.brandId || null,
    provider_id: d.providerId.trim(),
    request_id: d.requestId.trim(),
    line_id: d.lineId.trim(),
    meter: d.meter.trim(),
    unit: d.unit.trim(),
    quantity: opt(d.quantity),
    outcome: d.outcome as UsageRecordCreate["outcome"],
    task_id: opt(d.taskId),
    execution_id: opt(d.executionId),
    role_id: opt(d.roleId),
    capability_id: opt(d.capabilityId),
    source: d.source as UsageRecordCreate["source"],
    synthetic: d.synthetic,
    occurred_at: d.occurredAt.trim(),
  };
}

export const USAGE_RUN_TRIGGERS = ["authorized_request", "scheduled_usage_event"] as const;
export const WEIGHT_FIELDS = [
  { key: "brand_id", label: "Brand id", kind: "text", maxLength: 64 },
  { key: "weight", label: "Weight", kind: "number" },
] as const;
export function weightRow(): Row {
  return { brand_id: "", weight: "1" };
}

export interface UsageRunDraft {
  brandId: string;
  trigger: string;
  start: string;
  end: string;
  traceTaskId: string;
  traceExecutionId: string;
  weights: Row[];
}

export function usageRunErrors(d: UsageRunDraft): string[] {
  const out: string[] = [];
  if (!d.brandId) out.push("No brand in scope");
  if (!(USAGE_RUN_TRIGGERS as readonly string[]).includes(d.trigger)) out.push("Trigger: not a W29 trigger");
  out.push(...windowErrors("Period", d.start, d.end));
  if (d.traceTaskId.trim().length > 120) out.push("Trace task id: at most 120 characters");
  if (d.traceExecutionId.trim().length > 64) out.push("Trace execution id: at most 64 characters");
  if (d.weights.length > 20) out.push("Allocation basis: at most 20 weights");
  d.weights.forEach((r, i) => out.push(...new RowCheck(r, `Weight ${i + 1}`).len("brand_id", "brand id", 1, 64).pattern("weight", "weight", WEIGHT).errors));
  return out;
}

export function usageRunBody(d: UsageRunDraft): UsageRunCreate {
  return {
    brand_id: d.brandId,
    trigger: d.trigger as UsageRunCreate["trigger"],
    period_start: d.start.trim(),
    period_end: d.end.trim(),
    trace_task_id: d.traceTaskId.trim() || null,
    trace_execution_id: d.traceExecutionId.trim() || null,
    allocation_basis: d.weights.map((r) => ({ brand_id: str(r, "brand_id"), weight: str(r, "weight") })),
  };
}

export const CREDIT_TRIGGERS = ["authorized_request", "scheduled_reconciliation", "usage_event", "price_change_request"] as const;
export const CREDIT_OPS = ["grant", "reserve", "settle", "release"] as const;
export const CREDIT_OUTCOMES = ["", "accepted", "declined", "cancelled"] as const;
export const RATE_STATUSES = ["SYNTHETIC", "PENDING_OWNER"] as const;
export const OP_FIELDS = [
  { key: "op", label: "Operation", kind: "select", options: CREDIT_OPS },
  { key: "op_key", label: "Operation key", kind: "text", maxLength: 120 },
  { key: "amount_microcredits", label: "Amount (µcr)", kind: "number", hint: "blank = none" },
  { key: "reservation_op_key", label: "Reservation operation key", kind: "text", maxLength: 120, hint: "settle/release" },
  { key: "outcome", label: "Outcome", kind: "select", options: CREDIT_OUTCOMES },
  { key: "usage_record_id", label: "Usage record id", kind: "text", maxLength: 200, hint: "optional" },
] as const;
/** Supplier cost is deliberately not an input here: it is internal and never part of this console form. */
export const PRICE_FIELDS = [
  { key: "unit_key", label: "Unit key", kind: "text", maxLength: 64 },
  { key: "rate_status", label: "Rate status", kind: "select", options: RATE_STATUSES },
  { key: "rate_microcredits", label: "Synthetic rate (µcr)", kind: "number", hint: "blank for PENDING_OWNER" },
  { key: "effective_from", label: "Effective from (UTC)", kind: "text", maxLength: 24 },
] as const;
export function opRow(i: number): Row {
  return { op: "reserve", op_key: `op-synthetic-${i + 1}`, amount_microcredits: "100", reservation_op_key: "", outcome: "", usage_record_id: "" };
}
export function priceRow(): Row {
  return { unit_key: "sample.unit", rate_status: "PENDING_OWNER", rate_microcredits: "", effective_from: "2099-01-01T00:00:00.000Z" };
}

export interface CreditRunDraft {
  brandId: string;
  trigger: string;
  operations: Row[];
  prices: Row[];
  note: string;
}

const INT = /^\d{1,13}$/;

export function creditRunErrors(d: CreditRunDraft): string[] {
  const out: string[] = [];
  if (!d.brandId) out.push("No brand in scope");
  if (!(CREDIT_TRIGGERS as readonly string[]).includes(d.trigger)) out.push("Trigger: not a W30 trigger");
  if (d.operations.length > 20) out.push("Operations: at most 20");
  if (d.prices.length > 10) out.push("Price changes: at most 10");
  d.operations.forEach((r, i) => {
    const c = new RowCheck(r, `Operation ${i + 1}`).oneOf("op", "operation", CREDIT_OPS).pattern("op_key", "operation key", OP_KEY).pattern("reservation_op_key", "reservation operation key", OP_KEY, false).oneOf("outcome", "outcome", CREDIT_OUTCOMES).len("usage_record_id", "usage record id", 1, 200, false);
    const a = str(r, "amount_microcredits");
    if (a && (!INT.test(a) || Number(a) > 1e12)) c.errors.push(`Operation ${i + 1}: amount must be a whole number of µcr from 0 to 1e12`);
    out.push(...c.errors);
  });
  d.prices.forEach((r, i) => {
    const c = new RowCheck(r, `Price change ${i + 1}`).pattern("unit_key", "unit key", UNIT_KEY).oneOf("rate_status", "rate status", RATE_STATUSES).ts("effective_from", "effective from");
    const rate = str(r, "rate_microcredits");
    if (rate && !INT.test(rate)) c.errors.push(`Price change ${i + 1}: rate must be a whole number of µcr`);
    if (str(r, "rate_status") === "PENDING_OWNER" && rate) c.errors.push(`Price change ${i + 1}: a PENDING_OWNER rate stays blank (left to the owner)`);
    if (str(r, "rate_status") === "SYNTHETIC" && (!rate || Number(rate) <= 0)) c.errors.push(`Price change ${i + 1}: a SYNTHETIC rate is a positive whole number of µcr`);
    out.push(...c.errors);
  });
  if (d.operations.length === 0 && d.prices.length === 0) out.push("Add at least one operation or price change");
  out.push(...noteErrors(d.note));
  return out;
}

export function creditRunBody(d: CreditRunDraft): CreditRunCreate {
  const n = (v: string) => (v ? Number(v) : null);
  return {
    brand_id: d.brandId,
    trigger: d.trigger as CreditRunCreate["trigger"],
    operations: d.operations.map((r) => ({
      op: str(r, "op") as "grant" | "reserve" | "settle" | "release",
      op_key: str(r, "op_key"),
      amount_microcredits: n(str(r, "amount_microcredits")),
      reservation_op_key: str(r, "reservation_op_key") || null,
      outcome: (str(r, "outcome") || null) as "accepted" | "declined" | "cancelled" | null,
      usage_record_id: str(r, "usage_record_id") || null,
    })),
    price_changes: d.prices.map((r) => ({
      unit_key: str(r, "unit_key"),
      rate_status: str(r, "rate_status") as "SYNTHETIC" | "PENDING_OWNER",
      rate_microcredits: n(str(r, "rate_microcredits")),
      effective_from: str(r, "effective_from"),
    })),
    note: d.note.trim() || null,
  };
}
