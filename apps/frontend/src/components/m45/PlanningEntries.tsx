"use client";

/** Mission 45, content calendar: events over several years, search words and seasons. One person writes, another one approves. */
import { useCallback, useId, useState } from "react";
import type { PlanningEntry, PlanningList } from "../../contracts/generated";
import { ldKey } from "../../lib/category-intel";
import { formatUtc } from "../../lib/format";
import { EMPTY_PLAN, MONTHS, PLAN_KIND, PLAN_STATE, WORD_INTENT, WORD_PLACE, planSays, planningApi, planningBody, planningErrors, type PlanKind, type PlanningForm, type WordIntent, type WordPlace } from "../../lib/planning";
import { useSandbox } from "../../lib/use-sandbox";
import { FormErrors, usePropertyLimit, WHOLE_BRAND } from "../forms/shared";
import { ReasonDialog, RoleNote, useAction } from "../m37/common";
import { LdStatus, ToneBadge } from "../m41ld/common";
import { EmptyState } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";

type Decision = "approved" | "rejected" | "withdrawn";
const ASK: Record<Decision, { button: string; title: string; explain: string; done: string; tone: "success" | "danger" }> = {
  approved: { button: "Approve", title: "Approve this entry", explain: "Check the source first. From then on the choice of subjects uses it.", done: "Approved. The next choice of a subject uses it.", tone: "success" },
  rejected: { button: "Refuse", title: "Refuse this entry", explain: "Nothing uses it. The entry stays in the list with your note.", done: "Refused. Nothing uses it.", tone: "danger" },
  withdrawn: { button: "Withdraw", title: "Withdraw this entry", explain: "From the next choice on nothing uses it. To correct an entry, withdraw it and write it anew.", done: "Withdrawn. Nothing uses it any more.", tone: "danger" },
};
const SHOWN = 8;

