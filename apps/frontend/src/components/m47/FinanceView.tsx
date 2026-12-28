"use client";

/**
 * Financial content by country (Mission 47, PROPOSED ADR-0081; beyond RC4), for the platform's own team: countries, licences of the clients, sources
 * of market prices and kinds of instruments. A new country or a new kind of instrument is a record, made here. One page, one confirmation.
 */
import { useCallback, useMemo, useState } from "react";
import type { ClientList, CountryRules, PriceSource, FinanceRecordsOut, InstrumentKind, OfficialSource } from "../../contracts/generated";
import { allCountries, ALWAYS_LICENSED, financeApi, instrumentName, KINDS, LANGUAGES } from "../../lib/finance-client";
import { regionName } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { platformApi } from "../../lib/multiclient-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, ConnectedOnly, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { Notice, PageHeader } from "../ui/primitives";
import { Segments } from "../ui/surface";
import { Licences } from "./Licences";
import { Choice, Confirmed, OnRecord, Several, Text } from "./parts";

const TABS = [{ id: "countries", label: "Countries" }, { id: "licences", label: "Licences" }, { id: "prices", label: "Market prices" }, { id: "instruments", label: "Kinds of instruments" }] as const;
type Tab = (typeof TABS)[number]["id"];
const RULES = [["", "Not decided"], ["each_piece", "A qualified person approves each piece"], ["policy", "An approved policy is enough"], ["not_allowed", "Not allowed"]] as const;
const KNOWN = [["not_known", "Not known"], ["no", "No"], ["yes", "Yes"]] as const;

export function FinanceView({ mode }: { mode: ApiMode }) {
  return (
    <>
      <PageHeader eyebrow="Platform" title="Financial content by country" subtitle="Education, news and analysis go their ordinary way. Trading signals, recommendations and promotions stay held until everything they need is on record here." />
      {mode === "connected-sandbox" ? <Tabs mode={mode} /> : <ConnectedOnly what="This page" />}
    </>
  );
}

function Tabs({ mode }: { mode: ApiMode }) {
  const [tab, setTab] = useState<Tab>("countries");
  const kinds = useCallback(() => financeApi.records("asset_class"), []);
  const s = useSandbox<FinanceRecordsOut>(mode, kinds);
  const [now, setNow] = useState<FinanceRecordsOut | null>(null);
  return (
    <SectionGate state={s.state} retry={s.retry} what="Financial content by country" testId="finance-gate">
      {(first) => {
        const d = now ?? first;
        const gone = new Set(d.items.filter((x) => x.state === "withdrawn" || x.state === "ended").map((x) => x.subject_key));
        const classes = [...new Set([...Object.keys(d.built_in), ...d.items.filter((x) => x.in_force).map((x) => x.subject_key)])].filter((c) => !gone.has(c)).sort();
        return (
          <div className="stack">
            <Segments label="What to look at" value={tab} options={[...TABS]} onChange={setTab} testId="finance-tab" />
            <section className="card"><div className="card-body stack" style={{ paddingTop: 18 }}>
              {tab === "countries" ? <Countries mode={mode} classes={classes} /> : tab === "licences" ? <ClientLicences mode={mode} classes={classes} /> : tab === "prices" ? <Sources mode={mode} classes={classes} /> : <Instruments d={d} onDone={setNow} />}
            </div></section>
          </div>
        );
      }}
    </SectionGate>
  );
}

const NEW_SOURCE: OfficialSource = { title: "", url: "", looked_on: "" };
type CountryForm = Required<Omit<CountryRules, "kinds">> & { kinds: Record<string, string> };
const NEW_COUNTRY: CountryForm = {
  languages: [], kinds: {}, licence_for: [], asset_classes: [], licences_needed: "", disclosures: "", requirements: "", advertising_limits: "", promotion_limits: "", publishing_limits: "",
  reaches_viewers_elsewhere: "not_known", limited_audience: "not_known", sources: [NEW_SOURCE],
};

