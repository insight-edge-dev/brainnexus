"use client";

/**
 * /platform/clients/[tenantId]: one client (Mission 37; PROPOSED beyond RC4; sandbox, pre-T00).
 * GET /clients/{id} · GET /clients/{id}/lifecycle · POST /platform/clients/{id}/status (reason + expected_version) ·
 * PUT /platform/clients/{id}/limits (expected_version of the entitlements) · POST /clients/{id}/brands.
 * Lifecycle actions always go through the reason dialog; the backend enforces the transition table and versions.
 * Mission 38: client profile editing (display name, plan) through PATCH /clients/{id} with expected_version.
 */
import { CreditsInput } from "../m44/CreditsInput";
import { creditsText } from "../../lib/credits";
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { ClientLimits, ClientOut, LifecycleList, PlanList } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { CLIENT_TRANSITIONS, SLUG, clientsApi, microcredits, platformApi } from "../../lib/multiclient-client";
import { formatUtc } from "../../lib/format";
import { flagText, reported } from "../../lib/reported";
import { useSandbox } from "../../lib/use-sandbox";
import { PageHeader, StatusBadge } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { useActorRoles } from "../forms/shared";
import { ROLE_REQUIREMENTS, roleBlock } from "../../lib/roles";
import { ActionStatus, ConnectedOnly, ReasonDialog, RoleNote, rememberScope, useAction } from "./common";
import { PlatformTabs } from "./PlatformOverviewView";

function Header({ title }: { title?: string }) {
  return (
    <PageHeader
      eyebrow="Platform · Client"
      title={title ?? "Client"}
      subtitle="Lifecycle, entitlements, brands and history of one client. Every change is versioned and audited by the backend."
      actions={<PlatformTabs current="/platform/clients" />}
    />
  );
}

export function PlatformClientDetailView({ mode, tenantId }: { mode: ApiMode; tenantId: string }) {
  if (mode === "offline-demo")
    return (
      <>
        <Header />
        <ConnectedOnly what="Client management" />
      </>
    );
  return <Connected mode={mode} tenantId={tenantId} />;
}

const TONE: Record<string, "primary" | "success" | "danger"> = { active: "success", suspended: "danger", archived: "danger" };

