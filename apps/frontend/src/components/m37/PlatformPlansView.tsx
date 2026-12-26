"use client";

/**
 * /platform/plans: subscription plan editor (Mission 37; PROPOSED beyond RC4; sandbox, pre-T00).
 * GET /sandbox/v1/platform/plans · PUT /sandbox/v1/platform/plans (expected_version for an existing plan).
 * This page keeps the limits. Price, credits, trial and extras of a plan are versioned terms: /platform/commercial/prices.
 */
import Link from "next/link";
import { useId, useState } from "react";
import type { PlanIn, PlanList, PlanOut } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { SLUG, platformApi } from "../../lib/multiclient-client";
import { useSandbox } from "../../lib/use-sandbox";
import { EmptyState, PageHeader, StatusBadge } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { useActorRoles } from "../forms/shared";
import { ROLE_REQUIREMENTS, roleBlock } from "../../lib/roles";
import { ActionError, ActionStatus, ConnectedOnly, RoleNote, useAction, type Action } from "./common";
import { PlatformTabs } from "./PlatformOverviewView";

function Header() {
  return (
    <PageHeader
      eyebrow="Platform · Plans"
      title="Plans and entitlements"
      subtitle="The limits of each plan. What a plan costs and contains is entered under Prices and plans."
      actions={<PlatformTabs current="/platform/plans" />}
    />
  );
}

export function PlatformPlansView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo")
    return (
      <>
        <Header />
        <ConnectedOnly what="The plan editor" />
      </>
    );
  return <Connected mode={mode} />;
}

const LIMIT_KEYS = ["max_brands", "max_accounts", "max_automations", "max_concurrent_runs"] as const;

