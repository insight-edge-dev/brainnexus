"use client";

/**
 * Mission 48 (B-18): the topic queue of a brand, on the calendar page and on the page of an automation.
 * GET/POST topics · POST topics/decisions · /{id}/withdraw · /{id}/put-back · /{id}/order · PUT topics/automations/{id}/level · POST …/suggestions.
 * One person adds, another one approves; suggestions of the program wait like all others. Nothing here starts a run.
 */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { QueuedTopic, TopicAutomation, TopicList } from "../../contracts/generated";
import { ldKey } from "../../lib/category-intel";
import { formatUtc } from "../../lib/format";
import { automationHref } from "../../lib/multiclient-client";
import { EMPTY_TOPICS, PAGE, TOPIC_KIND, TOPIC_PRIORITY, TOPIC_STATE, TOPIC_TAB, addedText, decidedText, fromWhom, levelErrors, suggestedText, topicErrors, topicLanguage, topicLines, topicsApi, topicsBody, type TopicForm, type TopicKind, type TopicTab, type TopicsOf } from "../../lib/topics";
import { useSandbox } from "../../lib/use-sandbox";
import { FormErrors } from "../forms/shared";
import { Pager, ReasonDialog, useAction } from "../m37/common";
import { LdStatus, ToneBadge } from "../m41ld/common";
import { EmptyState } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";

type Ask = { what: "approved" | "rejected" | "withdrawn"; ids: string[]; names: string[] };
type Left = { subject?: string | null; why: string; same_as?: string | null };
const ASK: Record<Ask["what"], { button: string; title: string; explain: string; tone: "success" | "danger" }> = {
  approved: { button: "Approve", title: "Approve for the next pieces", explain: "An automation may take these subjects from now on. Every piece still needs its own approval before it is published.", tone: "success" },
  rejected: { button: "Refuse", title: "Refuse", explain: "Nothing is made of them, and the program does not suggest them again. They stay in the list with your note.", tone: "danger" },
  withdrawn: { button: "Take out", title: "Take out of the queue", explain: "No automation takes it any more, also not from its own list. To change a subject, take it out and add it anew.", tone: "danger" },
};

