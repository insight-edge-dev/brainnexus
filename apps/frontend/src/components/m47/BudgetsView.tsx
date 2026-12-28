"use client";

/**
 * /platform/budgets (Mission 47, PROPOSED ADR-0079, beyond RC4; sandbox, pre-T00): the Super Admin sees what real AI content costs, sets limits
 * for everything together, a provider, a client, a brand, a channel, an automation, a kind of content or one piece, stops everything at once, sees what
 * each provider costs (./ProviderMoney), and reads every decision. Every amount and state on
 * this page is the backend's; the database decides about each order.
 */
import Link from "next/link";
import { useCallback, useId, useState, type FormEvent } from "react";
import type { SpendingBudget, SpendingBudgetSet, SpendingBudgetsOut, SpendingDecision, SpendingPastPeriods, SpendingPeriodTotals, SpendingStopSet } from "../../contracts/generated";
import { BUDGET_STATE, BUDGETS_ERROR_TEXT, budgetsApi, CHANGE, EACH, GROUPS, isMore, lastDay, OTHER_CHANGE, percentsOf, renewalText, reservedOf, SCOPES, THIS, valuesText, type Period, type Scope, type SumPeriod } from "../../lib/budgets-client";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { registerErrorText } from "../../lib/multiclient-client";
import { microOf, SPENDING_ERROR_TEXT, usdOf } from "../../lib/spending-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, ConnectedOnly, ReasonDialog, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { EmptyState, KpiCard, Notice, PageHeader } from "../ui/primitives";
import { proven, ProviderMoney, Proven, type Proof } from "./ProviderMoney";

registerErrorText({ ...SPENDING_ERROR_TEXT, ...BUDGETS_ERROR_TEXT });

const PERIODS = ["day", "week", "month"] as const;
const SCOPE_IDS = Object.keys(SCOPES) as Scope[];
const Header = () => <PageHeader eyebrow="Platform" title="Budgets" subtitle="What real AI content costs, what is still free, and the limits you set. When a limit is reached, new orders stop and automations wait." />;

export function BudgetsView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo")
    return (
      <>
        <Header />
        <ConnectedOnly what="The page Budgets" />
      </>
    );
  return <Connected mode={mode} />;
}

type Step = { what: "pause" | "continue" | "remove"; b: SpendingBudget } | { what: "stop" | "release"; provider: string | null; name: string };

