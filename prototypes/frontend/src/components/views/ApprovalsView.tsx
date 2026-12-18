"use client";

import type { ApiMode } from "../../lib/mode";
import { SyntheticLabel } from "../SyntheticLabel";
import { ConnectionError } from "../ConnectionError";
import { sandboxApi } from "../../lib/sandbox-client";
import { useSandbox } from "../../lib/use-sandbox";
import { approvalDecision, configuredApprover } from "../../lib/policy";
import { APPROVAL_QUEUE } from "../../mock/data";

function OfflineApprovals() {
  const approver = configuredApprover();
  return (
    <>
      <h1>Approvals</h1>
      <p data-testid="approver-status">
        Named human approver: <strong>{approver ?? "not configured (PENDING)"}</strong>. AI review never
        replaces the required independent human review.
      </p>
      <table>
        <caption>
          Approval queue <SyntheticLabel />
        </caption>
        <thead>
          <tr>
            <th scope="col">Item</th>
            <th scope="col">Channel</th>
            <th scope="col">Classification</th>
            <th scope="col">Requested (UTC)</th>
            <th scope="col">Action</th>
          </tr>
        </thead>
        <tbody>
          {APPROVAL_QUEUE.map((item) => {
            const d = approvalDecision(item, approver);
            const reasonId = `reason-${item.approval_id}`;
            return (
              <tr key={item.approval_id} data-testid="approval-row" data-kind={item.kind}>
                <th scope="row">
                  {item.title} <SyntheticLabel />
                </th>
                <td>{item.channel_label}</td>
                <td>
                  {item.kind === "regulated" && <span className="badge badge-regulated">REGULATED</span>}
                  {item.kind === "signal" && (
                    <>
                      <span className="badge badge-regulated">REGULATED</span>{" "}
                      <span className="badge badge-hold" data-testid="hold-badge">HOLD</span>
                    </>
                  )}
                  {item.kind === "content" && "Standard"}
                </td>
                <td><time dateTime={item.requested_at}>{item.requested_at}</time></td>
                <td>
                  <button
                    type="button"
                    disabled={!d.approvable}
                    aria-describedby={d.approvable ? undefined : reasonId}
                    aria-label={`Approve ${item.title}`}
                    data-testid="approve-button"
                  >
                    Approve
                  </button>
                  {!d.approvable && (
                    <span id={reasonId} className="reason">{d.reason}</span>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </>
  );
}

function ConnectedApprovals() {
  const { state, retry } = useSandbox("connected-sandbox", sandboxApi.approvals);
  if (state.status === "error" && state.error) {
    return (
      <>
        <h1>Approvals</h1>
        <ConnectionError error={state.error} onRetry={retry} />
      </>
    );
  }
  if (state.status !== "ok" || !state.data) {
    return (
      <>
        <h1>Approvals</h1>
        <p role="status" data-testid="loading-state">Loading approvals from the connected sandbox…</p>
      </>
    );
  }
  const items = state.data.items;
  return (
    <>
      <h1>Approvals</h1>
      <p data-testid="approver-status">
        Sandbox approver role: <strong>sandbox_approver (backend role, synthetic only)</strong>. A
        sandbox approval can only produce a mock receipt; it is never real evidence.
      </p>
      {items.length === 0 ? (
        <p data-testid="empty-state">No approvals in this scope (empty state).</p>
      ) : (
        <table>
          <caption>
            Approval queue (connected sandbox) <SyntheticLabel />
          </caption>
          <thead>
            <tr>
              <th scope="col">Item</th>
              <th scope="col">Scope</th>
              <th scope="col">Classification</th>
              <th scope="col">Requested (UTC)</th>
              <th scope="col">Decision</th>
            </tr>
          </thead>
          <tbody>
            {items.map((item) => {
              const reasonId = `reason-${item.approval_id}`;
              const reason =
                item.kind === "signal"
                  ? "HOLD — buy/sell signal content is not approvable"
                  : item.decision !== "PENDING"
                    ? `Already ${item.decision} (synthetic)`
                    : "Sandbox approval is a backend sandbox_approver action (synthetic mock receipt only)";
              return (
                <tr key={item.approval_id} data-testid="approval-row" data-kind={item.kind}>
                  <th scope="row">
                    {item.title} <SyntheticLabel />
                  </th>
                  <td>
                    {item.brand_id ?? "—"} / {item.property_id ?? "—"}
                  </td>
                  <td>
                    {item.kind === "regulated" && <span className="badge badge-regulated">REGULATED</span>}
                    {item.kind === "signal" && (
                      <>
                        <span className="badge badge-regulated">REGULATED</span>{" "}
                        <span className="badge badge-hold" data-testid="hold-badge">HOLD</span>
                      </>
                    )}
                    {item.kind === "content" && "Standard"}
                  </td>
                  <td><time dateTime={item.requested_at}>{item.requested_at}</time></td>
                  <td>
                    {item.decision}
                    <button
                      type="button"
                      disabled
                      aria-describedby={reasonId}
                      aria-label={`Approve ${item.title}`}
                      data-testid="approve-button"
                    >
                      Approve
                    </button>
                    <span id={reasonId} className="reason">{reason}</span>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </>
  );
}

export function ApprovalsView({ mode }: { mode: ApiMode }) {
  return mode === "offline-demo" ? <OfflineApprovals /> : <ConnectedApprovals />;
}
