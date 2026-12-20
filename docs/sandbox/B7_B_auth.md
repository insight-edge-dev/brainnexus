# B7 lane B — authentication end to end (vendor-neutral OIDC; sandbox, pre-T00)

Status: IMPLEMENTED + TESTED against a local loopback test IdP only. **External IdP activation: PENDING** (owner
decision: vendor, issuer, client). No real IdP was contacted; no secret was created or read.

## What
| Piece | File |
|---|---|
| `CryptographySignatureVerifier` (RS256/384/512, PS256/384/512, ES256/384/512 via pinned `cryptography==51.0.0`); default verifier; `UnavailableSignatureVerifier` only if the import fails | `core/oidc.py` |
| Issuer-origin HTTP via `httpx` (no redirects, `trust_env=False`, timeouts, 64 KiB cap): `fetch_discovery` (issuer must match exactly; endpoints same origin; PKCE S256), `RemoteJwks` (cache `BN_OIDC_JWKS_CACHE_S`, refresh on unknown `kid` at most every 30 s, failed refresh keeps old keys, private members dropped), `HttpxTokenExchanger` (auth code + PKCE; public client, or confidential via `BN_OIDC_CLIENT_SECRET_REF` = *name* of an env var, sent as `client_secret_basic`, never logged/echoed) | `core/oidc.py` |
| `MfaPolicy`: privileged roles (default `sandbox_approver`, `approver`, `billing_approver`, `account_owner`) survive only with `acr` ∈ `BN_OIDC_MFA_ACR_VALUES` or an `amr` ∈ `BN_OIDC_MFA_AMR_VALUES` (default `["mfa"]`, RFC 8176); otherwise stripped | `core/oidc.py` |
| Migration `0013_identity`: `users`, `tenant_memberships`, `auth_sessions`, `auth_session_lookup(digest)` | `migrations/versions/0013_identity.py` |
| `DbMembershipStore` (tenant-scoped lookup, `grant`, `revoke`, `record_login`), `DbSessionStore` (create/validate/rotate/revoke/revoke_session/revoke_actor/active_count/memberships_view; audit) | `core/identity_store.py` |
| `install_auth(app, sandbox)` (router + cookie middleware + runtime), `session_principal` hook, `RefuseBearerAuthenticator`, `/auth/v1/session/rotate`, `logout?everywhere=true`, richer `SessionView` | `sandbox/auth_router.py` |
| Hook call (marked block) in `SandboxService.principal`; marked lines in `create_app` | `sandbox/service.py`, `app.py` |

Principal resolution (`SandboxService.principal`, all ~99 call sites unchanged):
- development/test: `Authorization: Bearer <dev token>` → unchanged dev-token path (all existing tests). No header +
  `__Host-bn_session` cookie → DB session → Principal. Neither → 401.
- staging/production: any bearer token → 401; cookie only. `create_app` never builds `DevTokenAuthenticator` there
  (`RefuseBearerAuthenticator`); the auth router still refuses to start without an IdP (`IDP_DECISION_PENDING`).
- Roles = config role map(claims) ∩ server-side membership roles, client rows ⇒ `client_viewer` only, minus
  privileged roles without MFA. Claims never grant tenant/brand/role (tested).
- Cookie-authenticated unsafe methods need an `Origin` in `BN_AUTH_ALLOWED_ORIGINS` (default: origins of the redirect
  allowlist) → else 403 `CSRF_ORIGIN_DENIED` (on top of SameSite=Lax). Approver separation (`SELF_APPROVAL`) and
  `require_role` stay server-side and unchanged.

Sessions: 256-bit opaque token, SHA-256 digest stored only; idle `BN_AUTH_SESSION_IDLE_S` (900) / absolute
`BN_AUTH_SESSION_ABSOLUTE_S` (28800), caps 1 h / 24 h; each request re-checks revocation, both deadlines, membership
active and user not disabled (expiry/loss revokes the row). Re-login revokes the previous cookie (fixation). Rotation
keeps `session_id` and the absolute deadline, links `rotated_from`, kills the old token. Login/logout/rotate/revoke/
expiry are appended to the HMAC-chained `audit_log` in the same transaction (no audit key ⇒ no session).

Requirement IDs: R16-02 (self-approval; unchanged enforcement). W19 gate "clients only permitted brand views; no
browser-only security". No docs/h0 requirement names an IdP; no IDs invented.

## Config (environment only; nothing hardcoded)
Existing `BN_OIDC_*` keys plus: `BN_OIDC_JWKS_URI`, `BN_OIDC_DISCOVERY` (`true` fills unset endpoints from
discovery), `BN_OIDC_HTTP_TIMEOUT_S` (5, 0.5–30), `BN_OIDC_JWKS_CACHE_S` (300), `BN_OIDC_MFA_PRIVILEGED_ROLES`,
`BN_OIDC_MFA_ACR_VALUES`, `BN_OIDC_MFA_AMR_VALUES`, `BN_AUTH_SESSION_IDLE_S`, `BN_AUTH_SESSION_ABSOLUTE_S`,
`BN_AUTH_ALLOWED_ORIGINS`. Token endpoint and JWKS URI must be on the issuer's origin. `http://` loopback only in
development/test. Redirect allowlist should include the frontend `/auth/callback` (exact match).

