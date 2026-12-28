"use client";

/**
 * /session: sign-in status and the current principal, read-only (GET /sandbox/v1/context).
 *
 * In this sandbox build the BFF authenticates /sandbox/* calls with a server-only dev token; the browser never sees or
 * enters a token. Lane E auth (/auth/v1 via the /api/auth BFF): GET status (IdP CONFIGURED|PENDING), GET session
 * (401 = signed out; HttpOnly cookie, JS never reads it), POST login (only when the backend says login_available),
 * POST logout. Roles are display only. This page has no sign-in bypass, role switch, impersonation or token entry.
 */
import { useEffect, useState } from "react";
import { formatRemaining, mfaRequiredHeld, type MfaState } from "../../lib/session-reader";
import { CLIENT_ID, askedFor, rememberNext } from "../../lib/sign-in-link";
import { useShellStatus } from "../shell/ShellStatus";
import type { ApiMode } from "../../lib/mode";
import type { AuthStatus } from "../../contracts/generated";
import { IDP_PENDING_TEXT, authApi, safeIdpUrl, type SessionResult } from "../../lib/auth-client";
import type { Optional } from "../../lib/optional";
import { errText } from "../forms/shared";
import type { ContextResponse } from "../../contracts/generated";
import { sandboxApi } from "../../lib/sandbox-client";
import { humanize } from "../../lib/format";
import { rolesText } from "../../lib/role-names";
import { useConsoleResource } from "../../lib/use-workflow";
import { MOCK_AUTH_STATUS, MOCK_CONTEXT } from "../../mock/session";
import { DevPrincipalSwitch } from "../DevPrincipalSwitch";
import { OwnProfile } from "../m45/OwnProfile";
import { Icon } from "../ui/Icon";
import { EmptyState, Notice, PageHeader } from "../ui/primitives";
import { ResourceGate, SectionState } from "../ui/resource";
import { OfflineSampleNotice } from "../ui/workflow";

const STATUS_CONTRACT = "GET /auth/v1/status → {oidc, reason, login_available, rp_logout_available, session_cookie, dev_tokens_allowed}";
const STATUS_SAMPLE: Optional<AuthStatus> = { available: true, data: MOCK_AUTH_STATUS };
const SESSION_SAMPLE: SessionResult & { synthetic: true } = { state: "SIGNED_OUT", reason: "Offline Demo Mode: no session (sample)", synthetic: true };
/** Shown while the backend reports no usable identity provider (login_available false or status unknown). */
export const LOGIN_BUILD_NOTE =
  "Sign-in is not possible until a sign-in service is set up.";

const MFA_TEXT: Record<MfaState, string> = {
  VERIFIED: "Done for this session",
  NOT_VERIFIED: "Not done: decisions on approvals need it",
  UNKNOWN: "Not reported",
};

