"use client";

/**
 * Trading signals of a brand (Mission 47, PROPOSED ADR-0081; beyond RC4): written as values, checked by the server, held with every reason until
 * everything is on record. The words that go out are made from the values; the ratio is computed by the server. Nothing here publishes.
 */
import { useCallback, useId, useState } from "react";
import type { BrandList, SignalIn, TextCheckOut, TradingSignal, TradingSignalList } from "../../contracts/generated";
import { allCountries, financeApi, instrumentName, LANGUAGES, reasonText } from "../../lib/finance-client";
import { formatUtc, platformLabel, regionName } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { sandboxApi } from "../../lib/sandbox-client";
import { useSandbox } from "../../lib/use-sandbox";
import { BrandSelect, useActorRoles } from "../forms/shared";
import { ActionStatus, ConnectedOnly, ReasonDialog, RoleNote, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { EmptyState, Notice, PageHeader, StatusBadge } from "../ui/primitives";
import { Licences } from "./Licences";
import { Choice, Reasons, Text } from "./parts";

const FRAMES = [["5m", "5 minutes"], ["15m", "15 minutes"], ["1h", "1 hour"], ["4h", "4 hours"], ["1d", "1 day"], ["1w", "1 week"]] as const;
const frame = (k: string) => FRAMES.find(([v]) => v === k)?.[1] ?? k;
const TONE: Record<TradingSignal["state"], string> = { draft: "idle", checked: "idle", held: "pending", eligible: "ok", published: "ok", expired: "idle", corrected: "idle", recalled: "failed" };

export function SignalsView({ mode }: { mode: ApiMode }) {
  return (
    <>
      <PageHeader eyebrow="Content" title="Trading signals" subtitle="A signal goes out only while its country, its licence, a current market price and every check are there. Until then it stays held, and this page says what is missing." />
      {mode === "connected-sandbox" ? <Brand mode={mode} /> : <ConnectedOnly what="This page" />}
    </>
  );
}

function Brand({ mode }: { mode: ApiMode }) {
  const id = useId();
  const load = useCallback(() => sandboxApi.brands(), []);
  const s = useSandbox<BrandList>(mode, load);
  const [chosen, setChosen] = useState("");
  return (
    <SectionGate state={s.state} retry={s.retry} what="Your brands" testId="signals-brands">
      {(d) => {
        const brand = d.items.some((b) => b.brand_id === chosen) ? chosen : d.items[0]?.brand_id;
        if (!brand) return <EmptyState icon="brand" title="No brand yet" testId="signals-no-brand">Signals belong to a brand.</EmptyState>;
        return (
          <div className="stack">
            {d.items.length > 1 ? <div style={{ maxWidth: "20rem" }}><BrandSelect id={id} brands={d.items} value={brand} onChange={setChosen} /></div> : null}
            <List key={brand} mode={mode} brand={brand} />
          </div>
        );
      }}
    </SectionGate>
  );
}

function List({ mode, brand }: { mode: ApiMode; brand: string }) {
  const load = useCallback(() => financeApi.signals(brand), [brand]);
  const s = useSandbox<TradingSignalList>(mode, load);
  const roles = useActorRoles(mode);
  const [form, setForm] = useState<{ of: TradingSignal | null } | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  return (
    <SectionGate state={s.state} retry={s.retry} what="The signals" testId="signals-gate">
      {(d) => (
        <div className="stack">
          {d.real_data ? null : <Notice tone="warn">No licensed source of market prices is connected, so no signal can go out yet. You can write and check signals.</Notice>}
          {said ? <div role="status" data-testid="signal-done"><Notice tone="ok">{said}</Notice></div> : null}
          {form ? (
            <SignalForm key={form.of?.signal_id ?? "new"} brand={brand} classes={d.asset_classes} of={form.of} onClose={() => setForm(null)} onDone={(x) => (setForm(null), setSaid(`${x.instrument}: ${x.state_label}.`), s.refresh())} />
          ) : (
            <>
              {d.items.map((x) => <Signal key={x.signal_id} x={x} brand={brand} onDone={s.refresh} onCorrect={() => (setSaid(null), setForm({ of: x }))} />)}
              {d.items.length ? null : <EmptyState icon="activity" title="No signal yet" testId="signals-none">Every signal states its entry, stop, targets, reasons, risk and end.</EmptyState>}
              {d.may_write ? <div className="btn-row"><button type="button" className="btn btn-primary" onClick={() => (setSaid(null), setForm({ of: null }))} data-testid="signal-new">Write a signal</button></div> : <RoleNote reason={d.why_not ?? "Your account cannot write signals."} testId="signals-role" />}
              <details className="card fold" data-testid="text-check"><summary>Which kind of text is this?</summary><div className="card-body stack"><TextCheckForm brand={brand} /></div></details>
              {roles?.includes("tenant_admin") ? <details className="card fold" data-testid="own-licences"><summary>Licences and registrations</summary><div className="card-body stack"><Licences mode={mode} classes={d.asset_classes} /></div></details> : null}
            </>
          )}
        </div>
      )}
    </SectionGate>
  );
}

function Signal({ x, brand, onDone, onCorrect }: { x: TradingSignal; brand: string; onDone: () => void; onCorrect: () => void }) {
  const a = useAction();
  const [ask, setAsk] = useState<"recall" | "approve" | null>(null);
  const [name, setName] = useState("");
  const [qualification, setQualification] = useState("");
  const at = { version: x.version, brand_id: brand };
  const go = (fn: () => Promise<TradingSignal>, words: (r: TradingSignal) => string) =>
    void a.run(async () => words(await fn())).then((ok) => { if (ok) { setAsk(null); onDone(); } });
  const range = x.entry_low === x.entry_high ? x.entry_low : `${x.entry_low} to ${x.entry_high}`;
  return (
    <section className="card" data-testid="signal" data-state={x.state} aria-label={`${x.instrument}, ${x.direction === "long" ? "buy" : "sell"}`}>
      <div className="card-body stack" style={{ paddingTop: 18, overflowWrap: "anywhere" }}>
        <div className="btn-row" style={{ alignItems: "center" }}>
          <h2 style={{ margin: 0 }}>{x.instrument}, {x.direction === "long" ? "buy" : "sell"}</h2>
          <StatusBadge value={TONE[x.state]} label={x.state_label} />
          {x.version > 1 ? <span className="small muted">Version {x.version}</span> : null}
        </div>
        <span className="small">Entry {range}, stop {x.stop_loss} {x.currency}. {x.targets.map((t, i) => `Target ${i + 1}: ${t}, gain to risk ${x.risk_reward[i]}`).join(". ")}.</span>
        <span className="small muted">{instrumentName(x.asset_class)}, {x.exchange}. {frame(x.timeframe)}. Confidence {x.confidence}. For {x.countries.map(regionName).join(", ")} on {platformLabel(x.platform)}. Ends {formatUtc(x.expires_at)}.</span>
        {x.price ? <span className="small" data-testid="signal-price">{x.price.test ? `Price of the test source: ${x.price.price}. It is no market price.` : `Market price at the last check: ${x.price.price}, ${formatUtc(x.price.exchange_time)}.`}</span> : null}
        {x.reasons.length ? <><strong className="small">What is missing</strong><Reasons items={x.reasons} testId="signal-reasons" /></> : null}
        {x.words.map((w) => (
          <details key={w.language} className="small" open={ask === "approve" || undefined} data-testid={`signal-words-${w.language}`}>
            <summary>The words that go out{x.words.length > 1 ? `, ${LANGUAGES.find(([c]) => c === w.language)?.[1] ?? w.language}` : ""}</summary>
            <p lang={w.language} style={{ whiteSpace: "pre-wrap", margin: "0.35rem 0" }}>{w.text}</p>
          </details>
        ))}
        <details className="small"><summary>What happened</summary>
          <ul style={{ margin: "0.35rem 0", paddingLeft: "1.1rem" }}>{x.history.map((h, i) => <li key={i}>{formatUtc(h.at)}: {h.label}{h.person ? `, ${h.person}` : ""}{h.reason ? `. ${h.reason}` : ""}{h.receipt ? `. Receipt: ${h.receipt}` : ""}</li>)}</ul>
        </details>
        {x.history.some((h) => h.receipt) && ["expired", "recalled"].includes(x.state) ? <Notice tone="warn">It was posted. Take the post down or correct it at the platform.</Notice> : null}
        <div className="btn-row">
          {x.may_check ? <button type="button" className="btn btn-sm" disabled={a.busy} onClick={() => go(() => financeApi.check(x.signal_id, at), (r) => `Checked again: ${r.state_label}.`)} data-testid="signal-check">Check again</button> : null}
          {x.may_approve ? <button type="button" className="btn btn-sm" disabled={a.busy} onClick={() => (a.reset(), setAsk("approve"))} data-testid="signal-approve">Approve these words</button> : null}
          {x.may_correct ? <button type="button" className="btn btn-sm" disabled={a.busy} onClick={onCorrect} data-testid="signal-correct">Correct</button> : null}
          {x.may_recall ? <button type="button" className="btn btn-sm" disabled={a.busy} onClick={() => (a.reset(), setAsk("recall"))} data-testid="signal-recall">Recall</button> : null}
        </div>
        {ask === "approve" ? (
          <form className="stack" data-testid="approve-form" aria-label="Approve these words" onSubmit={(e) => { e.preventDefault(); go(() => financeApi.approve(x.signal_id, { ...at, full_name: name.trim(), qualification_stated: qualification.trim(), words_sha256: x.words.map((w) => w.sha256) }), () => "Approved in your name. Whoever writes the signal can check it again now."); }}>
            <p className="small" style={{ margin: 0 }}>You approve exactly the words above, in every language, in your own name. Your qualification is kept as you state it.</p>
            <div className="form-grid">
              <Text label="Your first and last name" value={name} onChange={setName} max={120} testId="approve-name" />
              <Text label="Your qualification" value={qualification} onChange={setQualification} testId="approve-qualification" />
            </div>
            <div className="btn-row"><button type="submit" className="btn btn-primary" disabled={a.busy || !name.trim().includes(" ") || qualification.trim().length < 3} data-testid="approve-send">Approve in my name</button><button type="button" className="btn" onClick={() => setAsk(null)}>Close</button></div>
          </form>
        ) : null}
        {ask === "recall" ? null : <ActionStatus a={a} testId="signal" />}
      </div>
      {ask === "recall" ? (
        <ReasonDialog title={`Recall ${x.instrument}?`} confirmLabel="Recall" tone="danger" minLength={5} busy={a.busy} onConfirm={(reason) => go(() => financeApi.recall(x.signal_id, { ...at, reason }), () => "Recalled. It does not go out any more.")} onCancel={() => setAsk(null)} testId="recall-dialog">
          <p>It cannot go out any more. What was posted already has to be taken down at the platform.</p>
          {a.error ? <ActionStatus a={a} testId="signal" /> : null}
        </ReasonDialog>
      ) : null}
    </section>
  );
}

const local = (t: string | number | Date) => { const d = new Date(t); return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16); };
const NO_TEXT = { analysis: "", invalidation: "", uncertainty: "" };

