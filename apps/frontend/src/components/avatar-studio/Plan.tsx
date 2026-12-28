"use client";

/**
 * One piece before it is made: who would present and speak and why, what it is expected to cost, and what is still needed for
 * real generation. A person may pick somebody else, keep the choice, and start a simulated run with it, or, where money was
 * approved, confirm the highest cost and have the piece made for real (`m45/RealRun`).
 */
import { MediaBadge } from "../m44/MediaBadge";
import Link from "next/link";
import { useCallback, useId, useState, type FormEvent } from "react";
import type { StudioAsk, StudioCandidate, StudioChanges, StudioEstimate, StudioOverride, StudioPerson, StudioProposal, StudioSelection } from "../../contracts/generated";
import { contentHref } from "../../lib/content-client";
import { DEFAULT_PIECE, formatText, PIECES, pieceOf } from "../../lib/create-content";
import { executionHref } from "../../lib/executions-client";
import { formatUtc } from "../../lib/format";
import { accountsApi, automationsApi, intentKey } from "../../lib/multiclient-client";
import { productionApi } from "../../lib/production-client";
import { forAudience } from "../../lib/audience";
import { choiceName } from "../../lib/provider-selection-client";

import { amountText, languageText, optionText, priceText, providerName, studioApi, totalText, unitsText, type Kind } from "../../lib/studio-client";
import { spendingApi } from "../../lib/spending-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, Pager, RoleNote, useAction } from "../m37/common";
import { Kv, SectionGate } from "../m41/common";
import { EmptyState, Notice } from "../ui/primitives";
import { BackgroundField } from "../m44/BackgroundField";
import type { Piece } from "../../lib/create-content";
import type { Background } from "../../lib/storyboard";
import { PieceCredits } from "../m45/commercial/PieceCredits";
import { PersonDialog, PickDialog } from "./PeopleBrowser";
import { useConsole } from "./desk";
import { Reasons, WideDialog, type Desk } from "./parts";
import { RealRun } from "../m45/RealRun";
import { WordsPiece } from "../m47/WordsPiece";

const WHO: Record<Kind, string> = { avatar: "Presenter", voice: "Voice" };

function Candidate({ kind, c, chosen, onOpen, onUse, busy }: { kind: Kind; c: StudioCandidate; chosen: boolean; onOpen?: () => void; onUse?: () => void; busy: boolean }) {
  return (
    <li className={`as-candidate${chosen ? " is-picked" : ""}`} data-testid={`candidate-${kind}`} data-chosen={chosen} data-person={c.person_id}>
      <div className="as-line">
        <span>
          <strong>{c.name || "Name not in the list"}</strong> <span className="small muted">{providerName(c.provider_id)}{c.gender ? ` · ${c.gender}` : ""}</span>
        </span>
        {chosen ? <span className="badge badge-ok">Chosen</span> : null}
      </div>
      <Reasons items={c.reasons} testId={chosen ? `reasons-${kind}` : undefined} />
      {c.needed_for_real.length ? <p className="small muted">For real generation: {c.needed_for_real.map((n) => n.message).join(" ")}</p> : null}
      <span className="btn-row">
        {onOpen && c.provider_id !== "mock" ? <button type="button" className="btn btn-sm" onClick={onOpen} aria-label={`Details of ${c.name}`}>Details</button> : null}
        {onUse && !chosen ? <button type="button" className="btn btn-sm" disabled={busy} onClick={onUse} aria-label={`Use ${c.name}`} data-testid={`use-${kind}`}>Use this one</button> : null}
      </span>
    </li>
  );
}

