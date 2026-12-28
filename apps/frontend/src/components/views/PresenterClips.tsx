"use client";

/**
 * The presenter clips of a brand (Mission 46): what was ordered for its pieces, how far each clip is, its file and captions, and the
 * way to give one up. A clip is ordered with a piece ("Who presents" in the Avatar & Voice Studio: presenter, voice, rights, price
 * and format), never here. The team of the client reads the list; its editor or publisher gives a clip up. Nothing here publishes.
 */
import Link from "next/link";
import { useCallback } from "react";
import { formatUtc } from "../../lib/format";
import { clipView, costText, jobLinks, presenterApi, type PresenterJob, type PresenterJobList } from "../../lib/presenter-client";
import { roleBlock, ROLE_REQUIREMENTS } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { useClientRead } from "../ClientReadGate";
import { useActorRoles } from "../forms/shared";
import { ActionStatus, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { MediaBadge } from "../m44/MediaBadge";
import { EmptyState, StatusBadge } from "../ui/primitives";

const SHOWN = 10;

function Clip({ brandId, job, busy, block, onGiveUp }: { brandId: string; job: PresenterJob; busy: boolean; block: string | null; onGiveUp: () => void }) {
  const v = clipView(job);
  const links = jobLinks(brandId, job);
  return (
    <li className="stack" data-testid="presenter-clip" data-state={job.state} style={{ padding: "0.75rem 0" }}>
      <div className="row">
        <StatusBadge value={job.state} label={v.label} />
        <MediaBadge of={job} />
        <span className="small muted">{formatUtc(job.created_at)} · at most {job.bound_seconds} s</span>
      </div>
      <p className="small" style={{ margin: 0, overflowWrap: "anywhere" }} data-testid="presenter-clip-detail">{v.detail}</p>
      {links.preview ? (
        <video src={links.preview} controls playsInline preload="none" poster={links.thumbnail ?? undefined} aria-label={`Presenter clip of ${formatUtc(job.created_at)}`} style={{ maxWidth: "100%", maxHeight: 280 }} data-testid="presenter-clip-preview" />
      ) : null}
      <span className="btn-row">
        {v.rights ? <Link className="btn btn-sm" href="/avatar-studio/rights" data-testid="presenter-clip-rights">Rights of presenters and voices</Link> : null}
        {links.download ? <a className="btn btn-sm" href={links.download} download={job.synthetic ? "TEST-FIXTURE_presenter.mp4" : true} data-testid="presenter-clip-download">Download</a> : null}
        {links.captions ? <a className="btn btn-sm" href={links.captions} download data-testid="presenter-clip-captions">Captions</a> : null}
        {v.cancellable ? (
          <button type="button" className="btn btn-sm" onClick={onGiveUp} disabled={busy || !!block} aria-label={`Give this clip up, ${formatUtc(job.created_at)}`} data-testid="presenter-clip-cancel">
            Give this clip up
          </button>
        ) : null}
      </span>
      {v.cancellable && block ? <span className="small muted" data-testid="presenter-clip-block">{block}</span> : null}
      {typeof job.cost_bound_microcredits === "number" ? <span className="small muted" data-testid="presenter-clip-cost">Price of the service: {costText(job.cost_bound_microcredits, job.synthetic)}</span> : null}
    </li>
  );
}

export function PresenterClips({ brandId }: { brandId: string }) {
  const load = useCallback(() => presenterApi.jobs(brandId), [brandId]);
  const clips = useSandbox<PresenterJobList>("connected-sandbox", load);
  const roles = useActorRoles("connected-sandbox");
  const reading = !!useClientRead();
  const a = useAction();
  const block = reading ? "An editor or a publisher of the client can give it up." : roleBlock(roles, ROLE_REQUIREMENTS.presenterClip);
  const giveUp = (id: string) =>
    void a.run(async () => {
      const r = await presenterApi.cancel(brandId, id);
      clips.refresh();
      return r.effect === "CANCELLED_NOT_SENT" ? "The clip was given up. It had not been sent, so it costs nothing." : "The clip will not be used. It had been sent already, so it can still count.";
    });
  return (
    <section className="card" aria-label="Presenter clips" data-testid="presenter-clips">
      <div className="card-head">
        <div>
          <h2>Presenter clips</h2>
          <p>Ordered with the pieces of this brand. <Link href="/avatar-studio/plan">Plan a piece with a presenter</Link></p>
        </div>
      </div>
      <ActionStatus a={a} testId="presenter-clip-action" />
      <SectionGate state={clips.state} retry={clips.retry} what="the presenter clips" testId="presenter-clips-list">
        {(d) =>
          d.items.length === 0 ? (
            <EmptyState icon="inbox" title="No presenter clip yet" testId="presenter-clips-empty">A clip appears here when a piece with a presenter orders it.</EmptyState>
          ) : (
            <>
              {d.items.length > SHOWN ? <p className="small muted">The newest {SHOWN}</p> : null}
              <ul className="list">
                {d.items.slice(0, SHOWN).map((j) => <Clip key={j.job_id} brandId={brandId} job={j} busy={a.busy} block={block} onGiveUp={() => giveUp(j.job_id)} />)}
              </ul>
            </>
          )
        }
      </SectionGate>
    </section>
  );
}
