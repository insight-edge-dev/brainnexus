"use client";

/**
 * Rights and consents: who may be shown or heard, for which brands and uses, until when. A right is recorded by a named person
 * and decided by another; nothing here grants itself. Own avatars and cloned voices live here with their consent state.
 */
import { useCallback, useId, useState } from "react";
import type { StudioPerson, StudioRight, StudioRightCreate } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import { dateText, languageText, providerName, studioApi, type Kind } from "../../lib/studio-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, ReasonDialog, RoleNote, useAction } from "../m37/common";
import { Kv, SectionGate } from "../m41/common";
import { EmptyState, Notice } from "../ui/primitives";
import { PickDialog } from "./PeopleBrowser";
import { WideDialog, type Desk } from "./parts";

const USES: Record<Kind, { v: string; t: string }[]> = {
  avatar: [{ v: "presenter_segment", t: "Presenter in parts of a video" }, { v: "long_form_intro", t: "Opening of a long video" }, { v: "short_presenter", t: "Presenter of a short video" }],
  voice: [{ v: "narration", t: "Narration" }, { v: "short_narration", t: "Narration of short videos" }, { v: "presenter_audio", t: "Voice of a presenter" }],
};
const useText = (v: string) => [...USES.avatar, ...USES.voice].find((u) => u.v === v)?.t ?? v;
const SUBJECT: Record<string, string> = { self: "The person recording this", employee: "An employee", contractor: "A contractor", stock: "A stock presenter of the provider", provider_library: "A voice of the provider's library" };
const STATUS: Record<string, { t: string; tone: string }> = { REQUESTED: { t: "Waits for a decision", tone: "info" }, APPROVED: { t: "Approved", tone: "ok" }, REJECTED: { t: "Rejected", tone: "warn" }, REVOKED: { t: "Withdrawn", tone: "warn" } };

