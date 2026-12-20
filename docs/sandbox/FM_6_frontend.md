# FM-6 — Frontend functional review and completion (final mission lane fm-6-frontend)

Sandbox, pre-T00. Production HOLD, live publishing OFF, paid execution OFF. Scope: `apps/frontend/**` only.
No contract regeneration needed: every UI call added here targets an operation already in
`packages/contracts/openapi.json` (generated types used as-is; `src/contracts/generated.ts` untouched).

## What changed
| Area | Change | Contract operations |
|---|---|---|
| Media seeking | `/api/demo/runs/{run}/media/...` answers single byte ranges (206 + `Content-Range`, 416 `bytes */N`, `Accept-Ranges: bytes`, `Cache-Control: no-transform` so ranges are never gzipped). Manifest listing, traversal refusal and sha256 re-check run first, unchanged. The `/api/sandbox` BFF forwards `Range` on binary reads (`download`/`content`/`preview`), passes a backend 206/416 through (only a well-formed `Content-Range`) and slices a full 200 itself. Multi-range/malformed → full 200. | GET creative/assets/{sha}/preview, /download, media/{asset_id}/content |
| Policy & Rights | Consent / destination / link-rule registries: history table, record/revoke form (validation mirrors `publishing/registries/store.py`), approve/reject with reasons (SELF_REVIEW, synthetic, revocation, already decided, role). | GET/POST registries/{registry}/entries, POST .../{entry_id}/review |
| Usage Metering | Rate-card version, FX→INR record, invoice-line forms (mirror `UsageRateCardCreate`/`UsageFxCreate`/`UsageInvoiceEntryCreate` + SYNTHETIC_REQUIRED, rate>0, period order; blank amount/quantity stays Unknown). Result shows what was stored or "duplicate". | POST usage/rate-cards, usage/fx-records, usage/invoices |
| Media Library | Read-only governance: brand templates (status, font licence, problems; "never approved by code"), retention policy (physical delete never by code), renderer capabilities (licence class, PENDING_OWNER). | GET creative/templates, creative/retention, creative/renderer/capabilities |
| Workflow Runs / Studio | "What the AI is doing" panel on every Central Brain execution: active step (role + capability, step i of n) while RECEIVED/PLANNED/RUNNING, output **field names only** + tools + confidence per step, approval requirement/state, why held (holds, pending gates, failure), cost-reservation ids with a link to Spend (amounts are not in this record). | GET brain/executions/{id} (existing fields) |
| Workflow Runs | W25 launch-readiness offered (was in the contract, not in the UI); needs `launch_lanes`. | GET/POST launch-readiness/runs |
| Role awareness | `src/lib/roles.ts` `roleBlock(roles, requirement)` from GET /context roles; registries and usage-evidence controls are disabled with the exact reason (`needs publisher or brand_editor … backend refuses 403`). Unknown roles never block; the backend still authorizes. Approvals already gated (sandbox_approver, viewer_is_author). | GET context |
| Approvals (offline) | The offline approve button is always disabled with a reason (it had no handler; could have been an enabled no-op if a sample were approvable). | — |

Brand/tenant switching: `useSandbox` already discards data from a previous loader; every new panel is keyed on the brand,
and the dev-principal switch does a full reload. No stale-scope path was found in the new or reviewed panels.

## Page action matrix (generated from the code: every operation below exists in the contract)
Actions that cannot run show their blocker in the UI instead: Offline Demo Mode (no backend), role missing (exact role),
SELF_APPROVAL/SELF_REVIEW, live publishing OFF (Platforms "Enable live" permanently disabled with reason), zero
spend cap (Spend/Budget), staging-eval operator actions (not offered: named human operator only), PENDING_OWNER inputs.

