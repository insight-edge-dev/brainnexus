"""RC4 contract schemas and field map for K02-K24 (task T04; Mission 41 lane S8; sandbox).

PROPOSED, not frozen: every schema and the field map below are additions to the shared contract area
(``packages/schemas``) that need the L00 contract review. Nothing here changes an API, a table or a producer.

What this module holds
* ``RC4_FIELDS``: the RC4 field list of each contract, by NAME only (structural identifiers), with the source
  location by path and JSON pointer. The definitions stay in the frozen reference; none is copied here.
  K17-K24 share one envelope field list in the RC4 tree; its ``payload`` defers to typed domain fields, which are
  taken from the V5.0.1 baseline machine schemas (``V501_CONTRACTS``) and listed as tier ``payload``.
* one contract model per contract: the implementing Pydantic model itself where it is fully typed, otherwise a thin
  typed mirror of the real payload (``extra="forbid"``, frozen). A mirror is never free-standing: the conformance
  tests (``tests/test_rc4_contract_conformance.py``) validate the real producer's output against it.
* ``ENTRIES`` (rendered by ``render_field_map``): one entry per (contract, RC4 field): MAPPED (with the implementing
  attribute or DB column and the schema path), PROJECTED (Mission 44: the stored record alone lacks it, the read model
  ``core.rc4_projection`` joins it from other stored data, null with a reason where a record has none), NO_SOURCE (the
  system never records the fact; the read model says why, nothing is invented) or NOT_APPLICABLE (with the reason).

K12, K13 and K14 have no RC4 field list (component, interface and view items only), so no field-level schema exists
for them: K12 and K14 stay open at component / view level (``NO_FIELD_LIST``); K13, the API and interface boundary
contract, is covered by ``packages/contracts/openapi.json`` (``COVERED_ELSEWHERE``).

Rendered by ``apps/backend/scripts/export_schemas.py`` into ``packages/schemas/k<NN>_<slug>.schema.json`` and
``packages/schemas/rc4_contract_field_map.json`` (``./dev.sh test contracts`` runs it with ``--check``).

Import rule: this module imports producer modules for their types, so nothing imports it at module level except the
schema exporter and the tests; ``core.rc4_projection`` reads ``ENTRIES`` late, inside a function.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.agents.central_brain.contracts import AgentResult
from brain_nexus.agents.central_brain.skills_analytics import MetricFact
from brain_nexus.agents.central_brain.skills_b7e_w25 import W25Evidence
from brain_nexus.agents.central_brain.skills_guardian import AssetRow
from brain_nexus.agents.central_brain.skills_handoff import DecisionRef, Exclusion, SourceRef
from brain_nexus.agents.central_brain.skills_research import Opportunity
from brain_nexus.agents.central_brain.skills_security import AuditRecord, GrantRecord
from brain_nexus.analytics.native_b8e import NativeSnapshot
from brain_nexus.core import rc4_projection as rp
from brain_nexus.media.store import StoredAsset
from brain_nexus.sandbox.watchdog_router import WatchdogStateOut

MAP_VERSION = "0.2.0-proposed"
RC4_TREE = ("reference/frozen_rc4/RC3_LOCKED_HANDOFF/RC3_CORRECTIVE_OVERLAY/requirements/"
            "TEAM_REQUIREMENTS_TREE_RC3.json")
V501_CONTRACTS = "reference/frozen_rc4/RC3_LOCKED_HANDOFF/RC2_LOCKED_HANDOFF/V501_LOCKED_BASELINE/contracts"
V501_FILES = {"K17": "K17-incident.schema.json", "K18": "K18-resource-lifecycle.schema.json",
              "K19": "K19-usage.schema.json", "K20": "K20-credit-ledger.schema.json",
              "K21": "K21-entitlement.schema.json", "K22": "K22-client-grant.schema.json",
              "K23": "K23-dashboard.schema.json", "K24": "K24-release.schema.json"}
PROPOSED_NOTE = "PROPOSED (Mission 41 S8): L00 contract review pending; not frozen"


class _Contract(BaseModel):
    """A thin typed contract record: closed (unknown fields refused) and immutable."""

    model_config = ConfigDict(extra="forbid", frozen=True)


# ==== thin contract models (mirrors of real payloads) ==============================================================
# ---- K02: an issued Context Passport (skills_handoff.ContextPassport, passport stage) -------------------------------
class K02Task(_Contract):
    origin_workflow_id: str
    target_workflow_id: str
    receiver_role_id: str | None
    receiver_capability_ids: tuple[str, ...]
    objective: str
    subject_kind: Literal["calendar_entry", "execution"]
    subject_id: str


class K02Scope(_Contract):
    tenant_id: str
    brand_id: str
    property_id: str | None
    niche_id: None


class K02Subject(_Contract):
    kind: Literal["calendar_entry", "execution"]
    subject_id: str
    platform: str
    workflow_id: str | None
    status: str
    version: int | None
    asset_sha256: str | None
    blocked_sources: tuple[str, ...]
    missing_sources: tuple[str, ...]


class K02Versions(_Contract):
    context_version: str
    registry_sha256: str
    policy_version: int = Field(ge=0)
    policy_sha256: str | None


class K02ContextPassport(_Contract):
    """An issued Context Passport: the handoff step's typed dictionaries (task, scope, subject, versions) made
    explicit. The HOLD placeholder (subject not found) carries no subject and is not a K02 record."""

    passport_id: str
    task: K02Task
    scope: K02Scope
    subject: K02Subject
    sources: tuple[SourceRef, ...]
    hypotheses: tuple[SourceRef, ...]
    decisions: tuple[DecisionRef, ...]
    excluded: tuple[Exclusion, ...]
    conflicts: tuple[dict[str, Any], ...]
    versions: K02Versions
    gates: tuple[str, ...]
    expected_output: str
    next_owner: str
    due_date: str | None
    state: Literal["PASSPORT_ISSUED"]
    limit: int = Field(ge=1)
    trimmed: int = Field(ge=0)
    transcript_used: Literal[False]
    passport_sha256: str


# ---- K03: a brand memory record (memory_items row) ------------------------------------------------------------------
class K03MemoryRecord(_Contract):
    """One persisted brand memory row (``memory_items``), as JSON. The derived vector column ``embedding`` is not part
    of the record."""

    item_id: str
    tenant_id: str
    brand_id: str
    property_id: str | None
    content: str
    trust: Literal["trusted", "quarantined"]
    created_at: str
    kind: Literal["note", "knowledge", "guideline", "tone", "audience", "content_history", "feedback"]
    title: str | None
    source_ref: str
    version: int = Field(ge=1)
    supersedes: str | None
    status: Literal["active", "pending_approval", "approved", "rejected", "retracted"]
    tags: tuple[str, ...]
    content_sha256: str | None
    created_by: str | None
    confidence: Literal["low", "medium", "high"] | None
    confidence_reason: str | None
    expires_at: str | None
    retention_rule: Literal["until_replaced", "until_end_date"] | None


# ---- K07: a decision / approval record (approvals row) --------------------------------------------------------------
class K07ApprovalRecord(_Contract):
    """One persisted approval row (``approvals``), as JSON."""

    approval_id: str
    tenant_id: str
    brand_id: str | None
    property_id: str | None
    subject_ref: str
    asset_sha256: str | None
    author_id: str
    approver_id: str | None
    approver_role: str | None
    approver_human: bool
    risk_class: str
    level: str
    decision: Literal["PENDING", "GO", "REJECTED", "REVOKED"]
    source: str
    synthetic: bool
    expires_at: str | None
    created_at: str
    approver_kind: str | None
    decision_note: str | None
    revoked_by: str | None
    revoked_reason: str | None
    revoked_at: str | None
    revoked_by_policy: str | None
    content_version: int = Field(ge=1)
    invalidated_at: str | None
    invalidated_reason: str | None
    decided_at: str | None


# ---- K09: an agent prompt version release (skills_prompt.ReleaseOutput) ---------------------------------------------
class K09Links(_Contract):
    role_id: str
    capability_id: str
    manifest_version: str
    registry_sha256: str
    model_route: str
    tools: tuple[str, ...]
    input_schema: str | None
    output_schema: str | None
    implementation_version: str | None
    evaluation_sha256: str
    governance_receipt_sha256: str
    dossier_sha256: str
    memory_scope: dict[str, str]


class K09ActivePointer(_Contract):
    current_version_id: str
    current_prompt_sha256: str
    proposed_version_id: str
    moved: bool
    moves_on: str


class K09Canary(_Contract):
    status: str
    reason: str


class K09Rollback(_Contract):
    target_version_id: str
    target_prompt_sha256: str
    triggers: tuple[str, ...]
    on_critical_regression: str
    who: str


class K09PromptRelease(_Contract):
    """An immutable prompt version release bound to role, model route, tools, schemas, evaluation and rollback."""

    release_id: str
    version_id: str
    parent_version_id: str
    prompt_sha256: str
    sections: dict[str, str]
    links: K09Links
    compatibility: dict[str, bool]
    active_pointer: K09ActivePointer
    activation: Literal["PENDING_HUMAN_APPROVAL"]
    atomic: Literal[True]
    canary: K09Canary
    rollback: K09Rollback
    audit: dict[str, str]
    release_sha256: str


# ---- K10: a Think Tank session record (skills_thinktank.SessionRecordOutput) ----------------------------------------
class K10Participant(_Contract):
    lens: str
    role_id: str


class K10Option(_Contract):
    option_id: str
    title: str
    status: str


class K10Alternative(_Contract):
    option_id: str
    title: str
    status: str
    reason: str


class K10Dissent(_Contract):
    kind: Literal["preference", "reservation", "rejected_position"]
    lens: str
    role_id: str
    preferred_option_id: str | None
    reason: str


class K10Owner(_Contract):
    role: str
    level: str
    identity: str | None


class K10Record(_Contract):
    session_id: str
    question: str
    mode: Literal["fast", "collaborative", "think_tank", "executive_council"]
    participants: tuple[K10Participant, ...]
    decision: K10Option
    rationale: str
    rejected_alternatives: tuple[K10Alternative, ...]
    dissent: tuple[K10Dissent, ...]
    abstentions: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    rounds_used: int = Field(ge=0)
    max_rounds: int = Field(ge=1)
    decision_owner: K10Owner
    closure: Literal["PENDING_HUMAN_APPROVAL"]


class K10Versions(_Contract):
    registry_sha256: str
    context_version: str
    session_sha256: str
    records_sha256: str
    matrix_sha256: str
    plan_sha256: str
    review_sha256: str


class K10SessionRecord(_Contract):
    """A bounded Think Tank decision record (no transcript, no private reasoning) pending a named human."""

    record_id: str
    version_name: str
    record: K10Record
    versions: K10Versions
    passport_update: dict[str, Any]
    decision: Literal["HOLD_FOR_HUMAN_APPROVAL"]
    checks: dict[str, bool]
    hashes: dict[str, str]
    record_sha256: str


# ---- K11: a proposed connector access grant with its audit record ---------------------------------------------------
class K11AccessGrant(_Contract):
    """The grant stage of the security access step: exactly the proposed grant and its audit record."""

    stage: Literal["grant"]
    grant: GrantRecord
    audit: AuditRecord
    recovery: None = None


# ---- K15: one row of the source connector readiness matrix ----------------------------------------------------------
class K15SourceReadiness(_Contract):
    """One connector readiness row (names only; never a secret value)."""

    connector_id: str
    kind: Literal["manual", "mock", "real"]
    provider_category: str
    entitlement: Literal["OWNER_EXPORT", "SYNTHETIC", "UNKNOWN_PENDING_OWNER"]
    paid: bool | None
    env_var_names: tuple[str, ...]
    admitted_now: bool


# ---- K17: a watchdog incident (incidents row of the watchdog's own SQLite state) ------------------------------------
class K17Incident(_Contract):
    """One incident row of the independent watchdog's state file (SQLite: booleans are 0/1, times epoch ms)."""

    incident_id: str
    dedup_key: str
    service_id: str
    scope: str
    kind: str
    severity: str
    owner_role: str
    eta: str
    status: Literal["OPEN", "ACKED", "RESOLVED"]
    opened_at_ms: int
    acked_at_ms: int | None
    acked_by: str | None
    escalation_level: int = Field(ge=0)
    last_escalated_at_ms: int | None
    service_recovered_at_ms: int | None
    resolved_at_ms: int | None
    resolved_by: str | None
    resolution_reason: str | None
    suppressed_count: int = Field(ge=0)
    synthetic: int = Field(ge=0, le=1)