function Countries({ mode, classes }: { mode: ApiMode; classes: string[] }) {
  const load = useCallback(() => financeApi.records("jurisdiction"), []);
  const s = useSandbox<FinanceRecordsOut>(mode, load);
  const [now, setNow] = useState<FinanceRecordsOut | null>(null);
  const [open, setOpen] = useState<{ code: string; value: CountryForm } | null>(null);
  const [pick, setPick] = useState("");
  const [said, setSaid] = useState<string | null>(null);
  const countries = useMemo(() => [["", "Choose a country"] as const, ...allCountries().map((c) => [c.code, c.name] as const)], []);
  return (
    <SectionGate state={s.state} retry={s.retry} what="The countries" testId="countries-gate">
      {(first) => {
        const d = now ?? first;
        if (open) return <CountryPage key={open.code} code={open.code} start={open.value} classes={classes} statement={d.statement} onClose={() => setOpen(null)} onDone={(x, words) => (setNow(x), setSaid(words), setOpen(null))} />;
        const start = (code: string) => {
          const v = d.items.find((x) => x.subject_key === code)?.newest.value as Partial<CountryForm> | undefined;
          setSaid(null);
          setOpen({ code, value: { ...NEW_COUNTRY, ...v, sources: v?.sources?.length ? v.sources : [NEW_SOURCE] } });
        };
        return (
          <div className="stack" data-testid="countries">
            <p className="small" style={{ margin: 0 }}>A country that is not listed is not verified, and nothing that needs a licence goes out for it. This program states nothing about the law of any country.</p>
            {said ? <div role="status" data-testid="country-done"><Notice tone="ok">{said}</Notice></div> : null}
            {d.items.map((x) => {
              const v = (x.in_force ?? x.newest).value as Partial<CountryForm>;
              const yes = KINDS.filter(([k]) => ["each_piece", "policy"].includes(v.kinds?.[k] ?? "")).map(([, l]) => l.toLowerCase());
              return (
                <OnRecord key={x.subject_key} kind="jurisdiction" s={x} title={regionName(x.subject_key)} onDone={setNow} testId="country" onEdit={() => start(x.subject_key)}>
                  <span className="small">{yes.length ? `Allowed under conditions: ${yes.join(", ")}.` : "Nothing that needs a record is allowed."}</span>
                </OnRecord>
              );
            })}
            {d.items.length ? null : <p className="small muted" style={{ margin: 0 }} data-testid="countries-none">No country is on record.</p>}
            <div className="form-grid">
              <Choice label="Add a country" value={pick} options={countries} onChange={(v) => { setPick(v); if (v) start(v); }} testId="country-pick" />
            </div>
          </div>
        );
      }}
    </SectionGate>
  );
}

