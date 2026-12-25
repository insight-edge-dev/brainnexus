# Mission 44: paused, not completed (resume here)

Paused by the owner on 2026-12-25, about 17:35 IST (12:05 UTC). This file is enough to continue without the earlier
conversation. Production HOLD. 0 real provider generation requests, USD 0 spent, 0 uploads, 0 publications, 0 activation
records, nothing pushed. No human review is recorded.

**Nothing of Mission 44 is merged into `development/dec21-home` yet**, except the small contract file of commit `7dc478f`.
The application on this machine is still the Mission 43 build. Do not restart the mission and do not redo finished work:
finish the two lanes with a WIP commit, build the studio pages, then integrate.

## 1. Branches and worktrees

Canonical checkout: `Projects/brainnexus`, branch `development/dec21-home`. Worktrees: `Projects/bn-worktrees/<folder>`.
The folder names are older than the branches in them. All five worktrees were clean at the pause; there is no stash.

| Lane | Branch | Folder | Last commit | State | Test ports (PG / Temporal) |
|---|---|---|---|---|---|
| A Real provider generation, studio backend | `m44/real-generation` | `m42-provider-creative` | `420ccce` **WIP, untested** (last tested-or-normal commit `542e062`) | stopped, unfinished | 55561 / 57561 |
| C Creative composition and quality | `m44/dashboards` | `m42-dashboards` | `9f09e66` **WIP, untested** (before it `64693d5`) | stopped, unfinished | 55581 / 57581 |
| E Category intelligence, learning, remaining RC4 | `m44/rc4` | `m42-youtube-safety` | `a840468` | finished, not merged | 55571 / 57571 |
| Studio pages for both dashboards | `m44/studio-ui` | `m44-studio-ui` | `f655936` | **prepared, not started** | choose free ports |
| Runtime (parallel steps, draft tests, publisher worker) | `m44/runtime` | none | `63d7e44` | finished, contained in `m44/integration` | |
| Join of runtime and dashboards | `m44/integration` | none | `4417319` | base of A and E | |
| Account check (temporary) | detached | `m44-account-check` | `5f9ee7a` | used by `Projects/read-provider-accounts.py` | |

Agent IDs of the paused session `5584363b-9f68-4aa3-b90b-5d87d29f0d71` (only that session can resume them; a new session starts
new agents from this file): A `abf734c62d6628293`, C `a7e575beccaeba0b7`, E `a97db18d90be57605`, finished dashboard lane
`aa695ec94dfd63a88`. At most three lanes at once on this machine (15 GB RAM).

Older worktrees (`b9-5-frontend`, `m39-e2e-scenarios`, `m39-lane-j-rc4-gaps`, `m41-journey-fixes`) are not part of this mission;
leave them.

## 2. Lane details

### A. Real provider generation (`m44/real-generation`)

**Complete and committed**
- Capped development testing mode: the owner alone authorizes; USD 15 per provider, USD 45 together, cumulative; at most 7
  days; synthetic test clients only; a person starts each test; automatic stop. Migration `0050`; ADR-0072 PROPOSED.
- Generation worker (ADR-0073 PROPOSED), account reader, prices, rights form, benchmark runner.
- Studio backend: catalogue, search, filters, previews, favourites, recents, collections, rights, preferences with inheritance,
  recommendations with reasons, manual override, estimates, ten workflow node types, template `youtube_short_studio`. Migration
  `0055`. All routes are under `/sandbox/v1/studio` (`sandbox/studio_router.py`).
- ElevenLabs model catalogue, credits reserved and reconciled per order (migration `0056`); credits checked before the first
  order; speech model as a preference; public Voice Library.
- A failed, empty or partial catalogue read never replaces stored records. An unknown price is never zero: it runs only
  under a maximum the owner states.

**In progress (`420ccce`)**: one typed sentence covers the small and the full stage; the small stage no longer ends the
authorization. Files: `apps/backend/scripts/activate_benchmark.py`, `connectors/development_mode.py`,
`media/benchmark/costs.py`, `media/benchmark/runner.py`, `tests/test_m44_activate_benchmark.py`,
`tests/test_m44_real_benchmark_db.py`, `docs/approvals/M44_OWNER_APPROVAL_REQUEST.md`.

