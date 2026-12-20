# Batch 7 lane E: W25 launch-gate preparation, registries, W13/W15/W31–W34 improvements (sandbox, pre-T00)

Status: **IMPLEMENTED + TESTED**, REVIEW_PENDING (named independent reviewer required). Nothing is deployed,
enabled, flagged, published, released or billed. T19/T47/T50/T51 (and T48) stay **PENDING**. No GO, acceptance or
gate evidence is produced. Every W25 output is a sealed record with `synthetic: true` and `gate_evidence: false`.

## W25 launch gate & production readiness
Sources: RC3 `TEAM_REQUIREMENTS_TREE_RC3.json` `workflows[W25]` (steps, owners, outputs, gates, exceptions) and
`roleMappings` (A44 C042, A46 O46, A47 O47, A37 C050, A41 O41, A01 O01, A45 C045 for W25). V5.0.1
`executionV501.json` T19 ("Human authorization is T50, native receipt and certification T51"), T47 ("Staging gate
ONLY; production release approval belongs to T50"), T50 (dependency T47; "Named authorized human gives exact
pre-canary GO or HOLD after T47") and T51 (dependency T50; "After T50 GO, sole approved publication gateway performs
one authorized canary"). `MASTER_PRD_V501.md`: "T19 staging readiness → T47 independent staging → T50 authorized human
GO → T51 independently observed single canary; T48 later". RC4 `RC4_GATE_STATUS.json`: production HOLD.

| Step | Pair (W25 variant) | Output | Status in the sandbox | Facts used |
|---|---|---|---|---|
| 1 | A44 C042 | Coverage matrix + gaps | runs; HELD when a lane has an unvalidated P0 capability or is unknown | pinned registry mappings, W-variant handlers, tests, sandbox policy |
| 2 | A46 O46 | Security test report | runs; P0 on a weak RLS table, a BYPASSRLS/superuser app role or a failed test; HELD if catalog unreadable or an area is untested | live `pg_catalog` (forced RLS on every `tenant_id` table, role flags) + recorded tests |
| 3 | A47 O47 | Recovery evidence | runs; P0 on a production drill or a real side effect; HELD for missing/not-run drills | recorded drills, migration heads parsed from `migrations/versions` (not executed), DB revision (unknown to the app role) |
| 4 | A37 C050 | Metric integrity report | runs; invented / mislabelled values rejected; incomplete without fallback HELD | recorded metrics (no threshold invented; age reported) |
| 5 | A41 O41 | Compliance readiness decision | runs; always HELD (independent veto); VETO on disabled platforms, cross-brand memory, client data to a provider without an approval ref; no production right assumed | `settings.platforms` (known, planning scope, live publishing OFF) |
| 6 | A01 O01 | Go/no-go decision **request** | HELD: `go_recorded: false`, `human_approval_ref: null`, required approvals T19/T47/T50/T51 PENDING (T50 needs T47) | sealed step 1–5 summaries, activation phases, rollback ref |
| 7 | A45 C045 | Canary and release record | **BLOCKED** (T51 needs a T50 GO): plan checked only; `canary_enabled: false`, no receipts, no flags, `release_record: NOT_CREATED` | caller canary plan, planning scope |

Every W25 run ends `HELD` (`HUMAN_GATE_HELD`, or `P0_OPEN`) with no approval row written. `gates_pending =
[T19, T47, T50, T51]`.

Wiring: `IntentKind.LAUNCH_READINESS`, `B6FParams.w25` (`W25Input`), platform `release`, planner pins and approval
reasons (marked lane E block), context facts in `b6f_pipeline.w25_context`, step inputs `w25_step_inputs`, finalize
shared with lane F, router `POST|GET /sandbox/v1/launch-readiness/runs` (`B6FRunResult`/`B6FRunList`; client
refused; publisher/brand_editor only; Idempotency-Key).

## Registries (migration `0014_registries`, down_revision `0012_memory_embeddings`)
- Tables `registry_entries` (RECORD/REVOKE per `(registry, subject_key)`; registry ∈ consent, destination,
  link_rule) and `registry_reviews` (one APPROVED/REJECTED per RECORD). Both brand-scoped, FORCE RLS, append-only
  (SELECT/INSERT grant + `forbid_mutation`), CHECK human author/reviewer unless synthetic. A trigger refuses self
  review, a review of a REVOKE, scope mismatch and synthetic mismatch.
- Subjects: destination = exact https URL (`{"regulated": bool}`); consent = platform id (`{"basis", "purpose"}`, the
  human's own words); link_rule = platform id (`{"links_allowed": bool}`). No other fields.
- Deny by default: a subject counts only when its **latest non-synthetic** entry is a RECORD APPROVED by a different
  human `sandbox_approver`. Pending, rejected, revoked, synthetic and unknown never count. A REVOKE applies at once.
- API `/sandbox/v1/registries/{registry}/entries` (POST human `brand_editor`/`publisher`; GET history with status),
  `.../entries/{entry_id}/review` (POST human `sandbox_approver`, never the author: 409 `SELF_REVIEW`).
- Synthetic fixtures: `registries.fixtures.seed_synthetic` (tests only; never called automatically).
- W15: `registry_facts` context (ACTIVE entries for the CTA urls and the target platform). Step 4
  `destination_verified` (and a registry `regulated` flag can only make it stricter), step 5 `consent_basis`, step 6
  `platform_links_allowed`. All three ACTIVE → W15 reaches its pending independent approval (still prepare-only,
  never published); any unknown → HELD.

## W13/W15/W31–W34 improvements
- W34 step 1 `known_ids` now include the pinned task ids T00–T51 (`docs/h0/TASK_ALLOCATION.csv`) and ADR-0001–0034
  (`DECISIONS.md`); a test pins them to those files. Real references no longer appear as orphans.
- Finalize payload lines name the first hold (or finding) of each step, and the closing line says "Held for an
  independent named human" when held instead of "Approve to accept".

## Requirement / ticket IDs (docs/h0/TICKET_MAPPING.csv; mapped only, no acceptance claimed)
BUILD-C042, BUILD-O46, BUILD-O47, BUILD-C050, BUILD-O41, BUILD-O01, BUILD-C045 (W25 rows); BUILD-C122 / BUILD-C040 /
BUILD-O41 (W15 registry inputs); BUILD-V4C30 (W34 ids).

## Blocked / not done
- T47/T50/T51 evidence, any GO, the canary and any release record: need independent staging evidence and a named
  human (not available; never manufactured).
- Step 3 DB revision: the application role cannot read `alembic_version` → reported "unknown" (honest). A read
  grant or a revision fact from the deploy tooling would close it (schema/ops decision, not taken here).
- No rights registry exists: W25 step 5 never treats a rights reference as verified.

## Proposed ADR text (not added to DECISIONS.md)
"Consent bases, destination verifications and platform link rules are brand-scoped append-only registry entries
made by a human internal author and approved by a different human approver. Workflows read only the latest
approved non-synthetic entry per subject; anything else is unknown and holds. Revocation applies immediately."

## Rollback
Revert the lane commits. Downgrade `0014_registries` (drops the two tables and the guard function; sandbox data
only). Remove the marked lane E blocks in `planner.py`, `skills.py`, `contracts.py`, `intent.py`, `app.py`, and the
`test_b7e_w25` entry in `test_cb_skills.py`.
