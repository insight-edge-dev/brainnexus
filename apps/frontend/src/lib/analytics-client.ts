/**
 * Thin typed client for /sandbox/v1/analytics (W16 metrics, W17 first-party attribution, W18 optimization
 * proposals), over the shared BFF helpers in sandbox-client.ts (wire-validated, no mock fallback).
 * Every POST needs a fresh Idempotency-Key per user intent; every run ends pending an independent human
 * or HELD. There is deliberately no approve, apply or publish call here: decisions happen only in Approvals.
 */
import type {
  AnalyticsAttributionCreate,
  AnalyticsMetricsCreate,
  AnalyticsOptimizationCreate,
  AnalyticsRunList,
  AnalyticsRunResult,
} from "../contracts/generated";
import { sandboxGet, sandboxPost } from "./sandbox-client";

export type AnalyticsWorkflow = "W16" | "W17" | "W18";

export const analyticsApi = {
  runs: (brandId: string, workflow?: AnalyticsWorkflow) => {
    const q = new URLSearchParams({ brand_id: brandId });
    if (workflow) q.set("workflow", workflow);
    return sandboxGet<AnalyticsRunList>(`analytics/runs?${q}`);
  },
  proposals: (brandId: string) => sandboxGet<AnalyticsRunList>(`analytics/proposals?${new URLSearchParams({ brand_id: brandId })}`),
  submitMetrics: (body: AnalyticsMetricsCreate, idempotencyKey: string) =>
    sandboxPost<AnalyticsRunResult>("analytics/metrics", body, idempotencyKey),
  submitAttribution: (body: AnalyticsAttributionCreate, idempotencyKey: string) =>
    sandboxPost<AnalyticsRunResult>("analytics/attribution", body, idempotencyKey),
  submitOptimization: (body: AnalyticsOptimizationCreate, idempotencyKey: string) =>
    sandboxPost<AnalyticsRunResult>("analytics/optimizations", body, idempotencyKey),
};

// ---- W18 request validation (mirrors AnalyticsOptimizationCreate / AnalyticsParams; the backend re-validates) ----
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const METRIC = /^[a-z][a-z0-9_]{1,47}$/;

export function parseSourceIds(raw: string): string[] {
  return raw
    .split(/[\s,]+/)
    .map((x) => x.trim())
    .filter(Boolean);
}

export function optimizationErrors(brandId: string, ids: string[], metric: string, note: string): string[] {
  const errors: string[] = [];
  if (!brandId) errors.push("No brand in scope");
  if (ids.length === 0) errors.push("Source runs: name at least one approved W16/W17 execution ID");
  if (ids.length > 4) errors.push("Source runs: at most 4 execution IDs");
  if (ids.some((x) => !UUID.test(x))) errors.push("Source runs: each must be a lowercase UUID");
  if (new Set(ids).size !== ids.length) errors.push("Source runs: duplicate execution ID");
  if (metric && !METRIC.test(metric)) errors.push("Objective metric: lowercase letters, digits and _ (2-48, starts with a letter)");
  if (note) {
    const n = note.trim().length;
    if (n < 3 || n > 500) errors.push("Note: 3 to 500 characters");
  }
  return errors;
}