## UI contract for lane G
- Cookie `__Host-bn_session`: Secure, HttpOnly, SameSite=Lax, Path=/, no Domain. JS never sees a token. Send
  `credentials: "include"`; unsafe requests from the browser carry `Origin` automatically (same-origin fetch).
- `GET /auth/v1/status` → unchanged shape (`oidc`, `reason`, `login_available`, `rp_logout_available`,
  `session_cookie`, `dev_tokens_allowed`).
- `POST /auth/v1/login {redirect_uri, tenant_id, brand_id?, property_id?}` → `{authorization_url, state,
  expires_in_s}`; navigate to `authorization_url`.
- `/auth/callback` page: `POST /auth/v1/callback {state, code, redirect_uri}` → `SessionView` + Set-Cookie.
  401 `BAD_STATE|BAD_NONCE|BAD_SIGNATURE|TOKEN_EXCHANGE_FAILED|…`, 403 `NO_MEMBERSHIP|NO_ROLES`, 503
  `IDP_DECISION_PENDING`.
- `GET /auth/v1/session` → `SessionView`:
  `{session_id, actor_id, roles[], scope{tenant_id,brand_id,property_id}, audience:"internal"|"client", human,
  auth_method:"oidc"|"dev_token", idle_expires_in_s, absolute_expires_in_s, mfa: bool, acr: str|null, amr: str[],
  user: {user_id, issuer}|null, memberships: [{tenant_id, brand_id, property_id, roles[], kind, current}],
  mfa_required_roles: str[]}`. `mfa_required_roles` non-empty ⇒ show "Sign in again with MFA to act as approver".
  401 ⇒ go to sign-in. Roles are display only; the server decides.
- `POST /auth/v1/session/rotate` → `SessionView` + new cookie (needs allowlisted Origin).
- `POST /auth/v1/logout[?everywhere=true]` → `{revoked, logout_url, revoked_sessions}`; if `logout_url` set,
  navigate to it.
- `/sandbox/v1/*` works with the cookie alone (no Authorization header) once signed in.
- Nav entries wanted: none.

## Proposed ADR text (not applied to DECISIONS.md)
"ADR-XXXX Identity storage and pre-tenant session lookup. Users are keyed by (issuer, subject), never email.
Tenant memberships are the only source of tenant/brand/property scope and maximum roles; IdP claims map to roles
via configuration and are intersected with the membership. Sessions are server-side rows holding only a SHA-256
token digest. Because a request carries only the cookie, the tenant is resolved by `auth_session_lookup(digest)`,
a SECURITY DEFINER function owned by the (NOBYPASSRLS) owner role with `search_path = pg_catalog, public,
pg_temp`, returning only (session_row_id, tenant_id) for a non-revoked row with exactly that digest; it satisfies
an owner-only SELECT policy through a transaction-local `app.session_digest`. The application role cannot read
sessions by digest directly; every further statement runs under the tenant RLS predicate. Privileged roles require
MFA evidence (acr/amr from configuration). Staging/production authenticate by session cookie only."

## Optional Keycloak dev profile (documentation only — not pulled, not run)
```yaml
# infra/compose/keycloak.dev.yml (proposal; pick and pin an image digest at adoption)
services:
  keycloak:
    image: quay.io/keycloak/keycloak:<pinned-tag>@sha256:<digest>
    command: ["start-dev", "--http-port=8180"]
    environment:
      KC_BOOTSTRAP_ADMIN_USERNAME: ${BN_KC_ADMIN_USER:?set in .env}
      KC_BOOTSTRAP_ADMIN_PASSWORD: ${BN_KC_ADMIN_PASSWORD:?set in .env}
    ports: ["127.0.0.1:8180:8180"]
# Then: BN_OIDC_ISSUER=http://127.0.0.1:8180/realms/<realm>  BN_OIDC_DISCOVERY=true  BN_OIDC_CLIENT_ID=<client>
#       BN_OIDC_ROLE_CLAIM=groups (group mapper)  BN_OIDC_REDIRECT_ALLOWLIST=["http://127.0.0.1:3100/auth/callback"]
#       (http loopback is accepted in development only; the __Host- cookie still needs https at the browser)
```

## Tests
DB-free: `test_b7b_auth_crypto.py` 26; existing `test_auth_oidc_tokens.py`/`_login.py`/`_router.py` 106.
Throwaway DB: `test_b7b_auth_store.py` 10, `test_b7b_auth_e2e.py` 6 (loopback IdP demonstration).
Expected-value updates in `test_auth_oidc_login.py`: approver logins pass `amr=["mfa"]`; the deployed default
verifier test now asserts `CryptographySignatureVerifier` (was the fail-closed stub).

## Not done / pending
- IdP vendor, issuer, client id(s), role claim and maps, MFA acr/amr values: owner decisions (defaults above).
- Membership administration API/UI (only `DbMembershipStore.grant` server-side); an admin role for revoking other
  users' sessions is not defined (store methods exist; only self "logout everywhere" is exposed).
- `login_denied` audit (denials return 401/403 but are not chained); `/v501/tasks` still uses the bearer
  authenticator (refuses all in staging/production).
- `create_app` under staging settings is not exercised end to end (needs deployed DB settings); the hook and
  `RefuseBearerAuthenticator` are unit-tested.

## Rollback
Revert the lane commits. `alembic downgrade 0012_memory_embeddings` drops the three tables and the function
(identity data only; never run against `bn_sandbox_dev` without a backup).
