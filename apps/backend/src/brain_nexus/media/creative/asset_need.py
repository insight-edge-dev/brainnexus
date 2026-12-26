"""What a creative brief needs from a real provider (Mission 44, operator OP-11, beyond RC4; sandbox, pre-T00).

The contract between the creative engine, which knows what a piece needs, and the generation service, which may ask a
provider for it. A need authorizes nothing: every request still passes the sole provider gateway with its activation,
budget, consent and idempotency checks, and the result returns as a verified ``provider_media.ProviderInput``.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class AssetNeed(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    need_id: str = Field(pattern=r"^(art|say|pres|roll):[a-z0-9_]{1,40}$")  # stable for the same brief: part of the request key
    role: Literal["artwork", "narration", "presenter", "b_roll"]  # b_roll: a silent moving clip, without words in it
    unit_id: str | None = Field(default=None, pattern=r"^u[0-9]{2}$")  # None: the whole piece
    purpose: Literal["hero", "scene", "infographic", "thumbnail", "b_roll", "voice_over", "presenter"]
    text: str = Field(min_length=1, max_length=4000)  # artwork: the picture prompt; otherwise the exact spoken words
    language: Literal["en", "hi"] | None = None  # spoken roles only
    width: int | None = Field(default=None, ge=256, le=4096)  # wanted frame; the service picks a supported size
    height: int | None = Field(default=None, ge=256, le=4096)
    max_seconds: int | None = Field(default=None, ge=1, le=600)
    required: bool = True  # False: the piece is still acceptable without it, so it goes first when the budget is short


__all__ = ["AssetNeed"]
