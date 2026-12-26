"""Research-driven creative brief (Mission 40 Part 4; sandbox, pre-T00).

A ``CreativeBrief`` bridges the Intelligence Hub's research data into actionable
creative direction for a content production run. The brief aggregates:

* Competitor landscape from ``intelligence_hub.research_context_for_brand``
* Audience context from brand memory
* Topic evidence from ``intelligence_hub.evidence_for_topic``
* Trend signals from active intelligence

The brief feeds directly into ``ArtDirection`` (art_direction.py) and from there
into the production pipeline (``ProductionScript`` / ``ProductionRequest``).

No external calls; all data comes from the tenant-scoped Intelligence Hub tables
or brand memory. Synthetic briefs for sandbox testing carry ``synthetic: true``.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ContentGoal(str, Enum):
    EDUCATE = "educate"
    ENGAGE = "engage"
    CONVERT = "convert"
    RETAIN = "retain"
    AWARENESS = "awareness"


class AudienceSegment(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    label: str = Field(max_length=80)
    description: str = Field(max_length=300)
    pain_points: tuple[str, ...] = Field(default=(), max_length=10)
    interests: tuple[str, ...] = Field(default=(), max_length=10)
    tone_preference: Literal["formal", "conversational", "authoritative", "friendly"] = "conversational"


class CompetitorInsight(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(max_length=100)
    positioning: str = Field(default="", max_length=300)
    content_gaps: tuple[str, ...] = Field(default=(), max_length=10)
    differentiation_angles: tuple[str, ...] = Field(default=(), max_length=10)


class TopicAngle(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    topic: str = Field(max_length=120)
    angle: str = Field(max_length=300)
    evidence_refs: tuple[str, ...] = Field(default=(), max_length=20)
    keywords: tuple[str, ...] = Field(default=(), max_length=15)
    trending: bool = False
    trend_confidence: float = Field(default=0.0, ge=0.0, le=1.0)


class CreativeBrief(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    brief_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
    tenant_id: UUID
    brand_id: UUID
    created_at: datetime

    goal: ContentGoal
    format_keys: tuple[str, ...] = Field(min_length=1, max_length=10)

    topic_angles: tuple[TopicAngle, ...] = Field(min_length=1, max_length=10)
    audience: AudienceSegment
    competitors: tuple[CompetitorInsight, ...] = Field(default=(), max_length=10)

    tone: Literal["formal", "conversational", "authoritative", "friendly", "inspirational"] = "conversational"
    language: str = Field(default="en", pattern=r"^[a-z]{2}(-[A-Z]{2})?$")
    currency: str = Field(default="INR", max_length=3)
    locale: str = Field(default="IN", max_length=5)

    brand_voice_notes: str = Field(default="", max_length=500)
    disclosure_required: bool = True

    source_refs: tuple[str, ...] = Field(default=(), max_length=50)
    synthetic: bool = True

    def primary_topic(self) -> TopicAngle:
        return self.topic_angles[0]

    def has_competitor_context(self) -> bool:
        return len(self.competitors) > 0

    def has_trending_topic(self) -> bool:
        return any(t.trending for t in self.topic_angles)


def brief_from_intelligence(
    *,
    tenant_id: UUID,
    brand_id: UUID,
    brief_id: str,
    goal: ContentGoal,
    format_keys: tuple[str, ...],
    topic: str,
    research_context: dict[str, Any],
    evidence_items: list[dict[str, Any]],
    audience_label: str = "General audience",
    audience_description: str = "",
    language: str = "en",
    currency: str = "INR",
    locale: str = "IN",
    synthetic: bool = True,
) -> CreativeBrief:
    """Build a brief from Intelligence Hub context providers' output."""
    competitors = []
    for c in research_context.get("competitors", []):
        gaps = []
        for t in research_context.get("trends", []):
            if t.get("signal_type") == "content_gap":
                gaps.append(t.get("description", ""))
        competitors.append(CompetitorInsight(
            name=c.get("name", ""),
            positioning=c.get("description", "")[:300],
            content_gaps=tuple(gaps[:10]),
        ))

    evidence_refs = []
    keywords = set()
    for item in evidence_items:
        if item.get("id"):
            evidence_refs.append(str(item["id"]))
        for tag in item.get("tags", []):
            keywords.add(tag)

    trending = any(
        t.get("signal_type") in ("trending_topic", "viral_content", "emerging_trend")
        for t in research_context.get("trends", [])
    )
    trend_conf = max(
        (t.get("confidence", 0.0) for t in research_context.get("trends", [])
         if t.get("signal_type") in ("trending_topic", "viral_content", "emerging_trend")),
        default=0.0,
    )

    topic_angle = TopicAngle(
        topic=topic,
        angle=f"Research-informed coverage of {topic}",
        evidence_refs=tuple(evidence_refs[:20]),
        keywords=tuple(sorted(keywords)[:15]),
        trending=trending,
        trend_confidence=trend_conf,
    )

    audience = AudienceSegment(
        label=audience_label,
        description=audience_description or f"Target audience for {topic} content",
    )

    return CreativeBrief(
        brief_id=brief_id,
        tenant_id=tenant_id,
        brand_id=brand_id,
        created_at=datetime.now(timezone.utc),
        goal=goal,
        format_keys=format_keys,
        topic_angles=(topic_angle,),
        audience=audience,
        competitors=tuple(competitors[:10]),
        tone="conversational",
        language=language,
        currency=currency,
        locale=locale,
        source_refs=tuple(evidence_refs[:50]),
        synthetic=synthetic,
    )


def sandbox_brief(
    tenant_id: UUID,
    brand_id: UUID,
) -> CreativeBrief:
    """Pre-built synthetic brief for sandbox testing."""
    return CreativeBrief(
        brief_id="sandbox-brief-001",
        tenant_id=tenant_id,
        brand_id=brand_id,
        created_at=datetime.now(timezone.utc),
        goal=ContentGoal.EDUCATE,
        format_keys=("whatsapp_static", "carousel"),
        topic_angles=(
            TopicAngle(
                topic="Compound Interest",
                angle="Educational explainer showing the power of compounding over time",
                keywords=("SIP", "mutual funds", "compounding", "long-term"),
            ),
        ),
        audience=AudienceSegment(
            label="Young professionals",
            description="25-35 year old professionals beginning their investment journey",
            pain_points=("Information overload", "Fear of market volatility", "Not knowing where to start"),
            interests=("Wealth building", "Financial independence", "Passive income"),
            tone_preference="friendly",
        ),
        competitors=(
            CompetitorInsight(
                name="Competitor A",
                positioning="Budget-focused financial education",
                content_gaps=("No visual explainers", "Text-heavy content"),
                differentiation_angles=("Visual storytelling", "Data-driven charts"),
            ),
        ),
        tone="friendly",
        language="en",
        currency="INR",
        locale="IN",
        brand_voice_notes="Accessible, jargon-free, encouraging",
        synthetic=True,
    )


__all__ = [
    "AudienceSegment",
    "CompetitorInsight",
    "ContentGoal",
    "CreativeBrief",
    "TopicAngle",
    "brief_from_intelligence",
    "sandbox_brief",
]