# ---- K19: a usage line (usage_records row) --------------------------------------------------------------------------
class K19UsageRecord(_Contract):
    """One persisted usage line (``usage_records``), as JSON (quantity as a decimal string; null = UNKNOWN)."""

    usage_record_id: str
    tenant_id: str
    brand_id: str | None
    property_id: str | None
    provider_id: str
    request_id: str
    line_id: str
    meter: str
    unit: str
    quantity: str | None = Field(pattern=r"^\d{1,18}(\.\d{1,6})?$")
    outcome: Literal["SUCCEEDED", "FAILED", "INCOMPLETE"]
    execution_id: str | None
    task_id: str | None
    step_id: str | None
    role_id: str | None
    capability_id: str | None
    asset_sha256: str | None
    reservation_id: str | None
    source: Literal["MOCK_GATEWAY", "RECORDED_EXPORT", "SYNTHETIC", "PROVIDER_GATEWAY"]
    synthetic: bool
    occurred_at: str
    record_sha256: str
    recorded_by: str
    replaces: str | None = None
    provider_account_ref: str | None = None
    created_at: str


# ---- K20: a credit ledger entry (credit_ledger_entries row) ---------------------------------------------------------
class K20CreditLedgerEntry(_Contract):
    """One persisted, append-only credit ledger entry (``credit_ledger_entries``), as JSON. Synthetic credits only.
    ``brand_id`` null: the client's own wallet."""

    transaction_id: str
    tenant_id: str
    brand_id: str | None
    wallet_id: str
    reservation_id: str | None
    kind: Literal["grant", "reserve", "settle", "release", "adjustment", "expiry"]
    idempotency_key: str
    granted_delta: int
    available_delta: int
    reserved_delta: int
    consumed_delta: int
    reason: str
    actor_id: str
    execution_id: str | None
    synthetic: Literal[True]
    created_at: str
    grant_kind: str | None = None
    expires_at: str | None = None
    expires_grant: str | None = None


