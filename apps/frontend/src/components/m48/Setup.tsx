"use client";

/** The four screens about what is researched, from when, how often and for how much (Mission 48, PROPOSED ADR-0089). They change one profile; the server keeps every version of it. */
import Link from "next/link";
import { useCallback, useId, useState, type ReactNode } from "react";
import type { CiModel, CiModelOrder, CiProfile, CiProfileRead, ClientTaxonomy } from "../../contracts/generated";
import { clientKnowledgeApi } from "../../lib/category-intel";
import { CATEGORY, FREQUENCY, PART, USES, fieldText, jobText, orderState, pathOf, plural, profileErrors, sentence, toForm, toSettings, type ProfileForm } from "../../lib/company-client";
import { formatUtc } from "../../lib/format";
import { microcredits } from "../../lib/multiclient-client";
import { dateText } from "../../lib/studio-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ReasonDialog } from "../m37/common";
import { Kv, SectionGate } from "../m41/common";
import { CreditsInput } from "../m44/CreditsInput";
import { Field, SaveRow, useErrors } from "../m45/fields";
import { DataTable, StateTag } from "../ui/kit";
import { EmptyState, Notice } from "../ui/primitives";
import { LooksOnly, Muted, Outcome, Section, at, useDo, type Ctx } from "./parts";

type Part = "company" | "range" | "schedule" | "budgets";
type Keys<T> = { [K in keyof ProfileForm]: ProfileForm[K] extends T ? K : never }[keyof ProfileForm];

/** The saved profile and the part of its form that belongs to one screen. The whole profile is sent back, with the version it was read in. */
function ProfileCard({ c, part, title, note, more }: { c: Ctx; part: Part; title: string; note?: string; more?: (d: CiProfileRead, again: () => void) => ReactNode }) {
  const s = useSandbox<CiProfileRead>(c.mode, useCallback(() => c.api.profile(), [c.api]));
  const a = useDo(s.refresh, c.refresh);
  return (
    <SectionGate state={s.state} retry={s.retry} what="The profile" testId="profile-state">
      {(d) => (
        <>
          <Section title={title} note={note} testId="profile-card">
            <div className="card-body stack">
              {d.may_change ? null : <LooksOnly what="An editor of the brand or an administrator of the client changes it." />}
              <Form key={d.profile?.version ?? "new"} c={c} part={part} profile={d.profile} can={d.may_change} busy={a.busy} onSave={(f) => void a.go(async () => {
                const r = await c.api.save({ settings: toSettings(f), expected_version: d.profile?.version ?? null });
                return !d.profile ? "Saved. Next: find sources and let another person approve them." : r.changed?.length ? `Saved. Changed: ${r.changed.map(fieldText).join(", ")}.` : "Saved. Nothing was different.";
              })} />
              <Outcome a={a} testId="profile" />
            </div>
          </Section>
          {more?.(d, s.refresh)}
        </>
      )}
    </SectionGate>
  );
}

