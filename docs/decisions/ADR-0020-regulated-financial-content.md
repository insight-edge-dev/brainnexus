# ADR-0020 · Regulated financial content (blocker B-23)

| Field | Value |
|---|---|
| Status | **PROPOSED**. It needs the owner and L00 to decide, and a named independent reviewer to sign off. |
| Date | 2026-12-18 |
| Blocker | B-23 (`docs/h0/BLOCKERS_REGISTER.csv`), P1, owner: Owner |
| Tasks affected | T06, T07, T08, T12, T14 (leaves QA501-Q06-01…05), the T15/T16 property config, the publishing gateway, and T50 |
| Author | Draft by an AI agent. This is not a human decision. |
| Decider / reviewer | PENDING |

> **Not legal advice.** This ADR only restates what the frozen reference requires and proposes engineering controls. Which laws, regulators, licences, disclosures and platform policies apply depends on the jurisdiction and the audience. That needs **qualified human input**. Nothing here says any content is lawful or permitted anywhere.

## 1. Problem

Two in-scope properties are built around trading topics that the reference treats as regulated:

- **Generic Trading** is described as "proposed daily buy/sell signal coverage".
- **Tradomo** is described as "Binary trading education".

The reference requires a *qualified human* to approve REGULATED claims. In composed H0 mode, that human must be the **named H0 `release_human`** for the scope. No such person has been identified.

## 2. Affected properties and channels (within the approved 7 WhatsApp + 3 YouTube scope)

The focus text comes from `CLIENT_STUDIO_PRICING_CONTRACT_V501.json` `properties[]`, which is identical to `client-studio-v501/lib/pricing.ts` lines 8–9. Planning volumes are per property per month, from `docs/h0/CLIENT_SCOPE_MAPPING.json`.

| Property | Reference focus (verbatim) | Cells | Monthly planning items | Classification (proposed) |
|---|---|---|---|---|
| `generic-trading` | "Stock market & gold trading updates; proposed daily buy/sell signal coverage subject to qualified approval · name to be finalized by the system" | WA + YT | 120 WA + 60 Shorts + 8 long = 188 | **Directly affected** |
| `tradomo` | "Binary trading education · subject to compliance and platform eligibility" | WA + YT | 188 | **Directly affected** |
| `zeltafx` | "Forex education & brand intelligence" | WA + YT | 188 | **Conditionally affected.** The terms below cover all "trading coverage". It becomes REGULATED if any content contains an actionable signal, a regulated CTA or a regulated claim. Owner to confirm. |
| `rd`, `md`, `l365`, `fp` | "WhatsApp-first media" (niche not stated) | WA only | 120 each | Niche **PENDING**. The generic claim checks still apply. |

Exposure is 4 of the 10 cells and 376 of 1,044 planning items per month for the two direct properties. It rises to 6 cells and 564 items if ZeltaFx is included. These are planning figures only.

## 3. Reference requirements

Paths:
- **T** = `reference/frozen_rc4/RC3_LOCKED_HANDOFF/RC3_CORRECTIVE_OVERLAY/requirements/TEAM_REQUIREMENTS_TREE_RC3.json`
- **B** = `…/V501_LOCKED_BASELINE/`
- **OV** = `reference/frozen_rc4/RC4_CORRECTIVE_OVERLAY/`

**Commercial terms.** `B/CLIENT_STUDIO_PRICING_CONTRACT_V501.json` `terms` → "Content and financial compliance" says:

> "Trading coverage is educational and factual. Any actionable financial signals, binary-trading promotions, regulated-sector CTA or claims require applicable legal/platform authorization, verified sources and qualified human approval; unsupported activity is blocked. No guaranteed returns, ranking, reach, followers or conversions."

The "Pricing exclusions" term also excludes "licensed real-time market … feeds" and "regulatory costs".

**PRD.** `B/MASTER_PRD_V501.md` §2 says:

> "High-risk trading/gaming topics only within actual legal and platform eligibility; no actionable signal/promotion without qualified authorization." It also lists "regulatory evasion or false guarantees" as prohibited.

**Q01 approval policy.** T `teamDecisions[0]` says human approval is required for a "regulated or high-risk claim". A recurring low-risk publication may run under a standing authorization. The H0 *interpretation* is that regulated content is not low-risk, so it needs per-item approval. Reviewer to confirm.

