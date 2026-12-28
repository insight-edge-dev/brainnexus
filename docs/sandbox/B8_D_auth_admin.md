# B8 lane D — authentication and tenant administration (vendor-neutral OIDC; sandbox, pre-T00)

Status: IMPLEMENTED + TESTED (throwaway DB, loopback dev IdP). Connected e2e written, not run here (main runs it).
REVIEW_PENDING (named independent human reviewer). No external IdP contacted; no secret created or read.
External IdP activation stays PENDING (owner decision: vendor, issuer, client, MFA acr/amr values).

## What
| Piece | File |
|---|---|
| Tenant admin API `/sandbox/v1/admin/*` (access, memberships list/grant/roles/remove, account status, sessions list/revoke/revoke-actor, login denials) | `sandbox/auth_admin_router.py` (mounted by `install_auth`; no `app.py` change) |
| Admin rules + denied-login audit + subject hash | `core/identity_admin.py` |
| IdP configuration readiness (check ids + fixed reasons, never values; only the people of the platform read the checks, everybody else READY or NOT_READY) `GET /auth/v1/readiness` | `core/identity_readiness.py`, `sandbox/auth_router.py` |
| Account status on login (`ACCOUNT_SUSPENDED`/`ACCOUNT_DISABLED`) and on every session request | `core/identity_store.py` |
| `tenant_admin` role (internal, privileged ⇒ MFA); denial context on login errors | `core/oidc.py` |
| Privileged roles stripped from any session without MFA on **every** request | `sandbox/auth_router.session_principal` |
| Migration `0017_identity_admin`: `tenant_account_status` (forced RLS tenant predicate; SELECT/INSERT + UPDATE of status columns only; `disabled` terminal by trigger) | `migrations/versions/0017_identity_admin.py` |
| Dev loopback OIDC provider + seed; `./dev.sh idp up\|stop\|status\|env\|seed` (marked block before the dispatch `case`) | `scripts/dev_oidc_provider.py`, `scripts/dev_identity_seed.py`, `dev.sh` |
| `/admin` page | `app/admin/page.tsx`, `src/components/views/AdminView.tsx`, `src/lib/admin-client.ts` |
| Connected e2e | `e2e-integration/auth-admin.spec.ts` |

Rules (deterministic, server-side, every request): admin = OIDC session (dev tokens: `ADMIN_SESSION_REQUIRED`), the
session's membership holds `tenant_admin` and is tenant-wide (`ADMIN_SCOPE_REQUIRED`), human, internal, MFA proven
(`MFA_REQUIRED`); unsafe calls need an allowlisted `Origin`. No self-administration (`SELF_ADMINISTRATION`: own
grant/roles/remove/status). Roles must lie in `BN_AUTH_ADMIN_ASSIGNABLE_ROLES` (default publisher, brand_editor,
sandbox_reviewer, sandbox_approver, viewer, client_viewer; `tenant_admin`/`founder`/`agent` excluded) else
`ROLE_NOT_ASSIGNABLE` (refused, not silently dropped). `tenant_admin` never shares a membership with an approval power
(`ADMIN_APPROVER_SEPARATION`); per-item `SELF_APPROVAL` unchanged. Role change = revoke + regrant (0013 immutability)
and revokes that membership's sessions; removal and suspension/disable revoke the user's sessions in the tenant, in
the same transaction. Cross-tenant ids are 404 (RLS). Every mutation and every denied login (bad signature, issuer/
audience mismatch, no membership, suspended/disabled, MFA missing → `MFA_REQUIRED`) is appended to the HMAC-chained
`audit_log` with reason + keyed subject hash (`sh1:` HMAC with the audit key) only; denials for unknown tenants are
logged without identifiers and create no chain.

Requirement IDs: R16-02 (self-approval), W19 gate ("clients only permitted brand views; no browser-only security").
No docs/h0 requirement names an IdP or admin flow; no IDs invented.

## Login demonstration (development only; opt-in; default sandbox unchanged)
```
./dev.sh sandbox migrate          # applies 0017 (main relinearizes 0016/0017/0018 first; backup per runbook)
./dev.sh idp up                   # 127.0.0.1:8189, synthetic users, no passwords
./dev.sh idp env >> .env          # BN_OIDC_ISSUER=http://127.0.0.1:8189 BN_OIDC_CLIENT_ID=bn-dev-web
                                  # BN_OIDC_DISCOVERY=true BN_OIDC_ROLE_CLAIM=groups BN_OIDC_ROLE_MAP=...
                                  # BN_OIDC_REDIRECT_ALLOWLIST=["http://127.0.0.1:3100/auth/callback"] ...
./dev.sh idp seed                 # memberships in tenant-synthetic-1 / brand-synthetic-a (+ dev-suspended)
./dev.sh stop && ./dev.sh up      # backend reads the root .env
open http://127.0.0.1:3100/admin  # "Sign in as tenant admin" -> dev-admin
```
Users: dev-admin (tenant_admin, MFA, tenant-wide, human), dev-operator (publisher+sandbox_approver, MFA),
dev-approver (MFA), dev-approver-nomfa (role withheld ⇒ refused), dev-suspended (refused). Operator/approver
memberships are `human=false`: their sandbox decisions are recorded `approver_human=false`, `SANDBOX_SYNTHETIC`.
To undo: remove the `BN_OIDC_*` lines from `.env`, `./dev.sh idp stop`, restart the backend.

## Limits / unverified
- The `__Host-bn_session` cookie is `Secure`; whether Chromium stores it from `http://127.0.0.1:3100` was not
  verified here (connected spec not run in this lane). If refused, run the demo on `localhost` or behind https.
- `SessionView` sign-in (Lane F) accepts only https IdP URLs (`safeIdpUrl`); `/admin` uses `adminIdpUrl`
  (https, or loopback http when the console is itself on loopback). Operator sign-in in the e2e is API-started.
- Admin types in `admin-client.ts` are hand-written (TODO-regen) until main regenerates contracts.
- Bootstrap of the first tenant admin is the dev seed / server-side `DbMembershipStore.grant` only (by design).
- No external IdP, no JWKS rotation beyond the B7 cache, no SCIM/user provisioning, no email.

## Proposed ADR text (not applied)
"ADR-XXXX Tenant identity administration. A tenant admin is a human internal OIDC session with MFA holding
`tenant_admin` on a tenant-wide membership; it may grant/change/remove memberships within configured role maxima,
suspend/disable accounts per tenant and revoke sessions, never its own access. Roles stay immutable per membership
(change = revoke + regrant). Every change and every denied login is in the tenant's audit chain with a keyed
subject hash only. Development may use a loopback dev OIDC provider that refuses staging/production."

## Tests
`test_b8d_identity_admin.py` 23 (throwaway DB, real `create_app` + dev provider on an ephemeral port); regression with
`test_b7b_auth_e2e/_store/_crypto`, `test_auth_oidc_*`, `test_api_authz`, `test_approval_separation`,
`test_config_environment`: 231 passed.

## Rollback
Revert the lane commits; `alembic downgrade` past `0017_identity_admin` drops `tenant_account_status` only (identity
status data; never against `bn_sandbox_dev` without a backup). Remove `BN_OIDC_*` from the root `.env`.