function CountryPage({ code, start, classes, statement, onClose, onDone }: { code: string; start: CountryForm; classes: string[]; statement: string; onClose: () => void; onDone: (d: FinanceRecordsOut, words: string) => void }) {
  const [f, setF] = useState(start);
  const [adviser, setAdviser] = useState({ name: "", qualification: "", confirmation: "" });
  const [end, setEnd] = useState("");
  const [name, setName] = useState("");
  const [ok, setOk] = useState(false);
  const a = useAction();
  const set = (x: Partial<CountryForm>) => setF((o) => ({ ...o, ...x }));
  const source = (i: number, x: Partial<OfficialSource>) => set({ sources: f.sources.map((s, n) => (n === i ? { ...s, ...x } : s)) });
  const save = (confirm: boolean) =>
    void a.run(async () => {
      const value = { ...f, kinds: Object.fromEntries(Object.entries(f.kinds).filter(([, v]) => v)), sources: f.sources.filter((s) => s.title.trim() || s.url.trim()) } as CountryRules;
      const told = adviser.name.trim() || adviser.confirmation.trim() ? adviser : null;
      onDone(await financeApi.country(code, { value, confirm, full_name: name.trim() || null, adviser: told, ends_on: end || null }), confirm ? `${regionName(code)} is on record.` : `${regionName(code)} is saved as a draft. It counts for nothing yet.`);
    });
  return (
    <form className="stack" data-testid="country-form" aria-label={regionName(code)} onSubmit={(e) => e.preventDefault()}>
      <h2 style={{ margin: 0 }}>{regionName(code)}</h2>
      <p className="small" style={{ margin: 0 }}>What you do not know stays “Not known” or “Not decided”. Then what depends on it stays held.</p>
      <h3 style={{ margin: 0 }}>What is allowed</h3>
      <div className="form-grid">
        {KINDS.map(([k, label]) => (
          <div key={k} className="stack" style={{ gap: 4 }}>
            <Choice label={label} value={f.kinds[k] ?? ""} options={RULES} onChange={(v) => set({ kinds: { ...f.kinds, [k]: v } })} testId={`country-kind-${k}`} />
            {ALWAYS_LICENSED.includes(k) ? <span className="field-hint">Always needs a licence.</span> : (
              <label className="check-row"><input type="checkbox" checked={f.licence_for.includes(k)} onChange={(e) => set({ licence_for: e.target.checked ? [...f.licence_for, k] : f.licence_for.filter((x) => x !== k) })} /> <span>Needs a licence here</span></label>
            )}
          </div>
        ))}
        <Several legend="Languages" options={LANGUAGES} value={f.languages} onChange={(languages) => set({ languages })} testId="country-languages" />
        <Several legend="Kinds of instruments" options={classes.map((c) => [c, instrumentName(c)] as const)} value={f.asset_classes} onChange={(asset_classes) => set({ asset_classes })} testId="country-classes" />
      </div>
      <h3 style={{ margin: 0 }}>Who can see it</h3>
      <div className="form-grid">
        <Choice label="Do its rules also reach people in other countries?" hint="YouTube and WhatsApp channels show a post to everybody in the world. With “Yes” or “Not known” signals stay held." value={f.reaches_viewers_elsewhere} options={KNOWN} onChange={(v) => set({ reaches_viewers_elsewhere: v as CountryForm["reaches_viewers_elsewhere"] })} testId="country-reach" />
        <Choice label="May only certain people see it?" hint="No platform we use can keep others out. With “Yes” or “Not known” signals stay held." value={f.limited_audience} options={KNOWN} onChange={(v) => set({ limited_audience: v as CountryForm["limited_audience"] })} testId="country-limited" />
      </div>
      <h3 style={{ margin: 0 }}>What the rules ask for</h3>
      <div className="form-grid">
        <Text area label="Licence or registration that is needed" value={f.licences_needed} onChange={(licences_needed) => set({ licences_needed })} max={1500} testId="country-licences" />
        <Text area label="Notices that are needed" value={f.disclosures} onChange={(disclosures) => set({ disclosures })} max={1500} testId="country-disclosures" />
      </div>
      <details>
        <summary>More about the rules (may stay empty)</summary>
        <div className="form-grid">
          <Text area label="Other requirements" value={f.requirements} onChange={(requirements) => set({ requirements })} max={1500} />
          <Text area label="Limits for advertising" value={f.advertising_limits} onChange={(advertising_limits) => set({ advertising_limits })} max={1500} />
          <Text area label="Limits for promotions" value={f.promotion_limits} onChange={(promotion_limits) => set({ promotion_limits })} max={1500} />
          <Text area label="Limits for publishing" value={f.publishing_limits} onChange={(publishing_limits) => set({ publishing_limits })} max={1500} />
        </div>
      </details>
      <h3 style={{ margin: 0 }}>Official sources</h3>
      {f.sources.map((s, i) => (
        <div className="form-grid" key={i} data-testid="country-source">
          <Text label="Name of the source" value={s.title} onChange={(title) => source(i, { title })} max={200} testId={`source-title-${i}`} />
          <Text label="Address" type="url" value={s.url} onChange={(url) => source(i, { url })} max={500} testId={`source-url-${i}`} />
          <Text label="Day somebody read it" type="date" value={s.looked_on} onChange={(looked_on) => source(i, { looked_on })} testId={`source-day-${i}`} />
        </div>
      ))}
      <div className="btn-row"><button type="button" className="btn btn-sm" onClick={() => set({ sources: [...f.sources, NEW_SOURCE] })} data-testid="source-more">Add another source</button></div>
      <h3 style={{ margin: 0 }}>Qualified adviser</h3>
      <div className="form-grid">
        <Text label="Name of the adviser" value={adviser.name} onChange={(v) => setAdviser((o) => ({ ...o, name: v }))} max={120} testId="adviser-name" />
        <Text label="Qualification, as the adviser states it" value={adviser.qualification} onChange={(v) => setAdviser((o) => ({ ...o, qualification: v }))} testId="adviser-qualification" />
        <Text area label="What the adviser confirmed in writing" hint="Which letter or message, of which day, and what it confirms." value={adviser.confirmation} onChange={(v) => setAdviser((o) => ({ ...o, confirmation: v }))} max={2000} testId="adviser-confirmation" />
      </div>
      <Confirmed statement={statement} busy={a.busy} name={name} onName={setName} ok={ok} onOk={setOk} onSave={save} onClose={onClose}>
        <Text label="Counts until" type="date" value={end} onChange={setEnd} testId="finance-end" />
      </Confirmed>
      <ActionStatus a={a} testId="country" />
    </form>
  );
}

