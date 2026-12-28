"use client";

/**
 * Where a channel was found (Mission 45): one person looked at one place with these words on one day; another person confirms the note.
 * It is one look, never a rank of the channel. Registry `discovery`.
 */
import { useCallback, useState } from "react";
import type { RegistryEntryList, RegistryEntryView } from "../../contracts/generated";
import { platformLabel } from "../../lib/format";
import { accountsApi, type AccountRow } from "../../lib/multiclient-client";
import { registriesApi } from "../../lib/registries-client";
import { ROLE_REQUIREMENTS, roleBlock } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { useClientRead } from "../ClientReadGate";
import { newKey, useActorRoles, usePropertyLimit, YOUR_PROPERTY } from "../forms/shared";
import { ActionError, ActionStatus, RoleNote, useAction } from "../m37/common";
import { RegistryReview } from "./RegistryReview";

type Looked = { account_id: string; place: string; words: string; locale: string; found: boolean; position: number | null; seen_on: string };
type Loaded = { entries: RegistryEntryList; accounts: AccountRow[] };
const EMPTY = { account: "", place: "", words: "", locale: "en-IN", found: "yes", position: "", on: "" };

export function ChannelFound({ brandId }: { brandId: string }) {
  const [open, setOpen] = useState(false);
  return (
    <details className="card fold" data-testid="channel-found" onToggle={(e) => e.currentTarget.open && setOpen(true)}>
      <summary>Where a channel was found</summary>
      {open ? <div className="card-body stack"><Found brandId={brandId} /></div> : null}
    </details>
  );
}

