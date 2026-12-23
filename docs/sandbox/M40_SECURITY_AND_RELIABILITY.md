# Mission 40 — Security and Reliability Audit

Generated: 2026-12-23 · Branch: `development/dec21-home` · Sandbox, pre-T00

## 1. Authentication and authorization

### OIDC foundation (`core.oidc`)

The identity layer is provider-agnostic. Issuer, client ID, endpoints, JWKS and role mapping come from configuration; with no issuer configured, staging/production refuse to start.

- **Login flow**: authorization code + PKCE (S256), server-side single-use time-bounded login transactions.
- **Token validation**: compact JWS only. `none` and every `HS*` algorithm are rejected unconditionally (a public key can never be used as an HMAC secret). `kid` from configured JWKS; embedded keys (`jwk`, `jku`, `x5u`, `x5c`) and `crit` are refused.
- **Audience check**: `aud` must contain the configured audience; `azp` required to equal it when several audiences are present.
- **Temporal bounds**: `exp` and `iat` required, `nbf` honoured, leeway bounded (≤ 120 s), token age bounded.
- **MFA enforcement**: privileged roles are stripped unless the ID token proves MFA via configured `acr`/`amr` values (`MfaPolicy`).
- **Signature verification**: `CryptographySignatureVerifier` (RS*/PS*/ES*) is the default. The fallback `UnavailableSignatureVerifier` refuses everything — fail closed.

### Server-side sessions (`core.sessions`)

- 256-bit token from `secrets`; only the SHA-256 digest is stored (a store dump cannot be replayed).
- Idle timeout (`DEFAULT_IDLE_S=900`, max 3600) and absolute timeout (`DEFAULT_ABSOLUTE_S=28800`, max 86400) enforced server-side.
- Rotation issues a new token and revokes the old one atomically; re-using a rotated-away token fails.
- Session cookie: `__Host-bn_session` (Secure, HttpOnly, SameSite=Lax, Path=/).
- `revoke_actor`: revokes every session of an actor (membership removed, account disabled).
- DB-backed store (`core.identity_store.DbSessionStore`) on the `auth_sessions` table (migration 0013).

### Authorization (`core.authz`)

- Deny by default: anything missing, malformed, unknown or ambiguous is denied.
- Scope is derived from the authenticated principal, never from the payload.
- Dev token authenticator (`DevTokenAuthenticator`) refuses to exist outside `BN_ENV ∈ {dev, test}`. Staging and production fail closed.
- Production images cannot re-enable dev auth (K-S1 implemented, M38).
- Claims → principal: mapped through configuration only, intersected with server-side tenant membership. Claims alone never grant a tenant, brand or role. Email / email domain is never used for authorization.
- Client roles and internal roles are mutually exclusive (most restrictive wins).

### Separation of duties (`core.separation`)

- One deterministic rule: an actor whose id equals the author of a subject can neither approve nor reject it (R16-02).
- Exact string comparison; no LLM, no heuristics.
- Read-time indicators: `OK`, `VIOLATED_LEGACY` (pre-fix historical records), `AUTHOR_UNKNOWN` (no author recorded).

## 2. Data isolation

### Row-level security (RLS)

- PostgreSQL forced RLS on every tenant-scoped table.
- Every query is scoped by `tenant_id` through the session-set `app.current_tenant` GUC.
- 60+ source files reference RLS enforcement. Dedicated test suites (`test_rls.py`, `test_b96_rls_catalog.py`).
- RLS policies are reviewed; two exceptions documented and pending DBA review.

### Per-brand memory isolation

- Brand memory is scoped by `(tenant_id, brand_id)` by default.
- Cross-brand memory sharing is disabled; there is no mechanism to query across brands.
- Memory retrieval (`memory.brand_memory`) enforces brand scope at the query level.
- Memory revocation (`memory.revocation_offhost`) deletes by brand scope.

### Untrusted input quarantine (`core.redaction`)

- Secret-like value detection and redaction at the API boundary: request fields carrying anything resembling a credential are refused before anything is stored.
- Defence in depth: every W23 step output is scanned before recording.
- Patterns cover: key/value secrets, bearer tokens, PEM private keys, provider key prefixes (OpenAI `sk-`, AWS `AKIA`, GitHub `ghp_`/`gho_`/`ghs_`/`ghu_`/`ghr_`, Slack `xox*`, Google `AIza`), JWTs, long alphanumeric runs.
- Credentials are only handled as vault references (`vault://…`), which never match.

## 3. Secret management

| Aspect | Current state |
|---|---|
| Local development | `.env` (gitignored) + `.env.example` template |
| Staging/production | Environment variables only (no `.env` file read; fail closed if missing) |
| Credential storage | Vault references only (`vault://…`); no raw credentials in the DB |
| Secret scan | 0 findings (M39, `check_credential_isolation.py` 9/9 PASS) |
| KMS integration | Not yet implemented (gap) |
| Audit HMAC key | `BN_PROTO_AUDIT_HMAC_KEY` ≥ 32 bytes hex; writes fail closed without it |

