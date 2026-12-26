"use client";

/**
 * /platform/clients: client list (search, status filter, paging) and the "Onboard client" multi-step form
 * (Mission 37; PROPOSED beyond RC4; sandbox, pre-T00).
 * GET /sandbox/v1/platform/clients?q&status&limit&offset · POST /sandbox/v1/platform/clients · GET /platform/plans.
 * Only a platform_admin may use it; the backend refuses everyone else (PLATFORM_ADMIN_REQUIRED).
 */
import { CreditsInput } from "../m44/CreditsInput";
import { creditsOf } from "../../lib/credits";
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { BrandIn, ClientCreate, ClientList, PlanList } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { CLIENT_STATUSES, SLUG, platformApi } from "../../lib/multiclient-client";
import { NOT_REPORTED, countText } from "../../lib/reported";
import { formatUtc } from "../../lib/format";
import { useSandbox } from "../../lib/use-sandbox";
import { EmptyState, PageHeader, StatusBadge } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { useActorRoles } from "../forms/shared";
import { ROLE_REQUIREMENTS, roleBlock } from "../../lib/roles";
import { ActionStatus, ConnectedOnly, Pager, RoleNote, clientLabel, useAction } from "./common";
import { PlatformTabs } from "./PlatformOverviewView";

const LIMIT = 25;

function Header() {
  return (
    <PageHeader
      eyebrow="Platform · Super Admin"
      title="Clients"
      subtitle="Every client organization on the platform with its lifecycle status, plan and usage counts. Onboarding creates a synthetic sandbox client: no billing, no provider account and no publication is created."
      actions={<PlatformTabs current="/platform/clients" />}
    />
  );
}

export function PlatformClientsView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo")
    return (
      <>
        <Header />
        <ConnectedOnly what="Client management" />
      </>
    );
  return <Connected mode={mode} />;
}

