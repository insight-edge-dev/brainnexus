> **PROTOTYPE — not the official baseline; not evidence for any task/gate; promote only via T02/T04/T05 after T00.**
>
> T00 is not signed. This is sandbox preparation under the T00 fallback ("Start sandbox without credentials; do not enable live side effects"). It does not complete T01/T02/T04/T05 or any other task. Every ADR it follows (0001–0004, 0006, 0016–0018, 0020) is **PROPOSED**.

# Backend foundation prototype (BRAIN NEXUS 5.0.2-RC4)

## Layout
```
pyproject.toml / uv.lock   Python ==3.12.*, exact pins, uv exclude-newer 2026-12-04 (ADR-0014: releases >=14 days old)
alembic.ini, migrations/   one migration, 0001_initial (tables, FORCE RLS, policies, grants, append-only triggers)
(../../packages/schemas/)  generated JSON Schemas + VERSION (scripts/export_schemas.py)
(../../packages/contracts/) openapi.json, the single authoritative API contract (scripts/export_openapi.py)
scripts/                   export_schemas.py [--check], bootstrap_db.py [--teardown]
src/brain_nexus/
  config/settings.py       env-only settings; refuses BN_ENV outside dev/test; live publishing cannot be enabled
  core/contracts.py        K01 envelope, Scope, Route, Ack/Error, PublishRequest, ... (ADR-0016)
  core/authz.py            dev-only static bearer-token STUB -> Principal; exact scope match; deny by default
  core/audit.py            per-tenant HMAC-SHA256 hash chain (ADR-0018 HMAC layer only)
  core/evidence.py         gate evidence validator; rejects every reference synthetic marker
  core/production.py       production-action gate: only ever DENY or HOLD
  infra/                   SQLAlchemy 2 models, RLS-scoped transactions, bootstrap of bn_proto_test
  connectors/provider_gateway.py  ADR-0017 order; MockProvider (synthetic); real adapters = disabled stubs
  publishing/gate.py       publish authorization + sandbox mock delivery
  agents/draft_graph.py    bounded LangGraph StateGraph (no checkpointer)
  workflows/               ContentTaskWorkflow + activities + worker (task queues `proto-*`)
  memory/repository.py     per-brand memory (pgvector) behind authz + RLS
  app.py                   FastAPI: GET /healthz, POST /v501/tasks
  tests/                   pytest suite
```
`agents`, `prompt_registry` and `publishing` follow the Bible T02 module names. `prompt_registry` is an empty placeholder.

## How to run
You need the local compose stack running (Postgres 16 + pgvector at 127.0.0.1:5432, Temporal dev server at 127.0.0.1:7233 with namespace `brain-nexus-dev`).
```
uv sync --system-certs                          # per-command system trust store (B-18 AVG interception)
# From the repo root (the only supported way): the suite drops/recreates the disposable bn_proto_test
./dev.sh test backend          # throwaway Postgres container; sets BN_TEST_PG_DISPOSABLE=1
uv run --system-certs python scripts/export_schemas.py --check
```
Two database targets, selected by `BN_ENV` (`config/settings.py`): `dev` → the persistent sandbox `bn_sandbox_dev`
(roles `bn_sandbox_owner`/`bn_sandbox_app`, managed by `scripts/sandbox_db.py` via `./dev.sh sandbox …`), `test` →
the disposable `bn_proto_test` (roles `bn_proto_owner`/`bn_proto_app`). Destructive setup (`infra/bootstrap.py`
`recreate_database`/`teardown`) fails closed unless the target is non-persistent, `BN_TEST_PG_DISPOSABLE=1` is set and
the cluster holds no persistent database (`bn_sandbox_dev` or any database commented `bn:persistent`); pytest then stops
with exit 4 before touching anything. Admin credentials come from `BN_COMPOSE_ENV_FILE` (default: the repo's git-ignored
`infra/compose/.env`). Tests generate an ephemeral app-role password, audit HMAC key and dev tokens in memory.

The sandbox audit chain supports key rotation (`core/audit.py`): rows under a retired key are accepted only when an
HMAC'd `audit.key_rotated` record pins their range, head hash and content digest. `SandboxState` persists the sandbox
API's process state to `BN_SANDBOX_STATE_FILE` when set (`./dev.sh` uses `.local/data/sandbox_state.json`).

