"use client";

/** Company and Industry Timeline, Competitor Intelligence, Topic and Trend Intelligence, Content Planning Integration (Mission 48, PROPOSED ADR-0089). Everything here is counted from approved statements; nothing is a forecast. */
import Link from "next/link";
import { useCallback, useState, type ReactNode } from "react";
import type { CiCompetitor, CiCompetitors, CiEvent, CiIdea, CiIdeas, CiMissing, CiPart, CiProfileRead, CiSeasons, CiTimeline, CiTopicCount, CiTopicCounts } from "../../contracts/generated";
import { CATEGORY, KIND, categoryText, kindText, monthName, partName, pathOf, perYear, plural, sentence, sourceState } from "../../lib/company-client";
import { dateText } from "../../lib/studio-client";
import { useSandbox } from "../../lib/use-sandbox";
import { SectionGate } from "../m41/common";
import { DataTable, FilterRow, FilterSelect, StateTag, type StateName } from "../ui/kit";
import { EmptyState, Notice } from "../ui/primitives";
import { Away, Bars, LooksOnly, Muted, Next, Outcome, Pick, Section, Statement, useDo, type Ctx } from "./parts";

const factsAbout = (q: Record<string, string>) => `${pathOf("facts")}?${new URLSearchParams({ state: "approved", ...q })}`;

export function Timeline({ c }: { c: Ctx }) {
  const [f, setF] = useState({ from: "", to: "", kind: "", about: "" });
  const set = (k: keyof typeof f) => (v: string) => setF((x) => ({ ...x, [k]: v }));
  const { from, to, kind } = f;
  const s = useSandbox<CiTimeline>(c.mode, useCallback(() => c.api.timeline({ date_from: from, date_to: to, kind, limit: 500 }), [c.api, from, to, kind]));
  const fits = (e: CiEvent) => !f.about || e.category === f.about;
  return (
    <Section title="What happened" note="Approved statements only. One whose day nobody knows stands at the end; it is never put on the day its page was published." testId="timeline">
      <FilterRow onReset={from || to || kind || f.about ? () => setF({ from: "", to: "", kind: "", about: "" }) : undefined}>
        <label className="row small" style={{ gap: "0.4rem" }}>From <input className="input" type="date" value={from} onChange={(e) => set("from")(e.target.value)} data-testid="timeline-from" /></label>
        <label className="row small" style={{ gap: "0.4rem" }}>To <input className="input" type="date" value={to} onChange={(e) => set("to")(e.target.value)} /></label>
        <FilterSelect label="Kind" value={kind} onChange={set("kind")} options={[{ value: "", label: "Every kind" }, ...Object.entries(KIND).map(([value, label]) => ({ value, label }))]} />
        <FilterSelect label="About" value={f.about} onChange={set("about")} options={[{ value: "", label: "Company and industry" }, ...Object.entries(CATEGORY).map(([value, label]) => ({ value, label }))]} />
      </FilterRow>
      <SectionGate state={s.state} retry={s.retry} what="The timeline" testId="timeline-gate">
        {(d) => {
          const events = d.events.filter(fits), loose = d.without_a_day.filter(fits), years = [...new Set(events.map((e) => e.event_from!.slice(0, 4)))];
          if (!events.length && !loose.length) return <div className="card-body"><EmptyState icon="calendar" title="No approved statement is here yet"><Link href={pathOf("review")}>Review the statements that wait</Link></EmptyState></div>;
          return (
            <>
              {events.length ? <div className="card-body"><Bars label="Approved statements by the year of what happened" unit="statements" data={perYear(events)} /></div> : null}
              {d.more ? <div className="card-body"><Notice>There are more. The newest 500 are shown; choose days to see others.</Notice></div> : null}
              {years.map((y, i) => (
                <details key={y} className="fold" open={i < 2} data-testid="timeline-year">
                  <summary>{y}, {plural(events.filter((e) => e.event_from!.startsWith(y)).length, "statement", "statements")}</summary>
                  {events.filter((e) => e.event_from!.startsWith(y)).map((e) => <article key={e.fact_id} className="co-item is-plain"><Statement f={e} /></article>)}
                </details>
              ))}
              {loose.length ? <details className="fold" data-testid="timeline-loose"><summary>Day not known, {plural(loose.length, "statement", "statements")}</summary>{loose.map((e) => <article key={e.fact_id} className="co-item is-plain"><Statement f={e} /></article>)}</details> : null}
            </>
          );
        }}
      </SectionGate>
    </Section>
  );
}