export function TopicQueue({ tenant, brand, automation }: { tenant: string | null; brand: string; automation?: { id: string; name: string } }) {
  const id = useId();
  const [tab, setTab] = useState<TopicTab>("proposed");
  const [offset, setOffset] = useState(0);
  const [typed, setTyped] = useState("");
  const [q, setQ] = useState("");
  const [picked, setPicked] = useState<Record<string, string>>({});
  const [open, setOpen] = useState(false);
  const [ask, setAsk] = useState<Ask | null>(null);
  const [left, setLeft] = useState<Left[]>([]);
  const automationId = automation?.id;
  const load = useCallback(() => topicsApi.list({ tenant_id: tenant, brand_id: brand }, { tab, automation: automationId, q, offset }), [tenant, brand, tab, automationId, q, offset]);
  const list = useSandbox<TopicList>("connected-sandbox", load);
  const a = useAction();
  const of: TopicsOf = { tenant_id: tenant, brand_id: brand };
  if (list.state.error?.status === 403) return null; // the planning of the team; a client has no use for this part
  const d = list.state.data;
  const ids = Object.keys(picked);
  const show = (t: TopicTab) => {
    setTab(t);
    setOffset(0);
    setPicked({});
  };
  const run = (fn: () => Promise<string>) => {
    setLeft([]);
    return a.run(async () => {
      const said = await fn();
      list.refresh();
      return said;
    });
  };
  const mine = d?.automations.filter((x) => !automation || x.automation_id === automation.id) ?? [];
  return (
    <section className="card" aria-labelledby={`${id}-h`} data-testid="topics">
      <div className="card-head">
        <div>
          <h2 id={`${id}-h`}>Subjects for the next pieces</h2>
          <p>{automation ? "This automation takes the first approved subject at each start." : "Automations that use this list take the first approved subject at each start."} One person adds a subject, another one approves it. When none is left, nothing is made.</p>
        </div>
        <button type="button" className="btn btn-sm" aria-expanded={open} disabled={!d?.can_add} title={d && !d.can_add ? "Adding a subject needs an editor or a publisher." : undefined} onClick={() => setOpen((v) => !v)} data-testid="topics-new">
          {open ? "Close" : "Add subjects"}
        </button>
      </div>
      <div className="card-body stack">
        <LdStatus a={a} testId="topics" />
        {left.length ? (
          <div className="notice warn small" data-testid="topics-left-out">
            <div>
              <strong>Left out:</strong>
              <ul style={{ margin: 0 }}>
                {left.map((x, i) => (
                  <li key={i}>
                    {x.subject ?? "A subject"}: {x.why}
                    {x.same_as && x.same_as !== x.subject ? ` It is the same as “${x.same_as}”.` : ""}
                  </li>
                ))}
              </ul>
            </div>
          </div>
        ) : null}
        {open ? (
          <AddForm
            automation={automation}
            busy={a.busy}
            onSubmit={async (f) => {
              const ok = await run(async () => {
                const r = await topicsApi.add(topicsBody(of, f, automation?.id), ldKey("topics-add"));
                setLeft(r.refused);
                if (r.added.length) show("proposed");
                return addedText(r);
              });
              if (ok) setOpen(false);
            }}
          />
        ) : null}
        {mine.map((x) => (
          <Level
            key={`${x.automation_id}:${x.level ?? ""}:${x.level_to ?? ""}`}
            x={x}
            named={!automation}
            busy={a.busy}
            onLevel={(level, level_to) =>
              void run(async () => {
                await topicsApi.level(x.automation_id, { ...of, level, level_to });
                return level === null ? "Stored. The program no longer looks for subjects by itself." : `Stored. Below ${level} approved ${level === 1 ? "subject" : "subjects"} the program looks for new ones. They wait for a person.`;
              })
            }
            onSuggest={() =>
              void run(async () => {
                const r = await topicsApi.suggest(x.automation_id, of, ldKey("topics-suggest"));
                setLeft(r.refused);
                return suggestedText(r);
              })
            }
          />
        ))}
        <div className="row" style={{ flexWrap: "wrap", alignItems: "end" }}>
          <div className="btn-row" role="group" aria-label="Which subjects">
            {(Object.keys(TOPIC_TAB) as TopicTab[]).map((t) => (
              <button key={t} type="button" className={`btn btn-sm${t === tab ? " btn-primary" : ""}`} aria-pressed={t === tab} onClick={() => show(t)} data-testid={`topics-tab-${t}`}>
                {TOPIC_TAB[t].text}
                {d ? ` (${TOPIC_TAB[t].states.reduce((n, s) => n + (d.counts[s] ?? 0), 0)})` : ""}
              </button>
            ))}
          </div>
          <form
            className="row"
            style={{ flexWrap: "nowrap" }}
            role="search"
            onSubmit={(e) => {
              e.preventDefault();
              setQ(typed);
              setOffset(0);
            }}
          >
            <input className="input" style={{ width: "11rem" }} type="search" aria-label="Search the subjects" placeholder="Search" maxLength={100} value={typed} onChange={(e) => setTyped(e.target.value)} data-testid="topics-search" />
            <button type="submit" className="btn btn-sm">
              Search
            </button>
          </form>
        </div>
        {ids.length ? (
          <div className="btn-row" data-testid="topics-picked">
            <button type="button" className="btn btn-sm btn-success" disabled={a.busy} onClick={() => setAsk({ what: "approved", ids, names: Object.values(picked) })} data-testid="topics-approve-picked">
              Approve the {ids.length} chosen
            </button>
            <button type="button" className="btn btn-sm" disabled={a.busy} onClick={() => setAsk({ what: "rejected", ids, names: Object.values(picked) })} data-testid="topics-reject-picked">
              Refuse the {ids.length} chosen
            </button>
            <button type="button" className="btn btn-sm btn-ghost" onClick={() => setPicked({})}>
              Choose none
            </button>
          </div>
        ) : null}
        <ResourceGate resources={[list]} header={null} loadingLabel="Loading the subjects…" rows={2}>
          {() =>
            !d || d.items.length === 0 ? (
              <EmptyState icon="calendar" title={q ? "No subject fits the search." : TOPIC_TAB[tab].none} testId="topics-empty">
                {tab === "proposed" ? "Add subjects yourself, or let the program look for some in the approved notes." : null}
              </EmptyState>
            ) : (
              <>
                <div className="table-wrap">
                  <table>
                    <caption className="sr-only">Subjects of this brand: {TOPIC_TAB[tab].text}</caption>
                    <thead>
                      <tr>
                        <th scope="col">Subject</th>
                        <th scope="col">Why and from where</th>
                        <th scope="col">State</th>
                        <th scope="col">
                          <span className="sr-only">Actions</span>
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {d.items.map((t) => (
                        <Row
                          key={t.topic_id}
                          t={t}
                          tenant={tenant}
                          brand={brand}
                          here={automation?.id}
                          busy={a.busy}
                          picked={t.topic_id in picked}
                          onPick={(on) => setPicked((cur) => (on ? { ...cur, [t.topic_id]: t.subject } : Object.fromEntries(Object.entries(cur).filter(([k]) => k !== t.topic_id))))}
                          onAsk={(what) => setAsk({ what, ids: [t.topic_id], names: [t.subject] })}
                          onOrder={(o) =>
                            void run(async () => {
                              await topicsApi.order(t.topic_id, { ...of, ...o, ...(automation ? { automation_id: automation.id } : {}) }, ldKey("topics-order"));
                              return "The order was changed.";
                            })
                          }
                          onPutBack={() =>
                            void run(async () => {
                              await topicsApi.putBack(t.topic_id, of, ldKey("topics-back"));
                              return "The subject waits again, at the end of the approved ones.";
                            })
                          }
                        />
                      ))}
                    </tbody>
                  </table>
                </div>
                {d.total > PAGE ? <Pager total={d.total} limit={d.limit} offset={d.offset} onChange={setOffset} testId="topics-pager" /> : null}
              </>
            )
          }
        </ResourceGate>
      </div>
      {ask ? (
        <ReasonDialog
          title={`${ASK[ask.what].title}: ${ask.names.length === 1 ? ask.names[0] : `${ask.names.length} subjects`}`}
          confirmLabel={ASK[ask.what].button}
          tone={ASK[ask.what].tone}
          busy={a.busy}
          reasonLabel="Your note (kept with the subject)"
          testId="topics-dialog"
          onCancel={() => setAsk(null)}
          onConfirm={(note) => {
            const { what, ids: those } = ask;
            setAsk(null);
            void run(async () => {
              if (what === "withdrawn") {
                await topicsApi.withdraw(those[0], { ...of, note }, ldKey("topics-out"));
                return "Taken out. No automation takes this subject.";
              }
              const r = await topicsApi.decide({ ...of, topic_ids: those, decision: what, note }, ldKey("topics-decision"));
              setPicked({});
              setLeft(r.refused);
              return decidedText(r);
            });
          }}
        >
          {ask.names.length > 1 ? (
            <ul>
              {ask.names.map((x) => (
                <li key={x}>{x}</li>
              ))}
            </ul>
          ) : null}
          <p>{ASK[ask.what].explain}</p>
        </ReasonDialog>
      ) : null}
    </section>
  );
}

