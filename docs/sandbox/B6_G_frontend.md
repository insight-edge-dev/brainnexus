# Batch 6 lane G — frontend consoles against existing contracts (sandbox, pre-T00)

Status: IMPLEMENTED + TESTED (offline e2e). REVIEW_PENDING (named independent human reviewer required). PROTOTYPE,
not evidence for any task or gate. Base `a7472c5`; branch `batch6/b6-g-frontend`.

## What
New pages (all read the existing `packages/contracts/openapi.json` / `src/contracts/generated.ts`; no contract edits):

| Route | Reads | Notes |
|---|---|---|
| `/continuity` | `GET /sandbox/v1/continuity/runs`, `POST …/continuity/checks` (W27) | Guardian runs with status, P0 list, backend summary lines, report sections, the always-false effect flags; one check form (note + optional observations JSON, Idempotency-Key per click). No approve/ack/reset/restore control; decisions only in Approvals. |
| `/lifecycle` | `GET /sandbox/v1/lifecycle/runs`, `POST …/lifecycle/checks` (W28) | Same component (`GuardianView`), W28 observation keys. |
| `/budget` | `/providers`, `/spend`, `/usage/controls`, `/credits/wallet` | Real execution, real cap, real spend exactly as returned (0 is 0, missing is Unknown), denied attempts; synthetic credits labelled "not money". A non-zero real cap is flagged red, never controllable. |
| `/readiness` | `/providers`, `/brain/registry`, `/brain/executions` | AI execution status (real execution, routing `deterministic_rules_v1`, `llm_reasoning` false), registry counts, every agent executable vs blocked with the reason mirrored from `registry.agent_status`, recent executions with stop reason. |
| `/media` | probes `GET /sandbox/v1/media` (absent → honest state); `GET /media/{asset_id}`; `<img>` of `/media/{asset_id}/content` for PNG/JPEG/GIF/WebP only | No invented assets; lookup disabled offline. |
| `/session` | `GET /sandbox/v1/context` | Actor, roles, scopes; sign-in method; external IdP **PENDING**; no bypass, role switch, impersonation or token entry. |
| `/memory` | `GET /sandbox/v1/brands` (`memory_item_count`, `voice_summary`) | Memory item read API absent → honest state. Replaces the "Brand Memory (Planned)" nav placeholder. |

Shared states: `src/components/ui/resource.tsx` — `ResourceGate` (one connection error with Retry-all, one loading
skeleton, never partial/mock data in connected mode) and `ApiUnavailable` (endpoint absent, names the needed contract).
`src/lib/optional.ts` — `optionalGet`/`absentReason`: only a route-level 404/405 (plain FastAPI body, error code
`HTTP_404/405`) means "absent"; a structured domain error (e.g. `NOT_FOUND` brand) stays an error. `ProvidersView`
now uses `ResourceGate`. Existing pages already used the same `LoadingState`/`ConnectionError`/`EmptyState` primitives.

Nav (`src/lib/nav.ts`, owned by lane G this batch): `/media` (Workspace); `/continuity`, `/lifecycle`, `/memory`
(Operations); `/budget`, `/readiness` (Insights); `/session` (Administration).

Offline fixtures (all `synthetic: true`, wire-checked by `offlineSample` and by the spec): `src/mock/guardian.ts`,
`budget.ts`, `readiness.ts` (statuses/counts explicitly illustrative, not the real registry), `session.ts`.

## Requirement / ticket mapping (from docs/h0, not claimed complete)
W27 `BUILD-V4C01..V4C05`, W28 `BUILD-V4C06..V4C08` (console surface only; backend from Batch 5 lane E);
`BUILD-V4C25` Guardian cockpit (partial UI); T15/T17 dashboard surfaces (partial, sandbox).

## Contracts needed from other lanes (not in base)
- Media list (lane D): `GET /sandbox/v1/media?brand_id=&limit=&cursor=` → `{items: MediaMetadata[], next_cursor, synthetic}`.
  The page switches to the list automatically once the route exists (it must not require params beyond these, or the
  probe returns 422 → connection error).
- Brand memory items (lane H): `GET /sandbox/v1/brands/{brand_id}/memory` → `{items: [{memory_id, kind, title, source, trust, created_at, synthetic}], next_cursor}`.
- Session (lane E identity): `GET /sandbox/v1/auth/session` → `{actor_id, auth_method, idp_status, issued_at, expires_at, synthetic}`.
- Per-workflow readiness (main/registry): `GET /sandbox/v1/brain/workflows` → `{items: [{workflow_id, executable, blocked_reason, steps}]}`.
Paths above are proposals; wire them in the page once the real contract lands and is regenerated.

## Tests
`npx tsc --noEmit` clean · `npx eslint .` clean · `BN_NEXT_DIST_DIR=.next-b6g npx next build --webpack` OK ·
`BN_NEXT_DIST_DIR=.next-b6g BN_E2E_PORT=3147 npx playwright test` → **210 passed** (base 163; +12 in
`e2e/b6-lane-g.spec.ts`; +35 from adding the 7 routes to the per-page safety/a11y loop in `e2e/console.spec.ts` —
intended expected-list change). Offline only; connected-mode rendering against a live backend is not exercised here.