function Connected({ mode }: { mode: ApiMode }) {
  const [q, setQ] = useState("");
  const [applied, setApplied] = useState("");
  const [status, setStatus] = useState("");
  const [offset, setOffset] = useState(0);
  const [onboarding, setOnboarding] = useState(false);
  const ids = { q: useId(), s: useId() };
  const load = useCallback(() => platformApi.clients({ q: applied, status, limit: LIMIT, offset }), [applied, status, offset]);
  const list = useSandbox<ClientList>(mode, load);
  const plans = useSandbox<PlanList>(mode, platformApi.plans);
  const block = roleBlock(useActorRoles(mode), ROLE_REQUIREMENTS.platformAdmin);
  return (
    <ResourceGate resources={[list]} header={<Header />} loadingLabel="Loading clients…" rows={2}>
      {() => {
        const l = list.state.data as ClientList;
        return (
          <>
            <Header />
            <section className="card" aria-labelledby="clients-h">
              <div className="card-head">
                <h2 id="clients-h">Client organizations</h2>
                <button type="button" className="btn btn-primary" data-testid="onboard-open" disabled={!!block} onClick={() => setOnboarding((v) => !v)} aria-expanded={onboarding}>
                  {onboarding ? "Close onboarding" : "Onboard client"}
                </button>
              </div>
              {block ? (
                <div className="card-body">
                  <RoleNote reason={block} />
                </div>
              ) : null}
              {onboarding && !block ? (
                <OnboardForm
                  plansState={plans.state.status === "ok" ? "ok" : plans.state.error ? `Plans could not be loaded: ${plans.state.error.message} (${plans.state.error.error_code})` : "loading"}
                  onRetryPlans={plans.retry}
                  plans={plans.state.data?.items.filter((p) => p.active) ?? []}
                  onCreated={() => {
                    setOffset(0);
                    list.refresh();
                  }}
                />
              ) : null}
              <form
                className="toolbar"
                role="search"
                onSubmit={(e) => {
                  e.preventDefault();
                  setOffset(0);
                  setApplied(q);
                }}
              >
                <div className="field">
                  <label htmlFor={ids.q}>Search</label>
                  <input id={ids.q} className="input" data-testid="clients-search" value={q} maxLength={100} placeholder="Name or id" onChange={(e) => setQ(e.target.value)} />
                </div>
                <div className="field">
                  <label htmlFor={ids.s}>Status</label>
                  <select
                    id={ids.s}
                    className="select"
                    data-testid="clients-status"
                    value={status}
                    onChange={(e) => {
                      setOffset(0);
                      setStatus(e.target.value);
                    }}
                  >
                    <option value="">All</option>
                    {CLIENT_STATUSES.map((s) => (
                      <option key={s} value={s}>
                        {s}
                      </option>
                    ))}
                  </select>
                </div>
                <button type="submit" className="btn" style={{ alignSelf: "end" }} data-testid="clients-search-submit">
                  Search
                </button>
              </form>
              {l.items.length === 0 ? (
                <EmptyState title="No clients match" testId="clients-empty">
                  {applied || status ? "Change the search or the status filter." : "Onboard the first client."}
                </EmptyState>
              ) : (
                <div className="table-wrap">
                  <table data-testid="clients-table">
                    <caption className="sr-only">Clients</caption>
                    <thead>
                      <tr>
                        <th scope="col">Client</th>
                        <th scope="col">Status</th>
                        <th scope="col">Plan</th>
                        <th scope="col" className="num">Brands</th>
                        <th scope="col" className="num">Accounts</th>
                        <th scope="col" className="num">Automations</th>
                        <th scope="col" className="num">Failed runs</th>
                        <th scope="col">Updated</th>
                      </tr>
                    </thead>
                    <tbody>
                      {l.items.map((c) => (
                        <tr key={c.tenant_id} data-testid="client-row" data-tenant={c.tenant_id} data-status={c.status}>
                          <td>
                            <Link href={`/platform/clients/${encodeURIComponent(c.tenant_id)}`} className="cell-title" data-testid="client-link">
                              {clientLabel(c)}
                            </Link>
                            <div className="cell-sub">
                              <code>{c.tenant_id}</code>
                            </div>
                          </td>
                          <td>
                            {c.status ? <StatusBadge value={c.status} /> : NOT_REPORTED}
                            {c.status_reason ? <div className="cell-sub">{c.status_reason}</div> : null}
                          </td>
                          <td data-testid="client-plan">{"plan_id" in c ? (c.plan_id ?? <span className="muted">no plan</span>) : NOT_REPORTED}</td>
                          <td className="num">{countText(c.counts?.brands)}</td>
                          <td className="num">
                            {countText(c.counts?.accounts)} <span className="muted small">({countText(c.counts?.connected_accounts)} connected)</span>
                          </td>
                          <td className="num">{countText(c.counts?.automations)}</td>
                          <td className="num">{countText(c.counts?.failed_runs)}</td>
                          <td>{c.updated_at ? formatUtc(c.updated_at) : NOT_REPORTED}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              <div className="card-foot">
                <Pager total={typeof l.total === "number" ? l.total : l.items.length} limit={l.limit || LIMIT} offset={typeof l.offset === "number" ? l.offset : offset} onChange={setOffset} testId="clients-pager" />
              </div>
            </section>
          </>
        );
      }}
    </ResourceGate>
  );
}

const STEPS = ["Organization", "Plan", "Brands", "Limits", "Review"] as const;

export interface OnboardDraft {
  tenant_id: string;
  display_name: string;
  plan_id: string;
  brands: BrandIn[];
  credit: string;
  spend: string;
  max_brands: string;
  max_accounts: string;
  max_automations: string;
  max_concurrent_runs: string;
  reason: string;
}

const EMPTY: OnboardDraft = { tenant_id: "", display_name: "", plan_id: "", brands: [], credit: "0", spend: "0", max_brands: "", max_accounts: "", max_automations: "", max_concurrent_runs: "", reason: "" };

function intOrNull(v: string): number | null {
  if (v.trim() === "") return null;
  const n = Number(v);
  return Number.isInteger(n) ? n : NaN;
}

/** Client-side mirror of ClientCreate (the backend re-validates every field). */
export function onboardErrors(d: OnboardDraft, step: number): string[] {
  const e: string[] = [];
  if (step >= 0) {
    if (!SLUG.test(d.tenant_id)) e.push("Client id: 2–63 lowercase letters, digits or hyphens, starting with a letter or digit");
    if (!d.display_name.trim() || d.display_name.length > 200) e.push("Display name: 1–200 characters");
  }
  if (step >= 2) {
    const seen = new Set<string>();
    d.brands.forEach((b, i) => {
      if (!SLUG.test(b.brand_id)) e.push(`Brand ${i + 1}: id must be a lowercase slug`);
      if (!b.name.trim()) e.push(`Brand ${i + 1}: name is required`);
      if (seen.has(b.brand_id)) e.push(`Brand ${i + 1}: duplicate id`);
      seen.add(b.brand_id);
    });
    if (d.brands.length > 20) e.push("At most 20 brands");
  }
  if (step >= 3) {
    const lim: [string, string, number][] = [
      ["Credit allocation", d.credit, 10 ** 12],
      ["Monthly spend limit", d.spend, 10 ** 12],
      ["Max brands", d.max_brands, 1000],
      ["Max accounts", d.max_accounts, 10000],
      ["Max automations", d.max_automations, 10000],
      ["Max concurrent runs", d.max_concurrent_runs, 100],
    ];
    for (const [label, v, max] of lim) {
      const n = intOrNull(v);
      if (n !== null && (Number.isNaN(n) || n < 0 || n > max)) e.push(`${label}: a whole number from 0 to ${max}`);
    }
  }
  return e;
}

function toBody(d: OnboardDraft): ClientCreate {
  const b: ClientCreate = {
    tenant_id: d.tenant_id,
    display_name: d.display_name.trim(),
    plan_id: d.plan_id || null,
    brands: d.brands.map((x) => ({ brand_id: x.brand_id, name: x.name.trim(), regulated: !!x.regulated })),
    credit_allocation_microcredits: intOrNull(d.credit) ?? 0,
    spend_limit_microcredits: intOrNull(d.spend) ?? 0,
  };
  for (const k of ["max_brands", "max_accounts", "max_automations", "max_concurrent_runs"] as const) {
    const n = intOrNull(d[k]);
    if (n !== null) b[k] = n;
  }
  if (d.reason.trim()) b.reason = d.reason.trim();
  return b;
}

function OnboardForm({ plans, plansState, onRetryPlans, onCreated }: { plans: { plan_id: string; name: string }[]; plansState: "ok" | "loading" | string; onRetryPlans: () => void; onCreated: () => void }) {
  const [d, setD] = useState<OnboardDraft>(EMPTY);
  const [step, setStep] = useState(0);
  const a = useAction();
  const id = useId();
  const errs = onboardErrors(d, step);
  const set = (p: Partial<OnboardDraft>) => setD((x) => ({ ...x, ...p }));
  return (
    <form
      className="card-body stack"
      aria-labelledby={`${id}-h`}
      data-testid="onboard-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (errs.length) return;
        if (step < STEPS.length - 1) {
          setStep(step + 1);
          return;
        }
        void a.run(async () => {
          const c = await platformApi.createClient(toBody(d));
          setD(EMPTY);
          setStep(0);
          onCreated();
          return `Client ${c.tenant_id} onboarded with status ${c.status} and ${c.brands.length} brand(s). Paid execution and publishing stay OFF.`;
        });
      }}
    >
      <h3 id={`${id}-h`}>Onboard a client</h3>
      <ol className="stepper" aria-label="Onboarding steps">
        {STEPS.map((s, i) => (
          <li key={s} aria-current={i === step ? "step" : undefined} data-testid={`onboard-step-${i}`}>
            {i + 1}. {s}
          </li>
        ))}
      </ol>
      {step === 0 && (
        <div className="form-grid">
          <div className="field">
            <label htmlFor={`${id}-t`}>Client id</label>
            <input id={`${id}-t`} className="input" data-testid="onboard-tenant-id" value={d.tenant_id} maxLength={63} required onChange={(e) => set({ tenant_id: e.target.value.toLowerCase() })} aria-describedby={`${id}-t-h`} />
            <span id={`${id}-t-h`} className="field-hint">Permanent lowercase slug, e.g. acme-finance.</span>
          </div>
          <div className="field">
            <label htmlFor={`${id}-n`}>Display name</label>
            <input id={`${id}-n`} className="input" data-testid="onboard-name" value={d.display_name} maxLength={200} required onChange={(e) => set({ display_name: e.target.value })} />
          </div>
        </div>
      )}
      {step === 1 && (
        <div className="field">
          <label htmlFor={`${id}-p`}>Plan</label>
          <select id={`${id}-p`} className="select" data-testid="onboard-plan" value={d.plan_id} onChange={(e) => set({ plan_id: e.target.value })}>
            <option value="">{plansState === "loading" ? "Loading plans…" : "No plan (platform defaults)"}</option>
            {plans.map((p) => (
              <option key={p.plan_id} value={p.plan_id}>
                {p.name} ({p.plan_id})
              </option>
            ))}
          </select>
          {plansState !== "ok" && plansState !== "loading" ? (
            <p className="small" role="alert" data-testid="onboard-plans-error" style={{ margin: 0 }}>
              {plansState}. A client created now gets no plan.{" "}
              <button type="button" className="btn btn-sm" onClick={onRetryPlans}>
                Load plans again
              </button>
            </p>
          ) : null}
          <span className="field-hint">Plans carry entitlements and limits only. Prices are pending the owner and never shown.</span>
        </div>
      )}
      {step === 2 && (
        <fieldset className="stack" style={{ border: 0, padding: 0, margin: 0 }}>
          <legend className="field-label">Brands</legend>
          {d.brands.length === 0 ? <p className="muted small">No brands yet; brands can also be added later.</p> : null}
          {d.brands.map((b, i) => (
            <div key={i} className="form-grid" data-testid="onboard-brand">
              <div className="field">
                <label htmlFor={`${id}-b${i}`}>Brand id</label>
                <input id={`${id}-b${i}`} className="input" data-testid="onboard-brand-id" value={b.brand_id} maxLength={63} onChange={(e) => set({ brands: d.brands.map((x, j) => (j === i ? { ...x, brand_id: e.target.value.toLowerCase() } : x)) })} />
              </div>
              <div className="field">
                <label htmlFor={`${id}-bn${i}`}>Brand name</label>
                <input id={`${id}-bn${i}`} className="input" data-testid="onboard-brand-name" value={b.name} maxLength={200} onChange={(e) => set({ brands: d.brands.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)) })} />
              </div>
              <label className="check-row">
                <input type="checkbox" checked={!!b.regulated} onChange={(e) => set({ brands: d.brands.map((x, j) => (j === i ? { ...x, regulated: e.target.checked } : x)) })} /> Regulated (financial content rules apply)
              </label>
              <button type="button" className="btn btn-sm btn-ghost" onClick={() => set({ brands: d.brands.filter((_, j) => j !== i) })}>
                Remove brand
              </button>
            </div>
          ))}
          <button type="button" className="btn btn-sm" data-testid="onboard-add-brand" disabled={d.brands.length >= 20} onClick={() => set({ brands: [...d.brands, { brand_id: "", name: "", regulated: false }] })}>
            Add brand
          </button>
        </fieldset>
      )}
      {step === 3 && (
        <div className="form-grid">
          {(
            [
              ["credit", "Credit allocation (credits; for information, stops nothing)"],
              ["spend", "Monthly spend limit (credits; 0 = no limit)"],
              ["max_brands", "Max brands (blank = plan default)"],
              ["max_accounts", "Max accounts (blank = plan default)"],
              ["max_automations", "Max automations (blank = plan default)"],
              ["max_concurrent_runs", "Max concurrent runs (blank = plan default)"],
            ] as const
          ).map(([k, label]) => (
            <div key={k} className="field">
              <label htmlFor={`${id}-${k}`}>{label}</label>
              {k === "credit" || k === "spend" ? (
                <CreditsInput id={`${id}-${k}`} data-testid={`onboard-${k}`} value={d[k]} onChange={(t) => set({ [k]: t } as Partial<OnboardDraft>)} />
              ) : (
                <input id={`${id}-${k}`} className="input" inputMode="numeric" data-testid={`onboard-${k}`} value={d[k]} onChange={(e) => set({ [k]: e.target.value } as Partial<OnboardDraft>)} />
              )}
            </div>
          ))}
          <p className="small muted span-2">Credits are limits, not a price. Paid work stays switched off whatever these limits say.</p>
        </div>
      )}
      {step === 4 && (
        <div className="stack" data-testid="onboard-review">
          <dl className="kv">
            <dt>Client</dt>
            <dd>
              {d.display_name} (<code>{d.tenant_id}</code>)
            </dd>
            <dt>Plan</dt>
            <dd>{d.plan_id || "none"}</dd>
            <dt>Brands</dt>
            <dd>{d.brands.length ? d.brands.map((b) => b.brand_id).join(", ") : "none"}</dd>
            <dt>Credit / spend limit</dt>
            <dd>
              {creditsOf(d.credit || "0")} / {creditsOf(d.spend || "0")} credits
            </dd>
          </dl>
          <div className="field">
            <label htmlFor={`${id}-r`}>Onboarding note (optional, audited)</label>
            <input id={`${id}-r`} className="input" data-testid="onboard-reason" value={d.reason} maxLength={500} onChange={(e) => set({ reason: e.target.value })} />
          </div>
        </div>
      )}
      {errs.length ? (
        <ul className="muted" data-testid="onboard-errors" style={{ margin: 0, paddingLeft: "1.1rem" }}>
          {errs.map((x) => (
            <li key={x}>{x}</li>
          ))}
        </ul>
      ) : null}
      <div className="btn-row">
        <button type="button" className="btn" disabled={step === 0 || a.busy} onClick={() => setStep(step - 1)} data-testid="onboard-back">
          Back
        </button>
        <button type="submit" className="btn btn-primary" disabled={errs.length > 0 || a.busy} data-testid={step === STEPS.length - 1 ? "onboard-submit" : "onboard-next"}>
          {a.busy ? "Working…" : step === STEPS.length - 1 ? "Create client" : "Next"}
        </button>
      </div>
      <ActionStatus a={a} testId="onboard" />
    </form>
  );
}