**Tests**
- Passed before the WIP edit: the three earlier failures in `test_m44_activate_benchmark` (whole walk smoke and full, one-sentence
  test), `test_b9c_production_runs`, `test_m44_speech`, `test_m44_language`; earlier sets of 886 and more.
- Interrupted, 26 passed and none failed, but code changed during the run, so **repeat**: `test_m44_generation_worker_db`,
  `test_m44_studio_run_db`, `test_m44_execution_media`, `test_m44_real_benchmark_db`, `test_m38_presenter_pipeline_db`.
- Not run: the two new tests in the WIP files, `test_m44_development_mode` after the edit, `test_m41_le_benchmark_unit`,
  `test_m41_le_benchmark_api`, `test_home_b_pipeline_db`, `test_m43_workflow_editor*`, `test_m43_provider_selection`.

**Next action** (Git Bash, root of `m42-provider-creative`):
```bash
BN_CI_PG_PORT=55561 BN_CI_TEMPORAL_PORT=57561 ./dev.sh test backend src/brain_nexus/tests/test_m44_activate_benchmark.py src/brain_nexus/tests/test_m44_development_mode.py src/brain_nexus/tests/test_m44_real_benchmark_db.py
```
Then: fix failures and commit normally; run the repeated and not-run tests; bring ADR-0072 (still says the test ends with each stage),
ADR-0074 and CONFIGURATION up to date; use `core.contracts.UtcTimestamp` in `provider_selection_router.py` and remove the
`PROVIDER_TS` exemption in `apps/frontend/src/lib/sandbox-client.ts`. Only after that is the approval request ready for
the owner.

**For review by a person:** the lane changed two existing tests, `test_b91_activation_db` (USD 15 limit) and
`test_b96_rls_catalog` (two owner-only read exceptions).

### C. Creative composition and quality (`m44/dashboards`)

**Complete and committed** (`997a929` to `64693d5`): a visible defect blocks whatever the average score; bounded repair;
asset plan; vertical videos use the whole frame; the presenter's face stays clear; readable sizes on a phone; no
strike-through for Hindi myths; headline beside the subject; Hindi pieces without approved Hindi notice wording are held; captions
and speech timing; disclosure texts. The held Short (V-CONTRAST 3.17) is fixed in `7c829dc`; the joined branch lacks it.

**In progress (`9f09e66`)**: `media/creative/charts.py`, `layouts.py`, `tests/test_m44_media_quality.py`.

**Tests**: before the last edits 280 passed and 1 failed, a second group of 172 passed. **Failing now:**
`test_a_drawn_cover_fits_whatever_its_line…` (16:9 cover with a very long topic). Final group interrupted; no suite ran
completely on the WIP state.

**Next action**: shrink the 16:9 headline in `layouts.thumbnail` as already done for 9:16, then from the root of `m42-dashboards`:
```bash
cd apps/backend && T=$(ls src/brain_nexus/tests/test_m44_{media_quality,speech,asset_plan}.py src/brain_nexus/tests/test_m43_{production_design_db,production_design,creative_design,creative_types}.py src/brain_nexus/tests/test_m41_lc_*.py src/brain_nexus/tests/test_b7c_render.py) && cd ../.. && BN_CI_PG_PORT=55581 BN_CI_TEMPORAL_PORT=57581 ./dev.sh test backend $T
```
Then look at new renders, and run the production-design tests again on the joined code.

**Known defects**: in 16:9 video a subject at the picture's edge can be cut; a square video's corner picture can lose its
right edge; 16:9 covers keep small fine print; with a cutaway the calculation note shows only during the cut; one presenter
caption reads too fast.

**For other lanes**: A stores the ElevenLabs alignment in `ProviderInput.words` as `(word, start_ms, end_ms)`; the
publishing side appends `ai_disclosure.caption` to post captions; the contract gains `asset_requests`,
`asset_requests_refused`, `repair_limits.max_new_assets`, `rubric_score`, `blocking_defects`, `awaiting_decision`, `advice`,
`external_review`, `CreativeLabItem.language`, `CreativeLabProviderMedia.artwork`.

