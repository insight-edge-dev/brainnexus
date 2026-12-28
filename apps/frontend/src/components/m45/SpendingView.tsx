"use client";

/**
 * /spending (Mission 45, PROPOSED ADR-0076, beyond RC4; sandbox, pre-T00): what a client may spend on real AI content. A named
 * person with the right allows a budget for a provider, or one total for an automation until a date, and can end it at once.
 * Every amount and state on this page is the backend's.
 */
import Link from "next/link";
import { useCallback, useId, useState, type FormEvent } from "react";
import type { ClientSpendingOut, GenerationActivationOut, SpendingApproval } from "../../contracts/generated";
import { contentHref } from "../../lib/content-client";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { registerErrorText } from "../../lib/multiclient-client";
import { activationApi, microOf, modeOf, PERIOD, REVIEWER_ROLES, SPENDING_ERROR_TEXT, spendingApi, STATE, usdOf, usedText } from "../../lib/spending-client";
import { providerName } from "../../lib/studio-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, ConnectedOnly, ReasonDialog, RoleNote, ScopeBar, ScopeOnNotFound, useAction, useWorkspaceScope, type WorkspaceScope } from "../m37/common";
import { SectionGate } from "../m41/common";
import { ScopeRequired } from "../ScopeRequired";
import { EmptyState, LoadingState, Notice, PageHeader } from "../ui/primitives";
import { AfterRestore } from "./AfterRestore";
import { OpenOrders } from "./GuardianProviders";
import { CodeField, MissingList } from "./parts";
import { ServerActivation } from "./ServerActivation";
import "../avatar-studio/studio.css";

registerErrorText(SPENDING_ERROR_TEXT);

const Header = () => <PageHeader eyebrow="Settings" title="Spending approvals" subtitle="What may be spent on real AI content, who allowed it and what is left. Without an approval everything stays simulated and costs nothing." />;

export function SpendingView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo")
    return (
      <>
        <Header />
        <ConnectedOnly what="Spending approvals" />
      </>
    );
  return <Connected mode={mode} />;
}

function Connected({ mode }: { mode: ApiMode }) {
  const scope = useWorkspaceScope(mode);
  const viewer = !scope.admin && !!scope.roles?.includes("client_viewer");
  // the Super Admin and the reviewer of a server; the backend decides whether this account is one of them
  const decides = scope.admin || !!scope.roles?.some((r) => REVIEWER_ROLES.includes(r));
  const loadServer = useCallback(() => (decides ? activationApi.get().catch((e: unknown) => (scope.admin ? Promise.reject(e) : null)) : Promise.resolve(null)), [decides, scope.admin]);
  const server = useSandbox<GenerationActivationOut | null>(mode, loadServer);
  // a reviewer of the server gets nothing of a client: until the backend has said who this is, nothing of a client is asked for
  const asking = decides && !scope.admin && server.state.status === "loading";
  const known = !asking && scope.settled && (!!scope.client.state.data || !!scope.client.state.error);
  const here = server.state.data?.server ? server.state.data : null;
  if (server.state.data?.you === "reviewer")
    return (
      <div className="stack" data-testid="spending">
        <Header />
        {here ? <ServerActivation d={here} onChange={server.refresh} /> : <EmptyState icon="spend" title="Nothing to review here" testId="activation-none">Real AI content is opened by two people on a server only. This is a development computer.</EmptyState>}
      </div>
    );
  return (
    <div className="stack" data-testid="spending">
      <Header />
      {scope.admin && server.state.error ? <SectionGate state={server.state} retry={server.retry} what="Real AI content on this server" testId="activation-error">{() => null}</SectionGate> : null}
      {here ? <ServerActivation d={here} onChange={server.refresh} /> : null}
      {scope.ctx.state.error ? <SectionGate state={scope.ctx.state} retry={scope.ctx.retry} what="Your account" testId="spending-account">{() => null}</SectionGate> : null}
      {!known && !scope.ctx.state.error ? <LoadingState label="Loading the spending approvals…" rows={3} /> : null}
      {known && scope.admin && !scope.tenantParam ? <ScopeRequired missing="client" /> : null}
      {known && viewer ? <RoleNote reason="Only the client's own team and the Super Admin see the spending of a client." testId="spending-viewer" /> : null}
      {known && !viewer && (!scope.admin || scope.tenantParam) ? (
        <>
          <ScopeBar scope={scope} testId="spending-scope" />
          {scope.tenantParam ? null : <AfterRestore mode={mode} part="orders" />}
          {!scope.tenantParam && scope.roles?.includes("billing_approver") ? <OpenOrders mode={mode} /> : null}
          <Spending key={scope.tenantId ?? ""} mode={mode} scope={scope} />
        </>
      ) : null}
      <ScopeOnNotFound scope={scope} error={scope.client.state.error} />
    </div>
  );
}