/** Who was chosen and why, who else was possible, who was passed over. Also used for a stored choice. */
export function Proposal({ desk, p, onUse, busy = false, onBrowse }: { desk: Desk; p: StudioProposal; onUse?: (kind: Kind, id: string) => void; onBrowse?: (kind: Kind) => void; busy?: boolean }) {
  const [open, setOpen] = useState<{ kind: Kind; c: StudioCandidate } | null>(null);
  return (
    <div className="stack" data-testid="proposal" data-status={p.status}>
      <p className="small">
        {p.mode === "automatic" ? "Chosen automatically from the people open to this brand." : "Exactly the presenter and voice named in the preferences or for this piece."}
        {p.status === "OVERRIDDEN" ? " A person replaced the first choice." : ""}
      </p>
      <div className="as-two">
        {(["avatar", "voice"] as const).map((k) => {
          const c = p[k];
          const others = (p.candidates[k] ?? []).filter((x) => x.person_id !== c?.person_id);
          return (
            <section key={k} aria-label={WHO[k]}>
              <div className="as-line">
                <h3 className="as-h3">{WHO[k]}</h3>
                {onBrowse ? <button type="button" className="btn btn-sm" disabled={busy} onClick={() => onBrowse(k)} data-testid={`browse-other-${k}`}>Pick from the list</button> : null}
              </div>
              {c ? (
                <ul className="as-plain"><Candidate kind={k} c={c} chosen busy={busy} onOpen={() => setOpen({ kind: k, c })} /></ul>
              ) : (
                <p className="small muted" data-testid={`no-${k}`}>{others.length ? "Nobody chosen yet. Pick one of the proposals." : k === "avatar" ? "No presenter in this piece." : "No separate voice in this piece."}</p>
              )}
              {others.length ? (
                <details className="as-filters" open={!c || undefined}>
                  <summary>{c ? `Other matches (${others.length})` : `Proposals (${others.length})`}</summary>
                  <ul className="as-plain">
                    {others.map((x) => (<Candidate key={x.person_id} kind={k} c={x} chosen={false} busy={busy} onOpen={() => setOpen({ kind: k, c: x })} onUse={onUse ? () => onUse(k, x.person_id) : undefined} />))}
                  </ul>
                </details>
              ) : null}
            </section>
          );
        })}
      </div>
      <dl className="kv">
        {p.engine ? <Kv label="Presenter engine" value={p.engine.engine ? `${choiceName(p.engine.engine)}: ${p.engine.reasons.join("; ")}` : `none fits: ${p.engine.passed_over.map((x) => x.reason).join("; ")}`} testId="plan-engine" /> : null}
        {p.model ? <Kv label="Speech model" value={p.model.model_id ? `${optionText(p.model.model_id)}: ${p.model.reasons.join("; ")}` : "none fits now"} testId="plan-model" /> : null}
        <Kv label="Narration" value={p.narration ? providerName(p.narration) : null} />
        {p.direction && p.narration === "elevenlabs" ? <Kv label="How the voice speaks" value={[p.direction.pace === "normal" && p.direction.delivery === "natural" ? "as the voice speaks by itself" : [p.direction.pace, p.direction.delivery].filter((x) => x !== "normal" && x !== "natural").map(optionText).join(", "), ...(p.direction.say?.length ? [`said differently: ${p.direction.say.map((x) => `${x.written} as “${x.spoken}”`).join(", ")}`] : [])].join("; ")} testId="plan-direction" /> : null}
        <Kv label="Quality" value={p.quality ? optionText(p.quality) : null} />
      </dl>
      <Reasons items={p.notes} testId="plan-notes" />
      {p.passed_over.length ? (
        <details className="as-filters" data-testid="passed-over">
          <summary>Not taken ({p.passed_over.length})</summary>
          <ul className="as-reasons">{p.passed_over.map((x) => (<li key={`${x.kind}-${x.person_id}`}><strong>{x.name || x.person_id}</strong>: {x.reason}</li>))}</ul>
        </details>
      ) : null}
      {open ? <PersonDialog desk={desk} who={{ provider_id: open.c.provider_id as StudioPerson["provider_id"], kind: open.kind, person_id: open.c.person_id }} onClose={() => setOpen(null)} /> : null}
    </div>
  );
}

