# Activation smoke tests: OpenAI, HeyGen, then one combined run (sandbox, pre-T00, 2026-12-21)

This is AI-prepared engineering material, **not gate evidence**. **None of these tests has been executed.** Holding
API keys is not authorization: every real step needs the named-human records described below. AI sessions are
refused by the human-only commands. Production stays on HOLD, live publishing stays OFF, and the default cap stays 0.

Run the tests in this order, each only after the previous one has been reconciled:
1. OpenAI.
2. HeyGen.
3. The combined test.

## 0. Environment (root `.env`, edited in a text editor, never echoed)

| Variable | Needed for | Value |
|---|---|---|
| `OPENAI_API_KEY` | test 1, 3 | owner's project key; the project budget in the OpenAI console is set to ≤ USD 5 |
| `HEYGEN_API_KEY` | test 2, 3, catalog reads | owner's API key from `platform.heygen.com`. HeyGen documents no per-key permission scopes, so treat the key as full-workspace and set a low wallet balance with auto-reload off. |
| `HEYGEN_WEBHOOK_SECRET` | only if a webhook endpoint is registered | Optional. Polling and reconciliation by id are the primary path, and a public endpoint needs the VPS ingress. |
| `BN_PROVIDER_REAL_ENABLED` | the single real call | `0` in `.env`. Set to `1` **only in the operator's shell for one run**, then unset. |
| `BN_STAGING_EVAL_SHUTDOWN` | emergency | `1` refuses every real request process-wide |

`./dev.sh config check` reports the presence of each key (never the value). The integrator owns `config/check.py`,
`.env.example` and `docs/operations/CONFIGURATION.md`.

Required permissions:
- **OpenAI:** a project-scoped key with access to the allow-listed model (`gpt-6-luna` for test 1).
- **HeyGen:** API access on the Pay-As-You-Go API wallet. A web subscription does not fund the API; HeyGen help, updated 2026-12-15.
- Neither provider publishes a narrower key-permission set that we verified, so this is PENDING_OWNER.

## 1. OpenAI minimal smoke test (2 requests)

Full procedure: `docs/sandbox/OPENAI_ACTIVATION_GUIDE.md`.

- **What it sends:** 1 TEXT and 1 STRUCTURED request on `gpt-6-luna`, 16 output tokens each.
- **Worst case:** 1,750 µcr (≈ USD 0.00175; raised from 1,200 by the home-session strict cost-bound fix, see `OPENAI_ACTIVATION_GUIDE.md`). The GO caps the run at 2,000 µcr.

```
./dev.sh openai owner-verify --name "<owner>" --actor-id <owner id> --evidence-ref <ref>             # owner
./dev.sh openai authorize --name "<owner>" --actor-id <owner id> --evidence-ref <ref> --models gpt-6-luna
./dev.sh openai billing-approve --name "<billing approver>" --actor-id <id> --evidence-ref <ref> \
     --operator-id <operator id> --operator-name "<operator>"                                        # independent
./dev.sh openai go --name "<owner>" --actor-id <owner id> --evidence-ref <ref> --operator-id <operator id>
./dev.sh openai readiness --db --human && ./dev.sh openai smoke-plan                                 # operator
BN_PROVIDER_REAL_ENABLED=1 ./dev.sh openai smoke --live --confirm-spend --max-microcredits 2000 --actor <operator id>
./dev.sh openai reconcile ... --request-key <key> --actual-microcredits <N>                         # billing approver
```

The smoke run automatically ends the GO and revokes the approvals.

## 2. HeyGen minimal smoke test (1 clip)

Full procedure: `docs/sandbox/HEYGEN_INTEGRATION.md` §4 and §6.4.

- **What it sends:** one clip from the shortest script (72 characters). The duration bound is 60 s at the default whole-minute increment.
- **Worst case:** 60 s × the owner-verified per-second rate. At the unverified planning figures of $3–6/min, that is **USD 3–6 for the test**. Only the signed-in price table counts.
- **Free, human-run reads first:**
  - `./dev.sh heygen catalog avatars`
  - `./dev.sh heygen catalog voices`
  - `./dev.sh heygen catalog wallet`

  The results are cached to `.local/heygen_catalog.json` and shown in Content Studio. Then record consent in `.local/heygen_avatars.json`; the use must include the one you test.

```
./dev.sh sandbox backup
./dev.sh heygen catalog-show                                                                       # offline
./dev.sh heygen readiness --db
./dev.sh heygen smoke-plan --brand <brand> --avatar <avatar_id> --voice <voice_id> --usd-per-minute <X> --write
./dev.sh heygen owner-verify ... ; ./dev.sh heygen authorize ... --models <engine>                  # owner
./dev.sh heygen billing-approve ... --max-microcredits <bound x rate> --per-request <bound x rate> \
     --per-run <bound x rate> --daily <bound x rate>                                                 # independent
./dev.sh heygen go ... --max-requests 1 --max-microcredits <bound x rate>                           # owner
BN_PROVIDER_REAL_ENABLED=1 ./dev.sh up                                                              # operator
curl -sS -X POST http://127.0.0.1:8000/sandbox/v1/creative/video/presenter/estimate \
  -H "Authorization: Bearer $BN_SANDBOX_TOKEN" -H 'Content-Type: application/json' \
  -d '{"brand_id":"<brand>","provider_id":"heygen","script":"<the 72-char script>","max_clips":1}'   # must show no blocker
curl -sS -X POST http://127.0.0.1:8000/sandbox/v1/creative/video/presenter \
  -H "Authorization: Bearer $BN_SANDBOX_TOKEN" -H 'Content-Type: application/json' --data @.local/heygen_smoke_request.json
./dev.sh stop && ./dev.sh up                                                                        # flag unset
curl -sS -X POST http://127.0.0.1:8000/sandbox/v1/creative/video/presenter/jobs/reconcile \
  -H "Authorization: Bearer $BN_SANDBOX_TOKEN" -H 'Content-Type: application/json' -d '{"brand_id":"<brand>"}'
./dev.sh heygen reconcile ... --request-key <media:video:...> --actual-microcredits <from the HeyGen wallet>
```

