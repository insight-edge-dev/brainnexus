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
import { useConsoleResource } from "../../lib/use-workflow";
import { MOCK_AUTH_STATUS, MOCK_CONTEXT } from "../../mock/session";
import { SyntheticLabel } from "../SyntheticLabel";
import { DevPrincipalSwitch } from "../DevPrincipalSwitch";
import { Icon } from "../ui/Icon";
import { EmptyState, Notice, PageHeader } from "../ui/primitives";
import { ResourceGate, SectionState } from "../ui/resource";
import { OfflineSampleNotice } from "../ui/workflow";

const STATUS_CONTRACT = "GET /auth/v1/status → {oidc, reason, login_available, rp_logout_available, session_cookie, dev_tokens_allowed}";
const SESSION_CONTRACT = "GET /auth/v1/session → SessionView (401 when signed out)";
const STATUS_SAMPLE: Optional<AuthStatus> = { available: true, data: MOCK_AUTH_STATUS };
const SESSION_SAMPLE: SessionResult & { synthetic: true } = { state: "SIGNED_OUT", reason: "Offline Demo Mode: no session (sample)", synthetic: true };
/** Shown while the backend reports no usable identity provider (login_available false or status unknown). */
export const LOGIN_BUILD_NOTE =
  "Sign-in cannot complete in this build until the backend reports an identity provider CONFIGURED with login available; the callback refuses otherwise.";

const MFA_TEXT: Record<MfaState, string> = {
  VERIFIED: "Verified for this session",
  NOT_VERIFIED: "Not verified: approver actions require multi-factor authentication",
  UNKNOWN: "Not reported by this backend build",
};

function SignedIn({ r }: { r: SessionResult }) {
  if (r.state !== "SIGNED_IN") {
    return (
      <p data-testid="auth-session" data-state={r.state}>
        <strong>{r.state === "SIGNED_OUT" ? "Signed out" : "Session API unavailable"}</strong> · {r.reason}
      </p>
    );
  }
  const s = r.session;
  return (
    <dl className="kv" data-testid="auth-session" data-state="SIGNED_IN" data-mfa={s.mfa}>
      {s.user && (
        <>
          <dt>Signed-in user</dt>
          <dd data-testid="auth-user">
            <code>{s.user.user_id}</code>
            {s.user.issuer ? <span className="muted"> · issuer {s.user.issuer}</span> : null}
          </dd>
        </>
      )}
      <dt>Actor</dt>
      <dd>
        <code>{s.actor_id}</code> ({s.human ? "human" : "service"}, {s.audience})
      </dd>
      <dt>Roles (display only)</dt>
      <dd>{s.roles.length ? s.roles.join(", ") : "None"}</dd>
      <dt>Scope</dt>
      <dd>
        <code>{s.scope.tenant_id}</code> / {s.scope.brand_id ?? "all brands"} / {s.scope.property_id ?? "all properties"}
      </dd>
      <dt>Method</dt>
      <dd>{s.auth_method}</dd>
      <dt>Multi-factor authentication</dt>
      <dd data-testid="auth-mfa" data-state={s.mfa}>
        <span className={`badge ${s.mfa === "VERIFIED" ? "badge-ok" : "badge-warn"}`}>{s.mfa}</span> {MFA_TEXT[s.mfa]}
        {s.amr.length ? ` · methods: ${s.amr.join(", ")}` : ""}
        {s.acr ? ` · assurance ${s.acr}` : ""}
      </dd>
      <dt>Roles needing MFA</dt>
      <dd data-testid="auth-mfa-required">
        {s.mfa_required_roles.length ? s.mfa_required_roles.join(", ") : "None reported"}
        {mfaRequiredHeld(s).length > 0 && s.mfa !== "VERIFIED" ? <strong> · you hold {mfaRequiredHeld(s).join(", ")}: sign in with MFA to use them</strong> : null}
      </dd>
      <dt>Expires</dt>
      <dd data-testid="auth-expiry">
        idle in {formatRemaining(s.idle_expires_in_s)} · absolute in {formatRemaining(s.absolute_expires_in_s)} (enforced by the backend)
      </dd>
      <dt>Tenant memberships</dt>
      <dd>
        {s.memberships === null ? (
          <span className="muted">Not reported by this backend build</span>
        ) : s.memberships.length === 0 ? (
          "None"
        ) : (
          <ul style={{ margin: 0, paddingLeft: "1.1rem" }} data-testid="auth-memberships">
            {s.memberships.map((m, i) => (
              <li key={`${m.tenant_id}-${m.brand_id ?? ""}-${i}`} data-testid="auth-membership">
                <code>{m.tenant_id}</code>
                {m.brand_id ? (
                  <>
                    {" "}/ <code>{m.brand_id}</code>
                  </>
                ) : null}{" "}
                · {m.roles.length ? m.roles.join(", ") : "no roles"}
                {` · ${m.kind}`}
                {m.current ? " · current" : ""}
              </li>
            ))}
          </ul>
        )}
      </dd>
    </dl>
  );
}

