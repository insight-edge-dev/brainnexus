"use client";

/**
 * What published pieces led to (Mission 45): clicks and results of registered journeys, each counted once. What a website
 * reported, what a person recorded and what was only practice stand apart; an estimate is never added. The backend counts.
 */
import Link from "next/link";
import { useCallback, useState } from "react";
import { OwnRecordsOnly, useClientRead } from "../ClientReadGate";
import type { ConversionReport, ResultFinding, ResultGroup, ResultLearningView } from "../../contracts/generated";
import { HOW, conversionsApi, newVisit, openVisits, period } from "../../lib/conversions-client";
import { formatUtc, humanize } from "../../lib/format";
import { intentKey } from "../../lib/multiclient-client";
import { ROLE_REQUIREMENTS, roleBlock } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { useActorRoles, usePropertyLimit, YOUR_PROPERTY } from "../forms/shared";
import { ActionError, ActionStatus, RoleNote, useAction } from "../m37/common";
import { platformLabel } from "../../lib/format";
import { ChannelGrowth } from "../m45/ChannelGrowth";
import { ChannelFound } from "../m45/ChannelFound";
import { NextSteps } from "../m45/NextSteps";
import { FoundLater, OriginOf, useOrigins } from "../m45/ResultOrigin";

const KIND = { click: "Click", qualified: "Qualified visit", conversion: "Result", reversal: "Result taken back", opt_out: "The visitor does not want to be measured" } as const;
/** The choice "nobody knows which piece": never the name of a journey. */
const UNKNOWN = "?";

const count = (n: number, one: string) => `${n} ${n === 1 ? one : `${one}s`}`;

export function JourneyResults({ brandId }: { brandId: string }) {
  const [days, setDays] = useState(30);
  const load = useCallback(() => conversionsApi.report(brandId, period(days).start, period(days).end), [brandId, days]);
  const { state, refresh } = useSandbox<ConversionReport>("connected-sandbox", load);
  const roles = useActorRoles("connected-sandbox");
  const r = state.data;
  return (
    <>
    <section className="card" data-testid="journey-results" aria-labelledby="journey-results-h">
      <div className="card-head">
        <div>
          <h2 id="journey-results-h">Results of published pieces</h2>
          <p>Clicks and results of registered journeys. The same event never counts twice.</p>
        </div>
        <label className="field">
          <span>Period</span>
          <select className="select" value={days} onChange={(e) => setDays(Number(e.target.value))} data-testid="journey-days">
            <option value={1}>Today</option>
            <option value={7}>7 days</option>
            <option value={30}>30 days</option>
          </select>
        </label>
      </div>
      <div className="card-body stack">
        {state.error ? <ActionError error={state.error} testId="journey-error" /> : null}
        {!r && !state.error ? <p className="small muted" role="status">Loading the results…</p> : null}
        {r ? <Results r={r} brandId={brandId} onDone={refresh} /> : null}
        {r && roles && !roles.includes("client_viewer") ? <Suggestions key={JSON.stringify(r.totals)} brandId={brandId} /> : null}
      </div>
    </section>
    {roles && !roles.includes("client_viewer") ? <><ChannelGrowth brandId={brandId} /><NextSteps brandId={brandId} /><ChannelFound brandId={brandId} /></> : null}
    </>
  );
}

