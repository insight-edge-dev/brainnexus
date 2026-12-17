# Batch C: client scope and studio, commercial/pricing, growth and intelligence, metrics, UI/dashboard

Analyst: read-only spec analysis of frozen reference 5.0.2-RC4. Nothing under `reference/` was modified or executed (Python `-I` was used only to parse JSON/CSV).
REF = `reference/frozen_rc4/`. **B** = `RC3_LOCKED_HANDOFF/RC2_LOCKED_HANDOFF/V501_LOCKED_BASELINE/` (relative to REF). OV = `RC4_CORRECTIVE_OVERLAY/`.

## Coverage

| Path (relative to REF) | Depth | Purpose |
|---|---|---|
| B/CLIENT_CONFIG_BRIDGE_V501.md | READ_FULL | Client Studio receipt → private draft config contract (F03/F04/F05/F19); receipt lifecycle; replay rules |
| B/CLIENT_SCOPE_DEFAULTS_V501.json | READ_FULL | 7 property IDs, 6 platform IDs, tiers, proposed scope (10 Premium cells), per-tier targets, nativePlans, toolPlanningInr; all flags OFF |
| B/CLIENT_STUDIO_PRICING_CONTRACT_V501.json | READ_PARTIAL | ~665 KB. Read the structure, all top-level keys, constants, properties.agreed, toolDefinitions and the 4 referenceEstimates totals. Did not read every nested brand/vendor row. |
| B/CLIENT_STUDIO_PRICING_REFERENCE_V501.ts | READ_FULL | Byte-identical (`cmp`) to `client-studio-v501/lib/pricing.ts`; SHA-256 `60b10e20…1eda` matches the contract |
| B/client-studio-v501/README.md | READ_FULL | Hardening overlay for F04/F15/F16/F21; deploy steps; X cap scenario; evidence (22 tests) |
| B/client-studio-v501/app/api/owner/route.ts | READ_FULL | Owner GET (paged confirmations) / POST (corroboration), trusted-header owner auth |
| B/client-studio-v501/app/api/submit/route.ts | READ_FULL | Public preference submit: origin, rate limit, validation, idempotent insert |
| B/client-studio-v501/app/owner/page.tsx | READ_FULL | Private owner UI: list, export JSON/CSV/tool list, "Record independent client verification" |
| B/client-studio-v501/app/page.tsx | READ_FULL | Public client studio UI (property tabs, channel tiers, budget, tool/stack lists, confirm) |
| B/client-studio-v501/cloudflare-env.d.ts | READ_FULL | Env: `DB: D1Database; OWNER_EMAIL; OWNER_USER_ID; STUDIO_RATE_LIMIT_KEY` |
| B/client-studio-v501/drizzle/0000_confirmations.sql | READ_FULL | `confirmations` table (7 columns) |
| B/client-studio-v501/drizzle/0001_v501_portal_hardening.sql | READ_FULL | Additive keyset/lower-id indexes, `studio_submission_rate`, `studio_preference_verification` |
| B/client-studio-v501/lib/pricing.ts | READ_FULL | Pinned v4 pricing `calculate()`, PROPERTIES, PLATFORMS, TOOL_DEFS, TERMS |
| B/client-studio-v501/lib/stack.ts | READ_FULL | LOCAL_STACK (35 entries) and NATIVE_STACK (6) candidate tool list (informational) |
| B/client-studio-v501/lib/studio-policy.ts | READ_FULL | All server policy: UUID/UTC canon, body limit, quote digest, rate key, cursor, CSV, X cap, owner verify, corroboration |
| B/client-studio-v501/tests/portal-v501.test.mjs | READ_FULL | 22 node:test cases (node:sqlite in-memory) |
| B/client_selection_full_balanced_v501.fixture.json | READ_PARTIAL | Structural: id `…000000000503`, 42 Balanced, monthly ₹252,000; estimate body not read line-by-line |
| B/client_selection_full_premium_v501.fixture.json | READ_PARTIAL | Structural: id `…000000000502`, 42 Premium, monthly ₹542,000 |
| B/client_selection_mixed_v501.fixture.json | READ_PARTIAL | Structural: id `…000000000504`, 28 channels mixed, monthly ₹272,000 |
| B/client_selection_v501.example.json | READ_PARTIAL | Structural plus key estimate figures (default proposed Premium, ₹212,000/month) |
| B/runtime/client_config_v50.py | READ_FULL | Historical V5.0 projection (128 KiB bound, loose time) |
| B/runtime/client_config_v501.py | READ_FULL | Current strict importer: parse/bounds/schema, Python port of `calculate()`, projection, OfflineReplayStore |
| B/GROWTH_INTELLIGENCE_V46.md | READ_FULL | V4.6 connected organic growth spec §1–§9 (property passport, policy, query graph, website builder, CTA, WhatsApp, SEO, human command) |
| B/growthV46.json | READ_FULL | 24 rules G46-01…G46-24 with owner/workflow/capabilities/tasks |
| B/runtime/growth_v46.py | READ_FULL | Offline contract reference (Scope, Policy, PlatformConfig, Cadence, BuilderReference, TaskControl, account_metric) |
| B/INTELLIGENCE_ACCEPTANCE_V501.json | READ_FULL | F13 Q02/Q05/Q06/Q07/Q08/Q09 test mapping, 45/45 local |
| B/INTELLIGENCE_ACCEPTANCE_V501.md | READ_FULL | 7-step intelligence workflow and private-evidence table |
| B/runtime/intelligence_v501.py | READ_FULL | IntelMixin: quarantine parser, claim ledger, memory, grants, assets, incidents, challenger, benchmark |
| B/runtime/metrics_v501.py | READ_FULL | MetricsV501Mixin: metric entitlement, observations, destinations, callbacks, journeys, conversions, rates, budgets, reservations, meter |
| OV/corrective_files/runtime/intelligence_v501.py | READ_FULL | Read as the complete baseline plus the complete `diff`. RC4 adds a correction outbox and recall cascade (see §4). |
| OV/corrective_files/runtime/metrics_v501.py | READ_FULL | Read as the complete baseline plus the complete `diff`. RC4 adds attempts, cancellation, adjustment, native revisions, projection and an experiment HOLD (see §4). |
| B/V48_IMPLEMENTATION_REGISTER.json | READ_FULL | QA-01…QA-21 V4.8 findings, all `private_certification: PENDING` |
| B/V48_IMPLEMENTATION_REGISTER.md | READ_FULL | Same register in prose |
| B/TEAM_QA_RESOLUTION_V501.md | READ_FULL | Q01–Q10 decisions plus 53 leaves QA501-Qxx-xx |
| B/TEAM_QUERY_TREE_V501.md | READ_FULL | **Byte-identical** to TEAM_QA_RESOLUTION_V501.md (`cmp` clean, both 27,216 B). Duplicate. |
| B/capabilityAcceptanceV44.json | READ_PARTIAL | 185 rows CA44-C001…CA44-V4C30. Read the structure, all category/status counts, and every WhatsApp/Own-Website/Commercial/SaaS/Monitoring row title and action in full. Each row is `PENDING_IMPLEMENTATION`. |
| B/requirements_traceability.csv | READ_FULL | 129 requirement rows (R01-01…R28-03, V44-TRACE-W11/W12) |
| B/test_execution_ledger.csv | READ_PARTIAL | 280 rows (T001…V4TEST30) parsed programmatically. All are `PENDING_PRODUCTION` with empty evidence. Only the metric/client/commercial rows were read in full. |
| OV/demo/README.md | READ_FULL | How to run the RC4 guarded demo; not production |
| OV/demo/Synapse_OS_V502_RC4_Guarded_Synthetic_Demo.html | READ_PARTIAL | 76 KB, single file, about 59.7 KB inline script. Read the head of the script (constants, seed data, the `validStore` start), the full function list, settings/render/switcher, and the strings that the 66 tests exercise. Not every render function was read. |
| OV/demo/test_guarded_demo_rc3.cjs | READ_FULL | 66-check VM harness (D01–D10, N01–N18, U01–U33, RC3-UI01–05) |

