"use client";

/**
 * Turns a piece that a person approved for publication into a YouTube job (Mission 45). Title, description, language and video
 * come from the approved piece and are never typed here; the person only decides what YouTube asks. The job is planned with the
 * fingerprint of the preview, so what was looked at is what gets planned. Nothing is uploaded: the job waits for a release.
 */
import Link from "next/link";
import { useCallback, useState } from "react";
import type { ContentItemDetail, YouTubeChoices, YouTubePreview } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import { libraryFileUrl } from "../../lib/media-library-client";
import { accountsApi, intentKey } from "../../lib/multiclient-client";
import { youtubeApi } from "../../lib/publishing-client";
import { useSandbox } from "../../lib/use-sandbox";
import { YouTubeSheet } from "../m39/YouTubePackage";
import { ActionError, ActionStatus, useAction } from "../m37/common";
import { Notice } from "../ui/primitives";

export function PlanYouTube({ d, onDone }: { d: ContentItemDetail; onDone: () => void }) {
  const a = d.approval;
  if (!a || a.decision !== "GO" || !d.brand_id) return null;
  if (a.approver_kind !== "HUMAN_PUBLICATION")
    return (
      <p className="small muted" style={{ margin: 0 }} data-testid="content-yt-rehearsal">
        This piece was approved for the rehearsal only. A real YouTube video needs an approval for publication.
      </p>
    );
  return <YouTubePlan key={a.approval_id} approvalId={a.approval_id} brandId={d.brand_id} onDone={onDone} />;
}

type YesNo = "" | "yes" | "no";
const QUESTIONS = [
  ["kids", "Is the video made for kids?", "YouTube switches off comments and personal ads for such videos."],
  ["synthetic", "Does it contain altered or synthetic content that looks real?", "For example a generated person, voice or scene."],
  ["paid", "Does it contain paid promotion?", "For example a product somebody paid to show."],
] as const;
type Answers = Record<(typeof QUESTIONS)[number][0], YesNo>;

