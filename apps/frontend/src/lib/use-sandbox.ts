"use client";

import { useCallback, useEffect, useId, useRef, useState, useSyncExternalStore } from "react";
import type { ApiMode } from "./mode";
import { SandboxApiError } from "./sandbox-client";

export interface SandboxErrorInfo {
  message: string;
  error_code: string;
  correlation_id: string | null;
  retryable: boolean;
  status: number;
}

export interface SandboxState<T> {
  status: "idle" | "loading" | "ok" | "error";
  data: T | null;
  error: SandboxErrorInfo | null;
}

/** The read may work again by itself: no answer, the backend starting again, or it asked to slow down. */
export const passes = (e: SandboxErrorInfo): boolean => e.status === 0 || e.status === 408 || e.status === 429 || e.status >= 500;

/** What `poll` found when it could not read: the last answer stays on screen, with the time it is from. */
export interface Lost {
  error: SandboxErrorInfo;
  /** when the data on screen was read (ms) */
  since: number;
  tries: number;
}

/** Mission 45: every read of the open page that shows an old answer because it could not be repeated, with the time that
 *  answer is from. One place says so for the whole page (`OldBanner`), also where a view does not say it itself. */
const oldReads = new Map<string, number>();
const watchers = new Set<() => void>();
function setOld(id: string, since: number | null) {
  if ((oldReads.get(id) ?? null) === since) return;
  if (since === null) oldReads.delete(id);
  else oldReads.set(id, since);
  for (const w of watchers) w();
}
const oldest = (): number => (oldReads.size ? Math.min(...oldReads.values()) : 0);
const watchOld = (w: () => void) => {
  watchers.add(w);
  return () => void watchers.delete(w);
};
/** Since when something on the page is old (ms), or 0 while everything is as it was last read. */
export const useOldSince = (): number => useSyncExternalStore(watchOld, oldest, () => 0);

export function useSandbox<T>(mode: ApiMode, loader: () => Promise<T>) {
  const [attempt, setAttempt] = useState(0);
  // `src` records which loader produced the state: data fetched for a previous scope (e.g. another brand) is never
  // shown under the new one; it reads as loading until the new loader settles (Batch 9 integration finding).
  const [state, setState] = useState<SandboxState<T> & { src: () => Promise<T>; at: number; lost: Lost | null }>({
    status: mode === "connected-sandbox" ? "loading" : "idle",
    data: null,
    error: null,
    src: loader,
    at: 0,
    lost: null,
  });
  const busy = useRef(false); // a read is on its way
  const soft = useRef(false); // and it repeats an earlier one by itself

  useEffect(() => {
    if (mode !== "connected-sandbox") return;
    let cancelled = false;
    const quiet = soft.current;
    soft.current = false;
    busy.current = true;
    // a loader that refuses its arguments (a malformed id) throws before it returns a promise: that is an error state too
    new Promise<T>((resolve) => resolve(loader())).then(
      (data) => {
        if (cancelled) return;
        busy.current = false;
        setState({ status: "ok", data, error: null, src: loader, at: Date.now(), lost: null });
      },
      (err: unknown) => {
        if (cancelled) return;
        busy.current = false;
        const e =
          err instanceof SandboxApiError
            ? { message: err.message, error_code: err.errorCode, correlation_id: err.correlationId, retryable: err.retryable, status: err.status }
            : { message: err instanceof Error ? err.message : "Unknown error", error_code: "UNKNOWN", correlation_id: null, retryable: false, status: 0 };
        setState((s) =>
          quiet && s.src === loader && s.data !== null && passes(e)
            ? { ...s, lost: { error: e, since: s.at, tries: (s.lost?.tries ?? 0) + 1 } }
            : { status: "error", data: null, error: e, src: loader, at: 0, lost: null },
        );
      },
    );
    return () => {
      cancelled = true;
    };
  }, [mode, loader, attempt]);

  const retry = useCallback(() => {
    setState((s) => ({ status: "loading", data: null, error: null, src: s.src, at: 0, lost: null }));
    setAttempt((n) => n + 1);
  }, []);
  /** Re-fetch while keeping the current data on screen (no loading flash). */
  const refresh = useCallback(() => {
    setAttempt((n) => n + 1);
  }, []);
  /** The same for a view that follows by itself: a read that is still on its way is not started again, and a broken
   *  connection keeps what is on screen (`lost` says since when) until a later read works. */
  const poll = useCallback(() => {
    if (busy.current) return;
    soft.current = true;
    setAttempt((n) => n + 1);
  }, []);
  const { src, lost, status, data, error } = state;
  const id = useId();
  const since = src === loader && lost ? lost.since : null;
  useEffect(() => setOld(id, since), [id, since]);
  useEffect(() => () => setOld(id, null), [id]);
  const view: SandboxState<T> =
    mode === "connected-sandbox" && src !== loader ? { status: "loading", data: null, error: null } : { status, data, error };
  return { state: view, retry, refresh, poll, lost: src === loader ? lost : null };
}

export function useRetryAll(...retries: (() => void)[]) {
  return useCallback(() => {
    for (const r of retries) r();
  }, [retries]);
}
