# Batch 6 lane F: W13, W15, W25, W31–W34 workflow steps (sandbox, pre-T00)

Status: **IMPLEMENTED + TESTED (DB-free)**, REVIEW_PENDING. This lane makes steps routable and executable. It does
not wire an end-to-end submission (intent, request params, pipeline, router). Nothing is published, deployed,
billed, minted, deleted, released or certified. Every output is a sealed `Evidence` record (`sha256`, chained by
`prior_sha256`) with `synthetic: true`, `applied: false`, `published: false` and
`independent_human_review_required: true`. Synthetic evidence never satisfies a gate.

## What
- `agents/central_brain/skills_b6f_commercial.py`: W31 (V4C19/V4C20/V4C21), W32 (V4C22/V4C23/V4C24), W33
  (V4C25/V4C26/V4C27) and W34 (V4C30; V4C28 for T19/T47/T50/T51; V4C29 for T48).
- `agents/central_brain/skills_b6f_journey.py`: W13 (C064, C068, C070, C077, O41 W13 variant, C079) and W15 (C043,
  C013, C121, O41 W15 variant, C122, C040 W15 prepare-only variant, C127 W15 variant).
- `config/commercial_pending.py`: `PLAN_CATALOG`, `PAYMENT_GATEWAY`, `INVOICE_POLICY` are all `None`
  (PENDING_OWNER). The W31 steps HOLD with `PENDING_OWNER` until the owner decides. A sandbox calculation runs
  only on a `SYNTHETIC_FIXTURE`. An `OWNER_CONFIG` without `approval_ref` also holds. A real payment gateway always
  holds, because the sandbox has no real secret and no verification.
- `planner.py` (marked block at the end): pins for every step, platform labels (`seo`, `journey`, `commercial`,
  `release`), `PREPARE_ONLY_STEPS[("W15", 6)] = C040 + {"idempotency store"}`, and `B6F_PLATFORM`.
- `skills.py` (two marked blocks at the end): registers both modules and recomputes `SANDBOX_EXECUTION_POLICY`.

## Requirement / ticket IDs (docs/h0/TICKET_MAPPING.csv)
BUILD-V4C19 … BUILD-V4C30 (V4TEST19–30, CA44-V4C19–30); BUILD-C064 (T040), BUILD-C068 (T034), BUILD-C070 (T033),
BUILD-C077 (T039), BUILD-C079, BUILD-O41, BUILD-C043, BUILD-C013 (T047), BUILD-C121 (T048), BUILD-C122 (T054 T056
TR18-03), BUILD-C040, BUILD-C127. These are only the mapped IDs. No acceptance is claimed.

## Guarantees (each one is a negative test)
- W13: one cluster per source definition and no universal rank claim. Third-party pages are excluded (no
  unauthorized checks). No thin duplicate page and no keyword stuffing. Paid links, schemes, fake reviews, mass
  outreach and traffic purchase are refused, and outreach is drafts only (`outreach_sent: 0`). Deploy and publish are
  HELD (website scope HOLD). There is no causal claim without a controlled design.
- W15: no forced lock-in, no hidden commercial relationship and no identity inference. An informational asset never
  gets a commercial CTA. CTAs must use https, a registered host, no deceptive wording and no sensitive form field.
  Regulated or unverified destinations are HELD. Tags are campaign-level only, and a plan with no consent basis is
  HELD. Step 6 only locks a route/CTA reference (idempotency key) and is never submitted or scheduled. Missing
  tracking stays UNKNOWN.
- W31: the plan cap is checked on every server request. An expired plan gets no billable task unless an approved
  grace applies. Unsigned, duplicate, replayed and cross-tenant webhooks are rejected. A pending payment mints
  nothing (`credit_minted: 0` always; captured gives a proposal only). An issued invoice is immutable, a foreign
  invoice is invisible and the lifecycle order is deterministic.
- W32: unknown config keys are rejected (they would need code), restricted or unverified lanes are held and
  auto-publish is forced off. Cross-tenant access, access after revocation and one tenant being halted by another's
  exhaustion are P0. No cross-client export, deletion respects legal hold and retention, and provider rights are
  checked.
- W33: unknown is never green, private metrics are never in the public view, and actions need auth plus an exact
  scope (then a review request only). The client view has no supplier cost and no other brand, and scope is applied
  before aggregation. Promotion only follows an independent regression pass, and a failure gets a revert proposal.
