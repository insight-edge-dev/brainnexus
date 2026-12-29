"use client";

/**
 * /workspace: client workspace (Mission 37; PROPOSED beyond RC4; sandbox, pre-T00).
 * Organization/brand switcher over the principal's own memberships (GET /context; platform admins also see the
 * platform client list). Tabs:
 * - Overview        GET /clients/{tenant_id}
 * - Brand settings  GET/PATCH /clients/{tenant_id}/brands/{brand_id} (expected_version)
 * - Accounts        GET/POST /accounts, PATCH /accounts/{id}, POST /accounts/{id}/status; GET /platforms/connectors
 * - Knowledge base  GET /knowledge?brand_id, POST /knowledge/documents, /knowledge/chunks/{id}/review, /knowledge/items,
 *                   /knowledge/items/{id}/withdraw
 * - Activity        GET /clients/{tenant_id}/lifecycle, GET /automations/runs?brand_id
 * - Billing & Credits GET /clients/{tenant_id}/usage?month (reserved ceilings, wallets, alerts; supplier costs only when
 *                   the backend marks them visible; prices PENDING_OWNER: no price is ever shown)
 * Mission 38 (lane E routes, hand-typed): Team, Media library, Notifications (unread badge), Audit history and
 * Analytics tabs (src/components/m38/WorkspaceTabs.tsx); the tab is addressable as /workspace?tab=<key>; accounts
 * gain explicit Switch off (→ disabled) and Resume (→ draft) actions with a reason and the record version. Mission 47: the state is what is really
 * there (connection_state), and Pause / Go on keep the connection.
 * Credentials are vault:// references only: the console never asks for or shows a raw token.
 * Mission 39 lane G: Channel connections (YouTube OAuth connect/reconnect/refresh/revoke/health with granted vs required
 * scopes, publishing capabilities, experimental WhatsApp), Publishing history (universal engine jobs, history,
 * reconcile/resolve/cancel) and YouTube channel analytics under Analytics; brand settings gain the approval policy
 * (single / dual independent, enforced by the backend's single decision function) and the brand voice.
 */
import { CreateContent } from "../m44/CreateContent";
import { CreditsInput } from "../m44/CreditsInput";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Fragment, useCallback, useEffect, useId, useState } from "react";
import type { UsageOut } from "../../contracts/generated";
import type { AccountCreate, AccountTransition, AccountUpdate, BrandOut, ClientOut, LifecycleList, PlatformConnectorList, PlatformConnectorView } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import {
  ACCOUNT_STATUSES,
  accountStatusLabel,
  CONNECTION_WORDS,
  CONTENT_FORMATS,
  SECRETISH,
  VAULT_REF,
  accountsApi,
  automationsApi,
  clientsApi,
  knowledgeApi,
  microcredits,
  type AccountRow,
  type KnowledgeChunk,
  type KnowledgeItem,
} from "../../lib/multiclient-client";
import { platformsApi } from "../../lib/platforms-client";
import { formatUtc, humanize, platformLabel, shortId } from "../../lib/format";
import { countText, flagText, reported } from "../../lib/reported";
import { roleBlock, ROLE_REQUIREMENTS } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { DevPrincipalSwitch } from "../DevPrincipalSwitch";
import { useShellStatus } from "../shell/ShellStatus";
import { EmptyState, KpiCard, PageHeader, StatusBadge } from "../ui/primitives";
import { ResourceGate, SectionState } from "../ui/resource";
import { BrandWords } from "../m45/BrandWords";
import { LanguageGuides } from "../m45/LanguageGuides";
import { AnalyticsTab, AuditTab, MediaTab, NotificationsTab, TeamTab, useUnreadCount } from "../m38/WorkspaceTabs";
import { ConnectionsTab } from "../m39/ConnectionsTab";
import { PublishingTab } from "../m39/PublishingTab";
import { YouTubeAnalyticsPanel } from "../m39/YouTubeAnalyticsPanel";
import { LaunchBoard } from "../m45/LaunchBoard";
import { useAccountsTab } from "../m45/accountsTab";
import { PropertyField, PropertyOfAccount, useBrandProperties, type BrandProperties } from "../m46/AccountProperty";
import { ActionError, ActionStatus, ChooseClient, ConnectedOnly, Pager, ReasonDialog, RoleNote, ScopeBar, useAction, useWorkspaceScope, type Action, type WorkspaceScope } from "./common";

/** Signed in for a client organization: its own words, and no second copy of what has a page of its own in the menu. */
const useOwn = () => useShellStatus().portal.data?.portal === "client";

function Header() {
  const own = useOwn();
  return (
    <PageHeader
      eyebrow={own ? "Your organization" : "Workspace"}
      title={own ? "Brand & account" : "Workspace"}
      subtitle={own ? "Your brands and how they speak, your channels, your team and what was changed." : "One organization and its brands: settings, connected channels, people, knowledge, activity and use."}
    />
  );
}

export function WorkspaceView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo")
    return (
      <>
        <Header />
        <ConnectedOnly what="The client workspace" />
      </>
    );
  return <Connected mode={mode} />;
}

const TABS = [
  ["overview", "Overview"],
  ["analytics", "Analytics"],
  ["brand", "Brand settings"],
  ["properties", "Properties"],
  ["accounts", "Connected accounts"],
  ["connections", "Channel connections"],
  ["publishing", "Publishing history"],
  ["team", "Team"],
  ["media", "Media library"],
  ["knowledge", "Knowledge base"],
  ["activity", "Activity"],
  ["notifications", "Notifications"],
  ["audit", "Audit history"],
  ["billing", "Usage & Credits"],
] as const;
type Tab = (typeof TABS)[number][0];
/** The sections of a client's own page. The others stand in its menu: Performance, Content, Knowledge and Updates. */
const OWN_TABS: Partial<Record<Tab, string>> = { overview: "Account", brand: "Brand", properties: "Properties", connections: "Channels", accounts: "Accounts for publishing", knowledge: "Brand knowledge", team: "Team", notifications: "Notifications", publishing: "Publishing history", audit: "Changes", billing: "Use and credits" };

/** A read-only account is refused there by the server, so it is not offered them. */
const TEAM_TABS = new Set<Tab>(["accounts", "connections", "publishing", "knowledge"]);

/**
 * The tab named by ?tab=. Mission 42: read from the router, not window.location: during an in-app navigation the first
 * render runs before the address changes, so every <Link href="/workspace?tab=…"> opened the Overview tab.
 */
function tabOf(t: string | null): Tab {
  return (TABS.find(([k]) => k === t)?.[0] ?? "overview") as Tab;
}

function Connected({ mode }: { mode: ApiMode }) {
  const scope = useWorkspaceScope(mode);
  const own = useOwn();
  const params = useSearchParams();
  const [tab, setTab] = useState<Tab>(() => tabOf(params.get("tab")));
  const reader = !!scope.roles?.length && scope.roles.every((r) => r.startsWith("client_"));
  const unread = useUnreadCount(scope.ready ? mode : "offline-demo", scope.tenantId);
  useEffect(() => {
    try {
      const u = new URL(window.location.href);
      if (tab === "overview") u.searchParams.delete("tab");
      else u.searchParams.set("tab", tab);
      window.history.replaceState(null, "", u.pathname + u.search);
    } catch {
      /* ignore */
    }
  }, [tab]);
  if (scope.ctx.state.status === "ok" && scope.options.length === 0)
    return (
      <>
        <Header />
        <EmptyState title="No client membership" testId="workspace-no-membership">
          Your account belongs to no organization yet. An administrator of the platform or of the organization adds you.
        </EmptyState>
      </>
    );
  return (
    <ResourceGate resources={[scope.ctx, scope.client]} header={<Header />} loadingLabel="Loading the workspace…" rows={2}>
      {() => {
        const c = scope.client.state.data as ClientOut;
        return (
          <>
            <Header />
            <section className="card" aria-label="Scope">
              <ScopeBar scope={scope} />
              <div className="card-body">
                <DevPrincipalSwitch mode={mode} />
              </div>
            </section>
            {scope.brandId ? <CreateContent scope={scope} /> : null}
            {scope.choose ? <ChooseClient /> : <>
            <div className="tabs mt-2" role="tablist" aria-label="Workspace sections" style={{ flexWrap: "wrap" }}>
              {TABS.filter(([k]) => (!own || OWN_TABS[k] || k === tab) && !(own && reader && TEAM_TABS.has(k) && k !== tab)).map(([k, name]) => [k, (own && OWN_TABS[k]) || name] as const).map(([k, label]) => (
                <button key={k} type="button" role="tab" id={`ws-tab-${k}`} aria-controls={`ws-panel-${k}`} className="tab" aria-selected={tab === k} data-testid={`ws-tab-${k}`} onClick={() => setTab(k)}>
                  {label}
                  {k === "notifications" && unread.count !== null && unread.count > 0 ? (
                    <span className="tab-count" data-testid="ntf-unread-badge" aria-label={`${unread.count} unread`}>
                      {unread.count}
                    </span>
                  ) : null}
                </button>
              ))}
            </div>
            <div role="tabpanel" id={`ws-panel-${tab}`} aria-labelledby={`ws-tab-${tab}`} className="mt-2">
              {tab === "overview" && (own ? <OwnAccount c={c} /> : <Overview c={c} />)}
              {tab === "brand" && (scope.brandId ? <BrandSettings key={`${scope.tenantId}-${scope.brandId}`} mode={mode} scope={scope} brandId={scope.brandId} /> : <NoBrand />)}
              {tab === "properties" && <LaunchBoard key={scope.tenantId} mode={mode} scope={scope} />}
              {tab === "accounts" && (scope.brandId ? <Accounts mode={mode} scope={scope} brandId={scope.brandId} openProperties={() => setTab("properties")} /> : <NoBrand />)}
              {tab === "knowledge" && (scope.brandId ? <Knowledge mode={mode} scope={scope} brandId={scope.brandId} /> : <NoBrand />)}
              {tab === "activity" && <Activity mode={mode} scope={scope} />}
              {tab === "billing" && <Billing mode={mode} tenantId={scope.tenantId as string} />}
              {tab === "analytics" && (
                <>
                  <AnalyticsTab mode={mode} scope={scope} />
                  {scope.brandId ? <YouTubeAnalyticsPanel key={scope.brandId} mode={mode} scope={scope} brandId={scope.brandId} /> : null}
                </>
              )}
              {tab === "connections" && (scope.brandId ? <ConnectionsTab key={scope.brandId} mode={mode} scope={scope} brandId={scope.brandId} /> : <NoBrand />)}
              {tab === "publishing" && (scope.brandId ? <PublishingTab key={scope.brandId} mode={mode} scope={scope} brandId={scope.brandId} /> : <NoBrand />)}
              {tab === "team" && <TeamTab mode={mode} scope={scope} />}
              {tab === "media" && <MediaTab key={scope.brandId ?? "no-brand"} mode={mode} scope={scope} />}
              {tab === "notifications" && <NotificationsTab mode={mode} scope={scope} onRead={unread.refresh} onRelease={(b) => (scope.select(scope.tenantId as string, b), setTab("publishing"))} />}
              {tab === "audit" && <AuditTab mode={mode} scope={scope} />}
            </div>
            </>}
          </>
        );
      }}
    </ResourceGate>
  );
}

