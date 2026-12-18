/**
 * PROTOTYPE contract types — hand-written mirror of the PROPOSED ADR-0016
 * canonical representation (snake_case, RFC 3339 UTC ms-Z, Scope, Route, K01).
 *
 * NOT the canonical source. To be replaced by TypeScript types generated from
 * the backend OpenAPI after the T04 contract freeze. ADR-0016 is itself
 * PROPOSED (decider/reviewer PENDING).
 */

/** RFC 3339 UTC timestamp, exactly `YYYY-MM-DDTHH:MM:SS.mmmZ` (ADR-0016 C-01..C-04 recommendation A). */
export type UtcTimestamp = string & { readonly __brand?: "UtcTimestamp" };

/** Canonical scope (ADR-0016 C-07..C-09). Invariant: property_id set ⇒ brand_id set. */
export interface Scope {
  tenant_id: string;
  brand_id: string | null;
  property_id: string | null;
}

/** Canonical route (ADR-0016 C-07..C-09). */
export interface Route {
  scope: Scope;
  platform: Platform;
  account_id: string;
  format: string;
}

export type Platform =
  | "whatsapp"
  | "youtube"
  | "instagram"
  | "facebook"
  | "x"
  | "linkedin"
  | "telegram"
  | "tiktok"
  | "pinterest"
  | "threads"
  | "website";

/** Task status values exactly as listed in AGENTS.md "Definition of Done". */
export const TASK_STATUSES = [
  "NOT_STARTED",
  "IN_PROGRESS",
  "IMPLEMENTED",
  "TESTED",
  "REVIEW_PENDING",
  "VERIFIED",
  "BLOCKED",
  "HELD",
  "DEFERRED",
] as const;
export type TaskStatus = (typeof TASK_STATUSES)[number];

/** K01 envelope status: "Accepted/rejected/duplicate". */
export type EnvelopeStatus = "accepted" | "rejected" | "duplicate";

/**
 * K01 canonical event envelope. Field list from the RC3 tree `contracts[0].fields`
 * (K01); `brand_id` required-nullable per ADR-0016 (machine schema), `niche_id`
 * nullable here because requiredness is an open ADR-0016 question.
 */
export interface Envelope<P = unknown> {
  event_id: string;
  event_type: string;
  schema_version: string;
  tenant_id: string;
  brand_id: string | null;
  niche_id: string | null;
  property_id: string | null;
  task_id: string;
  correlation_id: string;
  causation_id: string | null;
  actor_id: string;
  occurred_at: UtcTimestamp;
  received_at: UtcTimestamp;
  idempotency_key: string;
  payload_ref: string;
  provenance: Record<string, unknown>;
  status: EnvelopeStatus;
  trace_id: string;
  /** Prototype-only: inline payload for mock display. Real K01 uses payload_ref. */
  payload?: P;
}

export interface Health {
  status: "ok" | "degraded";
  service: string;
  synthetic: boolean;
  checked_at: UtcTimestamp;
}

export interface TaskCreateRequest {
  scope: Scope;
  task_type: string;
  idempotency_key: string;
}

export interface TaskCreateResponse {
  task_id: string;
  status: TaskStatus;
  scope: Scope;
  created_at: UtcTimestamp;
  synthetic: boolean;
}