function Connected({ mode }: { mode: ApiMode }) {
  const data = useSandbox<SpendingBudgetsOut>(mode, budgetsApi.get);
  const [editing, setEditing] = useState<SpendingBudget | "new" | null>(null);
  const [step, setStep] = useState<Step | null>(null);
  const [changes, setChanges] = useState(0);
  const a = useAction();
  const changed = () => (data.refresh(), setChanges((n) => n + 1));
  return (
    <div className="stack" data-testid="budgets">
      <Header />
      <SectionGate state={data.state} retry={data.retry} what="Budgets" testId="budgets-state" rows={4}>
        {(d) => (
          <>
            <Notice tone="info">
              A budget only limits. The approved limit of this installation stays above it: {d.options.providers.filter((p) => `${p.id}_microcredits` in d.ceilings).map((p) => `${p.name} ${usdOf(d.ceilings[`${p.id}_microcredits` as keyof typeof d.ceilings])}`).join(", ")}, all together {usdOf(d.ceilings.total_microcredits)}, counted from the first order on.
            </Notice>
            <Stops d={d} onStep={(s) => (a.reset(), setStep(s))} />
            {d.not_set.length ? (
              <div className="notice warn" data-testid="budgets-not-set"><div><strong>Not set: {d.not_set.join(", ")}.</strong> There only the approved limit of this installation and each client&apos;s own spending approval count.</div></div>
            ) : null}
            {d.why_not ? <Notice tone="warn">{d.why_not.charAt(0).toUpperCase() + d.why_not.slice(1)}. You can lower and pause here, not raise.</Notice> : null}
            <Overview d={d} />
            {d.waiting.length ? (
              <section className="card" aria-labelledby="budgets-waiting-h" data-testid="budgets-waiting">
                <div className="card-head"><div><h2 id="budgets-waiting-h">Waiting because of a limit</h2><p>They go on by themselves when a new period begins or when you raise the limit. Nothing was ordered for them.</p></div></div>
                <div className="card-body"><ul className="stack" style={{ margin: 0, paddingLeft: "1.1rem" }}>
                  {d.waiting.map((w, i) => <li key={i}><strong>{w.client}</strong> ({w.kind}), since {formatUtc(w.since)}<br /><span className="small muted">{w.reasons.map((r) => `${r.charAt(0).toUpperCase()}${r.slice(1)}.`).join(" ")}</span></li>)}
                </ul></div>
              </section>
            ) : null}
            <ActionStatus a={a} testId="budget-change" />
            {editing ? (
              <BudgetForm key={editing === "new" ? "new" : editing.seq} d={d} old={editing === "new" ? null : editing} a={a} onDone={() => (setEditing(null), changed())} onClose={() => setEditing(null)} />
            ) : (
              <span className="btn-row"><button type="button" className="btn btn-primary" onClick={() => (a.reset(), setEditing("new"))} data-testid="budget-new">Set a budget</button></span>
            )}
            {GROUPS.map((g) => {
              const items = d.budgets.filter((b) => g.scopes.includes(b.scope));
              return (
                <section key={g.id} className="card" aria-labelledby={`budgets-${g.id}`} data-testid={`budgets-${g.id}`}>
                  <div className="card-head"><div><h2 id={`budgets-${g.id}`}>{g.title}</h2><p>{g.text}{g.id === "client" ? <> <Link href="/spending">Spending approvals</Link></> : null}</p></div></div>
                  <div className="card-body stack">
                    {items.length ? items.map((b) => <BudgetRow key={b.seq} b={b} onEdit={() => (a.reset(), setEditing(b), window.scrollTo({ top: 0 }))} onStep={(what) => (a.reset(), setStep({ what, b }))} />)
                      : <p className="small muted" style={{ margin: 0 }} data-testid={`budgets-${g.id}-none`}>No limit set here.</p>}
                  </div>
                </section>
              );
            })}
            <ProviderMoney mode={mode} changes={changes} d={d} onChanged={changed} onStop={(what, provider, name) => (a.reset(), setStep({ what, provider, name }))} />
            <History key={changes} mode={mode} />
            {step ? <StepDialog d={d} step={step} a={a} onDone={() => (setStep(null), changed())} onClose={() => setStep(null)} /> : null}
          </>
        )}
      </SectionGate>
    </div>
  );
}

// ---- the emergency stop --------------------------------------------------------------------------------------------------------------------
function Stops({ d, onStep }: { d: SpendingBudgetsOut; onStep: (s: Step) => void }) {
  return (
    <div className="stack" data-testid="budgets-stops">
      {d.stops.map((s) => (
        <div key={s.provider_id ?? "all"} className="notice bad" role="status" data-testid="budgets-stopped"><div>
          <strong>Emergency stop: {s.name}.</strong> Nothing is ordered{s.provider_id ? " from this provider" : ""}. {s.by}, {formatUtc(s.at)}: {s.reason}<br />
          <button type="button" className="btn btn-sm" style={{ marginTop: 6 }} onClick={() => onStep({ what: "release", provider: s.provider_id, name: s.name })} aria-label={`End the stop: ${s.name}`} data-testid="budgets-release">End the stop</button>
        </div></div>
      ))}
      {d.stops.some((s) => s.provider_id === null) ? null : (
        <span className="btn-row"><button type="button" className="btn btn-danger" onClick={() => onStep({ what: "stop", provider: null, name: "everything" })} data-testid="budgets-stop">Emergency stop</button><span className="small muted">Stops every new paid order at once.</span></span>
      )}
    </div>
  );
}

