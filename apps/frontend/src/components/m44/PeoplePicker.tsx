"use client";

/** Mission 44 (operator OP-11): the Super Admin's list of avatars and voices for one client: search, recommended looks, who
 * is used, and which ones the client may choose itself. The list is the last reading of the accounts; nothing is asked of a
 * provider here. */
import { useCallback, useId, useState } from "react";
import type { PeopleOut } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { LANGUAGES, PEOPLE_PAGE, providerSelectionApi, toggleMay } from "../../lib/provider-selection-client";
import { useSandbox } from "../../lib/use-sandbox";
import { Pager } from "../m37/common";
import { SectionGate } from "../m41/common";
import { PresenterCard, VoiceRow } from "./People";

export interface PeopleDraft {
  avatar: string;
  voices: Record<string, string>;
  may: Record<string, string[]>;
}

export function PeoplePicker({ mode, tenant, brand, value, onChange }: { mode: ApiMode; tenant: string; brand: string; value: PeopleDraft; onChange: (v: Partial<PeopleDraft>) => void }) {
  const id = useId();
  const [text, setText] = useState("");
  const [f, setF] = useState({ q: "", avatar_3: false, offset: 0 });
  const load = useCallback(() => providerSelectionApi.people({ tenant_id: tenant, brand_id: brand, ...f }), [tenant, brand, f]);
  const res = useSandbox<PeopleOut>(mode, load);
  const search = () => setF((x) => ({ ...x, q: text.trim(), offset: 0 }));
  const may = (key: string, x: string) => (value.may[key] ?? []).includes(x);
  return (
    <div className="stack" data-testid="people-picker">
      <div className="toolbar" style={{ padding: 0 }}>
        <div className="field" style={{ margin: 0 }}>
          <label htmlFor={id}>Find a presenter</label>
          <input
            id={id}
            className="input"
            maxLength={60}
            placeholder="Name or word, for example business"
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key !== "Enter") return;
              e.preventDefault(); // Enter searches; it does not send the form around it
              search();
            }}
            data-testid="people-search"
          />
        </div>
        <button type="button" className="btn btn-sm" onClick={search}>
          Search
        </button>
        <label className="row small" style={{ gap: "0.35rem" }}>
          <input type="checkbox" checked={f.avatar_3} onChange={(e) => setF((x) => ({ ...x, avatar_3: e.target.checked, offset: 0 }))} /> Only looks that also work with the economical engine
        </label>
      </div>
      <SectionGate state={res.state} retry={res.retry} what="Presenters and voices" testId="people-state" rows={2}>
        {(d) => (
          <>
            <p className="small muted" style={{ margin: 0 }}>
              {d.accounts_read_at ? `Accounts read on ${formatUtc(d.accounts_read_at)}.` : "The accounts have not been read yet."} {d.notes.join(" ")}
            </p>
            {d.recommended.length && !f.q && !f.offset ? (
              <div className="btn-row" data-testid="people-recommended">
                <span className="small">Recommended:</span>
                {d.recommended.map((r) => (
                  <button key={r.avatar_id} type="button" className="btn btn-sm" title={[...r.business_evidence, ...r.indian_evidence].join(", ")} onClick={() => (setText(r.avatar_id), setF({ q: r.avatar_id, avatar_3: false, offset: 0 }))}>
                    {r.name}
                    {r.avatar_3 ? " · both engines" : ""}
                  </button>
                ))}
              </div>
            ) : null}
            {d.presenters.length ? (
              <ul className="person-grid">
                {d.presenters.map((x) => (
                  <PresenterCard key={x.avatar_id} f={x} picked={value.avatar === x.avatar_id}>
                    <button type="button" className="btn btn-sm" aria-pressed={value.avatar === x.avatar_id} onClick={() => onChange({ avatar: value.avatar === x.avatar_id ? "" : x.avatar_id })} data-testid="person-use">
                      {value.avatar === x.avatar_id ? "Chosen presenter" : "Use this presenter"}
                    </button>
                    <label className="row small" style={{ gap: "0.35rem" }}>
                      <input type="checkbox" checked={may("avatar", x.avatar_id)} onChange={() => onChange({ may: toggleMay(value.may, "avatar", x.avatar_id) })} data-testid="person-may" /> Client may choose
                    </label>
                  </PresenterCard>
                ))}
              </ul>
            ) : (
              <p className="small muted" data-testid="people-none">
                {f.q || f.avatar_3 ? "No presenter matches." : "No presenter is known yet."}
              </p>
            )}
            <Pager total={d.total_presenters} limit={PEOPLE_PAGE} offset={f.offset} onChange={(offset) => setF((x) => ({ ...x, offset }))} testId="people-pager" />
            <h3>Voices</h3>
            {d.voices.length ? (
              <ul className="voice-list">
                {d.voices.map((v) => (
                  <VoiceRow key={v.voice_id} v={v} picked={Object.values(value.voices).includes(v.voice_id)}>
                    {LANGUAGES.map((l) => {
                      const on = value.voices[l.value] === v.voice_id;
                      return (
                        <span className="row small" key={l.value} style={{ gap: "0.5rem" }}>
                          <button type="button" className="btn btn-sm" aria-pressed={on} onClick={() => onChange({ voices: { ...value.voices, [l.value]: on ? "" : v.voice_id } })} data-testid={`voice-use-${l.value}`}>
                            {on ? `Chosen for ${l.label}` : `Use for ${l.label}`}
                          </button>
                          <label className="row" style={{ gap: "0.35rem" }}>
                            <input type="checkbox" checked={may(`voice_${l.value}`, v.voice_id)} onChange={() => onChange({ may: toggleMay(value.may, `voice_${l.value}`, v.voice_id) })} data-testid={`voice-may-${l.value}`} /> Client may choose
                          </label>
                        </span>
                      );
                    })}
                  </VoiceRow>
                ))}
              </ul>
            ) : (
              <p className="small muted">No voice is known yet.</p>
            )}
          </>
        )}
      </SectionGate>
    </div>
  );
}
