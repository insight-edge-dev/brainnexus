"use client";

/**
 * Release by hand of one WhatsApp update or one private YouTube upload (Mission 44, 45; PROPOSED ADR-0075; closed by default).
 * Three people take part: an independent reviewer, the person who gives the GO, and the person who posts. The backend decides
 * everything; this page shows where the release stands and offers the one next step.
 *
 * Mission 47 (PROPOSED): on a server with uploads by the application the same three people can release a video that the application then
 * uploads itself at its planned time. ``upload`` says in plain words what is missing for that and who can give it.
 */
import { useCallback, useState } from "react";
import type { ReleaseStatus, UploadStand } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import { roleBlock } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { channelsApi, isChannelPlatform, postText } from "../../lib/channels-client";
import { youtubeApi } from "../../lib/publishing-client";
import { releaseApi, whatsappApi, type ReleasePlatform } from "../../lib/whatsapp-client";
import { ActionError, ActionStatus, RoleNote, useAction } from "../m37/common";
import { NearRepeat } from "../m45/NearRepeat";
import { Notice } from "../ui/primitives";

/** What is said differently for each platform. */
const SAYS = {
  whatsapp: {
    title: "Release for one real post", closed: "Real posting is closed here.", done: "Posted.", not: "Not posted",
    channel: "https://whatsapp.com/channel/…", link: "Link of the new update", example: (channel?: string) => `${channel}/…`,
    record: "Record the post", recorded: "The post is recorded.", go: "Give the GO for one post",
  },
  youtube: {
    title: "Release for one private upload", closed: "Real uploads are closed here.", done: "Uploaded as a private video.", not: "Not uploaded",
    channel: "https://www.youtube.com/channel/UC…", link: "Link of the uploaded video", example: () => "https://youtu.be/…",
    record: "Record the upload", recorded: "The upload is recorded. The video is private.", go: "Give the GO for one upload",
  },
  // Mission 48: only the application posts there, never a person from here; the words about a post by hand are never shown
  telegram: {
    title: "Release for one post in the channel", closed: "Posting by the application is closed here.", done: "Posted.", not: "Not posted",
    channel: "", link: "", example: () => "", record: "", recorded: "", go: "Give the GO for one post",
  },
  facebook: {
    title: "Release for one post on the Page", closed: "Posting by the application is closed here.", done: "Posted.", not: "Not posted",
    channel: "", link: "", example: () => "", record: "", recorded: "", go: "Give the GO for one post",
  },
} as const;
const STAGE: Record<string, string> = {
  REQUESTED: "Waiting for the independent reviewer.",
  REVIEWED: "Reviewed. Waiting for the GO of the release approver.",
  GO: "GO given. The publisher can open the work order.",
  PLACED: "The work order is open. Publish once, then record the link.",
  CLOSED: "Closed.",
  REVOKED: "Stopped by a person.",
  EXPIRED: "Expired. Start again.",
};
const STEP: Record<string, string> = { REQUEST: "Asked for", REVIEW: "Reviewed", GO: "GO given", PLACE: "Work order opened", RECEIPT: "Published by hand, link recorded", NOT_PLACED: "Not published", REVOKE: "Stopped" };

const APP_STAGE: Record<string, string> = {
  GO: "GO given. The application uploads it at its time.",
  PLACED: "The application is uploading it, or looks up what became of the upload.",
};

const POST_STAGE: Record<string, string> = {
  GO: "GO given. The application posts it at its time.",
  PLACED: "The application is posting it, or looks up what became of the post.",
};

