"""Compositor template coverage tests (Mission 40, sandbox, pre-T00).

Verifies all 12 template functions produce valid HTML pages and the
compose_creative dispatcher routes correctly.
"""

from __future__ import annotations

import pytest

from brain_nexus.media.render.compositor.templates import (
    TEMPLATE_REGISTRY,
    carousel_content,
    carousel_cover,
    carousel_data,
    carousel_takeaway,
    compose_creative,
    editorial_news,
    premium_infographic,
    scene_body,
    scene_disclosure,
    scene_end,
    scene_title,
    step_explanation,
    thumbnail_bold,
)


PALETTE = {"primary": "#1a365d", "accent": "#2b6cb0", "bg": "#f7fafc", "text": "#1a202c"}


class TestAllTemplatesProduceHTML:
    """Every template must return a complete HTML page (doctype + closing tag)."""

    def test_editorial_news(self) -> None:
        html = editorial_news(headline="Test Headline")
        assert "<!DOCTYPE html>" in html
        assert "</html>" in html
        assert "Test Headline" in html

    def test_premium_infographic(self) -> None:
        html = premium_infographic(title="Infographic Title")
        assert "<!DOCTYPE html>" in html
        assert "Infographic Title" in html

    def test_premium_infographic_with_metrics(self) -> None:
        html = premium_infographic(
            title="Metrics",
            metrics=[{"label": "ROI", "value": "12%"}, {"label": "CAGR", "value": "8%"}],
        )
        assert "ROI" in html
        assert "12%" in html

    def test_step_explanation(self) -> None:
        html = step_explanation(
            title="Steps",
            steps=[{"title": "Step 1", "text": "Do this"}, {"title": "Step 2", "text": "Then that"}],
        )
        assert "<!DOCTYPE html>" in html
        assert "Step 1" in html
        assert "Do this" in html

    def test_thumbnail_bold(self) -> None:
        html = thumbnail_bold(headline="Thumbnail")
        assert "<!DOCTYPE html>" in html
        assert "Thumbnail" in html

    def test_thumbnail_bold_with_badge(self) -> None:
        html = thumbnail_bold(headline="Test", badge="NEW", variant="dark")
        assert "NEW" in html

    def test_carousel_cover(self) -> None:
        html = carousel_cover(title="Cover", subtitle="Sub")
        assert "<!DOCTYPE html>" in html
        assert "Cover" in html

    def test_carousel_content(self) -> None:
        html = carousel_content(heading="Content", body="Body text")
        assert "<!DOCTYPE html>" in html
        assert "Content" in html
        assert "Body text" in html

    def test_carousel_data(self) -> None:
        html = carousel_data(heading="Data Slide", chart_svg="<svg></svg>")
        assert "<!DOCTYPE html>" in html
        assert "Data Slide" in html

    def test_carousel_takeaway(self) -> None:
        html = carousel_takeaway(heading="Key Takeaways", takeaways=["Save early", "Diversify"])
        assert "<!DOCTYPE html>" in html
        assert "Save early" in html
        assert "Diversify" in html

    def test_scene_title(self) -> None:
        html = scene_title(text="Scene Title")
        assert "<!DOCTYPE html>" in html
        assert "Scene Title" in html

    def test_scene_body(self) -> None:
        html = scene_body(text="Scene body text")
        assert "<!DOCTYPE html>" in html
        assert "Scene body text" in html

    def test_scene_end(self) -> None:
        html = scene_end(text="Thank you")
        assert "<!DOCTYPE html>" in html
        assert "Thank you" in html

    def test_scene_disclosure(self) -> None:
        html = scene_disclosure(text="Not financial advice")
        assert "<!DOCTYPE html>" in html
        assert "Not financial advice" in html


class TestPalettePassthrough:
    """Templates must accept and use custom palette colors."""

    def test_editorial_palette(self) -> None:
        html = editorial_news(headline="Test", palette=PALETTE)
        assert PALETTE["primary"] in html

    def test_infographic_palette(self) -> None:
        html = premium_infographic(title="Test", palette=PALETTE)
        assert PALETTE["primary"] in html

    def test_scene_title_palette(self) -> None:
        html = scene_title(text="Test", palette=PALETTE)
        assert PALETTE["primary"] in html

    def test_carousel_content_palette(self) -> None:
        html = carousel_content(heading="Test", body="B", palette=PALETTE)
        assert PALETTE["primary"] in html


class TestComposeCreativeDispatcher:
    """compose_creative must route to the correct template function."""

    def test_registry_has_12_entries(self) -> None:
        assert len(TEMPLATE_REGISTRY) == 12

    def test_dispatch_editorial(self) -> None:
        html = compose_creative("editorial_news", headline="Dispatch Test")
        assert "Dispatch Test" in html

    def test_dispatch_scene_body(self) -> None:
        html = compose_creative("scene_body", text="Dispatched")
        assert "Dispatched" in html

    def test_dispatch_unknown_raises(self) -> None:
        with pytest.raises(ValueError, match="Unknown template"):
            compose_creative("nonexistent_template")

    def test_all_registry_keys_callable(self) -> None:
        for name, fn in TEMPLATE_REGISTRY.items():
            assert callable(fn), f"Registry entry {name!r} is not callable"


class TestSceneLabels:
    """Scene templates accept scene_label for video scene numbering."""

    def test_scene_title_label(self) -> None:
        html = scene_title(text="Title", scene_label="Scene 1 of 4")
        assert "Scene 1 of 4" in html

    def test_scene_body_label(self) -> None:
        html = scene_body(text="Body", scene_label="Scene 2 of 4")
        assert "Scene 2 of 4" in html

    def test_scene_end_label(self) -> None:
        html = scene_end(text="End", scene_label="Scene 3 of 4")
        assert "Scene 3 of 4" in html

    def test_scene_disclosure_label(self) -> None:
        html = scene_disclosure(text="Disclosure", scene_label="Scene 4 of 4")
        assert "Scene 4 of 4" in html