## What each invariant test proves
| AGENTS.md invariant | Test(s) | Proof |
|---|---|---|
| Disabled platforms cannot publish | `test_publishing::test_every_platform_disabled_or_live_off` | Loops over every platform in reference `growth_v46.PLATFORMS`, plus unknown ones, in both modes. Platforms outside the planning scope → `PLATFORM_DISABLED`. WhatsApp/YouTube live → `LIVE_PUBLISHING_OFF`. A platform kill switch also denies. |
| Cross-brand memory access denied | `test_memory.*` | The app layer denies other-brand, other-tenant and agency (no brand) access. The RLS layer returns 0 rows when raw SQL asks for another brand, returns nothing with no brand claim, and fails a cross-brand INSERT on WITH CHECK. |
| Unauthorized actor denied | `test_api_authz.*`, `test_publishing::test_unauthorized_actor_denied` | Missing, malformed or unknown token → 401. Foreign tenant, other brand, wildcard scope or actor mismatch → 403. The tasks table is unchanged after a denial. A missing `publisher` role → FORBIDDEN. |
| Unapproved paid call denied | `test_provider_gateway.*` | Unapproved provider → `PROVIDER_NOT_APPROVED`. Approved provider with cap 0 → `NO_APPROVED_SPEND_CAP`. Ten invalid cap claims (self-approved, synthetic, expired, wrong scope/provider, etc.) are denied. Even a forged valid cap hits `RealProviderDisabled`. 0 real adapters built, and the denial is audited. |
| Unapproved production action denied | `test_production.*` | No approval, or a synthetic, non-human, self-approved, unbound or expired approval → DENY. A fully approved action is still HOLD and never ALLOW. Settings refuse `BN_ENV=production` and `BN_LIVE_PUBLISHING`. |
| Duplicate execution never double-publishes | `test_publishing::test_duplicate_*`, `test_concurrent_duplicates_deliver_once`, `test_held_item_can_proceed_*`; API duplicate/409 | Same key → 1 delivery, including with 8 concurrent threads. Same key with a different asset → `IDEMPOTENCY_CONFLICT`. |
| Synthetic evidence rejected by gates | `test_publishing::test_synthetic_evidence_*`, `test_sandbox_receipt_cannot_satisfy_a_gate`, `test_production::test_synthetic_evidence_denied`, `test_provider_gateway::test_mock_path_*` | Rejects `MOCK-`, `VERIFIED_SYNTHETIC_ONLY`, `SYNTHETIC_SANDBOX_ONLY`, `SYNTHETIC TEST ONLY`, `synthetic: true`/missing/non-bool, `synthetic-receipt` (a ref the reference wrongly accepts) and nested refs. Mock provider results and sandbox receipts never pass. |
| Failed tasks recover per contract | `test_workflow::test_failed_activity_recovers_*` | On the real local Temporal server, `generate_draft` fails twice and succeeds on attempt 3. There is exactly 1 reservation and 1 settle. A spend denial is non-retryable and fails closed. |
| (extra) FORCE RLS as non-superuser | `test_rls.*` | All 13 tenant tables are ENABLE+FORCE. Both roles are NOSUPERUSER/NOBYPASSRLS. The owner role sees 0 rows without a claim (FORCE binds the owner). The claim does not leak after commit. A cross-tenant write fails. |
| (extra) Append-only audit/spend ledger | `test_rls::test_append_only_*` | The app role has no UPDATE/DELETE grant (permission denied). A trigger blocks UPDATE/DELETE/TRUNCATE for the owner and the superuser. The HMAC chain detects tampering, a wrong key and deletion. Audit fails closed without a key. |
| (extra) Contracts | `test_contracts.*` | Rejects extra fields, camelCase aliases, missing required-nullable fields, bad timestamps (no ms or Z, offsets, µs, epoch, bool, naive), occurred>received, property without brand, and generation <1. Checks that `contracts/` is up to date. |

## Known gaps (prototype)
- AuthN is a static dev-token stub. There is no OIDC/session, token expiry or rotation.
- Only K01 plus a few shapes are typed. There are no K02–K24 models, no v501/v502/legacy adapters and no OpenAPI parity tests (T04 scope). `POST /v501/tasks` is **not** one of the 52 reference `/v501` operations.
- ADR-0018: HMAC chain only. There are no Ed25519 signatures and no vault: the dev key comes from env. Kill switches have no audited flip API.
- Spend: one synthetic cap from env. There is no rate-card/price_version model, no IR10-B `ATTEMPT_STARTED` record, no ambiguous-outcome reconcile path, and no 100+ process concurrency test. A `generate_draft` retry *after* settle would fail; it needs per-attempt ids.
- Publishing: sandbox delivery runs inside the DB transaction. A real adapter would need an outbox plus receipt reconciliation. ADR-0020 claim ledger items (a), (e), (f) and (g) are not modelled.
- Memory: no retention or deletion, no embeddings model (fixed 8-dim vectors) and no ANN index.
- `langsmith` is installed only as a transitive dependency of `langchain-core`. It is never imported, and tracing is forced off in tests.
- Only the upgrade path is exercised. The downgrade exists but is not tested.

## Promotion path
1. T00 signed (owner, reviewers, H0).
2. T02 creates the official skeleton. Code is ported in reviewed PRs, not copied wholesale.
3. T04: L00 decides the ADR-0016 open questions, then the contracts are frozen with parity tests.
4. T05: DB/RLS with a reversible migration and restore tests.
5. Each step needs mapped requirement IDs, an evidence file and named independent reviewer sign-off per the AGENTS.md DoD.

Test output in `TEST_RESULTS.txt` is a prototype run only and is **not gate evidence**.
