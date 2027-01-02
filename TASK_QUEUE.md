# Task Queue

The full 52-task table is in `docs/h0/TASK_ALLOCATION.csv`. Every task is NOT_STARTED, and all owners and reviewers are PENDING.

## Mission 48, second part (branch `mission/m48-integration`, 2026-12-31; PROPOSED ADR-0089, ADR-0090)
- [x] Company research over years, its twenty pages, reading by a model behind a reserved amount (T06, T28)
- [x] Telegram channels and Facebook Pages as routes, closed as shipped (T07, T51); server form, checker and firewall know them (T19)
- [x] Topic queue; repairs D1 to D11 of the fault scenarios; second person for an alert, watchdog tells people itself (T22, T28, T42)
- [ ] **Owner:** approved real websites and two people of the brand for the first real history; whether a search service is wanted
- [ ] **Owner:** a Telegram bot and trial channel; an app at Meta with its review for Facebook
- [ ] **Owner:** the two people who get alerts, and the second machine for the watchdog
- [ ] Rehearsal of the update and release images on `main` (B-20); T19, T47, T50, T51
- [ ] Independent human review of this branch

## Mission 48 (branch `feat/channel-automation`, 2026-12-30; PROPOSED ADR-0088)
- [x] Release roles given by a Super Admin on the team page; never both for one person (migration `0135_release_roles`)
- [x] The worker plans approved pieces of a channel with a standing permission; sending is unchanged
- [x] Notices: who has to plan, ask, review, let go or post
- [ ] **Integration owner:** the sign-in groups of the two roles (realm, role map, `idp_admin` script), after the sign-in fix is merged; then backup, migration, installation
- [ ] **Owner:** name the reviewer, the release approver and the people of T19 and T47; decide part 4 of the amendment with L00 and L06
- [ ] **Owner:** Google project and consent screen, provider keys, lasting ElevenLabs voices (the default voices end on 31 December 2026), budgets
- [ ] First private upload (trial, T51) and first WhatsApp post, by the named people
- [ ] Independent human review of this branch

## Mission 44 (integrated 2026-12-26; hand-over: `docs/operations/M44_MORNING_LAUNCH_HANDOFF.md`)
- [x] All lanes merged, one migration chain to `0061`, live app upgraded with a backup, final regression, browser journeys
- [x] An approved piece becomes a WhatsApp job with exactly its words and file; the manual release stays closed (ADR-0075)
- [x] Small real test run by the owner (USD 3.42); its first pieces rejected, composed again
- [ ] **Owner:** judgement of the four new versions
- [x] Handover for the server: `AI_DEPLOYMENT_HANDOVER.md`, `handover/`; open work in `handover/KNOWN_ISSUES_AND_REMAINING_WORK.md`
- [ ] **Colleague:** staging server, then the gates
- [x] The four held pieces of the full test (D-54)
- [ ] Full real test, after the owner has accepted the small one
- [ ] **Owner:** lasting English voice, people for the four roles, server, domain, sign-in provider, written answer from HeyGen
- [ ] Real providers on a server (row 5 (a) of the launch runbook), T19, T47, T50, T51
- [ ] A model that looks at finished frames (D-10)
- [ ] Independent review of the partial RC4 requirements and of the changed counting rule (T019, T027, T062)

## Mission 43 (sandbox, 2026-12-25; details in `docs/sandbox/M43_PROGRESS.md`)
- [x] Visual workflow editor, live execution graphs with inspector and replay, Central Brain monitor
- [x] Media library, content workspace, requests and operations in both dashboards; private client dashboard
- [x] Creative engine in every automated run; sample gallery of 19 pieces inspected
- [x] Category intelligence, learning events, three isolated synthetic clients on real Temporal schedules
- [x] Provider selection per client, brand and role; one approval request for the owner
- [x] RC4 interface map (1,002 rows) and requirement status
- [ ] Owner: `docs/approvals/M44_OWNER_APPROVAL_REQUEST.md`; then the first single real provider run
- [ ] Owner / L00: the 29 RC4 placement decisions (most of the 84 partial requirements depend on them)
- [ ] Publisher worker with vault access; YouTube upload outside the gate's transaction (before any real upload)
- [ ] Mix the real narration into the run's video once a real voice is authorized
- [ ] Single production runs: use the requested language; accept in the background instead of in the request
- [ ] Media jobs register the role of each output

## Mission 42 (sandbox, 2026-12-24; details in `docs/sandbox/M42_PROGRESS.md`)
- [x] YouTube refuses real delivery before sending; Cloudinary obeys the emergency stop
- [x] Provider pictures, voices and presenter clips in finished designs, with human rights decisions (migration 0046)
- [x] Super Admin and Client dashboard fixes
- [x] Captions, scripts and supplied text: nothing covered, cut or repeated; no myth without its fact
- [ ] Vertical thumbnail: use a shorter headline when the opening question is long (`V-FIT`)
- [ ] Owner: rotate credentials, decide D1-D7, name reviewers; then the first authorized provider run
- [ ] T18: canary, drift alarms and shadow comparison
- [ ] Content Command Center: page in the database instead of in memory
- [ ] Dedicated error codes for "no client" and "no brand" (the console matches the message text today)
- [ ] Let a Super Admin open another client's media, connections and analytics pages directly

