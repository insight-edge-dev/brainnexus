"use client";

/**
 * /oauth/youtube/callback (Mission 39 lane G): the OAuth redirect URI page. Google (or, in the sandbox, the mock
 * consent step) sends the browser here with `state` + `code` (or `state` + `error`). The page posts them once to
 * POST /sandbox/v1/youtube/oauth/callback together with this page's own redirect URI (the backend requires an exact
 * match with the URI the flow was started with), then removes them from the address bar so a reload cannot replay
 * them. The authorization code is exchanged by the backend; tokens never reach the browser, and nothing is stored here.
 */
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import { callbackRedirectUri, parseCallback, scopeStatus, youtubeApi, type YouTubeConnectionView } from "../../lib/publishing-client";
import { formatUtc } from "../../lib/format";
import { reported } from "../../lib/reported";
import { Notice, PageHeader, StatusBadge } from "../ui/primitives";
import { ActionError, ConnectedOnly } from "../m37/common";
import { ScopeTable } from "./ScopeTable";

type Phase = { kind: "reading" } | { kind: "missing" } | { kind: "posting"; mock: boolean } | { kind: "done"; c: YouTubeConnectionView; mock: boolean } | { kind: "failed"; error: unknown; mock: boolean; denied: boolean };

function Header() {
  return (
    <PageHeader
      eyebrow="Connected accounts · YouTube"
      title="Finishing the YouTube connection"
      subtitle="The backend checks the single-use state, exchanges the code and stores the grant encrypted. Tokens never reach this browser. Live uploads stay OFF."
    />
  );
}

export function YouTubeCallbackView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo")
    return (
      <>
        <Header />
        <ConnectedOnly what="The YouTube connection callback" />
      </>
    );
  return <Connected />;
}

function Connected() {
  const [phase, setPhase] = useState<Phase>({ kind: "reading" });
  const sent = useRef(false);
  useEffect(() => {
    if (sent.current) return;
    sent.current = true;
    const q = parseCallback(window.location.search);
    // Never leave the code or state in the address bar or history (a reload must not replay them).
    try {
      window.history.replaceState(null, "", window.location.pathname);
    } catch {
      /* ignore */
    }
    const state = q.state;
    const redirect_uri = callbackRedirectUri(window.location.origin);
    void Promise.resolve().then(() => {
      if (!state) {
        setPhase({ kind: "missing" });
        return;
      }
      setPhase({ kind: "posting", mock: q.mock });
      return youtubeApi.callback({ state, ...(q.error ? { error: q.error } : { code: q.code }), redirect_uri }).then(
        (c) => setPhase({ kind: "done", c, mock: q.mock }),
        (error: unknown) => setPhase({ kind: "failed", error, mock: q.mock, denied: !!q.error }),
      );
    });
  }, []);

  const mockBadge =
    phase.kind !== "reading" && phase.kind !== "missing" && phase.mock ? (
      <span className="badge badge-warn" data-testid="yt-cb-mock">SANDBOX MOCK consent</span>
    ) : null;

  return (
    <>
      <Header />
      <section className="card" aria-labelledby="yt-cb-h" data-testid="yt-callback" data-phase={phase.kind}>
        <div className="card-head">
          <h2 id="yt-cb-h">Connection result</h2>
          {mockBadge}
        </div>
        <div className="card-body stack">
          {phase.kind === "reading" || phase.kind === "posting" ? (
            <p className="muted" role="status" data-testid="yt-cb-posting">
              <span className="spinner" aria-hidden="true" /> Sending the result to the backend…
            </p>
          ) : null}
          {phase.kind === "missing" ? (
            <div role="alert" data-testid="yt-cb-missing">
              <Notice tone="bad">
                This page was opened without an OAuth <code>state</code>. Nothing was sent to the backend. Start the connection again from the client workspace.
              </Notice>
            </div>
          ) : null}
          {phase.kind === "failed" ? (
            <>
              {phase.denied ? (
                <Notice tone="warn">Consent was declined or failed on the provider&apos;s screen. The backend recorded the refusal; nothing was connected.</Notice>
              ) : null}
              <ActionError error={phase.error} testId="yt-cb-error" />
            </>
          ) : null}
          {phase.kind === "done" ? <Result c={phase.c} /> : null}
          <div>
            <Link href="/workspace?tab=connections" className="btn btn-sm" data-testid="yt-cb-back">
              Back to connected accounts
            </Link>
          </div>
        </div>
      </section>
    </>
  );
}

function Result({ c }: { c: YouTubeConnectionView }) {
  const sc = scopeStatus(c.granted_scopes);
  return (
    <div className="stack" data-testid="yt-cb-done" data-status={c.status}>
      <div role="status">
        <Notice tone={c.status === "connected" ? "ok" : "warn"}>
          Channel <strong data-testid="yt-cb-channel">{reported(c.channel_title)}</strong> (<code>{c.youtube_channel_id}</code>) is <strong>{c.status}</strong> for account{" "}
          <code>{c.account_id}</code>.
        </Notice>
      </div>
      <dl className="kv">
        <dt>Status</dt>
        <dd>
          <StatusBadge value={c.status} />
        </dd>
        <dt>Transport</dt>
        <dd data-testid="yt-cb-transport">
          {c.transport}
          {c.synthetic ? <span className="badge badge-warn"> synthetic</span> : null}
        </dd>
        <dt>Live publishing</dt>
        <dd>
          <span className="badge badge-hold">OFF</span>
        </dd>
        <dt>Token stored</dt>
        <dd>{c.token_stored ? "yes (encrypted in the tenant vault; never shown)" : "no"}</dd>
        <dt>Connected</dt>
        <dd>
          {formatUtc(c.connected_at)} by <code>{c.connected_by}</code>
        </dd>
      </dl>
      <ScopeTable status={sc} testId="yt-cb-scopes" />
    </div>
  );
}
