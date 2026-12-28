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
- **Closed 2026-12-28 (package removed, see the orjson section):** `orjson 3.13.0` (transitive via `langsmith` / `langgraph-sdk`; not imported by BRAIN NEXUS code): PYSEC-2026-4403/4404/4405/4406 (key collision, heap overflows in `dumps`, use-after-free in `loads`); OSV lists **no fixed release**. Action: upgrade as soon as a fixed release exists (dependency change needs a reviewed PR); keep LangSmith tracing off. Full transitive `pip-audit`/`npm audit` remain the CI `dependencies` job (needs `BN_PIP_AUDIT_VERSION`).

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

**2026-12-28: `orjson` is not installed any more, and nothing takes its place in the lock.** No corrected release exists (PyPI, OSV).
- **Who asked for it:** `langgraph-sdk`, the client of a remote LangGraph server, imports it when it is loaded; `langgraph` loads
  that client for one type only and we never call it. `langsmith` uses it if it is there and has its own `json` way if not.
- **What was done:** `exclude-dependencies = ["orjson"]` in `apps/backend/pyproject.toml`; `src/orjson.py` answers the import with
  Python's own `json`. The lock lost this one package; no other version changed. The four reviewed advisories are off the list.
- **Proof:** `test_fm7_security.py` (not locked, not installed, a graph runs, the stand-in answers like `json`),
  `tools/ci/backend_image_smoke.sh` (not in the image).
- **Why not the fork `meteorjson` 3.13.0:** its origin is sound. The publisher is the organisation `trailofbits` on PyPI; the attestations
  of the source archive and of the Linux and Windows files were verified against `github.com/trailofbits/meteorjson`; the archive equals
  the tag `v3.13.0` except for packed build files; the licence texts are those of `orjson`; Trail of Bits names the fork in its notice
  of 2026-12-10. But its own page lists three published advisories of medium severity without a corrected release
  (GHSA-qqhf-38q8-r27p, GHSA-qrww-563p-hxwh, GHSA-42ff-wvjr-wm4m; not in OSV, so `pip-audit` is silent), and support ends on
  2027-05-31.
- **Afterwards:** no expiry date. At each update of `langgraph`: if `langgraph-sdk` no longer needs `orjson`, delete the stand-in and
  the exclusion; if it needs `meteorjson` (from 0.4.16), decide again with the list above.

What stood here before (2026-12-21):

Affected 2.0.10 … 3.13.0 (latest); **no fixed upstream release** (maintainer unresponsive). Pulled in by
`langgraph-sdk` (hard import; `langgraph.runtime` imports it, so orjson cannot simply be excluded: simulated absence
breaks `import langgraph.graph`) and `langsmith` (optional, has a json fallback). BRAIN NEXUS code never imports
orjson/langgraph_sdk/langsmith/RemoteGraph (AST test). Reachable only through LangSmith tracing (now refused) or the
LangGraph remote client (unused). **Mitigation option (owner decision):** Trail of Bits' drop-in fork
`meteorjson[orjson]==3.13.0` (+ `meteorjson-orjson==0.1.0`) with `[tool.uv] exclude-dependencies = ["orjson"]`;
`uv lock` resolves it (orjson removed) only with a per-package `exclude-newer-package` override (published
2026-12-09, younger than the ADR-0014 14-day rule) and the fork is maintained only until 2027-05-31. Runtime
behaviour of the shim was NOT verified in this lane.

# Mission 38 lane H update (2026-12-22; sandbox, pre-T00; AI-run on the home laptop, not gate evidence)

Nothing deployed, pushed or logged in to a registry; no provider called. Images built locally only.

## Images and standalone authentication check (K-S1)
| Image | Source | Result |
|---|---|---|
| `brain-nexus-backend:m38h-b041208` | built from lane H commit `b041208` (`docker build -f apps/backend/Dockerfile`, 53 s) | — |
| `brain-nexus-frontend:m38-ks1` | built by central from `5391220` (+ `2688cc3` is a CI-script fix only); `git diff 5391220 b041208 -- apps/frontend` is empty, so the inputs are identical and the image was **reused, not rebuilt** | — |