## 4. Provider security

| Control | Implementation |
|---|---|
| All real providers disabled | Gateway enforces `cap=0` and `ready_for_real_run=false` |
| Real API calls refused | `ProviderGateway` checks authorization chain: owner-verify, provider-authorize, billing-approve, GO |
| Provider adapters ship disabled | Real adapters present but disabled by default; activation requires a human sequence |
| Synthetic receipts | Carry `synthetic: true`; evidence gate rejects them (ADR-0017 §3.5) |
| OpenAI readiness | Technical readiness complete; 8 missing human records prevent execution |
| HeyGen readiness | Adapter implemented (disabled); no key, no account, no real call |
| WhatsApp gateway | Mock gateway only; no real Business API credentials |

### Evidence gate (`core.evidence`)

- Fail closed on synthetic evidence: `syntheticEvidence: REFERENCE_ONLY_NEVER_AUTHORIZES_PRODUCTION`.
- Rejects: `MOCK-` prefix, `VERIFIED_SYNTHETIC_ONLY`, `SYNTHETIC_SANDBOX_ONLY`, `synthetic: true`, any value containing `synthetic`.

## 5. Publishing safety

| Invariant | Mechanism | Test coverage |
|---|---|---|
| Live publishing OFF | `publishing.engine.service` enforces publish gate; T47/T50/T51 required | Yes |
| Publishing roles never execute | Planner marks their steps `BLOCKED_BY_POLICY`; plan ends at human approval gate | Yes (`test_fm1_runtime_paths`) |
| Disabled platforms provably deny | Publish gate returns `PLATFORM_DISABLED`; RLS + brand policy enforcement | Yes (`test_disabled_platform_capabilities_never_route_or_authorize`) |
| Synthetic evidence never satisfies gates | `core.evidence` rejects all synthetic markers | Yes |
| Duplicate execution prevention | Idempotency key (K01 envelope) + DB unique constraint | Yes |
| Manual takeover fence | Brand-level fence atomically revokes and holds automated runs | Yes |

### Manual takeover (`core.takeover`)

- A human takes manual control via a fence increment. In the same transaction: approvals for the brand's automated runs are revoked, queued runs are held with `TAKEOVER_FENCED`.
- While active: no automated run can be queued; Temporal fires are skipped.
- Stale effects: a run whose fence is no longer current is held and its approvals revoked. Serialized on `FOR UPDATE` / `FOR SHARE`: no automated effect survives a takeover.
- Release: `active` ends but the fence does not go back; only runs queued after release resume.

## 6. Container security

### Image hardening

| Image | Base | Trivy findings |
|---|---|---|
| `bn-backend:m39` | Distroless (Debian bookworm) | 1 CRITICAL + 2 HIGH (orjson, no fix), 1 HIGH (aws-smithy-json, Temporal vendored) |
| `bn-frontend:m39` | Node.js LTS | 1 HIGH (glibc, no fix) |

- All findings are upstream with no available fix. 0 fixable vulnerabilities.
- Auth check PASS: dev auth refuses to load in production images (K-S1).
- Backend smoke: 7/7 PASS on the production image.

### SBOM review

- 0 flagged, 18 for license review (Apache-2.0, MIT, BSD). No copyleft or restrictive licenses.
- npm audit: 0 vulnerabilities.

### Audit log integrity (`core.audit`)

- Append-only audit log with per-tenant HMAC-SHA256 hash chain.
- DB triggers block UPDATE/DELETE/TRUNCATE; app role has no UPDATE/DELETE grant.
- Genesis hash: `0 * 64`.

## 7. Reliability

### Temporal as sole durable scheduler

- All durable state through Temporal (no Celery, no cron, no ad-hoc schedulers).
- Worker queues: `proto-core` (main pipeline) + `proto-core-scheduler` (schedule fires, own slot pool) + `proto-media` (media rendering).
- Each queue has independent slots — a blocking media activity cannot starve the core pipeline.
- Schedule fires use the `-scheduler` queue to prevent cascading failures.

### Recovery mechanisms

| Mechanism | Status |
|---|---|
| Temporal workflow retries | Configured per workflow |
| Activity-level retries | Configured with exponential backoff |
| W24 failure recovery pipeline | Implemented and tested (migration 0007, DB-enforced claims) |
| Bounded structured repair | Opt-in, deterministic, never auto-verified |
| Watchdog (T22) | Running as separate process (:8090, stdlib only, own SQLite) |
| Health checks | 6/6 services monitored (`./dev.sh health`) |
| Graceful shutdown | Workers drain before stopping |
| Cancellation during finalize | Handled cleanly (batch 4 fix) |
| Schedule resume | `core.schedule_resume` for Temporal reconciliation |