function RecordDialog({ desk, brands, onClose, onSaved }: { desk: Desk; brands: { brand_id: string; name: string }[]; onClose: () => void; onSaved: () => void }) {
  const id = useId();
  const [kind, setKind] = useState<Kind>("avatar");
  const [who, setWho] = useState<StudioPerson | null>(null);
  const [voices, setVoices] = useState<StudioPerson[]>([]);
  const [subject, setSubject] = useState<StudioRightCreate["subject"]>("stock");
  const [proof, setProof] = useState("");
  const [forBrands, setForBrands] = useState<string[]>(desk.at.brand ? [desk.at.brand] : []);
  const [uses, setUses] = useState<string[]>([]);
  const [langs, setLangs] = useState<("en" | "hi")[]>([]);
  const [until, setUntil] = useState("");
  const [picking, setPicking] = useState<"who" | "voice" | null>(null);
  const a = useAction();
  const flip = <T,>(l: T[], v: T): T[] => (l.includes(v) ? l.filter((x) => x !== v) : [...l, v]);
  const change = (k: Kind) => (setKind(k), setWho(null), setVoices([]), setUses([]), setSubject(k === "avatar" ? "stock" : "provider_library"));
  const missing = [!who && (kind === "avatar" ? "a presenter" : "a voice"), kind === "avatar" && !voices.length && "at least one voice", kind === "voice" && !langs.length && "a language", !uses.length && "a use", !forBrands.length && "a brand", proof.trim().length < 3 && "where the proof is kept", !until && "an end date"].filter(Boolean);
  const save = async () => {
    if (!who || who.provider_id === "mock") return;
    const provider = who.provider_id;
    const ok = await a.run(async () => {
      await studioApi.recordRight(desk.at, {
        provider_id: provider, kind, person_id: who.person_id, display_name: who.name, custom: who.own || subject === "self" || subject === "employee" || subject === "contractor", subject, consent_ref: proof.trim(),
        brands: forBrands, uses, expires_on: until, ...(kind === "voice" ? { languages: langs } : { voice_ids: voices.map((v) => v.person_id) }),
      });
    });
    if (ok) onSaved();
  };
  return (
    <WideDialog
      title="Record a right"
      onClose={onClose}
      testId="right-dialog"
      foot={
        <>
          <span className="small muted as-grow">{missing.length ? `Still needed: ${missing.join(", ")}.` : "A Super Admin decides about it next."}</span>
          <button type="button" className="btn" onClick={onClose} disabled={a.busy}>Cancel</button>
          <button type="button" className="btn btn-primary" disabled={a.busy || missing.length > 0} onClick={() => void save()} data-testid="right-save">{a.busy ? "Saving…" : "Record"}</button>
        </>
      }
    >
      <ActionStatus a={a} testId="right-save" />
      <div className="tabs" role="group" aria-label="Kind">
        <button type="button" className="tab" aria-pressed={kind === "avatar"} onClick={() => change("avatar")}>Presenter</button>
        <button type="button" className="tab" aria-pressed={kind === "voice"} onClick={() => change("voice")} data-testid="right-kind-voice">Voice</button>
      </div>
      <div className="as-line">
        <span><strong>{who ? who.name : "Nobody chosen"}</strong>{who ? <span className="small muted"> {providerName(who.provider_id)}</span> : null}</span>
        <button type="button" className="btn btn-sm" onClick={() => setPicking("who")} data-testid="right-pick">{who ? "Change" : "Choose"}</button>
      </div>
      {kind === "avatar" ? (
        <div className="stack">
          <span className="small muted">Voices this presenter may speak with</span>
          <span className="chip-row">
            {voices.map((v) => (
              <button key={v.person_id} type="button" className="btn btn-sm" onClick={() => setVoices((l) => l.filter((x) => x !== v))} aria-label={`Remove voice ${v.name}`}>{v.name} ×</button>
            ))}
            <button type="button" className="btn btn-sm" onClick={() => setPicking("voice")} data-testid="right-pick-voice">Add a voice</button>
          </span>
        </div>
      ) : (
        <fieldset className="as-ticks">
          <legend>Languages</legend>
          {(["en", "hi"] as const).map((l) => (
            <label key={l} className="check-row"><input type="checkbox" checked={langs.includes(l)} onChange={() => setLangs((x) => flip(x, l))} data-testid={`right-lang-${l}`} />{languageText(l)}</label>
          ))}
        </fieldset>
      )}
      <div className="field">
        <label htmlFor={`${id}-s`}>Whose {kind === "avatar" ? "likeness" : "voice"} it is</label>
        <select id={`${id}-s`} className="select" value={subject} onChange={(e) => setSubject(e.target.value as StudioRightCreate["subject"])} data-testid="right-subject">
          {Object.entries(SUBJECT).filter(([k]) => k !== (kind === "avatar" ? "provider_library" : "stock")).map(([k, t]) => (<option key={k} value={k}>{t}</option>))}
        </select>
      </div>
      <fieldset className="as-ticks">
        <legend>Allowed uses</legend>
        {USES[kind].map((u) => (<label key={u.v} className="check-row"><input type="checkbox" checked={uses.includes(u.v)} onChange={() => setUses((x) => flip(x, u.v))} data-testid={`right-use-${u.v}`} />{u.t}</label>))}
      </fieldset>
      <fieldset className="as-ticks">
        <legend>Brands</legend>
        {brands.map((b) => (<label key={b.brand_id} className="check-row"><input type="checkbox" checked={forBrands.includes(b.brand_id)} onChange={() => setForBrands((x) => flip(x, b.brand_id))} />{b.name}</label>))}
      </fieldset>
      <div className="form-grid">
        <div className="field">
          <label htmlFor={`${id}-p`}>Where the consent or licence is kept</label>
          <input id={`${id}-p`} className="input" value={proof} maxLength={200} onChange={(e) => setProof(e.target.value)} data-testid="right-proof" aria-describedby={`${id}-ph`} />
          <span id={`${id}-ph`} className="field-hint">A file number or folder name. Do not paste the document or personal data.</span>
        </div>
        <div className="field">
          <label htmlFor={`${id}-u`}>Valid until</label>
          <input id={`${id}-u`} type="date" className="input" value={until} onChange={(e) => setUntil(e.target.value)} data-testid="right-until" />
        </div>
      </div>
      {picking ? (
        <PickDialog
          desk={desk}
          anyone
          kind={picking === "voice" ? "voice" : kind}
          title={picking === "voice" || kind === "voice" ? "Choose a voice" : "Choose a presenter"}
          onClose={() => setPicking(null)}
          onPick={(p) => (picking === "voice" ? setVoices((l) => (l.some((x) => x.person_id === p.person_id) ? l : [...l, p])) : setWho(p), setPicking(null))}
        />
      ) : null}
    </WideDialog>
  );
}

