# M40 Section 10 — Workload Simulation

**Date**: 2026-12-23  
**Branch**: `development/dec21-home`  
**Commit**: `55d1c5d`  
**Classification**: SANDBOX / PRE-T00 / SYNTHETIC ONLY

---

## 1. Content Requests

**Total**: 52 content requests (50 pre-existing + 2 created in this session)

| Engine | Count |
|---|---|
| central_brain | 38 |
| sandbox_workflow | 12 |

| Status | Count |
|---|---|
| APPROVAL_PENDING | 38 |
| HELD | 10 |
| DENIED | 2 |

### New requests created in workload simulation:
1. **Central Brain** (request `b7733e8b`): Emergency fund planning for young professionals → status HELD (requires human approval)
2. **Sandbox Workflow** (request `94871649`): Term insurance vs endowment plans → status APPROVAL_PENDING

Both engines correctly require human approval before execution.

## 2. Brain Executions

**Total**: 50 executions

| Status | Count |
|---|---|
| AWAITING_APPROVAL | 16 |
| HELD | 34 |

All 50 executions are in a held/approval state — zero auto-completed without human review.

## 3. Creative Assets

**Total**: 74 creative assets in the system (all synthetic)

## 4. Approval Records

**Total**: 246 approval records (from cockpit snapshot `sources.db:approvals`)

## 5. Decision Cockpit

- **Measures**: 11 operational measures tracked
- **Decision cards**: 50 cards (574 truncated — full dataset available)
- **Activity stream**: VERIFIED status, last activity at 2026-12-23T10:50:35Z
- **Client view**: PREVIEW_NOT_APPROVED (requires human sign-off before client visibility)
- **Exceptions**: 50 exception items tracked

## 6. Automation Runs

**Total**: 0 automation runs (automations exist but none executed — consistent with live-publishing-off policy)

## 7. Idempotency Verification

Both workload test requests required `Idempotency-Key` header — the K01 canonical envelope idempotency requirement is enforced at the API layer. Missing key returns `IDEMPOTENCY_KEY_REQUIRED` error (retryable: false).

## 8. Compliance Summary

- ✓ All content requests require human approval (HELD or APPROVAL_PENDING)
- ✓ Zero auto-completed executions
- ✓ Idempotency keys enforced on all POST requests
- ✓ All assets marked synthetic
- ✓ Client view requires separate approval (PREVIEW_NOT_APPROVED)
- ✓ No live publishing occurred
