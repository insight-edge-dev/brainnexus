"use client";

/** Mission 45: what happens with a plan. Which priorities stand against each other and who decided it, the list of each day as it was, and the
 *  ways to do the plan with the pieces this brand really finished. Every number is counted by the backend; what nobody measured is said. */
import { useCallback, useState } from "react";
import type { DayPlans, PlanScenarios, PlanWay, Priority, PriorityQuestion, PriorityQuestions, Rhythm } from "../../contracts/generated";
import { strategyApi, type Where } from "../../lib/content-strategy";
import { formatUtc, platformLabel } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { newKey } from "../forms/shared";
import { ActionStatus, ReasonDialog, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { ToneBadge } from "../m41ld/common";
import { EmptyState } from "../ui/primitives";

export const day = (iso: string) => new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });

const ENDED = { both: "Both go on.", withdrawn: "The question was taken back." } as const;
const endText = (q: PriorityQuestion) => (q.outcome === "first" ? `“${q.first}” comes first.` : q.outcome === "second" ? `“${q.second}” comes first.` : q.outcome ? ENDED[q.outcome] : "");
type Outcome = NonNullable<PriorityQuestion["outcome"]>;

export function QuestionsPart({ mode, tenant, items, onChanged }: { mode: ApiMode; tenant: string | null; items: Priority[]; onChanged: () => void }) {
  const load = useCallback(() => strategyApi.questions(tenant), [tenant]);
  const r = useSandbox<PriorityQuestions>(mode, load);
  const a = useAction();
  const [asking, setAsking] = useState(false);
  const [ending, setEnding] = useState<{ q: PriorityQuestion; outcome: Outcome } | null>(null);
  const changed = () => { r.refresh(); onChanged(); };
  const label = (o: Outcome, q: PriorityQuestion) => (o === "first" ? `“${q.first}” first` : o === "second" ? `“${q.second}” first` : o === "both" ? "Both go on" : "Take the question back");
  return (
    <div className="stack" data-testid="questions">
      <h3 style={{ margin: 0 }}>Priorities against each other</h3>
      <ActionStatus a={a} testId="question" />
      <SectionGate state={r.state} retry={r.retry} what="The questions" testId="questions-state" rows={1}>
        {(d) => (
          <>
            {d.open.length ? (
              <ul className="list">
                {d.open.map((q) => (
                  <li key={q.question_id} className="list-row" data-testid="question-open" style={{ display: "block" }}>
                    <div className="list-title" style={{ whiteSpace: "normal" }}>{q.question}</div>
                    <div className="list-sub" style={{ whiteSpace: "normal" }}>“{q.first}” or “{q.second}”. Asked by {q.opened_by}, {formatUtc(q.opened_at)}. Seen in: {q.evidence}</div>
                    {q.gone.length ? <div className="small">{q.gone.map((g) => `“${g}” is not on the list any more.`).join(" ")}</div> : null}
                    {q.waits_for ? <div className="small muted">Waits for {q.waits_for}.</div> : null}
                    <div className="btn-row mt-2">
                      {q.can.decide ? (["first", "second", "both"] as const).map((o) => <button key={o} type="button" className="btn btn-sm" style={{ whiteSpace: "normal" }} disabled={a.busy} onClick={() => setEnding({ q, outcome: o })} data-testid={`question-${o}`}>{label(o, q)}</button>) : null}
                      {q.can.take_back ? <button type="button" className="btn btn-sm" disabled={a.busy} onClick={() => setEnding({ q, outcome: "withdrawn" })} data-testid="question-withdrawn">Take the question back</button> : null}
                    </div>
                  </li>
                ))}
              </ul>
            ) : <p className="small muted" style={{ margin: 0 }}>No open question.</p>}
            {asking ? (
              <AskForm items={items} busy={a.busy} onCancel={() => setAsking(false)} onSend={(v) => a.run(async () => { await strategyApi.ask(tenant, v, newKey()); setAsking(false); changed(); return "The question is open. Another person decides it."; })} />
            ) : d.can_ask && items.length > 1 ? <div><button type="button" className="btn btn-sm" onClick={() => setAsking(true)} data-testid="question-ask">Ask which one comes first</button></div> : null}
            {d.ended.length ? (
              <details data-testid="questions-ended">
                <summary>Decided ({d.ended.length})</summary>
                <ul>{d.ended.map((q) => <li key={q.question_id} className="small">{q.question} {endText(q)} {q.decided_by}, {formatUtc(q.decided_at)}: {q.reason}</li>)}</ul>
              </details>
            ) : null}
          </>
        )}
      </SectionGate>
      {ending ? (
        <ReasonDialog title={label(ending.outcome, ending.q)} confirmLabel={ending.outcome === "withdrawn" ? "Take it back" : "Decide"} busy={a.busy} onCancel={() => setEnding(null)}
          onConfirm={(reason) => { const e = ending; setEnding(null); void a.run(async () => { await strategyApi.endQuestion(tenant, e.q.question_id, e.outcome, reason, newKey()); changed(); return e.outcome === "withdrawn" ? "The question is taken back." : "It is decided."; }); }}>
          <p style={{ margin: 0 }}>{ending.q.question}</p>
        </ReasonDialog>
      ) : null}
    </div>
  );
}

