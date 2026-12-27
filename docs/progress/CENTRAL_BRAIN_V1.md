# Central Brain V1 — sandbox implementation notes

Status: **sandbox prototype, pre-T00** (ADR-0021). This is not task completion and not gate evidence. Every
formal task stays `NOT_STARTED` in `docs/h0/TASK_ALLOCATION.csv` until T00 is signed. All tests below were
run by an AI agent; an independent human reviewer is still required.

Commits on `integration/monorepo-sandbox` (local only; nothing pushed, B-02): `1eaa397` core · `f8238a1`
API + Content Studio · `08ccb10` T22 watchdog foundation + cancel fix · `c2d11f6` brand-memory repeat check ·
W09 YouTube Shorts (2026-12-19, see §W09 below). Day 2 (branch `development/dec19-workflows`): W10, W26, W20 and
W08 long-form YouTube and W04 manual data fallback (see the sections below).

## What it does

An objective such as *"Create educational WhatsApp content explaining basic risk management in forex
trading"* goes through these steps:

1. **Intent** (`agents/central_brain/intent.py`). Input is sanitized and HTML, zero-width and control
   characters are stripped. Instruction-like text is kept as data and flagged. Classification uses
   deterministic rules (`deterministic_rules_v1`, `llm_reasoning: false`): finance terms → REGULATED;
   signals/guarantees/promotions → PROHIBITED (denied before any step).
2. **Context** (`context.py`). Scope is checked first. Then items are assembled, each with source, trust
   and status: tenant, brand, property, channel, brand guidelines, audience, topic knowledge, content
   history, constraints and capabilities. Items the system does not have are marked **MISSING**
   (audience, market research) and never invented. Untrusted retrieved text is quarantined.
3. **Plan and route** (`planner.py`). Rules select spec workflow **W12** (educational + WhatsApp) or
   **W09** (educational + YouTube → vertical Short; see §W09) or **W08** (educational + YouTube with format
   `long_video` → chaptered long-form package; see §W08).
   Receivers come from the workflow steps plus role mapping, never from a model (ADR-0005). Each step
   carries an explanation and rejected candidates. Publishing (A29) is `BLOCKED_BY_POLICY` and community
   (A32) is `NOT_REACHED`. Approval level: `L4_qualified_human` for regulated content (ADR-0020).
   `validate_plan` checks cycles, bounds, tools, mock-only spend, the registry hash and the plan digest.
4. **Execute** (`engine.py`, `skills.py`). One shared engine runs the executable pairs
   A14/C018 → A15/C096 → A28/C036 → A43/C034. For each step it authorizes the step, checks the tool
   allowlist and validates the input. It reserves spend through the zero-spend gateway (idempotent per
   step), runs the handler (LangGraph only inside A15), revalidates the output and adds a synthetic
   evidence receipt and a handoff.
5. **Finalize** (`service.py`). The adapted text must match the reviewed hash. The approval is created
   with the creator ≠ reviewer rule. The draft is stored as **quarantined** content history, and a
   near-duplicate of prior brand content becomes an advisory finding. The execution stops at
   `AWAITING_APPROVAL`. Nothing is ever approved or published automatically.
6. **Durability** (`workflows/central_brain.py`). `CentralBrainWorkflow` on Temporal (the sole durable
   authority) gives per-step retry policies, timeouts and cancellation. The PostgreSQL projection
   (`brain_executions`, append-only `brain_execution_events`, HMAC-chained audit) is the queryable view
   (ADR-0026).
7. **Human decision** feeds brand memory as feedback that supersedes the content item.

## Honest agent status (registry snapshot `prompt_registry/data/registry_snapshot.json`)

