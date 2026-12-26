# Home session lane E: honest connected frontend (sandbox, pre-T00)

Status: IMPLEMENTED and TESTED in the sandbox. REVIEW_PENDING: needs an independent human review. This is not evidence for any gate.
Decision: ADR-0068 (PROPOSED). Branch `home/h-e-frontend`, based on `development/dec21-home` @ 00de2fe.

## Rule

In Connected Sandbox Mode a page shows only what the backend returned. If the backend leaves a field out, the page says
**not reported**. It never fills in a default that looks like policy (`0`, `OFF`, `₹0.00`, `BLOCKED`,
`SANDBOX_NO_EXTERNAL_CALL`), because a default that happens to match policy still reads as a fact from the backend.
Offline Demo Mode keeps its clearly labelled synthetic samples.

Helpers: `apps/frontend/src/lib/reported.ts` (`flagText`, `reported`, `countText`, `isReported`, `NOT_REPORTED`).
`formatInrMinor(null|undefined)` now returns "not reported" (it used to return ₹0.00).

## Audit results (connected mode)

Every `src/mock/*` import was checked. `useConsoleResource` already restricts samples to offline mode, and
`Offline*` components are only rendered offline. These fallbacks still reached connected pages and are fixed:

| Page | Was | Now |
|---|---|---|
| `/spend` | Paid usage came from the console's `SAFETY` constant. A missing cap, real cap or currency became 0, 0 or INR. "Zero spend" was always shown. | Paid usage comes from `GET /system/health`. A missing value is shown as not reported. Real-call status and zero spend are shown only when the reported caps support them. |
| `/` | Spend cap `?? 0`. Safety flags printed with `String()`, so a missing flag showed as "undefined". A missing receipt delivery became `SANDBOX_NO_EXTERNAL_CALL`. The platform card always said "Live OFF". The approvals KPI counted only the first page without saying so. | All are as reported. The Live badge is computed from `live_enabled`. When `next_cursor` is set, the count is marked "first page only". |
| `/health` | A missing flag showed as OFF or "undefined INR". A missing receipt delivery got a default. The audit count was labelled "in scope". | Missing flags show as not reported. The audit count is labelled "Events loaded" and marked when it is only the first page. |
| `/production` | A media item with no publish field showed `BLOCKED`. `published` undefined showed "no". `guard_findings ?? 0`. | All show "not reported". |
| `/media` (render and tools) | `publish ?? "BLOCKED"` and `approval_effect ?? "NONE"`. | Both show "not reported". |
| `/approvals` | `approver_kind ?? "SANDBOX_SYNTHETIC"`. | Shows "approver kind not reported". |
| `/factory`, `/security`, `/studio` | `real_spend_cap ?? 0`, `executable ?? 0`, `probes ?? 0`, `shots/caption_cues ?? 0`. | All use `countText` or `reported`. |
| Safety banner (every page) | Fixed policy constants with no link to the backend. | Still shows the policy, plus a `safety-backend-check` pill with one of five states: CONFIRMED, PARTIAL (lists the missing flags), MISMATCH (role=alert), UNVERIFIED (backend unreachable) or POLICY_ONLY (offline). |

Not changed (reported here, not fixed). Some post-action result summaries in `/policy`, `/handoffs`, `/calendar` and
`/evidence` still print `?? 0` for counts. They describe the response to an action the user just took, not a standing
metric. They should be changed the same way in a follow-up.

## New views, all from existing endpoints (no API change)

- **System Health / watchdog**: `GET /sandbox/v1/watchdog/state` was not shown anywhere. `/health` now shows its
  status, reason, age, service heartbeats, open incidents (severity, escalation, acknowledged, recovered) and active
  freezes. It is read-only, with no acknowledge, restart or unfreeze control. A backend without the endpoint shows it
  as unavailable, never as healthy (`src/lib/health-client.ts`, `HealthView.tsx`).
- **Provider readiness (OpenAI, HeyGen)**: `ProviderReadinessCards.tsx` runs eight checks for each provider, each
  computed from one field of `GET /sandbox/v1/providers`: registered, real adapter, credential reference, enabled,
  operations wired, cap > 0, gateway real execution, circuit closed. The verdict is "Reported ready" only when every
  check passes. A provider missing from the list shows as "Not registered". Paid-execution authorization and a named
  human GO are listed as external and PENDING. The offline sample now includes the backend's `heygen` row
  (SCOPE_AFTER_APPROVAL, no operations, cap 0).
- **Production stage progress**: `ui/StageProgress.tsx` draws a segmented bar of the reported stage statuses. It uses
  the run's `stages`, else `status_counts`, else `counts`. With no counts it says "Stage counts not reported".
- **Content Studio**: shows the cost from `metrics.units_reserved` (synthetic units, mock provider, not billed), or
  "not reported". An empty `steps` list shows an explicit empty state. The page's top-level layout is unchanged, so
  lane B can mount the presenter component cleanly.

## Tests

- New Playwright project `connected-fixtures` (`e2e/connected-fixtures.spec.ts`, `e2e/fixtures/connected-backend.ts`).
  - It starts a second `next start` from the same build with `BN_API_MODE=connected-sandbox`, on port
    `BN_E2E_CONNECTED_PORT` (default `BN_E2E_PORT + 50`). Its BFF base is `http://127.0.0.1:9`, a closed port, so it
    cannot reach the live sandbox.
  - The specs answer `/api/**` from hermetic fixtures. Every fixture id starts with `fx-`. Any other path gets a plain
    404.
  - 35 connected pages are checked for:
    - offline mock record ids and sentences (sentinels taken from every `src/mock/*` module);
    - offline-demo text;
    - non-GET requests on page load;
    - requests that leave loopback.
  - A negative control loads four offline pages and checks that the same detector finds mock strings there.
  - Field tests check that missing spend and health fields show as not reported, dashboard counts, the live badge,
    provider readiness checks, stage progress, and all five safety cross-check states.
- `e2e/home-e-units.spec.ts`: Node-only unit tests for the helpers.
- Known limitation: short mock values, such as provider labels and small numbers, are not sentinels. `/spend` is
  covered by the field tests instead.

## Endpoints the frontend would need (not added; API unchanged)

- Total counts for paged lists (`GET /approvals`, `GET /audit`). The UI can only say "first page only".
- A spend or usage field for the paid-usage flag on `GET /spend`. Today `/spend` also reads `GET /system/health`.
- A video-generation job status endpoint for presenter or HeyGen renders (status, progress, error, preview). None
  exists outside the synchronous `POST /creative/video/presenter`, so no job-status view was built.
- A per-run cost estimate before start (`POST /production/runs` dry-run or `GET /production/estimate`). Today only
  `activity.budget` after the run is available, and it is shown.

## Rollback

Revert the lane commits. No data, migration or API change is involved.