function NoBrand() {
  return (
    <EmptyState title="No brand to show" testId="workspace-no-brand">
      There is no brand yet that your account may work on.
    </EmptyState>
  );
}

function OwnAccount({ c }: { c: ClientOut }) {
  const e = c.entitlements;
  const rows: [string, React.ReactNode, string?][] = [
    ["Organization", c.display_name ?? c.name],
    ["State", <StatusBadge key="s" value={c.status} />, c.status_reason ?? undefined],
    ["Brands", e ? `${c.brands.length} of ${e.max_brands}` : String(c.brands.length), c.brands.map((b) => b.name).join(", ") || undefined],
    ["Real AI content", <Link key="r" href="/spending">See what is allowed and used</Link>],
    ["Publishing", flagText(c.publishing_enabled), c.publishing_enabled ? undefined : "Approved pieces wait; nothing goes out."],
    ["Credits per month", e ? (e.credit_allocation_microcredits ? microcredits(e.credit_allocation_microcredits) : "No limit set") : "not reported"],
    ["Room", e ? `${e.max_accounts} channel accounts · ${e.max_automations} automations · ${e.max_concurrent_runs} runs at the same time` : "not reported"],
  ];
  return (
    <section className="card" data-testid="ws-own" aria-label="Your organization">
      <div className="card-body">
        <dl className="kv">
          {rows.map(([k, v, note]) => (
            <Fragment key={k}>
              <dt>{k}</dt>
              <dd>{v}{note ? <div className="small muted">{note}</div> : null}</dd>
            </Fragment>
          ))}
        </dl>
      </div>
    </section>
  );
}

function Overview({ c }: { c: ClientOut }) {
  const e = c.entitlements;
  return (
    <div className="stack" data-testid="ws-overview">
      <section className="grid grid-kpi">
        <KpiCard testId="ws-kpi-status" label="Status" icon="shield" value={<StatusBadge value={c.status} />} note={c.status_reason ?? undefined} />
        <KpiCard testId="ws-kpi-brands" label="Brands" icon="brand" value={countText(c.brands.length)} note={e ? `limit ${e.max_brands}` : "limit not reported"} />
        <KpiCard testId="ws-kpi-credit" label="Credits per month" icon="spend" value={e ? (e.credit_allocation_microcredits ? microcredits(e.credit_allocation_microcredits) : "no limit") : "not reported"} note={e ? `spending limit ${e.spend_limit_microcredits ? microcredits(e.spend_limit_microcredits) : "none"}` : undefined} />
        <KpiCard testId="ws-kpi-plan" label="Plan" icon="layers" value={c.plan_id ?? "no plan"} note="price pending owner" />
      </section>
      <section className="card">
        <div className="card-body">
          <dl className="kv">
            <dt>Organization</dt>
            <dd>
              {c.display_name ?? c.name} (<code>{c.tenant_id}</code>)
            </dd>
            <dt>Paid execution</dt>
            <dd data-testid="ws-paid">{flagText(c.paid_execution_enabled)}</dd>
            <dt>Publishing</dt>
            <dd data-testid="ws-publishing">{flagText(c.publishing_enabled)}</dd>
            <dt>Limits</dt>
            <dd>{e ? `${e.max_accounts} accounts · ${e.max_automations} automations · ${e.max_concurrent_runs} concurrent runs` : "not reported"}</dd>
          </dl>
          <p className="small muted mt-1">
            Automations for this client are managed in <Link href="/automations">Automation Studio</Link>.
          </p>
        </div>
      </section>
    </div>
  );
}

// ---- brand settings -------------------------------------------------------------------------------------------
// Mission 39 lane G: brand_voice and approval_policy (core/clients.py BRAND_SETTINGS_KEYS; "" clears a key).
const SETTING_KEYS = ["language", "timezone", "audience", "tone", "brand_voice", "approval_policy"] as const;
/** What each setting does to a piece, in the words of the person who fills it in. */
const SETTING_HINTS: Partial<Record<(typeof SETTING_KEYS)[number], string>> = {
  language: "en or hi. A piece or an automation that names no language is made in this one. Other languages cannot be made yet.",
  timezone: "For example Asia/Kolkata. New schedules and planned times are in this local time.",
  audience: "Who the pieces are for, for example beginners or parents. It is said in the first line and shown to the writer.",
  tone: "For example friendly, calm, formal or energetic. It decides how every piece opens and closes, and the writer follows it.",
  brand_voice: "For example: Say \u2018learners\u2019 instead of \u2018beginners\u2019. Avoid \u2018hurry\u2019. It changes the wording, never a fact.",
};
const APPROVAL_POLICY_TEXT: Record<string, string> = {
  "": "Inherit (client setting, else single independent)",
  single_independent: "Single independent approver",
  dual_independent: "Dual independent (two distinct humans)",
};
// Mission 40 PB: the brand's monthly budget (core/clients.py MAX_BRAND_BUDGET; blank clears it). Whole microcredits.
const MAX_BRAND_BUDGET = 1_000_000_000_000_000;
function brandBudgetError(v: string): string | null {
  const t = v.trim();
  if (t === "") return null;
  return /^\d{1,16}$/.test(t) && Number(t) <= MAX_BRAND_BUDGET ? null : "Brand monthly budget: an amount from 0 to 1,000,000,000 credits, or blank for no brand budget";
}
const budgetText = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? String(v) : "");

function BrandSettings({ mode, scope, brandId }: { mode: ApiMode; scope: WorkspaceScope; brandId: string }) {
  const tid = scope.tenantId as string;
  const load = useCallback(() => clientsApi.brand(tid, brandId), [tid, brandId]);
  const b = useSandbox<BrandOut>(mode, load);
  const saveAction = useAction(); // survives the BrandForm remount that a saved version causes
  const wordAction = useAction();
  return (
    <ResourceGate resources={[b]} header={null} loadingLabel="Loading brand settings…" rows={1}>
      {() => (
        <>
          <BrandForm key={`${brandId}-${(b.state.data as BrandOut).version}`} tid={tid} b={b.state.data as BrandOut} roles={scope.roles} a={saveAction} onSaved={b.refresh} />
          <BrandWords tid={tid} b={b.state.data as BrandOut} roles={scope.roles} a={wordAction} onSaved={b.refresh} />
          <LanguageGuides tid={tid} b={b.state.data as BrandOut} roles={scope.roles} onSaved={b.refresh} />
        </>
      )}
    </ResourceGate>
  );
}

