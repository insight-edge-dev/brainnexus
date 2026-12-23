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
