/**
 * Typed client for the backend PROTOTYPE (GET /healthz, POST /v501/tasks).
 * MOCK mode is ON by default: unless NEXT_PUBLIC_BN_API_MODE === "live-local",
 * no network request is made and synthetic responses are returned.
 * "live-local" may only target a loopback backend prototype; it never reaches a
 * real provider.
 */
import type { Health, TaskCreateRequest, TaskCreateResponse } from "../contracts/types";
import { validateScope, validateWire } from "../contracts/validate";

export type ApiMode = "mock" | "live-local";

export function apiMode(): ApiMode {
  return process.env.NEXT_PUBLIC_BN_API_MODE === "live-local" ? "live-local" : "mock";
}

const LOOPBACK = /^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/;

export class ApiError extends Error {
  constructor(message: string, readonly details: string[] = []) {
    super(message);
    this.name = "ApiError";
  }
}

export interface ApiClientOptions {
  mode?: ApiMode;
  baseUrl?: string;
  fetchImpl?: typeof fetch;
  now?: () => Date;
}

export function createApiClient(opts: ApiClientOptions = {}) {
  const mode = opts.mode ?? apiMode();
  const baseUrl = opts.baseUrl ?? process.env.NEXT_PUBLIC_BN_API_BASE ?? "http://127.0.0.1:8000";
  const now = opts.now ?? (() => new Date());
  if (mode === "live-local" && !LOOPBACK.test(baseUrl)) {
    throw new ApiError("live-local mode only allows a loopback system prototype");
  }

  async function request<T>(method: "GET" | "POST", path: string, body?: unknown): Promise<T> {
    const f = opts.fetchImpl ?? fetch;
    const res = await f(`${baseUrl}${path}`, {
      method,
      headers: body ? { "content-type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
    if (!res.ok) throw new ApiError(`HTTP ${res.status} on ${method} ${path}`);
    const json: unknown = await res.json();
    const v = validateWire(json);
    if (!v.ok) throw new ApiError("Response violates wire contract", v.errors);
    return json as T;
  }

  return {
    mode,
    async healthz(): Promise<Health> {
      if (mode === "mock") {
        return { status: "ok", service: "backend-prototype (simulated)", synthetic: true, checked_at: now().toISOString() };
      }
      return request<Health>("GET", "/healthz");
    },
    async createTask(req: TaskCreateRequest): Promise<TaskCreateResponse> {
      const wire = validateWire(req);
      const scope = validateScope(req.scope);
      const errors = [...(wire.ok ? [] : wire.errors), ...(scope.ok ? [] : scope.errors)];
      if (errors.length) throw new ApiError("Request violates wire contract", errors);
      if (mode === "mock") {
        return {
          task_id: `task-synthetic-${req.idempotency_key}`,
          status: "NOT_STARTED",
          scope: req.scope,
          created_at: now().toISOString(),
          synthetic: true,
        };
      }
      return request<TaskCreateResponse>("POST", "/v501/tasks", req);
    },
  };
}
