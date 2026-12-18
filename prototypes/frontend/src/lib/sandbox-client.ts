/**
 * Typed client for the /sandbox/v1 contract, generated from the backend OpenAPI
 * (src/contracts/generated.ts). Browser calls go to the same-origin BFF proxy
 * (/api/sandbox/...); the backend bearer token never enters the browser.
 * No mock fallback: any failure throws SandboxApiError and the UI shows an error + Retry.
 */
import type {
  AgentList,
  ApprovalDecisionRequest,
  ApprovalDecisionResponse,
  ApprovalList,
  AuditResponse,
  BrandList,
  CalendarList,
  ChannelList,
  ContentRequestCreate,
  ContentRequestCreated,
  ContentRequestList,
  ContentRequestOut,
  ContextResponse,
  HealthResponse,
  ReceiptList,
  SpendResponse,
  WorkflowExecutionList,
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

/**
 * POST through the BFF proxy. Every state-changing call carries an Idempotency-Key
 * chosen by the caller (one key per user intent, so a double click cannot repeat it).
 */
export async function sandboxPost<T>(path: string, body: unknown, idempotencyKey: string, fetchImpl: typeof fetch = fetch): Promise<T> {
  let res: Response;
  try {
    res = await fetchImpl(`/api/sandbox/${path}`, {
      method: "POST",
      headers: { accept: "application/json", "content-type": "application/json", "idempotency-key": idempotencyKey },
      body: JSON.stringify(body),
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

const SAFE_ID = /^[A-Za-z0-9_.-]+$/;
function idSegment(id: string): string {
  if (!SAFE_ID.test(id)) throw new SandboxApiError("Invalid identifier.", 400, "VALIDATION_FAILED", null, false);
  return id;
}

export const sandboxApi = {
  systemHealth: () => sandboxGet<HealthResponse>("system/health"),
  context: () => sandboxGet<ContextResponse>("context"),
  brands: () => sandboxGet<BrandList>("brands?limit=100"),
  channels: () => sandboxGet<ChannelList>("channels?limit=100"),
  approvals: () => sandboxGet<ApprovalList>("approvals?limit=100"),
  spend: () => sandboxGet<SpendResponse>("spend"),
  workflows: () => sandboxGet<WorkflowExecutionList>("workflows/executions?limit=100"),
  agents: () => sandboxGet<AgentList>("agents?limit=100"),
  audit: () => sandboxGet<AuditResponse>("audit?limit=100"),
  receipts: () => sandboxGet<ReceiptList>("receipts?limit=100"),
  calendar: () => sandboxGet<CalendarList>("calendar?limit=100"),
  contentRequests: () => sandboxGet<ContentRequestList>("content-requests?limit=100"),
  contentRequest: (id: string) => sandboxGet<ContentRequestOut>(`content-requests/${idSegment(id)}`),
  createContentRequest: (body: ContentRequestCreate, idempotencyKey: string) =>
    sandboxPost<ContentRequestCreated>("content-requests", body, idempotencyKey),
  decideApproval: (approvalId: string, body: ApprovalDecisionRequest, idempotencyKey: string) =>
    sandboxPost<ApprovalDecisionResponse>(`approvals/${idSegment(approvalId)}/decision`, body, idempotencyKey),
};
