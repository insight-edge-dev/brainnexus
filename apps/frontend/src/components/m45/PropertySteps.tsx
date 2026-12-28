"use client";

/**
 * One property of a brand, step by step (Mission 45, T16). Every step saves by itself, with the version that was read; what
 * is missing comes from the backend's dry run, so the page and the activation judge by the same list.
 */
import { useCallback, useEffect, useId, useRef, useState } from "react";
import type { AccountList, PropertyDryRun, PropertyGoal, PropertyOut, PropertyPatch } from "../../contracts/generated";
import {
  ACTION,
  FORMAT_TEXT,
  FUNCTIONS,
  LANGUAGE_CODE,
  LANGUAGES,
  KIND_WORDS,
  PRESENCE,
  PROPERTY_STATUS,
  PUBLISH_FORMATS,
  PURPOSE,
  REGION_CODE,
  REGIONS,
  ROUTE_MODE,
  STEPS,
  codeName,
  eventText,
  launchApi,
  nextStep,
  type StepKey,
} from "../../lib/launch-client";
import { formatUtc } from "../../lib/format";
import { forget, isKept, useKept } from "../../lib/kept";
import type { ApiMode } from "../../lib/mode";
import { accountsApi, clientsApi, type TeamMember } from "../../lib/multiclient-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionError, ActionStatus, ReasonDialog, useAction, type Action } from "../m37/common";
import { EmptyState, LoadingState, Notice, StatusBadge } from "../ui/primitives";
import { AssignPerson } from "./AssignPerson";
import { useAccountsTab } from "./accountsTab";
import { Field, SaveRow, useErrors } from "./fields";

interface StepProps {
  tid: string;
  p: PropertyOut;
  a: Action;
  /** Saves and shows the new record; ``then`` moves on to the next step. */
  act: (fn: () => Promise<PropertyOut>, done: string, then?: boolean) => void;
  save: (patch: Omit<PropertyPatch, "expected_version">) => void;
  can: boolean;
  /** Under this name the browser keeps what was typed and not saved. */
  kept: string;
}

/** The name of somebody the record mentions; the id stays only for a person who is not in the team. */
const who = (p: PropertyOut, id: string | null | undefined): string => (id ? (p.people?.find((x) => x.actor_id === id)?.name ?? id) : "somebody");

export function PropertyBadge({ status }: { status: PropertyOut["status"] }) {
  const s = PROPERTY_STATUS[status];
  return <StatusBadge value={s.tone} label={s.label} />;
}

export function PropertySteps({ mode, tid, propertyId, tenantParam, actorId, accessChanges = 0, onChanged }: { mode: ApiMode; tid: string; propertyId: string; tenantParam: string | null; actorId: string | null; accessChanges?: number; onChanged: () => void }) {
  const load = useCallback(() => Promise.all([launchApi.get(tid, propertyId), launchApi.dryRun(tid, propertyId)]).then(([p, d]) => ({ p, d })), [tid, propertyId]);
  const got = useSandbox<{ p: PropertyOut; d: PropertyDryRun }>(mode, load);
  const { refresh } = got;
  useEffect(() => { if (accessChanges) refresh(); }, [accessChanges, refresh]);
  const a = useAction();
  const [step, setStep] = useState<StepKey | null>(null);
  const [saved, setSaved] = useState<PropertyOut | null>(null); // the answer to the last change, until it is read again
  const heading = useId();
  const data = got.state.data;
  if (got.state.status === "error" && !data)
    return (
      <div className="stack" data-testid="property-error">
        <ActionError error={got.state.error} />
        <div>
          <button type="button" className="btn btn-sm" onClick={got.retry}>Try again</button>
        </div>
      </div>
    );
  if (!data || data.p.property_id !== propertyId) return <LoadingState label="Loading the property…" rows={3} />;
  const { d } = data;
  // The next step opens before the record is read again; without this it would be saved on top of the version before.
  const p = saved?.property_id === propertyId && saved.version > data.p.version ? saved : data.p;
  const keep = (k: StepKey) => `${actorId ?? ""}:${p.property_id}:${k}`;
  const missing = d.checks.filter((c) => !c.ok);
  const at = step ?? nextStep(missing.map((c) => c.key));
  const goTo = (k: StepKey) => {
    setStep(k);
    a.reset();
    got.refresh(); // what was open may be settled elsewhere on the page, for example somebody's access
  };
  const act: StepProps["act"] = (fn, done, then) =>
    void a
      .run(async () => {
        setSaved(await fn());
        return done;
      })
      .then((ok) => {
        got.refresh(); // also after a refusal: somebody else may have changed the record
        if (!ok) return;
        onChanged();
        if (then || at === "functions") forget(keep(at));
        if (then) {
          setStep(STEPS[Math.min(STEPS.findIndex((s) => s.key === at) + 1, STEPS.length - 1)].key);
          document.getElementById(heading)?.focus();
        }
      });
  const props: StepProps = {
    tid,
    p,
    a,
    act,
    can: p.may.edit,
    kept: keep(at),
    save: (patch) => act(() => launchApi.update(tid, p.property_id, { ...patch, expected_version: p.version }), "Saved.", true),
  };
  const now = STEPS.find((s) => s.key === at)!;
  const open = missing.filter((c) => (now.checks as readonly string[]).includes(c.key));
  const n = STEPS.findIndex((s) => s.key === at) + 1;
  return (
    <section className="card" data-testid="property-steps" data-property={p.property_id} data-status={p.status} aria-label={`Property ${p.name}`}>
      <div className="card-head">
        <div>
          <h2 id={heading} tabIndex={-1}>
            {p.name} <PropertyBadge status={p.status} />
          </h2>
          <p>
            {p.brand_name} · {KIND_WORDS[p.kind]}
            {p.carried_over ? " · was already working before properties were introduced" : ""}
          </p>
          <p className="small" data-testid="readiness" style={{ margin: 0 }}>
            <strong>{d.checks.length - missing.length} of {d.checks.length}</strong> points ready{missing.length ? `. Still open: ${missing.map((c) => c.label.toLowerCase()).join(", ")}.` : ". Nothing is missing."}
          </p>
        </div>
      </div>
      <div className="card-body stack">
        <div className="tabs" role="tablist" aria-label="Steps" style={{ flexWrap: "wrap" }}>
          {STEPS.map((s, i) => {
            const todo = missing.some((c) => (s.checks as readonly string[]).includes(c.key));
            const typed = at !== s.key && p.may.edit && isKept(keep(s.key));
            return (
              <button key={s.key} type="button" role="tab" className="tab" id={`pstep-${s.key}`} aria-selected={at === s.key} aria-controls="pstep-panel" data-testid={`step-${s.key}`} data-open={todo ? "yes" : "no"} onClick={() => goTo(s.key)}>
                {i + 1}. {s.label} {s.checks.length ? <span aria-label={todo ? "still open" : "done"}>{todo ? "○" : "✓"}</span> : null}{typed ? <span className="muted" data-testid={`typed-${s.key}`}> not saved</span> : null}
              </button>
            );
          })}
        </div>
        <div id="pstep-panel" role="tabpanel" aria-labelledby={`pstep-${at}`} className="stack" data-testid={`panel-${at}`}>
          <p className="small muted" style={{ margin: 0 }}>Step {n} of {STEPS.length}</p>
          {open.map((c) => (
            <p key={c.key} className="small" data-testid="open-point" style={{ margin: 0 }}>
              <strong>Still open:</strong> {c.detail}
            </p>
          ))}
          {!props.can && at !== "destinations" && at !== "start" ? (
            <p className="small muted" data-testid="read-only">{p.status === "archived" ? "This property is archived. It can only be read." : "You can read this. An administrator changes it."}</p>
          ) : null}
          {at === "identity" ? <Identity key={sign(p.name, p.kind, p.presence, p.risk_class, p.identity)} {...props} /> : null}
          {at === "places" ? <Places key={sign(p.languages, p.regions)} {...props} /> : null}
          {at === "destinations" ? <Destinations {...props} /> : null}
          {at === "goals" ? <Goals key={sign(p.goals, p.rights)} {...props} mode={mode} /> : null}
          {at === "people" ? <Approvers key={sign(p.approvers)} {...props} mode={mode} /> : null}
          {at === "accounts" ? <Accounts {...props} mode={mode} tenantParam={tenantParam} /> : null}
          {at === "functions" ? <Switches key={sign(p.switches, p.status, p.switch_request)} {...props} /> : null}
          {at === "start" ? <Start {...props} d={d} goTo={goTo} tenantParam={tenantParam} /> : null}
          <ActionStatus a={a} testId="property" />
        </div>
      </div>
    </section>
  );
}