Reconciliation by id needs `BN_PROVIDER_REAL_ENABLED=1` (free status reads). Run it in the same bounded window if the
job is still SUBMITTED.

## 3. Combined end-to-end test (OpenAI script → HeyGen presenter)

This test comes only after tests 1 and 2 are reconciled, and needs its own billing approval and GO for **each**
provider.

1. **Start the run.** Create a W09 Shorts production run with real OpenAI stages: `POST /sandbox/v1/production/runs` with `{"pipeline":"shorts","ai_mode":"real","max_microcredits":<OpenAI run ceiling>}`.
2. **Mock presenter first.** The run's stage 14 records `presenter_segment.script_gate`. The deterministic gate must say `READY`. The run itself submits only a **mock** presenter clip and waits at `AWAITING_APPROVAL`; that path is tested in mock (`test_w09_shorts_pipeline_feeds_the_validated_script_to_a_9x16_presenter_clip`).
3. **The real HeyGen clip.** The operator submits that validated script as one HeyGen presenter job: `provider_id: heygen`, `workflow_id: W09`, `use: short_presenter`, `aspect_ratio: 9:16`, with the run's `run_id` so the per-run limit applies. This uses the Studio endpoint, with the estimate first.
   - **From the run, no copy:** `GET /sandbox/v1/production/runs/{run_id}/presenter-script?provider_id=heygen&avatar_id=<consented look>&voice_id=<voice>` returns one ready-to-submit request per validated chunk (`submit: false`, the run's `run_id`, W09 9:16 `short_presenter` or W08 16:9 `long_form_intro`). Each script is exactly the gate's chunk; the endpoint refuses with `CHUNK_INTEGRITY` if a stored chunk does not match its hash. Estimate first (`POST .../video/presenter/estimate`), then send the request with `submit: true`. The read itself submits nothing and calls no provider.
4. **Approval.** The independent approver decides the run (`POST /sandbox/v1/approvals/{id}/decision`). The clip stays publish BLOCKED and rights UNKNOWN.

Cost of the combined test:
- **OpenAI part:** bounded by the run ceiling and the GO. The per-run cost of the 7 AI stages was **not measured**; it is PENDING until test 1's reconciled usage is known, and the owner sets the ceiling.
- **HeyGen part:** one W09 clip, ≤ 60 s bound for a short script, so USD 3–6 at the unverified planning rate.

## 4. Estimated cost per generated video (worst-case bounds; rates unverified, PENDING_OWNER)

The bound is `ceil(chars / 8) + 3` seconds, rounded up to 60 s, with a ceiling of 300 s per clip.

| Video | Clips | Bound | At $3/min | At $6/min |
|---|---|---|---|---|
| W09 Short (≤ ~450 chars) | 1 | 60 s | $3 | $6 |
| W08 intro (≤ 900 chars) | 1 | 120 s | $6 | $12 |
| W08 long-form presenter, maximum (3 × 2,376 chars) | 3 | 900 s | $45 | $90 |

Notes on these figures:
- **Typical narration** runs at about 12–15 chars/s, so actual charges are usually well below the bound.
- **Real estimates:** `POST .../presenter/estimate` returns the real numbers once the owner-verified rate is set. Until then it returns `COST_UNKNOWN` and the gateway refuses.
- **Not charged:** failed, cancelled and refused requests (HeyGen help, 2026-12-15).

## 5. Spending controls

- **Gateway checks** (ADR-0017 order, every request): kill switch, then staging shutdown, then idempotency (an identical render returns the first job), then approval, route, rate, cap, per-request / per-run / daily limits, activation records and the GO budget.
- **Before submission:** the cost is shown, per clip and per video, against the approved limits (`within_limits`).
- **Provider-side caps:** keep the HeyGen wallet balance low with auto-reload off, and keep the OpenAI project budget ≤ USD 5.

## 6. Emergency shutdown (never blocked)

1. `./dev.sh heygen kill --reason "<r>"` and/or `./dev.sh openai kill --reason "<r>"`: tenant staging shutdown.
2. `./dev.sh heygen revoke --what ALL --reason "<r>"` and `./dev.sh openai revoke --what ALL --reason "<r>"`.
3. Unset `BN_PROVIDER_REAL_ENABLED` (or set it to 0) and restart: `./dev.sh stop && ./dev.sh up`.
4. Optional: `BN_STAGING_EVAL_SHUTDOWN=1`, which refuses every real request process-wide.
5. Rotate or delete the keys in the provider dashboards and remove them from `.env`.
6. Reconcile any `UNCERTAIN` request. It is never re-sent.

In mock, a kill switch refuses a presenter submission before anything runs. The staging shutdown refuses a consented
HeyGen request with no provider request row. Both are covered by tests in `tests/test_home_b_pipeline_db.py`.

## 7. Remaining configuration before any real run

- **Signed-in prices:** OWNER_VERIFIED HeyGen per-second rate, engine, resolution and `billing_increment_s`.
- **Download hosts:** confirm `download_host_suffixes` from the first real response.
- **Consent:** avatar consent records naming each use (`long_form_intro` for W08, `short_presenter` for W09).
- **Approvals and GO:** an independent billing approver for each provider, and the owner GO for each run.
- **Webhooks (optional):** public HTTPS ingress, endpoint registration and `HEYGEN_WEBHOOK_SECRET`.
- **Human review:** independent human review of this material (AI review does not count).
