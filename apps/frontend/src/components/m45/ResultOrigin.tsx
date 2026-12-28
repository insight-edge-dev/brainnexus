"use client";

/**
 * Which piece a result of unknown origin came from, when a person finds out later (Mission 45; GET /result-origins, registry `origin`).
 * One person says it and how it is known, another one approves. It stays outside every counted figure: it was said, not measured.
 */
import { useCallback, useState } from "react";
import type { ResultOrigins } from "../../contracts/generated";
import { formatUtc, platformLabel } from "../../lib/format";
import { originsApi, registriesApi } from "../../lib/registries-client";
import { ROLE_REQUIREMENTS, roleBlock } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { useClientRead } from "../ClientReadGate";
import { newKey, useActorRoles, usePropertyLimit, YOUR_PROPERTY } from "../forms/shared";
import { ActionError, ActionStatus, RoleNote, useAction } from "../m37/common";
import { RegistryReview } from "./RegistryReview";

export function useOrigins(brandId: string) {
  const load = useCallback(() => originsApi.view(brandId), [brandId]);
  const { state, refresh } = useSandbox<ResultOrigins>("connected-sandbox", load);
  return { data: state.data, error: state.error, refresh, roles: useActorRoles("connected-sandbox"), limit: usePropertyLimit("connected-sandbox", YOUR_PROPERTY) };
}
type Origins = ReturnType<typeof useOrigins>;

export function OriginOf({ o, result, at, brandId }: { o: Origins; result: string; at: string; brandId: string }) {
  const act = useAction();
  const reading = useClientRead();
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ job: "", basis: "" });
  if (!o.data) return null;
  const e = o.data.words.find((x) => x.result_id === result);
  const pieces = o.data.pieces.filter((p) => p.went_out_at !== null && p.went_out_at <= at);
  const block = roleBlock(o.roles, ROLE_REQUIREMENTS.registryAuthor);
  const missing = !f.job || f.basis.trim().length < 10;
  const send = (action: "RECORD" | "REVOKE") =>
    void act
      .run(async () => {
        await registriesApi.create("origin", { subject_key: result, action, value: action === "RECORD" ? { job_id: f.job, basis: f.basis.trim() } : {}, brand_id: brandId, note: null }, newKey());
        return action === "RECORD" ? "Stored. It holds after another person approved it." : "Taken back. The origin is unknown again.";
      })
      .then((ok) => {
        if (!ok) return;
        setOpen(false);
        o.refresh();
      });
  return (
    <div className="stack" style={{ gap: 6 }} data-testid="origin" data-status={e?.status ?? "NONE"}>
      {e ? (
        <span className="small">
          {e.status === "ACTIVE" ? "Found later" : e.status === "PENDING_REVIEW" ? "Waits for another person" : "Rejected"}: came from “{e.piece ?? e.job_id}”. {e.author_id} says: {e.basis}
        </span>
      ) : null}
      {e?.status === "PENDING_REVIEW" ? <RegistryReview registry="origin" brandId={brandId} entry={e} roles={o.roles} onDone={o.refresh} testId="origin" /> : null}
      {reading || block ? null : open ? (
        <form className="stack" data-testid="origin-form" onSubmit={(x) => { x.preventDefault(); if (!missing && !act.busy) send("RECORD"); }}>
          <label className="field">
            <span>The piece it came from</span>
            <select className="select" value={f.job} onChange={(x) => setF({ ...f, job: x.target.value })} data-testid="origin-piece">
              <option value="">Choose a piece</option>
              {pieces.map((p) => <option key={p.job_id} value={p.job_id}>{platformLabel(p.platform)} · {p.title} · {formatUtc(p.went_out_at)}</option>)}
            </select>
          </label>
          <label className="field"><span>How it is known (name the record, never a person)</span><input className="input" maxLength={300} value={f.basis} onChange={(x) => setF({ ...f, basis: x.target.value })} data-testid="origin-basis" /></label>
          <div className="btn-row">
            <button type="submit" className="btn btn-sm btn-primary" disabled={missing || act.busy} data-testid="origin-save">Save for the second person</button>
            <button type="button" className="btn btn-sm" onClick={() => setOpen(false)}>Cancel</button>
          </div>
        </form>
      ) : (
        <div className="btn-row">
          <button type="button" className="btn btn-sm" disabled={!pieces.length} onClick={() => setOpen(true)} data-testid="origin-edit">{e ? "Another piece" : "I found out where it came from"}</button>
          {e && e.status !== "REJECTED" ? <button type="button" className="btn btn-sm" disabled={act.busy} onClick={() => send("REVOKE")} data-testid="origin-revoke">Take this back</button> : null}
          {pieces.length ? null : <span className="small muted" data-testid="origin-no-piece">No piece had really gone out before this result.</span>}
        </div>
      )}
      <ActionStatus a={act} testId="origin" />
    </div>
  );
}

/** The results people joined to a piece afterwards, beside the counted ones and never added to them. */
export function FoundLater({ o }: { o: Origins }) {
  const reading = useClientRead();
  if (o.error) return <ActionError error={o.error} testId="origins-error" />;
  if (!o.data) return <p className="small muted" role="status">Loading what was found out later…</p>;
  const block = roleBlock(o.roles, ROLE_REQUIREMENTS.registryAuthor);
  return (
    <>
      {reading ? null : <RoleNote reason={block ?? o.limit} testId="origin-role" />}
      {o.data.found_later.length ? (
        <p className="small" style={{ margin: 0 }} data-testid="found-later">
          Found later: {o.data.found_later.map((x) => `“${x.piece ?? x.job_id}” ${x.results} ${x.results === 1 ? "result" : "results"}`).join(", ")}. A person said this and another one approved it; it is not added to the counted results.
        </p>
      ) : null}
    </>
  );
}
