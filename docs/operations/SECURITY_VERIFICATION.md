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
- Base images pinned by registry digest (Dockerfile `ARG` defaults): `python:3.12-slim-bookworm@sha256:632b142d…d0b2`, `ghcr.io/astral-sh/uv:0.13.17@sha256:83780471…4fe9`, `node:24-bookworm-slim@sha256:57701ab7…0202` (frontend replaced in Mission 37 lane A1: see "Frontend base image" below; full values in the Dockerfiles; resolved from `docker image inspect` RepoDigests).
- Backend: uid 10001, HEALTHCHECK `/livez`, 115 MB, no env/.local/key files. Frontend: uid 1000 (`node`), HEALTHCHECK, 93 MB.
- **Defect found and fixed:** `config/environment.py` used `parents[5]`, which does not exist in the image layout (`/app/src/...`): the backend image could not import the application at all (IndexError). Now resolves the container layout; regression test added; CI imports every module inside the built image.
- **Open:** `scenarios/demo.py` has the same `parents[5]` pattern (Lane 3 file); the CI import step flags it until fixed.
- Fail-closed start verified in the image: missing settings → `ConfigError`; staging without an IdP → `IDP_DECISION_PENDING`.
- `docker scout cves`: **not run** — requires a Docker ID login (registry login is not authorized). Run in CI or by an operator with an approved account.

## Supply chain
- CI actions pinned to commit SHAs (checkout v4.4.0 `11d5960a…`, setup-python v5.6.0 `a26af69b…`, setup-node v4.4.0 `49933ea5…`; GitHub API tag refs, lightweight tags). Newer majors (v7) exist: upgrade deliberately.
- Advisory lookup (deps.dev v3 + OSV, GET by public package name/version, 2026-12-20): direct runtime deps (12 PyPI, 3 npm) and key transitive (starlette, h11, httpx, httpcore, protobuf, urllib3, requests, pyyaml, langsmith): **no advisory**.
- **Open finding:** `orjson 3.13.0` (transitive via `langsmith` / `langgraph-sdk`; not imported by BRAIN NEXUS code): PYSEC-2026-4403/4404/4405/4406 (key collision, heap overflows in `dumps`, use-after-free in `loads`); OSV lists **no fixed release**. Action: upgrade as soon as a fixed release exists (dependency change needs a reviewed PR); keep LangSmith tracing off. Full transitive `pip-audit`/`npm audit` remain the CI `dependencies` job (needs `BN_PIP_AUDIT_VERSION`).

# FM-7 update (2026-12-21; sandbox, pre-T00)

Machine checks, not independent review. Nothing deployed, pushed or logged in; no provider called; images built and
scanned locally under lane tags (`brain-nexus-*:fm7-*`).

## Verified (targeted tests; throwaway DB on lane ports)
- 303 + 45 DB-backed tests green: authZ, approval separation/self-approval, OIDC login/router/e2e, DB session store,
  activation records (0019), gateway (cap 0, kill switches), RLS incl. the catalog-wide FORCE-RLS proof over every
  table through `0019_billing_approval`, restore drill, deploy safety, identity admin, watchdog.
- **New controls:** external tracing (LangSmith/LangChain flags or keys) refused at startup in every environment;
  staging/production refuse an MFA policy that exempts a default privileged role; `deploy_db.py post-restore
  --confirm-restored` revokes every session still active in a restored copy (QA501-Q07-03 "never resurrects revoked
  trust": proven by `test_fm7_restore_trust.py`; kill switches / provider keys revoked after the backup must still
  be re-applied by the operator).
- Image start with dummy, non-secret env files (`--read-only --cap-drop ALL --network none`): no IdP →
  `IDP_DECISION_PENDING`; tracing → refused; `BN_LIVE_PUBLISHING` → refused; production + real provider → HOLD;
  dev tokens → refused; reduced MFA list → refused; full static OIDC config → starts, `/livez` 200, `/readyz` 503
  (no DB/Temporal/object store), Docker health `healthy`. Frontend starts read-only as uid 1000, `GET /` 200.
- Deploy templates: `tools/ci/deploy_check.sh` validates staging and production templates (all profiles) and
  proves refusal without a required variable.

## Container vulnerability scan (Trivy 0.77.0, `aquasec/trivy@sha256:6c905f47…2a36`, offline image tar, public DB)
| Image | Before (B9 base) | After FM-7 |
|---|---|---|
| backend | Debian 12: 383 OS (2 CRITICAL, 77 HIGH), pip 6 MEDIUM/LOW, 1 HIGH cargo | Debian 13 (`python:3.12-slim-trixie@sha256:d3483490…0c14`): 202 OS (0 CRITICAL, 51 HIGH), **0 fixable**; pip removed; 1 HIGH cargo accepted (below) |
| frontend | Debian 12: 213 OS (1 CRITICAL, 9 HIGH); npm-bundled tar/glob/minimatch 22 HIGH + 6 MEDIUM (all fixable) | Same OS (Debian 13 node image scanned worse: 50 HIGH); npm/npx/corepack/yarn removed → **0 Node findings** |

