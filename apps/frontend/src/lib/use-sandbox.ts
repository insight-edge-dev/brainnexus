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
  const [state, setState] = useState<SandboxState<T>>({
    status: mode === "connected-sandbox" ? "loading" : "idle",
    data: null,
    error: null,
  });

  useEffect(() => {
    if (mode !== "connected-sandbox") return;
    let cancelled = false;
    loader().then(
      (data) => {
        if (!cancelled) setState({ status: "ok", data, error: null });
      },
      (err: unknown) => {
        if (cancelled) return;
        const e =
          err instanceof SandboxApiError
            ? { message: err.message, error_code: err.errorCode, correlation_id: err.correlationId, retryable: err.retryable, status: err.status }
            : { message: err instanceof Error ? err.message : "Unknown error", error_code: "UNKNOWN", correlation_id: null, retryable: false, status: 0 };
        setState({ status: "error", data: null, error: e });
      },
    );
    return () => {
      cancelled = true;
    };
  }, [mode, loader, attempt]);

  const retry = useCallback(() => {
    setState({ status: "loading", data: null, error: null });
    setAttempt((n) => n + 1);
  }, []);
  /** Re-fetch while keeping the current data on screen (no loading flash). */
  const refresh = useCallback(() => {
    setAttempt((n) => n + 1);
  }, []);
  return { state, retry, refresh };
}

export function useRetryAll(...retries: (() => void)[]) {
  return useCallback(() => {
    for (const r of retries) r();
  }, [retries]);
}
