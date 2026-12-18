"use client";

import type { ApiMode } from "../../lib/mode";
import { SyntheticLabel } from "../SyntheticLabel";
import { ConnectionError } from "../ConnectionError";
import { sandboxApi } from "../../lib/sandbox-client";
import { useSandbox } from "../../lib/use-sandbox";
import { PLATFORM_ROWS, type PlatformState } from "../../mock/data";

const STATE_TEXT: Record<PlatformState, string> = {
  PLANNING_SCOPE_LIVE_OFF: "Planning scope / live OFF",
  OFF: "OFF",
  PENDING_OWNER_DECISION: "Pending owner decision",
};

function OfflinePlatforms() {
  return (
    <>
      <h1>Platforms</h1>
      <p>
        Approved planning scope: 7 WhatsApp + 3 YouTube channels. Every other platform is OFF. Live
        publishing is OFF for all rows. <SyntheticLabel />
      </p>
      <table data-testid="platform-table">
        <caption>Platform and channel status (synthetic placeholders)</caption>
        <thead>
          <tr>
            <th scope="col">Channel / platform</th>
            <th scope="col">Platform</th>
            <th scope="col">Status</th>
            <th scope="col">Live publishing</th>
          </tr>
        </thead>
        <tbody>
          {PLATFORM_ROWS.map((r) => (
            <tr key={r.id} data-testid="platform-row" data-platform={r.platform} data-state={r.state}>
              <th scope="row">{r.label}</th>
              <td>{r.platform}</td>
              <td>{STATE_TEXT[r.state]}</td>
              <td>
                <button type="button" disabled aria-label={`Enable live publishing for ${r.label} (disabled: live publishing OFF)`} data-testid="live-publish-control">
                  Enable live
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

function ConnectedPlatforms() {
  const { state, retry } = useSandbox("connected-sandbox", sandboxApi.channels);
  if (state.status === "error" && state.error) {
    return (
      <>
        <h1>Platforms</h1>
        <ConnectionError error={state.error} onRetry={retry} />
      </>
    );
  }
  if (state.status !== "ok" || !state.data) {
    return (
      <>
        <h1>Platforms</h1>
        <p role="status" data-testid="loading-state">Loading channels from the connected sandbox…</p>
      </>
    );
  }
  const items = state.data.items;
  return (
    <>
      <h1>Platforms</h1>
      <p>
        Channels from the local sandbox backend for the authenticated scope. Approved planning scope:
        7 WhatsApp + 3 YouTube channels. Every other platform is OFF. Live publishing is OFF for all
        rows. <SyntheticLabel />
      </p>
      {items.length === 0 ? (
        <p data-testid="empty-state">No channels in scope (empty state).</p>
      ) : (
        <table data-testid="platform-table">
          <caption>Platform and channel status (connected sandbox, synthetic)</caption>
          <thead>
            <tr>
              <th scope="col">Channel / platform</th>
              <th scope="col">Platform</th>
              <th scope="col">Status</th>
              <th scope="col">Live publishing</th>
            </tr>
          </thead>
          <tbody>
            {items.map((r) => {
              const st = r.state as PlatformState;
              return (
                <tr key={r.channel_id} data-testid="platform-row" data-platform={r.platform} data-state={r.state}>
                  <th scope="row">{r.label}</th>
                  <td>{r.platform}</td>
                  <td>{STATE_TEXT[st] ?? r.state}</td>
                  <td>
                    <button type="button" disabled aria-label={`Enable live publishing for ${r.label} (disabled: live publishing OFF)`} data-testid="live-publish-control">
                      Enable live
                    </button>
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

export function PlatformsView({ mode }: { mode: ApiMode }) {
  return mode === "offline-demo" ? <OfflinePlatforms /> : <ConnectedPlatforms />;
}
