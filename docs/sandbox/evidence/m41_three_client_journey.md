# Mission 41 lane F: three-client product journey and cross-client isolation matrix

Sandbox, pre-T00. Synthetic data and mock providers only. This is operator-approved scope beyond RC4
(`docs/sandbox/PRODUCT_REQUIREMENTS_OPERATOR.md`, OP-02 to OP-06, OP-08 to OP-10, OP-12 to OP-15 and OP-17). None of
it is an RC4 requirement, and none of it is gate evidence: every artefact is synthetic.

**Status: TESTED (sandbox), REVIEW_PENDING.** A named independent human reviewer has not signed off.

- Branch: `feat/M41-LF-three-client-journey`, based on `c9b23ff` (which merges PA, PB, LB, LA and LD).
- Date: 2026-12-24.
- Every result below was observed in this lane. Anything not run here is marked as such.

## Files

| File | What it is |
|------|------------|
| `apps/backend/src/brain_nexus/tests/test_m41_e2e_three_client_journey.py` | The journey: 16 ordered tests, run against a throwaway DB with Temporal and real workers |
| `apps/backend/src/brain_nexus/tests/test_m41_isolation_matrix.py` | The isolation matrix: 114 table-driven tests |
| `apps/frontend/e2e-integration/m41-three-client-journey.spec.ts` | Connected Playwright spec with 8 tests. It is read-only and **must run centrally** |
| `apps/backend/src/brain_nexus/tests/test_m38_e2e_three_clients.py` | Mission 38 helpers, extended so lane F can reuse them; backward compatible |
| `apps/backend/src/brain_nexus/sandbox/intelligence_collect.py`, `apps/backend/src/brain_nexus/sandbox/knowledge_acquisition.py` | The defect fix (see "Defect found and fixed") |

The journey reuses the existing infrastructure rather than duplicating it:

- From Mission 38: `RealCoreWorker` (the real core worker, `worker_main._build_workers("core")`, running in the test process), `_activate`, `_fires`, `_wait`, `_run_failure`, `_temporal_brain_state`, `cleanup_temporal`, `_count` and `_ok`.
- From Mission 37: `MediaWorkerProcess`, which runs the media worker as its own OS process.
- From Lane D: the `m41ld_support` world (principals and taxonomy seed).

The Mission 38 helpers changed only as follows:

- `_activate`, `_fires` and `_run_failure` take optional principals, rotation and name.
- `cleanup_temporal(schedule_ids, queue, reason)` is now public. The module's own `_cleanup_temporal(world)` calls it with the same schedules and the same reason as before.

## The journey (`test_m41_e2e_three_client_journey.py`)

The journey drives only the product APIs, the real core worker and the media worker process. Dispatch is `BN_TEMPORAL_DISPATCH=queue` on a unique queue, and `BN_PROVIDER_CONFIG` points at a file that does not exist, so only the mock provider is configured. Its SQL only reads evidence; it writes nothing. Three client organisations take part, each with two brands (`<client>-one`, `<client>-two`):

| Client | Taxonomy subtree it is authorized for → niche | Its automation | Its production topic |
|--------|-----------------------------------------------|----------------|----------------------|
| Forex education | `finance/trading/forex` → `…/forex-education-beginners` | static_graphic (WhatsApp) | Position sizing basics for forex beginners |
| Real estate | `real-estate` → `real-estate/residential-property/home-buying/first-time-home-buyers`. The seed has no real-estate branch, so the Super Admin adds it in test_01 through the taxonomy API, not SQL | carousel (WhatsApp) | Down payment basics for home buyers |
| Home workouts (non-finance, from the seed) | `health-fitness` → `health-fitness/fitness/strength-training/home-workouts` | youtube_short (YouTube) | Bodyweight squat basics for home workouts |

What each test proves. Each check holds for every client unless noted, and the run records the proven steps per client.

