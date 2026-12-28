"use client";

/**
 * Uploads of one YouTube channel by the application itself (Mission 47, PROPOSED; closed by default).
 * GET /youtube/accounts/{id}/uploads · POST …/upload-permissions · POST /youtube/upload-permissions/{id}/end. The backend decides everything:
 * this part says what is still missing and who can give it, shows what was sent, and lets a named person give or end a standing permission.
 */
import { useCallback, useState } from "react";
import type { UploadPermissionBody, UploadsView } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import { youtubeApi } from "../../lib/publishing-client";
import { roleBlock } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionError, ActionStatus, RoleNote, useAction } from "../m37/common";
import { Notice } from "../ui/primitives";

const STAGE: Record<UploadsView["stage"], string> = {
  closed: "The application does not upload to this channel yet.",
  trial: "The first upload to this channel is a private trial. People release it, and look at it afterwards.",
  open: "The trial is passed. A video goes out with the GO of a named person, or on a standing permission.",
};
const FORMAT: Record<string, string> = { short_video: "Short videos", long_video: "Long videos" };
const SEEN: Record<string, string> = { private: "Private", unlisted: "Unlisted: only with the link", public: "Public" };
const STATE: Record<string, string> = { active: "in force", used_up: "used up", over: "over", ended: "ended" };
const SENT: Record<string, string> = { SENDING: "on its way, or its result is being looked up", PUBLISHED: "uploaded", NOT_SENT: "not uploaded" };
const EMPTY = { format: "short_video", visibility: "private", per_day: "1", in_all: "10", until: "", automation: "", ref: "", sha: "", reason: "" };