function Connected({ mode, tenantId }: { mode: ApiMode; tenantId: string }) {
  const loadClient = useCallback(() => clientsApi.get(tenantId), [tenantId]);
  const loadLife = useCallback(() => clientsApi.lifecycle(tenantId), [tenantId]);
  const client = useSandbox<ClientOut>(mode, loadClient);
  const life = useSandbox<LifecycleList>(mode, loadLife);
  const [target, setTarget] = useState<"active" | "suspended" | "archived" | null>(null);
  const a = useAction();
  const block = roleBlock(useActorRoles(mode), ROLE_REQUIREMENTS.platformAdmin);
  const refresh = () => {
    client.refresh();
    life.refresh();
  };
  return (
    <ResourceGate resources={[client, life]} header={<Header />} loadingLabel="Loading the client…" rows={2}>
      {() => {
        const c = client.state.data as ClientOut;
        const allowed = CLIENT_TRANSITIONS[c.status] ?? [];
        return (
          <>
            <Header title={c.display_name ?? c.name} />
            <p className="small">
              <Link href="/platform/clients">← All clients</Link>
            </p>
            <section className="card" aria-labelledby="cl-h" data-testid="client-detail" data-status={c.status} data-version={c.version}>
              <div className="card-head">
                <h2 id="cl-h">
                  <code>{c.tenant_id}</code> <StatusBadge value={c.status} />
                </h2>
                <div className="btn-row" data-testid="lifecycle-actions">
                  {allowed.map((s) => (
                    <button key={s} type="button" className={`btn btn-sm btn-${TONE[s]}`} data-testid={`lifecycle-${s}`} onClick={() => setTarget(s)} disabled={a.busy || !!block}>
                      {s === "active" ? "Activate" : s === "suspended" ? "Suspend" : "Archive"}
                    </button>
                  ))}
                  {allowed.length === 0 ? <span className="muted small">No lifecycle action from {c.status}.</span> : null}
                </div>
              </div>
              <div className="card-body">
                <dl className="kv">
                  <dt>Status reason</dt>
                  <dd>{reported(c.status_reason)}</dd>
                  <dt>Plan</dt>
                  <dd>{c.plan_id ?? "no plan"}</dd>
                  <dt>Paid execution</dt>
                  <dd data-testid="client-paid">{flagText(c.paid_execution_enabled)}</dd>
                  <dt>Publishing</dt>
                  <dd data-testid="client-publishing">{flagText(c.publishing_enabled)}</dd>
                  <dt>Record version</dt>
                  <dd>{c.version}</dd>
                </dl>
                <RoleNote reason={block} />
                <ActionStatus a={a} testId="lifecycle" />
              </div>
            </section>
            {target ? (
              <ReasonDialog
                title={`${target === "active" ? "Activate" : target === "suspended" ? "Suspend" : "Archive"} ${c.display_name ?? c.tenant_id}?`}
                confirmLabel={target === "active" ? "Activate" : target === "suspended" ? "Suspend" : "Archive"}
                tone={TONE[target]}
                busy={a.busy}
                testId="lifecycle-dialog"
                onCancel={() => setTarget(null)}
                onConfirm={(reason) =>
                  void a
                    .run(async () => {
                      const r = await platformApi.transition(c.tenant_id, { status: target, reason, expected_version: c.version });
                      return `Client is now ${r.status}.`;
                    })
                    .then(() => {
                      setTarget(null);
                      refresh();
                    })
                }
              >
                <p>
                  {target === "suspended"
                    ? "A suspended client cannot create accounts or automations and no run starts."
                    : target === "archived"
                      ? "Archiving is terminal: the client becomes read-only."
                      : "The client can create and run automations again (synthetic sandbox only)."}
                </p>
              </ReasonDialog>
            ) : null}
            <ProfileEditor mode={mode} c={c} block={block} onSaved={refresh} />
            <div className="grid grid-2 mt-2">
              <LimitsEditor c={c} block={block} onSaved={refresh} />
              <BrandsPanel c={c} block={block} onSaved={refresh} />
            </div>
            <section className="card mt-2" aria-labelledby="life-h">
              <div className="card-head">
                <h2 id="life-h">Lifecycle history</h2>
              </div>
              <div className="table-wrap">
                <table data-testid="lifecycle-table">
                  <thead>
                    <tr>
                      <th scope="col">When</th>
                      <th scope="col">Change</th>
                      <th scope="col">Reason</th>
                      <th scope="col">Actor</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(life.state.data as LifecycleList).items.length === 0 ? (
                      <tr>
                        <td colSpan={4} className="muted">
                          No lifecycle events reported.
                        </td>
                      </tr>
                    ) : (
                      (life.state.data as LifecycleList).items.map((e) => (
                        <tr key={e.event_id} data-testid="lifecycle-row">
                          <td>{formatUtc(e.created_at)}</td>
                          <td>
                            {e.from_status ?? "—"} → <strong>{e.to_status}</strong>
                          </td>
                          <td>{e.reason}</td>
                          <td>
                            <code>{e.actor_id}</code>
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </section>
          </>
        );
      }}
    </ResourceGate>
  );
}

const LIMIT_FIELDS = [
  ["credit_allocation_microcredits", "Credit allocation (credits; for information, stops nothing)", 10 ** 12],
  ["spend_limit_microcredits", "Monthly spend limit (credits; 0 = no limit)", 10 ** 12],
  ["max_brands", "Max brands", 1000],
  ["max_accounts", "Max accounts", 10000],
  ["max_automations", "Max automations", 10000],
  ["max_concurrent_runs", "Max concurrent runs", 100],
] as const;
type LimitKey = (typeof LIMIT_FIELDS)[number][0];

function LimitsEditor({ c, block, onSaved }: { c: ClientOut; block: string | null; onSaved: () => void }) {
  const e = c.entitlements;
  const id = useId();
  const [v, setV] = useState<Record<LimitKey, string>>(() => Object.fromEntries(LIMIT_FIELDS.map(([k]) => [k, e ? String(e[k]) : ""])) as Record<LimitKey, string>);
  const a = useAction();
  const errs = LIMIT_FIELDS.flatMap(([k, label, max]) => {
    const s = v[k].trim();
    if (s === "") return [];
    const n = Number(s);
    return Number.isInteger(n) && n >= 0 && n <= max ? [] : [k.endsWith("microcredits") ? `${label}: an amount from 0 to ${creditsText(max)}` : `${label}: a whole number from 0 to ${max}`];
  });
  return (
    <section className="card" aria-labelledby={`${id}-h`} data-testid="limits-editor">
      <div className="card-head">
        <h2 id={`${id}-h`}>Entitlements and limits</h2>
        <span className="small muted">version {e ? e.version : "not reported"}</span>
      </div>
      {!e ? (
        <div className="card-body muted">No entitlements reported for this client.</div>
      ) : (
        <form
          className="card-body stack"
          onSubmit={(ev) => {
            ev.preventDefault();
            if (errs.length) return;
            const body: ClientLimits = { expected_version: e.version };
            for (const [k] of LIMIT_FIELDS) if (v[k].trim() !== "") body[k] = Number(v[k]);
            void a.run(async () => {
              const r = await platformApi.setLimits(c.tenant_id, body);
              onSaved();
              return `Limits saved (entitlements version ${r.entitlements?.version ?? "not reported"}).`;
            });
          }}
        >
          <div className="form-grid">
            {LIMIT_FIELDS.map(([k, label]) => (
              <div className="field" key={k}>
                <label htmlFor={`${id}-${k}`}>{label}</label>
                {k.endsWith("microcredits") ? (
                  <CreditsInput id={`${id}-${k}`} data-testid={`limit-${k}`} value={v[k]} onChange={(t) => (setV({ ...v, [k]: t }), a.done && a.reset())} />
                ) : (
                  <input id={`${id}-${k}`} className="input" inputMode="numeric" data-testid={`limit-${k}`} value={v[k]} onChange={(ev) => (setV({ ...v, [k]: ev.target.value }), a.done && a.reset())} />
                )}
                <span className="field-hint">Current: {k.endsWith("microcredits") ? microcredits(e[k]) : e[k]}</span>
              </div>
            ))}
          </div>
          {errs.length ? (
            <ul className="muted" data-testid="limits-errors">
              {errs.map((x) => (
                <li key={x}>{x}</li>
              ))}
            </ul>
          ) : null}
          <div>
            <button type="submit" className="btn btn-primary" disabled={a.busy || !!block || errs.length > 0} data-testid="limits-save">
              {a.busy ? "Saving…" : "Save limits"}
            </button>
          </div>
          <ActionStatus a={a} testId="limits" />
        </form>
      )}
    </section>
  );
}

function BrandsPanel({ c, block, onSaved }: { c: ClientOut; block: string | null; onSaved: () => void }) {
  const id = useId();
  const [bid, setBid] = useState("");
  const [name, setName] = useState("");
  const a = useAction();
  const err = bid && !SLUG.test(bid) ? "Brand id: lowercase slug (2–63 characters)" : null;
  return (
    <section className="card" aria-labelledby={`${id}-h`} data-testid="client-brands">
      <div className="card-head">
        <h2 id={`${id}-h`}>Brands</h2>
      </div>
      <div className="card-body stack">
        {c.brands.length === 0 ? (
          <p className="muted">No brands yet.</p>
        ) : (
          <ul className="list">
            {c.brands.map((b) => (
              <li key={b.brand_id} className="list-row" data-testid="client-brand-row">
                <div>
                  <div className="list-title">{b.name}</div>
                  <div className="list-sub">
                    <code>{b.brand_id}</code> · version {b.version}
                  </div>
                </div>
                <StatusBadge value={b.status} />
              </li>
            ))}
          </ul>
        )}
        <form
          className="form-grid"
          onSubmit={(e) => {
            e.preventDefault();
            if (err || !bid || !name.trim()) return;
            void a.run(async () => {
              const b = await clientsApi.addBrand(c.tenant_id, { brand_id: bid, name: name.trim() });
              setBid("");
              setName("");
              onSaved();
              return `Brand ${b.brand_id} added.`;
            });
          }}
        >
          <div className="field">
            <label htmlFor={`${id}-b`}>New brand id</label>
            <input id={`${id}-b`} className="input" data-testid="brand-add-id" value={bid} maxLength={63} onChange={(e) => (setBid(e.target.value.toLowerCase()), a.done && a.reset())} />
          </div>
          <div className="field">
            <label htmlFor={`${id}-n`}>Brand name</label>
            <input id={`${id}-n`} className="input" data-testid="brand-add-name" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />
          </div>
          {err ? <p className="small muted span-2">{err}</p> : null}
          <div className="span-2">
            <button type="submit" className="btn" disabled={a.busy || !!block || !!err || !bid || !name.trim()} data-testid="brand-add-submit">
              Add brand
            </button>
          </div>
        </form>
        <ActionStatus a={a} testId="brand-add" />
        <p className="small muted">
          <Link href="/workspace" data-testid="client-open-workspace" onClick={() => rememberScope(c.tenant_id)}>
            Open the client workspace
          </Link> to manage accounts, knowledge and activity.
        </p>
      </div>
    </section>
  );
}

function ProfileEditor({ mode, c, block, onSaved }: { mode: ApiMode; c: ClientOut; block: string | null; onSaved: () => void }) {
  const id = useId();
  const plans = useSandbox<PlanList>(mode, platformApi.plans);
  const [name, setName] = useState(c.display_name ?? "");
  const [plan, setPlan] = useState(c.plan_id ?? "");
  const a = useAction();
  const archived = c.status === "archived";
  const changed = name.trim() !== (c.display_name ?? "") || plan !== (c.plan_id ?? "");
  const errs = [!name.trim() ? "Display name: required" : null, name.length > 200 ? "Display name: at most 200 characters" : null].filter((x): x is string => !!x);
  const options = (plans.state.data?.items ?? []).filter((p) => p.active || p.plan_id === c.plan_id);
  return (
    <form
      className="card card-pad stack mt-2"
      data-testid="client-profile"
      aria-labelledby={`${id}-h`}
      onSubmit={(e) => {
        e.preventDefault();
        if (errs.length || !changed) return;
        void a
          .run(async () => {
            const r = await clientsApi.update(c.tenant_id, {
              expected_version: c.version,
              ...(name.trim() !== (c.display_name ?? "") ? { display_name: name.trim() } : {}),
              ...(plan !== (c.plan_id ?? "") ? { plan_id: plan || null } : {}),
            });
            return `Client profile saved (version ${r.version}).`;
          })
          .then((ok) => ok && onSaved());
      }}
    >
      <h2 id={`${id}-h`}>Client profile</h2>
      <div className="form-grid">
        <div className="field">
          <label htmlFor={`${id}-n`}>Display name</label>
          <input id={`${id}-n`} className="input" data-testid="profile-name" value={name} maxLength={200} disabled={archived} onChange={(e) => (setName(e.target.value), a.done && a.reset())} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-p`}>Plan (price pending owner)</label>
          <select id={`${id}-p`} className="select" data-testid="profile-plan" value={plan} disabled={archived || plans.state.status !== "ok"} onChange={(e) => (setPlan(e.target.value), a.done && a.reset())}>
            <option value="">No plan</option>
            {c.plan_id && !options.some((p) => p.plan_id === c.plan_id) ? <option value={c.plan_id}>{c.plan_id}</option> : null}
            {options.map((p) => (
              <option key={p.plan_id} value={p.plan_id}>
                {p.name} ({p.plan_id})
              </option>
            ))}
          </select>
          {plans.state.status === "error" ? <span className="field-hint">Plans could not be loaded: {plans.state.error?.message}</span> : null}
        </div>
      </div>
      {errs.length ? (
        <ul className="muted small" data-testid="profile-errors">
          {errs.map((x) => (
            <li key={x}>{x}</li>
          ))}
        </ul>
      ) : null}
      <div>
        <button type="submit" className="btn btn-primary" data-testid="profile-save" disabled={a.busy || archived || !!block || !changed || errs.length > 0}>
          Save profile
        </button>
      </div>
      <p className="small muted">Saved with record version {c.version}; a concurrent change is refused (VERSION_CONFLICT). Changing the plan never creates a price or a payment.</p>
      <ActionStatus a={a} testId="profile" />
    </form>
  );
}