function SignalForm({ brand, classes, of, onClose, onDone }: { brand: string; classes: string[]; of: TradingSignal | null; onClose: () => void; onDone: (x: TradingSignal) => void }) {
  const [f, setF] = useState(() => ({
    instrument: of?.instrument ?? "", asset_class: of?.asset_class ?? classes[0] ?? "", market: of?.market ?? "", exchange: of?.exchange ?? "", currency: of?.currency ?? "", direction: (of?.direction ?? "long") as string,
    analysis_at: local(of?.analysis_at ?? Date.now()), market_data_at: local(of?.market_data_at ?? Date.now()), timeframe: (of?.timeframe ?? "1d") as string, entry_low: of?.entry_low ?? "", entry_high: of?.entry_high ?? "", stop_loss: of?.stop_loss ?? "",
    targets: of?.targets.join("\n") ?? "", confidence: (of?.confidence ?? "low") as string, expires_at: of ? local(of.expires_at) : "", countries: of?.countries ?? ([] as string[]), platform: of?.platform ?? "youtube", responsible: of?.responsible ?? "", origin: (of?.origin ?? "person") as string,
    source: of?.sources[0]?.title ?? "", url: of?.sources[0]?.url ?? "", day: of?.sources[0]?.looked_on ?? local(Date.now()).slice(0, 10),
  }));
  const [texts, setTexts] = useState<Record<string, typeof NO_TEXT>>(() => (of ? { ...of.texts } : { en: NO_TEXT }));
  const [reason, setReason] = useState("");
  const a = useAction();
  const set = (x: Partial<typeof f>) => setF((o) => ({ ...o, ...x }));
  const say = (l: string, x: Partial<typeof NO_TEXT>) => setTexts((o) => ({ ...o, [l]: { ...o[l], ...x } }));
  const ready = !!f.expires_at && !!f.analysis_at && !!f.market_data_at && f.countries.length > 0 && Object.keys(texts).length > 0 && (!of || reason.trim().length >= 5);
  const send = () => {
    const iso = (v: string) => new Date(v).toISOString();
    const signal = {
      instrument: f.instrument, asset_class: f.asset_class, market: f.market, exchange: f.exchange, currency: f.currency.trim().toUpperCase(), direction: f.direction, analysis_at: iso(f.analysis_at), market_data_at: iso(f.market_data_at),
      timeframe: f.timeframe, entry_low: f.entry_low.trim(), entry_high: (f.entry_high || f.entry_low).trim(), stop_loss: f.stop_loss.trim(), targets: f.targets.split("\n").map((t) => t.trim()).filter(Boolean), texts,
      sources: [{ title: f.source, url: f.url, looked_on: f.day }, ...(of?.sources.slice(1) ?? [])], confidence: f.confidence, expires_at: iso(f.expires_at), countries: f.countries, platform: f.platform, responsible: f.responsible.trim() || null, origin: f.origin,
    } as SignalIn;
    void a.run(async () => { onDone(of ? await financeApi.correct(of.signal_id, { version: of.version, brand_id: brand, signal, reason: reason.trim() }) : await financeApi.create({ signal, brand_id: brand })); });
  };
  return (
    <form className="card" data-testid="signal-form" aria-label={of ? "Correct the signal" : "Write a signal"} onSubmit={(e) => { e.preventDefault(); if (ready && !a.busy) send(); }}>
      <div className="card-body stack" style={{ paddingTop: 18 }}>
        <h2 style={{ margin: 0 }}>{of ? `Correct ${of.instrument}` : "Write a signal"}</h2>
        {of ? <Text label="What was wrong" value={reason} onChange={setReason} max={500} testId="signal-reason" hint="The old version stops counting at once." /> : null}
        <div className="form-grid">
          <Text label="Instrument" value={f.instrument} onChange={(instrument) => set({ instrument })} max={60} testId="signal-instrument" />
          <Choice label="Kind" value={f.asset_class} options={classes.map((c) => [c, instrumentName(c)] as const)} onChange={(asset_class) => set({ asset_class })} testId="signal-class" />
          <Text label="Market" value={f.market} onChange={(market) => set({ market })} max={80} testId="signal-market" />
          <Text label="Exchange" value={f.exchange} onChange={(exchange) => set({ exchange })} max={80} testId="signal-exchange" />
          <Text label="Currency" hint="Three letters, for example USD" value={f.currency} onChange={(currency) => set({ currency })} max={5} testId="signal-currency" />
          <Choice label="Direction" value={f.direction} options={[["long", "Buy"], ["short", "Sell"]]} onChange={(direction) => set({ direction })} testId="signal-direction" />
          <Text label="Entry from" value={f.entry_low} onChange={(entry_low) => set({ entry_low })} max={24} testId="signal-low" />
          <Text label="Entry to (empty: one price)" value={f.entry_high} onChange={(entry_high) => set({ entry_high })} max={24} testId="signal-high" />
          <Text label="Stop" value={f.stop_loss} onChange={(stop_loss) => set({ stop_loss })} max={24} testId="signal-stop" />
          <Text area wide={false} label="Targets, one in each line" hint="From the nearest to the farthest. The ratio of gain to risk is computed for you." value={f.targets} onChange={(targets) => set({ targets })} max={140} testId="signal-targets" />
          <Text label="Time of the analysis" type="datetime-local" value={f.analysis_at} onChange={(analysis_at) => set({ analysis_at })} testId="signal-analysis-at" />
          <Text label="Time of the market price you used" type="datetime-local" value={f.market_data_at} onChange={(market_data_at) => set({ market_data_at })} testId="signal-price-at" />
          <Choice label="Time frame" value={f.timeframe} options={FRAMES} onChange={(timeframe) => set({ timeframe })} />
          <Text label="The signal ends" type="datetime-local" value={f.expires_at} onChange={(expires_at) => set({ expires_at })} testId="signal-end" />
          <Choice label="Confidence" value={f.confidence} options={[["low", "Low"], ["medium", "Medium"], ["high", "High"]]} onChange={(confidence) => set({ confidence })} />
          <Choice label="Who made the analysis" value={f.origin} options={[["person", "A person"], ["ai", "Artificial intelligence"]]} onChange={(origin) => set({ origin })} />
          <Text label="Responsible licensed person or company" value={f.responsible} onChange={(responsible) => set({ responsible })} testId="signal-responsible" />
          <Choice label="Platform" value={f.platform} options={[["youtube", "YouTube"], ["whatsapp", "WhatsApp"]]} onChange={(platform) => set({ platform })} />
          <Choice label="Add a country it is meant for" value="" options={[["", "Choose"], ...allCountries().map((c) => [c.code, c.name] as const)]} onChange={(c) => c && !f.countries.includes(c) && set({ countries: [...f.countries, c] })} testId="signal-country" />
          <div className="chip-row" data-testid="signal-countries">{f.countries.map((c) => <button key={c} type="button" className="btn btn-sm" onClick={() => set({ countries: f.countries.filter((x) => x !== c) })}>{regionName(c)}: remove</button>)}</div>
          <Text label="Source of the analysis" value={f.source} onChange={(source) => set({ source })} max={200} testId="signal-source" />
          <Text label="Address of the source" type="url" value={f.url} onChange={(url) => set({ url })} max={500} testId="signal-url" />
        </div>
        {LANGUAGES.map(([l, label]) => (
          <fieldset key={l} className="stack" style={{ border: 0, padding: 0, margin: 0 }}>
            <legend className="sr-only">{label}</legend>
            <label className="check-row"><input type="checkbox" checked={l in texts} onChange={(e) => setTexts((o) => (e.target.checked ? { ...o, [l]: NO_TEXT } : Object.fromEntries(Object.entries(o).filter(([k]) => k !== l))))} data-testid={`signal-in-${l}`} /> <span>In {label}</span></label>
            {l in texts ? (
              <div className="form-grid">
                <Text area label={`Analysis (${label})`} hint="Name no price that is not in the fields above." value={texts[l].analysis} onChange={(analysis) => say(l, { analysis })} max={3000} testId={`signal-analysis-${l}`} />
                <Text area label={`What ends the idea (${label})`} value={texts[l].invalidation} onChange={(invalidation) => say(l, { invalidation })} max={600} testId={`signal-ends-${l}`} />
                <Text area label={`What is uncertain (${label})`} value={texts[l].uncertainty} onChange={(uncertainty) => say(l, { uncertainty })} max={600} testId={`signal-unsure-${l}`} />
              </div>
            ) : null}
          </fieldset>
        ))}
        <div className="btn-row">
          <button type="submit" className="btn btn-primary" disabled={!ready || a.busy} data-testid="signal-save">{a.busy ? "Checking…" : "Save and check"}</button>
          <button type="button" className="btn" disabled={a.busy} onClick={onClose}>Close</button>
        </div>
        <ActionStatus a={a} testId="signal-form" />
      </div>
    </form>
  );
}

