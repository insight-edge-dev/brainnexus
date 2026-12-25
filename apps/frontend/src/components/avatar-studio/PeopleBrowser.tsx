"use client";

/**
 * Presenters or voices from the stored provider lists: searched, filtered and paged by the backend (the avatar list alone has
 * more than twelve thousand entries). The page, the preferences, the workflow panels and the override dialog all use this one
 * list; with `onPick` each entry can be chosen. Everything said about a person here is what the provider states.
 */
import { MediaBadge } from "../m44/MediaBadge";
import { useCallback, useEffect, useId, useState } from "react";
import type { StudioPeople, StudioPerson, StudioPersonRef } from "../../contracts/generated";
import { choiceName } from "../../lib/provider-selection-client";
import { dateText, FILTER_LABEL, FILTERS, filterValueText, languageText, PEOPLE_LIMIT, personKey, previewPath, providerName, studioApi, type Browse, type FilterKey, type Kind } from "../../lib/studio-client";
import { useSandbox } from "../../lib/use-sandbox";
import { Pager, useAction } from "../m37/common";
import { Kv, SectionGate } from "../m41/common";
import { Icon } from "../ui/Icon";
import { EmptyState, Notice } from "../ui/primitives";
import { ListAge, Reasons, RightBadge, WideDialog, type Desk, VoiceEnds } from "./parts";
import { PersonPicture, PlayPreview } from "./Previews";

const NOUN: Record<Kind, { one: string; many: string }> = { avatar: { one: "presenter", many: "presenters" }, voice: { one: "voice", many: "voices" } };
const SORT: Record<string, string> = { name: "Name", newest: "Last seen in the list", group: "Looks of one person together" };

export interface PickProps {
  onPick: (p: StudioPerson) => void;
  picked?: string | null;
  label?: string;
  /** Recording a right is how somebody gets open: there everybody in the list can be chosen. */
  anyone?: boolean;
}

/** One line of what the provider states about this person. */
function factsOf(p: StudioPerson): string {
  const parts = p.kind === "avatar" ? [p.orientation, p.type, p.gender] : [...p.languages.slice(0, 3).map(languageText), p.gender, ...p.accents.slice(0, 1)];
  const words = parts.filter((x): x is string => !!x).map((x) => x.replace(/_/g, " "));
  return words.length ? words.join(" · ") : "No details stated by the provider";
}

function Standing({ p }: { p: StudioPerson }) {
  return (
    <span className="chip-row">
      {p.selectable ? <span className="badge badge-ok">Can be chosen</span> : <span className="badge badge-neutral" title={p.blocked_by.map((n) => n.message).join(" ")}>Not open yet</span>}
      <RightBadge r={p.rights} />
      {!p.available ? <span className="badge badge-warn">No longer offered</span> : null}
      {p.own ? <span className="badge badge-accent">Own</span> : null}
      {p.provider_id === "mock" ? <MediaBadge of={{ synthetic: true }} /> : null}
    </span>
  );
}

function Star({ desk, p, onChange }: { desk: Desk; p: StudioPerson; onChange: (on: boolean) => void }) {
  const a = useAction();
  return (
    <button
      type="button"
      className={`btn btn-sm btn-ghost as-star${p.favourite ? " is-on" : ""}`}
      aria-pressed={p.favourite}
      aria-label={`Favourite: ${p.name}`}
      title={a.error ? "The favourite was not saved." : p.favourite ? "Remove from favourites" : "Add to favourites"}
      disabled={a.busy}
      data-testid="favourite"
      onClick={() => void a.run(async () => onChange((await studioApi.favourite(p, desk.at, !p.favourite)).favourite))}
    >
      <span aria-hidden="true">{p.favourite ? "★" : "☆"}</span>
      {a.error ? <span role="alert" className="small">not saved</span> : null}
    </button>
  );
}

