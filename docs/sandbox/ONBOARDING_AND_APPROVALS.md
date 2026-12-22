# Client onboarding and independent approvals (Mission 39, lane H)

Status: IMPLEMENTED + TESTED in the sandbox (pre-T00, AI-run, not gate evidence). All approvals and identities in
the tests are **synthetic** fixtures: dev tokens and the loopback dev IdP. No real human approval exists here.
Formal review (T47) and a named human GO (T50) remain separate.

Migration: `0033_invitations_approvals`. **Central integration must re-chain it.** Its `down_revision` is set
to `0031_manual_takeover` for local runs in this lane. On integration it must become `0032_youtube_publishing`.
The revision-pin test (`tests/test_b8e_revision_read.py`) pins `0033_invitations_approvals`.

## 1. Invitation flow

| Step | Route | Who |
|---|---|---|
| create | `POST /sandbox/v1/clients/{tenant_id}/invitations` (201, `Cache-Control: no-store`) | tenant_admin of the client, or platform admin |
| list | `GET /sandbox/v1/clients/{tenant_id}/invitations` | same |
| revoke | `POST /sandbox/v1/clients/{tenant_id}/invitations/{invitation_id}/revoke` `{expected_version, reason}` | same |
| accept: start | `POST /sandbox/v1/invitations/accept/start` `{tenant_id, redirect_uri}` | anonymous (starts OIDC PKCE) |
| accept: complete | `POST /sandbox/v1/invitations/accept/complete` `{tenant_id, token, state, code, redirect_uri}` | the invitee, after IdP login |

- **Token.** The token is `bninv1.` followed by 32 random bytes (URL-safe). It is returned exactly once, in the
  create response. Only its SHA-256 digest is stored, in the UNIQUE column `client_invitations.token_sha256`.
  The raw token never appears in a log, an audit record or a list response. Audit entries carry HMAC hashes of the
  email and subject only.
- **Lifetime.** The TTL is 1 to 720 hours (default 72). The database also caps `expires_at` at 30 days. A list shows
  an overdue pending invitation as `expired`, and the first accept attempt after expiry persists that status.
- **Single use.** An accepted, revoked, expired or locked invitation is final. A guard trigger keeps the invitation
  terms immutable and enforces `version + 1` on every change.
- **Accept** completes the OIDC code exchange (`OidcAuthenticator.complete_identity`), then
  `InvitationStore.accept`, then `resolve_claims`, then creates a session. The session cookie is
  `__Host-bn_session`. An allowlisted `Origin` is required (`CSRF_ORIGIN_DENIED` otherwise). Binding creates the
  `users` row and the `tenant_memberships` row (`created_by = invitation:<id>`), and moves the roster row from
  `invited` to `active` with its bound `user_id`.
- **Email match rules.** If the invitation names a subject, the IdP `sub` must equal it exactly. If it names an
  email, the IdP must assert `email` with `email_verified: true`. The two addresses must be equal after
  normalization: Unicode NFKC, trim, lower-case. No plus-alias or dot folding is applied, and there are no
  domain-wide matches. If both a subject and an email are named, both must match.
- **IdP roles.** Effective roles are the IdP roles AND the invited roles (the existing `resolve_claims` rule,
  including MFA stripping). If the IdP asserts none of the invited roles, the accept is refused
  (`IDP_ROLES_MISSING`).
- **Abuse limits.** Every refusal writes an append-only `client_invitation_attempts` row.
  - An identity mismatch increments `failed_attempts`. After 5 failures the invitation is `locked` (423).
  - More than 10 refusals per (tenant, subject hash) in 15 minutes returns 429 `INVITE_RATE_LIMITED`.
  - Refusals are committed before the error is raised, so a failed accept cannot be retried "for free".

## 2. Membership lifecycle

`POST /sandbox/v1/clients/{tenant_id}/team/{actor_id}/lifecycle` `{to, expected_version, reason}`. The history is
at `GET …/team/{actor_id}/events` (append-only `client_member_events`).

| From | Allowed to |
|---|---|
| invited | removed (also done by invitation revoke) |
| active | suspended, removed |
| suspended | active, removed |
| disabled (legacy) | active, suspended, removed |
| removed | (terminal; enforced by the DB trigger `client_team_members_terminal`: no DELETE, no exit from removed, bound `user_id` immutable) |