# ---- K21: a client entitlement (client_entitlements row) ------------------------------------------------------------
class K21ClientEntitlement(_Contract):
    """One client organization's entitlement row (``client_entitlements``), as JSON. No price exists."""

    tenant_id: str
    plan_id: str | None
    overrides: dict[str, Any]
    credit_allocation_microcredits: int = Field(ge=0)
    spend_limit_microcredits: int = Field(ge=0)
    max_brands: int = Field(ge=0)
    max_accounts: int = Field(ge=0)
    max_automations: int = Field(ge=0)
    max_concurrent_runs: int = Field(ge=0)
    version: int = Field(ge=0)
    updated_by: str
    updated_at: str


# ---- K22: a client access grant (tenant_memberships row) ------------------------------------------------------------
class K22ClientGrant(_Contract):
    """One server-side membership grant (``tenant_memberships``), as JSON. Immutable except its revocation."""

    membership_id: str
    user_id: str
    tenant_id: str
    brand_id: str | None
    property_id: str | None
    actor_id: str
    roles: tuple[str, ...]
    kind: Literal["internal", "client"]
    human: bool
    active: bool
    created_by: str
    created_at: str
    revoked_at: str | None
    revoked_by: str | None


# ==== RC4 field lists (names only) ==================================================================================
V4_ENVELOPE = ("event_id", "tenant_id", "brand_id", "property_id", "task_id", "version", "occurred_at",
               "evidence_refs", "status", "payload")
RC4_FIELDS: dict[str, tuple[str, ...]] = {
    "K02": ("context_id", "task_id", "version", "objective", "tenant_id", "niche_id", "property_id", "audience",
            "platform", "opportunity_id", "evidence_refs", "policy_refs", "brand_profile_ref", "prior_decision_refs",
            "experiment_refs", "deliverable_contract", "memory_scope", "expiry_at", "hash"),
    "K03": ("memory_id", "scope", "tenant_id", "classification", "state", "owner", "version", "source_refs",
            "confidence", "valid_from", "expires_at", "retention_rule", "acl", "supersedes"),
    "K04": ("opportunity_id", "stream", "keyword_cluster", "demand_window", "sources", "geo_language", "relevance",
            "momentum", "original_value", "lifetime", "priority", "target_properties", "constraints", "status"),
    "K05": ("asset_id", "opportunity_id", "tenant_id", "property_id", "platform_account_id", "format",
            "context_version", "variant_id", "component_ids", "rights_refs", "artifact_refs", "approval_refs",
            "publication_id", "metric_refs"),
    "K06": ("task_id", "workflow_id", "assigned_role_id", "worker_id", "lease_until", "attempt", "max_attempts",
            "priority", "context_ref", "dependencies", "deadline", "approval_gates", "input_refs", "output_refs",
            "error_code"),
    "K07": ("decision_id", "scope", "level", "proposal", "options", "evidence_refs", "rationale", "risk_class",
            "required_approvals", "approval_state", "approved_by", "approval_timestamp", "expires_at",
            "approved_version", "action_result"),
    "K08": ("metric_id", "platform", "metric_name", "unit", "numerator_denominator", "scope", "observation_time",
            "retrieved_at", "value", "status", "permission", "coverage", "formula_version", "confidence", "source_ref",
            "conversion_event_id"),
    "K09": ("role_id", "passport_version", "prompt_version", "model_profile", "tools_allowlist", "memory_scope",
            "input_schema", "output_schema", "evaluation_suite", "approval_refs", "rollout_state", "last_known_good",
            "worker_limits"),
    "K10": ("session_id", "task_id", "mode", "context_version", "participants", "round_limit", "time_limit",
            "proposals", "disagreements", "synthesis", "gate_status", "closure", "learning_refs"),
    "K11": ("principal", "tenant_id", "property_id", "role", "connector_id", "permission_set", "ai_use_allowed",
            "credential_ref", "retention_rule", "revocation_state"),
    # K15 / K16 define matrices: the row keys are the structural fields (K15 also has a contract-level fallback).
    "K15": ("source", "history", "cadence", "access", "fallback"),
    "K16": ("platform", "native", "limit"),
    **{k: V4_ENVELOPE for k in ("K17", "K18", "K19", "K20", "K21", "K22", "K23", "K24")},
}
RC4_STATES: dict[str, tuple[str, ...]] = {
    "K06": ("queued", "leased", "running", "awaiting_evidence", "awaiting_approval", "blocked", "retry_wait",
            "completed", "failed", "cancelled", "dead_letter"),
}
V501_PAYLOAD: dict[str, tuple[str, ...]] = {
    "K17": ("incident_id", "asset_ref", "error_class", "severity", "owner_ref", "state", "safe_action",
            "ack_deadline"),
    "K18": ("resource_id", "resource_type", "owner_ref", "last_verified_at", "expiry_at", "renewal_status", "health"),
    "K19": ("provider", "model_or_tool", "request_id", "meter_line_id", "attempt_id", "agent_id", "workflow_id",
            "asset_id", "platform", "unit", "quantity_microunits", "native_currency", "native_cost_microunits",
            "inr_cost_micropaisa", "rate_version", "fx_ref", "outcome", "valuation", "provider_account_ref"),
    "K20": ("entry_id", "reservation_id", "kind", "delta_microcredits", "price_version", "idempotency_key",
            "policy_version", "approval_ref", "reservation_microcredits"),
    "K21": ("plan_id", "plan_version", "state", "feature_ids", "brand_limit", "included_microcredits", "valid_from",
            "valid_until", "payment_verification_ref", "checkout_enabled"),
    "K22": ("principal_ref", "client_id", "brand_ids", "property_ids", "role", "expires_at", "future_brands",
            "revoked", "grant_approval_ref", "authorized_admin_ref", "future_policy_ref"),
    "K23": ("view", "metric_id", "value", "unit", "availability", "observed_at", "scope_ids"),
    "K24": ("release_sha", "gate_id", "test_ids", "approver_ref", "decision", "actual_stage", "rollback_ref",
            "asset_hash", "approval_ref", "spend_limit_ref"),
}
NO_FIELD_LIST = {
    "K12": "the RC4 tree lists components and proposed defaults only (no field list)",
    "K14": "the RC4 tree lists views and visuals only (no field list)",
}
COVERED_ELSEWHERE = {
    "K13": "the RC4 tree lists interfaces (no field list); the API contract is packages/contracts/openapi.json",
}


def rc4_source(contract: str, tier: str, name: str) -> str:
    """Where an RC4 field is defined: a path and a JSON pointer (``*`` = every matrix row; never the definition
    text)."""
    idx = int(contract[1:]) - 1
    if tier == "payload":
        return f"{V501_CONTRACTS}/{V501_FILES[contract]}#/properties/{name}"
    if tier == "state":
        return f"{RC4_TREE}#/contracts/{idx}/states/{RC4_STATES[contract].index(name)}"
    if contract == "K15":
        return f"{RC4_TREE}#/contracts/{idx}/" + ("fallback" if name == "fallback" else f"matrix/*/{name}")
    if contract == "K16":
        return f"{RC4_TREE}#/contracts/{idx}/platformMetrics/*/{name}"
    return f"{RC4_TREE}#/contracts/{idx}/fields/{name}"


