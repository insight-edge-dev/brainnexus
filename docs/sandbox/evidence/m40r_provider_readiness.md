# Mission 40 recovery: provider activation readiness (sandbox, pre-T00)

Date: 2026-12-24. AI-run, offline. **No provider was called** (every readiness tool reports `network_calls: 0`),
nothing was enabled, and no value of any credential was printed, stored or copied: presence was checked by variable
name only, and voice/model identifiers stay in the ignored `.env` / `.local/` files.
Raw tool output is in `.run/m40r/readiness-{openai,heygen,elevenlabs}.txt` (git-ignored, local).

## Credential presence (root `.env`, names only)

| Provider | Present | Absent |
|---|---|---|
| OpenAI | `OPENAI_API_KEY` | none |
| HeyGen | `HEYGEN_API_KEY` | `HEYGEN_WEBHOOK_SECRET` |
| ElevenLabs | `ELEVENLABS_API_KEY`, `ELEVENLABS_VOICE_ID_EN`, `ELEVENLABS_VOICE_ID_HI`, `ELEVENLABS_MODEL_ID` | none |
| Google / YouTube | `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`, `GOOGLE_PROJECT_ID`, `YOUTUBE_API_KEY` | `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_REFRESH_TOKEN` (no channel is connected) |

A credential being present enables nothing. Every adapter stays disabled until the guarded human sequence below has
run. `BN_PROVIDER_REAL_ENABLED` is off in the running stack (`real_enabled_flag: false`).

## Offline readiness (`./dev.sh <provider> readiness`, exit 2 = not ready)

| Provider | Ready | What is still missing (codes from the tool) |
|---|---|---|
| OpenAI | no | adapter disabled (`providers.openai.enabled` false); owner verification of model ids and prices pending; every route `PENDING_OWNER`; no approved spend cap (proposed initial cap USD 5.00); real execution off |
| HeyGen | no | `CONSENT_MISSING`, `ENGINE_PENDING_OWNER`, `OWNER_VERIFICATION_PENDING`, `RATE_PENDING_OWNER`, `REAL_EXECUTION_DISABLED` (`DB_NOT_CHECKED`: run without `--db`) |
| ElevenLabs | no | `PROVIDER_CONFIG_MISSING`, `OWNER_VERIFICATION_PENDING`, `RATE_PENDING_OWNER`, `ROUTE_PENDING_OWNER`, `VOICE_CHECK_PENDING`, `VOICE_CONSENT_MISSING`, `REAL_EXECUTION_DISABLED` |
| YouTube | no | OAuth client configured, but no channel authorized (no refresh token); publishing stays OFF behind the shared delivery gateway |

## Activation plan (human steps; the AI runs none of them)

Each provider has its own guarded sequence. The tools refuse an AI or non-interactive caller for the human steps, and
the order matters:
1. The technical operator generates the local config (`./dev.sh <provider> prepare-config`). This enables nothing.
2. The account owner re-checks model ids, voices or avatars and rates on the official pages, in a human terminal, and
   records consent (voices or avatars).
3. The owner records the verification (`owner-verify`).
4. The owner authorizes the route.
5. A different person, the independent billing approver, sets the cap (`billing-approve`).
6. The owner gives the written GO.
7. The operator runs exactly one bounded smoke, with `BN_PROVIDER_REAL_ENABLED=1` for that run only.
8. The billing approver reconciles, and the key is rotated afterwards.

Guides:
- OpenAI: `docs/sandbox/OPENAI_ACTIVATION_GUIDE.md`
- HeyGen: `docs/sandbox/HEYGEN_INTEGRATION.md` §4
- ElevenLabs: `docs/sandbox/ELEVENLABS_INTEGRATION.md`
- YouTube: `docs/sandbox/YOUTUBE_INTEGRATION.md` §3 (owner OAuth consent; a real account activation, so not done here)
- Cross-provider: `docs/sandbox/ACTIVATION_SMOKE_TESTS.md` and `docs/sandbox/M40_REAL_PROVIDER_VALIDATION_PLAN.md`
  (phases, cost ceilings, acceptance criteria)

