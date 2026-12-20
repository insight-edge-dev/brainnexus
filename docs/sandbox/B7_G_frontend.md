# Batch 7 lane G — connected user experience over existing backend features (sandbox, pre-T00)

Status: IMPLEMENTED + TESTED (offline e2e). Connected specs written, not run in this lane (main runs them at
integration). REVIEW_PENDING (named independent human reviewer required). PROTOTYPE, not evidence for any task or gate.
Base `1eabe12`; branch `batch7/b7-g-frontend`. No backend, schema, dependency or contract-file change.

## What
| Area | Change | Backend operation |
|---|---|---|
| Contracts | `src/contracts/pending.ts` keeps only TODO-regen types: memory **row** shapes (generated `MemoryList.items` is untyped) and creative **responses** (routes lack `response_model`). Auth (`AuthStatus`, `SessionView`, `LoginStart*`, `CallbackRequest`, `LogoutResponse`), `BrainTaskReadiness*`, the `MemoryList` envelope and creative request bodies (`RightsBody`, `SubtitleCheckBody`) now come from `generated.ts`. | — |
| Auth shell | `src/lib/session-reader.ts`: tolerant reader of `GET /auth/v1/session` (generated base + lane B extensions `user`, `memberships`, `mfa`/`amr`; unknown → `UNKNOWN`, never guessed; token-like fields never read; e-mail-shaped names not shown). Shell (`ShellStatus` + `Topbar`) shows the signed-in user and roles, a **Sign out** button (`POST /auth/v1/logout`), or a "Sign-in status" link to `/session` when signed out / unavailable (the sandbox dev principal from `/sandbox/v1/context` is still shown). | `/auth/v1/session`, `/auth/v1/logout` |
| Session page | Adds signed-in user, MFA state, tenant memberships, human-readable expiry; the build note shows only while login is unavailable; callback refreshes the shell session. | `/auth/v1/*` |
| Approvals | `ApproverMfaNotice`: signed out → decisions are by the synthetic dev principal; signed in without verified MFA → "MFA required for approver actions" (display only; the backend refuses). Self-approval refusal (existing) unchanged. | `/auth/v1/session` |
| Workflow runs (`/runs`, new) | Central Brain executions list + detail (deterministic plan: step, role/capability, action, gate, disposition; each step outcome, attempt, failure, warnings; approval requirement; held reasons from `result.holds`, `gates_pending`, `stop_reason`, failure). W13/W15/W31–W34 evidence runs per brand, with a start form (JSON input validated client-side for object/required keys, Idempotency-Key per click), no-effect flags, step findings/holds. Links to the other workflow consoles. Plan spend and step outputs are not shown. | `GET /brain/executions[/{id}]`, `GET\|POST /{seo-diagnostics,journeys,subscriptions,tenancy,monitoring,certification}/runs` |
| Content Studio | Central Brain results get "Show plan" (same detail component) and "Track in Workflow Runs". | `GET /brain/executions/{id}` |
| Media | Per asset "Load preview & download": probes `GET /creative/assets/{sha}/download?brand_id=` (headers only, body cancelled). Plain 404/405 → "Download not available"; 503 `MEDIA_STORE_NOT_CONFIGURED` → honest state. `<img>` only for PNG/JPEG/GIF/WebP and `<video>` only for MP4/WebM, and only when the stored record MIME equals the served content type; SVG and everything else are download-only. Offline: no preview. | lane C download route (probed) |
| BFF | `/api/sandbox` sends `accept: */*` for `…/download` and `…/content`; adds `X-Content-Type-Options: nosniff`; non-JSON responses get `Content-Security-Policy: sandbox; default-src 'none'; …` and a validated `Content-Disposition` passthrough. Still never sends the token to the browser. | — |

Existing pages already covering the remaining priorities were kept (no redesign): research & knowledge (`/research`,
`/articles`, `/memory`), budget & usage (`/budget`, `/spend`, `/usage`, `/credits`), provider readiness (`/providers`,
`/readiness`, already reading `kind/configured/circuit_state/last_error_kind/supported_operations`), continuity &
lifecycle (`/continuity`, `/lifecycle`).

Nav (`src/lib/nav.ts`): `/runs` "Workflow Runs" (Operations, after Workflows).

Offline fixtures (synthetic, wire-checked): `src/mock/runs.ts` (`MOCK_BRAIN_EXECUTIONS`, `MOCK_EVIDENCE_RUNS`; placeholder
role/capability ids, illustrative only).

