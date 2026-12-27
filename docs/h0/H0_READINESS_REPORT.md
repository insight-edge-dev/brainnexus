# BRAIN NEXUS 5.0.2-RC4 — H0 Engineering Readiness Report

> **Current status (2026-12-18): see `H0_READINESS_MATRIX.md`** (requirement-by-requirement, preflight-checked) and `H0_CLIENT_READINESS_REPORT.md` (client summary). This report is kept as the 2026-12-17 record.

Prepared 2026-12-17 by an AI coding agent for L00/L06 review (session 2 update). **Unsigned. Not a human attestation.** An AI agent produced and ran everything below, so none of it counts as independent evidence.

## Disposition
**ENGINEERING READINESS: PARTIAL.** The workstation environment is ready for mock/no-spend engineering, the specification analysis of current-authority files is complete, and the T01/T02/T04 packs are drafted. Formal task start is still gated on **T00** (human-signed intake: B-01…B-05, B-21). **PRODUCTION: HOLD. Live/paid: OFF.**

## 1. Facts verified
| Item | Result | Evidence |
|---|---|---|
| Inner frozen RC4 archive digest | `19ae96c8…7497` matches the companion file and the owner digest in the envelope; out-of-band confirmation PENDING (B-11) | RELEASE_VERIFICATION.md §1 |
| Release manifest | 489/489 hashes PASS | evidence/01_verify_directory.log |
| Exact 302-file candidate | PASS before and after regression | evidence/02, evidence/linux/ |
| **Official regression (Linux, WSL2 Ubuntu 26.04.1, native ext4, fresh candidate, unmodified scripts)** | **934/934 PASS, exit 0** on run 3: Python 733 tests across 15 suites OK, Node portal 32, guarded demo 66, UI probes 2, pricing parity 101, verify_tree PASS | RELEASE_VERIFICATION.md §4, evidence/linux/ |
| Earlier Linux runs | Run 1 failed (ffmpeg missing); run 2 failed (distro Node has no TS stripping). Both are kept as evidence, and neither candidate directory was reused. | evidence/linux_run1_missing_ffmpeg/, evidence/linux_run2_distro_node_no_strip_types/ |
| Windows run | 926/934; 8 host-specific errors (path separators, symlink privilege). Superseded by the Linux run; findings F1–F4 recorded. | RELEASE_VERIFICATION.md §2–3 |
| Registry counts | 627 (574+53), 52 tasks (44+8), 185 tickets, 65 agents, 185 capabilities, 34 workflows, 24 contracts, 504 role mappings, 46 UI criteria; **all match** | SPEC_COUNTS_VERIFIED.json |
| Client scope | 840 WA (168 motion) + 180 Shorts + 24 long-form = 1,044; matches | CLIENT_SCOPE_MAPPING.json |
| Production sequence | T19 → T47 → T50 → T51, T48 later | DEPENDENCY_GRAPH.json |
| OpenAPI V501 | 52 paths, 52 operations, all POST `/v501/<verb>`; no component schemas, no typed errors | private task pack T04, item 4 |

## 2. Environment (workstation, development only)
WSL2 (kernel 6.18.58.1) + Ubuntu 26.04.1 at `D:\WSL\Ubuntu` · Docker Desktop 4.103.0 / Engine 29.10.2 / Compose v5.8.1, hello-world PASS · Python 3.12.10 (python.org, user scope; 3.15.3 untouched) · uv 0.13.17 · Node 26.15.0 on Windows, official Node v22.23.5 for Linux verification · ffmpeg 8.0.1 in Ubuntu. Local stack draft `infra/compose/compose.dev.yml` (Postgres16+pgvector, Temporal dev server, Garage) is validated and **not started**, with all ports bound to 127.0.0.1. Details: ENVIRONMENT_INVENTORY.json.

