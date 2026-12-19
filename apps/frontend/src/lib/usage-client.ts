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