const CHECK_TONE = { pass: "ok", not_needed: "idle", hold: "pending", block: "failed" } as const;
const CHECK_WORD = { pass: "Fine", not_needed: "Not needed", hold: "Waits", block: "Not allowed" } as const;

function TextCheckForm({ brand }: { brand: string }) {
  const [text, setText] = useState("");
  const [language, setLanguage] = useState("en");
  const [r, setR] = useState<TextCheckOut | null>(null);
  const a = useAction();
  return (
    <form className="stack" aria-label="Check a text" onSubmit={(e) => { e.preventDefault(); void a.run(async () => { setR(await financeApi.checkText({ text, language, brand_id: brand })); }); }}>
      <Text area label="Text" value={text} onChange={setText} max={20000} testId="text-in" hint="Nothing is stored." />
      <div className="form-grid"><Choice label="Language" value={language} options={LANGUAGES} onChange={setLanguage} testId="text-language" /></div>
      <div className="btn-row"><button type="submit" className="btn" disabled={a.busy || !text.trim()} data-testid="text-go">Check</button></div>
      {r ? (
        <div className="stack" data-testid="text-result" data-decision={r.decision}>
          <strong>{r.label}{r.doubtful ? ", in doubt the stricter kind" : ""}</strong>
          <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }}>{r.found.map((f, i) => <li key={i}>{f.label}: it {f.why}.{f.sentence ? ` “${f.sentence}”` : ""}</li>)}</ul>
          <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }}>{r.reasons.map((x) => <li key={`${x.code}${x.country ?? ""}`}>{reasonText(x)}</li>)}</ul>
          <div className="stack" style={{ gap: 4 }}>{r.checks.map((c) => <span key={c.id} className="small"><StatusBadge value={CHECK_TONE[c.state]} label={CHECK_WORD[c.state]} /> {c.text}</span>)}</div>
        </div>
      ) : null}
      <ActionStatus a={a} testId="text" />
    </form>
  );
}
