"use client";

/**
 * /intelligence/competitors (Mission 45): what a brand's people see at its competitors. What was seen (with its evidence)
 * and what somebody concludes from it stand apart, always. Nothing is fetched and nothing is imitated: the study turns the
 * conclusions into own steps, and another person approves it before any agent reads it.
 */
import Link from "next/link";
import { useCallback, useId, useState, type ReactNode } from "react";
import type { CompetitorAddresses, CompetitorBook, LibraryEntries, Rival, RivalIn, RivalNote, RivalNoteIn } from "../../contracts/generated";
import { ldKey } from "../../lib/category-intel";
import { formatUtc } from "../../lib/format";
import { ENTRY_STATE, bookApi, libraryApi } from "../../lib/library-client";
import type { ApiMode } from "../../lib/mode";
import { dateText } from "../../lib/studio-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, ReasonDialog, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { SyntheticLabel } from "../SyntheticLabel";
import { StateTag } from "../ui/kit";
import { EmptyState, Notice } from "../ui/primitives";
import { KnowledgePage, OnlyReads, type KnowledgePlace } from "./knowledge-place";

const SURE = { low: "not very sure", medium: "fairly sure", high: "sure" } as const;
const SITES: [keyof CompetitorAddresses, string][] = [["website", "Website"], ["youtube", "YouTube"], ["instagram", "Instagram"], ["telegram", "Telegram"], ["whatsapp", "WhatsApp"]];
const STATUS = { active: "In view", monitoring: "Seldom looked at", archived: "Put away" } as const;
type Change = (fn: () => Promise<CompetitorBook>, said: string, after?: () => void) => void;

export function CompetitorsView({ mode }: { mode: ApiMode }) {
  return (
    <KnowledgePage mode={mode} area="client" testId="competitors" title="Competitors" subtitle="Write down what you see at others, with the evidence, and separately what you conclude. The result is a list of own steps, never a copy of others.">
      {(place) =>
        place.owner && place.brandId ? (
          <Book key={`${place.owner}:${place.brandId}`} mode={mode} place={place} tenant={place.owner} brand={place.brandId} />
        ) : (
          <EmptyState icon="users" title="Choose a brand above." testId="competitors-no-brand">
            Competitors belong to one brand.
          </EmptyState>
        )
      }
    </KnowledgePage>
  );
}

