# Brain Nexus — Incident Response Runbook

Mission 40 Lane J deliverable · 2026-12-23 · Sandbox, pre-T00

**Status**: DRAFT — requires independent security review before production use.

## 1. Severity Classification

| Level | Name | Response Time | Examples |
|---|---|---|---|
| SEV-1 | Critical | 15 min | Data breach, unauthorized publication, authentication bypass |
| SEV-2 | High | 1 hour | Service outage, provider credential exposure, RLS bypass |
| SEV-3 | Medium | 4 hours | Degraded performance, partial feature failure, failed health check |
| SEV-4 | Low | 24 hours | Non-critical bug, cosmetic issue, documentation gap |

## 2. Immediate Response (all severity levels)

### Step 1: Assess and classify
- Determine severity level using the table above
- Identify affected tenants, brands, and services
- Record the incident start time

### Step 2: Contain
- If data exposure: immediately revoke affected credentials/sessions
- If unauthorized publication: trigger manual takeover fence for affected brands
- If authentication issue: rotate affected keys; if severe, halt the IdP
- If RLS bypass: immediately set `app.current_tenant` to a non-existent UUID
  and investigate before restoring service

### Step 3: Notify
- SEV-1/2: Page on-call engineer and engineering lead immediately
- SEV-3: Notify engineering team via team channel
- SEV-4: Create ticket for next business day

## 3. Service-Specific Procedures

### Authentication failure
```
1. Check IdP health: ./dev.sh idp status
2. Verify JWKS endpoint accessibility
3. Check token validation logs for rejection reasons
4. If IdP down: restart with ./dev.sh idp up
5. If compromised: rotate client secret in vault, restart
```

### Database issues
```
1. Check connection pool: ./dev.sh health
2. Verify PostgreSQL health: pg_isready
3. Check RLS policies: SELECT * FROM pg_policies
4. If data corruption: restore from backup (./dev.sh sandbox restore)
5. Never delete the persistent database (bn_sandbox_dev)
```

### Temporal worker failure
```
1. Check worker health: ./dev.sh workers status
2. Check proto-core queue depth
3. Check proto-media queue depth
4. Restart workers: ./dev.sh workers restart all
5. Check for stuck workflows in Temporal UI (:8233)
```

### Provider gateway failure
```
1. Provider adapters ship disabled — verify gateway.ready_for_real_run=false
2. Check circuit breaker state: provider_gateway.circuit_state()
3. If rate limited: wait for retry window (Retry-After header)
4. If authentication error: verify vault reference is valid
5. Never expose or log provider API keys
```

### Unauthorized publication attempt
```
1. Verify publishing gate: live publishing OFF
2. Check T47/T50/T51 gate status
3. Trigger manual takeover fence for affected brand(s)
4. Review audit log for the publication attempt
5. Verify evidence gate rejected synthetic evidence
```

## 4. Communication Templates

### Internal (SEV-1/2)
```
INCIDENT: [title]
SEVERITY: SEV-[1/2]
STARTED: [timestamp]
AFFECTED: [tenants/brands/services]
STATUS: [investigating/contained/resolved]
ACTIONS: [steps taken]
NEXT UPDATE: [time]
```

### External (if client data affected)
```
Subject: Security Incident Notification

We identified [description] affecting [scope].
The issue was [contained/resolved] at [time].
[What we did to address it].
[What we're doing to prevent recurrence].
```

## 5. Post-Incident

### Required for all SEV-1/2
1. Incident timeline (5-why root cause analysis)
2. Remediation actions with owners and deadlines
3. Prevention measures
4. Post-mortem review meeting within 48 hours
5. Update this runbook if gaps discovered

### Evidence preservation
- Preserve all logs for the incident window
- Preserve audit log entries (append-only, cannot be modified)
- Preserve database state if relevant (pg_dump)
- Never modify evidence during investigation

## 6. Contact List

| Role | Responsibility | Contact |
|---|---|---|
| On-call engineer | First responder | PENDING (not assigned) |
| Engineering lead | Escalation point | PENDING |
| Security lead | Security incidents | PENDING |
| Data protection officer | Data breach notification | PENDING |

## 7. Recovery Checklist

- [ ] Root cause identified and documented
- [ ] Affected credentials rotated
- [ ] Affected sessions revoked
- [ ] Service health verified (./dev.sh health)
- [ ] All 8 must-test invariants re-verified
- [ ] Audit log integrity verified
- [ ] No data leakage confirmed
- [ ] Post-mortem scheduled
- [ ] Preventive measures implemented
- [ ] Runbook updated with lessons learned

## 8. References

- Security audit: `docs/sandbox/M40_SECURITY_AND_RELIABILITY.md`
- Must-test invariants: `AGENTS.md` §Must-test
- RLS catalog: `test_b96_rls_catalog.py`
- Audit log: `core/audit.py`
- Manual takeover: `core/takeover.py`
- Evidence gate: `core/evidence.py`
- Production gate: T19 → T47 → T50 → T51 → T48

---
*This runbook requires independent security review before production use.
Contact information is PENDING assignment. All procedures assume sandbox
environment; production procedures need additional validation.*
