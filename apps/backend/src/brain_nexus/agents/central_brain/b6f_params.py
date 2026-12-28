"""Caller-data models for W13, W15 and W31-W34 (Batch 6 lane F), shared by the step handlers and the API.

Pydantic only (no Central Brain imports), so ``contracts.ObjectiveRequest`` can carry ``B6FParams`` without an
import cycle. Every row is caller data: manual or explicitly synthetic. Nothing here is an owner decision: plans,
caps, grace, payment gateway and invoice policy are never accepted from a request (``config.commercial_pending``).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

S = Annotated[str, Field(min_length=1, max_length=300)]
Ts = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3,6}Z$")]
B6F_WORKFLOWS = ("W13", "W15", "W31", "W32", "W33", "W34")


class _Row(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _many(t: Any, n: int = 100) -> Any:
    return Annotated[tuple[t, ...], Field(max_length=n)]


class ServerRequest(_Row):
    request_id: S
    units: int
    billable: bool = True
    at: Ts


class Subscription(_Row):
    plan_id: S
    status: Literal["active", "expired", "cancelled"]
    expires_at: Ts
    grace_approval_ref: S | None = None
    period_units_used: int = 0


class Webhook(_Row):
    event_id: S
    kind: Literal["payment.captured", "payment.pending", "payment.failed", "refund"]
    tenant_id: S
    amount_units: int
    sent_at: Ts
    payload: Annotated[str, Field(min_length=1, max_length=4000)]
    signature: S | None = None


class Invoice(_Row):
    invoice_id: S
    tenant_id: S
    issued: bool
    content_sha256: S


class InvoiceChange(_Row):
    invoice_id: S
    new_content_sha256: S


class LifecycleEvent(_Row):
    event_id: S
    kind: Literal["downgrade", "upgrade", "expiry", "renewal"]
    effective_at: Ts
    to_plan_id: S | None = None


class RecordedCheck(_Row):
    """Mission 45: one question the server answered from the stored records (``core.commercial.commercial_records``)."""

    step: Literal[1, 2, 3]
    what: S
    state: Literal["GOOD", "PROBLEM", "URGENT", "UNKNOWN"]
    text: S


class Lane(_Row):
    lane_id: S
    platform: S
    restricted: bool = False
    verified: bool = False


class AccessProbe(_Row):
    probe_id: S
    actor_tenant: S
    target_tenant: S
    surface: Literal["api", "export", "sse"]
    observed: Literal["DENIED", "ALLOWED", "NOT_RUN"]
    synthetic: bool = True


class Revocation(_Row):
    grant_id: S
    revoked_at: Ts
    last_access_at: Ts | None = None


class TenantUsage(_Row):
    tenant_id: S
    used_units: int
    quota_units: int | None
    halted: bool = False


class ExportRequest(_Row):
    request_id: S
    requester_tenant: S
    subject_tenant: S
    assets: tuple[S, ...]


class DeletionRequest(_Row):
    record_id: S
    legal_hold: bool = False
    retention_until: Ts | None = None


class ProviderRight(_Row):
    asset_id: S
    export_allowed: bool | None


class CockpitMetric(_Row):
    metric_id: S
    value: float | None
    observed_status: Literal["GREEN", "AMBER", "RED", "UNKNOWN"]
    visibility: Literal["public", "private"]


class OpsRecord(_Row):
    record_id: S
    brand_id: S
    label: S
    value: float | None
    supplier_cost: float | None = None


class OptimizationCandidate(_Row):
    candidate_id: S
    baseline_units: float
    candidate_units: float
    independent_regression: Literal["PASS", "FAIL"] | None
    regression_run_by: S | None = None
    proposed_by: S


class EngineComparison(_Row):
    """Mission 45 (T46): one engine beside the one in use, from stored orders and the decisions of people."""
    comparison_id: S
    state: Literal["ready", "not_open", "fewer_approved", "not_cheaper", "not_measured", "not_enough_runs", "nothing_to_compare",
                   "tried_and_worse", "worse_since_the_change"]
    text: Annotated[str, Field(min_length=1, max_length=600)]


class InheritedDecision(_Row):
    decision_id: S
    mapped_to: tuple[S, ...]
    changed: bool = False
    change_record: S | None = None
    rollback_tested: bool | None = None


class EvidenceRef(_Row):
    item: S
    ref: S | None
    kind: Literal["staging_actual", "native_receipt", "manual", "synthetic"]
    synthetic: bool


class CommercialGate(_Row):
    gate_id: S
    status: Literal["VERIFIED", "PENDING", "HELD", "FAILED"]
    evidence_synthetic: bool

Source = Literal["search_console_export", "owned_site_audit_export", "manual", "synthetic"]
RefKind = Literal["editorial", "resource_page", "paid_link", "link_exchange", "link_scheme", "fake_review",
                  "mass_outreach", "traffic_purchase"]
ACTION_KINDS = Literal["analysis", "change_proposal", "outreach_draft", "deploy_to_site", "publish",
                       "buy_traffic", "bot_traffic", "policy_circumvention"]
Intent = Literal["informational", "navigational", "commercial"]


# Batch 8 lane E: optional rows for the W13/W15 format variants (skills_b8e_seo, skills_b8e_journey). Every field
# defaults to "not supplied", so existing requests and handlers are unchanged.
class SchemaItem(_Row):
    type: S  # schema.org type declared on the page (e.g. "Article")
    properties: tuple[S, ...] = ()  # properties declared in the markup
    visible_properties: tuple[S, ...] = ()  # properties whose value is visible on the page (owned audit)
    json_valid: bool | None = None  # syntax check result of the audit export; None = not checked


class ImageRow(_Row):
    src: S
    alt: Annotated[str, Field(max_length=300)] | None = None
    caption: Annotated[str, Field(max_length=300)] | None = None
    bytes: int | None = None
    licensed: bool | None = None  # rights record; None = unknown


class VideoRef(_Row):
    video_id: S
    approved: bool = False
    visible_on_page: bool | None = None
    has_supporting_text: bool | None = None
    thumbnail: bool | None = None
    upload_date: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")] | None = None


class QueryRow(_Row):
    query: S
    impressions: int | None = None
    clicks: int | None = None
    avg_position: float | None = None
    definition: S  # the source's metric definition (e.g. "GSC web search, all countries, 28d")
    source: Source
    page: S | None = None  # Batch 8 lane E (C076): the owned page the source attributes the query to


class PageAudit(_Row):
    url: S
    owned: bool
    status_code: int | None = None
    robots_allowed: bool | None = None
    noindex: bool = False
    canonical: S | None = None
    in_sitemap: bool | None = None
    source: Source
    # Batch 8 lane E (C069 / C071 / C074): optional audit fields; None = not observed (UNKNOWN, never a pass)
    lastmod: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")] | None = None
    schema_items: tuple[SchemaItem, ...] = ()
    viewport_meta: bool | None = None
    layout_overflow: bool | None = None
    cta_accessible: bool | None = None
    blocked_resources: int | None = None
    page_weight_kb: int | None = None


class PageLinks(_Row):
    url: S
    title: S
    cluster_key: S
    inbound_internal_links: int
    breadcrumb: bool
    # Batch 8 lane E (C072 / C073 / C075): optional inventory fields; None = not recorded
    images: tuple[ImageRow, ...] = ()
    video: VideoRef | None = None
    updated_at: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")] | None = None
    expires_at: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")] | None = None
    source_facts_changed: bool | None = None
    update_reason: Annotated[str, Field(max_length=300)] | None = None


class NewPageRequest(_Row):
    cluster_key: S
    title: S


class ReferenceCandidate(_Row):
    candidate_id: S
    target: S
    kind: RefKind
    in_approved_catalog: bool = False


class RequestedAction(_Row):
    action_id: S
    kind: ACTION_KINDS


class GscRow(_Row):
    key: S
    window: Literal["before", "after"]
    clicks: int | None = None
    impressions: int | None = None
    source: Source


class Stage(_Row):
    stage_id: S
    asset_ref: S
    next_stage_ids: tuple[S, ...] = ()
    requires_signup_to_continue: bool = False
    exit_available: bool = True
    commercial: bool = False
    disclosed: bool = False
    uses_identity_inference: bool = False
    # Batch 8 lane E (C059): optional video library fields
    video_id: S | None = None
    theme: S | None = None
    library_approved: bool = False
    asset_active: bool | None = None  # None = asset status not verified


class CtaIntent(_Row):
    cta_id: S
    stage_id: S
    destination_id: S
    destination_intent: Intent


class CtaSpec(_Row):
    cta_id: S
    label: S
    url: S
    form_fields: tuple[S, ...] = ()
    # Batch 8 lane E (C060): optional YouTube placement fields
    surface: Literal["end_screen", "related_video", "profile_link", "description"] | None = None
    video_format: Literal["short", "long"] | None = None
    account_feature_eligible: bool | None = None  # None = eligibility not verified for the account
    disclosure_required: bool = False
    disclosed: bool = False


class TagRequest(_Row):
    cta_id: S
    params: tuple[S, ...]


class FunnelEvent(_Row):
    stage_id: S
    count: int | None
    source: Source



# ==== per-workflow request inputs ======================================================================
class CockpitActionIn(_Row):
    action_id: S
    target_brand_id: S  # the actor's scope comes from the authenticated principal, never from here


class GateChecklistIn(_Row):
    gate: Literal["T19", "T47", "T50", "T51"]
    checklist: _many(S, 50)  # type: ignore[valid-type]
    evidence: _many(EvidenceRef, 100) = ()  # type: ignore[valid-type]


class CtaDestinationIn(_Row):
    cta_id: S
    regulated_destination: bool = False  # can only make the CTA stricter; verification is never a caller claim


class W13Input(_Row):
    queries: _many(QueryRow, 200) = ()  # type: ignore[valid-type]
    pages_audit: _many(PageAudit, 200) = ()  # type: ignore[valid-type]
    pages_links: _many(PageLinks, 200) = ()  # type: ignore[valid-type]
    new_page_requests: _many(NewPageRequest, 50) = ()  # type: ignore[valid-type]
    reference_candidates: _many(ReferenceCandidate, 100) = ()  # type: ignore[valid-type]
    actions: _many(RequestedAction, 50) = ()  # type: ignore[valid-type]
    search_console_rows: _many(GscRow, 400) = ()  # type: ignore[valid-type]
    design: Literal["none", "pre_post", "controlled"] = "none"
    # Batch 8 lane E: one W13 format variant (skills_b8e_seo); None keeps the default capabilities. Mission 41 S7:
    # ``followup_metric_definitions`` runs step 6 as A38 C048 (skills_m41_s7)
    variant: Literal["cannibalization", "sitemap", "structured_data", "page_experience", "image_seo", "video_seo",
                     "content_freshness", "followup_metric_definitions"] | None = None


class InviteIn(_Row):
    """Batch 9 lane 2 (C101): one WhatsApp channel invite on a permitted origin post. The post approval is looked up
    by deterministic code in the requester's scope (``post_approval_id``); the caller never asserts it."""

    invite_id: S
    stage_id: S
    post_approval_id: Annotated[str, Field(pattern=r"^[0-9a-fA-F-]{36}$")]
    post_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    destination_url: S
    origin_platform: S
    origin_surface: S
    promise: S
    promise_kind: Literal["daily_digest", "update"]
    delivery: Literal["origin_post", "direct_message"] = "origin_post"
    requires_join_to_access: bool = False
    incentive: S | None = None


