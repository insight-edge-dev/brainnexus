"use client";

/**
 * Finished WhatsApp updates that wait for the person who posts them (Mission 47, PROPOSED). GET · POST /publishing/hand-overs.
 * WhatsApp Channels have no official way in for programs: a person takes the piece over, posts it on the phone and records the link.
 */
import { useCallback, useState } from "react";
import type { ReleaseView } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { channelApi } from "../../lib/publishing-client";
import { roleBlock } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { releaseApi } from "../../lib/whatsapp-client";
import { WhatsAppPackage } from "../m39/WhatsAppPackage";
import { ActionStatus, RoleNote, useAction } from "../m37/common";

export function HandOvers({ mode, brandId, roles, onDone }: { mode: ApiMode; brandId: string; roles: string[] | null; onDone: () => void }) {
  const act = useAction();
  const list = useSandbox(mode, useCallback(() => channelApi.handOvers(brandId), [brandId]));
  const [mine, setMine] = useState<ReleaseView | null>(null);
  const [link, setLink] = useState("");
  const [why, setWhy] = useState("");
  const block = roleBlock(roles, { anyOf: ["publisher"], what: "Posting an update" });
  const items = list.state.data?.items ?? [];
  if (!items.length && !mine) return null; // nothing waits; a person without a part in it sees nothing either
  const finish = (go: () => Promise<unknown>, said: string) =>
    void act.run(async () => { await go(); return said; }).then((ok) => {
      if (!ok) return;
      setMine(null);
      setLink("");
      setWhy("");
      list.refresh();
      onDone();
    });
  return (
    <section className="card" aria-labelledby="hand-over-h" data-testid="hand-overs">
      <div className="card-head"><div>
        <h2 id="hand-over-h">Ready to post on WhatsApp</h2>
        <p>Take one over, post it in the channel on your phone, and put its link here.</p>
      </div></div>
      <div className="card-body stack">
        {mine ? (
          <div className="stack" data-testid="hand-over-mine">
            <WhatsAppPackage jobId={mine.job_id} version={1} />
            <label className="field"><span>Link of the new update</span>
              <input className="input" value={link} maxLength={500} placeholder={`${mine.channel_url}/…`} data-testid="hand-over-link" onChange={(e) => setLink(e.target.value)} />
            </label>
            <div className="btn-row">
              <button type="button" className="btn btn-sm btn-primary" data-testid="hand-over-posted" disabled={act.busy || !link.trim()}
                onClick={() => finish(() => releaseApi("whatsapp").receipt(mine.release_id, { placement_url: link.trim(), asset_sha256: mine.asset_sha256 }), "The post is recorded.")}>
                I posted it
              </button>
              <input className="input" aria-label="Why it was not posted" placeholder="Why it was not posted" value={why} maxLength={500} data-testid="hand-over-why" onChange={(e) => setWhy(e.target.value)} />
              <button type="button" className="btn btn-sm" data-testid="hand-over-not" disabled={act.busy || why.trim().length < 3} onClick={() => finish(() => releaseApi("whatsapp").stop(mine.release_id, "not-placed", why.trim()), "It is recorded as not posted.")}>
                I did not post it
              </button>
            </div>
          </div>
        ) : (
          <ul className="list">
            {items.map((x) => (
              <li className="list-row" key={`${x.approval_id}-${x.account_id}`} data-testid="hand-over" data-ready={x.ready}>
                <div><strong>{x.title}</strong><p className="small muted">{x.account_name}{x.planned ? `, planned for ${x.planned}` : ""}. {x.why}</p></div>
                {x.ready ? (
                  <button type="button" className="btn btn-sm btn-primary" data-testid="hand-over-take" disabled={act.busy || !!block} onClick={() => void act.run(async () => setMine(await channelApi.takeOver(x.approval_id, x.account_id)))}>
                    Take it over
                  </button>
                ) : null}
              </li>
            ))}
          </ul>
        )}
        <RoleNote reason={block} testId="hand-over-role-note" />
        <ActionStatus a={act} testId="hand-over-action" />
      </div>
    </section>
  );
}