// ---- what is spent, reserved and left ---------------------------------------------------------------------------------------------------
function Overview({ d }: { d: SpendingBudgetsOut }) {
  const [period, setPeriod] = useState<SumPeriod>("month");
  const t = d.totals.find((x) => x.period === period)!;
  const all = d.budgets.find((b) => b.scope === "global" && b.period === period);
  return (
    <section className="card" aria-labelledby="budgets-overview-h" data-testid="budgets-overview">
      <div className="card-head">
        <div><h2 id="budgets-overview-h">{THIS[period]}</h2><p>From {formatUtc(t.period_start)} to {formatUtc(t.period_end)}. A week begins on Monday.</p></div>
        <span className="btn-row" role="group" aria-label="Time">
          {PERIODS.map((p) => <button key={p} type="button" className="btn btn-sm" aria-pressed={p === period} onClick={() => setPeriod(p)} data-testid={`overview-${p}`}>{THIS[p]}</button>)}
        </span>
      </div>
      <div className="card-body stack">
        <div className="grid grid-kpi">
          <KpiCard label="Spent" icon="spend" value={usdOf(t.spent_microcredits)} note="billed or known" testId="kpi-spent" />
          <KpiCard label="Reserved" icon="clock" value={usdOf(reservedOf(t))} note={reservedNote(t)} testId="kpi-reserved" />
          <KpiCard label="Left" icon="shield" tone={all?.state === "reached" ? "red" : ""} value={all ? usdOf(all.left_microcredits) : <span className="muted">No limit set</span>} note={all ? `of ${usdOf(all.max_microcredits)} ${EACH[period]}` : `for everything together, ${EACH[period]}`} testId="kpi-left" />
        </div>
        <Sums caption="By provider" rows={t.providers} left={(id) => d.budgets.find((b) => b.scope === "provider" && b.provider_id === id && b.period === period)} testId="sums-providers" />
        {t.clients.length ? <Sums caption="By client" rows={t.clients} left={(id) => d.budgets.find((b) => b.scope === "client" && b.client_id === id && b.period === period)} testId="sums-clients" /> : null}
        {t.workflows.length ? <Sums caption="By kind of content" rows={t.workflows} left={(id) => d.budgets.find((b) => b.scope === "workflow" && b.workflow_kind === id && b.period === period)} testId="sums-workflows" /> : null}
        {t.tests.spent_microcredits + reservedOf(t.tests) > 0 ? <p className="small muted" style={{ margin: 0 }} data-testid="sums-tests">Tests and evaluation that belong to no client: {usdOf(t.tests.spent_microcredits)} spent, {usdOf(reservedOf(t.tests))} reserved.</p> : null}
      </div>
    </section>
  );
}

function reservedNote(t: SpendingPeriodTotals): string {
  const parts = [t.held_microcredits ? `${usdOf(t.held_microcredits)} for pieces being made` : null, t.unclear_microcredits ? `${usdOf(t.unclear_microcredits)} unclear, may have been charged` : null].filter(Boolean);
  return parts.length ? parts.join(", ") : "ordered or set aside, not billed yet";
}

function Sums({ caption, rows, left, testId }: { caption: string; rows: SpendingPeriodTotals["providers"]; left: (id: string) => SpendingBudget | undefined; testId: string }) {
  return (
    <div className="table-wrap" tabIndex={0} role="region" aria-label={caption}>
      <table className="table" data-testid={testId}>
        <caption className="small muted" style={{ textAlign: "left" }}>{caption}</caption>
        <thead><tr><th scope="col">Name</th><th scope="col">Spent</th><th scope="col">Reserved</th><th scope="col">Left</th></tr></thead>
        <tbody>
          {rows.map((r) => {
            const b = left(r.id);
            return <tr key={r.id}><th scope="row">{r.name}</th><td>{usdOf(r.spent_microcredits)}</td><td>{usdOf(reservedOf(r))}</td><td>{b ? `${usdOf(b.left_microcredits)} of ${usdOf(b.max_microcredits)}` : <span className="muted">No limit set</span>}</td></tr>;
          })}
        </tbody>
      </table>
    </div>
  );
}