Context also consulted, without a full read: REF/RC3_LOCKED_HANDOFF/RC3_CORRECTIVE_OVERLAY/requirements/TEAM_REQUIREMENTS_TREE_RC3.json `uiRegister` (all 46 criteria rows: id, area, requirement, status, baselineLink, and evidence for selected rows).

## Client scope model

**Identity sets (exact order is contractual)**
- Properties (aliases), in order: `zeltafx, generic-trading, tradomo, rd, md, l365, fp`. Names: ZeltaFx; "Generic Trading — name pending"; Tradomo; RD; MD; L365; FP. Kinds: all "Branded" except Generic Trading, which is "Independent media". Focus fields:
  - ZeltaFx: "Forex education & brand intelligence"
  - Generic Trading: "Stock market & gold trading updates; proposed daily buy/sell signal coverage subject to qualified approval · name to be finalized by the system"
  - Tradomo: "Binary trading education · subject to compliance and platform eligibility"
  - RD/MD/L365/FP: "WhatsApp-first media"
- Commercial platforms, in order: `whatsapp, youtube, seo, x, instagram, telegram`. There is **no Facebook** in the commercial grid, although growth and metrics code include `facebook`.
- Tiers: `off | balanced | premium`. The selection is a 7×6 matrix (`Selection=Tier[][]`), which gives **42 commercial cells**. `draftCellId = propertyAlias/platformId`.
- Proposed/agreed scope (`agreed` in pricing.ts, `provisional` in defaults): WhatsApp for all 7 properties, and YouTube for zeltafx, generic-trading and tradomo. That is **10 Premium cells**. The rest are OFF. `defaultLive:false`, `defaultPaid:false`. The Q03 wording is: "Initial premium proposal: seven WhatsApp channels and three YouTube channels; 120 updates/month per WA, 60 Shorts + 8 long/month per YT."

**Targets (per enabled cell per 30-day planning month)**: WA 120 updates; YT 60 Shorts plus 8 long-form; SEO 8 articles plus 4 page optimizations; X 60 posts; IG 30 Reels plus 20 posts; TG 60 updates. Per-tier detail in `tierDefinitions`:

| Platform | Balanced | Premium |
|---|---|---|
| WhatsApp | 6 `whatsapp/video` (inclusive) + 114 pool `whatsapp/text|image`; 60 s generated | 24 video + 96 pool; 150 s generated |
| YouTube | 60 `youtube/shorts` + 8 `youtube/long_form`; 552 s generated | same counts; 1,725 s generated (720 s Runway + 1,005 s HeyGen) + 1,050 s presenter (HeyGen avatars) |
| SEO (native `website`) | 8 `website/article` + 4 nonpublish `website/seo_optimization`; trackedKeywords 100 | same; **no keyword count specified** |
| X | pool 60 `x/text|image|video` + nonpublish 12 visual assets + 3 motion clips | pool 60 + 30 visuals + 6 clips |
| Instagram | 30 `instagram/reel` + 20 pool `instagram/image|carousel` | same counts, richer tools |
| Telegram | 3 `telegram/video` (inclusive) + 57 pool `telegram/text|image` | 12 video + 48 pool |