function BrandForm({ tid, b, roles, a, onSaved }: { tid: string; b: BrandOut; roles: string[] | null; a: Action; onSaved: () => void }) {
  const id = useId();
  const own = useOwn();
  const [name, setName] = useState(b.name);
  const [status, setStatus] = useState(b.status);
  const [settings, setSettings] = useState<Record<string, string>>(() => Object.fromEntries(SETTING_KEYS.map((k) => [k, typeof b.settings[k] === "string" ? (b.settings[k] as string) : ""])));
  const [budget, setBudget] = useState(() => budgetText(b.settings.monthly_budget_microcredits));
  const [confirmArchive, setConfirmArchive] = useState(false);
  const block = roleBlock(roles, ROLE_REQUIREMENTS.clientAdmin);
  const budgetErr = brandBudgetError(budget);
  const save = () =>
    void a.run(async () => {
      const changed: Record<string, string | number> = Object.fromEntries(SETTING_KEYS.filter((k) => settings[k] !== (typeof b.settings[k] === "string" ? b.settings[k] : "")).map((k) => [k, settings[k]]));
      if (budget.trim() !== budgetText(b.settings.monthly_budget_microcredits)) changed.monthly_budget_microcredits = budget.trim() === "" ? "" : Number(budget.trim());
      const r = await clientsApi.updateBrand(tid, b.brand_id, {
        expected_version: b.version,
        ...(name.trim() !== b.name ? { name: name.trim() } : {}),
        ...(status !== b.status ? { status: status as "active" | "paused" | "archived" } : {}),
        ...(Object.keys(changed).length ? { settings: changed } : {}),
      });
      onSaved();
      return `Brand saved (version ${r.version}).`;
    });
  return (
    <form
      className="card card-pad stack"
      data-testid="brand-settings"
      aria-labelledby={`${id}-h`}
      onChange={() => a.done && a.reset()} // the confirmation describes the saved version, not this edit
      onSubmit={(e) => {
        e.preventDefault();
        if (status === "archived" && b.status !== "archived") setConfirmArchive(true);
        else save();
      }}
    >
      <h2 id={`${id}-h`}>
        Brand {own ? b.name : <code>{b.brand_id}</code>} <span className="small muted">version {b.version}</span>
      </h2>
      <div className="form-grid">
        <div className="field">
          <label htmlFor={`${id}-n`}>Name</label>
          <input id={`${id}-n`} className="input" data-testid="brand-name" value={name} maxLength={200} required onChange={(e) => setName(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-s`}>Status</label>
          <select id={`${id}-s`} className="select" data-testid="brand-status" value={status} onChange={(e) => setStatus(e.target.value)}>
            {["active", "paused", "archived"].map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </div>
        {SETTING_KEYS.map((k) =>
          k === "approval_policy" ? (
            <div className="field" key={k}>
              <label htmlFor={`${id}-${k}`}>Approval policy</label>
              <select id={`${id}-${k}`} className="select" data-testid="brand-setting-approval_policy" value={settings[k]} onChange={(e) => setSettings({ ...settings, [k]: e.target.value })} aria-describedby={`${id}-ap-h`}>
                {Object.entries(APPROVAL_POLICY_TEXT).map(([v, label]) => (
                  <option key={v} value={v}>
                    {label}
                  </option>
                ))}
              </select>
              <span id={`${id}-ap-h`} className="field-hint">
                Enforced at the sole publish gate: dual independent needs two different humans; regulated content may also need a financial reviewer.
              </span>
            </div>
          ) : (
            <div className="field" key={k}>
              <label htmlFor={`${id}-${k}`}>{humanize(k)}</label>
              <input id={`${id}-${k}`} className="input" data-testid={`brand-setting-${k}`} value={settings[k]} maxLength={k === "brand_voice" ? 500 : k === "audience" ? 1000 : 200} onChange={(e) => setSettings({ ...settings, [k]: e.target.value })} aria-describedby={SETTING_HINTS[k] ? `${id}-${k}-h` : undefined} />
              {SETTING_HINTS[k] ? (
                <span id={`${id}-${k}-h`} className="field-hint">
                  {SETTING_HINTS[k]}
                </span>
              ) : null}
            </div>
          ),
        )}
        <div className="field">
          <label htmlFor={`${id}-budget`}>Brand monthly budget (credits)</label>
          <CreditsInput id={`${id}-budget`} data-testid="brand-setting-monthly_budget_microcredits" value={budget} maxLength={17} onChange={setBudget} aria-describedby={`${id}-budget-h`} aria-invalid={budgetErr ? true : undefined} />
          <span id={`${id}-budget-h`} className="field-hint">
            Blank = no brand budget. Every automation run of this brand sets its limit aside from it before it starts; a run that would go over it is refused. Credits are limits, not prices.
          </span>
          {budgetErr ? (
            <span className="field-hint" role="alert" style={{ color: "var(--danger)" }} data-testid="brand-budget-error">
              {budgetErr}
            </span>
          ) : null}
        </div>
      </div>
      <RoleNote reason={block} testId="brand-role-note" />
      <div>
        <button type="submit" className="btn btn-primary" disabled={a.busy || !!block || !name.trim() || !!budgetErr} data-testid="brand-save">
          Save brand
        </button>
      </div>
      <ActionStatus a={a} testId="brand" />
      {confirmArchive ? (
        <ReasonDialog
          title={`Archive brand ${b.name}?`}
          confirmLabel="Archive brand"
          tone="danger"
          busy={a.busy}
          reasonLabel="Confirm by typing why (kept with this console action)"
          testId="brand-archive-dialog"
          onCancel={() => setConfirmArchive(false)}
          onConfirm={() => {
            setConfirmArchive(false);
            save();
          }}
        >
          <p>An archived brand is read-only: its accounts and automations can no longer change or run.</p>
        </ReasonDialog>
      ) : null}
    </form>
  );
}

// ---- accounts -------------------------------------------------------------------------------------------------
const PLATFORM_STATE_TEXT: Record<string, string> = {
  ENABLED_PLANNING: "Enabled for planning (live OFF)",
  DISABLED_BY_SCOPE: "Disabled by client scope",
  EXCLUDED: "Excluded by client scope",
  PENDING_SCOPE: "Scope pending owner decision",
  CLOSED: "Closed at the moment",
  UNKNOWN: "Unknown platform",
};

function PlatformStateBadge({ state }: { state: string }) {
  const cls = state === "ENABLED_PLANNING" ? "badge-ok" : state === "PENDING_SCOPE" || state === "CLOSED" ? "badge-hold" : "badge-bad";
  return (
    <span className={`badge ${cls}`} data-testid="platform-state" data-state={state}>
      {PLATFORM_STATE_TEXT[state] ?? humanize(state)}
    </span>
  );
}

/** A channel of WhatsApp is never signed in to: a person posts there by hand. */
const statusWord = (platform: string, to: string) => (platform === "whatsapp" && to === "connected_synthetic" ? "Posted by hand" : accountStatusLabel(to));
const NEEDS_SIGN_IN = ["not_connected", "waiting", "disconnected", "needs_sign_in", "permission_missing"];
const goOn = (a: AccountRow) => (a.next_statuses.includes("connected_synthetic") ? "connected_synthetic" : "draft");

function Accounts({ mode, scope, brandId, openProperties }: { mode: ApiMode; scope: WorkspaceScope; brandId: string; openProperties: () => void }) {
  const [platform, setPlatform] = useState("");
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [offset, setOffset] = useState(0);
  const [editing, setEditing] = useState<AccountRow | null>(null);
  const [toProperty, setToProperty] = useState(false); // the editor was opened to choose the property
  const properties = useBrandProperties(mode, scope.tenantId, brandId, openProperties);
  const [transition, setTransition] = useState<{ a: AccountRow; to: string } | null>(null);
  const ids = { p: useId(), s: useId(), q: useId() };
  const tab = useAccountsTab();
  const tp = scope.tenantParam;
  const load = useCallback(() => accountsApi.list(tp, { brand_id: brandId, platform, status, q, limit: 25, offset }), [tp, brandId, platform, status, q, offset]);
  const list = useSandbox(mode, load);
  const connectors = useSandbox<PlatformConnectorList>(mode, platformsApi.connectors);
  const block = roleBlock(scope.roles, ROLE_REQUIREMENTS.accountWriter);
  const notTheirs = (a: AccountRow) => !!scope.property && a.property_id !== scope.property;
  const theirs = scope.property ? { ...properties, items: properties.items?.filter((x) => x.property_id === scope.property) ?? null } : properties;
  const act = useAction();
  return (
    <div className="stack">
      <section className="card" aria-labelledby="acc-h" data-testid="ws-accounts">
        <div className="card-head">
          <h2 id="acc-h">{tab}</h2>
        </div>
        <div className="toolbar">
          <div className="field">
            <label htmlFor={ids.p}>Platform</label>
            <select id={ids.p} className="select" data-testid="acc-filter-platform" value={platform} onChange={(e) => (setOffset(0), setPlatform(e.target.value))}>
              <option value="">All</option>
              {(connectors.state.data?.items ?? []).map((c) => (
                <option key={c.platform} value={c.platform}>
                  {c.label}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor={ids.s}>Status</label>
            <select id={ids.s} className="select" data-testid="acc-filter-status" value={status} onChange={(e) => (setOffset(0), setStatus(e.target.value))}>
              <option value="">All</option>
              {ACCOUNT_STATUSES.map((s) => (
                <option key={s} value={s}>
                  {accountStatusLabel(s)}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor={ids.q}>Search</label>
            <input id={ids.q} className="input" data-testid="acc-filter-q" value={q} maxLength={100} onChange={(e) => (setOffset(0), setQ(e.target.value))} placeholder="Handle or name" />
          </div>
        </div>
        <ResourceGate resources={[list]} header={null} loadingLabel="Loading accounts…" rows={1}>
          {() => {
            const l = list.state.data!;
            return l.items.length === 0 ? (
              <EmptyState title="No accounts" testId="acc-empty">
                Add the brand&apos;s first social account below.
              </EmptyState>
            ) : (
              <>
                <div className="table-wrap">
                  <table className="data-table" data-testid="acc-table">
                    <thead>
                      <tr>
                        <th scope="col">Account</th>
                        <th scope="col">Platform</th>
                        <th scope="col">Status</th>
                        <th scope="col">Key</th>
                        <th scope="col">
                          <span className="sr-only">Actions</span>
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {l.items.map((a) => (
                        <tr key={a.account_id} data-testid="acc-row" data-account={a.account_id} data-status={a.status}>
                          <td>
                            <div className="cell-title">{a.display_name}</div>
                            <div className="cell-sub">
                              {a.handle} · <code>{a.account_id}</code>
                            </div>
                            <PropertyOfAccount a={a} of={properties} choose={block || (a.property_id && notTheirs(a)) ? undefined : () => (act.reset(), setToProperty(true), setEditing(a))} />
                          </td>
                          <td data-label="Platform">
                            <div>
                              {platformLabel(a.platform)}
                              <div>
                                <PlatformStateBadge state={a.platform_state} />
                              </div>
                            </div>
                          </td>
                          <td data-label="Status"><div>
                            <span data-testid="acc-connection" data-state={a.connection_state}><StatusBadge value={a.connection_state} label={CONNECTION_WORDS[a.connection_state] ?? humanize(a.connection_state)} /></span>
                            <div className="cell-sub" style={{ whiteSpace: "normal" }}>{a.connection_text}</div>
                            <div className="cell-sub">posting for real {flagText(a.live_enabled)}</div>
                          </div></td>
                          <td data-label="Key">{a.platform === "whatsapp" && !a.credential_configured ? <span className="badge badge-neutral">none needed</span> : a.credential_configured ? <span className="badge badge-ok">its place is stored</span> : <span className="badge badge-neutral">not stored</span>}</td>
                          <td>
                            <div className="btn-row">
                              <button type="button" className="btn btn-sm" data-testid="acc-edit" disabled={!!block || notTheirs(a) || a.status === "archived"} onClick={() => (act.reset(), setToProperty(false), setEditing(a))}>
                                Edit
                              </button>
                              {a.connection_state === "not_ready" && a.next_statuses.includes("connected_synthetic") ? (
                                <button type="button" className="btn btn-sm btn-primary" data-testid="acc-by-hand" disabled={!!block || notTheirs(a)} onClick={() => setTransition({ a, to: "connected_synthetic" })}>
                                  A person posts here
                                </button>
                              ) : null}
                              {a.platform === "youtube" && NEEDS_SIGN_IN.includes(a.connection_state) && !block && !notTheirs(a) ? (
                                <Link className="btn btn-sm btn-primary" data-testid="acc-connect" href="/workspace?tab=connections">Connect the channel</Link>
                              ) : null}
                              {a.next_statuses.includes("suspended") ? (
                                <button type="button" className="btn btn-sm" data-testid="acc-pause" disabled={!!block || notTheirs(a)} onClick={() => setTransition({ a, to: "suspended" })}>
                                  Pause
                                </button>
                              ) : null}
                              {a.status === "suspended" ? (
                                <button type="button" className="btn btn-sm btn-success" data-testid="acc-go-on" disabled={!!block || notTheirs(a) || a.platform_state !== "ENABLED_PLANNING"} onClick={() => setTransition({ a, to: goOn(a) })}>
                                  Go on
                                </button>
                              ) : null}
                              {a.next_statuses.includes("disabled") ? (
                                <button type="button" className="btn btn-sm btn-danger" data-testid="acc-suspend" disabled={!!block || notTheirs(a)} onClick={() => setTransition({ a, to: "disabled" })}>
                                  Switch off
                                </button>
                              ) : null}
                              {a.status === "disabled" && a.next_statuses.includes("draft") ? (
                                <button type="button" className="btn btn-sm btn-success" data-testid="acc-resume" disabled={!!block || notTheirs(a) || a.platform_state !== "ENABLED_PLANNING"} title={a.platform_state !== "ENABLED_PLANNING" ? "The platform is not open." : undefined} onClick={() => setTransition({ a, to: "draft" })}>
                                  Resume
                                </button>
                              ) : null}
                              <select
                                aria-label={`Change status of ${a.display_name}`}
                                className="select"
                                data-testid="acc-transition"
                                value=""
                                disabled={!!block || notTheirs(a) || a.next_statuses.length === 0}
                                onChange={(e) => e.target.value && setTransition({ a, to: e.target.value })}
                              >
                                <option value="">Change status…</option>
                                {a.next_statuses.map((s) => (
                                  <option key={s} value={s} disabled={s === "connected_synthetic" && a.platform_state !== "ENABLED_PLANNING"}>
                                    {statusWord(a.platform, s)}
                                  </option>
                                ))}
                              </select>
                            </div>
                            {!block && notTheirs(a) ? <div className="cell-sub" data-testid="acc-not-yours">{a.property_id ? "It does not belong to your property. Somebody who works for the whole brand changes it." : "It belongs to no property yet. Choose yours first, then you can change it."}</div> : null}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <div className="card-foot">
                  <Pager total={l.total} limit={l.limit} offset={l.offset} onChange={setOffset} testId="acc-pager" />
                </div>
              </>
            );
          }}
        </ResourceGate>
        <div className="card-body">
          <RoleNote reason={block} testId="acc-role-note" />
          <ActionStatus a={act} testId="acc-status" />
        </div>
      </section>
      {transition ? (
        <ReasonDialog
          title={`${transition.a.display_name}: change to “${statusWord(transition.a.platform, transition.to)}”?`}
          confirmLabel="Change status"
          tone={transition.to === "archived" || transition.to === "disabled" ? "danger" : "primary"}
          busy={act.busy}
          testId="acc-transition-dialog"
          onCancel={() => setTransition(null)}
          onConfirm={(reason) =>
            void act
              .run(async () => {
                const r = await accountsApi.transition(tp, transition.a.account_id, { status: transition.to as AccountTransition["status"], reason, expected_version: transition.a.version });
                return `Account ${r.account_id} is now: ${statusWord(r.platform, r.status).toLowerCase()}.`;
              })
              .then(() => {
                setTransition(null);
                list.refresh();
              })
          }
        >
          <p>
            {transition.to === "connected_synthetic" && transition.a.platform === "whatsapp"
              ? "A person who runs the channel posts here by hand and records the link of each post. Nothing is sent by a program, and no key is needed."
              : transition.to === "suspended"
              ? "Nothing goes out here until somebody lets it go on. The connection stays, so nobody has to sign in again."
              : transition.to === "draft" && transition.a.status === "suspended"
              ? "The account goes on with the connection it has. Every approval and limit counts as before."
              : transition.to === "connected_synthetic"
              ? "A test connection only: no real platform authorization is made and live publishing stays OFF."
              : transition.to === "disabled"
                ? "Switching the account off stops every automation from targeting it; its history stays readable. To stop it for a while only, choose Pause."
                : transition.to === "draft" && transition.a.status === "disabled"
                  ? "Resuming returns the account to draft: it must be authorized again (test data) before automations can target it."
                  : "The change is versioned and audited."}
          </p>
        </ReasonDialog>
      ) : null}
      {editing ? (
        <AccountEditor
          key={`${editing.account_id}-${toProperty}`}
          tp={tp}
          a={editing}
          properties={theirs}
          toProperty={toProperty}
          onDone={(message) => {
            // Mission 42: the editor closes, so the confirmation is shown by this card.
            setEditing(null);
            void act.run(async () => message);
            list.refresh();
          }}
          onCancel={() => setEditing(null)}
        />
      ) : (
        <AccountCreateForm tp={tp} brandId={brandId} connectors={connectors.state.data?.items ?? null} properties={theirs} own={scope.property} block={block} onCreated={list.refresh} />
      )}
    </div>
  );
}

function credentialErr(ref: string): string | null {
  if (!ref) return null;
  if (SECRETISH.test(ref)) return "That looks like a password or key. Enter only the place where it is kept, never the key itself.";
  return VAULT_REF.test(ref) ? null : "The place of the key looks like vault://clients/name/channel";
}
function textSecretErr(label: string, v: string): string | null {
  return SECRETISH.test(v) ? `${label} looks like a password or key. Never enter one here.` : null;
}

function AccountCreateForm({ tp, brandId, connectors, properties, own, block, onCreated }: { own: string | null; tp: string | null; brandId: string; connectors: PlatformConnectorView[] | null; properties: BrandProperties; block: string | null; onCreated: () => void }) {
  const id = useId();
  const [platform, setPlatform] = useState("");
  const [handle, setHandle] = useState("");
  const [name, setName] = useState("");
  const [tz, setTz] = useState("");
  const [cred, setCred] = useState("");
  const [prop, setProp] = useState(own ?? "");
  const [formats, setFormats] = useState<string[]>([]);
  const [budget, setBudget] = useState("");
  const a = useAction();
  const chosen = connectors?.find((c) => c.platform === platform) ?? null;
  const errs = [
    !platform ? "Platform: required" : null,
    chosen && chosen.state !== "ENABLED_PLANNING" ? `${chosen.label} is ${PLATFORM_STATE_TEXT[chosen.state] ?? chosen.state}: ${chosen.reason}. The system records it as disabled.` : null,
    !handle.trim() ? "Handle: required" : textSecretErr("Handle", handle),
    !name.trim() ? "Display name: required" : textSecretErr("Display name", name),
    own && prop !== own ? "Property: choose yours, you work for one property" : null,
    credentialErr(cred),
    budget.trim() && !(Number.isInteger(Number(budget)) && Number(budget) >= 0) ? "Budget: an amount of credits, 0 or more" : null,
  ].filter((x): x is string => !!x);
  const hardErrs = errs.filter((e) => !e.includes("records it as disabled"));
  return (
    <form
      className="card card-pad stack"
      data-testid="acc-create"
      aria-labelledby={`${id}-h`}
      onSubmit={(e) => {
        e.preventDefault();
        if (hardErrs.length || block) return;
        const body: AccountCreate = { brand_id: brandId, platform, handle: handle.trim(), display_name: name.trim(), approved_formats: formats, approval_required: true };
        if (prop) body.property_id = prop;
        if (tz.trim()) body.timezone = tz.trim();
        if (cred.trim() && platform !== "whatsapp") body.credential_ref = cred.trim();
        if (budget.trim()) body.budget_microcredits = Number(budget);
        void a.run(async () => {
          const r = await accountsApi.create(tp, body);
          setHandle("");
          setName("");
          setCred("");
          setProp(own ?? "");
          onCreated();
          return `Account ${r.account_id} recorded as ${humanize(r.status)} (${PLATFORM_STATE_TEXT[r.platform_state] ?? r.platform_state}).`;
        });
      }}
    >
      <h2 id={`${id}-h`}>Add an account</h2>
      <div className="form-grid">
        <div className="field">
          <label htmlFor={`${id}-p`}>Platform</label>
          <select id={`${id}-p`} className="select" data-testid="acc-platform" value={platform} onChange={(e) => setPlatform(e.target.value)}>
            <option value="">Choose…</option>
            {(connectors ?? []).map((c) => (
              <option key={c.platform} value={c.platform} data-state={c.state}>
                {c.label}
                {c.state !== "ENABLED_PLANNING" ? ` — ${PLATFORM_STATE_TEXT[c.state] ?? c.state}` : ""}
              </option>
            ))}
          </select>
          {connectors === null ? <span className="field-hint">Platform states not loaded.</span> : null}
          {chosen ? (
            <span className="field-hint" data-testid="acc-platform-reason">
              <PlatformStateBadge state={chosen.state} /> {chosen.reason}
            </span>
          ) : null}
        </div>
        <div className="field">
          <label htmlFor={`${id}-h2`}>Handle</label>
          <input id={`${id}-h2`} className="input" data-testid="acc-handle" value={handle} maxLength={200} onChange={(e) => setHandle(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-n`}>Display name</label>
          <input id={`${id}-n`} className="input" data-testid="acc-name" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />
        </div>
        <PropertyField id={`${id}-pr`} of={properties} value={prop} onChange={setProp} testId="acc-prop" />
        <div className="field">
          <label htmlFor={`${id}-tz`}>Timezone (IANA)</label>
          <input id={`${id}-tz`} className="input" data-testid="acc-tz" value={tz} maxLength={64} placeholder="Asia/Kolkata" onChange={(e) => setTz(e.target.value)} />
        </div>
        {platform === "whatsapp" ? null : <div className="field span-2">
          <label htmlFor={`${id}-c`}>Where the key of this account is kept</label>
          <input id={`${id}-c`} className="input" data-testid="acc-cred" value={cred} maxLength={270} autoComplete="off" spellCheck={false} placeholder="vault://clients/acme/youtube/main" onChange={(e) => setCred(e.target.value)} />
          <span className="field-hint">Only its place in the key store, for example vault://clients/acme/youtube/main. Never the key or a password. For YouTube leave it empty: it is filled in when the owner signs in under Channel connections.</span>
        </div>}
        <div className="field">
          <label htmlFor={`${id}-b`}>Monthly budget (credits, optional)</label>
          <CreditsInput id={`${id}-b`} data-testid="acc-budget" value={budget} onChange={setBudget} />
        </div>
        <fieldset className="field span-2" style={{ border: 0, padding: 0 }}>
          <legend className="field-label">Approved formats</legend>
          <div className="chip-row">
            {CONTENT_FORMATS.map((f) => (
              <label key={f} className="check-row">
                <input type="checkbox" checked={formats.includes(f)} onChange={(e) => setFormats(e.target.checked ? [...formats, f] : formats.filter((x) => x !== f))} /> {humanize(f)}
              </label>
            ))}
          </div>
        </fieldset>
      </div>
      {errs.length ? (
        <ul className="muted" data-testid="acc-errors">
          {errs.map((x) => (
            <li key={x}>{x}</li>
          ))}
        </ul>
      ) : null}
      <RoleNote reason={block} />
      <div>
        <button type="submit" className="btn btn-primary" disabled={a.busy || hardErrs.length > 0 || !!block} data-testid="acc-submit">
          Add account
        </button>
      </div>
      <p className="small muted">Every new account starts as a draft (or disabled, for a platform outside the client scope). Human approval stays required for every post.</p>
      <ActionStatus a={a} testId="acc-create" />
    </form>
  );
}

function AccountEditor({ tp, a: acc, properties, toProperty, onDone, onCancel }: { tp: string | null; a: AccountRow; properties: BrandProperties; toProperty: boolean; onDone: (message: string) => void; onCancel: () => void }) {
  const id = useId();
  const [name, setName] = useState(acc.display_name);
  const [prop, setProp] = useState(acc.property_id ?? "");
  const [tz, setTz] = useState(acc.timezone ?? "");
  const [lang, setLang] = useState(acc.language ?? "");
  const [cred, setCred] = useState("");
  const [instr, setInstr] = useState(acc.instructions ?? "");
  const [aud, setAud] = useState(acc.target_audience ?? "");
  const stated = acc.posting_frequency?.per_day;
  const [perDay, setPerDay] = useState(stated === undefined ? "" : String(stated));
  const [budget, setBudget] = useState(acc.budget_microcredits === null || acc.budget_microcredits === undefined ? "" : String(acc.budget_microcredits));
  const a = useAction();
  const errs = [textSecretErr("Display name", name), textSecretErr("Instructions", instr), perDay.trim() && !(/^\d+$/.test(perDay.trim()) && Number(perDay) <= 48) ? "Posts per day: a whole number from 0 to 48" : null, credentialErr(cred), budget.trim() && !(Number.isInteger(Number(budget)) && Number(budget) >= 0) ? "Budget: whole number ≥ 0" : null].filter((x): x is string => !!x);
  return (
    <form
      className="card card-pad stack"
      data-testid="acc-editor"
      aria-labelledby={`${id}-h`}
      onSubmit={(e) => {
        e.preventDefault();
        if (errs.length) return;
        const body: AccountUpdate = { expected_version: acc.version };
        if (name.trim() !== acc.display_name) body.display_name = name.trim();
        if (prop !== (acc.property_id ?? "")) body.property_id = prop || null;
        if (tz.trim() !== (acc.timezone ?? "")) body.timezone = tz.trim() || null;
        if (lang.trim() !== (acc.language ?? "")) body.language = lang.trim() || null;
        if (cred.trim()) body.credential_ref = cred.trim();
        if (instr !== (acc.instructions ?? "")) body.instructions = instr || null;
        if (aud.trim() !== (acc.target_audience ?? "")) body.target_audience = aud.trim() || null;
        if (perDay.trim() !== (stated === undefined ? "" : String(stated))) body.posting_frequency = perDay.trim() ? { per_day: Number(perDay) } : {};
        if (budget.trim() !== (acc.budget_microcredits == null ? "" : String(acc.budget_microcredits))) body.budget_microcredits = budget.trim() ? Number(budget) : null;
        void a.run(async () => {
          const r = await accountsApi.update(tp, acc.account_id, body);
          onDone(`Account ${r.display_name} saved (version ${r.version}).`);
          return null;
        });
      }}
    >
      <h2 id={`${id}-h`}>
        Edit <code>{acc.account_id}</code> <span className="small muted">version {acc.version}</span>
      </h2>
      <div className="form-grid">
        <div className="field">
          <label htmlFor={`${id}-n`}>Display name</label>
          <input id={`${id}-n`} className="input" data-testid="acc-edit-name" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />
        </div>
        <PropertyField id={`${id}-pr`} of={properties} value={prop} onChange={setProp} current={acc.property_id} focus={toProperty} testId="acc-edit-prop" />
        <div className="field">
          <label htmlFor={`${id}-tz`}>Timezone</label>
          <input id={`${id}-tz`} className="input" value={tz} maxLength={64} onChange={(e) => setTz(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-l`}>Language</label>
          <input id={`${id}-l`} className="input" value={lang} maxLength={16} onChange={(e) => setLang(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-b`}>Monthly budget (credits)</label>
          <CreditsInput id={`${id}-b`} value={budget} onChange={setBudget} />
        </div>
        <div className="field span-2">
          <label htmlFor={`${id}-c`}>Another place of the key of this account</label>
          <input id={`${id}-c`} className="input" data-testid="acc-edit-cred" value={cred} maxLength={270} autoComplete="off" spellCheck={false} placeholder={acc.credential_configured ? "A place is stored (not shown). Leave this empty to keep it." : "vault://…"} onChange={(e) => setCred(e.target.value)} />
        </div>
        <div className="field span-2">
          <label htmlFor={`${id}-i`}>Content instructions</label>
          <textarea id={`${id}-i`} className="textarea" data-testid="acc-edit-instructions" value={instr} maxLength={4000} onChange={(e) => setInstr(e.target.value)} aria-describedby={`${id}-i-h`} />
          <span id={`${id}-i-h`} className="field-hint">
            Wishes for the pieces of this account: wording, emphasis and order. They never change a fact, an approval, a budget or a notice; a wish about one of these is left out, and the page &ldquo;Why this topic&rdquo; says so.
          </span>
        </div>
        <div className="field">
          <label htmlFor={`${id}-au`}>Written for</label>
          <input id={`${id}-au`} className="input" data-testid="acc-edit-audience" value={aud} maxLength={1000} placeholder="for example beginners" onChange={(e) => setAud(e.target.value)} />
          <span className="field-hint">Blank = the audience of the brand.</span>
        </div>
        <div className="field">
          <label htmlFor={`${id}-pd`}>Posts per day</label>
          <input id={`${id}-pd`} className="input" data-testid="acc-edit-perday" inputMode="numeric" value={perDay} maxLength={2} onChange={(e) => setPerDay(e.target.value)} />
          <span className="field-hint">It starts nothing. An automation proposes its schedule from it.</span>
        </div>
      </div>
      {errs.length ? (
        <ul className="muted" data-testid="acc-edit-errors">
          {errs.map((x) => (
            <li key={x}>{x}</li>
          ))}
        </ul>
      ) : null}
      <div className="btn-row">
        <button type="button" className="btn" onClick={onCancel} disabled={a.busy}>
          Cancel
        </button>
        <button type="submit" className="btn btn-primary" data-testid="acc-edit-save" disabled={a.busy || errs.length > 0}>
          Save account
        </button>
      </div>
      {a.error ? <ActionError error={a.error} testId="acc-edit-error" /> : null}
    </form>
  );
}

// ---- knowledge ------------------------------------------------------------------------------------------------
function Knowledge({ mode, scope, brandId }: { mode: ApiMode; scope: WorkspaceScope; brandId: string }) {
  const load = useCallback(() => knowledgeApi.list(brandId, scope.tenantId).then((data) => ({ available: true as const, data })), [brandId, scope.tenantId]);
  const kb = useSandbox(mode, load);
  const block = roleBlock(scope.roles, ROLE_REQUIREMENTS.knowledgeEditor);
  const [reviewing, setReviewing] = useState<{ c: KnowledgeChunk; decision: "APPROVED" | "REJECTED" } | null>(null);
  const [item, setItem] = useState<{ i: KnowledgeItem; act: "withdraw" | "replace" } | null>(null);
  const a = useAction();
  const w = useAction();
  return (
    <div className="stack" data-testid="ws-knowledge">
      <SectionState state={kb.state} retry={kb.retry} what="Knowledge base" contract="GET /sandbox/v1/knowledge?brand_id" testId="kb-state">
        {(d) => (
          <>
            <section className="grid grid-kpi">
              <KpiCard testId="kb-chunks" label="Parts of documents" icon="file" value={countText(d.chunks_total)} />
              <KpiCard testId="kb-pending" label="Waiting for another person" icon="approvals" tone="amber" value={countText(d.pending_review)} />
              <KpiCard testId="kb-items" label="Entries in use" icon="brand" value={countText(d.items.filter((i) => (i.state ?? "in_use") === "in_use").length)} />
            </section>
            <section className="card" aria-labelledby="kb-q-h">
              <div className="card-head">
                <h2 id="kb-q-h">Parts of documents</h2>
              </div>
              {d.chunks.length === 0 ? (
                <EmptyState title="No document yet" testId="kb-empty" />
              ) : (
                <div className="table-wrap">
                  <table className="data-table" data-testid="kb-chunks-table">
                    <thead>
                      <tr>
                        <th scope="col">Text</th>
                        <th scope="col">Source</th>
                        <th scope="col">State</th>
                        <th scope="col">
                          <span className="sr-only">Review</span>
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {d.chunks.map((c) => {
                        const self = c.why_not === "OWN_WORK"; // the server knows both accounts of a person
                        const pending = c.approval_state === "PENDING" && !c.review_decision;
                        return (
                          <tr key={c.chunk_id} data-testid="kb-chunk-row" data-state={c.approval_state ?? ""}>
                            <td>
                              <div className="small">{reported(c.preview)}</div>
                              <div className="cell-sub">
                                {reported(c.domain)} · by {reported(c.actor_id)}
                              </div>
                            </td>
                            <td className="small" data-label="Source">
                              <div style={{ overflowWrap: "anywhere" }}>{reported(c.source_ref)}</div>
                            </td>
                            <td data-label="State">
                              <div>
                                {c.approval_state ? <StatusBadge value={c.approval_state} /> : "not reported"}
                                {c.review_decision ? <div className="cell-sub">{humanize(c.review_decision)}</div> : null}
                              </div>
                            </td>
                            <td>
                              {pending ? (
                                <div className="btn-row">
                                  <button type="button" className="btn btn-sm btn-success" data-testid="kb-approve" disabled={!c.may_decide || a.busy} title={self ? "You added this text: another person must decide." : undefined} onClick={() => setReviewing({ c, decision: "APPROVED" })}>
                                    Approve
                                  </button>
                                  <button type="button" className="btn btn-sm btn-danger" data-testid="kb-reject" disabled={!c.may_decide || a.busy} onClick={() => setReviewing({ c, decision: "REJECTED" })}>
                                    Reject
                                  </button>
                                  {self ? <span className="small muted" data-testid="kb-self">You added it: another person decides</span> : null}
                                </div>
                              ) : null}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
              <div className="card-body">
                <RoleNote reason={block} testId="kb-role-note" />
                <ActionStatus a={a} testId="kb-review" />
              </div>
            </section>
            {d.items.length ? (
              <section className="card" aria-labelledby="kb-i-h">
                <div className="card-head">
                  <h2 id="kb-i-h">Trusted brand knowledge</h2>
                </div>
                <ul className="list card-body">
                  {d.items.map((i) => (
                    <li key={i.item_id} className="list-row" data-testid="kb-item-row" data-state={i.state ?? ""}>
                      <div>
                        <div className="list-title">{i.title}</div>
                        {i.preview ? <div className="small">{i.preview}</div> : null}
                        <div className="list-sub">
                          {humanize(i.kind)} · source: {reported(i.source_ref)}
                          {i.confidence ? ` · ${i.confidence} confidence: ${reported(i.confidence_reason)}` : ""}
                          {i.expires_at ? ` · counts until ${formatUtc(i.expires_at)}` : ""}
                        </div>
                      </div>
                      <div className="btn-row">
                        <span className={`badge ${i.state === "in_use" ? "badge-ok" : "badge-neutral"}`}>{ITEM_STATE[i.state ?? "in_use"]}</span>
                        {i.state === "in_use" ? (
                          <>
                            <button type="button" className="btn btn-sm" data-testid="kb-item-replace" disabled={!!block || w.busy} onClick={() => setItem({ i, act: "replace" })}>
                              Replace
                            </button>
                            <button type="button" className="btn btn-sm btn-danger" data-testid="kb-item-withdraw" disabled={!!block || w.busy} onClick={() => setItem({ i, act: "withdraw" })}>
                              Withdraw
                            </button>
                          </>
                        ) : null}
                      </div>
                    </li>
                  ))}
                </ul>
                <div className="card-body">
                  <ActionStatus a={w} testId="kb-withdraw" />
                </div>
              </section>
            ) : null}
          </>
        )}
      </SectionState>
      {reviewing ? (
        <ReasonDialog
          title={`${reviewing.decision === "APPROVED" ? "Approve" : "Reject"} this text?`}
          confirmLabel={reviewing.decision === "APPROVED" ? "Approve" : "Reject"}
          tone={reviewing.decision === "APPROVED" ? "success" : "danger"}
          reasonLabel="Review note"
          busy={a.busy}
          testId="kb-review-dialog"
          onCancel={() => setReviewing(null)}
          onConfirm={(note) =>
            void a
              .run(async () => {
                const r = await knowledgeApi.review(reviewing.c.chunk_id, { brand_id: brandId, decision: reviewing.decision, note });
                return r.decision === "APPROVED" ? "Approved. New content may rest on it." : "Rejected. No content uses it.";
              })
              .then(() => {
                setReviewing(null);
                kb.refresh();
              })
          }
        >
          <p>Only an approved text may support a statement. Nobody decides about a text they added.</p>
        </ReasonDialog>
      ) : null}
      {item?.act === "withdraw" ? (
        <ReasonDialog
          title={`Withdraw "${item.i.title}"?`}
          confirmLabel="Withdraw"
          tone="danger"
          reasonLabel="Why"
          busy={w.busy}
          testId="kb-withdraw-dialog"
          onCancel={() => setItem(null)}
          onConfirm={(reason) =>
            void w
              .run(async () => {
                await knowledgeApi.withdrawItem(item.i.item_id, { brand_id: brandId, reason });
                return "Withdrawn. New content no longer uses it.";
              })
              .then(() => {
                setItem(null);
                kb.refresh();
              })
          }
        >
          <p>From now on no new content uses this entry. It stays in the history with your reason. Content already made with it keeps its record.</p>
        </ReasonDialog>
      ) : null}
      <div className="grid grid-2">
        <IngestForm brandId={brandId} onDone={kb.refresh} />
        <ItemForm
          key={item?.act === "replace" ? item.i.item_id : "new"}
          brandId={brandId}
          block={block}
          replaces={item?.act === "replace" ? item.i : null}
          onCancelReplace={() => setItem(null)}
          onDone={() => {
            setItem(null);
            kb.refresh();
          }}
        />
      </div>
    </div>
  );
}

function IngestForm({ brandId, onDone }: { brandId: string; onDone: () => void }) {
  const id = useId();
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [source, setSource] = useState("");
  const [domain, setDomain] = useState<"general" | "brand" | "audience" | "performance" | "financial">("brand");
  const a = useAction();
  const errs = [
    title.trim().length < 3 ? "Title: at least 3 characters" : null,
    content.trim().length < 20 ? "Content: at least 20 characters" : content.length > 40000 ? "Content: at most 40,000 characters" : null,
    source.trim().length < 3 ? "Source reference: at least 3 characters" : null,
  ].filter((x): x is string => !!x);
  return (
    <form
      className="card card-pad stack"
      data-testid="kb-ingest"
      aria-labelledby={`${id}-h`}
      onSubmit={(e) => {
        e.preventDefault();
        if (errs.length) return;
        void a.run(async () => {
          const r = await knowledgeApi.ingest({ brand_id: brandId, title: title.trim(), content: content.trim(), source_ref: source.trim(), domain });
          setTitle("");
          setContent("");
          onDone();
          return `Stored in ${r.chunk_ids.length} part(s)${r.duplicates ? `, ${r.duplicates} known already` : ""}; ${r.approval_state === "APPROVED" ? "counts at once, because an editor of the brand added it" : "counts as soon as another person approved it"}.`;
        });
      }}
    >
      <h2 id={`${id}-h`}>Add a document</h2>
      <div className="field">
        <label htmlFor={`${id}-t`}>Title</label>
        <input id={`${id}-t`} className="input" data-testid="kb-title" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} />
      </div>
      <div className="field">
        <label htmlFor={`${id}-c`}>Content</label>
        <textarea id={`${id}-c`} className="textarea" data-testid="kb-content" value={content} maxLength={40000} onChange={(e) => setContent(e.target.value)} />
      </div>
      <div className="form-grid">
        <div className="field">
          <label htmlFor={`${id}-s`}>Source reference</label>
          <input id={`${id}-s`} className="input" data-testid="kb-source" value={source} maxLength={300} placeholder="brand-guide-2026.pdf" onChange={(e) => setSource(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-d`}>Domain</label>
          <select id={`${id}-d`} className="select" value={domain} onChange={(e) => setDomain(e.target.value as typeof domain)}>
            {["general", "brand", "audience", "performance", "financial"].map((d) => (
              <option key={d} value={d}>
                {d}
              </option>
            ))}
          </select>
        </div>
      </div>
      {errs.length ? (
        <ul className="muted" data-testid="kb-ingest-errors">
          {errs.map((x) => (
            <li key={x}>{x}</li>
          ))}
        </ul>
      ) : null}
      <div>
        <button type="submit" className="btn btn-primary" data-testid="kb-ingest-submit" disabled={a.busy || errs.length > 0}>
          Add document
        </button>
      </div>
      <ActionStatus a={a} testId="kb-ingest" />
    </form>
  );
}

const ITEM_STATE = { in_use: "In use", expired: "Expired", replaced: "Replaced", withdrawn: "Withdrawn" } as const;
type ItemKind = "knowledge" | "guideline" | "tone" | "audience";

function ItemForm({ brandId, block, replaces, onCancelReplace, onDone }: { brandId: string; block: string | null; replaces: KnowledgeItem | null; onCancelReplace: () => void; onDone: () => void }) {
  const id = useId();
  const [kind, setKind] = useState<ItemKind>((replaces?.kind as ItemKind | undefined) ?? "guideline");
  const [title, setTitle] = useState(replaces?.title ?? "");
  const [content, setContent] = useState("");
  const [source, setSource] = useState("");
  const [sure, setSure] = useState<"" | "low" | "medium" | "high">("");
  const [why, setWhy] = useState("");
  const [until, setUntil] = useState("");
  const a = useAction();
  const ok = title.trim().length >= 3 && content.trim().length >= 3 && source.trim().length >= 3 && (!sure || why.trim().length >= 3);
  return (
    <form
      className="card card-pad stack"
      data-testid="kb-item"
      aria-labelledby={`${id}-h`}
      onSubmit={(e) => {
        e.preventDefault();
        if (!ok || block) return;
        void a.run(async () => {
          const r = await knowledgeApi.addItem({ brand_id: brandId, kind, title: title.trim(), content: content.trim(), source_ref: source.trim(),
            ...(sure ? { confidence: sure, confidence_reason: why.trim() } : {}),
            ...(until ? { expires_at: new Date(`${until}T23:59:59`).toISOString() } : {}),
            ...(replaces ? { replaces: replaces.item_id } : {}) });
          setTitle("");
          setContent("");
          setSure("");
          setWhy("");
          setUntil("");
          onDone();
          return `${humanize(r.kind)} item added.`;
        });
      }}
    >
      <h2 id={`${id}-h`}>{replaces ? "Replace an entry" : "Add trusted knowledge"}</h2>
      {replaces ? (
        <p className="small" data-testid="kb-item-replacing">
          The new text takes the place of &quot;{replaces.title}&quot; at once; the old one stays in the history.{" "}
          <button type="button" className="btn btn-sm" onClick={onCancelReplace}>
            Add a new entry instead
          </button>
        </p>
      ) : null}
      <div className="field">
        <label htmlFor={`${id}-k`}>Kind</label>
        <select id={`${id}-k`} className="select" value={kind} disabled={!!replaces} onChange={(e) => setKind(e.target.value as typeof kind)}>
          {["guideline", "tone", "audience", "knowledge"].map((k) => (
            <option key={k} value={k}>
              {k}
            </option>
          ))}
        </select>
      </div>
      <div className="field">
        <label htmlFor={`${id}-t`}>Title</label>
        <input id={`${id}-t`} className="input" data-testid="kb-item-title" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} />
      </div>
      <div className="field">
        <label htmlFor={`${id}-c`}>Content</label>
        <textarea id={`${id}-c`} className="textarea" data-testid="kb-item-content" value={content} maxLength={4000} onChange={(e) => setContent(e.target.value)} />
      </div>
      <div className="field">
        <label htmlFor={`${id}-s`}>Source reference</label>
        <input id={`${id}-s`} className="input" data-testid="kb-item-source" value={source} maxLength={300} onChange={(e) => setSource(e.target.value)} />
      </div>
      <div className="form-grid">
        <div className="field">
          <label htmlFor={`${id}-f`}>How sure is this? (optional)</label>
          <select id={`${id}-f`} className="select" data-testid="kb-item-confidence" value={sure} onChange={(e) => setSure(e.target.value as typeof sure)}>
            <option value="">not stated</option>
            <option value="high">sure</option>
            <option value="medium">fairly sure</option>
            <option value="low">not sure</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-u`}>Counts until (optional)</label>
          <input id={`${id}-u`} type="date" className="input" data-testid="kb-item-until" value={until} min={new Date().toISOString().slice(0, 10)} onChange={(e) => setUntil(e.target.value)} />
        </div>
      </div>
      {sure ? (
        <div className="field">
          <label htmlFor={`${id}-w`}>What makes you say so</label>
          <input id={`${id}-w`} className="input" data-testid="kb-item-why" value={why} maxLength={500} onChange={(e) => setWhy(e.target.value)} />
        </div>
      ) : null}
      <RoleNote reason={block} />
      <div>
        <button type="submit" className="btn btn-primary" data-testid="kb-item-submit" disabled={a.busy || !ok || !!block}>
          Add item
        </button>
      </div>
      <ActionStatus a={a} testId="kb-item" />
    </form>
  );
}

// ---- activity -------------------------------------------------------------------------------------------------
function Activity({ mode, scope }: { mode: ApiMode; scope: WorkspaceScope }) {
  const tid = scope.tenantId as string;
  const tp = scope.tenantParam ?? (scope.admin ? tid : null); // a Super Admin always names the client, also their own organization
  const brand = scope.brandId ?? undefined;
  const loadLife = useCallback(() => clientsApi.lifecycle(tid).then((data) => ({ available: true as const, data })), [tid]);
  const loadRuns = useCallback(() => automationsApi.runs(tp, { brand_id: brand, limit: 25 }).then((data) => ({ available: true as const, data })), [tp, brand]);
  const life = useSandbox(mode, loadLife);
  const runs = useSandbox(mode, loadRuns);
  return (
    <div className="grid grid-2" data-testid="ws-activity">
      <section className="card" aria-labelledby="act-l-h">
        <div className="card-head">
          <h2 id="act-l-h">Lifecycle</h2>
        </div>
        <div className="card-body">
          <SectionState state={life.state} retry={life.retry} what="Lifecycle history" contract="GET /sandbox/v1/clients/{tenant_id}/lifecycle" testId="act-life">
            {(d: LifecycleList) =>
              d.items.length === 0 ? (
                <p className="muted">No lifecycle events.</p>
              ) : (
                <ul className="list">
                  {d.items.map((e) => (
                    <li key={e.event_id} className="list-row" data-testid="act-life-row">
                      <div>
                        <div className="list-title">
                          {e.from_status ?? "—"} → {e.to_status}
                        </div>
                        <div className="list-sub">
                          {e.reason} · {e.actor_id} · {formatUtc(e.created_at)}
                        </div>
                      </div>
                    </li>
                  ))}
                </ul>
              )
            }
          </SectionState>
        </div>
      </section>
      <section className="card" aria-labelledby="act-r-h">
        <div className="card-head">
          <h2 id="act-r-h">Automation runs</h2>
          <Link href="/automations" className="btn btn-sm">
            Automation Studio
          </Link>
        </div>
        <div className="card-body">
          <SectionState state={runs.state} retry={runs.retry} what="Run history" contract="GET /sandbox/v1/automations/runs" testId="act-runs">
            {(d) =>
              d.items.length === 0 ? (
                <p className="muted">No runs yet.</p>
              ) : (
                <ul className="list">
                  {d.items.map((r) => (
                    <li key={r.run_id} className="list-row" data-testid="act-run-row">
                      <div>
                        <div className="list-title">
                          <StatusBadge value={r.status} /> {humanize(r.trigger)} run v{r.automation_version}
                        </div>
                        <div className="list-sub">
                          <code>{shortId(r.run_id)}</code> · {r.created_at ? formatUtc(r.created_at) : "time not reported"}
                          {r.error_code ? ` · ${r.error_code}` : ""} · test
                        </div>
                      </div>
                    </li>
                  ))}
                </ul>
              )
            }
          </SectionState>
        </div>
      </section>
    </div>
  );
}

// ---- billing & credits ----------------------------------------------------------------------------------------
type Row = Record<string, unknown>;
const n = (r: Row | null | undefined, k: string): number | null => (typeof r?.[k] === "number" && Number.isFinite(r[k] as number) ? (r[k] as number) : null);
const t = (r: Row, k: string): string => (typeof r[k] === "string" || typeof r[k] === "number" ? String(r[k]) : "not reported");

export function monthOk(m: string): boolean {
  return m === "" || /^\d{4}-(0[1-9]|1[0-2])$/.test(m);
}

function Billing({ mode, tenantId }: { mode: ApiMode; tenantId: string }) {
  const id = useId();
  const [month, setMonth] = useState("");
  const [applied, setApplied] = useState("");
  const load = useCallback(() => clientsApi.usage(tenantId, applied || null).then((data) => ({ available: true as const, data })), [tenantId, applied]);
  const u = useSandbox(mode, load);
  return (
    <div className="stack" data-testid="ws-billing">
      <form
        className="toolbar card"
        onSubmit={(e) => {
          e.preventDefault();
          if (monthOk(month)) setApplied(month);
        }}
      >
        <div className="field">
          <label htmlFor={`${id}-m`}>Month (YYYY-MM, blank = current)</label>
          <input id={`${id}-m`} className="input" data-testid="billing-month" value={month} maxLength={7} placeholder="2026-12" aria-invalid={!monthOk(month)} onChange={(e) => setMonth(e.target.value.trim())} />
        </div>
        <button type="submit" className="btn" style={{ alignSelf: "end" }} disabled={!monthOk(month)} data-testid="billing-apply">
          Show
        </button>
        {!monthOk(month) ? <span className="small muted">Use YYYY-MM.</span> : null}
      </form>
      <SectionState state={u.state} retry={u.retry} what="Billing and credits" contract="GET /sandbox/v1/clients/{tenant_id}/usage?month" testId="billing-state">
        {(d: UsageOut) => <BillingBody d={d} />}
      </SectionState>
    </div>
  );
}

function Breakdown({ title, rows, testId }: { title: string; rows: Row[]; testId: string }) {
  return (
    <section className="card" aria-label={title} data-testid={testId}>
      <div className="card-head">
        <h2>{title}</h2>
      </div>
      {rows.length === 0 ? (
        <p className="card-body muted">No usage reported.</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">Key</th>
                <th scope="col" className="num">Runs</th>
                <th scope="col" className="num">Reserved ceiling</th>
                <th scope="col" className="num">Actual cost</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={i} data-testid={`${testId}-row`}>
                  <td>
                    <code>{t(r, "key")}</code>
                  </td>
                  <td className="num">{countText(n(r, "runs"))}</td>
                  <td className="num">{microcredits(n(r, "reserved_ceiling_microcredits"))}</td>
                  <td className="num" data-testid={`${testId}-actual`}>{microcredits(n(r, "actual_cost_microcredits"))}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function BillingBody({ d }: { d: UsageOut }) {
  const alerts = (d.alerts ?? []) as Row[];
  const wallets = (d.wallets ?? []) as Row[];
  return (
    <>
      <section className="grid grid-kpi">
        <KpiCard testId="billing-allocation" label="Credits per month" icon="spend" value={d.limits_withheld ? "not shown to you" : d.credit_allocation_microcredits === 0 ? "no limit" : microcredits(d.credit_allocation_microcredits)} note={d.limits_withheld ? "it counts for all brands of your organization" : "a run over them does not start"} />
        <KpiCard testId="billing-limit" label="Monthly spend limit" icon="shield" value={d.limits_withheld ? "not shown to you" : microcredits(d.spend_limit_microcredits)} />
        <KpiCard testId="billing-reserved" label="Reserved ceilings" icon="layers" value={microcredits(d.reserved_ceiling_microcredits)} note={d.month ? `month ${d.month}` : "current month"} />
        <KpiCard testId="billing-prices" label="Prices" icon="receipt" value={d.prices === "PENDING_OWNER" ? "Pending owner" : "not reported"} note={d.real_spend_authorized ? "money is allowed for real AI content, see Spending approvals" : "no money is allowed for real AI content"} />
      </section>
      <p className="small muted">Credits are limits and simulated costs, not prices or invoices. No price is shown until the owner sets one.</p>
      {alerts.length ? (
        <div className="stack" data-testid="billing-alerts">
          {alerts.map((a, i) => (
            <div key={i} className="notice warn" data-testid="billing-alert" data-code={t(a, "code")}>
              <div>
                <code>{t(a, "code")}</code> {t(a, "message")}
                {n(a, "percent") !== null ? ` (${n(a, "percent")}%)` : ""}
              </div>
            </div>
          ))}
        </div>
      ) : null}
      <div className="grid grid-2">
        <Breakdown title="By brand" rows={(d.by_brand ?? []) as Row[]} testId="billing-brand" />
        <Breakdown title="By account" rows={(d.by_account ?? []) as Row[]} testId="billing-account" />
        <Breakdown title="By automation" rows={(d.by_automation ?? []) as Row[]} testId="billing-automation" />
        <section className="card" aria-label="Credit wallets" data-testid="billing-wallets">
          <div className="card-head">
            <h2>Credit wallets</h2>
          </div>
          {wallets.length === 0 ? (
            <p className="card-body muted">No wallets reported.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th scope="col">Brand</th>
                    <th scope="col" className="num">Granted</th>
                    <th scope="col" className="num">Available</th>
                    <th scope="col" className="num">Reserved</th>
                    <th scope="col" className="num">Consumed</th>
                  </tr>
                </thead>
                <tbody>
                  {wallets.map((w, i) => (
                    <tr key={i} data-testid="billing-wallet-row">
                      <td>
                        <code>{t(w, "brand_id")}</code>
                      </td>
                      {["granted_microcredits", "available_microcredits", "reserved_microcredits", "consumed_microcredits"].map((k) => (
                        <td key={k} className="num">
                          {microcredits(n(w, k))}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>
      {d.supplier_costs_visible === true && Array.isArray(d.supplier_costs) ? (
        <section className="card" aria-label="Supplier costs (internal)" data-testid="billing-supplier">
          <div className="card-head">
            <h2>Supplier costs (internal only)</h2>
          </div>
          {d.supplier_costs.length === 0 ? (
            <p className="card-body muted">No provider requests reported.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th scope="col">Provider</th>
                    <th scope="col">Operation</th>
                    <th scope="col" className="num">Requests</th>
                    <th scope="col" className="num">Simulated</th>
                    <th scope="col" className="num">Cost</th>
                  </tr>
                </thead>
                <tbody>
                  {(d.supplier_costs as Row[]).map((r, i) => (
                    <tr key={i} data-testid="billing-supplier-row">
                      <td>{t(r, "provider_id")}</td>
                      <td>{t(r, "operation")}</td>
                      <td className="num">{countText(n(r, "requests"))}</td>
                      <td className="num">{countText(n(r, "mock_requests"))}</td>
                      <td className="num" data-testid="billing-supplier-cost">{microcredits(n(r, "cost_microcredits"))}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      ) : (
        <p className="small muted" data-testid="billing-supplier-hidden">
          Supplier costs are internal and not shown to this principal.
        </p>
      )}
    </>
  );
}
