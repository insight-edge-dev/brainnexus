"use client";

/**
 * /admin: tenant identity administration (Batch 8 lane D) over /sandbox/v1/admin/* (real backend calls only).
 * Memberships (grant, change roles, remove), account status (active / suspended / disabled), sessions (revoke one /
 * all of an actor) and recent denied sign-ins. Every action is either a real call or disabled with the backend's
 * reason: the backend decides (OIDC session with MFA, tenant_admin, no self-administration, configured role maxima).
 * Identities shown are the IdP subject and actor id; nothing here reads or shows a token.
 */
import Link from "next/link";
import { useCallback, useId, useMemo, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import { authApi } from "../../lib/auth-client";
import { ADMIN_REASON_TEXT, adminApi, adminIdpUrl, type AdminAccess, type AdminMembership } from "../../lib/admin-client";
import { formatUtc, humanize } from "../../lib/format";
import { platformApi } from "../../lib/multiclient-client";
import { clientLabel } from "../m37/common";
import { forgetAll } from "../../lib/kept";
import { roleText, rolesText } from "../../lib/role-names";
import { useSandbox } from "../../lib/use-sandbox";
import { errText, useActorRoles } from "../forms/shared";
import { Field } from "../m45/fields";
import { PlatformAdminsCard } from "../m45/PlatformAdminsCard";
import { TeamTab } from "../m38/WorkspaceTabs";
import type { TeamScope } from "../m39/TeamOnboarding";
import { PeopleActivityCard } from "../m47/PeopleSignIn";
import type { SignInResult } from "../../lib/people-client";
import { useShellStatus } from "../shell/ShellStatus";
import { EmptyState, LoadingState, Notice, PageHeader, StatusBadge } from "../ui/primitives";

function useConnected<T>(offline: boolean, loader: () => Promise<T>) {
  return useSandbox<T>(offline ? "offline-demo" : "connected-sandbox", loader);
}

/** A list that is not there yet, or could not be read: an empty card would look like "nobody". */
function NotThere({ list, what, testId }: { list: { state: { status: string; data: unknown; error?: { message: string } | null }; retry: () => void }; what: string; testId: string }) {
  if (list.state.status === "error")
    return (
      <div className="card-body stack" data-testid={testId}>
        <Notice tone="bad">{what} could not be loaded: {list.state.error?.message ?? "no answer"}</Notice>
        <div><button type="button" className="btn btn-sm" onClick={list.retry}>Try again</button></div>
      </div>
    );
  return list.state.data ? null : <div className="card-body"><LoadingState label="Loading…" rows={2} /></div>;
}

/** The other side of a change (Mission 47). Nothing where the server does not manage accounts. */
function there(r: SignInResult | null | undefined): string {
  return !r ? "" : r.done ? ` ${r.text}` : ` Not yet at the sign-in service: ${r.text} Repeat it on the team page, under “Check sign-in”.`;
}

function when(v: string | null | undefined): string {
  return formatUtc(v);
}

export function AdminView({ mode }: { mode: ApiMode }) {
  const offline = mode === "offline-demo";
  const access = useConnected(offline, useCallback(() => adminApi.access(), []));
  const a = access.state.data;
  const can = !!a?.can_administer;
  const roles = useActorRoles(mode);
  const platform = !!roles?.includes("platform_admin");
  const disabledReason = offline
    ? "The offline demonstration has no people to manage."
    : a && !a.can_administer
      ? (ADMIN_REASON_TEXT[a.reason ?? ""] ?? `Not permitted (${a.reason ?? "unknown"}).`)
      : access.state.status === "error"
        ? access.state.error?.status === 401
          ? "Signed out: sign in as a tenant admin."
          : `Access check failed: ${access.state.error?.message ?? "unknown error"}`
        : "Checking access…";
  // Mission 45: the Super Admin manages the administrators of the platform. Mission 47: also its reviewers, and from here the way to the
  // people of every client. The cards for one's own organization would only be refusals here.
  if (platform && !can)
    return (
      <>
        <PageHeader
          eyebrow="Administration"
          title="People & access"
          subtitle="Who runs the platform, who checks for it, and what administrators did. Everything about a person's access is done here or on the client's team page."
        />
        <div className="stack" data-testid="admin-page" data-can-administer="platform">
          <PlatformAdminsCard mode={mode} />
          {a?.tenant_id ? <PlatformPeople mode={mode} tenantId={a.tenant_id} actorId={a.actor_id} roles={roles} /> : null}
          <ClientPeople mode={mode} />
          {a?.tenant_id ? <PeopleActivityCard mode={mode} tenantId={a.tenant_id} everywhere /> : null}
          <AccessCard offline={offline} access={a} reason={null} platform onChange={access.refresh} />
        </div>
      </>
    );
  return (
    <>
      <PageHeader
        eyebrow="Administration"
        title="People & access"
        subtitle="The people of your organization: roles, account status and open sessions. Nobody can change their own access."
      />
      <div className="stack" data-testid="admin-page" data-can-administer={can ? "yes" : "no"}>
        <AccessCard offline={offline} access={a} reason={can ? null : disabledReason} onChange={access.refresh} />
        <MembershipsCard offline={offline} access={a} can={can} reason={disabledReason} />
        <SessionsCard offline={offline} can={can} reason={disabledReason} />
        <DenialsCard offline={offline} can={can} reason={disabledReason} />
        {can && a?.tenant_id ? <PeopleActivityCard mode={mode} tenantId={a.tenant_id} /> : null}
      </div>
    </>
  );
}

/** The platform's organization has no brands and no content: its people are administrators (above), independent reviewers and billing approvers. */
const PLATFORM_ROLES = ["financial_reviewer", "billing_approver"] as const;

function PlatformPeople({ mode, tenantId, actorId, roles }: { mode: ApiMode; tenantId: string; actorId: string; roles: string[] | null | undefined }) {
  const scope = useMemo<TeamScope>(() => ({ tenantId, actorId, roles: roles ?? [], client: { state: { data: null } } }), [tenantId, actorId, roles]);
  return (
    <section className="stack" aria-label="Reviewers and billing approvers of the platform" data-testid="platform-people">
      <TeamTab mode={mode} scope={scope} offer={PLATFORM_ROLES} title="Reviewers and billing approvers of the platform" />
    </section>
  );
}

function ClientPeople({ mode }: { mode: ApiMode }) {
  const list = useSandbox(mode, useCallback(() => platformApi.clients({ limit: 100 }), []));
  const items = list.state.data?.items ?? [];
  return (
    <section className="card" data-testid="client-people">
      <div className="card-head">
        <div>
          <h2>People of the clients</h2>
          <p>Invite people, change roles, choose brands and pages, suspend and take back: on the team page of each client.</p>
        </div>
      </div>
      {list.state.status === "error" || !list.state.data ? <NotThere list={list} what="The list of clients" testId="client-people-error" /> : null}
      {list.state.status === "ok" && items.length === 0 ? <EmptyState title="No client yet"><Link href="/platform">Make the first client</Link></EmptyState> : null}
      {items.length ? (
        <ul className="list card-body" style={{ margin: 0 }}>
          {items.map((c) => (
            <li key={c.tenant_id} className="list-row">
              <span className="grow list-title">{clientLabel(c)}</span>
              <Link className="btn btn-sm" href={`/workspace?tenant=${encodeURIComponent(c.tenant_id)}&tab=team`} data-testid="client-people-open" aria-label={`Open the team of ${clientLabel(c)}`}>Open the team</Link>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}

function AccessCard({ offline, access, reason, platform = false, onChange }: { offline: boolean; access: AdminAccess | null; reason: string | null; platform?: boolean; onChange: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const shell = useShellStatus();
  const status = useConnected(offline, useCallback(() => authApi.status(), []));
  const st = status.state.data;
  const loginAvailable = !offline && !!st?.available && st.data.login_available === true;
  const tenant = access?.tenant_id ?? null;
  async function signIn() {
    if (!tenant) return;
    setBusy(true);
    setError(null);
    try {
      const r = await authApi.login({ redirect_uri: `${window.location.origin}/auth/callback`, tenant_id: tenant, brand_id: null });
      const url = adminIdpUrl(r.authorization_url);
      if (!url) throw new Error("The address of the sign-in service is not a safe one and was not opened.");
      window.location.assign(url);
    } catch (e) {
      setError(errText(e));
      setBusy(false);
    }
  }
  async function signOut() {
    setBusy(true);
    try {
      await authApi.logout();
      forgetAll();
      shell.refreshAuth();
      onChange();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  const signedInOidc = access?.auth_method === "oidc";
  return (
    <section className="card" data-testid="admin-access">
      <div className="card-head">
        <h2>Access</h2>
      </div>
      <div className="card-body stack">
      {access && (
        <dl className="kv">
          <dt>Signed in as</dt>
          <dd data-testid="admin-actor">{access.actor_id}</dd>
          <dt>Organization</dt>
          <dd>{access.tenant_id}</dd>
          <dt>Sign-in</dt>
          <dd>{access.auth_method === "oidc" ? "Through the sign-in service" : "Development account (cannot administer)"}</dd>
          <dt>Second step</dt>
          <dd>{access.mfa ? "Verified for this session" : "Not verified"}</dd>
        </dl>
      )}
      {platform ? null : reason ? <Notice tone="warn">{reason}</Notice> : <Notice tone="ok">You may manage the people of this organization. Your own access can only be changed by somebody else.</Notice>}
      {error && <Notice tone="bad">{error}</Notice>}
      <div className="row">
        {!signedInOidc && (
          <button
            type="button"
            className="btn btn-primary"
            data-testid="admin-signin"
            disabled={busy || !loginAvailable || !tenant}
            title={loginAvailable ? "" : "No sign-in service is set up"}
            onClick={signIn}
          >
            {platform ? "Sign in" : "Sign in as an administrator of the organization"}
          </button>
        )}
        {signedInOidc && (
          <button type="button" className="btn" data-testid="admin-signout" disabled={busy} onClick={signOut}>
            Sign out
          </button>
        )}
      </div>
      {!offline && !loginAvailable && <p className="muted">Sign-in is unavailable until a sign-in service is set up.</p>}
      </div>
    </section>
  );
}

function RolePicker({ roles, value, onChange, disabled, testId }: { roles: string[]; value: string[]; onChange: (v: string[]) => void; disabled: boolean; testId: string }) {
  return (
    <span className="row" data-testid={testId}>
      {roles.map((r) => (
        <label key={r} className="chip">
          <input
            type="checkbox"
            disabled={disabled}
            checked={value.includes(r)}
            onChange={(e) => onChange(e.target.checked ? [...value, r] : value.filter((x) => x !== r))}
            data-role={r}
          />{" "}
          {roleText(r)}{roles.some((x) => x !== r && roleText(x) === roleText(r)) ? ` (${r.replaceAll("_", " ")})` : ""}
        </label>
      ))}
    </span>
  );
}

function MembershipsCard({ offline, access, can, reason }: { offline: boolean; access: AdminAccess | null; can: boolean; reason: string }) {
  const list = useConnected(offline || !can, useCallback(() => adminApi.memberships(true), []));
  const [msg, setMsg] = useState<{ tone: "ok" | "bad"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const assignable = access?.assignable_roles ?? [];
  async function act(fn: () => Promise<string>) {
    setBusy(true);
    setMsg(null);
    try {
      setMsg({ tone: "ok", text: await fn() });
      list.refresh();
    } catch (e) {
      setMsg({ tone: "bad", text: errText(e) });
    } finally {
      setBusy(false);
    }
  }
  const items = list.state.data?.items ?? [];
  return (
    <section className="card" data-testid="admin-memberships">
      <div className="card-head">
        <h2>People and roles</h2>
      </div>
      {!can && <div className="card-body"><Notice tone="warn">{reason}</Notice></div>}
      {msg && (
        <div className="card-body">
          <Notice tone={msg.tone}>
            <span data-testid="admin-result">{msg.text}</span>
          </Notice>
        </div>
      )}
      {can ? <NotThere list={list} what="The list of people" testId="admin-members-error" /> : null}
      {can && list.state.status === "ok" && items.length === 0 && <EmptyState title="Nobody has access yet" />}
      {can && items.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Person</th>
                <th>For</th>
                <th>Roles</th>
                <th>Account</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {items.map((m) => (
                <MembershipRow key={m.membership_id} m={m} self={m.actor_id === access?.actor_id} assignable={assignable} busy={busy} act={act} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      <GrantForm can={can} assignable={assignable} busy={busy} act={act} />
    </section>
  );
}

function MembershipRow({ m, self, assignable, busy, act }: { m: AdminMembership; self: boolean; assignable: string[]; busy: boolean; act: (fn: () => Promise<string>) => void }) {
  const [roles, setRoles] = useState<string[]>(m.roles);
  const [status, setStatus] = useState(m.account_status);
  const [why, setWhy] = useState("");
  const locked = !m.active || self || busy;
  const lockReason = self ? "You cannot change your own access." : !m.active ? "An access that was taken away stays as a record." : "";
  return (
    <tr data-testid="admin-membership-row" data-actor={m.actor_id} data-active={m.active ? "yes" : "no"} data-status={m.account_status}>
      <td>
        <strong>{m.actor_id}</strong>
        <div className="muted">
          last sign-in {when(m.last_login_at)}
        </div>
      </td>
      <td>{m.brand_id ?? "Every brand"}</td>
      <td>
        <RolePicker roles={Array.from(new Set([...assignable, ...m.roles]))} value={roles} onChange={setRoles} disabled={locked} testId="admin-role-picker" />
        {m.mfa_required_roles.length > 0 && <div className="muted">A second step at sign-in is needed for: {rolesText(m.mfa_required_roles)}</div>}
        <button
          type="button"
          className="btn btn-sm"
          data-testid="admin-save-roles"
          disabled={locked || roles.length === 0}
          title={lockReason}
          onClick={() => act(async () => {
            const r = await adminApi.updateRoles(m.membership_id, roles);
            return `Roles of ${m.actor_id}: ${rolesText(r.roles)}. Signed out on ${r.revoked_sessions ?? 0} device(s).${there(r.sign_in)}`;
          })}
        >
          Save roles
        </button>
      </td>
      <td>
        <StatusBadge value={m.account_status} />
        {m.active && (
          <span className="row">
            <select className="select" aria-label={`Account status of ${m.actor_id}`} data-testid="admin-status-select" value={status} disabled={self || busy || m.account_status === "disabled"} onChange={(e) => setStatus(e.target.value)}>
              {["active", "suspended", "disabled"].map((s) => (
                <option key={s} value={s}>
                  {humanize(s)}
                </option>
              ))}
            </select>
            <input className="input" aria-label="Reason" placeholder="Reason" data-testid="admin-status-reason" value={why} disabled={self || busy} onChange={(e) => setWhy(e.target.value)} maxLength={256} />
            <button
              type="button"
              className="btn btn-sm"
              data-testid="admin-status-apply"
              disabled={self || busy || !why.trim() || status === m.account_status || m.account_status === "disabled"}
              title={self ? "You cannot change your own access." : m.account_status === "disabled" ? "A closed account stays closed." : ""}
              onClick={() => act(async () => {
                if (!isAccountStatus(status)) throw new Error(`Unknown account status ${status}.`);
                const r = await adminApi.setStatus(m.user_id, status, why.trim());
                return `Account of ${m.actor_id}: ${r.previous_status} → ${r.status}; ${r.revoked_sessions} session(s) revoked.${there(r.sign_in)}`;
              })}
            >
              Apply
            </button>
          </span>
        )}
      </td>
      <td>
        {m.active ? (
          <button
            type="button"
            className="btn btn-sm btn-danger"
            data-testid="admin-remove"
            disabled={locked}
            title={lockReason}
            onClick={() => act(async () => {
              const r = await adminApi.remove(m.membership_id);
              return `Membership of ${m.actor_id} removed; ${r.revoked_sessions ?? 0} session(s) revoked.${there(r.sign_in)}`;
            })}
          >
            Remove
          </button>
        ) : (
          <span className="muted">Removed {when(m.revoked_at)} by {m.revoked_by ?? "—"}</span>
        )}
      </td>
    </tr>
  );
}

function GrantForm({ can, assignable, busy, act }: { can: boolean; assignable: string[]; busy: boolean; act: (fn: () => Promise<string>) => void }) {
  const id = useId();
  const [subject, setSubject] = useState("");
  const [actor, setActor] = useState("");
  const [brand, setBrand] = useState("");
  const [roles, setRoles] = useState<string[]>([]);
  const off = !can || busy;
  const actorOk = /^[A-Za-z0-9_.:-]{1,128}$/.test(actor);
  const client = roles.includes("client_viewer");
  const missing = [subject.trim() ? null : "the identifier", actorOk ? null : actor ? "a name of letters and numbers" : "the name", roles.length ? null : "at least one role"].filter(Boolean);
  return (
    <form
      className="card-body stack"
      style={{ borderTop: "1px solid var(--border)", paddingTop: 16 }}
      data-testid="admin-grant-form"
      onSubmit={(e) => {
        e.preventDefault();
        act(async () => {
          const r = await adminApi.grant({ subject: subject.trim(), actor_id: actor, brand_id: brand.trim() || null, roles, kind: client ? "client" : "internal" });
          return `${r.actor_id} has access now: ${rolesText(r.roles)}.${there(r.sign_in)}`;
        });
      }}
    >
      <h3 style={{ margin: 0 }}>Give a person access</h3>
      <p className="small muted" data-testid="admin-grant-hint">For somebody the sign-in service knows already. Everybody else is invited under Brand &amp; account, Team. For chosen brands, single pages or an end date use <Link href="/workspace?tab=team">the team list</Link>: there each person has the button “Access”.</p>
      <div className="form-grid">
        <Field id={`${id}-s`} label="Identifier from the sign-in service"><input id={`${id}-s`} className="input" data-testid="admin-grant-subject" value={subject} disabled={off} onChange={(e) => setSubject(e.target.value)} maxLength={255} /></Field>
        <Field id={`${id}-a`} label="Name in the records" hint="Letters, numbers and . _ : - only."><input id={`${id}-a`} className="input" data-testid="admin-grant-actor" value={actor} disabled={off} onChange={(e) => setActor(e.target.value)} maxLength={128} /></Field>
        <Field id={`${id}-b`} label="Only this brand" hint="Leave it empty for every brand."><input id={`${id}-b`} className="input" data-testid="admin-grant-brand" value={brand} disabled={off} onChange={(e) => setBrand(e.target.value)} maxLength={128} /></Field>
      </div>
      <div className="field" role="group" aria-labelledby={`${id}-r`}>
        <span id={`${id}-r`} className="field-label">Roles</span>
        <RolePicker roles={assignable} value={roles} onChange={setRoles} disabled={off} testId="admin-grant-roles" />
      </div>
      <div className="btn-row" style={{ alignItems: "center" }}>
        <button type="submit" className="btn btn-primary" data-testid="admin-grant-submit" disabled={off || missing.length > 0}>
          Give access
        </button>
        {can && missing.length > 0 ? <span className="small muted" data-testid="admin-grant-missing">Still needed: {missing.join(", ")}.</span> : null}
      </div>
    </form>
  );
}

function SessionsCard({ offline, can, reason }: { offline: boolean; can: boolean; reason: string }) {
  const list = useConnected(offline || !can, useCallback(() => adminApi.sessions(), []));
  const [msg, setMsg] = useState<{ tone: "ok" | "bad"; text: string } | null>(null);
  async function act(fn: () => Promise<number>, what: string) {
    setMsg(null);
    try {
      setMsg({ tone: "ok", text: `${what}: ${await fn()} session(s) revoked.` });
      list.refresh();
    } catch (e) {
      setMsg({ tone: "bad", text: errText(e) });
    }
  }
  const items = list.state.data?.items ?? [];
  return (
    <section className="card" data-testid="admin-sessions">
      <div className="card-head">
        <h2>Who is signed in now</h2>
      </div>
      {!can && <div className="card-body"><Notice tone="warn">{reason}</Notice></div>}
      {msg && (
        <div className="card-body">
          <Notice tone={msg.tone}>
            <span data-testid="admin-session-result">{msg.text}</span>
          </Notice>
        </div>
      )}
      {can ? <NotThere list={list} what="Who is signed in" testId="admin-sessions-error" /> : null}
      {can && list.state.status === "ok" && items.length === 0 && <EmptyState title="Nobody is signed in" />}
      {can && items.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Person</th>
                <th>Roles</th>
                <th>Second step</th>
                <th>Last seen</th>
                <th>Expires</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {items.map((s) => (
                <tr key={s.session_id} data-testid="admin-session-row" data-actor={s.actor_id}>
                  <td>
                    {s.actor_id} <span className="muted">{s.brand_id ?? "every brand"}</span>
                  </td>
                  <td>{rolesText(s.roles)}</td>
                  <td>{s.mfa ? "Yes" : "No"}</td>
                  <td>{when(s.last_seen_at)}</td>
                  <td>{when(s.absolute_expires_at)}</td>
                  <td className="row">
                    <button type="button" className="btn btn-sm" data-testid="admin-revoke-session" onClick={() => act(async () => (await adminApi.revokeSession(s.session_id)).revoked_sessions, `Session of ${s.actor_id}`)}>
                      Sign out
                    </button>
                    <button type="button" className="btn btn-sm btn-danger" data-testid="admin-revoke-actor" onClick={() => act(async () => (await adminApi.revokeActor(s.actor_id)).revoked_sessions, `All sessions of ${s.actor_id}`)}>
                      Sign out everywhere
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function DenialsCard({ offline, can, reason }: { offline: boolean; can: boolean; reason: string }) {
  const list = useConnected(offline || !can, useCallback(() => adminApi.denials(), []));
  const items = list.state.data?.items ?? [];
  return (
    <section className="card" data-testid="admin-denials">
      <div className="card-head">
        <h2>Refused sign-ins</h2>
      </div>
      <p className="card-body muted" style={{ margin: 0 }}>From the protected record of your organization: when and why. Who it was stays hidden behind a code.</p>
      {!can && <div className="card-body"><Notice tone="warn">{reason}</Notice></div>}
      {can ? <NotThere list={list} what="The list of refused sign-ins" testId="admin-denials-error" /> : null}
      {can && list.state.status === "ok" && items.length === 0 && <EmptyState title="No sign-in was refused" />}
      {can && items.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>When</th>
                <th>Reason</th>
                <th>Code of the person</th>
                <th>Requested brand</th>
              </tr>
            </thead>
            <tbody>
              {items.map((d) => (
                <tr key={d.chain_index} data-testid="admin-denial-row" data-reason={d.reason ?? ""}>
                  <td>{when(d.recorded_at)}</td>
                  <td>
                    <code>{d.reason ?? "—"}</code>
                  </td>
                  <td>
                    <code>{d.subject_hash ?? "—"}</code>
                  </td>
                  <td>{d.brand_id ?? "every brand"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

const ACCOUNT_STATUSES = ["active", "suspended", "disabled"] as const;
function isAccountStatus(s: string): s is (typeof ACCOUNT_STATUSES)[number] {
  return (ACCOUNT_STATUSES as readonly string[]).includes(s);
}