/** The same for any approval, for example the one of a platform version. */
export function YouTubePlan({ approvalId, brandId, onDone }: { approvalId: string; brandId: string; onDone: () => void }) {
  const loadAccounts = useCallback(() => accountsApi.list(null, { brand_id: brandId, platform: "youtube" }), [brandId]);
  const accounts = useSandbox<Awaited<ReturnType<typeof accountsApi.list>>>("connected-sandbox", loadAccounts).state;
  const loadChoices = useCallback(() => youtubeApi.choices(approvalId), [approvalId]);
  const choices = useSandbox<YouTubeChoices>("connected-sandbox", loadChoices).state;
  const [account, setAccount] = useState("");
  const [cover, setCover] = useState("");
  const [captions, setCaptions] = useState("");
  const [at, setAt] = useState("");
  const [answers, setAnswers] = useState<Answers>({ kids: "", synthetic: "", paid: "" });
  const [preview, setPreview] = useState<YouTubePreview | null>(null);
  const [key, setKey] = useState(() => intentKey("yt-from-approval"));
  const act = useAction();
  const items = accounts.data?.items ?? [];
  const chosen = account || (items.length === 1 ? items[0].account_id : "");
  const complete = !!chosen && Object.values(answers).every(Boolean);
  // whatever is changed after the preview needs a new preview
  const change = <T,>(set: (v: T) => void) => (v: T) => {
    set(v);
    setPreview(null);
  };
  const decisions = () => ({
    approval_id: approvalId,
    account_id: chosen,
    self_declared_made_for_kids: answers.kids === "yes",
    contains_synthetic_media: answers.synthetic === "yes",
    paid_promotion: answers.paid === "yes",
    thumbnail_sha256: cover || null,
    captions_sha256: captions || null,
    not_before: at ? new Date(at).toISOString() : null,
  });
  const look = () =>
    act.run(async () => {
      setPreview(null);
      setPreview(await youtubeApi.preview(decisions()));
    });
  const plan = () =>
    act.run(async () => {
      if (!preview) return;
      await youtubeApi.fromApproval({ ...decisions(), content_sha256: preview.content_sha256 }, key);
      setKey(intentKey("yt-from-approval"));
      setPreview(null);
      onDone();
      return "Planned exactly as shown. Nothing was uploaded.";
    });
  return (
    <section className="stack" data-testid="content-yt-plan" style={{ gap: "0.6rem" }} aria-label="Plan for YouTube">
      <strong className="small">Plan for YouTube</strong>
      {accounts.error ? <ActionError error={accounts.error} testId="content-yt-channels-error" /> : null}
      {!accounts.data && !accounts.error ? <p className="small muted" role="status">Loading the channels…</p> : null}
      {accounts.data && !items.length ? <p className="small muted">This brand has no YouTube channel yet.</p> : null}
      {items.length ? (
        <>
          <label className="field">
            <span>Channel</span>
            <select className="select" value={chosen} onChange={(e) => change(setAccount)(e.target.value)} data-testid="content-yt-channel">
              <option value="">Choose a channel</option>
              {items.map((i) => (
                <option key={i.account_id} value={i.account_id}>
                  {i.display_name || i.handle || i.account_id}
                </option>
              ))}
            </select>
          </label>
          {QUESTIONS.map(([k, q, why]) => (
            <fieldset key={k} className="field" style={{ border: 0, padding: 0, margin: 0 }}>
              <legend className="field-label">{q}</legend>
              <div className="row">
                {(["yes", "no"] as const).map((v) => (
                  <label key={v} className="check-row">
                    <input type="radio" name={`yt-${k}-${approvalId}`} data-testid={`content-yt-${k}-${v}`} checked={answers[k] === v} onChange={() => change(setAnswers)({ ...answers, [k]: v })} /> {v === "yes" ? "Yes" : "No"}
                  </label>
                ))}
              </div>
              <span className="field-hint">{why}</span>
            </fieldset>
          ))}
          {choices.error ? <ActionError error={choices.error} testId="content-yt-choices-error" /> : null}
          {choices.data ? <Cover brandId={brandId} choices={choices.data} value={cover} onChange={change(setCover)} name={`yt-cover-${approvalId}`} /> : null}
          {choices.data?.captions.length ? (
            <label className="field">
              <span>Captions</span>
              <select className="select" value={captions} onChange={(e) => change(setCaptions)(e.target.value)} data-testid="content-yt-captions">
                <option value="">No caption file</option>
                {choices.data.captions.map((c, i) => (
                  <option key={c.sha256} value={c.sha256}>
                    Caption file {i + 1} of this piece ({c.mime_type === "text/vtt" ? "VTT" : "SRT"})
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          <label className="field">
            <span>Planned time (your local time, optional)</span>
            <input className="input" type="datetime-local" value={at} onChange={(e) => change(setAt)(e.target.value)} data-testid="content-yt-at" />
            <span className="field-hint">A plan for people. YouTube does not get it, and nothing goes out by itself.</span>
          </label>
          <div className="btn-row">
            <button type="button" className="btn btn-sm" disabled={!complete || act.busy} onClick={() => void look()} data-testid="content-yt-preview-go">
              Show exactly what would be sent
            </button>
            <Link className="btn btn-sm" href="/workspace?tab=publishing">
              Publishing history
            </Link>
          </div>
          {!complete ? <span className="small muted">Choose the channel and answer the three questions first.</span> : null}
          {preview ? (
            <div className="stack" data-testid="content-yt-preview">
              {preview.warnings.length ? <Notice tone="warn">{preview.warnings.join(" ")}</Notice> : null}
              <YouTubeSheet s={preview} />
              <p className="small">{preview.planned_at ? `Planned for ${formatUtc(preview.planned_at)}.` : "No time is planned."}</p>
              <div className="btn-row">
                <button type="button" className="btn btn-sm btn-primary" disabled={act.busy} onClick={() => void plan()} data-testid="content-yt-plan-go">
                  Plan exactly this video
                </button>
              </div>
            </div>
          ) : null}
          <span className="small muted">
            If a word or a file of the piece changes, it needs a new approval and a new plan. The job waits: a person can upload it, as a private video, only after a release, and that is closed by default.
          </span>
        </>
      ) : null}
      <ActionStatus a={act} testId="content-yt-plan" />
    </section>
  );
}

function Cover({ brandId, choices, value, onChange, name }: { brandId: string; choices: YouTubeChoices; value: string; onChange: (v: string) => void; name: string }) {
  if (!choices.covers.length) return <p className="small muted" data-testid="content-yt-no-cover">No approved cover exists for this brand. YouTube then picks a frame of the video.</p>;
  return (
    <fieldset className="field" style={{ border: 0, padding: 0, margin: 0 }} data-testid="content-yt-covers">
      <legend className="field-label">Cover</legend>
      <div className="row" style={{ flexWrap: "wrap", alignItems: "stretch" }}>
        <label className="check-row">
          <input type="radio" name={name} checked={value === ""} onChange={() => onChange("")} /> No cover
        </label>
        {choices.covers.map((c) => (
          <label key={c.sha256} className="stack small" style={{ gap: 4, maxWidth: 160 }}>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={libraryFileUrl({ tenant: null, brand: brandId }, c.sha256, "preview") ?? undefined} alt="" loading="lazy" style={{ height: 80, maxWidth: 160, objectFit: "contain", borderRadius: 6 }} />
            <span>
              <input type="radio" name={name} data-testid="content-yt-cover" checked={value === c.sha256} onChange={() => onChange(c.sha256)} /> {c.title || "Cover"}
              {c.of_this_piece ? "" : " (another piece)"}
              {c.width && c.height ? ` · ${c.width}×${c.height}` : ""}
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}