### Backup and disaster recovery

| Item | Status |
|---|---|
| Database backups | `./dev.sh sandbox backup` (manual, local) |
| Automated backups | PENDING (not configured for production) |
| Point-in-time recovery | PostgreSQL WAL archiving available but not configured |
| Disaster recovery plan | PENDING |
| RTO/RPO targets | Not defined |

### Configuration safety

- Typed configuration layer for dev/staging/production/test (ADR-0027).
- Staging/production read no `.env` files and fail closed on missing values.
- `./dev.sh config check` validates all configuration before startup.
- `./dev.sh deploy check` validates deployment topologies.

## 8. Known gaps and remaining work

| Gap | Severity | Blocker |
|---|---|---|
| Independent human review (T47) | Critical | No reviewer assigned |
| Named human GO (T50) | Critical | Governance |
| Canary deployment (T51) | Critical | T50 prerequisite |
| Performance/load testing | High | Not started |
| Multi-tenant isolation under real traffic | High | No real tenants |
| Production monitoring/alerting | High | Grafana defined but not connected |
| Domain/DNS/SSL | High | Not provisioned |
| Production identity provider | High | Owner decision pending |
| KMS integration | Medium | Not implemented |
| DBA review of RLS exceptions | Medium | Pending |
| Dead letter queue | Medium | Not implemented |
| Application rate limiting | Medium | IMPLEMENTED (core/rate_limit.py, M40) |
| WAF / infrastructure rate limiting | Medium | Not configured (application level done) |
| Automated database backups | Medium | Manual only |
| Professional penetration test | Medium | Not performed |
| Incident response runbook | Medium | IMPLEMENTED (INCIDENT_RESPONSE_RUNBOOK.md, M40) |

## 9. Mitigations summary

| Finding category | Current mitigation | Residual risk |
|---|---|---|
| Authentication bypass | OIDC + server-side sessions + fail-closed verifier; dev auth blocked in production images | Low (sandbox); unknown (production IdP not chosen) |
| Authorization escalation | RLS enforced, deny-by-default, scope from principal only, client/internal role exclusion | Low |
| Cross-tenant data access | Forced RLS on every query; brand-scoped memory; no cross-brand sharing | Low |
| Credential exposure | Vault references only; redaction at API boundary; secret scan 0 findings | Low |
| Unauthorized publication | Live OFF; publishing roles blocked; T47/T50/T51 gates; takeover fence | Negligible (sandbox) |
| Synthetic evidence accepted as real | Evidence gate rejects all synthetic markers deterministically | Negligible |
| Container vulnerabilities | Distroless images; upstream-only findings with no fix | Accepted (upstream risk) |
| Supply chain (dependencies) | Exact version pins; SBOM generated; npm audit 0; no dependency added without a requirement | Low |
| Stale automated effects | Manual takeover fence with monotonic counter; stale-fence approval refusal | Negligible |

## 10. Must-test invariants (from AGENTS.md)

| Invariant | Test exists | Last result (M39) |
|---|---|---|
| Disabled platforms cannot publish | Yes | PASS |
| Cross-brand memory access denied | Yes | PASS |
| Unauthorized actor denied | Yes | PASS |
| Unapproved paid call denied | Yes | PASS |
| Unapproved production action denied | Yes | PASS |
| Duplicate execution never double-publishes | Yes | PASS |
| Synthetic evidence rejected by gates | Yes | PASS |
| Failed tasks recover per contract | Yes | PASS |

All invariant tests passed in the most recent full regression (M39: backend 3451/0, frontend 495/0, integration 106/0).

## 11. ADR status (security-related)

| ADR | Topic | Status |
|---|---|---|
| ADR-0069 | Production image security model | PROPOSED, pending independent review |
| ADR-0070 | Trusted issuer recovery | PROPOSED, pending independent review |
| ADR-0071 | Secret rotation policy | PROPOSED, pending independent review |

## 12. Recommendations for production

### Before T19 staging
1. Configure KMS for secret management
2. Set up automated database backups with retention policy
3. Configure rate limiting at infrastructure level (nginx/Cloudflare)
4. Implement dead letter queue for failed activities
5. Define RTO/RPO targets

### Before T50 production GO
1. Professional penetration test
2. SOC2 readiness assessment
3. WAF configuration
4. Monitoring and alerting (PagerDuty/OpsGenie integration)
5. Incident response runbook
6. On-call rotation defined

---

*This audit was generated by an AI coding agent (Mission 40, Lane J). It requires independent human security review per the standing directive. No fabricated evidence. All test results reference actual pytest/jest runs from prior checkpoints. All content is synthetic with SANDBOX markers. No real provider calls, real spend or real publications have occurred.*