function SignedIn({ r }: { r: SessionResult }) {
  if (r.state !== "SIGNED_IN") {
    return (
      <p data-testid="auth-session" data-state={r.state}>
        <strong>{r.state === "SIGNED_OUT" ? "Signed out" : "Whether you are signed in is not known"}</strong> · {r.reason}
      </p>
    );
  }
  const s = r.session;
  return (
    <div className="stack" data-testid="auth-session" data-state="SIGNED_IN" data-mfa={s.mfa}>
      <dl className="kv">
        <dt>Second step at sign-in</dt>
        <dd data-testid="auth-mfa" data-state={s.mfa}>
          <span className={`badge ${s.mfa === "VERIFIED" ? "badge-ok" : "badge-warn"}`}>{humanize(s.mfa)}</span> {MFA_TEXT[s.mfa]}
        </dd>
        <dt>Needed for</dt>
        <dd data-testid="auth-mfa-required">
          {s.mfa_required_roles.length ? rolesText(s.mfa_required_roles) : "no role"}
          {mfaRequiredHeld(s).length > 0 && s.mfa !== "VERIFIED" ? <strong> · you have {rolesText(mfaRequiredHeld(s))}: sign in with the second step to use it</strong> : null}
        </dd>
        <dt>You stay signed in</dt>
        <dd data-testid="auth-expiry">
          {formatRemaining(s.idle_expires_in_s)} without doing anything, and {formatRemaining(s.absolute_expires_in_s)} at most
        </dd>
        <dt>You belong to</dt>
        <dd>
          {s.memberships === null ? (
            <span className="muted">Not reported</span>
          ) : s.memberships.length === 0 ? (
            "None"
          ) : (
            <ul style={{ margin: 0, paddingLeft: "1.1rem" }} data-testid="auth-memberships">
              {s.memberships.map((m, i) => (
                <li key={`${m.tenant_id}-${m.brand_id ?? ""}-${i}`} data-testid="auth-membership">
                  {m.tenant_id}
                  {m.brand_id ? ` / ${m.brand_id}` : ""} · {m.roles.length ? rolesText(m.roles) : "no roles"}
                  {m.current ? " · this one" : ""}
                </li>
              ))}
            </ul>
          )}
        </dd>
      </dl>
      <details className="support small">
        <summary>Details for support</summary>
        <dl className="kv">
          {s.user && (
            <>
              <dt>Account</dt>
              <dd data-testid="auth-user">
                <code>{s.user.user_id}</code>
                {s.user.issuer ? ` · ${s.user.issuer}` : ""}
              </dd>
            </>
          )}
          <dt>Name in the records</dt>
          <dd>
            <code>{s.actor_id}</code> ({s.human ? "person" : "service"}, {s.audience})
          </dd>
          <dt>Works for</dt>
          <dd>
            <code>{s.scope.tenant_id}</code> / {s.scope.brand_id ?? "all brands"} / {s.scope.property_id ?? "all properties"}
          </dd>
          <dt>Signed in with</dt>
          <dd>
            {s.auth_method}
            {s.amr.length ? ` · ${s.amr.join(", ")}` : ""}
            {s.acr ? ` · ${s.acr}` : ""}
          </dd>
        </dl>
      </details>
    </div>
  );
}

