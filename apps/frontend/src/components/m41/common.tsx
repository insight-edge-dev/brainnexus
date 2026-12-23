"use client";

/**
 * Mission 41 lane A shared pieces (operator-approved, beyond RC4). Connected Sandbox Mode only: nothing here renders
 * sample data. Missing values read "not reported", never 0.
 */
import type { ReactNode } from "react";
import type { SandboxState } from "../../lib/use-sandbox";
import { ConnectionError } from "../ConnectionError";
import { LoadingState } from "../ui/primitives";

/** One section's loading / error (403 "not permitted", 404 "not found", else Retry) / data. */
export function SectionGate<T>({
  state,
  retry,
  what,
  testId,
  rows = 2,
  children,
}: {
  state: SandboxState<T>;
  retry: () => void;
  what: string;
  testId: string;
  rows?: number;
  children: (data: T) => ReactNode;
}) {
  if (state.status === "error" && state.error) {
    return (
      <div data-testid={testId} data-state="ERROR" style={{ padding: "0 1.25rem 1rem" }}>
        <ConnectionError error={state.error} onRetry={retry} />
      </div>
    );
  }
  if (state.data === null || state.data === undefined) {
    return (
      <div data-testid={testId} data-state="LOADING" style={{ padding: "0 1.25rem 1rem" }}>
        <LoadingState label={`Loading ${what.toLowerCase()}…`} rows={rows} />
      </div>
    );
  }
  return <>{children(state.data)}</>;
}

/** One label / value pair inside a <dl className="kv">; null or empty values read "not reported". */
export function Kv({ label, value, testId, mono = false }: { label: string; value: ReactNode; testId?: string; mono?: boolean }) {
  const empty = value === null || value === undefined || value === "";
  return (
    <>
      <dt>{label}</dt>
      <dd data-testid={testId} className={mono ? "mono" : undefined}>
        {empty ? "not reported" : value}
      </dd>
    </>
  );
}
