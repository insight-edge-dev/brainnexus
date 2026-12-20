# Remaining requirements matrix (Batch 9 lane 2; sandbox, pre-T00)

Machine view: `docs/sandbox/REMAINING_REQUIREMENTS.csv` (one row per non-executable capability, using its
`docs/h0/TICKET_MAPPING.csv` ticket ID, plus the workflow/gate holds and the Batch 9 lane 2 items). Every row has a
`classification` column with one of six values: **Completed and tested** · **Implemented but not live-validated** ·
**Technically incomplete** · **Blocked by external authorization** · **Disabled by scope** · **Pending formal
acceptance**. Nothing here is VERIFIED or production complete; a named independent reviewer is still required.

**Counts after B9 lane 2:** 61/65 roles and **137/185** capabilities executable in the sandbox (B8: 61/65, 135/185).
New pairs: A16 C019 (W11 step 3, format `claim_ledger`) and A33 C101 (W15 step 1, format `whatsapp_invite`).
No remaining capability is *technically incomplete*: each of the 48 needs an external decision, authorization or scope.

## Roles not executable (4): Blocked by external authorization

| Role | Capabilities | Exact blocker |
|---|---|---|
| A07 Competitive Intelligence | C010 | RC4 W02/W05 give A07 no step (`supportingWorkflows` only); adding one invents a responsibility (owner/L00 routing decision). Also needs a permitted public reference retrieval connector (entitlement unknown) and a real owned-content index. |
| A30 Discovery Optimization | C055, C100, C110 | No step in W08/W12/W14/W16. Needs native CTR/query/discovery data (no authorized analytics). C110 is Telegram (disabled by scope). |
| A31 Audience Development | C061, C086, C092, C095, C104 | No step in W12/W15. Needs native performance and an approved brand profile/cadence. C086/C092/C104 are Instagram/Facebook/Telegram (disabled by scope). |
| A32 Community Intelligence | C012, C054, C084, C091, C098, C107, C116 | W12 step 6 is NOT_REACHED: step 5 has no publication confirmation (live publishing OFF, T50/T51). No authorized feedback ingestion (`analytics.native_b8e.FeedbackSource` ships disabled; synthetic fixtures cannot stand in for audience feedback). Not built as another unreachable handler. Four capabilities are on disabled platforms. |

## Capabilities not executable (48)

| Group | Capabilities | Classification | Exact dependency |
|---|---|---|---|
| Disabled platforms | 31 Instagram/Facebook/X/Telegram (C080–C094, C104–C119) | Disabled by scope | Client scope: SEO/X/IG/Telegram OFF, Facebook EXCLUDED; no connector, no activation. Deny proof: publish gate `PLATFORM_DISABLED`, routing tests. |
| Website | C120, C123, C124, C128, C129 | Blocked by external authorization | Website scope PENDING (`CONFIRM_WEBSITE_OFF`): owner decision. |
| Publishing / live | C102 (WhatsApp adapter), C053 (live stream) | Blocked by external authorization | Live publishing OFF; T47/T50/T51 pending; stream entitlement + vault key absent. |
| Supporting roles | C010, C055, C061, C095, C100 | Blocked by external authorization | Owner routing decision (no RC4 step) + native data / approved brand profile. |
| Post-publication | C012, C054, C098 | Blocked by external authorization | Publication confirmation (T50/T51) + authorized feedback ingestion; C054/C098 account feature eligibility. |
| Evidence-source dependent | C097, C099 | Blocked by external authorization | Authorized news/trend connector (C097); publication records and a WhatsApp W11 route decision (C099; W11 runs on `article`). |

## Batch 9 lane 2 items

| Requirement | Classification | Evidence / remaining dependency |
|---|---|---|
| BUILD-C019 A16 Source claim ledger | Completed and tested | `skills_b9b_claims`, `test_b9b_claims` (W11 `claim_ledger` only; C038 stays the default; W06 keeps C038). |
| BUILD-C101 A33 Cross-platform invite | Completed and tested | `skills_b9b_journey`, `test_b9b_capabilities`. Real use needs a GO post approval by a named human and ACTIVE destination/link-rule entries (human actions). Never sends. |
| QA501-Q06-03 semantic claim mapping | Completed and tested | `claims_b8b_semantic` (deterministic; embedding confirmation only for a VERIFIED non-synthetic space: none exists). Thresholds are sandbox defaults, not owner policy. |
| QA501-Q06-04 W10/W11 claims wiring | Implemented but not live-validated | W10 A43 C034 + W11 A16 C038 wired (deterministic path tested); model assistance not live-validated (real cap 0). |
| CA44-C064..CA44-C079 google_seo isolation | Pending formal acceptance | Deny-state/isolation proof tests added; the rule requires *approved* isolation evidence (L00 + reviewer). |

## Workflow and gate holds

| Requirement | Classification | Exact blocker | Next action |
|---|---|---|---|
| T19 / T47 / T50 / T51 | Blocked by external authorization | No independent staging evidence and no named human GO. W25 step 6 is a request only; step 7 is BLOCKED. | L06 staging, then a named human |
| W12 steps 5–6 | Blocked by external authorization | Publication is manual or blocked (live OFF). Step 6 is not reached. | T50/T51 |
| W13 | Blocked by external authorization | Step 5 needs an independent human; deploy HELD (website); google_seo isolation evidence awaits approval. | human + sign isolation evidence |
| W15 | Blocked by external authorization | No ACTIVE destination, consent or link-rule entries; no GO post approval for C101. Step 6 is prepare-only. | human registry entries |
| W31 | Blocked by external authorization | Plans, gateway and invoice policy are PENDING_OWNER. | owner decisions |
| W34 | Blocked by external authorization | T19/T47/T50/T51/T48 are PENDING. | independent gates |
| RP-W21-DOMAIN-PROMPT-REVIEW | Pending formal acceptance | ON in the sandbox profile (RC4 `teamDecisions[Q01]`); OFF in staging/production until the ADR is accepted. | owner/L00 ADR |
| RP-W08-W09-DESCRIPTION-REFERENCES | Pending formal acceptance | Opt-in (`scenarios/runner.py` reads the step-1 script under C058/C021). | accept C057 in the runner, then `SANDBOX_DEFAULT_ON` |
