# Configuration separation: development · test · staging · production (Mission 38 lane H, 2026-12-22)

Sandbox, pre-T00 · AI audit of `apps/backend/src/brain_nexus/config/{environment,settings}.py`, `workflows/worker_main.py`,
`apps/frontend/src/lib/dev-principal.ts` + `instrumentation.ts`, both Dockerfiles, `infra/deploy/**` and `dev.sh`.
Not independent review. Names only; no value appears here. Companion of `CONFIGURATION.md` (sources and precedence).

## 1. How the environment is decided
| Process | development | test | staging | production |
|---|---|---|---|---|
| backend (API, migrate, core worker) | `BN_ENV=dev` exported by `./dev.sh`; unset in a checkout = development | `BN_ENV=test` (`./dev.sh test backend`, conftest) | compose `environment: BN_ENV: ${BN_DEPLOY_ENV}` | same |
| backend **image** | — | — | image `ENV BN_ENV=production` + root-owned stamp `/etc/brain-nexus/image-profile=production`: `dev`/`development`/`test`/empty refused at start (K-S1, `refuse_dev_env_in_production_image`) | same |
| frontend | `BN_ENV=dev` set by `./dev.sh frontend`; Playwright sets its own | e2e configs | compose `BN_ENV: ${BN_DEPLOY_ENV}` | same |
| frontend **image** | — | — | build profile `production` + `ENV BN_ENV=production`; `instrumentation.ts` exits 78 unless `BN_ENV` is `production`/`staging` (K-S1) | same |
| deploy compose | — | — | `BN_DEPLOY_ENV` must be `staging` or `production`: `include: env-guard/${BN_DEPLOY_ENV}.yml` (only those two files exist) refuses anything else at `config`/`up` (**K-S4**, lane H) | same |
| dev helpers (`./dev.sh idp`, `./dev.sh workers`, dev IdP env loading) | allowed | — | refused (`require_dev`) | refused |
| dev OIDC provider script | allowed (loopback only) | tests | refused by the script | refused |

## 2. Where values come from
| Layer | development | test | staging / production |
|---|---|---|---|
| process environment | wins | wins | the only source (platform/secret-manager injection, compose `environment:` > `env_file:`) |
| root `.env` | read + exported for unset names; may only declare `BN_ENV=development` | off (`BN_CONFIG_FILES=0`) | never read |
| `.local/provider.env` (legacy) | read + exported | off | never read |
| `infra/compose/.env` (POSTGRES_* only) | read, never exported | only an explicit `BN_COMPOSE_ENV_FILE` (throwaway cluster) | never read; `BN_COMPOSE_ENV_FILE` refused |
| `.local/sandbox.env` | read by `dev.sh` only (sandbox DB/audit/dev-token secrets) | — | does not exist |
| `.run/idp.env` | written by `./dev.sh idp up`; parsed literally by `dev.sh` (allowlisted `BN_OIDC_*`, loopback issuer) | — | never |
| deploy files | — | — | `/etc/brain-nexus/deploy.env` (compose interpolation), `backend.config.env` (non-secret), `secrets/*.env` (0600, outside the repo; names in `infra/deploy/secrets/*.env.example`) |

