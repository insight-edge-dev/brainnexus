"""Tests for the layered creative system (Mission 40 Part 4; sandbox, pre-T00).

Covers: creative briefs, art direction, hero visual planning, image generation
readiness, and the full brief-to-art-direction pipeline.
"""

from __future__ import annotations

import uuid

import pytest


class TestCreativeBrief:
    def test_sandbox_brief_is_synthetic(self):
        from brain_nexus.media.composer.creative_brief import sandbox_brief

        tid, bid = uuid.uuid4(), uuid.uuid4()
        brief = sandbox_brief(tid, bid)
        assert brief.synthetic is True
        assert brief.tenant_id == tid
        assert brief.brand_id == bid

    def test_sandbox_brief_has_topic(self):
        from brain_nexus.media.composer.creative_brief import sandbox_brief

        brief = sandbox_brief(uuid.uuid4(), uuid.uuid4())
        assert len(brief.topic_angles) >= 1
        assert brief.primary_topic().topic == "Compound Interest"

    def test_sandbox_brief_has_audience(self):
        from brain_nexus.media.composer.creative_brief import sandbox_brief

        brief = sandbox_brief(uuid.uuid4(), uuid.uuid4())
        assert brief.audience.label == "Young professionals"
        assert len(brief.audience.pain_points) > 0

    def test_sandbox_brief_has_competitor(self):
        from brain_nexus.media.composer.creative_brief import sandbox_brief

        brief = sandbox_brief(uuid.uuid4(), uuid.uuid4())
        assert brief.has_competitor_context()
        assert brief.competitors[0].name == "Competitor A"

    def test_brief_from_intelligence(self):
        from brain_nexus.media.composer.creative_brief import (
            ContentGoal,
            brief_from_intelligence,
        )

        brief = brief_from_intelligence(
            tenant_id=uuid.uuid4(),
            brand_id=uuid.uuid4(),
            brief_id="test-brief-001",
            goal=ContentGoal.EDUCATE,
            format_keys=("whatsapp_static",),
            topic="Mutual Fund Basics",
            research_context={
                "competitors": [{"name": "Comp X", "description": "Budget advisor"}],
                "trends": [
                    {"signal_type": "trending_topic", "description": "SIP awareness rising", "confidence": 0.8}
                ],
            },
            evidence_items=[
                {"id": "ev-001", "tags": ["SIP", "mutual-funds"]},
                {"id": "ev-002", "tags": ["investing", "beginners"]},
            ],
        )
        assert brief.synthetic is True
        assert brief.primary_topic().trending is True
        assert brief.primary_topic().trend_confidence == 0.8
        assert brief.has_competitor_context()
        assert len(brief.source_refs) == 2

    def test_brief_currency_locale(self):
        from brain_nexus.media.composer.creative_brief import sandbox_brief

        brief = sandbox_brief(uuid.uuid4(), uuid.uuid4())
        assert brief.currency == "INR"
        assert brief.locale == "IN"


class TestArtDirection:
    def test_art_direction_from_brief(self):
        from brain_nexus.media.composer.art_direction import art_direction_from_brief
        from brain_nexus.media.composer.creative_brief import sandbox_brief

        brief = sandbox_brief(uuid.uuid4(), uuid.uuid4())
        ad = art_direction_from_brief(brief)
        assert ad.brief_id == brief.brief_id
        assert ad.synthetic is True

    def test_color_mood_from_goal(self):
        from brain_nexus.media.composer.art_direction import ColorMood, art_direction_from_brief
        from brain_nexus.media.composer.creative_brief import ContentGoal, sandbox_brief

        brief = sandbox_brief(uuid.uuid4(), uuid.uuid4())
        assert brief.goal == ContentGoal.EDUCATE
        ad = art_direction_from_brief(brief)
        assert ad.color_mood == ColorMood.COOL

    def test_chart_style_carries_currency(self):
        from brain_nexus.media.composer.art_direction import art_direction_from_brief
        from brain_nexus.media.composer.creative_brief import sandbox_brief

        brief = sandbox_brief(uuid.uuid4(), uuid.uuid4())
        ad = art_direction_from_brief(brief)
        assert ad.chart_style.currency == "INR"
        assert ad.chart_style.locale == "IN"

    def test_to_compositor_kwargs(self):
        from brain_nexus.media.composer.art_direction import art_direction_from_brief, to_compositor_kwargs
        from brain_nexus.media.composer.creative_brief import sandbox_brief

        brief = sandbox_brief(uuid.uuid4(), uuid.uuid4())
        ad = art_direction_from_brief(brief)
        kw = to_compositor_kwargs(ad)
        assert kw["currency"] == "₹"
        assert kw["locale"] == "IN"

    def test_hero_spec_for_educational_content(self):
        from brain_nexus.media.composer.art_direction import HeroVisualKind, art_direction_from_brief
        from brain_nexus.media.composer.creative_brief import sandbox_brief

        brief = sandbox_brief(uuid.uuid4(), uuid.uuid4())
        ad = art_direction_from_brief(brief)
        assert ad.hero.kind in (HeroVisualKind.ICON_COMPOSITION, HeroVisualKind.CHART,
                                HeroVisualKind.GEOMETRIC)
        assert ad.hero.fallback_to_geometric is True

    def test_disclosure_placement(self):
        from brain_nexus.media.composer.art_direction import art_direction_from_brief
        from brain_nexus.media.composer.creative_brief import sandbox_brief

        brief = sandbox_brief(uuid.uuid4(), uuid.uuid4())
        ad = art_direction_from_brief(brief)
        assert ad.disclosure_placement == "footer"


