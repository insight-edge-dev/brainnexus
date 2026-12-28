"use client";

/**
 * Mission 45, T16: what a person typed in a form and has not saved yet. It stays in this browser tab, per person, also when
 * the page is left or loaded again, and goes away when it is saved, when it is typed back, or at sign-out. If somebody else
 * changed the same answers in the meantime, the stored ones count and the old entries are dropped.
 */
import { useState } from "react";

const PREFIX = "bn_kept:";

function store(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.sessionStorage;
  } catch {
    return null; // storage is switched off: the form then works without a memory
  }
}

function read<T>(key: string, base: string): T | null {
  try {
    const raw = JSON.parse(store()?.getItem(PREFIX + key) ?? "null") as { base: string; value: T } | null;
    if (raw && raw.base !== base) forget(key);
    return raw && raw.base === base ? raw.value : null;
  } catch {
    return null;
  }
}

/** Like useState for one whole form. `start` is what is stored; give the form a `key` made of it, so that a saved form begins anew. */
export function useKept<T>(key: string, start: T): [T, (next: T) => void] {
  const base = JSON.stringify(start);
  const [value, setValue] = useState<T>(() => read<T>(key, base) ?? start);
  const set = (next: T) => {
    setValue(next);
    try {
      if (JSON.stringify(next) === base) store()?.removeItem(PREFIX + key);
      else store()?.setItem(PREFIX + key, JSON.stringify({ base, value: next }));
    } catch {
      /* full or switched off: what was typed is still on the page */
    }
  };
  return [value, set];
}

export function isKept(key: string): boolean {
  return !!store()?.getItem(PREFIX + key);
}

export function forget(key: string): void {
  store()?.removeItem(PREFIX + key);
}

/** Who was signed in on the page before: only so that the header and the menu need not wait for the answer. It opens nothing;
 *  what a person may see and do is asked of the server every time. */
const WHO = `${PREFIX}who`;
export const keptWho = (): string | null => store()?.getItem(WHO) ?? null;
export function keepWho(v: unknown): void {
  try {
    store()?.setItem(WHO, JSON.stringify(v));
  } catch {
    /* the header then waits for the answer */
  }
}
export function forgetWho(): void {
  store()?.removeItem(WHO);
}

export function forgetAll(): void {
  const s = store();
  for (const k of s ? Object.keys(s) : []) if (k.startsWith(PREFIX)) s?.removeItem(k);
}
