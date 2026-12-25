"use client";

/** Approved collections: the presenters and voices a Super Admin opens to chosen clients. Clients see the ones opened to them. */
import { useCallback, useId, useState } from "react";
import type { StudioCollection, StudioPerson, StudioPersonRef } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import { platformApi } from "../../lib/multiclient-client";
import { PEOPLE_LIMIT, studioApi, type Kind } from "../../lib/studio-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, clientLabel, Pager, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { EmptyState } from "../ui/primitives";
import { PersonDialog } from "./PeopleBrowser";
import { WideDialog, type Desk } from "./parts";

function ClientTicks({ mode, value, onChange }: { mode: Desk["mode"]; value: string[]; onChange: (v: string[]) => void }) {
  const load = useCallback(() => platformApi.clients({ limit: 100 }), []);
  const c = useSandbox(mode, load);
  return (
    <fieldset className="as-ticks">
      <legend>Open to these clients</legend>
      <SectionGate state={c.state} retry={c.retry} what="Clients" testId="collection-clients" rows={0}>
        {(d) =>
          d.items.map((x) => (
            <label key={x.tenant_id} className="check-row">
              <input type="checkbox" checked={value.includes(x.tenant_id)} onChange={() => onChange(value.includes(x.tenant_id) ? value.filter((v) => v !== x.tenant_id) : [...value, x.tenant_id])} data-testid={`collection-client-${x.tenant_id}`} />
              {clientLabel(x)}
            </label>
          ))
        }
      </SectionGate>
    </fieldset>
  );
}

const ref = (p: StudioPersonRef): StudioPersonRef => ({ provider_id: p.provider_id, kind: p.kind, person_id: p.person_id });

/** Create a collection, or change one: name, clients, the people ticked in the list. */
export function CollectionDialog({ desk, c, add, onClose, onSaved }: { desk: Desk; c?: StudioCollection; add?: StudioPerson[]; onClose: () => void; onSaved: (message: string) => void }) {
  const id = useId();
  const loadAll = useCallback(() => (add ? studioApi.collections({ tenant: null, brand: null }) : Promise.resolve(null)), [add]);
  const all = useSandbox(desk.mode, loadAll);
  const [target, setTarget] = useState("");
  const [name, setName] = useState(c?.name ?? "");
  const [description, setDescription] = useState(c?.description ?? "");
  const [clients, setClients] = useState<string[]>(c?.clients ?? (desk.at.tenant ? [desk.at.tenant] : []));
  const [retire, setRetire] = useState(false);
  const a = useAction();
  const into = (all.state.data?.items ?? []).find((x) => x.collection_id === target);
  const save = async () => {
    const people = (add ?? []).map(ref);
    const ok = await a.run(async () => {
      if (into) await studioApi.changeCollection(into.collection_id, { expected_version: into.version, add: people });
      else if (c) await studioApi.changeCollection(c.collection_id, { expected_version: c.version, name: name.trim(), description: description.trim(), clients, ...(retire ? { retire: true } : {}) });
      else await studioApi.createCollection({ name: name.trim(), description: description.trim(), clients, add: people });
    });
    if (ok) onSaved(into ? `${people.length} added to ${into.name}.` : "The collection was saved.");
  };
  const ready = into ? true : name.trim().length >= 2;
  return (
    <WideDialog
      title={c ? `Change ${c.name}` : add ? `Add ${add.length} to a collection` : "New collection"}
      onClose={onClose}
      testId="collection-dialog"
      foot={
        <>
          <button type="button" className="btn" onClick={onClose} disabled={a.busy}>Cancel</button>
          <button type="button" className={`btn btn-${retire ? "danger" : "primary"}`} disabled={a.busy || !ready} onClick={() => void save()} data-testid="collection-save">
            {a.busy ? "Saving…" : retire ? "Close the collection" : "Save"}
          </button>
        </>
      }
    >
      <ActionStatus a={a} testId="collection-save" />
      {add ? (
        <div className="field">
          <label htmlFor={`${id}-t`}>Collection</label>
          <select id={`${id}-t`} className="select" value={target} onChange={(e) => setTarget(e.target.value)} data-testid="collection-target">
            <option value="">A new collection</option>
            {(all.state.data?.items ?? []).filter((x) => x.status === "active").map((x) => (
              <option key={x.collection_id} value={x.collection_id}>{x.name}</option>
            ))}
          </select>
        </div>
      ) : null}
      {!into ? (
        <>
          <div className="field">
            <label htmlFor={`${id}-n`}>Name</label>
            <input id={`${id}-n`} className="input" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} data-testid="collection-name" />
          </div>
          <div className="field">
            <label htmlFor={`${id}-d`}>What it is for (optional)</label>
            <textarea id={`${id}-d`} className="textarea" value={description} maxLength={400} onChange={(e) => setDescription(e.target.value)} />
          </div>
          <ClientTicks mode={desk.mode} value={clients} onChange={setClients} />
          <p className="small muted">Opening a collection lets these clients choose its people. Real use still needs a recorded right.</p>
          {c?.status === "active" ? (
            <label className="check-row">
              <input type="checkbox" checked={retire} onChange={(e) => setRetire(e.target.checked)} data-testid="collection-retire" />
              Close this collection. Its people are no longer open to clients through it; finished pieces do not change.
            </label>
          ) : null}
        </>
      ) : null}
    </WideDialog>
  );
}

