# Batch B: runtime core (Agent DNA, memory, immune, delivery, Guardian, ledger, release gates)

Analyst: read-only spec analysis. REF = `reference/frozen_rc4/`. B = `REF/RC3_LOCKED_HANDOFF/RC2_LOCKED_HANDOFF/V501_LOCKED_BASELINE/`. All paths below are relative to REF and abbreviated with the prefix `B/`. Nothing under `reference/` was modified or executed. Each file was read directly or as a full `diff` against a sibling that was read in full.

## Coverage

| path (relative to REF) | depth | one-line purpose |
|---|---|---|
| B/dnaV44.json | READ_FULL | DNA01–DNA07 Agent DNA rules: role vs worker, context passport, admission, claim/fence, scale, memory, and the production contract. |
| B/immuneV44.json | READ_FULL | IMM01–IMM07 immunity: fingerprint, bug-family graph, Digital Twin repair, independent verification, containment, Immunity Passport, 10×10 QA. |
| B/resilienceV45.json | READ_FULL | RES01–RES07 resilience: exact role activation, parallel context, recovery controls, T19→T51 chronology, L02-A/B/C split, ledger exactness, release integrity. |
| B/auditV45.json | READ_FULL | R45-01..R45-09 V4.5 corrections, all `LOCAL_REFERENCE / STAGING_PENDING`. |
| B/auditV47.json | READ_FULL | V47-01..V47-10 content-delivery corrections. Each one points to D47-xx rules. |
| B/effectiveRoleCapabilitiesV45.json | READ_FULL | v4.5.0 admission manifest: 65 roles → 185 capabilities → 504 owner/capability/workflow pairs over 34 workflows. |
| B/deliveryV47.json | READ_FULL | D47-01..D47-20 delivery controls, each with owner, workflow, capabilities and executionTasks (T-IDs). |
| B/nativeDeliveryProfilesV47.json | READ_FULL | 30 platform/format profiles giving required components, metadata, capabilities and acceptance test IDs. |
| B/CONTENT_DELIVERY_V47.md | READ_FULL | V4.7 narrative: content passport, 7 gates, native route registry, delivery state machine, correction, route acceptance, reference boundary. |
| B/runtime/dna.py | READ_FULL | V4.5 AgentDNA on SQLite: scopes, workers, leases/fences, checkpoints, hash-chained memory, local outbox, scale proposals. |
| B/runtime/dna_v48.py | READ_FULL (full diff vs dna.py) | Adds `approved_version_content` pin digests, task-v48/result JSON-schema validation, typed scope/fence binding, `reconcile_stale`, and counts expired leases as backlog. |
| B/runtime/delivery_v47.py | READ_FULL | Passport validation, ffprobe media inspection, and the DeliveryLedger (routes/generations, single-use approvals, intents, receipts, absence, recall). |
| B/runtime/guardian.py | READ_FULL | Deterministic provider-error classifier, credit runway, expiry, heartbeat watchdog, failover eligibility, obligations. |
| B/runtime/ledger.py | READ_FULL | SQLite microcredit/micropaisa wallet: grants, reservations, settlement, cancel, usage meter lines, quarantine audit. |
| B/runtime/self_heal.py | READ_FULL | "NEXUS IMMORTAL" sandbox: detector/repairer/verifier/releaser roles, bounded bug-family BFS, HMAC event chain, hold/resume/dispose. |
| B/runtime/hardening_v48.py | READ_FULL (full diff vs v49) | V4.8 ControlPlane. Differs from v49 only in the reviewer-active check, cadence interval, handback expiry and input type guards. |
| B/runtime/hardening_v49.py | READ_FULL | V4.9 ControlPlane: scoped principals, authorities/proofs, physical-account ownership, CAS blobs, dispatch, receipts, quarantine refs, takeover/handback, metrics, meter, `feasible_schedule`, `canary_scope`. |
| B/runtime/hardening_v501.py | READ_FULL | Composes ControlPlaneV501 = Metrics + Intel mixins + ReleaseControlPlaneV501. Only type accepted by api_v501. |
| B/runtime/nexus.py | READ_FULL | V4.5 Engine: brand/property grants, brand authorization epochs, metric registry/visibility, strict publication staging via AgentDNA proofs, `validate_dag`. |
| B/runtime/execution_readiness.py | READ_FULL | Signed-evidence evaluator for the task DAG and the T19/T47/T50/T51 gate chain, plus live intake cross-check. |
| B/runtime/preflight.py | READ_FULL | Private intake checks: H0 (`check_h0`), discovery (`discovery_status`), final (`check`). |
| B/runtime/preflight_v48.py | READ_FULL | `validate_h0_schedule` and `verify_role_triggers` (504). |
| B/runtime/release_scope.py | READ_FULL | Signed scope applicability (465+65+24+20) and enabled delivery routes; historical archive validation. |
| B/runtime/release_v501.py | READ_FULL | V5.0.1 strict release: H0 builder/qa/human mapping, scope incident hold/reset, task-fence-bound intents, T19/T47/T50 gate records, egress fixture. |
| B/runtime/query_acceptance_v501.py | READ_FULL | Signed H0 assignment and query-acceptance manifest validator (53 leaves, phases BEFORE_T47..FULL). |
| B/runtime/api_v48.py | READ_FULL | Typed offline command router for `/v48/*` (no HTTP). |
| B/runtime/api_v49.py | READ_FULL | `/v49/*` router. Requires a ControlPlane instance and finite JSON, and maps exceptions to Hold. |
| B/runtime/verify_integrity.py | READ_FULL | V4.7 structural regression: registry parity, 52 tasks / 44 launch, 504 pairs, 30 profiles, 574 definitions. |
| B/runtime/verify_release_v49.py | READ_FULL | V4.9 manifest/checksum/preserved-inventory and site/ZIP parity. |
| B/runtime/verify_release_v50.py | READ_FULL | V5.0 manifest check: production HOLD and no new spend. |
| B/runtime/verify_release_v501.py | READ_FULL | V5.0.1 manifest: 230 inherited files, F01–F21, 52/185/11, 53 leaves, `/v501/` sole namespace. |
| B/runtime/verify_all.sh | READ_FULL | run_sandbox, validate_contracts, `sync_prompts --check`, verify_integrity. |
| B/runtime/verify_v48.sh | READ_FULL | verify_all, V48 manifest hashes, 504 triggers, 21 V48 findings. |
| B/runtime/verify_v49.sh | READ_FULL | verify_v48, tests_v49, verify_release_v49. |
| B/runtime/verify_v50.sh | READ_FULL | verify_v49, tests_v50, verify_release_v50. |
| B/runtime/verify_v501.sh | READ_FULL | verify_v50, tests_v501, verify_release_v501. |
| B/runtime/run_sandbox.sh | READ_FULL | unittest `tests/`, then `python nexus.py`. |
| B/runtime/sync_prompts.py | READ_FULL | Generates prompts/registries from the V47 spec. **Without `--check` it WRITES into the reference root.** |

## Agent DNA & worker admission