nativePlan `kind` values: `publish_target`, `inclusive_publish_target`, `shared_pool` (`split: OWNER_APPROVED_TOPIC_MEDIA_PLAN`), and `nonpublish_task`. Each plan has `liveEnabled/publishEnabled/paidEnabled:false` and `routeBinding: "PENDING_EXACT_PRIVATE_ACCOUNT_SCOPE_ENTITLEMENT"`. Profile IDs reference `nativeDeliveryProfilesV47.json`. Rules quoted from the bridge:
- "WA or Telegram video targets are included in (not extra to) total update count."
- "X visual and clip counts are asset-production quantities, not additional posts."
- "Unspecified media split, premium keyword counts, actual duration/quality or provider entitlement **must not be invented**."
- "no pooling across private accounts"; "No automatic aggregation of multiple properties or platform accounts."

**Receipt (owner export) schema**: exactly `id, createdAt, reference, selections, estimate, termsVersion, pricingVersion`. Verification status and evidence stay in a separate private workflow and are never added to the 7 fields. Required formats:
- `id`: canonical lowercase RFC 4122 UUIDv4, `^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$`.
- `createdAt`: UTC `YYYY-MM-DDTHH:MM:SS.mmmZ`, exactly as produced by `toISOString`.
- Uppercase or fake UUIDs, offsets and unknown fields are rejected, never normalized. Legacy malformed rows need an "explicit owner-reviewed migration".

**Bridge (Studio → config)** in `client_config_v501.project()`:
1. Parse UTF-8 JSON ≤256 KiB. Reject duplicate keys and non-finite numbers. Bounds: depth 20, 14,000 nodes, width 120, key 128 B, string 10,000 B, |int| ≤1e12.
2. Validate against `schemas/client-selection-v501.schema.json`, plus the UUID and UTC checks.
3. **Recompute the entire estimate** with an independent Python port of `calculate()` from the pinned contract, then do a strict canonical-JSON equality check against `receipt.estimate`. Any difference, including bool/int substitution, fails with "Receipt estimate mismatch".
4. Reject empty scope.
5. Emit 42 routes. Each route has `nativePlatform` (`seo`→`website`), `requestedTier`, `planningTargets`, `nativePlans`, `plannedDeliverables`, `plannedToolAllocationsInr`, `plannedIncrementalInr`, `privateRouteScope:null`, `approvedTier:null`, and live/paid/publish false.
6. The top level carries `status:"DRAFT_CONFIG_REVIEW_REQUIRED"`, `newSpendCapInr:0`, `approvalEvidence:null`, `estimateStatus:"INDICATIVE_RECALCULATED_NOT_APPROVED"`, `receiptSha256`, and `sourceContractSha256`.

The module refuses to load if the SHA-256 of `CLIENT_STUDIO_PRICING_REFERENCE_V501.ts` differs from `CONTRACT.sourceSHA256`. `OfflineReplayStore` keys on (tenant_scope, receiptId): the same hash returns a copy, and a different hash gives "Receipt replay conflict". It is a fixture only. Production needs "transactional uniqueness on (tenant_id, receipt_id), insert-or-conflict in one transaction". The V5.0 importer (`client_config_v50.py`) is historical: 128 KiB bound, loose ISO time, checks counts only.

**Receipt lifecycle**: `RECEIVED → VERIFIED_SOURCE → VALIDATED → DRAFT_CONFIG → OWNER_REVIEW → APPROVED_CONFIGURATION → privately verified T19/T47 → T50 exact human GO → T51 staged canary`. "A public preference is not an authenticated client authorization."

**Receipt verification in the Studio (submit and owner)**
- The client sends `expectedQuoteSha256` = SHA-256 of `JSON.stringify(calculate(selections))` plus both versions.
- The server rejects stale versions with 409 and recomputes the quote; a hash mismatch also gives 409.
- Honeypot `website` must equal `""`. `reference` is ≤100 chars, with lone surrogates rejected.
- The insert is idempotent: the same id and same payload returns 200 with the original `createdAt`. A conflicting payload or a lowercase-collision with a legacy id returns 409.
- The response is `preferenceStatus:"UNVERIFIED_PREFERENCE", activation:"HOLD"`.
- Owner corroboration requires `EVID-[A-Za-z0-9_-]{6,80}` and `acknowledged:true`, and binds quote_sha256, verifier and server time, with `method='independent_client_channel'` (immutable via `INSERT OR IGNORE` plus a conflict check). It returns `OWNER_CORROBORATED_PREFERENCE`, `activation:"HOLD"`, `spendAuthorized:false`. Historical-version receipts must be re-reviewed under the current version before corroboration.

**Terms/pricing version pinning**: `PRICING_VERSION = TERMS_VERSION = "2026-12-15-v4"`. The pinned pricing.ts SHA-256 is `60b10e202dddb742516525828c359e42de5ec7554ceed7cc9bdd11f0399a1eda`, observed at Studio revision `32f7ee65630679201d4e38b4e37ab9ad1f69a590`. Quote: "Do not change pricing, first-month adjustment, terms, plan names or selected scope in this hardening change. A future commercial change requires explicit approval, a version increment and fresh client review; never silently recalculate historical receipts." Version drift requires owner re-review, a source hash check and a migration.

**WhatsApp specifics**
- "WhatsApp Channels general-purpose commercial publishing/analytics API access is not assumed: authorized native/manual publishing and metrics may be necessary." WhatsApp Channels is "not the WhatsApp Business messaging API". The NATIVE_STACK status is "Manual/native delivery".
- Discovery: there is "no publicly documented exact keyword ranking formula"; directory discovery is country-based with new/active/popular sort. Paid promoted Channels stay OFF.
- Day 1–3: setup, controls and the first approved content. Days 4–14: tests and iteration. Days 15–30: coverage and refresh. Days 30–90: expansion. These are "Planning horizons only, no floor on metrics."
- Metrics: only metrics that are surfaced (followers, same-scope net change, reactions, views, polls, forwards). The metrics allowlist for `whatsapp` is `views, followers, net_followers, engagements`. No impressions, clicks or CTR.
- Device certification: G46-16 requires actual Android/Samsung/WhatsApp in-app browser evidence (T19/T47/T50/T51). Studio staging also requires "actual WhatsApp webview".

