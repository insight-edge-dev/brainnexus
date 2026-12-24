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

## Benchmark

The first-stage picture (sample L1) is used in graphic D01, which now has the large-picture layout, so the paid image
is visible in the result. No second image is requested for D01. Narration (L2) and the presenter clip (L3) are used in
the composed video (L4); their text differs from the D10 creative, so they are not used there.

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

`test_m42_provider_media.py`, `test_m42_0046_media_rights.py`, `e2e/connected-m41-lane-c.spec.ts`,
`e2e/m41-lane-c-units.spec.ts`.