## Limits
- Since Mission 45 the check form sends `from_records` and the backend reads the stored records of the brand; typed observations stay
  possible for technicians.
- Guardian check form takes observations as raw JSON (validated for keys/array/limits client-side; backend re-validates).
- No connected-mode e2e for the new pages (the e2e server is Offline Demo Mode by design).
- Media preview relies on the BFF passing the content-type through; non-raster mimes are never rendered inline.

## Rollback
`git revert` the lane G commits; no backend, schema, contract or dependency change is involved.

## Follow-up: wired to the real lane contracts (local types until regen)
Local types in `apps/frontend/src/contracts/pending.ts`, transcribed from the lane branches' response models
(lane H `memory/sandbox_router.py` + `memory/intelligence.py`; lane E `sandbox/auth_router.py`; lane B
`central_brain/intelligence/router.py` + `base.py`). Main swaps them for generated types at integration and deletes the file.

- `/memory` (lane H): `GET /sandbox/v1/memory/search|feedback|learning|proposals|jobs`. Each section loads on its own
  (`SectionState`: plain 404/405 → unavailable, 403 → "not permitted for this principal", other errors inline with Retry).
  Search form (q, k 1–50, domain, verified_only) is disabled offline. Trust rule `memoryTrust`: VERIFIED only if the
  backend says VERIFIED **and** `approval_state` is APPROVED; model-origin items are never shown as verified financial
  knowledge, even if a row claimed it. Real embeddings state + embedder id shown from the response.
- `/session` (lane E): new BFF `app/api/auth/[...path]/route.ts` → `/auth/v1/{status,session}` (GET) and
  `{login,callback,logout}` (POST) only; forwards only the `__Host-bn_session` cookie and passes its Set-Cookie back;
  never attaches a bearer token. Page shows IdP status ("Sign-in unavailable: identity provider decision pending" when
  `oidc=PENDING`), session (401 → signed out), a sign-in button enabled only when `login_available` (and a https
  `authorization_url`), sign-out only when signed in, plus the build note that sign-in cannot complete (no verifier).
  `/auth/callback` posts `{state, code, redirect_uri}` once and strips them from the URL. Roles are display only.
- `/readiness` (lane B): `GET /sandbox/v1/brain/intelligence/tasks` → task table (operation, complexity, schemas,
  fallback, model_ready, live_validated, blockers) and totals; real provider calls shown as returned (0).
- `/media`: unchanged probe (lane D still running).
Removed proposed paths: `/sandbox/v1/auth/session`, `/sandbox/v1/brands/{id}/memory`. Still proposed:
`GET /sandbox/v1/media` list, `GET /sandbox/v1/brain/workflows`.

Tests after follow-up: tsc/eslint clean, build OK, Playwright offline **213 passed** (b6-lane-g.spec 15 tests).
Integration notes: memory views need a brand-scoped internal principal (a multi-brand dev token gets 403, shown as such);
the auth BFF must be reachable on the allowlisted redirect origin for `/auth/callback`.

## Final follow-up: `/media` wired to lane D (`/sandbox/v1/creative`)
Local types added to `src/contracts/pending.ts` from `batch6/b6-d-media` (`sandbox/media_router.py`, `media/{store,
inspect,rights,validation}.py`, `central_brain/youtube_profiles.py`); client `src/lib/creative-client.ts`; fixtures
`src/mock/creative.ts` (synthetic, licence SYNTHETIC, profile PROPOSED, approved_count 0).
- Library `GET /creative/assets`, detail (from the list record; `GET /creative/assets/{sha}` in the client), validate
  `GET /creative/assets/{sha}/validate?format=&role=` (verdict, violations, unverifiable; "a PASS approves nothing").
  503 `MEDIA_STORE_NOT_CONFIGURED` → "Media store not configured"; plain 404/405 → unavailable.
- Detail says "headers only; not decoded or played (playback tested: false)"; page states only the SVG storyboard and
  PNG wireframe are rendered locally; video/voice/thumbnails/music/encoding are manifests. No `<img>/<video>/<audio>`,
  no upload control.
- Publish rights label: anything but CLEARED (UNKNOWN included) shows BLOCKED; CLEARED still requires a rights check.
- Profiles `GET /creative/profiles`: PROPOSED badge, "not approvals", pending owner fields.
- Tools: `POST /creative/subtitles/validate`, `POST /creative/rights/check` (disabled offline).
- Not surfaced: `/subtitles` (generate), `/composition`, `/transform`, `/tasks/prepare`, `POST /assets` (upload).
- The old `/media/{asset_id}` lookup and the proposed media-list contract were removed.
Integration note: `Provenance.expires_at` is "ISO-8601 UTC"; the frontend wire check requires `YYYY-MM-DDTHH:MM:SS.mmmZ`
for every `*_at` key, so a non-ms value from the backend would surface as a WIRE_CONTRACT error.
Tests: tsc/eslint clean, build OK, Playwright offline **214 passed** (b6-lane-g.spec 16 tests).
