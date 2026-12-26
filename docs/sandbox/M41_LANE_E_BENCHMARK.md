# Mission 41 Lane E: real-provider benchmark path (operator-approved beyond RC4)

Status: **IMPLEMENTED, TESTED in the sandbox on mock providers and fake transports only**, **REVIEW_PENDING** (no
independent human review yet). Sandbox, pre-T00. Operator items OP-11, OP-13 and OP-16 from
`docs/sandbox/PRODUCT_REQUIREMENTS_OPERATOR.md`; OP-17 applies throughout. None of this is an RC4 requirement, and no
RC4 control was changed.

**No real provider was called.** On 2026-12-24 no activation record exists for `tenant-sandbox` (OWNER_VERIFY,
PROVIDER_APPROVE, BILLING_APPROVE and GO are all null), so the live benchmark was never attempted. Its exact command,
the maximum cost per operation and the human approval steps are in
`docs/sandbox/M41_REAL_BENCHMARK_APPROVAL_CHECKLIST.md`. That checklist is a plan, not an authorization.

## What it does

| Part | Module | Notes |
| --- | --- | --- |
| Benchmark definition | `media/benchmark/definition.py` | Typed and versioned (`2026-12-24.3`, sha256 `e88898be8d7bdc915a5b8f37e5dc785a934b882b6fcc6d1dd864c5bc6cc49ef5`; `.2` rewords the D02 myth, see the tests section; `.3` shows the L1 picture large in D01). Twelve financial-education deliverables (D01–D12) with steps, creative-lab brief inputs, the approved knowledge items the copy comes from, duration bounds and compliance notes. Four provider samples: L1 artwork image (OpenAI), L2 narration (ElevenLabs, at most 600 characters), L3 presenter clip (HeyGen, at most 456 characters, so one 60 s billing increment), L4 the composed presenter Short (local). Two stages: `first` (D01, D10, L1–L4; live DEFINED) and `full` (all twelve; live NOT_DEFINED). |
| Runner | `media/benchmark/runner.py` | A run is a Central Brain execution (`brain_executions`, objective kind `benchmark_m41`, FORCE RLS), created idempotently: the same `Idempotency-Key` and body give the same run, never executed twice. It chains the existing endpoints in-process with the caller's own credentials: the samples through the provider gateway, the composer's `presenter_short`, then per deliverable a Central Brain production run (`ai_mode: mock`; this is the content identity in the Content Command Center), the creative-lab brief, production and QC, and, when the QC asks for it, one call of the creative lab's bounded repair (at most 3 attempts per item). Statuses: PREPARED (human acceptance PENDING), HELD, FAILED, DENIED. |
| Live path | `media/benchmark/live.py` | Samples are built with the production request builders (consent, voice, clip-bound and segmentation checks included) for the provider the brand's provider pipeline selects; the benchmark never overrides the pipeline. The preflight checks everything before anything is submitted and reports every problem (see below). Execution uses one `RunExecuteHandle` per provider, capped at its reservation. It halts at the first refusal, failure or UNCERTAIN charge; an UNCERTAIN charge is never retried. Deterministic billable keys make a replay answer from the gateway's record. |
| Costs | `media/benchmark/costs.py` | Maximum cost per operation, each labelled NONE, SYNTHETIC, ESTIMATED (AI-read planning price, never admissible) or PENDING_OWNER. It reports every conflict with the proposed activation limits, the Mission 40 plan caps and the Cloudinary GO request ceiling. Nothing raises a limit. |
| Evidence | `media/benchmark/evidence.py` | One record per sample and per deliverable, assembled read-only from the authoritative tables (no migration): content identity, client and brand, research evidence, creative brief, provider and model, generation status, provider request and job id, usage, reconciled cost, asset hash, Cloudinary public id + version, technical validation, quality assessment, revision history, dashboard preview, and human acceptance (always PENDING). A missing value reads "not reported (mock provider)" in a mock run, never zero. |
| Readiness matrix | `media/benchmark/readiness.py`, `scripts/m41_provider_readiness.py`, `docs/sandbox/M41_PROVIDER_READINESS.json` | 5 providers × 15 checks, generated offline from the existing readiness tools without `--db` (codes and presence booleans only; no value or identifier survives the reduction). |
| API | `sandbox/benchmark_router.py` | See below. |
| CLI | `scripts/benchmark_m41.py`, `./dev.sh benchmark plan\|readiness\|run\|status` | `plan` and `readiness` are offline. `run` and `status` use the sandbox database of the running stack (human use). `run --mode live` is human only (interactive terminal, no AI or CI marker) and needs `--operator-id`, `--confirm-spend` and `--max-microcredits`. |
| Console | `/benchmark` (`components/m41le/BenchmarkView.tsx`), `/providers` (`BenchmarkReadinessPanel.tsx`), nav entry "Provider Benchmark" | The plan with its conflicts and the live command, mock runs (mode is always `mock` from the console), samples with previews, the twelve deliverables with verdict, score, origin, QC breakdown and evidence. Human acceptance always reads PENDING. |