**Rules (dnaV44, resilienceV45, auditV45)**
- DNA01 (owner A45): "One approved role identity may have multiple worker instances, never duplicate decision authority." Identity is scoped to tenant, brand, property, niche and role. The role and workflow must be registered before admission.
- DNA02 (A48): pin role, prompt, workflow, policy, model, tool, permission and memory-schema versions. Retrieve an authorized snapshot plus an ordered history cursor, a digest and the task checkpoint. "recheck revocation at each claim/commit". Stale state fails closed.
- DNA03 (A65): register a unique scoped worker identity, then "sync, validate and acknowledge exact approved state BEFORE READY". Acceptance: "For all 65 roles demonstrate independent tests with real worker identity and memory evidence". `release_scope` enforces this as distinct `worker_identity_ref` + `memory_evidence_ref` per enabled role.
- DNA04 (A03): "One authoritative lease per task; worker-bound monotonic fence, renewal only while healthy, scoped output and ordered checkpoint in durable transaction. Stale/revoked writers denied; effect intents via durable outbox and reconcile."
- DNA05 (A63, P3): only *propose* scale-out from observed backlog. Requires independent QA, human-approved rollout and cooldown/hysteresis. "dynamic production expansion OFF until actual staging acceptance".
- DNA07: "runtime/dna.py is an offline deterministic durable reference. Implement real identity, PostgreSQL RLS, migrations, distributed claims, provider idempotency … in private repo".
- RES01 / R45-02: `effectiveRoleCapabilitiesV45.json` is the "versioned admission contract". Policy: "never admit tasks without an explicit owned capability/workflow pair … never inferred from context." Verified counts: 65 roles, 185 capabilities (each capability has exactly one owner), 504 pairs, 34 workflows. `workflowReferences` beyond the owned pairs (A30:W18, A52:W22, A55:W02/W03/W21, A60:W24) are "discovery only" and do not admit tasks.
- RES02 / R45-01: "monotonic authorization revision separate from normal history cursor". "Healthy independent tasks must not invalidate sibling workers; revoked authorization invalidates completion."

**Reference mechanics (`dna.py`; `dna_v48.py` deltas)**
- **Scope** is exactly `{client, brand, property, niche, role}`. `scope_id = sha256(canonical JSON)`. Identifiers are ≤200 chars with no surrounding whitespace.
- **Pinned versions.** `VERSION_KEYS` = role, manifest, prompt, workflow, policy, acl, memory, model, tools (9 keys).
  - role, manifest and prompt are derived from the registry (`prompt = digest(systemPrompt)`; `manifest = digest(registry_digest + manifestVersion)` in strict mode). Any mismatch raises "unapproved manifest, prompt or role version".
  - v48 adds `approved_version_content` (exact dict content for workflow, policy, acl, memory, model and tools). Labels must equal the digests of that content, and the registry digest binds the raw registry bytes, the effective map, task-v48/result schemas and the pins.
- **Registry gate.** In strict mode (V45/V46/V47) the effective manifest must equal the mapping recomputed from `buildTickets`. Owner and registry digests are stored in `dna_config`, and any mismatch triggers "explicit migration required".
- **auth_epoch** (monotonic) is incremented by: `update_versions`, `hold_scope`, `resume_scope`, `remember` (CONTROL_MEMORY) and `compact_control_memory`. Routine events (TASK_COMPLETED, TASK_REQUEUED) extend the cursor but do **not** bump the epoch, so sibling leases survive.
- **Worker lifecycle:** PROVISIONED → SYNCING (`hydrate`) → READY (`acknowledge` exact `context_hash`, cursor, versions and auth_epoch) → ACTIVE (on lease) → DRAINING → RETIRED, or REVOKED.
  - `provision` is denied when live workers ≥ `allocation`. Worker credentials are random (≥32 chars) and stored only as a hash.
  - A retired credential cannot perform a new task. `hold_scope` revokes all workers and expires leases.
  - `resume_scope` needs a registered, active independent reviewer and "Never revive old credentials".
- **Freshness (`_fresh`):** the worker's versions and auth_epoch must equal the scope's, the cursor must be ≤ the scope cursor (equal for lease), `context_hash` must match, and the heartbeat age must be ≤120 s.
- **Lease** (`lease`):
  - TTL is an integer 1–120 s, and a worker may hold only one active lease.
  - The task must be QUEUED, or LEASED with an expired lease.
  - `attempt` is capped at 3. On the next lease attempt the task moves to DEAD_LETTER ("retry ceiling; dead letter").
  - Each lease sets `fence = fence + 1` (monotonic, never recycled) and pins versions, auth_epoch, context_cursor and context_hash onto the task.
- **Renew** only by an ACTIVE worker whose bound lease is valid. The maximum attempt duration is `lease_issued + 600 s`.
- **Bound check (`_bound`)** is required for renew, checkpoint and complete. It checks fence equality, worker id, an unexpired lease, task versions and auth_epoch equal to the scope's, and the task context cursor and hash equal to the worker's.
- **Checkpoint:** an append-only `dna_checkpoints` row (kind WORKER with fence ≥1, or RESET with a reviewer, empty body and fence 0) with a per-row `record_hash`. The task holds the latest body and hash.
  - A checkpoint taken under an old version, epoch or context fails: "independently reviewed reset required".
  - `reset_checkpoint` and `requeue_dead_letter` both require an independent reviewer. Requeue writes TASK_REQUEUED and a RESET checkpoint, sets attempt=0 and keeps the fence.
- **Complete** (one transaction):
  1. `_bound`.
  2. Checkpoint currency check.
  3. Append a TASK_COMPLETED memory event (hashes of output, checkpoint and payload, plus fence, versions and cursor).
  4. Set task COMPLETED.
  5. Insert an outbox row (`LOCAL_PENDING`) whose body is the full proof.
  6. Worker returns to READY, or RETIRED if it was DRAINING.
  - Idempotent replay returns the same proof only for the same worker, fence, output hash, versions and epoch. Otherwise it raises "completion conflict".
- **v48 typed contract:**
  - The task payload must validate against `schemas/task-v48.schema.json` and carry exact `tenantId, brandId, propertyId, nicheId, roleId, taskId, workflowId, manifestVersion, workflowVersion, contextVersion`.
  - The result must validate against `schemas/result.schema.json` and carry the same ids plus `leaseFence = fence`, `status = "COMPLETED"` and `workerId`.
  - `hardening_v49.validate_worker_contract` performs the same check.
- **Submit (admission):**
  - The payload's scope keys must not conflict with the authorized scope.
  - Strict mode requires `capabilityId` such that the workflow is in `effective[role].capabilities[cap]`. Otherwise it raises "capability/workflow not approved for exact role".
  - Task IDs are globally unique across scopes (`dna_task_id_global_v45`). Idempotent resubmission requires an identical `(workflow, payload, cap)`.
- **Scale (DNA05):**
  - `propose_scale` requires `enabled` (auto_scale flag, default False), `allocation < desired ≤ max_workers` (1–64), `queue ≥ 2×allocation` and a 60 s cooldown. v48 counts QUEUED tasks plus LEASED tasks with expired leases.
  - Only one PROPOSED proposal may exist at a time.
  - `approve_scale` needs an independent reviewer, the same auth_epoch and a proposal age ≤600 s, and re-checks backlog and cooldown.
  - `scale_down` requires excess workers to be drained first. `reconcile_draining` and v48 `reconcile_stale` (heartbeat >120 s, no live lease, reviewer required) retire workers.