**YouTube Premium specifics**
- Each Premium YT property adds HeyGen presenter footage (₹16,621/month heygen_video) plus Runway ₹7,962. Per the mediaNote, about 28.75 min of generated footage and 17.5 min of AI presenters, "including retries. Not final video duration."
- Avatar slots: one API slot is included. Each additional Premium-YT property adds an extra slot at $29/month × FX 92.15. In the default scope (3 Premium YT) that is 2 extra slots = ₹5,345, split across the Premium-YT properties only.
- Native title/thumbnail A/B testing is allowed "where entitled", "not Shorts" (growth_v46 `packaging()` rejects `native_ab_test` for format `shorts`).
- If YouTube and Instagram are both active, or YT plus IG channels exceed 5, infra adds `EXTRA_WORKER` ₹3,240.

## Commercial / pricing invariants

- **Currency and units**: INR, 30-day planning month, FX ₹92.15/USD "as of 15 Dec 2026". Constants: `HOSTING_ALLOWANCE 7000`, `BASE_INFRA 6895`, `EXTRA_WORKER 3240`, `FIRST_MONTH_DEV_ALLOWANCE 22000`.
- **Formula** (`calculate`):
  1. `moduleTotal` = Σ per-cell tool allocations.
  2. Shared research per active property = openai_text 1700 + openai_search 553 + gemini round(1198/5) + dataforseo 199.
  3. `estimated` = moduleTotal + avatarSlots + sharedResearch + infra.
  4. `allocationBeforeHosting` = ceil(estimated × 1.15 / 5000) × 5000. Contingency is the difference.
  5. `monthly` = allocationBeforeHosting + 7000 hosting.
  6. Per-property split uses largest-remainder rounding.
  7. First month = monthly + ₹22,000 (Claude Max 20x / Claude Code "Individual development subscription · first month only", "Renewal is not included; further spend requires separate approval"). `oneTimeOnboarding: 0` ("already been charged").
- **Reference totals** (contract `referenceEstimates`):

  | Scenario | Monthly | First month | Channels | paidToolUsage |
  |---|---|---|---|---|
  | proposedPremium | ₹212,000 | ₹234,000 | 10 | 168,233 |
  | proposedBalanced | ₹112,000 | ₹134,000 | 10 | 81,181 |
  | allPremium | ₹542,000 | ₹564,000 | 42 | 452,292 |
  | allBalanced | ₹252,000 | ₹274,000 | 42 | 201,072 |

- **Planning-only**: all of these are "INDICATIVE_RECALCULATED_FROM_PINNED_SOURCE_ONLY". Quote: "Recalculated monthly/first-month planning values and tool allocations are **not incurred spend**, not rate cards or authority". `newSpendCapInr` stays 0. "Vendor-specific amounts are budget allocations, not measured pilot bills or fixed entitlements." The client owns billing ("Client-owned API accounts … scoped API credentials through a secure vault"). Exclusions: taxes, agency margin, staffing, paid ads/backlinks, new domains, licensed real-time market feeds, rights, and regulatory costs.
- **X cap** (F21, illustrative only): Balanced ₹300 / Premium ₹500 allocation. With 60 posts and basic $0.015 / link $0.20 / read $0.005, only **12 Balanced / 24 Premium link posts** fit at zero reads, and reads reduce that. `activation:"HOLD_REVIEW_RATE_ACCOUNT_AND_APPROVED_CAP"`; "No hidden cost reallocation."
- **Exports (F16)**: the CSV has one `PROPERTY_TOTAL` row per property and one `CHANNEL_DIRECT` row per channel. The header says the channel column is a subset: "do not add". Formula injection is neutralized with a leading `'`.
- **Runtime ledger (metrics_v501)**:
  - Integer **micropaisa**; `_cost` rounds UP.
  - Budget record requires `new_spend_cap_inr == 0` plus `synthetic_cap_micropaisa`.
  - Reservation lifecycle: reserve, then meter (`unknown → estimated → reconciled`). "unknown not zero": an unknown quantity, INR value or invoice must be null. A reconciled entry requires an independent invoice proof.
  - Provider request plus meter line is globally unique. A provider account can be bound to only one scope.
- **Credits (CA44-V4C15/R24-01)**: "NEXUS Credit is not API token. Example INR .25 internal basis/.50 selling only." Price changes apply prospectively; "gross spread is not net profit".
- **Wallet**: V4C16 requires a transactional PostgreSQL wallet with atomic check-and-reserve and ≥100 races. V4C17: settle once, refunds as compensating entries.
- **Privacy**: V4C18 says internal cost, invoice and margin are private, and "no external payment actions by AI". The payment gateway is a future feature flag (V4C20, "pending payment cannot mint credit"). Public billing is gated (V4TEST29).

## Growth & intelligence

