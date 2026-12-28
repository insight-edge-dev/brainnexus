/**
 * Tiny dependency-free runtime validator for the PROTOTYPE contracts.
 * Rejects camelCase keys (at any depth) and non-UTC / non-ms-Z timestamps.
 * To be replaced by validators generated from the backend OpenAPI after T04.
 */
import type { Envelope, Scope } from "./types";

export type ValidationResult = { ok: true } | { ok: false; errors: string[] };

const SNAKE_KEY = /^[a-z][a-z0-9]*(_[a-z0-9]+)*$/;
const UTC_MS_Z = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/;
const TIMESTAMP_KEY = /(_at|_until)$/;
const SEMVER = /^\d+\.\d+\.\d+$/;

export function isSnakeCaseKey(key: string): boolean {
  return SNAKE_KEY.test(key);
}

export function isUtcTimestamp(value: unknown): value is string {
  if (typeof value !== "string" || !UTC_MS_Z.test(value)) return false;
  const d = new Date(value);
  // Round-trip check rejects impossible dates such as 2026-02-30.
  return !Number.isNaN(d.getTime()) && d.toISOString() === value;
}

/** Walks an object graph; every key must be snake_case, every *_at key a UTC ms-Z string. */
/** Paths whose subtree is an opaque agent payload (not a wire envelope): neither its keys nor timestamps are
 * checked there. Only callers that do not render that subtree pass this (Batch 7 integration). */
export type OpaquePath = (path: string) => boolean;

export function validateWire(value: unknown, path = "$", opaque?: OpaquePath): ValidationResult {
  const errors: string[] = [];
  walk(value, path, errors, opaque);
  return errors.length ? { ok: false, errors } : { ok: true };
}

function walk(value: unknown, path: string, errors: string[], opaque?: OpaquePath): void {
  if (opaque?.(path)) return;
  if (Array.isArray(value)) {
    value.forEach((v, i) => walk(v, `${path}[${i}]`, errors, opaque));
    return;
  }
  if (value === null || typeof value !== "object") return;
  for (const [key, v] of Object.entries(value as Record<string, unknown>)) {
    const p = `${path}.${key}`;
    if (!isSnakeCaseKey(key)) errors.push(`${p}: key is not snake_case`);
    // An opaque path is exempt as a value too (Mission 39 lane G: a single named timestamp field can be exempted
    // without exempting its whole record). Keys are still checked.
    if (TIMESTAMP_KEY.test(key) && v !== null && !opaque?.(p) && !isUtcTimestamp(v)) {
      errors.push(`${p}: timestamp must be RFC 3339 UTC YYYY-MM-DDTHH:MM:SS.mmmZ`);
    }
    walk(v, p, errors, opaque);
  }
}

export function validateScope(scope: unknown, path = "$.scope"): ValidationResult {
  const errors: string[] = [];
  if (scope === null || typeof scope !== "object" || Array.isArray(scope)) {
    return { ok: false, errors: [`${path}: must be an object (positional arrays are adapter-only)`] };
  }
  const s = scope as Partial<Scope> & Record<string, unknown>;
  const allowed = new Set(["tenant_id", "brand_id", "property_id"]);
  for (const k of Object.keys(s)) if (!allowed.has(k)) errors.push(`${path}.${k}: unknown key`);
  if (typeof s.tenant_id !== "string" || s.tenant_id === "") errors.push(`${path}.tenant_id: required`);
  for (const k of ["brand_id", "property_id"] as const) {
    if (!(k in s)) errors.push(`${path}.${k}: required (nullable)`);
    else if (s[k] !== null && typeof s[k] !== "string") errors.push(`${path}.${k}: string or null`);
  }
  if (s.property_id && !s.brand_id) errors.push(`${path}: property_id set but brand_id null (invalid scope)`);
  return errors.length ? { ok: false, errors } : { ok: true };
}

const ENVELOPE_REQUIRED: (keyof Envelope)[] = [
  "event_id", "event_type", "schema_version", "tenant_id", "brand_id", "niche_id",
  "property_id", "task_id", "correlation_id", "causation_id", "actor_id", "occurred_at",
  "received_at", "idempotency_key", "payload_ref", "provenance", "status", "trace_id",
];

export function validateEnvelope(value: unknown): ValidationResult {
  const base = validateWire(value);
  const errors = base.ok ? [] : [...base.errors];
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    return { ok: false, errors: ["$: envelope must be an object"] };
  }
  const e = value as Record<string, unknown>;
  for (const k of ENVELOPE_REQUIRED) if (!(k in e)) errors.push(`$.${k}: required`);
  if (typeof e.schema_version === "string" && !SEMVER.test(e.schema_version)) {
    errors.push("$.schema_version: must be semver");
  }
  if (e.status !== undefined && !["accepted", "rejected", "duplicate"].includes(e.status as string)) {
    errors.push("$.status: must be accepted|rejected|duplicate");
  }
  if (isUtcTimestamp(e.occurred_at) && isUtcTimestamp(e.received_at) && e.occurred_at > e.received_at) {
    errors.push("$: occurred_at must be <= received_at");
  }
  const scope = validateScope(
    { tenant_id: e.tenant_id, brand_id: e.brand_id, property_id: e.property_id },
    "$",
  );
  if (!scope.ok) errors.push(...scope.errors);
  return errors.length ? { ok: false, errors } : { ok: true };
}