// ---- one budget ---------------------------------------------------------------------------------------------------------------------------
function BudgetRow({ b, onEdit, onStep }: { b: SpendingBudget; onEdit: () => void; onStep: (what: "pause" | "continue" | "remove") => void }) {
  const [past, setPast] = useState<SpendingPastPeriods | null>(null);
  const a = useAction();
  const name = `${b.label}, ${EACH[b.period]}`;
  const st = BUDGET_STATE[b.state];
  const taken = b.max_microcredits - b.left_microcredits;
  return (
    <article className="stack" aria-label={name} data-testid="budget-row" data-scope={b.scope} data-period={b.period} data-state={b.state} style={{ gap: 6, borderBottom: "1px solid var(--line-soft)", paddingBottom: 12 }}>
      <div className="row" style={{ justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
        <h3 style={{ margin: 0 }}>{name}</h3>
        <span className={`badge badge-${st.tone}`}>{st.label}</span>
      </div>
      <progress max={b.max_microcredits} value={Math.min(taken, b.max_microcredits)} aria-label={`${name}: taken`} style={{ width: "100%" }} />
      <p style={{ margin: 0 }}><strong>{usdOf(b.left_microcredits)} left</strong> of {usdOf(b.max_microcredits)}. {usdOf(b.spent_microcredits)} spent, {usdOf(reservedOf(b))} reserved.</p>
      <p className="small muted" style={{ margin: 0 }}>
        {b.per_piece_max_microcredits ? `At most ${usdOf(b.per_piece_max_microcredits)} for one piece. ` : ""}{b.per_video_max_microcredits ? `At most ${usdOf(b.per_video_max_microcredits)} for one video. ` : ""}{b.per_run_max_microcredits ? `At most ${usdOf(b.per_run_max_microcredits)} for one automatic run. ` : ""}{b.warn_percents.length ? `Warnings at ${b.warn_percents.join(", ")} %. ` : "No warnings. "}{renewalText(b)} Last decision: {b.human_name}, {formatUtc(b.created_at)}: {b.reason}
      </p>
      <span className="btn-row">
        <button type="button" className="btn btn-sm" onClick={onEdit} aria-label={`Change: ${name}`} data-testid="budget-edit">Change</button>
        {b.paused ? <button type="button" className="btn btn-sm" onClick={() => onStep("continue")} aria-label={`Continue: ${name}`} data-testid="budget-continue">Continue</button>
          : <button type="button" className="btn btn-sm" onClick={() => onStep("pause")} aria-label={`Pause: ${name}`} data-testid="budget-pause">Pause</button>}
        <button type="button" className="btn btn-sm" onClick={() => onStep("remove")} aria-label={`Remove the limit: ${name}`} data-testid="budget-remove">Remove</button>
        {b.period === "custom" || b.period === "once" ? null : <button type="button" className="btn btn-sm" aria-expanded={!!past} disabled={a.busy} aria-label={`Earlier periods: ${name}`} onClick={() => void (past ? setPast(null) : a.run(async () => setPast(await budgetsApi.periods(b.seq))))} data-testid="budget-periods">Earlier periods</button>}
      </span>
      <ActionStatus a={a} testId="budget-periods" />
      {past ? (
        <ul className="small" data-testid="budget-past">
          {past.items.map((p) => <li key={p.period_start}>From {formatUtc(p.period_start)}: {usdOf(p.used_microcredits)} used of {p.max_microcredits === null ? "no limit" : usdOf(p.max_microcredits)}</li>)}
        </ul>
      ) : null}
    </article>
  );
}

const TEXT: Record<Step["what"], { title: string; label: string; word: string | null; said: string; text: string }> = {
  pause: { title: "Pause spending", label: "Pause now", word: null, said: "Paused. Nothing new is ordered in it.", text: "It works at once. An order that was already sent is still finished and billed. Only a person ends the pause, a new period does not." },
  continue: { title: "Continue spending", label: "Continue in my name", word: "CONTINUE", said: "It goes on.", text: "Orders are possible again up to the amount of this budget." },
  remove: { title: "Remove this limit", label: "Remove in my name", word: "REMOVE", said: "The limit is removed.", text: "After that only your other budgets, the client's own spending approval and the approved limit of this installation count." },
  stop: { title: "Emergency stop", label: "Stop now", word: null, said: "Stopped. Nothing new is ordered.", text: "It works at once. An order that was already sent is still finished and billed. Only a person ends the stop." },
  release: { title: "End the emergency stop", label: "End it in my name", word: "RELEASE", said: "The stop is over.", text: "Orders are possible again inside your budgets. What waited for it goes on by itself." },
};

function StepDialog({ d, step, a, onDone, onClose }: { d: SpendingBudgetsOut; step: Step; a: ReturnType<typeof useAction>; onDone: () => void; onClose: () => void }) {
  const t = TEXT[step.what];
  const [w, setW] = useState<Proof>({ name: "", typed: "", code: "" });
  const ready = !t.word || (w.typed.trim().toUpperCase() === t.word && proven(d, w));
  const go = async (reason: string) => {
    const proof = { reason, full_name: w.name.trim(), confirmation: w.typed.trim(), ...(d.code_needed ? { code: w.code.trim() } : {}) };
    const ok = await a.run(async () => {
      if (!("b" in step)) await (step.what === "stop" ? budgetsApi.stop({ reason, ...forProvider(step.provider) }) : budgetsApi.release({ ...proof, ...forProvider(step.provider) }));
      else if (step.what === "pause") await budgetsApi.pause(step.b.seq, { reason });
      else await budgetsApi[step.what === "continue" ? "resume" : "remove"](step.b.seq, proof);
      return t.said;
    });
    if (ok) onDone();
  };
  return (
    <ReasonDialog title={`${t.title}: ${"b" in step ? `${step.b.label}, ${EACH[step.b.period]}` : step.name}`} confirmLabel={t.label} tone={step.what === "continue" || step.what === "release" ? "primary" : "danger"} busy={a.busy} confirmDisabled={!ready} onConfirm={(r) => void go(r)} onCancel={onClose} reasonLabel="Reason (kept in the history)" testId="budget-step">
      <p style={{ margin: 0 }}>{t.text}</p>
      {t.word ? <Proven d={d} w={w} set={setW} ask={`Type ${t.word} to confirm`} /> : null}
      <ActionStatus a={a} testId="budget-step" />
    </ReasonDialog>
  );
}

const forProvider = (provider: string | null) => (provider ? { provider_id: provider as NonNullable<SpendingStopSet["provider_id"]> } : {});

// ---- setting an amount --------------------------------------------------------------------------------------------------------------------
const plain = (micro: number | null | undefined) => (micro ? usdOf(micro).replace("USD ", "") : "");

function BudgetForm({ d, old, a, onDone, onClose }: { d: SpendingBudgetsOut; old: SpendingBudget | null; a: ReturnType<typeof useAction>; onDone: () => void; onClose: () => void }) {
  const id = useId();
  const [f, setF] = useState({
    scope: (old?.scope ?? "global") as Scope, provider: old?.provider_id ?? "openai", client: old?.client_id ?? "", brand: old?.client_brand_id ?? "", property: old?.client_property_id ?? "", automation: old?.automation_id ?? "", task: old?.task_id ?? "", kind: old?.workflow_kind ?? "shorts",
    period: (old?.period ?? "month") as Period, most: plain(old?.max_microcredits), piece: plain(old?.per_piece_max_microcredits), video: plain(old?.per_video_max_microcredits), run: plain(old?.per_run_max_microcredits), starts: old?.starts_at?.slice(0, 10) ?? "", warn: old ? old.warn_percents.join(", ") : "50, 80", ends: old ? (lastDay(old) ?? "") : "", reason: "",
  });
  const [w, setW] = useState<Proof>({ name: "", typed: "", code: "" });
  const set = (x: Partial<typeof f>) => setF((o) => ({ ...o, ...x }));
  const client = d.options.clients.find((c) => c.client_id === f.client);
  const brand = client?.brands.find((b) => b.brand_id === f.brand);
  const inBrand = ["property", "automation", "task"].includes(f.scope);
  const needs = { client: inBrand || f.scope === "client" || f.scope === "brand", brand: inBrand || f.scope === "brand", property: f.scope === "property", automation: f.scope === "automation", task: f.scope === "task" };
  const period: Period = needs.task ? "once" : f.period;
  const custom = period === "custom";
  const target: Partial<SpendingBudgetSet> = f.scope === "provider" ? { provider_id: f.provider as SpendingBudgetSet["provider_id"] } : f.scope === "workflow" ? { workflow_kind: f.kind as SpendingBudgetSet["workflow_kind"] }
    : { ...(needs.client ? { client_id: f.client } : {}), ...(needs.brand ? { brand_id: f.brand } : {}), ...(needs.property ? { property_id: f.property } : {}), ...(needs.automation ? { automation_id: f.automation } : {}), ...(needs.task ? { task_id: f.task } : {}) };
  const chosen = (!needs.client || !!client) && (!needs.brand || !!brand) && (!needs.property || !!f.property) && (!needs.automation || !!f.automation) && (!needs.task || !!f.task) && (!custom || (!!f.starts && !!f.ends && f.starts <= f.ends));
  const live = d.budgets.find((b) => b.scope === f.scope && b.period === period && (b.provider_id ?? undefined) === target.provider_id && (b.workflow_kind ?? undefined) === target.workflow_kind
    && (b.client_id ?? undefined) === target.client_id && (b.client_brand_id ?? undefined) === target.brand_id && (b.client_property_id ?? undefined) === target.property_id
    && (b.automation_id ?? undefined) === target.automation_id && (b.task_id ?? undefined) === target.task_id);
  const most = microOf(f.most);
  const parts = [["piece", "one piece"], ["video", "one video"], ["run", "one automatic run"]] as const;
  const [piece, video, run] = parts.map(([k]) => (f[k].trim() ? microOf(f[k]) : null)) as [number | null, number | null, number | null];
  const warn = percentsOf(f.warn);
  const cap = f.scope === "provider" ? (d.ceilings[`${f.provider}_microcredits` as keyof typeof d.ceilings] ?? d.ceilings.total_microcredits) : d.ceilings.total_microcredits;
  const more = most !== null && isMore(live, { most, piece, video, run, starts: custom ? f.starts : null, ends: f.ends || null });
  const wrong = most !== null && most > cap && most > (live?.max_microcredits ?? 0) ? (cap ? `At most ${usdOf(cap)}: the approved limit of this installation.` : "Nobody has opened real AI content on this server yet, so there is nothing to allow.")
    : (parts.flatMap(([k, of], i) => { const v = [piece, video, run][i] ?? null; return f[k].trim() && v === null ? [`The amount for ${of} is not an amount.`] : most !== null && v !== null && v > most ? [`${of.charAt(0).toUpperCase()}${of.slice(1)} cannot cost more than the whole amount.`] : []; })[0])
      ?? (custom && f.starts && f.ends && f.starts > f.ends ? "The last day is before the first one." : warn === null ? "Warnings are up to five whole numbers from 1 to 99, for example 50, 80." : null);
  const ready = chosen && most !== null && !wrong && f.reason.trim().length >= 3 && (!more || (d.may_raise && microOf(w.typed) === most && proven(d, w)));
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!ready || most === null || warn === null) return;
    const ok = await a.run(async () => {
      await budgetsApi.set({
        scope: f.scope, ...target, period, max_microcredits: most, ...(piece !== null ? { per_piece_max_microcredits: piece } : {}), ...(video !== null ? { per_video_max_microcredits: video } : {}), ...(run !== null ? { per_run_max_microcredits: run } : {}), warn_percents: warn, ...(custom ? { starts_on: f.starts } : {}), ...(f.ends && !needs.task ? { ends_on: f.ends } : {}), version: live?.version ?? 0, reason: f.reason.trim(),
        ...(more ? { full_name: w.name.trim(), confirmation: w.typed.trim().replace(",", "."), ...(d.code_needed ? { code: w.code.trim() } : {}) } : {}),
      });
      return more ? "The budget is recorded in your name." : "The budget is changed.";
    });
    if (ok) onDone();
  };
  const pick = (key: string, label: string, value: string, onChange: (v: string) => void, options: ReadonlyArray<readonly [string, string]>, choose = false) => (
    <div className="field"><label htmlFor={`${id}-${key}`}>{label}</label><select id={`${id}-${key}`} className="select" value={value} disabled={!!old} onChange={(e) => onChange(e.target.value)} data-testid={`budget-${key}`}>{choose ? <option value="">Choose</option> : null}{options.map(([v, n]) => <option key={v} value={v}>{n}</option>)}</select></div>
  );
  const type = (key: "most" | "piece" | "video" | "run" | "warn" | "reason", label: string, hint?: string) => (
    <div className="field"><label htmlFor={`${id}-${key}`}>{label}</label><input id={`${id}-${key}`} className="input" inputMode={["most", "piece", "video", "run"].includes(key) ? "decimal" : undefined} maxLength={key === "reason" ? 300 : 40} value={f[key]} aria-describedby={hint ? `${id}-${key}-h` : undefined} onChange={(e) => set({ [key]: e.target.value })} data-testid={`budget-${key}`} />{hint ? <span id={`${id}-${key}-h`} className="field-hint">{hint}</span> : null}</div>
  );
  const day = (key: "starts" | "ends", label: string, hint?: string) => (
    <div className="field"><label htmlFor={`${id}-${key}`}>{label}</label><input id={`${id}-${key}`} className="input" type="date" value={f[key]} aria-describedby={hint ? `${id}-${key}-h` : undefined} onChange={(e) => set({ [key]: e.target.value })} data-testid={`budget-${key}`} />{hint ? <span id={`${id}-${key}-h`} className="field-hint">{hint}</span> : null}</div>
  );
  return (
    <form className="card" onSubmit={(e) => void submit(e)} aria-labelledby={`${id}-h`} data-testid="budget-form">
      <div className="card-head"><div><h2 id={`${id}-h`}>{old ? `Change: ${old.label}, ${EACH[old.period]}` : "Set a budget"}</h2><p>Less money works at once. More money needs your name, a reason and the amount typed again.</p></div></div>
      <div className="card-body stack">
        <div className="form-grid">
          {pick("scope", "For", f.scope, (v) => set({ scope: v as Scope }), SCOPE_IDS.map((s) => [s, SCOPES[s]]))}
          {f.scope === "provider" ? pick("provider", "Provider", f.provider, (v) => set({ provider: v }), d.options.providers.map((p) => [p.id, p.name])) : null}
          {f.scope === "workflow" ? pick("kind", "Kind of content", f.kind, (v) => set({ kind: v }), d.options.workflows.map((p) => [p.id, p.name])) : null}
          {needs.client ? pick("client", "Client", f.client, (v) => set({ client: v, brand: "", property: "", automation: "", task: "" }), d.options.clients.map((c) => [c.client_id, c.name]), true) : null}
          {needs.brand ? pick("brand", "Brand", f.brand, (v) => set({ brand: v, property: "", automation: "", task: "" }), (client?.brands ?? []).map((b) => [b.brand_id, b.name]), true) : null}
          {needs.property ? pick("property", "Channel or page", f.property, (v) => set({ property: v }), (brand?.properties ?? []).map((x) => [x.property_id, x.name]), true) : null}
          {needs.task ? pick("task", "Piece being made", f.task, (v) => set({ task: v }), (brand?.pieces ?? []).map((x) => [x.task_id, x.name]), true) : null}
          {needs.automation ? pick("automation", "Automation", f.automation, (v) => set({ automation: v }), (brand?.automations ?? []).map((x) => [x.automation_id, x.name]), true) : null}
          {needs.task ? null : pick("period", "Counted", f.period, (v) => set({ period: v as Period }), [...PERIODS, "custom" as const].map((p) => [p, EACH[p]]))}
          {custom ? day("starts", "First day") : null}
          {type("most", "At most in this time (USD)")}
          {type("piece", "At most for one piece (USD)", "Empty: no own limit for one piece.")}
          {needs.task ? null : type("video", "At most for one video (USD)", "Empty: no own limit for a video.")}
          {needs.task ? null : type("run", "At most for one automatic run (USD)", "Empty: no own limit for a run of an automation.")}
          {type("warn", "Warnings at (%)", "Once for each in a period, for example 50, 80. Empty: none.")}
          {needs.task ? null : custom ? day("ends", "Last day") : day("ends", "Last day (optional)", "Empty: it begins again by itself with each new period. With a day: after it nothing is ordered in it until somebody sets it again.")}
          {type("reason", "Reason")}
        </div>
        {live && !old ? <Notice tone="info">There is already a budget for this: {usdOf(live.max_microcredits)} {EACH[live.period]}. It is replaced; what was spent keeps counting.</Notice> : null}
        {more && !d.may_raise ? <Notice tone="warn">This lets more money out than now, and this program may not do that.</Notice> : null}
        {more && d.may_raise ? <Proven d={d} w={w} set={setW} ask="Type the amount again (USD)" /> : null}
        {wrong ? <Notice tone="warn">{wrong}</Notice> : null}
        <span className="btn-row">
          <button type="submit" className="btn btn-primary" disabled={!ready || a.busy} data-testid="budget-submit">{a.busy ? "Recording…" : more ? `Allow ${most !== null ? usdOf(most) : "this"} in my name` : "Save"}</button>
          <button type="button" className="btn" disabled={a.busy} onClick={onClose}>Close</button>
        </span>
      </div>
    </form>
  );
}

