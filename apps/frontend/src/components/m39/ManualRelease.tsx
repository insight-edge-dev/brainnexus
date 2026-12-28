"use client";

/**
 * Release by hand of one WhatsApp update or one private YouTube upload (Mission 44, 45; PROPOSED ADR-0075; closed by default).
 * Three people take part: an independent reviewer, the person who gives the GO, and the person who posts. The backend decides
 * everything; this page shows where the release stands and offers the one next step.
 */
import { useCallback, useState } from "react";
import type { ReleaseStatus } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import { roleBlock } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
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
    seen: "When you saw it in the channel", record: "Record the post", recorded: "The post is recorded.", go: "Give the GO for one post",
  },
  youtube: {
    title: "Release for one private upload", closed: "Real uploads are closed here.", done: "Uploaded as a private video.", not: "Not uploaded",
    channel: "https://www.youtube.com/channel/UC…", link: "Link of the uploaded video", example: () => "https://youtu.be/…",
    seen: "When you saw it in YouTube Studio", record: "Record the upload", recorded: "The upload is recorded. The video is private.", go: "Give the GO for one upload",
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

export function ManualRelease({ platform, jobId, version, roles, onDone }: { platform: ReleasePlatform; jobId: string; version: number; roles: string[] | null; onDone: () => void }) {
  const act = useAction();
  const api = releaseApi(platform);
  const say = SAYS[platform];
  const [hidden, setHidden] = useState(false); // YouTube: the person confirms that the video is private
  const load = useCallback(() => releaseApi(platform).status(jobId), [platform, jobId, version]); // eslint-disable-line react-hooks/exhaustive-deps
  const { state: st, refresh: reload } = useSandbox<ReleaseStatus>("connected-sandbox", load);
  const [f, setF] = useState({ link: "", ref: "", sha: "", reason: "", at: "" });
  if (st.error) return <ActionError error={st.error} testId="wa-release-error" />;
  const s = st.data;
  if (!s) return null;
  const r = s.release;
  const state = r?.state ?? null;
  const step = !state || state === "REVOKED" || state === "EXPIRED" ? "request" : state === "REQUESTED" ? "review" : state === "REVIEWED" ? "go" : state === "GO" ? "place" : state === "PLACED" ? "receipt" : null;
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
    setF({ link: "", ref: "", sha: "", reason: "", at: "" });
    setHidden(false);
    reload();
    onDone();
  };
  const go = () =>
    act
      .run(async () => {
        if (step === "request") return void (await api.request(jobId, { channel_url: f.link.trim(), reason: f.reason.trim() }));
        if (!r) return;
        if (step === "receipt") {
          await api.receipt(r.release_id, { placement_url: f.link.trim(), observed_at: new Date(f.at).toISOString(), asset_sha256: r.asset_sha256, note: f.reason.trim(), visibility: platform === "youtube" ? "private" : null });
          return say.recorded;
        }
        // what the person saw is what gets signed: the package is read again and compared by the backend
        const p = await (platform === "youtube" ? youtubeApi : whatsappApi).contentPackage(jobId);
        const seen = { asset_sha256: p.asset_sha256, content_sha256: p.content_sha256, reason: f.reason.trim() };
        if (step === "place") await api.place(r.release_id, seen);
        else await api.sign(r.release_id, step === "go" ? "go" : "review", { ...seen, evidence_ref: f.ref.trim(), evidence_sha256: f.sha.trim() });
      })
      .then(done);
  const missing = f.reason.trim().length < 3 || ((step === "request" || step === "receipt") && !f.link.trim()) || (step === "receipt" && (!f.at || (platform === "youtube" && !hidden))) || ((step === "review" || step === "go") && (!f.ref.trim() || !/^[0-9a-f]{64}$/.test(f.sha.trim())));
  return (
    <section className="stack" data-testid="wa-release" data-open={s.open} data-state={state ?? "NONE"} aria-labelledby={`wa-rl-${jobId}`}>
      <h3 id={`wa-rl-${jobId}`}>{say.title}</h3>
      {s.open ? null : (
        <div data-testid="wa-release-closed">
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
            {r.outcome === "PUBLISHED" ? `${say.done} ` : r.outcome === "NOT_PLACED" ? `${say.not}. ` : ""}
            {STAGE[r.state]} {["REQUESTED", "REVIEWED", "GO"].includes(r.state) ? `Valid until ${formatUtc(r.expires_at)}.` : ""}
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
      {s.open && step ? (
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            if (!missing && !block && !act.busy) void go();
          }}
        >
          {step === "request" ? field("link", "Link of the channel", { placeholder: say.channel }) : null}
          {step === "review" || step === "go" ? field("ref", "Where the signed record is kept") : null}
          {step === "review" || step === "go" ? field("sha", "Checksum of the signed record") : null}
          {step === "receipt" ? field("link", say.link, { placeholder: say.example(r?.channel_url) }) : null}
          {step === "receipt" ? field("at", say.seen, { type: "datetime-local" }) : null}
          {step === "receipt" && platform === "youtube" ? (
            <label className="check-row">
              <input type="checkbox" data-testid="wa-release-private" checked={hidden} onChange={(e) => setHidden(e.target.checked)} /> I looked in YouTube Studio: the video is set to Private
            </label>
          ) : null}
          {field("reason", step === "receipt" ? "Note" : "Reason")}
          <div className="btn-row">
            <button type="submit" className="btn btn-sm btn-primary" data-testid="wa-release-next" disabled={act.busy || missing || !!block}>
              {step === "request" ? "Ask for the release" : step === "review" ? "Record my independent review" : step === "go" ? say.go : step === "place" ? "Open the work order" : say.record}
            </button>
            {r && (step === "receipt" || step === "review" || step === "go" || step === "place") ? (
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
