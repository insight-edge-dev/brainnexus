/** When a subject belongs to a season (Mission 45, criterion 12): what a person confirmed or the figures show, never a guess. */
import type { Optional } from "./optional";
import { optionalGet } from "./optional";

export interface Season {
  subject: string;
  state: "all_year" | "seasonal" | "not_known";
  from_day: string | null; // MM-DD; a season may run over the new year
  to_day: string | null;
  in_season: boolean | null;
  text: string;
  source: string | null;
  basis: "person" | "figures" | null;
  confirmed_by?: string | null;
  confirmed_at: string | null;
  waiting: boolean;
}
export interface SeasonList { brand_id: string; items: Season[] }

export const AT_ONCE = 50;
/** A subject as it is asked for and answered. */
export const asked = (s: string): string => s.trim().slice(0, 200);
const DAY = /^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$/;
const MONTH = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const dayText = (d: string): string => `${Number(d.slice(3))} ${MONTH[Number(d.slice(0, 2)) - 1]}`;

/** The addresses for the subjects on a page: each subject once, at most 50 in one question. */
export function seasonPaths(brand: string, subjects: readonly string[], tenant?: string | null): string[] {
  const all = [...new Set(subjects.map(asked).filter(Boolean))];
  const out: string[] = [];
  for (let i = 0; i < all.length; i += AT_ONCE) {
    const q = new URLSearchParams({ brand_id: brand });
    if (tenant) q.set("tenant_id", tenant);
    for (const s of all.slice(i, i + AT_ONCE)) q.append("subject", s);
    out.push(`planning/seasons?${q}`);
  }
  return out;
}

export async function readSeasons(brand: string, subjects: readonly string[], tenant?: string | null, fetchImpl: typeof fetch = fetch): Promise<Map<string, Season>> {
  const parts = await Promise.all(seasonPaths(brand, subjects, tenant).map((p): Promise<Optional<SeasonList>> => optionalGet<SeasonList>(p, "seasons of subjects", fetchImpl)));
  return new Map(parts.flatMap((p) => (p.available ? p.data.items.map((s) => [s.subject, s] as const) : [])));
}

/** Two or three words for a list. */
export function seasonWord(s: Season): string {
  if (s.state === "all_year") return "All year";
  if (s.state !== "seasonal") return "Season not known";
  return s.from_day && s.to_day && DAY.test(s.from_day) && DAY.test(s.to_day) ? `Season ${dayText(s.from_day)} to ${dayText(s.to_day)}` : "Seasonal";
}

/** Whether a day (YYYY-MM-DD) lies in the season; null where nothing can be said. */
export function inSeason(s: Season | undefined, day: string): boolean | null {
  if (!s || s.state === "not_known") return null;
  if (s.state === "all_year") return true;
  if (!s.from_day || !s.to_day || !DAY.test(s.from_day) || !DAY.test(s.to_day) || !/^\d{4}-\d{2}-\d{2}$/.test(day)) return null;
  const d = day.slice(5);
  return s.from_day <= s.to_day ? d >= s.from_day && d <= s.to_day : d >= s.from_day || d <= s.to_day;
}