**Streams and scope (GROWTH_INTELLIGENCE_V46 / growthV46.json)**
- Scope chain: "tenant → brand → property → language/geography → account → intended use".
- Property kinds: `branded_media | generic_media`, both non-transactional ("Neither handles payments, deposits, account credentials or transactions"). No doorway, lookalike or cloaked sites. Generic media must not be "disguised official or independent affiliate".
- Per property × platform switches: `research, content, publish, analytics, external_cta`. Publish mode is `off | manual | approve_first | authorized_automation`. Default OFF. Website and Google SEO are separately switchable.
- Turning OFF freezes affected jobs, reconciles in-flight work, releases reservations, and keeps receipts immutable. Re-enable needs a "fresh activation" ref.
- Query registry types: branded, generic, trend/seasonal, adjacent, broad, exploratory. "No invented keyword volume … report unknown not zero."
- The content graph is an execution DAG (acyclic, with a topological check in `graph_dependencies`) plus bidirectional semantic links.
- G46 rules with owners:

  | Rule | Owner | Rule | Owner |
  |---|---|---|---|
  | G46-01 policy rulebook | A42 | G46-13…16 WhatsApp | A30/A29/A38/A44 |
  | G46-02 cadence | A29 | G46-17…21 SEO | A25/A24/A38 |
  | G46-03 identity passport | A13 | G46-22 first-party journey | A36 |
  | G46-04 activation | A03 | G46-23 health | A47 |
  | G46-05 keywords | A23 | G46-24 launch | A44 |
  | G46-06 packaging | A18 | | |
  | G46-07 content graph | A17 | | |
  | G46-08/09 website and builder | A25/A45 | | |
  | G46-10 CTA registry | A34 | | |
  | G46-11 takeover | A03 | | |
  | G46-12 discovery observations | A30 | | |

  All rules are "SPECIFIED / LOCAL CONTRACT EXAMPLES / PRIVATE STAGING PENDING".
- Cadence: there is "no universal safe post count". Unknown limits hold automated publishing. `Cadence.admit` requires known limit, window and interval, a duplicate fingerprint check, and no unresolved `unknown` effect.

**Claim ledger and source rules (intelligence_v501, F13; Q06 owner A16 per TEAM_QA)**
- Sources are ingested as `QUARANTINED` and `UNTRUSTED_DATA_ONLY`.
  - Format: only `text/plain|text/html`, ≤256 KiB, UTF-8.
  - HTML is stripped of script/style/iframe/hidden/aria-hidden/display:none content and `on*` handlers, and flagged `suspicious`. A regex `INJECTION` sets suspicious, and suspicious sources can never be promoted.
  - Metadata must be exact: root_id, publisher, published/observed/expires, max_age ≤30 days, classification (`CLIENT_PRIVATE|AGENCY_PUBLIC|NICHE_PUBLIC`), and separate `analysis_allowed`/`reuse_allowed`.
  - Review requires a reviewer other than the creator, plus a proof binding the body hash and root.
- A claim is an exact atomic `{assertion, kind FACT|NUMERIC|REGULATED, evidence[≥2], calculation, jurisdiction, expires_at}`.
  - Evidence must come from ≥2 distinct roots (casefolded), ≥2 publishers, distinct byte hashes and distinct normalized text. Each quote must be present verbatim in the source. "Syndication is one root, however many models/copies agree."
  - Claim expiry must not exceed the evidence expiry.
- **Numeric/financial claim validation**: any assertion containing a digit needs `calculation` with operation `sum|difference|product|ratio`. Each operand must be a decimal string quoted in its source, and Decimal precision is 100. A ratio must be exact ("Repeating decimal approximations never silently pass"). The result and unit must appear in the assertion.
- **REGULATED** claims (financial signals and similar) require a qualified-human proof (`qualified_human_claim_review`, `qualified_role`). In composed H0 mode the proof must come from the named `release_human`. Pricing TERMS state: "Any actionable financial signals, binary-trading promotions, regulated-sector CTA or claims require applicable legal/platform authorization, verified sources and qualified human approval; unsupported activity is blocked. No guaranteed returns". REGULATED claims and CLIENT_PRIVATE sources can never feed shared memory.

**Memory and quarantine**
- Memory is submitted QUARANTINED and promoted by an independent reviewer with `pii_reviewed`. Default scope is exact tenant/brand/property.
- Cross-scope access only via an explicit, expiring `intel_grants` row for PUBLIC classes, owner plus reviewer, re-proved on every read.
- Revocation re-evaluates all VERIFIED assets. Invalid assets become `RECALL_REQUIRED`; intents move APPROVED→HELD and VERIFIED_*→`CORRECTION_HOLD`, "never auto-withdrawal".
- Control history is separate (`intel_control_history`).
- Tools are allowlisted read-only (`local_parse`, `local_verified_lookup`, `local_claim_check`), with `external_effect:False`.
- Manual references: V48 QA-08 "Reference Inbox & manual command center" (scoped upload/scan proof, quarantined reference revision, independent review) and QA-14 (strict HTTPS URL parser, file requires upload bytes and scan proof) are LOCAL controls only.

**Challenger and release**
- `assert_intel_release(scope,intent,asset_hash)` runs inside the dispatch transaction. It needs: an exact VERIFIED asset bound to the current H0 revision with builder ≠ QA; DAILY (≤24 h) and WEEKLY (≤7 d) PASS reports from an independent issuer; and no open incident. FAIL auto-opens a P0 incident.
- Incident closure: remediator ≠ opener, then an independent retest, then a named H0 human reset. Prior assets become RECALL_REQUIRED.
- Benchmark: ≥30 samples, candidate quality ≥ baseline (ppm), p95/cost/RAM caps, license/privacy/existing-resources true. It returns `new_spend_authorized:false, production_certified:false`.

**RC4 changes to intelligence_v501.py**
1. New `v502_correction_outbox` (`RECONCILIATION_REQUIRED`).
2. `_mark_delivery_recall_in_tx` recalls only the exact scope, intent and asset hash. It also enqueues correction for SENDING/UNKNOWN/PARTIAL/PROCESSING intents. Baseline revoke marked by intent only, across scopes.
3. Incident hold/reset (`incident_hold`, `incident_reset` overrides) now recall all scope deliveries.
4. New `assert_current_delivery_dependencies`, which callbacks must pass. It rejects:
   - deliveries approved before a `SCOPE_HOLD`;
   - inactive or expired authorities/principals among rights/source/QA/CTA/receipt/config refs;
   - a non-current route generation;
   - a receipt without a `V502_CANONICAL_RECEIPT` event.