| Test | Proven |
|------|--------|
| 01 | The Super Admin (platform admin) creates and activates each client through the platform API. A client admin cannot create a client, list all clients or edit the taxonomy (403) |
| 02 | Separate portals. `/portal/me` reports super_admin for the platform admin and client/client_admin or client/client_viewer for the client's own people, and only the Super Admin has `content.read_all_clients`. Another client's record answers 403/404 without its name |
| 03 | The Super Admin authorizes each client's taxonomy subtree; a client cannot authorize itself (403). The client creates its brands and picks its niche. Another client's niche is refused with 403 `NICHE_NOT_AUTHORIZED`, another client's taxonomy with 403, and other clients' niches never appear in the client's taxonomy view |
| 04 | A competitor, a research source and a taxonomy-aware knowledge source are registered, each with a permission basis. The knowledge source uses the fixture collector; real collectors ship disabled. A viewer cannot register a source (403), and a knowledge source without a permission basis is refused (422) |
| 05 | Historical data: an API backfill of the knowledge source completes, synthetic, and its items are `unreviewed` and in the client's own niche only. Six dated competitor research items are recorded for the past week |
| 06 | Three knowledge levels, each with an independent review: brand memory (chunks approved by a separate reviewer), shared knowledge (platform admin 1 adds an item, self-review is refused with 403 `SELF_APPROVAL`, platform admin 2 approves it) and private client intelligence (the collector's self-review is refused with 403 `SELF_APPROVAL`, a second client admin approves). A brand knowledge grant follows. The client sees only the shared knowledge of its own taxonomy, and the composer returns all three levels and nothing of another client |
| 07 | Scheduled collection: a 30 s sandbox schedule is synced to a Temporal Schedule (`present`). A run then completes on its own: trigger `schedule` only, the system actor, and a workflow id derived from the schedule id |
| 08 | Opportunities come only from the client's own research topics (no overlap with the other clients) and carry evidence item ids. Own coverage is `not_reported`, never zero. A weekly brief is generated; a viewer's review is refused (403) and an independent reviewer marks it reviewed |
| 09 | Each client's automation, independently approved, fires on its own through its Temporal Schedule (fire source `temporal`, outcome `executed`) and stops at awaiting approval; nothing is triggered by hand. After the fire, the schedules are paused and in-flight runs drain. Every media job since the start of the step then SUCCEEDED on the media worker process (`worker_identity` `media:<pid>@…`), synthetic, with `publish_status` BLOCKED. The `ar-…` content item is awaiting approval with synthetic assets |
| 10 | A W09 (shorts) production run per client reaches AWAITING_APPROVAL with its opportunity-discovery and content-strategy stages PASS. Its execution's "why this topic" (`/why`) gives the workflow and the normalized topic, and records context and used (provided/cited) references at the shared, client and brand levels. The `knowledge_references` rows all belong to the client and brand, and their count matches `/why`. Shared titles are withheld. The other clients get 404 `NOT_FOUND`. W09 has no editorial-brief (C018) step, and `/why` says so: no selected idea. A W06 run per client then shows `/why` naming the editorial brief's selected idea and its reason. The production media rendered on the media worker process, and at least one asset per client was read back through the store abstraction (local backend) with a matching SHA-256 |
| 11 | The Super Admin content list and overview hold all three clients' items, with tenant and client name. Each client's admin and viewer list only their own items, and the viewer's overview has no clients. Another client's item answers 404 `NOT_FOUND`, and listing another tenant answers 403 `SCOPE_DENIED` |
| 12 | The preview serves hash-verified bytes (`x-synthetic: true`, `cache-control: private, no-store`); for the other clients it answers 404. These approval attempts are refused: self-approval (the requester's actor id holding the approver role) with 409 `SELF_APPROVAL`, the client viewer with 403 `FORBIDDEN`, and the Super Admin with 403 `SCOPE_DENIED`. The approver requests a revision, the editor regenerates version 2, self-approval of version 2 is refused, and an independent approver approves it (GO) |
| 13 | Only the requester can resume the run (the approver cannot). Advancing it gives AWAITING_EVIDENCE and the item is `scheduled`: schedule intent PREPARED, NOT_PUBLISHED, no verified publication. The Published Library is empty with `live_publishing` OFF. In the DB, these tenants have 0 `publish_records`, 0 non-synthetic `publication_jobs`, and every `schedule_intents` row is NOT_PUBLISHED |
| 14 | Synthetic observations lead to the W16 report, which is decided by the independent approver: stage 18 PASS with verdict SYNTHETIC_ONLY, 2 synthetic observations, decision GO. Stage 19 (W18) is HELD as synthetic, and the run ends COMPLETED_WITH_HOLDS, not published. A human then creates a brand-level strategy proposal in the Learning Center that cites the W16 execution. The proposal's checks: approval before evaluation gives 409 `EVALUATION_REQUIRED`; the evaluation passes, synthetic, with `counts_as_evidence` false; the editor's approval gives 403 `APPROVER_REQUIRED`; the same actor with an approver role gives 403 `SELF_APPROVAL`; other clients' approvers get 404. The independent approver approves and activates it (ACTIVE) |
| 14b | *Added by Mission 41 Lane G (finding 7).* For each client, the run's independently approved W16 report seeds a Learning Center strategy proposal through `POST /sandbox/v1/learning/proposals/from-execution` (201). The server-built citation names the W16 execution, verdict SYNTHETIC_ONLY, decision GO, the content execution it measured, and that lineage's `knowledge_references` (the total and the levels match the DB). The proposal is PROPOSED with `auto_apply`, `fine_tuning` and `counts_as_evidence` false. A repeat answers 200 with the same proposal, and the other clients get 404 |
| 15 | The Super Admin suspends the home-workouts client. The other two clients' scheduled knowledge collections keep completing. The suspended client's Temporal Schedule keeps firing (recent actions after the suspension), but no knowledge collection run is recorded for it, via either the API or the DB. **This step depends on the defect fix below.** *Changed by Mission 41 Lane G (finding 8):* the suspension now pauses the client's schedule on Temporal at once, so the test asserts `paused` and an unchanged Temporal action count over 35 s instead of new fires; the "no run recorded" checks are unchanged |
| 16 | Zero non-mock provider requests, both overall (unchanged from the baseline) and for these tenants. Zero `publish_records`. Each client has its own mock usage records, and no brain execution belongs to a brand of another tenant |

## The isolation matrix (`test_m41_isolation_matrix.py`, 114 tests)

The matrix is table-driven: a future surface is one more `ApiRow` or `DbRow`. The clients are created through the platform API. Its SQL only reads evidence, with two exceptions: one insert that proves the database refuses a cross-client write, and the removal of the module's Cloudinary rows at the end, as the lane B modules do.

| Layer | Surfaces | Proven |
|-------|----------|--------|
| API (85 rows) | The counts are rows per surface. Content Command Center 11 · portal 2 · taxonomy 4 · niches 3 · knowledge grants 4 · client intelligence 6 · shared knowledge 3 · promotions 6 · why this topic 3 · composer 1 · Learning Center 5 · creative media assets 5 · Intelligence Hub research 14 · knowledge sources 9 · automations 9 | Another client's principal gets the existing code: 403 for another client's path, 404 for another client's record addressed through its own scope. The promotion consent/withdraw routes answer 409 `INVALID_STATE` for any id that is not the caller's open promotion (*Mission 41 Lane G, finding 3:* now 404 `NOT_FOUND` for another client's or an unknown id; the two rows expect 404 and keep their oracle check). Rows with an `oracle` (39 rows) prove that the owner's id is answered exactly like an id that names nothing. No body carries the owner's canary or ids. Every read refusal (44 rows) has an owner control: the owner's own request answers 200. 14 controls must also return the canary |
| API, listings | Own lists | Hold only the caller's records; another client's refusals changed nothing of the owner's |
| DB (22 tables + 1 write) | `client_taxonomy_authorizations`, `brand_niche_selections`, `brand_knowledge_grants`, `client_intelligence_items`, `knowledge_promotions`, `knowledge_sources`, `knowledge_collection_runs`, `knowledge_references`, `learning_proposals`, `content_revisions`, `brain_executions`, `competitors`, `research_sources`, `research_collections`, `research_items`, `research_raw_evidence`, `intelligence_briefs`, `automations`, `automation_versions`, `automation_schedules`, `automation_schedule_fires`, `automation_runs` | Each table has RLS enabled and forced. Under the app role, another client's rows count zero, and another brand's too where the policy is brand-scoped; the owner control count is above zero. A cross-client insert into `knowledge_references` is refused by the database: the `m41ld_brand_of_tenant` trigger (23503) answers first, ahead of the RLS WITH CHECK (42501) |
| Workflow | Automation, research and knowledge fire activities | A fire addressed to client B never runs client A's schedule or source (`SCHEDULE_NOT_FOUND` / `NOT_FOUND`, no new rows), and schedule-id parsing never maps A's id to B. A suspended client's fires are refused while the other clients keep collecting, and reactivation restores collection. The activities are called directly here; the Temporal-level drill is journey test 15 |
| Media | Content Command Center media; creative assets on the local store; creative assets on Cloudinary | **Content Command Center:** another client's hash answers 404 before any store call (the local store is spied). **Creative assets, local store:** reads touch only the caller's own namespace, never the owner's. **Creative assets, Cloudinary:** tested through the signature-verifying fake transport (no network, placeholder credentials). Another client gets 404 before any provider request. The DB holds the identity (`public_id`) and never a delivery URL, signature or expiry, and the asset is invisible to another tenant or brand |

## Defect found and fixed

**A suspended or archived client kept collecting.** Mission 37's rule is that a suspended client starts nothing, and the automation scheduler already refused (`CLIENT_SUSPENDED`). Two paths did not:

- research collection (`CollectionRunner.run`, `apps/backend/src/brain_nexus/sandbox/intelligence_collect.py`);
- taxonomy-aware knowledge collection (`KnowledgeAcquisition.run`, `apps/backend/src/brain_nexus/sandbox/knowledge_acquisition.py`).

Both kept running on their Temporal fires and through the API. Suspending a client cancels queued automation runs and re-syncs automation schedules, but it does not touch knowledge or research schedules.

- **Cause:** neither run checked the client's status.
- **Fix:** each run now reads the client's status after the idempotent replay and before any work. A suspended or archived client gets 403 `CLIENT_SUSPENDED` / `CLIENT_ARCHIVED` (`CollectionRefused` / `ClientError`). The fire activities report it as outcome `refused`, and nothing is written. For knowledge collection the check applies to client-level sources only; platform sources belong to the operator.
- **Test:** `test_m41_isolation_matrix.py::test_a_suspended_clients_collection_fires_are_refused_while_other_clients_collect`, plus journey test 15 at the Temporal level.
- **Red before the fix**, observed twice:
  1. First run: the knowledge fire answered `collected`.
  2. Second run, which reports every path at once: the knowledge fire and the research fire answered `collected`, and the knowledge API answered 200. The research API's value is truncated in the log, but the new rows (`knowledge_collection_runs` +2, `research_collections` +2) show that both API calls collected too. The automation fire was already `skipped CLIENT_SUSPENDED`.
- **Green after the fix.**
- **Rollback:** revert the two hunks, which restores the previous behaviour. The matrix test then fails, as it did before the fix. Journey test 15 should fail too, but this was not observed: every journey run had the fix.

## Findings (not changed; reported for owners)

*Mission 41 Lane G* (`feat/M41-LG-journey-fixes`, operator-approved beyond RC4) fixed findings 3 and 7 to 13. Each one carries a "Fixed by Lane G" note below; the details, the tests and the rollback are in `docs/sandbox/evidence/m41_lane_g_journey_fixes.md`. Findings 1, 2, 4, 5 and 6 are unchanged. For finding 6, the Lane G evidence lists the options for the owner to decide.

1. **Long topics HOLD.**
   - W09 Shorts cover: the headline must wrap into at most 3 lines of 16 characters (1080 px frame minus the safe zone, at 96 px). "Down payment basics for first-time home buyers" fits no variant, so `cover checks failing: has_eligible_variant` HELD the run.
   - W10 static/carousel: the title is the topic plus a suffix, and HOLDs above 60 characters (`headline_length_ok`).

   Both are honest content-quality HOLDs, not defects. The journey uses shorter topics. Product idea (PROPOSED): offer a shortened headline variant.
2. **W09 and W08 `/why` select nothing.** They have no editorial-brief (C018) step, so `/why` has no selected idea and says so. Topic selection happens in production stage 3, outside the brain execution.
3. **Foreign promotion ids answer 409.** Promotion consent/withdraw on another client's id answers 409 `INVALID_STATE` rather than 404. There is no leak and no existence oracle (checked).
   *Fixed by Lane G:* an id that names none of the caller's promotions (another client's or unknown) now answers 404 `NOT_FOUND`, the same answer for both. The caller's own closed promotions keep 409 `INVALID_STATE`, and the transitions are unchanged. The two matrix rows now expect 404 and keep their oracle check.
4. **Creative-asset local reads.** A local store read happens in the caller's own namespace before the ownership 404. It never touches the owner's objects.
5. **A cross-client DB insert is refused by the trigger first.** The brand-ownership trigger answers (23503) before RLS (42501).
6. **Approved automation content cannot reach `scheduled`.** Only the requester may advance the run, and the requester is the automation runner. Scheduling of `ar-…` items was therefore not proven.
   Not changed by Lane G (out of scope by instruction); the options for the owner are in the Lane G evidence.
7. **No API turns W16/W18 output into a Learning Center proposal.** The journey's proposal is created by a human and cites the W16 execution.
   *Fixed by Lane G:* `POST /sandbox/v1/learning/proposals/from-execution` turns an independently approved (GO) W16 report or W18 proposal of the caller's own brand into one strategy proposal. The server builds its citation: the execution, the decision, and the knowledge references of its lineage. It stays a proposal. The new journey test 14b uses it.
8. **Knowledge schedules are not paused on suspension.** They are refused at fire time (the fix).
   *Fixed by Lane G:* suspending or archiving a client now pauses its research and client-level knowledge schedules on Temporal. Only reactivation resumes them. The fire-time refusal stays as defence in depth, and journey test 15 now asserts the pause.
9. **Untested on a suspended client:** research analysis and brief generation.
   *Fixed by Lane G:* both are refused for a suspended or archived client (403 `CLIENT_SUSPENDED` / `CLIENT_ARCHIVED`), and nothing is written.
10. **Finance-only fixtures.** The Intelligence Hub fixture collector and normalizer are finance-only, so the journey records the research items through the API.
    *Fixed by Lane G:* the fixture collector and the normalizer follow the category on record. Real estate and home workouts have hand-written synthetic vocabularies. Any other category gets synthetic topics built from its own taxonomy names and keywords, which state no domain fact. The personal-finance output is unchanged. Several authorized categories that need different vocabularies, with no brand niche, are refused (`FIXTURE_CATEGORY_AMBIGUOUS`), never guessed. Real collectors stay disabled.
11. **`_s3_plan` hardcodes the calendar category "forex"** (`ScenarioRunner._s3_plan`, `apps/backend/src/brain_nexus/scenarios/runner.py`), whatever the client's niche.
    *Fixed by Lane G:* the category comes from the brand's niche, else from the client's single authorized subtree. With nothing on record, or an ambiguous record, the run HOLDs with an honest code before any calendar entry is written. The finance disclaimer follows the run's own classification. So do the finance-only rules of the content policy, in the compliance stage and the presenter script gate.
12. **Brief review has no separation of duties.** From reading `IntelligenceService.review_brief`: it does not compare the reviewer with the person who requested the brief. The journey uses a separate reviewer.
    *Fixed by Lane G:* the requester can neither review nor reject the brief (403 `SELF_APPROVAL`, RC4 R16-02). This is checked by actor id and by human. A brief with no recorded requester fails closed (409 `REQUESTER_UNKNOWN`), and every refusal is audited.
13. **Cloudinary owner preview is untested.** The Content Command Center's `_media_store` calls `store_from_env(root)` without `db`, so under the Cloudinary backend its media goes through GrantGovernor (a database-issued grant file) and not the live activation records. The matrix proves the refusals there; owner preview through Cloudinary was not exercised.
    *Fixed by Lane G:* the Content Command Center media store now uses the live activation records, with an ownership re-check before any provider read. Owner preview through the signature-verifying fake transport is tested (no network).

## Commands and observed results

Each command was run from the worktree root, one at a time, with free RAM checked before launch (rule: at least 2.5 GB). The full form is:

```
BN_CI_PG_PORT=55751 BN_CI_TEMPORAL_PORT=57551 ./dev.sh test backend src/brain_nexus/tests/<file> [args]
```

Logs are in `.run/m41-lf/` (git-ignored). In the table, the command column gives only the file and its arguments.

| Run | Command (file and args) | Observed |
|-----|------------------------|----------|
| defect red 1 | `test_m41_isolation_matrix.py -k suspended` | 1 failed, 113 deselected (40.96 s): knowledge fire `collected` |
| defect red 2 | same | 1 failed, 113 deselected (34.84 s): see the defect section. **This run was launched with 2.34 GB free, below the 2.5 GB rule**; from then on RAM was checked before every launch |
| defect green | same, after the fix | 1 passed, 113 deselected (57.06 s) |
| matrix 1 | `test_m41_isolation_matrix.py` | 3 failed, 111 passed (48.73 s). Promotion consent/withdraw answered 409 `INVALID_STATE` where the rows expected 404; the cross-client insert was refused with 23503 where 42501 was expected. The promotion rows now expect the observed 409, with an oracle check that an unknown id gets the very same answer. The insert assertion now accepts the trigger's 23503 or the RLS 42501, each with its message checked: either is a database refusal |
| matrix 2 | `test_m41_isolation_matrix.py` | **114 passed (40.70 s)** |
| matrix 3 | same, after owner controls were added to the 8 read-refusal rows that lacked one | **114 passed (50.99 s)** |
| journey 1 | `test_m41_e2e_three_client_journey.py -s` | 12 failed, 4 passed (20.81 s). The test expected `review_state` `pending`; the product's value is `unreviewed`. The rest cascaded |
| journey 2 | same | 7 failed, 9 passed (259.94 s). Real-estate carousel HELD on `headline_length_ok`; W09 `/why` `selected` None (no C018 step); the rest cascaded |
| journey 3 | same | 5 failed, 11 passed (290.66 s). Real-estate W09 HELD on its cover checks; the rest cascaded |
| journey 4 | same | **16 passed (486.08 s)**. The proven-steps record lists steps 1–15 for all three clients, plus the suspension drill for the home-workouts client. Temporal teardown: 9 schedules deleted, 0 workflows terminated |
| regression | `test_m41ld_acquisition.py` | 51 passed (65.46 s) |
| regression | `test_m40r_intel_collect.py` | 25 passed (20.72 s) |
| regression | `test_m40r_intel_schedules.py` | 3 passed (134.66 s) |
| regression | `test_m38_e2e_three_clients.py -s` (after the helper refactor) | 1 passed (803.92 s). Its teardown, now through the shared `cleanup_temporal`, deleted 5 schedules and terminated 2 workflows |
| security | `./dev.sh test security` (with the lane's files staged, so they are scanned) | `secret scan: ok (0 finding(s))`, exit 0 |

How each journey failure was resolved:

- **Journey 1:** the test was corrected to the product's actual value (`unreviewed`).
- **Journeys 2 and 3:** the test data were changed and no assertion was weakened. The topics were shortened (finding 1). The W09 `/why` assertion now states W09's real behaviour, and a W06 run was added to prove the selected-idea explanation (finding 2).

A temporary probe module (`test_m41lf_probe.py`, 1 passed, 38.49 s) was used to read the product's responses during development. It was deleted before commit.

Frontend (from `apps/frontend`, no `npm install`; `node_modules` is the main checkout's junction). The results below are from the re-run after the spec's final edit:

| Command | Observed |
|---------|----------|
| `npx eslint e2e-integration/m41-three-client-journey.spec.ts` | exit 0 |
| `npm run typecheck` | exit 0 |
| `npx playwright test --config playwright.integration.config.ts --list e2e-integration/m41-three-client-journey.spec.ts` | 8 tests listed, exit 0 (listed, **not run**) |

## What must run centrally

The connected spec `apps/frontend/e2e-integration/m41-three-client-journey.spec.ts` was **not run in this lane**, which has no live stack. It needs the live local stack (`./dev.sh up`, with the frontend rebuilt from these sources) and the default dev principal, a client team member of `tenant-synthetic-1`:

```
cd apps/frontend && npx playwright test --config playwright.integration.config.ts e2e-integration/m41-three-client-journey.spec.ts
```

The base URL is `BN_E2E_BASE_URL`, default `http://127.0.0.1:3100`.

The spec is read-only. It creates, decides, collects, publishes and spends nothing, and it allows loopback requests only.

**When it skips.** A module-level probe of `/api/sandbox/portal/me` skips every test, with the reason, in any of these cases:

- the stack is unreachable;
- the BFF answers an error;
- the principal is not a client member of `tenant-synthetic-1`.

A test that needs records the sandbox does not hold (content items, an execution) is also skipped with its reason; it is never passed vacuously.

**What it checks:**

- the client navigation;
- the Super Admin refusals (403 `PLATFORM_ADMIN_REQUIRED`, with the pages' explain mode);
- the BFF cross-client refusals (403 `SCOPE_DENIED`, 404 `NOT_FOUND`);
- that the Content Command Center rows are the backend's own records with the synthetic badge;
- the knowledge levels;
- "why this topic" references and rationale;
- the Learning Center flags (fine-tuning and cross-client OFF);
- the Intelligence Hub's "not reported" own coverage and synthetic label.

## Limitations

- **Everything is synthetic.** Mock providers only, fixture collectors only, the Cloudinary fake transport, the local media store, synthetic observations, synthetic approvers. Nothing here is evidence for a gate.
- **Scale.** The journey runs three clients in one throwaway DB and Temporal, with one core worker in-process and one media worker process. It says nothing about load, fairness under contention or multi-host deployment.
- **Not covered:** publishing (HELD by design), real data collection, real-provider content and Cloudinary owner preview through the content center.
- **Unexercised layers:** the API matrix covers the Mission 41 surfaces listed above; surfaces outside them (for example the calendar and the article and website routes) rely on their own modules' tests. The matrix's workflow layer calls the fire activities directly; the Temporal-level schedule behaviour is proven by journey tests 07, 09 and 15.
- **Review:** independent human review is still required (Definition of Done).
