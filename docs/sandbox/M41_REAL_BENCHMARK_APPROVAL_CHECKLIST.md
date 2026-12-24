# Mission 41 Lane E: real-provider benchmark approval checklist

Mission 41 Lane E (operator-approved beyond RC4: OP-11, OP-13, OP-16; OP-17 applies). Sandbox, pre-T00.

> **This is a plan, not an authorization.**
>
> - Nothing in this file approves, verifies, activates, reserves or spends anything. Every command below is human
>   only: it runs in an interactive terminal and needs a typed confirmation. An AI or CI session is refused.
> - On 2026-12-24 no provider activation record exists. `./dev.sh <openai|heygen|elevenlabs|cloudinary> status`
>   reports OWNER_VERIFY, PROVIDER_APPROVE, BILLING_APPROVE and GO as null for `tenant-sandbox`.
> - Credentials in `.env` authorize nothing.
> - Prices below are AI-read planning prices, so every amount derived from them is **ESTIMATED**. No AI-read price is
>   admissible to the gateway; only an OWNER_VERIFIED rate is.

Generated views:

- the cost plan: `./dev.sh benchmark plan --stage first --mode live` (offline: no database, no network);
- the readiness matrix: `docs/sandbox/M41_PROVIDER_READINESS.json` (`./dev.sh benchmark readiness`; shown on
  `/providers`);
- the dashboard: `/benchmark`.

## 1. What the live first stage would do

The first stage covers deliverables D01 (static graphic) and D10 (HeyGen presenter Short). It runs four provider
samples, each through the single provider gateway:

| Sample | Provider | Request | Bound |
|---|---|---|---|
| L1 | OpenAI | one artwork image | 1024×1024, quality `low` |
| L2 | ElevenLabs | one narration | definition bound 600 characters; the sample is 241 |
| L3 | HeyGen | one presenter clip, 9:16 | 456 characters, so one 60 s billing increment; the sample is 199 |
| L4 | local (FFmpeg) | the composed presenter Short over L2 + L3 | no provider |

Then:

- D01 and D10 are produced through the creative lab (brief, composition, QC, and one call of its bounded repair:
  at most 3 attempts per item).
- Each deliverable gets one Central Brain production run in `ai_mode: mock`. This is the content identity in the
  Content Command Center.
- Every stored object goes to the selected media store. A live run requires Cloudinary (private, authenticated
  delivery).
- Playback is on `/benchmark` through the authorized media proxy.

Nothing is published and nothing is uploaded to a platform. Human acceptance stays PENDING.

Two facts limit what the first stage proves:

- **The creative lab's artwork is mock only.** The D01 render uses the procedural stand-in, so the real L1 image is
  stored and shown as a sample but is **not** composed into D01.
- **Activation records are kept per tenant.** Through `./dev.sh`, the OpenAI, HeyGen and ElevenLabs activation CLI
  records for the default tenant `tenant-sandbox` (it does not pass `--tenant` through). So the live run targets
  `tenant-sandbox` and one of its brands. Use a brand that has no earlier benchmark run: a repeat run on the same
  brand holds its production runs with `TOPIC_ALREADY_PLANNED`.

## 2. Decisions needed before any command (owner, L00)