### The live preflight

Before anything is submitted, the preflight checks:

- the operator and switches: a human operator, `confirm_spend`, real execution enabled, the kill switch and the
  staging shutdown;
- the media store: Cloudinary selected, the Cloudinary GO's upload requests left against the stage's planned
  uploads, and the Cloudinary store's own write decision for the tenant;
- every activation record per provider: owner verification of the config hash, provider approval of the routed model,
  independent billing approval, and a live GO naming this operator, with its requests and budget;
- the request inputs: consents, a routed model and an admissible OWNER_VERIFIED rate;
- the approved per-request, per-run, daily and total limits, against the spend already recorded;
- the operator's stage ceiling, and earlier requests with the same billable keys.

Any problem refuses the whole stage with every code and `network_calls: 0`, and nothing is reserved. The API answers
409 with the run DENIED (`LIVE_PREFLIGHT_REFUSED`).

## API (`/sandbox/v1/benchmark`, internal principals only)

| Method | Path | Notes |
| --- | --- | --- |
| GET | `/definition` | the typed definition |
| GET | `/plan?stage&mode&brand_id` | maximum cost per operation, conflicts, planned uploads, the live command |
| POST | `/runs` | `Idempotency-Key` required (400 otherwise). `publisher` or `brand_editor` (403 otherwise). 202 new, 200 replay, 409 DENIED or IDEMPOTENCY_CONFLICT, 422 for a deliverable outside the stage or a live subset |
| GET | `/runs` | runs in the caller's scope |
| GET | `/runs/{run_id}` | one run: samples, deliverables, plan, preflight, result |
| GET | `/runs/{run_id}/evidence` | the per-item evidence records |
| GET | `/readiness` | the committed matrix plus this stack's activation-record presence (booleans only) |

A client principal gets 403. Another brand of the same client, or another client, gets 404, never a leak.

## Mock result (2026-12-24, throwaway database, every output synthetic)

The final run of `test_m41_le_benchmark_api.py` (run 6 below) used mock providers only. Every stage reported
`network_calls: 0`, real outputs 0, publish BLOCKED and human acceptance PENDING. The evidence read returned HTTP 200
with no wire-rule error. The `spent` figure is the mock provider's synthetic usage (256 µcr), not a cost.

**First stage** (fresh brand): PREPARED, 53 objects stored.

| Item | Result |
| --- | --- |
| L1 artwork image | SUCCEEDED (mock; it answers with a reference only, so nothing is stored) |
| L2 narration | SUCCEEDED: a synthetic placeholder tone |
| L3 presenter clip | SUCCEEDED: placeholder presenter, thumbnail and captions |
| L4 composed presenter Short | PRODUCED locally: 42,101 ms, technical validation PASS (video, poster, captions, storyboard, rights manifest, validation report) |
| D01 static graphic | QC_PASSED_PENDING_HUMAN_REVIEW, 98.0 (pass 85); layout `typographic_poster`; 7 assets |
| D10 presenter Short | HELD, 95.86: the mock presenter and narration are blockers (P-PRESENTER, P-NARRATION); 20 assets |

**Full stage** (another fresh brand): PREPARED, 230 objects stored, all twelve PRODUCED with a content identity
(AWAITING_APPROVAL in the Content Command Center).

