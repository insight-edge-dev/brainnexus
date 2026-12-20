"use client";

/**
 * /session: sign-in status and the current principal, read-only (GET /sandbox/v1/context).
 *
 * In this sandbox build the BFF authenticates to the backend with a server-only dev token; the browser never sees or
 * enters a token. External identity provider (IdP) sign-in is PENDING owner activation. This page deliberately has
 * no sign-in bypass, role switcher, impersonation or token-entry control.
 */
import type { ApiMode } from "../../lib/mode";
import type { ContextResponse } from "../../contracts/generated";
import { sandboxApi } from "../../lib/sandbox-client";
import { useConsoleResource } from "../../lib/use-workflow";
import { MOCK_CONTEXT } from "../../mock/session";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, Notice, PageHeader } from "../ui/primitives";
import { ApiUnavailable, ResourceGate } from "../ui/resource";
import { OfflineSampleNotice } from "../ui/workflow";

export const SESSION_CONTRACT = "GET /sandbox/v1/auth/session → {actor_id, auth_method, idp_status, issued_at, expires_at, synthetic}";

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
  return (
    <ResourceGate resources={[ctx]} header={<Header />} loadingLabel="Loading the current principal…" rows={1}>
      {() => {
        const c = ctx.state.data as ContextResponse;
        return (
          <>
            <Header />
            <div className="stack" data-testid="session">
              {offline && <OfflineSampleNotice what="principal values" />}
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
              <section className="card" data-testid="session-auth">
                <div className="card-head">
                  <div>
                    <h2>Sign-in method</h2>
                    <p>How this console authenticates in the current build.</p>
                  </div>
                </div>
                <div className="card-body stack">
                  <dl className="kv">
                    <dt>Sandbox backend access</dt>
                    <dd data-testid="session-method">
                      {offline ? "None (Offline Demo Mode makes no backend call)" : "Server-only sandbox dev token held by the frontend server (never sent to the browser)"}
                    </dd>
                    <dt>External identity provider</dt>
                    <dd>
                      <span className="badge badge-warn" data-testid="session-idp" data-state="PENDING">
                        PENDING
                      </span>{" "}
                      Activation needs an owner decision and the identity lane; no IdP is configured or called.
                    </dd>
                  </dl>
                  <Notice tone="info" icon="lock">
                    There is no sign-in bypass, role switch, impersonation or token entry in this console. Roles and scopes change only on the backend.
                  </Notice>
                  <ApiUnavailable what="Session details (method, issue and expiry time)" reason="the base contract exposes the principal only" contract={SESSION_CONTRACT} testId="session-unavailable" />
                </div>
              </section>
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