- **Handback / manual takeover (`hardening_v49`, `release_v501`):**
  - `takeover(expected_fence)` requires an operator principal, sets the task to MANUAL with fence+1 and expiry `now + 3600`.
  - `handback` requires operator ≠ worker, the holder to be the operator, an exact fence, a non-expired MANUAL state (v49 addition), and a `gate` proof `{'gate':'manual_handback','task','fence','checkpoint_hash'}` issued by someone other than the operator or worker. It sets WORKER, fence+1, expiry `now + 60`.
  - v501 `acquire_task` requires the worker to also hold the publisher role and no open scope incident. Every takeover, handback or acquire sets bound APPROVED intents for that task to HELD ("Existing external-effect uncertainty is not erased by takeover").
- **Nexus Engine** (`nexus.py`) is the publication consumer. In strict mode, generic `submit/lease/complete` are disabled ("use authorized AgentDNA task API").
  - `_verify_chain` requires AgentDNA `completed_batch(require_order=True)` proofs for fixed predecessor chains: W06 → A03, A14, A15, A16, A18, A28, A41; W12 → A14, A15, A28, A43; then W14/A27 and W14/A42.
  - Each output must carry `run_id`, `asset_hash`, `account`, `destination`, `intent`, `previous_output_hash` (chained) and `decision: "APPROVED"`.

## Memory, quarantine, immune

**Scoping and memory (DNA06, RES02, dna.py)**
- DNA06 layering: "Shared policy/curated public intelligence; tenant → brand → property → workflow → task private events; scope-check both retrieval and writes."
  - Retention, deletion, source-rights and access revocation "invalidate affected snapshots".
  - "no inheritance of secret keys, private client raw data or human authority". DNA03: "No confidential cross-client raw memory sharing."
- **Per-scope hash chain:** `dna_memory(scope_id, seq, event_id, body, prev_hash, event_hash)` with `event_hash = sha256({scope_id, seq, event_id, prev_hash, value})`. `dna_scopes.cursor/head` must equal the chain tail.
  - Triggers bump `dna_history_epoch.generation` on any UPDATE or DELETE, on a replaced event_id, or on an insert at or below the cursor. This invalidates only that scope's process-local verified-prefix cache (maximum 32 entries).
  - The docstring says plainly that these digest chains are "integrity checks … not signatures against a database administrator".
- **Context composition (`_context`):**
  - *Material* events (everything except TASK_COMPLETED/TASK_REQUEUED) are retained until a reviewed `CONTROL_SNAPSHOT`.
  - *Routine* events are bounded to the last 128 events or 128,000 bytes.
  - If material JSON exceeds 650,000 bytes, the call fails with "material context capacity; reviewed snapshot required". There is no automatic summarization: `compact_control_memory` needs a reviewer, and the snapshot "must be independently verified against full archived history".
  - The context payload includes scope, versions, auth_epoch, cursor, history, history_head, archived_count, control_snapshot_cursor and `context_hash`.
- **History reads** (`read_history`) are limited to READY, ACTIVE or DRAINING workers, only up to the worker's acknowledged cursor, in pages of ≤100 events and ≤900,000 bytes. They are "not an authorization grant". `read_completed` returns same-scope historical output flagged `historical_version` and is "not publication authority".
- **JSON bounds (`safe_json`):** ≤20,000 nodes, depth ≤32, keys ≤200 chars, strings ≤100,000, |int| ≤ 2^63−1, no NaN/Inf, ≤1 MB.
- **Quarantine of untrusted input (hardening_v49 `_reference_in_tx`, `review_reference`, `upload`):**
  - Every url, file or manual reference is stored `QUARANTINED` with a revision CAS and an immutable `reference_revisions` row.
  - Approval requires a reviewer whose actor ≠ the latest REFERENCE actor and an exact `digest(body)`.
  - File uploads require a `scan` proof `{sha256, clean: True, owner}` and are capped at 64 MiB.
  - URLs pass `safe_url`: HTTPS only, no credentials, fragment or `%`; no IP literals or numeric hosts; no `.local/.internal/.localhost/.home/.lan/.onion`. v501 also rejects numeric final labels and hosts longer than 253 chars.
- **Provenance:** `_packet_proofs` requires each source_ref to be a `source` proof `{purpose: 'content', ai_allowed: True}` issued by someone other than the creator.
  - Each proof needs fresh `observed_at`/`max_age` and a `data_hash`. If the proof references a manual ref, that ref must be APPROVED at the exact revision and hash.
  - Rights proofs bind route + `rights_manifest.sha256`. Configured `rights` must appear in `rights_refs`.
- **Metrics provenance (nexus.py / hardening_v49):**
  - Only registered metric sources (`src:<sha256>`) are accepted, gated by activation generation. Observations that predate activation are rejected.
  - Freshness is a one-hour fixture threshold, after which the metric reads "stale".
  - Unknown metrics default to `internal`. The client-visible set is the fixed `CLIENT_METRICS`. Reclassification needs a distinct reviewer and approval_ref.
  - v49 `observation`: exact fields, a closed metric→unit map, and null values for unavailable or restricted metrics. Conversions must be reported and verified. WhatsApp impressions/ctr are denied unless `native_supported`.
- **Retention:** no retention or deletion implementation in the reference. DNA06 and the `read_completed` docstring defer it: "External data retention and field redaction are private implementation gates; only synthetic outputs belong in this local database."

**Immune (immuneV44, resilienceV45 RES03, self_heal.py)**
- IMM01: "Safe, scoped incident fingerprint … deduplicate and hold affected lane."
  - Reference: `case_id = digest({scope, scenario, base_revision})`. Repeats increment `occurrences` (maximum 1000).
  - Budgets are `max_cases` (1–2048) and `max_reports` (≤8192). Exceeding them writes a durable `INCIDENT_OVERFLOW` sentinel that sets the lane to HELD and that the reference cannot clear.
- IMM02: cycle-safe visited set with depth, node, attempt, time and budget limits; "unknown or truncated tree held".
  - Reference: `explore` is a BFS over a cyclic GRAPH with `max_nodes` ≤128 and `max_depth` ≤64. An incomplete tree produces `HOLD_BUDGET` and an unknown root produces `HOLD_UNKNOWN`.
- IMM03: reproduce in a disposable sandbox; "AI code patches only separate branch … no arbitrary production command or self approval".
  - Reference: patches are built-in policy-field fixes only, evaluated on a tempdir copy.
  - The case is held as NOT_REPRODUCED, UNAUTHORIZED (outside `allowed_repairs` or over `max_repairs`) or REGRESSION as applicable.
- IMM04: "Repair actor cannot verify or authorize own rollout."
  - Reference: four distinct credentials (detector, repairer, verifier, releaser; each ≥16 chars and distinct) and per-role HMAC event keys. `_check_chain` enforces which role may sign which event kind and the legal case-state transitions.
- IMM05: "Automatic safe restart/backoff/resync under explicit policy only … no automatic privilege/rate/billing/data-delete or code mutation." "No live side effect from reference."
- IMM06: an Immunity Passport persists family, reproduction, patch digest, evidence chain, scopes, test versions, verification and rollback reference. Applicable cases re-run on model, tool, prompt, schema, worker or version change.
  - Reference: the `APPLIED` event carries `passport` with `mode: "SYNTHETIC_SANDBOX_ONLY"`.
