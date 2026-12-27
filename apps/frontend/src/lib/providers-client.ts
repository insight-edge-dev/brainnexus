/**
 * Read-only client for GET /sandbox/v1/providers (provider readiness and health, Batch 5 lane A).
 *
 * Types come from the generated contract (packages/contracts/openapi.json). There is deliberately no enable,
 * disable, configure or test-call function here.
 */
import type { ProviderHealthList } from "../contracts/generated";
import { SandboxApiError, sandboxGet } from "./sandbox-client";

export type { ProviderHealthItem, ProviderHealthList } from "../contracts/generated";

/** Result of one load: the list, or an honest "not available" when the backend has no such endpoint (404). */
export type ProvidersResult = { available: true; data: ProviderHealthList } | { available: false; reason: string };

export const providersApi = {
  health: async (): Promise<ProvidersResult> => {
    try {
      return { available: true, data: await sandboxGet<ProviderHealthList>("providers") };
    } catch (e) {
      if (e instanceof SandboxApiError && (e.status === 404 || e.status === 405)) {
        return { available: false, reason: `The server does not offer it: provider readiness (code ${e.status})` };
      }
      throw e;
    }
  },
};