function Form({ c, part, profile, can, busy, onSave }: { c: Ctx; part: Part; profile: CiProfile | null; can: boolean; busy: boolean; onSave: (f: ProfileForm) => void }) {
  const [f, setF] = useState(() => toForm(profile?.settings ?? null));
  const id = useId();
  const e = useErrors<keyof ProfileForm>(profileErrors(f));
  const set = <K extends keyof ProfileForm>(k: K, v: ProfileForm[K]) => setF((x) => ({ ...x, [k]: v }));
  const field = (k: Keys<string>, label: string, hint?: string, type: "text" | "date" | "url" = "text", extra: { max?: string } = {}) => (
    <Field id={`${id}-${k}`} label={label} hint={hint} error={e.shown[k]}><input id={`${id}-${k}`} className="input" type={type} max={extra.max} value={f[k]} onChange={(x) => set(k, x.target.value)} data-testid={`profile-${k}`} /></Field>
  );
  const number = (k: Keys<string>, label: string, hint?: string) => (
    <Field id={`${id}-${k}`} label={label} hint={hint} error={e.shown[k]}><input id={`${id}-${k}`} className="input" inputMode="numeric" value={f[k]} onChange={(x) => set(k, x.target.value.replace(/[\s,]/g, ""))} data-testid={`profile-${k}`} /></Field>
  );
  const boxes = (k: "categories" | "uses", label: string, options: Record<string, string>, hint?: string) => (
    <fieldset className="field" style={{ border: 0, padding: 0, margin: 0 }} data-invalid={e.shown[k] ? true : undefined}>
      <legend style={{ padding: 0 }}>{label}</legend>
      <div className="btn-row">
        {Object.entries(options).map(([v, l]) => (
          <label className="check-row" key={v}><input type="checkbox" checked={f[k].includes(v)} onChange={(x) => set(k, x.target.checked ? [...f[k], v] : f[k].filter((y) => y !== v))} data-testid={`profile-${k === "uses" ? "use" : "category"}-${v}`} /> <span>{l}</span></label>
        ))}
      </div>
      {e.shown[k] ? <span className="field-error">{e.shown[k]}</span> : hint ? <span className="small muted">{hint}</span> : null}
    </fieldset>
  );
  const lines = (k: Keys<string>, label: string, hint?: string) => (
    <Field id={`${id}-${k}`} label={label} hint={hint ?? "One in each line."} error={e.shown[k]}><textarea id={`${id}-${k}`} className="textarea" rows={3} value={f[k]} onChange={(x) => set(k, x.target.value)} data-testid={`profile-${k}`} /></Field>
  );
  const choice = (k: Keys<string>, label: string, options: Record<string, string>, hint?: string) => (
    <Field id={`${id}-${k}`} label={label} hint={hint} error={e.shown[k]}>
      <select id={`${id}-${k}`} className="select" value={f[k]} onChange={(x) => setF((o) => ({ ...o, [k]: x.target.value }))} data-testid={`profile-${k}`}>
        {Object.entries(options).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
      </select>
    </Field>
  );
  const today = new Date().toISOString().slice(0, 10);
  const range = (
    <>
      <div className="form-grid">
        {field("history_from", "Read from this day on", "For example ten years back.", "date", { max: today })}
        {f.rolling ? null : field("history_to", "Read up to this day", undefined, "date")}
      </div>
      <label className="check-row"><input type="checkbox" checked={f.rolling} onChange={(x) => set("rolling", x.target.checked)} data-testid="profile-rolling" /> <span>Up to today. The range grows by itself every day.</span></label>
    </>
  );
  return (
    <form className="stack" noValidate onSubmit={(x) => e.submit(x, () => onSave(f))} data-testid="profile-form">
      {/* a closed group: somebody who only reads sees the same fields, and none of them can be changed */}
      <fieldset disabled={!can || busy} className="stack" style={{ border: 0, padding: 0, margin: 0, minInlineSize: 0 }}>
        <legend className="sr-only">Settings</legend>
        {part === "company" ? (
          <>
            {lines("description", "What the company does", "Shown to the person who approves a source. No rule reads it.")}
            <div className="form-grid">
              {field("industry", "Industry", "A site that names it fits better.")}
              {lines("sub_industries", "Special fields", "Parts of the industry, one in each line.")}
              {lines("audience", "Audience", "Whom content is for, one in each line. It goes with every suggested subject.")}
              {field("website", "Website of the company", "It starts with https://", "url")}
              <Subject c={c} id={`${id}-node`} value={f.node_id} onChange={(v) => set("node_id", v)} />
              {lines("names", "How the company is written", "Every spelling, one in each line.")}
              {lines("domains", "Other own domains", "Only names such as example.com, one in each line.")}
              {lines("products", "Products and services")}
              {lines("people", "People who speak for it")}
              {lines("competitors", "Competitors")}
              {lines("regulators", "Authorities that matter")}
              {lines("topics", "Subjects to watch", "Also the words of your field, one in each line.")}
              {lines("leave_out", "Words to leave out", "A page that names one of them is not kept. One in each line.")}
              {lines("leave_out_domains", "Domains to leave out", "Never proposed, approved or read, with everything below them. An approved source there is paused when you save.")}
              {lines("languages", "Languages", "Short codes such as en or hi. Empty means every language.")}
              {lines("regions", "Countries and regions", "A site that names one fits better. One in each line.")}
            </div>
            {boxes("categories", "What is looked for", CATEGORY)}
            {boxes("uses", "What this research may do", USES, "What you switch off is refused by the server from the moment you save; open work of that kind is paused.")}
            {profile ? null : <><h3>How far back</h3>{range}</>}
          </>
        ) : null}
        {part === "range" ? (
          <>
            {range}
            <div className="form-grid">
              {choice("part", "Read it in parts", PART, "Small parts give a finer picture of what is missing.")}
              {choice("undated", "Pages that name no day", { keep: "Keep them, marked as without a day", leave_out: "Leave them out" }, "The day a page was found is never taken for the day it was published.")}
              {number("keep_text_days", "Keep the words of a page for this many days", "From 30 to 3,650. Afterwards the words are removed; approved statements and their quotes stay.")}
            </div>
          </>
        ) : null}
        {part === "schedule" ? (
          <div className="form-grid">
            {choice("frequency", "Look at approved sources again", FREQUENCY, "Only new or changed pages are read.")}
            {number("fresh_days", "A statement is good for this many days", "Afterwards it is out of date and no longer used until its page was read again.")}
          </div>
        ) : null}
        {part === "budgets" ? (
          <div className="form-grid">
            {number("pages_history", "Pages for one history", "The work stops there and says so.")}
            {number("pages_month", "Pages in one month", "All work of this company together.")}
            {number("pages_per_source", "Pages for each new source", "Whoever approves a source can set another number for it.")}
            {number("depth", "Links followed on a site", "From 0 to 5. Only used where a site has no list of its pages.")}
            <Field id={`${id}-money`} label="Credits in one month for reading by a model" hint="0 means never: then only the fixed rules read." error={e.shown.money}>
              <CreditsInput id={`${id}-money`} value={f.money} onChange={(v) => set("money", v)} data-testid="profile-money" />
            </Field>
          </div>
        ) : null}
      </fieldset>
      <SaveRow can={can} busy={busy} wrong={e.wrong} label="Save" testId="profile-save" />
    </form>
  );
}

/** The part of the library the facts belong to. The operator decides which ones a client may use. */
function Subject({ c, id, value, onChange }: { c: Ctx; id: string; value: string; onChange: (v: string) => void }) {
  const s = useSandbox<ClientTaxonomy>(c.mode, useCallback(() => clientKnowledgeApi.taxonomy(c.tenant), [c.tenant]));
  const open = s.state.data?.nodes.filter((n) => n.effective_status === "active") ?? [];
  const hint = s.state.status === "error" ? "The subject areas could not be read. The saved one stays." : s.state.data && !open.length ? "The operator has not opened a subject area for this client yet. A source can be approved only after one is chosen." : "Approved statements are filed there. Needed before a source is approved.";
  return (
    <Field id={id} label="Subject area" hint={hint}>
      <select id={id} className="select" value={value} onChange={(e) => onChange(e.target.value)} data-testid="profile-node">
        <option value="">Not chosen yet</option>
        {value && !open.some((n) => n.node_id === value) ? <option value={value}>The saved one</option> : null}
        {open.map((n) => <option key={n.node_id} value={n.node_id}>{n.path_label}</option>)}
      </select>
    </Field>
  );
}

export function Configuration({ c }: { c: Ctx }) {
  return (
    <ProfileCard c={c} part="company" title="The company" note="These words decide which pages and sentences count."
      more={(d) => d.versions.length ? (
        <Section title="Earlier versions" note="Every saved change stays readable.">
          <DataTable caption="Versions of the profile" rows={d.versions} rowKey={(v) => String(v.version)} none={null} testId="versions" columns={[
            { id: "v", head: "Version", cell: (v) => v.version }, { id: "when", head: "Saved", cell: (v) => formatUtc(v.created_at) }, { id: "who", head: "By", cell: (v) => v.created_by },
            { id: "range", head: "Range", cell: (v) => `${dateText(v.history_from)} to ${v.history_to ? dateText(v.history_to) : "today"}` },
            { id: "changed", head: "Changed", cell: (v) => (v.changed.length ? v.changed.map(fieldText).join(", ") : v.version === 1 ? "first version" : "nothing") },
          ]} />
        </Section>
      ) : null} />
  );
}

export function Range({ c }: { c: Ctx }) {
  return (
    <ProfileCard c={c} part="range" title="The range" note="It counts for every new work. What was read already stays."
      more={(d) => d.profile ? (
        <Section title="What that means today" testId="range-now">
          <div className="card-body">
            <dl className="kv">
              <Kv label="From" value={dateText(d.profile.range.from)} />
              <Kv label="To" value={`${dateText(d.profile.range.to)}${d.profile.range.moves_along ? ", and it moves along" : ""}`} />
              <Kv label="Parts" value={`${d.profile.range.parts}, ${PART[d.profile.part].toLowerCase()}`} testId="range-parts" />
            </dl>
            <p style={{ marginBottom: 0 }}><Link href={pathOf("backfill")}>Read this history</Link></p>
          </div>
        </Section>
      ) : null} />
  );
}

export function Schedule({ c }: { c: Ctx }) {
  return (
    <ProfileCard c={c} part="schedule" title="How often" more={(d, again) => (d.profile ? <Clock c={c} p={d.profile} can={d.may_change} again={again} /> : null)} />
  );
}

const STATE = { active: ["Active", "running"], paused: ["Paused", "paused"], archived: ["Archived", "archived"] } as const;

function Clock({ c, p, can, again }: { c: Ctx; p: CiProfile; can: boolean; again: () => void }) {
  const a = useDo(again, c.refresh);
  const [ask, setAsk] = useState<CiProfile["status"] | null>(null);
  const [word, tone] = STATE[p.status];
  const look = () => a.go(async () => {
    const j = await c.api.start({ kind: "refresh" });
    return `${jobText(j.kind)} has started with ${plural(j.parts_total, "part", "parts")}.`;
  });
  return (
    <Section title="State" testId="schedule-state" right={<StateTag state={tone}>{word}</StateTag>}>
      <div className="card-body stack">
        <dl className="kv">
          <Kv label="Last look" value={p.last_refresh_at ? formatUtc(p.last_refresh_at) : null} />
          <Kv label="Next look" value={p.next_refresh_at ? formatUtc(p.next_refresh_at) : p.frequency === "manual" ? "none is planned" : null} testId="schedule-next" />
        </dl>
        {can ? (
          <div className="btn-row">
            <button type="button" className="btn btn-primary" disabled={a.busy || p.status !== "active"} onClick={() => void look()} data-testid="schedule-now">Look now</button>
            {p.status === "active" ? <button type="button" className="btn" disabled={a.busy} onClick={() => setAsk("paused")} data-testid="schedule-pause">Pause the research</button> : <button type="button" className="btn btn-success" disabled={a.busy} onClick={() => setAsk("active")} data-testid="schedule-active">Go on with it</button>}
            {p.status === "archived" ? null : <button type="button" className="btn btn-danger" disabled={a.busy} onClick={() => setAsk("archived")} data-testid="schedule-archive">Archive it</button>}
          </div>
        ) : null}
        <Muted>Follow the work under <Link href={pathOf("progress")}>Live Collection Progress</Link>.</Muted>
        <Outcome a={a} testId="schedule" />
      </div>
      {ask ? (
        <ReasonDialog title={ask === "active" ? "Go on with the research?" : ask === "paused" ? "Pause the research?" : "Archive the research?"} confirmLabel={ask === "active" ? "Go on" : ask === "paused" ? "Pause" : "Archive"} tone={ask === "archived" ? "danger" : "primary"} busy={a.busy} testId="schedule-dialog"
          onCancel={() => setAsk(null)} onConfirm={(reason) => void a.go(async () => { await c.api.setStatus(ask, reason); return ask === "active" ? "The research goes on." : ask === "paused" ? "The research is paused." : "The research is archived."; }).then(() => setAsk(null))}>
          <p>{ask === "active" ? "New work can start again." : "No new work starts. What is known stays, and approved statements can still be used."}</p>
        </ReasonDialog>
      ) : null}
    </Section>
  );
}

export function Budgets({ c }: { c: Ctx }) {
  const s = c.status;
  return (
    <>
      <Section title="Used this month" testId="budget-used">
        <div className="card-body stack">
          <p style={{ margin: 0 }}><strong>{s.pages_this_month.toLocaleString("en")}</strong> {s.pages_month === null ? "pages. The limit is not reported." : `of ${s.pages_month.toLocaleString("en")} pages`}</p>
          {s.pages_month ? <progress className="co-progress" max={s.pages_month} value={Math.min(s.pages_this_month, s.pages_month)} aria-label="Pages used this month" /> : null}
          <Muted>Reading pages costs no credits. It is limited so that no site is asked too often.</Muted>
        </div>
      </Section>
      <ModelMoney c={c} />
      <ProfileCard c={c} part="budgets" title="Limits" />
    </>
  );
}

/** What a model read for this company, what it cost, and what it may still cost. Pages are chosen in the library. */
function ModelMoney({ c }: { c: Ctx }) {
  const s = useSandbox<CiModel>(c.mode, useCallback(() => c.api.model(), [c.api]));
  const a = useDo(s.refresh, c.refresh);
  const [stop, setStop] = useState<CiModelOrder | null>(null);
  return (
    <Section title="Reading by a model" note="A model only proposes statements. A person still decides about each one." testId="model-money">
      <SectionGate state={s.state} retry={s.retry} what="The orders" testId="model-state">
        {(d) => (
          <>
            <div className="card-body stack">
              {d.simulated ? <Notice><span data-testid="model-simulated">Here a stand-in answers instead of a model. Nothing is paid.</span></Notice> : null}
              {d.closed_because ? <Notice tone="warn">{sentence(d.closed_because)}</Notice> : null}
              <dl className="kv">
                <Kv label="Used this month" value={microcredits(d.used_microcredits)} />
                <Kv label="Limit for one month" value={microcredits(d.month_microcredits)} />
                <Kv label="Pages a model may read" value={d.readable_pages} />
                <Kv label="Estimated cost of one page" value={d.average_page_microcredits === null ? "not known until a model has read a first page" : `about ${microcredits(d.average_page_microcredits)}, measured on this company's own pages`} testId="model-average" />
              </dl>
              <Muted><Link href={pathOf("library")}>Choose pages in the library</Link></Muted>
              <Outcome a={a} testId="model" />
            </div>
            <DataTable caption="Orders for a model" rows={d.orders} rowKey={(o) => o.order_id} testId="model-orders" none={<EmptyState title="No model has read anything here" />} columns={[
              { id: "when", head: "Asked", cell: (o) => formatUtc(o.created_at) }, { id: "who", head: "By", cell: (o) => o.ordered_by },
              { id: "state", head: "State", cell: (o) => { const [w, t] = orderState(o.state); return <><StateTag state={t}>{w}</StateTag>{o.why ? <span className="small muted"> {sentence(o.why)}</span> : null}</>; } },
              { id: "pages", head: "Pages", num: true, cell: (o) => `${o.pages_done} of ${o.pages}` }, { id: "st", head: "Statements", num: true, cell: (o) => o.statements },
              { id: "cost", head: "Cost", num: true, cell: (o) => (o.real ? `${microcredits(o.spent_microcredits)} of ${microcredits(o.max_microcredits)}` : "nothing, a stand-in") },
              { id: "act", head: "Action", cell: (o) => (d.may_change && !o.finished_at ? <button type="button" className="btn btn-sm" disabled={a.busy} onClick={() => setStop(o)}>Cancel</button> : "none") },
            ]} />
          </>
        )}
      </SectionGate>
      {stop ? (
        <ReasonDialog title="Cancel this order?" confirmLabel="Cancel the order" tone="danger" busy={a.busy} onCancel={() => setStop(null)} testId="model-cancel"
          onConfirm={(reason) => void a.go(async () => { await c.api.cancelModel(stop.order_id, reason); return "The order is cancelled."; }).then(() => setStop(null))}>
          <p>Asked {at(stop.created_at)}. {plural(stop.pages_done, "page was", "pages were")} read. What was found stays in the review queue.</p>
        </ReasonDialog>
      ) : null}
    </Section>
  );
}