- IMM07: ten domains × ten methods.
- RES03 / R45-07: "Hold lane on unknown or ambiguous incidents. Only version-bound independent verification + separate release approval may resume." This requires an "external monotonic recovery anchor" in production.
  - Reference: `request_resume` (verifier, ≤8 per case) and `resume` (releaser) must bind `hold_ref`, `base_revision`, `old_policy` and `policy_generation`.
  - `request_disposition`/`dispose` apply only to `HOLD_NOT_REPRODUCED`/`HOLD_STALE` with a passing full suite.
  - `rollback` restores `before` and sets the lane to HELD. The lane returns to READY only when no other unresolved case exists, there is no overflow, and the suite passes.

## Delivery gateway & native profiles

**Content passport (CONTENT_DELIVERY_V47 §2, D47-01, `validate_packet`)**
- Exact fields: `route, asset_id, version, creator, brief_hash, source_refs, rights_refs, components, metadata, cta, qa, fingerprint, expires_at`.
- `route` is exactly `tenant, brand, property, platform, account, format`, and `platform/format` must be one of the 30 profiles. Otherwise: "unsupported platform/format".
- Required component and metadata checks:
  - Components must include the profile's `required_components` and be a subset of `allowed_components`. Each component has a manifest `{path, sha256, size, mime}`, and the MIME prefix must match the profile's `media_types`.
  - Actual bytes are re-hashed under an artifact root, with no absolute paths and no `..`.
  - `ffprobe` stream inspection applies to video, image and audio.
  - `ai_disclosure`/`made_for_kids` must be bool, `privacy` ∈ {private, unlisted, public}, and `parts` 1–100.
- **Seven non-compensating gates:** `intelligence, editorial, visual, technical, platform, compliance, delivery_preflight`.
  - Each gate needs `result: PASS`, a reviewer ≠ creator, an `evidence_ref`, and `subject_hash = digest(packet minus qa)`.
  - "FAIL one critical gate, HOLD all affected action." "Material edit invalidates approvals."
- v49 `structured_assets`:
  - The brief hash must equal the brief bytes.
  - Captions are required for reel, shorts or any video, and must contain timed cues.
  - Poll: 2–12 unique options. Thread/album: list length equals `parts` (≥2).
  - Album parts are each media-checked. Live requires `rehearsal_ref`. WhatsApp link requires a `safe_url` `link_url`.
  - Exact MIME/container allowlist: mp4, webm, png, jpeg, webp, gif, mp3, wav.
  - **Duplicate fingerprint is derived** from component hashes (excluding brief and rights_manifest) + format + title/description/link_url. v47 instead takes a caller-supplied `fingerprint`.

**Route generation and modes (D47-04, `configure`)**
- Modes are `off`, `manual`, `approve_first` and `authorized_automation`. Actions ⊆ {research, content, publish, analytics, external_cta, seo}, and `publish ∈ actions ⇔ mode ≠ off`.
- Config requires policy, entitlement, rights, expiry and cadence (limit, window, interval).
- Writes are CAS on `expected_generation`, after which `generation + 1`.
  - v49: the `route` proof must bind `{route, generation+1, policy, mode, actions}` and must not be issued by the configuring admin.
- **Any config change holds unsent work:** v47 PREPARED → `HELD_CONFIG_CHANGE`; v49 APPROVED → `HELD`. "OFF holds unsent tasks, reconciles in-flight and prevents re-enable stale authority."
- Automatic dispatch is only allowed in `approve_first`/`authorized_automation`. Manual is only allowed in `manual`/`approve_first`.

**One publisher per physical account (AGENTS.md invariant; v49 and v501 code)**
- v49 `accounts(platform, account) → scope`: "physical account assigned elsewhere" denies a second tenant/brand/property scope.
- `dispatch` aggregates **all route aliases on the same physical account**: strictest `limit` (min), `window` (max) and `interval` (max).
  - It denies when any intent on that account is in `UNRESOLVED = {SENDING, UNKNOWN, PARTIAL, PROCESSING, CORRECTION_HOLD}`.
  - It denies a duplicate fingerprint unless that intent is ABSENT or WITHDRAWN.
  - Publisher ≠ reviewer.
- v47 is weaker: its account key is the route-key prefix `(tenant, brand, property, platform, account)`.
- v501: one intent per `(task, fence)`, recorded in `v501_bind UNIQUE(task, fence)`. The publisher must be the fenced lease holder (WORKER for automatic, MANUAL for manual) and distinct from the named QA and release human.

**Approval binding (D47-05)**
- v47 `approvals` row: `(rk, generation, policy, intent, asset, actor, reviewer, expires, automatic)`, `UNIQUE(rk, intent)`.
  - Approval is single-use: `used = 1` at `admit`.
  - Expiry ≤ packet expiry and ≤ route expiry. Actor (creator) ≠ reviewer.
  - Automatic X trending topic is denied.
- v501 binds `gate_context = {route, generation, policy, mode, intent, asset_hash, automatic}`. Every QA gate proof must include that context and come from the current named H0 QA.

**Delivery state machine**
- Narrative (§5): DRAFT → QA_REQUIRED → APPROVED_EXACT → PREPARED → SUBMITTING/UPLOADING → PROCESSING → PUBLISHED_UNVERIFIED → VERIFIED.
  - Branches: HELD_CONFIG_CHANGE, EXPIRED, UNKNOWN, PARTIAL, DEFINITIVE_ABSENT, REJECTED, CORRECTION_HOLD.
  - "Durable DB transaction/outbox before external effect … Unknown != failed … No rewriting receipts."
- v47 code: PREPARED → SENDING → PROCESSING/UNKNOWN/PARTIAL → VERIFIED_SYNTHETIC_ONLY, VERIFIED_BUT_HELD_CONFIG_CHANGE, ABSENT_VERIFIED, or CORRECTION_HOLD.
- v49 code: APPROVED → HELD, or APPROVED → SENDING (`dispatch`) → UNKNOWN (`hold`, by the publisher) → PARTIAL / VERIFIED_SYNTHETIC_ONLY / VERIFIED_HELD (`receipt`), with ABSENT/WITHDRAWN (`resolve`) and CORRECTION_HOLD (`recall`).

**Receipts (D47-06)**
- Uniqueness: v47 enforces `UNIQUE(platform, account, provider_ref)` and `UNIQUE(rk, intent, ordinal)`. v49 uses `PRIMARY KEY(account, native_id)` and `UNIQUE(intent, ordinal)`.
- The receipt actor must be a `reconciler` ≠ publisher. A `receipt` proof issued by someone other than the publisher binds route, intent, asset_hash, ordinal, native_id and url.
- Website receipts need `observed_url == target_url`. v47 also requires `rendered_hash == asset_hash`.
- When all parts are in, the state is `VERIFIED_SYNTHETIC_ONLY`. If route, reviewer or proofs are no longer current it becomes `VERIFIED_HELD`. Partial parts never resend: "partial sequence changed" or "provider receipt reused" raise a Hold.
- **Absence:** allowed only from SENDING, PROCESSING or UNKNOWN with zero receipts, plus an independent `absence` proof `{confirmed: True}`. "Independent definitive absence permits new intent and fresh approval."
- **Withdrawal:** only from PARTIAL or CORRECTION_HOLD.
- **Recall:** by a reviewer ≠ publisher. v49 also holds **all** APPROVED intents on the property scope.

