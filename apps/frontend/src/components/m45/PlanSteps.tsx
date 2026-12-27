"use client";

/** Mission 45: who does what for which goal, until when. The steps belong to the approved content strategy: a change is a new version
 *  that another person approves. One list shows them in one order with the goals of the properties and the launches that are still open, for all clients
 *  or for the own brands; nothing is decided here. */
import Link from "next/link";
import { useCallback, useState } from "react";
import type { PlanPerson, PlanStep, Priorities, Priority, Step } from "../../contracts/generated";
import { METRICS, lines, strategyApi } from "../../lib/content-strategy";
import { humanize } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { SectionGate } from "../m41/common";
import { ToneBadge } from "../m41ld/common";
import { EmptyState } from "../ui/primitives";

const STATE = { open: ["warn", "Not complete"], late: ["bad", "Late"], this_week: ["warn", "This week"], later: ["idle", "Later"], stopped: ["bad", "Stopped"] } as const;
const day = (iso: string) => new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });

const KIND = { step: "Step of the strategy", goal: "Goal", launch: "Launch" } as const;
const pageOf = (x: Priority) => `${x.kind === "step" ? "/workspace/strategy" : "/onboarding"}?tenant=${encodeURIComponent(x.tenant_id)}&brand=${encodeURIComponent(x.brand_id)}`;
const measure = (x: PlanStep | Priority) => (x.metric === "open points" ? "Done when no point is open." : `Measured by ${humanize(x.metric).toLowerCase()}${x.target === null ? ", no target" : `, target ${x.target}${"unit" in x && x.unit ? ` ${x.unit}` : ""}`}.`);

function StepRow({ x, all }: { x: PlanStep | Priority; all?: { clients: boolean } }) {
  const p = all && "kind" in x ? x : null;
  return (
    <li className="list-row" data-testid="plan-step" data-state={x.state} style={{ alignItems: "flex-start" }}>
      <div className="grow" style={{ display: "flex", flexWrap: "wrap", alignItems: "flex-start", gap: 12, minWidth: 0 }}>
      <ToneBadge tone={STATE[x.state][0]}>{STATE[x.state][1]}</ToneBadge>
      <div style={{ flex: "1 1 180px", minWidth: 0 }}>
        <div className="list-title" style={{ whiteSpace: "normal" }}>{x.title}</div>
        <div className="list-sub" style={{ whiteSpace: "normal" }}>
          {p ? `${KIND[p.kind]}. ${all?.clients ? `${p.client_name}, ` : ""}${p.brand_name}. ` : ""}{x.owner_name ?? "Nobody yet"}, {x.due ? `until ${day(x.due)}` : "no date"}. {p?.kind === "launch" ? "" : "For: "}{x.goal}. {measure(x)}
        </div>
        {p?.gaps.map((g) => <div key={g} className="small" data-testid="plan-gap"><strong>{g}</strong></div>)}
        {x.conflicts.map((c) => (
          <div key={c.text} className="small" data-testid="plan-conflict"><strong>{c.text}</strong> <span className="muted">Seen in {c.evidence}.</span></div>
        ))}
      </div>
      </div>
      {p ? <Link className="btn btn-sm" href={pageOf(p)} aria-label={`Open: ${p.title}, ${p.brand_name}`}>Open</Link> : null}
    </li>
  );
}

export function PlanSteps({ items }: { items: PlanStep[] }) {
  return (
    <section className="card card-pad stack" data-testid="plan-steps" aria-labelledby="plan-steps-title">
      <h2 id="plan-steps-title" style={{ margin: 0 }}>What is to be done</h2>
      {items.length ? (
        <>
          <ul className="list">{items.map((x) => <StepRow key={x.title} x={x} />)}</ul>
          <p className="small muted" style={{ margin: 0 }}>A finished step leaves this list with the next approved version.</p>
        </>
      ) : <EmptyState icon="check" title="The approved strategy names no steps">Write a new version and say who does what until when.</EmptyState>}
    </section>
  );
}

/** With `own` the list has the brands of one client (null: the client of the person who is signed in); without it, all clients. */
export function PrioritiesCard({ mode, own }: { mode: ApiMode; own?: { tenant: string | null } }) {
  const tenant = own?.tenant ?? null, clients = !own;
  const load = useCallback(() => (clients ? strategyApi.priorities() : strategyApi.ownPriorities(tenant)), [clients, tenant]);
  const r = useSandbox<Priorities>(mode, load);
  return (
    <section className="card card-pad stack" data-testid="priorities" aria-labelledby="priorities-title">
      <h2 id="priorities-title" style={{ margin: 0 }}>{clients ? "What comes first, over all clients" : "What comes first, over all brands"}</h2>
      <SectionGate state={r.state} retry={r.retry} what="The list" testId="priorities-state" rows={2}>
        {(d) => (
          <>
            {d.items.length ? <ul className="list">{d.items.map((x: Priority) => <StepRow key={`${x.brand_id}|${x.kind}|${x.property_id}|${x.title}`} x={x} all={{ clients }} />)}</ul>
              : <EmptyState icon="check" title="No step, no goal and no open launch yet" />}
            <p className="small muted" style={{ margin: 0 }}>{d.incomplete ? `${d.incomplete} without a person or a date ${d.incomplete === 1 ? "stands" : "stand"} at the top. ` : ""}{d.more ? `${d.more} later entries are not shown. ` : ""}{d.brands_without_steps} {d.brands_without_steps === 1 ? "brand has" : "brands have"} no approved steps.</p>
          </>
        )}
      </SectionGate>
    </section>
  );
}