function AskForm({ items, busy, onCancel, onSend }: { items: Priority[]; busy: boolean; onCancel: () => void; onSend: (v: { first: string; second: string; question: string; evidence: string }) => void }) {
  const [v, setV] = useState({ first: "", second: "", question: "", evidence: "" });
  const pick = (k: "first" | "second", title: string) => (
    <label className="field" style={{ flex: "1 1 14rem" }}><span>{title}</span>
      <select className="input" value={v[k]} onChange={(e) => setV({ ...v, [k]: e.target.value })} data-testid={`ask-${k}`}>
        <option value="">Choose…</option>
        {items.map((x) => <option key={x.ref} value={x.ref} disabled={x.ref === v[k === "first" ? "second" : "first"]}>{x.title}, {x.brand_name}</option>)}
      </select></label>
  );
  const ready = v.first && v.second && v.question.trim().length > 2 && v.evidence.trim().length > 2;
  return (
    <form className="stack" data-testid="ask-form" onSubmit={(e) => { e.preventDefault(); if (ready && !busy) onSend(v); }}>
      <div className="btn-row">{pick("first", "The one")}{pick("second", "The other")}</div>
      <label className="field"><span>What stands against each other?</span><input className="input" value={v.question} maxLength={500} onChange={(e) => setV({ ...v, question: e.target.value })} data-testid="ask-question" /></label>
      <label className="field"><span>Where can that be seen?</span><input className="input" value={v.evidence} maxLength={1000} onChange={(e) => setV({ ...v, evidence: e.target.value })} data-testid="ask-evidence" /></label>
      <div className="btn-row">
        <button type="submit" className="btn btn-primary btn-sm" disabled={!ready || busy} data-testid="ask-send">Ask</button>
        <button type="button" className="btn btn-sm" onClick={onCancel}>Close</button>
      </div>
    </form>
  );
}

const WAY = { as_planned: "As planned", as_measured: "As many as were really finished", later: "All pieces, but later" } as const;
const rhythm = (c: Rhythm[]) => c.filter((x) => x.posts_per_week).map((x) => `${platformLabel(x.platform)} ${x.posts_per_week}`).join(", ") || "less than one piece a week";

