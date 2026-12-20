"""Multimodal asset contracts (Batch 5 lane C, sandbox, pre-T00).

Builds on ``connectors.provider_types.MediaAssetRef`` (not redefined here): bytes live in object storage
(``s3://`` once an object store is provisioned; ``mock://`` in the sandbox), workflow histories carry only the
reference, its checksum and its provenance.

* ``AssetSpec``: what an asset of one role must look like (kind, mime allowlist, exact frame / aspect, duration
  bounds, size bound, checksum always required). The video/image specs are derived only from the existing W08/W09
  sandbox destination profiles (``skills_video.SHORTS_PROFILE``, ``skills_longform.LONGFORM_PROFILE`` /
  ``THUMBNAIL_PROFILE``); they are sandbox planning configuration, not statements of a platform's current rules.
  Where those profiles say nothing (image/caption mime types), the allowlist is marked as sandbox configuration
  pending owner verification.
* ``validate_asset``: deterministic validator; ``mock://`` storage is only valid for synthetic assets, a
  non-synthetic asset needs full provenance (provider + model + request id, or ``manual`` upload).
* ``MediaPackageSpec`` (roles -> spec) and ``MediaPackage`` (refs + manifest hash over the canonical refs).
* ``assert_no_inline_media``: the engine's guard that no step input/output carries raw bytes, ``data:`` URIs or
  base64-looking blobs above a small limit.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from math import gcd
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.connectors.provider_types import MediaAssetRef, MediaKind

INLINE_BLOB_LIMIT = 1024  # characters; a longer base64-alphabet run without whitespace is treated as a media blob
_B64_RUN = re.compile(r"[A-Za-z0-9+/_-]{%d,}={0,2}" % INLINE_BLOB_LIMIT)
_DATA_URI = re.compile(r"data:[a-z]+/[a-z0-9.+-]+;base64,", re.IGNORECASE)
MANUAL_PROVIDER = "manual"  # a human upload recorded by the media library (provider_id on the ref)


class InlineMediaRefused(ValueError):
    pass


def assert_no_inline_media(obj: Any, path: str = "$") -> None:
    """Refuse raw bytes, ``data:`` URIs and base64-looking runs >= ``INLINE_BLOB_LIMIT`` anywhere in a JSON-like
    value. The message names the path only (never the content)."""
    if isinstance(obj, (bytes, bytearray, memoryview)):
        raise InlineMediaRefused(f"{path}: raw bytes are not allowed in workflow data; store the asset and pass a "
                                 "MediaAssetRef")
    if isinstance(obj, str):
        if _DATA_URI.search(obj) or _B64_RUN.search(obj):
            raise InlineMediaRefused(f"{path}: inline base64/data-URI media is not allowed in workflow data; store "
                                     "the asset and pass a MediaAssetRef")
        return
    if isinstance(obj, BaseModel):
        obj = obj.model_dump(mode="python")
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            assert_no_inline_media(v, f"{path}.{k}")
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            assert_no_inline_media(v, f"{path}[{i}]")


class AssetSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    spec_id: str
    kind: MediaKind
    mime_allowlist: tuple[str, ...] = Field(min_length=1)
    width: int | None = None
    height: int | None = None
    aspect: str | None = None  # "W:H", reduced
    min_duration_ms: int | None = None
    max_duration_ms: int | None = None
    max_bytes: int = Field(default=2_000_000_000, ge=1)
    checksum_required: Literal[True] = True
    source: str  # where the values come from (code constant), for review
    note: str = ""


def _aspect(w: int, h: int) -> str:
    g = gcd(w, h)
    return f"{w // g}:{h // g}"


def validate_asset(ref: MediaAssetRef, spec: AssetSpec) -> list[str]:
    """Deterministic checks; returns the list of violations (empty = valid)."""
    errs: list[str] = []
    if ref.kind is not spec.kind:
        errs.append(f"kind {ref.kind.value} != {spec.kind.value}")
    if ref.mime_type not in spec.mime_allowlist:
        errs.append(f"mime {ref.mime_type} not in allowlist")
    if ref.byte_size > spec.max_bytes:
        errs.append("byte_size above the spec bound")
    if ref.byte_size == 0:
        errs.append("empty asset")
    if spec.kind in (MediaKind.IMAGE, MediaKind.VIDEO):
        if ref.width is None or ref.height is None:
            errs.append("width/height required")
        else:
            if spec.width is not None and (ref.width, ref.height) != (spec.width, spec.height):
                errs.append(f"frame {ref.width}x{ref.height} != {spec.width}x{spec.height}")
            if spec.aspect is not None and _aspect(ref.width, ref.height) != spec.aspect:
                errs.append(f"aspect {_aspect(ref.width, ref.height)} != {spec.aspect}")
    if spec.kind in (MediaKind.AUDIO, MediaKind.VIDEO):
        if ref.duration_ms is None:
            errs.append("duration_ms required")
        else:
            if spec.min_duration_ms is not None and ref.duration_ms < spec.min_duration_ms:
                errs.append(f"duration {ref.duration_ms}ms below {spec.min_duration_ms}ms")
            if spec.max_duration_ms is not None and ref.duration_ms > spec.max_duration_ms:
                errs.append(f"duration {ref.duration_ms}ms above {spec.max_duration_ms}ms")
    if ref.storage_ref.startswith("mock://") and not ref.synthetic:
        errs.append("mock:// storage can only hold synthetic assets")
    if not ref.synthetic:
        provider_made = bool(ref.provider_id and ref.provider_id != MANUAL_PROVIDER and ref.model_id
                             and ref.request_id)
        if not (provider_made or ref.provider_id == MANUAL_PROVIDER):
            errs.append("non-synthetic asset needs provenance: provider+model+request id, or a manual upload")
    return errs


def ref_canonical(ref: MediaAssetRef) -> dict[str, Any]:
    return ref.model_dump(mode="json")


def manifest_sha256(role_refs: Mapping[str, MediaAssetRef]) -> str:
    body = [{"role": r, **ref_canonical(ref)} for r, ref in sorted(role_refs.items())]
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class MediaPackageSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    spec_id: str
    workflow_id: Literal["W08", "W09"]
    format: Literal["short_video", "long_video"]
    required: dict[str, AssetSpec]  # role -> spec; roles match the metadata candidate's asset keys
    optional: dict[str, AssetSpec] = Field(default_factory=dict)
    synthetic: Literal[True] = True  # sandbox configuration
    note: str = ""


class MediaPackage(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    package_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
    spec_id: str
    assets: dict[str, MediaAssetRef]  # role -> ref
    manifest_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, package_id: str, spec: MediaPackageSpec, assets: Mapping[str, MediaAssetRef]) -> MediaPackage:
        return cls(package_id=package_id, spec_id=spec.spec_id, assets=dict(assets),
                   manifest_sha256=manifest_sha256(assets))


def validate_package(pkg: MediaPackage, spec: MediaPackageSpec) -> list[str]:
    errs: list[str] = []
    if pkg.spec_id != spec.spec_id:
        errs.append("package spec id mismatch")
    if manifest_sha256(pkg.assets) != pkg.manifest_sha256:
        errs.append("manifest hash does not match the asset refs")
    for role in spec.required:
        if role not in pkg.assets:
            errs.append(f"missing required asset {role!r}")
    specs = {**spec.optional, **spec.required}
    for role, ref in pkg.assets.items():
        if role not in specs:
            errs.append(f"asset role {role!r} is not in the package spec")
            continue
        errs.extend(f"{role}: {e}" for e in validate_asset(ref, specs[role]))
    return errs


# ---- W08 / W09 package specifications (derived only from the existing sandbox profiles) --------------------
_PENDING_MIME = "mime allowlist is sandbox configuration pending owner verification (not in the W08/W09 profiles)"
_CONTAINER_MIME = {"mp4": "video/mp4"}
_AUDIO_MIME = {"aac": "audio/aac"}


def _video_spec(profile: Mapping[str, Any], source: str) -> AssetSpec:
    w, h = int(profile["width"]), int(profile["height"])
    return AssetSpec(spec_id=f"{profile['profile_id']}.video", kind=MediaKind.VIDEO,
                     mime_allowlist=(_CONTAINER_MIME[str(profile["container"])],), width=w, height=h,
                     aspect=str(profile["aspect"]),
                     min_duration_ms=int(profile.get("min_duration_s", 1)) * 1000,
                     max_duration_ms=int(profile["max_duration_s"]) * 1000, source=source,
                     note=f"codec {profile['video_codec']}/{profile['audio_codec']} @ {profile['fps']} fps; "
                          + str(profile.get("note", "")))


def _image_spec(profile: Mapping[str, Any], role: str, source: str) -> AssetSpec:
    w, h = int(profile["width"]), int(profile["height"])
    return AssetSpec(spec_id=f"{profile['profile_id']}.{role}", kind=MediaKind.IMAGE,
                     mime_allowlist=("image/png", "image/jpeg"), width=w, height=h, aspect=_aspect(w, h),
                     source=source, note=_PENDING_MIME)


def _manifest_spec(role: str, source: str) -> AssetSpec:
    return AssetSpec(spec_id=f"sandbox.{role}_manifest.v1", kind=MediaKind.TEXT, mime_allowlist=("application/json",),
                     max_bytes=5_000_000, source=source, note="JSON manifest produced by the sandbox step")


def _captions_spec(source: str) -> AssetSpec:
    return AssetSpec(spec_id="sandbox.captions_srt.v1", kind=MediaKind.TEXT,
                     mime_allowlist=("application/x-subrip", "text/plain"), max_bytes=2_000_000, source=source,
                     note="SRT produced by A21 C031 under CAPTION_RULES; " + _PENDING_MIME)


def _voice_spec(profile: Mapping[str, Any], source: str) -> AssetSpec:
    return AssetSpec(spec_id=f"{profile['profile_id']}.voice", kind=MediaKind.AUDIO,
                     mime_allowlist=(_AUDIO_MIME[str(profile["audio_codec"])],),
                     max_duration_ms=int(profile["max_duration_s"]) * 1000, source=source,
                     note="optional: no speech adapter is authorized; captions say 'no speech was synthesized'")


def w09_package_spec() -> MediaPackageSpec:
    """W09 YouTube Shorts media package: the four hashed assets of the metadata candidate, plus the (not yet
    rendered) video and an optional voice track."""
    from brain_nexus.agents.central_brain.skills_video import SHORTS_PROFILE

    src = "skills_video.SHORTS_PROFILE"
    return MediaPackageSpec(
        spec_id="sandbox.w09.youtube_shorts.package.v1", workflow_id="W09", format="short_video",
        required={"storyboard": _manifest_spec("storyboard", "skills_video.storyboard (A18 C022)"),
                  "render_manifest": _manifest_spec("render", "skills_video.shorts_cut (A19 C051)"),
                  "captions": _captions_spec("skills_video.caption_qa (A21 C031)"),
                  "cover": _image_spec(SHORTS_PROFILE, "cover", src + " (A20 C056 cover uses the Shorts frame)")},
        optional={"video": _video_spec(SHORTS_PROFILE, src), "voice": _voice_spec(SHORTS_PROFILE, src)},
        note="video is not rendered in the sandbox (render manifest only)")


def w08_package_spec() -> MediaPackageSpec:
    """W08 YouTube long-form media package (16:9 video, 16:9 thumbnail)."""
    from brain_nexus.agents.central_brain.skills_longform import LONGFORM_PROFILE, THUMBNAIL_PROFILE

    return MediaPackageSpec(
        spec_id="sandbox.w08.youtube_longform.package.v1", workflow_id="W08", format="long_video",
        required={"storyboard": _manifest_spec("storyboard", "skills_video.storyboard (A18 C022, W08 profile)"),
                  "render_manifest": _manifest_spec("render", "skills_longform (A19 C052)"),
                  "captions": _captions_spec("skills_video.caption_qa (A21 C031)"),
                  "cover": _image_spec(THUMBNAIL_PROFILE, "thumbnail", "skills_longform.THUMBNAIL_PROFILE")},
        optional={"video": _video_spec(LONGFORM_PROFILE, "skills_longform.LONGFORM_PROFILE"),
                  "voice": _voice_spec(LONGFORM_PROFILE, "skills_longform.LONGFORM_PROFILE")},
        note="video is not rendered in the sandbox (render manifest only)")


def package_spec_for(fmt: str | None) -> MediaPackageSpec | None:
    return {"short_video": w09_package_spec, "long_video": w08_package_spec}.get(fmt or "", lambda: None)()


__all__ = ["AssetSpec", "INLINE_BLOB_LIMIT", "InlineMediaRefused", "MANUAL_PROVIDER", "MediaPackage",
           "MediaPackageSpec", "assert_no_inline_media", "manifest_sha256", "package_spec_for", "validate_asset",
           "validate_package", "w08_package_spec", "w09_package_spec"]
