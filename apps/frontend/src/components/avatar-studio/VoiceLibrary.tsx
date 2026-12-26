"use client";

/**
 * The public ElevenLabs Voice Library (Super Admin): listen, and add one voice to the account. Adding takes one of the
 * account's voice places, so the person types the confirmation; nothing is added by the application on its own.
 */
import { useCallback, useId, useState, type FormEvent } from "react";
import type { StudioLibraryVoice, StudioLibraryVoices } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import { languageText, libraryPreviewPath, studioApi } from "../../lib/studio-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { EmptyState, Notice } from "../ui/primitives";
import { PlayPreview } from "./Previews";
import { Reasons, WideDialog, type Desk } from "./parts";

const CONFIRM = "ADD THIS VOICE TO THE ACCOUNT";
const LIMIT = 30;
const START = { q: "", language: "", gender: "", category: "", min_notice_days: "", sort: "trending" };

function AddDialog({ v, onClose, onAdded }: { v: StudioLibraryVoice; onClose: () => void; onAdded: (m: string) => void }) {
  const id = useId();
  const [name, setName] = useState(v.name);
  const [typed, setTyped] = useState("");
  const a = useAction();
  const add = async () => {
    const ok = await a.run(async () => void (await studioApi.addLibraryVoice(v.voice_id, name.trim(), typed)));
    if (ok) onAdded(`${name.trim()} was added to the account. Open it to clients with a collection, and record its right before real use.`);
  };
  return (
    <WideDialog title={`Add ${v.name} to the account`} onClose={onClose} testId="library-add"
      foot={<><button type="button" className="btn" onClick={onClose} disabled={a.busy}>Cancel</button><button type="button" className="btn btn-primary" disabled={a.busy || typed !== CONFIRM || name.trim().length < 1} onClick={() => void add()} data-testid="library-add-confirm">{a.busy ? "Adding…" : "Add the voice"}</button></>}>
      <Notice tone="warn">This changes the ElevenLabs account and takes one of its voice places. It is not billed per voice.</Notice>
      <ul className="as-reasons">
        <li>{v.notice_days === null ? "The notice period before its owner may withdraw it is not stated." : `Its owner may withdraw it after ${v.notice_days} days' notice.`}</li>
        {v.rate !== null && v.rate !== 1 ? <li>{`It uses ${v.rate} times the usual credits.`}</li> : null}
      </ul>
      <div className="field"><label htmlFor={`${id}-n`}>Name in the account</label><input id={`${id}-n`} className="input" value={name} maxLength={100} onChange={(e) => setName(e.target.value)} /></div>
      <div className="field"><label htmlFor={`${id}-c`}>Type <strong>{CONFIRM}</strong></label><input id={`${id}-c`} className="input" autoComplete="off" value={typed} onChange={(e) => setTyped(e.target.value)} data-testid="library-add-typed" /></div>
      <ActionStatus a={a} testId="library-add-status" />
    </WideDialog>
  );
}

