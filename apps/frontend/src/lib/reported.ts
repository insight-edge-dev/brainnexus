/**
 * "As reported" display helpers (home lane E, ADR-0068 PROPOSED).
 *
 * Connected Sandbox Mode shows only what the backend returned. A field the backend left out is NOT REPORTED: it is
 * never replaced by a plausible default such as 0, "OFF", "BLOCKED" or "SANDBOX_NO_EXTERNAL_CALL", because a default
 * that happens to match policy still reads as a backend fact. Every helper here returns the literal NOT_REPORTED text
 * for null/undefined so tests can assert on it.
 */
export const NOT_REPORTED = "not reported";

/** A backend boolean flag (true → ON, false → OFF); absent → not reported. */
export function flagText(v: boolean | null | undefined): string {
  return v === true ? "ON" : v === false ? "OFF" : NOT_REPORTED;
}

/** Any scalar as returned; absent → not reported. */
export function reported(v: string | number | null | undefined): string {
  if (v === null || v === undefined || v === "") return NOT_REPORTED;
  return String(v);
}

/** A count; absent → not reported (never 0). */
export function countText(v: number | null | undefined): string {
  return typeof v === "number" && Number.isFinite(v) ? String(v) : NOT_REPORTED;
}

/** True only when the value was actually reported (lets callers keep a computed result honest). */
export function isReported<T>(v: T | null | undefined): v is T {
  return v !== null && v !== undefined;
}

/** The length of a reported list; an absent list → not reported (never 0). An empty list is a reported 0. */
export function lengthText(v: readonly unknown[] | null | undefined): string {
  return Array.isArray(v) ? String(v.length) : NOT_REPORTED;
}

/** A 0..1 ratio as a whole percentage; absent → not reported (never 0%). */
export function percentText(v: number | null | undefined): string {
  return typeof v === "number" && Number.isFinite(v) ? `${Math.round(v * 100)}%` : NOT_REPORTED;
}

/**
 * Mission 40 PB: the total length of lists that each item reports. If any item leaves its list out, the total is
 * null (not reported): a partial sum would undercount and still read as a backend fact. No items → a reported 0.
 */
export function sumReportedLengths(lists: readonly (readonly unknown[] | null | undefined)[]): number | null {
  let n = 0;
  for (const l of lists) {
    if (!Array.isArray(l)) return null;
    n += l.length;
  }
  return n;
}
