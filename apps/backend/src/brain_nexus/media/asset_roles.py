"""Which stored assets belong in the managed store (Mission 43; operator OP-12, beyond RC4). Pure.

Policy: only FINAL DELIVERABLES and assets a person marked REUSABLE are kept in the managed store (Cloudinary). Layers,
keyframes, storyboards, manifests, validation reports, working audio, joined clips, previews, provider inputs and
caption or text sidecars are working files: they stay on local storage. An unknown or unrecorded role is a working file,
so a new role never causes an upload nobody decided on.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any, Literal

Tier = Literal["MANAGED", "WORKING"]
# the finished file of a video, a static post, a carousel page and a cover image
FINAL_ROLES = frozenset({"video", "static", "static_image", "static_creative", "slide", "thumbnail"})
_VARIANT = re.compile(r"^(slide_\d{1,3}|thumbnail_\d{1,3}x\d{1,3})$")  # slide_2, thumbnail_16x9
ROLE = re.compile(r"^[a-z0-9][a-z0-9_.:-]{0,79}$")  # = media_assets_asset_role_check (migration 0048)


def is_final(role: str | None) -> bool:
    return bool(role) and (role in FINAL_ROLES or _VARIANT.match(str(role)) is not None)


def tier_for(role: str | None, *, reusable: bool = False) -> Tier:
    return "MANAGED" if reusable or is_final(role) else "WORKING"


def clean(role: Any) -> str | None:
    """The role as it is recorded: normalised, or None (not recorded) when it is not a plain role name."""
    r = re.sub(r"[^a-z0-9_.:-]+", "_", str(role or "").strip().lower())[:80]
    return r if ROLE.match(r) else None


def roles_of(assets: Iterable[Any]) -> dict[str, str]:
    """``{sha256: role}`` from a result's ``assets`` (dicts with ``asset_sha256`` or ``sha256`` and ``role``). When one
    content hash has several roles, the final one counts."""
    out: dict[str, str] = {}
    for a in assets or ():
        if not isinstance(a, Mapping):
            continue
        sha, role = a.get("asset_sha256") or a.get("sha256"), clean(a.get("role"))
        if isinstance(sha, str) and role and (sha not in out or (is_final(role) and not is_final(out[sha]))):
            out[sha] = role
    return out


def finals_of(assets: Iterable[Any]) -> list[tuple[str, str]]:
    return [(s, r) for s, r in roles_of(assets).items() if is_final(r)]


__all__ = ["FINAL_ROLES", "ROLE", "Tier", "clean", "finals_of", "is_final", "roles_of", "tier_for"]