**Synthetic vs real evidence**
- Every reference receipt is labelled `VERIFIED_SYNTHETIC_ONLY`, `SENDING_OFFLINE`, `PREPARED_OFFLINE`, `T19_SYNTHETIC_ONLY` and the like. nexus.py receipts are `MOCK-<sha12>`.
- delivery_v47 docstring: "All returned receipts here are synthetic." §8: "String references are not actual authentication or provider proofs."
- RES04: "fake/sandbox proofs never count as actual observed evidence."
- query_acceptance requires `source: "PRIVATE_ACTUAL"`.

**WhatsApp profiles** (`whatsapp/text|image|video|poll|link`)
- Common `required_metadata`: `channel_identity, description, language, title`. Common `required_test_ids`: T011, T017, T018, T019, T024, T028, T032, T037, T041–T045.
- Route: "Native human manual unless independently verified authorized Channels connector. Never confuse Business messaging API with Channels."
- Notes: "Actual channel/update receipt, mobile readability and playback, account availability; no forced follows or universal rank."

| profile | required_components | media_types | capability IDs beyond C018,C019,C035–C042,C046,C047 |
|---|---|---|---|
| whatsapp/text | brief, copy, rights_manifest | — | C095, C096, C100, C102, C103 |
| whatsapp/image | + image | image→image/ | C024, C095, C096, C100, C102, C103 |
| whatsapp/video | + video, captions | video/, text/ | C028, C031, C095, C096, C100, C102, C103 |
| whatsapp/poll | + poll | poll→text/ | C095, C098, C100, C102, C103 |
| whatsapp/link | brief, copy, rights_manifest | — | C095, C099, C100, C101, C102, C103 |

Code constraints:
- WhatsApp mode must be `off` or `manual` in every reference: delivery_v47 `configure`, hardening_v49 `configure`, release_scope "unverified channel publication mode", and `canary_scope`.
- §7: "C102 cannot be disabled when WhatsApp publication enabled".
- Poll: 2–12 unique options. Link: `link_url` must pass `safe_url`.
- Metrics: no impressions or CTR unless native-supported. No invented follower data.
- D47-11 / D47-12 assign T07, T08, T15, T16, T19 and T44.

**YouTube profiles**
- Route for long_form and shorts: "Authorized YouTube Data API or human Studio path; set private explicitly for staging, verify processing and visibility before approved canary."

| profile | required_components | required_metadata | capability IDs | required_test_ids |
|---|---|---|---|---|
| youtube/long_form | brief, copy, rights_manifest, video, thumbnail, captions | ai_disclosure, category, description, language, made_for_kids, privacy, title | C018–C022, C028–C031, C033–C042, C046, C047, C052, C055–C060, C063 | T017–T019, T024–T029, T031, T032, T041–T045 |
| youtube/shorts | brief, copy, rights_manifest, video, captions, cover | ai_disclosure, description, first_frame, language, made_for_kids, privacy, title | C018–C020, C028, C029, C031, C033, C035–C042, C046, C047, C051, C055, C057, C060, C063 | T017–T019, T024, T025, T028–T030, T032, T041–T045 |
| youtube/community | brief, copy, rights_manifest | description, language, privacy, title | C018, C019, C035–C042, C046, C047, C054, C055, C061 | T017–T019, T024, T028, T030, T032, T037, T041–T045 |
| youtube/live | brief, copy, rights_manifest, storyboard | ai_disclosure, description, language, made_for_kids, privacy, title | C018, C019, C035–C042, C046, C047, C053, C055, C057, C063 | T017–T019, T024, T025, T027, T028, T032, T041–T045 |

Per-format notes:
- **long_form:** resumable upload checkpoint, exact video ID, processing/rejection, actual thumbnail, captions, eligible end screen/playlist (D47-08).
- **shorts:** the code rejects `native_ab_test` and `clickable_description_cta`, and rejects any CTA with relation `description_click`. "No assumed native A/B or clickable description/comment URL" (D47-09).
- **community and live:** separate flags (D47-10). Community route: "Authorized native Studio where API/feature unavailable." Live route: "Authorized native/live API only".
  - Live requires an independent `rehearsal` proof `{route, brief_hash, result: PASS}`. "Never mark scheduled stream/post live prematurely."

## Guardian, ledger, self-heal, resilience

**Guardian (`guardian.py`, "Deterministic policy sandbox, not a live monitor")**
- `classify(status, code, ambiguous, fresh)`:
  - ambiguous → `RECONCILE_NO_RETRY`, checked first, even if the data is stale.
  - Not fresh or malformed → `HOLD_UNKNOWN`.
  - Billing codes or 402 → `HOLD_BILLING`. Auth codes or 401/403 → `HOLD_AUTH`.
  - Rate code with 429 (or 2xx) → `BACKOFF`.
  - Retry code with 408/500/502/503/504 → `BOUNDED_RETRY`.
  - Any other non-empty code → `HOLD_UNKNOWN` ("A successful HTTP transport is not proof of a successful provider request").
  - 2xx with no code → `HEALTHY`.
- `runway`: Decimal days, ≤0 EXHAUSTED, ≤1 P0, ≤3 P1, ≤7 P2.
- `expiry`: ≤0 EXPIRED, ≤3 P0, ≤7 P1, ≤15 P2, ≤30 NOTICE.
- `heartbeat`: cadence 60, ≥3× cadence P0, ≥2× DEGRADED. With no beat yet: AWAITING_INITIAL, which leads to HOLD_VERIFY.
- `decision_details` builds additive per-lane obligations (credit, renewal, watchdog, provider). Precedence: RECONCILE_AND_HOLD > HOLD_ESCALATE > HOLD_VERIFY > ESCALATE_WARNING > BACKOFF > BOUNDED_RETRY.
  - `hold` is true if any of the first three apply. `retry_requires_revalidation` is set for backoff and retry.
- `route` (failover) returns FALLBACK only for HOLD_BILLING, BOUNDED_RETRY or HOLD_AUTH, with approved/compatible/allowed/within_budget all True, all four freshness flags True, and no non-provider hold. "Provider failover is an eligibility decision, never actual dispatch authority."
- Intake watchdog requirements (`preflight.check`):
  - `independentWatchdog`: service, failure domain distinct from every server, verified notification receipt and fresh `notificationVerifiedAt`.
  - `expectedServices ⊇ {core, data, media}`, `cadenceSeconds == 60`, `initialRegistrationRequired is True`.

**Incident freeze**
- v501 `incident_hold` is triggered by the named H0 QA with an evidence hash. It writes an OPEN incident, sets all scope APPROVED intents to HELD, and `_no_incident` then blocks approve, acquire, dispatch, receipt and egress.
- `incident_reset` requires both the named human and the named QA, and new evidence that differs from the opening hash. It returns `RESET_OFFLINE_NEW_APPROVAL_REQUIRED`.
- The self_heal lane freeze is described under Memory, quarantine, immune. DNA `hold_scope` revokes workers and expires leases.