class W15Input(_Row):
    stages: _many(Stage, 50) = ()  # type: ignore[valid-type]
    asset_intent: Literal["informational", "navigational", "commercial"]
    eligible_destinations: _many(S, 50) = ()  # type: ignore[valid-type]
    cta_intents: _many(CtaIntent, 50) = ()  # type: ignore[valid-type]
    allowed_hosts: _many(S, 50) = ()  # type: ignore[valid-type]
    ctas: _many(CtaSpec, 50) = ()  # type: ignore[valid-type]
    destinations: _many(CtaDestinationIn, 50) = ()  # type: ignore[valid-type]
    tags: _many(TagRequest, 50) = ()  # type: ignore[valid-type]
    target_platform: S
    funnel_stage_order: _many(S, 20) = ()  # type: ignore[valid-type]
    funnel_events: _many(FunnelEvent, 50) = ()  # type: ignore[valid-type]
    # Batch 8 lane E: one W15 format variant (skills_b8e_journey); None keeps the default capabilities
    # Batch 9 lane 2: + "whatsapp_invite" (A33 C101, skills_b9b_journey) and its optional ``invites`` rows
    # Mission 40 recovery S6B: + "cta_copy_placement" (A35 C044), "conversion_ingestion" (A36 C125) and
    # "attribution_privacy" (A36 C126) (skills_m40r_journey; no new request rows)
    variant: Literal["playlists", "end_screen", "youtube_diagnostics", "whatsapp_channel_review",
                     "whatsapp_invite", "cta_copy_placement", "conversion_ingestion",
                     "attribution_privacy"] | None = None
    invites: _many(InviteIn, 20) = ()  # type: ignore[valid-type]