Contact sheets (local fixtures, **not** AI output): `.local/m44-creative-review/` in the canonical checkout, scripts in `tools/`.
Some renders in sheets 1, 3 and 4 are older than the last layout edits.

### E. Category intelligence and remaining RC4 (`m44/rc4`): finished

- Approved learning and brand strategy steer topic, format, opening and writing of the next piece; each run records what it
  used; measured results count only from approved reports; synthetic numbers are shown, never scored.
- Two brands of one client run apart; one brand can no longer take all run places of its client.
- Long approved facts become readable scenes in their exact words (English and Hindi).
- Twelve original RC4 test behaviours, brain monitor speed, small defects. Migration `0054`.
- RC4 on this branch (627 requirements): 317 implemented and tested in the sandbox, 67 partial, 35 not live-validated, 69 disabled by
  scope, 13 externally blocked, 126 waiting for governance, 0 missing. The canonical branch still says 301 / 84 / 34.
- **Open review before the merge:** a counting rule changed in `tools/sandbox/rc4_requirements_m38.py` (commit `2674f7e`): an original
  test may rest on its own named tests instead of its linked capabilities. T019, T027 and T062 moved this way without new code.
  Accept or take back.
- Tests: final suites 131 + 85 + 38 + 15 passed; type check, lint, contract and interface-map checks passed.
- Limits: sandbox evidence only; `prompt_template` learning is not used yet; the Hindi speech pace (2.3 words/s) and the 5 %
  tolerance are assumptions; Hindi search normalisation drops vowel signs; `media/subtitles.py` shares cue time by length.

### Avatar & Voice Studio pages (`m44/studio-ui`): not started

The branch holds the regenerated contract at an older state of A. First merge the finished `m44/real-generation` into it and
regenerate the contract. Then build, for Super Admin and client:
- presenter and voice browser (12,307 looks: pages, search, filters, previews, favourites, recents, approved collections), custom
  avatars with consent, rights, Voice Library, speech models;
- preferences at platform, client, brand, channel, automation and request level, showing what is inherited; automatic choice
  with reasons, manual override; cost estimate before any billable run; catalogue import, switch and synchronization (Super Admin);
- settings panels for the ten nodes in Automation Studio; previews inside execution details;
- Content Command Center gaps: full screen, regeneration requests, publication history;
- display of test mode, budgets and credits; benchmark page with content.

Owner's rules: no nationality or ethnicity from names or looks; no standalone HTML gallery as the final product; no `.env` edits to
change a presenter or voice; keys stay on the server; Kavya is the benchmark presenter only, never a default; Bella and Anjali
are editable starting preferences.

## 3. Integration sequence

1. Finish A and C (next actions above); decide the RC4 counting rule of E.
2. Build the studio pages on the finished A.
3. Merge into `m44/rc4` or a new `m44/final` branch: A, C, E, studio pages. At the pause a trial merge of each pair of A, C and E showed no text
   conflicts. **The migrations still need work by hand:** `0054` and `0055` both follow `0052`. Make one chain
   `0049 → 0050 → 0051 → 0052 → 0054 → 0055 → 0056` (`down_revision` of `0055` becomes `0054_learning_and_limits`) and set
   `SCHEMA_REVISION` in `core/content_items.py` to the last one. `0050` differs between A and E: A's longer version with the development mode is the right one.
   `0053` stays unused.
4. Regenerate: `apps/backend/scripts/export_openapi.py`, then `npm run gen:api` in `apps/frontend`; RC4 status and interface map.
5. Remove the expected-failure mark in `test_m44_parallel_steps` (A fixed the reservation race). Run the targeted tests of the joined code.
6. Merge into `development/dec21-home`. Back up (`./dev.sh sandbox backup`), migrate `0049` to `0056`
   (`./dev.sh sandbox migrate`), start the application and the needed workers, import the presenter catalogue and the first
   preferences.
