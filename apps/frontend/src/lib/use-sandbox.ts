"use client";

import { useCallback, useEffect, useState } from "react";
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

export function useSandbox<T>(mode: ApiMode, loader: () => Promise<T>) {
  const [attempt, setAttempt] = useState(0);
  // `src` records which loader produced the state: data fetched for a previous scope (e.g. another brand) is never
  // shown under the new one; it reads as loading until the new loader settles (Batch 9 integration finding).
  const [state, setState] = useState<SandboxState<T> & { src: () => Promise<T> }>({
    status: mode === "connected-sandbox" ? "loading" : "idle",
    data: null,
    error: null,
    src: loader,
  });

  useEffect(() => {
    if (mode !== "connected-sandbox") return;
    let cancelled = false;
    // a loader that refuses its arguments (a malformed id) throws before it returns a promise: that is an error state too
    new Promise<T>((resolve) => resolve(loader())).then(
      (data) => {
        if (!cancelled) setState({ status: "ok", data, error: null, src: loader });
      },
      (err: unknown) => {
        if (cancelled) return;
        const e =
          err instanceof SandboxApiError
            ? { message: err.message, error_code: err.errorCode, correlation_id: err.correlationId, retryable: err.retryable, status: err.status }
            : { message: err instanceof Error ? err.message : "Unknown error", error_code: "UNKNOWN", correlation_id: null, retryable: false, status: 0 };
        setState({ status: "error", data: null, error: e, src: loader });
      },
    );
    return () => {
      cancelled = true;
    };
  }, [mode, loader, attempt]);

  const retry = useCallback(() => {
    setState((s) => ({ status: "loading", data: null, error: null, src: s.src }));
    setAttempt((n) => n + 1);
  }, []);
  /** Re-fetch while keeping the current data on screen (no loading flash). */
  const refresh = useCallback(() => {
    setAttempt((n) => n + 1);
  }, []);
  const { src, ...current } = state;
  const view: SandboxState<T> =
    mode === "connected-sandbox" && src !== loader ? { status: "loading", data: null, error: null } : current;
  return { state: view, retry, refresh };
}

export function useRetryAll(...retries: (() => void)[]) {
  return useCallback(() => {
    for (const r of retries) r();
  }, [retries]);
}