/** `onUse` puts the rhythm of one way into the form of a new version; nothing is changed by looking. */
export function WaysCard({ mode, where, onUse }: { mode: ApiMode; where: Where; onUse: ((channels: Rhythm[]) => void) | null }) {
  const { brand_id, tenant_id } = where;
  const load = useCallback(() => strategyApi.scenarios({ brand_id, tenant_id }), [brand_id, tenant_id]);
  const r = useSandbox<PlanScenarios>(mode, load);
  const a = useAction();
  const [keeping, setKeeping] = useState<PlanWay | null>(null);
  return (
    <section className="card card-pad stack" data-testid="plan-ways" aria-labelledby="plan-ways-title">
      <h2 id="plan-ways-title" style={{ margin: 0 }}>Can this plan be done?</h2>
      <ActionStatus a={a} testId="forecast" />
      <SectionGate state={r.state} retry={r.retry} what="The ways to do the plan" testId="plan-ways-state" rows={2}>
        {(d) => (
          <>
            <p style={{ margin: 0 }} data-testid="plan-measured">
              {d.measured.why_not ?? `This brand had ${d.measured.pieces} approved pieces in the last ${d.measured.days} days, ${d.measured.per_week} a week.`}
              {d.version ? ` Version ${d.version}, ${day(d.first_day ?? "")} to ${day(d.last_day ?? "")}:` : " There is no plan yet to compare it with."}
            </p>
            {d.ways.length ? (
              <ul className="list">
                {d.ways.map((w) => (
                  <li key={w.way} className="list-row" data-testid="plan-way" data-way={w.way} style={{ display: "block" }}>
                    <div className="row" style={{ flexWrap: "wrap", gap: "0.5rem" }}>
                      <span className="list-title">{WAY[w.way]}</span>
                      <ToneBadge tone={w.fits === null ? "idle" : w.fits ? "ok" : "warn"}>{w.fits === null ? "Not measured" : w.fits ? "Can be done" : "More than was finished"}</ToneBadge>
                    </div>
                    <div className="list-sub" style={{ whiteSpace: "normal" }}>{w.pieces} pieces until {day(w.last_day)}. A week: {rhythm(w.channels)}.</div>
                    <div className="small">What it costs: {w.gives_up}</div>
                    {d.can_keep ? (
                      <div className="btn-row mt-2">
                        <button type="button" className="btn btn-sm" disabled={a.busy} onClick={() => setKeeping(w)} aria-label={`Keep as the forecast: ${WAY[w.way]}`} data-testid={`way-keep-${w.way}`}>Keep as the forecast</button>
                        {onUse && w.way !== "as_planned" && w.channels.length ? <button type="button" className="btn btn-sm" onClick={() => onUse(w.channels)} aria-label={`Write this rhythm into a version: ${WAY[w.way]}`} data-testid={`way-use-${w.way}`}>Write this rhythm into a version</button> : null}
                      </div>
                    ) : null}
                  </li>
                ))}
              </ul>
            ) : null}
            <p className="small" style={{ margin: 0 }} data-testid="plan-balance">
              {d.balance.pieces ? `Pages with the brand's name got ${d.balance.measured}% of ${d.balance.pieces} pieces` : "No piece says yet for which kind of page it was"}
              {d.balance.wanted === null ? "; the plan names no share." : `; the plan wants ${d.balance.wanted}%.`}
              {d.balance.unknown ? ` ${d.balance.unknown} without a page are not counted.` : ""}
              {d.balance.far_off ? <strong> That is far from the plan.</strong> : null}
            </p>
            {d.forecasts.length ? (
              <div>
                <h3 style={{ margin: 0 }}>Forecasts</h3>
                <ul className="list">
                  {d.forecasts.map((f) => (
                    <li key={f.forecast_id} className="list-row" data-testid="plan-forecast" style={{ display: "block" }}>
                      <div className="list-title" style={{ whiteSpace: "normal" }}>{f.pieces} pieces until {day(f.last_day)}: {f.came} came{f.over ? "" : `, ${f.expected_by_now} expected by now`}</div>
                      <div className="list-sub" style={{ whiteSpace: "normal" }}>{WAY[f.way]}, version {f.strategy_version}. {f.kept_by}, {formatUtc(f.kept_at)}: {f.reason}</div>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
            {keeping && d.strategy_id ? (
              <ReasonDialog title={`Keep as the forecast: ${WAY[keeping.way]}`} confirmLabel="Keep it" busy={a.busy} reasonLabel="Why this way?" onCancel={() => setKeeping(null)}
                onConfirm={(reason) => { const w = keeping, id = d.strategy_id as string; setKeeping(null); void a.run(async () => { await strategyApi.keepForecast(where, id, w.way, reason, newKey()); r.refresh(); return "The forecast is kept. What comes is counted beside it."; }); }}>
                <p style={{ margin: 0 }}>{keeping.pieces} pieces until {day(keeping.last_day)}. {keeping.gives_up}</p>
              </ReasonDialog>
            ) : null}
          </>
        )}
      </SectionGate>
    </section>
  );
}

export function DaysCard({ mode, where }: { mode: ApiMode; where: Where }) {
  const { brand_id, tenant_id } = where;
  const load = useCallback(() => strategyApi.days({ brand_id, tenant_id }), [brand_id, tenant_id]);
  const r = useSandbox<DayPlans>(mode, load);
  const a = useAction();
  return (
    <section className="card card-pad stack" data-testid="plan-days" aria-labelledby="plan-days-title">
      <h2 id="plan-days-title" style={{ margin: 0 }}>Day by day</h2>
      <p className="small muted" style={{ margin: 0 }}>Kept once a day by itself: what was due, what was missing and what stood against it.</p>
      <ActionStatus a={a} testId="days" />
      <SectionGate state={r.state} retry={r.retry} what="The kept days" testId="plan-days-state" rows={1}>
        {(d) => (
          <>
            {d.days.length ? d.days.map((x) => (
              <details key={x.day} data-testid="plan-day">
                <summary>{day(x.day)}: {x.items.length} on the list{x.steps ? `, ${x.done} of ${x.steps} ${x.steps === 1 ? "step" : "steps"} done` : ""}</summary>
                <ul>
                  {x.items.map((i) => (
                    <li key={i.ref} className="small">
                      <strong>{i.title}</strong>, {i.owner_name ?? "nobody yet"}{i.due ? `, until ${day(i.due)}` : ""}.{" "}
                      {[...i.gaps, ...i.waits_for.map((w) => `Waited for “${w}”.`), ...i.conflicts.map((c) => `${c.text} Seen in ${c.evidence}.`)].join(" ")}
                    </li>
                  ))}
                </ul>
                <p className="small muted" style={{ margin: 0 }}>Kept by {x.kept_by.startsWith("system:") ? "the system" : x.kept_by}, {formatUtc(x.kept_at)}{x.version > 1 ? `, ${x.version} times that day` : ""}.</p>
              </details>
            )) : <EmptyState icon="clock" title="No day is kept yet" />}
            <div><button type="button" className="btn btn-sm" disabled={a.busy} onClick={() => a.run(async () => { const n = await strategyApi.keepDay(where, newKey()); r.refresh(); return n.kept ? "Today's list is kept as it is now." : "Nothing changed since the last time."; })} data-testid="day-keep">Keep today&apos;s list now</button></div>
          </>
        )}
      </SectionGate>
    </section>
  );
}
