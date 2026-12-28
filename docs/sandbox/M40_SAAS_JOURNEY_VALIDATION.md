# Mission 40 — SaaS Journey Validation (Phase F)

Generated: 2026-12-23 · Branch: `development/dec21-home` · Synthetic only · Sandbox, pre-T00

## Validated journeys

Three synthetic client organizations demonstrate the full SaaS onboarding-to-production path. All journeys run on the throwaway Postgres (`bn_proto_test`) + Temporal via `./dev.sh test backend`. Zero real provider requests, zero publications.

### Client M38X — WhatsApp + YouTube Shorts

| Step | Action | Validated |
|---|---|---|
| Onboard | Platform admin creates client `m38x` via `/sandbox/v1/platform/clients` | POST 201, tenant_id assigned |
| Brands | Two brands created: `m38x-one` (WhatsApp), `m38x-two` (YouTube) | Brand policies applied |
| Accounts | WhatsApp channel + YouTube account registered via `/sandbox/v1/accounts` | Vault refs only, no tokens |
| Automations | `whatsapp_educational` + `youtube_short` templates instantiated | Version 1 created, approval pending |
| Approval | Independent approval required (not self-approved) | Separation of duties enforced |
| Schedule | Temporal Schedule created with 30s cadence | Schedule fires autonomously |
| Execution | Content pipeline runs: topic rotation, storyboard, captions, rendering | Mock providers, all PREPARED |
| Output | Runs reach `awaiting_approval` queue | Nothing published |
| Analytics | Per-client usage, runs, media jobs tracked | Cross-client reads refused |

### Client M38Y — Static Graphics + Presenter Video

| Step | Action | Validated |
|---|---|---|
| Onboard | Platform admin creates client `m38y` | POST 201 |
| Brands | `m38y-one` (WhatsApp static), `m38y-two` (YouTube longform presenter) | Different automation types |
| Accounts | Social accounts registered | Vault refs only |
| Automations | `static_graphic` + `youtube_longform_presenter` templates | LangForm: OpenAI script → HeyGen presenter pipeline |
| Execution | Media worker renders separately (durable media jobs via `BN_TEMPORAL_DISPATCH=queue`) | Media worker isolation verified |
| Output | All runs reach approval queue | PREPARED_HELD status |

### Client M38Z — Carousel (Suspended)

| Step | Action | Validated |
|---|---|---|
| Onboard | Platform admin creates client `m38z` | POST 201 |
| Brands | `m38z-one` (WhatsApp carousel) | Single brand |
| Suspension | Client suspended mid-operation | Status change persisted |
| Fire blocked | Next Temporal Schedule fires return `CLIENT_SUSPENDED` | Suspension enforced |
| Other clients | M38X and M38Y continue running during M38Z suspension | Tenant isolation verified |

## Multi-tenancy invariants verified

| Invariant | Test method |
|---|---|
| Tenant data isolation | Each client reads only its own data; cross-tenant queries refused with 403 |
| Brand scope enforcement | Brand-scoped actors see only their brand's resources |
| Per-brand memory isolation | Memory partitioned by brand_id; cross-brand access denied |
| Independent approval | Self-approval rejected; different actor required |
| Suspension propagation | Suspended client's automations stop; others unaffected |
| Usage tracking | Per-client usage counters; no cross-client aggregation |
| Audit trail | Per-client audit log; correlation IDs maintained |
| Zero real provider calls | Asserted from database: 0 non-mock provider requests |
| Zero publications | Asserted from database: 0 published deliverables |

## Journey coverage (against M40 §3)

| SaaS layer | Coverage |
|---|---|
| Platform → Client org | Onboarding via API, lifecycle (active/suspended/archived) |
| Client → Brands | Multi-brand per client, independent policies |
| Brands → Properties | Properties map to social accounts per brand |
| Properties → Accounts | WhatsApp channels, YouTube channels registered |
| Accounts → Automations | Per-account automation templates with approval chain |
| Automations → Content | Topic rotation, pipeline execution, rendering |
| Content → Analytics | Usage, runs, media jobs tracked per client |
| Onboard without code or SQL | All operations via API; no database manipulation |

## Test files

| Test | Focus | Count |
|---|---|---|
| `test_m38_e2e_three_clients.py` | Full 3-client journey with Temporal Schedules | ~15 assertions |
| `test_m39_e2e_scenarios.py` | Scenarios A-E (approval, suspension, recovery, analytics, audit) | 18 tests |
| `test_m39_onboarding.py` | Onboarding flow unit tests | ~12 tests |
| `test_m38_client_maturity.py` | Client lifecycle and maturity model | ~8 tests |

## Limitations

- Journeys are API-only; no UI screenshots in this validation (requires running frontend + Playwright)
- Hindi content not tested (requires real LLM provider)
- Real WhatsApp/YouTube delivery not tested (providers disabled)
- Financial approval and billing flows not live-validated (governance gates)

---
*Synthetic clients only. Not real customer data. Not gate evidence. SANDBOX markers present.*