# ==== field map =====================================================================================================
MAPPED, MISSING, NOT_APPLICABLE = "MAPPED", "MISSING", "NOT_APPLICABLE"
PROJECTED, NO_SOURCE = "PROJECTED", "NO_SOURCE"
STATUS_MEANING = {
    MAPPED: "implemented by the named attribute(s) or DB column(s); the schema path(s) exist in the contract schema",
    PROJECTED: "the stored record alone lacks it; core.rc4_projection reads it from the named stored data, or returns null with a "
               "reason for a record that has none",
    NO_SOURCE: "the system never records this fact; the read model returns null with the reason given here",
    MISSING: "no implementation carries this field (never invented); remaining work",
    NOT_APPLICABLE: "always null for this record type by design; the reason is given",
}


@dataclass(frozen=True)
class ContractSpec:
    contract: str
    stem: str  # packages/schemas/<stem>.schema.json
    model: type[BaseModel]
    record: str  # the implementing record (module.Class or table)
    producer: str  # the real producer whose output the conformance test validates
    mirror: bool  # True: thin typed mirror of the record; False: the implementing model itself


# (tier, field, status, schema paths, json types of the first path ("a|b"), note); a state entry also names the
# status value. Paths are relative to the contract model ("$" = the record itself).
Entry = tuple[str, str, str, tuple[str, ...], str, str]

_F, _P, _S = "field", "payload", "state"


def _m(field: str, paths: tuple[str, ...] | str, types: str, note: str = "", tier: str = _F) -> Entry:
    return (tier, field, MAPPED, (paths,) if isinstance(paths, str) else paths, types, note)


def _x(field: str, note: str = "", tier: str = _F) -> Entry:
    return (tier, field, MISSING, (), "", note)


def _na(field: str, note: str, tier: str = _F) -> Entry:
    return (tier, field, NOT_APPLICABLE, (), "", note)


