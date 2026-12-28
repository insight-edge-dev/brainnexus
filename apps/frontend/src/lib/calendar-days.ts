/** Calendar days as plain ISO dates (no clock, no time zone): the ranges the content calendar shows (Mission 45). */

export function addDays(day: string, n: number): string {
  const d = new Date(`${day}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

/** The first day of the month `n` months away from the month of `day`. */
export function monthStart(day: string, n = 0): string {
  const d = new Date(`${day.slice(0, 7)}-01T00:00:00Z`);
  d.setUTCMonth(d.getUTCMonth() + n);
  return d.toISOString().slice(0, 10);
}

/** Whole weeks, Monday first, that cover the month of `day`. */
export function monthDays(day: string): string[] {
  const first = monthStart(day);
  const from = addDays(first, -((new Date(`${first}T00:00:00Z`).getUTCDay() + 6) % 7));
  const next = monthStart(day, 1);
  const days: string[] = [];
  for (let d = from; d < next || days.length % 7 !== 0; d = addDays(d, 1)) days.push(d);
  return days;
}

export const monthName = (day: string): string => new Date(`${day}T00:00:00Z`).toLocaleDateString("en-GB", { month: "long", year: "numeric", timeZone: "UTC" });
export const dayName = (day: string): string => new Date(`${day}T00:00:00Z`).toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" });

/** The day so many days from today, for asking a list around now. */
export const dayFromNow = (days: number): string => new Date(Date.now() + days * 86_400_000).toISOString().slice(0, 10);
