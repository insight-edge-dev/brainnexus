"use client";

/**
 * What goes out on one channel without a person each time (Mission 47, PROPOSED; closed by default).
 * GET /publishing/channels/{id}/uploads · POST …/permissions · POST /publishing/permissions/{id}/end. The backend decides everything:
 * this part says what is still missing and who can give it, shows what was sent, and lets a named person give or end a standing permission.
 */
import { useCallback, useState } from "react";
import type { UploadPermissionBody, UploadsView } from "../../contracts/generated";
import { formatUtc, humanize } from "../../lib/format";
import { channelApi } from "../../lib/publishing-client";
import { roleBlock } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionError, ActionStatus, RoleNote, useAction } from "../m37/common";
import { Notice } from "../ui/primitives";

const STAGE: Record<"sends" | "by_hand", Record<UploadsView["stage"], string>> = {
  sends: {
    closed: "The application does not publish on this channel yet.",
    trial: "The first post on this channel is a trial, as private as the platform allows. People release it, and look at it afterwards.",
    open: "The trial is passed. A piece goes out with the GO of a named person, or on a standing permission.",
  },
  by_hand: {
    closed: "Real posts to this channel are closed.",
    trial: "The first post to this channel is made with a review and a GO of its own.",
    open: "The first post is made. Finished updates can be handed over to the person who posts them.",
  },
};
const FORMAT: Record<string, string> = { short_video: "Short videos", long_video: "Long videos", channel_update: "Channel updates" };
const SEEN: Record<string, string> = { private: "Private", unlisted: "Unlisted: only with the link", public: "Public" };
const STATE: Record<string, string> = { active: "in force", used_up: "used up", over: "over", ended: "ended" };
const SENT: Record<string, string> = { SENDING: "on its way, or its result is being looked up", PUBLISHED: "uploaded", NOT_SENT: "not uploaded" };
const EMPTY = { format: "short_video", visibility: "private", per_day: "1", in_all: "", until: "", automation: "", reason: "" };

/** ``version``: of the policy of this channel, so that a saved policy is seen here at once. */
export function UploadPermissions({ accountId, roles, version }: { accountId: string; roles: string[] | null; version: number }) {
  const act = useAction();
  const load = useCallback(() => channelApi.uploads(accountId), [accountId, version]); // eslint-disable-line react-hooks/exhaustive-deps
  const { state, refresh } = useSandbox<UploadsView>("connected-sandbox", load);
  const [f, setF] = useState(EMPTY);
  const [why, setWhy] = useState("");
  const [agreed, setAgreed] = useState(false);
  if (state.error) return <ActionError error={state.error} testId="yt-uploads-error" />;
  const v = state.data;
  if (!v) return null;
  const block = roleBlock(roles, { anyOf: ["release_human"], what: "Giving a standing permission" });
  const mayEnd = !roleBlock(roles, { anyOf: ["release_human", "release_reviewer", "publisher"], what: "Ending a permission" });
  const put = (k: keyof typeof EMPTY) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const wa = v.platform === "whatsapp";
  const format = v.formats.includes(f.format) ? f.format : v.formats[0];
  const visibility = v.visibilities.includes(f.visibility) ? f.visibility : v.visibilities[0];
  const incomplete = !agreed || f.reason.trim().length < 3 || !(Number(f.per_day) >= 1) || (!!f.in_all && !(Number(f.in_all) >= Number(f.per_day)));
  const give = () =>
    act
      .run(async () => {
        await channelApi.permit(accountId, {
          format, visibility: visibility as UploadPermissionBody["visibility"],
          per_day: Number(f.per_day), in_all: f.in_all ? Number(f.in_all) : null, expires_at: f.until ? new Date(f.until).toISOString() : null,
          automation_id: f.automation.trim() || null, reason: f.reason.trim(), confirmed: agreed,
        });
        return "The standing permission is in force.";
      })
      .then((ok) => {
        if (!ok) return;
        setF(EMPTY);
        setAgreed(false);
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
      <h3 id={`yt-up-${accountId}`}>{wa ? "Hand-over without a GO for each" : "Publishing by the application"}</h3>
      <p className="small">{STAGE[wa ? "by_hand" : "sends"][v.stage]}</p>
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
                <strong>{FORMAT[g.format] ?? humanize(g.format)}</strong>, {(SEEN[g.visibility] ?? g.visibility).toLowerCase()}: {STATE[g.state]}. {g.in_all ? `${g.used} of ${g.in_all} used` : `${g.used} used`}, at most {g.per_day} a day, {g.expires_at ? `until ${formatUtc(g.expires_at)}` : "until a person ends it"}.
                {g.automation_id ? " Only for one automation." : ""}{g.category ? ` Category: ${g.category}.` : ""} Given by {g.given_by}: {g.reason}
                {g.ended_at ? ` Ended by ${g.ended_by ?? "a person"}, ${formatUtc(g.ended_at)}: ${g.end_reason ?? ""}` : ""}
              </div>
              {(g.state === "active" || g.state === "used_up") && mayEnd ? (
                <div className="btn-row">
                  <input className="input" aria-label="Why it ends" placeholder="Why it ends" value={why} maxLength={500} data-testid="yt-permit-end-reason" onChange={(e) => setWhy(e.target.value)} />
                  <button type="button" className="btn btn-sm btn-danger" data-testid="yt-permit-end" disabled={act.busy || why.trim().length < 3}
                    onClick={() => void act.run(async () => void (await channelApi.endPermit(g.authorization_id, why.trim()))).then((ok) => { if (ok) { setWhy(""); refresh(); } })}>
                    End it now
                  </button>
                </div>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}
      {v.stage === "open" && !v.policy_version ? <p className="small" data-testid="yt-permit-needs-policy">Save the rules of this channel above first. Then a standing permission can be given.</p> : null}
      {v.stage === "open" && v.policy_version ? (
        <details data-testid="yt-permit-form">
          <summary>Give a standing permission</summary>
          <form className="stack" onSubmit={(e) => { e.preventDefault(); if (!incomplete && !block && !act.busy) void give(); }}>
            <Notice tone="info">
              {v.without_a_person ? "Ordinary pieces that passed the AI review need no approval each." : "Every piece still needs the approval of a person."} Regulated content, paid promotion and content for children
              are never covered. {v.category ? `It counts for the category ${v.category}.` : "First a category has to be set for this brand."}
            </Notice>
            {v.formats.length * v.visibilities.length < 2 ? null : <>
            <label className="field"><span>What</span>
              <select className="input" value={format} data-testid="yt-permit-format" onChange={put("format")}>{v.formats.map((k) => <option key={k} value={k}>{FORMAT[k] ?? humanize(k)}</option>)}</select>
            </label>
            <label className="field"><span>Who can see it</span>
              <select className="input" value={visibility} data-testid="yt-permit-visibility" onChange={put("visibility")}>{v.visibilities.map((k) => <option key={k} value={k}>{SEEN[k] ?? humanize(k)}</option>)}</select>
            </label>
            </>}
            {input("per_day", "At most on one day", { type: "number", min: 1, max: 20 })}
            {input("in_all", "At most in all (empty: no such limit)", { type: "number", min: 1, max: 5000 })}
            {input("until", "Ends on (empty: until a person ends it)", { type: "datetime-local" })}
            {input("automation", "Only for this automation (its number; leave it empty for all)")}
            {input("reason", "Reason")}
            <label className="check-row"><input type="checkbox" data-testid="yt-permit-agree" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} /> {v.statement}</label>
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
