"use client";

/** Who presents and speaks in one run, why, and the way to choose somebody else while nothing was ordered. Shown inside the
 * execution; a run without a stored choice (an older one, or a silent format) shows nothing. */
import { MediaBadge } from "../m44/MediaBadge";
import { useCallback, useState } from "react";
import type { StudioCandidate, StudioPerson, StudioSelection } from "../../contracts/generated";
import { useClientAudience } from "../../lib/use-audience";
import { previewPath, providerName, studioApi, type Kind } from "../../lib/studio-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus } from "../m37/common";
import { Reasons, WideDialog, type Desk } from "./parts";
import { PersonDialog } from "./PeopleBrowser";
import { OverrideDialog, Proposal } from "./Plan";
import { PersonPicture, PlayPreview } from "./Previews";
import "./studio.css";

function Person({ desk, kind, c, id }: { desk: Desk; kind: Kind; c: StudioCandidate | null | undefined; id: string | null }) {
  useClientAudience();
  const { tenant, brand } = desk.at;
  const provider = (c?.provider_id ?? "mock") as StudioPerson["provider_id"];
  const load = useCallback(() => (id && provider !== "mock" ? studioApi.person({ provider_id: provider, kind, person_id: id }, { tenant, brand }) : Promise.resolve(null)), [id, provider, kind, tenant, brand]);
  const p = useSandbox(desk.mode, load).state.data;
  const [open, setOpen] = useState(false);
  const what = kind === "avatar" ? "Presenter" : "Voice";
  if (!c) return <div className="as-candidate" data-testid={`cast-${kind}`} data-person=""><span className="small muted">{what}</span><span>{kind === "avatar" ? "No presenter in this piece" : "No separate voice in this piece"}</span></div>;
  return (
    <div className="as-candidate" data-testid={`cast-${kind}`} data-person={c.person_id}>
      <span className="small muted">{what}</span>
      <div className="as-step-person as-bare">
        {kind === "avatar" && p ? <PersonPicture p={p} tenant={tenant} /> : null}
        <span className="as-grow"><strong>{c.name || "Name not in the list"}</strong><span className="small muted">{providerName(c.provider_id)}</span></span>
      </div>
      <Reasons items={c.reasons} />
      <span className="btn-row">
        {p?.previews.includes("audio") ? <PlayPreview path={previewPath(p, "audio", tenant)} part="audio" name={p.name} /> : null}
        {p ? <button type="button" className="btn btn-sm" onClick={() => setOpen(true)} aria-label={`Details of ${c.name}`}>Details</button> : null}
      </span>
      {open && p ? <PersonDialog desk={desk} who={p} onClose={() => setOpen(false)} /> : null}
    </div>
  );
}

export function RunCast({ desk, run, moving, only }: { desk: Desk; run: string; moving: boolean; only?: Kind }) {
  const { tenant, brand } = desk.at;
  const load = useCallback(() => studioApi.selections({ tenant, brand }, run), [tenant, brand, run]);
  const list = useSandbox(desk.mode, load);
  const [why, setWhy] = useState(false);
  const [edit, setEdit] = useState<StudioSelection | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const s = list.state.data?.items[0];
  if (!s) return null;
  return (
    <section className={only ? "stack" : "card"} aria-label="Who presents and speaks" data-testid="run-cast" data-status={s.status}>
      {only ? null : (
        <div className="card-head">
          <h2>Who presents and speaks</h2>
          {s.simulated ? <span className="small muted"><MediaBadge of={{ synthetic: true }} /> They do not appear in the test file.</span> : null}
        </div>
      )}
      <div className={only ? "stack" : "card-body stack"}>
        <div className="as-two">
          {only !== "voice" ? <Person desk={desk} kind="avatar" c={s.result.avatar} id={s.avatar_id} /> : null}
          {only !== "avatar" ? <Person desk={desk} kind="voice" c={s.result.voice} id={s.voice_id} /> : null}
        </div>
        <ActionStatus a={{ done, error: null }} testId="cast" />
        <span className="btn-row">
          <button type="button" className="btn btn-sm" onClick={() => setWhy(true)} data-testid="cast-why">Why, and who else was possible</button>
          {desk.chooser && moving ? <button type="button" className="btn btn-sm" onClick={() => setEdit(s)} data-testid="cast-change">Choose somebody else</button> : null}
        </span>
      </div>
      {why ? <WideDialog title="Why this choice" onClose={() => setWhy(false)} testId="selection-dialog"><Proposal desk={desk} p={s.result} /></WideDialog> : null}
      {edit ? <OverrideDialog desk={desk} s={edit} onClose={() => setEdit(null)} onSaved={() => (setEdit(null), setDone("The choice was replaced. It counts for everything not made yet."), list.refresh())} /> : null}
    </section>
  );
}
