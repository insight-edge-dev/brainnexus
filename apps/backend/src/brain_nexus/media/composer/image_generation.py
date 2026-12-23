"""Image generation integration readiness (Mission 40 Part 4; sandbox, pre-T00).

Defines the contract for external image generation (OpenAI DALL-E / similar)
used for hero visuals. The module provides:

* ``ImageGenRequest`` — typed request derived from ``HeroVisualSpec``
* ``ImageGenResult`` — typed result with provenance tracking
* ``MockImageGenerator`` — sandbox mock that records the request and returns
  a synthetic placeholder (SVG geometric pattern)
* ``ImageGeneratorGateway`` — gateway interface; production implementation
  would call ``POST /v1/images/generations`` through the existing provider
  gateway with cost reservation, consent checks and audit trail

All real execution flags are **disabled**. The mock generator always produces
synthetic output clearly labelled ``synthetic: true``. Real image generation
requires: provider API key in vault, cost reservation approval, content policy
gate, and owner authorization — none of which this sandbox enables.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal, Protocol

from brain_nexus.media.composer.art_direction import HeroVisualSpec


class ImageGenModel(str, Enum):
    DALL_E_3 = "dall-e-3"
    DALL_E_2 = "dall-e-2"
    MOCK = "mock"


class ImageGenSize(str, Enum):
    S_1024 = "1024x1024"
    S_1792_1024 = "1792x1024"
    S_1024_1792 = "1024x1792"


@dataclass(frozen=True)
class ImageGenRequest:
    prompt: str
    model: ImageGenModel = ImageGenModel.MOCK
    size: ImageGenSize = ImageGenSize.S_1024
    quality: Literal["standard", "hd"] = "standard"
    style: Literal["vivid", "natural"] = "natural"
    n: int = 1
    brand_id: str = ""
    brief_id: str = ""
    cost_reservation_ref: str = ""
    content_policy_passed: bool = False
    synthetic: bool = True

    def request_hash(self) -> str:
        return hashlib.sha256(
            f"{self.prompt}|{self.model.value}|{self.size.value}|{self.quality}|{self.style}".encode()
        ).hexdigest()[:16]


@dataclass(frozen=True)
class ImageGenResult:
    request_hash: str
    model: str
    prompt: str
    image_bytes: bytes | None = None
    image_url: str = ""
    revised_prompt: str = ""
    provider_id: str = "mock"
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    cost_usd: float = 0.0
    synthetic: bool = True
    error: str = ""

    def success(self) -> bool:
        return not self.error and (self.image_bytes is not None or bool(self.image_url))


class ImageGenerator(Protocol):
    def generate(self, request: ImageGenRequest) -> ImageGenResult: ...
    def available(self) -> bool: ...


def _mock_svg(prompt: str, size: str = "1024x1024") -> bytes:
    w, h = (int(x) for x in size.split("x"))
    ph = hashlib.md5(prompt.encode()).hexdigest()
    c1 = f"#{ph[:6]}"
    c2 = f"#{ph[6:12]}"
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">
  <defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0%" stop-color="{c1}" stop-opacity="0.3"/>
    <stop offset="100%" stop-color="{c2}" stop-opacity="0.3"/>
  </linearGradient></defs>
  <rect width="{w}" height="{h}" fill="#1e293b"/>
  <rect width="{w}" height="{h}" fill="url(#g)"/>
  <circle cx="{w*0.7}" cy="{h*0.3}" r="{min(w,h)*0.2}" fill="{c1}" opacity="0.15"/>
  <circle cx="{w*0.3}" cy="{h*0.7}" r="{min(w,h)*0.15}" fill="{c2}" opacity="0.1"/>
  <text x="{w//2}" y="{h//2}" text-anchor="middle" fill="#94a3b8" font-size="14"
        font-family="sans-serif">MOCK · Hero Visual Placeholder</text>
  <text x="{w//2}" y="{h//2+24}" text-anchor="middle" fill="#64748b" font-size="11"
        font-family="sans-serif">synthetic · not for production</text>
</svg>"""
    return svg.encode("utf-8")


class MockImageGenerator:
    """Sandbox mock: records requests, returns synthetic SVG placeholders."""

    def __init__(self) -> None:
        self._log: list[dict[str, Any]] = []

    def generate(self, request: ImageGenRequest) -> ImageGenResult:
        self._log.append({
            "prompt": request.prompt,
            "model": request.model.value,
            "size": request.size.value,
            "request_hash": request.request_hash(),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })
        svg = _mock_svg(request.prompt, request.size.value)
        return ImageGenResult(
            request_hash=request.request_hash(),
            model=request.model.value,
            prompt=request.prompt,
            image_bytes=svg,
            provider_id="mock",
            synthetic=True,
        )

    def available(self) -> bool:
        return True

    @property
    def log(self) -> list[dict[str, Any]]:
        return list(self._log)


def request_from_hero_spec(
    spec: HeroVisualSpec,
    *,
    brand_name: str = "",
    brief_id: str = "",
    brand_id: str = "",
) -> ImageGenRequest | None:
    """Build an image generation request from a hero visual spec, or None if
    the spec needs no external generation (geometric/pattern fallback)."""
    prompt = spec.image_gen_prompt(brand_name)
    if prompt is None:
        return None
    return ImageGenRequest(
        prompt=prompt,
        model=ImageGenModel.MOCK,
        size=ImageGenSize.S_1024,
        quality="standard",
        style="natural",
        brief_id=brief_id,
        brand_id=brand_id,
        synthetic=True,
    )


__all__ = [
    "ImageGenModel",
    "ImageGenRequest",
    "ImageGenResult",
    "ImageGenSize",
    "ImageGenerator",
    "MockImageGenerator",
    "request_from_hero_spec",
]