export function Competitors({ c }: { c: Ctx }) {
  const s = useSandbox<CiCompetitors>(c.mode, useCallback(() => c.api.competitors(), [c.api]));
  if (!c.status.profile) return null;
  return (
    <SectionGate state={s.state} retry={s.retry} what="The competitors" testId="competitors-gate">
      {(d) => d.competitors.length ? (
        <>
          <Section title="Approved statements about each one" note="The number shows what was read and approved, not how active a competitor is." right={<Next c={c} href="/intelligence/competitors">Competitor channels</Next>}>
            <div className="card-body"><Bars lying label="Approved statements about each competitor" unit="statements" head="Competitor" data={d.competitors.map((x) => ({ name: x.name, value: x.statements }))} /></div>
          </Section>
          {d.competitors.map((x) => <Rival key={x.name} x={x} />)}
        </>
      ) : <Section title="Competitors"><div className="card-body"><EmptyState icon="users" title="No competitor is named in the profile"><Link href={pathOf("configuration")}>Name them in the configuration</Link></EmptyState></div></Section>}
    </SectionGate>
  );
}

function Rival({ x }: { x: CiCompetitor }) {
  return (
    <Section title={x.name} testId="competitor" note={`${plural(x.statements, "approved statement", "approved statements")}${x.waiting ? `, ${x.waiting} more ${x.waiting === 1 ? "waits" : "wait"} for review` : ""}`} right={x.statements ? <Link className="btn btn-sm" href={factsAbout({ subject: x.name })} aria-label={`Its statements: ${x.name}`}>Its statements</Link> : undefined}>
      <div className="card-body stack">
        {x.note ? <Notice tone="warn">{sentence(x.note)} <Link href={pathOf("discovery")}>Find one</Link></Notice> : null}
        {Object.keys(x.kinds).length ? <div className="row" style={{ gap: "0.4rem", flexWrap: "wrap" }}>{Object.entries(x.kinds).map(([k, n]) => <span key={k} className="pill">{kindText(k)}: {n}</span>)}</div> : null}
        {x.sources.length ? <Muted>Sources: {x.sources.map((s) => `${s.name} (${sourceState(s.state)[0].toLowerCase()})`).join(", ")}</Muted> : null}
      </div>
      {x.latest.map((e) => <article key={e.fact_id} className="co-item is-plain"><Statement f={e} /></article>)}
    </Section>
  );
}

const Names = ({ title, items, none }: { title: string; items: string[]; none: string }) => (
  <div><h3>{title}</h3>{items.length ? <ul style={{ margin: 0 }}>{items.map((x) => <li key={x}>{x}</li>)}</ul> : <Muted>{none}</Muted>}</div>
);

