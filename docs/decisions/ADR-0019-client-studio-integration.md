# ADR-0019 · Client Studio integration (blocker B-22)

| Field | Value |
|---|---|
| Status | **PROPOSED**. It needs a decision from L00 and the owner, plus sign-off from a named independent reviewer. |
| Date | 2026-12-18 |
| Blocker | B-22 (`docs/h0/BLOCKERS_REGISTER.csv`), P1, owner "L00 + owner" |
| Tasks affected | T17 *Private multi-brand client portal* (leaf QA501-Q03-05 `RECEIPT_PARITY`), T16, and indirectly T19 |
| Author | AI agent draft. This is not a human decision. |
| Decider / reviewer | PENDING |

## 1. Question

The reference Client Studio is built with Next.js on Cloudflare Workers with Cloudflare D1 (SQLite). Owner identity comes from ChatGPT-Sites ingress headers. BRAIN NEXUS rules require FastAPI, PostgreSQL 16 with forced RLS, and no paid infrastructure.

Should BRAIN NEXUS **(A)** re-implement the Studio in its own `web` module, or **(B)** leave the Studio as a separate, owner-operated product and only import its receipts through the T17 bridge?

## 2. Evidence

Paths are given relative to `reference/frozen_rc4/`. **B** means `RC3_LOCKED_HANDOFF/RC2_LOCKED_HANDOFF/V501_LOCKED_BASELINE/`.

