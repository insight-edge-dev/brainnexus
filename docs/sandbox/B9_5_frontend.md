# B9 lane 5 — application experience for the implemented scope (sandbox, pre-T00)

Status: IMPLEMENTED + TESTED (offline). Connected specs written, not run in this lane (main runs them).
REVIEW_PENDING (named independent human reviewer). Frontend only (`apps/frontend/**`); no backend, schema, dependency
or contract-file change. No provider call, spend, publication or approval is possible from anything added here.

## What
| Area | Change | Backend operation |
|---|---|---|
| Contracts | `admin-client.ts` hand-written types replaced by generated `MembershipOut`, `AdminSessionOut`, `LoginDenialOut`, `AccountStatusOut`, `RevokeResult`, `StatusUpdate`, `MembershipCreate`. `pending.ts` keeps only memory rows (generated `MemoryList.items` is still untyped). Demo types stay local (they describe the run manifest file, not an API). | `/sandbox/v1/admin/*` |
| Auth | `safeIdpUrl` = one rule for session page, shell and `/admin`: https always; http only for a loopback IdP from a loopback console (the session page refused the dev IdP). | `/auth/v1/login`, logout |
| Brand visibility | `BrandSelect` shows the single authorized brand instead of nothing. Optional dev-principal selection: server-only `BN_SANDBOX_API_PRINCIPALS` `{"label": "token"}`; browser picks a label (HttpOnly SameSite=Strict cookie via same-origin `POST /api/dev-principal`), never sees a token; unknown label -> default token; IdP session always wins. Each token keeps its backend-pinned scope: nothing is widened client-side. Shown on `/media`, `/production`, `/session` only when >= 2 principals exist. | BFF only |
| Media | Render panel: carousel (W10 design from a Central Brain execution; WhatsApp/YouTube profile; optional MP4 slideshow) and voiceover (script lines -> segments, `submit` always false). Inline previews use `GET /creative/assets/{sha}/preview` (+ WAV `<audio>`); downloads keep `/download`. Per-asset lifecycle: state, retention, rights, publish eligibility, history; soft delete / restore / purge request (backend decides; physical purge = owner operation). BFF treats `/preview` as binary. | `/creative/render/carousel`, `/creative/voiceover/prepare`, `/creative/assets/{sha}/preview`, `/creative/assets/{sha}/lifecycle` |
| Provider readiness | `/providers` adds read-only staging evaluation readiness: real execution, ready flag, approved cap, proposed budget (labelled not authorized), remaining items by fixed code, purpose routes (model id + status only; supplier prices never read), Central Brain task routes, 30-day non-billable usage, evaluation report summaries. No authorize/enable/run/shutdown control. | `GET /staging-eval/{readiness,usage,evaluations}` |
| Production runs | New `/production` page (nav: Workspace > Production Runs): start a scenario run (Idempotency-Key per click), stages with holds, assets with preview/download, publish BLOCKED. TODO-regen client (`src/lib/production-client.ts`); disabled with its reason while the endpoint is absent (plain 404/405) and offline. | `GET/POST /sandbox/v1/production/runs` (lane 3) |

Existing pages already cover Content Studio execution, Central Brain readiness (`/readiness`), workflow progress
(`/runs`), approvals, research/memory, calendar scheduling, analytics/optimization, budget/usage; the offline per-page
loop (now incl. `/production`) passes; no redesign.

## Production runs (aligned with lane 3 after merge)
`src/lib/production-client.ts` uses the generated `ProductionRunCreate/Summary/List/Out`, `StageOut`, `ProductionAdvance`,
`ProductionStageModel`. List = summaries (`GET /production/runs?limit=50`, filtered to the brand in scope client-side;
the route takes no `brand_id`), detail = `GET /runs/{id}` on expand: 19 stages with status, reason, provenance kind (only
`real` is called AI-generated), stage media preview/download, `waiting_for` (approval -> /approvals), `ai` requested/
effective mode and `real_gate_refusals`, `published` shown. Advance (`POST /runs/{id}/advance {observations: []}`) only
for the requester (actor from `/context`); the backend decides. ai_mode: mock (default) / deterministic; `real` is a
disabled option ("requires owner verification, billing approval and a human GO (see /providers)") and refused in the
client. Wire check treats stage `evidence|provenance|media`, run `invariants|ai|waiting_for` and summary `counts` as
opaque payloads (status-keyed counts are data).

## Backend needs (report, not done here)
* Demo brand in the console: `dev.sh dev_tokens_json` add a third token pinned to `brand-demo-synthetic` (actor
  `sandbox-demo-operator`, roles publisher+brand_editor, tenant-synthetic-1) and pass it to the frontend as
  `BN_SANDBOX_API_PRINCIPALS='{"demo-brand":"<token>"}'` in `cmd_frontend` (server-only env). No scope widening.
* Typed memory item models for `/memory/*` (retire `pending.ts`).

## Tests
`npx tsc --noEmit`, `npx eslint .` clean; `BN_NEXT_DIST_DIR=.next-b95 npx next build --webpack` OK; offline Playwright
(`BN_E2E_PORT=3225`) full suite. New `e2e/b9-lane-5.spec.ts` (10). Intended expected-value changes: console per-page
loop + `/production` (+1); `b7-lane-g` previewKind now expects WAV -> `audio`. Connected: 5 tests appended to
`e2e-integration/connected.spec.ts` (voiceover WAV preview via `/preview`, lifecycle soft delete/restore on its own
fixture, staging readiness read-only, production run or disabled reason, dev-principal labels only).

## Requirement mapping
R16-02 (separation; unchanged), W05/W06/W08/W09/W10/W12 media surfaces, W19 ("clients only permitted brand views; no
browser-only security"), T15/T17 dashboard surfaces (partial). No IDs invented.

## Rollback
`git revert` the lane commits; unset `BN_SANDBOX_API_PRINCIPALS`. No data, schema or contract change.