FROM_RECORDS = "Mission 45: the server reads everything below from the stored records; send none of it then"


class _Recorded(_Row):
    from_records: bool = Field(default=False, description=FROM_RECORDS)
    recorded: _many(RecordedCheck, 100) = Field(default=(), description="filled by the server, never by a request")  # type: ignore[valid-type]

    @model_validator(mode="after")
    def _only_the_server_records(self) -> "_Recorded":
        if self.recorded and not self.from_records:
            raise ValueError("recorded is filled by the server")
        return self


class W31Input(_Recorded):
    subscription: Subscription | None = None
    requests: _many(ServerRequest, 200) = ()  # type: ignore[valid-type]
    webhooks: _many(Webhook, 100) = ()  # type: ignore[valid-type]
    invoices: _many(Invoice, 100) = ()  # type: ignore[valid-type]
    invoice_changes: _many(InvoiceChange, 50) = ()  # type: ignore[valid-type]
    lifecycle: _many(LifecycleEvent, 50) = ()  # type: ignore[valid-type]


class W32Input(_Recorded):
    niche_config: Annotated[dict[str, Any] | None, Field(max_length=20)] = None  # needed unless the server reads the records
    lanes: _many(Lane, 30) = ()  # type: ignore[valid-type]
    probes: _many(AccessProbe, 100) = ()  # type: ignore[valid-type]
    revocations: _many(Revocation, 50) = ()  # type: ignore[valid-type]
    usage: _many(TenantUsage, 50) = ()  # type: ignore[valid-type]
    exports: _many(ExportRequest, 50) = ()  # type: ignore[valid-type]
    deletions: _many(DeletionRequest, 100) = ()  # type: ignore[valid-type]
    provider_rights: _many(ProviderRight, 200) = ()  # type: ignore[valid-type]

    @model_validator(mode="after")
    def _configuration(self) -> "W32Input":
        if self.niche_config is None and not self.from_records:
            raise ValueError("niche_config is required")
        return self