**Ledger (`ledger.py`, RES06, R45-06)**
- Amounts are integer microcredits for balance and INR micropaisa for cost. `type(x) == int`, 0..2^63−1, no float.
- Entry kinds: `GRANT` (key `grant:<k>`, delta ≥1) and `SETTLE` (key `settle:v42:["brand","task"]`, delta ≤0).
- Reservations: PK `(client, brand, task)`, state OPEN, SETTLED or CANCELLED, with a `price_version`.
  - `reserve` is idempotent only for an identical `(brand, amount, version)`, and requires `balance − reserved ≥ amount`.
  - `settle` requires amount ≤ reserved ("outside reservation; extend with approval or hold") and is idempotent for an equal amount.
  - `cancel` of a SETTLED reservation is denied ("use audited adjustment").
- Usage: PK `(client, provider, provider_account, request_id, attempt_id, meter_line_id)`. Status ∈ {success, failed, retried, cancelled, unknown}.
  - `cost=None` is counted separately as `unknown_events` and is never treated as zero.
  - In v49, `meter` sets `valuation: unknown` with null quantity and amount ("unknown is not zero"). `reconciled` requires an `invoice` proof.
- **Quarantine audit:** any orphan, duplicate, malformed id, or mismatched settlement evidence, or `reserved ≤ balance` violated, raises "ledger quarantine … audited reconciliation required".
  - Trigger-maintained `ledger_scope_revision` per client limits re-audit to the affected tenant ("Known-tenant corruption stays confined"). Unassignable rows cause a global hold. A revision rollback causes quarantine.

**Idempotency and outbox**
- DNA task idempotency is keyed on `(scope, task_id)`, with a globally unique task_id.
- The DNA outbox `dna_outbox(state LOCAL_PENDING|LOCAL_ACK, UNIQUE(scope, task))` is "durable LOCAL records, not external dispatches".
- Delivery intents are `PRIMARY KEY(rk, intent)` (v47) or `id` (v49), and duplicates raise a Hold. Approvals are single-use.
- nexus `publication_intents UNIQUE(client, brand, property, account, destination, intent, digest)`.
- Guardian rule: ambiguous effects lead to reconcile and never to retry.

**Recovery semantics**
- Unknown is never resent. Partial results reconcile per part. Absence must be independently proven before a fresh intent. Dead letters are requeued only after independent review. Checkpoint resets require review.
- nexus brand epoch: triggers on grants, property_grants, publication_routes and memberships increment `brand_epochs`. A staged intent pinned to an older epoch fails: "authorization changed; fresh intent and independent review required" (R45-03).
- `execution_readiness` `stale_tasks`: "no automatic retry of an unknown side effect".
- RES03/RES07 require an "actual external durable anchor in production". Reference SQLite snapshots cannot detect an authentic older restore (self_heal docstring).

## Release gates & preflight

**T19 → T47 → T50 → T51 (RES04, D47-05, D47-19, `execution_readiness.plan`)**
- `GATE_STAGE`: T19, T47 and T50 are `staging`; T51 is `production`.
- Each gate takes exactly **one** signed evidence ref with a typed `gate_claim`:
  - T19 `staging_readiness {asset_hash, platform}`.
  - T47 `staging_gate {+ rollback_ref}`.
  - T50 `human_release_approval {+ approval_ref, approver_ref, spend_limit_ref, expires_at, decision}`.
  - T51 `canary_receipt {asset_hash, platform, rollback_ref, approval_ref, spend_limit_ref, receipt_ref, receipt_at}`.
  - In the V4.7 current-delivery mode every claim also carries `delivery_route_id, account_ref, format, intent_id, policy_version, config_generation`. These must equal the signed enabled route, and the canary may not change route.
- Evidence record fields: `task_id, stage, release_sha, tenant_id, brand_id, property_id, owner_ref, reviewer_ref, observed_at, status, artifact_path, sha256, signature`.
  - The signature is an HMAC-SHA256 key of ≥32 bytes. Owner ≠ reviewer, the reviewer must be on the allowlist, and the owner must be in `owners_by_task`.
  - Maximum age is 7 days (configurable 1–30). Status must be PASS, the artifact sha256 is re-verified under the root, and refs and digests cannot be reused across tasks.
- Chain checks:
  - T47 must equal T19 on {asset_hash, platform}. T50 must equal T47 on {+ rollback_ref}. T51 must equal T50 on {+ approval_ref, spend_limit_ref}.
  - T50: `decision == "GO"`, the approver must be in `human_approvers` and ≠ owner, `expires_at > observed_at`, and the approval may not outlive the spend limit.
  - T51: `receipt_at ≤ observed_at` and `T50.observed < receipt_at < T50.expires_at`. An expired unused T50 raises "unused pre-canary release approval expired".
  - Evidence must be newer than each prerequisite's evidence ("chronology").
  - In sandbox mode, gates are always HELD and cannot be VERIFIED. In the h0 phase gates are HELD with reason `RELEASE_GATE_NOT_IN_H0`.
  - Post-launch tasks (except T48) are held until T51 is verified. T48 verified requires `FULL_CERTIFICATION`.
- **v501 synthetic chain** (`release_v501`):
  - T19 is recorded by the named builder, T47 by the named QA, T50 by the named `release_human`. The `release_human` role cannot be combined with other roles, and the three principals are distinct.
  - Each gate binds the exact context, `h0_rev`, task and fence, and needs distinct evidence hashes in timestamp order.
  - Dispatch requires all three gates. A successful receipt logs `T51_SYNTHETIC_ONLY`; otherwise the result is `VERIFIED_HELD`.
- `canary_scope` (hardening_v48/v49):
  - Exactly one route with `{route, generation, mode, actions, policy, intent, asset_hash, entitlement}`. WhatsApp must be manual.
  - Route evidence `route_hash == digest(r)`, and `passed_ids ⊇ profile.required_capabilities ∪ required_test_ids`.
- **Scope applicability** (`release_scope.validate_applicability`):
  - Inventory sizes: 465 acceptances, 65 roles, 24 growth, 20 delivery, totalling 574 dispositions.
  - Each row is ENABLED_VERIFIED, DISABLED_VERIFIED or DEFERRED_VERIFIED, with a fresh independent reviewer ≠ owner and `definition_sha256` matching.
  - Disabled or deferred rows need `isolated: True` and an `approval_ref`. Rows marked `canary_core_gate` must be enabled. Pre-canary rows cannot be deferred.
  - Active-route required acceptances (`CA44-<cap>` + profile test IDs) must be ENABLED. Delivery rows are enabled exactly for active platforms and formats.
  - `enabled_features {website, whatsapp_channels, google_seo}` must equal what the routes imply. `auto_expansion_enabled` and `automatic_live_patches_enabled` must both be False.
  - FIRST_CANARY vs FULL_CERTIFICATION: full certification needs all 65 roles and no deferrals.

**H0 intake validation (`preflight`)**
- `check_h0`:
  - edition 4.6.0 or 4.7.0, `mode: private_intake`, `repository.url_ref`, `integration_owner_ref`, and a 40/64-hex `base_sha` that is not all zeros.
  - laneOwners `{infra_guardian, core_security_ledger, data_api, content_media, dashboard_client, independent_qa, release_approver}` and sublanes L02-A, L02-B, L02-C.
  - QA and release approver must be distinct from all makers and from each other.
  - `realPublishing`, `commercialCheckout` and `autoRecharge` are all `False`.
  - Placeholder strings (`tbd`, `todo`, `unknown`, `n/a`, …) are rejected.