## Requirement / ticket mapping (from docs/h0, not claimed complete)
W13/W15/W31–W34 console surface (backend from Batch 6 lane F); T15/T17 dashboard surfaces (partial, sandbox);
authentication UI for the lane B OIDC session (partial; IdP decision still PENDING).

## Contract notes for main / other lanes
- Lane B: the session reader accepts `user{display_name|name|preferred_username, user_id|subject|sub}`,
  `memberships[{tenant_id, roles, brand_id?, status?}]`, `mfa` (bool | string | `{verified|satisfied|present, method}`) or
  `amr[]`. Please declare them in `SessionView` so the regenerated type replaces the tolerant parse. Session bodies are
  not run through the strict ms-Z `*_at` wire check (tolerant by design); everything else still is.
- Lane C: please declare response models for `/creative/*` (then delete the TODO-regen block in `pending.ts`), and serve
  `/creative/assets/{sha}/download` with the exact stored MIME as `content-type` (preview requires equality).
- Memory: typed item models for `/memory/*` would retire the remaining memory row types.

## Tests
`npx tsc --noEmit` clean · `npx eslint .` clean · `BN_NEXT_DIST_DIR=.next-b7g npx next build --webpack` OK ·
`BN_NEXT_DIST_DIR=.next-b7g BN_E2E_PORT=3157 npx playwright test` → **230 passed** (base 214; +11 in
`e2e/b7-lane-g.spec.ts`; +5 from adding `/runs` to the per-page loop in `e2e/console.spec.ts` — intended expected-list
change). Connected: 8 new tests appended to `e2e-integration/connected.spec.ts` (shell sign-in state, session panel,
approver MFA notice, `/runs` lists for all six workflows, W34 start → honest outcome, Central Brain plan on `/runs`
and in Content Studio, media preview gating); not run here.

## Limits
- Lane B's session extension shape is unknown at writing time; unknown shapes show "Not reported", never a guess.
- The evidence-run form takes raw JSON input (backend re-validates; 422 shown inline).
- Media preview depends on lane C's download route; until it exists the page says "Download not available".
- `/runs` lists the 50 most recent Central Brain executions for the principal, filtered client-side by brand.

## Rollback
`git revert` the lane G commits; no backend, schema, contract or dependency change is involved.

## Follow-up (after merging `development/batch4-laptop` @ 39a24cd: lanes B, C, F, H)
- Types: `pending.ts` creative block deleted; all `/creative/*` and `/auth/v1/*` types are generated. `pending.ts` keeps
  only the memory row shapes (`MemoryList.items` still untyped). `src/lib/session-reader.ts` now reads the generated
  `SessionView` (`user{user_id, issuer}`, `memberships{…, kind, current}`, `mfa: boolean`, `acr`, `amr`,
  `mfa_required_roles`); MFA is VERIFIED/NOT_VERIFIED only from the declared `mfa` boolean, otherwise UNKNOWN.
- Generator fix (`scripts/gen_api.mjs`): schema names are sanitized to TS identifiers (Pydantic's split models
  `Provenance-Output`, `Cue-Input` produced an unparsable `generated.ts`). Main must regenerate with this script.
- Auth: session panel adds Sign out everywhere (`POST /auth/v1/logout?everywhere=true`, shows `revoked_sessions`) and
  Rotate session (`POST /auth/v1/session/rotate`). BFFs forward the browser `Origin` only when it equals the frontend's
  own origin; the sandbox BFF now sends the `__Host-bn_session` cookie (acting as the signed-in user) instead of the dev
  token when a session cookie exists. Client fetches use `credentials: "include"`.
- `/media` Render panel: static creative, thumbnail, and video (storyboard/captions taken from a W09/W08 Central Brain
  execution's step outputs) via `POST /creative/render/{static,thumbnail,video}`; renderer status from
  `GET /creative/renderer`. Results show status, reason, per-asset preview (`<img>` PNG/JPEG/GIF/WebP, `<video>`
  MP4/WebM by the backend-reported MIME), download, `publish: BLOCKED`, SYNTHETIC and "rendered locally, not
  provider-generated". Disabled offline with a visible reason.
- Tests: tsc/eslint clean, build OK, offline Playwright **229 passed** (the two session-reader unit tests merged into
  one for the generated shape: −1; the /media offline test extended). +1 connected test (static render).