export function UploadPermissions({ accountId, roles }: { accountId: string; roles: string[] | null }) {
  const act = useAction();
  const load = useCallback(() => youtubeApi.uploads(accountId), [accountId]);
  const { state, refresh } = useSandbox<UploadsView>("connected-sandbox", load);
  const [f, setF] = useState(EMPTY);
  const [why, setWhy] = useState("");
  if (state.error) return <ActionError error={state.error} testId="yt-uploads-error" />;
  const v = state.data;
  if (!v) return null;
  const block = roleBlock(roles, { anyOf: ["release_human"], what: "Giving a standing permission" });
  const mayEnd = !roleBlock(roles, { anyOf: ["release_human", "release_reviewer", "publisher"], what: "Ending a permission" });
  const put = (k: keyof typeof EMPTY) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const incomplete = !f.until || !f.ref.trim() || !/^[0-9a-f]{64}$/.test(f.sha.trim()) || f.reason.trim().length < 3 || !(Number(f.per_day) >= 1) || !(Number(f.in_all) >= Number(f.per_day));
  const give = () =>
    act
      .run(async () => {
        await youtubeApi.permit(accountId, {
          format: f.format as UploadPermissionBody["format"], visibility: f.visibility as UploadPermissionBody["visibility"], per_day: Number(f.per_day), in_all: Number(f.in_all),
          expires_at: new Date(f.until).toISOString(), automation_id: f.automation.trim() || null, reason: f.reason.trim(), evidence_ref: f.ref.trim(), evidence_sha256: f.sha.trim(),
        });
        return "The standing permission is in force.";
      })
      .then((ok) => {
        if (!ok) return;
        setF(EMPTY);
        refresh();
      });
  const input = (k: keyof typeof EMPTY, label: string, extra?: Record<string, unknown>) => (
    <label className="field">
      <span>{label}</span>
      <input className="input" value={f[k]} maxLength={500} data-testid={`yt-permit-${k}`} onChange={put(k)} {...extra} />
    </label>
  );
  return (
    <section className="stack" data-testid="yt-uploads" data-stage={v.stage} aria-labelledby={`yt-up-${accountId}`}>
      <h3 id={`yt-up-${accountId}`}>Uploads by the application</h3>
      <p className="small">{STAGE[v.stage]}</p>
      {v.missing.length ? (
        <ul className="small" data-testid="yt-uploads-missing">
          {v.missing.map((m) => (
            <li key={m.code} data-code={m.code}>
              {m.what} <span className="muted">Who can give it: {m.who}.</span>
            </li>
          ))}
        </ul>
      ) : null}
      {v.authorizations.length ? (
        <ul className="list" data-testid="yt-permits">
          {v.authorizations.map((g) => (
            <li className="list-row stack" key={g.authorization_id} data-state={g.state} style={{ alignItems: "stretch" }}>
              <div className="small">
                <strong>{FORMAT[g.format] ?? g.format}</strong>, {(SEEN[g.visibility] ?? g.visibility).toLowerCase()}: {STATE[g.state]}. {g.used} of {g.in_all} used, at most {g.per_day} a day, until {formatUtc(g.expires_at)}.
                {g.automation_id ? " Only for one automation." : ""}{g.category ? ` Category: ${g.category}.` : ""} Given by {g.given_by}: {g.reason}
                {g.ended_at ? ` Ended by ${g.ended_by ?? "a person"}, ${formatUtc(g.ended_at)}: ${g.end_reason ?? ""}` : ""}
              </div>
              {(g.state === "active" || g.state === "used_up") && mayEnd ? (
                <div className="btn-row">
                  <input className="input" aria-label="Why it ends" placeholder="Why it ends" value={why} maxLength={500} data-testid="yt-permit-end-reason" onChange={(e) => setWhy(e.target.value)} />
                  <button type="button" className="btn btn-sm btn-danger" data-testid="yt-permit-end" disabled={act.busy || why.trim().length < 3}
                    onClick={() => void act.run(async () => void (await youtubeApi.endPermit(g.authorization_id, why.trim()))).then((ok) => { if (ok) { setWhy(""); refresh(); } })}>
                    End it now
                  </button>
                </div>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}
      {v.stage === "open" ? (
        <details data-testid="yt-permit-form">
          <summary>Give a standing permission</summary>
          <form className="stack" onSubmit={(e) => { e.preventDefault(); if (!incomplete && !block && !act.busy) void give(); }}>
            <Notice tone="info">
              Ordinary videos of this channel then go out at their planned time without a GO for each, when the AI review has passed exactly that version. Every video still needs its
              approval and its rights. Regulated content, paid promotion and content for children are never covered. {v.category ? `It counts for the category ${v.category}.` : "First a category has to be set for this brand."}
            </Notice>
            <label className="field"><span>What</span>
              <select className="input" value={f.format} data-testid="yt-permit-format" onChange={put("format")}>{Object.entries(FORMAT).map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select>
            </label>
            <label className="field"><span>Who can see the videos</span>
              <select className="input" value={f.visibility} data-testid="yt-permit-visibility" onChange={put("visibility")}>{Object.entries(SEEN).map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select>
            </label>
            {input("per_day", "At most on one day", { type: "number", min: 1, max: 20 })}
            {input("in_all", "At most in all", { type: "number", min: 1, max: 500 })}
            {input("until", "Ends on (at most 92 days from now)", { type: "datetime-local" })}
            {input("automation", "Only for this automation (its number; leave it empty for all)")}
            {input("ref", "Where the signed record is kept")}
            {input("sha", "Checksum of the signed record")}
            {input("reason", "Reason")}
            <div className="btn-row">
              <button type="submit" className="btn btn-sm btn-primary" data-testid="yt-permit-give" disabled={act.busy || incomplete || !!block}>Give this permission</button>
            </div>
            <RoleNote reason={block} testId="yt-permit-role-note" />
          </form>
        </details>
      ) : null}
      {v.uploads.length ? (
        <ul className="small" data-testid="yt-uploads-list">
          {v.uploads.map((u) => (
            <li key={`${u.job_id}-${u.created_at}`}>
              {formatUtc(u.created_at)}: {SENT[u.state]}{u.canary ? " (the trial)" : ""}, {u.basis === "GO" ? "with a GO of its own" : "on a standing permission"}.
              {u.state === "PUBLISHED" && u.seen_visibility && u.seen_visibility !== u.visibility ? ` YouTube keeps it ${u.seen_visibility}, although ${u.visibility} was asked for.` : ""}
            </li>
          ))}
        </ul>
      ) : null}
      <ActionStatus a={act} testId="yt-uploads-action" />
    </section>
  );
}