- **Every transition** checks `expected_version` (`VERSION_CONFLICT`) and refuses `LAST_ADMIN` (the last
  active tenant_admin cannot be suspended or removed). It also refuses `SELF_ESCALATION` and `CLIENT_SUSPENDED`.
  It writes one event and one audit record.
- **Suspend or remove** revokes every session of the member, matched by actor and by bound user. The
  `user_sessions.revoked_reason` is `actor_revoked`, and the audit entry is `auth.actor_sessions_revoked`.
- **Remove** also revokes the member's `tenant_memberships` rows and pending invitations, so a later IdP login
  cannot recreate access.
- **Suspended or archived client.** `ClientStore.transition` revokes every session of the tenant (`detail.revoked_sessions`).
  `memberships_for` refuses login (`CLIENT_SUSPENDED`), and session validation refuses and revokes any session
  that survived. New invitations are refused.

## 3. Brand-level and account-level permissions

- `Principal.accounts` (a frozenset, or None meaning unrestricted) comes from roster `account_ids` through the team overlay.
  `Principal.scope.brand_id` comes from roster `brand_id`. Both only ever narrow.
- `authorize_account` (core.authz) is the deterministic check.
- **Enforced in publishing accounts:**
  - list is filtered;
  - get, update and status return 404 outside scope;
  - create returns 403 `ACCOUNT_SCOPE_DENIED` for account-scoped members.
- **Enforced in automations:** create, save_version, add_schedule, patch_schedule and the run guard all check the
  accounts named by a definition or schedule (`ACCOUNT_SCOPE_DENIED`).
- **Brand scope:** brand-scoped members get 403 for another brand's takeover fence and policies. An automation list
  for another brand returns only the member's own brand.

## 4. Approvals: the single decision function

Module: `apps/backend/src/brain_nexus/core/approval_decision.py`. Every path that decides an approval or authorizes
publication goes through it.