function Row({ t, tenant, brand, here, busy, picked, onPick, onAsk, onOrder, onPutBack }: { t: QueuedTopic; tenant: string | null; brand: string; here?: string; busy: boolean; picked: boolean; onPick: (on: boolean) => void; onAsk: (w: Ask["what"]) => void; onOrder: (o: { move?: "first" | "up" | "down" | "last"; priority?: number }) => void; onPutBack: () => void }) {
  const s = TOPIC_STATE[t.state];
  const why = t.why_not_text ?? undefined;
  const run = t.run_id && t.run_automation_id ? automationHref(t.run_automation_id, tenant, brand, `/runs/${encodeURIComponent(t.run_id)}`) : null;
  return (
    <tr data-testid="topics-row" data-state={t.state} data-topic={t.topic_id}>
      <td className="cell-title">
        {t.state === "proposed" ? (
          <label className="check-row">
            <input type="checkbox" checked={picked} disabled={busy || !t.may_decide} title={why} onChange={(e) => onPick(e.target.checked)} data-testid="topics-pick" /> {t.subject}
          </label>
        ) : (
          t.subject
        )}
        <div className="cell-sub">
          {t.pipeline ? (TOPIC_KIND[t.pipeline as TopicKind] ?? t.pipeline) : "any kind of piece"} · {topicLanguage(t.language)}
          {t.automation_id ? (t.automation_id === here ? " · only this automation" : ` · only ${t.automation_name ?? "one automation"}`) : ""}
          {t.use_by ? ` · until ${t.use_by}` : ""}
        </div>
      </td>
      <td className="small" style={{ overflowWrap: "anywhere" }}>
        {t.reason ?? "No reason was given."}
        <div className="cell-sub">
          {fromWhom(t)}, {formatUtc(t.proposed_at)}
        </div>
        {t.refs.length ? (
          <details>
            <summary>
              Rests on {t.refs.length} {t.refs.length === 1 ? "source" : "sources"}
            </summary>
            <ul style={{ margin: 0 }} data-testid="topics-refs">
              {t.refs.map((r) => (
                <li key={r.ref}>
                  {r.title ?? r.ref}
                  {r.says ? `: ${r.says}` : ""}
                  {r.source_label ? ` (${r.source_label})` : ""}
                </li>
              ))}
            </ul>
          </details>
        ) : null}
      </td>
      <td className="small">
        <ToneBadge tone={s.tone}>{s.text}</ToneBadge>
        {t.state_note ? <div className="cell-sub">{t.state_note}</div> : null}
        {t.decided_by ? (
          <div className="cell-sub">
            {t.state === "rejected" ? "refused" : "approved"} by {t.decided_by}
            {t.decision_note ? `: ${t.decision_note}` : ""}
          </div>
        ) : null}
        {run ? (
          <div className="cell-sub">
            <Link href={run} data-testid="topics-run">
              See the run
            </Link>
            {t.may_put_back ? ". It stopped and made nothing more of this subject." : ""}
          </div>
        ) : null}
      </td>
      <td>
        <div className="btn-row">
          {t.state === "proposed" ? (
            <>
              <button type="button" className="btn btn-sm btn-success" disabled={busy || !t.may_decide} title={why} onClick={() => onAsk("approved")} data-testid="topics-approve">
                Approve
              </button>
              <button type="button" className="btn btn-sm" disabled={busy || !t.may_decide} title={why} onClick={() => onAsk("rejected")} data-testid="topics-reject">
                Refuse
              </button>
            </>
          ) : null}
          {t.may_order ? (
            <>
              <button type="button" className="btn btn-sm btn-ghost" disabled={busy} aria-label={`Move ${t.subject} up`} onClick={() => onOrder({ move: "up" })} data-testid="topics-up">
                Up
              </button>
              <button type="button" className="btn btn-sm btn-ghost" disabled={busy} aria-label={`Move ${t.subject} down`} onClick={() => onOrder({ move: "down" })} data-testid="topics-down">
                Down
              </button>
              <select className="select" style={{ width: "auto" }} aria-label={`When ${t.subject} is taken`} disabled={busy} value={t.priority} onChange={(e) => onOrder({ priority: Number(e.target.value) })} data-testid="topics-priority">
                {[1, 2, 3].map((p) => (
                  <option key={p} value={p}>
                    {TOPIC_PRIORITY[p]}
                  </option>
                ))}
              </select>
            </>
          ) : null}
          {t.may_put_back ? (
            <button type="button" className="btn btn-sm" disabled={busy} onClick={onPutBack} data-testid="topics-put-back">
              Use it again
            </button>
          ) : null}
          {t.may_withdraw ? (
            <button type="button" className="btn btn-sm btn-ghost" disabled={busy} onClick={() => onAsk("withdrawn")} data-testid="topics-withdraw">
              Take out
            </button>
          ) : null}
        </div>
        {t.state === "proposed" && why ? <div className="cell-sub">{why}</div> : null}
      </td>
    </tr>
  );
}