5. New `reconcile_intel_expiry` scheduler entry (scoped).
6. New `correction_queue`.
7. `invalidate(ref)` and owner `revoke(principal)` cascade recalls atomically.
8. Revoke uses a "previously valid other-scope" snapshot so it doesn't sweep unrelated already-invalid assets.

**Metrics definitions and "never fabricate a zero"**
- `UNITS`: views/impressions/reach/followers/engagements/clicks/conversions/expected_conversions = count; net_followers = signed_count; rank = position; ctr/engagement_rate = percent; watch_time = seconds.
- `NATIVE` allowlist per platform: whatsapp and telegram = views, followers, net_followers, engagements; website = views, impressions, clicks, ctr. FIRST_PARTY = clicks, conversions.
- Sources: `native, first_party, search_observation (rank only), forecast (expected_conversions only), availability`.
- Availability states: `reported, estimated, unavailable, restricted, stale`. An unavailable or restricted state requires value, numerator and denominator all **null** ("unknown metric not zero"). Availability evidence "cannot fabricate a measurement". Forecast can never be `reported`, and a measured source can never be `estimated`.
- Percent requires integer n/d with |v−100n/d|<1e-4. Rank needs a context of query/region/device/locale/surface.
- First-party counts must equal verified callback events. Conversions need a prior unique click; reversals are net of the conversion.
- `growth_v46.account_metric`: state `observed|unknown|unavailable|not_supported`. A non-observed value must be None.
- `observed_rank`: `universal` must be False, and no position unless `found_in_sample`.
- CSV rules that say the same: R05-01 "A missing metric shows unavailable rather than zero", R02-03 "no … manufactured zeros", R05-04 "no financial calculation exists", V4TEST09 "stale data distinguished from true zero; no false green", V4TEST25 "Unknown metrics not green".
- No cost-per-conversion or financial contribution metrics appear in performance views (G46-22, spec §5).

**RC4 changes to metrics_v501.py**
1. Work enrollment must map to `roleTriggersV48.json` (role + workflow + task_template → capability; ambiguous means an explicit capability is required). Fence renewal is allowed only with a strictly newer fence.
2. Budget renewal only after expiry and never below the historical consumed amount.
3. `v502_attempts` snapshot per reservation, plus `start_usage_attempt`, `cancel_unused_reservation` (only if never started), and `adjust_reconciled_usage` (negative only, no over-credit).
4. `negative_conversion_correction` by a `reconciler` role. Reversals are allowed on recalled or expired journeys via `historical_correction`.
5. Positive callbacks and journeys now require `_no_incident`, `_asset_valid` and `assert_current_delivery_dependencies`.
6. `_m_events(as_of=…)` means late events cannot change past observations.
7. Duplicate native snapshots are rejected. `bind_native_revision` plus `metric_projection` return one latest observation per exact series, marked `nonadditive:True`. They downgrade to `stale` or `restricted` (value None) on a proof failure, entitlement loss, age, or first-party mismatch.
8. `experiment(... decision='PROMOTE')` always HOLDs: "independently verified cohort/observation evidence contract required".

## UI / dashboard

**46 UI criteria** (`uiRegister` in TEAM_REQUIREMENTS_TREE_RC3.json, version 5.0.2-RC1)
- `visual_direction "APPROVED per user; demo implementation completeness HOLD"`. requiredGates T19, T47, T50, T51. RC4 closeout: "46 UI criteria remain actual product acceptance HOLD."
- Status legend: D = local fixture evidence, P = partial, A = absent, X = contradictory. The register's status text describes the older five-brand prototype.
- Areas and IDs:

  | Area | Criteria |
  |---|---|
  | Identity & scope | 01–05: Owner/Team/Client modes; profiles; tenant/client/brand/property hierarchy; real identity/QA; client multi-brand grants/revocation |
  | Configuration | 06–11: rename with stable ID; onboarding; "Proposed 7 properties and 10 requested route cells, all live/paid OFF" (08); platform execution modes (09); per-format tier/targets/calendar/quota (10); "Authenticated receipt import / draft review / no activation" (11) |
  | Intelligence | 12–16: trends 1D/7D/30D, sources/claims, opportunity rank, verified memory, Think Tank |
  | Operations | 17–26: orbit, universe drilldown, task queue, registry, micro-step scripts, pause/stop/manual, "Fenced manual takeover and independent QA / handback" (23), content factory, native schedule/receipt, portfolio run controls |
  | Performance | 27–31: KPI period selectors; native metric availability; "Consistent comparable metric totals and windows" (29); CTA/journey/conversion vs forecast; experiments |
  | Governance | 32–35: decisions/incident ack; options/impact; "Incident freeze, scope, verified closure / escalation" (34); Auditor/Challenger gate |
  | Guardian | 36–38: provider accounts/quota/credit; servers/heartbeat; Telegram escalation |
  | Commercial | 39–42: cost/usage lineage INR; "Nexus Credit wallet, reservation, settlement and approved caps"; client usage/subscription with private rates; SaaS lifecycle (later phase) |
  | Delivery & release | 43 |
  | Usability | 44 folded/unfolded/desktop; 45 accessibility |
  | Truth boundary | 46 "Clear sample/demo labelling and no external execution" |

- Baseline links include K14 (visual), K01, K22, K04, K10, K06, K02, K05, K08, K16, K23, K07, K17, K19, K20, K21, K24.

**RC4 guarded demo** (Synapse_OS_V502_RC4_Guarded_Synthetic_Demo.html)
- A single static HTML file with no network calls (test D10 forbids `fetch/WebSocket/EventSource/XMLHttpRequest`, password and email inputs). It uses localStorage key `synapse-guarded-demo-v2`. Banner: "Design preview · Sample data and local demo actions · external live/paid/publish OFF."
- Views: `owner`, `team`, `client`, `chooser` (persona launcher).
  - Internal nav (7 pages): Overview, Brands, Live Ops, Decisions, Activity, Incidents, Settings.
  - Client nav (4 pages): Overview, Performance, Universe, Updates.
  - Client cannot switch to internal views (N17) and sees only granted brands (`clientGrants` default `b_01`, `b_02`; N10, U20). "Owner and team have the same working capabilities in this prototype."