function Members({ desk, c, onClose, onChanged }: { desk: Desk; c: StudioCollection; onClose: () => void; onChanged: () => void }) {
  const [kind, setKind] = useState<Kind>(c.avatars ? "avatar" : "voice");
  const [offset, setOffset] = useState(0);
  const [open, setOpen] = useState<StudioPersonRef | null>(null);
  const { tenant, brand } = desk.at;
  const [version, setVersion] = useState(c.version);
  const load = useCallback(() => studioApi.people(kind, { tenant, brand }, { q: "", only: c.collection_id, sort: "name", offset, filters: {} }), [kind, tenant, brand, c.collection_id, offset]);
  const list = useSandbox(desk.mode, load);
  const a = useAction();
  const drop = (p: StudioPerson) =>
    a.run(async () => {
      const r = await studioApi.changeCollection(c.collection_id, { expected_version: version, remove: [ref(p)] });
      setVersion(r.version);
      list.refresh();
      onChanged();
      return `${p.name} was taken out.`;
    });
  return (
    <WideDialog title={c.name} onClose={onClose} testId="collection-members">
      <div className="tabs" role="group" aria-label="Kind">
        {(["avatar", "voice"] as const).map((k) => (
          <button key={k} type="button" className="tab" aria-pressed={kind === k} onClick={() => (setKind(k), setOffset(0))}>
            {k === "avatar" ? `Presenters (${c.avatars})` : `Voices (${c.voices})`}
          </button>
        ))}
      </div>
      <ActionStatus a={a} testId="collection-member" />
      <SectionGate state={list.state} retry={list.retry} what="People" testId="collection-people" rows={1}>
        {(d) =>
          d.items.length ? (
            <ul className="as-plain">
              {d.items.map((p) => (
                <li key={p.person_id} className="as-line">
                  <span><strong>{p.name}</strong> {!p.selectable ? <span className="small muted">{p.blocked_by.map((n) => n.message).join(" ")}</span> : null}</span>
                  <span className="btn-row">
                    <button type="button" className="btn btn-sm" onClick={() => setOpen(p)} aria-label={`Details of ${p.name}`}>Details</button>
                    {desk.admin ? <button type="button" className="btn btn-sm btn-ghost" disabled={a.busy} onClick={() => void drop(p)} aria-label={`Take ${p.name} out`} data-testid="collection-remove">Take out</button> : null}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <EmptyState icon="users" title={kind === "avatar" ? "No presenters in this collection" : "No voices in this collection"} />
          )
        }
      </SectionGate>
      {(list.state.data?.total ?? 0) > PEOPLE_LIMIT ? <Pager total={list.state.data?.total ?? 0} limit={PEOPLE_LIMIT} offset={offset} onChange={setOffset} /> : null}
      {open ? <PersonDialog desk={desk} who={open} onClose={() => setOpen(null)} /> : null}
    </WideDialog>
  );
}

export function CollectionsSection({ desk }: { desk: Desk }) {
  const [everyone, setEveryone] = useState(false);
  const { tenant } = desk.at;
  const load = useCallback(() => studioApi.collections({ tenant: everyone ? null : tenant, brand: null }), [tenant, everyone]);
  const list = useSandbox(desk.mode, load);
  const [edit, setEdit] = useState<StudioCollection | "new" | null>(null);
  const [view, setView] = useState<StudioCollection | null>(null);
  const [done, setDone] = useState<string | null>(null);
  return (
    <section className="card" aria-label="Collections">
      <div className="card-head">
        <h2>Collections</h2>
        {desk.admin ? (
          <span className="btn-row">
            <label className="check-row" hidden={!tenant}>
              <input type="checkbox" checked={everyone} onChange={(e) => setEveryone(e.target.checked)} data-testid="collections-all" /> Show all clients
            </label>
            <button type="button" className="btn btn-sm btn-primary" onClick={() => setEdit("new")} data-testid="collection-new">New collection</button>
          </span>
        ) : null}
      </div>
      <div className="card-body stack">
        <p className="small muted">A collection is a set of presenters and voices that a Super Admin has approved for certain clients.{desk.admin ? " Tick people under Presenters or Voices to add them." : ""}</p>
        <ActionStatus a={{ done, error: null }} testId="collections" />
        <SectionGate state={list.state} retry={list.retry} what="Collections" testId="collections-list" rows={1}>
          {(d) =>
            d.items.length === 0 ? (
              <EmptyState icon="layers" title="No collections yet" testId="collections-empty">{desk.admin ? "Create one and open it to a client." : "A Super Admin opens collections to your team."}</EmptyState>
            ) : (
              <ul className="as-plain" data-testid="collections-list">
                {d.items.map((c) => (
                  <li key={c.collection_id} className="as-row" data-testid="collection" data-status={c.status}>
                    <div className="as-grow">
                      <strong>{c.name}</strong> {c.status === "retired" ? <span className="badge badge-neutral">Closed</span> : null}
                      {c.description ? <p className="small">{c.description}</p> : null}
                      <span className="small muted">
                        {c.avatars} presenter{c.avatars === 1 ? "" : "s"}, {c.voices} voice{c.voices === 1 ? "" : "s"}
                        {desk.admin ? ` · open to ${c.clients.length ? c.clients.join(", ") : "no client"}` : ""} · changed {formatUtc(c.updated_at)}
                      </span>
                    </div>
                    <span className="btn-row">
                      {tenant || !desk.admin ? <button type="button" className="btn btn-sm" onClick={() => setView(c)} aria-label={`People in ${c.name}`} data-testid="collection-open">People</button> : null}
                      {desk.admin ? <button type="button" className="btn btn-sm" onClick={() => setEdit(c)} aria-label={`Change ${c.name}`} data-testid="collection-edit">Change</button> : null}
                    </span>
                  </li>
                ))}
              </ul>
            )
          }
        </SectionGate>
      </div>
      {edit ? <CollectionDialog desk={desk} c={edit === "new" ? undefined : edit} onClose={() => setEdit(null)} onSaved={(m) => (setEdit(null), setDone(m), list.refresh())} /> : null}
      {view ? <Members desk={desk} c={view} onClose={() => setView(null)} onChanged={list.refresh} /> : null}
    </section>
  );
}