/** What the piece is made of, for a client: the whole amount only for who may approve it, never what a supplier takes for a step. */
function Parts({ e }: { e: StudioEstimate }) {
  return (
    <div className="stack" data-testid="estimate-parts">
      {e.expected_usd && e.highest_usd ? (
        <dl className="as-total">
          <div><dt>Expected for real generation</dt><dd data-testid="estimate-expected">{e.complete ? "" : "at least "}USD {e.expected_usd}</dd></div>
          <div><dt>At most</dt><dd data-testid="estimate-highest">{e.complete ? `USD ${e.highest_usd}` : "not known"}</dd></div>
        </dl>
      ) : null}
      {e.within_budget === false ? <Notice tone="warn">More than the limit given for this piece.</Notice> : null}
      <div className="table-wrap" tabIndex={0} role="region" aria-label="What the piece is made of">
        <table>
          <thead><tr><th scope="col">Step</th><th scope="col">Made with</th><th scope="col">Amount</th></tr></thead>
          <tbody>
            {e.lines.map((l, i) => (<tr key={i} data-testid="estimate-line"><td>{forAudience(l.label)}</td><td>{l.engine ? optionText(l.engine) : "Made here"}</td><td>{l.requests === 0 ? "none" : unitsText(l.units, l.unit)}</td></tr>))}
          </tbody>
        </table>
      </div>
      <p className="small muted">A simulated piece costs nothing. For a real one you see and confirm the highest amount before it is started.</p>
      {e.assumed.length ? <details className="as-filters"><summary>What this assumes</summary><Reasons items={e.assumed} /></details> : null}
      <Needed e={e} />
    </div>
  );
}

function Needed({ e }: { e: StudioEstimate }) {
  if (!e.needed_for_real.length) return null;
  return (
    <div data-testid="estimate-needed">
      <h3 className="as-h3">Needed before real generation</h3>
      <Reasons items={e.needed_for_real} />
      <p className="small muted">None of this stops simulated work.</p>
    </div>
  );
}

