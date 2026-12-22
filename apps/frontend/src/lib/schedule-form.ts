/**
 * Schedule form helpers (Mission 37, moved here in Mission 38 so the schedule editor can share them). Display and
 * pre-checks only: the backend validates every schedule (SCHEDULE_INVALID) and Temporal owns the actual firing.
 */
import { HHMM } from "./multiclient-client";
import { NOT_REPORTED } from "./reported";

export const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export function scheduleErrors(kind: string, times: string, weekdays: number[], tz: string): string[] {
  const e: string[] = [];
  if (!tz.trim()) e.push("Timezone: required (IANA name, e.g. Asia/Kolkata)");
  if (kind === "daily" || kind === "weekly") {
    const t = times.split(",").map((x) => x.trim()).filter(Boolean);
    if (t.length === 0 || t.length > 12) e.push("Times: 1–12 values");
    if (t.some((x) => !HHMM.test(x))) e.push("Times: HH:MM (24-hour), comma-separated");
  }
  if (kind === "weekly" && weekdays.length === 0) e.push("Weekdays: choose at least one");
  if (kind === "interval" && times.trim() && !HHMM.test(times.trim())) e.push("Anchor: HH:MM");
  return e;
}

export function describeSpec(kind: string, spec: Record<string, unknown>): string {
  const times = Array.isArray(spec.times) ? (spec.times as string[]).join(", ") : "";
  if (kind === "daily") return `at ${times || NOT_REPORTED}`;
  if (kind === "weekly") {
    const days = Array.isArray(spec.weekdays) ? (spec.weekdays as number[]).map((d) => WEEKDAYS[d] ?? String(d)).join(", ") : NOT_REPORTED;
    return `${days} at ${times || NOT_REPORTED}`;
  }
  if (kind === "interval") return `every ${typeof spec.every_minutes === "number" ? `${spec.every_minutes} min` : NOT_REPORTED} from ${typeof spec.anchor === "string" ? spec.anchor : NOT_REPORTED}`;
  return NOT_REPORTED;
}

/** Builds the spec object for a kind from the form's text fields. */
export function buildSpec(kind: string, times: string, weekdays: number[], every: number, anchor: string): Record<string, unknown> {
  if (kind === "interval") return { every_minutes: every, anchor };
  return { times: times.split(",").map((x) => x.trim()).filter(Boolean), ...(kind === "weekly" ? { weekdays } : {}) };
}

/** Overlap policies offered in the editor (assumed Temporal-style names; the backend refuses others). */
export const OVERLAP_POLICIES = [
  ["skip", "Skip a fire while the previous run is still going"],
  ["buffer_one", "Queue one fire until the previous run finishes"],
] as const;