**Q06 claim ledger.** T `teamDecisions[5]` (A16) says: "block unverifiable high-risk/financial claims; qualified human review for regulated content." Its leaves are:

| Leaf | Key | Task | Requirement |
|---|---|---|---|
| QA501-Q06-01 | CLAIM_LEDGER | T06 | Every claim is typed, with exact statement, evidence and lineage. |
| QA501-Q06-02 | INDEPENDENT_SOURCES | T07 | Independent roots are required. Two models or syndicated copies of the same source are not corroboration. |
| QA501-Q06-03 | CONTENT_EVIDENCE | T08 | Claims in the script, caption or visuals must be evidenced. |
| QA501-Q06-04 | DETERMINISTIC_CHECK | T12 | "regulated claims" is a required negative test. "qualified review" is the positive test. |
| QA501-Q06-05 | INDEPENDENT_QA | T14 | An independent reviewer must check the claims. |

**Claim classes.** The RC4 runtime `OV/corrective_files/runtime/intelligence_v501.py` defines them:

- `_claim_checks`: `kind ∈ {FACT, NUMERIC, REGULATED}`. A `jurisdiction` is mandatory (≤64 characters). There must be ≥2 evidence items from distinct roots and publishers, with verbatim quotes. Any assertion containing a digit needs a deterministic `calculation` (sum/difference/product/ratio, Decimal precision 100, exact ratios only). Claim expiry must not exceed evidence expiry.
- `_regulated_proof`: needs a proof `gate:'qualified_human_claim_review'` bound to `claim_hash` and `jurisdiction`, with `qualified:True, human:True`. It must have a recorded issuer and a `qualified_role`. The code comment says identity and qualification "must be authenticated externally, not merely self-asserted".
- `review_intel_claim` and `_valid_claim`: the reviewer must not be the creator. In H0 mode, the human must be `release_human` and equal to the scope's H0 `human` assignment. The claim is re-checked on every use and fails if the "named H0 human identity changed".
- REGULATED claims and CLIENT_PRIVATE sources can **never** be shared into cross-scope memory.

The RC4 regression `OV/evidence/full_regression.log` covers these with:
- `test_Q06_regulated_human_fixture_pass`
- `test_Q06_regulated_without_distinct_human_evidence_rejected`
- `test_Q06_strict_qualified_human_identity_requires_token`

These are **fixture** tests only.

**H0 roles.** `B/runtime/release_v501.py` `set_h0` requires three distinct principals per scope: builder, qa and human. `release_human` "cannot be combined" with any other role. The same human signs the T50 gate.