function RightRow({ desk, r, brandName, onDecided }: { desk: Desk; r: StudioRight; brandName: (id: string) => string; onDecided: (m: string) => void }) {
  const [ask, setAsk] = useState<"APPROVED" | "REJECTED" | "REVOKED" | null>(null);
  const a = useAction();
  const decide = async (note: string) => {
    const d = ask;
    if (!d) return;
    const ok = await a.run(async () => void (await studioApi.decideRight(desk.at, r.right_id, { decision: d, note })));
    setAsk(null);
    if (ok) onDecided(d === "APPROVED" ? `The right for ${r.display_name} is approved.` : d === "REJECTED" ? `The right for ${r.display_name} is rejected.` : `The right for ${r.display_name} is withdrawn.`);
  };
  const second = r.requested_by === desk.actorId && !["stock", "provider_library"].includes(r.subject);
  const s = r.status === "APPROVED" && !r.in_force ? { t: "Expired", tone: "warn" } : (STATUS[r.status] ?? { t: r.status, tone: "neutral" });
  return (
    <li className="as-right" data-testid="right" data-status={r.status} data-in-force={r.in_force}>
      <div className="as-line">
        <span>
          <strong>{r.display_name}</strong> <span className="small muted">{r.kind === "avatar" ? "Presenter" : "Voice"}, {providerName(r.provider_id)}</span>
        </span>
        <span className="chip-row">
          {r.custom ? <span className="badge badge-accent">Own</span> : null}
          <span className={`badge badge-${s.tone}`}>{s.t}</span>
        </span>
      </div>
      <dl className="kv">
        <Kv label="Belongs to" value={SUBJECT[r.subject] ?? r.subject} />
        <Kv label="Uses" value={r.uses.map(useText).join(", ")} />
        <Kv label="Brands" value={r.brands.map(brandName).join(", ")} />
        {r.kind === "voice" ? <Kv label="Languages" value={r.languages.map(languageText).join(", ")} /> : <Kv label="Approved voices" value={`${r.voice_ids.length}`} />}
        <Kv label="Valid until" value={dateText(r.expires_on)} />
        <Kv label="Proof" value={r.consent_ref ?? "kept by the client's administrator"} />
        <Kv label="Recorded" value={`${r.requested_by}, ${formatUtc(r.created_at)}`} />
        {r.decided_at ? <Kv label="Decided" value={`${r.decided_by ?? "not reported"}, ${formatUtc(r.decided_at)}${r.decision_note ? `: ${r.decision_note}` : ""}`} /> : null}
      </dl>
      <ActionStatus a={a} testId="right-decision" />
      <span className="btn-row">
        {desk.admin && r.status === "REQUESTED" ? (
          <>
            <button type="button" className="btn btn-sm btn-primary" disabled={second} onClick={() => setAsk("APPROVED")} data-testid="right-approve">Approve</button>
            <button type="button" className="btn btn-sm" onClick={() => setAsk("REJECTED")} data-testid="right-reject">Reject</button>
            {second ? <span className="small muted">Another Super Admin must approve this: you recorded it yourself.</span> : null}
          </>
        ) : null}
        {(desk.admin || desk.clientAdmin) && r.status === "APPROVED" ? <button type="button" className="btn btn-sm btn-danger" onClick={() => setAsk("REVOKED")} data-testid="right-revoke">Withdraw</button> : null}
      </span>
      {ask ? (
        <ReasonDialog title={`${ask === "APPROVED" ? "Approve" : ask === "REJECTED" ? "Reject" : "Withdraw"} the right for ${r.display_name}`} confirmLabel={ask === "APPROVED" ? "Approve" : ask === "REJECTED" ? "Reject" : "Withdraw"} tone={ask === "APPROVED" ? "primary" : "danger"} busy={a.busy} onCancel={() => setAsk(null)} onConfirm={(n) => void decide(n)} testId="right-reason">
          <p>{ask === "APPROVED" ? "Approve only when you have seen the consent or licence yourself. This approves the use of the likeness or voice. It approves no spending and publishes nothing." : ask === "REVOKED" ? "From now on no new piece can use this right. Pieces already ordered are listed in the runs." : "The person who recorded it can record a corrected one."}</p>
        </ReasonDialog>
      ) : null}
    </li>
  );
}