- `discovery_status`:
  - `taskDiscovery` edition and base_sha must match. It needs env-lock, capacity and independent-reviewer refs, with the reviewer equal to `independent_qa`, and a `reviewed_at` within 7 days.
  - Rows must be exactly the registry task set. Each row's state is `READY_IMPLEMENTATION`, `REUSE_VERIFIED` or `HELD`, and launch-required tasks cannot be HELD.
  - `owner_ref` must equal the lane or sublane owner (L00 → integration_owner_ref, L01 → infra_guardian, L02 → sublane, … L06 → independent_qa).
  - Each row needs a relative `cwd`, a task-specific `argv` (all identical rows count as one), a distinct `artifact_ref` and `estimate_minutes` in (0, 43200].
  - The critical-path lower bound over launch-required tasks must be ≤ 72×60 min, otherwise `critical_path_exceeds_72h`.
- `check` (final):
  - Exactly three servers: SV01 ≥(4 CPU, 12 GB, 250 GB), SV02 ≥(8, 32, 1000), SV03 ≥(16, 64, 1000), each with unique endpoint and backup refs and a failure domain different from the watchdog's.
  - Clients, brands and properties must be unique. The registry needs `digitalAssetRegistry`, `rateVersions` (ISO currency) and `approvedSpendLimits`; each spend limit is unique per scope and rate and carries `max_microcredits`.
  - `providerResources` READY requires API (vault ref, scope refs ⊆ api_scope, `scope_capability_evidence_ref`) or manual (method ref) access, quota, history and metrics coverage, a matching rate provider and a matching spend limit. At least one resource with read+publish must exist.
  - `resilienceEvidence` needs 13 refs plus the `l02_sublanes`, with `auto_expansion_enabled = automatic_live_patches_enabled = False`.
  - V4.7 adds `account_ref` per READY resource and `scopeApplicability {manifest_ref, reviewer_ref == independent_qa, signed_manifest_sha256, fresh verified_at}`.
- `validate_live_intake` (execution_readiness): the approver set must be exactly `{release_approver}`, and `independent_qa` must be among the reviewers. The canary scope needs an eligible READY read+publish resource and a matching spend limit.

**`validate_h0_schedule`** (preflight_v48)
- Loads `execution.json`, which is the V4.7 file, not `executionV501.json`.
- Runs `discovery_status`, and any error raises "H0 task discovery held: …".
- Requires integer `estimate_minutes`. Builds the launch-required DAG with `owner_ref` assignments, then runs `hardening_v48.feasible_schedule`: a deterministic resource-constrained list schedule with a deadline of 4320 min where each owner's availability is a contiguous shift from minute 0.
- Returns `{dag_lower_bound, resource_slots, state: 'H0_SCHEDULE_REFERENCE_ONLY'}`.
- `verify_role_triggers` checks that `roleTriggersV48.json` equals the 504 buildTicket pairs, each with `production_state == 'PENDING_PRIVATE'`.

**Query acceptance validation** (`query_acceptance_v501`)
- `validate_h0`:
  - HMAC-signed, `kind: QUERY_H0_ASSIGNMENTS`, `version: 5.0.1`, `source: PRIVATE_ACTUAL`.
  - Scope `{tenant_id, brand_id, property_id, account_id, route_id, generation, policy_revision}` and the `release_sha` must match. `observed_at` must be within 7 days, and `expires_at` must be in the future and ≤ observed + 7 days.
  - `task_assignments` must cover every executionV501 task with `lane == v501Overlay.effectiveLane`, owner ≠ reviewer, and the named human in neither role.
  - `leaf_commands` must cover every leaf of the 53-leaf `TEAM_QUERY_TREE_V501`. Disposition is PASS, or ISOLATED with a rationale only for post-launch leaves.
- `validate_query_evidence`:
  - Phases are `BEFORE_T47 ⊂ BEFORE_T50 ⊂ BEFORE_T51 ⊂ CANARY_COMPLETE ⊂ FULL`.
  - The manifest must be signed, bind the `h0_sha256`, and contain rows exactly equal to the phase set. Each row's identity, argv and cwd must equal the H0 entries. Rows must fall within the H0 observed time and the manifest time.
  - Each row needs distinct artifact paths and digests for maker and reviewer. Symlinks are denied.
  - Result: `…_VERIFIED_NOT_AUTHORIZED`, `production_authorized: False`. The 574 inherited applicability requirements are tracked separately.

## Mapping to tasks

Explicit T-IDs come from `deliveryV47.json`. Rows marked *(inferred)* are mapped by task name from `executionV501.json` titles and are not stated in the source.

| mechanism | T-IDs | basis |
|---|---|---|
| Content passport D47-01 | T04, T08, T12 | explicit |
| 7 QA gates D47-02 | T08, T12, T14 | explicit |
| Media inspection D47-03 | T08, T12 | explicit |
| Route generation / single writer D47-04 | T05, T15, T16, T19 | explicit |
| Approval/intent binding D47-05 | T08, T14, T19, T47, T50, T51 | explicit |
| Durable delivery state / reconciliation D47-06 | T08, T11, T14, T19, T51 | explicit |
| Recall / correction D47-07 | T08, T12, T14, T19 | explicit |
| YouTube D47-08 / D47-09 / D47-10 | T07, T08, T12, T19 (D47-09 has no T07) | explicit |
| WhatsApp D47-11 | T07, T08, T15, T16, T19 | explicit |
| WhatsApp discovery loop D47-12 | T07, T08, T19, T44 | explicit |
| Website / SEO D47-13 / D47-14 | T08, T12, T19, T26 (+T07 for D47-14) | explicit |
| X / Telegram / IG / FB D47-15..D47-18 | T07, T08, T12, T19 | explicit |
| Route release binding D47-19 | T14, T16, T19, T47, T50, T51 | explicit |
| Performance/cost trace D47-20 | T33, T44, T45, T51 | explicit |
| Agent DNA scope, admission, lease/fence, checkpoint, outbox | T03, T05, T06, T09, T10 | *(inferred)* |
| Memory and quarantine | T05, T42 | *(inferred)* |
| Worker scale (DNA05) | T09 | *(inferred)*; post-staging only |
| Self-heal / immune | T11, T18 (post-launch) | *(inferred)* |
| Guardian `classify` / `runway` / `heartbeat` / `route` / `expiry` | T20 / T21 / T22 / T23 / T25 and T27 | *(inferred)* |
| Watchdog and incident fanout | T22, T24 | *(inferred)* |
| Ledger usage, rate, wallet, reservation, settlement | T29, T30, T35, T36 (L02-B metering, L02-C credits per RES05) | *(inferred)* |
| Meter invoice reconciliation | T33 | *(inferred)* |
| Metric visibility / commercial privacy | T37, T44, T45 | *(inferred)* |
| Tenant isolation / account ownership | T42 | *(inferred)* |
| Manual takeover / handback | T15 | *(inferred)* |
| Preflight H0 / discovery / `validate_h0_schedule` | T00, T49 | *(inferred)* |
| `execution_readiness` gates | T19, T47, T50, T51; T48 FULL_CERTIFICATION | explicit by gate ID |
| Query acceptance phases | T47, T50, T51 boundaries | explicit |
| Role IDs | A03 owns D47-01/04 and DNA04; A29 owns D47-06/08/11/15/16; A41 owns D47-05 and IMM04/07; A44 owns D47-02/19; A45 owns DNA01/07 and IMM05; A48 owns DNA02/06 and IMM06 | explicit |