| # | Decision | Why (enforced in code, never hidden) |
|---|---|---|
| D1 | **HeyGen budget.** | Code refuses this today. The proposed budget (`activation_b91.PROPOSED_BUDGET`) allows 50,000 µcr (USD 0.05) per request, 500,000 per run, 1,000,000 per day and 5,000,000 in total. One 60 s clip at the planning price of USD 3–6/min is 3,000,000–6,000,000 µcr. `billing-approve` refuses any limit above the proposal (`LIMIT_ABOVE_PROPOSAL`). The worst case also exceeds the 5,000,000 µcr CHECK on `provider_activation_records`. The script is already bounded to one billing increment (456 characters → 60 s), so no shorter script lowers the cost. What is needed: (a) a HeyGen per-minute price that the owner verifies, and (b) a reviewed L00 change that gives HeyGen its own proposal of at least one clip. If that proposal is above 5,000,000 µcr, it also needs a reviewed migration. Until then L3 is refused with `STAGE_ABOVE_PER_REQUEST_LIMIT`, or with `BILLING_APPROVAL_MISSING` when no record exists. |
| D2 | **The Mission 40 avatar cap of USD 5.00 conflicts with the worst case of USD 6.00 per clip.** | At USD 6/min a 60 s increment costs USD 6.00, which exceeds 5.00 at any script length. Fix it one of two ways: (a) the owner verifies a price of USD 5/min or less, or (b) the owner approves a USD 6.00 cap for this single clip. |
| D3 | **OpenAI per-image ceiling.** | Every OpenAI route is `PENDING_OWNER`. The owner must OWNER_VERIFY the ceiling for one 1024×1024 `low` image. Until then L1 is refused with `MODEL_NOT_ROUTED` / `COST_UNKNOWN`, and the stage maximum stays PENDING_OWNER. |
| D4 | **The brand's provider pipeline** (git-ignored `.local/provider_pipelines.json`). | It must select `narration: elevenlabs`, `presenter: heygen` and `presenter_audio: provider_tts` (or `assembly`). The default narration is `openai`, which is refused with `PIPELINE_PROVIDER_MISMATCH`. `external_audio_lipsync` is refused with `EXTERNAL_AUDIO_LIPSYNC_UNVERIFIED`. The benchmark never overrides the pipeline. |
| D5 | **Cloudinary uploads versus the GO request ceiling.** | Each stored object is one Cloudinary upload, and each upload is one Cloudinary GO request. A GO allows at most `GO_MAX_REQUESTS` = 10. Measured on the mock first stage on a fresh brand (2026-12-24): **53 objects** when no item was repaired, and **58** when D01 used all 3 of its repair attempts. These cover the samples, the composed video's outputs, and every layer, keyframe and manifest; D01 stored 7 assets and D10 20. The mock D10 is always HELD by the mock narration and presenter blockers, so it was never repaired; a live D10 can be. The live preflight therefore uses an **ESTIMATED upper bound of 135 uploads** (`costs.STAGE_STORE_UPLOADS`; an assumption, not a measurement): 53 + 3 full-regeneration repair attempts of D01 and D10 (3 × 27) + the provider image of a live L1. Even with no repair at all, the first stage needs more than one GO allows. The plan reports `STAGE_UPLOADS_ABOVE_GO_MAX_REQUESTS`, and the live preflight refuses with `CLOUDINARY_GO_UPLOADS_INSUFFICIENT` (or `CLOUDINARY_GO_MISSING`) before anything is submitted. It also asks the Cloudinary store for its own write decision for the tenant, so a store that would refuse an upload refuses the run first. Independently of the preflight, the store's governor refuses every upload beyond the GO's request count (`GO_EXHAUSTED`; reservations are serialized), so an under-estimate can never upload more than the GO allows. That store step would fail instead, after the provider calls before it were paid. Decide one of: store only the final outputs on Cloudinary for the benchmark (a reviewed change), or make a reviewed L00 change to the GO ceiling of the media store, sized against the upper bound. Cloudinary's cost basis is also PENDING_OWNER (a free-plan attestation or a rate card). |
| D6 | **The full-stage live run is NOT_DEFINED.** | The whole twelve-deliverable live stage is refused with `LIVE_STAGE_NOT_DEFINED` until the owner defines and caps it. |
| D7 | **A sample that already exists for the same billable key.** | Request keys are deterministic per brand and sample. A SUCCEEDED earlier request is replayed from its record: no call and no spend. An earlier UNCERTAIN request must be reconciled first (`RECONCILIATION_REQUIRED`). A request still in flight is refused (`DUPLICATE_IN_FLIGHT`). A request in any other final state (for example RECONCILED or FAILED) is never sent again (`PRIOR_REQUEST_FINAL`). A new variant is an owner decision. |