- Data: 7 fictional brands. Platforms `YouTube, Instagram, X, WhatsApp, Telegram, Google / SEO`, with **no Facebook**. `proposed` = Premium for WhatsApp on all brands and YouTube on the first 3, for 10 cells. All routes start `Disabled` (N01).
- Route modes: `Enabled, Paused, Manual only, Monitoring only, Disabled`. Task statuses: `Held, Running, Blocked, Ready, Paused, Manual, QA pending, QA approved, Stopped, Completed`.
- Required behaviours, as tested by the harness:
  - A disabled or paused route holds tasks and denies AI resume (N02/N03/U01).
  - An open P0 blocks resume (N05).
  - The maker cannot self-approve QA or incidents (N04/U04).
  - A route-mode change bumps the generation and invalidates QA (U02).
  - The manual writer is fenced to one actor (U09/U30).
  - Stop requires confirmation, and resume requires reauthorization (N18/U10).
  - Incident resolution needs a proposal plus an independent review (N06/N07).
  - Metrics for disabled routes show "Unavailable", and period values are labelled "synthetic fixture only" (N13/N14).
  - Persisted state is validated (forged approvals and bad foreign keys are reset to safe OFF; U11/U23/U25/U31).
  - HTML is escaped (U14).
  - Accessibility: aria-current, a chart table, and a motion pause (U21).
- Device preview options: auto, folded, unfolded, desktop. The harness is 66 checks: "VM deterministic handler/render-string tests only; no live browser, provider, auth, actual device, or backend acceptance".

**Reference Client Studio stack** (separate product, not the Build Bible app)
- Next.js App Router: `app/page.tsx` "use client", route handlers `export const dynamic="force-dynamic"`, `@/lib` alias.
- Runtime: **Cloudflare Workers** (`import { env } from "cloudflare:workers"`), DB **Cloudflare D1 (SQLite)** with **drizzle** SQL migrations. Tests run on Node `node:test` with `node:sqlite`.
- Owner identity comes from trusted ingress headers `oai-authenticated-user-id` / `oai-authenticated-user-email` ("Sign in with ChatGPT", `/signin-with-chatgpt`), plus `CF-Connecting-IP`. Deployment target is "the existing separate Studio URL" behind "trusted Sites/Cloudflare ingress".
- Rate limits: 12 per pseudonymized client and 300 global per 10 minutes (HMAC with `STUDIO_RATE_LIMIT_KEY` ≥32 chars, window-scoped). Body limit 16,000 bytes. Same-origin JSON only.
- The owner list is keyset-paged 100 rows per page on `(created_at DESC, id DESC)`.
- `stack.ts` lists Build Bible candidate tools (PostgreSQL+pgvector, Temporal "Conditional / benchmark first", FastAPI/Pydantic, etc.) as informational client-facing content only.

## Mapping to tasks/tickets

Only IDs found in the batch files are listed. **No BUILD-Cxxx ticket IDs appear in this batch's files**; ticket mapping for these topics must come from `buildTicketsV501.json` / TEAM_REQUIREMENTS_TREE `buildTickets`.

| Topic | Tasks | Query leaves / other IDs |
|---|---|---|
| Client scope projection and route map | T16 | QA501-Q03-04 (ROUTE_MAP: "All ten default proposed and complete 42 commercial route cells"); UI 08/10 |
| Receipt import/parity | T17 | QA501-Q03-05; UI 11; QA501-Q02-03 BRAND_ENROLLMENT (T16) |
| Tier→format/targets, pacing | T08, T12 | QA501-Q03-01, QA501-Q03-02 |
| Owner toggles OFF/cancel | T15 | QA501-Q03-03; QA501-Q01-02 MANUAL_FENCE; G46-04/G46-11; UI 09/22/23 |
| Dashboard status (target vs actual) | T44 | QA501-Q03-06; UI 01/18/19/27–29 |
| Spend/usage separation | T45 | QA501-Q03-07; UI 39–41; metrics_v501 budget/reservation/meter |
| Commercial ledger/credits | T29–T38 (per UI 39–41 baselineLink) | W29/W30/W31; CA44-V4C10…V4C21; R23-xx/R24-xx/R25-xx; V4TEST10–21 |
| Claims/factual | T06, T07, T08, T12, T14 | QA501-Q06-01…05; INTELLIGENCE Q06 tests |
| Memory/brand intel | T03, T05, T11, T16, T18, T42 | QA501-Q02-01…04, QA501-Q07-01…06 |
| Prompt injection | T04, T06, T07, T14, T27, T42 | QA501-Q08-01…06 |
| Self-hosted/GPU benchmark | T01, T09, T13, T28, T46 | QA501-Q05-01…05 |
| Challenger/incident | T14, T18, T19, T22, T47, T50, T51 | QA501-Q09-01…07 |
| Growth: policy, identity, SEO, website, CTA, WhatsApp | T07, T08, T16, T17, T19, T26, T27, T41 (G46 rows) | W01, W05, W11–W18, W23, W26, W32; C064–C079, C095–C103, C120–C129 |
| Developer accounts | T00, T07, T27 | QA501-Q04-01…03 |
| Release chain | T19 → T47 → T50 → T51 | QA501-Q01-03…06; G46-16/G46-24 |
| V4.8 residual gates | (test selectors test_QA01…QA21) | QA-01…QA-21, all private PENDING |

Owners cited: A16 (claim ledger, per Q06 text); A44 (independent challenger); A46 security; A37 performance; A52/A64 evaluation; A41 compliance; A36 attribution/first-party; A38 analytics/usage; A45 wallet/payment; A01 price book.