function Level({ x, named, busy, onLevel, onSuggest }: { x: TopicAutomation; named: boolean; busy: boolean; onLevel: (level: number | null, to: number | null) => void; onSuggest: () => void }) {
  const id = useId();
  const [level, setLevel] = useState(x.level ? String(x.level) : "");
  const [to, setTo] = useState(x.level_to ? String(x.level_to) : "");
  const errors = levelErrors(level, to);
  const none = !level.trim() && !to.trim();
  const why = x.may_set ? undefined : "Changing this needs an editor or a publisher who works with the accounts of this automation.";
  return (
    <details data-testid="topics-level" data-automation={x.automation_id} open={!named}>
      <summary>
        {named ? `${x.name}: ` : ""}
        {x.left} {x.left === 1 ? "subject is" : "subjects are"} left, {x.suggested} {x.suggested === 1 ? "waits" : "wait"} for a decision. {x.level ? `Below ${x.level} the program looks for new ones.` : "The program does not look for new ones by itself."}
      </summary>
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          if (errors.length === 0) onLevel(none ? null : Number(level), none ? null : Number(to));
        }}
      >
        <div className="row" style={{ flexWrap: "wrap", alignItems: "end" }}>
          <div className="field">
            <label htmlFor={`${id}-l`}>Look for new subjects below</label>
            <input id={`${id}-l`} className="input" style={{ width: "6rem" }} inputMode="numeric" disabled={!x.may_set} value={level} onChange={(e) => setLevel(e.target.value)} data-testid="topics-level-from" />
          </div>
          <div className="field">
            <label htmlFor={`${id}-t`}>until there are</label>
            <input id={`${id}-t`} className="input" style={{ width: "6rem" }} inputMode="numeric" disabled={!x.may_set} value={to} onChange={(e) => setTo(e.target.value)} data-testid="topics-level-to" />
          </div>
          <button type="submit" className="btn btn-sm" disabled={busy || !x.may_set || errors.length > 0} title={why} data-testid="topics-level-save">
            Save
          </button>
          <button type="button" className="btn btn-sm" disabled={busy || !x.may_set} title={why} onClick={onSuggest} data-testid="topics-suggest">
            Look for new subjects now
          </button>
        </div>
        <FormErrors errors={errors} testId="topics-level-errors" />
        <p className="small muted" style={{ margin: 0 }}>
          The program looks in the approved notes that AI may read and says why it suggests a subject. It approves nothing. Leave both fields empty to switch this off.{why ? ` ${why}` : ""}
        </p>
      </form>
    </details>
  );
}