ENV_TENANT_NOTE = "the step input carries the scope; this record does not"
ENTRIES: dict[str, tuple[Entry, ...]] = {
    "K02": (
        _m("context_id", "passport_id", "string", "content-derived identifier (cp- + 16 hex of the passport digest), "
           "not a UUID"),
        _x("task_id", "the handoff task record (skills_handoff.TaskRecord.task_id) references the passport by "
           "passport_sha256; the passport carries no task id"),
        _x("version", "no integer passport version; versions.context_version is a digest of the assembled context"),
        _m("objective", "task.objective", "string", "the requested purpose of the handoff"),
        _m("tenant_id", "scope.tenant_id", "string"),
        _x("niche_id", "scope.niche_id exists but is always null: no niche is bound to a handoff"),
        _m("property_id", "scope.property_id", "string|null"),
        _x("audience", "no audience definition on the passport"),
        _m("platform", "subject.platform", "string"),
        _x("opportunity_id"),
        _m("evidence_refs", "sources", "array", "fact source references (item id, source ref, version, content "
           "digest, created_at, classification, relevance); no per-reference confidence"),
        _m("policy_refs", ("versions.policy_version", "versions.policy_sha256"), "integer",
           "one pinned brand policy version and its digest"),
        _x("brand_profile_ref", "brand tone/guideline items may appear among the sources; no brand profile reference"),
        _m("prior_decision_refs", "decisions", "array", "approval decision references (no rationale text)"),
        _x("experiment_refs"),
        _m("deliverable_contract", ("expected_output", "due_date", "gates", "next_owner"), "string",
           "expected output, due date, gates and next owner of the receiving step; no output schema reference"),
        _x("memory_scope", "no read/write memory authorization on the passport (brand scope is enforced by the "
           "producer)"),
        _x("expiry_at", "due_date is the task due date, not a passport expiry"),
        _m("hash", "passport_sha256", "string"),
    ),
    "K03": (
        _m("memory_id", "item_id", "string"),
        _m("scope", ("tenant_id", "brand_id", "property_id"), "string",
           "brand scope with an optional property; other scope levels are not on this record"),
        _m("tenant_id", "tenant_id", "string"),
        _x("classification", "kind is a content-type taxonomy (note, knowledge, guideline, tone, audience, "
           "content_history, feedback), not the RC4 classification"),
        _m("state", ("status", "trust"), "string", "status active/pending_approval/approved/rejected/retracted plus "
           "trust trusted/quarantined; supersession via a newer row's supersedes; no expired state"),
        _x("owner", "created_by records the author; there is no reviewer/owner field"),
        _m("version", "version", "integer"),
        _m("source_refs", "source_ref", "string", "one source reference per row"),
        _m("confidence", ("confidence", "confidence_reason"), "string|null", "stated by the person who added the entry"),
        _m("valid_from", "created_at", "string", "creation time; no separate validity start"),
        _m("expires_at", "expires_at", "string|null", "null: the entry has no end date"),
        _m("retention_rule", "retention_rule", "string|null", "until_replaced or until_end_date"),
        _x("acl", "access is enforced server-side by forced RLS on tenant and brand, not by a per-record ACL"),
        _m("supersedes", "supersedes", "string|null"),
    ),
    "K04": (
        _m("opportunity_id", "opportunity_id", "string"),
        _m("stream", ("stream", "stream_reason"), "string|null", "from the kind and the lifetime of the signal"),
        _x("keyword_cluster", "topic is a single verified topic, not a cluster of intents and phrases"),
        _x("demand_window"),
        _x("sources", "the opportunity references its verified dossier (dossier_id, signal_id), which holds the "
           "evidence refs; coverage and collection rights are not carried"),
        _x("geo_language"),
        _m("relevance", ("score", "rationale"), "number"),
        _x("momentum"),
        _x("original_value"),
        _m("lifetime", "expires_at", "string", "point expiry of the signal; no uncertainty estimate"),
        _m("priority", "urgency", "string", "high/medium/low urgency; the queued record ranks it later"),
        _x("target_properties"),
        _x("constraints", "risk carries a risk level only"),
        _m("status", "status", "string", "always PROPOSED on this record"),
    ),
    "K05": (
        _m("asset_id", "sha256", "string", "content address (sha256) of the stored file"),
        _x("opportunity_id"),
        _m("tenant_id", "tenant_id", "string"),
        _x("property_id", "assets are stored per tenant and brand"),
        _x("platform_account_id"),
        _m("format", "info.format", "string"),
        _x("context_version"),
        _x("variant_id"),
        _x("component_ids"),
        _m("rights_refs", ("provenance.license_status", "provenance.license_evidence_ref"), "string",
           "one provenance/rights record per asset"),
        _x("artifact_refs", "the stored asset is one immutable content-addressed file; no list of versioned "
           "artifact references"),
        _x("approval_refs"),
        _x("publication_id"),
        _x("metric_refs"),
    ),
    "K06": (
        _m("task_id", "task_id", "string", "<execution id>:<step id>, not a UUID"),
        _m("workflow_id", "workflow_version", "string", "workflow id pinned with a registry digest"),
        _m("assigned_role_id", "role_id", "string"),
        _m("worker_id", "worker_id", "string"),
        _x("lease_until", "the lease is the Temporal activity timeout; no lease expiry on the record"),
        _m("attempt", "lease_fence", "integer", "fencing token = attempt number"),
        _x("max_attempts", "carried by the plan step, not by the result"),
        _x("priority"),
        _m("context_ref", "context_version", "string"),
        _x("dependencies", "carried by the plan step (depends_on), not by the result"),
        _x("deadline"),
        _x("approval_gates", "the plan step carries its gate text"),
        _x("input_refs", "inputs are passed by value, not as immutable references"),
        _x("output_refs", "the output is inline (output, evidence_ids); no immutable output references"),
        _x("error_code", "a failed step raises a typed step failure (failure class); the result has no error code"),
        _x("queued", tier=_S), _x("leased", tier=_S), _x("running", tier=_S), _x("awaiting_evidence", tier=_S),
        _m("awaiting_approval", "status", "string", "NEEDS_REVIEW: the result waits for review", tier=_S),
        _m("blocked", "status", "string", "HELD", tier=_S),
        _x("retry_wait", "retries are bounded Temporal activity retries; no result state", tier=_S),
        _m("completed", "status", "string", "COMPLETED", tier=_S),
        _m("failed", "status", "string", "FAILED", tier=_S),
        _x("cancelled", tier=_S), _x("dead_letter", tier=_S),
    ),
    "K07": (
        _m("decision_id", "approval_id", "string"),
        _m("scope", ("tenant_id", "brand_id", "property_id", "subject_ref"), "string",
           "tenant/brand/property scope and the subject reference"),
        _m("level", "level", "string"),
        _x("proposal", "subject_ref references the subject (for example a task or content id); the proposed action "
           "is not on the record"),
        _x("options"),
        _x("evidence_refs"),
        _m("rationale", "decision_note", "string|null", "the deciding human's note"),
        _m("risk_class", "risk_class", "string"),
        _x("required_approvals", "resolved by deterministic policy code (approval policy, separation of duties); "
           "not stored on the record"),
        _m("approval_state", "decision", "string", "PENDING/GO/REJECTED/REVOKED; expiry via expires_at and "
           "invalidated_at (no expired value)"),
        _m("approved_by", ("approver_id", "approver_role", "approver_human", "approver_kind"), "string|null"),
        _x("approval_timestamp", "no decision time column (created_at is the request time; revoked_at and "
           "invalidated_at record later changes)"),
        _m("expires_at", "expires_at", "string|null"),
        _m("approved_version", ("asset_sha256", "content_version"), "string|null"),
        _x("action_result"),
    ),
    "K08": (
        _m("metric_id", ("metric", "definition_version"), "string",
           "metric catalog key plus definition version identify the definition"),
        _m("platform", "platform", "string"),
        _x("metric_name", "the catalog key is the only name; no official definition name is carried"),
        _m("unit", "unit", "string"),
        _m("numerator_denominator", ("numerator", "denominator"), "number|null", "of a rate, when its source gives them"),
        _m("scope", ("channel_id", "window_start_at", "window_end_at"), "string",
           "channel (account) plus period; no property or asset scope"),
        _m("observation_time", ("window_start_at", "window_end_at"), "string", "bounds of the observed period"),
        _m("retrieved_at", "observed_at", "string",
           "time the value was observed in its recorded source; nothing is fetched in the sandbox"),
        _m("value", "value", "number|null"),
        _m("status", ("status", "measure_class"), "string",
           "RECORDED/MISSING plus native/first_party/calculated/estimated; no stale status"),
        _x("permission", "the entitlement matrix row (skills_analytics.EntitlementRow) carries the access status; the "
           "fact does not"),
        _x("coverage", "missing_reason explains a missing value only"),
        _m("formula_version", "definition_version", "integer"),
        _m("confidence", ("confidence", "confidence_reason"), "string|null", "of an estimate only"),
        _m("source_ref", ("evidence_ref", "record_id"), "string"),
        _x("conversion_event_id"),
    ),
    "K09": (
        _m("role_id", "links.role_id", "string"),
        _m("passport_version", "links.manifest_version", "string", "the role's registry manifest version"),
        _m("prompt_version", ("version_id", "prompt_sha256"), "string"),
        _m("model_profile", "links.model_route", "string", "always the zero-spend mock route in the sandbox"),
        _m("tools_allowlist", "links.tools", "array"),
        _m("memory_scope", "links.memory_scope", "object", "the engine's rule for every step"),
        _m("input_schema", "links.input_schema", "string|null"),
        _m("output_schema", "links.output_schema", "string|null"),
        _m("evaluation_suite", "links.evaluation_sha256", "string", "digest of the independent evaluation record"),
        _x("approval_refs", "activation stays PENDING_HUMAN_APPROVAL; the human approval is recorded on the sandbox "
           "approval, not on the release"),
        _m("rollout_state", ("activation", "canary.status", "active_pointer.moved"), "string"),
        _m("last_known_good", ("rollback.target_version_id", "rollback.target_prompt_sha256"), "string"),
        _x("worker_limits"),
    ),
    "K10": (
        _m("session_id", "record.session_id", "string"),
        _x("task_id"),
        _m("mode", "record.mode", "string"),
        _m("context_version", "versions.context_version", "string"),
        _m("participants", ("record.participants", "record.decision_owner"), "array"),
        _m("round_limit", "record.max_rounds", "integer"),
        _x("time_limit"),
        _m("proposals", ("record.decision", "record.rejected_alternatives"), "object",
           "the chosen and rejected options in bounded form; per-participant positions are deliberately not kept"),
        _m("disagreements", "record.dissent", "array"),
        _m("synthesis", ("record.decision", "record.rationale"), "object"),
        _x("gate_status", "checks are record-integrity checks; gate results stay on the review step"),
        _m("closure", "record.closure", "string", "PENDING_HUMAN_APPROVAL until a named human decides"),
        _x("learning_refs", "passport_update proposes a decision summary; no validated learning references"),
    ),
    "K11": (
        _m("principal", "grant.grantee_role_id", "string",
           "the grantee is an agent role; the requesting principal is audit.actor"),
        _m("tenant_id", "audit.tenant_id", "string"),
        _x("property_id", "the grant scope is tenant and brand"),
        _x("role", "no founder/team/client/worker role class on the grant"),
        _m("connector_id", "grant.connector_id", "string"),
        _m("permission_set", ("grant.operations", "grant.tools"), "array"),
        _x("ai_use_allowed"),
        _m("credential_ref", ("grant.credential_ref", "grant.ref_fingerprint"), "string|null",
           "a vault reference only; the secret value is never seen"),
        _m("retention_rule", "grant.retention_rule", "string|null", "stated in the request, covered by its approval"),
        _x("revocation_state", "the grant is PROPOSED or DENY; the current grant's ACTIVE/REVOKED status is an "
           "input, not on this record"),
    ),
    "K15": (
        _m("source", ("connector_id", "provider_category"), "string",
           "the sandbox connector registry (one row per connector), not the RC4 source rows one-to-one"),
        _x("history"),
        _x("cadence", "polling intervals belong to a research source request, not to the connector registry"),
        _m("access", ("kind", "entitlement", "paid", "admitted_now"), "string"),
        _x("fallback", "the gateway refuses unapproved real connectors and names the manual-evidence fallback in its "
           "admission reason; the matrix row has no fallback field"),
    ),
    "K16": (
        _m("platform", "platform", "string", "enabled planning platforms only (youtube, whatsapp); the others are "
           "disabled by scope"),
        _m("native", "metrics", "array", "native metrics with the platform's own definition; value null when exposed "
           "without a value"),
        _x("limit", "coverage and reason describe this snapshot's access (NONE/SYNTHETIC/AUTHORIZED), not the "
           "platform's measurement limits"),
    ),
    "K17": (
        _x("event_id", "the watchdog journal (events.seq) records incident.opened; the incident row has no event id"),
        _x("tenant_id", "the watchdog scope is a service scope string, not a tenant"),
        _x("brand_id"), _x("property_id"), _x("task_id"), _x("version"),
        _m("occurred_at", "opened_at_ms", "integer", "epoch milliseconds, not RFC 3339"),
        _x("evidence_refs"),
        _x("status", "no observed/estimated/reconciled/unknown/held status"),
        _m("payload", "$", "object", "the incident row is the typed domain record (payload fields flattened, as in "
           "the V5.0.1 machine schema)"),
        _m("incident_id", "incident_id", "string", tier=_P),
        _m("asset_ref", "service_id", "string", "the monitored service", tier=_P),
        _m("error_class", "kind", "string", tier=_P),
        _m("severity", "severity", "string", "SEV<n> from the service registration, not P0-P3", tier=_P),
        _m("owner_ref", "owner_role", "string", "an owner role (named owner PENDING), not an individual", tier=_P),
        _m("state", ("status", "service_recovered_at_ms"), "string",
           "OPEN/ACKED/RESOLVED; recovering = service_recovered_at_ms set before resolution", tier=_P),
        _x("safe_action", "the freeze opened with the incident (freezes table) records the frozen actions; not on the "
           "incident row", tier=_P),
        _x("ack_deadline", "the registration's ack_timeout_s drives escalation; no per-incident deadline", tier=_P),
    ),
    "K18": (
        _x("event_id"), _x("tenant_id", ENV_TENANT_NOTE), _x("brand_id"), _x("property_id"), _x("task_id"),
        _x("version"), _x("occurred_at"),
        _m("evidence_refs", "renewal_evidence_ref", "string|null", "one renewal evidence reference"),
        _x("status"),
        _m("payload", "$", "object", "the inventory row is the typed domain record"),
        _m("resource_id", "asset_id", "string", tier=_P),
        _m("resource_type", "kind", "string", tier=_P),
        _x("owner_ref", "the input asset carries owner_role; the inventory row drops it", tier=_P),
        _x("last_verified_at", tier=_P),
        _m("expiry_at", "expires_at", "string|null", tier=_P),
        _x("renewal_status", "renewal evidence is recorded pending human verification; no verified/pending/failed/"
           "unknown status", tier=_P),
        _m("health", "status", "string", "ACTIVE/NOTICE/BLOCKED_EXPIRED/FLAGGED_UNKNOWN", tier=_P),
    ),
    "K19": (
        _m("event_id", "usage_record_id", "string",
           "content-derived id (ur- + 24 hex) of one request + meter line; the append-only line is the event"),
        _m("tenant_id", "tenant_id", "string"),
        _m("brand_id", "brand_id", "string|null", "null = tenant-shared usage"),
        _m("property_id", "property_id", "string|null"),
        _m("task_id", ("task_id", "execution_id"), "string|null"),
        _x("version", "append-only; a correction is a new line"),
        _m("occurred_at", "occurred_at", "string"),
        _x("evidence_refs", "record_sha256 is a content digest; no evidence references"),
        _x("status", "source and synthetic record provenance, not a valuation status"),
        _m("payload", "$", "object", "the usage line is the typed domain record"),
        _m("provider", "provider_id", "string", tier=_P),
        _x("model_or_tool", "meter names the metered unit, not the model or tool", tier=_P),
        _m("request_id", "request_id", "string", tier=_P),
        _m("meter_line_id", "line_id", "string", tier=_P),
        _x("attempt_id", tier=_P),
        _m("agent_id", "role_id", "string|null", tier=_P),
        _x("workflow_id", "execution_id and step_id trace the run; no workflow id", tier=_P),
        _m("asset_id", "asset_sha256", "string|null", tier=_P),
        _x("platform", tier=_P),
        _m("unit", "unit", "string", tier=_P),
        _m("quantity_microunits", "quantity", "string|null",
           "decimal string with up to 6 fractional digits (null = UNKNOWN), not integer microunits", tier=_P),
        _x("native_currency", "the currency is on the rate card; a line is priced at read time", tier=_P),
        _x("native_cost_microunits", "computed by usage_meter.price_line at read time, not stored", tier=_P),
        _x("inr_cost_micropaisa", "computed from FX evidence at read time, not stored", tier=_P),
        _x("rate_version", tier=_P), _x("fx_ref", tier=_P),
        _m("outcome", "outcome", "string", "SUCCEEDED/FAILED/INCOMPLETE", tier=_P),
        _x("valuation", tier=_P), _m("provider_account_ref", "provider_account_ref", "string|null",
                                              "a reference to the account, never a key", tier=_P),
    ),
    "K20": (
        _m("event_id", "transaction_id", "string", "the append-only entry is the event (same id as payload entry_id)"),
        _m("tenant_id", "tenant_id", "string"),
        _m("brand_id", "brand_id", "string|null", "null = the client's own wallet"),
        _na("property_id", "credit wallets belong to a client or a brand by design; an entry is never property-scoped"),
        _m("task_id", "execution_id", "string|null", "the originating Central Brain execution (null for operator "
           "grants)"),
        _x("version"),
        _m("occurred_at", "created_at", "string"),
        _x("evidence_refs"), _x("status"),
        _m("payload", "$", "object", "the ledger entry is the typed domain record"),
        _m("entry_id", "transaction_id", "string", tier=_P),
        _m("reservation_id", "reservation_id", "string|null", tier=_P),
        _m("kind", "kind", "string", "grant/reserve/settle/release/adjustment/expiry",
           tier=_P),
        _m("delta_microcredits", ("granted_delta", "available_delta", "reserved_delta", "consumed_delta"), "integer",
           "four balance deltas instead of one signed delta", tier=_P),
        _x("price_version", "on the reservation row (credit_reservations.price_version)",
           tier=_P),
        _m("idempotency_key", "idempotency_key", "string", tier=_P),
        _x("policy_version", tier=_P), _x("approval_ref", tier=_P),
        _x("reservation_microcredits", "on the reservation row (credit_reservations.amount_microcredits)", tier=_P),
    ),
    "K21": (
        _x("event_id", "one row per client keyed by tenant_id; no record id"),
        _m("tenant_id", "tenant_id", "string"),
        _na("brand_id", "client-level record by design (one per client organization)"),
        _na("property_id", "client-level record by design (one per client organization)"),
        _na("task_id", "administrative record changed by platform administrators, never task output"),
        _m("version", "version", "integer"),
        _m("occurred_at", "updated_at", "string", "time of the last change"),
        _x("evidence_refs"), _x("status"),
        _m("payload", "$", "object", "the entitlement row is the typed domain record"),
        _m("plan_id", "plan_id", "string|null", tier=_P),
        _x("plan_version", "the plan row has a version; the entitlement references plan_id only", tier=_P),
        _x("state", "the client lifecycle (onboarding/active/suspended/archived) is on the tenant row", tier=_P),
        _x("feature_ids", "plan entitlements and overrides are untyped JSON objects", tier=_P),
        _m("brand_limit", "max_brands", "integer", tier=_P),
        _m("included_microcredits", "credit_allocation_microcredits", "integer", tier=_P),
        _x("valid_from", tier=_P), _x("valid_until", tier=_P),
        _x("payment_verification_ref", "payments are simulated only (commercial inputs PENDING_OWNER)", tier=_P),
        _x("checkout_enabled", "no checkout exists (commercial OFF)", tier=_P),
    ),
    "K22": (
        _m("event_id", "membership_id", "string", "the grant record's identity"),
        _m("tenant_id", "tenant_id", "string"),
        _m("brand_id", "brand_id", "string|null", "null = tenant-wide"),
        _m("property_id", "property_id", "string|null"),
        _na("task_id", "administrative grant, never task output"),
        _x("version", "memberships are immutable; a change is a revocation plus a new grant"),
        _m("occurred_at", "created_at", "string"),
        _x("evidence_refs"), _x("status"),
        _m("payload", "$", "object", "the membership row is the typed domain record"),
        _m("principal_ref", ("actor_id", "user_id"), "string", tier=_P),
        _m("client_id", "tenant_id", "string", tier=_P),
        _m("brand_ids", "brand_id", "string|null", "one brand per grant (null = every brand of the client)", tier=_P),
        _m("property_ids", "property_id", "string|null", "one property per grant", tier=_P),
        _m("role", ("roles", "kind"), "array", "server-side roles; a client grant holds client roles only", tier=_P),
        _x("expires_at", "memberships do not expire (sessions do)", tier=_P),
        _x("future_brands", "a tenant-wide grant (brand_id null) covers later brands implicitly; no explicit flag",
           tier=_P),
        _m("revoked", ("active", "revoked_at", "revoked_by"), "boolean", "active is false once revoked", tier=_P),
        _x("grant_approval_ref", tier=_P),
        _m("authorized_admin_ref", "created_by", "string", tier=_P),
        _x("future_policy_ref", tier=_P),
    ),
    "K23": (
        _x("event_id"), _x("tenant_id", "a platform-level monitoring view; no tenant or brand scope"), _x("brand_id"),
        _x("property_id"),
        _na("task_id", "a read-only monitoring view, never task output"),
        _x("version"),
        _m("occurred_at", "checked_at", "string", "time the state was read"),
        _x("evidence_refs"), _x("status", "the view's status field is the availability of the watchdog state"),
        _m("payload", "$", "object", "the monitoring state is the typed domain record"),
        _x("view", "one implicit guardian/operations view; no view field", tier=_P),
        _x("metric_id", tier=_P),
        _x("value", "services, incidents and freezes are lists; no single metric value", tier=_P),
        _x("unit", tier=_P),
        _m("availability", "status", "string", "OK/MISSING/STALE/INVALID", tier=_P),
        _m("observed_at", "last_activity_at", "string|null", tier=_P),
        _x("scope_ids", "service scopes are on the service rows", tier=_P),
    ),
    "K24": (
        _x("event_id", "sha256 seals the record content; no event id"), _x("tenant_id", ENV_TENANT_NOTE),
        _x("brand_id"), _x("property_id"), _x("task_id"), _x("version"), _x("occurred_at"),
        _x("evidence_refs", "prior_sha256 chains the previous evidence record; no evidence references"),
        _m("status", "status", "string", "PREPARED_PENDING_REVIEW/NOT_GREEN/HELD/P0_OPEN/BLOCKED"),
        _m("payload", "$", "object", "the evidence record is the typed domain record"),
        _x("release_sha", tier=_P),
        _x("gate_id", "required approvals are listed per gate inside untyped rows", tier=_P),
        _x("test_ids", tier=_P),
        _x("approver_ref", "an untyped row field, always null: no GO is ever recorded", tier=_P),
        _x("decision", "the request's recommendation is an untyped row field; no held/go/no_go decision is recorded",
           tier=_P),
        _x("actual_stage", tier=_P),
        _x("rollback_ref", "an untyped row field", tier=_P),
        _x("asset_hash", tier=_P), _x("approval_ref", tier=_P), _x("spend_limit_ref", tier=_P),
    ),
}