function ClientLicences({ mode, classes }: { mode: ApiMode; classes: string[] }) {
  const load = useCallback(() => platformApi.clients({ limit: 100 }), []);
  const s = useSandbox<ClientList>(mode, load);
  const [client, setClient] = useState("");
  return (
    <SectionGate state={s.state} retry={s.retry} what="The clients" testId="finance-clients-gate">
      {(d) => (
        <div className="stack">
          <div className="form-grid"><Choice label="Client" value={client} options={[["", "Choose a client"], ...d.items.map((c) => [c.tenant_id, c.name] as const)]} onChange={setClient} testId="finance-client" /></div>
          {client ? <Licences key={client} mode={mode} tenant={client} classes={classes} /> : null}
        </div>
      )}
    </SectionGate>
  );
}

const NEW_DATA = { key: "", provider: "", licence: "", may_show: "not_known", asset_classes: [] as string[], exchanges: "", attribution: "" };

function Sources({ mode, classes }: { mode: ApiMode; classes: string[] }) {
  const load = useCallback(() => financeApi.records("market_data"), []);
  const s = useSandbox<FinanceRecordsOut>(mode, load);
  const [now, setNow] = useState<FinanceRecordsOut | null>(null);
  const [open, setOpen] = useState(false);
  const [f, setF] = useState(NEW_DATA);
  const [end, setEnd] = useState("");
  const [name, setName] = useState("");
  const [ok, setOk] = useState(false);
  const a = useAction();
  const set = (x: Partial<typeof f>) => setF((o) => ({ ...o, ...x }));
  const save = (confirm: boolean) =>
    void a.run(async () => {
      const key = f.key || f.provider.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
      const value = { provider: f.provider, licence: f.licence, may_show: f.may_show, asset_classes: f.asset_classes, exchanges: f.exchanges.split("\n").map((x) => x.trim()).filter(Boolean), attribution: f.attribution.trim() || null } as PriceSource;
      setNow(await financeApi.source(key, { value, confirm, full_name: name.trim() || null, ends_on: end || null }));
      setOpen(false);
      return confirm ? "On record." : "Saved as a draft. It counts for nothing yet.";
    });
  return (
    <SectionGate state={s.state} retry={s.retry} what="The sources of market prices" testId="sources-gate">
      {(first) => {
        const d = now ?? first;
        return (
          <div className="stack" data-testid="sources">
            <Notice tone={d.connected_sources.length ? "ok" : "warn"}>{d.connected_sources.length ? "A licensed source of market prices is connected." : "No licensed source of market prices is connected. Until then every trading signal stays held. First you choose the supplier, then our developers connect it once."}</Notice>
            {d.items.map((x) => {
              const v = (x.in_force ?? x.newest).value as unknown as PriceSource;
              return (
                <OnRecord key={x.subject_key} kind="market_data" s={x} title={v.provider} onDone={setNow} testId="source" onEdit={() => (setF({ key: x.subject_key, provider: v.provider, licence: v.licence, may_show: v.may_show ?? "not_known", asset_classes: v.asset_classes, exchanges: v.exchanges.join("\n"), attribution: v.attribution ?? "" }), setOpen(true))}>
                  <span className="small">{v.licence}. {v.may_show === "yes" ? "The prices may be shown to the public." : "Nobody stated that the prices may be shown to the public."} {v.asset_classes.map(instrumentName).join(", ")}. {v.exchanges.join(", ")}.</span>
                </OnRecord>
              );
            })}
            {open ? (
              <form className="stack" data-testid="source-form" aria-label="A source of market prices" onSubmit={(e) => e.preventDefault()}>
                <div className="form-grid">
                  <Text label="Supplier" value={f.provider} onChange={(provider) => set({ provider })} max={120} testId="source-provider" />
                  <Text label="Contract or licence" value={f.licence} onChange={(licence) => set({ licence })} testId="source-licence" />
                  <Choice label="May the prices be shown to the public?" value={f.may_show} options={KNOWN} onChange={(may_show) => set({ may_show })} testId="source-show" />
                  <Text label="Words the licence asks for beside a price (may stay empty)" value={f.attribution} onChange={(attribution) => set({ attribution })} max={200} />
                  <Several legend="Kinds of instruments" options={classes.map((c) => [c, instrumentName(c)] as const)} value={f.asset_classes} onChange={(asset_classes) => set({ asset_classes })} testId="source-classes" />
                  <Text area label="Exchanges, one in each line" value={f.exchanges} onChange={(exchanges) => set({ exchanges })} max={3000} testId="source-exchanges" />
                </div>
                <Confirmed statement={d.statement} busy={a.busy} name={name} onName={setName} ok={ok} onOk={setOk} onSave={save} onClose={() => setOpen(false)}>
                  <Text label="Ends on (may stay empty)" type="date" value={end} onChange={setEnd} testId="finance-end" />
                </Confirmed>
              </form>
            ) : (
              <div className="btn-row"><button type="button" className="btn" onClick={() => (setF(NEW_DATA), setOpen(true))} data-testid="source-open">Add a source of market prices</button></div>
            )}
            <ActionStatus a={a} testId="source" />
          </div>
        );
      }}
    </SectionGate>
  );
}

