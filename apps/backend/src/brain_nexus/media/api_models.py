"""Typed response models for ``/sandbox/v1/creative`` (Batch 7 lane C). Shapes equal the Batch 6 responses exactly
(no field added or removed on existing routes); new render routes return ``render.pipelines.RenderBundle``."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.agents.central_brain.youtube_profiles import ProposedYouTubeCreativeProfile
from brain_nexus.core.service_names import OriginRecord, ServiceId, StoredLabel
from brain_nexus.media.presenter_models import PresenterJob  # home lane B
from brain_nexus.media.render.pipelines import RenderBundle
from brain_nexus.media.rights import RightsDecision
from brain_nexus.media.store import StoredAsset
from brain_nexus.media.subtitles import Cue
from brain_nexus.media.timeline import Storyboard
from brain_nexus.media.validation import ValidationReport


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreativeProfilesResponse(_Out):
    items: list[ProposedYouTubeCreativeProfile]
    approved_count: int
    status: Literal["PROPOSED"]
    synthetic: bool


class SubtitlesResponse(_Out):
    cues: list[Cue]
    srt: str
    vtt: str
    errors: list[str]
    speech_recognized: Literal[False]
    machine_translated: Literal[False]
    synthetic: Literal[True]


class SubtitleCheckResponse(_Out):
    cues: int
    errors: list[str]
    valid: bool
    synthetic: Literal[True]


class CompositionResponse(_Out):
    manifest: dict[str, Any]
    pacing: dict[str, Any]
    preview_svg: str
    rendered: dict[str, bool]
    synthetic: Literal[True]


class TransformResponse(_Out):
    storyboard: Storyboard
    notes: list[str]
    profile_id: str
    profile_status: Literal["PROPOSED"]
    synthetic: Literal[True]


class RightsCheckResponse(_Out):
    items: list[RightsDecision]
    all_publishable: bool
    synthetic: Literal[True]


class PreparedRequestView(_Out):
    operation: str
    provider_id: str
    idempotency_key: str
    options: dict[str, Any]
    max_output_units: int | None
    untrusted_input: Literal[True]


class TaskPrepareResponse(_Out):
    task_id: str
    status: Literal["PREPARED", "HELD"]
    reason: str
    spec_sha256: str | None
    generation: str
    sent: Literal[False]
    request: PreparedRequestView | None
    synthetic: Literal[True]


class MadeFor(_Out):
    """For which page or channel a file was made, and for whom (Mission 45). No property: for the whole brand, said by a person."""
    property_id: str | None
    property_name: str | None
    property_kind: Literal["branded", "generic", "adjacent"] | None = None
    audience: str | None
    basis: Literal["work", "only_property", "made_from", "person"]
    named_by: str
    named_at: str


class UploadedAssetResponse(StoredAsset):
    rights: RightsDecision
    made_for: MadeFor | None = Field(description="null: nobody has named the page or channel yet")


class AssetListResponse(_Out):
    items: list[StoredAsset]
    synthetic: Literal[True]


class AssetValidateResponse(_Out):
    asset_sha256: str
    report: ValidationReport
    synthetic: Literal[True]


class RendererStatusResponse(_Out):
    ffmpeg_available: bool
    image_renderer: Literal["pillow"]
    video_renderer: Literal["ffmpeg", "RENDERER_UNAVAILABLE"]
    ffmpeg_license: str
    font_license: str
    layout_id: str
    layout_brand_approved: Literal[False]
    real_generation: Literal["DISABLED_REAL_MOCK_ONLY"]
    synthetic: Literal[True]


__all__ = ["AssetListResponse", "AssetValidateResponse", "CompositionResponse", "CreativeProfilesResponse",
           "PreparedRequestView", "RenderBundle", "RendererStatusResponse", "RightsCheckResponse",
           "SubtitleCheckResponse", "SubtitlesResponse", "TaskPrepareResponse", "TransformResponse",
           "UploadedAssetResponse"]


# ---- Batch 8 lane C: subtitle sync, image generation, lifecycle -------------------------------------------------
class SubtitleSyncResponse(_Out):
    in_sync: bool
    errors: list[str]
    readability_warnings: list[str]
    cues: int
    media_duration_ms: int
    last_cue_end_ms: int
    max_start_drift_ms: int
    tolerance_ms: int
    method: str
    synthetic: Literal[True] = True


class ImageGenerateResponse(_Out):
    operation: Literal["image"]
    task_id: str
    prepared: str
    spec_sha256: str | None = None
    decision: str
    reason: str | None = None
    error_kind: str | None = None
    asset: dict[str, Any] | None = None
    used_in_render: Literal[False]
    # Batch 9 lane 4: True only for a NON-synthetic gateway answer ingested with provenance (rights UNKNOWN, BLOCKED)
    provider_generated_pixels: bool
    presented_as: str
    asset_is_mock: bool
    note: str | None = None
    ingested: dict[str, Any] | None = None
    synthetic: bool


class PresenterVideoResponse(_Out):
    """2026-12-21 office HeyGen lane: one presenter (avatar) segment through the gateway (mock reference or held)."""

    operation: Literal["video"]
    task_id: str
    prepared: str
    spec_sha256: str | None = None
    decision: str
    reason: str | None = None
    error_kind: str | None = None
    asset: dict[str, Any] | None = None
    used_in_render: Literal[False]
    workflow_id: str | None = None
    bound_seconds: int | None = None
    billing_increment_s: int
    consent_required: bool
    provider_generated_video: bool
    presented_as: str
    asset_is_mock: bool
    note: str | None = None
    ingested: dict[str, Any] | None = None
    publish: Literal["BLOCKED"]
    approval_effect: Literal["NONE"]
    synthetic: bool
    # home lane B: durable job (None when only prepared), duplicate replay flag, estimated worst-case cost bound
    job: PresenterJob | None = None
    duplicate: bool = False
    cost_bound_microcredits: int | None = None
    rate_source: str | None = None
    cost_note: str | None = None
    # home lane B: per clip / per generated video (one call = one clip); multi-clip: POST .../presenter/estimate
    cost_estimate: dict[str, Any] | None = None


class PublishEligibility(_Out):
    eligible: bool
    status: Literal["BLOCKED", "NEEDS_HUMAN_APPROVAL"]
    reasons: list[str]
    approval_effect: Literal["NONE"]


class MediaStorageObject(_Out):
    """Mission 41 lane B: the provider identity of a stored object (``media_storage_objects``). Identity = public
    id + version + sha256; a delivery URL is never part of it (bytes go through the authorized routes)."""
    provider: ServiceId
    public_id: str
    resource_type: Literal["image", "video", "raw"]
    delivery_type: Literal["authenticated", "private"]
    version: int
    bytes: int
    etag: str | None = None
    format: str | None = None
    synthetic: bool


class MediaStorageUsage(_Out):
    """Mission 41 lane B: Cloudinary usage of the brand from the NON_BILLABLE usage ledger. ``None`` = not reported
    (never zero); prices are PENDING_OWNER."""
    provider: ServiceId
    uploads: int
    uploads_uncertain: int
    uploaded_bytes: int | None = None
    deliveries: int
    delivered_bytes: int | None = None
    client_urls_issued: int
    purges: int
    stored_objects: int
    stored_bytes: int | None = None
    derived_operations: int | None = None
    price: Literal["PENDING_OWNER"]
    billing_scope: Literal["NON_BILLABLE"]


class MediaAssetRecord(_Out):
    asset_id: str
    sha256: str
    brand_id: str
    backend: Literal["local", "s3", "cloudinary"]
    storage_key: str
    mime_type: str | None = None
    kind: str | None = None
    byte_size: int
    width: int | None = None
    height: int | None = None
    duration_ms: int | None = None
    label: StoredLabel
    source: str
    license_status: str
    synthetic: bool
    provenance: OriginRecord
    rights_status: Literal["BLOCKED", "CLEARED_PENDING_HUMAN"]
    retention_days: int
    expires_at: str | None = None
    expired_by_date: bool
    state: Literal["ACTIVE", "SOFT_DELETED", "EXPIRED", "PURGE_PENDING", "PURGED"]
    registered_by: str
    registered_human: bool
    created_at: str | None = None
    storage_object: MediaStorageObject | None = None  # Mission 41 lane B
    asset_role: str | None = None  # Mission 43: what the asset is; None = not recorded
    on_hold: bool = False          # Mission 43: a legal hold blocks delete, expiry and purge
    made_for: MadeFor | None = None  # Mission 45: the page or channel and the audience; None = nobody has named it


class LifecycleEvent(_Out):
    event_id: str
    event: Literal["REGISTERED", "SOFT_DELETED", "RESTORED", "EXPIRED", "PURGE_REQUESTED", "PURGED"]
    state_after: Literal["ACTIVE", "SOFT_DELETED", "EXPIRED", "PURGE_PENDING", "PURGED"]
    actor_id: str
    actor_human: bool
    reason: str | None = None
    created_at: str | None = None


class AssetLifecycleResponse(_Out):
    asset: MediaAssetRecord
    history: list[LifecycleEvent]
    publish: PublishEligibility
    physical_purge: Literal["OWNER_OPERATION_PENDING", "PURGED_BY_OPERATOR", "FILE_STILL_STORED", "STORAGE_NOT_CHECKED"] = "OWNER_OPERATION_PENDING"
    synthetic: Literal[True] = True


class RightsSource(_Out):
    sha256: str
    source: str
    decision: Literal["CLEARED", "RESTRICTED", "REVOKED"] | None
    decision_id: str | None
    uses: list[str]
    expires_at: str | None


class EffectiveRights(_Out):
    status: Literal["CLEARED", "BLOCKED"]
    uses: list[str]  # the platforms every real source is cleared for
    expires_at: str | None
    reasons: list[str]
    sources: list[RightsSource]


class RightsDecisionRecord(_Out):
    decision_id: str
    decision: Literal["CLEARED", "RESTRICTED", "REVOKED"]
    uses: list[str]
    evidence_ref: str | None
    licensor: str | None
    expires_at: str | None
    reason: str
    decided_by: str
    created_at: str


class MediaRightsResponse(_Out):
    """Human rights decisions on one asset (append-only) and what they allow now. Approves and publishes nothing."""

    asset_sha256: str
    source: str
    synthetic: bool
    registered_by: str
    decidable: bool  # real source media only: a render inherits, a synthetic asset has no rights
    effective: EffectiveRights
    history: list[RightsDecisionRecord]
    approval_effect: Literal["NONE"] = "NONE"


class LifecycleListResponse(_Out):
    items: list[MediaAssetRecord]
    store_backend: Literal["local", "s3", "cloudinary"]
    storage_usage: MediaStorageUsage | None = None  # Mission 41 lane B: None when no Cloudinary usage is recorded
    synthetic: Literal[True] = True


class LifecycleExpireResponse(_Out):
    expired: int
    synthetic: Literal[True] = True


__all__ += ["AssetLifecycleResponse", "ImageGenerateResponse", "PresenterVideoResponse", "LifecycleEvent", "LifecycleExpireResponse",
            "LifecycleListResponse", "MediaAssetRecord", "MediaStorageObject", "MediaStorageUsage",
            "PublishEligibility", "SubtitleSyncResponse"]


# ---- Batch 9 lane 4: renderer capabilities, brand templates, retention ------------------------------------------
from brain_nexus.media.render.ffmpeg_caps import FFmpegCapabilities  # noqa: E402
from brain_nexus.media.retention import RetentionPolicy  # noqa: E402
from brain_nexus.media.templates import ResolvedTemplate  # noqa: E402


class RendererCapabilitiesResponse(_Out):
    capabilities: FFmpegCapabilities
    env: dict[str, str]  # names of the configuration variables (never their values when secret; none are)
    owner_decision: Literal["PENDING_OWNER"] = "PENDING_OWNER"
    production_image_ffmpeg: Literal["NOT_INCLUDED"] = "NOT_INCLUDED"


class TemplatesResponse(_Out):
    items: list[ResolvedTemplate]
    load_errors: list[str]
    approval_by_code: Literal["NEVER"]
    default_template_id: str


class RetentionPolicyResponse(_Out):
    policy: RetentionPolicy
    policy_errors: list[str]
    physical_delete: Literal["NEVER_BY_CODE"] = "NEVER_BY_CODE"


class RetentionSweepResponse(_Out):
    expired: int
    purge_requested: list[str]
    purge_needs_human_request: list[str]
    policy: RetentionPolicy
    policy_errors: list[str]
    physical_delete: Literal["NEVER_BY_CODE"]
    physical_purge: str
    synthetic: Literal[True] = True


__all__ += ["RendererCapabilitiesResponse", "RetentionPolicyResponse", "RetentionSweepResponse", "TemplatesResponse"]