export function Topics({ c }: { c: Ctx }) {
  const s = useSandbox<CiSeasons>(c.mode, useCallback(() => c.api.seasons(), [c.api]));
  const m = useSandbox<CiMissing>(c.mode, useCallback(() => c.api.missing(), [c.api]));
  const p = useSandbox<CiProfileRead>(c.mode, useCallback(() => c.api.profile(), [c.api]));
  if (!c.status.profile) return null;
  const part = p.state.data?.profile?.part ?? "month";
  const several = (xs: CiPart[]) => (xs.length ? `${xs.slice(0, 12).map((x) => partName(x.from, part)).join(", ")}${xs.length > 12 ? ` and ${xs.length - 12} more` : ""}` : null);
  return (
    <>
      <Counts c={c} />
      <Section title="What comes back in the same month" testId="seasons">
        <SectionGate state={s.state} retry={s.retry} what="The months" testId="seasons-gate">
          {(d) => (
            <div className="card-body stack">
              <Muted>{d.meaning}{d.years_seen.length ? ` Years with approved statements: ${d.years_seen.join(", ")}.` : ""}</Muted>
              {d.repeats.length ? (
                <>
                  <Bars label="Approved statements that came back, by month" unit="statements" head="Month" data={Array.from({ length: 12 }, (_, i) => ({ name: monthName(i + 1).slice(0, 3), value: d.repeats.filter((r) => r.month === i + 1).reduce((n, r) => n + r.statements, 0) }))} />
                  <ul className="co-line">{d.repeats.map((r) => <li key={`${r.kind}${r.month}`} data-testid="season"><strong>{monthName(r.month)}: {kindText(r.kind).toLowerCase()}</strong><br /><span className="small muted">{plural(r.statements, "statement", "statements")} in {r.years.join(", ")}{r.subjects.length ? `. About ${r.subjects.join(", ")}` : ""}</span></li>)}</ul>
                </>
              ) : <EmptyState icon="calendar" title="Nothing came back in two different years" />}
            </div>
          )}
        </SectionGate>
      </Section>
      <Section title="What is missing" note="The profile asks for it, and no approved statement names it." testId="missing">
        <SectionGate state={m.state} retry={m.retry} what="The gaps" testId="missing-gate">
          {(d) => (
            <>
              <div className="card-body co-dir">
                <Names title="Subjects" items={d.topics} none="Every one is named." /><Names title="Competitors" items={d.competitors} none="Every one is named." /><Names title="Products" items={d.products} none="Every one is named." />
                <Names title="People" items={d.people} none="Every one is named." /><Names title="Authorities" items={d.regulators} none="Every one is named." /><Names title="Kinds of sources without an approved one" items={d.categories_without_source.map(categoryText)} none="Every kind has one." />
              </div>
              <div className="card-body">
                <dl className="kv">
                  <dt>Parts not fully read</dt><dd>{several(d.parts_not_read) ?? "none"}</dd><dt>Read, but no page of that time</dt><dd>{several(d.parts_without_page) ?? "none"}</dd>
                  <dt>Pages without a day</dt><dd>{d.pages_without_a_day}</dd><dt>Open questions</dt><dd><Link href={pathOf("ask")}>{d.questions_open}</Link></dd>
                </dl>
              </div>
            </>
          )}
        </SectionGate>
      </Section>
    </>
  );
}

/** Counted by the server: whole words of the subject in approved statements, for the year in which it happened. */
function Counts({ c }: { c: Ctx }) {
  const s = useSandbox<CiTopicCounts>(c.mode, useCallback(() => c.api.topicCounts(), [c.api]));
  return (
    <Section title="How often each subject is named" note="Other words for the same thing are not counted." testId="topic-counts">
      <SectionGate state={s.state} retry={s.retry} what="The numbers" testId="topic-counts-gate">
        {(d) => {
          const all = [...d.topics].sort((x, y) => y.statements - x.statements), years = [...new Set(all.flatMap((t) => t.years.map((y) => y.year)))].sort((x, y) => x - y);
          return all.length ? (
            <div className="card-body stack">
              <Muted>{d.meaning}</Muted>
              <Bars lying label="Approved statements that name each subject" unit="statements" head="Subject" data={all.map((t) => ({ name: t.topic, value: t.statements }))} />
              <DataTable caption="Approved statements for each subject and year" rows={all} rowKey={(t) => t.topic} none={null} testId="topic-years" columns={[
                { id: "t", head: "Subject", cell: (t) => (t.statements ? <Link href={factsAbout({ topic: t.topic })}>{t.topic}</Link> : t.topic) }, { id: "all", head: "All", num: true, cell: (t) => t.statements },
                ...years.map((y) => ({ id: String(y), head: String(y), num: true, cell: (t: CiTopicCount) => t.years.find((x) => x.year === y)?.statements ?? 0 })),
                { id: "none", head: "Day not known", num: true, cell: (t) => t.without_a_day },
              ]} />
            </div>
          ) : <div className="card-body"><EmptyState title="No subject is named in the profile"><Link href={pathOf("configuration")}>Name them in the configuration</Link></EmptyState></div>;
        }}
      </SectionGate>
    </Section>
  );
}

const IDEA: Record<CiIdea["kind"], string> = { new: "Happened lately", season: "Comes back in this month", story: "A story over years", topic: "A subject of the profile" };
const KNOWN: Record<NonNullable<CiIdea["known"]>, readonly [string, StateName]> = { in_the_queue: ["In the queue already", "waiting"], refused: ["Refused before", "off"], planned: ["Planned already", "done"] };

