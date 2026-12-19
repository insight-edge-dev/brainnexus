/**
 * Read-only client for GET /sandbox/v1/providers (provider readiness and health, Batch 5 lane A).
 *
 * The endpoint is built in parallel, so the generated contract does not have it yet: `ProviderHealthList` below is a
 * LOCAL interface mirroring the agreed shape (lane rules "ProviderHealthList"). Main replaces it with the generated
 * type after contract regeneration. Every field is optional where a missing value must render as "Unknown" rather
 * than a guessed one. There is deliberately no enable, disable, configure or test-call function here.
 */
import { SandboxApiError, sandboxGet } from "./sandbox-client";

export interface ProviderHealthItem {
  provider_id: string;
  kind: "mock" | "real" | string;
  decision?: string | null;
  enabled?: boolean | null;
  /** A credential REFERENCE exists. Never a value; the console never shows one. */
  configured?: boolean | null;
  circuit_state?: "CLOSED" | "OPEN" | "HALF_OPEN" | string | null;
  last_error_kind?: string | null;
  supported_operations?: string[];
  approved_cap_microcredits?: number | null;
  real_calls_total?: number | null;
  synthetic?: boolean;
}

export interface ProviderHealthList {
  items: ProviderHealthItem[];
  real_execution?: "DISABLED" | "ENABLED" | string;
  checked_at?: string | null;
  synthetic?: boolean;
}

/** Result of one load: the list, or an honest "not available" when the backend has no such endpoint (404). */
export type ProvidersResult = { available: true; data: ProviderHealthList } | { available: false; reason: string };

export const providersApi = {
  health: async (): Promise<ProvidersResult> => {
    try {
      return { available: true, data: await sandboxGet<ProviderHealthList>("providers") };
    } catch (e) {
      if (e instanceof SandboxApiError && (e.status === 404 || e.status === 405)) {
        return { available: false, reason: `the backend has no provider readiness endpoint (HTTP ${e.status})` };
      }
      throw e;
    }
  },
};