**Approval record.** T `contracts` K07 has `risk_class` Low/medium/high/**regulated** and `level` up to "L4 human". Its rules: "A high-risk publication cannot be completed by the agent who authored it alone", and "Rejected and superseded decisions cannot execute."

**Agent authority (registry):**

| Agent | Authority |
|---|---|
| A16 Fact-Checking | Independent hold on unresolved claims |
| A41 Chief Compliance | "L4 human/legal required for regulated" |
| A43 Content & Rights | "validate disclaimers and material claims"; escalates regulated content |
| A14 Chief Editorial | "cannot override … regulated review" |
| A34 Conversion Strategist | L4 regulated destination review |

**Workflows:**

| Workflow | Gate |
|---|---|
| W06 | Compliance "must independently approve exact asset hash"; publisher re-checks approval "immediately before irreversible publish" |
| W08 (YouTube long) | "Fact-Checking Agent accepts all claims and **disclaimers**" |
| W12 (WhatsApp updates) | "regulated claims -> hold and seek approval" |
| W14 | "Expired or stale approvals block; L4 approval where required" |
| W15 | "Human approval required for regulated destination" |

BUILD-C120 / C120 ("verify jurisdiction, disclosures and links; owner cannot waive independent compliance gate") applies to any CTA destination.

**Disclaimers.** The reference requires that disclaimers and disclosures are *validated* (A43, W08, C120, W15). It **specifies no disclaimer text**. The wording must come from the qualified human. Agents must not invent it.

**Platform policy.** `B/GROWTH_INTELLIGENCE_V46.md` §2 says unknown or expired platform rules **HOLD** the affected action. WhatsApp and YouTube financial-content eligibility is therefore unknown until it is recorded in the policy rulebook (G46-01, owner A42).

## 4. Proposed deterministic enforcement

The LLM claim classifier is **advisory only**. Publish authorization is decided by deterministic code that requires named human approval. The controls below are a proposal for the reviewer.

1. **Property risk class as config data.** Set `regulated_risk_class` per property:
   - `generic-trading` and `tradomo` = `REGULATED`;
   - `zeltafx` = `REGULATED` until the owner downgrades it in writing (fail-closed);
   - the others = `STANDARD`.
   Changing this value is an audited K07 decision.
2. **The classifier can only escalate.** It may raise a claim's kind to REGULATED. It can never lower it. Deterministic detectors also force REGULATED: the property class, plus a reviewed pattern list such as buy/sell/entry/target/stop-loss/"signal"/payout-percentage/binary/guaranteed-return wording. The pattern list is a proposal and is owned by A41/A43. If the classifier and the detectors disagree, the result is HOLD.
3. **Gateway authorization.** This runs deterministic code inside the publish transaction. An asset in a REGULATED-class scope is publishable only if **all** of the following hold:
   - (a) every claim is VERIFIED under `_claim_checks`;
   - (b) every REGULATED claim has a `qualified_human_claim_review` proof from the scope's H0 `release_human`, bound to the claim hash and jurisdiction;
   - (c) a K07 record exists with `risk_class=regulated`, `level=L4 human`, and `approved_version` equal to the exact asset hash, and it has not expired;
   - (d) the approver, author and QA are all different principals;
   - (e) the disclaimer/disclosure block approved by that human is present byte-exact;
   - (f) the platform rule for this format and geography is *known* and permits the content;
   - (g) the CTA destination, if any, is separately approved under W15/C120;
   - (h) for the first live item, T50 and T51 are passed.
   Any missing item → `HOLD`. The gateway never auto-retries into approval.
4. **No standing authorization** for REGULATED scopes. Approval is per item. Any change to the asset hash invalidates the approval.
5. **Memory.** REGULATED claims stay in exact-scope memory and are never shared (already enforced in the reference).
6. **Must-test negatives:**
   - the classifier says "safe" but the property class is REGULATED → held;
   - a proof from a non-H0 or synthetic human → rejected;
   - self-approval by the author → denied;
   - the asset is edited after approval → denied;
   - the jurisdiction is missing → rejected;
   - the platform rule is unknown → held;
   - a synthetic receipt is offered at a gate → rejected.

## 5. What stays synthetic or on HOLD until a qualified reviewer is named

- **Generic Trading's "daily buy/sell signal" feature is on HOLD entirely.** Naming a reviewer is not enough. The terms also require "applicable legal/platform authorization", and none is recorded.
- All `generic-trading` and `tradomo` content, on both WhatsApp and YouTube, is limited to mock and synthetic pipeline runs labelled `"synthetic": true`. That covers no real publication, no real-source claim verification, no CTA destinations and no staging evidence that could count toward T19.
- `zeltafx` may run educational mock content. Any REGULATED-classified item follows the same hold.
- Engineering of the controls in §4 is **not** blocked. It can be built and tested now with fixture principals.

## 6. Human decisions required (all PENDING)

1. The owner names, per affected scope, a qualified human to act as the H0 `release_human`. That person cannot also be the builder or QA for the scope, so neither developer can fill the role for scopes they build or review. The owner also provides externally verifiable evidence of qualification. What counts as "qualified" in each jurisdiction is for qualified human or legal input.
2. The owner states the target jurisdictions and audience geographies for each property.
3. The owner decides whether daily buy/sell signals stay in scope at all, given the authorization requirement.
4. Qualified input decides whether binary-trading education is eligible on WhatsApp Channels and YouTube for the target geographies.
5. The owner confirms ZeltaFx's classification and the niches of RD/MD/L365/FP.
6. The qualified human approves the disclaimer and disclosure text for each property, language and format.
7. L00 and the reviewer accept the §4 controls as the T12/T14 acceptance design.
