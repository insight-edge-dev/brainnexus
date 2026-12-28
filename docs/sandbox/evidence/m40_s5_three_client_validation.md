# Mission 40 Section 5: Three-Client Intelligence E2E Validation

## Date: 2026-12-23
## Branch: development/dec21-home

## Clients

| Client | Token | Tenant | Brand | Roles |
|--------|-------|--------|-------|-------|
| Operator | BN_SANDBOX_TOKEN | tenant-synthetic-1 | brand-synthetic-a | publisher, sandbox_approver |
| Demo | BN_SANDBOX_DEMO_TOKEN | tenant-synthetic-1 | brand-demo-synthetic | publisher, brand_editor |
| Approver | BN_SANDBOX_APPROVER_TOKEN | tenant-synthetic-1 | brand-synthetic-a | publisher, sandbox_approver |

## Intelligence Hub Data Per Brand

### brand-synthetic-a (Operator)
- Competitors: 1 (Acme Corp, active)
- Sources: 2 (TechCrunch active, TechCrunch Feed revoked)
- Research Items: 2
- Briefs: 1
- Active Trends: 0

### brand-demo-synthetic (Demo)
- Competitors: 1 (Demo Rival Corp)
- Sources: 0 (source creation attempted)
- Research Items: 1
- Briefs: 0
- Active Trends: 0

## Cross-Brand Isolation Tests

| Test | Expected | Actual | Status |
|------|----------|--------|--------|
| Operator → demo brand competitors | SCOPE_DENIED | SCOPE_DENIED | PASS |
| Demo → operator brand competitors | SCOPE_DENIED | SCOPE_DENIED | PASS |
| Operator → demo brand dashboard | SCOPE_DENIED | SCOPE_DENIED | PASS |
| Demo → operator brand dashboard | SCOPE_DENIED | SCOPE_DENIED | PASS |
| Approver → operator brand dashboard | Accessible (same brand) | Accessible | PASS |
| Operator runs only show operator brand | Yes | Yes (W02 + W03 from S4) | PASS |
| Demo runs only show demo brand | Yes | Yes (W03 from S5 + prior) | PASS |

## Research Executions

### Operator Brand — W03 (Section 4)
- Execution: `1df03887-c0b3-4737-ad25-780bad665020`
- Status: AWAITING_APPROVAL
- 2 opportunities scored and queued

### Operator Brand — W02 (Section 4)
- Execution: `d23ae854-95b7-48eb-ba0a-417409fd7224`
- Status: AWAITING_APPROVAL
- 4 records validated, 1 baseline computed

### Demo Brand — W03 (Section 5)
- Execution: `eefe07c9-...`
- Status: HELD (PENDING_EVIDENCE)
- 1 signal submitted with single source → verification requires 2+ supporting sources → correctly HELD
- Route to W04 manual evidence (correct pipeline behavior)

## Conclusion

Multi-client Intelligence Hub isolation is enforced through:
1. **Authentication**: Dev tokens bind actor to tenant+brand
2. **Authorization**: `authorize_brand()` checks scope
3. **RLS**: PostgreSQL forced RLS on all 8 Intelligence Hub tables
4. **API-level**: All endpoints require brand_id matching authenticated scope
5. **Central Brain**: Research executions are brand-scoped and cannot cross brands