## 3. Settings matrix (✓ allowed/used · ✗ refused at start · — not applicable)
| Setting | dev | test | staging | production | Enforced by |
|---|---|---|---|---|---|
| `BN_PROTO_DEV_TOKENS` (static bearer tokens) | ✓ (`dev.sh`) | ✓ (conftest) | ✗ | ✗ | `settings._deployed_checks`; API uses `RefuseBearerAuthenticator`; workers' guard |
| `BN_TEST_PG_DISPOSABLE`, `BN_COMPOSE_ENV_FILE`, `BN_SANDBOX_RESET_CONFIRMED` | ✓ | ✓ | ✗ | ✗ | `FORBIDDEN_WHEN_DEPLOYED`, worker guard `DEV_ONLY` |
| frontend `BN_SANDBOX_API_TOKEN`, `BN_SANDBOX_API_PRINCIPALS`, `BN_PROTO_DEV_TOKENS` | ✓ | ✓ | ✗ (exit 78) | ✗ (exit 78) | `unsafeAuthConfig` (instrumentation), `sessionOnly` ignores them; `secrets/frontend.env.example` keeps them empty |
| database | fixed `bn_sandbox_dev` (persistent, protected) | fixed `bn_proto_test` (disposable, only on a cluster without a protected DB) | `BN_DB_NAME` required; must not be the test DB | same | `settings.load_settings`, `bootstrap.assert_disposable_cluster` |
| `REQUIRED_WHEN_DEPLOYED` (PG host/port/db/roles, app password, audit key + id, Temporal target/namespace, object store, watchdog URL) | defaults | defaults | required | required | `_deployed_checks` |
| loopback `BN_PG_HOST` / `BN_TEMPORAL_TARGET` / `BN_OBJECTSTORE_ENDPOINT` | ✓ | ✓ | ✓ | ✗ | `_deployed_checks`; worker guard (Temporal) |
| audit key id starting `dev-` | ✓ | ✓ | ✗ | ✗ | `_deployed_checks` |
| `BN_PROVIDER_REAL_ENABLED≠0` | API ✓ (still gated by records + cap 0); workers ✗ | same | API ✓ (gated); compose pins `"0"` | ✗ (HOLD) | `_deployed_checks`, compose `environment:`, worker guard (every env), topology P7 |
| `BN_LIVE_PUBLISHING` truthy | ✗ | ✗ | ✗ | ✗ | backend startup (`backend.config.env.example` header), worker guard |
| LangSmith/LangChain tracing flags or keys | ✗ | ✗ | ✗ | ✗ | `refuse_external_tracing` (API, workers), compose pins off |
| `BN_TEMPORAL_DISPATCH` | default `inprocess`; `queue` opt-in (`./dev.sh workers`) | default `inprocess` | must be `queue` | must be `queue` | `load_worker_config(for_api=True)` |
| Temporal mTLS (`BN_TEMPORAL_TLS_*`) | optional | optional | all three or none | required for workers | worker guard |
| worker credentials (provider/publish keys, DB admin; media: any DB/audit setting) | ✗ | ✗ | ✗ | ✗ | `worker_main.guard` (exception: the publisher worker alone holds the token vault key, Mission 44); `./dev.sh workers` starts them with `env -i` + allowlist |
| OIDC `http://` loopback issuer/redirects | ✓ (dev IdP) | ✓ | ✗ (https only) | ✗ | `core/oidc.py` `_https_url(allow_http_loopback=not deployed)` |
| no IdP configured | dev tokens | dev tokens | ✗ `IDP_DECISION_PENDING` | ✗ | `core/oidc.py` |
| MFA privileged-role list reduced | ✓ | ✓ | ✗ | ✗ | identity readiness (FM-7) |
| `BN_LOG_FORMAT` / `BN_LOG_LEVEL` | json (default) / text | nothing installed unless set | json | json | `config/logs.py` (invalid values refused) |
| `NEXT_PUBLIC_*` | never secrets | never secrets | never secrets | never secrets | review rule + secret scan |
| root `.env` `BN_ENV≠development` | ✗ | — | — | — | `resolve_sources` |

## 4. Fail-closed checks added in this lane
- **K-S4** compose-time allowlist for `BN_DEPLOY_ENV` (`infra/deploy/env-guard/`), proven by `deploy_check.sh`
  (`dev`, `development`, `test`, `prod`, `staging-x`, empty refused for both templates).
- `dev.sh` development helpers refuse a shell whose `BN_ENV` (or root `.env` `BN_ENV`) is not development.
- `.run/idp.env` loader: allowlisted names only, loopback `http://` issuer only, no duplicates or control characters,
  never `eval`/`source`.
- Backup / restore-drill templates read their env file literally (no code execution); rollback template refuses
  placeholder ledgers and approvals.
- `BN_LOG_FORMAT` / `BN_LOG_LEVEL` invalid values refused.

## 5. Remaining gaps (not fixed here)
- `BN_ENV` case variants (`Staging`) pass the compose guard on case-insensitive filesystems; harmless (lowercased
  everywhere) but Linux hosts are case-sensitive anyway.
- The deploy `backend.config.env` is not schema-validated as a whole (unknown names are ignored, not refused);
  `./dev.sh config check` reports names and sources only. Proposal: a deploy-time allowlist of backend config names.
- Workers (`worker_main.py`, lane B) and the watchdog do not yet install the JSON log handler (`config/logs.py`);
  the API does.
- Temporal server image/healthcheck and TLS remain operator decisions (D-8, T13).
