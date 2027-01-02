"use client";

/**
 * Turns an approved piece into a post for a Telegram channel or a Facebook Page (Mission 48; PROPOSED). Words and files come from the approved piece; a
 * person only decides what the platform asks. The job is planned with the fingerprint of the preview. Nothing is posted: the job waits for its release.
 */
import Link from "next/link";
import { useCallback, useState } from "react";
import type { ChannelPreview, ContentItemDetail } from "../../contracts/generated";
import { CHANNEL_PLATFORMS, CHANNEL_WORDS, channelsApi, type ChannelPlatform } from "../../lib/channels-client";
import { formatUtc } from "../../lib/format";
import { accountsApi, intentKey } from "../../lib/multiclient-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionError, useAction } from "../m37/common";
import { Notice } from "../ui/primitives";
import { ChannelSheet } from "./ChannelPackage";
import { ChannelStatus } from "./ChannelStatus";

/** Why nothing goes out on this platform now, when a Super Admin keeps it closed. */
function useClosed(platform: ChannelPlatform, account: string): string | undefined {
  const load = useCallback(() => (account ? channelsApi(platform).health(account) : Promise.resolve(null)), [account, platform]);
  return useSandbox("connected-sandbox", load).state.data?.blockers.find((b) => b.code === "PLATFORM_CLOSED")?.detail;
}

export function PlanChannel({ d, onDone }: { d: ContentItemDetail; onDone: () => void }) {
  const a = d.approval;
  const [open, setOpen] = useState(false);
  if (!a || a.decision !== "GO" || !d.brand_id || a.approver_kind !== "HUMAN_PUBLICATION") return null;
  return (
    <details data-testid="content-channel-plan" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary className="small">Plan for Telegram or Facebook</summary>
      {open ? CHANNEL_PLATFORMS.map((p) => <ChannelPlan key={p} platform={p} approvalId={a.approval_id} brandId={d.brand_id!} onDone={onDone} />) : null}
    </details>
  );
}

type YesNo = "" | "yes" | "no";

