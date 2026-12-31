"use client";

/**
 * /oauth/facebook/callback (Mission 48, PROPOSED): Facebook sends the browser back here with ``state`` and ``code`` (or an error). Both are taken out of
 * the address at once and sent on once. The backend answers with the Pages of this person, and they choose exactly one; only then is something connected.
 * No code or token is kept in the browser.
 */
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import type { ChannelConnectionView, FacebookPages } from "../../contracts/generated";
import { facebookApi } from "../../lib/channels-client";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { clientOfState, parseCallback } from "../../lib/publishing-client";
import { reported } from "../../lib/reported";
import { ChannelStatus } from "./ChannelStatus";
import { ActionError, ConnectedOnly, useAction } from "../m37/common";
import { Notice, PageHeader } from "../ui/primitives";

type Phase =
  | { kind: "reading" }
  | { kind: "missing" }
  | { kind: "failed"; error: unknown; denied: boolean }
  | { kind: "choose"; pages: FacebookPages; client: string | null }
  | { kind: "none" }
  | { kind: "done"; c: ChannelConnectionView };

const Header = () => (
  <PageHeader eyebrow="Connected accounts · Facebook" title="Choose the Facebook Page" subtitle="Facebook has answered. One Page is connected to the account; nothing is posted." />
);

export function FacebookCallbackView({ mode }: { mode: ApiMode }) {
  return (
    <>
      <Header />
      {mode === "offline-demo" ? <ConnectedOnly what="The way back from Facebook" /> : <Connected />}
    </>
  );
}

function Connected() {
  const [phase, setPhase] = useState<Phase>({ kind: "reading" });
  const sent = useRef(false);
  useEffect(() => {
    if (sent.current) return;
    sent.current = true;
    const q = parseCallback(window.location.search);
    try {
      window.history.replaceState(null, "", window.location.pathname); // a reload must not send them again
    } catch {
      /* ignore */
    }
    const state = q.state;
    void Promise.resolve().then(() => {
      if (!state || (!q.code && !q.error)) return setPhase({ kind: "missing" });
      const client = clientOfState(state);
      return facebookApi.callback({ state, ...(q.error ? { error: q.error } : { code: q.code }) }, client).then(
        (pages) => setPhase({ kind: "choose", pages, client }),
        (error: unknown) => setPhase({ kind: "failed", error, denied: !!q.error }),
      );
    });
  }, []);
  return (
    <section className="card" aria-label="Facebook Page" data-testid="fb-callback" data-phase={phase.kind}>
      <div className="card-body stack">
        {phase.kind === "reading" ? (
          <p className="muted" role="status">
            <span className="spinner" aria-hidden="true" /> Asking Facebook which Pages you may use…
          </p>
        ) : null}
        {phase.kind === "missing" ? <Notice tone="bad">This page was opened without an answer of Facebook. Nothing was sent. Start the connection again from the client workspace.</Notice> : null}
        {phase.kind === "failed" ? (
          <>
            {phase.denied ? <Notice tone="warn">The sign-in was declined or stopped at Facebook. Nothing was connected.</Notice> : null}
            <ActionError error={phase.error} testId="fb-cb-error" />
          </>
        ) : null}
        {phase.kind === "choose" ? <Choose p={phase.pages} client={phase.client} onDone={(c) => setPhase({ kind: "done", c })} onNone={() => setPhase({ kind: "none" })} /> : null}
        {phase.kind === "none" ? <p role="status" data-testid="fb-cb-none">No Page was connected. The access you gave at Facebook was deleted here.</p> : null}
        {phase.kind === "done" ? (
          <div role="status" data-testid="fb-cb-done">
            <Notice tone={phase.c.status === "connected" ? "ok" : "warn"}>
              {phase.c.status === "connected" ? "Connected" : "Not connected"}: <strong>{reported(phase.c.title)}</strong> (<code>{phase.c.external_id}</code>) for the account <code>{phase.c.account_id}</code>.
              {phase.c.synthetic ? " This is a practice connection; nothing reaches Facebook." : ""} Every post still needs its release.
            </Notice>
          </div>
        ) : null}
        <div>
          <Link href="/workspace?tab=connections" className="btn btn-sm" data-testid="fb-cb-back">
            Back to connected accounts
          </Link>
        </div>
      </div>
    </section>
  );
}

function Choose({ p, client, onDone, onNone }: { p: FacebookPages; client: string | null; onDone: (c: ChannelConnectionView) => void; onNone: () => void }) {
  const act = useAction();
  const [page, setPage] = useState("");
  return (
    <form
      className="stack"
      data-testid="fb-choose"
      onSubmit={(e) => {
        e.preventDefault();
        if (page && !act.busy) void act.run(async () => onDone(await facebookApi.choose(p.session_id, page, client)));
      }}
    >
      <fieldset className="stack" style={{ border: 0, padding: 0, margin: 0 }}>
        <legend>
          Which Page belongs to the account <code>{p.account_id}</code>?
        </legend>
        {p.pages.map((x) => (
          <label key={x.page_id} className="check-row">
            <input type="radio" name="page" value={x.page_id} checked={page === x.page_id} disabled={!x.may_post} data-testid="fb-page" onChange={() => setPage(x.page_id)} />
            <span>
              {reported(x.name)} <code>{x.page_id}</code>
              {x.may_post ? "" : " · you may not make posts on this Page"}
            </span>
          </label>
        ))}
      </fieldset>
      <p className="small muted">
        Choose before {formatUtc(p.choose_until)}. The account is then bound to exactly this Page.{p.synthetic ? " These Pages are made up for practice." : ""}
      </p>
      <div className="btn-row">
        <button type="submit" className="btn btn-sm btn-primary" disabled={!page || act.busy} data-testid="fb-choose-go">
          Connect this Page
        </button>
        <button type="button" className="btn btn-sm" disabled={act.busy} data-testid="fb-choose-none" onClick={() => void act.run(async () => { await facebookApi.giveUp(p.session_id, client); onNone(); })}>
          Cancel, connect no Page
        </button>
      </div>
      <ChannelStatus a={act} testId="fb-choose" />
    </form>
  );
}