/** What stands between a post on Telegram or Facebook and its channel, and who can give it: the same record, in the words of a post. */
function PostMissing({ u }: { u: Pick<UploadStand, "ready" | "missing"> }) {
  if (u.ready) return <Notice tone="info"><span data-testid="channel-post-ready">Everything is there: the application posts it at its time.</span></Notice>;
  if (!u.missing.length) return null;
  return (
    <div data-testid="channel-post-missing">
      <p className="small">Before the application may post this:</p>
      <ul className="small">
        {u.missing.map((m) => (
          <li key={m.code} data-code={m.code}>
            {postText(m.code) ?? m.what} <span className="muted">Who can give it: {m.who}.</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** What stands between a video and its upload by the application, and who can give it. */
export function UploadMissing({ u }: { u: Pick<UploadStand, "switched_on" | "ready" | "missing"> }) {
  if (u.ready) return <Notice tone="info"><span data-testid="yt-upload-ready">Everything is there: the application uploads it at its time.</span></Notice>;
  if (!u.missing.length) return null;
  return (
    <div data-testid="yt-upload-missing">
      <p className="small">Before the application may upload this video itself:</p>
      <ul className="small">
        {u.missing.map((m) => (
          <li key={m.code} data-code={m.code}>
            {m.what} <span className="muted">Who can give it: {m.who}.</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function ManualRelease({ platform, jobId, version, roles, onDone }: { platform: ReleasePlatform; jobId: string; version: number; roles: string[] | null; onDone: () => void }) {
  const act = useAction();
  const api = releaseApi(platform);
  const post = isChannelPlatform(platform); // Telegram, Facebook: the application posts, or nobody does
  const say = SAYS[platform];
  const [hidden, setHidden] = useState(false); // YouTube: the person confirms that the video is private
  const load = useCallback(() => releaseApi(platform).status(jobId), [platform, jobId, version]); // eslint-disable-line react-hooks/exhaustive-deps
  const { state: st, refresh: reload } = useSandbox<ReleaseStatus>("connected-sandbox", load);
  const [byApp, setByApp] = useState(true); // only where the application may upload at all
  const [f, setF] = useState({ link: "", reason: "" });
  if (st.error) return <ActionError error={st.error} testId="wa-release-error" />;
  const s = st.data;
  if (!s) return null;
  const r = s.release;
  const state = r?.state ?? null;
  const fresh = !state || state === "REVOKED" || state === "EXPIRED" || (r?.way === "application" && r.outcome === "NOT_PLACED");
  const can = (platform === "youtube" || post) && !!s.upload?.switched_on;
  const app = post || (fresh ? can && byApp : r?.way === "application");
  const open = app ? can : s.open;
  const step = fresh ? "request" : state === "REQUESTED" ? "review" : state === "REVIEWED" ? "go" : app && (state === "GO" || state === "PLACED") ? "wait" : state === "GO" ? "place" : state === "PLACED" ? "receipt" : null;
  const need = step === "review" ? s.roles.review : step === "go" ? s.roles.go : s.roles.place;
  const block = roleBlock(roles, { anyOf: [need], what: "This step" });
  const field = (k: keyof typeof f, label: string, extra?: Record<string, unknown>) => (
    <label className="field" key={k}>
      <span>{label}</span>
      <input className="input" value={f[k]} maxLength={500} data-testid={`wa-release-${k}`} onChange={(e) => setF({ ...f, [k]: e.target.value })} {...extra} />
    </label>
  );
  const done = (ok: boolean) => {
    if (!ok) return;
    setF({ link: "", reason: "" });
    setHidden(false);
    reload();
    onDone();
  };
  const go = () =>
    act
      .run(async () => {
        if (step === "request") return void (await api.request(jobId, { channel_url: app ? "" : f.link.trim(), reason: f.reason.trim(), way: app ? "application" : "by_hand" }));
        if (!r) return;
        if (step === "receipt") {
          await api.receipt(r.release_id, { placement_url: f.link.trim(), asset_sha256: r.asset_sha256, note: f.reason.trim(), visibility: platform === "youtube" ? "private" : null });
          return say.recorded;
        }
        // what the person saw is what gets signed: the package is read again and compared by the backend
        const p = await (isChannelPlatform(platform) ? channelsApi(platform) : platform === "youtube" ? youtubeApi : whatsappApi).contentPackage(jobId);
        const seen = { asset_sha256: p.asset_sha256, content_sha256: p.content_sha256, reason: f.reason.trim() };
        if (step === "place") await api.place(r.release_id, seen);
        else await api.sign(r.release_id, step === "go" ? "go" : "review", seen);
      })
      .then(done);
  const missing = (step !== "place" && step !== "receipt" && f.reason.trim().length < 3) || (step === "receipt" && (!f.link.trim() || (platform === "youtube" && !hidden)));
  return (
    <section className="stack" data-testid="wa-release" data-open={open} data-state={state ?? "NONE"} aria-labelledby={`wa-rl-${jobId}`}>
      <h3 id={`wa-rl-${jobId}`}>{say.title}</h3>
      {s.upload && !["PUBLISHED", "PLACED"].includes(r?.outcome ?? state ?? "") ? post ? <PostMissing u={s.upload} /> : <UploadMissing u={s.upload} /> : null}
      {can && fresh && !post ? (
        <fieldset className="stack" data-testid="yt-release-way">
          <legend className="small">Who uploads it</legend>
          <label className="check-row"><input type="radio" name={`way-${jobId}`} checked={byApp} data-testid="yt-way-application" onChange={() => setByApp(true)} /> The application, at the planned time</label>
          <label className="check-row"><input type="radio" name={`way-${jobId}`} checked={!byApp} data-testid="yt-way-by-hand" onChange={() => setByApp(false)} /> A person, by hand, as a private video</label>
        </fieldset>
      ) : null}
      {open ? null : (        <div data-testid="wa-release-closed">
          <Notice tone="info">{say.closed} {s.reasons.map((x) => x.message).join(" ")}</Notice>
        </div>
      )}
      {step === "request" || step === "review" || step === "go" ? (
        <p className="small muted" data-testid="wa-release-who">
          Before anything is published, a release reviewer and a release approver have to agree. The team page cannot give these two roles today: the owner of the platform decides who holds them.
        </p>
      ) : null}
      {s.alike ? <NearRepeat jobId={jobId} a={s.alike} roles={roles} onDone={reload} /> : null}
      {r ? (
        <>
          <p>
            {r.outcome === "PUBLISHED" ? (r.way === "application" ? (post ? "Posted by the application. " : "Uploaded by the application. ") : `${say.done} `) : r.outcome === "NOT_PLACED" ? `${say.not}. ` : ""}
            {(r.way === "application" ? (post ? POST_STAGE : APP_STAGE)[r.state] : undefined) ?? STAGE[r.state]} {["REQUESTED", "REVIEWED", "GO"].includes(r.state) ? `Valid until ${formatUtc(r.expires_at)}.` : ""}
          </p>
          {r.decisions.length ? (
            <ul className="small">
              {r.decisions.map((d) => (
                <li key={`${d.kind}-${d.created_at}`}>
                  {STEP[d.kind] ?? d.kind}: {d.actor_id}, {formatUtc(d.created_at)}. {d.reason}
                </li>
              ))}
            </ul>
          ) : null}
        </>
      ) : null}
      {open && step ? (
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            if (step !== "wait" && !missing && !block && !act.busy) void go();
          }}
        >
          {step === "request" && !app ? field("link", "Link of the channel (only the first time)", { placeholder: say.channel }) : null}
          {step === "receipt" ? field("link", say.link, { placeholder: say.example(r?.channel_url) }) : null}
          {step === "receipt" && platform === "youtube" ? (
            <label className="check-row">
              <input type="checkbox" data-testid="wa-release-private" checked={hidden} onChange={(e) => setHidden(e.target.checked)} /> I looked in YouTube Studio: the video is set to Private
            </label>
          ) : null}
          {field("reason", step === "receipt" ? "Note (needed only if it was not published)" : step === "place" ? "Reason (needed only to stop)" : "Reason")}
          <div className="btn-row">
            {step === "wait" ? null : (
              <button type="submit" className="btn btn-sm btn-primary" data-testid="wa-release-next" disabled={act.busy || missing || !!block}>
                {step === "request" ? "Ask for the release" : step === "review" ? "Record my independent review" : step === "go" ? say.go : step === "place" ? "Open the work order" : say.record}
              </button>
            )}
            {r && (step === "receipt" || step === "wait" || step === "review" || step === "go" || step === "place") ? (
              <button type="button" className="btn btn-sm btn-danger" data-testid="wa-release-stop" disabled={act.busy || f.reason.trim().length < 3} onClick={() => void act.run(async () => void (await api.stop(r.release_id, step === "receipt" ? "not-placed" : "revoke", f.reason.trim()))).then(done)}>
                {step === "receipt" ? say.not : "Stop this release"}
              </button>
            ) : null}
          </div>
          <RoleNote reason={block} testId="wa-release-role-note" />
        </form>
      ) : null}
      <ActionStatus a={act} testId="wa-release-action" />
    </section>
  );
}
