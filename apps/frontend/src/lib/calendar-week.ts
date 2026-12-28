/**
 * The entries the content calendar shows when it is opened (today and the six days after it), counted for the start page of a client
 * (Mission 45). A piece can stand in the calendar long before it has a publishing time: the start page says both.
 */
import { useCallback } from "react";
import { addDays } from "./calendar-days";
import { isoDay } from "./platform-forms";
import { sandboxApi } from "./sandbox-client";
import { useSandbox } from "./use-sandbox";

/** Entries somebody still works on; cancelled and discarded ones stand in the calendar only as a memory. */
export const ACTIVE = new Set(["PROPOSED", "PLANNED", "DRAFTING", "AWAITING_APPROVAL", "APPROVED", "REJECTED", "SCHEDULE_PREPARED"]);

export interface CalendarWeek { entries: number; timed: number }

/** `brand`: the chosen brand, or every brand the account may read. `null` while it is read, when it cannot be read, or when `on` is false. */
export function useCalendarWeek(brand: string | null, on: boolean): CalendarWeek | null {
  const load = useCallback(async (): Promise<CalendarWeek | null> => {
    if (!on) return null;
    const today = isoDay(Date.now());
    const brands = brand ? [brand] : (await sandboxApi.brands()).items.map((b) => b.brand_id);
    const lists = await Promise.all(brands.map((b) => sandboxApi.calendarEntries(b, today, addDays(today, 6))));
    const entries = lists.flatMap((l) => l.items).filter((e) => ACTIVE.has(e.status));
    return { entries: entries.length, timed: entries.filter((e) => e.publication_planned_for || e.status === "SCHEDULE_PREPARED").length };
  }, [brand, on]);
  return useSandbox("connected-sandbox", load).state.data ?? null;
}
