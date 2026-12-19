/**
 * Client-side mirrors of backend request patterns shared by the Batch 5 submission forms. The backend re-validates
 * every field; these only stop an obviously invalid request before it is sent and explain why.
 */
import type { Row } from "../components/forms/RowEditor";

/** RFC 3339 UTC with milliseconds (contracts.ANALYTICS_TS / models.UTC_MS_PATTERN). */
export const TS_MS = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/;
/** contracts.ANALYTICS_ID (observation, event, source, record and signal ids). */
export const ANALYTICS_ID = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$/;
export const METRIC = /^[a-z][a-z0-9_]{1,47}$/;
/** models.DECIMAL_PATTERN (usage quantities). */
export const DECIMAL = /^\d{1,15}(\.\d{1,9})?$/;
/** models.UsageText. */
export const USAGE_TEXT = /^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,119}$/;
/** CreditOperationIn.op_key / reservation_op_key. */
export const OP_KEY = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$/;
export const UNIT_KEY = /^[a-z][a-z0-9_.]{1,63}$/;
export const WEIGHT = /^\d{1,12}(\.\d{1,6})?$/;
export const LINK_TAG = /^[a-z0-9][a-z0-9_.-]{0,59}$/;

/** A valid timestamp is one the pattern accepts AND that names a real instant (2026-02-30 is refused). */
export function isTs(v: string): boolean {
  if (!TS_MS.test(v)) return false;
  const d = new Date(v);
  return !Number.isNaN(d.getTime()) && d.toISOString() === v;
}

export function str(r: Row, k: string): string {
  const v = r[k];
  return typeof v === "string" ? v.trim() : "";
}

/** Collects errors for one row; `p` is the row prefix, e.g. "Observation 2". */
export class RowCheck {
  readonly errors: string[] = [];
  constructor(private readonly r: Row, private readonly p: string) {}
  pattern(k: string, label: string, re: RegExp, required = true): this {
    const v = str(this.r, k);
    if (v === "") {
      if (required) this.errors.push(`${this.p}: ${label} is required`);
    } else if (!re.test(v)) this.errors.push(`${this.p}: ${label} has an invalid format`);
    return this;
  }
  ts(k: string, label: string, required = true): this {
    const v = str(this.r, k);
    if (v === "") {
      if (required) this.errors.push(`${this.p}: ${label} is required`);
    } else if (!isTs(v)) this.errors.push(`${this.p}: ${label} must be UTC YYYY-MM-DDTHH:MM:SS.mmmZ`);
    return this;
  }
  len(k: string, label: string, min: number, max: number, required = true): this {
    const v = str(this.r, k);
    if (v === "") {
      if (required) this.errors.push(`${this.p}: ${label} is required`);
    } else if (v.length < min || v.length > max) this.errors.push(`${this.p}: ${label} must be ${min} to ${max} characters`);
    return this;
  }
  oneOf(k: string, label: string, options: readonly string[]): this {
    if (!options.includes(str(this.r, k))) this.errors.push(`${this.p}: ${label} must be one of ${options.join(", ")}`);
    return this;
  }
  after(startKey: string, endKey: string, what: string): this {
    const s = str(this.r, startKey);
    const e = str(this.r, endKey);
    if (isTs(s) && isTs(e) && e <= s) this.errors.push(`${this.p}: ${what}`);
    return this;
  }
  /** A blank value is MISSING and needs a reason; a present value is a number in [0, 1e12] without a reason. */
  missingValue(valueKey: string, reasonKey: string): this {
    const v = str(this.r, valueKey);
    const reason = str(this.r, reasonKey);
    if (v === "") {
      if (reason.length < 3 || reason.length > 200) this.errors.push(`${this.p}: a missing value needs a missing reason (3 to 200 characters); it is never 0`);
    } else {
      const n = Number(v);
      if (!Number.isFinite(n) || n < 0 || n > 1e12) this.errors.push(`${this.p}: value must be a number from 0 to 1e12 (leave blank when missing)`);
      if (reason !== "") this.errors.push(`${this.p}: only a missing (blank) value has a missing reason`);
    }
    return this;
  }
}

/** Window rule shared by the run-level forms: both bounds valid and end after start. */
export function windowErrors(label: string, start: string, end: string, required = true): string[] {
  const s = start.trim();
  const e = end.trim();
  if (!required && s === "" && e === "") return [];
  if (!required && (s === "") !== (e === "")) return [`${label}: needs both bounds`];
  const out: string[] = [];
  if (!isTs(s)) out.push(`${label}: start must be UTC YYYY-MM-DDTHH:MM:SS.mmmZ`);
  if (!isTs(e)) out.push(`${label}: end must be UTC YYYY-MM-DDTHH:MM:SS.mmmZ`);
  if (out.length === 0 && e <= s) out.push(`${label}: end must be after start`);
  return out;
}

export function noteErrors(note: string): string[] {
  const n = note.trim().length;
  return n === 0 || (n >= 3 && n <= 500) ? [] : ["Note: 3 to 500 characters"];
}

export function duplicateErrors(rows: Row[], key: string, label: string): string[] {
  const ids = rows.map((r) => str(r, key)).filter(Boolean);
  return new Set(ids).size === ids.length ? [] : [`duplicate ${label}`];
}

/** "" -> null, otherwise the number (callers validate first). */
export function numOrNull(v: string): number | null {
  const t = v.trim();
  if (t === "") return null;
  const n = Number(t);
  return Number.isFinite(n) ? n : null;
}