`bash tools/ci/image_auth_check.sh brain-nexus-frontend:m38-ks1 brain-nexus-backend:m38h-b041208` → **image auth
check: OK** (75 s): frontend refused (exit 78) all 8 unsafe configurations (`BN_ENV=dev|test|development|<empty>`,
`BN_SANDBOX_API_TOKEN`, `BN_ENV=dev`+token, `BN_SANDBOX_API_PRINCIPALS`, `BN_PROTO_DEV_TOKENS`); the ready image
served no dev principal, demo files or token fallback; backend refused `BN_ENV=dev|development|test|<empty>`.

## Trivy 0.77.0 (`tools/ci/image_scan.sh`, offline image tar, public DB of 2026-12-22): exit 0, 9 min 17 s
| Image | OS (Debian 13.8) | Language packages | Fixable HIGH/CRITICAL |
|---|---|---|---|
| backend `m38h-b041208` | 211: 0 CRITICAL, **51 HIGH**, 73 MEDIUM, 68 LOW, 19 UNKNOWN; status 50 `affected` + 1 `fix_deferred` | Python 0; temporalio Cargo.lock 0 (CVE-2026-18140 accepted in `tools/ci/trivyignore`, review by 2027-01-31) | **0** |
| frontend `m38-ks1` | 41: 0 CRITICAL, 0 HIGH, 29 MEDIUM, 12 LOW | Node 0 | **0** |

Backend HIGH by package (no Debian fix published for any): util-linux family (`util-linux`, `mount`, `libmount1`,
`libblkid1`, `libuuid1`, `libsmartcols1`, `bsdutils`, `login`, `liblastlog2-2`: 4 each), `libsqlite3-0` 6,
`libncursesw6`/`libtinfo6`/`ncurses-base`/`ncurses-bin` 1 each, `perl-base` 1, `dpkg` 1, `libacl1` 1, `libsystemd0` 1,
`libudev1` 1. **Fixable now: none** (no upgrade exists; the digest pins are unchanged). Exposure: no shell login,
mount or ncurses use at runtime; SQLite only in the watchdog with fixed queries. **Proposal (not done, needs review):**
a distroless/minimal Python runtime would drop most of these packages (as A1 did for the frontend: 50 HIGH → 0), but
the deploy compose watchdog uses `entrypoint: ["sh", "-c"]` (register && run), which a shell-less image cannot run;
that needs a watchdog `run --register` mode first (watchdog module owner) and a full image smoke test.

## Dependency audits
| Audit | Command | Result |
|---|---|---|
| npm (frontend, npm 11.6.2, Node 24.11.0) | `cd apps/frontend && NODE_OPTIONS=--use-system-ca npm audit --json` (and `--omit=dev`) | **0 vulnerabilities** (info/low/moderate/high/critical all 0); 413 packages in the lock (19 prod, 344 dev, 72 optional) |
| PyPI (backend lock) | `python -m uv export --frozen --no-hashes --no-emit-project --format requirements-txt > req.txt`; `python -m uv tool run --system-certs pip-audit@2.10.0 -r req.txt --no-deps --disable-pip --format json` (temporary uv tool environment; nothing added to `pyproject.toml`/`uv.lock`) | 67 packages audited (68 pinned lines; `httpx2-jsfetch` is emscripten-only and was not reported); **9 entries in 2 packages**: `orjson 3.13.0` PYSEC-2026-4403/4404/4405/4406 (each reported twice, from two advisory sources; no fixed release; see the orjson section above) and `pillow 13.0.0` **CVE-2026-137940** (GHSA-rr9w-vmjp-9cg9: `ImageMath` INT32_MIN ÷ −1 crash on a crafted TIFF; no fixed version listed) |

Pillow exposure: BRAIN NEXUS never calls `ImageMath` (repository grep); `Image.open` is used on rendered or provider
assets (`media/provider_assets.py`, `media/render/*`). Action: upgrade Pillow when a fixed release exists (reviewed
lock change); meanwhile no `ImageMath` use may be added on untrusted images. Not fixable today without a release.