// ---- every decision -----------------------------------------------------------------------------------------------------------------------
function History({ mode }: { mode: ApiMode }) {
  const load = useCallback(() => budgetsApi.history(), []);
  const first = useSandbox(mode, load);
  const other = useSandbox(mode, budgetsApi.decisions);
  const [older, setOlder] = useState<{ items: SpendingDecision[]; next: number | null } | null>(null);
  const a = useAction();
  return (
    <section className="card" aria-labelledby="budgets-history-h" data-testid="budgets-history">
      <div className="card-head"><div><h2 id="budgets-history-h">History</h2><p>Every decision stays here. Nobody can change or delete one.</p></div></div>
      <div className="card-body stack">
        <SectionGate state={first.state} retry={first.retry} what="The history" testId="budgets-history-state" rows={2}>
          {(h) => {
            const items = [...h.items, ...(older?.items ?? [])];
            const next = older ? older.next : h.next_before;
            if (!items.length) return <EmptyState icon="clock" title="No decision yet" testId="budgets-history-empty">When you set a limit, it is written here with your name and the reason.</EmptyState>;
            return (
              <>
                <ol className="stack" style={{ margin: 0, paddingLeft: "1.1rem" }}>
                  {items.map((i) => (
                    <li key={i.seq} data-testid="budget-decision" data-change={i.change}>
                      <strong>{CHANGE[i.change]}: {i.label}, {EACH[i.period]}</strong><br />
                      Before: {valuesText(i.before)}. After: {valuesText(i.after)}.<br />
                      <span className="small muted">{i.human_name}, {formatUtc(i.created_at)}: {i.reason}</span>
                    </li>
                  ))}
                </ol>
                {next ? <span className="btn-row"><button type="button" className="btn btn-sm" disabled={a.busy} data-testid="budgets-history-more" onClick={() => void a.run(async () => {
                  const more = await budgetsApi.history(next);
                  setOlder({ items: [...(older?.items ?? []), ...more.items], next: more.next_before });
                })}>Older decisions</button></span> : null}
                <ActionStatus a={a} testId="budgets-history" />
              </>
            );
          }}
        </SectionGate>
        <SectionGate state={other.state} retry={other.retry} what="Stops and prices" testId="budgets-decisions-state" rows={1}>
          {(o) => (o.items.length ? (
            <div data-testid="budgets-decisions">
              <h3 style={{ margin: 0 }}>Emergency stops and prices</h3>
              <ol style={{ margin: 0, paddingLeft: "1.1rem" }}>{o.items.map((x, i) => <li key={i}><strong>{OTHER_CHANGE[x.change]}: {x.name}</strong>{x.change === "prices_set" ? ` (tolerance ${x.tolerance_percent} %)` : ""}<br /><span className="small muted">{x.human_name}, {formatUtc(x.created_at)}: {x.reason}</span></li>)}</ol>
            </div>
          ) : null)}
        </SectionGate>
      </div>
    </section>
  );
}