function Spending({ mode, scope }: { mode: ApiMode; scope: WorkspaceScope }) {
  const tenant = scope.tenantParam;
  const load = useCallback(() => spendingApi.get(tenant), [tenant]);
  const data = useSandbox<ClientSpendingOut>(mode, load);
  const [ending, setEnding] = useState<SpendingApproval | null>(null);
  const a = useAction();
  const brandName = (id: string | null) => (id === null ? "every brand" : (scope.brands.find((b) => b.brand_id === id)?.name ?? id));
  const end = async (reason: string) => {
    const ok = await a.run(async () => (await spendingApi.end(ending!.seq, { reason, ...(tenant ? { tenant_id: tenant } : {}) }), data.refresh(), "Ended. Nothing more is ordered with it."));
    if (ok) setEnding(null);
  };
  return (
    <SectionGate state={data.state} retry={data.retry} what="Spending approvals" testId="spending-state" rows={3}>
      {(d) => (
        <>
          {d.open ? (
            <Notice tone="info">Real AI content is switched on here. A piece is still made for real only when a person confirms its highest cost, or a standing approval covers it.</Notice>
          ) : (
            <div className="notice warn" data-testid="spending-closed" data-code={d.closed_because?.code}>
              <div>
                <strong>Everything is simulated here now.</strong>
                {d.closed_because ? <MissingList items={[d.closed_because]} testId="spending-closed-why" /> : null}
              </div>
            </div>
          )}
          {d.in_force ? (
            <section className="card" aria-label="Your credits">
              <div className="card-body stack">
                <p style={{ margin: 0 }} data-testid="spending-no-amounts">{modeOf(d).text}</p>
                <RoleNote reason="The amounts are for the people of your organization who approve spending. What your work uses is under Plan and credits." testId="spending-role" />
                <span className="btn-row"><Link className="btn" href="/plan">Plan and credits</Link></span>
              </div>
            </section>
          ) : (
          <>
          <ActionStatus a={a} testId="spending-end" />
          <section className="card" aria-label="Budgets">
            <div className="card-head"><div><h2>Budgets</h2><p>For pieces that a person starts and confirms one by one.</p></div></div>
            <div className="card-body stack">
              {d.budgets.length ? <Approvals items={d.budgets} what={(x) => `${providerName(x.provider_id)} for ${brandName(x.brand_id)}`} mayEnd={d.may_approve} onEnd={(x) => (a.reset(), setEnding(x))} testId="budget" /> : <EmptyState icon="spend" title="No budget yet" testId="budgets-empty">Nobody has allowed money for this client, so no real piece can be started.</EmptyState>}
              {d.may_approve && d.open ? <AllowForm d={d} scope={scope} kind="budget" onDone={data.refresh} /> : null}
            </div>
          </section>
          <section className="card" aria-label="Standing approvals of automations">
            <div className="card-head"><div><h2>Standing approvals of automations</h2><p>For scheduled runs, without a question each time. It has one total and an end date. Without it, or when it is used up, the automation makes simulated pieces and says so.</p></div></div>
            <div className="card-body stack">
              {d.standing.length ? <Approvals items={d.standing} what={(x) => `${x.automation_name ?? "Automation"} (${brandName(x.brand_id)})`} mayEnd={d.may_approve} onEnd={(x) => (a.reset(), setEnding(x))} testId="standing" /> : <EmptyState icon="zap" title="No standing approval" testId="standing-empty">Every scheduled run of this client is simulated.</EmptyState>}
              {d.may_approve && d.open ? d.automations.length ? <AllowForm d={d} scope={scope} kind="standing" onDone={data.refresh} /> : <p className="small muted">This client has no automation yet.</p> : null}
            </div>
          </section>
          {d.may_approve ? null : <RoleNote reason="The Super Admin or a billing approver of the whole client allows or ends spending." testId="spending-role" />}
          <section className="card" aria-label="Real pieces">
            <div className="card-head"><h2>Real pieces</h2></div>
            <div className="card-body stack">
              {d.runs.length === 0 ? <EmptyState icon="layers" title="Nothing was ordered here yet" testId="paid-runs-empty">Pieces that a person starts for money appear here. Pieces of the platform&apos;s own tests stand under Content.</EmptyState> : (
                <div className="table-wrap" tabIndex={0} role="region" aria-label="Real pieces">
                  <table data-testid="paid-runs">
                    <thead><tr><th scope="col">Piece</th><th scope="col">Started</th><th scope="col">In the name of</th><th scope="col">Confirmed at most</th><th scope="col">Ordered</th><th scope="col">State</th></tr></thead>
                    <tbody>
                      {d.runs.map((r) => (
                        <tr key={r.execution_id}>
                          <td><Link href={contentHref(`pr-${r.execution_id}`, tenant)}>{r.topic ?? "Without a topic"}</Link><div className="small muted">{brandName(r.brand_id)}</div></td>
                          <td>{formatUtc(r.created_at)}<div className="small muted">{r.origin === "AUTOMATION" ? "by an automation" : "by a person"}</div></td>
                          <td>{r.started_by}</td>
                          <td>{usdOf(r.max_microcredits)}</td>
                          <td>{usdOf(r.reserved_microcredits)}</td>
                          <td>{r.ended_at ? "Finished, orders nothing more" : "Being made"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </section>
          {d.owner_limits ? (
            <p className="small muted" data-testid="owner-limits">
              Upper limits of the owner: {PROVIDER_IDS.map((p) => `${providerName(p)} ${usdOf(d.owner_limits!.by_provider[p] ?? 0)}`).join(", ")}, all together {usdOf(d.owner_limits.total_microcredits)}. {d.owner_limits.note}
            </p>
          ) : null}
          </>
          )}
          {ending ? (
            <ReasonDialog title="End this approval?" confirmLabel="End it now" tone="danger" busy={a.busy} onConfirm={(r) => void end(r)} onCancel={() => setEnding(null)} testId="end-approval">
              <p>Nothing more is ordered with it, also for pieces that are being made. What was already ordered is still billed.</p>
              {a.error ? <ActionStatus a={a} testId="end-approval-status" /> : null}
            </ReasonDialog>
          ) : null}
        </>
      )}
    </SectionGate>
  );
}

function Approvals({ items, what, mayEnd, onEnd, testId }: { items: SpendingApproval[]; what: (x: SpendingApproval) => string; mayEnd: boolean; onEnd: (x: SpendingApproval) => void; testId: string }) {
  return (
    <ul className="as-plain" data-testid={`${testId}-list`}>
      {items.map((x) => (
        <li key={x.seq} className="as-row" data-testid={testId} data-state={x.state}>
          <div className="as-grow">
            <span><strong>{what(x)}</strong> <span className={`badge badge-${STATE[x.state].tone}`}>{STATE[x.state].label}</span></span>
            {x.state === "ended" ? (
              <span className="small muted">Ended by {x.human_name} on {formatUtc(x.created_at)}: {x.reason}</span>
            ) : (
              <>
                <span>{usdOf(x.max_microcredits)} {PERIOD[x.period ?? "total"]}, one piece at most {usdOf(x.per_run_max_microcredits)}. <strong data-testid={`${testId}-left`}>{usdOf(x.left_microcredits)} left</strong></span>
                <span className="small muted">{usedText(x)}</span>
                <span className="small muted">Allowed by {x.human_name} on {formatUtc(x.created_at)}{x.expires_at ? `, ends ${formatUtc(x.expires_at)}` : ""}: {x.reason}</span>
              </>
            )}
          </div>
          {mayEnd && x.state !== "ended" && x.state !== "expired" ? <span className="btn-row"><button type="button" className="btn btn-sm" onClick={() => onEnd(x)} data-testid={`${testId}-end`}>End</button></span> : null}
        </li>
      ))}
    </ul>
  );
}

const PROVIDER_IDS = ["openai", "elevenlabs", "heygen"] as const;
type Provider = (typeof PROVIDER_IDS)[number];

function AllowForm({ d, scope, kind, onDone }: { d: ClientSpendingOut; scope: WorkspaceScope; kind: "budget" | "standing"; onDone: () => void }) {
  const id = useId();
  const standing = kind === "standing";
  const [f, setF] = useState({ provider: "openai" as Provider, automation: "", brand: "", period: "month" as "day" | "week" | "month", most: "", piece: "", days: "30", name: "", reason: "", code: "" });
  const [open, setOpen] = useState(false);
  const a = useAction();
  const set = (x: Partial<typeof f>) => setF((o) => ({ ...o, ...x }));
  const most = microOf(f.most);
  const piece = microOf(f.piece);
  const cap = (standing ? d.owner_limits?.total_microcredits : d.owner_limits?.by_provider[f.provider]) ?? 0;
  const days = /^\d{1,2}$/.test(f.days) ? Number(f.days) : 0;
  const wrong = most !== null && most > cap ? `At most ${usdOf(cap)}: the owner's limit.` : most !== null && piece !== null && piece > most ? "One piece cannot cost more than the whole amount." : null;
  const brand = standing ? f.brand || scope.brandId || "" : f.brand;
  const ready = most !== null && piece !== null && !wrong && days >= 1 && days <= 92 && f.name.trim().includes(" ") && f.reason.trim().length >= 3 && (!d.code_needed || f.code.trim().length >= 12) && (!standing || (!!f.automation && !!brand));
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!ready || most === null || piece === null) return;
    const same = { max_microcredits: most, per_run_max_microcredits: piece, days, full_name: f.name.trim(), reason: f.reason.trim(), ...(d.code_needed ? { code: f.code.trim() } : {}), ...(scope.tenantParam ? { tenant_id: scope.tenantParam } : {}) };
    const ok = await a.run(async () => {
      if (standing) await spendingApi.standing({ ...same, automation_id: f.automation, brand_id: brand });
      else await spendingApi.budget({ ...same, provider_id: f.provider, period: f.period, ...(brand ? { brand_id: brand } : {}) });
      onDone();
      return standing ? "The standing approval is recorded in your name." : "The budget is recorded in your name.";
    });
    if (ok) set({ most: "", piece: "", reason: "", code: "" });
  };
  if (!open) return <span className="btn-row"><button type="button" className="btn" onClick={() => setOpen(true)} data-testid={`${kind}-open`}>{standing ? "Allow an automation to spend" : "Allow a budget"}</button></span>;
  return (
    <form className="stack" onSubmit={(e) => void submit(e)} data-testid={`${kind}-form`} aria-label={standing ? "Allow an automation to spend" : "Allow a budget"}>
      <div className="form-grid">
        {standing ? (
          <div className="field"><label htmlFor={`${id}-a`}>Automation</label><select id={`${id}-a`} className="select" required value={f.automation} onChange={(e) => set({ automation: e.target.value })} data-testid="standing-automation"><option value="">Choose</option>{d.automations.map((x) => (<option key={x.automation_id} value={x.automation_id}>{x.name}</option>))}</select></div>
        ) : (
          <div className="field"><label htmlFor={`${id}-p`}>Provider</label><select id={`${id}-p`} className="select" value={f.provider} onChange={(e) => set({ provider: e.target.value as Provider })} data-testid="budget-provider">{PROVIDER_IDS.map((x) => (<option key={x} value={x}>{providerName(x)}</option>))}</select></div>
        )}
        <div className="field"><label htmlFor={`${id}-b`}>Brand</label><select id={`${id}-b`} className="select" value={brand} onChange={(e) => set({ brand: e.target.value })} data-testid={`${kind}-brand`}>{standing ? null : <option value="">Every brand</option>}{scope.brands.map((b) => (<option key={b.brand_id} value={b.brand_id}>{b.name}</option>))}</select></div>
        {standing ? null : <div className="field"><label htmlFor={`${id}-d`}>Counted</label><select id={`${id}-d`} className="select" value={f.period} onChange={(e) => set({ period: e.target.value as typeof f.period })} data-testid="budget-period"><option value="day">each day</option><option value="week">each week</option><option value="month">each month</option></select></div>}
        <div className="field"><label htmlFor={`${id}-m`}>{standing ? "At most in total (USD)" : "At most in this time (USD)"}</label><input id={`${id}-m`} className="input" inputMode="decimal" required value={f.most} onChange={(e) => set({ most: e.target.value })} data-testid={`${kind}-most`} /></div>
        <div className="field"><label htmlFor={`${id}-r`}>At most for one piece (USD)</label><input id={`${id}-r`} className="input" inputMode="decimal" required value={f.piece} onChange={(e) => set({ piece: e.target.value })} data-testid={`${kind}-piece`} /></div>
        <div className="field"><label htmlFor={`${id}-t`}>Ends after (days, at most 92)</label><input id={`${id}-t`} className="input" type="number" min={1} max={92} required value={f.days} onChange={(e) => set({ days: e.target.value })} data-testid={`${kind}-days`} /></div>
        <div className="field"><label htmlFor={`${id}-n`}>Your first and last name</label><input id={`${id}-n`} className="input" autoComplete="name" required maxLength={120} value={f.name} onChange={(e) => set({ name: e.target.value })} data-testid={`${kind}-name`} /></div>
        <div className="field"><label htmlFor={`${id}-y`}>Reason</label><input id={`${id}-y`} className="input" required minLength={3} maxLength={300} value={f.reason} onChange={(e) => set({ reason: e.target.value })} data-testid={`${kind}-reason`} /></div>
      </div>
      {d.code_needed && d.command ? <CodeField command={d.command} name={f.name} value={f.code} onChange={(code) => set({ code })} testId={`${kind}-code`} /> : null}
      {wrong ? <Notice tone="warn">{wrong}</Notice> : null}
      <p className="small muted" style={{ margin: 0 }}>This replaces an earlier approval for the same {standing ? "automation" : "provider and brand"}. What was already spent keeps counting.</p>
      <span className="btn-row">
        <button type="submit" className="btn btn-primary" disabled={!ready || a.busy} data-testid={`${kind}-submit`}>{a.busy ? "Recording…" : `Allow ${most !== null ? usdOf(most) : "this"} in my name`}</button>
        <button type="button" className="btn" disabled={a.busy} onClick={() => setOpen(false)}>Close</button>
      </span>
      <ActionStatus a={a} testId={kind} />
    </form>
  );
}
