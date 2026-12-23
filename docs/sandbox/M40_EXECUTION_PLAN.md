# Mission 40 — Execution Plan

> Created 2026-12-23. AI-run, sandbox, pre-T00. Not gate evidence.

## Verified baseline

- Branch: `development/dec21-home` at `f7e9c9e`
- DB: `0036_rc4_gaps` (persistent, `bn_sandbox_dev`)
- Stack: 6/6 healthy, IdP 11/11 PASS, workers in-process
- C: drive: 56 GB free, Docker VHDX ~34 GB
- Baseline demo: 6 content types generated (whatsapp, shorts, longform, static, carousel, presenter)

## Baseline quality findings

| Format | Technical | Visual quality |
|---|---|---|
| Static (1080x1080) | Correct dims, contrast, safe areas | Plain white, text-only, no visual interest |
| WhatsApp (1080x1080) | Correct, amber accent bar | Minimal, no background or graphics |
| Carousel (5 slides) | Numbering, contact sheet, sequence | Same plain layout per slide |
| Shorts video (1080x1920) | H.264 High, 30fps, AAC, 17.2s | Scene stills are plain text cards |
| Longform video (1920x1080) | H.264 High, 30fps, AAC, 72s | Scene stills are plain text cards |
| Thumbnails | Correct dims (9:16, 16:9) | Extremely sparse, no visual appeal |

## Execution order and dependency graph

```
Phase A (baseline)  ──────────────────────► DONE
     │
Phase B (baseline outputs) ───────────────► DONE
     │
     ├──► Lane C (creative/static quality) ─┐
     │                                       │
     ├──► Lane A (RC4 partial capabilities) ─┤
     │                                       │
     ├──► Lane F (UI audit + improvements)  ─┤
     │                                       │
     ├──► Lane J (security/reliability)     ─┤
     │                                       │
     └──► Phase C (product audit)           ─┤
                                             │
Phase H (provider validation plan) ──────────┤  (documentation, no deps)
                                             │
Integration + contracts regen ◄──────────────┘
     │
Phase E (improved output benchmark) ─────────┐
     │                                       │
Phase F (SaaS journey validation) ───────────┤
     │                                       │
Phase G (workload simulation) ───────────────┤
     │                                       │
Final regression + checkpoint ◄──────────────┘
```

## Lane assignments (sequential, resource-aware)

### Round 1 — Parallel (2-3 lanes)

**Lane C: Creative intelligence and static content quality**
- Add professional layout families with gradient backgrounds
- Implement brand-aware color palettes
- Typography hierarchy improvements
- Financial infographic layouts
- Carousel storytelling progression
- Thumbnail compositions
- Video scene card improvements
- _Acceptance: improved outputs visibly better than baseline; contrast and safe-area checks still pass_

**Phase C: Product completeness audit**
- Audit 34 partial capabilities individually
- Map 21 partial contracts
- Audit A32 (sole non-executable role)
- Create PRODUCT_COMPLETENESS_AUDIT.md and PRODUCT_FEATURE_MATRIX.csv
- _Acceptance: every requirement, capability, contract accounted for_

**Phase H: Provider validation plan** (documentation only)
- Create M40_REAL_PROVIDER_VALIDATION_PLAN.md
- Per-provider activation checklist
- Cost estimates where rates are known
- _Acceptance: operator can read and act without further questions_

### Round 2 — After Round 1

**Lane A: RC4 completion and contracts**
- Implement missing runtime entry points for partial capabilities
- Add proposed routing for capabilities needing L00 acceptance
- Audit and improve contract schemas
- _Acceptance: partial count reduced; each remaining partial has a documented blocker_

**Lane B: Central Brain audit**
- Verify A32 implementation status
- Audit 44 non-executable capabilities
- Improve orchestration paths
- _Acceptance: all 65 roles and 185 capabilities individually accounted for_

**Lane F: Professional UI improvements**
- Inspect actual rendered pages with Playwright
- Fix broken navigation, blank screens, placeholder panels
- Improve empty/loading/error states
- _Acceptance: screenshots of key pages; no broken journeys_

### Round 3 — Integration

**Lane D: Video production improvements**
- Improved scene cards for video timeline
- Better subtitle rendering
- Contact sheet generation
- _Acceptance: improved video stills; no regression_

**Lane E: Brand intelligence**
- Brand kit model and storage
- Brand-aware rendering pipeline
- ElevenLabs voice configuration model
- _Acceptance: brand settings reach production workflows_

**Lane G: Automation Studio**
- Verify no-code automation configuration
- Schedule fire verification
- _Acceptance: schedule fires autonomously in throwaway test_

**Lane I: Analytics and content quality**
- Content quality assessment model
- Performance intelligence fixtures
- _Acceptance: quality score computation; analytics rendered_

**Lane J: Security and reliability**
- Vulnerability assessment review
- SBOM license review items
- Production config preparation
- _Acceptance: documented mitigations for each finding_

### Round 4 — Final

- Phase E: improved output benchmark (26 deliverables)
- Phase F: SaaS journey validation (3 synthetic clients)
- Phase G: workload simulation
- Final regression
- Checkpoint 40

## Resource guardrails

- Heavy regressions: sequential only
- Media renders: bounded (small dims for benchmarks)
- Disk threshold: pause heavy work below 30 GB
- RAM: monitor, reduce concurrency under pressure
- No unapproved cleanup

## Expected artifacts

1. `docs/sandbox/M40_EXECUTION_PLAN.md` (this file)
2. `docs/sandbox/M40_BASELINE_OUTPUT_REVIEW.md`
3. `docs/sandbox/PRODUCT_COMPLETENESS_AUDIT.md`
4. `docs/sandbox/PRODUCT_FEATURE_MATRIX.csv`
5. `docs/sandbox/M40_REQUIREMENT_GAP_PLAN.md`
6. `docs/sandbox/M40_OUTPUT_QUALITY_REPORT.md`
7. `docs/sandbox/M40_REAL_PROVIDER_VALIDATION_PLAN.md`
8. `docs/sandbox/M40_PROGRESS_AND_RESUME.md`
9. `docs/sandbox/M40_CAPACITY_AND_PERFORMANCE.md`
10. `docs/sandbox/M40_SECURITY_AND_RELIABILITY.md`
11. `docs/sandbox/M40_CLOSURE.md`
12. Updated PRODUCT_TESTING_GUIDE.md
13. Updated TRACEABILITY_MATRIX.csv
14. Updated requirement-level status
15. Baseline and improved output galleries in `.local/m40/output-lab/`
16. Local preview HTML gallery
