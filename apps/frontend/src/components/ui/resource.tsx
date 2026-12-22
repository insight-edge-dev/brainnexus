"use client";

/**
 * Shared loading / error / unavailable states for the console pages (Batch 6 lane G).
 *
 * <ResourceGate> renders exactly one of: the connection error (first failed resource, Retry re-runs all of them),
 * the loading skeleton (until every resource has data) or its children. It never renders partial or mock data in
 * Connected Sandbox Mode. <ApiUnavailable> is the honest state for an endpoint the backend does not have (HTTP 404/
 * 405): nothing is assumed, no sample is shown in its place.
 */
import type { ReactNode } from "react";
import type { SandboxState } from "../../lib/use-sandbox";
import { ConnectionError } from "../ConnectionError";
import { Icon } from "./Icon";
import { LoadingState } from "./primitives";

export interface GateResource {
  state: SandboxState<unknown>;
  retry: () => void;
}

export function ResourceGate({
  resources,
  header,
  loadingLabel,
  rows = 2,
  kpis = 0,
  children,
}: {
  resources: GateResource[];
  header: ReactNode;
  loadingLabel: string;
  rows?: number;
  kpis?: number;
  children: () => ReactNode;
}) {
  const failed = resources.find((r) => r.state.status === "error" && r.state.error);
  if (failed?.state.error) {
    return (
      <>
        {header}
        <ConnectionError error={failed.state.error} onRetry={() => resources.forEach((r) => r.retry())} />
      </>
    );
  }
  if (resources.some((r) => r.state.data === null || r.state.data === undefined)) {
    return (
      <>
        {header}
        <LoadingState label={loadingLabel} rows={rows} kpis={kpis} />
      </>
    );
  }
  return <>{children()}</>;
}

/** An endpoint the backend does not provide in this build. `contract` names the endpoint that would be needed. */
export function ApiUnavailable({ what, reason, contract, testId = "api-unavailable", children }: { what: string; reason: string; contract?: string; testId?: string; children?: ReactNode }) {
  return (
    <div className="notice warn" data-testid={testId} data-state="UNAVAILABLE">
      <Icon name="ban" size={16} />
      <div>
        <strong>{what} is not available in this build.</strong> {reason}.
        {contract ? (
          <>
            {" "}Needed contract: <code data-testid="api-unavailable-contract">{contract}</code>.
          </>
        ) : null}{" "}
        Nothing is assumed and no sample data is shown in its place.
        {children}
      </div>
    </div>
  );
}

/**
 * One optional section inside a page: its own loading line, inline error (403 is shown as "not permitted for this
 * principal", never retried silently), the absent-endpoint state, or its children. Other sections keep rendering.
 */
export function SectionState<T>({
  state,
  retry,
  what,
  contract,
  testId,
  children,
}: {
  state: SandboxState<{ available: true; data: T } | { available: false; reason: string }>;
  retry: () => void;
  what: string;
  contract: string;
  testId: string;
  children: (data: T) => ReactNode;
}) {
  if (state.status === "error" && state.error) {
    const e = state.error;
    const forbidden = e.status === 403;
    // Mission 39 lane G: a structured 404 (e.g. ACCOUNT_NOT_FOUND) is "not found", not a load failure to retry.
    if (e.status === 404)
      return (
        <div className="notice warn" data-testid={testId} data-state="NOT_FOUND">
          <Icon name="search" size={16} />
          <div>
            {what}: not found ({e.message}, <code>{e.error_code}</code>). Nothing is shown instead.
          </div>
        </div>
      );
    return (
      <div className={`notice ${forbidden ? "warn" : "bad"}`} data-testid={testId} data-state={forbidden ? "FORBIDDEN" : "ERROR"}>
        <Icon name={forbidden ? "lock" : "alert"} size={16} />
        <div>
          {forbidden ? (
            <>
              {what}: not permitted for this principal ({e.message}). The backend decides scope; nothing is shown instead.
            </>
          ) : (
            <>
              {what} could not be loaded: {e.message} (<code>{e.error_code}</code>).{" "}
              <button type="button" className="btn btn-sm" onClick={retry}>
                Retry
              </button>
            </>
          )}
        </div>
      </div>
    );
  }
  const d = state.data;
  if (!d) {
    return (
      <p className="muted" data-testid={testId} data-state="LOADING" role="status">
        <span className="spinner" aria-hidden="true" /> Loading {what.toLowerCase()}…
      </p>
    );
  }
  if (!d.available) return <ApiUnavailable what={what} reason={d.reason} contract={contract} testId={testId} />;
  return <>{children(d.data)}</>;
}