| Level | Count | Meaning |
|---|---|---|
| Registered (spec) | 65 roles · 185 capabilities · 34 workflows · 504 mappings | loaded from the pinned RC3 tree; structural fields only |
| Implemented | 22 roles / 31 capabilities | W12: A14 C018, A15 C096, A28 C036, A43 C034 · W09: A15 C021, A18 C022, A19 C051, A21 C031, A20 C056, A28 C027, A22 C039 · W05: A10 C011, A12 C016, A13 C017, A04 O04, A03 O03 · W14: A27 O27, A42 C037, A29 C040 (**prepare-only**) · W10: A18 C023, A15 C026, A20 C024, A22 C033 + W10 variants of A28 C036 and A43 C034 · W26: A42 C046, A41 O41, A46 O46, A48 C035 + W26 variants of A43 C034 and A29 C040 (**prepare-only**) · W20: W20 variants of A48 C035, A46 O46, A03 O03 (no new pair) · W08: A15 C058, A19 C052 + W08 variants of A18 C022, A21 C031, A20 C056, A28 C027, A22 C039 · W04: A09 C047, A38 C048 + W04 variants of A42 C046, A48 C035 |
| Tested | 22 / 31 | unit tests per pair (every per-workflow variant declares its own tests); W10, W26, W20, W08 and W04 DB/Temporal-backed tests are written but have **not run yet** (Docker unavailable on this host since 2026-12-19) |
| Executable | 22 / 31 | also authorized by `SANDBOX_EXECUTION_POLICY`; each pair only in the workflow its implementation declares |

A29 (publisher) is executable **only** for W14 step 3 and W26 step 5 (`C040`, tool `idempotency store`; prepare, hold and
cancel only). The W14 publish step stays `BLOCKED_BY_POLICY` and `validate_plan` rejects any other A29 step. The other 45 roles are
`REGISTERED` and cannot run: the engine denies them (`registry.not_implemented`).
No empty stubs were created to inflate the count.

## W09 YouTube Shorts (2026-12-19)

`agents/central_brain/skills_video.py`, 7 deterministic handlers in the spec's W09 order. They produce
**specifications and manifests, not media**. No video, speech or image is rendered, synthesized or
fetched, because no such adapter is authorized. Every artifact is hashed and marked
`synthetic` / `rendered: false`.

| Step | Pair | Output | Checks (failing → HELD) |
|---|---|---|---|
| 1 | A15 C021 Script narrative | hook, one beat per approved knowledge point, closing, finance disclosure; timed by narration *and* caption reading pace | fits duration, every beat sourced, not bait |
| 2 | A18 C022 Storyboard | shot per beat, on-screen text boxes inside the safe area of `sandbox.youtube_shorts.v1` | safe zone, contiguous timeline, destination-specific profile |
| 3 | A19 C051 Shorts cut | render **manifest** (`MANIFEST_ONLY`, mock render queue) | duration, aspect, codec profile, pacing |
| 4 | A21 C031 Caption QA | timed cues + SRT | ≤ 42 chars/line, ≤ 2 lines, ≤ 17 chars/s, no overlap |
| 5 | A20 C056 Cover variants | 3 controlled headline variants, spec of the selected one | no clipped text, no bait/misleading wording |
| 6 | A28 C027 Metadata | publish **candidate**: title, description, ≤ 3 hashtags taken from the topic, hashes of all 4 assets in the payload | length, relevance, disclosure, no links, assets complete |
| 7 | A22 C039 Creative QA | claim ledger + content policy on the narrative; any upstream failed check is a CRITICAL defect | defects → BLOCKED; else HOLD_FOR_HUMAN_APPROVAL of the exact payload hash |

Planner: 7 steps × 3 attempts × 20 s would exceed the 300 s cap. The planner now shrinks per-step
timeouts to fit (14 s here) and never raises the total; below 5 s it HOLDs (`PLAN_BUDGET`). Routing and
`authorize_step` now also require the implementation to be **declared for the workflow**. Tests caught
this: before the fix, W12 borrowed the W09-only C027. The profile and caption rules are sandbox
configuration, not platform facts. Check them against the platform's published rules before any real
render. Studio: choose a YouTube channel plus the Central Brain engine. The result shows the
short-video package and the SRT.

## W04 permitted manual data fallback (2026-12-19, day 2; backend + API, console page pending)

`agents/central_brain/skills_evidence.py`, `evidence_pipeline.py`, API `/sandbox/v1/evidence` (`GET /definitions`,
`POST /manual`, `GET /snapshots`). The sandbox has no analytics connector, so a person files manual observations for one
authorized channel. Sources: the W04 step gates and the BUILD-C046 / C047 / C048 entries of the RC3 tree.