/** A step begins anew only when its own answers changed on the server, not with every change of the property. */
const sign = (...own: unknown[]): string => JSON.stringify(own);

// ---- 1 who it is -----------------------------------------------------------------------------------------------------
function Identity({ p, a, save, can, kept }: StepProps) {
  const id = useId();
  const [v, setV] = useKept(kept, {
    name: p.name, kind: p.kind, presence: p.presence, regulated: p.risk_class === "REGULATED", description: p.identity.description ?? "", audience: p.identity.audience ?? "",
    tone: p.identity.tone ?? "", niche: p.identity.niche ?? "", disclosure: p.identity.disclosure ?? "",
  });
  const set = (k: keyof typeof v) => (e: { target: { value: string } }) => setV({ ...v, [k]: e.target.value });
  const { shown, wrong, submit } = useErrors({
    name: v.name.trim().length < 2 ? "Give the property a name of at least two letters." : null,
    description: v.description.trim() || p.carried_over ? null : "Say in one or two sentences what this property is about.",
    audience: v.audience.trim() || p.carried_over ? null : "Say who it is for, for example: people with their first job.",
    disclosure: v.kind !== "branded" && !v.disclosure.trim() ? "A property like this says openly who runs it." : null,
    niche: v.kind === "adjacent" && !v.niche.trim() ? "Name the subject next to the one of the brand." : null,
  });
  const text = (s: string) => (s.trim() ? s.trim() : undefined);
  return (
    <form
      className="stack"
      noValidate
      onSubmit={(e) => submit(e, () =>
        save({
          name: v.name.trim(), kind: v.kind, presence: v.presence, regulated: v.regulated,
          identity: { description: text(v.description), audience: text(v.audience), tone: text(v.tone), niche: text(v.niche), disclosure: text(v.disclosure) },
        }))}
    >
      <fieldset disabled={!can || a.busy} className="form-grid" style={{ border: 0, padding: 0, margin: 0 }}>
        <Field id={`${id}-n`} label="Name" error={shown.name}><input id={`${id}-n`} className="input" data-testid="p-name" value={v.name} maxLength={120} onChange={set("name")} /></Field>
        <Field id={`${id}-k`} label="Type" hint="A generic page and one about a neighbouring subject say openly who runs them.">
          <select id={`${id}-k`} className="select" data-testid="p-kind" value={v.kind} onChange={(e) => setV({ ...v, kind: e.target.value as typeof v.kind })}>
            <option value="branded">Branded: carries the brand&apos;s name</option>
            <option value="generic">Generic: a page of its own</option>
            <option value="adjacent">Neighbouring: about a subject next to the brand&apos;s</option>
          </select>
        </Field>
        <Field id={`${id}-p`} label="Where it lives">
          <select id={`${id}-p`} className="select" data-testid="p-presence" value={v.presence} onChange={(e) => setV({ ...v, presence: e.target.value as typeof v.presence })}>
            {Object.entries(PRESENCE).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
          </select>
        </Field>
        <Field id={`${id}-c`} label="Subject" error={shown.niche}><input id={`${id}-c`} className="input" data-testid="p-niche" value={v.niche} maxLength={200} placeholder="for example: budgeting for beginners" onChange={set("niche")} /></Field>
        <Field id={`${id}-d`} label="What it is about" error={shown.description}><textarea id={`${id}-d`} className="textarea" data-testid="p-description" value={v.description} maxLength={1000} onChange={set("description")} /></Field>
        <Field id={`${id}-a`} label="Who it is for" error={shown.audience}><textarea id={`${id}-a`} className="textarea" data-testid="p-audience" value={v.audience} maxLength={500} onChange={set("audience")} /></Field>
        <Field id={`${id}-t`} label="How it speaks"><input id={`${id}-t`} className="input" value={v.tone} maxLength={300} placeholder="for example: calm, plain words" onChange={set("tone")} /></Field>
        {v.kind !== "branded" ? (
          <Field id={`${id}-o`} label="Who runs it" error={shown.disclosure} hint="This sentence is shown to the public, for example: “Run by Example Ltd.”"><input id={`${id}-o`} className="input" data-testid="p-disclosure" value={v.disclosure} maxLength={500} onChange={set("disclosure")} /></Field>
        ) : null}
        <label className="check-row">
          <input type="checkbox" checked={v.regulated} disabled={p.risk_class === "REGULATED" && p.status !== "draft"} onChange={(e) => setV({ ...v, regulated: e.target.checked })} /> Regulated topics (money, health, law): content needs a qualified approver
        </label>
      </fieldset>
      <SaveRow can={can} busy={a.busy} wrong={wrong} />
    </form>
  );
}

// ---- 2 languages and regions -------------------------------------------------------------------------------------------
function Codes({ kind, value, onChange, disabled, error }: { kind: "language" | "region"; value: string[]; onChange: (v: string[]) => void; disabled: boolean; error?: string | null }) {
  const id = useId();
  const [own, setOwn] = useState("");
  const known: readonly string[] = kind === "language" ? LANGUAGES : REGIONS;
  const rx = kind === "language" ? LANGUAGE_CODE : REGION_CODE;
  const shown = [...known, ...value.filter((x) => !known.includes(x))];
  const word = kind === "language" ? "Languages" : "Regions";
  return (
    <fieldset disabled={disabled} className="field" tabIndex={-1} data-invalid={error ? "true" : undefined} aria-describedby={error ? `${id}-wrong` : undefined} style={{ border: 0, padding: 0, margin: 0 }}>
      <legend className="field-label">{word}</legend>
      {error ? <span id={`${id}-wrong`} className="field-error" data-testid="field-error">{error}</span> : null}
      <div className="chip-row">
        {shown.map((c) => (
          <label key={c} className="check-row">
            <input type="checkbox" data-testid={`${kind}-${c}`} checked={value.includes(c)} onChange={(e) => onChange(e.target.checked ? [...value, c] : value.filter((x) => x !== c))} /> {codeName(kind, c)}
            {c.includes("-") ? <span className="muted"> ({c})</span> : null}
          </label>
        ))}
      </div>
      <div className="btn-row" style={{ alignItems: "end" }}>
        <div style={{ maxWidth: 260 }}>
          <Field id={`${id}-o`} label="Another one, by its code" error={own.length >= 2 && !rx.test(own) ? `This is not a code. ${kind === "language" ? "Write it like pt or pt-BR." : "Write it like IN or IN-MH."}` : null}>
            <input id={`${id}-o`} className="input" data-testid={`${kind}-own`} value={own} maxLength={12} placeholder={kind === "language" ? "for example: pt-BR" : "for example: IN-MH"} onChange={(e) => setOwn(e.target.value.trim())} />
          </Field>
        </div>
        <button type="button" className="btn btn-sm" disabled={!rx.test(own) || value.includes(own)} onClick={() => { onChange([...value, own]); setOwn(""); }}>Add</button>
      </div>
    </fieldset>
  );
}

function Places({ p, a, save, can, kept }: StepProps) {
  const [v, setV] = useKept(kept, { languages: p.languages, regions: p.regions });
  const { shown, wrong, submit } = useErrors({ languages: v.languages.length ? null : "Choose at least one language.", regions: v.regions.length ? null : "Choose at least one region." });
  return (
    <form className="stack" onSubmit={(e) => submit(e, () => save(v))}>
      <Codes kind="language" value={v.languages} onChange={(languages) => setV({ ...v, languages })} error={shown.languages} disabled={!can || a.busy} />
      <Codes kind="region" value={v.regions} onChange={(regions) => setV({ ...v, regions })} error={shown.regions} disabled={!can || a.busy} />
      <SaveRow can={can} busy={a.busy} wrong={wrong} />
    </form>
  );
}

// ---- 3 addresses -----------------------------------------------------------------------------------------------------
const DEST_STATE = { proposed: ["pending", "Waits for approval"], approved: ["ok", "Approved"], refused: ["failed", "Refused"], withdrawn: ["idle", "Withdrawn"] } as const;

function Destinations({ tid, p, a, act, kept }: StepProps) {
  const id = useId();
  const [v, setV] = useKept(kept, { url: "https://", label: "", purpose: "website" as keyof typeof PURPOSE });
  const url = v.url.trim();
  const { shown, wrong, submit } = useErrors({
    url: /^http:\/\//i.test(url) ? "Only secure addresses are possible. It has to start with https://" : /^https:\/\/[^\s/@]+\.[^\s@]+$/.test(url) ? null : "This is not a full address. Write it like https://example.com/page",
    label: v.label.trim() ? null : "Give the address a short name.",
  });
  return (
    <>
      <p style={{ margin: 0 }}>Content may send people only to addresses on this list. One person proposes an address, another one approves it.</p>
      {p.destinations.length === 0 ? (
        <EmptyState title="No address yet" testId="dest-empty">Without an address, content of this property links nowhere.</EmptyState>
      ) : (
        <div className="table-wrap">
          <table data-testid="dest-table">
            <thead><tr><th scope="col">Address</th><th scope="col">For</th><th scope="col">State</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
            <tbody>
              {p.destinations.map((d) => (
                <tr key={d.destination_id} data-testid="dest-row" data-state={d.state}>
                  <td><div className="cell-title">{d.label}</div><div className="cell-sub" style={{ overflowWrap: "anywhere" }}>{d.url}</div>
                    {["proposed", "approved"].includes(d.state) ? <div className="cell-sub" data-testid="dest-covers">{d.covers}</div> : null}</td>
                  <td>{PURPOSE[d.purpose]}</td>
                  <td>
                    <StatusBadge value={DEST_STATE[d.state][0]} label={DEST_STATE[d.state][1]} />
                    <div className="cell-sub">{d.decided_by ? `by ${who(p, d.decided_by)}` : `proposed by ${who(p, d.proposed_by)}`}{d.note ? `: ${d.note}` : ""}</div>
                  </td>
                  <td>
                    <div className="btn-row">
                      {d.may_decide
                        ? (["approve", "refuse"] as const).map((x) => (
                            <button key={x} type="button" className={`btn btn-sm ${x === "approve" ? "btn-success" : ""}`} data-testid={`dest-${x}`} disabled={a.busy} onClick={() => act(() => launchApi.decide(tid, p.property_id, d.destination_id, { decision: x, expected_version: d.version }), x === "approve" ? "The address is approved." : "The address is refused.")}>
                              {x === "approve" ? "Approve" : "Refuse"}
                            </button>
                          ))
                        : null}
                      {d.why_not === "OWN_WORK" ? <span className="small muted" data-testid="dest-own">Another person decides.</span> : null}
                      {["proposed", "approved"].includes(d.state) && (p.may.propose_destination || p.may.decide_destination) ? (
                        <button type="button" className="btn btn-sm btn-ghost" data-testid="dest-withdraw" disabled={a.busy} onClick={() => act(() => launchApi.decide(tid, p.property_id, d.destination_id, { decision: "withdraw", expected_version: d.version }), "The address is off the list.")}>Take off the list</button>
                      ) : null}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {p.may.propose_destination ? (
        <form className="stack" data-testid="dest-form" noValidate onSubmit={(e) => submit(e, () => act(() => launchApi.propose(tid, p.property_id, { url, label: v.label.trim(), purpose: v.purpose }).then((r) => { setV({ url: "https://", label: "", purpose: "website" }); return r; }), "Proposed. Another person approves it."))}>
          <div className="form-grid">
            <Field id={`${id}-u`} label="Address" hint="The full address, starting with https://" error={shown.url}><input id={`${id}-u`} className="input" data-testid="dest-url" inputMode="url" value={v.url} maxLength={990} onChange={(e) => setV({ ...v, url: e.target.value })} /></Field>
            <Field id={`${id}-l`} label="Short name" error={shown.label}><input id={`${id}-l`} className="input" data-testid="dest-label" value={v.label} maxLength={120} onChange={(e) => setV({ ...v, label: e.target.value })} /></Field>
            <Field id={`${id}-p`} label="For"><select id={`${id}-p`} className="select" data-testid="dest-purpose" value={v.purpose} onChange={(e) => setV({ ...v, purpose: e.target.value as keyof typeof PURPOSE })}>{Object.entries(PURPOSE).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
          </div>
          <SaveRow can busy={a.busy} wrong={wrong} label="Propose this address" testId="dest-add" />
        </form>
      ) : null}
    </>
  );
}

// ---- 4 goals and rights ------------------------------------------------------------------------------------------------
const WORKS = ["tenant_admin", "brand_editor", "publisher", "sandbox_approver", "financial_reviewer"];
const BASIS = { unknown: "Not said yet", owned: "All of it is the client's own", licensed: "It is licensed", mixed: "Partly own, partly licensed" } as const;

function Goals({ tid, p, a, save, can, kept, mode }: StepProps & { mode: ApiMode }) {
  const id = useId();
  const load = useCallback(() => clientsApi.team(tid), [tid]);
  const team = useSandbox(mode, load);
  const people = (team.state.data?.items ?? []).filter((m: TeamMember) => m.status === "active" && (!m.brand_id || m.brand_id === p.brand_id) && (m.roles ?? []).some((r) => WORKS.includes(r)));
  const [v, setV] = useKept(kept, {
    goals: (p.goals.length ? p.goals : [{ metric: "", target: 0, unit: "", days: 90 } as PropertyGoal]).map((g) => ({ metric: g.metric, target: String(g.target || ""), unit: g.unit, days: String(g.days), owner: g.owner ?? "", due: g.due_on ?? "" })),
    basis: (p.rights.basis ?? "unknown") as keyof typeof BASIS, holder: p.rights.holder ?? "", reference: p.rights.reference ?? "",
  });
  const goals = v.goals;
  const setGoals = (next: typeof goals) => setV({ ...v, goals: next });
  const number = (x: string) => (x.trim() !== "" && Number.isFinite(Number(x)) && Number(x) >= 0 ? Number(x) : null);
  const bad: Record<string, string | null> = { basis: v.basis === "unknown" ? "Say whose material this property uses." : null };
  goals.forEach((g, n) => {
    bad[`m${n}`] = g.metric.trim().length < 2 ? "Say what is counted, for example: approved posts." : null;
    bad[`t${n}`] = number(g.target) === null ? "Write a number, 0 or more." : null;
    bad[`u${n}`] = g.unit.trim() ? null : "Write the unit, for example: posts.";
    bad[`d${n}`] = Number.isInteger(Number(g.days)) && Number(g.days) >= 7 && Number(g.days) <= 730 ? null : "A whole number from 7 to 730.";
    bad[`o${n}`] = g.owner ? null : "Choose the person who answers for it.";
    bad[`w${n}`] = g.due ? null : "Choose the day.";
  });
  const { shown, wrong, submit } = useErrors(bad);
  const setG = (i: number, k: keyof (typeof goals)[number], v: string) => setGoals(goals.map((g, j) => (j === i ? { ...g, [k]: v } : g)));
  return (
    <form
      className="stack"
      noValidate
      onSubmit={(e) => submit(e, () =>
        save({
          goals: goals.map((g): PropertyGoal => ({ metric: g.metric.trim(), target: Number(g.target), unit: g.unit.trim(), days: Number(g.days), owner: g.owner, due_on: g.due })),
          rights: { basis: v.basis, ...(v.holder.trim() ? { holder: v.holder.trim() } : {}), ...(v.reference.trim() ? { reference: v.reference.trim() } : {}), ...(p.rights.note ? { note: p.rights.note } : {}) },
        }))}
    >
      <fieldset disabled={!can || a.busy} className="stack" style={{ border: 0, padding: 0, margin: 0 }}>
        <legend className="field-label">Goals</legend>
        {goals.map((g, i) => (
          <div key={i} className="form-grid" data-testid="goal-row">
            <Field id={`${id}-m${i}`} label="What counts" error={shown[`m${i}`]}><input id={`${id}-m${i}`} className="input" data-testid="goal-metric" value={g.metric} maxLength={120} placeholder="for example: approved posts" onChange={(e) => setG(i, "metric", e.target.value)} /></Field>
            <Field id={`${id}-t${i}`} label="How many" error={shown[`t${i}`]}><input id={`${id}-t${i}`} className="input" data-testid="goal-target" inputMode="decimal" value={g.target} onChange={(e) => setG(i, "target", e.target.value)} /></Field>
            <Field id={`${id}-u${i}`} label="Unit" error={shown[`u${i}`]}><input id={`${id}-u${i}`} className="input" data-testid="goal-unit" value={g.unit} maxLength={40} placeholder="posts" onChange={(e) => setG(i, "unit", e.target.value)} /></Field>
            <Field id={`${id}-d${i}`} label="Within how many days" error={shown[`d${i}`]}><input id={`${id}-d${i}`} className="input" data-testid="goal-days" inputMode="numeric" value={g.days} onChange={(e) => setG(i, "days", e.target.value)} /></Field>
            <Field id={`${id}-o${i}`} label="Who answers for it" error={shown[`o${i}`]}>
              <select id={`${id}-o${i}`} className="select" data-testid="goal-owner" value={g.owner} onChange={(e) => setG(i, "owner", e.target.value)}>
                <option value="">Choose…</option>
                {g.owner && !people.some((m) => m.actor_id === g.owner) ? <option value={g.owner}>{g.owner}</option> : null}
                {people.map((m) => <option key={m.actor_id} value={m.actor_id}>{m.display_name}</option>)}
              </select>
            </Field>
            <Field id={`${id}-w${i}`} label="Reached by" error={shown[`w${i}`]}><input id={`${id}-w${i}`} className="input" data-testid="goal-due" type="date" value={g.due} onChange={(e) => setG(i, "due", e.target.value)} /></Field>
            {goals.length > 1 ? <div style={{ alignSelf: "end" }}><button type="button" className="btn btn-sm btn-ghost" onClick={() => setGoals(goals.filter((_, j) => j !== i))}>Remove</button></div> : null}
          </div>
        ))}
        {goals.length < 12 ? <div><button type="button" className="btn btn-sm" onClick={() => setGoals([...goals, { metric: "", target: "", unit: "", days: "90", owner: "", due: "" }])}>Add a goal</button></div> : null}
      </fieldset>
      <fieldset disabled={!can || a.busy} className="form-grid" style={{ border: 0, padding: 0, margin: 0 }}>
        <legend className="field-label">Whose material is used</legend>
        <Field id={`${id}-b`} label="Rights" error={shown.basis}><select id={`${id}-b`} className="select" data-testid="rights-basis" value={v.basis} onChange={(e) => setV({ ...v, basis: e.target.value as keyof typeof BASIS })}>{Object.entries(BASIS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
        <Field id={`${id}-h`} label="Owner of the rights"><input id={`${id}-h`} className="input" value={v.holder} maxLength={200} onChange={(e) => setV({ ...v, holder: e.target.value })} /></Field>
        <Field id={`${id}-r`} label="Where the proof is kept" hint="A folder or contract number, never the document itself."><input id={`${id}-r`} className="input" value={v.reference} maxLength={300} onChange={(e) => setV({ ...v, reference: e.target.value })} /></Field>
      </fieldset>
      {p.rights.note ? <p className="small muted" style={{ margin: 0 }}>{p.rights.note}</p> : null}
      <SaveRow can={can} busy={a.busy} wrong={wrong} />
    </form>
  );
}

// ---- 5 approvers -------------------------------------------------------------------------------------------------------
const CAN_APPROVE = ["sandbox_approver", "sandbox_reviewer", "financial_reviewer", "tenant_admin"];

function Approvers({ tid, p, a, save, can, mode, kept }: StepProps & { mode: ApiMode }) {
  const load = useCallback(() => clientsApi.team(tid), [tid]);
  const team = useSandbox(mode, load);
  const [chosen, setChosen] = useKept(kept, p.approvers);
  const { shown, wrong, submit } = useErrors({ people: chosen.length ? null : "Choose at least one approver." });
  if (team.state.status === "error") return <ActionError error={team.state.error} />;
  if (!team.state.data) return <LoadingState label="Loading the team…" rows={2} />;
  const people = team.state.data.items.filter((m: TeamMember) => (m.roles ?? []).some((r) => CAN_APPROVE.includes(r)) && m.status !== "removed");
  const gone = p.approvers.filter((x) => !people.some((m) => m.actor_id === x));
  return (
    <form className="stack" onSubmit={(e) => submit(e, () => save({ approvers: chosen }))}>
      <p style={{ margin: 0 }}>These people decide about content of this property. Nobody approves their own work.</p>
      {people.length === 0 ? (
        <EmptyState title="Nobody in the team can approve yet" testId="approvers-empty">Invite a person with an approver role under People and access, then come back.</EmptyState>
      ) : (
        <fieldset disabled={!can || a.busy} className="stack" tabIndex={-1} data-invalid={shown.people ? "true" : undefined} aria-describedby={shown.people ? "approvers-wrong" : undefined} style={{ border: 0, padding: 0, margin: 0 }}>
          <legend className="sr-only">Approvers</legend>
          {shown.people ? <span id="approvers-wrong" className="field-error" data-testid="field-error">{shown.people}</span> : null}
          {people.map((m) => (
            <label key={m.actor_id} className="check-row">
              <input type="checkbox" data-testid={`approver-${m.actor_id}`} checked={chosen.includes(m.actor_id)} onChange={(e) => setChosen(e.target.checked ? [...chosen, m.actor_id] : chosen.filter((x) => x !== m.actor_id))} /> {m.display_name}
              <span className="muted small"> {m.status === "invited" ? "invited, not signed in yet" : m.status !== "active" ? m.status : ""}{m.brand_id && m.brand_id !== p.brand_id ? " works for another brand" : m.access_mode === "selected" ? " works for chosen brands only; this brand has to be one of them" : ""}</span>
            </label>
          ))}
        </fieldset>
      )}
      {gone.length ? <p className="small" style={{ margin: 0 }}>No longer in the team: {gone.join(", ")}. <button type="button" className="btn btn-sm" onClick={() => setChosen(chosen.filter((x) => !gone.includes(x)))}>Remove from the list</button></p> : null}
      <SaveRow can={can && people.length > 0} busy={a.busy} wrong={wrong} />
    </form>
  );
}

// ---- 6 accounts --------------------------------------------------------------------------------------------------------
const PROOF = { none: ["idle", "No permission named"], declared: ["pending", "Permission waits for confirmation"], verified: ["ok", "Permission confirmed"] } as const;

function Accounts({ tid, p, a, act, can, mode, tenantParam }: StepProps & { mode: ApiMode; tenantParam: string | null }) {
  const id = useId(), tab = useAccountsTab();
  const load = useCallback(() => accountsApi.list(tenantParam, { brand_id: p.brand_id, limit: 100 }), [tenantParam, p.brand_id]);
  const accounts = useSandbox<Pick<AccountList, "items">>(mode, load as () => Promise<Pick<AccountList, "items">>);
  const usable = (accounts.state.data?.items ?? []).filter((x) => x.status !== "archived");
  const [accountId, setAccountId] = useState("");
  const [what, setWhat] = useState("");
  const [proofOf, setProofOf] = useState<string | null>(null);
  const [proof, setProof] = useState("");
  const account = usable.find((x) => x.account_id === accountId);
  const choices = account ? [...(PUBLISH_FORMATS[account.platform] ?? []).map((f) => ({ key: `publish|${f.key}`, label: `Publish: ${f.label}` })), { key: "read_analytics|all_formats", label: "Read its figures" }, { key: "reply|all_formats", label: "Answer people" }] : [];
  const route = (r: PropertyOut["routes"][number], m: "off" | "manual" | "automatic") =>
    act(() => launchApi.route(tid, p.property_id, { platform: r.platform, account_id: r.account_id as string, format: r.format, action: r.action, mode: m, expected_version: r.version }), `${ACTION[r.action]} is now: ${ROUTE_MODE[m]}.`);
  return (
    <>
      <p style={{ margin: 0 }}>Each line is one exact way out: this account, this kind of content. It works only when the account is connected and a second person confirmed the permission. One account serves one property at a time.</p>
      {p.carried_over && !p.routes.length ? <p className="small muted" style={{ margin: 0 }}>This property worked before this list existed. Its accounts go on as before until you add them here.</p> : null}
      {p.routes.length === 0 ? (
        <EmptyState title="No account added yet" testId="route-empty">Without one, nothing is published for this property. Everything else can still be prepared.</EmptyState>
      ) : (
        <div className="table-wrap">
          <table data-testid="route-table">
            <thead><tr><th scope="col">Account</th><th scope="col">What</th><th scope="col">Permission</th><th scope="col">How it works</th></tr></thead>
            <tbody>
              {p.routes.map((r) => (
                <tr key={r.route_id} data-testid="route-row" data-mode={r.mode} data-proof={r.evidence_state}>
                  <td><div className="cell-title">{r.account_name ?? r.account_id}</div><div className="cell-sub">{r.platform} · {r.account_connected ? "connected" : "not connected"}</div></td>
                  <td>{ACTION[r.action]}<div className="cell-sub">{FORMAT_TEXT[r.format] ?? r.format}</div></td>
                  <td>
                    <StatusBadge value={PROOF[r.evidence_state][0]} label={PROOF[r.evidence_state][1]} />
                    {r.evidence_ref ? <div className="cell-sub">{r.evidence_ref} ({who(p, r.evidence_by)})</div> : null}
                    {can ? (
                      <div className="btn-row">
                        {r.evidence_state === "none" ? <button type="button" className="btn btn-sm" data-testid="proof-name" disabled={a.busy} onClick={() => { setProofOf(r.route_id); setProof(""); }}>Name the permission</button> : null}
                        {r.evidence_state === "declared" ? (
                          <button type="button" className="btn btn-sm btn-success" data-testid="proof-confirm" disabled={a.busy || !r.may_decide} title={r.why_not === "NOT_CONNECTED" ? "Connect the account first" : r.may_decide ? undefined : "Another administrator confirms it"} onClick={() => act(() => launchApi.evidence(tid, p.property_id, r.route_id, { step: "verify", expected_version: r.version }), "The permission is confirmed.")}>I checked it: confirm</button>
                        ) : null}
                        {r.evidence_state !== "none" ? <button type="button" className="btn btn-sm btn-ghost" data-testid="proof-reset" disabled={a.busy} onClick={() => act(() => launchApi.evidence(tid, p.property_id, r.route_id, { step: "reset", expected_version: r.version }), "The permission is taken back and this way is off.")}>Take back</button> : null}
                      </div>
                    ) : null}
                    {r.why_not === "OWN_WORK" ? <div className="cell-sub" data-testid="proof-own">Another administrator confirms it.</div> : r.why_not === "NOT_CONNECTED" ? <div className="cell-sub">It can be confirmed after the account is connected.</div> : null}
                    {proofOf === r.route_id ? (
                      <form className="stack" onSubmit={(e) => { e.preventDefault(); act(() => launchApi.evidence(tid, p.property_id, r.route_id, { step: "declare", reference: proof.trim(), expected_version: r.version }), "Noted. Another administrator confirms it."); setProofOf(null); }}>
                        <Field id={`${id}-pr`} label="Where is the permission kept?" hint="For example: contract folder, letter of 3 May. No password or key."><input id={`${id}-pr`} className="input" data-testid="proof-ref" value={proof} maxLength={300} onChange={(e) => setProof(e.target.value)} /></Field>
                        <div className="btn-row"><button type="submit" className="btn btn-sm btn-primary" data-testid="proof-save" disabled={proof.trim().length < 3}>Save</button><button type="button" className="btn btn-sm" onClick={() => setProofOf(null)}>Cancel</button></div>
                      </form>
                    ) : null}
                  </td>
                  <td>
                    <label className="sr-only" htmlFor={`${id}-${r.route_id}`}>How {r.account_name ?? r.account_id} works</label>
                    <select id={`${id}-${r.route_id}`} className="select" data-testid="route-mode" value={r.mode} disabled={!can || a.busy} onChange={(e) => route(r, e.target.value as "off" | "manual" | "automatic")}>
                      {(["off", "manual", "automatic"] as const).map((m) => <option key={m} value={m} disabled={m !== "off" && (r.evidence_state !== "verified" || !r.account_connected)}>{ROUTE_MODE[m]}</option>)}
                    </select>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {can ? (
        accounts.state.status === "error" ? (
          <ActionError error={accounts.state.error} />
        ) : !accounts.state.data ? (
          <LoadingState label="Loading the accounts…" rows={1} />
        ) : usable.length === 0 ? (
          <p className="small muted" data-testid="route-no-accounts" style={{ margin: 0 }}>This brand has no free account. Add and connect one in the workspace under {tab}.</p>
        ) : (
          <form className="btn-row" style={{ alignItems: "end" }} data-testid="route-form" onSubmit={(e) => { e.preventDefault(); if (!account || !what) return; const [action, format] = what.split("|"); act(() => launchApi.route(tid, p.property_id, { platform: account.platform, account_id: account.account_id, action: action as "publish", format, mode: "off" }), "Added. It is off until its permission is confirmed."); setWhat(""); }}>
            <Field id={`${id}-ac`} label="Account"><select id={`${id}-ac`} className="select" data-testid="route-account" value={accountId} onChange={(e) => { setAccountId(e.target.value); setWhat(""); }}><option value="">Choose</option>{usable.map((x) => <option key={x.account_id} value={x.account_id}>{x.display_name} ({x.platform})</option>)}</select></Field>
            <Field id={`${id}-w`} label="What it may do"><select id={`${id}-w`} className="select" data-testid="route-what" value={what} disabled={!account} onChange={(e) => setWhat(e.target.value)}><option value="">Choose</option>{choices.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}</select></Field>
            <button type="submit" className="btn btn-primary" data-testid="route-add" disabled={!account || !what || a.busy}>Add</button>
            {account && what ? null : <p className="field-hint" style={{ margin: 0, flexBasis: "100%" }}>Choose the account and what it may do first.</p>}
          </form>
        )
      ) : null}
    </>
  );
}

// ---- 7 functions -------------------------------------------------------------------------------------------------------
function Switches({ tid, p, a, act, can, kept }: StepProps) {
  const [v, setV] = useKept(kept, p.switches);
  const [asking, setAsking] = useState(false);
  const [deciding, setDeciding] = useState<"confirm" | "return" | null>(null);
  const names = (keys: readonly string[]) => FUNCTIONS.filter((f) => keys.includes(f.key)).map((f) => f.label).join(", ");
  const wait = p.switch_request;
  const changed = FUNCTIONS.filter((f) => !!v[f.key] !== !!p.switches[f.key]);
  const live = p.status === "active";
  const send = (reason: string) =>
    act(() => launchApi.switches(tid, p.property_id, { switches: Object.fromEntries(changed.map((f) => [f.key, !!v[f.key]])), reason, expected_version: p.version }), live && changed.some((f) => v[f.key]) ? "Asked. It goes on when another administrator confirms it." : "Saved.", !live);
  return (
    <>
      <p style={{ margin: 0 }}>{live ? "This property is active. Switching off counts at once and also stops work that is waiting. Switching on waits until another administrator has checked it." : "Choose what this property should do. Nothing runs before it is activated."}</p>
      {wait ? (
        <Notice tone="info">
          <span data-testid="switch-waiting">{who(p, wait.asked_by)} asked on {formatUtc(wait.asked_at)} to switch on: {names(wait.functions)}. Reason: {wait.reason}. {p.may.confirm_switches ? "You can confirm it." : "Another administrator has to confirm it. It stays off until then."}</span>
          {can ? (
            <div className="btn-row" style={{ marginTop: 8 }}>
              {p.may.confirm_switches ? <button type="button" className="btn btn-sm btn-success" data-testid="switch-confirm" disabled={a.busy} onClick={() => setDeciding("confirm")}>Confirm…</button> : null}
              <button type="button" className="btn btn-sm" data-testid="switch-return" disabled={a.busy} onClick={() => setDeciding("return")}>{p.may.confirm_switches ? "Send back…" : "Withdraw…"}</button>
            </div>
          ) : null}
        </Notice>
      ) : null}
      <fieldset disabled={!can || a.busy} className="stack" style={{ border: 0, padding: 0, margin: 0 }}>
        <legend className="sr-only">Functions</legend>
        {FUNCTIONS.map((f) => (
          <label key={f.key} className="check-row">
            <input type="checkbox" role="switch" data-testid={`switch-${f.key}`} checked={!!v[f.key]} onChange={(e) => setV({ ...v, [f.key]: e.target.checked })} /> <span><strong>{f.label}</strong> <span className="muted">{f.what}</span></span>
          </label>
        ))}
      </fieldset>
      {can ? (
        <div><button type="button" className="btn btn-primary" data-testid="switch-save" disabled={!changed.length || a.busy} onClick={() => (live ? setAsking(true) : send("chosen while setting up"))}>{live ? "Change…" : "Save and continue"}</button>{changed.length ? null : <p className="field-hint" style={{ margin: "0.35rem 0 0" }}>{live ? "Switch a function on or off first." : "Nothing is changed here. To leave it so, open the last step above."}</p>}</div>
      ) : null}
      {asking ? (
        <ReasonDialog title="Change what this property does?" confirmLabel="Change" busy={a.busy} testId="switch-dialog" onCancel={() => setAsking(false)} onConfirm={(r) => { setAsking(false); send(r); }}>
          <ul>{changed.map((f) => <li key={f.key}>{f.label}: {v[f.key] ? "on, after another administrator confirms it" : "off"}</li>)}</ul>
        </ReasonDialog>
      ) : null}
      {deciding && wait ? (
        <ReasonDialog title={deciding === "confirm" ? "Switch these functions on?" : "Leave these functions off?"} confirmLabel={deciding === "confirm" ? "Confirm" : "Leave off"} busy={a.busy} testId="switch-decision" onCancel={() => setDeciding(null)} onConfirm={(reason) => { const decision = deciding; setDeciding(null); act(() => launchApi.decideSwitches(tid, p.property_id, { decision, reason, expected_version: p.version }), decision === "confirm" ? "The functions are on." : "The functions stay off."); }}>
          <p>{names(wait.functions)}. {deciding === "confirm" ? "The rights, the brand and the accounts are checked again now. Work may start at once." : "Nothing is changed. It can be asked again."}</p>
        </ReasonDialog>
      ) : null}
    </>
  );
}

// ---- 8 check and start --------------------------------------------------------------------------------------------------
type Move = "request" | "activate" | "return" | "pause" | "archive";
const MOVES: Record<Move, { label: string; title: string; text: string; done: string; tone: "primary" | "success" | "danger" }> = {
  request: { label: "Ask for activation", title: "Ask for activation?", text: "Another administrator checks this property and activates it. Nothing starts before that.", done: "Asked. Another administrator activates it.", tone: "primary" },
  activate: { label: "Activate", title: "Activate this property?", text: "From now on work may start for every function that is switched on. Nothing is published without its own approval.", done: "The property is active.", tone: "success" },
  return: { label: "Send back to draft", title: "Send this property back?", text: "The person who asked can change it and ask again.", done: "It is a draft again.", tone: "primary" },
  pause: { label: "Pause", title: "Pause this property?", text: "No new work starts, and work that is waiting does not start either. Work that is running finishes.", done: "The property is paused.", tone: "danger" },
  archive: { label: "Archive", title: "Archive this property?", text: "This cannot be undone. The property stays readable, its accounts become free.", done: "The property is archived.", tone: "danger" },
};

function Start({ tid, p, d, a, act, can, goTo, tenantParam }: StepProps & { d: PropertyDryRun; goTo: (k: StepKey) => void; tenantParam: string | null }) {
  const id = useId();
  const [move, setMove] = useState<Move | null>(null);
  const [focus, setFocus] = useState(false);
  const [read, setRead] = useState(false);
  const closed = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (focus) closed.current?.focus();
  }, [focus]);
  const open = d.checks.filter((c) => !c.ok);
  const moves: Move[] = [];
  if (p.may.request) moves.push("request");
  if (p.may.activate) moves.push("activate");
  if (can && p.status === "requested") moves.push("return");
  if (can && p.status === "active") moves.push("pause");
  if (can) moves.push("archive");
  return (
    <div ref={closed} tabIndex={-1} className="stack">
      <p style={{ margin: 0 }}>This is a rehearsal. It shows what would happen; nothing is changed and nothing is started.</p>
      {open.length ? (
        <div data-testid="dry-open">
          <strong>{open.length === 1 ? "One point is" : `${open.length} points are`} still open</strong>
          <ul className="list small">
            {open.map((c) => {
              const s = STEPS.find((x) => (x.checks as readonly string[]).includes(c.key));
              return <li key={c.key} className="list-row"><span className="grow"><strong>{c.label}:</strong> {c.detail}</span>{s ? <button type="button" className="btn btn-sm" aria-label={`Open step: ${s.label}`} onClick={() => goTo(s.key)}>Open step</button> : null}</li>;
            })}
          </ul>
        </div>
      ) : (
        <p data-testid="dry-ready" style={{ margin: 0 }}><strong>Everything needed is there.</strong></p>
      )}
      {d.to_confirm && p.status !== "active" && p.status !== "archived" ? (
        <p data-testid="to-confirm" style={{ margin: 0 }}><strong>A person has to confirm who runs it.</strong> {d.to_confirm} The administrator who activates this property reads these words and confirms them.</p>
      ) : null}
      {p.status === "active" || p.status === "archived" ? null : (
        <section className="stack" aria-labelledby={`${id}-who`} data-testid="launch-owner">
          <h3 id={`${id}-who`} style={{ margin: 0 }}>Who brings this launch to the end</h3>
          <AssignPerson kind="task" refId={`launch:${p.property_id}`} tenant={tenantParam} mayGive={can} />
        </section>
      )}
      <ul className="list small" aria-label="What would happen with each function" data-testid="dry-functions">
        {d.functions.map((f) => (
          <li key={f.function} className="list-row" data-function={f.function} data-run={f.would_run ? "yes" : "no"}>
            <span className="grow">
              <strong>{f.label}</strong>
              <br />
              {p.status === "active" && f.would_run ? "Open for work now." : f.result}
            </span>
            <span className="muted">{f.wanted ? "chosen" : "not chosen"}</span>
          </li>
        ))}
      </ul>
      {d.routes.length ? (
        <ul className="list small" data-testid="dry-routes">{d.routes.map((r) => <li key={r.route_id} className="list-row"><span className="grow">{ACTION[r.action]} · {r.account} · {FORMAT_TEXT[r.format] ?? r.format}</span><span className="muted">{r.result}</span></li>)}</ul>
      ) : null}
      {!d.client_active ? <p className="small muted" style={{ margin: 0 }}>The client itself is not active yet. Work starts only after the platform administrator activates the client.</p> : null}
      {p.status === "requested" ? (
        <p data-testid="waiting" style={{ margin: 0 }}>
          Asked by {who(p, p.requested_by)}{p.requested_at ? ` on ${formatUtc(p.requested_at)}` : ""}. {p.why_not === "OWN_WORK" ? "Another administrator has to activate it." : p.may.activate ? "You can activate it." : "An administrator activates it."}
        </p>
      ) : null}
      {moves.length ? (
        <div className="btn-row">
          {moves.map((m) => <button key={m} type="button" className={`btn ${m === "archive" ? "btn-ghost" : `btn-${MOVES[m].tone}`}`} data-testid={`move-${m}`} disabled={a.busy || ((m === "request" || m === "activate") && open.length > 0)} onClick={() => { setRead(false); setMove(m); }}>{MOVES[m].label}</button>)}
        </div>
      ) : null}
      <details>
        <summary>History</summary>
        <ol className="list small" data-testid="property-history">
          {p.history.map((h, i) => <li key={i} className="list-row"><span className="grow">{eventText(h.event)}{typeof h.detail.reason === "string" ? `: ${h.detail.reason}` : ""}</span><span className="muted">{formatUtc(h.created_at)} · {who(p, h.actor_id)}</span></li>)}
        </ol>
        {p.history.length === 0 ? <p className="small muted">Nothing was changed yet.</p> : null}
      </details>
      {move ? (
        <ReasonDialog title={MOVES[move].title} confirmLabel={MOVES[move].label} tone={MOVES[move].tone} busy={a.busy} confirmDisabled={move === "activate" && d.to_confirm != null && !read} testId="move-dialog" onCancel={() => setMove(null)} onConfirm={(reason) => { const m = move; setMove(null); setFocus(true); act(() => launchApi.step(tid, p.property_id, { step: m, reason, expected_version: p.version, confirms_who_runs_it: m === "activate" && read }), MOVES[m].done); }}>
          <p>{MOVES[move].text}</p>
          {move === "activate" && d.to_confirm ? (
            <>
              <p>{d.to_confirm}</p>
              <label className="check-row"><input type="checkbox" checked={read} onChange={(e) => setRead(e.target.checked)} data-testid="confirm-who-runs-it" /> I have read this and I confirm that it is true.</label>
            </>
          ) : null}
        </ReasonDialog>
      ) : null}
    </div>
  );
}