## 3. Document precedence (established)
1. Envelope status records: these supersede **only** distribution/device labels and client planning wording.
2. RC4 corrective overlay (closeout, gate status, requirements index/addendum, `corrective_files/` which override baseline runtime files).
3. RC3 requirements tree + closure contract (627 requirements; complete embedded registries).
4. V5.0.1 effective baseline.
5. RC1–RC3 overlays and V3–V5.0 editions: history only.

## 4. Deliverables index
docs/h0: RELEASE_VERIFICATION.md · ENVIRONMENT_INVENTORY.json · TEAM_ALLOCATION.csv · TASK_ALLOCATION.csv · TICKET_MAPPING.csv · REQUIREMENTS_TRACEABILITY.json · REQUIREMENTS_APPLICABILITY.json (unsigned) · DEPENDENCY_GRAPH.json · CRITICAL_PATH.md · CAPACITY_ASSESSMENT.md · ARCHITECTURE_ASSESSMENT.md · CLIENT_SCOPE_MAPPING.json · INTEGRATION_READINESS.md · BLOCKERS_REGISTER.csv (26 rows, 23 open) · COMMUNICATION_STATUS.md · RECOVERY_ASSESSMENT.md · MISSION_72_EXECUTION_PLAN.md · REVIEW_STATUS.md · SPEC_INVENTORY.csv + SPEC_COVERAGE.json · evidence/.
Private task packs: T01_TECHNOLOGY_LOCK.md · T02_REPOSITORY_BOOTSTRAP.md · T04_CANONICAL_API_CONTRACTS.md. docs/prompts: DEVELOPER_1_PROMPTS.md · DEVELOPER_2_PROMPTS.md. Private analysis (`docs/spec_analysis/README.md`): batches A (contracts/API), B (runtime core), C (client/growth/UI), D (gates/evidence/tests).

## 5. Key findings requiring human decision
1. **Independent review gap (B-04):** two developers cannot satisfy the distinct-reviewer rules (second L06 reviewer, separate T50 approver). The RC3 review and RC4 disposition were also AI-performed, so IR-01…IR-09 remain pending independent re-review (COV-03).
2. **No private remote (B-02):** local Git only.
3. **Stack:** Temporal is the sole durable scheduler; LangGraph only inside activities; no Celery; Valkey deferred; Garage replaces MinIO in local dev (B-20, ADR-0012).
4. **Contracts (B-25):** K02–K16 have no machine schemas (net-new typing); representation conflicts must be settled in a T04 ADR before freeze.
5. **Client Studio stack (B-22):** the reference Studio is Next.js/Cloudflare D1, which is outside the Bible stack. Decide whether to re-implement it or import receipts only.
6. **Regulated financial claims (B-23):** two trading properties need a qualified human reviewer, and none is named.
7. **Website/SEO scope:** pending confirmation. There is no builder API, domains and GSC access are unknown, and the analytics tools conflict (GA4/PostHog vs GA4/Matomo). The proposal keeps website OFF with isolation proof.
8. **Spend (B-16, B-26):** spend caps are 0; OpenAI stays a disabled/mock adapter. The pricing figures are planning-only and have two sources: the registry tools estimate (~INR 144k/month) and the Studio Premium quote (INR 212k/month for 10 cells). Neither is approved.
9. **Capacity:** 44 mandatory tasks exceed two-person 72 h capacity by about 2×. The plan targets contracts plus a synthetic vertical slice, and T19+ is honestly HELD.

## 6. Coverage honesty
Of 489 reference files, all **208 current-authority files have been reviewed** (169 READ_FULL total, 36 READ_PARTIAL, 7 machine-indexed). The 277 NOT_REVIEWED files are historical editions or overlay history. READ_PARTIAL files (e.g. the 4 MB Master Specification, the OpenAPI JSONs, the large logs and fixtures) were read structurally and their scope is stated per file in docs/spec_analysis. AI analysis supplements the mandatory human review and does not replace it.

## 7. Signatures
L00: PENDING · L06: PENDING · Second independent reviewer: PENDING · Release owner: PENDING. H0 start UTC: NOT ACKNOWLEDGED.
