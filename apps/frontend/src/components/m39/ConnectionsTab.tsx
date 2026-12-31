"use client";

/**
 * Workspace → Channel connections (Mission 39 lane G; PROPOSED beyond RC4; sandbox, pre-T00).
 * - YouTube  GET /accounts?brand_id&platform=youtube · GET /youtube/connections?brand_id ·
 *            POST /youtube/accounts/{id}/oauth/start → (mock transport) POST /youtube/oauth/mock-consent → the
 *            /oauth/youtube/callback page → POST /youtube/oauth/callback; (real transport) the browser goes to
 *            Google's consent URL only. GET /youtube/accounts/{id}/health · POST …/refresh · POST …/revoke {reason}.
 * - Telegram and Facebook  ../channels/ChannelConnections (Mission 48).
 * - Capabilities  GET /publishing/capabilities (per platform: formats, scheduling, upload, thumbnails, analytics).
 * - WhatsApp  experimental gateway console; see WhatsAppPanel (sandbox/whatsapp_router.py; manual work order is the default).
 * Mission 47: a platform administrator works on the channels of the client that is chosen (tenant_id, recorded for both). Whoever then signs in at
 * Google must be the owner or a manager of the channel. Refresh tokens never reach the browser.
 */
import { useRouter } from "next/navigation";
import { useCallback, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import { accountsApi, type AccountRow } from "../../lib/multiclient-client";
import {
  PUBLISH_ROLES,
  YT_CALLBACK_PATH,
  callbackRedirectUri,
  isGoogleConsentUrl,
  publishingApi,
  rememberClient,
  scopeStatus,
  youtubeApi,
  type YouTubeConnectionView,
  type YouTubeHealthView,
} from "../../lib/publishing-client";
import type { YouTubeOAuthStartView } from "../../contracts/generated";
import { formatUtc, humanize } from "../../lib/format";
import { NOT_REPORTED, countText, reported } from "../../lib/reported";
import { roleBlock } from "../../lib/roles";
import { transportText } from "../../lib/plain-text";
import { useSandbox } from "../../lib/use-sandbox";
import { EmptyState, Notice, StatusBadge } from "../ui/primitives";
import { SectionState } from "../ui/resource";
import { useShellStatus } from "../shell/ShellStatus";
import { ActionStatus, ReasonDialog, RoleNote, useAction, type WorkspaceScope } from "../m37/common";
import { ChannelConnections } from "../channels/ChannelConnections";
import { ScopeTable } from "./ScopeTable";
import { ChannelProfiles } from "../m45/ChannelProfile";
import { ChannelPolicies } from "../m47/ChannelPolicies";
import { WhatsAppPanel } from "./WhatsAppPanel";

function avail<T>(p: Promise<T>) {
  return p.then((data) => ({ available: true as const, data }));
}

const YT_MANAGE = { anyOf: PUBLISH_ROLES.ytManage, what: "Connecting, refreshing or revoking a YouTube channel (a human action)" };

export function ConnectionsTab({ mode, scope, brandId }: { mode: ApiMode; scope: WorkspaceScope; brandId: string }) {
  const foreign = !!scope.tenantParam;
  const own = useShellStatus().portal.data?.portal === "client";
  const under = own ? "Accounts for publishing" : "Connected accounts"; // the name of that tab for this person
  const reader = !!scope.roles?.length && scope.roles.every((r) => r.startsWith("client_"));
  const technical = (
    <>
      <Capabilities mode={mode} />
      <WhatsAppPanel mode={mode} scope={scope} brandId={brandId} />
    </>
  );
  return (
    <div className="stack" data-testid="ws-connections">
      {foreign ? (
        <div data-testid="yt-foreign-tenant">
          <Notice tone="warn" icon="lock">
            <strong>You work on the channels of a client.</strong> Whoever signs in at Google must be the owner or a manager of the channel. If that is not you, let the client connect
            it in its own dashboard under Channel connections; never ask for a password. A WhatsApp channel is not signed in to: a person posts there by hand.
          </Notice>
        </div>
      ) : null}
      <YouTubeConnections mode={mode} scope={scope} brandId={brandId} under={under} />
      <ChannelConnections mode={mode} scope={scope} brandId={brandId} under={under} platform="telegram" />
      <ChannelConnections mode={mode} scope={scope} brandId={brandId} under={under} platform="facebook" />
      {foreign || scope.roles?.some((r) => r.startsWith("client_")) ? null : <ChannelProfiles mode={mode} brandId={brandId} under={under} />}
      {foreign || scope.roles?.some((r) => r.startsWith("client_")) ? null : <ChannelPolicies mode={mode} brandId={brandId} roles={scope.roles} under={under} />}
      {foreign || reader ? null : own ? (
        <details className="card fold" data-testid="ws-connections-more">
          <summary>What each platform can do, and WhatsApp test accounts</summary>
          <div className="card-body stack">{technical}</div>
        </details>
      ) : technical}
    </div>
  );
}

function YouTubeConnections({ mode, scope, brandId, under }: { mode: ApiMode; scope: WorkspaceScope; brandId: string; under: string }) {
  const client = scope.tenantParam;
  const loadAccounts = useCallback(() => avail(accountsApi.list(client, { brand_id: brandId, platform: "youtube", limit: 100 })), [brandId, client]);
  const accounts = useSandbox(mode, loadAccounts);
  const loadConns = useCallback(() => avail(youtubeApi.connections(brandId, client)), [brandId, client]);
  const conns = useSandbox(mode, loadConns);
  const block = client ? null : roleBlock(scope.roles, YT_MANAGE); // for another client only a Super Admin gets here
  return (
    <section className="card" aria-labelledby="yt-conn-h" data-testid="yt-connections">
      <div className="card-head">
        <div>
          <h2 id="yt-conn-h">YouTube channels</h2>
          <p>One connection per physical channel. Uploads go to a simulated Google connection until live uploads are switched on.</p>
        </div>
        <span className="badge badge-hold" data-testid="yt-live-off">Live uploads OFF</span>
      </div>
      <div className="card-body stack">
        <SectionState state={accounts.state} retry={accounts.retry} what="YouTube accounts" contract="GET /sandbox/v1/accounts?platform=youtube" testId="yt-accounts-state">
          {(a) => (
            <SectionState state={conns.state} retry={conns.retry} what="YouTube connections" contract="GET /sandbox/v1/youtube/connections" testId="yt-conns-state">
              {(c) => {
                const yt = (a.items as AccountRow[]).filter((x) => x.platform === "youtube");
                if (yt.length === 0)
                  return (
                    <EmptyState title="No YouTube account for this brand" testId="yt-empty">
                      Add a YouTube account under {under} first; then connect its channel here.
                    </EmptyState>
                  );
                return (
                  <ul className="list" data-testid="yt-account-list">
                    {yt.map((acc) => (
                      <YouTubeAccountRow
                        key={acc.account_id}
                        acc={acc}
                        conn={c.items.find((x) => x.account_id === acc.account_id) ?? null}
                        block={block}
                        client={client}
                        onChanged={() => {
                          conns.refresh();
                          accounts.refresh();
                        }}
                      />
                    ))}
                  </ul>
                );
              }}
            </SectionState>
          )}
        </SectionState>
        <RoleNote reason={block} testId="yt-role-note" />
      </div>
    </section>
  );
}

function YouTubeAccountRow({ acc, conn, block, client, onChanged }: { client: string | null; acc: AccountRow; conn: YouTubeConnectionView | null; block: string | null; onChanged: () => void }) {
  const act = useAction();
  const router = useRouter();
  const [start, setStart] = useState<YouTubeOAuthStartView | null>(null);
  const [health, setHealth] = useState<YouTubeHealthView | null>(null);
  const [revoking, setRevoking] = useState(false);
  const disabledPlatform = acc.platform_state !== undefined && acc.platform_state !== "ENABLED_PLANNING";
  const connected = conn?.status === "connected";
  const label = conn ? (conn.status === "connected" ? "Reconnect" : "Reconnect channel") : "Connect channel";
  const begin = () =>
    void act.run(async () => {
      const s = await youtubeApi.startOAuth(acc.account_id, callbackRedirectUri(window.location.origin), client);
      rememberClient(s.state, client);
      if (s.transport === "mock" || s.synthetic) {
        setStart(s);
        return "Simulated consent started. Nothing was sent to Google.";
      }
      if (!isGoogleConsentUrl(s.authorization_url)) throw new Error("The address for the consent is not one of Google; it was not opened.");
      window.location.assign(s.authorization_url);
      return "Opening Google's consent screen…";
    });
  const simulate = (s: YouTubeOAuthStartView) =>
    void act.run(async () => {
      const r = await youtubeApi.mockConsent(s.state, client);
      const q = new URLSearchParams({ state: r.state, code: r.code, bn_mock: "1" });
      router.push(`${YT_CALLBACK_PATH}?${q.toString()}`);
      return "Returning to the callback page with the simulated consent…";
    });
  const sc = scopeStatus(conn ? conn.granted_scopes : null);
  return (
    <li className="list-row stack" data-testid="yt-account" data-account={acc.account_id} data-status={conn?.status ?? "not_connected"} style={{ alignItems: "stretch" }}>
      <div className="row" style={{ justifyContent: "space-between", gap: "0.75rem", flexWrap: "wrap" }}>
        <div>
          <div className="cell-title">{acc.display_name || acc.handle || acc.account_id}</div>
          <div className="cell-sub">
            <code>{acc.account_id}</code> · {acc.connection_text}
          </div>
        </div>
        <div className="chip-row">
          {conn ? <StatusBadge value={conn.status === "connected" ? "ok" : conn.status} label={humanize(conn.status)} /> : <span className="badge badge-neutral">not connected</span>}
          {conn ? <span className="badge badge-warn" data-testid="yt-transport">{conn.transport === "mock" ? "SIMULATED transport" : `transport ${conn.transport}`}</span> : null}
        </div>
      </div>
      {conn ? (
        <dl className="kv" data-testid="yt-conn-detail">
          <dt>Channel</dt>
          <dd data-testid="yt-channel">
            {reported(conn.channel_title)} (<code>{conn.youtube_channel_id}</code>)
          </dd>
          <dt>Connected</dt>
          <dd>
            {formatUtc(conn.connected_at)} by <code>{conn.connected_by}</code>
          </dd>
          <dt>Access expires</dt>
          <dd>{conn.access_expires_at ? formatUtc(conn.access_expires_at) : NOT_REPORTED}</dd>
          <dt>Last refresh · health</dt>
          <dd data-testid="yt-last-health">
            {conn.last_refresh_at ? formatUtc(conn.last_refresh_at) : NOT_REPORTED} · {reported(conn.last_health_code)}
          </dd>
          <dt>Refresh token</dt>
          <dd>{conn.token_stored ? "stored encrypted by the system (never sent to this browser)" : "not stored"}</dd>
          {conn.status === "revoked" ? (
            <>
              <dt>Revoked</dt>
              <dd data-testid="yt-revoked">
                {conn.revoked_at ? formatUtc(conn.revoked_at) : NOT_REPORTED} by {reported(conn.revoked_by)} · provider revocation {reported(conn.provider_revocation)} · paused schedules{" "}
                {countText(conn.paused_schedules)}
              </dd>
            </>
          ) : null}
        </dl>
      ) : null}
      {conn ? <ScopeTable status={sc} testId="yt-scopes" /> : null}
      {disabledPlatform ? (
        <p className="small muted" data-testid="yt-platform-disabled">
          {acc.connection_text} It cannot be connected now.
        </p>
      ) : null}
      <div className="btn-row">
        <button type="button" className="btn btn-sm btn-primary" data-testid="yt-connect" disabled={!!block || act.busy || disabledPlatform || acc.status === "archived"} onClick={begin}>
          {label}
        </button>
        <button
          type="button"
          className="btn btn-sm"
          data-testid="yt-health"
          disabled={act.busy}
          onClick={() =>
            void act.run(async () => {
              const h = await youtubeApi.health(acc.account_id, client);
              setHealth(h);
              return `Health checked: ${h.readiness}.`;
            })
          }
        >
          Check health
        </button>
        <button
          type="button"
          className="btn btn-sm"
          data-testid="yt-refresh"
          disabled={!!block || act.busy || !connected}
          title={connected ? undefined : "Only a connected channel has a grant to refresh"}
          onClick={() =>
            void act.run(async () => {
              const h = await youtubeApi.refresh(acc.account_id, client);
              setHealth(h);
              onChanged();
              return `Grant refreshed by the system: ${h.readiness}.`;
            })
          }
        >
          Refresh grant
        </button>
        <button type="button" className="btn btn-sm btn-danger" data-testid="yt-revoke" disabled={!!block || act.busy || !conn || conn.status === "revoked"} onClick={() => setRevoking(true)}>
          Revoke
        </button>
      </div>
      {start ? (
        <div className="notice warn" data-testid="yt-mock-consent" role="region" aria-label="Simulated consent">
          <div className="stack" style={{ gap: "0.5rem" }}>
            <strong>SIMULATED: this is not Google&apos;s page.</strong>
            <span className="small">
              This step stands in for Google&apos;s page (it expires {formatUtc(start.expires_at)}). Requested
              scopes: {start.scopes.map((s) => s.replace("https://www.googleapis.com/auth/", "")).join(", ")}. Afterwards you come back here as after the real page.
            </span>
            <div className="btn-row">
              <button type="button" className="btn btn-sm btn-primary" data-testid="yt-mock-consent-go" disabled={act.busy} onClick={() => simulate(start)}>
                Give the simulated consent
              </button>
              <button type="button" className="btn btn-sm" data-testid="yt-mock-consent-cancel" onClick={() => setStart(null)}>
                Cancel
              </button>
            </div>
          </div>
        </div>
      ) : null}
      {health ? <HealthPanel h={health} /> : null}
      <ActionStatus a={act} testId="yt-action" />
      {revoking ? (
        <ReasonDialog
          title={`Revoke the YouTube grant for ${acc.display_name || acc.account_id}?`}
          confirmLabel="Revoke grant"
          tone="danger"
          busy={act.busy}
          testId="yt-revoke-dialog"
          onCancel={() => setRevoking(false)}
          onConfirm={(reason) =>
            void act
              .run(async () => {
                const r = await youtubeApi.revoke(acc.account_id, reason, client);
                return `Grant revoked (${r.status}); paused schedules: ${countText(r.paused_schedules)}.`;
              })
              .then(() => {
                setRevoking(false);
                onChanged();
              })
          }
        >
          <p>The permission is withdrawn, the stored access is deleted and the schedules of this account pause. Connecting again needs a new consent.</p>
        </ReasonDialog>
      ) : null}
    </li>
  );
}

function HealthPanel({ h }: { h: YouTubeHealthView }) {
  return (
    <div className="card card-pad" data-testid="yt-health-panel" data-readiness={h.readiness} data-healthy={String(h.healthy)}>
      <dl className="kv">
        <dt>Readiness</dt>
        <dd>
          <StatusBadge value={h.healthy ? "ok" : "degraded"} label={humanize(h.readiness)} />
        </dd>
        <dt>Configuration</dt>
        <dd>{humanize(h.config)}</dd>
        <dt>Account status</dt>
        <dd>{humanize(h.account_status)}</dd>
        <dt>Transport</dt>
        <dd>{transportText(h.transport)}</dd>
        <dt>Live</dt>
        <dd>
          {h.readiness === "CONNECTED_RELEASE_NEEDED" ? "Only what people released" : <span className="badge badge-hold">OFF</span>}
        </dd>
      </dl>
      {h.blockers.length ? (
        <ul className="small" data-testid="yt-health-blockers">
          {h.blockers.map((b) => (
            <li key={b.code}>
              <code>{b.code}</code> — {b.detail}
            </li>
          ))}
        </ul>
      ) : (
        <p className="small muted">No blockers reported.</p>
      )}
    </div>
  );
}

function yesNo(v: boolean): string {
  return v ? "yes" : "no";
}

function Capabilities({ mode }: { mode: ApiMode }) {
  const load = useCallback(() => avail(publishingApi.capabilities()), []);
  const caps = useSandbox(mode, load);
  return (
    <section className="card" aria-labelledby="caps-h" data-testid="pub-capabilities">
      <div className="card-head">
        <div>
          <h2 id="caps-h">Platform capabilities</h2>
          <p>What each connection can do. A platform that is switched off is refused before anything is sent.</p>
        </div>
      </div>
      <div className="card-body stack">
        <SectionState state={caps.state} retry={caps.retry} what="Publishing capabilities" contract="GET /sandbox/v1/publishing/capabilities" testId="caps-state">
          {(d) => (
            <>
              {d.items.length === 0 ? (
                <EmptyState title="No publishing adapter registered" testId="caps-empty" />
              ) : (
                <div className="table-wrap">
                  <table data-testid="caps-table">
                    <thead>
                      <tr>
                        <th scope="col">Platform</th>
                        <th scope="col">Formats</th>
                        <th scope="col">Native scheduling</th>
                        <th scope="col">Resumable upload</th>
                        <th scope="col">Thumbnails</th>
                        <th scope="col">Analytics</th>
                        <th scope="col">OAuth</th>
                        <th scope="col">Transport</th>
                      </tr>
                    </thead>
                    <tbody>
                      {d.items.map((c) => (
                        <tr key={c.platform} data-testid="caps-row" data-platform={c.platform}>
                          <td>
                            <div className="cell-title">{humanize(c.platform)}</div>
                            <div className="cell-sub">
                              adapter {c.adapter} · max {c.max_attempts} attempts · {c.delivery_queue} queue
                            </div>
                          </td>
                          <td className="small">{c.formats.join(", ") || "none"}</td>
                          <td>{yesNo(c.native_scheduling)}</td>
                          <td>{yesNo(c.resumable_upload)}</td>
                          <td>{yesNo(c.thumbnails)}</td>
                          <td>{yesNo(c.analytics)}</td>
                          <td>{yesNo(c.oauth)}</td>
                          <td>
                            {transportText(c.transport)}
                            {c.synthetic ? <span className="badge badge-warn"> test data</span> : null}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              <p className="small" data-testid="caps-disabled">
                Disabled platforms (provably denied): {d.disabled_platforms.length ? d.disabled_platforms.join(", ") : "none reported"} · live publishing{" "}
                <span className="badge badge-hold">OFF</span>
              </p>
            </>
          )}
        </SectionState>
      </div>
    </section>
  );
}