function Cost({ e }: { e: StudioEstimate }) {
  const t = totalText(e);
  return (
    <div className="stack" data-testid="estimate">
      <dl className="as-total">
        <div><dt>Expected for real generation</dt><dd data-testid="estimate-expected">{t.expected}</dd></div>
        <div><dt>At most</dt><dd data-testid="estimate-highest">{t.highest}</dd></div>
        <div><dt>Simulated run</dt><dd data-testid="estimate-simulated">no provider cost</dd></div>
      </dl>
      {e.within_budget === false ? <Notice tone="warn">More than the limit given for this piece.</Notice> : null}
      <div className="table-wrap" tabIndex={0} role="region" aria-label="Cost by step">
        <table>
          <thead><tr><th scope="col">Step</th><th scope="col">Engine</th><th scope="col">Amount</th><th scope="col">Price</th><th scope="col">Expected</th><th scope="col">At most</th></tr></thead>
          <tbody>
            {e.lines.map((l, i) => (
              <tr key={i} data-testid="estimate-line" data-status={l.price?.status}>
                <td>{forAudience(l.label)}</td>
                <td>{l.engine ? optionText(l.engine) : providerName(l.provider_id)}</td>
                <td>{l.requests === 0 ? "none" : unitsText(l.units, l.unit)}</td>
                <td>{l.price ? priceText(l.price) : "not known"}</td>
                <td>{amountText(l.expected_microcredits, l.price?.status ?? "NOT_KNOWN", "expected")}</td>
                <td>{amountText(l.highest_microcredits, l.price?.status ?? "NOT_KNOWN", "highest")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {e.credits ? (
        <p className="small" data-testid="estimate-credits">
          {providerName("elevenlabs")} credits: up to {e.credits.highest.toLocaleString("en-US")} needed, {e.credits.left === null ? "the remaining credits are not known" : `${e.credits.left.toLocaleString("en-US")} left${e.credits.enough === false ? ", not enough" : ""}`}.
        </p>
      ) : null}
      {e.not_confirmed.length ? <p className="small muted">Price not confirmed by the provider: {e.not_confirmed.join(", ")}.</p> : null}
      {e.not_known.length ? <p className="small muted">Price not known: {e.not_known.join(", ")}.</p> : null}
      {e.assumed.length ? <details className="as-filters"><summary>What this assumes</summary><Reasons items={e.assumed} /></details> : null}
      <Needed e={e} />
    </div>
  );
}

/** A person replaces the choice of one piece, until something was ordered for it. */
export function OverrideDialog({ desk, s, onClose, onSaved }: { desk: Desk; s: StudioSelection; onClose: () => void; onSaved: () => void }) {
  const id = useId();
  const [avatar, setAvatar] = useState<StudioPerson | null>(null);
  const [voice, setVoice] = useState<StudioPerson | null>(null);
  const [engine, setEngine] = useState<"" | "avatar_6" | "avatar_3">("");
  const [model, setModel] = useState("");
  const [reason, setReason] = useState("");
  const [picking, setPicking] = useState<Kind | null>(null);
  const a = useAction();
  const ours = useConsole();
  const { tenant } = desk.at;
  // the platform chooses among all models; a client among those that were opened to it
  const loadModels = useCallback(async (): Promise<{ id: string; name: string }[]> => {
    if (ours) return (await studioApi.speechModels()).items.filter((m) => m.usable).map((m) => ({ id: m.model_id, name: m.name }));
    const open = (await studioApi.preferences({ tenant, brand: s.brand_id })).settings.find((x) => x.key === "speech_model")?.options ?? [];
    return open.filter((m) => m !== "automatic").map((m) => ({ id: m, name: optionText(m) }));
  }, [ours, tenant, s.brand_id]);
  const models = useSandbox(desk.mode, loadModels);
  const body: StudioOverride = { reason: reason.trim(), ...(avatar ? { avatar_id: avatar.person_id } : {}), ...(voice ? { voice_id: voice.person_id } : {}), ...(engine ? { presenter_engine: engine } : {}), ...(model ? { speech_model: model } : {}) };
  const changes = Object.keys(body).length - 1;
  const at = { tenant: desk.at.tenant, brand: s.brand_id };
  const save = async () => {
    const ok = await a.run(async () => void (await studioApi.override(at, s.selection_id, body)));
    if (ok) onSaved();
  };
  const line = (k: Kind, now: string | null | undefined, next: StudioPerson | null) => (
    <div className="as-line">
      <span><span className="small muted">{WHO[k]}</span> <strong>{next?.name ?? now ?? "nobody"}</strong>{next ? <span className="badge badge-info">New</span> : null}</span>
      <button type="button" className="btn btn-sm" onClick={() => setPicking(k)} data-testid={`override-${k}`}>Choose another</button>
    </div>
  );
  return (
    <WideDialog title="Choose somebody else for this piece" onClose={onClose} testId="override-dialog"
      foot={<><button type="button" className="btn" onClick={onClose} disabled={a.busy}>Cancel</button><button type="button" className="btn btn-primary" disabled={a.busy || changes < 1 || reason.trim().length < 3} onClick={() => void save()} data-testid="override-save">{a.busy ? "Saving…" : "Use this choice"}</button></>}>
      {line("avatar", s.result.avatar?.name, avatar)}
      {line("voice", s.result.voice?.name, voice)}
      <div className="form-grid">
        <div className="field"><label htmlFor={`${id}-e`}>Presenter engine</label>
          <select id={`${id}-e`} className="select" value={engine} onChange={(e) => setEngine(e.target.value as typeof engine)}><option value="">Keep</option><option value="avatar_6">{choiceName("avatar_6")}</option><option value="avatar_3">{choiceName("avatar_3")}</option></select></div>
        <div className="field"><label htmlFor={`${id}-m`}>Speech model</label>
          <select id={`${id}-m`} className="select" value={model} onChange={(e) => setModel(e.target.value)}><option value="">Keep</option><option value="automatic">Automatic</option>{(models.state.data ?? []).map((m) => (<option key={m.id} value={m.id}>{m.name}</option>))}</select></div>
      </div>
      <div className="field"><label htmlFor={`${id}-r`}>Reason (kept with the choice)</label><textarea id={`${id}-r`} className="textarea" value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} data-testid="override-reason" /></div>
      <p className="small muted">The earlier choice stays in the history. Once something was ordered for the piece, its choice can no longer change.</p>
      <ActionStatus a={a} testId="override" />
      {picking ? <PickDialog desk={{ ...desk, at }} kind={picking} title={picking === "avatar" ? "Choose a presenter" : "Choose a voice"} language={picking === "voice" && typeof s.ask.language === "string" ? s.ask.language : null} onClose={() => setPicking(null)} onPick={(p) => (picking === "avatar" ? setAvatar(p) : setVoice(p), setPicking(null))} /> : null}
    </WideDialog>
  );
}

function History({ desk, turn }: { desk: Desk; turn: number }) {
  const { tenant, brand } = desk.at;
  const [offset, setOffset] = useState(0);
  const load = useCallback(() => (void turn, studioApi.selections({ tenant, brand }, null, offset)), [tenant, brand, offset, turn]);
  const list = useSandbox(desk.mode, load);
  const [open, setOpen] = useState<StudioSelection | null>(null);
  const [edit, setEdit] = useState<StudioSelection | null>(null);
  const replaced = new Set((list.state.data?.items ?? []).map((s) => s.supersedes));
  return (
    <section className="card" aria-label="Earlier choices">
      <div className="card-head"><h2>Earlier choices</h2></div>
      <div className="card-body stack">
        <SectionGate state={list.state} retry={list.retry} what="Earlier choices" testId="selections" rows={1}>
          {(d) => d.items.length === 0 ? <EmptyState icon="clock" title="No choices yet" testId="selections-empty">Each run keeps who presented and spoke, and why.</EmptyState> : (
            <>
              <ul className="as-plain" data-testid="selections">
                {d.items.map((s) => (
                  <li key={s.selection_id} className="as-row" data-testid="selection" data-status={s.status} data-run={!!s.execution_id}>
                    <div className="as-grow">
                      <span><strong>{s.result.avatar?.name ?? "No presenter"}</strong> with <strong>{s.result.voice?.name ?? "no separate voice"}</strong></span>
                      <span className="chip-row">
                        {s.simulated ? <MediaBadge of={{ synthetic: true }} /> : <span className="badge badge-info">For real generation</span>}
                        {s.status === "OVERRIDDEN" ? <span className="badge badge-accent">Chosen by a person</span> : s.status === "PROPOSED" ? <span className="badge badge-warn">Not decided</span> : null}
                        {replaced.has(s.selection_id) ? <span className="badge badge-neutral">Replaced later</span> : null}
                      </span>
                      <span className="small muted">{formatText(s.ask.content_format)}, {languageText(String(s.ask.language ?? "en"))} · {formatUtc(s.created_at)} · {s.made_by}</span>
                    </div>
                    <span className="btn-row">
                      <button type="button" className="btn btn-sm" onClick={() => setOpen(s)} data-testid="selection-open">Why</button>
                      {desk.chooser && !replaced.has(s.selection_id) ? <button type="button" className="btn btn-sm" onClick={() => setEdit(s)} data-testid="selection-override">Change</button> : null}
                      {s.execution_id ? <Link className="btn btn-sm" href={executionHref("production", s.execution_id, tenant)} data-testid="selection-run">Open the run</Link> : null}
                    </span>
                  </li>
                ))}
              </ul>
              {d.total > d.limit ? <Pager total={d.total} limit={d.limit} offset={offset} onChange={setOffset} testId="selections-pager" /> : null}
            </>
          )}
        </SectionGate>
      </div>
      {open ? <WideDialog title="Why this choice" onClose={() => setOpen(null)} testId="selection-dialog"><Proposal desk={desk} p={open.result} /></WideDialog> : null}
      {edit ? <OverrideDialog desk={desk} s={edit} onClose={() => setEdit(null)} onSaved={() => (setEdit(null), list.refresh())} /> : null}
    </section>
  );
}

/** `start`: what "Create content" already knows (the topic and what is made). */
export function PlanSection({ desk, start: given }: { desk: Desk; start?: { topic: string; piece: string } }) {
  const id = useId();
  const { tenant, brand } = desk.at;
  const [f, setF] = useState({ format: pieceOf(given?.piece)?.v ?? DEFAULT_PIECE, language: "en" as "en" | "hi", presenter: "", seconds: "", budget: "", category: "", audience: "", account: "", automation: "", real: false });
  const [own, setOwn] = useState<StudioChanges>({});
  const [result, setResult] = useState<{ ask: StudioAsk; p: StudioProposal; e: StudioEstimate; piece: Piece } | null>(null);
  const [topic, setTopic] = useState(given?.topic ?? "");
  const [background, setBackground] = useState<Background>("auto");
  const [started, setStarted] = useState<string | null>(null);
  const [turn, setTurn] = useState(0);
  const [picking, setPicking] = useState<Kind | null>(null);
  const a = useAction();
  const loadPlaces = useCallback(async () => {
    if (!brand) return { channels: [], automations: [] };
    const [c, m] = await Promise.all([accountsApi.list(tenant, { brand_id: brand, limit: 100 }), automationsApi.list(tenant, { brand_id: brand, limit: 100 })]);
    return { channels: c.items.map((x) => ({ id: x.account_id, name: x.display_name || x.account_id })), automations: m.items.map((x) => ({ id: x.automation_id, name: x.name })) };
  }, [tenant, brand]);
  const places = useSandbox(desk.mode, loadPlaces);
  if (!brand) return <EmptyState icon="users" title="This client has no brand yet">A presenter is chosen for a brand.</EmptyState>;
  const set = (x: Partial<typeof f>) => setF((o) => ({ ...o, ...x }));
  const piece = pieceOf(f.format) ?? PIECES[0];
  const wordsOnly = !piece.ask;
  const presenter = piece.presenter ?? (f.presenter ? f.presenter === "yes" : null);
  const secs = f.seconds ? Math.round(Number(f.seconds)) : null;
  const money = f.budget ? Math.round(Number(f.budget) * 1_000_000) : null;
  const bad = (secs !== null && !(secs >= 1 && secs <= 3600)) || (money !== null && !(money >= 1));
  const askOf = (pref: StudioChanges): StudioAsk => ({
    brand_id: brand, content_format: piece.ask ?? piece.v, language: f.language, simulated: !f.real,
    ...(presenter !== null ? { presenter } : {}), ...(secs ? { seconds: secs } : {}), ...(money ? { max_microcredits: money } : {}),
    ...(f.category.trim() ? { category: f.category.trim() } : {}), ...(f.audience.trim() ? { audience: f.audience.trim() } : {}),
    ...(f.account ? { account_id: f.account } : {}), ...(f.automation ? { automation_id: f.automation } : {}), ...(Object.keys(pref).length ? { preferences: pref } : {}),
  });
  const work = (pref: StudioChanges) =>
    void a.run(async () => {
      const ask = askOf(pref);
      const [p, e] = await Promise.all([studioApi.recommend({ tenant, brand }, ask), studioApi.estimate({ tenant, brand }, ask)]);
      setOwn(pref);
      setStarted(null);
      setResult({ ask, p, e, piece });
    });
  const use = (kind: Kind, person: string) => work({ ...own, mode: "manual", ...(result?.p.avatar && kind === "voice" && result.p.avatar.provider_id !== "mock" && !own.avatar ? { avatar: result.p.avatar.person_id } : {}), ...(result?.p.voice && kind === "avatar" && result.p.voice.provider_id !== "mock" && !own[`voice_${f.language}`] ? { [`voice_${f.language}`]: result.p.voice.person_id } : {}), [kind === "avatar" ? "avatar" : `voice_${f.language}`]: person });
  const keep = () => a.run(async () => (await studioApi.store({ tenant, brand }, result!.ask), setTurn((n) => n + 1), "The choice was kept. It can be used for a run."));
  /** The piece as it is started, simulated or real, with the kept choice of people. */
  const pieceNow = (selection: string) => ({
    brand_id: brand, pipeline: result!.piece.pipeline, topic: topic.trim(), language: result!.ask.language,
    design: { format: result!.piece.design!, ...(background !== "auto" ? { background } : {}) },
    studio: { selection_id: selection, ...(result!.ask.presenter !== undefined ? { presenter: result!.ask.presenter } : {}), ...(result!.ask.category ? { category: result!.ask.category } : {}), ...(result!.ask.account_id ? { account_id: result!.ask.account_id } : {}) },
  });
  const start = () =>
    a.run(async () => {
      const s = await studioApi.store({ tenant, brand }, result!.ask);
      const run = await productionApi.start({ ...pieceNow(s.selection_id), ai_mode: "mock" }, intentKey("studio-run"));
      setStarted(run.run_id);
      setTurn((n) => n + 1);
      return "The simulated run has started.";
    });
  /** For the real piece the choice is made again among people who have everything real generation needs, and kept. */
  const realPiece = async () => {
    const s = await studioApi.store({ tenant, brand }, { ...result!.ask, simulated: false });
    const who = [s.result.avatar ? `Presenter: ${s.result.avatar.name}` : null, s.result.voice ? `Voice: ${s.result.voice.name}` : null].filter(Boolean);
    setTurn((n) => n + 1);
    return { piece: pieceNow(s.selection_id), people: who.length ? who.join(" · ") : null };
  };
  const people = Object.keys(own).filter((k) => k !== "mode");
  return (
    <div className="stack">
      <section className="card" aria-label="Choice and cost">
        <div className="card-head"><h2>Choice and cost of one piece</h2></div>
        <div className="card-body stack">
          <form onSubmit={(e: FormEvent) => (e.preventDefault(), work(own))} className="stack">
            <div className="form-grid">
              <div className="field"><label htmlFor={`${id}-f`}>What is made</label><select id={`${id}-f`} className="select" value={f.format} onChange={(e) => set({ format: e.target.value })} data-testid="plan-format">{PIECES.map((x) => (<option key={x.v} value={x.v}>{x.t}</option>))}</select></div>
              <div className="field"><label htmlFor={`${id}-l`}>Language</label><select id={`${id}-l`} className="select" value={f.language} onChange={(e) => (set({ language: e.target.value as "en" | "hi" }), setOwn((o) => (o.avatar ? { mode: "manual", avatar: o.avatar } : {})))} data-testid="plan-language"><option value="en">English</option><option value="hi">Hindi</option></select></div>
              {wordsOnly ? null : <>
              <div className="field"><label htmlFor={`${id}-p`}>Presenter</label><select id={`${id}-p`} className="select" value={presenter === null ? "" : presenter ? "yes" : "no"} disabled={piece.presenter !== undefined} title={piece.presenter !== undefined ? "Follows from what is made" : undefined} onChange={(e) => set({ presenter: e.target.value })} data-testid="plan-presenter"><option value="">The settings decide</option><option value="yes">With a presenter</option><option value="no">Without a presenter</option></select></div>
              <BackgroundField value={background} onChange={setBackground} testId="plan-background" />
              <div className="field"><label htmlFor={`${id}-s`}>Length in seconds</label><input id={`${id}-s`} className="input" type="number" min={1} max={3600} value={f.seconds} placeholder="usual length" onChange={(e) => set({ seconds: e.target.value })} data-testid="plan-seconds" /></div>
              <div className="field"><label htmlFor={`${id}-b`}>Limit for this piece (USD)</label><input id={`${id}-b`} className="input" type="number" min={0.01} step={0.01} value={f.budget} placeholder="none" onChange={(e) => set({ budget: e.target.value })} data-testid="plan-budget" /></div>
              <div className="field"><label htmlFor={`${id}-c`}>Category</label><input id={`${id}-c`} className="input" maxLength={120} value={f.category} placeholder="for example risk education" onChange={(e) => set({ category: e.target.value })} data-testid="plan-category" /></div>
              <div className="field"><label htmlFor={`${id}-a`}>Audience</label><input id={`${id}-a`} className="input" maxLength={300} value={f.audience} onChange={(e) => set({ audience: e.target.value })} /></div>
              <div className="field"><label htmlFor={`${id}-ch`}>Channel</label><select id={`${id}-ch`} className="select" value={f.account} onChange={(e) => set({ account: e.target.value })}><option value="">None in particular</option>{(places.state.data?.channels ?? []).map((x) => (<option key={x.id} value={x.id}>{x.name}</option>))}</select></div>
              <div className="field"><label htmlFor={`${id}-au`}>Automation</label><select id={`${id}-au`} className="select" value={f.automation} onChange={(e) => set({ automation: e.target.value })}><option value="">None</option>{(places.state.data?.automations ?? []).map((x) => (<option key={x.id} value={x.id}>{x.name}</option>))}</select></div>
              </>}
            </div>
            {wordsOnly ? null : <>
            <label className="check-row"><input type="checkbox" checked={f.real} onChange={(e) => set({ real: e.target.checked })} data-testid="plan-real" /> Take only people who have everything real generation needs</label>
            {people.length ? <p className="small">Named for this piece: {people.map((k) => (k === "avatar" ? "presenter" : "voice")).join(" and ")}. <button type="button" className="btn btn-sm btn-ghost" onClick={() => work({})} data-testid="plan-automatic">Back to the settings</button></p> : null}
            <span className="btn-row"><button type="submit" className="btn btn-primary" disabled={a.busy || bad} data-testid="plan-work">{a.busy ? "Working it out…" : result ? "Work it out again" : "Show choice and cost"}</button></span>
            </>}
          </form>
          {wordsOnly || (result && !a.error) ? null : <ActionStatus a={a} testId="plan" />}
        </div>
      </section>
      {wordsOnly ? (
        <WordsPiece desk={desk} piece={piece} language={f.language} topic={topic} onTopic={setTopic} />
      ) : result ? (
        <>
          <section className="card" aria-label="Who presents and speaks" data-testid="plan-result">
            <div className="card-head"><h2>Who presents and speaks</h2></div>
            <div className="card-body stack">
              <Proposal desk={desk} p={result.p} onUse={use} onBrowse={setPicking} busy={a.busy} />
            </div>
          </section>
          <section className="card" aria-label={result.e.amounts_visible === false ? "What the piece is made of" : "Cost"}>
            <div className="card-head"><h2>{result.e.amounts_visible === false ? "What the piece is made of" : "Cost before anything is ordered"}</h2></div>
            <div className="card-body stack">{result.e.amounts_visible === false ? <Parts e={result.e} /> : <Cost e={result.e} />}</div>
          </section>
          {desk.chooser ? (
            <section className="card" aria-label="Use this choice">
              <div className="card-head"><h2>Use this choice</h2></div>
              <div className="card-body stack">
                <p className="small" style={{ margin: 0 }}>What is made: <strong data-testid="plan-piece">{result.piece.t}</strong>{result.piece.v !== piece.v ? ". You changed it above: work it out again to use the change." : ""}</p>
                {desk.author ? <div className="field"><label htmlFor={`${id}-t`}>Topic</label><input id={`${id}-t`} className="input" maxLength={200} value={topic} onChange={(e) => setTopic(e.target.value)} data-testid="plan-topic" /></div> : null}
                <span className="btn-row">
                  {desk.author ? <button type="button" className="btn btn-primary" disabled={a.busy || topic.trim().length < 3 || result.piece.v !== piece.v} onClick={() => void start()} data-testid="plan-start">Start a simulated run</button> : null}
                  <button type="button" className="btn" disabled={a.busy} onClick={() => void keep()} data-testid="plan-keep">Keep this choice</button>
                </span>
                <PieceCredits key={turn} pipeline={result.piece.pipeline} />
                <p className="small muted">A simulated run makes labelled test files. It asks no provider and costs no money.{desk.author ? "" : " An editor or publisher of the client starts it."}</p>
                {started ? <span className="btn-row"><Link className="btn btn-primary" href={executionHref("production", started, tenant)} data-testid="plan-open-run">Follow the run</Link> <Link className="btn" href={contentHref(`pr-${started}`, tenant)} data-testid="plan-open-item">Review, approve and schedule it</Link></span> : null}
                <ActionStatus a={a} testId="plan-use" />
                {desk.author ? <RealRun api={spendingApi} piece={realPiece} signature={JSON.stringify([result.ask, result.piece.v, topic.trim(), background])} disabled={a.busy || topic.trim().length < 3 || result.piece.v !== piece.v} tenant={tenant} onStarted={() => setTurn((n) => n + 1)} /> : null}
              </div>
            </section>
          ) : (
            <RoleNote reason="An editor, publisher or administrator of the client keeps a choice or starts a run." />
          )}
        </>
      ) : null}
      <History desk={desk} turn={turn} />
      {picking ? <PickDialog desk={desk} kind={picking} title={picking === "avatar" ? "Choose a presenter" : "Choose a voice"} language={f.language} onClose={() => setPicking(null)} onPick={(p) => (setPicking(null), use(picking, p.person_id))} /> : null}
    </div>
  );
}
