/**
 * SYNTHETIC spend ledger sample for Offline Demo Mode (shape: generated SpendResponse, GET /sandbox/v1/spend).
 * Provider ids mirror src/mock/providers.ts. Real provider rows are all zero: the real cap is 0 and paid usage is OFF.
 * The mock provider's numbers are synthetic sandbox microcredits, never money. Nothing here is evidence.
 */
import type { SpendResponse } from "../contracts/generated";

export const MOCK_SPEND: SpendResponse = {
  currency: "INR",
  spend_cap_minor: 0,
  real_cap_microcredits: 0,
  reserved_microcredits: 0,
  settled_microcredits: 12000,
  denied_attempts: 0,
  providers: [
    { provider_id: "mock", kind: "mock", cap_microcredits: 1_000_000, reserved_microcredits: 0, consumed_microcredits: 12000, calls_denied: 0, synthetic: true },
    { provider_id: "openai", kind: "real", cap_microcredits: 0, reserved_microcredits: 0, consumed_microcredits: 0, calls_denied: 0, synthetic: true },
  ],
  synthetic: true,
};
