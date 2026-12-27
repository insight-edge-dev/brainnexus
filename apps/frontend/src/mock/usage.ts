/**
 * SYNTHETIC sample records for the W29 usage metering and W30 credit ledger consoles in Offline Demo Mode.
 * Shapes follow the generated sandbox contract (Usage*, Credit*); gate, rule and label texts mirror the
 * backend constants. Every other value (ids, quantities, synthetic test-credit amounts, synthetic rates) is a
 * neutral placeholder: no price, rate, FX value, invoice or balance here is real, measured or commercial,
 * and nothing here is evidence. Unknown values use the backend sentinel "UNKNOWN" (never 0). Every sample
 * passes validateWire before it is rendered (see offlineSample()).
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
import type { UsageControls } from "../lib/usage-client";

const BRAND = "brand-synthetic-a";
const AT = "2026-12-18T09:00:00.000Z";
const AT2 = "2026-12-18T09:05:00.000Z";
const AT3 = "2026-12-18T09:10:00.000Z";
const HASH = "0".repeat(64);

// ---- W29 ------------------------------------------------------------------------------------------
export const MOCK_USAGE_CONTROLS: UsageControls = {
  outcomes: ["SUCCEEDED", "FAILED", "INCOMPLETE"],
  sources: ["MOCK_GATEWAY", "RECORDED_EXPORT", "SYNTHETIC"],
  rate_sources: ["RECORDED", "SYNTHETIC"],
  target_currency: "INR",
  unknown: "UNKNOWN",
  real_spend_cap_microcredits: 0,
  billing_owner_role: "billing_owner",
  gates: [
    "Each usage line counts once, failed calls too, and leads to its task and piece.",
    "A new price does not change old entries; without quantity, price or exchange rate the cost is unknown.",
    "The total of a video matches its single usage lines; failed and unknown parts are shown, not counted as zero.",
    "Brands do not pay twice, the shares add up to the total, and nobody sees data of others.",
    "A repeated invoice is ignored, a correction keeps the old entry, and differences go to the billing owner.",
  ],
  exceptions: "Unknown, denied or unclear: the affected lane waits, the owner is told and the facts are reconciled. No blind retry and no payment promise.",
  note: "Usage, rates, FX and invoices are recorded or synthetic evidence supplied to the sandbox; nothing is fetched from a provider, reserved, paid or committed. Missing quantity, rate or FX stays UNKNOWN (never 0).",
  synthetic: true,
};

export const MOCK_USAGE_RECORDS: UsageRecordList = {
  items: [
    {
      usage_record_id: "ur-000000000000000000000001",
      brand_id: BRAND,
      provider_id: "mock-llm",
      request_id: "req-sample-1",
      line_id: "tokens-in",
      meter: "input_tokens",
      unit: "token",
      quantity: "1200.000000",
      outcome: "SUCCEEDED",
      execution_id: "00000000-0000-4000-8000-000000000291",
      task_id: "task-sample-1",
      step_id: "s3",
      role_id: "A38",
      capability_id: "V4C10",
      asset_sha256: null,
      reservation_id: null,
      source: "MOCK_GATEWAY",
      occurred_at: AT,
      record_sha256: HASH,
      created_at: AT,
      duplicate: false,
      synthetic: true,
    },
    {
      usage_record_id: "ur-000000000000000000000002",
      brand_id: BRAND,
      provider_id: "mock-video",
      request_id: "req-sample-2",
      line_id: "render-seconds",
      meter: "render_seconds",
      unit: "second",
      quantity: "UNKNOWN",
      outcome: "INCOMPLETE",
      execution_id: null,
      task_id: "task-sample-2",
      step_id: null,
      role_id: null,
      capability_id: null,
      asset_sha256: null,
      reservation_id: null,
      source: "SYNTHETIC",
      occurred_at: AT2,
      record_sha256: HASH,
      created_at: AT2,
      duplicate: false,
      synthetic: true,
    },
    {
      usage_record_id: "ur-000000000000000000000003",
      brand_id: null,
      provider_id: "sample-export",
      request_id: "req-sample-3",
      line_id: "calls",
      meter: "api_calls",
      unit: "call",
      quantity: "0.000000",
      outcome: "FAILED",
      execution_id: null,
      task_id: "task-sample-3",
      step_id: null,
      role_id: null,
      capability_id: null,
      asset_sha256: null,
      reservation_id: null,
      source: "RECORDED_EXPORT",
      occurred_at: AT3,
      record_sha256: HASH,
      created_at: AT3,
      duplicate: false,
      synthetic: true,
    },
  ],
  next_cursor: null,
  synthetic: true,
};

export const MOCK_USAGE_RATE_CARDS: UsageRateCardList = {
  items: [
    {
      rate_card_id: "rc-sample-llm",
      provider_id: "mock-llm",
      meter: "input_tokens",
      unit: "token",
      version: 1,
      rate_per_unit: "0.000010",
      currency: "USD",
      effective_from: AT,
      source: "SYNTHETIC",
      source_ref: "synthetic:sample-rate-card",
      duplicate: false,
      synthetic: true,
    },
  ],
  synthetic: true,
};

export const MOCK_USAGE_RUNS: UsageRunList = {
  items: [
    {
      execution_id: "00000000-0000-4000-8000-000000000292",
      status: "AWAITING_APPROVAL",
      spec_workflow_id: "W29",
      approval_id: "00000000-0000-4000-8000-000000000293",
      approval_decision: null,
      failure_code: null,
      failure_message: null,
      period_start: "2026-12-18T00:00:00.000Z",
      period_end: "2026-12-19T00:00:00.000Z",
      unique_lines: 2,
      duplicates_ignored: 1,
      conflicts: 0,
      failed_lines: 0,
      incomplete_lines: 1,
      unknown_lines: 1,
      total_inr: "UNKNOWN",
      known_total_inr: "1.000000",
      cost_dna_reconciled: false,
      allocation_decision: "UNKNOWN_TOTAL",
      allocation_balanced: false,
      shares: [{ brand_id: BRAND, share_inr: "UNKNOWN", weight: "1" }],
      others_redacted: false,
      escalations: [
        {
          escalation_key: "esc-sample-000000000001",
          kind: "INVOICE_DISCREPANCY",
          owner_role: "billing_owner",
          status: "OPEN",
          provider_id: "mock-llm",
          currency: "USD",
          invoiced: "UNKNOWN",
          metered: "0.012000",
          discrepancy_kind: "UNKNOWN_AMOUNT",
          auto_resolved: false,
        },
      ],
      problems: ["1 line(s) have an UNKNOWN cost (rate/FX/quantity missing); the total stays UNKNOWN"],
      created_at: AT3,
      spend_committed: false,
      published: false,
      synthetic: true,
    },
    {
      execution_id: "00000000-0000-4000-8000-000000000294",
      status: "HELD",
      spec_workflow_id: "W29",
      approval_id: null,
      approval_decision: null,
      failure_code: "NO_USAGE_IN_WINDOW",
      failure_message: "sample: no usage line in the requested window (offline sample)",
      period_start: "2026-12-17T00:00:00.000Z",
      period_end: "2026-12-18T00:00:00.000Z",
      escalations: [],
      problems: [],
      created_at: AT,
      spend_committed: false,
      published: false,
      synthetic: true,
    },
  ],
  next_cursor: null,
  synthetic: true,
};

// ---- W30 ------------------------------------------------------------------------------------------
const RES_1 = "00000000-0000-4000-8000-000000000301";
const RES_2 = "00000000-0000-4000-8000-000000000302";

export const MOCK_CREDIT_WALLET: CreditWalletOut = {
  brand_id: BRAND,
  wallet_exists: true,
  granted_microcredits: 1000000,
  available_microcredits: 600000,
  reserved_microcredits: 100000,
  consumed_microcredits: 300000,
  open_reservations: 1,
  created_at: AT,
  synthetic: true,
};

export const MOCK_CREDIT_LEDGER: CreditLedgerOut = {
  brand_id: BRAND,
  items: [
    { transaction_id: "00000000-0000-4000-8000-000000000311", kind: "grant", reservation_id: null, idempotency_key: "credit:brand-synthetic-a:op:sample-grant", granted_delta: 1000000, available_delta: 1000000, reserved_delta: 0, consumed_delta: 0, reason: "synthetic test grant (offline sample)", actor_id: "sample-founder", execution_id: null, created_at: AT, synthetic: true },
    { transaction_id: "00000000-0000-4000-8000-000000000312", kind: "reserve", reservation_id: RES_1, idempotency_key: "credit:brand-synthetic-a:op:sample-reserve-1", granted_delta: 0, available_delta: -300000, reserved_delta: 300000, consumed_delta: 0, reason: "reserved", actor_id: "sample-operator", execution_id: null, created_at: AT2, synthetic: true },
    { transaction_id: "00000000-0000-4000-8000-000000000313", kind: "settle", reservation_id: RES_1, idempotency_key: "credit:brand-synthetic-a:op:sample-reserve-1:close", granted_delta: 0, available_delta: 0, reserved_delta: -300000, consumed_delta: 300000, reason: "settled", actor_id: "sample-operator", execution_id: null, created_at: AT2, synthetic: true },
    { transaction_id: "00000000-0000-4000-8000-000000000314", kind: "reserve", reservation_id: RES_2, idempotency_key: "credit:brand-synthetic-a:op:sample-reserve-2", granted_delta: 0, available_delta: -100000, reserved_delta: 100000, consumed_delta: 0, reason: "reserved", actor_id: "sample-operator", execution_id: null, created_at: AT3, synthetic: true },
  ],
  reservations: [
    { reservation_id: RES_1, idempotency_key: "credit:brand-synthetic-a:op:sample-reserve-1", amount_microcredits: 300000, state: "SETTLED", settled_microcredits: 300000, release_reason: null, spend_reservation_id: null, usage_record_id: "ur-000000000000000000000001", created_at: AT2, closed_at: AT2, synthetic: true },
    { reservation_id: RES_2, idempotency_key: "credit:brand-synthetic-a:op:sample-reserve-2", amount_microcredits: 100000, state: "RESERVED", settled_microcredits: null, release_reason: null, spend_reservation_id: null, usage_record_id: null, created_at: AT3, closed_at: null, synthetic: true },
  ],
  synthetic: true,
};

export const MOCK_CREDIT_RECONCILIATION: CreditReconciliationOut = {
  brand_id: BRAND,
  state: "BALANCED",
  entry_count: 4,
  sums: { granted_delta: 1000000, available_delta: 600000, reserved_delta: 100000, consumed_delta: 300000 },
  discrepancies: [],
  auto_fixed: false,
  synthetic: true,
};

export const MOCK_CREDIT_PRICE_BOOK: CreditPriceBookOut = {
  brand_id: BRAND,
  audience: "internal",
  credit_definition: {
    unit: "microcredit",
    credits_per_unit: "1 credit = 1000000 microcredits",
    monetary_value: null,
    monetary_value_status: "NONE: sandbox test unit, not money",
    commercial: false,
    synthetic: true,
  },
  items: [
    {
      entry_id: "00000000-0000-4000-8000-000000000321",
      unit_key: "sample.llm.input_tokens",
      version: 1,
      rate_status: "SYNTHETIC",
      rate_microcredits: 20,
      supplier_cost_microcredits: 15,
      effective_from: AT,
      approval_decision: "GO",
      supplier_cost_visibility: "INTERNAL",
      gross_spread: {
        gross_spread_microcredits: 5,
        label: "gross spread per unit (rate minus synthetic supplier cost); NOT net profit",
        status: "COMPUTED",
        net_profit_microcredits: null,
        net_profit_status: "UNKNOWN: overheads, taxes, fees, refunds and allocation are not modelled; never derived here",
        synthetic: true,
      },
      synthetic: true,
    },
    {
      entry_id: "00000000-0000-4000-8000-000000000322",
      unit_key: "sample.video.render_seconds",
      version: 1,
      rate_status: "PENDING_OWNER",
      rate_microcredits: null,
      supplier_cost_microcredits: null,
      effective_from: AT,
      approval_decision: null,
      supplier_cost_visibility: "INTERNAL",
      gross_spread: {
        gross_spread_microcredits: null,
        label: "gross spread per unit (rate minus synthetic supplier cost); NOT net profit",
        status: "MISSING: rate or supplier cost unknown",
        net_profit_microcredits: null,
        net_profit_status: "UNKNOWN: overheads, taxes, fees, refunds and allocation are not modelled; never derived here",
        synthetic: true,
      },
      synthetic: true,
    },
  ],
  synthetic: true,
};

export const MOCK_CREDIT_RUNS: CreditRunList = {
  items: [
    {
      execution_id: "00000000-0000-4000-8000-000000000331",
      status: "AWAITING_APPROVAL",
      spec_workflow_id: "W30",
      approval_id: "00000000-0000-4000-8000-000000000332",
      approval_decision: null,
      failure_code: null,
      failure_message: null,
      price_book_decision: "PROPOSED",
      proposed_versions: [{ unit_key: "sample.video.render_seconds", version: 1, rate_status: "PENDING_OWNER", rate_microcredits: null, effective_from: AT, rollback_to_version: null }],
      price_errors: [],
      ledger_results: [{ op: "reserve", op_key: "sample-reserve-2", decision: "RESERVED", reservation_id: RES_2, applied: true }],
      held: [],
      review_decision: "HOLD_FOR_HUMAN_APPROVAL",
      findings: [],
      reconciliation_state: "BALANCED",
      created_at: AT3,
      activated: false,
      billed: false,
      synthetic: true,
    },
    {
      execution_id: "00000000-0000-4000-8000-000000000333",
      status: "HELD",
      spec_workflow_id: "W30",
      approval_id: null,
      approval_decision: null,
      failure_code: "PRICE_RULES",
      failure_message: "sample: a synthetic rate must be a positive integer (offline sample)",
      price_book_decision: "HELD",
      proposed_versions: [],
      price_errors: ["sample.bad: a synthetic rate must be a positive integer (no negative/undefined rate)"],
      ledger_results: [],
      held: [],
      review_decision: null,
      findings: [],
      reconciliation_state: null,
      created_at: AT,
      activated: false,
      billed: false,
      synthetic: true,
    },
  ],
  next_cursor: null,
  synthetic: true,
};
