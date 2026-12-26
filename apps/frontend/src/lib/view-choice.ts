"use client";

/**
 * Mission 45: the period and the client or brand a person looks at stay the same from page to page. They are kept in this
 * browser only and choose what is asked for; the server decides what the account may read.
 */
import { useCallback, useSyncExternalStore } from "react";

export const PERIOD_DAYS = [1, 7, 30] as const;
export type PeriodDays = (typeof PERIOD_DAYS)[number];
export type Chosen = { tenant: string | null; client: string | null; brand: string | null; brandName: string | null };
const EVERYTHING: Chosen = { tenant: null, client: null, brand: null, brandName: null };
const PERIOD = "bn_view_period", SCOPE = "bn_view_scope", EVENT = "bn:view-choice";

const read = (store: "localStorage" | "sessionStorage", key: string): string | null => {
  try {
    return window[store].getItem(key);
  } catch {
    return null; // a browser that keeps nothing: the choice holds for this page
  }
};
const write = (store: "localStorage" | "sessionStorage", key: string, v: string) => {
  try {
    window[store].setItem(key, v);
  } catch {
    /* as above */
  }
  window.dispatchEvent(new Event(EVENT));
};
const subscribe = (f: () => void) => {
  window.addEventListener(EVENT, f);
  window.addEventListener("storage", f);
  return () => {
    window.removeEventListener(EVENT, f);
    window.removeEventListener("storage", f);
  };
};

export const periodFrom = (raw: string | null): PeriodDays => PERIOD_DAYS.find((d) => String(d) === raw) ?? 7;
export function chosenFrom(raw: string | null): Chosen {
  try {
    const o = JSON.parse(raw ?? "null") as Record<string, unknown> | null;
    const s = (k: string) => (typeof o?.[k] === "string" ? (o[k] as string) : null);
    const tenant = s("tenant"), brand = s("brand");
    return o && (tenant || brand) ? { tenant, client: s("client"), brand, brandName: s("brandName") } : EVERYTHING;
  } catch {
    return EVERYTHING;
  }
}

export function usePeriod(): [PeriodDays, (d: PeriodDays) => void] {
  const raw = useSyncExternalStore(subscribe, () => read("localStorage", PERIOD), () => null);
  return [periodFrom(raw), useCallback((d: PeriodDays) => write("localStorage", PERIOD, String(d)), [])];
}

export function useChosen(): [Chosen, (c: Partial<Chosen>) => void] {
  const raw = useSyncExternalStore(subscribe, () => read("sessionStorage", SCOPE), () => null);
  return [chosenFrom(raw), useCallback((c: Partial<Chosen>) => write("sessionStorage", SCOPE, JSON.stringify({ ...EVERYTHING, ...c })), [])];
}
