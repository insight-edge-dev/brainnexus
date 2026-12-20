# Remaining requirements matrix (Batch 8 lane E; sandbox, pre-T00)

Machine view: `docs/sandbox/REMAINING_REQUIREMENTS.csv` (one row per non-executable capability, using its
`docs/h0/TICKET_MAPPING.csv` ticket ID, plus the workflow/gate holds). Nothing here is VERIFIED or production
complete; independent review is still required.

**Counts after B8-E:** 61/65 roles and **135/185** capabilities executable in the sandbox (B7 baseline 61/65, 124/185).

## Roles not executable (4)

| Role | Capabilities | Exact blocker | Kind |
|---|---|---|---|
| A07 Competitive Intelligence | C010 | Owns no step (`supportingWorkflows` W02/W05). Needs a permitted public reference retrieval connector (disabled, entitlement unknown) and a real owned-content index. | external |
| A30 Discovery Optimization | C055, C100, C110 | Owns no step (`supportingWorkflows` W08/W12/W14/W16). Needs native CTR/query/discovery data. C110 is Telegram (disabled). | external + owner routing |
| A31 Audience Development | C061, C086, C092, C095, C104 | Owns no step (`supportingWorkflows` W12/W15). Needs native performance and an approved brand profile/cadence. C086/C092/C104 are Instagram/Facebook/Telegram. | external + owner routing |
| A32 Community Intelligence | C012, C054, C084, C091, C098, C107, C116 | W12 step 6 is NOT_REACHED: step 5 has no publication confirmation (live publishing OFF). No authorized feedback ingestion; the interface `analytics.native_b8e.FeedbackSource` ships disabled. Four capabilities are on disabled platforms. | external |

## Capabilities not executable (50)

| Group | Capabilities | Status | Blocker | Kind |
|---|---|---|---|---|
| Disabled platforms | 31 Instagram/Facebook/X/Telegram capabilities (C080–C094, C104–C119; includes A30 C110, A31 C086/C092/C104, A32 C084/C091/C107/C116) | BLOCKED | The platform is disabled. No connector and no activation exist. | external |
| Website | C120, C123, C124, C128, C129 | BLOCKED | Website scope is PENDING (`CONFIRM_WEBSITE_OFF`). | external |
| Publishing / live | C102 (WhatsApp adapter), C053 (live stream) | BLOCKED | Live publishing is OFF and T50/T51 are pending. Stream entitlement and key are absent. | external |
| Post-publication / supporting roles | C010, C012, C054, C055, C061, C095, C098, C100 | BLOCKED | See the roles table above. | external |
| Evidence-source dependent | C097 (breaking update), C099 (weekly highlights) | BLOCKED | No authorized news/trend connector. W11 runs on `article`, while C099 is WhatsApp. No publication records exist. | external |
| Claims (Lane B) | C019 | HELD | B6 decision: the claim ledger lives in C038. A routing decision is needed. | technical |
| Implementable later | C101 (W15 WhatsApp invite) | NOT_STARTED | Can be built fail-closed as a W15 step-1 variant (needs an approved post reference and an ACTIVE destination entry). Not done in this time box. | technical |

## Workflow and gate holds

| Requirement | Status | Exact blocker | Next action |
|---|---|---|---|
| T19 / T47 / T50 / T51 | HELD | No independent staging evidence and no named human GO. W25 step 6 is a request only; step 7 is BLOCKED. | L06 staging, then a named human |
| W12 steps 5–6 | HELD | Publication is manual or blocked (live OFF). Step 6 is not reached. | T50/T51 |
| W13 | HELD | Step 5 needs an independent human. Deploy is HELD (website). The `google_seo` disposition is `PROPOSED_DISABLED_ISOLATION_PROOF_REQUIRED`: analysis of caller records only. | human + isolation proof |
| W15 | HELD | No ACTIVE destination, consent or link-rule entries. Step 6 is prepare-only. | human registry entries |
| W31 | HELD | Plans, gateway and invoice policy are PENDING_OWNER. | owner decisions |
| W34 | HELD | T19/T47/T50/T51/T48 are PENDING. | independent gates |
| RP-W21-DOMAIN-PROMPT-REVIEW | IMPLEMENTED | ON in the sandbox profile (RC4 `teamDecisions[Q01]`). OFF in staging/production until the ADR is accepted. | owner/L00 ADR |
| RP-W08-W09-DESCRIPTION-REFERENCES | IMPLEMENTED (opt-in) | Opt-in, because `scenarios/runner.py` reads the step-1 script under C058/C021. | Accept C057 in the runner, then add it to `SANDBOX_DEFAULT_ON` |