## Security & privacy constraints

- Public Studio submission is only an **unverified preference**. It is not identity, contract, payment or purchase authority. All draft flags stay OFF, `privateRouteScope` and `approvalEvidence` are null, and `newSpendCapInr` is 0. "Neither source hash nor public receipt is an identity proof."
- The Build Bible "must never retrieve or render actual client receipts". There are no real customer records in fixtures, logs or ZIPs. All fixtures use `reference:"SYNTHETIC TEST ONLY"` and placeholder UUIDs `00000000-0000-4000-8000-0000000005xx`.
- The owner route fails closed: missing identity gives 401, a wrong email or user id gives 403. `OWNER_USER_ID` and `STUDIO_RATE_LIMIT_KEY` come from approved secret storage, never source. Do not deploy as secured unless ingress provably strips client-supplied identity headers.
- No raw IP is stored (keyed per-window HMAC pseudonym). Expired counter windows need a separately vetted cleanup. Evidence refs are opaque `EVID-…`, "no contact data or secrets". `evidence_ref` is not returned in owner listings.
- Client-facing input: "Do not enter personal data or secrets." Credentials go only through vault-scoped API access ("never share passwords or paste keys here").
- Memory isolation:
  - Default exact tenant/brand/property scope.
  - Cross-scope access only via an explicit, expiring public-class grant.
  - CLIENT_PRIVATE and REGULATED data never become shareable.
  - Revocation recalls dependent memory and assets.
  - Injection detection is "defense in depth, never authorization".
- Commercial privacy: clients never see supplier costs, provider invoices or margin (V4C18, V4TEST18, V4TEST26). Aggregation is scoped before fetch. Payment cannot be actioned by AI.
- First-party analytics require consent. There is "no person-level audience reconstruction", no identity stitching, and unattributed outcomes stay unknown (T056, C129).
- Websites are non-transactional: no payment forms, no secrets, no PII forwarding via redirects. Commercial links need `sponsored`/`nofollow`.

## Conflicts / ambiguities / open client-scope questions

1. **Platform set mismatch.** Commercial Studio has 6 platforms with no Facebook. growth_v46 `PLATFORMS` includes `facebook`, `website` and `google_seo` as separate entries. metrics `NATIVE` includes `facebook` and `website`. The demo uses "Google / SEO" with no Facebook. The bridge maps `seo`→`website` only. Decision needed: is Facebook in client scope (it is not commercially priced), and are `website` and `google_seo` one route or two?
2. **Mode vocabularies differ.**
   - Demo: `Enabled/Paused/Manual only/Monitoring only/Disabled`.
   - growth_v46: `off/manual/approve_first/authorized_automation` plus per-action switches.
   - Studio tiers: `off/balanced/premium`.
   - Q03 requires "Requested vs approved/staged/live actual distinct".
   A canonical state model needs a DECISIONS entry.
3. **Website / first-party scope is underspecified for these clients.**
   - SEO cells assume an "Existing website builder"; exclusions include "new domains".
   - There is no builder API contract ("exact routes may be mapped during T00"). The builder may be "manual handoff if no authorized API".
   - It is unknown which of the 7 properties have owned domains or verified GSC properties. SEO is OFF in the proposed scope.
   - CTA destinations (e.g. a broker/brand site for ZeltaFx/Tradomo) are not enumerated.
   - First-party analytics are "GA4 or PostHog" (stack.ts) vs "GA4 or Matomo" (growth spec); choose one.
4. **Regulated content.** Generic Trading proposes "daily buy/sell signal coverage subject to qualified approval", and Tradomo is "Binary trading education · subject to compliance and platform eligibility". Both need a qualified human (REGULATED claim path, named H0 release_human), jurisdiction, and platform eligibility. The owner is unknown, so this stays PENDING.
5. **Generic Trading has no final name.** It is "name pending … to be finalized by the system", but G46-03 says "Final brand names only after owner approval." Treat any automated name as a candidate only.
6. **Premium SEO keyword count is unspecified.** Balanced has trackedKeywords 100; the bridge forbids inventing a Premium value.
7. **Credits vs INR.** The Studio quote is INR planning only. The "NEXUS Credit" (₹0.25/₹0.50 example) wallet is a separate later-phase W30/W31 model, and there is no mapping from Studio quotes to credits.
8. **Stack drift.** The reference Studio is Next.js on Cloudflare Workers + D1 with ChatGPT-Sites ingress identity. The project architecture is FastAPI + PostgreSQL. Undecided: does the Build Bible re-implement the Studio, or only import its receipts via the T17 bridge? The README says the overlay "targets the separate original Client Studio, not the Build Bible web application".
9. **Shared cost vs isolation.** The budget includes "Shared AI research & intelligence" per active property. This is cost allocation only; memory stays per-brand. V4C13 says allocate shared research once.
10. **TEAM_QUERY_TREE_V501.md duplicates TEAM_QA_RESOLUTION_V501.md byte for byte.** Index one canonical copy.
11. **The UI register text is stale.** It describes a five-brand, all-Enabled prototype. The RC4 demo already shows 7 brands and 10 OFF cells (criteria 08/09/23/34 now have fixture evidence). The register's `existingDemoStatus` should not be cited as current.
12. **Demo harness naming.** `test_guarded_demo_rc3.cjs` defaults to an RC3 HTML filename; pass the RC4 path explicitly.
13. **RC4 superseded the baseline intelligence and metrics runtimes.** Use OV/corrective_files versions as authority; the B/runtime copies are pre-RC4.
14. **No ticket IDs in this batch.** Do not infer BUILD-Cxxx mappings from it.
15. **Owner/actor identities, accounts, developer app status (Q04 "UNKNOWN") and the X entitlement and rate** are all PENDING.
