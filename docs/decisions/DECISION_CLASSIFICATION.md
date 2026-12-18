# Pending decision classification (2026-12-18)

A = developer-level technical (decided now and recorded) · B = mandatory engineering governance · C = client/business · D = production activation.
B, C and D keep their approval requirements, and independent work continues around them.

**Basis for working before T00:** the T00 fallback in `TEAM_REQUIREMENTS_TREE_RC3.md` reads "Start sandbox without credentials; do not enable live side effects." T01 and T02 list T00 as a predecessor, and their acceptance needs "exact actual signed scope, command, independent reviewer and artifact proof". So sandbox preparation is permitted, but formal task completion is not (ADR-0021).

## A: decided by the supervising developer (PROVISIONAL-DEV, in `DECISIONS.md`)
| Item | Decision |
|---|---|
| Stack ADR-0001…0009, 0012–0014 | Adopted as the engineering direction. The formal technology lock is T01 (B). |
| ADR-0016 representation | Adopted for drafts and prototypes. Freezing the shared contract is T04 (B). |
| ADR-0017 enforcement design | Adopted. The spend-cap values and INR→credit mapping are C. |
| ADR-0018 design (HMAC + Ed25519) | Adopted for dev. Production key custody and named signers are B. |
| ADR-0019 integration boundary | Import receipts only; no Cloudflare. The final Studio scope is C. |
| ADR-0020 control design | Deterministic approval gate; signals on HOLD. The named reviewer and disclaimers are C. |
| B-18 TLS (ADR-0022) | Trust the system store per command; hash-pinned locks. |
| ADR-0021 prototype isolation, ADR-0023 web stack | Adopted. |
| B-19 Docker disk to D: | The developer can do this (Docker Desktop GUI). |
| B-02 repo privacy | If you own the GitHub repo: set it private and protect `main`. |
| B-14 hours | Each developer states their own availability. |

## B: engineering governance (needs named people; not the AI)
B-01 H0 start acknowledgement (L00 + L06) · B-03 named lane leads · B-04 third independent reviewer · B-05 release approver + backup · B-10 human witness of the 934/934 regression · B-11 out-of-band digest confirmation (release owner) · B-17 the 14 RC2 holds · B-21 T00 signature · T01/T02/T04 acceptance and contract freeze (L00 + L06 verifier).

## C: client/business
B-07 account entitlements (7 WhatsApp, 3 YouTube) · B-12 signed applicability (574 + 53) and **website/website-builder scope** · B-13 communication channels · B-15 Generic Trading display name · B-16/B-26 spend approval, caps and INR→credit mapping · B-22 final Client Studio scope · B-23 qualified regulated-content reviewer, jurisdictions and disclaimers.

## D: production activation (all HOLD)
B-06 staging/production servers (paid) · any spend cap > 0 · live publishing · T19 staging → T47 gate → T50 human GO → T51 canary.

## T00: what you can complete yourself vs. what needs others
| T00 field (`docs/approvals/T00_APPROVAL_PACKAGE.md`) | You (developer) | Needs another authorized person |
|---|---|---|
| A1 H0 start acknowledgement | only if you are L00 | L06 (a second person) |
| A2 repo private + protection | yes (as repo owner) | — |
| A3 lane leads | propose names | each named person accepts |
| A4 third independent reviewer | — | yes |
| A5 release approver + backup | — | yes (must be separate from the makers) |
| A6 digest out of band | — | release owner |
| A7 applicability + website scope | — | client/owner |
| A8 hours | yes (both developers) | — |
| A9 regression witness | yes (a human run or witness) | — |

**Minimum mandatory outstanding decisions to sign T00:** A1 (L00 + L06), A4, A5, A6, A7. Everything else is in your hands.

## Added after the task packs (2026-12-18)
A: ADR-0024 (watchdog process, synthetic notification sink), ADR-0025 (Scope `niche_id`, role on the actor), ADR-0026 (T03 durability via Temporal; no SQLite).
B: query-leaf accountability differs from the task-owning lane (QA501-Q09-04 → L06 for T22; QA501-Q06-01 → L03 for T06); assigning named lane leads must respect this.
B (from spec batch E1): 155 of 185 build tickets have no lane in the reference (all map to T04–T08), and L00 must assign them. BUILD-V4C28 omits T44/T45 (a T47 dependency); BUILD-V4C17 has no QA leaves. Hardening items C-16…C-24 (string caps, ID limits, fence minimum, three money units) are proposed in `docs/spec_analysis/batch_E1_registries_contracts.md` for the T04 freeze.