## 3. Consent records (owner, git-ignored files; never committed)

**ElevenLabs voice.** The file is `.local/elevenlabs_voices.json` (or `BN_ELEVENLABS_VOICES`) and holds
`{"voices": [...]}`. Each entry has:

- `voice_id` and `consent_ref` (a non-secret reference to the signed licence);
- `subject`: one of `self`, `employee`, `contractor` or `provider_library`;
- `recorded_by`: a named human;
- `brands`: the benchmark brand;
- `languages`: `["en"]`;
- `allowed_uses`: must include `short_narration`;
- `expires_on`.

Without it, L2 is refused with `VOICE_CONSENT_MISSING`.

**HeyGen avatar.** The file is `.local/heygen_avatars.json` and holds `{"avatars": [...]}`. Each entry has:

- `avatar_id` and `consent_ref`;
- `subject`: one of `self`, `employee`, `contractor` or `stock`;
- `recorded_by`: a named human;
- `brands`;
- `voice_ids`: the approved presenter voice;
- `allowed_uses`: must include `short_presenter`;
- `expires_on`.

Without it, L3 is refused with `AVATAR_CONSENT_MISSING`.

A catalog or voice check (`./dev.sh heygen catalog …`, `./dev.sh elevenlabs voice-check`) is a free read-only
provider call. It is human only and is not part of this lane.

## 4. Ordered human commands per provider

Placeholders in `<…>` are the human's own values; none is invented here. The **billing approver** must be an
independent human: not the owner and not the operator. The activation CLI checks every record: a human principal, the
role, a full name of at least two parts, and an actor id that matches.

**Before the provider steps:**

0. Run `./dev.sh up` and `./dev.sh <p> readiness --db` for each provider. Read only.

**OpenAI** (L1):

1. `./dev.sh openai prepare-config`. This writes `.local/providers.json` and `.local/provider_gateway.json`
   (AI_DOCS_READ, provider disabled). The owner then reviews the image route and records its per-image ceiling as an
   OWNER_VERIFIED rate (D3). The owner verification in step 2 pins the hash of exactly this config.
2. `./dev.sh openai owner-verify --name "<owner full name>" --actor-id <owner id> --evidence-ref <signed decision ref>`
3. `./dev.sh openai authorize --name "<owner full name>" --actor-id <owner id> --evidence-ref <ref> --models <image model id from the verified config>`
4. `./dev.sh openai billing-approve --name "<billing approver full name>" --actor-id <approver id> --evidence-ref <ref> --operator-id <operator id> --operator-name "<operator full name>" --max-microcredits <total> --per-request <≥ the verified per-image ceiling> --per-run <…> --daily <…>`
5. `./dev.sh openai go --name "<owner full name>" --actor-id <owner id> --evidence-ref <ref> --operator-id <operator id> --max-requests 1 --max-microcredits <the per-image ceiling> --expires-hours <≤ 24>`

**ElevenLabs** (L2): the same five steps with `./dev.sh elevenlabs …`.

- Step 1 is `./dev.sh elevenlabs prepare-config`, after the OpenAI one (it adds a DISABLED, PENDING_OWNER section to
  `.local/providers.json`). The owner fills the verified per-character rate.
- In `authorize`, `--models` is the owner-verified model id.
- `./dev.sh elevenlabs voice-check` is a free read-only provider call: human only, optional.
- Proposed values, for the approver to decide:
  - `--per-request` ≥ 48000;
  - `--per-run` ≥ 48000;
  - `go --max-requests 1 --max-microcredits 48000` (a GO above the per-run limit is refused with `GO_INVALID`).

**HeyGen** (L3): the same five steps with `./dev.sh heygen …`.

- Step 1 is `./dev.sh heygen prepare-config` (a DISABLED, PENDING_OWNER section). The owner fills the verified
  per-second rate (D1, D2).
