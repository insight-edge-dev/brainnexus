"use client";

/**
 * Manual release of one WhatsApp update (Mission 44; PROPOSED ADR-0075; closed by default). Three people take part: an
 * independent reviewer, the person who gives the GO, and the person who posts. The backend decides everything; this page
 * shows where the release stands and offers the one next step.
 */
import { useCallback, useState } from "react";
import type { ReleaseStatus } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import { roleBlock } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { releaseApi, whatsappApi } from "../../lib/whatsapp-client";
import { ActionError, ActionStatus, RoleNote, useAction } from "../m37/common";
import { Notice } from "../ui/primitives";

const STAGE: Record<string, string> = {
  REQUESTED: "Waiting for the independent reviewer.",
  REVIEWED: "Reviewed. Waiting for the GO of the release approver.",
  GO: "GO given. The publisher can open the work order.",
  PLACED: "The work order is open. Post once, then record the link.",
  CLOSED: "Closed.",
  REVOKED: "Stopped by a person.",
  EXPIRED: "Expired. Start again.",
};
const STEP: Record<string, string> = { REQUEST: "Asked for", REVIEW: "Reviewed", GO: "GO given", PLACE: "Work order opened", RECEIPT: "Posted, link recorded", NOT_PLACED: "Not posted", REVOKE: "Stopped" };

export function ManualRelease({ jobId, version, roles, onDone }: { jobId: string; version: number; roles: string[] | null; onDone: () => void }) {
  const act = useAction();
  const load = useCallback(() => releaseApi.status(jobId), [jobId, version]); // eslint-disable-line react-hooks/exhaustive-deps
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
    reload();
    onDone();
  };
  const go = () =>
    act
      .run(async () => {
        if (step === "request") return void (await releaseApi.request(jobId, { channel_url: f.link.trim(), reason: f.reason.trim() }));
        if (!r) return;
        if (step === "receipt") {
          await releaseApi.receipt(r.release_id, { placement_url: f.link.trim(), observed_at: new Date(f.at).toISOString(), asset_sha256: r.asset_sha256, note: f.reason.trim() });
          return "The post is recorded.";
        }
        // what the person saw is what gets signed: the package is read again and compared by the backend
        const p = await whatsappApi.contentPackage(jobId);
        const seen = { asset_sha256: p.asset_sha256, content_sha256: p.content_sha256, reason: f.reason.trim() };
        if (step === "place") await releaseApi.place(r.release_id, seen);
        else await releaseApi.sign(r.release_id, step === "go" ? "go" : "review", { ...seen, evidence_ref: f.ref.trim(), evidence_sha256: f.sha.trim() });
      })
      .then(done);
  const missing = f.reason.trim().length < 3 || ((step === "request" || step === "receipt") && !f.link.trim()) || (step === "receipt" && !f.at) || ((step === "review" || step === "go") && (!f.ref.trim() || !/^[0-9a-f]{64}$/.test(f.sha.trim())));
  return (
    <section className="stack" data-testid="wa-release" data-open={s.open} data-state={state ?? "NONE"} aria-labelledby={`wa-rl-${jobId}`}>
      <h3 id={`wa-rl-${jobId}`}>Release for one real post</h3>
      {s.open ? null : (
        <div data-testid="wa-release-closed">
          <Notice tone="info">Real posting is closed here. {s.reasons.map((x) => x.message).join(" ")}</Notice>
        </div>
      )}
      {r ? (
        <>
          <p>
            {r.outcome === "PUBLISHED" ? "Posted. " : r.outcome === "NOT_PLACED" ? "Not posted. " : ""}
            {STAGE[r.state]} {["REQUESTED", "REVIEWED", "GO"].includes(r.state) ? `Valid until ${formatUtc(r.expires_at)}.` : ""}
          </p>
          <ul className="small">
            {r.decisions.map((d) => (
              <li key={`${d.kind}-${d.created_at}`}>
                {STEP[d.kind] ?? d.kind}: {d.actor_id}, {formatUtc(d.created_at)}. {d.reason}
              </li>
            ))}
          </ul>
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
          {step === "request" ? field("link", "Link of the channel", { placeholder: "https://whatsapp.com/channel/…" }) : null}
          {step === "review" || step === "go" ? field("ref", "Where the signed record is kept") : null}
          {step === "review" || step === "go" ? field("sha", "SHA-256 of the signed record") : null}
          {step === "receipt" ? field("link", "Link of the new update", { placeholder: `${r?.channel_url}/…` }) : null}
          {step === "receipt" ? field("at", "When you saw it in the channel", { type: "datetime-local" }) : null}
          {field("reason", step === "receipt" ? "Note" : "Reason")}
          <div className="btn-row">
            <button type="submit" className="btn btn-sm btn-primary" data-testid="wa-release-next" disabled={act.busy || missing || !!block}>
              {step === "request" ? "Ask for the release" : step === "review" ? "Record my independent review" : step === "go" ? "Give the GO for one post" : step === "place" ? "Open the work order" : "Record the post"}
            </button>
            {r && (step === "receipt" || step === "review" || step === "go" || step === "place") ? (
              <button type="button" className="btn btn-sm btn-danger" data-testid="wa-release-stop" disabled={act.busy || f.reason.trim().length < 3} onClick={() => void act.run(async () => void (await releaseApi.stop(r.release_id, step === "receipt" ? "not-placed" : "revoke", f.reason.trim()))).then(done)}>
                {step === "receipt" ? "Not posted" : "Stop this release"}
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
