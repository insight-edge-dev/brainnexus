/**
 * Typed client for the /sandbox/v1 contract, generated from the backend OpenAPI
 * (src/contracts/generated.ts). Browser calls go to the same-origin BFF proxy
 * (/api/sandbox/...); the backend bearer token never enters the browser.
 * No mock fallback: any failure throws SandboxApiError and the UI shows an error + Retry.
 */
import type {
  ApprovalList,
  BrandList,
  ChannelList,
  ContextResponse,
  HealthResponse,
  SpendResponse,
} from "../contracts/generated";
import { validateWire } from "../contracts/validate";

export class SandboxApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly errorCode: string,
    readonly correlationId: string | null,
    readonly retryable: boolean,
  ) {
    super(message);
    this.name = "SandboxApiError";
  }
}

function readError(json: unknown, status: number): { message: string; errorCode: string; correlationId: string | null; retryable: boolean } {
  if (json && typeof json === "object") {
    const o = json as Record<string, unknown>;
    return {
      message: typeof o.message === "string" && o.message ? o.message : `Request failed with HTTP ${status}`,
      errorCode: typeof o.error_code === "string" ? o.error_code : `HTTP_${status}`,
      correlationId: typeof o.correlation_id === "string" ? o.correlation_id : null,
      retryable: o.retryable === true,
    };
  }
  return { message: `Request failed with HTTP ${status}`, errorCode: `HTTP_${status}`, correlationId: null, retryable: status >= 500 };
}

export async function sandboxGet<T>(path: string, fetchImpl: typeof fetch = fetch): Promise<T> {
  let res: Response;
  try {
    res = await fetchImpl(`/api/sandbox/${path}`, {
      method: "GET",
      headers: { accept: "application/json" },
      cache: "no-store",
    });
  } catch {
    throw new SandboxApiError("Cannot reach the frontend proxy for the local backend.", 0, "NETWORK_ERROR", null, true);
  }
  let json: unknown = null;
  try {
    json = await res.json();
  } catch {
    json = null;
  }
  if (!res.ok) {
    const e = readError(json, res.status);
    throw new SandboxApiError(e.message, res.status, e.errorCode, e.correlationId, e.retryable);
  }
  const v = validateWire(json);
  if (!v.ok) {
    throw new SandboxApiError(`Response violates the snake_case/UTC wire contract: ${v.errors[0]}`, res.status, "WIRE_CONTRACT", null, false);
  }
  return json as T;
}

export const sandboxApi = {
  systemHealth: () => sandboxGet<HealthResponse>("system/health"),
  context: () => sandboxGet<ContextResponse>("context"),
  brands: () => sandboxGet<BrandList>("brands?limit=100"),
  channels: () => sandboxGet<ChannelList>("channels?limit=100"),
  approvals: () => sandboxGet<ApprovalList>("approvals?limit=100"),
  spend: () => sandboxGet<SpendResponse>("spend"),
};
