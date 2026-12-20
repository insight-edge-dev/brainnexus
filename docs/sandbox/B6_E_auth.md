# B6 lane E — OIDC/OAuth authentication foundation (sandbox, pre-T00)

Status: IMPLEMENTED + TESTED (server side, mocked IdP only). **External IdP activation: PENDING** (owner decision).
**Real token verification: BLOCKED** on one dependency (see below). Nothing here calls a network service.

## What
| File | Content |
|---|---|
| `apps/backend/src/brain_nexus/core/oidc.py` | `OidcConfig` / `load_oidc_config` (env keys `BN_OIDC_*`), `TokenValidator` (ID + access tokens), `OidcAuthenticator` (auth-code + PKCE S256 login, single-use 10-min server-side login transactions with state/nonce/verifier, exact redirect allowlist, RP-initiated logout URL), `RoleMapping`, `Membership` / `InMemoryMembershipStore`, `principal_from_claims`, `build_authenticator` |
| `apps/backend/src/brain_nexus/core/sessions.py` | `SessionStore` (256-bit opaque tokens, SHA-256 digest stored only, idle 15 min / absolute 8 h defaults, caps 1 h / 24 h, rotation keeps the absolute deadline, revoke, revoke_actor), `SessionAuthenticator` (same `authenticate(authorization)` shape as `DevTokenAuthenticator`) |
| `apps/backend/src/brain_nexus/core/authz.py` (additive block) | `CLIENT_ROLES`, `APPROVER_ROLES`, `is_client`, `require_internal`, `authorize_approval(principal, operator_id=, author_id=)` (reuses `core.separation.is_self_decision`; `SELF_APPROVAL`) |
| `apps/backend/src/brain_nexus/sandbox/auth_router.py` + one marked line in `app.py` | `/auth/v1/status|login|callback|session|logout` |

Token rules: compact JWS only (JWE refused); `alg` in configured allowlist of asymmetric algs, `none`/`HS*` refused
unconditionally and cannot be configured; `kid` required and must select exactly one configured JWK whose
`kty`/`crv`/`use`/`alg`/`key_ops` agree, RSA >= 2048 bits, private/symmetric members refused; embedded `jwk`/`jku`/
`x5u`/`x5c` and `crit` refused; duplicate JSON members refused; `iss` exact; `aud` contains the audience (`azp`
required for multi-audience); `exp`+`iat` required, `nbf` honoured; leeway <= 120 s; max age configurable;
ID-token `nonce` constant-time compare. Email / email domain is never used.

Authorization: roles = (claim values mapped via config) ∩ (server-side membership roles). A membership must exist
for the exact requested (tenant, brand, property) scope; claims such as `tenant_id`/`roles` are ignored. Client
memberships may hold only `client_viewer`; any client role strips all internal roles; client role maps may only
target client roles (config refused otherwise). Approvals: human, internal, `sandbox_approver`, and actor id
different from the item's operator and author (R16-02).

Env gating: no `BN_OIDC_ISSUER` => dev/test keep dev tokens; staging/production raise `IDP_DECISION_PENDING`
(the app refuses to start auth). A verifier flagged `test_only` is refused in staging/production. Dev tokens stay
impossible in staging/production (`DevTokenAuthenticator` + settings `FORBIDDEN_WHEN_DEPLOYED`; tested).

Requirement IDs: R16-02 (self-approval). W19 gate "clients only permitted brand views; no browser-only security"
(client/internal boundary). No docs/h0 requirement names an IdP or OIDC; no new IDs invented.

## Blocked / pending
1. **Crypto dependency (BLOCKED)**: the backend venv has no `cryptography`, `PyJWT`, `authlib` or `python-jose`.
   The shipped `UnavailableSignatureVerifier` refuses every token (`CRYPTO_DEPENDENCY_PENDING`), so OIDC login
   cannot succeed anywhere outside tests. Wanted: **`cryptography==<exact version pinned at approval>`** (only the
   RSA/EC verify primitive; JOSE parsing and claim checks are already ours). Then add a ~40-line
   `CryptographySignatureVerifier` (RS256/PS256/ES256) and run the existing tests against it. Version not
   invented here (no network to check the current release).