Recommended order, lowest risk first: YouTube read-only checks (free, but they need the owner's OAuth), then OpenAI
text (cap USD 5 or less), then ElevenLabs narration, then image generation. HeyGen avatar video comes last: it is
prepaid and the highest cost.

Production HOLD still applies: provider activation is not T47/T50/T51 evidence.

## Cloudinary media store (Mission 41 lane B, operator OP-12; PROPOSED beyond RC4)

Ships disabled; the AI made **no Cloudinary request of any kind** (tests use a signature-verifying fake). Code:
`apps/backend/src/brain_nexus/media/cloudinary_store.py` (store), `media/cloudinary_ops.py` (database side),
migration `0041_cloudinary_media_store`, tool `scripts/cloudinary_tool.py`. Selected only with
`BN_MEDIA_STORE_BACKEND=cloudinary` **and** live activation records; otherwise every media route answers
`503 CLOUDINARY_NOT_AUTHORIZED` (codes listed) and nothing falls back to another store.

Human sequence (provider `cloudinary`, capability `cloudinary-media-store`; the tools refuse AI/CI callers):
1. `./dev.sh cloudinary prepare-config --tenant <tenant>` (writes `.local/cloudinary_store.json`, disabled).
2. The owner edits `cost_basis` (`OWNER_ATTESTED_FREE_PLAN` only if the account really is on the free plan; any
   paid plan needs a rate card first) and the plan limits (`max_bytes`, PENDING_OWNER defaults).
3. `./dev.sh cloudinary owner-verify --tenant <tenant> --name "<full name>" --actor-id <id> --evidence-ref <ref>`
4. `./dev.sh cloudinary authorize --tenant <tenant> --models cloudinary-media-store --name ... --actor-id ... --evidence-ref ...`
5. `./dev.sh cloudinary billing-approve --tenant <tenant> ...` (independent approver), then `./dev.sh cloudinary go --tenant <tenant> --max-requests N ...`
   (one upload = one GO request; at most 10 per GO, 24 h).
6. `BN_PROVIDER_REAL_ENABLED=1 ./dev.sh cloudinary check --name "<full name>"` (HUMAN ONLY: one free read-only Admin API ping). Since Mission 42 the emergency switch covers Cloudinary too: without it every real request is refused (`REAL_EXECUTION_DISABLED`), and a global, client or `provider:cloudinary` kill switch stops reads and uploads (`KILL_SWITCH`). While Cloudinary is the media store, either one also stops media that is not in the local read cache.
7. `BN_MEDIA_STORE_BACKEND=cloudinary` in the API environment (root `.env`); the default in-process dispatch needs
   nothing else. `./dev.sh workers start` does not wire queue-mode workers for it (the shell never forwards a secret):
   after `./dev.sh cloudinary grant --tenant <tenant> --write-tickets N`, start the media worker by hand as in
   `docs/sandbox/M38_MEDIA_WORKERS.md` with the three `CLOUDINARY_*` names, `BN_MEDIA_STORE_BACKEND=cloudinary`,
   `BN_MEDIA_ARTIFACT_STORE_SCOPE=media-artifacts` and the shared `BN_MEDIA_STORE_DIR`; the core worker needs the same
   backend and store dir (job finalize reads the index only; without a credential a publish read that misses the
   local cache is refused, fail closed). Use a dedicated Cloudinary product environment: an API secret is account-wide.
8. `./dev.sh cloudinary readiness --db` must exit 0; `./dev.sh cloudinary reconcile --tenant <tenant>` (HUMAN ONLY,
   report only) after the first uploads; `./dev.sh cloudinary revoke --tenant <tenant> --what ALL --reason ...` stops it.

Back up and migrate the persistent database first (`./dev.sh sandbox backup`, then `./dev.sh sandbox migrate` to
0041); existing local assets are not migrated (`./dev.sh cloudinary plan` lists what would be uploaded).