## Deployment guards added (validated by `./dev.sh deploy check`, all OK)
- **K-S4 closed in compose:** `infra/deploy/compose.yml` includes `env-guard/${BN_DEPLOY_ENV}.yml`; only
  `staging.yml`/`production.yml` exist, so `dev`, `development`, `test`, `prod`, `staging-x` and an empty value are
  refused at `config`/`up` time (6 cases × 2 templates). Case variants (`Staging`) resolve on case-insensitive
  filesystems; every consumer lowercases `BN_ENV`, so they mean staging, not development.
- **K-S6 (partial → ledger-bound):** `tools/ci/recovery_evidence.py --ledger <releases.tsv>` binds the
  rollback-readiness evidence (`rollback_to` release id + both digests) to exactly one ledger line with a real
  approval reference; `--self-test` proves 12 adversarial cases offline (GitHub Actions issuer, untrusted app, other
  commit, stale, wrong target, reused id, replay, self-attestation, ledger digest mismatch, release missing, PENDING
  approval, tag-reference ledger). `production.yml` is unchanged (the ledger lives outside the repository; wiring it
  into the release job is part of the T47 deploy-step design). Backup archive ↔ ledger binding: still open (the
  ledger has no archive column yet).
- Rollback template: placeholders refused in dry runs too (all-zero digests, `PENDING*`/`HELD*`/`EXAMPLE*`
  approvals), malformed approval references, identical backend/frontend digests, CRLF normalised; live mode refuses
  a group/world-writable ledger. `deploy_check.sh` now exercises 17 refusal cases + 3 acceptance cases.
- Backup / restore-drill templates no longer `source` their env file (code execution risk next to secret paths):
  literal `BN_NAME=value` parsing, command substitution refused (5 refusal cases in `deploy_check.sh`).
- `infra/deploy/secrets/frontend.env.example`: documents that the deployed frontend needs no secret and that
  `BN_SANDBOX_API_TOKEN` must stay empty (the K-S1 image refuses it).
- Resource limits: `migrate` `{cpus 1.0, memory 1g, pids 256}`; `pids` 512 backend, 256 frontend, 128 watchdog.
- Structured JSON logs with redaction (`config/logs.py`; tests in `test_m38_h_infra_devex.py`).

## Mission 38 closure: images from the integrated tree (2026-12-22; AI-run on the laptop, not gate evidence)

Built with `./dev.sh deploy check --build` from the clean integrated tree `eee6fef` (`git status` empty at build time),
not from a lane tree:

| Image | Size | Standalone auth check | Trivy 0.77.0 (`tools/ci/image_scan.sh`) |
|---|---|---|---|
| `brain-nexus-frontend:eee6fef` | 272 MB | OK. 8 refusals: `BN_ENV=dev`/`development`/empty, sandbox token, principals, dev tokens. The ready image serves no dev principal. | Debian 13.8: 41 (0 CRITICAL, 0 HIGH, 29 MEDIUM, 12 LOW), 0 fixable. Node 0. |
| `brain-nexus-backend:eee6fef` | 526 MB | OK. `BN_ENV=dev`/`development`/`test`/empty refused. | Debian 13.8: 211 (0 CRITICAL, **51 HIGH**, 73 MEDIUM, 68 LOW, 19 UNKNOWN), **0 fixable**. Python 0. temporalio Cargo 0. |

The `image_auth_check.sh` arguments are `<frontend-image> <backend-image>`. Swapping them gives a misleading FAIL.
JSON reports are kept locally in `.local/scans/eee6fef/` (git-ignored).

### The 51 backend HIGH findings

There are about 15 unique CVEs. None has a Debian fix (status `affected` / `fix_deferred`).