## Now (H0, humans) — consolidated in `docs/approvals/T00_APPROVAL_PACKAGE.md`
- [x] Re-enable AMD SVM (B-08), done 2026-12-18 12:25
- [x] **B-08 regressed again (2026-12-19, desktop)**, resolved the same day: SVM enabled, Docker up; DB backed up (`.local/backups/20261219T082338Z`) and migrated 0002 → 0006; backend 462/0 and connected integration 19/19 (checkpoint #23)
- [ ] **URGENT (B-02):** the GitHub repo `insight-edge-dev/brainnexus` is **PUBLIC** (checked via the API on 2026-12-18). Make it private (Settings › General › Danger Zone › Change visibility), review who has access, protect `main`, then authorize the push of `integration/monorepo-sandbox` + `main`. Decide whether the already-public H0 docs and author e-mail need follow-up.
- [ ] L00 + L06 acknowledge the H0 start (UTC) — B-01
- [ ] Name lane leads, a third reviewer and the release approver + backup — B-03/B-04/B-05
- [ ] Approve a private remote — B-02
- [ ] Sign the requirement applicability proposal (confirm website OFF) — B-12
- [ ] Fill in estimates and availability — B-14
- [ ] Confirm the inner archive digest out of band — B-11
- [ ] Approve moving the Docker disk image to D: — B-19
- [ ] Decide on PROPOSED ADR-0016 (B-25), 0017 (B-26), 0018 (B-24), 0019 (B-22), 0020 (B-23) and the B-18 note
- [x] Python 3.12 installed — B-09 (WSL2/Docker were resolved on 2026-12-17 and regressed on 2026-12-18, B-08)
- [x] Decision drafts for B-18, B-22…B-26 (AI, 2026-12-18; awaiting human decision)
- [x] AI: local stack up + `verify_dev_stack.py` 11/11 PASS (2026-12-18)
- [x] Clean official regression on POSIX — B-10 (934/934, AI-run; a human witness is still needed)

## Next (H2–8, after T00 sign-off), in dependency order
1. T01 Technology lock (lockfiles, SBOM) — L00 — pack `T01_TECHNOLOGY_LOCK` (private, see `docs/spec_analysis/README.md`)
2. T02 Repository & bootstrap (T02 modules, CI) — L00 — pack `T02_REPOSITORY_BOOTSTRAP` (private)
3. T49 Decision closure & migration — L00
4. T22 Independent watchdog (skeleton) — L01
5. T03 Agent handoff protocol — L02-A
6. T04 Canonical API contracts (K01–K24; 52 `/v501` POST ops; representation ADR, B-25) — L00 — pack `T04_CANONICAL_API_CONTRACTS` (private). **Freeze before parallel work.**
7. T05 Database & memory (RLS) / T06 Prompt execution — L02-A

## Later
Level-4+ tasks per `docs/h0/CRITICAL_PATH.md`; the synthetic WhatsApp vertical slice falls in H18–36. The IR10-A…G regression cases (spec_analysis batch D) are mandatory in the real system.

## Sandbox track (pre-T00, ADR-0021; not task completion)
- [x] Backend foundation prototype (proto/backend-foundation, 169/169) · [x] Frontend prototype (proto/frontend-foundation, 39/39)
- [x] Execution packs T03, T05, T06, T22, T42 (private) with Dev 1/Dev 2 prompts
- [ ] Dev 1: generate OpenAPI from the backend prototype → typed frontend client; T03 handoff prototype (Temporal-durable, ADR-0026)
- [x] Dev 2: T22 watchdog **foundation** as a separate process (ADR-0024): `analytics/watchdog`, `./dev.sh watchdog`, 39 tests (incl. parametrized cases) with an out-of-process outage drill (2026-12-18, `08ccb10`). Frontend runs against the live backend (connected 12/12).
- [ ] Fold the C-16…C-24 hardening items into ADR-0016 before the T04 freeze (L00)
- [x] Single-root sandbox monorepo in `D:/BRAIN NEXUS` with persistent `bn_sandbox_dev` and isolated test DBs (2026-12-18, checkpoint #12)
- [x] Laptop handoff pack: `docs/setup/LAPTOP_SETUP.md`, secret audit of all branches (no credentials found), `.gitignore` hardened (2026-12-18, checkpoint #14). Push is blocked until the repo is private.
- [x] **Central Brain V1** in `apps/backend` (sandbox, 2026-12-18: `1eaa397`, `f8238a1`, `c2d11f6`; notes in `docs/progress/CENTRAL_BRAIN_V1.md`). Original scope: The scope comes from the spec's shared-runtime definition (private analysis, batch F1): one engine that (1) loads a role manifest by ID/version from registry data, (2) deterministically validates tenant/brand/task/tool scope and the context passport, (3) acquires a bounded worker lease, (4) runs the configured tool or the zero-spend mock model through the provider gateway, (5) validates the result schema, (6) attaches a synthetic evidence receipt, and (7) routes to independent review (approval queue). It runs as a Temporal activity, with LangGraph only inside the activity. Required tests: cross-brand denial, unauthorized tool denial, unapproved paid call denial, schema-invalid result rejected, duplicate idempotency key never double-executes, synthetic evidence cannot satisfy a gate. Start: `./dev.sh up`; test: `./dev.sh test backend`.
- [ ] Next (sandbox): wire `analytics.watchdog.freeze.check` into the approval decision and publish gate (coordinate with the publishing owner, T22 pack); expose watchdog incidents read-only in the console health page
- [ ] HUMAN: run a live outage drill of the dev watchdog (stop the backend > 30 s, then `./dev.sh watchdog ack|reset ID --actor "<your name>"`); the reset needs a named human, so the AI did not do it
- [x] Second executable workflow: **W09 YouTube Shorts** (7 real handlers, 23 new tests; specs/manifests only, nothing rendered; 2026-12-19)
- [x] **W05 opportunity scoring + content calendar + W14 scheduling preparation** (sandbox, 2026-12-19): 8 new executable pairs (A10 C011, A12 C016, A13 C017, A04 O04, A03 O03, A27 O27, A42 C037, A29 C040 prepare-only), migration 0004, `/sandbox/v1/calendar/*`, Content Calendar page; publish stays blocked; backend 382 passed, connected 15/15
- [x] **W10 static images and carousel specifications** (sandbox, 2026-12-19, `19658c6`): specs only, nothing rendered; calendar formats `static_post`/`carousel`; Studio/Approvals/Calendar wiring. DB-free tests pass; the DB-backed calendar test passes 12/12 (2026-12-19)
- [x] **W26 compliance, policy and rights change management** (sandbox, 2026-12-19): A42 C046, A43 C034 (W26 variant), A41 O41, A46 O46, A29 C040 (W26 queue update, prepare-only), A48 C035; migration `0005_policy_changes` (append-only `policy_versions` + `policy_impacts`, approval `REVOKED`); `/sandbox/v1/policy`; Policy & Rights page; enforcement in the planner and the W09/W10/W12 reviews. DB-free 128/0, contracts 3/3, frontend 40/40. DB-backed (2026-12-19): `test_policy_changes.py` 4/4, `test_rls` 14/14, connected HELD-path test passes, migration 0005 applied
- [x] **W20 unified memory retrieval + T03 handoff alignment** (sandbox, 2026-12-19): W20 variants of A48 C035 (passport + feedback), A46 O46 (envelope), A03 O03 (task record + receipt); migration `0006_context_handoffs`; `/sandbox/v1/context/handoffs`; Context Handoffs page; T03 receiver check in `validate_plan`. DB-free 139/0 (all CB modules), contracts 3/3, frontend 40/40. DB-backed (2026-12-19): `test_context_handoffs.py` 4/4, `test_rls` 14/14, connected HELD-path test passes, migration 0006 applied
- [x] **W08 long-form YouTube video** (sandbox, specifications only, 2026-12-19): new A15 C058 (chapters and timestamps) and A19 C052 (versioned long-form manifest) + W08 variants of A18 C022, A21 C031, A20 C056, A28 C027, A22 C039; planner `long_video` → W08; Studio/calendar format; shared `caption_qa` minimum-cue fix. DB-free 146/0, contracts 3/3, frontend 40/40. DB-backed (2026-12-19): `test_cb_longform_api.py` 3/3, connected W08 Studio test passes
- [x] **W04 permitted manual data fallback** (sandbox, 2026-12-19; backend + API): new A09 C047 and A38 C048 + W04 variants of A42 C046 and A48 C035; `/sandbox/v1/evidence`. DB-free 157/0, contracts 3/3, frontend 40/40. DB-backed (2026-12-19): `test_evidence_api.py` 4/4. Console page Manual Evidence built in parallel batch 1 (connected tests pass); two wire-contract defects fixed (`observed_at` ms-Z, snake_case `counts` keys)
- [x] **Parallel batch 1 (2026-12-19, checkpoint #24):** W21 prompt optimization (A50–A54 O50–O54, A40 O40; `/sandbox/v1/prompts`), W22 Agent Factory (A61–A65 O61–O65 + A45 C045 variant; `/sandbox/v1/factory`; proposals only, registry never mutated), W23 security isolation and credentials (A44 C042, A45 C045, A47 O47 + A46 O46 variant; `/sandbox/v1/security`; vault references only, `core/redaction.py`), W07 Creative Think Tank (A55 O55 + W07 variants of A44 C042, A03 O03, A04 O04, A18 C022, A48 C035; `/sandbox/v1/think-tank`), W04 console page. Executable **37 roles / 46 capabilities**; backend 548/0, integration 21/21, frontend 47/47, contracts ok. API only (no console pages) for W07/W21/W22/W23
- [x] **Parallel batch 2 (2026-12-19, checkpoint #25):** W01 onboarding (A01 O01, A02 O02; `/sandbox/v1/onboarding`), W06 standard pipeline (variants only; `/sandbox/v1/pipeline`), W11 native article (A17 C014, A15 C065, A25 C066, A24 C067; `/sandbox/v1/articles`), W19 decision cockpit (A37 C050; `/sandbox/v1/cockpit` + page), W24 failure recovery (A29 C041; `/sandbox/v1/recovery`), shared A16 C038, console pages for W07/W21/W22/W23. Executable **44 / 55**, 18 / 34 workflows; backend 668/0, frontend 80/80, integration 27/27
- [x] **Parallel batch 3 (2026-12-19, checkpoint #26):** W16 (variants; pins), W17 (A36 C125/C126, A38 C127), W18 (A39 C049, A35 C044) on `/sandbox/v1/analytics`; W29 usage metering (A38 V4C10/11/13, A36 V4C12, A44 V4C14; migration 0008); W30 credit ledger (A01 V4C15, A45 V4C16/17, A44 V4C18; migration 0009); W24 recovery claims (migration 0007), cancellation fix, `/sandbox/v1/watchdog/state`; pages /onboarding /pipeline /articles /recovery + W21/W22/W23 forms. Executable **47 / 69**, 23 / 34 workflows; backend 763/0, frontend 108/108, integration 38/38
- [x] **Parallel batch 4 (2026-12-19, laptop, checkpoint #27):** approval separation (all subjects, final decisions, audited refusals), `/analytics`, `/usage`, `/credits`, W06 YouTube (HELD at the creative profile), W02 + W03 (A05 C005/C001, A06 C002, A08 C008, A11 C015), cancel-during-finalize fix, API readiness matrix. Executable **51 / 74**, 25 / 34 workflows; backend 832/0, frontend 142/142, integration 39/39
- [x] **Parallel batch 5 (2026-12-19, laptop, checkpoint #28):** hardened provider gateway; OpenAI adapter (disabled, routes `PENDING_OWNER`); migration 0010; typed model tasks and prompt assembly; media contracts; proposed YouTube profiles; `/research` + `/providers` + W16/W17/W29/W30 forms; W27/W28 (9 pairs); watchdog-gated resume; synthetic approver. Executable **51 / 83**, 27 / 34 workflows. Tests: backend 1078/0, frontend 163/163, integration 43/43
- [x] **Infrastructure checkpoint (2026-12-19, checkpoint #29):** centralized configuration (ADR-0027 PROPOSED), root `.env`, secret hygiene and scan, Dockerfiles, deploy compose template, probes, CI (no deploy), operations docs, throwaway Temporal for backend tests. Backend 1114/0, frontend 163/163, integration 43/43
- [ ] **INFRA follow-ups (from checkpoint #29):**
  - staging/production identity provider (the API refuses to start there until one exists);
  - T01 base-image digests and CI action SHAs;
  - T13 Temporal topology;
  - object storage and the Garage licence;
  - DBA review of `deploy_db.py provision`;
  - watchdog alert channel (B-13);
  - backup storage and restore drill, `BN_BACKUP_DIR`;
  - reverse proxy and TLS;
  - pin `BN_PIP_AUDIT_VERSION`;
  - first local `./dev.sh deploy check --build`.
- [ ] ~~**Batch boundary (after batch 5): wait for the owner's instruction.**~~ superseded: waiting for the owner's main Batch 6 instruction. Candidates:
  - **OWNER, before any real call:** verified OpenAI model ids and rates; registry decision; independent staged spend limit; W29 staged-usage design; named human GO.
  - Console pages `/continuity` + `/lifecycle`.
  - Lane A follow-ups: ErrorKinds; `run_id`/`requested_by`; FAILED_CHARGED.
  - Owner decisions in checkpoint #28: W27/W28 thresholds, `BN_BACKUP_DIR`, rejected-recovery new attempt, YouTube profiles.
- [x] ~~**Batch boundary (after batch 4): wait for the owner's instruction.**~~ (superseded by batch 5) Candidates: `/research` console page; W16/W17 and usage/credit submission forms; approver name in analytics summaries; response models for `/usage/controls` + ledger reservations; W27 Guardian steps evidenced by the watchdog/recovery code; W28; the owner decisions listed in checkpoint #27 (YouTube creative profiles first)
- [x] ~~**Batch boundary (after batch 3): wait for the owner's instruction.**~~ (superseded by batch 4) Candidates: analytics/usage/credits console pages (contracts now exist); legacy sandbox approval path must refuse self-approval; W06 YouTube variant (needs YouTube creative profile decision); set `BN_WATCHDOG_STATE` for the API; owner decisions for W29/W30 (see checkpoint #26); W15 stays BLOCKED until website scope, CTA policy and destination roles exist; next workflows in dependency order (W02 W03 W13 W25 W27 W28 W31-W34 per spec)
- [x] ~~**Batch boundary (after batch 2): wait for the owner's instruction.**~~ (superseded by batch 3) Candidates: console pages + submit forms for W01/W06/W11/W24 and W21/W22/W23; W06 YouTube variant; W24 unique claim row (migration); wire `BN_WATCHDOG_STATE` for the API; W16 → W17 → W18 on W04 manual data; W15; zero-spend W29/W30 ledgers (owner decisions on pricing)
- [x] ~~**Batch boundary (2026-12-19): wait for the owner's instruction.**~~ (superseded by batch 2) Next-batch candidates (no provider, no human gate): W01 onboarding, W06 standard pipeline, W11 articles, W19 decision cockpit, W24 failure recovery; console pages for W07/W21/W22/W23 (check every response against the wire validator first). Previously: Then: remaining agents/workflows in the spec dependency order (`docs/h0/DEPENDENCY_GRAPH.json`, `TICKET_MAPPING.csv`); then advanced Central Brain capabilities (LLM steps only behind the mock gateway; no paid calls)
- [x] Batch 6 accelerated (checkpoint #30): lanes A–H merged; 55/65 roles, 116/185 capabilities; W13/W15/W31–W34 wired end to end (hold/prepare only)
- [x] ~~**Batch boundary (after batch 6): wait for the owner's instruction.**~~ superseded by Batch 7; all listed candidates done in Batch 7. Candidates: replace `apps/frontend/src/contracts/pending.ts` with generated types; route lane D media capabilities into W08–W10 plans; wire `SessionAuthenticator` once crypto + IdP are decided; staging-evaluation router (authorize/revoke/shutdown); connect Central Brain to `MemoryIntelligence`; typed response models for `/sandbox/v1/creative`; identity migration (memberships/sessions RLS ADR)
- [ ] HUMAN: Batch 6 decisions — ADR-0028…0034; routing for step-less roles; `cryptography` pin; IdP choice; staging cap/models/prices/authorizer role; commercial policy; media profiles/voices/rights; embedding model
- [x] Batch 7 accelerated product completion (checkpoint #31): lanes A–H merged; 61/65 roles, 124/185 capabilities, 34/34 workflows with executable steps (W25 preparation only); authenticated sandbox (loopback IdP test), real local PNG/JPEG/MP4 rendering, brain ↔ memory, 4 end-to-end scenarios COMPLETED_WITH_HOLDS; OpenAI staging evaluation ready but not authorized (cap 0)
- [x] ~~**Batch boundary (after batch 7): wait for the owner's instruction.**~~ superseded by Batch 8. Do not start another infrastructure batch automatically. Candidates: membership admin API, admin session revoke, denied-login audit; `configure_gateway` purpose routing wiring; `Usage` cached/reasoning units; C030 audio and W06 render mapping; S3-compatible object store client; A07/A30/A31/A32 (blocked by RC4 routing); claims seam beyond the deterministic fallback
- [ ] HUMAN: Batch 7 decisions — ADR-0035…0040; enable or reject routing proposals RP-W21-DOMAIN-PROMPT-REVIEW / RP-W08-W09-DESCRIPTION-REFERENCES; IdP vendor, issuer, client, role maps, MFA acr/amr values, session timeouts; verify OpenAI model ids and prices, approve or reject the $5 cap and name the authorizer + independent billing approver; FFmpeg GPL production licensing and font licence; brand profile/palette; YouTube profiles, voices, object store; embedding model; `alembic_version` read grant (W25 step 3); rights registry
- [ ] HUMAN: GitHub publication blocked (spec-derived registry snapshot + H0 docs in 12 local commits); decide private repo/remote **or** approve the snapshot-as-local-file refactor + doc split (see `CURRENT_STATUS.md`)
- [ ] HUMAN: decide the 25 pending sandbox approvals on `bn_sandbox_dev` (incl. "Content portfolio 2026-12-18 (18 items)")
- [ ] HUMAN (later): authorize removal of `D:/BN-worktrees/*` and of the legacy `bn_proto_test` DB/roles once the single root is accepted

- [x] Office sync + continuation (2026-12-21, checkpoint #35): HeyGen pilot integration (disabled, mock-tested), VPS deployment preparation, content production readiness + 67 eval cases; branch `development/dec21-office` (local only)
- [ ] HUMAN (OpenAI): `docs/sandbox/OPENAI_ACTIVATION_GUIDE.md` steps 1–5 by named humans (owner-verify, authorize, independent billing-approve, GO), then the controlled smoke (cap ≤ $5)
- [ ] HUMAN (HeyGen): decide the pilot; buy API Pay-As-You-Go credits (platform.heygen.com, $5 minimum, no web plan); record the rate table after sign-in; key into `.env` as `HEYGEN_API_KEY`; consent registry entries; then `docs/sandbox/HEYGEN_INTEGRATION.md` §4. Accept or reject `heygen` in `staging_usage.ALLOWED_PROVIDERS`
- [ ] HUMAN (VPS): decisions D-0…D-12 in `docs/operations/VPS_DEPLOYMENT_PLAN.md` (purchase authorization with INR cap, IdP, domain/DNS, region, alert channel B-13, secret manager, backup storage, PITR/DBA, T13 topology, FFmpeg licence, T01 digests, object store, downsizing deviation)
- [ ] Sandbox follow-ups: content gaps G1–G7 (`CONTENT_PRODUCTION_READINESS.md` §gaps); webhook receiver route for HeyGen; run frontend + connected tests against the added `heygen` provider; split worker entry point and FFmpeg in the production image (VPS plan)

## Mission 37 follow-ups (sandbox, pre-T00; checkpoint #37)
- [ ] HUMAN decision: K-S1 — bake `BN_ENV=production` into the frontend image (Codex review)
- [ ] HUMAN decision: K-S5 — production workflow rejects the GitHub Actions app id as evidence signer
- [ ] L00/human review: RLS exceptions `subscription_plans_*` and `tenants_platform_read` (migration 0023)
- [ ] Independent human review of the Codex `3877fb3` merge (I-1) and all Mission 37 lanes
- [ ] Decide which Central Brain tasks adopt bounded repair `on_invalid="hold"`
- [ ] Temporal Schedule driver for the automation scheduler tick (today API-driven)
- [ ] I-3: move W08/W09/presenter/audio render pipelines to media workers; `POST /sandbox/v1/media/distributed-renders` (contract, L00); move presenter timeline assembly into a media activity
- [ ] `./dev.sh up` option to start core/media workers; make `.run/idp.env` loadable by `dev.sh` (JSON values are not shell-quoted)
- [ ] Frontend: run-list `automation_id` filter (backend), edge deletion on the canvas
- [ ] HUMAN: HeyGen/OpenAI owner records before any smoke test (`docs/sandbox/ACTIVATION_SMOKE_TESTS.md`); no paid request without them
- [ ] Push/merge `development/dec21-home` — only on owner instruction

## Mission 38 follow-ups (sandbox, pre-T00; checkpoint #38)
- [x] K-S1, K-S5 applied (ADR-0069/0070 PROPOSED); plan catalogue + platform directory policies (ADR-0071 PROPOSED); Temporal Schedule driver; media workers (I-3 for media jobs); bounded repair adopted in Central Brain execution; `./dev.sh workers`; IdP env autoload
- [ ] HUMAN/security: independent acceptance of ADR-0069..0071, migration 0029 definer functions, and the takeover fence (0031)
- [ ] HUMAN/owner: populate `infra/deploy/release/trusted_recovery_issuers.json` (PENDING_OWNER) before any recovery evidence can verify
- [ ] Independent human review of all Mission 38 lanes (A–I) and the central integration commits
- [ ] Sandbox gaps:
  - media workers: S3 artifacts, eager RUNNING status, finer progress, a media image;
  - client maturity: `dual_independent` approval enforcement, invitation flow, auto-resume of cascade-paused schedules, media `run_id`;
  - Central Brain: the `MAX_BRAIN_REPAIRS` decision;
  - revocation: off-host tombstone ledger (QA501-Q07-03);
  - observability and supply chain: `/metrics`, worker JSON logs, SBOM;
  - Temporal: mTLS for the API-side client, periodic schedule reconcile.
- [ ] Dependencies: `orjson` (no fix; transitive) and `pillow` CVE-2026-137940 (no fix): upgrade once a fix exists (reviewed PR)
- [ ] Backend image hardening (PROPOSED, `docs/operations/SECURITY_VERIFICATION.md` "Base-image evaluation"):
  - add a `watchdog serve` launcher (register then run) and switch both `sh -c` watchdog entrypoints;
  - then adopt the distroless candidate `docs/operations/evaluations/backend-distroless.Dockerfile` (51 → 10 HIGH);
  - run the full suite, deploy check, topology up-check and auth check against it;
  - get review.
- [ ] Remaining backend OS findings: 10 (libsqlite3 6, libuuid 4) even with distroless, 51 today; none has a Debian fix. Rescan on Debian updates.
- [ ] Connected Studio edit/save end-to-end against the real backend (today: pages load live; edit flows fixture-tested only)
- [ ] Frontend: render a 404 `NOT_FOUND` (e.g. unknown automation id) as "not found" rather than a connection error, as 403 now is
- [ ] Agent worktrees `.claude/worktrees/agent-*` (14, all merged and clean): remove after review, unlinking the two `node_modules` junctions first (lanes H and D)
- [ ] HUMAN: Mission 38 closure corrections to review: the earlier "integration 95/0" ran against a stale pre-Mission-37 frontend build (now 100/0 on a fresh build); main `node_modules` was damaged by `git worktree remove` and restored with `npm ci` (`docs/sandbox/M38_CLOSURE.md` §4)
- [ ] HUMAN: OpenAI/HeyGen owner records before any smoke (`docs/sandbox/ACTIVATION_SMOKE_TESTS.md`); no billable request without them
- [ ] Push/merge `development/dec21-home`, only on owner instruction

## Mission 41 follow-ups (sandbox, pre-T00; operator-approved beyond RC4 unless an RC4 id is named)
Single progress document: `docs/sandbox/M40R_RECOVERY_PROGRESS.md`.
- [x] Merged locally on `development/dec21-home` (nothing pushed): PA Intelligence Hub (0040), PB Automation Studio, LB Cloudinary store (0041), LA Super Admin/Client portals + Content Command Center (0042), LD category intelligence (0043), LC creative production (0044), S6A/S6B/S7 RC4 placements, S8 PROPOSED contract schemas, LF three-client journey + isolation matrix, LI dev sign-in for both portals (`0f22e7f`), LE real-provider benchmark path on mock providers (`a6b4abb`), LH RC4 governance (`fbf2507`, migration 0045). `bn_sandbox_dev` is at `0045_rc4_governance`: backup `.local/backups/20261224T033428Z` before 0044, verified backup `.local/backups/20261224T062958Z` before 0045.
- [x] Central fixes: defect A (three-client E2E test races, `834a528`), stale RC4 rows (W08/W09, T01, T042, TECH_GAPS), queue-mode media worker had no `BN_MEDIA_STORE_DIR` (`b662dcf`). Later central fixes:
  - the connected sign-in spec pins the backend's actual refusal (`34198fb`);
  - opt-in Cloudinary plumbing for queue-mode workers (`42acb64`);
  - `/benchmark` placed in the Super Admin System group (`7007cb8`);
  - provider readiness matrix regenerated, names only (`74df166`);
  - RC4 reclassified from the lane H evidence (`902c2c0`).
- [ ] HUMAN (providers): no activation record exists for OpenAI, ElevenLabs, HeyGen or Cloudinary. The exact ordered commands, maximum costs (ESTIMATED or PENDING_OWNER; AI-read prices are never admissible) and the live command are in `docs/sandbox/M41_REAL_BENCHMARK_APPROVAL_CHECKLIST.md`: prepare-config, owner-verify, authorize, billing-approve (independent approver), go. Consent records `.local/elevenlabs_voices.json` and `.local/heygen_avatars.json` are git-ignored.
- [ ] Owner/L00 (LE decisions D1–D7, required before the live first stage can pass its own preflight):
  - D1: a HeyGen per-minute price the owner verifies, plus an L00 proposal covering one clip (worst case USD 6 per clip vs the USD 0.05 per-request proposal; above 5,000,000 µcr also a reviewed migration).
  - D2: the USD 5.00 avatar cap vs the USD 6.00 worst case.
  - D3: the OpenAI per-image ceiling (OWNER_VERIFIED).
  - D4: the brand pipeline must select narration elevenlabs and presenter heygen.
  - D5: Cloudinary uploads (53 measured, up to 135 ESTIMATED) vs 10 per GO: store only final outputs, or raise the GO ceiling; plus the Cloudinary cost basis.
  - D6: define and cap the full-stage live run.
  - D7: policy for an earlier billable key.
- [ ] Owner/L00 (LH):
  - H0 owner + named L06 verifier for QA501-Q03-03, Q07-05 and Q09-02; PRIVATE_ACTUAL evidence after T00;
  - who may toggle (today a tenant-wide tenant_admin or the platform admin; platform-admin only for some routes?);
  - whether toggle/governance history may ever be exported and dropped (0045 downgrade is refused while rows exist);
  - add `owner_toggle_events` to the LF isolation matrix `DB_ROWS` (needs a fixture row);
  - T18 canary, drift alarms and the shadow comparison are not built.
- [ ] UX (LI): the shell header shows the session's internal user id (a UUID) instead of a display name. A display name from the identity provider needs a `SessionView.user` field (contract change, L00).
- [ ] HUMAN/owner (LC creative production):
  - Geist font licence confirmation;
  - compliance review of the playbook copy;
  - brand-kit approval (the B-KIT QC check fails until then);
  - the 4:5 safe zone and the 30 s WhatsApp motion length;
  - the square data-hero layout rule.

  Voiced and presenter formats stay HELD on mock narration and the mock presenter.
- [ ] L00 (S8, T04): review the PROPOSED schemas in `packages/schemas` and the field map `rc4_contract_field_map.json`. The 167 MISSING fields each need a migration, a producer/API change or an envelope decision. The independent draft 2020-12 meta-schema check was not run (no jsonschema environment on this host).
- [ ] Owner/L00 (S6A/S6B/S7/M42): decide the 29 unplaced triples; each has a record in `docs/sandbox/RC4_PLACEMENT_DECISIONS.json`; 17 triples wait on the publication gate.
- [ ] Owner/L00 (LA): the client team sees internal consoles under "Team tools" (role-model decision). Content list paging is in memory.
- [ ] Owner/L00 (LD):
  - an RLS exception for taxonomy reads;
  - platform-admin oversight of compose and `/why`;
  - approved-first context ranking;
  - agents consuming active prompt/strategy versions.
- [ ] Owner/L00 (LF finding 6): who may advance approved automation content to `scheduled` (today only the requester, i.e. the automation runner).
- [ ] LB open items:
  - queue-mode workers: done centrally (`42acb64`, opt-in; key pair from the shell for the media worker only); not live-validated;
  - raw format, redirect and chunk re-send are unverified live.
- [ ] HUMAN (T01): a named licence review of the REVIEW packages (`tools/ci/license_review.json`).
- [ ] Independent human review of every Mission 41 lane and central commit (AI review never replaces it).
- [ ] Push/merge `development/dec21-home`, only on owner instruction.

## Analysis backlog
Current-authority coverage is complete. The optional backlog is the 277 historical/overlay-history files (no authority) and deeper reads of the READ_PARTIAL items (Master Specification V501 beyond the contracts, T01/T02/T04 entries; the L01/L03–L06 prompt bodies in codingAgentsV501).
- [x] Batch 8 final core product completion (checkpoint #32): lanes A–F merged; 61/65 roles, 135/185 capabilities; demo (`./dev.sh demo init|run`), tenant admin + dev IdP, claims pipeline, media completion, OpenAI readiness command
- [ ] **STOP after Batch 8 (owner instruction): wait for the owner.** Technical candidates if asked: C101 fail-closed W15 invite; W10/W11 claims wiring; semantic claim mapping; Realtime speech adapter; per-image cost ceiling; billing-approver spend-limit tool; replace `admin-client.ts` hand types with generated ones; `SessionView` https-only IdP URL vs dev IdP; demo brand in `/media` (dev principal scope)
- [ ] HUMAN: Batch 8 decisions — ADR-0041…0044; OpenAI owner sequence (`docs/sandbox/B8_A_openai_verification.md` §3: verify ids/prices, µcr conversion, key in `.env`, authorizer, independent billing approver, written GO); FFmpeg/H.264 production licence; Google SEO disposition; A07/A30/A31 routing; IdP vendor and MFA values; claims thresholds; retention
- [x] Batch 9 final accelerated completion mission (checkpoint #33): six lanes merged; 61/65 roles, 137/185 capabilities; production runs, OpenAI activation records, media completion, release hardening; full regression green
- [ ] **STOP after Batch 9 (owner instruction: no further broad development batch).** Technical items if asked: Realtime speech adapter (TTS shutdown 2027-01-06); runtime entry points for A19 C028, A20 C025, A21 C029/C032, A22 C063, A43 C030; Range support in the demo media route; image vulnerability scan (registry login); orjson advisory once a fix is released
- [ ] HUMAN (OpenAI two-request evaluation, in order; each in an interactive terminal by the named person): 1) owner `./dev.sh openai owner-verify --name … --actor-id … --evidence-ref …`; 2) owner `./dev.sh openai authorize … --models gpt-6-luna`; 3) a different person, the independent billing approver, `./dev.sh openai billing-approve … --operator-id <id> --operator-name "<name>"` (≤ $5 total); 4) owner (not the operator) `./dev.sh openai go … --operator-id <id>`; 5) OpenAI console project budget ≤ $5; afterwards rotate the key. Then the operator runs `./dev.sh openai smoke-plan` command (auto-disables afterwards)
- [ ] HUMAN: Batch 9 decisions — ADR-0045…0049; image per-image ceiling; FFmpeg/H.264 production licence; retention periods; google_seo isolation acceptance; A07/A30/A31/A32 routing; website scope; IdP vendor/MFA; T00, H0, T19/T47/T50/T51 gates
- [x] Final development completion mission (checkpoint #34): 7 lanes merged; 64/65 roles, 141/185 capabilities, 0 unreachable, 0 technically incomplete; regression green; release candidate committed locally
- [ ] HUMAN (OpenAI evaluation): follow `docs/sandbox/OPENAI_ACTIVATION_GUIDE.md` steps 1–5 (owner-verify, authorize, independent billing-approve naming the operator, GO, console budget ≤ $5); then the operator runs step 7; billing approver reconciles (step 8); rotate the key
- [ ] HUMAN/OWNER decisions: ADR-0045…0055; routing placements for A07/A30/A31 (and C097/C099/C100); C102 engine routing (W12 step 5/6, W14 step 4); WhatsApp daily manual capacity per channel; WhatsApp Channel format limits; FFmpeg/H.264 option (A–E) and default delivery codec; loudness targets; per-image cost ceilings and image-input token bound; approved voices; embedding dimension; orjson → meteorjson replacement; residual OS CVEs; IdP, secret manager, servers/TLS/domain, off-host backups, alerting; website scope; H0/T00; T19 → T47 → T50 → T51

- [x] Home session (2026-12-21/22, checkpoint #36): 5 lanes merged into `development/dec21-home` (local); HeyGen durable jobs/webhook/catalog/Studio, content pipeline packages (G1–G3 fixed), deployment topology + validator, connected-mode honesty, OpenAI bound/error/disclosure fixes; regression green (2839/340/95)
- [ ] HUMAN (compliance owner): review `disclosure.negated_guarantee.v1` (lane A) and the clause-scoped claims negation rule (`claims_b8b_semantic._scoped_negation`); both relax a block/contradiction
- [ ] HUMAN (HeyGen activation): signed-in rate table + one engine/resolution in `.local/providers.json`; consent records (`.local/heygen_avatars.json`); owner-verify, authorize, independent billing-approve, GO; then the one-clip smoke in `docs/sandbox/ACTIVATION_SMOKE_TESTS.md` §2
- [ ] HUMAN/OWNER decisions: ADR-0059..0062, 0065..0068 (PROPOSED); G7 palette rule; package rule assumptions (chapters, tags); VPS D-13..D-15; whether `model_tasks` uses bounded repair (HOLD) and `check_copy` enforcement
- [ ] Sandbox follow-ups: wire API dispatch to `proto-core`/`proto-media` workers (I-2/I-3); assemble HeyGen clip into the W08 FFmpeg timeline; `/policy` `/handoffs` `/calendar` `/evidence` action summaries still default missing counts to 0; `./dev.sh test frontend` needs a webpack/turbopack.root fix in worktrees; total counts for paged lists
