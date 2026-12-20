# Security and deployment verification record (B9-6, 2026-12-20; sandbox, pre-T00)

Machine checks, not independent review. Nothing was deployed, pushed or logged in to a registry; no provider was called.

## Verified by tests (throwaway DB via `./dev.sh test backend`)
| Area | Evidence |
|---|---|
| Tenant isolation | `test_b96_rls_catalog.py`: EVERY public table (0001–0018, catalog-enumerated) has ENABLE+FORCE RLS and tenant-predicate policies. Reviewed exceptions: `alembic_version` (no app grant), `kill_switches` (global; app SELECT only), `users.users_visible` (identity claim or shared membership), `auth_sessions_digest_lookup` (owner role only, via SECURITY DEFINER lookup). App role owns nothing and holds no TRUNCATE (TRUNCATE bypasses RLS). SECURITY DEFINER functions pin `search_path`. |
| Authentication / MFA / admin | Existing `test_b8d_identity_admin`, `test_b7b_auth_*`, `test_auth_oidc_*`, `test_api_authz` re-run green (privileged roles stripped without MFA on every request; no self-administration). |
| Independent approval | `test_approval_separation`, `test_b7_brain_self_approval`, `test_synthetic_approver` green. |
| Spending controls | `test_gateway_db`, `test_gateway_hardening`, `test_provider_gateway`, `test_b8a_openai_readiness` green (cap 0, kill switches, real execution disabled). |
| Audit integrity | `deploy_db.py audit-verify` (HMAC, every tenant); `sandbox_db.py status` (dev); restore drill verifies HMAC when the key is in the operator's environment, linkage only otherwise (reported as such). |
| Backup / restore | `scripts/restore_verify.py` + `test_b96_restore_verify.py`: dump of the test DB restored into a new `--network none` container; counts, digests, revision, audit heads match; FORCE RLS survives; divergence and a wrong key are detected; container removed. |
| Migration safety | `deploy_db.py migrate` refuses without a verified recent pg_dump (`BACKUP_REQUIRED`/`BACKUP_*`), refuses non-forward revisions (`MIGRATION_NOT_FORWARD`); `lock_timeout` (deployed default 5s). `./dev.sh test migrations` round trip green with the lock timeout set. |

## Container images (built locally as `bn-b9-6-*`, removed after)
- Base images pinned by registry digest (Dockerfile `ARG` defaults): `python:3.12-slim-bookworm@sha256:632b142d…d0b2`, `ghcr.io/astral-sh/uv:0.13.17@sha256:83780471…4fe9`, `node:24-bookworm-slim@sha256:57701ab7…0202` (full values in the Dockerfiles; resolved from `docker image inspect` RepoDigests).
- Backend: uid 10001, HEALTHCHECK `/livez`, 115 MB, no env/.local/key files. Frontend: uid 1000 (`node`), HEALTHCHECK, 93 MB.
- **Defect found and fixed:** `config/environment.py` used `parents[5]`, which does not exist in the image layout (`/app/src/...`): the backend image could not import the application at all (IndexError). Now resolves the container layout; regression test added; CI imports every module inside the built image.
- **Open:** `scenarios/demo.py` has the same `parents[5]` pattern (Lane 3 file); the CI import step flags it until fixed.
- Fail-closed start verified in the image: missing settings → `ConfigError`; staging without an IdP → `IDP_DECISION_PENDING`.
- `docker scout cves`: **not run** — requires a Docker ID login (registry login is not authorized). Run in CI or by an operator with an approved account.

## Supply chain
- CI actions pinned to commit SHAs (checkout v4.4.0 `11d5960a…`, setup-python v5.6.0 `a26af69b…`, setup-node v4.4.0 `49933ea5…`; GitHub API tag refs, lightweight tags). Newer majors (v7) exist: upgrade deliberately.
- Advisory lookup (deps.dev v3 + OSV, GET by public package name/version, 2026-12-20): direct runtime deps (12 PyPI, 3 npm) and key transitive (starlette, h11, httpx, httpcore, protobuf, urllib3, requests, pyyaml, langsmith): **no advisory**.
- **Open finding:** `orjson 3.13.0` (transitive via `langsmith` / `langgraph-sdk`; not imported by BRAIN NEXUS code): PYSEC-2026-4403/4404/4405/4406 (key collision, heap overflows in `dumps`, use-after-free in `loads`); OSV lists **no fixed release**. Action: upgrade as soon as a fixed release exists (dependency change needs a reviewed PR); keep LangSmith tracing off. Full transitive `pip-audit`/`npm audit` remain the CI `dependencies` job (needs `BN_PIP_AUDIT_VERSION`).