STATE_VALUES = {("K06", "awaiting_approval"): "NEEDS_REVIEW", ("K06", "blocked"): "HELD",
                ("K06", "completed"): "COMPLETED", ("K06", "failed"): "FAILED"}

CB = "brain_nexus.agents.central_brain"
CONTRACT_SPECS: dict[str, ContractSpec] = {s.contract: s for s in (
    ContractSpec("K02", "k02_context_passport", K02ContextPassport, f"{CB}.skills_handoff.ContextPassport",
                 f"{CB}.skills_handoff.memory_context (passport stage, issued)", True),
    ContractSpec("K03", "k03_memory_record", K03MemoryRecord, "table memory_items",
                 "brain_nexus.memory.brand_memory.BrandMemory.add_knowledge", True),
    ContractSpec("K04", "k04_opportunity_dossier", Opportunity, f"{CB}.skills_research.Opportunity",
                 f"{CB}.skills_research.score_opportunities", False),
    ContractSpec("K05", "k05_asset_dna", StoredAsset, "brain_nexus.media.store.StoredAsset",
                 "brain_nexus.media.store.LocalAssetStore.put", False),
    ContractSpec("K06", "k06_workflow_task", AgentResult, f"{CB}.contracts.AgentResult",
                 f"{CB}.engine.StepEngine.execute", False),
    ContractSpec("K07", "k07_decision_approval", K07ApprovalRecord, "table approvals",
                 "brain_nexus.workflows.activities.ContentActivities.request_approval", True),
    ContractSpec("K08", "k08_native_metric", MetricFact, f"{CB}.skills_analytics.MetricFact",
                 f"{CB}.skills_analytics.metric_facts", False),
    ContractSpec("K09", "k09_agent_prompt_manifest", K09PromptRelease, f"{CB}.skills_prompt.ReleaseOutput",
                 f"{CB}.skills_prompt.versioned_release", True),
    ContractSpec("K10", "k10_think_tank_record", K10SessionRecord, f"{CB}.skills_thinktank.SessionRecordOutput",
                 f"{CB}.skills_thinktank.session_record", True),
    ContractSpec("K11", "k11_access_permission", K11AccessGrant, f"{CB}.skills_security.AccessOutput",
                 f"{CB}.skills_security.security_access (grant stage)", True),
    ContractSpec("K15", "k15_source_matrix", K15SourceReadiness, "brain_nexus.connectors.source_connectors.CONNECTORS",
                 "brain_nexus.connectors.source_connectors.readiness_rows", True),
    ContractSpec("K16", "k16_platform_metrics", NativeSnapshot, "brain_nexus.analytics.native_b8e.NativeSnapshot",
                 "brain_nexus.analytics.native_b8e.SyntheticNativeAnalytics.snapshot (and DisabledNativeAnalytics)",
                 False),
    ContractSpec("K17", "k17_incident", K17Incident, "table incidents (watchdog SQLite state)",
                 "brain_nexus.analytics.watchdog.detector.evaluate", True),
    ContractSpec("K18", "k18_resource_lifecycle", AssetRow, f"{CB}.skills_guardian.AssetRow",
                 f"{CB}.skills_guardian.asset_inventory", False),
    ContractSpec("K19", "k19_usage", K19UsageRecord, "table usage_records",
                 "POST /sandbox/v1/usage/records (brain_nexus.sandbox.usage_router)", True),
    ContractSpec("K20", "k20_credit_ledger", K20CreditLedgerEntry, "table credit_ledger_entries",
                 f"{CB}.credit_ledger.grant and .reserve", True),
    ContractSpec("K21", "k21_entitlement", K21ClientEntitlement, "table client_entitlements",
                 "brain_nexus.core.clients.ClientStore.create", True),
    ContractSpec("K22", "k22_client_grant", K22ClientGrant, "table tenant_memberships",
                 "brain_nexus.core.identity_store.DbMembershipStore.grant and .revoke", True),
    ContractSpec("K23", "k23_dashboard", WatchdogStateOut, "brain_nexus.sandbox.watchdog_router.WatchdogStateOut",
                 "brain_nexus.sandbox.watchdog_router.read_watchdog_state", False),
    ContractSpec("K24", "k24_release", W25Evidence, f"{CB}.skills_b7e_w25.W25Evidence",
                 f"{CB}.skills_b7e_w25.go_no_go_request", False),
)}