export function PersonDialog({ desk, who, onClose, pick, onChanged }: { desk: Desk; who: StudioPersonRef; onClose: () => void; pick?: PickProps; onChanged?: () => void }) {
  const { tenant, brand } = desk.at;
  const load = useCallback(() => studioApi.person(who, { tenant, brand }), [who, tenant, brand]);
  const d = useSandbox(desk.mode, load);
  const p = d.state.data;
  return (
    <WideDialog
      title={p?.name ?? (who.kind === "avatar" ? "Presenter" : "Voice")}
      onClose={onClose}
      testId="person-dialog"
      foot={
        p && pick ? (
          <button type="button" className="btn btn-primary" disabled={!p.selectable && !pick.anyone} onClick={() => pick.onPick(p)} data-testid="person-dialog-pick">
            {pick.label ?? "Choose"}
          </button>
        ) : undefined
      }
    >
      <SectionGate state={d.state} retry={d.retry} what="Details" testId="person-detail" rows={1}>
        {(x) => (
          <div className="as-person" data-testid="person-detail" data-person={x.person_id}>
            {x.kind === "avatar" ? <PersonPicture p={x} tenant={tenant} large /> : null}
            <div className="stack" style={{ minWidth: 0 }}>
              <div className="row" style={{ gap: "0.5rem" }}>
                <Standing p={x} />
                <Star desk={desk} p={x} onChange={() => (d.refresh(), onChanged?.())} />
              </div>
              {x.previews.includes("video") ? <PlayPreview path={previewPath(x, "video", tenant)} part="video" name={x.name} /> : null}
              {x.previews.includes("audio") ? <PlayPreview path={previewPath(x, "audio", tenant)} part="audio" name={x.name} /> : null}
              {!x.selectable ? (
                <div data-testid="person-blocked">
                  <h3 className="as-h3">Why it cannot be chosen yet</h3>
                  <Reasons items={x.blocked_by} />
                </div>
              ) : null}
              {x.needed_for_real.length ? (
                <div data-testid="person-needed">
                  <h3 className="as-h3">Needed for real generation</h3>
                  <Reasons items={x.needed_for_real} />
                  <p className="small muted">Simulated work is not affected.</p>
                </div>
              ) : null}
              <dl className="kv">
                <Kv label="Provider" value={providerName(x.provider_id)} />
                {x.kind === "avatar" ? (
                  <>
                    <Kv label="Type" value={x.type?.replace(/_/g, " ")} />
                    <Kv label="Orientation" value={x.orientation} />
                    <Kv label="Works with" value={x.engines.map(choiceName).join(", ")} />
                    <Kv label="Style" value={x.styles.join(", ")} />
                    <Kv label="Clothing" value={x.clothing.join(", ")} />
                    <Kv label="Background" value={x.backgrounds.join(", ")} />
                  </>
                ) : (
                  <>
                    <Kv label="Languages" value={x.languages.map(languageText).join(", ")} />
                    <Kv label="Accent" value={x.accents.join(", ")} />
                    <Kv label="Speech models" value={x.voice?.models.join(", ")} />
                    {x.voice?.description ? <Kv label="Description" value={x.voice.description} /> : null}
                    {Object.entries(x.voice?.characteristics ?? {}).map(([k, v]) => (
                      <Kv key={k} label={k.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase())} value={v} />
                    ))}
                    <Kv label="From the Voice Library" value={x.voice ? (x.voice.from_voice_library ? `yes${x.voice.notice_days ? `, ${x.voice.notice_days} days' notice before it is withdrawn` : ""}` : "no") : null} />
                    {x.voice?.ends_on ? <Kv label="Withdrawn on" value={dateText(x.voice.ends_on)} /> : null}
                  </>
                )}
                <Kv label="Gender" value={x.gender} />
                {x.tags.length ? <Kv label="Tags" value={x.tags.join(", ")} /> : null}
                <Kv label="Right" value={<RightBadge r={x.rights} />} />
                {desk.admin ? <Kv label="Provider's id" value={x.person_id} mono /> : null}
              </dl>
              <p className="small muted">These details come from the provider&rsquo;s own list. Nothing is concluded from a name or a face.</p>
            </div>
          </div>
        )}
      </SectionGate>
    </WideDialog>
  );
}

function Actions({ p, pick, onOpen }: { p: StudioPerson; pick?: PickProps; onOpen: () => void }) {
  return (
    <span className="btn-row">
      <button type="button" className="btn btn-sm" onClick={onOpen} aria-label={`Details of ${p.name}`} data-testid="person-open">
        Details
      </button>
      {pick ? (
        <button type="button" className="btn btn-sm btn-primary" disabled={(!p.selectable && !pick.anyone) || pick.picked === p.person_id} onClick={() => pick.onPick(p)} aria-label={`${pick.label ?? "Choose"} ${p.name}`} data-testid="person-pick">
          {pick.picked === p.person_id ? "Chosen" : (pick.label ?? "Choose")}
        </button>
      ) : null}
    </span>
  );
}

export function PeopleBrowser({ desk, kind, pick, language, engine, onAddMany }: {
  desk: Desk;
  kind: Kind;
  pick?: PickProps;
  /** Start with this language or engine as a filter; the person can remove it. */
  language?: string | null;
  engine?: string | null;
  /** Super Admin: put the ticked people into a collection. */
  onAddMany?: (people: StudioPerson[]) => void;
}) {
  const { tenant, brand } = desk.at;
  const id = useId();
  const noun = NOUN[kind];
  const [b, setB] = useState<Browse>(() => ({ q: "", only: (desk.admin && !pick) || pick?.anyone ? "" : "selectable", sort: "name", offset: 0, filters: { ...(language && kind === "voice" ? { language } : {}), ...(engine && kind === "avatar" ? { engine } : {}) } }));
  const [typed, setTyped] = useState("");
  const [open, setOpen] = useState<StudioPersonRef | null>(null);
  const [ticked, setTicked] = useState<Map<string, StudioPerson>>(new Map());
  const [notStored, setNotStored] = useState(false);
  const [starred, setStarred] = useState<Record<string, boolean>>({});
  useEffect(() => {
    if (typed === b.q) return;
    const t = setTimeout(() => setB((x) => ({ ...x, q: typed, offset: 0 })), 350);
    return () => clearTimeout(t);
  }, [typed, b.q]);

  const load = useCallback(() => studioApi.people(kind, { tenant, brand }, b), [kind, tenant, brand, b]);
  const list = useSandbox<StudioPeople>(desk.mode, load);
  const loadFilters = useCallback(() => studioApi.filters(kind), [kind]);
  const filters = useSandbox(desk.mode, loadFilters);
  const loadCollections = useCallback(() => studioApi.collections({ tenant, brand: null }), [tenant]);
  const collections = useSandbox(desk.mode, loadCollections);
  const off = useCallback((code: string) => code === "READING_IS_OFF" && setNotStored(true), []);
  const set = (x: Partial<Browse>) => setB((o) => ({ ...o, offset: 0, ...x }));
  const setFilter = (k: FilterKey, v: string) => {
    const next = { ...b.filters };
    if (v) next[k] = v;
    else delete next[k];
    set({ filters: next });
  };
  const used = Object.entries(b.filters) as [FilterKey, string][];
  const available = filters.state.data?.filters ?? {};
  const clear = () => (setTyped(""), set({ q: "", filters: {} }));
  const mark = (p: StudioPerson): StudioPerson => (personKey(p) in starred ? { ...p, favourite: starred[personKey(p)] } : p);
  const tick = (p: StudioPerson) =>
    setTicked((m) => {
      const n = new Map(m);
      if (!n.delete(personKey(p))) n.set(personKey(p), p);
      return n;
    });
  const box = (p: StudioPerson) =>
    onAddMany ? <input type="checkbox" checked={ticked.has(personKey(p))} onChange={() => tick(p)} aria-label={`Select ${p.name}`} data-testid="person-tick" /> : null;
  const only = [
    { v: "selectable", t: `Open to this brand` },
    { v: "favourites", t: "Favourites" },
    { v: "recent", t: "Recently used" },
    ...(collections.state.data?.items ?? []).filter((c) => c.status === "active" && (kind === "avatar" ? c.avatars : c.voices) > 0).map((c) => ({ v: c.collection_id, t: `Collection: ${c.name}` })),
    { v: "", t: "The whole list" },
  ];

  return (
    <div className="stack" data-testid={`browse-${kind}`}>
      <div className="as-search" role="search" aria-label={`Search ${noun.many}`}>
        <div className="field as-grow">
          <label htmlFor={`${id}-q`}>Search</label>
          <input id={`${id}-q`} type="search" className="input" value={typed} maxLength={80} placeholder={kind === "avatar" ? "Name, clothing, setting" : "Name, use, tone"} onChange={(e) => setTyped(e.target.value)} data-testid={`${kind}-search`} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-only`}>Show</label>
          <select id={`${id}-only`} className="select" value={b.only} onChange={(e) => set({ only: e.target.value })} data-testid={`${kind}-only`}>
            {only.map((o) => (
              <option key={o.v} value={o.v}>
                {o.t}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-sort`}>Sort by</label>
          <select id={`${id}-sort`} className="select" value={b.sort} onChange={(e) => set({ sort: e.target.value })} data-testid={`${kind}-sort`}>
            {(filters.state.data?.sorts ?? ["name"]).map((s) => (
              <option key={s} value={s}>
                {SORT[s] ?? s}
              </option>
            ))}
          </select>
        </div>
      </div>
      <details className="as-filters" open={used.length > 0 || undefined}>
        <summary data-testid={`${kind}-filters`}>Filters{used.length ? ` (${used.length} active)` : ""}</summary>
        {filters.state.status === "error" ? <p className="small muted" role="alert">The filters cannot be read now. Search still works.</p> : null}
        <div className="form-grid">
          {FILTERS.filter((k) => (available[k]?.length ?? 0) > 0).map((k) => (
            <div className="field" key={k}>
              <label htmlFor={`${id}-${k}`}>{FILTER_LABEL[k]}</label>
              <select id={`${id}-${k}`} className="select" value={b.filters[k] ?? ""} onChange={(e) => setFilter(k, e.target.value)} data-testid={`${kind}-filter-${k}`}>
                <option value="">Any</option>
                {b.filters[k] && !available[k].some((v) => v.value === b.filters[k]) ? <option value={b.filters[k]}>{filterValueText(k, b.filters[k] ?? "")}</option> : null}
                {available[k].map((v) => (
                  <option key={v.value} value={v.value}>
                    {filterValueText(k, v.value)} ({v.count.toLocaleString("en-US")})
                  </option>
                ))}
              </select>
            </div>
          ))}
        </div>
      </details>
      {used.length ? (
        <div className="chip-row" aria-label="Active filters">
          {used.map(([k, v]) => (
            <button key={k} type="button" className="btn btn-sm" onClick={() => setFilter(k, "")} aria-label={`Remove filter ${FILTER_LABEL[k]}: ${filterValueText(k, v)}`}>
              {FILTER_LABEL[k]}: {filterValueText(k, v)} <Icon name="x" size={11} />
            </button>
          ))}
          <button type="button" className="btn btn-sm btn-ghost" onClick={clear}>
            Clear all
          </button>
        </div>
      ) : null}

      <SectionGate state={list.state} retry={list.retry} what={noun.many} testId={`${kind}-list`} rows={2}>
        {(d) => (
          <div className="stack" data-testid={`${kind}-list`} data-state={d.items.length ? "READY" : "EMPTY"}>
            <div className="as-line">
              <strong data-testid={`${kind}-total`} aria-live="polite">
                {d.total.toLocaleString("en-US")} {d.total === 1 ? noun.one : noun.many}
              </strong>
              <ListAge lists={d.lists} admin={desk.admin} />
            </div>
            {notStored && kind === "avatar" ? (
              <Notice tone="info">
                Pictures are shown when they were stored earlier. Reading from the provider is switched off
                {desk.admin ? "; it can be switched on under Provider lists" : "; your Super Admin can switch it on"}. Search, details and choosing work without them.
              </Notice>
            ) : null}
            {onAddMany && ticked.size ? (
              <div className="as-line as-picked" role="status">
                <span>{ticked.size} selected</span>
                <span className="btn-row">
                  <button type="button" className="btn btn-sm btn-primary" onClick={() => onAddMany([...ticked.values()])} data-testid={`${kind}-add-collection`}>
                    Add to a collection
                  </button>
                  <button type="button" className="btn btn-sm btn-ghost" onClick={() => setTicked(new Map())}>
                    Clear selection
                  </button>
                </span>
              </div>
            ) : null}
            {d.items.length === 0 ? (
              <EmptyState icon="users" title={b.q || used.length ? `No ${noun.many} match` : b.only === "favourites" ? "No favourites yet" : b.only === "recent" ? "Nothing used recently" : b.only === "selectable" ? `No ${noun.many} are open to this brand yet` : `No ${noun.many} here`} testId={`${kind}-empty`}>
                {b.q || used.length ? "Change the search or remove a filter. " : b.only === "selectable" ? "A Super Admin opens them with a collection, or a right is recorded for one. " : b.only === "favourites" ? "Mark one with the star to find it here. " : ""}
                {b.q || used.length ? (
                  <button type="button" className="btn btn-sm" onClick={clear}>Clear search and filters</button>
                ) : b.only !== "" ? (
                  <button type="button" className="btn btn-sm" onClick={() => set({ only: "" })} data-testid={`${kind}-show-all`}>Show the whole list</button>
                ) : null}
              </EmptyState>
            ) : kind === "avatar" ? (
              <ul className="person-grid">
                {d.items.map(mark).map((p) => (
                  <li key={personKey(p)} className={`person-card as-card${pick?.picked === p.person_id ? " is-picked" : ""}`} data-testid="person" data-person={p.person_id} data-selectable={p.selectable}>
                    <PersonPicture p={p} tenant={tenant} onProblem={off} />
                    <div className="as-card-body">
                      <div className="as-name">
                        {box(p)}
                        <strong>{p.name}</strong>
                        <Star desk={desk} p={p} onChange={(on) => setStarred((s) => ({ ...s, [personKey(p)]: on }))} />
                      </div>
                      <span className="small muted">{factsOf(p)}</span>
                      <Standing p={p} />
                      <Actions p={p} pick={pick} onOpen={() => setOpen(p)} />
                    </div>
                  </li>
                ))}
              </ul>
            ) : (
              <ul className="voice-list">
                {d.items.map(mark).map((p) => (
                  <li key={personKey(p)} className={`voice-row${pick?.picked === p.person_id ? " is-picked" : ""}`} data-testid="person" data-person={p.person_id} data-selectable={p.selectable}>
                    {box(p)}
                    <div className="as-grow">
                      <div className="as-name">
                        <strong>{p.name}</strong>
                        <Star desk={desk} p={p} onChange={(on) => setStarred((s) => ({ ...s, [personKey(p)]: on }))} />
                      </div>
                      <span className="small muted">{factsOf(p)}</span>
                      <VoiceEnds day={p.voice?.ends_on} />
                      <Standing p={p} />
                    </div>
                    {p.previews.includes("audio") ? <PlayPreview path={previewPath(p, "audio", tenant)} part="audio" name={p.name} /> : <span className="small muted">No sample</span>}
                    <Actions p={p} pick={pick} onOpen={() => setOpen(p)} />
                  </li>
                ))}
              </ul>
            )}
            {d.total > PEOPLE_LIMIT ? <Pager total={d.total} limit={PEOPLE_LIMIT} offset={b.offset} onChange={(offset) => setB((x) => ({ ...x, offset }))} testId={`${kind}-pager`} /> : null}
          </div>
        )}
      </SectionGate>
      {open ? (
        <PersonDialog
          desk={desk}
          who={open}
          onClose={() => setOpen(null)}
          onChanged={() => (setStarred({}), list.refresh())}
          pick={pick ? { ...pick, onPick: (p) => (setOpen(null), pick.onPick(p)) } : undefined}
        />
      ) : null}
    </div>
  );
}

/** A dialog around the list, for the places where one person is chosen (preferences, workflow step, override, rights). */
export function PickDialog({ desk, kind, title, picked, language, engine, anyone, onPick, onClose }: { desk: Desk; kind: Kind; title: string; picked?: string | null; language?: string | null; engine?: string | null; anyone?: boolean; onPick: (p: StudioPerson) => void; onClose: () => void }) {
  return (
    <WideDialog title={title} onClose={onClose} testId="pick-dialog">
      <PeopleBrowser desk={desk} kind={kind} language={language} engine={engine} pick={{ onPick, picked, anyone }} />
    </WideDialog>
  );
}