| Page | Route | Backend operations behind its reads and actions |
|---|---|---|
| Overview | `/` | GET /sandbox/v1/approvals; GET /sandbox/v1/audit; GET /sandbox/v1/brands; GET /sandbox/v1/channels; GET /sandbox/v1/content-requests; GET /sandbox/v1/context; GET /sandbox/v1/receipts; GET /sandbox/v1/spend; GET /sandbox/v1/system/health; GET /sandbox/v1/workflows/executions |
| Tenant administration | `/admin` | GET /sandbox/v1/admin/access; GET /sandbox/v1/admin/login-denials; GET /sandbox/v1/admin/memberships; GET /sandbox/v1/admin/sessions; GET /sandbox/v1/context; POST /sandbox/v1/admin/actors/{actor_id}/sessions/revoke; POST /sandbox/v1/admin/memberships; POST /sandbox/v1/admin/memberships/{membership_id}/remove; POST /sandbox/v1/admin/sessions/{session_id}/revoke; PUT /sandbox/v1/admin/accounts/{user_id}/status; PUT /sandbox/v1/admin/memberships/{membership_id}/roles |
| Analytics (+ W18 optimization) | `/analytics` | GET /sandbox/v1/analytics/proposals; GET /sandbox/v1/brands; GET /sandbox/v1/context; POST /sandbox/v1/analytics/attribution; POST /sandbox/v1/analytics/metrics; POST /sandbox/v1/analytics/optimizations |
| Approvals | `/approvals` | GET /sandbox/v1/approvals; GET /sandbox/v1/content-requests; GET /sandbox/v1/context; POST /sandbox/v1/approvals/{approval_id}/decision |
| Articles & Knowledge | `/articles` | GET /sandbox/v1/articles; GET /sandbox/v1/articles/rules; GET /sandbox/v1/brands; GET /sandbox/v1/context; POST /sandbox/v1/articles |
| Auth callback | `/auth/callback` | GET /sandbox/v1/context; POST /auth/v1/callback (via BFF /api/auth) |
| Budget & Limits | `/budget` | GET /sandbox/v1/brands; GET /sandbox/v1/context; GET /sandbox/v1/credits/wallet; GET /sandbox/v1/spend; GET /sandbox/v1/usage/controls |
| Content Calendar | `/calendar` | GET /sandbox/v1/brands; GET /sandbox/v1/calendar/config; GET /sandbox/v1/calendar/entries; GET /sandbox/v1/calendar/entries/{entry_id}; POST /sandbox/v1/calendar/entries; POST /sandbox/v1/calendar/entries/{entry_id}/cancel; POST /sandbox/v1/calendar/entries/{entry_id}/generate; POST /sandbox/v1/calendar/entries/{entry_id}/reschedule; POST /sandbox/v1/calendar/entries/{entry_id}/schedule; POST /sandbox/v1/calendar/plan; POST /sandbox/v1/calendar/schedules/{intent_id}/cancel; PUT /sandbox/v1/calendar/config/{channel_id} |
| Decision Cockpit (optimization) | `/cockpit` | GET /sandbox/v1/cockpit/snapshot; GET /sandbox/v1/cockpit/reports; POST /sandbox/v1/cockpit/reports |
| Business Continuity | `/continuity` | GET /sandbox/v1/(continuity, lifecycle)/runs; GET /sandbox/v1/brands; GET /sandbox/v1/context; POST /sandbox/v1/(continuity, lifecycle)/checks |
| Credit Ledger | `/credits` | GET /sandbox/v1/brands; GET /sandbox/v1/context; GET /sandbox/v1/credits/ledger; GET /sandbox/v1/credits/price-book; GET /sandbox/v1/credits/reconciliation; GET /sandbox/v1/credits/runs; GET /sandbox/v1/credits/wallet; GET /sandbox/v1/usage/controls; GET /sandbox/v1/usage/rate-cards; GET /sandbox/v1/usage/records; GET /sandbox/v1/usage/runs; POST /sandbox/v1/credits/runs; POST /sandbox/v1/usage/fx-records; POST /sandbox/v1/usage/invoices; POST /sandbox/v1/usage/rate-cards; POST /sandbox/v1/usage/records; POST /sandbox/v1/usage/runs |
| Demo Runs | `/demo` | GET /api/demo/runs[/{run}[/media/{path}]] (local synthetic manifests; byte ranges) |
| Manual Evidence | `/evidence` | GET /sandbox/v1/brands; GET /sandbox/v1/channels; GET /sandbox/v1/evidence/definitions; GET /sandbox/v1/evidence/snapshots; POST /sandbox/v1/evidence/manual |
| Agent Factory | `/factory` | GET /sandbox/v1/brands; GET /sandbox/v1/context; GET /sandbox/v1/factory/proposals; GET /sandbox/v1/factory/roles; POST /sandbox/v1/factory/proposals |
| Context Handoffs | `/handoffs` | GET /sandbox/v1/brands; GET /sandbox/v1/calendar/entries; GET /sandbox/v1/context/handoffs; GET /sandbox/v1/context/handoffs/{task_id}; POST /sandbox/v1/context/handoffs |
| System Health | `/health` | GET /sandbox/v1/audit; GET /sandbox/v1/receipts; GET /sandbox/v1/system/health |
| Asset Lifecycle | `/lifecycle` | GET /sandbox/v1/(continuity, lifecycle)/runs; GET /sandbox/v1/brands; GET /sandbox/v1/context; POST /sandbox/v1/(continuity, lifecycle)/checks |
| Media Library | `/media` | GET /sandbox/v1/brain/executions; GET /sandbox/v1/brain/executions/{execution_id}; GET /sandbox/v1/brands; GET /sandbox/v1/context; GET /sandbox/v1/creative/assets; GET /sandbox/v1/creative/assets/{sha}/lifecycle; GET /sandbox/v1/creative/assets/{sha}/validate; GET /sandbox/v1/creative/delivery/profiles; GET /sandbox/v1/creative/profiles; GET /sandbox/v1/creative/renderer; POST /sandbox/v1/creative/assets/{sha}/lifecycle; POST /sandbox/v1/creative/render/carousel; POST /sandbox/v1/creative/render/static; POST /sandbox/v1/creative/render/thumbnail; POST /sandbox/v1/creative/render/video; POST /sandbox/v1/creative/rights/check; POST /sandbox/v1/creative/subtitles/validate; POST /sandbox/v1/creative/voiceover/prepare; POST /sandbox/v1/creative/(composition, transform, render/w06, render/w10, render/thumbnail/compose, render/thumbnail/concepts, subtitles, subtitles/sync, qa/encoding, qa/audio, localize, audio/clearance, render/delivery, lifecycle/sweep, lifecycle/expire, assets [raw upload]) |
| Brand Memory | `/memory` | GET /sandbox/v1/brands; GET /sandbox/v1/context; GET /sandbox/v1/memory/feedback; GET /sandbox/v1/memory/jobs; GET /sandbox/v1/memory/learning; GET /sandbox/v1/memory/proposals; GET /sandbox/v1/memory/search |
| Brand Onboarding | `/onboarding` | GET /sandbox/v1/brands; GET /sandbox/v1/context; GET /sandbox/v1/onboarding/gates; GET /sandbox/v1/onboarding/runs; POST /sandbox/v1/onboarding/runs |
| Content Pipeline | `/pipeline` | GET /sandbox/v1/brands; GET /sandbox/v1/context; GET /sandbox/v1/pipeline/runs; POST /sandbox/v1/pipeline/runs; POST /sandbox/v1/pipeline/runs/{execution_id}/schedule |
| Platforms & Channels | `/platforms` | GET /sandbox/v1/brands; GET /sandbox/v1/channels; GET /sandbox/v1/context; GET /sandbox/v1/platforms/channels; GET /sandbox/v1/platforms/channels/{channel_id}/config-events; GET /sandbox/v1/platforms/connectors; GET /sandbox/v1/platforms/format-limits; GET /sandbox/v1/platforms/health; GET /sandbox/v1/platforms/imports; GET /sandbox/v1/platforms/native/{platform}/analytics; GET /sandbox/v1/platforms/native/{platform}/feedback; GET /sandbox/v1/platforms/readiness; GET /sandbox/v1/platforms/work-orders; POST /sandbox/v1/platforms/channels/{channel_id}/oauth/start; POST /sandbox/v1/platforms/imports; POST /sandbox/v1/platforms/quota-check; POST /sandbox/v1/platforms/validate/{platform}; POST /sandbox/v1/platforms/work-orders; POST /sandbox/v1/platforms/work-orders/{work_order_id}/cancel; POST /sandbox/v1/platforms/work-orders/{work_order_id}/receipts; POST /sandbox/v1/platforms/work-orders/{work_order_id}/requeue; PUT /sandbox/v1/platforms/channels/{channel_id}/config |
| Policy & Rights | `/policy` | GET /sandbox/v1/brands; GET /sandbox/v1/context; GET /sandbox/v1/policy; GET /sandbox/v1/policy/impacts; GET /sandbox/v1/registries/{registry}/entries; POST /sandbox/v1/policy/changes; POST /sandbox/v1/registries/{registry}/entries; POST /sandbox/v1/registries/{registry}/entries/{entry_id}/review |
| Production Runs | `/production` | GET /sandbox/v1/brands; GET /sandbox/v1/context; GET /sandbox/v1/production/runs; GET /sandbox/v1/production/runs/{run_id}; POST /sandbox/v1/production/runs/{run_id}/advance; POST /sandbox/v1/production/runs/{run_id}/recovery |
| Prompt Optimization | `/prompts` | GET /sandbox/v1/brands; GET /sandbox/v1/context; GET /sandbox/v1/prompts/optimizations; GET /sandbox/v1/prompts/registry; POST /sandbox/v1/prompts/optimizations; POST /sandbox/v1/prompts/releases/{execution_id}/rollback |
| Provider Readiness | `/providers` | GET /sandbox/v1/staging-eval/evaluations; GET /sandbox/v1/staging-eval/readiness; GET /sandbox/v1/staging-eval/usage |
| Central Brain / AI Execution & Readiness | `/readiness` | GET /sandbox/v1/brain/executions; GET /sandbox/v1/brain/registry; GET /sandbox/v1/brain/intelligence/tasks (optional) |
| Failure Recovery | `/recovery` | GET /sandbox/v1/brands; GET /sandbox/v1/context; GET /sandbox/v1/recovery/controls; GET /sandbox/v1/recovery/events; POST /sandbox/v1/recovery/events; POST /sandbox/v1/recovery/events/{execution_id}/resume |
| Research & Signals | `/research` | GET /sandbox/v1/brands; GET /sandbox/v1/context; GET /sandbox/v1/research/connectors; POST /sandbox/v1/research/backfills; POST /sandbox/v1/research/signals |
| Workflow Runs | `/runs` | GET /sandbox/v1/(seo-diagnostics, journeys, launch-readiness, subscriptions, tenancy, monitoring, certification)/runs; GET /sandbox/v1/brain/executions; GET /sandbox/v1/brain/executions/{execution_id}; GET /sandbox/v1/brands; GET /sandbox/v1/context; POST /sandbox/v1/(seo-diagnostics, journeys, launch-readiness, subscriptions, tenancy, monitoring, certification)/runs |
| Security & Credentials | `/security` | GET /sandbox/v1/brands; GET /sandbox/v1/channels; GET /sandbox/v1/context; GET /sandbox/v1/security/controls; GET /sandbox/v1/security/credentials; GET /sandbox/v1/security/events; POST /sandbox/v1/security/credential-events |
| Session & Sign-in | `/session` | GET /sandbox/v1/context; GET /auth/v1/status, /auth/v1/session, /auth/v1/readiness; POST /auth/v1/login, /auth/v1/logout, /auth/v1/session/rotate (via BFF /api/auth); POST /api/dev-principal (switch, then full reload) |
| Spend & Usage | `/spend` | GET /sandbox/v1/spend |
| Content Studio | `/studio` | GET /sandbox/v1/brain/executions/{execution_id}; GET /sandbox/v1/brands; GET /sandbox/v1/channels; GET /sandbox/v1/content-requests; GET /sandbox/v1/content-requests/{request_id}; GET /sandbox/v1/context; POST /sandbox/v1/content-requests |
| Creative Think Tank | `/think-tank` | GET /sandbox/v1/brands; GET /sandbox/v1/think-tank/pool; GET /sandbox/v1/think-tank/sessions; POST /sandbox/v1/think-tank/sessions |
| Usage Metering | `/usage` | GET /sandbox/v1/brands; GET /sandbox/v1/context; GET /sandbox/v1/usage/controls; GET /sandbox/v1/usage/rate-cards; GET /sandbox/v1/usage/records; GET /sandbox/v1/usage/runs; POST /sandbox/v1/credits/runs; POST /sandbox/v1/usage/fx-records; POST /sandbox/v1/usage/invoices; POST /sandbox/v1/usage/rate-cards; POST /sandbox/v1/usage/records; POST /sandbox/v1/usage/runs |
| Workflows | `/workflows` | GET /sandbox/v1/agents; GET /sandbox/v1/workflows/executions |

