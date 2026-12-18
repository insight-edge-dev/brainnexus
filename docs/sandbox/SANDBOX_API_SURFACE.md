# Sandbox API surface: provisional shared contract (coordinator-owned)

**Status:** PROVISIONAL sandbox contract (ADR-0021). It is **not** T04, and it is **not** parity with the 52 reference `/v501` operations. The `/sandbox/v1` prefix exists so it can never be mistaken for them. Only the coordinator changes this file. Backend and frontend agents propose changes in their final report.

## Conventions (ADR-0016/0025)
- JSON, snake_case, RFC 3339 UTC timestamps with milliseconds and `Z`. Unknown request fields → 422.
- `Authorization: Bearer <dev token>` (dev-only static tokens from env). **Scope always comes from the token's actor.** A `brand_id`/`property_id` in a request is accepted only if it is inside the actor's scope; otherwise 403 `SCOPE_DENIED`. There is no tenant header.
- `X-Correlation-ID`: the client sends a UUID, the server echoes it, or generates one if it is missing. It goes into every audit row and every workflow memo.
- `Idempotency-Key` header is required on every POST. A replay with the same key and body returns the original result. A replay with the same key and a different body → 409 `IDEMPOTENCY_CONFLICT`.
- Error body (ErrorV41 field set): `{ "error_code": "UPPER_SNAKE", "message": str, "correlation_id": str, "retryable": bool, "details": object|null }`.
- Every response object that carries data from a mock provider or sandbox approval has `"synthetic": true`.
- Lists use `{ "items": [...], "next_cursor": str|null }` with `?limit=` (≤100) and `?cursor=`.

## Endpoints
| Method + path | Purpose |
|---|---|
| GET `/healthz` | liveness (no auth) |
| GET `/sandbox/v1/system/health` | db, temporal, objectstore, worker heartbeat, watchdog last-seen, plus the global flags `{production:"HOLD", live_publishing:false, paid_usage:false, spend_cap_minor:0}` |
| GET `/sandbox/v1/context` | actor, role, allowed tenant/brands/properties (Scope objects) |
| GET `/sandbox/v1/brands` | brands in scope: voice summary, memory item count |
| GET `/sandbox/v1/channels` | per brand: channels with `platform` (whatsapp_channel \| youtube \| other platforms), `planning_scope` bool, `live_enabled` false, `state` |
| POST `/sandbox/v1/content-requests` | body `{brand_id, property_id, platform, channel_id, brief, format}` → 202 `{request_id, workflow_id, status}`; starts the Temporal workflow |
| GET `/sandbox/v1/content-requests` / `{id}` | status + `steps[]` timeline `{step, status, started_at, finished_at, agent_role, error_code}`, draft, claim check, approval, assets, receipt, metrics, optimization proposal |
| GET `/sandbox/v1/workflows/executions` | Temporal executions (id, type, status, attempt, started/closed) |
| GET `/sandbox/v1/agents` | sandbox agent subset: role id, name, capabilities, allowlisted tools, status, last run |
| GET `/sandbox/v1/approvals` | pending/decided approval items: asset_hash, regulated flag, hold reason |
| POST `/sandbox/v1/approvals/{id}/decision` | `{decision: approve\|reject, asset_hash, note}`. Only an actor with the `sandbox_approver` role. Records `synthetic: true`, `approver_kind: "SANDBOX_SYNTHETIC"`. A hash mismatch → 409. Signal items → 409 `SIGNAL_HOLD`. |
| GET `/sandbox/v1/media/{asset_id}` / `{asset_id}/content` | metadata (sha256, bytes, mime, tenant/brand owner, storage key) / bytes (scope-checked) |
| GET `/sandbox/v1/receipts` | mock publishing receipts (`synthetic: true`, `delivery: "SANDBOX_NO_EXTERNAL_CALL"`) |
| GET `/sandbox/v1/spend` | cap, reserved, settled, denied attempts, per provider (all mock) |
| GET `/sandbox/v1/audit` | audit rows + `chain_valid` bool from HMAC chain verification |
| GET `/sandbox/v1/calendar` | scheduled synthetic slots per channel (no live scheduling) |

## Sandbox approval and publishing rules
- A sandbox approval can only ever lead to a **sandbox mock receipt**. The real publish path still denies everything (live OFF), and synthetic evidence can never satisfy a gate or a real publish.
- Regulated properties (ADR-0020) need an approval of the exact asset hash. Buy/sell signal content stays HOLD and can't be approved.
- One delivery per idempotency key, even under concurrency.

## Generation
The backend exports `packages/contracts/openapi.json` (the single authoritative copy; monorepo layout on `integration/monorepo-sandbox`) (deterministic, sorted keys) with `scripts/export_openapi.py`. The frontend generates its types from that file with a pinned generator (`npm run gen:api`). CI-style check: regenerate, then `git diff --exit-code`.
