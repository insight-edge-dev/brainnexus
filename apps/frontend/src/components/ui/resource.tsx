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
