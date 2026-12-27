/** Mission 45: events, search words and seasons a brand plans with (memory/brand_planning). Another person approves each entry. */
import type { PlanningDecisionIn, PlanningEntry, PlanningEntryIn, PlanningFiguresIn, PlanningList } from "../contracts/generated";
import type { Tone } from "./intelligence-use";
import { sandboxGet, sandboxPost } from "./sandbox-client";

export interface PlanningOf {
  tenant_id: string | null;
  brand_id: string;
}
const query = (of: PlanningOf) => new URLSearchParams(of.tenant_id ? { brand_id: of.brand_id, tenant_id: of.tenant_id } : { brand_id: of.brand_id });

export const planningApi = {
  list: (of: PlanningOf) => sandboxGet<PlanningList>(`planning?${query(of)}`),
  add: (body: PlanningEntryIn, key: string) => sandboxPost<PlanningEntry>("planning/entries", body, key),
  fromFigures: (body: PlanningFiguresIn, key: string) => sandboxPost<PlanningEntry>("planning/seasons/from-figures", body, key),
  decide: (id: string, body: PlanningDecisionIn, key: string) => sandboxPost<PlanningEntry>(`planning/entries/${encodeURIComponent(id)}/decision`, body, key),
};

export type PlanKind = PlanningEntry["kind"];
export const PLAN_KIND: Record<PlanKind, string> = { event: "Event with dates", word: "Search word", season: "All year or season" };
export type WordIntent = NonNullable<PlanningEntry["intent"]>;
export type WordPlace = NonNullable<PlanningEntry["place"]>;
export const WORD_INTENT: Record<WordIntent, string> = { learn: "to learn something", compare: "to compare", do: "to do something step by step", find: "to find an address or a provider" };
export const WORD_PLACE: Record<WordPlace, string> = { title: "The title", description: "The description", words: "The words of the piece", article: "An article", tags: "The tags" };
export const PLAN_STATE: Record<PlanningEntry["state"], { text: string; tone: Tone }> = {
  waiting: { text: "Waits for a second person", tone: "warn" },
  approved: { text: "Approved", tone: "ok" },
  rejected: { text: "Refused", tone: "idle" },
  withdrawn: { text: "Withdrawn", tone: "idle" },
};
export const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const LAST_DAY = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];

/** "06-15" reads "15 June". */
export const dayText = (d: string | null | undefined): string => (d ? `${Number(d.slice(3))} ${MONTHS[Number(d.slice(0, 2)) - 1]}` : "");

export interface PlanningForm {
  kind: PlanKind;
  title: string;
  language: string;
  dates: { from: string; to: string }[];
  lead_days: string;
  all_year: boolean;
  from: { month: string; day: string };
  to: { month: string; day: string };
  intent: WordIntent;
  place: WordPlace;
  source: string;
  remark: string;
}
export const EMPTY_PLAN: PlanningForm = { kind: "event", title: "", language: "en", dates: [{ from: "", to: "" }], lead_days: "21", all_year: true, from: { month: "1", day: "1" }, to: { month: "3", day: "31" }, intent: "learn", place: "title", source: "", remark: "" };

const dayOk = (d: { month: string; day: string }) => Number.isInteger(Number(d.day)) && Number(d.day) >= 1 && Number(d.day) <= LAST_DAY[Number(d.month) - 1];
const monthDay = (d: { month: string; day: string }) => `${d.month.padStart(2, "0")}-${d.day.trim().padStart(2, "0")}`;

export function planningErrors(f: PlanningForm): string[] {
  const out: string[] = [];
  if (f.title.trim().length < 2) out.push(f.kind === "season" ? "Name the subject." : f.kind === "word" ? "Write the search word." : "Name the event.");
  if (f.kind === "event") {
    if (f.dates.some((d) => !d.from || !d.to)) out.push("Every date needs a first and a last day.");
    else if (f.dates.some((d) => d.to < d.from)) out.push("The last day comes after the first day.");
    const lead = Number(f.lead_days);
    if (!f.lead_days.trim() || !Number.isInteger(lead) || lead < 0 || lead > 120) out.push("Days before: 0 to 120.");
  }
  if (f.kind === "season" && !f.all_year && !(dayOk(f.from) && dayOk(f.to))) out.push("Enter a day that exists in the month.");
  if (f.source.trim().length < 5) out.push("Say where you know it from, at least 5 characters.");
  return out;
}

export function planningBody(of: PlanningOf, f: PlanningForm): PlanningEntryIn {
  return {
    ...of,
    kind: f.kind,
    title: f.title.trim(),
    language: f.language,
    source: f.source.trim(),
    remark: f.remark.trim() || null,
    ...(f.kind === "event" ? { dates: f.dates, lead_days: Number(f.lead_days) } : {}),
    ...(f.kind === "word" ? { intent: f.intent, place: f.place } : {}),
    ...(f.kind === "season" ? { season: f.all_year ? { all_year: true } : { all_year: false, from_day: monthDay(f.from), to_day: monthDay(f.to) } } : {}),
  };
}

/** What the entry says, in one line. */
export function planSays(e: PlanningEntry): string {
  if (e.kind === "event") return `${e.dates.map((d) => (d.from === d.to ? d.from : `${d.from} to ${d.to}`)).join(", ")}; preferred from ${e.lead_days ?? 0} days before`;
  if (e.kind === "word") return `People search for this${e.intent ? ` ${WORD_INTENT[e.intent]}` : ""}${e.place ? `; meant for ${WORD_PLACE[e.place].toLowerCase()}` : ""}`;
  return e.all_year ? "Wanted all year" : `Seasonal, ${dayText(e.from_day)} to ${dayText(e.to_day)}`;
}