function AuthPanel({ offline, operator, tenantId, brandId }: { offline: boolean; operator: string; tenantId: string | null; brandId: string | null }) {
  const status = useConsoleResource<Optional<AuthStatus>>(offline ? "offline-demo" : "connected-sandbox", authApi.status, STATUS_SAMPLE);
  const session = useConsoleResource<SessionResult>(offline ? "offline-demo" : "connected-sandbox", authApi.session, SESSION_SAMPLE);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const shell = useShellStatus();
  const st = status.state.data;
  const [client, setClient] = useState(tenantId ?? "");
  const [brand, setBrand] = useState(brandId ?? "");
  // A link may name the client, the brand and the page to open afterwards. It only fills the form: the backend admits the
  // person to a client by their membership, and refuses everyone else.
  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    const c = q.get("client");
    if (c && CLIENT_ID.test(c)) {
      const b = q.get("brand") ?? "";
      queueMicrotask(() => {
        setClient(c);
        setBrand(CLIENT_ID.test(b) ? b : "");
      });
    }
    rememberNext(q.get("next"));
  }, []);
  const loginAvailable = !offline && !!st?.available && st.data.login_available === true;
  const signedIn = session.state.data?.state === "SIGNED_IN";
  // Mission 41 lane I: the Super Admin portal needs a tenant-wide sign-in to the platform operator tenant. The id is
  // the backend's (GET /sandbox/v1/portal/me operator_tenant_id) and, before anybody is signed in, the one of this
  // installation, as on /sign-in; the backend still decides the membership and roles.
  const operatorTenant = (shell.portal.status === "ok" && shell.portal.data?.operator_tenant_id) || operator;
  async function signIn(scope?: { tenant: string; brand: string | null }) {
    const tenant = scope ? scope.tenant : client.trim();
    if (!tenant) return;
    askedFor(tenant, scope ? scope.brand : brand.trim() || null);
    setBusy(true);
    setError(null);
    try {
      const r = await authApi.login({ redirect_uri: `${window.location.origin}/auth/callback`, tenant_id: tenant, brand_id: scope ? scope.brand : brand.trim() || null });
      const url = safeIdpUrl(r.authorization_url);
      if (!url) throw new Error("The address of the sign-in service is not a safe one and was not opened.");
      window.location.assign(url);
    } catch (e) {
      setError(errText(e));
      setBusy(false);
    }
  }
  async function rotate() {
    setBusy(true);
    setError(null);
    try {
      await authApi.rotate();
      setNote("This session was renewed. It ends at the same time as before.");
      session.refresh();
      shell.refreshAuth();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  async function signOut(everywhere = false) {
    setBusy(true);
    setError(null);
    try {
      const r = await authApi.logout(everywhere);
      const n = r.revoked_sessions ?? (r.revoked ? 1 : 0);
      setNote(r.revoked ? `Signed out: ${n} session${n === 1 ? "" : "s"} revoked.` : "No active session was found.");
      session.refresh();
      shell.refreshAuth();
      const url = safeIdpUrl(r.logout_url);
      if (url) window.location.assign(url);
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="card" data-testid="session-auth">
      <div className="card-head">
        <div>
          <h2>
            Sign-in
          </h2>
          <p>How long you stay signed in, and how to sign out here or on every device.</p>
        </div>
      </div>
      <div className="card-body stack">
        <SectionState state={status.state} retry={status.retry} what="Auth status" contract={STATUS_CONTRACT} testId="auth-status-state">
          {(a) => (
            <dl className="kv" data-testid="auth-status" data-oidc={a.oidc}>
              <dt>Sign-in service</dt>
              <dd>
                <span className={`badge ${a.oidc === "CONFIGURED" ? "badge-ok" : "badge-warn"}`} data-testid="session-idp" data-state={a.oidc}>
                  {a.oidc === "CONFIGURED" ? "Set up" : humanize(a.oidc)}
                </span>{" "}
                {a.oidc === "PENDING" ? <span data-testid="auth-pending-text">{IDP_PENDING_TEXT}.</span> : null}
              </dd>
              <dt>Sign-in possible</dt>
              <dd data-testid="auth-login-available">{a.login_available ? "Yes" : "No"}</dd>
              <dt>Development access</dt>
              <dd>{a.dev_tokens_allowed ? "Allowed on this computer" : "Not allowed"}</dd>
            </dl>
          )}
        </SectionState>
        {session.state.status === "error" && session.state.error ? (
          <Notice tone="bad">Session could not be read: {session.state.error.message} ({session.state.error.error_code}).</Notice>
        ) : session.state.data ? (
          <SignedIn r={session.state.data} />
        ) : (
          <p className="muted" role="status">Checking the session…</p>
        )}
        {!loginAvailable && !signedIn && (
          <p className="muted" data-testid="auth-build-note">
            {LOGIN_BUILD_NOTE}
          </p>
        )}
        {loginAvailable ? (
          <div className="grid grid-2" data-testid="auth-client">
            <div className="field">
              <label htmlFor="auth-client-id">Client to sign in to</label>
              <input id="auth-client-id" className="input" value={client} maxLength={128} spellCheck={false} autoComplete="off" disabled={busy || signedIn} onChange={(e) => setClient(e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="auth-brand-id">Brand (empty for owners and managers of the whole client)</label>
              <input id="auth-brand-id" className="input" value={brand} maxLength={128} spellCheck={false} autoComplete="off" disabled={busy || signedIn} onChange={(e) => setBrand(e.target.value)} />
            </div>
            {signedIn ? <span className="field-hint">Sign out first to sign in to another client.</span> : null}
          </div>
        ) : null}
        <div className="btn-row">
          <button type="button" className="btn btn-primary" disabled={busy || !loginAvailable || signedIn || !CLIENT_ID.test(client.trim())} onClick={() => signIn()} data-testid="auth-sign-in" title={loginAvailable ? "" : IDP_PENDING_TEXT}>
            <Icon name="user" size={14} /> Sign in
          </button>
          <button
            type="button"
            className="btn"
            disabled={busy || !loginAvailable || signedIn}
            onClick={() => signIn({ tenant: operatorTenant, brand: null })}
            data-testid="auth-sign-in-platform"
            data-tenant={operatorTenant}
            title={loginAvailable ? `Tenant-wide sign-in to the platform operator tenant ${operatorTenant}` : IDP_PENDING_TEXT}
          >
            <Icon name="lock" size={14} /> Sign in to the Super Admin workspace
          </button>
          <button type="button" className="btn" disabled={busy || offline || !signedIn} onClick={() => signOut(false)} data-testid="auth-sign-out">
            Sign out
          </button>
          <button type="button" className="btn" disabled={busy || offline || !signedIn} onClick={() => signOut(true)} data-testid="auth-sign-out-everywhere">
            Sign out everywhere
          </button>
          <button type="button" className="btn" disabled={busy || offline || !signedIn} onClick={rotate} data-testid="auth-rotate">
            Extend this session
          </button>
        </div>
        {note && <Notice tone="ok">{note}</Notice>}
        {error && <Notice tone="bad">{error}</Notice>}
        <Notice tone="info" icon="lock">
          Your roles are given by an administrator. They cannot be changed here.
        </Notice>
      </div>
    </section>
  );
}

function Header() {
  return (
    <PageHeader
      eyebrow="Administration"
      title="My account"
      subtitle="Who you are signed in as, what you may do, and how you signed in."
    />
  );
}

export function SessionView({ mode, operator }: { mode: ApiMode; operator: string }) {
  const offline = mode === "offline-demo";
  const ctx = useConsoleResource<ContextResponse>(mode, sandboxApi.context, MOCK_CONTEXT);
  if (ctx.state.status === "error" && ctx.state.error?.status === 401) {
    return (
      <>
        <Header />
        <div className="stack" data-testid="session" data-state="SIGNED_OUT">
          <Notice tone="info">
            You are not signed in. <a href="/sign-in">Go to the sign-in page</a>.
          </Notice>
          <AuthPanel offline={offline} operator={operator} tenantId={null} brandId={null} />
        </div>
      </>
    );
  }
  return (
    <ResourceGate resources={[ctx]} header={<Header />} loadingLabel="Loading your account…" rows={1}>
      {() => {
        const c = ctx.state.data as ContextResponse;
        return (
          <>
            <Header />
            <div className="stack" data-testid="session">
              {offline && <OfflineSampleNotice what="data of the account" />}
              <DevPrincipalSwitch mode={mode} />
              <section className="card" data-testid="session-principal" data-actor={c.actor_id}>
                <div className="card-head">
                  <div>
                    <h2>
                      Your account
                    </h2>
                    <p>Your name, what you may do, and the client and brands you work for.</p>
                  </div>
                </div>
                <div className="card-body stack">
                  {offline ? (
                    <>
                    <dl className="kv">
                      <dt>Name</dt>
                      <dd>
                        <code data-testid="session-actor">{c.actor_id}</code>
                      </dd>
                      <dt>Roles</dt>
                      <dd data-testid="session-roles">{rolesText(c.roles) || "None"}</dd>
                    </dl>
                    {c.scopes.length === 0 ? (
                      <EmptyState icon="lock" title="Nothing assigned yet" testId="session-no-scope">
                        No client and no brand belong to this account, so it cannot open anything.
                      </EmptyState>
                    ) : (
                      <div className="table-wrap">
                        <table data-testid="session-scopes">
                          <caption>What this account may see</caption>
                          <thead>
                            <tr>
                              <th scope="col">Client</th>
                              <th scope="col">Brand</th>
                              <th scope="col">Property</th>
                            </tr>
                          </thead>
                          <tbody>
                            {c.scopes.map((s, i) => (
                              <tr key={`${s.tenant_id}-${s.brand_id ?? ""}-${s.property_id ?? ""}-${i}`} data-testid="session-scope">
                                <td>
                                  <code>{s.tenant_id}</code>
                                </td>
                                <td>{s.brand_id ? <code>{s.brand_id}</code> : "All brands"}</td>
                                <td>{s.property_id ? <code>{s.property_id}</code> : "All properties"}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                    </>
                  ) : (
                    <OwnProfile roles={rolesText(c.roles)} />
                  )}
                </div>
              </section>
              <AuthPanel offline={offline} operator={operator} tenantId={c.scopes[0]?.tenant_id ?? null} brandId={c.scopes[0]?.brand_id ?? null} />
            </div>
          </>
        );
      }}
    </ResourceGate>
  );
}
