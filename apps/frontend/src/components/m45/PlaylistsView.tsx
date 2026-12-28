"use client";

/**
 * Playlists of published YouTube videos (Mission 45, C059): kept, proposed by the system as a hint, written down by one person and approved by
 * another one. Only active videos are in a list; one that stopped being active is named with the reason. GET /playlists; written through the
 * registry `playlist`. Nothing is made at YouTube.
 */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { BrandList, Playlist, Playlists, PlaylistVideo } from "../../contracts/generated";
import { contentHref } from "../../lib/content-client";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { playlistsApi, registriesApi } from "../../lib/registries-client";
import { ROLE_REQUIREMENTS, roleBlock } from "../../lib/roles";
import { sandboxApi } from "../../lib/sandbox-client";
import { useSandbox } from "../../lib/use-sandbox";
import { useClientRead } from "../ClientReadGate";
import { BrandSelect, newKey, useActorRoles, usePropertyLimit, YOUR_PROPERTY } from "../forms/shared";
import { ActionStatus, ConnectedOnly, RoleNote, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { EmptyState, Notice, PageHeader } from "../ui/primitives";
import { RegistryReview } from "./RegistryReview";

/** `own`: the videos the list had, with those that are not active any more. */
type Draft = { key: string | null; title: string; about: string; account: string; videos: string[]; own: PlaylistVideo[] };
const EMPTY: Draft = { key: null, title: "", about: "", account: "", videos: [], own: [] };
const n = (x: number) => `${x} ${x === 1 ? "video" : "videos"}`;

export function PlaylistsView({ mode }: { mode: ApiMode }) {
  return (
    <>
      <PageHeader eyebrow="Content" title="Playlists" subtitle="Published YouTube videos that belong together. One person writes a list, another one approves it." />
      {mode === "connected-sandbox" ? <Brand mode={mode} /> : <ConnectedOnly what="This page" />}
    </>
  );
}

function Brand({ mode }: { mode: ApiMode }) {
  const id = useId();
  const reading = useClientRead();
  const load = useCallback(() => sandboxApi.brands(), []);
  const s = useSandbox<BrandList>(mode, load);
  const [chosen, setChosen] = useState("");
  return (
    <SectionGate state={s.state} retry={s.retry} what="Your brands" testId="playlists-brands">
      {(d) => {
        const brand = reading?.brand_id ?? (d.items.some((b) => b.brand_id === chosen) ? chosen : d.items[0]?.brand_id);
        if (!brand) return <EmptyState icon="brand" title="No brand yet" testId="playlists-no-brand">Playlists belong to a brand.</EmptyState>;
        return (
          <div className="stack">
            {!reading && d.items.length > 1 ? <div style={{ maxWidth: "20rem" }}><BrandSelect id={id} brands={d.items} value={brand} onChange={setChosen} /></div> : null}
            <Lists key={brand} mode={mode} brandId={brand} />
          </div>
        );
      }}
    </SectionGate>
  );
}

function Lists({ mode, brandId }: { mode: ApiMode; brandId: string }) {
  const load = useCallback(() => playlistsApi.view(brandId), [brandId]);
  const s = useSandbox<Playlists>(mode, load);
  const roles = useActorRoles(mode);
  const limit = usePropertyLimit(mode, YOUR_PROPERTY);
  const reading = useClientRead();
  const act = useAction();
  const [draft, setDraft] = useState<Draft | null>(null);
  const [remove, setRemove] = useState<Playlist | null>(null);
  const block = roleBlock(roles, ROLE_REQUIREMENTS.registryAuthor);
  const mayWrite = !reading && !block;
  const take = (p: Playlist) =>
    void act
      .run(async () => {
        await registriesApi.create("playlist", { subject_key: p.key, action: "REVOKE", value: {}, brand_id: brandId, note: null }, newKey());
        s.refresh();
        return "The playlist is removed here. If it also exists at YouTube, a person removes it there.";
      })
      .then(() => setRemove(null));
  return (
    <SectionGate state={s.state} retry={s.retry} what="The playlists" testId="playlists-state">
      {(v) => {
        const active = v.videos.filter((x) => x.active);
        const channel = (id: string) => v.accounts.find((a) => a.account_id === id)?.name ?? id;
        const known = new Map(v.videos.map((x) => [x.job_id, x]));
        const few = !v.accounts.length ? "No YouTube account is set up for this brand yet." : active.length < v.smallest ? `A playlist needs at least ${v.smallest} published videos that are still active. This brand has ${active.length}.` : null;
        return (
          <div className="stack" data-testid="playlists">
            <Notice tone="info" icon="lock">Lists are kept and approved here. Nothing is made or changed at YouTube: a person does that there, from the approved list.</Notice>
            <ActionStatus a={act} testId="playlist" />
            {draft ? (
              <Form key={draft.key ?? draft.videos.join()} v={v} was={draft} brandId={brandId} onClose={() => setDraft(null)} onDone={() => { setDraft(null); s.refresh(); }} />
            ) : (
              <section className="card" aria-labelledby="playlists-h">
                <div className="card-head">
                  <div>
                    <h2 id="playlists-h">Your playlists</h2>
                    <p>A list counts when another person approved it and at least {v.smallest} of its videos are still active.</p>
                  </div>
                  {mayWrite ? <button type="button" className="btn btn-primary" disabled={few !== null} title={few ?? undefined} onClick={() => setDraft({ ...EMPTY, account: v.accounts[0].account_id })} data-testid="playlist-new">New playlist</button> : null}
                </div>
                {few || ((block ?? limit) && !reading) ? <div className="card-pad stack" style={{ paddingTop: 0 }}>{few ? <p className="small muted" data-testid="playlists-few">{few}</p> : null}{reading ? null : <RoleNote reason={block ?? limit} testId="playlists-role" />}</div> : null}
                {v.playlists.length ? (
                  <ul className="list" style={{ margin: 0, padding: 0 }}>
                    {v.playlists.map((p) => (
                      <li key={p.key} className="list-row stack" data-testid="playlist" data-key={p.key} data-status={p.status} data-force={p.in_force} style={{ overflowWrap: "anywhere" }}>
                        <strong>{p.title} <State p={p} smallest={v.smallest} /> {p.practice ? <span className="badge">practice</span> : null}</strong>
                        <span className="small">{p.about}</span>
                        <span className="small muted">{channel(p.account_id)} · {p.active_videos === p.videos.length ? n(p.videos.length) : `${p.active_videos} of ${n(p.videos.length)} active`} · written {formatUtc(p.created_at)}</span>
                        <ol className="stack" style={{ margin: 0, paddingLeft: "1.4rem", gap: 6 }}>
                          {p.videos.map((x) => <li key={x.job_id} className="small" data-testid="playlist-video" data-active={x.active}><Video x={x} tenant={reading?.tenant_id ?? null} /></li>)}
                        </ol>
                        {p.status === "PENDING_REVIEW" ? <RegistryReview registry="playlist" brandId={brandId} entry={p} roles={roles} onDone={s.refresh} testId="playlist" /> : null}
                        {mayWrite ? (
                          <div className="btn-row">
                            <button type="button" className="btn btn-sm" aria-label={`Change ${p.title}`} onClick={() => setDraft({ key: p.key, title: p.title, about: p.about, account: p.account_id, videos: p.videos.filter((x) => x.active).map((x) => x.job_id), own: p.videos })} data-testid="playlist-edit">Change</button>
                            <button type="button" className="btn btn-sm" aria-label={`Remove ${p.title}`} onClick={() => setRemove(p)} data-testid="playlist-remove">Remove</button>
                          </div>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                ) : <EmptyState icon="layers" title="No playlist yet" testId="playlists-empty">{few ? "A list can be written when enough videos are published." : "Write one yourself, or begin with a proposal below."}</EmptyState>}
              </section>
            )}
            {!draft && v.suggestions.length ? (
              <section className="card" aria-labelledby="playlists-hint-h">
                <div className="card-head"><div><h2 id="playlists-hint-h">Videos about the same subject</h2><p>A proposal from their titles, subjects and sources. Nothing is kept until a person writes it down.</p></div></div>
                <ul className="list" style={{ margin: 0, padding: 0 }}>
                  {v.suggestions.map((x) => (
                    <li key={x.videos.join()} className="list-row stack" data-testid="playlist-suggestion" style={{ overflowWrap: "anywhere" }}>
                      <strong>{x.title} {x.practice ? <span className="badge">practice</span> : null}</strong>
                      <span className="small muted">{channel(x.account_id)} · {x.why}</span>
                      <ol className="small" style={{ margin: 0, paddingLeft: "1.4rem" }}>{x.videos.map((j) => <li key={j}>{known.get(j)?.title ?? "A video"}</li>)}</ol>
                      {mayWrite ? <div className="btn-row"><button type="button" className="btn btn-sm" aria-label={`Use this proposal: ${x.title}`} onClick={() => setDraft({ ...EMPTY, title: x.title, account: x.account_id, videos: x.videos })} data-testid="playlist-use">Use this proposal</button></div> : null}
                    </li>
                  ))}
                </ul>
              </section>
            ) : null}
            {remove ? (
              <ConfirmDialog title="Remove this playlist?" confirmLabel="Remove" confirmTone="danger" busy={act.busy} onCancel={() => setRemove(null)} onConfirm={() => take(remove)}>
                “{remove.title}” no longer counts from now on. The videos stay as they are, and the history keeps who wrote and approved it.
              </ConfirmDialog>
            ) : null}
          </div>
        );
      }}
    </SectionGate>
  );
}

function State({ p, smallest }: { p: Playlist; smallest: number }) {
  if (p.status === "REJECTED") return <span className="badge badge-bad">rejected</span>;
  if (p.active_videos < smallest) return <span className="badge badge-warn">held: too few active videos</span>;
  return p.status === "ACTIVE" ? <span className="badge badge-ok">approved</span> : <span className="badge badge-warn">waits for another person</span>;
}

function Video({ x, tenant }: { x: PlaylistVideo; tenant: string | null }) {
  return (
    <>
      {x.content_id ? <Link href={contentHref(x.content_id, tenant)}>{x.title}</Link> : x.title}
      {x.link ? <> · <a href={x.link} target="_blank" rel="noreferrer" aria-label={`${x.title} at YouTube`}>at YouTube</a></> : null}
      {x.active ? null : <span className="muted"> · left out: {x.why_not}</span>}
    </>
  );
}

function Form({ v, was, brandId, onClose, onDone }: { v: Playlists; was: Draft; brandId: string; onClose: () => void; onDone: () => void }) {
  const id = useId();
  const act = useAction();
  const [f, setF] = useState(was);
  const shown = new Set(v.videos.map((x) => x.job_id)); // an older video of the list may be beyond the newest ones that are shown
  const choice = [...v.videos, ...was.own.filter((x) => !shown.has(x.job_id))].filter((x) => x.active && x.account_id === f.account);
  const gone = was.own.filter((x) => !x.active).map((x) => x.title);
  const by = new Map(choice.map((x) => [x.job_id, x]));
  const picked = f.videos.filter((j) => by.has(j));
  const kind = picked.length ? by.get(picked[0])!.practice : null; // practice videos and real ones never share a list
  const missing = f.title.trim().length < 3 ? "Give the playlist a title." : f.about.trim().length < 10 ? "Say in a sentence what the videos are about." : picked.length < v.smallest ? `Choose at least ${v.smallest} videos.` : picked.length > v.largest ? `At most ${v.largest} videos.` : null;
  const move = (i: number, by_: number) => {
    const next = [...picked];
    [next[i], next[i + by_]] = [next[i + by_], next[i]];
    setF({ ...f, videos: next });
  };
  const save = () =>
    void act
      .run(async () => {
        await registriesApi.create("playlist", { subject_key: f.key ?? `list-${newKey().slice(0, 8)}`, action: "RECORD", value: { title: f.title.trim(), about: f.about.trim(), account_id: f.account, videos: picked }, brand_id: brandId, note: null }, newKey());
      })
      .then((ok) => ok && onDone());
  return (
    <form className="card" data-testid="playlist-form" aria-labelledby={`${id}-h`} onSubmit={(e) => { e.preventDefault(); if (!missing && !act.busy) save(); }}>
      <div className="card-head"><div><h2 id={`${id}-h`}>{f.key ? "Change the playlist" : "New playlist"}</h2>{f.key ? <p>The changed list waits until another person approves it.</p> : null}</div></div>
      <div className="card-pad stack" style={{ paddingTop: 0 }}>
        <div className="grid grid-2">
          <div className="field"><label htmlFor={`${id}-t`}>Title</label><input id={`${id}-t`} className="input" maxLength={150} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} data-testid="playlist-title" /></div>
          <div className="field"><label htmlFor={`${id}-c`}>YouTube channel</label>
            <select id={`${id}-c`} className="select" value={f.account} onChange={(e) => setF({ ...f, account: e.target.value, videos: [] })} data-testid="playlist-channel">
              {v.accounts.map((a) => <option key={a.account_id} value={a.account_id}>{a.name}</option>)}
            </select>
          </div>
        </div>
        <div className="field"><label htmlFor={`${id}-a`}>What the videos are about</label><textarea id={`${id}-a`} className="textarea" rows={2} maxLength={500} value={f.about} onChange={(e) => setF({ ...f, about: e.target.value })} data-testid="playlist-about" /></div>
        {gone.length ? <Notice tone="warn"><span data-testid="playlist-gone">Not active any more, so not in the changed list: {gone.join(", ")}.</span></Notice> : null}
        <fieldset className="stack" style={{ border: 0, margin: 0, padding: 0 }}>
          <legend className="small"><strong>Active videos of this channel</strong></legend>
          {choice.length ? choice.map((x) => (
            <label key={x.job_id} className="check-row" style={{ overflowWrap: "anywhere" }}>
              <input type="checkbox" checked={picked.includes(x.job_id)} disabled={kind !== null && x.practice !== kind} onChange={(e) => setF({ ...f, videos: e.target.checked ? [...picked, x.job_id] : picked.filter((j) => j !== x.job_id) })} data-testid="playlist-pick" data-job={x.job_id} />
              <span>{x.title}{x.practice ? " (practice)" : ""}</span>
            </label>
          )) : <p className="small muted">This channel has no active video yet.</p>}
          {choice.some((x) => x.practice) && choice.some((x) => !x.practice) ? <p className="small muted">Practice videos and real ones never share a list.</p> : null}
        </fieldset>
        {picked.length > 1 ? (
          <div className="stack" style={{ gap: 6 }}>
            <strong className="small">Order in the list</strong>
            <ol style={{ margin: 0, paddingLeft: "1.4rem" }} data-testid="playlist-order">
              {picked.map((j, i) => {
                const t = by.get(j)!.title;
                return (
                  <li key={j} className="small" style={{ overflowWrap: "anywhere", marginBottom: 6 }}>
                    <span className="row" style={{ justifyContent: "space-between", flexWrap: "nowrap" }}>
                      <span style={{ minWidth: 0 }}>{t}</span>
                      <span className="btn-row" style={{ flexWrap: "nowrap" }}>
                        <button type="button" className="btn btn-sm" disabled={i === 0} aria-label={`Move ${t} up`} onClick={() => move(i, -1)}>↑</button>
                        <button type="button" className="btn btn-sm" disabled={i === picked.length - 1} aria-label={`Move ${t} down`} onClick={() => move(i, 1)}>↓</button>
                      </span>
                    </span>
                  </li>
                );
              })}
            </ol>
          </div>
        ) : null}
        {missing ? <p className="small muted" data-testid="playlist-missing">{missing}</p> : null}
        <div className="btn-row">
          <button type="submit" className="btn btn-primary" disabled={missing !== null || act.busy} data-testid="playlist-save">{act.busy ? "Saving…" : "Save for the second person"}</button>
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
        </div>
        <ActionStatus a={act} testId="playlist-form" />
      </div>
    </form>
  );
}