export function StepsField({ steps, goals, team, onChange }: { steps: Step[]; goals: string[]; team: PlanPerson[]; onChange: (v: Step[]) => void }) {
  const change = (i: number, v: Partial<Step>) => onChange(steps.map((x, n) => (n === i ? { ...x, ...v } : x)));
  const move = (i: number) => onChange(steps.map((x, n) => (n === i - 1 ? steps[i] : n === i ? steps[i - 1] : x)));
  const why = !goals.length ? "Write a goal first." : !team.length ? "No active member of the team can be given a step." : null;
  return (
    <fieldset className="fieldset">
      <legend>Steps to the goals, the most important first</legend>
      {steps.map((s, i) => (
        <div key={i} className="stack" data-testid="strategy-step" style={{ paddingBottom: "0.75rem", borderBottom: "1px solid var(--border)" }}>
          <label className="field"><span>Step {i + 1}: what is done</span><input className="input" value={s.title} maxLength={200} onChange={(e) => change(i, { title: e.target.value })} data-testid="step-title" /></label>
          <div className="btn-row">
            <label className="field" style={{ flex: "2 1 12rem" }}><span>For the goal</span>
              <select className="input" value={goals.includes(s.goal) ? s.goal : ""} onChange={(e) => change(i, { goal: e.target.value })} data-testid="step-goal"><option value="">Choose…</option>{goals.map((g) => <option key={g} value={g}>{g}</option>)}</select></label>
            <label className="field" style={{ flex: "1 1 10rem" }}><span>Who does it</span>
              <select className="input" value={s.owner} onChange={(e) => change(i, { owner: e.target.value })} data-testid="step-owner"><option value="">Choose…</option>{team.map((p) => <option key={p.actor_id} value={p.actor_id}>{p.name}</option>)}{s.owner && !team.some((p) => p.actor_id === s.owner) ? <option value={s.owner}>{s.owner} (not in the team any more)</option> : null}</select></label>
            <label className="field" style={{ flex: "1 1 9rem" }}><span>Until</span><input className="input" type="date" value={s.due} onChange={(e) => change(i, { due: e.target.value })} data-testid="step-due" /></label>
            <label className="field" style={{ flex: "1 1 10rem" }}><span>Measured by</span>
              <select className="input" value={s.metric} onChange={(e) => change(i, { metric: e.target.value as Step["metric"] })} data-testid="step-metric">{METRICS.map((m) => <option key={m} value={m}>{humanize(m)}</option>)}</select></label>
            <label className="field" style={{ flex: "1 1 8rem" }}><span>Target, optional</span><input className="input" type="number" min={0} step="any" value={s.target ?? ""} onChange={(e) => change(i, { target: e.target.value === "" ? null : Number(e.target.value) })} data-testid="step-target" /></label>
          </div>
          <div className="btn-row">
            <button type="button" className="btn btn-sm" disabled={i === 0} onClick={() => move(i)} aria-label={`Step ${i + 1}: more important`}>More important</button>
            <button type="button" className="btn btn-sm" onClick={() => onChange(steps.filter((_, n) => n !== i))} aria-label={`Remove step ${i + 1}`}>Remove</button>
          </div>
        </div>
      ))}
      <div className="row" style={{ flexWrap: "wrap", gap: "0.5rem" }}>
        <button type="button" className="btn btn-sm" disabled={!!why || steps.length >= 30} onClick={() => onChange([...steps, { title: "", goal: goals.length === 1 ? goals[0] : "", owner: "", due: "", metric: "views", target: null }])} data-testid="strategy-add-step">Add a step</button>
        {why ? <span className="small muted" data-testid="step-why">{why}</span> : null}
      </div>
    </fieldset>
  );
}

export function AssumptionsField({ value, onChange }: { value: string[]; onChange: (v: string[]) => void }) {
  const [text, setText] = useState(value.join("\n"));
  return (
    <label className="field">
      <span>What the plan assumes, one per line</span>
      <textarea className="input" rows={2} value={text} placeholder="for example: the shop answers questions within a day" onChange={(e) => { setText(e.target.value); onChange(lines(e.target.value)); }} data-testid="strategy-assumptions" />
    </label>
  );
}