class W33Input(_Row):
    from_records: bool = Field(default=False, description="Mission 45: the server reads everything below from the stored records"
                                                          " of the brand; send none of it then")
    viewer: Literal["client", "team"] = "team"
    metrics: _many(CockpitMetric, 100) = ()  # type: ignore[valid-type]
    actions: _many(CockpitActionIn, 50) = ()  # type: ignore[valid-type]
    records: _many(OpsRecord, 200) = ()  # type: ignore[valid-type]
    decision_actions: _many(S, 50) = ()  # type: ignore[valid-type]
    candidates: _many(OptimizationCandidate, 50) = ()  # type: ignore[valid-type]
    compared: _many(EngineComparison, 50) = ()  # type: ignore[valid-type]


class W34Input(_Row):
    decisions: _many(InheritedDecision, 200) = ()  # type: ignore[valid-type]
    gates: _many(GateChecklistIn, 4) = ()  # type: ignore[valid-type]
    commercial_gates: _many(CommercialGate, 20) = ()  # type: ignore[valid-type]
    authorized_client_scopes: _many(S, 50) = ()  # type: ignore[valid-type]
    requested_client_scopes: _many(S, 50) = ()  # type: ignore[valid-type]

    @model_validator(mode="after")
    def _one_checklist_per_gate(self) -> "W34Input":
        g = [x.gate for x in self.gates]
        if len(set(g)) != len(g):
            raise ValueError("one checklist per gate")
        return self


# ==== Batch 7 lane E: W25 launch gate & production readiness (preparation only) ==========================
EvidenceKind = Literal["ci_log", "manual", "synthetic"]
TestResult = Literal["PASS", "FAIL", "NOT_RUN"]
WorkflowId = Annotated[str, Field(pattern=r"^W\d{2}$")]
SECURITY_AREAS = ("access", "tenant_isolation", "credentials", "data_use")
DRILL_KINDS = ("fault_restart", "duplicate_publish", "rate_limit", "backup_restore", "alert", "rollback")


class SecurityTestIn(_Row):
    test_id: S
    area: Literal["access", "tenant_isolation", "credentials", "data_use"]
    result: TestResult
    evidence_kind: EvidenceKind
    ref: S | None = None