2. **Token exchange (PENDING)**: `PendingTokenExchanger` refuses; an httpx exchanger to the configured token
   endpoint is added only after the IdP decision (client auth method: PKCE public client vs confidential client
   with `BN_OIDC_CLIENT_SECRET_REF` vault reference).
3. **JWKS source**: static `BN_OIDC_JWKS` only; JWKS URI fetching/rotation is not implemented (network).
4. **Schema need (no migration written)**: `0012_identity` not added. Multi-process needs
   `tenant_memberships(issuer, subject, actor_id, tenant_id, brand_id, property_id, roles[], kind, active, created_by,
   created_at)` with forced RLS on tenant_id, and `auth_sessions(token_sha256 PK, session_id, actor_id, tenant_id,
   …, last_seen_at, absolute_expires_at, revoked_at)`. Session lookup happens before the tenant is known, so it
   needs either a non-tenant RLS predicate keyed on the digest or a SECURITY DEFINER lookup function — an ADR
   decision for L00, not invented here. Today memberships are in memory and empty in the app: nobody can log in.
5. Membership administration flow (who may create memberships) — not built.

## Owner decisions needed
IdP vendor + issuer URL; client id(s) and API audience; public (PKCE-only) vs confidential client; allowed algs
(default `RS256`); role claim name and claim-value -> role map (internal and client); redirect + post-logout
allowlists; session idle/absolute timeouts (defaults 15 min / 8 h are proposals); token max age; MFA/acr
requirement (not enforced yet: no `acr`/`amr` rule specified); approval of the `cryptography` pin.

## Auth UI contract for lane G (no frontend changes made)
- `GET /auth/v1/status` -> `{oidc: "CONFIGURED"|"PENDING", reason, login_available, rp_logout_available,
  session_cookie: "__Host-bn_session", dev_tokens_allowed}`. Show "Sign-in unavailable: identity provider
  decision pending" when `oidc=PENDING`.
- `POST /auth/v1/login {redirect_uri, tenant_id, brand_id?, property_id?}` -> `{authorization_url, state,
  expires_in_s}`; browser navigates to `authorization_url`. 503 `IDP_DECISION_PENDING`, 422 `REDIRECT_NOT_ALLOWED`.
- Callback page (the allowlisted redirect URI) reads `code` and `state` from the query and `POST /auth/v1/callback
  {state, code, redirect_uri}` (same-origin, credentials included) -> `SessionView` + `Set-Cookie`. Errors: 401
  `BAD_STATE|BAD_NONCE|…`, 403 `NO_MEMBERSHIP|NO_ROLES`.
- `GET /auth/v1/session` -> `SessionView {session_id, actor_id, roles, scope{tenant_id,brand_id,property_id},
  audience: "internal"|"client", human, auth_method, idle_expires_in_s, absolute_expires_in_s}`; 401 when absent/
  expired (redirect to sign-in). UI must not treat roles as authorization (server decides).
- `POST /auth/v1/logout` -> `{revoked, logout_url}`; if `logout_url` is set, navigate to it.
- Cookie is HttpOnly: JS never reads tokens. Existing `/sandbox/*` routes still use dev bearer tokens; wiring
  `SessionAuthenticator` into `SandboxService.principal` is a main-integration step.
- Nav entry wanted: none (a sign-in page/route, not a nav item).

## Proposed ADR text (for DECISIONS.md, not applied)
"ADR-XXXX Identity: provider-agnostic OIDC (auth code + PKCE), server-side sessions with opaque HttpOnly cookie;
IdP claims map to roles only through configuration and are intersected with server-side tenant memberships;
claims never grant tenant access; client roles never carry internal powers; signature verification via the
`cryptography` package (pinned)."

## Tests (no network, no sockets)
`test_auth_oidc_tokens.py` 57, `test_auth_oidc_login.py` 44, `test_auth_oidc_router.py` 5 (DB-free); plus existing
`test_api_authz.py`, `test_approval_separation.py`, `test_config_environment.py`, `test_b5_frontend_contracts.py`
via `./dev.sh test backend` — all pass.

## Rollback
Revert the lane commits; remove the marked line in `app.py`. No schema, no data, no dependency changes.