| # | Source | What it says |
|---|---|---|
| E1 | `reference/current_handoff/CLIENT_SCOPE_CONFIRMATION.md` (highest precedence) | "The pinned Client Studio deliverables, pricing, capability and rights contracts are unchanged." Verbal Premium scope: 7 WhatsApp + 3 YouTube. "No credentials or private account information belongs on the public site." |
| E2 | `reference/current_handoff/CLIENT_SCOPE_CONFIRMATION.json` | `baseline: CLIENT_SCOPE_DEFAULTS_V501.json`. Pricing and terms are both `2026-12-15-v4`. `live:false`, `paid:false`, `approved_spend:false`, `production:HOLD`. |
| E3 | `B/client-studio-v501/README.md` | The overlay "targets the **separate original Client Studio, not the Build Bible web application**". The steps are "Apply only after owner authorization for the separate Studio". The overlay needs a D1 migration (`0001_v501_portal_hardening.sql`), the secrets `OWNER_USER_ID` and `STUDIO_RATE_LIMIT_KEY`, and verified "trusted Sites/Cloudflare ingress" that injects `oai-authenticated-user-id` / `oai-authenticated-user-email` / `CF-Connecting-IP`. The owner deploys it "to the existing separate Studio URL". Observed Studio revision: `32f7ee65630679201d4e38b4e37ab9ad1f69a590`. |
| E4 | `B/client-studio-v501/cloudflare-env.d.ts` | `Env { DB: D1Database; OWNER_EMAIL; OWNER_USER_ID; STUDIO_RATE_LIMIT_KEY }`. This is a hard Cloudflare Workers + D1 binding. |
| E5 | `B/START_HERE_V501.md` step 6 | "Import owner-authenticated verified Studio receipt as private draft (CLIENT_CONFIG_BRIDGE_V501.md) … Portable Client Studio patch is included for **separate authorized deployment; do not touch its live proposal without approval**." |
| E6 | `B/CLIENT_CONFIG_BRIDGE_V501.md` | "The Build Bible is public documentation, not the owner API or a tenancy/authentication service. It must never retrieve or render actual client receipts." The receipt has exactly `id,createdAt,reference,selections,estimate,termsVersion,pricingVersion`. The importer recomputes the **entire** estimate from pinned pricing. Lifecycle: RECEIVED → VERIFIED_SOURCE → VALIDATED → DRAFT_CONFIG → OWNER_REVIEW → APPROVED_CONFIGURATION → T19/T47 → T50 → T51. Production needs "transactional uniqueness on (tenant_id, receipt_id), insert-or-conflict in one transaction". |
| E7 | `B/CLIENT_STUDIO_PRICING_CONTRACT_V501.json` (keys `source, sourceFile, sourceSHA256, pricingVersion, termsVersion, constants, properties, platforms, toolDefinitions, terms, referenceEstimates`) | `sourceSHA256 = 60b10e202dddb742516525828c359e42de5ec7554ceed7cc9bdd11f0399a1eda` (the Studio's `lib/pricing.ts`). File SHA-256 per `RC4_CORRECTIVE_OVERLAY/PATCH_MANIFEST_RC4.json`: `e5442302…f8b`. Terms "Pricing exclusions": "Existing website builder assumed." |
| E8 | `B/runtime/verify_client_studio_v501.mjs` | It imports `calculate` from `../CLIENT_STUDIO_PRICING_REFERENCE_V501.ts`, generates 101 deterministic selections (seed 501), and checks that the Python `client_config_v501.estimate_for` reproduces each estimate byte-for-byte in canonical form. The RC4 evidence log `RC4_CORRECTIVE_OVERLAY/evidence/full_regression.log` records "101 cross-language canonical full estimates match exact pinned Studio source". **A Python port of the pricing engine therefore already exists and is parity-tested.** |
| E9 | `RC3_…/requirements/TEAM_REQUIREMENTS_TREE_RC3.json` `executionTasks[T17]` | T17's deliverable is the *private multi-brand client portal*: grants, roles, expiry, revocation and authenticated identity. Its fallback is "Fail closed; only demo data in public Bible". The coding prompt says: "Inspect reuse/gaps; **no greenfield rewrite**." Leaf QA501-Q03-05 expects a canonical receipt ID, time, version and digest, atomic compare/insert, denial of stale, oversized or conflicting receipts, and that "valid maximum selection is draft OFF". |
| E10 | Same tree, `priorBlockers.blockers[12]` = `PRIVATE-H0` (P0, HOLD); repeated in `RC4_CORRECTIVE_OVERLAY/requirements/RC4_GATE_STATUS.json` | Required closure includes "**Next/D1/Cloudflare ingress and database**". This is an open private-acceptance item for the Studio itself. |
| E11 | `ARCHITECTURE.md` (project) | `web (Next.js/TS) ──HTTP──► api (FastAPI) ──► PostgreSQL 16 + pgvector`. **Next.js itself is not the conflict.** The conflict is Workers runtime, D1 storage and ChatGPT-Sites identity. |
| E12 | `docs/h0/CLIENT_SCOPE_MAPPING.json` | `platforms_not_listed_assumed_off: ["website (first-party) - CONFIRM with owner"]`. |

## 3. Options

All effort figures below are **ASSUMPTIONS**: rough AI-assisted developer-days for a 2-developer team, excluding human review latency. They are not measured, and T00 must replace them with real estimates. Developer names and reviewers are PENDING.

### Option A: re-implement the Studio in the BRAIN NEXUS `web` module (Next.js + FastAPI + PostgreSQL)

- **Work:**
  - Public preference page and private owner page.
  - Port `studio-policy.ts`: UUID/UTC canon, 16 KB body limit, quote digest, HMAC rate windows, keyset paging, CSV/F16, X-cap/F21, owner corroboration `EVID-…`.
  - Our own owner authentication in place of the ChatGPT ingress.
  - PostgreSQL schema with RLS.
  - Owner-reviewed migration of existing D1 receipts. This needs real customer records, which is private work.
  - A WhatsApp-webview device pass.
  - Public hosting.
- **Effort:** ASSUMPTION 10–15 dev-days, plus the migration, plus a new public attack surface to secure and review.
- **Problems:**
  - It replaces a live client-facing product. E5 says "do not touch its live proposal without approval".
  - It needs public hosting. T13 servers are HELD, and there is no approved infrastructure.
  - It moves real receipts into our repository's systems before T00/H0 is signed.
  - It contradicts "no greenfield rewrite" (E9).
  - It duplicates the pricing source, which pins the Studio's `pricing.ts` hash and revision (E3/E7).
- **Cloudflare cost:** none. But it needs paid or provisioned hosting elsewhere, which is **not allowed now**.

### Option B (recommended): keep the Studio separate; import owner-exported receipts through the T17 bridge

- **Work:**
  - A Python importer in BRAIN NEXUS (`config`/`core` module), ported from `B/runtime/client_config_v501.py`:
    - strict parse and bounds;
    - schema `client-selection-v501`;
    - full estimate recompute;
    - projection to 42 routes, all OFF;
    - `newSpendCapInr: 0`.
  - A PostgreSQL table with a `UNIQUE (tenant_id, receipt_id)` constraint, insert-or-conflict in one transaction, and receipt and source SHA-256 stored.
  - A private owner-only upload endpoint (T17 auth and grants). The input is the owner's **manual export file**.
  - The receipt-lifecycle state machine.
  - Tests reusing the reference synthetic fixtures (`client_selection_*_v501*.json`).
  - Running `verify_client_studio_v501.mjs`-style parity in CI as a cross-language guard.
- **Effort:** ASSUMPTION 3–5 dev-days, plus independent review.
- **Not in scope for BRAIN NEXUS:**
  - deploying, operating or paying for the Studio;
  - the v501 overlay deployment (E3 steps 1–10), which is a separate owner-authorized action on the owner's existing Studio;
  - any automated pull from the Studio's owner API (no network integration).
- **Cloudflare cost:** **zero new usage by BRAIN NEXUS.** The Studio's existing hosting arrangement and plan are the owner's and are unknown (PENDING). The pricing contract's `HOSTING_ALLOWANCE 7000` is a planning figure, not approval.

### Option C: adopt the Studio stack as a second backend inside BRAIN NEXUS (Workers + D1 + ChatGPT-Sites identity)

- **Problems:**
  - It breaks the architecture rules: PostgreSQL with forced RLS, a single API, deterministic authN/authZ in our code.
  - It adds a Cloudflare account/plan dependency and a third-party identity provider.
  - Deployment is an external publication.
- **Cloudflare cost:** any Workers/D1 plan or usage is new infrastructure. Free-tier limits are **not verified here**, and it is **prohibited** without spend approval.
- **Recommendation:** reject.

### Option B+ (later, not now): automated receipt pull from the Studio owner API

This would need ChatGPT-Sites identity credentials, network calls and private secrets. Defer it until after T50 and only with separate approval.

## 4. Interaction with the unresolved website scope

1. The first-party **website/website-builder scope is UNRESOLVED** (E12). SEO is OFF. The pricing terms assume an "existing website builder", identity not stated.
   - Option B makes **no** hosting or website commitment, so it stays valid whatever the owner decides.
   - Option A would start building public web hosting in BRAIN NEXUS before that decision. It would also pre-empt T13 infrastructure choices.
2. If the owner later confirms that the existing builder is the same Sites/Cloudflare platform that hosts the Studio, the GROWTH_INTELLIGENCE_V46 §4 builder boundary still applies. That boundary means BRAIN NEXUS sends content and receives an authenticated build receipt. It is the same receipt-based pattern as Option B, so no Cloudflare runtime enters BRAIN NEXUS either way.
3. PRIVATE-H0 (E10) still lists "Next/D1/Cloudflare ingress and database". Under Option B, that item becomes **Studio-side, owner-operated evidence**. Whether it applies to the BRAIN NEXUS repository must be recorded in the signed applicability review (B-12). This ADR does not decide that.

## 5. Proposed decision

Adopt **Option B**:

- The Studio stays a separate product, owned and operated by the owner.
- BRAIN NEXUS implements the T17 receipt importer in Python/PostgreSQL. Input is a manual, owner-authenticated export upload only.
- Every imported receipt becomes `DRAFT_CONFIG_REVIEW_REQUIRED`, with all flags OFF.
- BRAIN NEXUS's own T17 client portal (grants, roles, revocation) is built in the existing `web` (Next.js) + FastAPI stack. It does **not** reproduce the Studio's public pricing form.

## 6. Consequences

**Positive:**
- No paid infrastructure.
- No live product is touched.
- Smallest scope for 2 developers.
- Reuses the parity-tested Python port.
- Stays independent of the website decision.

**Negative and risks:**
- Pricing-version drift between the Studio and the importer is caught only at import time, as a mismatch, which is the intended fail-closed behaviour.
- Owner export and upload is manual.
- Studio security (ingress spoofing, D1 backups) stays outside our test coverage. It has to be evidenced separately by the owner.

**Tests required (T17):**
- replay with the same hash, which returns the original;
- conflicting hash, which is rejected;
- uppercase or fake UUID and non-`Z` time, which are rejected;
- stale `pricingVersion`, which is rejected;
- an estimate off by one or with a bool/int swap, which is rejected;
- full 42-cell Premium (~133 KB) accepted as a draft with everything OFF;
- concurrent inserts producing exactly one row;
- a non-owner upload denied, and a cross-tenant read denied.

**Rollback:** the importer is additive. To roll back, disable the upload route and drop the empty table through a reversible migration. The Studio is unaffected.

## 7. Human decisions required (all PENDING)

1. L00 and the owner accept or reject Option B.
2. The owner confirms who operates the Studio and whether the v501 hardening overlay (E3) is or will be deployed there. This is not a BRAIN NEXUS task.
3. The owner confirms that receipt transfer is a manual private export file, and names the uploader identity.
4. Record the PRIVATE-H0 "Next/D1/Cloudflare" item's applicability in the B-12 sign-off.
5. Decide the website scope separately. It does not block this ADR.