7. Check both dashboards in the browser; run the whole chain for several clients with simulated providers.
8. Owner's approval (section 5), then the small real stage, look at the real files, then the full stage.
9. **One** complete final regression, RC4 matrix, testing and operator guide, reports, final commit. Then delete the temporary files
   `Projects/read-provider-accounts.py`, `Projects/presenter-previews.html` and the worktrees no longer needed (unlink junctions first).

## 4. State of this machine at the pause

| What | State |
|---|---|
| Database `bn_sandbox_dev` | `0049_provider_selection`, no open or prepared transactions. No Mission 44 migration was applied |
| Backup | `.local/backups/20261225T120123Z` (dump, media store, production runs, state); checksums verified; the dump lists 139 tables with data. Not test-restored, and on the same disk |
| Runs | 5 automation runs wait for approval. 8 Central Brain workflows of 2026-12-20 are open in Temporal and wait there |
| Schedules | 6 of the synthetic demo clients. A run that falls due while the machine is off follows the schedule's catch-up rule at the next start |
| Provider requests | 562, all `mock`. 0 activation records, 0 publication jobs. 359 media records |
| HeyGen catalogue | 12,307 looks: `.local/heygen_catalog.json`, copy `.local/backups/heygen_catalog-20261225.json` (identical) |
| Account reading | `.local/provider_accounts.json`, copy in `.local/backups/`: ElevenLabs Creator active, Bella and Anjali found, HeyGen wallet read. Speech credits were not in this reading |
| Settings | keys and voice settings in the git-ignored `.env` of the canonical checkout only; not copied to worktrees |
| Application, workers, sign-in, watchdog, WhatsApp gateway | stopped |
| Docker containers of the project | stopped, containers and volumes kept |

## 5. Waiting for the owner

1. Do you have the right to use the voices Bella and Anjali commercially under your ElevenLabs Creator plan?
2. Does HeyGen allow commercial use of its stock presenters when paid from the prepaid API balance? Its terms say "eligible paid
   plans" and do not mention API credit; HeyGen support can answer.
3. Later, after step 6 of section 3: read the accounts again (`.\dev.ps1 activate-benchmark --read-accounts`; paid speech is refused until the credits
   are known), confirm prices and the Cloudinary plan, and type the authorization of
   `docs/approvals/M44_OWNER_APPROVAL_REQUEST.md` (on branch A): small stage at most USD 3.42, both stages at most USD 16.81.
   The ceilings of USD 15 per provider and USD 45 together are proposals, **not** an approval to spend.
4. Hindi wording of the notice "Educational content only. Not financial advice. Trading involves risk of loss."
5. Still open from before: 29 RC4 placement decisions, brand kit, reviewers and release approvers for staging and production,
   backup on another disk, visibility of the GitHub repository.

The owner decided to keep the existing provider keys: do not ask for rotation. The application refuses account reads, authorizations
and paid runs from an AI session. That is intended; never work around it.

## 6. Commands

Start (Docker Desktop first), Git Bash, in `Projects/brainnexus`:
```bash
export PATH="$HOME/AppData/Local/Programs/node-v24.11.0-win-x64:$PATH"
export BN_MEDIA_STORE_BACKEND=local BN_TEMPORAL_DISPATCH=queue
./dev.sh infra up && ./dev.sh idp up && ./dev.sh up && ./dev.sh wa up && ./dev.sh health
```
Sign in at http://127.0.0.1:3100/session (accounts: `PRODUCT_TESTING_GUIDE.md`).

Stop: `./dev.sh workers stop all && ./dev.sh stop && ./dev.sh infra stop`

Check the checkpoint: `git worktree list` and compare the commits with section 1.

To resume, tell Claude Code, opened in `Desktop/Development`:
> Resume Mission 44. Read Projects/brainnexus/docs/sandbox/M44_PAUSE_AND_RESUME.md and continue at section 3.

Never: `./dev.sh sandbox reset` or `sandbox init`, pushes, deployments, real publishing, paid calls without the owner's recorded
authorization, deleting backups or volumes, changing encryption keys.
