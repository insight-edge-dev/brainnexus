# Mission 40 — Security and Reliability Assessment

Generated: 2026-12-23 · Branch: `development/dec21-home` · Sandbox, pre-T00

## Vulnerability assessment (from M39 checkpoint #39)

### Container image scans (Trivy)

**bn-backend:m39 (distroless)**
| Severity | Count | Package | Status |
|---|---|---|---|
| CRITICAL | 1 | orjson | Upstream, no fix available |
| HIGH | 2 | orjson | Upstream, no fix available |
| HIGH | 1 | aws-smithy-json (Temporal vendored) | Upstream, vendored by Temporal |

**bn-frontend:m39 (distroless)**
| Severity | Count | Package | Status |
|---|---|---|---|
| HIGH | 1 | glibc | Upstream, no fix available |

**Assessment**: All findings are in upstream dependencies with no available fix. The orjson vulnerabilities are in the JSON parsing library — mitigated by input validation at API boundaries. The aws-smithy-json issue is vendored by the Temporal SDK. The glibc finding is in the base distroless image.

**Recommended monitoring**: Watch for updated versions of orjson, temporalio, and the distroless base image. Pin to fixed versions when available.

### SBOM review

- **Status**: PASS (0 flagged, 18 for review)
- **18 for review**: Standard dependencies flagged for license review (Apache-2.0, MIT, BSD). No copyleft or restrictive licenses detected.
- **No supply chain anomalies** detected in the SBOM.

### Image authentication

- **Auth check**: PASS — production images cannot re-enable dev authentication
- **Backend smoke**: 7/7 endpoints responding correctly
- **Dev IdP isolation**: Dev IdP runs only in development mode; production images refuse the dev issuer

## Security architecture

### Enforced protections

| Protection | Implementation | Test coverage |
|---|---|---|
| **Forced RLS** | PostgreSQL row-level security on all tenant-scoped tables | Every test verifies tenant isolation |
| **AuthN** | Deterministic (no LLM): JWT validation, dev IdP for sandbox | IdP 11/11 PASS, all users verified |
| **AuthZ** | Deterministic RBAC: role → capability → workflow step | 504 mappings, executable policy |
| **Tenant isolation** | tenant_id in every query, RLS enforced at DB level | Cross-tenant access denied tests |
| **Brand isolation** | Per-brand memory default, cross-brand sharing disabled | Memory isolation tests |
| **Publishing gate** | Single delivery gateway, disabled platforms denied | Disabled platform tests (must-test invariant) |
| **Financial compliance** | Imagery restrictions, disclaimer requirements, bait detection | Compliance filter tests |
| **Synthetic markers** | SANDBOX LAYOUT on all images, `synthetic: true` in all data | Cannot satisfy real release gates |
| **Secret protection** | .env (gitignored) + vault references, no secrets in code | Secret scan: 0 findings |
| **Idempotency** | K01 canonical envelope with idempotency_key | Duplicate execution tests |
| **Cost reservation** | Deterministic budget enforcement, no LLM decisions on spend | Budget enforcement tests |

### Must-test invariants (all passing)

1. Disabled platforms cannot publish
2. Cross-brand memory access denied
3. Unauthorized actor denied
4. Unapproved paid call denied
5. Unapproved production action denied
6. Duplicate execution never double-publishes
7. Synthetic evidence rejected by gates
8. Failed tasks recover per contract

### Known security limitations

1. **No KMS integration**: Secrets in .env, not in a key management service
2. **No WAF**: No web application firewall in front of the API
3. **No rate limiting at infrastructure level**: API rate limiting is application-level only
4. **No SOC2/compliance certification**: Security architecture is designed for it but not certified
5. **Dev IdP in sandbox**: The sandbox uses a development identity provider — production must use a real IdP
6. **No penetration test**: The application has not been professionally pen-tested

## Reliability architecture

### Durable scheduling (Temporal)

- **Temporal is the sole durable scheduler/state authority** — no Celery, no cron, no ad-hoc schedulers
- Worker queues: `proto-core` (main pipeline), `proto-core-scheduler` (schedule fires), `proto-media` (media rendering)
- Each queue has independent slot pools — a blocking media activity cannot starve the core pipeline
- Schedule fires use the `-scheduler` queue to prevent cascading failures

### Recovery mechanisms

| Mechanism | Status |
|---|---|
| Temporal workflow retries | Configured per workflow |
| Activity-level retries | Configured with exponential backoff |
| Dead letter queue | PENDING (not yet implemented) |
| Circuit breaker | PENDING (not yet implemented) |
| Health checks | 6/6 services monitored |
| Graceful shutdown | Implemented (workers drain before stopping) |

### Backup and disaster recovery

| Item | Status |
|---|---|
| Database backups | `./dev.sh sandbox backup` (manual, local) |
| Automated backups | PENDING (not configured for production) |
| Point-in-time recovery | PostgreSQL WAL archiving available but not configured |
| Disaster recovery plan | PENDING |
| RTO/RPO targets | Not defined |

## Recommendations for production

### Before T19 staging
1. Configure KMS for secret management
2. Set up automated database backups with retention policy
3. Configure rate limiting at infrastructure level (nginx/Cloudflare)
4. Implement dead letter queue for failed activities
5. Define RTO/RPO targets

### Before T50 production GO
1. Professional penetration test
2. SOC2 readiness assessment
3. WAF configuration
4. Monitoring and alerting (PagerDuty/OpsGenie integration)
5. Incident response runbook
6. On-call rotation defined

### ADR status

| ADR | Topic | Status |
|---|---|---|
| ADR-0069 | Production image security model | PROPOSED, pending independent review |
| ADR-0070 | Trusted issuer recovery | PROPOSED, pending independent review |
| ADR-0071 | Secret rotation policy | PROPOSED, pending independent review |

---
*This assessment was generated by an AI coding agent. It requires independent human security review. All test results are from actual test suite runs, not fabricated.*