- W34: orphan IDs, silent changes and untested rollback are flagged. On every T19/T47/T50/T51 checklist, synthetic
  evidence is `REJECTED_SYNTHETIC` and real refs are only `CANDIDATE_PENDING_INDEPENDENT_REVIEW`. `gate_status` is
  always `PENDING`, `release_authorized` and `live_label` are always false, and for T48 `public_billing` and
  `certified` are always false. Every W34 step ends HELD for an independent human.

## Blocked
- **W25** (launch gate & production readiness): **blocked, not complete**. None of its 7 steps has a W25
  implementation. The pairs (A44 C042, A46 O46, A47 O47, A37 C050, A41 O41, A01 O01, A45 C045) have handlers only
  for other workflows, with different semantics. They are outside this lane's exclusive capability set. Step 6
  (go/no-go) needs a named human GO (T50), and step 7 (canary) is T51 production. Missing: W25-specific handlers for
  all 7 pairs, plus an owner decision that W25 preparation may run before T47.
- A23 C076, A24 C069/C071/C074, A25 C072/C073/C075, A33 C059/C101/C111, A34 C120/C124, A35 C060, A36 C123/C129, A38
  C062/C088/C094/C103/C119, A57 O57 and A58 O58 are not implemented. No W13/W15 step needs them once the pins are in
  place, and they would need platform connectors and analytics that are absent (YouTube, Instagram, Facebook,
  WhatsApp Channels, X, Telegram).
- End-to-end submission is not wired. Missing: IntentKinds, `ObjectiveRequest` params, `WORKFLOW_FOR`, the step
  input builders and finalize in `service.py`, and routers. The builders must fill `plan_catalog`, `gateway` and
  `invoice_policy` from `config.commercial_pending` (never from a request), and `known_ids` from the pinned registry.

## Proposed ADR text (not added to DECISIONS.md)
"Commercial inputs (plans, caps, grace, payment gateway, invoice policy) live only in owner configuration with an
approval reference. They default to PENDING_OWNER, and every dependent step HOLDs. Sandbox calculations may run
only on fixtures marked SYNTHETIC_FIXTURE, and their outputs are `synthetic: true`."

## Rollback
Revert the lane commits. The new modules and tests are self-contained. Remove the two marked blocks in `skills.py`
and the marked block in `planner.py`, then restore the expected values in `test_cb_registry.py`, `test_cb_skills.py`,
`test_cb_api.py` and `test_cb_w06_youtube.py`. There is no migration and no schema change.

## End-to-end wiring (follow-up)
- Contract: `agents/central_brain/b6f_params.py` (pydantic only; caller-data rows shared with the handlers),
  `ObjectiveRequest.b6f: B6FParams` (validator `_b6f_alone`: platform `seo`/`journey`/`commercial`/`release` is used
  exactly for these requests and no other structured mode), IntentKinds `SEO_DIAGNOSTICS`, `AUDIENCE_JOURNEY`,
  `SUBSCRIPTION_ENTITLEMENTS`, `SAAS_TENANCY`, `MULTIVERSE_MONITORING`, `ENGINEERING_CERTIFICATION`; `WORKFLOW_FOR`
  and approval reasons (`B6F_APPROVAL_REASONS`) in `planner.py`.
- Pipeline `agents/central_brain/b6f_pipeline.py`: context (`b6f_request` UNTRUSTED; `commercial_config` from
  `config.commercial_pending` for W31; `registry_ids` from the pinned registry for W34), step inputs by index, finalize
  (sealed chain; any hold or P0 -> HELD with the evidence; else one PENDING approval, author = requester), decision
  recorded only. Hooks: `service.py` (build_inputs, finalize, decision, `submit_b6f`), `pipeline.extra_context`,
  `context.py` planning-channel platforms, `intent.py`.
- Fail-closed builder inputs (no registry in the sandbox): W15 destinations never verified, no consent basis, link
  rules unknown; W31 no signing key. So W13 (action scope), W15, W31 (PENDING_OWNER) and W34 (gates) always end HELD;
  W32/W33 reach a pending independent approval when clean.
- Router `sandbox/b6f_router.py` (one marked line in `app.py`): `POST|GET /sandbox/v1/{seo-diagnostics, journeys,
  subscriptions, tenancy, monitoring, certification}/runs`; response models `B6FRunResult`/`B6FRunList`; client
  principals refused; publisher/brand_editor only; Idempotency-Key required (replay, 409 on a different body).