export function Planning({ c }: { c: Ctx }) {
  const s = useSandbox<CiIdeas>(c.mode, useCallback(() => c.api.ideas(), [c.api]));
  const a = useDo(s.refresh);
  const [chosen, setChosen] = useState<string[]>([]);
  const [left, setLeft] = useState<{ subject: string; why: string }[]>([]);
  if (!c.status.profile) return null;
  const queue: ReactNode = <Next c={c} href="/calendar">Subjects in the calendar</Next>;
  return (
    <Section title="Subjects for content" note="Each one rests on approved statements that AI may read. In the queue another person still approves it; nothing is made or planned here." right={queue} testId="ideas">
      {a.done || a.error || left.length ? (
        <div className="card-body stack">
          <Outcome a={a} testId="ideas" />
          {left.length ? <Notice tone="warn"><strong>{plural(left.length, "subject was", "subjects were")} not added.</strong><ul style={{ margin: 0 }} data-testid="ideas-left">{left.map((x) => <li key={x.subject}>{x.subject}: {sentence(x.why)}</li>)}</ul></Notice> : null}
        </div>
      ) : null}
      <SectionGate state={s.state} retry={s.retry} what="The subjects" testId="ideas-gate">
        {(d) => (
          <>
            {d.closed_because ? <div className="card-body"><Notice tone="warn"><span data-testid="ideas-off">{sentence(d.closed_because)} <Link href={pathOf("configuration")}>Change it in the configuration</Link></span></Notice></div> : d.audience.length ? <div className="card-body"><Muted>For: {d.audience.join(", ")}.</Muted></div> : null}
            {d.may_change ? null : <div className="card-body"><LooksOnly what="An editor of the brand or an administrator of the client can send subjects to the queue." /></div>}
            {d.ideas.length ? d.ideas.map((x) => {
              const known = x.known ? KNOWN[x.known] : null;
              return (
                <article key={x.key} className={d.may_change ? "co-item" : "co-item is-plain"} data-testid="idea" data-known={x.known ?? ""} data-chosen={chosen.includes(x.key)}>
                  {d.may_change ? <Pick id={x.key} label={`Choose: ${x.subject}`} chosen={chosen} onChange={(v) => { a.reset(); setLeft([]); setChosen(v); }} disabled={!!known} /> : null}
                  <div className="co-body">
                    <strong>{x.subject}</strong>
                    <div className="row" style={{ gap: "0.4rem", flexWrap: "wrap" }}><span className="pill">{IDEA[x.kind]}</span>{known ? <StateTag state={known[1]}>{known[0]}</StateTag> : null}{x.use_by ? <span className="pill">Use it by {dateText(x.use_by)}</span> : null}</div>
                    <span className="small">{x.reason}</span>
                    <details className="small"><summary>{plural(x.statements.length, "statement", "statements")} behind it</summary><ul>{x.statements.map((f) => <li key={f.fact_id}>{f.statement} <span className="muted">({f.event_from ? dateText(f.event_from) : "day not known"}, <Away url={f.url}>{f.source}</Away>)</span></li>)}</ul></details>
                  </div>
                </article>
              );
            }) : d.closed_because ? null : <div className="card-body"><EmptyState icon="zap" title="No subject comes out of the approved statements yet">Approve statements first. Their source must be open for AI.</EmptyState></div>}
            {chosen.length ? (
              <div className="co-chosen" data-testid="ideas-chosen">
                <strong role="status">{plural(chosen.length, "subject", "subjects")} chosen</strong>
                <button type="button" className="btn btn-sm btn-primary" disabled={a.busy || chosen.length > 50} data-testid="ideas-send" onClick={() => void a.go(async () => {
                  const r = await c.api.takeIdeas(chosen);
                  setLeft(r.refused);
                  setChosen([]);
                  return r.added.length ? `${plural(r.added.length, "subject waits", "subjects wait")} in the queue for another person.` : undefined;
                })}>Send them to the queue</button>
                <button type="button" className="btn btn-sm" onClick={() => setChosen([])}>Choose none</button>
              </div>
            ) : null}
          </>
        )}
      </SectionGate>
    </Section>
  );
}