class DrillIn(_Row):
    drill_id: S
    kind: Literal["fault_restart", "duplicate_publish", "rate_limit", "backup_restore", "alert", "rollback"]
    result: TestResult
    environment: Literal["sandbox", "test_account", "staging", "production"]
    real_side_effect: bool = False
    evidence_kind: EvidenceKind
    ref: S | None = None


class LaunchMetricIn(_Row):
    metric_id: S
    value: float | None = None
    source: Literal["native", "first_party", "estimated", "manual", "synthetic", "none"]
    shown_as_verified: bool = False
    observed_at: Ts | None = None
    fallback: S | None = None


class RightsClaimIn(_Row):
    asset_id: S
    right_kind: Literal["content", "music", "image", "footage", "trademark", "data"]
    rights_ref: S | None = None  # a reference only; verification is never a caller claim


class DataUseIn(_Row):
    use_id: S
    kind: Literal["prompt_context", "analytics_aggregate", "client_data_to_provider", "cross_brand_memory"]
    approval_ref: S | None = None


class ActivationPhaseIn(_Row):
    feature: S
    phase: Literal["P0", "P1", "P2", "P3"]
    experimental: bool = False
    owner: S | None = None


class CanaryPlanIn(_Row):
    route_id: S
    platform: S
    asset_ref: S
    exit_criteria: _many(S, 20) = ()  # type: ignore[valid-type]
    rollback_ref: S | None = None
    targets: int = Field(default=1, ge=1, le=100)


class W25Input(_Row):
    launch_lanes: Annotated[tuple[WorkflowId, ...], Field(min_length=1, max_length=34)]
    security_tests: _many(SecurityTestIn, 100) = ()  # type: ignore[valid-type]
    drills: _many(DrillIn, 50) = ()  # type: ignore[valid-type]
    metrics: _many(LaunchMetricIn, 100) = ()  # type: ignore[valid-type]
    rights: _many(RightsClaimIn, 100) = ()  # type: ignore[valid-type]
    data_uses: _many(DataUseIn, 50) = ()  # type: ignore[valid-type]
    requested_platforms: _many(S, 20) = ()  # type: ignore[valid-type]
    activation_phases: _many(ActivationPhaseIn, 50) = ()  # type: ignore[valid-type]
    rollback_ref: S | None = None
    canary: CanaryPlanIn | None = None


INPUT_FIELD = {"W13": "w13", "W15": "w15", "W31": "w31", "W32": "w32", "W33": "w33", "W34": "w34",
               "W25": "w25"}  # Batch 7 lane E: W25
INPUT_MODEL: dict[str, type[_Row]] = {"W13": W13Input, "W15": W15Input, "W31": W31Input, "W32": W32Input,
                                      "W33": W33Input, "W34": W34Input, "W25": W25Input}
PLATFORM = {"W13": "seo", "W15": "journey", "W31": "commercial", "W32": "commercial", "W33": "commercial",
            "W34": "release", "W25": "release"}


class B6FParams(_Row):
    """W13/W15/W31-W34 structured request (platform/channel "seo", "journey", "commercial" or "release"). Exactly
    the input of ``workflow`` is present. Every run ends pending an independent named human, or HELD."""

    workflow: Literal["W13", "W15", "W31", "W32", "W33", "W34", "W25"]
    note: Annotated[str, Field(min_length=3, max_length=500)] | None = None
    w13: W13Input | None = None
    w15: W15Input | None = None
    w31: W31Input | None = None
    w32: W32Input | None = None
    w33: W33Input | None = None
    w34: W34Input | None = None
    w25: W25Input | None = None  # Batch 7 lane E

    @model_validator(mode="after")
    def _exactly_one(self) -> "B6FParams":
        present = [w for w, f in INPUT_FIELD.items() if getattr(self, f) is not None]
        if present != [self.workflow]:
            raise ValueError(f"{self.workflow} carries exactly its own input ({INPUT_FIELD[self.workflow]})")
        return self

    def data(self) -> _Row:
        return getattr(self, INPUT_FIELD[self.workflow])


__all__ = ["B6FParams", "B6F_WORKFLOWS", "INPUT_FIELD", "INPUT_MODEL", "PLATFORM", "W13Input", "W15Input",
           "W31Input", "W32Input", "W33Input", "W34Input", "W25Input"]