- In `authorize`, `--models` is required (the CLI's example is `heygen-avatar-6-turbo`; the owner verifies it).
- `./dev.sh heygen catalog avatars|voices|wallet` are free read-only provider calls: human only, optional.
- **Blocked by D1 and D2.** `billing-approve` cannot record a clip-sized limit under the current proposal.

**Cloudinary** (store):

1. `./dev.sh cloudinary prepare-config --tenant tenant-sandbox`
2. `./dev.sh cloudinary owner-verify --tenant tenant-sandbox --name … --actor-id … --evidence-ref …`
3. `./dev.sh cloudinary authorize --tenant tenant-sandbox …`
4. `./dev.sh cloudinary billing-approve --tenant tenant-sandbox …`
5. `./dev.sh cloudinary go --tenant tenant-sandbox … --max-requests <uploads, ≤ 10>` (one request per upload; the
   first stage needs up to 135, ESTIMATED; see D5)

Then start the stack with `BN_MEDIA_STORE_BACKEND=cloudinary ./dev.sh up`. **Blocked by D5.**

**The live run** (§6) comes after all four providers hold every record.

**After the run** (any of these can be run at any time):

- **Reconcile** an UNCERTAIN request. The billing approver does this; it is never a retry:
  `./dev.sh <p> reconcile --name "<billing approver>" --actor-id <approver id> --evidence-ref <provider usage export ref> --request-key <key> (--actual-microcredits <n> | --no-charge)`
- **Revoke:** `./dev.sh <p> revoke --what ALL --reason "<why>"`. Anyone in the tenant may stop.
- **Kill:** `./dev.sh <p> kill --reason "<why>"`.
- **Status:** `./dev.sh <p> status`.

## 5. Maximum cost per operation and per stage

The table below is the output of `./dev.sh benchmark plan --stage first --mode live` on 2026-12-24 (offline;
definition `2026-12-24.3`, sha256 `e88898be8d7bdc915a5b8f37e5dc785a934b882b6fcc6d1dd864c5bc6cc49ef5`). The
conversion is 1 µcr = USD 0.000001 (PROPOSED). Every amount is **ESTIMATED** or **PENDING_OWNER**; none is approved.

| Item | Step | Provider | Label | Maximum | Derivation |
|---|---|---|---|---|---|
| L1 | artwork | openai | PENDING_OWNER | — | needs an OWNER_VERIFIED per-image ceiling for (1024×1024, `low`); AI-read prices are not admissible |
| L2 | narration | elevenlabs | ESTIMATED | USD 0.0480 (48,000 µcr) | 600 characters (definition bound) × USD 0.08 per 1K characters (`./dev.sh elevenlabs estimate --usd-per-1k 0.08`; AI-read planning price) |
| L3 | presenter | heygen | ESTIMATED | USD 3.0000–6.0000 (≤ 6,000,000 µcr) | bound = ceil(456 / 8) + 3 s, rounded up to the 60 s increment = 60 s; 60 s × USD 3–6/min (planning range; `./dev.sh heygen estimate --chars 456 --usd-per-minute 6` gives the worst case) |
| L4 | composition | local | NONE | — | composer `presenter_short` (local FFmpeg) |
| L1–L4 | store | cloudinary | PENDING_OWNER | — | cost basis PENDING_OWNER; each upload is one GO request (`GO_MAX_REQUESTS` = 10 per GO) |
| stage | store | cloudinary | ESTIMATED upper bound | 135 uploads (135 GO requests) | 53 objects measured on the mock first stage with no repair (fresh brand) + 3 full-regeneration repair attempts of D01 (7 assets) and D10 (20 assets) + the provider image of a live L1; two mock runs stored 53 and 58; one GO allows 10 |

**Stage maximum: PENDING_OWNER.** It is incomplete because the L1 artwork and every store line are unpriced. The
known part is ESTIMATED at USD 3.0480–6.0480 (≤ 6,048,000 µcr).

The plan reports these conflicts:

- `ESTIMATE_ABOVE_PROPOSED_PER_REQUEST_LIMIT`, `_PER_RUN_LIMIT`, `_DAILY_LIMIT` and `_TOTAL_LIMIT` (HeyGen L3);
- `ESTIMATE_ABOVE_M40_PLAN_CAP` (USD 6.00 > the USD 5.00 avatar cap);
- `STAGE_UPLOADS_ABOVE_GO_MAX_REQUESTS` (up to 135 planned uploads > the 10 requests one Cloudinary GO allows; D5).

The Mission 40 plan caps (OpenAI 1.00, image 0.50, TTS 0.50, avatar 5.00, total 7.01) are recorded for reference;
they are not approved limits.

## 6. The exact live command (human only)

```
./dev.sh benchmark run --stage first --mode live --tenant tenant-sandbox --brand <brand> --operator-id <operator actor id> --confirm-spend --max-microcredits <N> --avatar-id <consented avatar> --presenter-voice-id <approved voice> --narration-voice-id <consented voice>
```

- `<N>` is the stage ceiling the operator accepts. It must be at least the sum of the per-provider reservations and
  at most 5,000,000.
- The CLI refuses an AI or CI session (`AGENT_OR_CI_SESSION`), a non-interactive terminal
  (`INTERACTIVE_TERMINAL_REQUIRED`), a missing `--operator-id`, `--confirm-spend` or `--max-microcredits`, and the full
  stage (`LIVE_STAGE_NOT_DEFINED`). All of these are refused before any database access.

## 7. Stop rules (enforced by code)

**Before anything is submitted,** the preflight checks every precondition and reports all failures, with
`network_calls: 0` and nothing reserved. The run becomes DENIED with `LIVE_PREFLIGHT_REFUSED` and every code. The
checks are:

- **Operator and switches:** a human operator, `confirm_spend`, real execution enabled, the kill switch and the
  staging shutdown.
- **Media store:** Cloudinary selected, the Cloudinary GO's upload requests left against the stage's planned uploads,
  and the Cloudinary store's own write decision for the tenant (so no output is paid for and then cannot be stored).
- **Activation records:** all four, with the GO's requests and budget, and the operator matching the GO.
- **Request inputs:** consents, a routed model and an admissible OWNER_VERIFIED rate.
- **Spend limits:** the per-request, per-run, daily and total limits, against the spend already recorded.
- **Ceilings and earlier requests:** the operator's stage ceiling, and earlier requests with the same billable keys.

**While the run executes:**

- There is one run handle per provider, capped at its reservation. Any answer other than ALLOW halts the run, and
  later samples are NOT_SENT.
- A limit is never raised.
- An **UNCERTAIN** charge (a timeout, or an unknown charge) halts the run with `RECONCILIATION_REQUIRED`. It is
  **never retried**. The billing approver reconciles it (§4) before any later run can send that sample.
- `./dev.sh <p> kill`, `./dev.sh <p> revoke` and the staging shutdown stop the next request at the gateway.
- No publishing, no platform upload and no OAuth consent flow.

## 8. Evidence returned

`./dev.sh benchmark status --tenant tenant-sandbox --brand <brand> --run-id <id> --evidence` returns one record per
sample (L1–L4) and per deliverable, from the authoritative tables (`GET /sandbox/v1/benchmark/runs/{id}/evidence`).
Each record has:

- content identity and client/brand;
- research evidence and the creative brief;
- provider, model and generation status;
- the provider request id and job id;
- usage and the reconciled cost;
- the asset hash and the Cloudinary public id + version (a delivery URL is never stored);
- technical validation, quality assessment and revision history;
- dashboard preview availability;
- **human acceptance: PENDING**, always.

A field with no real value reads "not reported", never zero. The same records appear on `/benchmark`. Real outputs
stay unpublished until an independent human review.

## 9. YouTube

YouTube stays **read-only and unpublished**. The thumbnails D06 and D07 are produced (full stage, mock only) and are
never uploaded. There is no OAuth consent flow and no channel action. The readiness matrix marks the YouTube
permissions cell HELD (`CHANNEL_NOT_AUTHORIZED`).