| Step | Pair | Output | Rules |
|---|---|---|---|
| 1 | A42 C046 (W04 variant) | manual research instruction or block | method must be in the sandbox method registry; scraping and "API export" blocked; independent source held for a human; policy-disabled platform / off-scope channel blocked; collection, AI use and retention authorized separately; restricted data never AI-eligible and not transformed |
| 2 | A09 C047 (new) | validated manual evidence | every value labelled MANUAL with method, collector role and read time; outside window, read before the window ended, future, non-whole counts, ratios > 1, unauthorized fields rejected; older than 7 days → refresh ticket; differing values for one metric/window → conflict ticket; empty value stays null |
| 3 | A38 C048 (new) | coverage update | one row per defined metric; only an accepted whole-window reading covers it; otherwise MISSING with `value: null` (never zero); people counts never summed; no cross-platform comparability |
| 4 | A48 C035 (W04 variant) | source snapshot → `HOLD_FOR_HUMAN_APPROVAL` | hash chain permission → evidence → coverage; AI index eligibility recorded, nothing written to brand memory |

Finalize writes one PENDING approval (author = the filer, so `SELF_APPROVAL` applies). No migration: the snapshot lives in
the execution result. Limits: metric definitions and methods are sandbox configuration to verify against each platform;
retention expiry is recorded, not enforced by a job; an approved snapshot is not yet consumed by any analytics workflow;
the console page is not built; `test_evidence_api.py` is written but **not run** (Docker down).

## W08 long-form YouTube video (2026-12-19, day 2; specifications only)

