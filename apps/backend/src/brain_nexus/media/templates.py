"""Brand template profiles: palette, typography, safe areas per format (Batch 9 lane 4, sandbox, pre-T00).

* The built-in ``sandbox.template.v1`` is always available and is ``SANDBOX_NOT_BRAND_APPROVED``: the sandbox palette,
  Pillow's bundled Aileron (CC0 per the designer; owner licence review PENDING) and the existing per-format safe areas.
* Owner-supplied profiles come from a JSON file named by ``BN_BRAND_TEMPLATES_FILE`` (kept outside Git). Fonts there
  must be files under ``BN_BRAND_FONTS_DIR``, pinned by sha256 and declared with an open licence from
  ``OPEN_FONT_LICENCES``; a font that is missing, mismatched or not openly licensed is refused (the profile still
  loads, with the default font and a recorded problem).
* **Approval is never made by code.** A profile's status is ``APPROVED_BY_HUMAN_RECORD`` only when its JSON entry carries
  a complete ``human_approval`` record (approver principal, approver kind ``human``, approval reference, timestamp)
  whose approver differs from the profile author (no self-approval). This module has no function that writes an
  approval; the API exposes templates read-only. Anything incomplete stays ``PENDING_HUMAN_APPROVAL`` and renders with
  the "NOT BRAND APPROVED" label.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

TEMPLATES_FILE_ENV = "BN_BRAND_TEMPLATES_FILE"
FONTS_DIR_ENV = "BN_BRAND_FONTS_DIR"
OPEN_FONT_LICENCES = frozenset({"OFL-1.1", "Apache-2.0", "CC0-1.0", "UFL-1.0", "MIT"})
FORMATS = ("thumbnail_16x9", "thumbnail_9x16", "short_video", "long_video", "static_1x1", "carousel_1x1")
_HEX = r"^#[0-9A-Fa-f]{6}$"
_ID = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$"
Status = Literal["SANDBOX_NOT_BRAND_APPROVED", "PENDING_HUMAN_APPROVAL", "APPROVED_BY_HUMAN_RECORD"]


class SafeArea(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    width: int = Field(ge=64, le=3840)
    height: int = Field(ge=64, le=3840)
    top_px: int = Field(ge=0)
    bottom_px: int = Field(ge=0)
    left_px: int = Field(ge=0)
    right_px: int = Field(ge=0)

    def zone(self, w: int, h: int) -> dict[str, int]:
        sx, sy = w / self.width, h / self.height
        return {"top_px": round(self.top_px * sy), "bottom_px": round(self.bottom_px * sy),
                "left_px": round(self.left_px * sx), "right_px": round(self.right_px * sx)}


class FontSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    family: str = Field(min_length=1, max_length=80)
    file: str | None = Field(default=None, max_length=200)  # relative to BN_BRAND_FONTS_DIR; None = bundled default
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    licence: str = Field(min_length=2, max_length=40)
    licence_source: str | None = Field(default=None, max_length=300)


class HumanApproval(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    approver_principal: str = Field(min_length=3, max_length=200)
    approver_kind: Literal["human"]
    approval_ref: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]{2,200}$")
    approved_at: str


class TemplateProfile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    template_id: str = Field(pattern=_ID)
    brand_id: str | None = None  # None = usable by any brand (only the sandbox default)
    name: str = Field(max_length=120)
    author_principal: str = Field(default="system:sandbox", max_length=200)
    palette: dict[str, str]
    typography: FontSpec
    safe_areas: dict[str, SafeArea]
    human_approval: HumanApproval | None = None


class ResolvedTemplate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    template_id: str
    brand_id: str | None
    name: str
    status: Status
    brand_approved: bool
    palette: dict[str, str]
    font_family: str
    font_licence: str
    font_file_verified: bool
    safe_areas: dict[str, dict[str, int]]
    label: str
    problems: tuple[str, ...] = ()
    synthetic: bool  # True for the sandbox default (a sandbox layout is synthetic content)
    font_path: str | None = Field(default=None, exclude=True)  # never serialized (host path)


def _sandbox_profile() -> TemplateProfile:
    from brain_nexus.agents.central_brain.skills_creative import CREATIVE_PROFILES
    from brain_nexus.agents.central_brain.youtube_profiles import PROPOSED_YOUTUBE_CREATIVE_PROFILES
    from brain_nexus.media.render.image import SANDBOX_LAYOUT

    sa: dict[str, SafeArea] = {}
    for key, fmt in (("thumbnail_16x9", "long_video"), ("thumbnail_9x16", "short_video")):
        t = PROPOSED_YOUTUBE_CREATIVE_PROFILES[fmt].thumbnail
        sa[key] = SafeArea(width=int(t["width"]), height=int(t["height"]), **t["safe_zone"])
    for fmt in ("short_video", "long_video"):
        p = PROPOSED_YOUTUBE_CREATIVE_PROFILES[fmt]
        sa[fmt] = SafeArea(width=p.width, height=p.height, **p.safe_zone)
    for key, prof in (("static_1x1", "whatsapp:static_post"), ("carousel_1x1", "whatsapp:carousel")):
        c = CREATIVE_PROFILES[prof]
        m = int(c["safe_margin_px"])
        sa[key] = SafeArea(width=int(c["width"]), height=int(c["height"]), top_px=m, bottom_px=m, left_px=m,
                           right_px=m)
    return TemplateProfile(template_id="sandbox.template.v1", name="Sandbox template (not a brand profile)",
                           palette=dict(SANDBOX_LAYOUT["palette"]),
                           typography=FontSpec(family="Aileron Regular (Pillow bundled)", licence="CC0-1.0",
                                               licence_source="https://dotcolon.net/font/aileron/ (owner review "
                                                              "PENDING)"),
                           safe_areas=sa)


def _approval_status(p: TemplateProfile) -> tuple[Status, list[str]]:
    a = p.human_approval
    if a is None:
        return "PENDING_HUMAN_APPROVAL", ["no human approval record"]
    probs = []
    if a.approver_principal == p.author_principal:
        probs.append("self-approval refused: approver equals the template author")
    if a.approver_principal.startswith(("system:", "agent:", "service:", "ai:")):
        probs.append("approver is not a human principal")
    try:
        datetime.fromisoformat(a.approved_at.replace("Z", "+00:00"))
    except ValueError:
        probs.append("approval timestamp unreadable")
    return ("PENDING_HUMAN_APPROVAL", probs) if probs else ("APPROVED_BY_HUMAN_RECORD", [])


def _resolve_font(f: FontSpec) -> tuple[str | None, bool, list[str]]:
    if f.file is None:
        return None, False, []
    probs: list[str] = []
    if f.licence not in OPEN_FONT_LICENCES:
        return None, False, [f"font licence {f.licence!r} is not an accepted open licence"]
    root = os.environ.get(FONTS_DIR_ENV)
    if not root:
        return None, False, [f"{FONTS_DIR_ENV} not set: font {f.family} unavailable"]
    base = Path(root).resolve()
    p = (base / f.file).resolve()
    if base not in p.parents or not p.is_file():
        return None, False, [f"font file for {f.family} not found under {FONTS_DIR_ENV}"]
    if f.sha256 is None or hashlib.sha256(p.read_bytes()).hexdigest() != f.sha256:
        return None, False, [f"font file for {f.family} does not match its pinned sha256"]
    try:
        from PIL import ImageFont

        ImageFont.truetype(str(p), size=12)
    except OSError:
        return None, False, [f"font file for {f.family} is not a loadable TrueType/OpenType font"]
    return str(p), True, probs


def _resolve(p: TemplateProfile, *, sandbox: bool = False) -> ResolvedTemplate:
    probs: list[str] = []
    if sandbox:
        status: Status = "SANDBOX_NOT_BRAND_APPROVED"
    else:
        status, probs = _approval_status(p)
    font_path, verified, fprobs = _resolve_font(p.typography)
    probs += fprobs
    approved = status == "APPROVED_BY_HUMAN_RECORD"
    label = ("" if approved else "SANDBOX TEMPLATE - NOT BRAND APPROVED" if sandbox
             else "TEMPLATE PENDING HUMAN APPROVAL - NOT BRAND APPROVED")
    return ResolvedTemplate(template_id=p.template_id, brand_id=p.brand_id, name=p.name, status=status,
                            brand_approved=approved, palette=dict(p.palette), font_family=p.typography.family,
                            font_licence=p.typography.licence, font_file_verified=verified,
                            safe_areas={k: v.model_dump() for k, v in p.safe_areas.items()}, label=label,
                            problems=tuple(probs), synthetic=sandbox, font_path=font_path)


def _load_file() -> tuple[list[TemplateProfile], list[str]]:
    path = os.environ.get(TEMPLATES_FILE_ENV)
    if not path:
        return [], []
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], [f"{TEMPLATES_FILE_ENV} unreadable"]
    out, errs = [], []
    for i, item in enumerate(raw.get("templates", []) if isinstance(raw, dict) else []):
        try:
            t = TemplateProfile.model_validate(item)
        except ValidationError as e:
            errs.append(f"template #{i} invalid: {e.errors()[0].get('msg', 'invalid')}"[:200])
            continue
        bad = [k for k, v in t.palette.items() if not isinstance(v, str) or not re.match(_HEX, v)]
        if bad or not {"background", "primary", "text", "accent"} <= set(t.palette):
            errs.append(f"template {t.template_id}: palette needs hex background/primary/text/accent")
            continue
        if t.template_id == "sandbox.template.v1" or t.brand_id is None:
            errs.append(f"template {t.template_id}: owner templates need a brand_id and their own id")
            continue
        out.append(t)
    return out, errs


def list_templates(brand_id: str) -> dict[str, Any]:
    owner, errs = _load_file()
    items = [_resolve(_sandbox_profile(), sandbox=True)] + [_resolve(t) for t in owner if t.brand_id == brand_id]
    return {"items": [i.model_dump(mode="json") for i in items], "load_errors": errs,
            "approval_by_code": "NEVER", "default_template_id": "sandbox.template.v1"}


def resolve_template(brand_id: str, template_id: str | None = None) -> ResolvedTemplate:
    if template_id in (None, "sandbox.template.v1"):
        return _resolve(_sandbox_profile(), sandbox=True)
    owner, _ = _load_file()
    for t in owner:
        if t.template_id == template_id and t.brand_id == brand_id:
            return _resolve(t)
    raise LookupError(f"template {template_id!r} not found for this brand")


__all__ = ["FONTS_DIR_ENV", "FORMATS", "HumanApproval", "OPEN_FONT_LICENCES", "ResolvedTemplate", "SafeArea",
           "TEMPLATES_FILE_ENV", "TemplateProfile", "list_templates", "resolve_template"]