const ago = (s: number) => (s % 86400 === 0 ? `${s / 86400} ${s === 86400 ? "day" : "days"}` : s % 3600 === 0 ? `${s / 3600} ${s === 3600 ? "hour" : "hours"}` : s % 60 === 0 ? `${s / 60} ${s === 60 ? "minute" : "minutes"}` : `${s} seconds`);

function Instruments({ d, onDone }: { d: FinanceRecordsOut; onDone: (d: FinanceRecordsOut) => void }) {
  const [f, setF] = useState({ name: "", seconds: "900" });
  const [person, setPerson] = useState("");
  const [ok, setOk] = useState(false);
  const [open, setOpen] = useState(false);
  const a = useAction();
  const own = new Set(d.items.map((x) => x.subject_key));
  const save = (confirm: boolean) =>
    void a.run(async () => {
      const known = Object.keys(d.built_in).find((k) => instrumentName(k) === f.name.trim());
      const key = known ?? f.name.trim().toLowerCase().replace(/[^a-z]+/g, "_").replace(/^_+|_+$/g, "");
      onDone(await financeApi.instrument(key, { value: { name: f.name.trim(), fresh_seconds: Number(f.seconds) }, confirm, full_name: person.trim() || null }));
      setOpen(false);
      return confirm ? "On record." : "Saved as a draft. It counts for nothing yet.";
    });
  return (
    <div className="stack" data-testid="instruments">
      <p className="small" style={{ margin: 0 }}>How old a market price may be when a signal goes out.</p>
      <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }}>
        {Object.entries(d.built_in).filter(([k]) => !own.has(k)).map(([k, s]) => <li key={k}>{instrumentName(k)}: at most {ago(s)}</li>)}
      </ul>
      {d.items.map((x) => {
        const v = (x.in_force ?? x.newest).value as unknown as InstrumentKind;
        return <OnRecord key={x.subject_key} kind="asset_class" s={x} title={v.name} onDone={onDone} testId="instrument" onEdit={() => (setF({ name: v.name, seconds: String(v.fresh_seconds) }), setOpen(true))}><span className="small">At most {ago(v.fresh_seconds)}</span></OnRecord>;
      })}
      {open ? (
        <form className="stack" data-testid="instrument-form" aria-label="A kind of instrument" onSubmit={(e) => e.preventDefault()}>
          <div className="form-grid">
            <Text label="Name" value={f.name} onChange={(name) => setF((o) => ({ ...o, name }))} max={40} testId="instrument-name" />
            <Text label="A price may be this many seconds old" type="number" value={f.seconds} onChange={(seconds) => setF((o) => ({ ...o, seconds }))} testId="instrument-seconds" />
          </div>
          <Confirmed statement="I add this kind of instrument, or change its limit, in my own name." busy={a.busy} name={person} onName={setPerson} ok={ok} onOk={setOk} onSave={save} onClose={() => setOpen(false)} />
        </form>
      ) : (
        <div className="btn-row"><button type="button" className="btn" onClick={() => (setF({ name: "", seconds: "900" }), setOpen(true))} data-testid="instrument-open">Add or change a kind</button></div>
      )}
      <ActionStatus a={a} testId="instrument" />
    </div>
  );
}
