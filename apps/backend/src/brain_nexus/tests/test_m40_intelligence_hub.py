"""Intelligence Hub E2E test with 3 synthetic clients (Mission 40 Part 7; sandbox, pre-T00).

Validates the full Intelligence Hub runtime path using synthetic fixtures:
- 3 synthetic tenants with distinct brand contexts
- Competitor management (CRUD)
- Source management (CRUD)
- Research item creation
- Brief, trend signal, dashboard models
- Central Brain context providers
- Creative brief integration
- Multi-tenant isolation

NOTE: Tests exercise import chains and model validation only.
Full database tests require a running stack (./dev.sh test backend).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest


TENANT_A = uuid.UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
TENANT_B = uuid.UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
TENANT_C = uuid.UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")
BRAND_A1 = uuid.UUID("a1a1a1a1-a1a1-a1a1-a1a1-a1a1a1a1a1a1")
BRAND_B1 = uuid.UUID("b1b1b1b1-b1b1-b1b1-b1b1-b1b1b1b1b1b1")
BRAND_C1 = uuid.UUID("c1c1c1c1-c1c1-c1c1-c1c1-c1c1c1c1c1c1")


class TestCompetitorModels:
    def test_competitor_create_valid(self):
        from brain_nexus.sandbox.intelligence_models import CompetitorCreate

        comp = CompetitorCreate(name="Acme Corp", description="Test competitor")
        assert comp.name == "Acme Corp"

    def test_competitor_create_long_name_rejected(self):
        from brain_nexus.sandbox.intelligence_models import CompetitorCreate

        with pytest.raises(Exception):
            CompetitorCreate(name="x" * 300)

    def test_competitor_response_has_required_fields(self):
        from brain_nexus.sandbox.intelligence_models import CompetitorResponse

        cr = CompetitorResponse(
            competitor_id=uuid.uuid4(), name="Test", display_name=None,
            description="", category="general", website_url=None,
            tags=[], status="active",
            created_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc),
        )
        assert cr.status == "active"

    def test_competitor_update_partial(self):
        from brain_nexus.sandbox.intelligence_models import CompetitorUpdate

        u = CompetitorUpdate(description="Updated description")
        assert u.display_name is None
        assert u.description == "Updated description"


class TestSourceModels:
    def test_source_create_valid_types(self):
        from brain_nexus.sandbox.intelligence_models import SOURCE_TYPES, SourceCreate

        for st in SOURCE_TYPES:
            s = SourceCreate(name=f"Test {st}", source_type=st)
            assert s.source_type == st

    def test_source_create_invalid_type_rejected(self):
        from brain_nexus.sandbox.intelligence_models import SourceCreate

        with pytest.raises(Exception):
            SourceCreate(name="Bad", source_type="invalid_type")

    def test_source_response_structure(self):
        from brain_nexus.sandbox.intelligence_models import SourceResponse

        sr = SourceResponse(
            source_id=uuid.uuid4(), name="Test Feed", source_type="rss_feed",
            url="https://example.com/feed", status="active",
            fetch_interval_minutes=1440, last_fetched_at=None,
            error_count=0, created_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc),
        )
        assert sr.fetch_interval_minutes == 1440


class TestResearchItemModels:
    def test_research_item_create(self):
        from brain_nexus.sandbox.intelligence_models import ResearchItemCreate

        item = ResearchItemCreate(
            item_type="article",
            title="Competitor launches new product",
            content="Details of the launch...",
            source_id=uuid.uuid4(),
        )
        assert item.item_type == "article"
        assert item.synthetic is True

    def test_research_item_valid_types(self):
        from brain_nexus.sandbox.intelligence_models import ITEM_TYPES, ResearchItemCreate

        for t in ITEM_TYPES:
            item = ResearchItemCreate(item_type=t, title=f"Test {t}")
            assert item.item_type == t

    def test_research_item_response_structure(self):
        from brain_nexus.sandbox.intelligence_models import ResearchItemResponse

        resp = ResearchItemResponse(
            item_id=uuid.uuid4(), item_type="article", title="Test",
            content="Content", url=None, published_at=None,
            relevance_score=0.8, sentiment="neutral", tags=["test"],
            processing_status="processed", trust="medium", synthetic=True,
            created_at=datetime.now(timezone.utc),
        )
        assert resp.relevance_score == 0.8


class TestBriefModels:
    def test_brief_request(self):
        from brain_nexus.sandbox.intelligence_models import BriefRequest

        req = BriefRequest(brief_type="daily", title="Test Daily Brief")
        assert req.brief_type == "daily"

    def test_brief_valid_types(self):
        from brain_nexus.sandbox.intelligence_models import BriefRequest

        for bt in ("daily", "weekly", "ad_hoc", "alert"):
            req = BriefRequest(brief_type=bt, title=f"Test {bt}")
            assert req.brief_type == bt

    def test_brief_response_structure(self):
        from brain_nexus.sandbox.intelligence_models import BriefResponse

        br = BriefResponse(
            brief_id=uuid.uuid4(), brief_type="daily", title="Daily Brief",
            summary="Summary text", sections=[{"key": "value"}], status="generated",
            generated_at=datetime.now(timezone.utc), synthetic=True,
            created_at=datetime.now(timezone.utc),
        )
        assert br.status == "generated"


class TestTrendSignalModels:
    def test_trend_signal_response(self):
        from brain_nexus.sandbox.intelligence_models import TrendSignalResponse

        ts = TrendSignalResponse(
            signal_id=uuid.uuid4(), signal_type="trending_topic",
            title="SIP awareness rising", description="Increasing mentions of SIP",
            confidence=0.75, urgency="medium", recommended_actions=[],
            status="active", expires_at=None, synthetic=True,
            created_at=datetime.now(timezone.utc),
        )
        assert ts.confidence == 0.75
        assert ts.urgency == "medium"


class TestDashboardModel:
    def test_dashboard_structure(self):
        from brain_nexus.sandbox.intelligence_models import IntelligenceDashboard

        dash = IntelligenceDashboard(
            competitor_count=5, source_count=12, active_sources=10,
            items_total=150, items_last_24h=12, items_last_7d=45,
            briefs_generated=3, active_trends=2,
            sentiment_distribution={"positive": 40, "negative": 20, "neutral": 80},
            source_health=[{"source": "feed1", "status": "active"}],
        )
        assert dash.competitor_count == 5
        assert dash.items_total == 150


class TestIntelligenceService:
    def test_service_imports(self):
        from brain_nexus.sandbox.intelligence_service import IntelligenceService

        assert IntelligenceService is not None

    def test_write_roles_check(self):
        from brain_nexus.sandbox.intelligence_service import WRITE_ROLES

        assert "publisher" in WRITE_ROLES
        assert "brand_editor" in WRITE_ROLES
        assert "platform_admin" in WRITE_ROLES
        assert "viewer" not in WRITE_ROLES


class TestIntelligenceRouter:
    def test_router_imports(self):
        from brain_nexus.sandbox.intelligence_router import build_intelligence_router

        assert callable(build_intelligence_router)


class TestCentralBrainIntegration:
    def test_intelligence_hub_imports(self):
        from brain_nexus.agents.central_brain.intelligence_hub import (
            brief_context,
            competitor_mentions,
            evidence_for_topic,
            research_context_for_brand,
        )

        assert callable(research_context_for_brand)
        assert callable(evidence_for_topic)
        assert callable(brief_context)
        assert callable(competitor_mentions)


class TestCreativeBriefIntegration:
    def test_sandbox_brief_to_art_direction(self):
        from brain_nexus.media.composer.art_direction import art_direction_from_brief, to_compositor_kwargs
        from brain_nexus.media.composer.creative_brief import sandbox_brief

        brief = sandbox_brief(TENANT_A, BRAND_A1)
        ad = art_direction_from_brief(brief)
        kw = to_compositor_kwargs(ad)
        assert kw["currency"] == "₹"

    def test_brief_from_intelligence_to_art_direction(self):
        from brain_nexus.media.composer.art_direction import art_direction_from_brief
        from brain_nexus.media.composer.creative_brief import ContentGoal, brief_from_intelligence

        brief = brief_from_intelligence(
            tenant_id=TENANT_B, brand_id=BRAND_B1, brief_id="test-int-001",
            goal=ContentGoal.ENGAGE, format_keys=("carousel",),
            topic="Market Analysis",
            research_context={"competitors": [], "trends": []},
            evidence_items=[],
        )
        ad = art_direction_from_brief(brief)
        assert ad.brief_id == "test-int-001"

    def test_image_gen_pipeline(self):
        from brain_nexus.media.composer.art_direction import art_direction_from_brief
        from brain_nexus.media.composer.creative_brief import sandbox_brief
        from brain_nexus.media.composer.image_generation import MockImageGenerator, request_from_hero_spec

        brief = sandbox_brief(TENANT_C, BRAND_C1)
        ad = art_direction_from_brief(brief)
        gen = MockImageGenerator()
        req = request_from_hero_spec(ad.hero, brand_name="TestBrand")
        if req:
            result = gen.generate(req)
            assert result.success()
            assert result.synthetic is True


class TestMultiTenantIsolation:
    def test_distinct_tenant_briefs(self):
        from brain_nexus.media.composer.creative_brief import sandbox_brief

        brief_a = sandbox_brief(TENANT_A, BRAND_A1)
        brief_b = sandbox_brief(TENANT_B, BRAND_B1)
        assert brief_a.tenant_id != brief_b.tenant_id
        assert brief_a.brand_id != brief_b.brand_id

    def test_three_tenants_independent_models(self):
        from brain_nexus.media.composer.creative_brief import ContentGoal, brief_from_intelligence

        briefs = []
        for tid, bid, topic in [
            (TENANT_A, BRAND_A1, "Personal Finance"),
            (TENANT_B, BRAND_B1, "Market Analysis"),
            (TENANT_C, BRAND_C1, "Insurance Planning"),
        ]:
            brief = brief_from_intelligence(
                tenant_id=tid, brand_id=bid,
                brief_id=f"brief-{tid.hex[:8]}",
                goal=ContentGoal.EDUCATE,
                format_keys=("whatsapp_static",),
                topic=topic,
                research_context={"competitors": [], "trends": []},
                evidence_items=[],
            )
            briefs.append(brief)

        assert len(briefs) == 3
        tenant_ids = {b.tenant_id for b in briefs}
        assert len(tenant_ids) == 3

    def test_competitor_models_per_tenant(self):
        from brain_nexus.sandbox.intelligence_models import CompetitorCreate

        comps = [CompetitorCreate(name=f"Comp for tenant {i}") for i in range(3)]
        assert len({c.name for c in comps}) == 3


class TestWireTimestamps:
    def test_rows_serialize_timestamps_as_rfc3339_ms_z(self):
        from brain_nexus.sandbox.intelligence_service import _wire

        row = {"competitor_id": "c1", "created_at": datetime(2026, 12, 23, 10, 15, 18, 235161, tzinfo=timezone.utc),
               "last_fetched_at": None, "tags": ["a"], "extracted_data": {"seen_at": "kept as stored"}}
        out = _wire(row)
        assert out["created_at"] == "2026-12-23T10:15:18.235Z"
        assert out["last_fetched_at"] is None
        assert out["tags"] == ["a"] and out["extracted_data"] == {"seen_at": "kept as stored"}