/** What the figures suggest for the next pieces, by a fixed rule. A person proposes, another one approves in the Learning Center. */
function Suggestions({ brandId }: { brandId: string }) {
  const load = useCallback(() => conversionsApi.suggestions(brandId), [brandId]);
  const { state, refresh } = useSandbox<ResultLearningView>("connected-sandbox", load);
  const block = roleBlock(useActorRoles("connected-sandbox"), ROLE_REQUIREMENTS.learningProposer);
  const act = useAction();
  const reading = useClientRead();
  const v = state.data;
  const propose = (g: ResultGroup, f: ResultFinding) =>
    act
      .run(async () => {
        const got = await conversionsApi.suggest({ brand_id: brandId, job_id: f.job_id, how: g.how }, intentKey("result-learning"));
        return `The proposal is stored: ${humanize(got.status).toLowerCase()}. Nothing changes before another person approves it.`;
      })
      .then((ok) => {
        if (ok) refresh();
      });
  return (
    <section className="stack" aria-labelledby="journey-learning-h" data-testid="journey-learning">
      <h3 id="journey-learning-h" style={{ margin: 0 }}>What the results suggest</h3>
      {state.error ? <ActionError error={state.error} testId="journey-learning-load" /> : null}
      {!v && !state.error ? <p className="small muted" role="status">Loading what the results suggest…</p> : null}
      {v ? <p className="small muted" style={{ margin: 0 }}>{v.rule} All visits counted so far are used, not only those of the period above.</p> : null}
      {v && !v.groups.length ? <p className="small muted" style={{ margin: 0 }} data-testid="journey-learning-empty">No visit was counted yet, so nothing is suggested.</p> : null}
      {v?.groups.map((g) => (
        <div key={`${g.platform}-${g.how}`} className="stack" style={{ gap: 6, overflowWrap: "anywhere" }} data-testid="journey-learning-group" data-state={g.state} data-how={g.how}>
          <strong className="small">{platformLabel(g.platform)} · {HOW[g.how].title}</strong>
          <span className="small">{g.text}</span>
          {g.findings.map((f) => (
            <div key={f.job_id} className="stack" style={{ gap: 6 }} data-testid="journey-learning-finding">
              <span className="small"><strong>{f.topic}</strong>: {f.text}</span>
              {reading && !f.proposal ? null : f.proposal ? (
                <span className="small" data-testid="journey-learning-status">
                  Proposal: {humanize(f.proposal.status).toLowerCase()}. <Link href="/learning">Open the Learning Center</Link>
                </span>
              ) : (
                <div className="btn-row">
                  <button type="button" className="btn btn-sm" disabled={!!block || act.busy} onClick={() => void propose(g, f)} data-testid="journey-learning-propose">
                    Propose more topics like this
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>
      ))}
      {!reading && v?.groups.some((g) => g.findings.some((f) => !f.proposal)) ? <RoleNote reason={block} testId="journey-learning-role" /> : null}
      <ActionStatus a={act} testId="journey-learning" />
    </section>
  );
}

const day = (iso: string) => formatUtc(`${iso}T00:00:00.000Z`).replace(/,? 00:00.*$/, "");

/** The next four weeks, apart from every counted figure: with its range, its assumption and how the one before turned out, or why there is none. */
function Estimates({ r }: { r: ConversionReport }) {
  return (
    <section className="stack" aria-labelledby="journey-estimate-h" data-testid="journey-estimates" style={{ gap: 6, overflowWrap: "anywhere" }}>
      <h3 id="journey-estimate-h" style={{ margin: 0 }}>Estimate for the next four weeks</h3>
      {r.estimates.length ? <p className="small muted" style={{ margin: 0 }}>An estimate, not a result. It is in none of the figures, it is no promise, and it does not say which piece brings the results.</p>
        : <p className="small" style={{ margin: 0 }} data-testid="journey-estimate-none">There is no estimate yet, because no click or result of a published piece has been counted for this brand; it takes eight full weeks of counting with enough results in them.</p>}
      {r.estimates.map((e) => (
        <div key={e.how} className="stack small" style={{ gap: 4 }} data-testid="journey-estimate" data-how={e.how} data-state={e.state}>
          <span><strong>{HOW[e.how].title}</strong>{e.state === "estimated" ? `, ${day(e.start)} to ${day(e.end)}` : ""}: {e.text}</span>
          {e.state === "estimated" ? <span>It assumes: {e.assumption}</span> : null}
          {e.before ? (
            <span data-testid="journey-estimate-before">
              Four weeks ago the same rule said {e.before.value} ({e.before.low} to {e.before.high}). {count(e.before.came, "result")} came: {e.before.inside ? "inside that range." : "outside that range."}
            </span>
          ) : null}
        </div>
      ))}
    </section>
  );
}

function Results({ r, brandId, onDone }: { r: ConversionReport; brandId: string; onDone: () => void }) {
  return (
    <>
      <div className="grid grid-kpi">
        {r.totals.map((t) => (
          <div key={t.how} className="card" data-testid="journey-total" data-how={t.how}>
            <div className="card-body">
              <strong className="small">{HOW[t.how].title}</strong>
              <p style={{ margin: "0.3rem 0" }}>
                {count(t.clicks, "click")} · {count(t.conversions, "result")}{t.taken_back ? ` · ${t.taken_back} taken back` : ""}
              </p>
              <span className="small muted">{HOW[t.how].note}</span>
            </div>
          </div>
        ))}
      </div>
      <Estimates r={r} />
      {r.journeys.length ? (
        <ul className="list" style={{ margin: 0, padding: 0 }}>
          {r.journeys.map((j) => (
            <li key={j.journey} className="list-row" data-testid="journey-row" data-journey={j.journey}>
              <div className="stack" style={{ gap: 4, minWidth: 0, overflowWrap: "anywhere" }}>
                <strong>
                  {j.name} {j.practice ? <span className="badge badge-warn">practice, not real</span> : null} {j.stopped ? <span className="badge badge-hold">not counting</span> : null}
                </strong>
                <span className="small">
                  {platformLabel(j.platform)}: {j.piece} → {j.destination}
                </span>
                {j.figures.length ? (
                  j.figures.map((f) => (
                    <span key={f.how} className="small">
                      {HOW[f.how].title}: {count(f.clicks, "click")}, {count(f.conversions, "result")}{f.taken_back ? `, ${f.taken_back} taken back` : ""}
                      {f.last_at ? ` · last ${formatUtc(f.last_at)}` : ""}
                    </span>
                  ))
                ) : (
                  <span className="small muted">Nothing was reported in this period.</span>
                )}
                {j.qualified.map((q) => {
                  const d = r.definitions.find((x) => x.definition === q.definition);
                  return (
                    <span key={`${q.how}-${q.definition}`} className="small" data-testid="journey-qualified">
                      {HOW[q.how].title}: {count(q.visits, "qualified visit")} ({d?.label ?? "definition"}{d && !d.in_force ? `, definition recorded ${formatUtc(d.recorded_at)}, no longer in force` : ""})
                    </span>
                  );
                })}
                {j.helped.map((h) => (
                  <span key={h.how} className="small" data-testid="journey-helped">
                    {HOW[h.how].title}: helped with {count(h.results, "result")} that {h.results === 1 ? "counts" : "count"} for another piece.
                  </span>
                ))}
                {j.helped_by.map((h) => (
                  <span key={`${h.how}-${h.journey}`} className="small muted" data-testid="journey-helped-by">
                    {HOW[h.how].title}: before {count(h.results, "result")}, the visit also came through “{h.name}”. {h.results === 1 ? "It is" : "They are"} counted once, here.
                  </span>
                ))}
                {j.paths.map((p) => <Path key={p.how} p={p} />)}
                {j.stopped ? <span className="small">Not counting now: {j.stopped}.</span> : <span className="small muted">Counts until {j.expires_on}.</span>}
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <p className="small muted" style={{ margin: 0 }} data-testid="journey-empty">
          No journey is registered. A journey joins a published piece, the page it links to and the consent to measure.
        </p>
      )}
      <Definition r={r} />
      <UnknownOrigin u={r.unknown} brandId={brandId} />
      {r.opted_out ? (
        <p className="small muted" style={{ margin: 0 }} data-testid="journey-opted-out">
          {count(r.opted_out, "visit")} asked not to be measured in this period. {r.opted_out === 1 ? "It is" : "They are"} in none of the figures.
        </p>
      ) : null}
      {r.sources.map((s) => (
        <p key={s.source} className="small" style={{ margin: 0, overflowWrap: "anywhere" }} data-testid="journey-source">
          Source {s.source} ({s.provider}): {s.key_present ? "its key is set on this server." : `this server has no key named ${s.key_ref}, so nothing is accepted from it.`}
        </p>
      ))}
      <OwnRecordsOnly>
        <div className="btn-row">
          <Link className="btn btn-sm" href="/policy">Register a page, source or journey</Link>
        </div>
        <RecordEvent r={r} brandId={brandId} onDone={onDone} />
      </OwnRecordsOnly>
    </>
  );
}

/** Which registered pages visits opened next, as sums. What few visits did is not listed, so that nobody can be followed. */
function Path({ p }: { p: ConversionReport["journeys"][number]["paths"][number] }) {
  const plain = (u: string) => u.replace(/^https:\/\//, "");
  return (
    <details data-testid="journey-path" data-how={p.how}>
      <summary className="small">{HOW[p.how].title}: {count(p.visits, "visit")} went on to another page</summary>
      <div className="stack" style={{ gap: 4, marginTop: "0.4rem" }}>
        {p.pages.map((x) => <span key={x.page} className="small" data-testid="journey-path-page">{plain(x.page)}: {count(x.visits, "visit")}</span>)}
        {p.moves.map((x) => <span key={`${x.came_from} ${x.page}`} className="small muted" data-testid="journey-path-move">{plain(x.came_from)} → {plain(x.page)}: {count(x.visits, "visit")}</span>)}
        <span className="small muted">
          {p.rare ? `${count(p.rare, "page")} opened by fewer than 5 visits ${p.rare === 1 ? "is" : "are"} not listed. ` : ""}Only registered pages of one visit are counted. Whether somebody came back is not known.
        </span>
      </div>
    </details>
  );
}

function Definition({ r }: { r: ConversionReport }) {
  const d = r.definitions.find((x) => x.in_force);
  return (
    <p className="small muted" style={{ margin: 0, overflowWrap: "anywhere" }} data-testid="journey-definition">
      {d ? `A qualified visit is counted as “${d.label}”: ${d.meaning} Recorded ${formatUtc(d.recorded_at)}. Its code for the website is ${d.definition}.` : "What a qualified visit is has not been recorded and approved, so none is counted."}
    </p>
  );
}

/** Results whose piece nobody knows: named as such, and in no other figure. */
function UnknownOrigin({ u, brandId }: { u: ConversionReport["unknown"]; brandId: string }) {
  const o = useOrigins(brandId);
  const all = u.reported + u.by_hand + u.taken_back;
  if (!all) return null;
  return (
    <details data-testid="journey-unknown">
      <summary>
        Origin unknown: {count(u.reported + u.by_hand, "result")}{u.taken_back ? ` · ${u.taken_back} taken back` : ""}
      </summary>
      <div className="stack" style={{ gap: 6, marginTop: "0.6rem", overflowWrap: "anywhere" }}>
        <p className="small muted" style={{ margin: 0 }}>
          Nobody knows which piece these came from. They count for no piece and are in none of the figures above. {u.reported} reported by a website, {u.by_hand} recorded by a person.
        </p>
        {u.items.map((i) => (
          <div key={i.result_id} className="stack" style={{ gap: 4 }} data-testid="journey-unknown-row">
            <span className="small">
              {formatUtc(i.occurred_at)} · {i.recorded_via === "person" ? i.evidence_ref : i.source}
              {i.reported_as ? ` · reported as “${i.reported_as}”` : ""}
              {i.taken_back ? " · taken back" : ""}
            </span>
            {i.taken_back ? null : <OriginOf o={o} result={i.result_id} at={i.occurred_at} brandId={brandId} />}
          </div>
        ))}
        <FoundLater o={o} />
        {all > u.items.length ? <span className="small muted">The newest {u.items.length} are listed.</span> : null}
      </div>
    </details>
  );
}

function RecordEvent({ r, brandId, onDone }: { r: ConversionReport; brandId: string; onDone: () => void }) {
  const open = r.journeys.filter((j) => !j.stopped);
  const block = roleBlock(useActorRoles("connected-sandbox"), ROLE_REQUIREMENTS.registryAuthor);
  const limit = usePropertyLimit("connected-sandbox", YOUR_PROPERTY);
  const act = useAction();
  const [f, setF] = useState({ journey: "", kind: "click" as keyof typeof KIND, before: "", at: "", evidence: "" });
  const [visit, setVisit] = useState(newVisit);
  const journey = f.journey || (open.length === 1 ? open[0].journey : "");
  const lost = journey === UNKNOWN;
  const rule = r.definitions.find((x) => x.in_force);
  const kinds = (Object.keys(KIND) as (keyof typeof KIND)[]).filter((k) => (lost ? k === "conversion" || k === "reversal" : k !== "qualified" || !!rule));
  const kind = kinds.includes(f.kind) ? f.kind : "conversion";
  const first = kind === "click" || (lost && kind === "conversion"); // nothing has to come before it
  const visits: { event_id: string; visit: string | null; occurred_at: string; evidence_ref: string | null }[] = first ? [] : lost
    ? r.unknown.items.filter((i) => i.recorded_via === "person" && !i.taken_back).map((i) => ({ event_id: i.result_id, visit: null, occurred_at: i.occurred_at, evidence_ref: i.evidence_ref }))
    : openVisits(r.events, journey, kind);
  const prior = visits.find((v) => v.event_id === f.before);
  const missing = !journey || !f.at || f.evidence.trim().length < 3 || (!first && !prior);
  const save = () =>
    act
      .run(async () => {
        const got = await conversionsApi.record(
          { brand_id: brandId, journey: lost ? null : journey, visit: lost ? null : (prior?.visit ?? visit), kind, occurred_at: new Date(f.at).toISOString(), evidence_ref: f.evidence.trim(), reverses: kind === "reversal" ? prior!.event_id : null, definition: kind === "qualified" ? rule!.definition : null },
          intentKey("conversion"),
        );
        return kind === "opt_out" ? "Stored. This visit is in no figure any more, and nothing new of it is accepted." : got.duplicate ? "This event was already recorded. Nothing was counted twice." : got.origin === "unknown" ? "Recorded with an unknown origin. It counts for no piece." : "Recorded and counted once.";
      })
      .then((ok) => {
        if (!ok) return;
        setF({ ...f, before: "", at: "", evidence: "" });
        setVisit(newVisit());
        onDone();
      });
  return (
    <details data-testid="journey-record">
      <summary>Record an event by hand</summary>
      <form
        className="stack"
        style={{ marginTop: "0.6rem" }}
        onSubmit={(e) => {
          e.preventDefault();
          if (!missing && !block && !act.busy) void save();
        }}
      >
        <label className="field">
          <span>Journey</span>
          <select className="select" value={journey} onChange={(e) => setF({ ...f, journey: e.target.value, before: "" })} data-testid="journey-record-journey">
            <option value="">Choose a journey</option>
            {open.map((j) => <option key={j.journey} value={j.journey}>{j.name}</option>)}
            <option value={UNKNOWN}>Nobody knows which piece</option>
          </select>
        </label>
        <label className="field">
          <span>What happened</span>
          <select className="select" value={kind} onChange={(e) => setF({ ...f, kind: e.target.value as keyof typeof KIND, before: "" })} data-testid="journey-record-kind">
            {kinds.map((k) => <option key={k} value={k}>{k === "qualified" ? `${KIND[k]}: ${rule!.label}` : KIND[k]}</option>)}
          </select>
        </label>
        {first ? null : visits.length ? (
          <label className="field">
            <span>{kind === "reversal" ? "Which result" : kind === "opt_out" ? "Which visit" : "After which click"}</span>
            <select className="select" value={f.before} onChange={(e) => setF({ ...f, before: e.target.value })} data-testid="journey-record-before">
              <option value="">Choose one</option>
              {visits.map((v) => <option key={v.event_id} value={v.event_id}>{formatUtc(v.occurred_at)} · {v.evidence_ref}</option>)}
            </select>
          </label>
        ) : (
          <p className="small muted" style={{ margin: 0 }}>No {kind === "reversal" ? "result" : "click"} recorded by hand is open in this period.</p>
        )}
        <label className="field">
          <span>When</span>
          <input className="input" type="datetime-local" value={f.at} onChange={(e) => setF({ ...f, at: e.target.value })} data-testid="journey-record-at" />
        </label>
        <label className="field">
          <span>Where it is recorded</span>
          <input className="input" maxLength={300} value={f.evidence} onChange={(e) => setF({ ...f, evidence: e.target.value })} data-testid="journey-record-evidence" />
          <span className="field-hint">For example the export of the shop. Never the name, address or number of a person.</span>
        </label>
        <div className="btn-row">
          <button type="submit" className="btn btn-sm btn-primary" disabled={missing || !!block || act.busy} data-testid="journey-record-go">Record this event</button>
        </div>
        <RoleNote reason={block ?? limit} testId="journey-record-role" />
        <ActionStatus a={act} testId="journey-record" />
      </form>
    </details>
  );
}