export function PlanningEntries({ tenant, brand }: { tenant: string | null; brand: string }) {
  const id = useId();
  const load = useCallback(() => planningApi.list({ tenant_id: tenant, brand_id: brand }), [tenant, brand]);
  const list = useSandbox<PlanningList>("connected-sandbox", load);
  const a = useAction();
  const [open, setOpen] = useState(false);
  const [all, setAll] = useState(false);
  const [ask, setAsk] = useState<{ e: PlanningEntry; what: Decision } | null>(null);
  const of = { tenant_id: tenant, brand_id: brand };
  const limit = usePropertyLimit("connected-sandbox", WHOLE_BRAND);
  if (list.state.error?.status === 403) return null; // the planning of the team; a client has no use for this part
  const d = list.state.data && limit ? { ...list.state.data, can_write: false, can_approve: false } : list.state.data;
  const items = d?.items ?? [];
  const current = items.filter((e) => e.state === "waiting" || e.state === "approved");
  const shown = all ? items : current.slice(0, SHOWN);
  const blocked = d && !d.can_write ? "Writing an entry needs an editor or a publisher." : undefined;
  const why = limit ?? blocked;
  return (
    <section className="card" aria-labelledby={`${id}-h`} data-testid="planning">
      <div className="card-head">
        <div>
          <h2 id={`${id}-h`}>Events, search words and seasons</h2>
          <p>What the choice of subjects may count on. Each entry names its source, and a second person approves it before anything uses it.</p>
        </div>
        <button type="button" className="btn btn-sm" aria-expanded={open} disabled={!d?.can_write} title={why} onClick={() => setOpen((v) => !v)} data-testid="planning-new">
          {open ? "Close" : "Add an entry"}
        </button>
      </div>
      <div className="card-body stack">
        <RoleNote reason={limit} testId="planning-limit" />
        <LdStatus a={a} testId="planning" />
        {blocked ? <p className="small muted" style={{ margin: 0 }}>{blocked}</p> : null}
        {open ? (
          <EntryForm
            busy={a.busy}
            onSubmit={async (f) => {
              const ok = await a.run(async () => {
                await planningApi.add(planningBody(of, f), ldKey("planning"));
                list.refresh();
                return "Stored. Another person approves it before anything uses it.";
              });
              if (ok) setOpen(false);
            }}
            onFigures={async (f) => {
              const ok = await a.run(async () => {
                const e = await planningApi.fromFigures({ ...of, title: f.title.trim(), language: f.language }, ldKey("planning-figures"));
                list.refresh();
                return `Worked out from the figures: ${planSays(e)}. A person confirms it before anything uses it.`;
              });
              if (ok) setOpen(false);
            }}
          />
        ) : null}
        <ResourceGate resources={[list]} header={null} loadingLabel="Loading the entries…" rows={1}>
          {() => (
            <>
              {shown.length === 0 ? (
                open ? null : <EmptyState icon="calendar" title="No entry in use." testId="planning-empty">Without one, subjects are chosen from knowledge and results alone, and whether a subject has a season reads “not known”.</EmptyState>
              ) : (
                <div className="table-wrap">
                  <table>
                    <caption className="sr-only">Events, search words and seasons of this brand</caption>
                    <thead>
                      <tr>
                        <th scope="col">Entry</th>
                        <th scope="col">Source</th>
                        <th scope="col">State</th>
                        <th scope="col">
                          <span className="sr-only">Actions</span>
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {shown.map((e) => (
                        <Row key={e.entry_id} e={e} d={d as PlanningList} busy={a.busy} onAsk={(what) => setAsk({ e, what })} />
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              {items.length > shown.length || all ? (
                <button type="button" className="btn btn-sm btn-ghost" onClick={() => setAll((v) => !v)} data-testid="planning-all">
                  {all ? "Only entries in use or waiting" : `Show all ${items.length} entries, also refused and withdrawn ones`}
                </button>
              ) : null}
            </>
          )}
        </ResourceGate>
      </div>
      {ask ? (
        <ReasonDialog
          title={ASK[ask.what].title}
          confirmLabel={ASK[ask.what].button}
          tone={ASK[ask.what].tone}
          busy={a.busy}
          reasonLabel="Your note (kept with the entry)"
          testId="planning-dialog"
          onCancel={() => setAsk(null)}
          onConfirm={(note) => {
            const { e, what } = ask;
            setAsk(null);
            a.run(async () => {
              await planningApi.decide(e.entry_id, { ...of, decision: what, note }, ldKey("planning-decision"));
              list.refresh();
              return ASK[what].done;
            });
          }}
        >
          <p>
            <strong>{ask.e.title}</strong>. {planSays(ask.e)}. Source: {ask.e.source}
          </p>
          <p>{ASK[ask.what].explain}</p>
        </ReasonDialog>
      ) : null}
    </section>
  );
}

function Row({ e, d, busy, onAsk }: { e: PlanningEntry; d: PlanningList; busy: boolean; onAsk: (w: Decision) => void }) {
  const s = PLAN_STATE[e.state];
  const why = !d.can_approve ? "Approving needs a person who may approve." : e.own ? "You wrote this entry, so another person decides." : undefined;
  return (
    <tr data-testid="planning-row" data-kind={e.kind} data-state={e.state}>
      <td className="cell-title">
        {e.title}
        <div className="cell-sub">
          {PLAN_KIND[e.kind]} · {planSays(e)}
          {e.language === "en" ? "" : ` · language ${e.language}`}
        </div>
      </td>
      <td className="small" style={{ overflowWrap: "anywhere" }}>
        {e.source}
        {e.remark ? <div className="cell-sub">{e.remark}</div> : null}
        <div className="cell-sub">
          {e.basis === "figures" ? `worked out for ${e.figures?.asked_by ?? "the team"}` : `written by ${e.created_by}`}, {formatUtc(e.created_at)}
        </div>
        {e.figures ? (
          <details>
            <summary>The figures</summary>
            <p style={{ margin: 0 }}>Views per day and video, without the first weeks of each video.</p>
            <ul style={{ margin: 0 }}>
              {e.figures.months.map((m) => (
                <li key={m.month}>
                  {MONTHS[Number(m.month.slice(5)) - 1]} {m.month.slice(0, 4)}: {m.views.toLocaleString("en-US", { maximumFractionDigits: 1 })}
                </li>
              ))}
            </ul>
          </details>
        ) : null}
      </td>
      <td className="small">
        <ToneBadge tone={s.tone}>{s.text}</ToneBadge>
        {e.state === "approved" ? <div className="cell-sub">{e.now ? "counts today" : "does not count today"}</div> : null}
        {e.decided_by ? (
          <div className="cell-sub">
            by {e.decided_by}: {e.note}
          </div>
        ) : null}
      </td>
      <td>
        <div className="btn-row">
          {e.state === "waiting" ? (
            <>
              <button type="button" className="btn btn-sm btn-success" disabled={busy || !!why} title={why} onClick={() => onAsk("approved")} data-testid="planning-approve">
                Approve
              </button>
              <button type="button" className="btn btn-sm" disabled={busy || !!why} title={why} onClick={() => onAsk("rejected")} data-testid="planning-reject">
                Refuse
              </button>
            </>
          ) : null}
          {(e.state === "waiting" || e.state === "approved") && d.can_write ? (
            <button type="button" className="btn btn-sm btn-ghost" disabled={busy} onClick={() => onAsk("withdrawn")} data-testid="planning-withdraw">
              Withdraw
            </button>
          ) : null}
        </div>
        {e.state === "waiting" && why ? <div className="cell-sub">{why}</div> : null}
      </td>
    </tr>
  );
}

function EntryForm({ busy, onSubmit, onFigures }: { busy: boolean; onSubmit: (f: PlanningForm) => void; onFigures: (f: PlanningForm) => void }) {
  const id = useId();
  const [f, setF] = useState<PlanningForm>(EMPTY_PLAN);
  const errors = planningErrors(f);
  const set = (over: Partial<PlanningForm>) => setF((cur) => ({ ...cur, ...over }));
  const date = (i: number, over: Partial<{ from: string; to: string }>) => set({ dates: f.dates.map((d, n) => (n === i ? { ...d, ...over } : d)) });
  const monthDay = (key: "from" | "to", label: string) => (
    <fieldset className="field" style={{ border: 0, padding: 0, margin: 0 }}>
      <legend className="small">{label}</legend>
      <div className="row">
        <input className="input" style={{ width: "4.5rem" }} inputMode="numeric" aria-label={`${label}: day`} value={f[key].day} onChange={(e) => set({ [key]: { ...f[key], day: e.target.value } })} data-testid={`planning-${key}-day`} />
        <select className="select" aria-label={`${label}: month`} value={f[key].month} onChange={(e) => set({ [key]: { ...f[key], month: e.target.value } })} data-testid={`planning-${key}-month`}>
          {MONTHS.map((m, i) => (
            <option key={m} value={i + 1}>
              {m}
            </option>
          ))}
        </select>
      </div>
    </fieldset>
  );
  return (
    <form
      className="stack"
      data-testid="planning-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (errors.length === 0) onSubmit(f);
      }}
    >
      <div className="form-grid">
        <div className="field">
          <label htmlFor={`${id}-k`}>Kind</label>
          <select id={`${id}-k`} className="select" value={f.kind} onChange={(e) => set({ kind: e.target.value as PlanKind })} data-testid="planning-kind">
            {(Object.keys(PLAN_KIND) as PlanKind[]).map((k) => (
              <option key={k} value={k}>
                {PLAN_KIND[k]}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-t`}>{f.kind === "event" ? "Name of the event" : f.kind === "word" ? "What people search for" : "Subject"}</label>
          <input id={`${id}-t`} className="input" maxLength={120} value={f.title} onChange={(e) => set({ title: e.target.value })} data-testid="planning-title" />
        </div>
        <div className="field">
          <label htmlFor={`${id}-l`}>Language</label>
          <select id={`${id}-l`} className="select" value={f.language} onChange={(e) => set({ language: e.target.value })}>
            <option value="en">English</option>
            <option value="hi">Hindi</option>
          </select>
        </div>
        {f.kind === "event" ? (
          <div className="field">
            <label htmlFor={`${id}-d`}>Prefer its subjects so many days before</label>
            <input id={`${id}-d`} className="input" inputMode="numeric" value={f.lead_days} onChange={(e) => set({ lead_days: e.target.value })} data-testid="planning-lead" />
          </div>
        ) : null}
        {f.kind === "word" ? (
          <>
            <div className="field">
              <label htmlFor={`${id}-i`}>Why do people search for it?</label>
              <select id={`${id}-i`} className="select" value={f.intent} onChange={(e) => set({ intent: e.target.value as WordIntent })} data-testid="planning-intent">
                {(Object.keys(WORD_INTENT) as WordIntent[]).map((k) => (
                  <option key={k} value={k}>
                    {WORD_INTENT[k]}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor={`${id}-p`}>Where is it meant for?</label>
              <select id={`${id}-p`} className="select" value={f.place} onChange={(e) => set({ place: e.target.value as WordPlace })} data-testid="planning-place">
                {(Object.keys(WORD_PLACE) as WordPlace[]).map((k) => (
                  <option key={k} value={k}>
                    {WORD_PLACE[k]}
                  </option>
                ))}
              </select>
            </div>
          </>
        ) : null}
        {f.kind === "season" ? (
          <div className="field">
            <label htmlFor={`${id}-y`}>When is it wanted?</label>
            <select id={`${id}-y`} className="select" value={f.all_year ? "year" : "season"} onChange={(e) => set({ all_year: e.target.value === "year" })} data-testid="planning-season">
              <option value="year">All year</option>
              <option value="season">In a season</option>
            </select>
          </div>
        ) : null}
        {f.kind === "season" && !f.all_year ? monthDay("from", "First day") : null}
        {f.kind === "season" && !f.all_year ? monthDay("to", "Last day") : null}
        {f.kind === "event" ? (
          <div className="field span-2 stack">
            {f.dates.map((d, i) => (
              <div className="row" key={i} style={{ flexWrap: "wrap", alignItems: "end" }} data-testid="planning-date">
                <div className="field">
                  <label htmlFor={`${id}-f${i}`}>{f.dates.length > 1 ? `Date ${i + 1}, first day` : "First day"}</label>
                  <input id={`${id}-f${i}`} className="input" type="date" value={d.from} onChange={(e) => date(i, { from: e.target.value, ...(d.to ? {} : { to: e.target.value }) })} />
                </div>
                <div className="field">
                  <label htmlFor={`${id}-u${i}`}>{f.dates.length > 1 ? `Date ${i + 1}, last day` : "Last day"}</label>
                  <input id={`${id}-u${i}`} className="input" type="date" value={d.to} onChange={(e) => date(i, { to: e.target.value })} />
                </div>
                {f.dates.length > 1 ? (
                  <button type="button" className="btn btn-sm btn-ghost" onClick={() => set({ dates: f.dates.filter((_, n) => n !== i) })}>
                    Remove date {i + 1}
                  </button>
                ) : null}
              </div>
            ))}
            <div>
              <button type="button" className="btn btn-sm" disabled={f.dates.length >= 12} onClick={() => set({ dates: [...f.dates, { from: "", to: "" }] })} data-testid="planning-more">
                Add the date of another year
              </button>
            </div>
          </div>
        ) : null}
        <div className="field span-2">
          <label htmlFor={`${id}-s`}>Where do you know it from?</label>
          <input id={`${id}-s`} className="input" maxLength={500} value={f.source} onChange={(e) => set({ source: e.target.value })} placeholder="Official calendar, page address, or who said it" data-testid="planning-source" />
        </div>
        <div className="field span-2">
          <label htmlFor={`${id}-r`}>Remark (optional)</label>
          <input id={`${id}-r`} className="input" maxLength={500} value={f.remark} onChange={(e) => set({ remark: e.target.value })} />
        </div>
      </div>
      <FormErrors errors={errors} testId="planning-errors" />
      <div className="btn-row">
        <button type="submit" className="btn btn-primary btn-sm" disabled={busy || errors.length > 0} data-testid="planning-submit">
          Store the entry
        </button>
        {f.kind === "season" ? (
          <button type="button" className="btn btn-sm" disabled={busy || f.title.trim().length < 2} onClick={() => onFigures(f)} data-testid="planning-figures">
            Work it out from twelve months of figures
          </button>
        ) : null}
      </div>
    </form>
  );
}