| Deliverable | Verdict | Score | Notes |
| --- | --- | --- | --- |
| D01 static graphic | QC_PASSED_PENDING_HUMAN_REVIEW | 98.0 | `framework_grid` |
| D02 static graphic | QC_PASSED_PENDING_HUMAN_REVIEW | 98.0 | `myth_fact`: the reworded myth on screen passes the claim ledger |
| D03 static graphic | QC_PASSED_PENDING_HUMAN_REVIEW | 98.0 | `editorial_split` |
| D04 financial infographic | QC_PASSED_PENDING_HUMAN_REVIEW | 98.0 | `data_hero`; figures from the verified calculation |
| D05 carousel | HELD | 88.22 | after 3 repair attempts: slides u02 and u03 still fail V-FIT (major); 25 assets |
| D06 thumbnail 16:9 | QC_PASSED_PENDING_HUMAN_REVIEW | 98.0 | shares D12's content identity |
| D07 thumbnail 9:16 | QC_PASSED_PENDING_HUMAN_REVIEW | 98.0 | shares D09's content identity |
| D08 motion graphic | QC_PASSED_PENDING_HUMAN_REVIEW | 98.0 | 17 assets |
| D09 faceless Short | HELD | 97.02 | P-NARRATION blocker (mock narration) |
| D10 presenter Short | HELD | 95.86 | P-PRESENTER and P-NARRATION blockers |
| D11 hybrid Short | HELD | 96.15 | P-PRESENTER and P-NARRATION blockers |
| D12 long-form | HELD | 93.47 | V-FIT and V-CLIP (major) on scene s04, P-NARRATION blocker |

Every item also carries the minor B-KIT finding: the sandbox brand kit is PENDING owner approval.

**Isolation run** (D02 only, scale 4, no repair): PRODUCED, REPAIR_REQUIRED, 93.0 (T-SCALE major).

Verdicts and layouts follow the run seed, which comes from the execution id, so they vary between runs. In run 3, D01
was HELD at 84.06 after 3 repair attempts, and that first stage stored 58 objects instead of 53. In run 4, the
isolation D02 was refused at its brief (see the D02 fix under Tests).

The QC verdicts are the creative lab's own rubric over synthetic outputs. None of them is a commercial quality claim,
and human acceptance is PENDING for every item.

## Cloudinary uploads versus the GO ceiling

> Superseded by Mission 43: only finished files are uploaded, at most 5 for the first stage (checklist, D5). The text
> below records the state of 2026-12-24.

Each stored object is one Cloudinary upload, and each upload is one request of the Cloudinary GO
(`cloudinary_ops.DbGovernor.begin_upload`). The store is content addressed, so an object the brand already holds is
not uploaded again. A GO allows at most `GO_MAX_REQUESTS` = 10.

Measured on the mock first stage on a fresh brand: 53 objects when no item was repaired and 58 when D01 used all 3
of its repair attempts. These cover the samples, the composed video's outputs, and every layer, keyframe and manifest
of D01 (7 assets) and D10 (20 assets). The mock D10 is always HELD by the mock narration and presenter blockers, so it
was never repaired; a live D10 can be. The live preflight therefore uses an ESTIMATED upper bound of 135 uploads
(`costs.STAGE_STORE_UPLOADS`; an assumption, not a measurement): 53 + 3 full-regeneration repair attempts of D01 and
D10 (3 × 27) + the provider image of a live L1. The API test fails if a mock first stage stores as many objects as
the bound.

The plan reports `STAGE_UPLOADS_ABOVE_GO_MAX_REQUESTS`, and the live preflight refuses with
`CLOUDINARY_GO_UPLOADS_INSUFFICIENT` (or `CLOUDINARY_GO_MISSING`) before any provider is paid. Independently, the
store's governor refuses every upload beyond the GO's request count (`GO_EXHAUSTED`), so an under-estimate can never
upload more than the GO allows. This is decision D5 in the checklist.

## Limitations and what stays disabled

- The live path ran only against in-process fake transports. No real provider, Cloudinary, YouTube or Google call
  was made, free or paid.
- The live first stage cannot pass its own preflight today, even with every record in place:
  - the HeyGen clip (USD 3–6 ESTIMATED) is above the proposed limits (D1, D2);
  - every OpenAI route and the per-image ceiling are PENDING_OWNER (D3);
  - even with no repair, the first stage stores more objects than one Cloudinary GO allows (53 measured, up to 135
    ESTIMATED, against 10; D5).
- The store upload bound is an estimate built from two mock runs. A live run's real count is unmeasured.
- The full stage has no live definition (`LIVE_STAGE_NOT_DEFINED`).
- The creative lab's artwork is mock only, so a real L1 image would be stored and shown as a sample but not composed
  into D01.
- A repeat run on the same brand holds its production runs with `TOPIC_ALREADY_PLANNED`; use a fresh brand.
- `./dev.sh benchmark run` writes to the sandbox database of the running stack. It is meant for a human; this lane
  never ran it.