function Book({ mode, place, tenant, brand }: { mode: ApiMode; place: KnowledgePlace; tenant: string; brand: string }) {
  const load = useCallback(() => bookApi(tenant, brand).read(), [tenant, brand]);
  const book = useSandbox<CompetitorBook>(mode, load);
  const [open, setOpen] = useState<string | null>(null);
  const [form, setForm] = useState<"new" | "edit" | null>(null);
  const a = useAction();
  const api = bookApi(tenant, brand);
  const change: Change = (fn, said, after) =>
    void a.run(async () => {
      await fn();
      after?.();
      book.refresh();
      return said;
    });
  return (
    <div className="stack section">
      <SectionGate state={book.state} retry={book.retry} what="the competitors" testId="competitors-state" rows={3}>
        {(d) => {
          const r = d.competitors.find((c) => c.competitor_id === open) ?? null;
          return (
            <>
              {!d.may_change ? <OnlyReads mode={mode}>You can read this. Changing it is for the administrator of the client and the editor of the brand.</OnlyReads> : null}
              <section className="card" aria-labelledby="rivals-h">
                <div className="card-head">
                  <h2 id="rivals-h">Whom we watch</h2>
                  {d.may_change ? (
                    <button type="button" className="btn btn-sm btn-primary" aria-expanded={form === "new"} onClick={() => setForm(form === "new" ? null : "new")} data-testid="rival-new">
                      {form === "new" ? "Close" : "Add a competitor"}
                    </button>
                  ) : null}
                </div>
                {form === "new" ? (
                  <div className="card-body">
                    <RivalForm busy={a.busy} onSave={(b) => change(() => api.add(b, ldKey("rival")), `${b.name} is stored.`, () => setForm(null))} />
                  </div>
                ) : null}
                {a.done || a.error ? (
                  <div className="card-body">
                    <ActionStatus a={a} testId="competitors-action" />
                  </div>
                ) : null}
                {d.competitors.length === 0 ? (
                  <div className="card-body">
                    <EmptyState icon="users" title="No competitor yet." testId="competitors-empty">
                      Add one with its public addresses. Nothing is read from there: the addresses are links for you.
                    </EmptyState>
                  </div>
                ) : (
                  <ul className="list" data-testid="rivals">
                    {d.competitors.map((c) => (
                      <li key={c.competitor_id} className="list-row" data-testid="rival">
                        <div className="grow">
                          <button type="button" className="link-btn" aria-expanded={open === c.competitor_id} onClick={() => (setOpen(open === c.competitor_id ? null : c.competitor_id), setForm(null))} data-testid="rival-open">
                            {c.name}
                          </button>
                          <div className="small muted">
                            {c.observed} seen, {c.concluded} concluded{c.last_observed_on ? `, last looked at on ${dateText(c.last_observed_on)}` : ""}
                          </div>
                        </div>
                        <StateTag state={c.status === "active" ? "observed" : c.status === "archived" ? "archived" : "off"}>{STATUS[c.status]}</StateTag>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
              {r ? (
                <One key={r.competitor_id} mode={mode} place={place} d={d} r={r} busy={a.busy} editing={form === "edit"} onEdit={() => setForm(form === "edit" ? null : "edit")} change={change} api={api} brand={brand} />
              ) : null}
              {d.competitors.length ? <Study d={d} busy={a.busy} onHandOver={() => void a.run(async () => {
                const f = await api.study(ldKey("study"));
                book.refresh();
                return f.already_there ? "The library has exactly this study already." : "Stored in the library. Agents read it as soon as another person approved it.";
              })} /> : null}
            </>
          );
        }}
      </SectionGate>
    </div>
  );
}

function One({ mode, place, d, r, busy, editing, onEdit, change, api, brand }: { mode: ApiMode; place: KnowledgePlace; d: CompetitorBook; r: Rival; busy: boolean; editing: boolean; onEdit: () => void; change: Change; api: ReturnType<typeof bookApi>; brand: string }) {
  const [adding, setAdding] = useState<"observed" | "concluded" | null>(null);
  const [taking, setTaking] = useState<RivalNote | null>(null);
  const mine = d.notes.filter((n) => n.competitor_id === r.competitor_id);
  const seen = mine.filter((n) => n.kind === "observed");
  const good = seen.filter((n) => n.holds);
  const addresses = SITES.filter(([k]) => r.addresses[k]);
  const column = (kind: "observed" | "concluded", title: string, none: string, blocked: string | null) => {
    const notes = mine.filter((n) => n.kind === kind);
    return (
      <section className="card" aria-label={title} data-testid={`notes-${kind}`}>
        <div className="card-head">
          <h3>{title}</h3>
          {d.may_change ? (
            <button type="button" className="btn btn-sm" disabled={!!blocked} title={blocked ?? undefined} aria-expanded={adding === kind} onClick={() => setAdding(adding === kind ? null : kind)} data-testid={`note-new-${kind}`}>
              {adding === kind ? "Close" : "Add"}
            </button>
          ) : null}
        </div>
        <div className="card-body stack">
          {blocked && d.may_change ? <p className="small muted">{blocked}</p> : null}
          {adding === kind ? (
            <NoteForm mode={mode} place={place} brand={brand} kind={kind} aspects={d.aspects} seen={good} busy={busy} onSave={(b) => change(() => api.note({ ...b, competitor_id: r.competitor_id }, ldKey("note")), "Stored.", () => setAdding(null))} />
          ) : null}
          {notes.length === 0 ? (
            <p className="muted small">{none}</p>
          ) : (
            <ul className="stack" style={{ listStyle: "none", padding: 0, margin: 0 }}>
              {notes.map((n) => (
                <li key={n.note_id} data-testid="note" data-holds={n.holds} style={n.holds ? undefined : { opacity: 0.7 }}>
                  <div className="small muted">
                    {d.aspects[n.aspect] ?? n.aspect}
                    {n.observed_on ? ` · seen on ${dateText(n.observed_on)}` : ""}
                    {n.certainty ? ` · ${SURE[n.certainty]}` : ""} {n.synthetic ? <SyntheticLabel /> : null}
                  </div>
                  <div style={{ whiteSpace: "pre-wrap" }}>{n.body}</div>
                  {n.metric ? (
                    <div className="small">
                      {n.metric}: <strong>{n.metric_value?.toLocaleString("en")}</strong>
                    </div>
                  ) : null}
                  <div className="small">
                    {n.evidence_url ? (
                      <a href={n.evidence_url} target="_blank" rel="noreferrer noopener">
                        Look at it
                      </a>
                    ) : null}
                    {n.entry_id ? <Link href={`/intelligence/library?entry=${n.entry_id}`}>{n.entry_title ?? "Entry in the library"}</Link> : null}
                    {n.kind === "concluded" ? <span className="muted">Rests on: {(n.based_on ?? []).map((x) => seen.find((s) => s.note_id === x)?.body.slice(0, 80) ?? "a note that is gone").join("; ")}</span> : null}
                  </div>
                  {n.status === "withdrawn" ? (
                    <div className="small muted">
                      Withdrawn by {n.withdrawn_by}: {n.withdrawn_reason}
                    </div>
                  ) : !n.holds ? (
                    <div className="small muted">{n.kind === "concluded" ? "Does not count any more: every observation under it was withdrawn." : "Does not count any more: its evidence was deleted."}</div>
                  ) : null}
                  <div className="small muted">
                    {n.created_by}, {formatUtc(n.created_at)}
                    {d.may_change && n.status === "active" ? (
                      <>
                        {" · "}
                        <button type="button" className="link-btn" onClick={() => setTaking(n)} data-testid="note-withdraw">
                          Withdraw
                        </button>
                      </>
                    ) : null}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>
    );
  };
  return (
    <section className="stack" aria-labelledby="rival-h" data-testid="rival-detail">
      <div className="card">
        <div className="card-head">
          <h2 id="rival-h">{r.name}</h2>
          {d.may_change ? (
            <button type="button" className="btn btn-sm" aria-expanded={editing} onClick={onEdit} data-testid="rival-edit">
              {editing ? "Close" : "Change"}
            </button>
          ) : null}
        </div>
        <div className="card-body stack">
          {editing ? (
            <RivalForm was={r} busy={busy} onSave={(b) => change(() => api.edit(r.competitor_id, b), "Saved.", onEdit)} />
          ) : (
            <>
              <p>{r.description ?? <span className="muted">No description.</span>}</p>
              <p className="row small" data-testid="rival-addresses">
                {addresses.length ? (
                  addresses.map(([k, label]) => (
                    <a key={k} href={r.addresses[k]!} target="_blank" rel="noreferrer noopener">
                      {label}
                    </a>
                  ))
                ) : (
                  <span className="muted">No address yet.</span>
                )}
              </p>
            </>
          )}
        </div>
      </div>
      <div className="grid grid-2">
        {column("observed", "Seen", "Nothing written down yet. Start with one thing you saw, on which day, and where.", null)}
        {column("concluded", "Concluded", "Nothing concluded yet.", good.length ? null : "First write down what you saw. A conclusion names what it rests on.")}
      </div>
      {taking ? (
        <ReasonDialog title="Withdraw this note?" confirmLabel="Withdraw" tone="danger" busy={busy} testId="note-withdraw-dialog" onCancel={() => setTaking(null)} onConfirm={(why) => change(() => api.withdraw(taking.note_id, why, ldKey("withdraw")), "Withdrawn.", () => setTaking(null))}>
          <p>{taking.kind === "observed" ? "It stays visible with your reason. Conclusions that rest only on it do not count any more." : "It stays visible with your reason, and no step is drawn from it any more."}</p>
        </ReasonDialog>
      ) : null}
    </section>
  );
}

function RivalForm({ was, busy, onSave }: { was?: Rival; busy: boolean; onSave: (b: RivalIn) => void }) {
  const id = useId();
  const [name, setName] = useState(was?.name ?? "");
  const [text, setText] = useState(was?.description ?? "");
  const [status, setStatus] = useState<Rival["status"]>(was?.status ?? "active");
  const [at, setAt] = useState<Record<string, string>>(() => Object.fromEntries(SITES.map(([k]) => [k, was?.addresses[k] ?? ""])));
  return (
    <form
      className="stack"
      data-testid="rival-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (name.trim()) onSave({ name: name.trim(), description: text.trim() || null, status, addresses: Object.fromEntries(SITES.map(([k]) => [k, at[k].trim() || null])) });
      }}
    >
      <div className="form-grid">
        <div className="field">
          <label htmlFor={`${id}-n`}>Name</label>
          <input id={`${id}-n`} className="input" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} data-testid="rival-name" />
        </div>
        <div className="field">
          <label htmlFor={`${id}-s`}>How closely</label>
          <select id={`${id}-s`} className="select" value={status} onChange={(e) => setStatus(e.target.value as Rival["status"])} data-testid="rival-status">
            {Object.entries(STATUS).map(([k, t]) => (
              <option key={k} value={k}>
                {t}
              </option>
            ))}
          </select>
        </div>
        <div className="field span-2">
          <label htmlFor={`${id}-t`}>Who they are</label>
          <textarea id={`${id}-t`} className="textarea" rows={2} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} />
        </div>
        {SITES.map(([k, label]) => (
          <div className="field" key={k}>
            <label htmlFor={`${id}-${k}`}>{label} (optional)</label>
            <input id={`${id}-${k}`} className="input" type="url" placeholder="https://" maxLength={2048} value={at[k]} onChange={(e) => setAt({ ...at, [k]: e.target.value })} data-testid={`rival-${k}`} />
          </div>
        ))}
      </div>
      <div>
        <button type="submit" className="btn btn-primary" disabled={busy || !name.trim()} data-testid="rival-save">
          Save
        </button>
      </div>
    </form>
  );
}

function NoteForm({ mode, place, brand, kind, aspects, seen, busy, onSave }: { mode: ApiMode; place: KnowledgePlace; brand: string; kind: "observed" | "concluded"; aspects: Record<string, string>; seen: RivalNote[]; busy: boolean; onSave: (b: Omit<RivalNoteIn, "competitor_id">) => void }) {
  const id = useId();
  const today = new Date().toISOString().slice(0, 10);
  const [f, setF] = useState({ aspect: kind === "observed" ? "themes" : "gaps", body: "", url: "", entry: "", on: today, metric: "", value: "", sure: "medium", on_: [] as string[] });
  const load = useCallback(async () => (kind === "observed" ? await libraryApi(place.owner).list({ state: "in_use", limit: 100 }) : null), [kind, place.owner]);
  const lib = useSandbox<LibraryEntries | null>(mode, load);
  const entries = lib.state.data?.entries.filter((e) => !e.brand_id || e.brand_id === brand) ?? [];
  const obs = kind === "observed";
  const half = !!f.metric.trim() !== !!f.value.trim() || (!!f.value.trim() && !(Number(f.value) >= 0));
  const missing = [
    f.body.trim().length < 3 && (obs ? "what you saw" : "what you conclude"),
    obs && !f.url.trim() && !f.entry && "the evidence: an address or an entry of the library",
    obs && !f.on && "the day",
    obs && half && "for a measured value its name and a number",
    !obs && !f.on_.length && "what it rests on",
  ].filter(Boolean);
  const field = (key: string, label: string, input: ReactNode, wide = false) => (
    <div className={`field${wide ? " span-2" : ""}`}>
      <label htmlFor={`${id}-${key}`}>{label}</label>
      {input}
    </div>
  );
  return (
    <form
      className="stack"
      data-testid="note-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (missing.length) return;
        const common = { kind, aspect: f.aspect as RivalNoteIn["aspect"], body: f.body.trim() };
        onSave(obs ? { ...common, evidence_url: f.url.trim() || null, entry_id: f.entry || null, observed_on: f.on, metric: f.metric.trim() || null, metric_value: f.value.trim() ? Number(f.value) : null } : { ...common, based_on: f.on_, certainty: f.sure as "low" });
      }}
    >
      <div className="form-grid">
        {field("a", "About", (
          <select id={`${id}-a`} className="select" value={f.aspect} onChange={(e) => setF({ ...f, aspect: e.target.value })} data-testid="note-aspect">
            {Object.entries(aspects).map(([k, t]) => (
              <option key={k} value={k}>
                {t}
              </option>
            ))}
          </select>
        ))}
        {obs
          ? field("o", "Seen on", <input id={`${id}-o`} type="date" className="input" max={today} value={f.on} onChange={(e) => setF({ ...f, on: e.target.value })} data-testid="note-on" />)
          : field("s", "How sure are you?", (
              <select id={`${id}-s`} className="select" value={f.sure} onChange={(e) => setF({ ...f, sure: e.target.value })} data-testid="note-sure">
                <option value="low">Not very sure</option>
                <option value="medium">Fairly sure</option>
                <option value="high">Sure</option>
              </select>
            ))}
        {field("b", obs ? "What did you see?" : "What do you conclude?", <textarea id={`${id}-b`} className="textarea" rows={3} maxLength={2000} value={f.body} placeholder={obs ? "Only what anybody could see there, in your own words." : undefined} onChange={(e) => setF({ ...f, body: e.target.value })} data-testid="note-body" />, true)}
        {obs ? (
          <>
            {field("u", "Address where it can be seen", <input id={`${id}-u`} className="input" type="url" placeholder="https://" maxLength={2048} value={f.url} onChange={(e) => setF({ ...f, url: e.target.value })} data-testid="note-url" />)}
            {field("e", "Or an entry of the library, e.g. a picture", (
              <select id={`${id}-e`} className="select" value={f.entry} onChange={(e) => setF({ ...f, entry: e.target.value })} data-testid="note-entry">
                <option value="">{lib.state.status === "ok" && !entries.length ? "The library has none" : "None"}</option>
                {entries.map((e) => (
                  <option key={e.entry_id} value={e.entry_id}>
                    {e.title}
                  </option>
                ))}
              </select>
            ))}
            {field("m", "Something counted (optional)", <input id={`${id}-m`} className="input" maxLength={80} placeholder="e.g. videos in a week" value={f.metric} onChange={(e) => setF({ ...f, metric: e.target.value })} data-testid="note-metric" />)}
            {field("v", "Its number", <input id={`${id}-v`} className="input" inputMode="decimal" value={f.value} onChange={(e) => setF({ ...f, value: e.target.value })} data-testid="note-value" />)}
          </>
        ) : (
          <fieldset className="span-2" style={{ border: 0, padding: 0, margin: 0 }}>
            <legend className="small">It rests on</legend>
            {seen.slice(0, 40).map((n) => (
              <label key={n.note_id} className="check-row">
                <input type="checkbox" checked={f.on_.includes(n.note_id)} onChange={(e) => setF({ ...f, on_: e.target.checked ? [...f.on_, n.note_id] : f.on_.filter((x) => x !== n.note_id) })} data-testid="note-based" />
                <span>{n.body.slice(0, 140)}</span>
              </label>
            ))}
          </fieldset>
        )}
      </div>
      {missing.length ? (
        <p className="small muted" data-testid="note-missing">
          Still needed: {missing.join(", ")}.
        </p>
      ) : null}
      <div>
        <button type="submit" className="btn btn-primary btn-sm" disabled={busy || missing.length > 0} data-testid="note-save">
          Store
        </button>
      </div>
    </form>
  );
}

function Study({ d, busy, onHandOver }: { d: CompetitorBook; busy: boolean; onHandOver: () => void }) {
  const s = d.study;
  const note = (id: string) => d.notes.find((n) => n.note_id === id)?.body.slice(0, 120);
  const state = s.entry_state as keyof typeof ENTRY_STATE | null | undefined;
  return (
    <section className="card" aria-labelledby="study-h" data-testid="study">
      <div className="card-head">
        <div>
          <h2 id="study-h">What follows for us</h2>
          <p className="small muted">Put together from the notes above by fixed rules. No AI service is used, nothing is guessed.</p>
        </div>
        {d.may_change ? (
          <button type="button" className="btn btn-primary btn-sm" disabled={busy || !s.enough} onClick={onHandOver} data-testid="study-hand-over">
            {s.entry_id ? "Store as a new version" : "Hand over to the agents"}
          </button>
        ) : null}
      </div>
      <div className="card-body stack">
        {!s.enough ? <p data-testid="study-not-yet">{s.reason}</p> : null}
        {s.steps.length ? (
          <ol className="stack" data-testid="study-steps">
            {s.steps.map((x) => (
              <li key={x.text}>
                <strong>{x.text}</strong>
                <div className="small muted">
                  {x.why} The author is {SURE[x.certainty]}.
                </div>
                <div className="small muted">Evidence: {x.evidence.map(note).join("; ")}</div>
              </li>
            ))}
          </ol>
        ) : null}
        {s.patterns.length ? (
          <div data-testid="study-patterns">
            <h3>Seen at several of them</h3>
            <ul className="small">
              {s.patterns.map((x) => (
                <li key={x.aspect}>
                  {d.aspects[x.aspect]}: {x.competitors.join(", ")} ({x.observations} notes)
                </li>
              ))}
            </ul>
          </div>
        ) : null}
        {s.not_seen.length ? <p className="small muted">Nobody has looked at yet: {s.not_seen.join(", ").toLowerCase()}.</p> : null}
        {s.entry_id ? (
          <p className="small" data-testid="study-entry">
            In the library: <Link href={`/intelligence/library?entry=${s.entry_id}`}>{state === "in_use" ? "approved and in use" : state && state in ENTRY_STATE ? `${ENTRY_STATE[state][0].toLowerCase()}, another person approves it there` : "open it"}</Link>.
          </p>
        ) : null}
      </div>
    </section>
  );
}