# The registry the schema exporter renders: file stem -> contract model.
RC4_CONTRACT_MODELS: dict[str, type[BaseModel]] = {s.stem: s.model for s in CONTRACT_SPECS.values()}
_BY_STEM: dict[str, ContractSpec] = {s.stem: s for s in CONTRACT_SPECS.values()}


def rc4_field_list(contract: str) -> list[tuple[str, str]]:
    """Every (tier, field) of a contract's RC4 field list, in source order."""
    out = [("field", f) for f in RC4_FIELDS[contract]]
    out += [("payload", f) for f in V501_PAYLOAD.get(contract, ())]
    out += [("state", f) for f in RC4_STATES.get(contract, ())]
    return out


def closed(model: type[BaseModel]) -> bool:
    """Unknown fields are refused (the schema root says ``additionalProperties: false``)."""
    return model.model_config.get("extra") == "forbid"


def _qualname(model: type[BaseModel]) -> str:
    return f"{model.__module__}.{model.__qualname__}"


def field_entries(contract: str) -> list[dict[str, Any]]:
    spec = CONTRACT_SPECS[contract]
    out = []
    for tier, field, status, paths, types, note in ENTRIES[contract]:
        e: dict[str, Any] = {"contract": contract, "tier": tier, "field": field,
                             "source": rc4_source(contract, tier, field), "status": status}
        if status == MAPPED:
            e["implemented_by"] = [spec.record if p == "$" else f"{spec.record}.{p}" for p in paths]
            e["schema_paths"] = list(paths)
            e["types"] = types.split("|")
            if (contract, field) in STATE_VALUES:
                e["schema_value"] = STATE_VALUES[(contract, field)]
        if status == MISSING and field in rp.SOURCES.get(contract, {}):
            e.update(status=PROJECTED, projected_from=rp.SOURCES[contract][field])
        elif status == MISSING and field in rp.NO_SOURCE.get(contract, {}):
            e.update(status=NO_SOURCE, reason=rp.NO_SOURCE[contract][field])
        if note:
            e["note"] = note
        out.append(e)
    return out