export function RightsSection({ desk, brands }: { desk: Desk; brands: { brand_id: string; name: string }[] }) {
  const { tenant } = desk.at;
  const load = useCallback(() => studioApi.rights({ tenant, brand: null }), [tenant]);
  const list = useSandbox(desk.mode, load);
  const [open, setOpen] = useState(false);
  const [own, setOwn] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const names = new Map(brands.map((b) => [b.brand_id, b.name]));
  const may = desk.admin || desk.clientAdmin;
  return (
    <section className="card" aria-label="Own avatars and rights">
      <div className="card-head">
        <h2>Own avatars and rights</h2>
        {may ? <button type="button" className="btn btn-sm btn-primary" onClick={() => setOpen(true)} data-testid="right-new">Record a right</button> : null}
      </div>
      <div className="card-body stack">
        <Notice tone="info">A right says that a likeness or voice may be used, for which brands and until when. It is needed for real generation; simulated work goes on without it. The likeness of a real person always needs that person&rsquo;s consent and a second person&rsquo;s approval.</Notice>
        {!may ? <RoleNote reason="The client's administrator records rights; a Super Admin decides." /> : null}
        <ActionStatus a={{ done, error: null }} testId="rights" />
        <SectionGate state={list.state} retry={list.retry} what="Rights" testId="rights-list" rows={1}>
          {(d) => {
            const shown = own ? d.items.filter((r) => r.custom) : d.items;
            return (
              <div className="stack" data-testid="rights-list">
                <label className="check-row"><input type="checkbox" checked={own} onChange={(e) => setOwn(e.target.checked)} data-testid="rights-own" /> Only own avatars and cloned voices</label>
                {shown.length ? (
                  <ul className="as-plain">{shown.map((r) => (<RightRow key={`${r.right_id}-${r.status}`} desk={desk} r={r} brandName={(b) => names.get(b) ?? b} onDecided={(m) => (setDone(m), list.refresh())} />))}</ul>
                ) : (
                  <EmptyState icon="shield" title={own ? "No own avatar or cloned voice recorded" : "No rights recorded yet"} testId="rights-empty">{own ? "An own avatar is made in the provider's account with the person's consent, read into the list, and recorded here." : "Record one before a presenter or voice is used for real."}</EmptyState>
                )}
              </div>
            );
          }}
        </SectionGate>
      </div>
      {open ? <RecordDialog desk={desk} brands={brands} onClose={() => setOpen(false)} onSaved={() => (setOpen(false), setDone("The right was recorded and waits for a decision."), list.refresh())} /> : null}
    </section>
  );
}