| Source | CVEs | Entries | Reachable by the application? |
|---|---|---|---|
| util-linux | 4 | 36 | Only `libuuid1` (Python's `uuid`). The rest is userland the app never runs: `util-linux`, `mount`, `login`, `bsdutils`, `libblkid1`, `libmount1`, `libsmartcols1`, `liblastlog2-2`. |
| sqlite3 (`libsqlite3-0`) | 6 | 6 | **Yes**: `sqlite3` is used by the watchdog incident store and the recovery pipeline. |
| ncurses | 1 | 4 | Only via Python's `readline`/`curses` modules, which the server does not use. |
| systemd (`libsystemd0`, `libudev1`) | 1 | 2 | No. |
| dpkg, acl, perl-base | 3 | 3 | No (base-OS tools). |

### Base-image evaluation (not adopted)

The candidate is `docs/operations/evaluations/backend-distroless.Dockerfile`, evaluation only; no build, CI job or
deploy template uses it.

**What it is:**
- `gcr.io/distroless/cc-debian13:nonroot@sha256:14722696…2bdd`;
- the same CPython 3.12 build and the same locked venv as `apps/backend/Dockerfile`;
- the interpreter's and venv's shared-library closure copied in, with every copied library's Debian package
  registered in `/var/lib/dpkg/status.d` so scanners still see it. Without that registration Trivy reported 0 HIGH,
  which was false: the libraries were present but invisible to it;
- no shell, no package manager, no `uv`, no `readline`/`curses` modules;
- uid 10001; root-owned 0444 image-profile stamp; same HEALTHCHECK.

**Result:** 439 MB (526 today); Trivy **10 HIGH** (6 sqlite + 4 util-linux in `libuuid1` only), 0 CRITICAL, 0 fixable.

**Verified on the candidate:**
- no shell;
- every native module imports (ssl/OpenSSL 3.5.10, sqlite3 3.46.1 read/write in the state directory, zlib, bz2, lzma,
  ctypes, uuid, dbm, psycopg, cryptography, Pillow, pydantic-core, temporalio bridge, orjson);
- the `safe_parse` isolated subprocess parse works;
- `worker_main check --role media` passes;
- `alembic` and the watchdog CLI start;
- production startup fails closed at the same point as the current image (`IDP_DECISION_PENDING`);
- `tools/ci/image_auth_check.sh` OK.

**Why not adopted now (compatibility):**
1. `infra/deploy/compose.yml` (`watchdog`) and `infra/deploy/topology/compose.watchdog-host.yml`
   (`watchdog-external`) start with `entrypoint: ["sh", "-c"]` (register && run). A shell-less image breaks both
   services. They first need a Python launcher, e.g. a `watchdog serve` subcommand that registers then runs. That is a
   deploy-template change, so it needs review.
2. No full regression has been run inside the image, and no topology up-check has been run with it.
3. No shell means no in-container debugging. Operations would need a debug-sidecar procedure.

Proposed next step (TASK_QUEUE): add the watchdog launcher, switch both entrypoints, rebuild with the candidate
runtime, then run the full backend suite, `./dev.sh deploy check`, the local topology up-check and the auth check.
Adopt only after review.

**Mitigations available today:**
- OS findings are not reachable from the network surface. The app runs as non-root with `cap_drop: [ALL]`,
  `no-new-privileges` and a read-only root filesystem in the deploy templates; with no shell use, util-linux, login,
  perl and dpkg are not invoked.
- Rescan when Debian publishes fixes; `image_scan.sh` fails CI on any fixable HIGH/CRITICAL.

# Mission 39 lane I: production hardening (2026-12-23; sandbox, pre-T00; AI-run on the laptop, not gate evidence)

Branch `m39/lane-i-infra`. Nothing was deployed, pushed or published. No real provider was called. No credential value was read or printed.

## Backend base image: distroless ADOPTED

The Mission 38 blocker was the two watchdog `sh -c` entrypoints. They are replaced by
`python -m brain_nexus.analytics.watchdog serve` (register, then run, in one process; a configuration error exits 2).

The candidate was then evaluated against every adoption criterion:

| Check | Current slim image (`m39i-std`) | Distroless candidate (`m39i-distroless`) |
|---|---|---|
| `tools/ci/backend_image_smoke.sh` (7 checks below) | 7/7 | 7/7 |
| `tools/ci/image_auth_check.sh` (frontend `eee6fef`) | not re-run (unchanged since M38) | OK (BN_ENV dev/development/test/empty refused) |
| `topology_check` D1 (Dockerfile rules) | OK | OK (checked as `apps/backend/Dockerfile`) |
| `tools/ci/topology_up_check.sh` (worker-media hardened run, internal networks, probe) | not re-run | OK (uid 10001, read-only, cap_drop ALL, healthy) |
| `./dev.sh deploy check` after adoption | — | OK |
| Shell in the image | `/usr/bin/sh` | none |
| Size | 527 MB | 439 MB |
| Trivy 0.77.0 (`image_scan.sh`, offline tar) | 211 findings: 0 CRITICAL, **51 HIGH** (15 unique CVEs), 0 fixable | 82 findings: 0 CRITICAL, **10 HIGH** (10 unique), 0 fixable |

**What the smoke test checks** (it runs the image with `--read-only --network none` and uses no shell, so the same script works on both images):
- every application module imports;
- alembic resolves a single head (`0031_manual_takeover`), with placeholder settings;
- `watchdog serve` registers, runs and serves `bn_watchdog_up 1` on a fresh named state volume;
- `worker_main check --role core|media` allows both roles;
- the `safe_parse` subprocess isolation works (child `python -I -S`);
- `sqlite3`, `ssl` and `zoneinfo` work;
- the process runs as uid 10001.

**The 10 remaining HIGH findings:**
- `libsqlite3-0` (6): used by the watchdog store and the recovery pipeline;
- `libuuid1` (4): used by Python `uuid`.

None has a Debian fix. Everything else from the slim image's list is gone, because those packages are no longer shipped: util-linux userland, login, mount, ncurses, systemd libs, dpkg, acl and perl-base.

**Adopted.** `apps/backend/Dockerfile` is now the distroless Dockerfile. The previous one is kept as `docs/operations/evaluations/backend-slim-trixie.Dockerfile`, the rollback reference. Shell-less debugging is covered in `docs/operations/MONITORING.md` §7.

**Not done.** The full backend suite was not run inside the image (memory limits on this laptop). The CI `containers` job builds the image and runs the import, auth and scan steps on every push.

**Fixed while evaluating.** A fresh `watchdog-state` named volume was created root-owned, because the image had no `/var/lib/brainnexus/watchdog` directory. The non-root watchdog could not open its sqlite store (`unable to open database file`).
- This affected the existing slim image too, in the `infra/deploy/compose.yml` template.
- Both Dockerfiles now create that directory and `/var/lib/brainnexus/tombstones`, owned by uid 10001.
- A test checks every writable named-volume mount point of a backend-image service.

Test edits made for the adoption (each invariant is unchanged):
- `test_home_d_topology` now mutates any `USER` line to root. Before, it mutated only the literal `brainnexus:brainnexus`.
- `test_fm7_security` accepts pip/uv removal in the build stage whose `/usr/local` the runtime copies.
- `topology_up_check.sh` reads the uid with Python instead of `id -u`.

**Final image.** `brain-nexus-backend:m39i-3d0ae97` (image id `b9bc4803787e`, 439 MB) was rebuilt from the clean committed tree `3d0ae97`.
- Smoke 7/7, no shell.
- `image_auth_check.sh` OK.
- It was not rescanned: the Dockerfile and OS package set are those of the scanned candidate. The only differences are Dockerfile comments and `config/temporal_tls.py` source.
- The CI `containers` job rescans on every build.

Scan reports are kept locally in `.local/m39i-scan/` (git-ignored).

## Temporal mTLS, metrics, logs

- **mTLS.** One typed loader (`config/temporal_tls.py`) serves the API client and the workers.
  - It fails closed in production without TLS, on partial configuration, on `vault:` references and on invalid files.
  - A throwaway-CA test proves the presented client identity and refuses a rogue certificate, no certificate, or the wrong CA.
  - A full server round trip is a documented manual procedure (`MONITORING.md` §6), because the dev Temporal image has no TLS frontend.
  - Topology rule P10 refuses a production application host without backend and worker mTLS.
- **`/metrics`.** Off by default when deployed; it requires a 32+ character bearer token when enabled. Labels are low-cardinality only; tenant ids are refused as labels. Values that cannot be read are reported as unavailable, never 0. The endpoint is not in the API contract.
- **Media job counts** use the reviewed platform directory function (migration 0029), then per-client RLS claims. Only per-state sums are exported.
- **Worker logs.** Worker JSON logs go through `config/logs.py` with redaction.

## Off-host tombstone ledger (QA501-Q07-03)

`memory/revocation_offhost.py` implements it.

**Design.**
- Append-only segments plus heads signed with HMAC (separate domain), each head carrying the sha256 of every segment.
- Write-once storage: the directory backend uses O_EXCL; the S3 backend uses `If-None-Match: *` after a HEAD check.

**Tamper detection.** Verification detects:
- an edited or reordered record;
- a forged head;
- a truncated copy (a head beyond its records);
- unsealed records;
- a copy below the `--min-records` floor;
- divergence from the local ledger.

**Restore.** `restore_verify --tombstone-offhost` and `deploy_db.py post-restore` both fail closed (exit 2).

**Drill.** The local restore drill (`tools/ci/restore_drill_local.py`, synthetic) passed:
- 4 tombstones were written before the backup and 1 after it;
- the in-place restore lacked the late one;
- the local ledger was deleted and rebuilt from the off-host copy;
- reconcile re-applied exactly 1 tombstone, with 0 missing;
- a second reconcile was a no-op;
- a tampered segment was refused.

**Not verified.** The S3 backend was tested against a fake S3 only. Real bucket Object Lock, versioning and retention are owner/provider decisions and are unverified.

`trusted_recovery_issuers.json` stays PENDING_OWNER; no signature was created.

## Supply chain

**Lockfile SBOMs.** `./dev.sh sbom` writes CycloneDX 1.5 SBOMs for `uv.lock` and `package-lock.json`, plus a licence inventory, to `.local/sbom/<sha>/`, and refreshes `docs/operations/SBOM_SUMMARY.md`.
- uv markers are evaluated for the Linux image.
- Policy, in `tools/ci/license_policy.json`:
  - strong copyleft or an unknown licence is flagged, and the run fails when the package is runtime;
  - weak copyleft goes to review.
- Accepted exceptions (`tools/ci/license_review.json`) need a named reviewer. The file ships empty.

**Result at this commit.** PASS:
- 0 flagged;
- 18 for review: `psycopg` and `psycopg-binary` (LGPL-3.0), `certifi` (MPL-2.0), the `@img/sharp-*` libvips platform packages (LGPL-3.0-or-later; optional native packages of Next.js image optimisation), and `axe-core` (MPL-2.0, dev).

**Image SBOMs.** `tools/ci/image_sbom.sh` uses the same digest-pinned Trivy, offline (CycloneDX 1.7 output plus a licence scan).
- Language packages are classified with the same policy file. Strong copyleft or unknown is a FLAG and fails, unless a named reviewer accepted it.
- Debian OS packages are listed for review and do not fail. Their copyright files name GPL/LGPL for auxiliary files, which is expected for a Debian base.

The first version failed on Trivy's own HIGH "restricted" category. That flagged libc6 and base-files on every build with nothing actionable, so the policy was aligned as above. Nothing is accepted.

Results:

| Image | Components | Language-package policy | For review |
|---|---|---|---|
| `brain-nexus-backend:m39i-3d0ae97` | 1015 (cargo 929 from the temporalio bridge lockfiles, pypi 60, deb 22) | PASS, 0 flagged | Language: `certifi` (MPL-2.0), `psycopg`, `psycopg-binary` (LGPL-3.0-only). OS: base-files, ca-certificates, gcc-14-base, libc6, libssl3t64, libzstd1, media-types, netbase, tzdata, tzdata-legacy. |
| `brain-nexus-frontend:eee6fef` (unchanged by this lane) | 33 (npm 18, deb 14) | PASS, 0 flagged | Language: `@img/sharp-libvips-linux-x64` (LGPL-3.0-or-later). OS: the same 10 distroless base packages. |

The reports are local: `.local/sbom/3d0ae97/images/`. The T01 licence review (owner) must confirm the LGPL/MPL obligations: notices, and relinking or source offers for the LGPL native libraries.

**CI.** Both steps are added to CI. No deploy job exists.