function AddForm({ automation, busy, onSubmit }: { automation?: { id: string; name: string }; busy: boolean; onSubmit: (f: TopicForm) => void }) {
  const id = useId();
  const [f, setF] = useState<TopicForm>({ ...EMPTY_TOPICS, only: !!automation });
  const errors = topicErrors(f);
  const count = topicLines(f).length;
  const set = (over: Partial<TopicForm>) => setF((cur) => ({ ...cur, ...over }));
  return (
    <form
      className="stack"
      data-testid="topics-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (errors.length === 0) onSubmit(f);
      }}
    >
      <div className="field">
        <label htmlFor={`${id}-s`}>Subjects, one in each line</label>
        <textarea id={`${id}-s`} className="textarea" rows={5} value={f.lines} onChange={(e) => set({ lines: e.target.value })} data-testid="topics-lines" />
        <span className="field-hint">There is no limit for the queue; add up to 200 at once. A subject that is planned, made or in the queue already is left out.</span>
      </div>
      <div className="form-grid">
        <div className="field">
          <label htmlFor={`${id}-k`}>For which kind of piece?</label>
          <select id={`${id}-k`} className="select" value={f.kind} onChange={(e) => set({ kind: e.target.value as TopicForm["kind"] })} data-testid="topics-kind">
            <option value="">Any kind</option>
            {(Object.keys(TOPIC_KIND) as TopicKind[]).map((k) => (
              <option key={k} value={k}>
                {TOPIC_KIND[k]}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-l`}>Language</label>
          <select id={`${id}-l`} className="select" value={f.language} onChange={(e) => set({ language: e.target.value })} data-testid="topics-language">
            <option value="">The language of the brand</option>
            <option value="en">English</option>
            <option value="hi">Hindi</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-u`}>Last day (optional)</label>
          <input id={`${id}-u`} className="input" type="date" value={f.use_by} onChange={(e) => set({ use_by: e.target.value })} />
        </div>
        <div className="field span-2">
          <label htmlFor={`${id}-r`}>Why these subjects? (optional)</label>
          <input id={`${id}-r`} className="input" maxLength={1000} value={f.reason} onChange={(e) => set({ reason: e.target.value })} data-testid="topics-reason" />
        </div>
      </div>
      {automation ? (
        <label className="check-row small">
          <input type="checkbox" checked={f.only} onChange={(e) => set({ only: e.target.checked })} data-testid="topics-only" /> Only for “{automation.name}”
        </label>
      ) : null}
      {f.lines ? <FormErrors errors={errors} testId="topics-errors" /> : null}
      <div>
        <button type="submit" className="btn btn-primary btn-sm" disabled={busy || errors.length > 0} data-testid="topics-submit">
          {count > 1 ? `Add ${count} subjects` : "Add"}
        </button>
      </div>
    </form>
  );
}