function Connected({ mode }: { mode: ApiMode }) {
  const plans = useSandbox<PlanList>(mode, platformApi.plans);
  const [editing, setEditing] = useState<PlanOut | "new" | null>(null);
  // Mission 42: held here, not in PlanForm: a save closes the form, which would discard its confirmation (as cf905a7).
  const save = useAction();
  const block = roleBlock(useActorRoles(mode), ROLE_REQUIREMENTS.platformAdmin);
  const edit = (p: PlanOut | "new" | null) => {
    save.reset();
    setEditing(p);
  };
  return (
    <ResourceGate resources={[plans]} header={<Header />} loadingLabel="Loading plans…">
      {() => {
        const items = (plans.state.data as PlanList).items;
        return (
          <>
            <Header />
            <section className="card" aria-labelledby="plans-h">
              <div className="card-head">
                <h2 id="plans-h">Plans</h2>
                <button type="button" className="btn btn-primary" data-testid="plan-new" disabled={!!block || save.busy} onClick={() => edit("new")}>
                  New plan
                </button>
              </div>
              {block || save.done ? (
                <div className="card-body stack">
                  <RoleNote reason={block} />
                  <ActionStatus a={{ done: save.done, error: null }} testId="plan" />
                </div>
              ) : null}
              {items.length === 0 ? (
                <EmptyState title="No plans" testId="plans-empty" />
              ) : (
                <div className="table-wrap">
                  <table data-testid="plans-table">
                    <thead>
                      <tr>
                        <th scope="col">Plan</th>
                        <th scope="col">Limits</th>
                        <th scope="col">Price</th>
                        <th scope="col">State</th>
                        <th scope="col">
                          <span className="sr-only">Actions</span>
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {items.map((p) => (
                        <tr key={p.plan_id} data-testid="plan-row" data-plan={p.plan_id}>
                          <td>
                            <div className="cell-title">{p.name}</div>
                            <div className="cell-sub">
                              <code>{p.plan_id}</code> · v{p.version}
                              {p.description ? ` · ${p.description}` : ""}
                            </div>
                          </td>
                          <td className="small">
                            {Object.keys(p.limits).length === 0
                              ? "none"
                              : Object.entries(p.limits)
                                  .map(([k, v]) => `${k.replace(/_/g, " ")}: ${String(v)}`)
                                  .join(" · ")}
                          </td>
                          <td>
                            <Link href="/platform/commercial/prices" data-testid="plan-price-status">
                              Under Prices and plans
                            </Link>
                          </td>
                          <td>
                            <StatusBadge value={p.active ? "active" : "inactive"} />
                          </td>
                          <td>
                            <button type="button" className="btn btn-sm" data-testid="plan-edit" disabled={!!block || save.busy} onClick={() => edit(p)}>
                              Edit
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              {editing ? (
                <PlanForm
                  key={editing === "new" ? "new" : `${editing.plan_id}-${editing.version}`}
                  plan={editing === "new" ? null : editing}
                  a={save}
                  onDone={() => {
                    setEditing(null);
                    plans.refresh();
                  }}
                  onCancel={() => edit(null)}
                />
              ) : null}
            </section>
          </>
        );
      }}
    </ResourceGate>
  );
}

function PlanForm({ plan, a, onDone, onCancel }: { plan: PlanOut | null; a: Action; onDone: () => void; onCancel: () => void }) {
  const id = useId();
  const [pid, setPid] = useState(plan?.plan_id ?? "");
  const [name, setName] = useState(plan?.name ?? "");
  const [desc, setDesc] = useState(plan?.description ?? "");
  const [active, setActive] = useState(plan?.active ?? true);
  const [limits, setLimits] = useState<Record<string, string>>(() =>
    Object.fromEntries(LIMIT_KEYS.map((k) => [k, plan && typeof plan.limits[k] === "number" ? String(plan.limits[k]) : ""])),
  );
  const errs: string[] = [];
  if (!SLUG.test(pid)) errs.push("Plan id: lowercase slug (2–63 characters)");
  if (!name.trim() || name.length > 120) errs.push("Name: 1–120 characters");
  for (const k of LIMIT_KEYS) {
    const s = limits[k].trim();
    if (s && !(Number.isInteger(Number(s)) && Number(s) >= 0)) errs.push(`${k.replace(/_/g, " ")}: a whole number ≥ 0`);
  }
  return (
    <form
      className="card-body stack"
      data-testid="plan-form"
      aria-labelledby={`${id}-h`}
      onSubmit={(e) => {
        e.preventDefault();
        if (errs.length) return;
        const body: PlanIn = {
          plan_id: pid,
          name: name.trim(),
          description: desc.trim() || null,
          active,
          limits: Object.fromEntries(LIMIT_KEYS.filter((k) => limits[k].trim() !== "").map((k) => [k, Number(limits[k])])),
          entitlements: plan?.entitlements ?? {},
          ...(plan ? { expected_version: plan.version } : {}),
        };
        void a.run(async () => {
          const r = await platformApi.savePlan(body);
          onDone();
          return `Plan ${r.plan_id} saved (version ${r.version}).`;
        });
      }}
    >
      <h3 id={`${id}-h`}>{plan ? `Edit ${plan.name}` : "New plan"}</h3>
      <div className="form-grid">
        <div className="field">
          <label htmlFor={`${id}-id`}>Plan id</label>
          <input id={`${id}-id`} className="input" data-testid="plan-id" value={pid} disabled={!!plan} maxLength={63} onChange={(e) => setPid(e.target.value.toLowerCase())} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-n`}>Name</label>
          <input id={`${id}-n`} className="input" data-testid="plan-name" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />
        </div>
        <div className="field span-2">
          <label htmlFor={`${id}-d`}>Description</label>
          <input id={`${id}-d`} className="input" value={desc} maxLength={1000} onChange={(e) => setDesc(e.target.value)} />
        </div>
        {LIMIT_KEYS.map((k) => (
          <div className="field" key={k}>
            <label htmlFor={`${id}-${k}`}>{k.replace(/_/g, " ")}</label>
            <input id={`${id}-${k}`} className="input" inputMode="numeric" data-testid={`plan-${k}`} value={limits[k]} onChange={(e) => setLimits({ ...limits, [k]: e.target.value })} />
          </div>
        ))}
        <label className="check-row span-2">
          <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} /> Active (offered on onboarding)
        </label>
      </div>
      <p className="small muted">
        The price, the credits and the trial of a plan are entered under <Link href="/platform/commercial/prices">Prices and plans</Link>.
      </p>
      {errs.length ? (
        <ul className="muted" data-testid="plan-errors">
          {errs.map((x) => (
            <li key={x}>{x}</li>
          ))}
        </ul>
      ) : null}
      <div className="btn-row">
        <button type="button" className="btn" onClick={onCancel} disabled={a.busy}>
          Cancel
        </button>
        <button type="submit" className="btn btn-primary" disabled={a.busy || errs.length > 0} data-testid="plan-save">
          Save plan
        </button>
      </div>
      {a.error ? <ActionError error={a.error} testId="plan-error" /> : null}
    </form>
  );
}