- The readiness matrix was generated in this worktree, which holds no `.env`. Its tool-reported credential presence
  therefore reads absent, next to the Mission 40 names-only record. Regenerate it offline on the main checkout after
  the merge: `./dev.sh benchmark readiness`.
- Reading evidence writes the Content Command Center's read audit (`platform.content.viewed`).
- No connected Playwright run of `/benchmark`: the view's helpers are covered by pure unit specs.
- YouTube stays read-only and unpublished: no OAuth consent flow, no upload, no channel action.

## Tests (run in this worktree on 2026-12-24)

Backend files ran through `BN_CI_PG_PORT=55771 BN_CI_TEMPORAL_PORT=57571 ./dev.sh test backend <file>` (throwaway
database and Temporal; never the persistent sandbox). Every run is listed, including the failed ones.

| Check | Result |
| --- | --- |
| `test_m41_le_benchmark_unit.py` (DB-free) | run 1: 9 passed, 4 failed (a digest bug and a missing file; fixed). Runs 2 and 3: 13, then 14 passed. Final, with the live-DB file: see below. |
| `test_m41_le_benchmark_live_db.py` (fake transports) | run 1: 2 passed, 4 failed (fixed). Runs 2 and 3: 6, then 7 passed. |
| unit + live-DB files together, final code | **22 passed** (15 + 7). |
| `test_m41_le_benchmark_api.py` (mock providers, renderer) | run 1: 1 passed, 3 failed (`result.verdicts` was an id-keyed map, which the console wire rules forbid; now a list). Run 2: 1 passed, 3 failed (a `KeyError` in `evidence.py`, knowledge titles mapped twice; fixed). Run 3 (`-k "first_stage or isolation or definition"`): 3 passed, 1 deselected. Run 4 (whole file): 4 passed, but the isolation run's D02 FAILED at its brief with `COPY_CLAIM_PROHIBITED`, which that test did not assert. Run 5 (`-k "isolation or definition"`, after the fix below): 2 passed, 2 deselected. Run 6 (whole file, final code): **4 passed** in 1452.60 s; other lanes' throwaway stacks were running on the same host. |
| `./dev.sh test contracts` | ok (OpenAPI, JSON Schemas, generated TS types), after the final export. |
| Contract diff against the base | additions only: 6 paths and 15 `Benchmark*` schemas; nothing changed or removed. |
| `./dev.sh selftest`, `bash -n dev.sh` | all checks passed. |
| Frontend `npm run typecheck`, `npx eslint` on the lane files | exit 0. |
| Playwright, pure unit specs (`e2e/m41-le-units.spec.ts`, temporary config without web servers) | 10 passed. |
| Playwright, the existing nav-dependent unit specs (`m41-lane-c-units`, `m41-ld-units`, `m41-units`) | first run: 49 passed, 1 failed. The failure was a page test (`offline: the lab views…`) that needs the web server the temporary config does not start (`page.goto: invalid URL`); it was excluded afterwards and so was not run. Later runs: 49 passed. |
| Regression of existing backend files that cover the touched shared code (`test_config_environment.py`: the app factory; `test_b5_frontend_contracts.py`; `test_m38_h_infra_devex.py`: dev.sh selftest) | **61 passed** in 53.15 s. |
| `./dev.sh test security` (with the lane files staged) | secret scan: ok (0 findings). |

**The D02 fix (definition 2026-12-24.2).** The D02 myth read "A stop-loss always fills at the exact level." The
deterministic claim ledger types any sentence containing "always" as PREDICTIVE, so the brief builder refused the
brief whenever the run seed put the myth on screen (a myth/fact layout or a myth hook). The gate was right, and it
was not changed. The myth now reads "A stop-loss fills at exactly the level you set." Two checks guard this:

- a new DB-free unit test resolves every deliverable's topic exactly as the brief builder does and types all 379
  sentences, so no seed can refuse a brief;
- the isolation test now asserts that D02 is PRODUCED.

## Rollback

There is no migration, so rollback is code only:

1. Revert the Lane E commit.
2. Or remove, by hand:
   - the delimited blocks in `apps/backend/src/brain_nexus/app.py`, `dev.sh`, `apps/frontend/src/lib/nav.ts` and
     `apps/frontend/src/components/views/ProvidersView.tsx`;
   - the new files.
3. Regenerate the contract (`apps/backend/scripts/export_openapi.py`, then `npm run gen:api`).

Rows the mock runs wrote (`brain_executions`, creative and media rows) are synthetic and stay in their tenant.
