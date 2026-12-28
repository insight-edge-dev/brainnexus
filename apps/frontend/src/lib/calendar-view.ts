/** What the content calendar shows and in whose time (Mission 45). Pure: the entries and every time come from the backend. */
import type { CalendarEntryOut } from "../contracts/generated";

export type Zone = "channel" | "mine" | "utc";
export type View = "week" | "month" | "list";
export const VIEWS: readonly View[] = ["week", "month", "list"];
export const ZONES: readonly Zone[] = ["channel", "mine", "utc"];

export const myZone = (): string => Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";

/** Day and time of an instant on the clock of a place. */
export function clockIn(instant: string, zone: string): { day: string; time: string } {
  const p: Record<string, string> = {};
  for (const x of new Intl.DateTimeFormat("en-GB", { timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(new Date(instant))) p[x.type] = x.value;
  return { day: `${p.year}-${p.month}-${p.day}`, time: `${p.hour}:${p.minute}` };
}

/** Where an entry stands in the calendar. Without a stored instant only the time of the channel is known. */
export function shownAt(e: Pick<CalendarEntryOut, "planned_date" | "slot_local" | "scheduled_at_utc">, zone: Zone, mine: string): { day: string; time: string } {
  if (zone === "channel" || !e.scheduled_at_utc) return { day: e.planned_date, time: e.slot_local };
  return clockIn(e.scheduled_at_utc, zone === "utc" ? "UTC" : mine);
}

export type Stand = "decision" | "draft" | "approved" | "scheduled" | "out" | "problem" | "cancelled";
export const STANDS: { value: Stand; label: string }[] = [
  { value: "draft", label: "Drafts" },
  { value: "decision", label: "Waiting for a decision" },
  { value: "approved", label: "Approved" },
  { value: "scheduled", label: "Scheduled, not published" },
  { value: "out", label: "Published or uploaded" },
  { value: "problem", label: "Needs attention" },
  { value: "cancelled", label: "Cancelled or withdrawn" },
];

/** One group for every entry. What a publication says goes before the state of the entry; a plan is never "published". */
export function standOf(e: Pick<CalendarEntryOut, "status" | "publication_progress" | "last_error" | "stopped">): Stand {
  if (e.status === "CANCELLED" || e.status === "DISCARDED") return "cancelled";
  const p = e.publication_progress?.key;
  if (p === "PUBLISHED" || p === "PUBLISHED_BY_HAND" || p === "UPLOADED_PRIVATE" || p === "UPLOADED_BY_APP" || p === "KEPT_PRIVATE" || p === "MADE_PUBLIC" || p === "CORRECTED") return "out";
  if (p === "WITHDRAWN") return "cancelled";
  if (p === "CORRECTING" || p === "APPROVE_AGAIN" || p === "PLAN_AGAIN" || p === "FAILED" || p === "UNKNOWN" || p === "NOT_POSTED") return "problem";
  if (p === "PLANNED" || p === "WAITING_FOR_RELEASE" || p === "RELEASED" || p === "WILL_BE_SENT" || p === "SENDING") return "scheduled";
  if (e.last_error || e.stopped) return "problem";
  if (e.status === "SCHEDULE_PREPARED") return "scheduled";
  if (e.status === "APPROVED") return "approved";
  return e.status === "PROPOSED" || e.status === "AWAITING_APPROVAL" ? "decision" : "draft";
}

export type EntryFilter = { platform: string; format: string; channel: string; stand: string };
export const NO_FILTER: EntryFilter = { platform: "", format: "", channel: "", stand: "" };

export function matches(e: CalendarEntryOut, f: EntryFilter): boolean {
  return (!f.platform || e.platform === f.platform) && (!f.format || e.format === f.format) && (!f.channel || e.channel_id === f.channel) && (!f.stand || standOf(e) === f.stand);
}

/** The settings of the page as its address keeps them: a reload and a shared link show the same. */
export function writeAddress(values: Record<string, string>, defaults: Record<string, string>): void {
  const u = new URL(window.location.href);
  for (const [k, v] of Object.entries(values)) {
    if (v && v !== defaults[k]) u.searchParams.set(k, v);
    else u.searchParams.delete(k);
  }
  window.history.replaceState(null, "", u);
}