export function ChannelPlan({ platform, approvalId, brandId, onDone }: { platform: ChannelPlatform; approvalId: string; brandId: string; onDone: () => void }) {
  const say = CHANNEL_WORDS[platform];
  const api = channelsApi(platform);
  const load = useCallback(() => accountsApi.list(null, { brand_id: brandId, platform }), [brandId, platform]);
  const accounts = useSandbox<Awaited<ReturnType<typeof accountsApi.list>>>("connected-sandbox", load).state;
  const [account, setAccount] = useState("");
  const [paid, setPaid] = useState<YesNo>("");
  const [made, setMade] = useState<YesNo>(""); // Facebook: the mark of a reel
  const [seen, setSeen] = useState<"private" | "public">("private"); // Facebook only
  const [at, setAt] = useState("");
  const [preview, setPreview] = useState<ChannelPreview | null>(null);
  const [key, setKey] = useState(() => intentKey(`${platform}-from-approval`));
  const act = useAction();
  const items = (accounts.data?.items ?? []).filter((i) => i.platform === platform);
  const chosen = account || (items.length === 1 ? items[0].account_id : "");
  const closed = useClosed(platform, chosen);
  const complete = !!chosen && !!paid && !closed;
  const change = <T,>(set: (v: T) => void) => (v: T) => {
    set(v);
    setPreview(null); // what is changed needs a new preview
  };
  const decisions = () => ({
    approval_id: approvalId,
    account_id: chosen,
    paid_promotion: paid === "yes",
    ...(platform === "facebook" ? { privacy_status: seen, contains_synthetic_media: made ? made === "yes" : null } : {}),
    not_before: at ? new Date(at).toISOString() : null,
  });
  const look = () =>
    act.run(async () => {
      setPreview(null);
      setPreview(await api.preview(decisions()));
    });
  const plan = () =>
    act.run(async () => {
      if (!preview) return;
      await api.fromApproval({ ...decisions(), content_sha256: preview.content_sha256 }, key);
      setKey(intentKey(`${platform}-from-approval`));
      setPreview(null);
      onDone();
      return "Planned exactly as shown. Nothing was posted.";
    });
  const question = (id: string, q: string, why: string, v: YesNo, set: (v: YesNo) => void) => (
    <fieldset className="field" style={{ border: 0, padding: 0, margin: 0 }}>
      <legend className="field-label">{q}</legend>
      <div className="row">
        {(["yes", "no"] as const).map((x) => (
          <label key={x} className="check-row">
            <input type="radio" name={`${platform}-${id}-${approvalId}`} data-testid={`${platform}-plan-${id}-${x}`} checked={v === x} onChange={() => change(set)(x)} /> {x === "yes" ? "Yes" : "No"}
          </label>
        ))}
      </div>
      <span className="field-hint">{why}</span>
    </fieldset>
  );
  return (
    <section className="stack" data-testid={`${platform}-plan`} style={{ gap: "0.6rem" }} aria-label={`Plan for ${say.name}`}>
      <strong className="small">Plan for {say.name}</strong>
      {accounts.error ? <ActionError error={accounts.error} testId={`${platform}-plan-accounts-error`} /> : null}
      {!accounts.data && !accounts.error ? <p className="small muted" role="status">Loading the accounts…</p> : null}
      {accounts.data && !items.length ? <p className="small muted">This brand has no {say.name} account yet.</p> : null}
      {items.length ? (
        <>
          <label className="field">
            <span>{say.unit === "Page" ? "Page" : "Channel"}</span>
            <select className="select" value={chosen} onChange={(e) => change(setAccount)(e.target.value)} data-testid={`${platform}-plan-account`}>
              <option value="">Choose</option>
              {items.map((i) => (
                <option key={i.account_id} value={i.account_id}>
                  {i.display_name || i.handle || i.account_id}
                </option>
              ))}
            </select>
          </label>
          {question("paid", "Does the post contain paid promotion?", platform === "facebook" ? "Facebook wants its own label for that, which only a person can set there." : "For example a product somebody paid to show.", paid, setPaid)}
          {platform === "facebook" ? (
            <>
              {question("made", "Only for a film: was it made or changed with AI so that it looks real?", "Facebook marks such a reel. Leave it open for text and pictures.", made, setMade)}
              <label className="field">
                <span>Who can see it</span>
                <select className="select" value={seen} data-testid="facebook-plan-seen" onChange={(e) => change(setSeen)(e.target.value === "public" ? "public" : "private")}>
                  <option value="private">Not public: only the people who run the Page</option>
                  <option value="public">Everybody</option>
                </select>
                <span className="field-hint">The first post on a Page is never public. After it was looked at, posts can be public.</span>
              </label>
            </>
          ) : (
            <p className="small muted">A post in a Telegram channel is public at once.</p>
          )}
          <label className="field">
            <span>Planned time (your local time, optional)</span>
            <input className="input" type="datetime-local" value={at} onChange={(e) => change(setAt)(e.target.value)} data-testid={`${platform}-plan-at`} />
            <span className="field-hint">Nothing goes out before it, and nothing goes out without a release.</span>
          </label>
          {closed ? <Notice tone="warn">{closed}</Notice> : null}
          <div className="btn-row">
            <button type="button" className="btn btn-sm" disabled={!complete || act.busy} onClick={() => void look()} data-testid={`${platform}-plan-preview`}>
              Show exactly what would be sent
            </button>
            <Link className="btn btn-sm" href="/workspace?tab=publishing">
              Publishing history
            </Link>
          </div>
          {preview ? (
            <div className="stack" data-testid={`${platform}-plan-shown`}>
              {preview.channel?.status === "connected" ? null : (
                <Notice tone="warn">No {say.unit} is connected to this account. It can be planned, but nothing goes out until a person connects it under Channel connections.</Notice>
              )}
              {preview.warnings.length ? <Notice tone="warn">{preview.warnings.join(" ")}</Notice> : null}
              <ChannelSheet s={preview} />
              <p className="small">{preview.planned_at ? `Planned for ${formatUtc(preview.planned_at)}.` : "No time is planned."}</p>
              <div className="btn-row">
                <button type="button" className="btn btn-sm btn-primary" disabled={act.busy} onClick={() => void plan()} data-testid={`${platform}-plan-go`}>
                  Plan exactly this post
                </button>
              </div>
            </div>
          ) : null}
        </>
      ) : null}
      <ChannelStatus a={act} testId={`${platform}-plan`} />
    </section>
  );
}