| Function | Purpose |
|---|---|
| `requirement(conn, row, regulated_slugs, run)` | Signers needed: `single` = 1, `dual_independent` = 2. A run plan's `min_approvers` can raise this. Financial review is needed when the content is regulated AND (policy is dual or the client setting is `regulated: true`). A human is required for dual, financial or more than one signer. |
| `forbidden_keys` | Who may never approve: the author, the brain execution requester and the run creator. |
| `check_signer(p, human_required, roles)` | Refuses workload identities (roles `automation_runner`/`agent`, or prefixes `automation-runner:`, `agent:`, `runner:`, `workload:`, `system:`) and non-humans where a human is required. |
| `human_key` | `user:<uuid>` (the session user, or the actor's membership), else `actor:<id>`. One human acting through two sessions or two roster actors has one key. |
| `decide(conn, p, row, decision, asset_hash, content_version, …)` | Writes one append-only `approval_signoffs` row: approve or reject, content or financial capacity, bound to the asset hash and content version, with an expiry (`BN_APPROVAL_SIGNOFF_TTL_HOURS`, default 72, max 336). A reject is final (REJECTED). GO is set only when the requirement is satisfied; otherwise the approval stays PENDING. |
| `publish_authorization(conn, row, asset_hash, …)` | Returns None or a refusal: `APPROVAL_NOT_FOUND`, `APPROVAL_NOT_GO`, `ASSET_HASH_MISMATCH`, `APPROVAL_EXPIRED`, `APPROVAL_FENCED` (takeover fence), `INDEPENDENT_APPROVAL_INCOMPLETE` (re-evaluates the sign-offs, so a forged GO row is not enough). |
| `revise_content(…)` | `POST /sandbox/v1/approvals/{id}/revision`. Sets a new hash and `content_version + 1`, returns the approval to PENDING and records an invalidation reason. Sign-offs on the old version no longer count. |
| `state(…)` | The read view used by `GET /sandbox/v1/approvals/{id}/signoffs`. |

- **The database backs this up.** The trigger `approval_signoffs_one_per_human` refuses a second live sign-off by
  the same human on the same version. Sign-offs are append-only (`forbid_mutation`).
- **Legacy rows.** A GO row without sign-off records counts as one virtual sign-off by its recorded approver.

**Call sites**

- `sandbox/service.py::_decide_approval` is the only writer of GO or REJECTED for a pending approval
  (`POST /sandbox/v1/approvals/{id}/decision`). The checks that existed before still run first: REVOKED,
  tombstone, APPROVAL_FENCED, self-approval, brain requester, ALREADY_DECIDED, SIGNAL_HOLD and the hash. Refusals
  are audited.
- `publishing/gate.py::_independent` is the sole delivery gateway, at step 4b. It covers regulated requests, any
  request carrying an approval_id, and every workload (runner) request.
- `agents/central_brain/pipeline.py::_approval_facts` handles W14 preflight and scheduled pipeline runs. A GO
  that fails authorization is reported as `HELD:<reason>`.
- `workflows/automation/store.py::approve_version` applies the shared signer rule: a human only, never a workload,
  never the author.
- `sandbox/access_router.py` serves the sign-off view and the revision route.
- **Scheduled Temporal fires.** `AutomationStore.fire` runs under the runner principal (`human=False`, a
  workload). It can create a run awaiting approval, but cannot approve it or pass the gate
  (`tests/test_m39_approvals.py`).

## 5. Roles matrix (sandbox)

| Role | Invite/lifecycle | Content sign-off | Financial sign-off | Revise content | Publish |
|---|---|---|---|---|---|
| tenant_admin | yes | no (ADMIN_APPROVER_SEPARATION) | no (also a DB CHECK) | yes | per existing rules |
| sandbox_approver | no | yes | no | no | no |
| financial_reviewer (new) | no | only when no sandbox_approver role is held and no financial sign-off is needed | yes | no | no |
| brand_editor / publisher | no | no | no | yes | publisher: through the gate |
| automation runner (workload) | no | never | never | no | through the gate, with the full decision enforced |

`financial_reviewer` is a privileged role: it is stripped without MFA and forbidden to runner identities.

## 6. Error codes

- **Invitations:**
  - INVITATION_INVALID 404; INVITATION_ALREADY_USED 409; INVITATION_REVOKED 410; INVITATION_EXPIRED 410;
    INVITATION_LOCKED 423; INVITE_RATE_LIMITED 429;
  - IDENTITY_MISMATCH, EMAIL_NOT_VERIFIED, EMAIL_MISMATCH 403;
  - IDP_ROLES_MISSING, CLIENT_SUSPENDED;
  - INVITATION_EXISTS, MEMBER_EXISTS, ACTOR_TAKEN, INVITATION_FINAL 409;
  - SELF_ESCALATION, CSRF_ORIGIN_DENIED.
- **Members:**
  - INVALID_TRANSITION, LAST_ADMIN, VERSION_CONFLICT, MEMBER_NOT_FOUND, MEMBER_NOT_EDITABLE;
  - TEAM_MEMBER_SUSPENDED, TEAM_MEMBER_REMOVED, TEAM_MEMBER_NOT_ACTIVE;
  - ACCOUNT_NOT_FOUND, ACCOUNT_SCOPE_DENIED.
- **Approvals:**
  - SELF_APPROVAL, DUPLICATE_APPROVER;
  - HUMAN_APPROVER_REQUIRED, WORKLOAD_IDENTITY_REFUSED, APPROVER_ROLE_REQUIRED, FINANCIAL_REVIEW_REQUIRED;
  - APPROVAL_EXPIRED, CONTENT_CHANGED, ASSET_HASH_MISMATCH, APPROVAL_FENCED;
  - APPROVAL_NOT_GO, INDEPENDENT_APPROVAL_INCOMPLETE, APPROVAL_FINAL, CONTENT_UNCHANGED.

## 7. Limitations (honest)

- **Account scope is narrow.**
  - It applies only to OIDC-session principals that have a roster row. Dev tokens are not overlaid.
  - Platform connector routes, and account routes added by other Mission 39 lanes (for example YouTube), are not
    yet covered.
- **Single policy.**
  - On a client without `regulated: true`, regulated content under the `single` policy does not require a
    financial_reviewer.
  - Non-human dev-token approvers can still decide in `single` mode. This keeps the existing sandbox tests valid.
    The release gate and the human gate still hold.
- **Accept start** does not validate the token, so the attempt limit applies per invitation and subject, not per
  client.
- **Not recorded or not offered:**
  - Sign-offs do not record `session_id` (NULL).
  - Invitation create has no Idempotency-Key replay.
- **Contracts are not regenerated** (lane rule). The contract drift tests will fail until central regenerates
  `packages/contracts/openapi.json` and the frontend types.
- **Frontend.** `apps/frontend` WorkspaceTabs still references `approval_policy: RECORDED_NOT_ENFORCED`; the backend
  now reports `ENFORCED`.
- **PROPOSED (beyond RC4):**
  - the invitation lockout and rate-limit thresholds;
  - the `financial_reviewer` role;
  - content revision with a version bump.