class TestImageGeneration:
    def test_mock_generator_produces_svg(self):
        from brain_nexus.media.composer.image_generation import ImageGenRequest, MockImageGenerator

        gen = MockImageGenerator()
        req = ImageGenRequest(prompt="Test hero image for financial education")
        result = gen.generate(req)
        assert result.success()
        assert result.synthetic is True
        assert result.image_bytes is not None
        assert b"<svg" in result.image_bytes
        assert b"MOCK" in result.image_bytes

    def test_mock_generator_logs_requests(self):
        from brain_nexus.media.composer.image_generation import ImageGenRequest, MockImageGenerator

        gen = MockImageGenerator()
        gen.generate(ImageGenRequest(prompt="Test 1"))
        gen.generate(ImageGenRequest(prompt="Test 2"))
        assert len(gen.log) == 2
        assert gen.log[0]["prompt"] == "Test 1"

    def test_request_from_hero_spec_geometric_returns_none(self):
        from brain_nexus.media.composer.art_direction import HeroVisualKind, HeroVisualSpec
        from brain_nexus.media.composer.image_generation import request_from_hero_spec

        spec = HeroVisualSpec(kind=HeroVisualKind.GEOMETRIC, description="Abstract pattern")
        assert request_from_hero_spec(spec) is None

    def test_request_from_hero_spec_illustration(self):
        from brain_nexus.media.composer.art_direction import HeroVisualKind, HeroVisualSpec
        from brain_nexus.media.composer.image_generation import request_from_hero_spec

        spec = HeroVisualSpec(
            kind=HeroVisualKind.ILLUSTRATION,
            description="Financial education illustration",
            prompt_hint="Flat design with coins and charts",
            style_tags=("flat", "educational"),
        )
        req = request_from_hero_spec(spec, brand_name="TestBrand", brief_id="brief-001")
        assert req is not None
        assert req.synthetic is True
        assert "Financial education" in req.prompt
        assert req.brief_id == "brief-001"

    def test_request_hash_deterministic(self):
        from brain_nexus.media.composer.image_generation import ImageGenRequest

        r1 = ImageGenRequest(prompt="same prompt")
        r2 = ImageGenRequest(prompt="same prompt")
        assert r1.request_hash() == r2.request_hash()

    def test_mock_always_available(self):
        from brain_nexus.media.composer.image_generation import MockImageGenerator

        assert MockImageGenerator().available() is True


class TestEndToEndPipeline:
    def test_brief_to_art_direction_to_compositor_kwargs(self):
        from brain_nexus.media.composer.art_direction import art_direction_from_brief, to_compositor_kwargs
        from brain_nexus.media.composer.creative_brief import sandbox_brief

        brief = sandbox_brief(uuid.uuid4(), uuid.uuid4())
        ad = art_direction_from_brief(brief)
        kw = to_compositor_kwargs(ad)
        assert "currency" in kw
        assert "locale" in kw
        assert "art_palette" in kw
        assert "art_layout" in kw
        assert "art_card_style" in kw
        assert "art_bg" in kw
        assert "art_accent_pos" in kw
        palette = kw["art_palette"]
        assert "primary" in palette
        assert "accent" in palette
        assert "bg" in palette
        assert "text" in palette

    def test_brief_to_hero_to_image_gen(self):
        from brain_nexus.media.composer.art_direction import art_direction_from_brief
        from brain_nexus.media.composer.creative_brief import sandbox_brief
        from brain_nexus.media.composer.image_generation import MockImageGenerator, request_from_hero_spec

        brief = sandbox_brief(uuid.uuid4(), uuid.uuid4())
        ad = art_direction_from_brief(brief)
        req = request_from_hero_spec(ad.hero, brand_name="TestBrand")
        gen = MockImageGenerator()
        if req is not None:
            result = gen.generate(req)
            assert result.success()
            assert result.synthetic is True
        else:
            assert ad.hero.fallback_to_geometric is True