function AuthPanel({ offline, tenantId, brandId }: { offline: boolean; tenantId: string | null; brandId: string | null }) {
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
  // the backend's (GET /sandbox/v1/portal/me operator_tenant_id); the backend still decides the membership and roles.
  const operatorTenant = shell.portal.status === "ok" ? shell.portal.data?.operator_tenant_id || null : null;
  const platformLoginAvailable = !offline && !!st?.available && st.data.login_available === true && !!operatorTenant;
  async function signIn(scope?: { tenant: string; brand: string | null }) {
    const tenant = scope ? scope.tenant : client.trim();
    if (!tenant) return;
    askedFor(tenant, scope ? scope.brand : brand.trim() || null);
    setBusy(true);
    setError(null);
    try {
      const r = await authApi.login({ redirect_uri: `${window.location.origin}/auth/callback`, tenant_id: tenant, brand_id: scope ? scope.brand : brand.trim() || null });
      const url = safeIdpUrl(r.authorization_url);
      if (!url) throw new Error("The backend returned an identity provider URL that is neither https nor a loopback development IdP; not navigating.");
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
      setNote("Session cookie rotated: the previous cookie no longer works; the deadline is unchanged.");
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
            Sign-in <SyntheticLabel />
          </h2>
          <p>Identity provider status and the browser session (an opaque HttpOnly cookie the page cannot read).</p>
        </div>
      </div>
      <div className="card-body stack">
        <SectionState state={status.state} retry={status.retry} what="Auth status" contract={STATUS_CONTRACT} testId="auth-status-state">
          {(a) => (
            <dl className="kv" data-testid="auth-status" data-oidc={a.oidc}>
              <dt>External identity provider</dt>
              <dd>
                <span className={`badge ${a.oidc === "CONFIGURED" ? "badge-ok" : "badge-warn"}`} data-testid="session-idp" data-state={a.oidc}>
                  {a.oidc}
                </span>{" "}
                {a.oidc === "PENDING" ? <span data-testid="auth-pending-text">{IDP_PENDING_TEXT}.</span> : null}
              </dd>
              <dt>Login available</dt>
              <dd data-testid="auth-login-available">{a.login_available ? "Yes" : "No"}</dd>
              <dt>Sandbox dev tokens</dt>
              <dd>{a.dev_tokens_allowed ? "Allowed in this environment (server-side only)" : "Not allowed"}</dd>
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
          <div className="grid-2" data-testid="auth-client">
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
            <Icon name="user" size={14} /> Sign in with identity provider
          </button>
          <button
            type="button"
            className="btn"
            disabled={busy || !platformLoginAvailable || signedIn}
            onClick={() => operatorTenant && signIn({ tenant: operatorTenant, brand: null })}
            data-testid="auth-sign-in-platform"
            data-tenant={operatorTenant ?? ""}
            title={platformLoginAvailable ? `Tenant-wide sign-in to the platform operator tenant ${operatorTenant}` : IDP_PENDING_TEXT}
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
            Rotate session
          </button>
        </div>
        {note && <Notice tone="ok">{note}</Notice>}
        {error && <Notice tone="bad">{error}</Notice>}
        <Notice tone="info" icon="lock">
          There is no sign-in bypass, role switch, impersonation or token entry in this console. Roles shown here are display only; the backend decides every authorization.
        </Notice>
        <p className="muted small">Contract: {SESSION_CONTRACT}.</p>
      </div>
    </section>
  );
}

function Header() {
  return (
    <PageHeader
      eyebrow="Administration · Access"
      title="Session & Sign-in"
      subtitle="Who this console acts as, with which roles and tenant/brand scopes, as the backend resolves the principal. Authorization is always decided by deterministic backend code."
    />
  );
}

export function SessionView({ mode }: { mode: ApiMode }) {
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
          <AuthPanel offline={offline} tenantId={null} brandId={null} />
        </div>
      </>
    );
  }
  return (
    <ResourceGate resources={[ctx]} header={<Header />} loadingLabel="Loading the current principal…" rows={1}>
      {() => {
        const c = ctx.state.data as ContextResponse;
        return (
          <>
            <Header />
            <div className="stack" data-testid="session">
              {offline && <OfflineSampleNotice what="principal values" />}
              <DevPrincipalSwitch mode={mode} />
              <section className="card" data-testid="session-principal" data-actor={c.actor_id}>
                <div className="card-head">
                  <div>
                    <h2>
                      Current principal <SyntheticLabel />
                    </h2>
                    <p>As returned by GET /sandbox/v1/context.</p>
                  </div>
                </div>
                <div className="card-body stack">
                  <dl className="kv">
                    <dt>Actor</dt>
                    <dd>
                      <code data-testid="session-actor">{c.actor_id}</code>
                    </dd>
                    <dt>Roles</dt>
                    <dd data-testid="session-roles">{c.roles.length ? c.roles.join(", ") : "None"}</dd>
                  </dl>
                  {c.scopes.length === 0 ? (
                    <EmptyState icon="lock" title="No scope granted" testId="session-no-scope">
                      The backend resolved no tenant or brand scope for this principal; every scoped request is refused.
                    </EmptyState>
                  ) : (
                    <div className="table-wrap">
                      <table data-testid="session-scopes">
                        <caption>Granted scopes</caption>
                        <thead>
                          <tr>
                            <th scope="col">Tenant</th>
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
                              <td>{s.brand_id ? <code>{s.brand_id}</code> : "All brands in tenant"}</td>
                              <td>{s.property_id ? <code>{s.property_id}</code> : "All properties"}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              </section>
              <AuthPanel offline={offline} tenantId={c.scopes[0]?.tenant_id ?? null} brandId={c.scopes[0]?.brand_id ?? null} />
              <p className="muted">
                <Icon name="info" size={13} /> Synthetic sandbox principal: never evidence of a real user, approval or consent.
              </p>
            </div>
          </>
        );
      }}
    </ResourceGate>
  );
}
