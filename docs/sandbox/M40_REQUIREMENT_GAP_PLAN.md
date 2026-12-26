# Mission 40 — Requirement Gap Plan

Generated: 2026-12-23 · Branch: `development/dec21-home` · Sandbox, pre-T00

## Gap summary

From the traceability matrix (1,217 triples across 658 unique requirements):

| Gap category | Triples | Unique reqs | Action required |
|---|---|---|---|
| Pending formal acceptance | 480 | 444 | Implementation or acceptance testing |
| Blocked by external authorization | 190 | 32 | Provider accounts + credentials |
| Disabled by scope | 160 | 40 | Client scope decision |
| Implemented but not live-validated | 18 | 8 | Real provider testing |

## Priority 1: Implementation gaps (444 requirements)

The 444 requirements in "Pending formal acceptance" fall into these categories:

### A. Registry-defined but not yet coded (~200)
These requirements have registry entries (role, capability, workflow mappings) but no implementation code path. They need:
- Code implementation in the appropriate module
- Unit tests with positive and negative cases
- Integration tests exercising the full pipeline
- Traceability update when implemented

### B. Coded but not formally tested (~150)
These have partial code paths but incomplete test coverage. They need:
- Targeted test writing for missing branches
- Negative/boundary tests
- Contract compliance verification
- Updated classification in traceability matrix

### C. Governance/process gaps (~94)
These require human actions that cannot be automated:
- Independent reviewer assignment (T47)
- Named human GO decision (T50)
- Canary deployment authorization (T51)
- Client-approved scope expansion
- Financial approval for real provider spending

## Priority 2: External authorization (32 requirements)

These are blocked by real provider account access:

| Provider | Requirements blocked | What's needed |
|---|---|---|
| YouTube Data API | 12 | OAuth2 credentials, channel ownership verification |
| WhatsApp Business API | 10 | Business account, API token, phone number verification |
| OpenAI API | 5 | API key, billing account |
| Avatar/TTS providers | 3 | API keys, avatar consent |
| Image generation | 2 | API key, content policy review |

**Action**: Follow the Real Provider Validation Plan (`M40_REAL_PROVIDER_VALIDATION_PLAN.md`) when authorization is granted.

## Priority 3: Scope decisions (40 requirements)

These are disabled because the platform is OFF in the current client scope:

| Platform | Requirements | Current status |
|---|---|---|
| Instagram | 10 | OFF |
| Facebook | 8 | OFF |
| X (Twitter) | 7 | OFF |
| Telegram | 5 | OFF |
| LinkedIn | 4 | OFF |
| Website/SEO | 3 | OFF |
| Other platforms | 3 | OFF |

**Action**: No code action — these activate when the client scope expands. The disabled adapters exist and ship in disabled state.

## Priority 4: Live validation (8 requirements)

These 18 triples (8 unique requirements) have passing sandbox tests but have never processed a real provider response:

1. **C025**: Thumbnail concept selection — works with synthetic concepts, needs real provider image input
2. **C028**: Video pacing analysis — works with synthetic storyboards, needs real video metrics
3. **C040**: Analytics aggregation — works with synthetic data, needs real YouTube Analytics API data
4. **C041**: Cross-platform analytics — same as above
5. **C089**: Provider receipt verification — works with synthetic receipts, needs real delivery receipts
6. **C112**: Quota tracking — works with synthetic quota data, needs real API quota responses
7. **C134**: WhatsApp delivery confirmation — works with mock gateway, needs real Business API webhook
8. **C156**: YouTube upload receipt — works with mock, needs real upload response

**Action**: Each can be validated with a single controlled real API call per the Provider Validation Plan.

## Execution roadmap

### Immediate (can be done without external dependencies)
- Write missing unit tests for the ~150 coded-but-untested requirements
- Complete negative/boundary test coverage for the 34 partial capabilities
- Document the 3 partial contracts with full error schemas
- Add failure path tests for the 6 workflows missing them

### Requires human action
- Assign independent reviewer (T47)
- Obtain named human GO (T50)
- Set up provider accounts and credentials
- Approve cost budgets for real provider testing
- Decide on scope expansion for disabled platforms

### Requires infrastructure
- Production domain and DNS
- SSL certificates
- KMS/secret management (replace .env)
- Monitoring/alerting (connect Grafana to production metrics)
- Load testing infrastructure

## Tracking

Gap resolution should be tracked in:
- `TRACEABILITY_MATRIX.csv` — update classification when requirements move
- `TASK_ALLOCATION.csv` — update task status when tasks progress
- `CURRENT_STATUS.md` — high-level status updates
- Individual task evidence files in `docs/evidence/`

---
*This is a planning document. It identifies gaps honestly and does not claim any requirement is complete unless the traceability matrix shows it as "Implemented and tested" with actual test evidence.*