function Found({ brandId }: { brandId: string }) {
  const reading = useClientRead();
  const tenant = reading?.tenant_id ?? null;
  const load = useCallback(async (): Promise<Loaded> => {
    const [entries, accounts] = await Promise.all([registriesApi.entries("discovery", brandId), accountsApi.list(tenant, { brand_id: brandId, limit: 100 })]);
    return { entries, accounts: accounts.items as AccountRow[] };
  }, [brandId, tenant]);
  const { state, refresh } = useSandbox<Loaded>("connected-sandbox", load);
  const roles = useActorRoles("connected-sandbox");
  const limit = usePropertyLimit("connected-sandbox", YOUR_PROPERTY);
  const act = useAction();
  const [f, setF] = useState(EMPTY);
  const block = roleBlock(roles, ROLE_REQUIREMENTS.registryAuthor);
  if (state.error) return <ActionError error={state.error} testId="channel-found-error" />;
  if (!state.data) return <p className="small muted" role="status">Loading the notes…</p>;
  const accounts = state.data.accounts;
  const name = (id: string) => accounts.find((a) => a.account_id === id)?.display_name ?? id;
  const notes = state.data.entries.items.filter((e) => e.action === "RECORD" && !e.synthetic);
  const account = f.account || (accounts.length === 1 ? accounts[0].account_id : "");
  const position = f.found === "yes" && f.position ? Number(f.position) : null;
  const missing = !account || f.place.trim().length < 3 || !f.words.trim() || !/^[a-z]{2}(-[A-Z]{2})?$/.test(f.locale.trim()) || !f.on || (position !== null && !(Number.isInteger(position) && position >= 1 && position <= 1000));
  const save = () =>
    act
      .run(async () => {
        const v = { account_id: account, place: f.place.trim(), words: f.words.trim(), locale: f.locale.trim(), found: f.found === "yes", position, seen_on: f.on };
        const subject = [v.account_id, v.place, v.words, v.locale].join("|").toLowerCase();
        await registriesApi.create("discovery", { subject_key: subject, action: "RECORD", value: v, brand_id: brandId, note: null }, newKey());
        return "Stored. Another person confirms the note.";
      })
      .then((ok) => {
        if (!ok) return;
        setF({ ...EMPTY, account: f.account, place: f.place, locale: f.locale });
        refresh();
      });
  return (
    <>
      <p className="small muted" style={{ margin: 0 }}>One look of one person on one day. What somebody else sees can differ, so this is no rank of the channel and no promise.</p>
      {notes.length ? (
        <ul className="list" style={{ margin: 0, padding: 0 }}>
          {notes.map((e) => <Note key={e.entry_id} e={e} name={name} brandId={brandId} roles={roles} onDone={refresh} />)}
        </ul>
      ) : <p className="small muted" style={{ margin: 0 }} data-testid="channel-found-none">Nobody has written down a look yet, so it is unknown where the channel is found.</p>}
      {reading ? null : !accounts.length ? <p className="small muted" data-testid="channel-found-no-account">This brand has no account yet. Set one up first.</p> : block ? <RoleNote reason={block} testId="channel-found-role" /> : (
        <form className="stack" data-testid="channel-found-form" onSubmit={(e) => { e.preventDefault(); if (!missing && !act.busy) void save(); }}>
          <RoleNote reason={limit} testId="channel-found-property" />
          <div className="grid grid-2">
            <label className="field">
              <span>Channel</span>
              <select className="select" value={account} onChange={(e) => setF({ ...f, account: e.target.value })} data-testid="channel-found-account">
                <option value="">Choose a channel</option>
                {accounts.map((a) => <option key={a.account_id} value={a.account_id}>{platformLabel(a.platform)} · {a.display_name}</option>)}
              </select>
            </label>
            <label className="field"><span>Where you looked</span><input className="input" maxLength={100} value={f.place} placeholder="For example: channel directory in WhatsApp" onChange={(e) => setF({ ...f, place: e.target.value })} data-testid="channel-found-place" /></label>
            <label className="field"><span>Words you looked for</span><input className="input" maxLength={120} value={f.words} onChange={(e) => setF({ ...f, words: e.target.value })} data-testid="channel-found-words" /></label>
            <label className="field"><span>Language and country</span><input className="input" maxLength={5} value={f.locale} onChange={(e) => setF({ ...f, locale: e.target.value })} data-testid="channel-found-locale" /></label>
            <label className="field"><span>Day</span><input className="input" type="date" value={f.on} onChange={(e) => setF({ ...f, on: e.target.value })} data-testid="channel-found-on" /></label>
            <label className="field">
              <span>Was the channel there?</span>
              <select className="select" value={f.found} onChange={(e) => setF({ ...f, found: e.target.value })} data-testid="channel-found-found"><option value="yes">Yes</option><option value="no">No</option></select>
            </label>
            {f.found === "yes" ? <label className="field"><span>Place in that list (optional)</span><input className="input" type="number" min={1} max={1000} value={f.position} onChange={(e) => setF({ ...f, position: e.target.value })} data-testid="channel-found-position" /></label> : null}
          </div>
          <div className="btn-row"><button type="submit" className="btn btn-sm btn-primary" disabled={missing || act.busy} data-testid="channel-found-save">Store this look</button></div>
        </form>
      )}
      <ActionStatus a={act} testId="channel-found" />
    </>
  );
}

function Note({ e, name, brandId, roles, onDone }: { e: RegistryEntryView; name: (id: string) => string; brandId: string; roles: string[] | null; onDone: () => void }) {
  const v = e.value as unknown as Looked;
  const confirmed = e.review?.decision === "APPROVED";
  return (
    <li className="list-row" data-testid="channel-found-note" data-status={e.status} style={{ display: "block" }}>
      <div className="stack" style={{ gap: 4, overflowWrap: "anywhere" }}>
        <span className="small"><strong>{name(v.account_id)}</strong> · {v.place} · “{v.words}” · {v.locale} · {v.seen_on}</span>
        <span className="small">{v.found ? `Was there${v.position ? `, at place ${v.position} of the list this person saw` : ""}` : "Was not there"}. Looked: {e.author_id}. {confirmed ? `Confirmed by ${e.review?.reviewer_id}.` : e.review ? "Not confirmed." : ""}</span>
        {e.status === "PENDING_REVIEW" ? <RegistryReview registry="discovery" brandId={brandId} entry={e} roles={roles} onDone={onDone} testId="channel-found" /> : null}
      </div>
    </li>
  );
}