## Second pass (after fm-1..fm-5 integration and contract regeneration)
| Area | Change | Contract operations |
|---|---|---|
| Production | `activity` panel: phase + headline, current stage, active component/task kind, active roles, latest output with origin and AI-generated flag, required action with link, holds, budget (mock/provider/real requests, real spend, ceiling, `real_spend_authorized` false), model authority (all false), AI mode + real-gate refusals; per-stage `provenance.origin`/`answer_source`; W24 Recovery request for FAILED/HELD runs (requester only; RUN_NOT_RECOVERABLE / NOT_RUN_REQUESTER / NO_RECOVERY_SUBJECT reasons shown; 403/409 from the backend shown as returned). Mock run carries `activity`. | GET production/runs/{id}; POST production/runs/{id}/recovery |
| Platforms & Channels | Connectors with exact blocker per platform (disabled platforms, website), readiness, channel health (credential reference names + status, kill switch, OAuth status), channel config editor (`expected_version`, vault reference names only, change history), format limits with sources + validate, YouTube quota check, work orders (prepare, detail, synthetic manual receipt, requeue with reconciliation flag, cancel; Dispatch permanently disabled with the 409 blocker), synthetic imports, native analytics/feedback views, YouTube OAuth start (prepare only; callback refusal explained: exchange disabled). Role reasons: publisher / publisher-or-brand_editor. | all /sandbox/v1/platforms/* |
| Media | Media tools over composition, transform, render/w06, render/w10, thumbnail compose + concepts, subtitles + sync, qa/encoding, qa/audio (EBU R128 loudness shown), localize (human translations only), audio/clearance, render/delivery, lifecycle sweep/expire; capability runs show role/capability/status/runtime/evidence; delivery codec profiles; raw asset upload (BFF forwards bytes for POST creative/assets only). Players use the preview route; Range now 206 end to end. Capability-run outputs, manifests, pacing, probes and checks are treated as opaque payloads by the wire validator (envelope keys still checked). | POST creative/{composition,transform,render/w06,render/w10,render/thumbnail/compose,render/thumbnail/concepts,subtitles,subtitles/sync,qa/encoding,qa/audio,localize,audio/clearance,render/delivery,lifecycle/sweep,lifecycle/expire,assets}; GET creative/delivery/profiles |

## Contract operations still without UI
| Operation | Why | Classification |
|---|---|---|
| POST staging-eval/authorizations, /authorizations/revoke, /corrections, /evaluations, /shutdown, /resume | Deliberately absent: named human operator actions; the UI only shows what is missing | Blocked by external authorization |
| POST creative/image/generate, creative/tasks/prepare | Provider-generated media; paid execution OFF, cap 0 | Blocked by external authorization |
| POST platforms/channels/{id}/oauth/callback | Reached by the IdP redirect, not a console button; code exchange disabled (explained on the channel) | Blocked by external authorization (real YouTube client) |
| POST brain/executions (raw objective), GET media/{asset_id} | Studio submits via content-requests; legacy metadata route superseded | Technically incomplete (low value) |

## Tests
Offline Playwright (no backend; every /api/sandbox and /api/auth request aborted): `e2e/fm6-frontend.spec.ts`
(range parsing/proxy slicing, roleBlock, registry/usage validation, readActivity, offline /runs /usage /policy /media
/approvals, W25) and one range test in `e2e/b8-lane-f.spec.ts` (206/416/suffix/open-ended/multi-range, traversal and
unlisted files still refused under Range). Connected behaviour of the new panels is covered only by main's integration run.

## Limits / risks
- Next.js streams route-handler bodies, so `Content-Length` may be absent on 206; `Content-Range` carries the span.
- The BFF slices after buffering the whole body (existing behaviour); very large media would benefit from backend-native
  Range support (fm-4 `media_router.py`), which the proxy already passes through.
- The new panels' response maps (`env`, `palette`, `safe_areas`, `h264_trials`, registry `value`) use snake_case keys in
  the backend code read; any non-snake key would surface as WIRE_CONTRACT on that panel only (check in main's connected run).

## Rollback
`git revert` the FM-6 commits on `final/fm-6-frontend`; no data, migration or contract change.
