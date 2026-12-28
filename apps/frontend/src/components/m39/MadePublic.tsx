"use client";

/**
 * "This video was made public" (Mission 45): a person made a private upload public in YouTube Studio and records the link and the time;
 * another person opens the link and confirms it. The registry `made_public` keeps both. Nothing is sent to YouTube from here.
 */
import { useCallback, useState } from "react";
import type { RegistryEntryList, RegistryEntryView } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import { registriesApi, reviewBlock } from "../../lib/registries-client";
import { ROLE_REQUIREMENTS, roleBlock } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { newKey, usePropertyLimit, YOUR_PROPERTY } from "../forms/shared";
import { ActionError, ActionStatus, RoleNote, useAction } from "../m37/common";
import { Notice } from "../ui/primitives";

const REGISTRY = "made_public";
/** The address everybody can open. The page in YouTube Studio is only for people of the channel. */
const LINK = /^https:\/\/(?:(?:(?:www|m)\.)?youtube\.com\/(?:watch\?v=|shorts\/)|youtu\.be\/)[A-Za-z0-9_-]{11}(?:[?&#].*)?$/;

export function MadePublic({ jobId, brandId, roles, onDone }: { jobId: string; brandId: string; roles: string[] | null; onDone: () => void }) {
  const load = useCallback(() => registriesApi.of(REGISTRY, brandId, jobId), [brandId, jobId]);
  const { state, refresh } = useSandbox<RegistryEntryList>("connected-sandbox", load);
  const act = useAction();
  const [url, setUrl] = useState("");
  const [at, setAt] = useState("");
  const limit = usePropertyLimit("connected-sandbox", YOUR_PROPERTY);
  const author = roleBlock(roles, ROLE_REQUIREMENTS.registryAuthor);
  const reviewer = roleBlock(roles, ROLE_REQUIREMENTS.registryReviewer);
  const e: RegistryEntryView | undefined = state.data?.items.find((x) => x.current);
  const stands = e?.status === "ACTIVE";
  const waits = e?.status === "PENDING_REVIEW";
  const block = e ? reviewBlock(e, reviewer) : null;
  const run = (fn: () => Promise<unknown>, said: string) =>
    void act
      .run(async () => {
        await fn();
        return said;
      })
      .then((ok) => {
        if (!ok) return;
        refresh();
        onDone();
      });
  return (
    <section className="stack" aria-labelledby={`mp-${jobId}`} data-testid="made-public" data-status={e?.status ?? "NONE"}>
      <h3 id={`mp-${jobId}`} style={{ margin: 0 }}>Made public on YouTube</h3>
      {state.error ? <ActionError error={state.error} testId="made-public-load" /> : null}
      {!state.data && !state.error ? <p className="small muted" role="status">Loading what is recorded…</p> : null}
      {e && (stands || waits) ? (
        <p className="small" style={{ margin: 0, overflowWrap: "anywhere" }} data-testid="made-public-entry">
          <a href={String(e.value.url)} target="_blank" rel="noreferrer">{String(e.value.url)}</a> · public since {formatUtc(String(e.value.public_at))} · recorded by {e.author_id}
          {e.review ? ` · confirmed by ${e.review.reviewer_id}` : ""}
        </p>
      ) : null}
      {waits ? (
        <>
          <Notice tone="warn">Another person opens the link without being signed in to the channel and confirms that everybody can see the video. Until then it counts as private.</Notice>
          <div className="btn-row">
            <button type="button" className="btn btn-sm btn-primary" disabled={act.busy || block !== null} data-testid="made-public-confirm" onClick={() => run(() => registriesApi.review(REGISTRY, e!.entry_id, { decision: "approve", brand_id: brandId, note: null }, newKey()), "Confirmed. The video counts as published.")}>
              I opened it: everybody can see it
            </button>
            <button type="button" className="btn btn-sm" disabled={act.busy || block !== null} data-testid="made-public-reject" onClick={() => run(() => registriesApi.review(REGISTRY, e!.entry_id, { decision: "reject", brand_id: brandId, note: null }, newKey()), "Not confirmed. The video counts as private.")}>
              It is not public
            </button>
          </div>
          <RoleNote reason={block} testId="made-public-review-note" />
        </>
      ) : null}
      {stands ? (
        <div className="btn-row">
          <button type="button" className="btn btn-sm" disabled={act.busy || author !== null} data-testid="made-public-undo" onClick={() => run(() => registriesApi.create(REGISTRY, { subject_key: jobId, action: "REVOKE", value: {}, brand_id: brandId, note: null }, newKey()), "Recorded. The video counts as private again.")}>
            It is private again
          </button>
        </div>
      ) : null}
      {state.data && !stands && !waits ? (
        <form
          className="stack"
          data-testid="made-public-form"
          onSubmit={(ev) => {
            ev.preventDefault();
            if (!LINK.test(url.trim()) || !at || author || act.busy) return;
            run(() => registriesApi.create(REGISTRY, { subject_key: jobId, action: "RECORD", value: { url: url.trim(), public_at: new Date(at).toISOString() }, brand_id: brandId, note: null }, newKey()), "Recorded. Another person has to confirm it.");
          }}
        >
          <p className="small muted" style={{ margin: 0 }}>
            {e?.status === "REJECTED" ? "The last record was not confirmed. " : ""}A person changes the visibility in YouTube Studio and records it here. Nothing is sent to YouTube.
          </p>
          <label className="field">
            <span>Link of the video</span>
            <input className="input" value={url} maxLength={300} placeholder="https://youtu.be/…" onChange={(ev) => setUrl(ev.target.value)} data-testid="made-public-url" />
          </label>
          {url.trim() && !LINK.test(url.trim()) ? <span className="small" data-testid="made-public-url-bad">Give the link everybody can open, not the page in YouTube Studio.</span> : null}
          <label className="field">
            <span>Public since (your local time)</span>
            <input className="input" type="datetime-local" value={at} onChange={(ev) => setAt(ev.target.value)} data-testid="made-public-at" />
          </label>
          <div className="btn-row">
            <button type="submit" className="btn btn-sm btn-primary" disabled={act.busy || !!author || !LINK.test(url.trim()) || !at} data-testid="made-public-go">
              Record that it is public
            </button>
          </div>
        </form>
      ) : null}
      {stands || !waits ? <RoleNote reason={author ?? limit} testId="made-public-role-note" /> : null}
      <ActionStatus a={act} testId="made-public" />
    </section>
  );
}
