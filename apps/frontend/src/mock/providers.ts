/**
 * SYNTHETIC provider readiness sample for Offline Demo Mode (shape: lib/providers-client ProviderHealthList).
 * Provider ids and decisions mirror the backend registry data (connectors/provider_gateway DEFAULT_REGISTRY:
 * "mock" MOCK_ALLOWED, "openai" CORE_AFTER_APPROVAL, "heygen" SCOPE_AFTER_APPROVAL) and the operations mirror provider_types.Operation. Real
 * execution is DISABLED and the approved cap is 0. No model name, price or credential appears here.
 */
import type { ProviderHealthList } from "../lib/providers-client";

export const MOCK_PROVIDERS: ProviderHealthList = {
  items: [
    {
      provider_id: "mock",
      kind: "mock",
      decision: "MOCK_ALLOWED",
      enabled: true,
      configured: false,
      circuit_state: "CLOSED",
      last_error_kind: null,
      supported_operations: ["text", "structured", "reasoning", "embedding", "image", "speech"],
      approved_cap_microcredits: 1_000_000, // synthetic sandbox allowance, as the backend reports for the mock
      real_calls_total: 0,
      synthetic: true,
    },
    {
      provider_id: "openai",
      kind: "real",
      decision: "CORE_AFTER_APPROVAL",
      enabled: false,
      configured: false,
      circuit_state: "CLOSED",
      last_error_kind: "provider_disabled",
      supported_operations: [],
      approved_cap_microcredits: 0,
      real_calls_total: 0,
      synthetic: true,
    },
    {
      // Mirrors the backend registry row added for the HeyGen pilot (SCOPE_AFTER_APPROVAL, no operation wired, cap 0).
      provider_id: "heygen",
      kind: "real",
      decision: "SCOPE_AFTER_APPROVAL",
      enabled: false,
      configured: false,
      circuit_state: "CLOSED",
      last_error_kind: null,
      supported_operations: [],
      approved_cap_microcredits: 0,
      real_calls_total: 0,
      synthetic: true,
    },
  ],
  real_execution: "DISABLED",
  checked_at: "2026-12-18T09:00:00.000Z",
  synthetic: true,
};
