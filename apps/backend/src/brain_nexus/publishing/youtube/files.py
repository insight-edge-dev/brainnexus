"""Facts about the files of a YouTube job (Mission 44): read from the stored file, never typed by the caller.

The media library records them from the file itself when it is stored (``media_assets``, immutable). A file it does not
know, or whose record is incomplete, is read from the store. Right before an upload the bytes that are sent are measured
once more. A file nobody can measure has no facts; nothing is guessed.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import text

from brain_nexus.media.inspect import inspect_bytes

SHA = re.compile(r"^[0-9a-f]{64}$")
VIDEO = ("mime_type", "file_size_bytes", "duration_seconds", "width", "height")
COVER = ("thumbnail_mime", "thumbnail_width", "thumbnail_height")
MEASURED = (*VIDEO, *COVER)
COVER_MIME = ("image/jpeg", "image/png")


def _facts(kind: Any, mime: Any, size: Any, ms: Any, w: Any, h: Any) -> dict[str, Any] | None:
    if kind == "video" and mime and size:
        return dict(zip(VIDEO, (mime, int(size), ms / 1000 if ms else None, w or None, h or None), strict=True))
    if kind == "image" and mime in COVER_MIME and w and h:
        return dict(zip(COVER, (mime, w, h), strict=True))
    return None


def of_bytes(data: bytes) -> dict[str, Any] | None:
    i = inspect_bytes(data)
    return _facts(i.kind, i.mime_type, i.byte_size, i.duration_ms, i.width, i.height)


def of_stored(db: Any, assets: Any, tenant: str, brand: str, sha: Any) -> dict[str, Any] | None:
    if not isinstance(sha, str) or not SHA.match(sha):
        return None
    with db.scoped(tenant, brand) as conn:
        r = conn.execute(text("SELECT kind, mime_type, byte_size, duration_ms, width, height FROM media_assets WHERE tenant_id=:t"
                              " AND brand_id=:b AND sha256=:s"), {"t": tenant, "b": brand, "s": sha}).first()
    got = _facts(*r) if r else None
    if got and all(v is not None for v in got.values()):
        return got
    try:
        return of_bytes(assets.get(tenant, brand, sha))
    except Exception:  # noqa: BLE001 - absent, refused or damaged: no facts
        return got


def fill(content: dict[str, Any], *facts: dict[str, Any] | None) -> dict[str, Any]:
    """``content`` with the measured facts in place of whatever was typed."""
    out = {k: v for k, v in content.items() if k not in MEASURED}
    for f in facts:
        out.update({k: v for k, v in (f or {}).items() if v is not None})
    return out


def only(facts: dict[str, Any] | None, keys: tuple[str, ...]) -> dict[str, Any] | None:
    """A picture named as the video, or a video named as the cover, has no facts as such."""
    return facts if facts and keys[0] in facts else None


__all__ = ["COVER", "MEASURED", "VIDEO", "fill", "of_bytes", "of_stored", "only"]
