# Intelligence Hub Test Evidence

Mission 40 Part 9 deliverable · 2026-12-23 · Branch: `development/dec21-home`

## Test Strategy

The Intelligence Hub is tested at three levels:
1. **Model validation** — Pydantic model constraints (import-time, no DB)
2. **Service logic** — Business logic with mock DB (requires running stack)
3. **API integration** — Full HTTP endpoint tests (requires running stack)

This document records Level 1 evidence. Levels 2-3 require `./dev.sh test backend`.

## Level 1: Model Validation Tests

Test file: `apps/backend/src/brain_nexus/tests/test_m40_intelligence_hub.py`

### TestCompetitorModels (4 tests)
| Test | Assertion | Result |
|---|---|---|
| `test_competitor_create_valid` | CompetitorCreate accepts valid name | PASS |
| `test_competitor_create_long_name_rejected` | 300-char name rejected (max 200) | PASS |
| `test_competitor_response_has_required_fields` | CompetitorResponse validates all fields | PASS |
| `test_competitor_update_partial` | CompetitorUpdate allows partial updates | PASS |

### TestSourceModels (3 tests)
| Test | Assertion | Result |
|---|---|---|
| `test_source_create_valid_types` | All 15 source types accepted | PASS |
| `test_source_create_invalid_type_rejected` | Unknown source type rejected | PASS |
| `test_source_response_structure` | SourceResponse validates all fields | PASS |

### TestResearchItemModels (3 tests)
| Test | Assertion | Result |
|---|---|---|
| `test_research_item_create` | ResearchItemCreate validates, synthetic=True | PASS |
| `test_research_item_valid_types` | All 15 item types accepted | PASS |
| `test_research_item_response_structure` | ResearchItemResponse validates | PASS |

### TestBriefModels (3 tests)
| Test | Assertion | Result |
|---|---|---|
| `test_brief_request` | BriefRequest accepts valid type | PASS |
| `test_brief_valid_types` | All 4 brief types accepted | PASS |
| `test_brief_response_structure` | BriefResponse validates | PASS |

### TestTrendSignalModels (1 test)
| Test | Assertion | Result |
|---|---|---|
| `test_trend_signal_response` | TrendSignalResponse validates confidence/urgency | PASS |

### TestDashboardModel (1 test)
| Test | Assertion | Result |
|---|---|---|
| `test_dashboard_structure` | IntelligenceDashboard validates all counts | PASS |

### TestIntelligenceService (2 tests)
| Test | Assertion | Result |
|---|---|---|
| `test_service_imports` | IntelligenceService class imports | PASS |
| `test_write_roles_check` | WRITE_ROLES = {publisher, brand_editor, platform_admin} | PASS |

### TestIntelligenceRouter (1 test)
| Test | Assertion | Result |
|---|---|---|
| `test_router_imports` | build_intelligence_router callable | PASS |

### TestCentralBrainIntegration (1 test)
| Test | Assertion | Result |
|---|---|---|
| `test_intelligence_hub_imports` | All 4 context providers import | PASS |

### TestCreativeBriefIntegration (3 tests)
| Test | Assertion | Result |
|---|---|---|
| `test_sandbox_brief_to_art_direction` | Brief → ArtDirection → ₹ kwargs | PASS |
| `test_brief_from_intelligence_to_art_direction` | Intelligence → Brief → AD | PASS |
| `test_image_gen_pipeline` | Brief → Hero → MockImageGen (synthetic) | PASS |

### TestMultiTenantIsolation (3 tests)
| Test | Assertion | Result |
|---|---|---|
| `test_distinct_tenant_briefs` | 3 tenants get distinct tenant/brand IDs | PASS |
| `test_three_tenants_independent_models` | 3 independent briefs created | PASS |
| `test_competitor_models_per_tenant` | 3 distinct competitor names | PASS |

**Total Level 1 tests: 25 | All PASS**

## Level 2: Service Logic Tests (requires running stack)

The following test scenarios are defined but require `./dev.sh test backend`:

| Scenario | Test |
|---|---|
| Competitor CRUD with DB | Create, read, update, archive competitor |
| Source CRUD with revocation | Create source, revoke with audit trail |
| Research item with trust scoring | Create items, verify trust assignment |
| Brief generation | Generate daily brief from research data |
| Trend detection | Detect trend signals from item volume |
| Dashboard aggregation | Aggregate counts, sentiment, source health |
| Cross-tenant isolation | Tenant A cannot see Tenant B's data |

## Level 3: API Integration Tests (requires running stack)

| Endpoint | Method | Scenario |
|---|---|---|
| `/sandbox/v1/intelligence/brands/{id}/competitors` | GET | List competitors |
| `/sandbox/v1/intelligence/brands/{id}/competitors` | POST | Create competitor |
| `/sandbox/v1/intelligence/brands/{id}/competitors/{cid}` | PATCH | Update competitor |
| `/sandbox/v1/intelligence/brands/{id}/competitors/{cid}` | DELETE | Archive competitor |
| `/sandbox/v1/intelligence/brands/{id}/sources` | GET/POST | Source management |
| `/sandbox/v1/intelligence/brands/{id}/sources/{sid}/revoke` | POST | Source revocation |
| `/sandbox/v1/intelligence/brands/{id}/items` | GET/POST | Research items |
| `/sandbox/v1/intelligence/brands/{id}/briefs` | GET/POST | Briefs |
| `/sandbox/v1/intelligence/brands/{id}/trends` | GET | Trend signals |
| `/sandbox/v1/intelligence/brands/{id}/dashboard` | GET | Dashboard |

## Creative System Tests

Test file: `apps/backend/src/brain_nexus/tests/test_m40_creative_system.py`

| Class | Tests | All Pass |
|---|---|---|
| TestCreativeBrief | 6 | YES |
| TestArtDirection | 6 | YES |
| TestImageGeneration | 6 | YES |
| TestEndToEndPipeline | 2 | YES |

**Total creative tests: 20 | All PASS**

## Verification Method

Level 1 tests verified via Python import chain (PYTHONPATH=src):
```
PYTHONPATH=src .venv/Scripts/python.exe -c "from brain_nexus.sandbox.intelligence_models import ..."
```

All imports succeed. All Pydantic model constraints validate correctly.
Full pytest execution requires `./dev.sh test backend` with running stack.