def contract_summary(contract: str) -> dict[str, Any]:
    spec = CONTRACT_SPECS[contract]
    entries = field_entries(contract)
    by = {s: [f"{e['tier']}:{e['field']}" if e["tier"] != "field" else e["field"] for e in entries
              if e["status"] == s] for s in (MAPPED, PROJECTED, NO_SOURCE, MISSING, NOT_APPLICABLE)}
    return {"schema": f"packages/schemas/{spec.stem}.schema.json", "model": _qualname(spec.model),
            "mirror_of" if spec.mirror else "implementing_model": spec.record, "producer": spec.producer,
            "closed": closed(spec.model), "counts": {"rc4_fields": len(entries), **{s: len(v) for s, v in by.items()}},
            "projected": by[PROJECTED], "no_source": by[NO_SOURCE], "missing": by[MISSING], "not_applicable": by[NOT_APPLICABLE]}


def render_field_map() -> dict[str, Any]:
    contracts: dict[str, Any] = {k: contract_summary(k) for k in sorted(CONTRACT_SPECS)}
    for k, why in NO_FIELD_LIST.items():
        contracts[k] = {"schema": None, "rc4_field_list": False, "remaining": "component/view-level conformance",
                        "note": why + "; no field-level schema is possible without inventing fields"}
    for k, why in COVERED_ELSEWHERE.items():
        contracts[k] = {"schema": None, "rc4_field_list": False, "covered_by": "packages/contracts/openapi.json",
                        "note": why}
    return {"$comment": f"{PROPOSED_NOTE}. Generated from brain_nexus.core.rc4_contracts by "
                        "apps/backend/scripts/export_schemas.py. Field names are structural identifiers; their "
                        "definitions stay in the referenced sources (path and JSON pointer only).",
            "version": MAP_VERSION, "sources": {"rc4_tree": RC4_TREE, "v501_contract_schemas": V501_CONTRACTS},
            "statuses": STATUS_MEANING,
            "tiers": {"field": "RC4 tree field (or matrix row key for K15/K16)",
                      "payload": "typed domain field of the shared envelope's payload (V5.0.1 machine schema)",
                      "state": "RC4 task state; mapped to a value of the schema path"},
            "contracts": dict(sorted(contracts.items())),
            "fields": [e for k in sorted(CONTRACT_SPECS) for e in field_entries(k)]}


def schema_comment(stem: str) -> str:
    spec = _BY_STEM[stem]
    how = f"thin typed mirror of {spec.record}" if spec.mirror else "the implementing model itself"
    return (f"{PROPOSED_NOTE}. RC4 contract {spec.contract} schema generated from {_qualname(spec.model)} ({how}); "
            "field mapping: packages/schemas/rc4_contract_field_map.json")


def rc4_contract_schema(stem: str) -> dict[str, Any]:
    """The JSON Schema (draft 2020-12) of one contract model, as exported to packages/schemas/<stem>.schema.json."""
    spec = _BY_STEM[stem]
    schema = spec.model.model_json_schema(mode="validation")
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["$comment"] = schema_comment(stem)
    return schema


__all__ = ["RC4_CONTRACT_MODELS", "CONTRACT_SPECS", "RC4_FIELDS", "RC4_STATES", "V501_PAYLOAD", "ENTRIES",
           "NO_FIELD_LIST", "COVERED_ELSEWHERE", "STATE_VALUES", "MAPPED", "MISSING", "NOT_APPLICABLE",
           "rc4_field_list", "field_entries", "render_field_map", "schema_comment", "rc4_contract_schema", "closed",
           "rc4_source", "PROJECTED", "NO_SOURCE"]