export function VoiceLibrarySection({ desk }: { desk: Desk }) {
  const id = useId();
  const [form, setForm] = useState(START);
  const [ask, setAsk] = useState({ ...START, page: 0 });
  const [add, setAdd] = useState<StudioLibraryVoice | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const load = useCallback(() => {
    const { min_notice_days, ...rest } = ask;
    return studioApi.libraryVoices({ ...Object.fromEntries(Object.entries(rest).map(([k, v]) => [k, v === "" ? null : v])), min_notice_days: min_notice_days ? Number(min_notice_days) : null, limit: LIMIT, page: ask.page || null, sort: ask.sort });
  }, [ask]);
  const list = useSandbox<StudioLibraryVoices>(desk.mode, load);
  const submit = (e: FormEvent) => (e.preventDefault(), setAsk({ ...form, page: 0 }));
  const pick = (k: keyof typeof START, label: string, options: [string, string][]) => (
    <div className="field">
      <label htmlFor={`${id}-${k}`}>{label}</label>
      <select id={`${id}-${k}`} className="select" value={form[k]} onChange={(e) => setForm((f) => ({ ...f, [k]: e.target.value }))} data-testid={`library-${k}`}>
        {options.map(([v, t]) => (<option key={v} value={v}>{t}</option>))}
      </select>
    </div>
  );
  return (
    <section className="card" aria-label="Voice Library">
      <div className="card-head"><h2>ElevenLabs Voice Library</h2></div>
      <div className="card-body stack">
        <p className="small muted">Public voices that can be added to the ElevenLabs account. A voice can be used in a piece only after it is in the account.</p>
        <form className="as-search" onSubmit={submit} role="search" aria-label="Search the Voice Library">
          <div className="field as-grow"><label htmlFor={`${id}-q`}>Search</label><input id={`${id}-q`} type="search" className="input" maxLength={100} value={form.q} onChange={(e) => setForm((f) => ({ ...f, q: e.target.value }))} data-testid="library-q" /></div>
          {pick("language", "Language", [["", "Any"], ["en", "English"], ["hi", "Hindi"]])}
          {pick("gender", "Gender (provider's label)", [["", "Any"], ["female", "Female"], ["male", "Male"], ["neutral", "Neutral"]])}
          {pick("category", "Kind", [["", "Any"], ["professional", "Professional"], ["high_quality", "High quality"], ["famous", "Famous"]])}
          {pick("min_notice_days", "Notice at least", [["", "Any"], ["30", "30 days"], ["90", "90 days"], ["365", "1 year"], ["730", "2 years"]])}
          {pick("sort", "Sort by", [["trending", "Trending"], ["created_date", "Newest"], ["usage_character_count_1y", "Most used"], ["cloned_by_count", "Most added"]])}
          <button type="submit" className="btn btn-primary" data-testid="library-search">Search</button>
        </form>
        <ActionStatus a={{ done, error: null }} testId="library" />
        <SectionGate state={list.state} retry={list.retry} what="Voice Library" testId="library-list" rows={1}>
          {(d) => (
            <div className="stack" data-testid="library-list" data-source={d.source}>
              {d.source === "stored" ? <Notice tone="info">Stored entries only. {d.problem?.message ?? ""}</Notice> : null}
              {d.items.length === 0 ? (
                <EmptyState icon="users" title="No voices to show" testId="library-empty">{d.source === "stored" ? "Nothing from the Voice Library was read before. It can be read when reading is switched on under Provider lists." : "Change the search or a filter."}</EmptyState>
              ) : (
                <ul className="voice-list">
                  {d.items.map((v) => (
                    <li key={v.voice_id} className="voice-row" data-testid="library-voice">
                      <div className="as-grow">
                        <strong>{v.name}</strong>
                        <p className="small muted">{[v.language ? languageText(v.language) : null, v.accent, v.gender, v.age, v.use_case].filter(Boolean).map((x) => String(x).replace(/_/g, " ")).join(" · ") || "No details stated"}</p>
                        <p className="small muted">{v.notice_days === null ? "Notice not stated" : `${v.notice_days} days' notice`}{v.rate !== null && v.rate !== 1 ? ` · ${v.rate}× credits` : ""} · read {formatUtc(v.read_at)}</p>
                        <Reasons items={v.blocked_by} />
                      </div>
                      {v.has_preview ? <PlayPreview path={libraryPreviewPath(v.voice_id)} part="audio" name={v.name} /> : <span className="small muted">No sample</span>}
                      {v.in_account ? <span className="badge badge-ok">In the account</span> : <button type="button" className="btn btn-sm" disabled={!v.can_be_added} onClick={() => setAdd(v)} aria-label={`Add ${v.name} to the account`} data-testid="library-add-open">Add to the account</button>}
                    </li>
                  ))}
                </ul>
              )}
              <div className="as-line">
                <span className="small muted">Page {d.page + 1}{d.total !== null ? `, ${d.total.toLocaleString("en-US")} voices` : ""}</span>
                <span className="btn-row">
                  <button type="button" className="btn btn-sm" disabled={ask.page === 0} onClick={() => setAsk((x) => ({ ...x, page: x.page - 1 }))}>Previous</button>
                  <button type="button" className="btn btn-sm" disabled={!d.more} onClick={() => setAsk((x) => ({ ...x, page: x.page + 1 }))}>Next</button>
                </span>
              </div>
            </div>
          )}
        </SectionGate>
      </div>
      {add ? <AddDialog v={add} onClose={() => setAdd(null)} onAdded={(m) => (setAdd(null), setDone(m), list.refresh())} /> : null}
    </section>
  );
}