Residual risk: no OS finding has a Debian fix (status affected / fix_deferred / will_not_fix). The frontend CRITICAL
CVE-2023-45853 is zlib's minizip (unused; Node bundles its own zlib). Backend sqlite/util-linux findings need local
SQL/CLI use; the only SQLite user is the watchdog with fixed queries. Accepted: CVE-2026-18140 (aws-smithy-json in
temporalio's Rust bridge; affects smithy-rs generated servers, none here) in `tools/ci/trivyignore`, review by
2027-01-31 or upgrade temporalio. CI runs `tools/ci/image_scan.sh` (fails on any fixable HIGH/CRITICAL).

## Frontend base image (Mission 37 lane A1, 2026-12-22; AI-run on the laptop, not gate evidence)
The Debian 12 runtime's CRITICAL finding (CVE-2023-45853, zlib minizip; no Debian 12 fix) is removed by moving the
frontend runtime to **distroless Node 24 on Debian 13** (`gcr.io/distroless/nodejs24-debian13:nonroot@sha256:5fdb66b6…97fe`);
the `deps`/`build` stages use `node:24-trixie-slim@sha256:fc3d17e5…6fe6` (same Debian 13 glibc). Same Trivy
0.77.0 + `tools/ci/image_scan.sh`, public DB of 2026-12-22, all Node v24.24.0:

| Candidate (built app image unless noted) | OS findings | Node findings | Size |
|---|---|---|---|
| previous `node:24-bookworm-slim` runtime (`brain-nexus-frontend:home-8da6307`) | Debian 12.15: 213 (**1 CRITICAL, 9 HIGH**), 0 fixable | 0 | 93.4 MB |
| `node:24-trixie-slim` (base only) | Debian 13.8: 207 (0 CRITICAL, **50 HIGH**), 0 fixable | 27 (npm, removable) | — |
| `node:24-alpine` 3.25.1 (built, same Dockerfile) | 12 (0 CRITICAL, **3 HIGH** busybox CVE-2026-124747, fixable via a newer base) | 0 | 74.8 MB |
| **distroless nodejs24-debian13 (adopted)** | Debian 13.8: **41 (0 CRITICAL, 0 HIGH**; 29 MEDIUM, 12 LOW), 0 fixable | 0 (no npm in the image) | 67.8 MB |

`image_scan.sh brain-nexus-frontend:<distroless>` exit 0. Smoke (as deployed: `--read-only --cap-drop ALL
--security-opt no-new-privileges`, tmpfs `/tmp` and `/app/.next/cache` uid 1000): Docker health `healthy`, `GET /`
200, `GET /policy` 200, process uid 1000, no shell in the image (`sh` not found). Runtime stays uid/gid 1000 (numeric
`USER 1000:1000`), so the compose tmpfs is unchanged; the HEALTHCHECK calls `/nodejs/bin/node`; `CMD ["server.js"]`
with the image's node ENTRYPOINT. `tools/ci/topology_check.py` D1 accepts a digest-pinned `gcr.io/distroless/`
runtime as having no package managers to remove. Residuals: 41 unfixed MEDIUM/LOW Debian 13 findings (no fix
published); alpine was not adopted (3 fixable HIGH today and musl). Refresh the two digests deliberately and rescan.
Rollback: restore the previous `ARG NODE_IMAGE` (bookworm digest) and the runtime stage from git history.

## orjson PYSEC-2026-4403..4406 (verified from OSV + Trail of Bits advisory, 2026-12-21)
Affected 2.0.10 … 3.13.0 (latest); **no fixed upstream release** (maintainer unresponsive). Pulled in by
`langgraph-sdk` (hard import; `langgraph.runtime` imports it, so orjson cannot simply be excluded: simulated absence
breaks `import langgraph.graph`) and `langsmith` (optional, has a json fallback). BRAIN NEXUS code never imports
orjson/langgraph_sdk/langsmith/RemoteGraph (AST test). Reachable only through LangSmith tracing (now refused) or the
LangGraph remote client (unused). **Mitigation option (owner decision):** Trail of Bits' drop-in fork
`meteorjson[orjson]==3.13.0` (+ `meteorjson-orjson==0.1.0`) with `[tool.uv] exclude-dependencies = ["orjson"]`;
`uv lock` resolves it (orjson removed) only with a per-package `exclude-newer-package` override (published
2026-12-09, younger than the ADR-0014 14-day rule) and the fork is maintained only until 2027-05-31. Runtime
behaviour of the shim was NOT verified in this lane.
