"""Structured art direction and hero visual planning (Mission 40 Part 4; sandbox, pre-T00).

An ``ArtDirection`` translates a ``CreativeBrief`` into concrete visual decisions:
colour mood, layout strategy, typography emphasis, hero image specification, and
chart/data visualization style. It is consumed by the compositor and storyboard
builder to produce visually coherent output across all formats in a production run.

``HeroVisualSpec`` describes the planned hero image for a deliverable. When an
external image generator is available (OpenAI DALL-E via ``provider_integration``),
the spec becomes a generation request; otherwise the compositor falls back to
its built-in SVG/geometric patterns.

No external calls are made in this module. All style decisions are deterministic
from the brief and brand style inputs.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.media.composer.creative_brief import ContentGoal, CreativeBrief


class ColorMood(str, Enum):
    WARM = "warm"
    COOL = "cool"
    NEUTRAL = "neutral"
    VIBRANT = "vibrant"
    MUTED = "muted"
    DARK = "dark"


class LayoutStrategy(str, Enum):
    HERO_LEFT = "hero_left"
    HERO_CENTER = "hero_center"
    HERO_RIGHT = "hero_right"
    SPLIT = "split"
    FULL_BLEED = "full_bleed"
    GRID = "grid"
    STACK = "stack"


class TypographyEmphasis(str, Enum):
    HEADLINE_DOMINANT = "headline_dominant"
    BODY_FORWARD = "body_forward"
    DATA_FORWARD = "data_forward"
    BALANCED = "balanced"


class HeroVisualKind(str, Enum):
    GEOMETRIC = "geometric"
    ILLUSTRATION = "illustration"
    CHART = "chart"
    ICON_COMPOSITION = "icon_composition"
    ABSTRACT_PATTERN = "abstract_pattern"
    PHOTO_PLACEHOLDER = "photo_placeholder"


class HeroVisualSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: HeroVisualKind
    description: str = Field(max_length=500)
    prompt_hint: str = Field(default="", max_length=800)
    aspect_ratio: str = Field(default="1:1", pattern=r"^\d+:\d+$")
    dominant_color_role: str = Field(default="primary", max_length=30)
    style_tags: tuple[str, ...] = Field(default=(), max_length=10)
    fallback_to_geometric: bool = True

    def image_gen_prompt(self, brand_name: str = "") -> str | None:
        if self.kind in (HeroVisualKind.GEOMETRIC, HeroVisualKind.ABSTRACT_PATTERN):
            return None
        parts = [self.description]
        if self.prompt_hint:
            parts.append(self.prompt_hint)
        if brand_name:
            parts.append(f"Brand context: {brand_name}")
        parts.append(f"Style: {', '.join(self.style_tags) or 'professional, clean'}")
        parts.append(f"Aspect ratio: {self.aspect_ratio}")
        return ". ".join(parts)


class ChartStyle(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    color_scheme: Literal["brand", "sequential", "diverging", "categorical"] = "brand"
    grid_visible: bool = True
    value_labels: bool = True
    currency: str = Field(default="INR", max_length=3)
    locale: str = Field(default="IN", max_length=5)
    annotation_style: Literal["minimal", "standard", "detailed"] = "standard"


class ArtDirection(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    brief_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
    color_mood: ColorMood
    layout_strategy: LayoutStrategy
    typography: TypographyEmphasis
    hero: HeroVisualSpec
    chart_style: ChartStyle
    accent_position: Literal["left", "top", "bottom", "none"] = "left"
    background_treatment: Literal["solid", "gradient", "pattern", "subtle_texture"] = "gradient"
    card_style: Literal["flat", "elevated", "outlined", "glassmorphism"] = "elevated"
    disclosure_placement: Literal["footer", "overlay", "caption"] = "footer"
    synthetic: bool = True


def _mood_from_goal(goal: ContentGoal) -> ColorMood:
    return {
        ContentGoal.EDUCATE: ColorMood.COOL,
        ContentGoal.ENGAGE: ColorMood.VIBRANT,
        ContentGoal.CONVERT: ColorMood.WARM,
        ContentGoal.RETAIN: ColorMood.NEUTRAL,
        ContentGoal.AWARENESS: ColorMood.VIBRANT,
    }[goal]


def _layout_from_brief(brief: CreativeBrief) -> LayoutStrategy:
    has_chart = any("chart" in k or "data" in k for t in brief.topic_angles for k in t.keywords)
    if has_chart:
        return LayoutStrategy.SPLIT
    if brief.goal == ContentGoal.EDUCATE:
        return LayoutStrategy.STACK
    if brief.goal in (ContentGoal.CONVERT, ContentGoal.AWARENESS):
        return LayoutStrategy.HERO_CENTER
    return LayoutStrategy.HERO_LEFT


def _typography_from_brief(brief: CreativeBrief) -> TypographyEmphasis:
    if brief.goal == ContentGoal.EDUCATE:
        return TypographyEmphasis.BODY_FORWARD
    if brief.goal in (ContentGoal.ENGAGE, ContentGoal.AWARENESS):
        return TypographyEmphasis.HEADLINE_DOMINANT
    return TypographyEmphasis.BALANCED


def _hero_from_brief(brief: CreativeBrief) -> HeroVisualSpec:
    topic = brief.primary_topic()
    has_data_keywords = any(
        k in ("chart", "data", "numbers", "statistics", "growth", "returns")
        for k in topic.keywords
    )
    if has_data_keywords:
        return HeroVisualSpec(
            kind=HeroVisualKind.CHART,
            description=f"Data visualization for {topic.topic}",
            style_tags=("professional", "data-driven", "clean"),
        )
    if brief.goal == ContentGoal.EDUCATE:
        return HeroVisualSpec(
            kind=HeroVisualKind.ICON_COMPOSITION,
            description=f"Educational icon composition for {topic.topic}",
            prompt_hint="Flat design icons arranged in a grid, educational context",
            style_tags=("flat", "educational", "friendly"),
        )
    return HeroVisualSpec(
        kind=HeroVisualKind.GEOMETRIC,
        description=f"Abstract geometric composition for {topic.topic}",
        style_tags=("modern", "professional", "abstract"),
    )


def art_direction_from_brief(brief: CreativeBrief) -> ArtDirection:
    """Deterministic art direction derived from a creative brief."""
    return ArtDirection(
        brief_id=brief.brief_id,
        color_mood=_mood_from_goal(brief.goal),
        layout_strategy=_layout_from_brief(brief),
        typography=_typography_from_brief(brief),
        hero=_hero_from_brief(brief),
        chart_style=ChartStyle(currency=brief.currency, locale=brief.locale),
        accent_position="left" if brief.tone in ("formal", "authoritative") else "top",
        background_treatment="gradient",
        card_style="elevated",
        disclosure_placement="footer" if brief.disclosure_required else "caption",
        synthetic=brief.synthetic,
    )


_PALETTE_DEFAULTS: dict[str, dict[str, str]] = {
    "cool": {"primary": "#1a365d", "accent": "#2b6cb0", "bg": "#f7fafc", "text": "#1a202c"},
    "warm": {"primary": "#c05621", "accent": "#dd6b20", "bg": "#fffaf0", "text": "#1a202c"},
    "vibrant": {"primary": "#6b46c1", "accent": "#d53f8c", "bg": "#faf5ff", "text": "#1a202c"},
    "neutral": {"primary": "#2d3748", "accent": "#4a5568", "bg": "#f7fafc", "text": "#1a202c"},
    "muted": {"primary": "#4a5568", "accent": "#718096", "bg": "#edf2f7", "text": "#2d3748"},
    "dark": {"primary": "#0a1628", "accent": "#2b6cb0", "bg": "#1a202c", "text": "#f7fafc"},
}


def to_compositor_kwargs(ad: ArtDirection) -> dict[str, Any]:
    """Extract kwargs that the HTML compositor templates accept."""
    palette = _PALETTE_DEFAULTS.get(ad.color_mood.value, _PALETTE_DEFAULTS["cool"])
    return {
        "currency": {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£"}.get(
            ad.chart_style.currency, "₹"
        ),
        "locale": ad.chart_style.locale,
        "art_palette": palette,
        "art_layout": ad.layout_strategy.value,
        "art_card_style": ad.card_style,
        "art_bg": ad.background_treatment,
        "art_accent_pos": ad.accent_position,
    }


__all__ = [
    "ArtDirection",
    "ChartStyle",
    "ColorMood",
    "HeroVisualKind",
    "HeroVisualSpec",
    "LayoutStrategy",
    "TypographyEmphasis",
    "art_direction_from_brief",
    "to_compositor_kwargs",
]