`agents/central_brain/skills_longform.py`. An educational YouTube objective with format `long_video` (Studio "Long-form
video (W08 spec)", calendar entry format `long_video`) routes to **W08** instead of W09. Same seven roles as W09; two
capabilities are new, five are W08 variants of the W09 handlers with long-form inputs. Nothing is rendered, voiced,
uploaded or published; every media output is a manifest marked `synthetic`.

| Step | Pair | Output | Checks |
|---|---|---|---|
| 1 | A15 C058 Chapters and timestamps (new) | script with timing, chapters and claims: introduction, one chapter per approved knowledge point, recap (+ finance disclosure) | ≥ 61 s (longer than the Shorts maximum), ≤ 1800 s, ≥ 3 chapters, first at 0:00, each ≥ 10 s, every beat grounded |
| 2 | A18 C022 (W08 variant) | storyboard on the 16:9 profile (1920×1080 safe area) | the vertical Shorts profile is refused, and W09 refuses the 16:9 one |
| 3 | A19 C052 Long-form video (new) | versioned render manifest with chapter markers | duration, 16:9 aspect, codec, segment pacing, markers inside the timeline; a correction is a new version with a new hash |
| 4 | A21 C031 (W08 variant) | captions bundle (SRT; no voice) | reading rate, line length, minimum cue time |
| 5 | A20 C056 (W08 variant) | thumbnail candidates on a 1280×720 profile | clipping, misleading signals |
| 6 | A28 C027 (W08 variant) | YouTube-ready package with a `Chapters:` list in the description | `chapters_ok`: ≥ 3 lines, first `0:00`, `m:ss` / `h:mm:ss` format |
| 7 | A22 C039 (W08 variant) | QA report → `HOLD_FOR_HUMAN_APPROVAL` (never automatic) | chapter timestamp lines are navigation metadata, not claims; brand-policy findings apply (W26) |

Chapters shorter than the minimum are merged into a neighbour and the surviving title names both parts (for
example "Introduction: Risk per trade", "Position sizing and recap"), so no point disappears from the list; the
merged names are reported. Too much material: the last points are dropped. Too little: step 1 **holds** ("add fuller
approved knowledge or plan a W09 Short; nothing is invented"). With the 5-item synthetic seed pack this is the honest
outcome; a brand with fuller approved knowledge reaches the approval queue. Context retrieval takes up to 10 knowledge
items for `long_video` (6 otherwise). Shared fix found while building W08: `caption_qa` now gives each cue of a split
beat the minimum cue time before sharing the rest by length (a short trailing cue could be flashed under 1 s; W09's short
beats never triggered it).

## W10 static images and carousels (2026-12-19, day 2; specifications only)

`agents/central_brain/skills_creative.py`, 6 deterministic handlers in the spec's W10 order ("Static creative,
carousel and billboard workflow"). Selected when an educational request on an authorized WhatsApp or YouTube
channel asks for the format `static_post` or `carousel` (Studio, or a calendar entry with that format). They
produce **specifications, not images**: nothing is rendered, generated, fetched or exported, and the image
prompts are *prepared* for a later approved tool, never executed (`PREPARED_NOT_EXECUTED`, `adapter: null`).

| Step | Pair | Output | Checks (failing → HELD) |
|---|---|---|---|
| 1 | A18 C023 Visual identity | concept brief: palette + typeface from the brand style registry (guidelines; missing roles use a sandbox neutral palette marked *not brand-approved*), imagery allowed/prohibited, visual hierarchy, slide plan (one slide per approved knowledge point; never padded), Think Tank not invoked (single asset) | destination profile, slide count, knowledge present, no bait/signal/promise concept |
| 2 | A15 C026 Captions and descriptions | copy deck: per-slide headline/body/footer with source IDs, alt text, caption message; point text verbatim (never shortened: no factual substitution; over-long points dropped and reported) | lengths, every point sourced, disclosure on caption + last image, no CTA/links, alt text |
| 3 | A20 C024 Graphic and illustration | two design versions (light / brand colour), WCAG contrast per version, the best one selected; per-slide layout boxes, fonts, colours; asset specs (file name, size, colour space, rights record); prepared image prompts with negative prompts | aspect, safe zone, no overlap, text fits (estimated lines), mobile legibility, contrast, prompt screening, rights recorded |
| 4 | A22 C033 Accessibility review | QA record with **layout wireframe previews** (from the spec, not renders); independent recomputation of contrast/legibility/fit | contrast ≥ 4.5 (≥ 3 large), ≥ 12 px on a 360 px display, alt text, reading order 1/N…N/N, no CTA/link, no text in illustrations, disclosure visible |
| 5 | A28 C036 (W10 variant) | ready package: caption + creative manifest with every asset spec hash in one payload (the approval covers this exact hash); field availability per placement (e.g. alt text `NOT_ASSUMED` on WhatsApp, native carousel `NOT_ASSUMED`) | caption length, disclaimer, assets complete, QA passed, fields recorded |
| 6 | A43 C034 (W10 variant) | exact-version claims + rights review: claim ledger over caption and every image's text, content policy, per-asset rights (font licence, third-party media), prompt rights risk (likeness/logo/style imitation → BLOCK), AI-image disclosure note | defects → BLOCKED; else HOLD_FOR_HUMAN_APPROVAL of the payload hash |

Registry change: one (role, capability) pair may now have **one implementation per workflow** (`CentralRegistry.variants`,
`implementation(role, cap, workflow)`, `declared_workflows`). A28 C036 and A43 C034 are the only pairs W10 can use for
steps 5–6 (C027 is W09's, C030 is audio clearance), and their W12 inputs differ. Duplicates per workflow are refused, and
every variant of an authorized pair must declare tests. Routing, `authorize_step`, the engine and the planner resolve the
variant for the plan's workflow.

Profiles (`CREATIVE_PROFILES`: WhatsApp static / image sequence, YouTube community image / multi-image) and the legibility
thresholds are sandbox configuration, not platform facts; verify them against the platforms' published rules before any
real export. Calendar: `POST /calendar/entries` accepts an optional `format` (`text_post`/`short_video`/`static_post`/
`carousel`; refused with 422 `FORMAT_UNSUPPORTED` when the platform does not offer it); creative entries report
`workflow_id: W10`, draft through W10, then go through the same human approval and W14 preparation. Seed: `./dev.sh sandbox
init` adds a synthetic "Visual style" guideline for `brand-synthetic-a` (sandbox colours, Inter under SIL OFL; not a real
brand system). Console: Studio formats "Static image post" / "Carousel" (Central Brain engine), a creative-package panel
with wireframe previews (Studio and Approvals), and "Add an entry" with a format selector on the Content Calendar page.

## W26 compliance, policy and rights changes (2026-12-19, day 2)

`agents/central_brain/skills_policy.py` (6 handlers, the spec's W26 order), `policy_pipeline.py` (context, inputs,
finalize, approval hook), `core/policy.py` (store), migration `0005_policy_changes`, API `/sandbox/v1/policy`, console
page **Policy & Rights**. A structured request (`policy_change`, platform/channel `policy`) records a platform rule, licence
expiry, jurisdiction note or manual-review outcome as a new **append-only, hashed policy version** per brand, and takes
what it invalidates out of the production path. Policy only gets stricter here.

| Step | Pair | Output | Gate (spec) |
|---|---|---|---|
| 1 | A42 C046 Source permission registry | change impact record: merged rule set, version, parent hash → policy hash, receipt | no invented entitlement: `platform_enabled` → HELD; unknown rule (`other`) → HELD; instruction-like rule text → HELD; no new rule → HELD |
| 2 | A43 C034 (W26 variant) | asset impact list over every PENDING/GO approval (exact approved text, sources, font licences) and the brand's knowledge: REVOKE / HOLD entry / CANCEL schedule / RETRACT memory / FLAG (not evaluable) | revoke stale approvals; IDs and hashes only, no content copied |
| 3 | A41 O41 | versioned disposition `RESTRICT_NOW_HUMAN_CONFIRMS`; mandatory veto | `override_veto` is refused and recorded (Growth/CEO cannot override) |
| 4 | A46 O46 | scoped access change: grants removed for disabled platforms; `added` is empty by model | restricted data not leaked; no secret resolved; a live channel → refused |
| 5 | A29 C040 (W26 variant, prepare-only) | updated queue: approvals to revoke (with exact hashes), entries to hold, schedules to cancel; `NOT_PUBLISHED`, never submitted | exact asset and policy versions |
| 6 | A48 C035 Asset naming and versioning | lineage (parent → version, queue hash) + retractions; HOLD_FOR_HUMAN_APPROVAL | outdated guidance is not returned as current |

Finalize (deterministic): one transaction under a per-brand lock writes the version (refused with `POLICY_CONFLICT` if the
policy changed since the run started), revokes the approvals that are still PENDING/GO **with the same hash** (`approvals.decision
= REVOKED`, who/why/when/which policy), records each impact (`policy_impacts`) and an audit row; then the linked prepared
schedules are cancelled, the linked calendar entries go to `REJECTED` (redraft possible), knowledge items whose source licence
expired get an appended `retracted` version (never retrieved again), and one PENDING approval asks a human to confirm the
version. Reject = append the parent's rules as a new version (revoked approvals stay revoked). A replay after a crash finds the
version already written and only completes what is missing.

Enforcement everywhere else: every execution's context carries `brand_policy` (current rules); the planner refuses a
policy-disabled platform (`PLATFORM_DISABLED_BY_POLICY`) for every workflow except W26; the W12 A43, W09 A22 and W10 A43 reviews
add `brand_policy.*` BLOCK findings (prohibited phrase, missing required disclosure, stricter character limit, expired source or
font licence); a REVOKED approval cannot be decided (409 `APPROVAL_REVOKED`) and fails W14 preflight; the requester cannot
confirm its own policy change (409 `SELF_APPROVAL`).

## W20 memory retrieval and context handoff + T03 alignment (2026-12-19, day 2)

`agents/central_brain/skills_handoff.py` (W20 variants of three already-executable pairs; one handler serves both steps
of a role, selected by `stage`), `handoff_pipeline.py` (context, inputs by step id, finalize, approval hook),
`agents/handoff/repository.py` (T03 durable task records), migration `0006_context_handoffs`, API `/sandbox/v1/context`,
console page **Context Handoffs**. A structured request (`context_handoff`, platform/channel `context`) hands one subject
(a calendar entry or an earlier execution of the same brand) to a receiving workflow (W12, W09, W10 or W14). Requirements
addressed (sandbox evidence only, not closure): R09-01, R09-02, R09-05 (A48), R02-07 (A46), W20 gates, T03 deliverable
items (receiver from the registry, explicit capability, five-part scope, globally unique task ID, duplicate/stale/unknown
receiver fail safely).

| Step | Pair | Output | Gate (spec) |
|---|---|---|---|
| 1 | A48 C035 (W20 variant, `passport`) | Context Passport: task/role/workflow/version IDs, purpose, scope (niche `null`), subject, approved **sources** (references: item, version, hash, source_ref), labelled **hypotheses** (drafts, reviewer notes), prior **decisions**, policy version, gates, expected output, next owner, due date, exclusions with reasons, conflict tickets | other brand, retracted, superseded, secret-like and restricted items excluded; missing subject → HOLD (R09-02); essentials kept within the 24-item limit, else HOLD (R09-05) |
| 2 | A46 O46 (W20 variant) | authorized envelope: allowed refs (fact / hypothesis, not binding / binding decision), denied refs, the receiver's own registry tools; `added_grants` empty by model | deny by default; receiver ≠ registry owner or no exact mapping → refused (escalate to A03); revoked subject approval → blocked (R02-07); policy-disabled platform → refused |
| 3 | A03 O03 (W20 variant, `task_record`) | durable task record: opaque task ID, five-part scope, target step, explicit capability, originating owner, passport/envelope hashes, context/registry/policy versions, checkpoints, lineage; `depends_on_transcript = false` | not from chat transcript or transient context |
| 4 | A03 O03 (W20 variant, `receipt`) | handoff receipt with 10 checks and a SHA-256 seal (**not** a cryptographic signature: the sandbox holds no signing key) | stale or missing context → HELD and routed back to the originating owner |
| 5 | A48 C035 (W20 variant, `feedback`) | memory feedback record: facts vs hypotheses, accepted vs rejected vs pending decisions, conflict tickets; `overwrites` and `promotions` empty by model; HOLD_FOR_HUMAN_APPROVAL | approved decisions never overwritten silently |

Finalize (deterministic): checks the hash chain across the five outputs, then re-reads the brand policy, the subject (calendar
version), its decisions and every passport source; anything changed since the passport → HELD `STALE_CONTEXT`, routed back to
the originating owner. Otherwise it writes one `context_handoffs` row (task ID = primary key, so one ID can never exist in two
scopes: a collision with a row the caller cannot see is held as `TASK_ID_COLLISION`) plus an HMAC-chained audit row, and one
PENDING approval (author = requester, so `SELF_APPROVAL` applies). GO → `ACCEPTED`, reject → `REJECTED`; a trigger refuses every
other update, a second decision, deletes and TRUNCATE.

T03 in the shared engine: `validate_plan` (run before execution and again by every step activity) now refuses a plan whose step
role is not the registry owner of that workflow step ("unknown receiver … escalate to the Orchestration Agent (A03)") or whose
(role, capability, workflow) is not an exact mapping. Receivers come only from the registry, never from agent output.

## W05 portfolio + content calendar + W14 scheduling preparation (2026-12-19)

Integrated pipeline: brand context → **W05** opportunity scoring and ideation → one human approval of the
portfolio → calendar entries `PLANNED` → **W12** (WhatsApp) or **W09** (YouTube) draft grounded in the
entry's knowledge → human approval → **W14** scheduling preparation → `PREPARED` (never published).

| W05 step | Pair | What it does |
|---|---|---|
| 1 | A10 C011 | candidates from approved brand knowledge + caller research inputs (untrusted, sanitized; instruction-like inputs quarantined; research older than 30 days or dated in the future excluded). Excludes signal/promise wording, topics already active on the calendar, topics without knowledge support and near-duplicates of past content (Jaccard ≥ 0.8). Score = audience 0.25 + support 0.25 + novelty 0.25 + evidence 0.10 − risk 0.15. `market_research` and `audience` are reported MISSING, never invented |
| 2 | A12 C016 | fills the channel slots from the posting configuration: per-channel topic diversity, ≤ 2 channels per topic per platform, category share ≤ 0.5 (relaxed with a note), YouTube needs ≥ 2 knowledge items; unfilled slots are reported |
| 3 | A13 C017 | angle per platform + brand-guideline alignment (ALIGNED / UNVERIFIED / CONFLICT); cross-brand sharing is `false` |
| 4 | A04 O04 | ranked, prioritized recommendation (P1–P3), L4 approval when financial, hashed decision record; recommendation only |
| 5 | A03 O03 | deterministic entry IDs (uuid5 of decision hash + slot), workflow per platform, skips slot/topic conflicts |

| W14 step | Pair | What it does |
|---|---|---|
| 1 | A27 O27 | eligibility: entry APPROVED, slot in the future, no other prepared post within the channel's minimum gap, no duplicate topic, platform authorized; trend-origin topics are manual-only |
| 2 | A42 C037 | preflight: approval present, GO, hash matches the approved content, fresh (≤ 14 days, not expired), authenticated approver ≠ author, level sufficient (L4 for financial), channel in scope. Best verdict is `PREPARE_ONLY` (live is OFF). Reports `approval_attestation`: the sandbox dev token is not a human attestation, so it says `SANDBOX_SYNTHETIC_UNATTESTED`, never valid for a real publication (T50) |
| 3 | A29 C040 | prepared intent: idempotency key from the hashes, `publish_state = NOT_PUBLISHED` (pinned by a DB CHECK), retry plan **not armed** ("never auto-resend") |
| 4–6 | A29 publish / verification | `BLOCKED_BY_POLICY` / `NOT_REACHED` |

Calendar (`publishing/calendar.py`, migration `0004_calendar_scheduling`): per-channel posting configuration
(timezone, posts per week, slots, minimum gap; documented sandbox defaults until saved), entries with
statuses PROPOSED → PLANNED → DRAFTING → AWAITING_APPROVAL → APPROVED/REJECTED → SCHEDULE_PREPARED (plus
CANCELLED/DISCARDED), duplicate prevention by partial unique indexes (slot and topic per channel),
optimistic versioning for reschedule, rescheduling supersedes a prepared intent, cancellation, DST-safe
local→UTC conversion (non-existent local times refused; ambiguous ones use the first occurrence and are noted),
append-only `calendar_events` plus an HMAC audit row per change. RLS is forced on all four new tables.
Only the 7 WhatsApp + 3 YouTube planning-scope channels are accepted; all others are refused (403).

Bug fixes found by the new tests: `finalize` let a blocked step's empty output overwrite the executed step
of the same role (A29 appears twice in W14); the drafting objective put the category tag in the `Topic:` line,
which clipped every W09 cover headline; calendar status counts used upper-case keys that broke the
frontend's snake_case wire validator.


- API (sandbox, Bearer + `Idempotency-Key`):
  - `GET /sandbox/v1/brain/registry`
  - `POST /sandbox/v1/brain/executions` (202 new · 200 replay · 409 key reuse with a different body · 403 scope)
  - `GET /sandbox/v1/brain/executions[/{id}]` (tenant/brand isolated)
- Calendar API (sandbox, Bearer; POSTs need `Idempotency-Key`; writes need `publisher` or `brand_editor`):
  - `GET /sandbox/v1/calendar/entries?brand_id&start&end&channel_id` · `GET /calendar/entries/{id}` (events + schedules)
  - `POST /calendar/plan` (W05) · `POST /calendar/entries` (manual entry) · `POST /calendar/entries/{id}/generate|schedule|reschedule|cancel`
  - `GET /calendar/schedules` · `POST /calendar/schedules/{intent_id}/cancel` · `GET /calendar/config` · `PUT /calendar/config/{channel_id}`
  - Actions return a compact execution summary; the full view stays at `GET /sandbox/v1/brain/executions/{id}`.
- Console: **Content Calendar** page (`/calendar`): weekly grid per channel, plan (W05), draft, prepare,
  reschedule, cancel, posting configuration. A prepared schedule is labelled "Prepared — not published".
- Content Studio: the "Execution engine" selector. `sandbox_workflow` stays the default and
  `central_brain` is opt-in. Approvals of `brain:*` items are recorded as brand-memory feedback.
- Seed: `./dev.sh sandbox init` idempotently adds the synthetic knowledge pack for `brand-synthetic-a`.
  Its provenance says synthetic and not independently verified.

## Verified on 2026-12-18 (AI-run; laptop)

`./dev.sh test backend` **321 passed** · `./dev.sh test contracts` ok×3 · `./dev.sh test frontend`
tsc + eslint + build + offline Playwright **40/40** · `./dev.sh test integration` **12/12** (includes
the Studio Central Brain path on `bn_sandbox_dev`) · `./dev.sh health` 6/6 OK. The live API run of the
example objective reached `AWAITING_APPROVAL` with the 4 steps above and an L4 approval.

## Verified on 2026-12-19 (AI-run; laptop; W09)

`./dev.sh test backend` **344 passed** · contracts ok×3 · frontend offline Playwright **40/40** (tsc, eslint, build)
· `./dev.sh test integration` **13/13**. This includes the live Studio W09 run on `bn_sandbox_dev`, which ended
at a pending approval. `./dev.sh health` 6/6 · watchdog 0 open incidents · audit chain valid (134 rows).

## Verified on 2026-12-19 (AI-run; laptop; W05 + calendar + W14)

`./dev.sh test backend` **382 passed** (adds `test_cb_portfolio_skills`, `test_cb_schedule_skills`,
`test_calendar_pipeline` on the throwaway DB) · contracts ok×3 · frontend tsc + eslint + build + offline
Playwright **40/40** · `./dev.sh test integration` **15/15** (2 new calendar tests on `bn_sandbox_dev`) ·
`bn_sandbox_dev` migrated to `0004_calendar_scheduling` after a backup (`.local/backups/20261218T193603Z`) ·
audit chain valid (282 rows) · `publish_records` 0 · watchdog OK. Only the backend and frontend were restarted.
No approval on the persistent sandbox was decided by the AI: the proposed portfolio waits for a human.

## Limitations (deliberate)

- Routing and drafting are deterministic templates over approved brand knowledge. This is **not**
  LLM reasoning and should not be described as such. The provider gateway is mock-only (₹0 cap).
- Supported: educational WhatsApp text (W12), educational YouTube Shorts as a planned package (W09), long-form
  YouTube video as a chaptered planned package (W08),
  portfolio planning (W05) and scheduling **preparation** (W14). Nothing is ever submitted or published.
- W05 ideas come only from approved brand knowledge and caller-supplied inputs; with few knowledge items the
  planner runs out of topics and HOLDs instead of inventing them. No trend, competitor or market data exists.
- The sandbox has one dev token that both requests and approves; approvals are recorded as
  `SANDBOX_SYNTHETIC` and W14 reports them as unattested. Separation of requester and approver is only
  enforced against the agent author, not between two humans, until real identities exist. Exception: a W26 policy
  version cannot be confirmed by the actor who requested it (409 `SELF_APPROVAL`), so with the single dev token a policy
  version stays pending confirmation (its restrictions are already in force; nothing is loosened by waiting).
  Other platforms and other intents are refused or held with a reason. W09 and W08 render nothing.
- Claim typing is conservative: every factual sentence needs brand-knowledge support or it is flagged.
  No external market research is fetched (MISSING by design).
- The repetition check is lexical (Jaccard ≥ 0.8), not semantic.
- Formal T03/T05/T06 items are only partly covered: W20 adds a Context Passport, durable task records and
  registry-resolved receivers (sandbox); worker lease and registry-driven prompts remain. See `docs/tasks/`.

## Remaining technical work (as of 2026-12-19)
- W10 (specs only), W26 (policy changes), W20 (context handoffs, T03 alignment) and W08 (long-form, specs only) implemented; their DB/Temporal-backed tests (`test_calendar_pipeline` W10 case, `test_policy_changes`, `test_context_handoffs`, `test_cb_longform_api`, `test_rls`) and migrations 0005/0006 are written but **not run yet**: Docker/virtualization is unavailable on this host. Next: the remaining 45 registered roles only with real handlers and tests, in the spec dependency order.
- W08 limits: the duration estimate is words per second, not a voice track; the profile, thumbnail and chapter rules are sandbox planning configuration that must be checked against the platform's current published rules before any real render or upload; chapter titles come from knowledge titles (no editorial rewriting); no B-roll, music or voice is planned (no licensed media source); the W08 DB-backed API test (`test_cb_longform_api.py`) and the connected Studio test are written but **not run yet**.
- W20 limits: relevance is lexical tag/title overlap, not semantic; memory items have no expiry or niche field yet (expired records are covered only by W26 retraction); decision timestamps are unknown for GO/REJECTED (the approvals table has none) and shown as such; the receipt seal is a digest, not a signature (no signing key in the sandbox); the receiving workflow does not yet consume the passport automatically (a human accepts the handoff, then starts the next step); T03 worker lease and retry stay with Temporal (ADR-0002), no separate lease table.
- W26 limits: rules are deterministic text/metadata checks (phrase, disclosure, length, source/licence reference, platform); a jurisdiction change is recorded but needs concrete rules to have an effect; approvals without structured content (legacy sandbox requests) are only FLAGGED for a human; at most 200 candidate approvals per run (the rest are reported, not evaluated).
- Watchdog freeze check not yet consulted by approvals/W14 (T22 consumer wiring).
- Approvals by the single dev token are not human-attested; real identities and a requester ≠ approver rule between humans are needed before any real use.
- W05 needs more approved brand knowledge to produce more than a few distinct topics; there is no research connector (by design).
- The registry snapshot is spec-derived and blocks public publication of this branch (see `CURRENT_STATUS.md`).
