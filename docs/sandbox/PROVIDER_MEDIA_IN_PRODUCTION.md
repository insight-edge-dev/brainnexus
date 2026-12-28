# Provider pictures, voices and presenter clips in finished creatives (Mission 42)

Operator requirements OP-11 and OP-12, beyond RC4. Sandbox, pre-T00. AI-run tests, not gate evidence.
**No real provider was called.** The tests store media through the real ingest path with a fake transport.

## What it does

1. An authorized provider run stores its output for one brand and records the provider request.
2. `/creative/briefs` lists that stored media (`GET /sandbox/v1/creative/lab/provider-media`).
3. A person chooses the picture, the voice for each spoken part, or the presenter clip for a part, and renders.
4. The design uses those files in place of the sandbox placeholders. Nothing new is generated or paid for.

"Large picture" selects the layout that shows the picture at full height (`editorial_split`). Formats whose data or
checklist carries the design refuse it (`ARTWORK_LED_NOT_AVAILABLE`).

## What is accepted

- The asset must belong to the same client and brand, be active, and not be on hold.
- It must match a recorded, successful, non-synthetic provider request. A mock answer never counts as provider media.
- Only a signed-in person can use real media (`HUMAN_OPERATOR_REQUIRED`), because the database accepts changes to real
  assets from people only. In queue mode the worker renders, and the person's request registers the result.

## Rights decisions (migration `0046_media_rights_decisions`)

Provider media starts as **not decided**, and every design made from it is held.

- An approver (`sandbox_approver`) who did not create the asset records one decision: cleared, restricted or withdrawn.
- A clearance needs an evidence reference and at least one platform (YouTube, WhatsApp). An end date is optional.
- Decisions are only ever added. The latest one counts, and an elapsed licence is no clearance.
- A design is cleared only for the platforms that **all** of its provider inputs are cleared for.
- A withdrawal blocks finished designs at once, because rights are computed on each read and not stored in the file.
- A clearance approves no content and publishes nothing. Human review and the publishing gates still apply.

API: `GET` and `POST /sandbox/v1/creative/assets/{sha256}/rights`. Screen: "Stored AI media and rights" on
`/creative/briefs`.

## Making new media for a piece (Mission 44, migration `0050_benchmark_limits`)

`media/generation.py` buys what a creative brief needs: pictures, narration, a presenter clip, background scenes and motion
graphics. API: `/sandbox/v1/media/generations` (`/plan`, order, `/usage`, `/origins`).

- A person has to start it, with a spending limit. Every activation record, approved limit, consent, price and account fact is
  checked first; one problem refuses the whole order with the full list, and nothing is sent.
- The same need always has the same request key, so it is bought once. A request with an unclear charge is never sent again.
- Optional parts are dropped first when the limit is short.
- Each request stores its execution, brief, engine and the reason for that engine. `/origins` finds the execution for an asset.
- A piece with an artificial voice or presenter has to say that it was made with AI (`AI_DISCLOSURE_MISSING`).
- A production run uses this only in `ai_mode: real` and when a person started it. Otherwise nothing changes.

## Which engine makes a clip

`media/provider_routing.py` decides with fixed rules, never with a language model. It looks at the brand's and client's
settings, format, language, quality, length, remaining money, and whether the engine is verified and priced.

| Need | Preferred | Alternative |
|---|---|---|
| Presenter | Avatar 6 | Avatar 3 for economy quality or little money |
| Narration | ElevenLabs | HeyGen's own voice, when selected |
| Background scene | our moving picture | HeyGen Video 1, when selected |
| Motion graphics | our own engine | HyperFrames, when selected; figures only from approved evidence |

Not used, although documented: Video Agent, translation, lipsync and clipping. The reasons are in `heygen_studio.CAPABILITIES`.

## Presenters and voices in the settings pages

`./dev.sh activate-benchmark --read-accounts` (a person, free reads) stores HeyGen's stock looks and what the accounts say
about plan, voices and prices. The backend only reads these files.

- Super Admin: `GET /sandbox/v1/platform/provider-selections/presenters` shows every look and voice with preview and consent
  state. A selection sets `avatar` and `voices`, and opens options for the client in `client_may`
  (`avatar`, `voice_en`, `voice_hi`).
- Client: `GET /sandbox/v1/provider-options/presenters` shows only the opened ones; `PUT /sandbox/v1/provider-options` chooses.
- A choice is no consent. Without an owner's record for the brand, the order is held.

## Real benchmark

Twelve pieces in two stages, `smoke` and `full` (`media/benchmark/orders.py`). The cost table, the open questions and the
commands are in `docs/approvals/M44_OWNER_APPROVAL_REQUEST.md`.

## Which provider makes what (Mission 43, migration `0049_provider_selection`)

A Super Admin chooses the provider per step (writing and artwork, narration, presenter, presenter's voice) at
`/platform/provider-selection`, for the platform, a client, a brand or an automation. A choice can apply only to one
language, content type or length. The page previews the result for a client and brand, and names each rule it came from.

- The narrower choice wins: default, client, brand, rule, automation. A saved choice wins over the local file
  (`.local/provider_pipelines.json`).
- Changes keep a version history, and retiring a choice keeps its record.
- A choice authorizes nothing: activation, budget, consent and the emergency stop still decide in the gateway, and mock
  runs always use the mock provider. If the choices cannot be read, a real run is held
  (`PROVIDER_SELECTION_UNREADABLE`).

Tests: `test_m43_provider_selection.py`, `e2e/m43-provider-creative-units.spec.ts`. Downgrading 0049 is refused while
choices exist.

## Limits

- Not validated with real provider output: voice quality, lip-sync and picture quality are unknown until an authorized
  run.
- The evidence reference is recorded as entered. The system does not check the licence itself.

## Rollback

Downgrading 0046 is refused while decisions exist (`MEDIA_RIGHTS_ROWS_PRESENT`), so that no decision is lost silently.
Reverting the code without the downgrade leaves the table unused.

## Tests

`test_m44_generation_db.py`, `test_m44_real_benchmark_db.py`, `test_m44_heygen_studio.py`, `test_m44_accounts.py`,
`test_m44_activate_benchmark.py`, `test_m44_provider_choices_db.py`, `test_m44_provider_people_db.py`,
`test_m42_provider_media.py`, `test_m42_0046_media_rights.py`, `e2e/connected-m41-lane-c.spec.ts`,
`e2e/m41-lane-c-units.spec.ts`.