## Reference-only shortcuts the real implementation must NOT copy

- **SQLite everywhere** (WAL, `BEGIN IMMEDIATE`, `threading.RLock`, single file, `check_same_thread=False`). AGENTS.md requires PostgreSQL 16 with forced RLS, Alembic migrations and distributed claims (DNA07).
- **In-process caches and state:** DNA `_history_cache` (32 entries, process-local), ledger `_validated`/`_costs`/`_stamp` caches, and SQLite `data_version` fingerprints. These are only valid in a single process.
- **Scheduling, leasing and outbox:** in-DB polling leases, `reconcile_draining`/`reconcile_stale` called manually, and the outbox `LOCAL_PENDING/LOCAL_ACK`. AGENTS.md makes Temporal the sole durable scheduler. Leases, fences and outbox semantics must be re-expressed as Temporal workflows and activities with DB fencing, not copied as tables polled by workers.
- **Credentials and signatures:**
  - Owner, worker and reviewer tokens are SHA-256 hashes in the same DB, and a single owner token is the control plane.
  - Evidence "signatures" are shared-key HMAC, and self_heal derives HMAC keys from the role secrets.
  - These docstrings say outright that they are "not signatures against a database administrator". Production needs authenticated service identities, a vault, and asymmetric or independent issuers.
- **Synthetic labels and mock publishing:** `MOCK-` receipts, `VERIFIED_SYNTHETIC_ONLY`, `*_OFFLINE`, `*_SYNTHETIC_ONLY`. `nexus.Engine.mock_publish` and `legacy_fixture_only` mode, plus `growth_v46.py`, are "historical regressions, not live gateways".
- **Fixtures and fixed lists:**
  - `seed()` fixtures (`demo-client`, `a`/`b`).
  - Hard-coded W06/W12 predecessor role chains in `nexus._verify_chain`.
  - The fixed `CLIENT_METRICS`, the one-hour metric freshness rule, and `METRIC_FRESHNESS_SECONDS`.
  - Fixed guardian code lists. These are not provider-specific policy.
- **Media and egress:**
  - `subprocess` `ffprobe` on local paths and the artifact root on the local filesystem. Production needs isolated media workers and storage CAS.
  - `blobs` table storing raw bytes in the DB.
  - `validate_egress_chain` validates a *transcript* and does no DNS or connection enforcement. Real egress must enforce DNS pinning and redirects in transport.
- **Scope shape:** scope is a 3-tuple `(tenant, brand, property)` in v49 and a 5-key dict with `client` in DNA. The K01 envelope (tenant_id, property_id, task_id, correlation_id, idempotency_key …) is **not** implemented in these files.
- **Self-heal:** patches are policy-field toggles on 12 built-in scenarios. There is no source patching, and no Digital Twin infrastructure exists.
- **`feasible_schedule`** assumes contiguous availability from minute 0. The docstring defers real calendars to a private scheduler.
- **Scripts that execute or write:**
  - `verify_*.sh` and `run_sandbox.sh` `cd` into `runtime/` and execute. Per CLAUDE.md, never run them inside the reference.
  - `sync_prompts.py` without `--check` **overwrites** the spec, registry and prompt files in the reference root.

## Conflicts / ambiguities

1. **"T0xx" test IDs vs T-task IDs.** Native profiles use `required_test_ids` such as `T017`, `T041`–`T045` and `T051`. These are acceptance tests from the 280 test inventory. They are not execution tasks T00–T51, but `T051` vs `T51` is easy to confuse. release_scope treats them as acceptance ids alongside `CA44-Cxxx`.
2. **Capability ID prefix mismatch.** `hardening_v48/v49.canary_scope` checks `passed_ids ⊇ required_capabilities` using raw `C018`, while `release_scope` requires `CA44-C018`. The two validators expect different ID forms.
3. **Three delivery state vocabularies:** the §5 narrative (APPROVED_EXACT, PUBLISHED_UNVERIFIED, DEFINITIVE_ABSENT, REJECTED, EXPIRED), v47 (PREPARED, ABSENT_VERIFIED, VERIFIED_BUT_HELD_CONFIG_CHANGE) and v49 (APPROVED, HELD, ABSENT, WITHDRAWN, VERIFIED_HELD). A canonical enum must be chosen. The OpenAPI v501 contract is outside this batch.
4. **Duplicate fingerprint source:** v47 takes a caller-supplied `fingerprint`; v49 derives it from artifacts ("not caller's asset identifier"). The real implementation should follow v49.
5. **v47 WhatsApp configure is internally redundant.** Line 151 permits non-manual modes with an `entitlement_ref`, then line 154 restricts to off/manual. The effective rule is manual-only everywhere, but D47-11 and §4 allow a future "independently verified authorized Channels connector", and the mechanism for that is unspecified.
6. **Account-exclusivity strength differs:** v47 enforces it per (tenant, brand, property, platform, account); v49 adds a global `accounts` table that binds one physical account to one scope. AGENTS.md "One publisher per physical account" matches v49 and v501 (fenced lease holder).
7. **`validate_h0_schedule` reads `execution.json` (V4.7)**, not `executionV501.json`, although V5.0.1 is current. `query_acceptance_v501` uses V501. The task IDs are unchanged (verify_release_v501 asserts the ID lists are equal), but owner and lane overlays (`v501Overlay.effectiveLane`) can diverge.
8. **T50 is GATE_STAGE `staging`** in execution_readiness although it is the human GO. T51 is `production`. The prompt text says "T50 human approval only". Evidence for T50 must be a staging-stage signed record.
9. **DNA02 version list vs code.** DNA02 lists role, prompt, workflow, policy, model, tool, permission and memory schema. The code adds `manifest`, uses `acl` for permission and `tools` for tool (9 keys). The model is pinned per scope, not per task.
10. **Guardian `expiry`** assigns P0 to both ≤1 and ≤3 days (redundant branches). Thresholds are fixed, not policy-driven.
11. **Retention, deletion and K01 are absent.** DNA06 requires retention, deletion and rights-revocation snapshot invalidation, but no reference code implements deletion (memory is append-only with immutability triggers). The K01 event envelope is not present in any batch file.
12. **"72h" is conditional.** preflight errors when the critical path is above 72 h, `feasible_schedule` defaults to a 4320 min deadline, and RES05 says "72h target conditional". CONTENT_DELIVERY says "conditional 72-hour target only". AGENTS.md: no deadline overrides gates.
13. **Inventory counts.** CONTENT_DELIVERY §7 gives "465 original/capability acceptance + 65 role + 24 growth + 20 delivery = 574", so the 574 includes the 65 role rows. In `release_scope`, the role rows are separate DNA03 identity/memory proofs. query_acceptance cites "574 applicability requirements" separately from the 53 query leaves. Do not double-count roles.
14. **verify_integrity hard-codes V4.7 invariants**, for example every task `command == 'sh runtime/verify_all.sh'`, while V4.9+ manifests require `sh runtime/verify_v49.sh` and later commands. The verification chain composes these scripts, so they must be run in a copy and never inside the reference.
