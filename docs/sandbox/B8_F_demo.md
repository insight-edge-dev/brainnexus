# B8-F: client demonstration and end-to-end experience (sandbox, pre-T00)

**Status:** IMPLEMENTED + TESTED (lane), REVIEW_PENDING (named independent human reviewer required). Synthetic sandbox
only: Production HOLD, live publishing OFF, paid execution OFF, real cap 0. Nothing here publishes, spends, calls a
real provider, resets data, or approves a brand, voice, palette, price, permission or policy.

## What
* **Demo brand config** `apps/backend/config/demo/demo_brand.example.json` ("Demo Brand (SYNTHETIC)",
  `approval_status: NOT_APPROVED_SYNTHETIC_DEMO`). Lookup: `--config` > `BN_DEMO_CONFIG` > `.local/demo/demo_brand.json`
  > the example. `scenarios/demo.py::DemoBrand` fails closed unless `synthetic: true`, `approval_status` starts
  `NOT_APPROVED`, names are labelled SYNTHETIC, and no unknown key is present.
* **`./dev.sh demo init`** -> `apps/backend/scripts/demo_init.py --allow-persistent-sandbox`: idempotent, additive
  seed (INSERT ... ON CONFLICT DO NOTHING for tenant/brand/property; knowledge through `BrandMemory`; approved
  claim-support chunks through the existing `MemoryIntelligence` ingest -> independent review path, with synthetic
  seed principals: a sandbox memory review, never a release/gate approval). Never UPDATE/DELETE/DROP. Prints before/after counts.
* **`./dev.sh demo run [whatsapp|shorts|longform|static|carousel|all] [--out DIR]`** -> `scripts/demo_run.py`:
  in-process app on the configured DB (like `run_scenarios.py`), random in-memory dev tokens (requester
  publisher+brand_editor; a DIFFERENT synthetic `sandbox_approver`, `human: false`; an operator for the W16
  self-decision check). Output: `$BN_DEMO_RUNS_DIR` or `.local/demo/runs/<UTC ts>-<tag>/` (git-ignored):
  `index.md`, `summary.json`, `demo_manifest.json`, `<scenario>/report.{md,json}`, `<scenario>/artifacts/**`.
  Exit 0 = no failure (holds allowed), 1 = a failure or a scenario that could not run, 3 = refused.
  `./dev.sh demo list` lists runs. Refuses an unseeded brand ("run ./dev.sh demo init").
* **Stages** (14): 1 login (anonymous + unknown token refused 401; distinct principals; OIDC used only when
  `/auth/v1/status` says CONFIGURED, otherwise skipped with the reason; dev tokens) · 2 brand/channel · 3 W02/W03 +
  memory retrieval · 4 Central Brain plan · 5 mock-provider draft · 6 claims (all UNVERIFIED) · 7 compliance · 8 creative
  specs · 9 local Pillow/FFmpeg rendering (sha256 verified) · 10 independent approval (requester `SELF_APPROVAL` 403,
  wrong hash refused, synthetic approver GO, repeat refused) · 11 W14 PREPARED / NOT_PUBLISHED · 12 synthetic
  `SANDBOX_NO_EXTERNAL_CALL` receipt · 13 W16 recorded synthetic observations (labelled) · 14 W18 -> **HELD**
  (refuses synthetic-only evidence; documented hold, never fabricated).
* **Re-runs** pick the first config topic with no active calendar entry on the channel and a free date/slot, instead of
  colliding (the calendar allows one active entry per channel topic/slot). Exhausted topics -> stages BLOCKED
  `DEMO_TOPICS_EXHAUSTED` (nothing cancelled).
* **Carousel** added to the runner (`SCENARIOS["carousel"]`: W10, WhatsApp channel 3, format `carousel`, ordered image
  sequence; rendered with `render_w10_design(profile_key="whatsapp:carousel")`).
* **Frontend `/demo`** (`app/demo/page.tsx`, `DemoRunsView.tsx`): run picker, per scenario 14-stage table (holds shown as
  holds), negative checks, media gallery with `<img>` (PNG/JPEG), `<video>` (MP4), `<audio>` (WAV) previews and
  download links; SVG/SRT/VTT/JSON are download-only. Read-only route `app/api/demo/[...path]/route.ts` serves a file
  only if listed in a validated manifest (`synthetic: true`, no real publication/spend/provider call), inside the run
  dir, with matching size + sha256; `nosniff`, `CSP sandbox`, `no-store`, SVG always `attachment`. Runs dir:
  `BN_DEMO_RUNS_DIR` (server-only) or `<repo>/.local/demo/runs`.
* **Connected spec**: `media: an asset preview renders only for a reported image/video type…` now renders its own
  synthetic static creative first (Render panel -> `POST /creative/render/static`), then previews exactly that asset
  by sha (`render-asset` gained `data-sha`) and requires `AVAILABLE` + image. Skips only if rendering is unavailable.
* **Page audit**: all 32 nav pages + `/demo` have loading/empty/error states (offline per-page loop in
  `e2e/console.spec.ts` passes); no page needed a fix.

## Requirements / references
R16-02 (separation of duties), ADR-0017 (gateway order, zero cap), ADR-0020, ADR-0021 (`/sandbox/v1` provisional).
Workflows exercised: W02, W03, W05, W06, W08, W09, W10 (static + carousel), W14, W16, W18. T15/T17 dashboard surface (partial).

## Tests
* `tests/test_b8f_demo.py` (DB-backed, 11): config fail-closed, init idempotent/additive + persistent refusal, unseeded
  refusal, carousel x2 + WhatsApp end to end (14 stages, holds honest, media manifest), approval separation, topic
  rotation, DB: 0 publish records, 0 provider requests, only synthetic mock reservations, GO only SANDBOX_SYNTHETIC.
* `tests/test_b7h_scenarios.py` now 14 (carousel parametrized: +2; intended).
* `e2e/b8-lane-f.spec.ts` (offline, 4). Connected spec edited, **not run** in this lane.

## Limits
* The persistent backend's frontend dev principal (`dev.sh dev_tokens_json`) is pinned to `brand-synthetic-a`, so demo
  brand assets are not in `/media`; they are previewed/downloaded via `/demo`.
* Rendered media is synthetic text-card output (SANDBOX layout, not brand approved), publish BLOCKED.
* `demo run` writes synthetic records into `bn_sandbox_dev` by design (explicit flag in `dev.sh`).

## Rollback
Delete `scenarios/demo.py`, `scripts/demo_{init,run}.py`, `config/demo/`, `tests/test_b8f_demo.py`, the marked
`dev.sh` block + `demo)` case line, the carousel entry in `runner.py`, frontend `app/demo`, `app/api/demo`,
`DemoRunsView.tsx`, `src/lib/demo-runs*.ts`, `e2e/b8-lane-f.spec.ts`, the playwright env line, `data-sha`; revert the
connected spec hunk. Demo DB rows are synthetic and additive (brand `brand-demo-synthetic`); no migration.
