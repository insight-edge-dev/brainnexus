/**
 * AUTO-GENERATED — do not edit by hand.
 * Source: packages/contracts/openapi.json (exported from the backend prototype by
 * apps/backend/scripts/export_openapi.py). Regenerate with: npm run gen:api
 * PROTOTYPE /sandbox/v1 contract; not T04 and not the frozen baseline.
 */

/** RFC 3339 UTC timestamp, exactly YYYY-MM-DDTHH:MM:SS.mmmZ */
export type UtcTimestamp = string;

export interface Ack {
  "record_id": string;
  "schema_version"?: string;
  "status": AckStatus;
  "trace_id": string;
}

export type AckStatus = "accepted" | "duplicate" | "held";

export interface AgentFactoryCreate {
  "brand_id": string;
  "limits": CapacityLimitsCreate;
  "proposal"?: RoleProposalCreate | null;
  "samples"?: WorkloadSampleCreate[];
  "summary": string;
  "target": FactoryTargetCreate;
  "target_role_id": string;
  "trigger": "persistent_backlog" | "deadline_breach" | "capability_gap" | "worker_failure" | "expansion_request";
}

export interface AgentFactoryList {
  "items": AgentFactoryResult[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface AgentFactoryResult {
  "action"?: string | null;
  "activated"?: false;
  "alternatives"?: FactoryAlternativeOut[];
  "approval_decision"?: string | null;
  "approval_id": string | null;
  "approval_requirement"?: string | null;
  "bottleneck"?: string | null;
  "candidate_id"?: string | null;
  "candidate_status"?: string | null;
  "capacity_label"?: string | null;
  "created_at"?: string | null;
  "current_workers"?: number | null;
  "denials"?: string[];
  "evaluation_checks"?: FactoryCheckOut[];
  "execution_id": string;
  "failure_code"?: string | null;
  "failure_message"?: string | null;
  "holds"?: string[];
  "lifecycle_state"?: string | null;
  "load_pattern"?: string | null;
  "measured"?: Record<string, unknown>;
  "problems"?: string[];
  "proposal_decision"?: string | null;
  "proposal_kind"?: string | null;
  "published"?: false;
  "recommendation"?: string | null;
  "recommended_workers"?: number | null;
  "registry_changed"?: false;
  "rejected_duplicative_roles"?: string[];
  "spec_workflow_id": string | null;
  "status": string;
  "steps"?: ExecutionStepOut[];
  "synthetic"?: true;
  "target_role_id": string;
  "trigger"?: string | null;
}

export interface AgentItem {
  "capabilities": string[];
  "last_run"?: UtcTimestamp | null;
  "name": string;
  "role_id": string;
  "status": string;
  "synthetic"?: true;
  "tools": string[];
}

export interface AgentList {
  "items": AgentItem[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface ApprovalDecisionRequest {
  "asset_hash": string;
  "decision": "approve" | "reject";
  "note"?: string | null;
}

export interface ApprovalDecisionResponse {
  "approval_id": string;
  "approver_id": string;
  "approver_kind"?: "SANDBOX_SYNTHETIC";
  "decision": "GO" | "REJECTED";
  "receipt": Record<string, unknown> | null;
  "synthetic"?: true;
}

export interface ApprovalItem {
  "approval_id": string;
  "approver_id": string | null;
  "approver_kind": string | null;
  "asset_hash": string | null;
  "brand_id": string | null;
  "decision": "PENDING" | "GO" | "REJECTED" | "REVOKED";
  "hold_reason": string | null;
  "kind": "content" | "regulated" | "signal";
  "note": string | null;
  "property_id": string | null;
  "regulated": boolean;
  "requested_at": UtcTimestamp;
  "revoked_reason"?: string | null;
  "subject_ref": string;
  "synthetic"?: true;
  "title": string;
}

export interface ApprovalList {
  "items": ApprovalItem[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface ApprovalSummary {
  "approval_id": string;
  "asset_hash"?: string | null;
  "status": string;
}

export interface ArticleCheckOut {
  "capability_id": string;
  "check": string;
  "detail": string;
  "status": string;
}

export interface ArticleCreate {
  "audience": string;
  "brand_id": string;
  "distribution_platforms"?: ("whatsapp" | "youtube")[];
  "knowledge_refs"?: string[];
  "primary_keyword": string;
  "purpose": string;
  "research_notes"?: ArticleResearchNoteCreate[];
  "resource_kind"?: "evergreen" | "current" | "original";
  "secondary_keywords"?: string[];
  "sections"?: string[];
  "slug"?: string | null;
  "structured_data_type"?: "Article" | "FAQPage" | "none";
  "title": string;
}

export interface ArticleList {
  "items": ArticleResult[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface ArticleResearchNoteCreate {
  "note_id": string;
  "source_ref": string;
  "synthetic"?: true;
  "text": string;
}

export interface ArticleResult {
  "approval_decision"?: string | null;
  "approval_id"?: string | null;
  "approval_level"?: string | null;
  "approver_role"?: string | null;
  "article_sha256"?: string | null;
  "canonical_path"?: string | null;
  "claims"?: (Record<string, unknown>)[];
  "created_at"?: string | null;
  "distribution"?: (Record<string, unknown>)[];
  "distribution_rejected"?: (Record<string, string>)[];
  "evidence_gaps"?: string[];
  "evidence_ids"?: string[];
  "execution_id": string;
  "factcheck_decision"?: string | null;
  "failure_code"?: string | null;
  "failure_message"?: string | null;
  "findings"?: (Record<string, string>)[];
  "hold_code"?: string | null;
  "indexing"?: "NOT_ASSUMED";
  "meta_description"?: string | null;
  "meta_title"?: string | null;
  "payload_sha256"?: string | null;
  "published"?: false;
  "purpose"?: string | null;
  "quarantined_notes"?: string[];
  "ranking"?: "NOT_ASSUMED";
  "rejected_refs"?: (Record<string, string>)[];
  "research_context"?: (Record<string, unknown>)[];
  "sections"?: ArticleSectionOut[];
  "slug"?: string | null;
  "spec_workflow_id"?: string | null;
  "status": string;
  "structured_data"?: Record<string, unknown> | null;
  "synthetic"?: true;
  "technical_checks"?: ArticleCheckOut[];
  "title"?: string | null;
  "uniqueness"?: Record<string, unknown>;
  "website_publishing_enabled"?: false;
}

export interface ArticleRulesOut {
  "duplicate_purpose_threshold": number;
  "gates": string[];
  "min_knowledge_items": number;
  "min_sections": number;
  "min_words": number;
  "not_run_checks": ArticleCheckOut[];
  "note": string;
  "synthetic"?: true;
  "website_publishing_enabled"?: false;
  "website_scope": string;
}

export interface ArticleSectionOut {
  "heading": string;
  "section_id": string;
  "sentences"?: ArticleSentenceOut[];
}

export interface ArticleSentenceOut {
  "support": string[];
  "text": string;
}

export interface AuditItem {
  "actor_id": string;
  "brand_id": string | null;
  "chain_index": number;
  "correlation_id": string;
  "created_at": UtcTimestamp;
  "event_type": string;
  "key_id": string;
  "record_hash": string;
}

export interface AuditResponse {
  "chain_reason": string;
  "chain_valid": boolean;
  "items": AuditItem[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface BrainAgentItem {
  "allowed_tools": string[];
  "department": string;
  "executable_capabilities": string[];
  "implemented_capabilities": string[];
  "name": string;
  "owned_capabilities": string[];
  "role_id": string;
  "spec_execution_status": string | null;
  "status": "DEFINED" | "REGISTERED" | "IMPLEMENTED" | "TESTED" | "EXECUTABLE";
}

export interface BrainExecutionList {
  "items": BrainExecutionOut[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface BrainExecutionOut {
  "approval_id": string | null;
  "brand_id": string;
  "context": Record<string, unknown> | null;
  "correlation_id": string;
  "created_at": UtcTimestamp;
  "events": (Record<string, unknown>)[];
  "execution_id": string;
  "failure": Record<string, unknown> | null;
  "intent": Record<string, unknown> | null;
  "objective": Record<string, unknown>;
  "plan": Record<string, unknown> | null;
  "property_id": string | null;
  "result": Record<string, unknown> | null;
  "sanitization_notes": string[];
  "spec_workflow_id": string | null;
  "status": string;
  "steps": (Record<string, unknown>)[];
  "synthetic"?: true;
  "temporal_workflow_id": string;
  "updated_at": UtcTimestamp;
}

export interface BrainObjectiveCreate {
  "brand_id": string;
  "channel_id": string;
  "format"?: string;
  "objective": string;
  "platform": string;
  "property_id"?: string | null;
}

export interface BrainRegistryResponse {
  "agents": BrainAgentItem[];
  "counts": Record<string, number>;
  "llm_reasoning"?: false;
  "registry_sha256": string;
  "routing"?: "deterministic_rules_v1";
  "source": Record<string, unknown>;
  "synthetic"?: true;
}

export interface BrandItem {
  "brand_id": string;
  "memory_item_count": number;
  "name": string;
  "synthetic"?: true;
  "tenant_id": string;
  "voice_summary": string;
}

export interface BrandList {
  "items": BrandItem[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface CalendarActionResult {
  "entry": CalendarEntryOut;
  "execution"?: CalendarExecutionSummary | null;
  "synthetic"?: true;
}

export interface CalendarCancel {
  "reason": string;
}

export interface CalendarEntryCreate {
  "angle"?: string | null;
  "brand_id": string;
  "category"?: string;
  "channel_id": string;
  "format"?: "text_post" | "short_video" | "long_video" | "static_post" | "carousel" | null;
  "planned_date": string;
  "priority"?: number;
  "property_id"?: string | null;
  "slot_local": string;
  "timezone"?: string | null;
  "topic": string;
}

export interface CalendarEntryDetail {
  "entry": CalendarEntryOut;
  "events": CalendarEventOut[];
  "schedules": ScheduleIntentOut[];
  "synthetic"?: true;
}

export interface CalendarEntryList {
  "counts": Record<string, number>;
  "items": CalendarEntryOut[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface CalendarEntryOut {
  "angle": string | null;
  "approval_id": string | null;
  "brand_id": string;
  "category": string;
  "channel_id": string;
  "content_execution_id": string | null;
  "created_at": UtcTimestamp;
  "created_by": string;
  "decision_sha256": string | null;
  "entry_id": string;
  "financial": boolean;
  "format": string;
  "knowledge_item_ids": string[];
  "last_error": string | null;
  "plan_approval_id": string | null;
  "planned_date": string;
  "platform": string;
  "priority": number;
  "property_id": string | null;
  "schedule_execution_id": string | null;
  "scheduled_at_utc": string | null;
  "slot_local": string;
  "source": string;
  "source_execution_id": string | null;
  "status": string;
  "synthetic"?: true;
  "timezone": string;
  "topic": string;
  "topic_key": string;
  "trend_origin": boolean;
  "updated_at": UtcTimestamp;
  "version": number;
  "workflow_id": string;
}

export interface CalendarEventOut {
  "actor_id": string;
  "created_at": UtcTimestamp;
  "event_id": number;
  "from_status": string | null;
  "intent_id": string | null;
  "kind": string;
  "payload": Record<string, unknown>;
  "to_status": string | null;
}

export interface CalendarExecutionSummary {
  "approval_id": string | null;
  "entry_ids"?: string[];
  "excluded_count"?: number;
  "execution_id": string;
  "failure_code"?: string | null;
  "failure_message"?: string | null;
  "intent_id"?: string | null;
  "notes"?: string[];
  "publish_state"?: "NOT_PUBLISHED" | null;
  "published"?: false;
  "spec_workflow_id": string | null;
  "status": string;
  "synthetic"?: true;
  "unfilled_count"?: number;
}

export interface CalendarList {
  "items": CalendarSlot[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface CalendarPlanCreate {
  "brand_id": string;
  "channel_ids"?: string[];
  "horizon_days"?: number;
  "property_id"?: string | null;
  "research_inputs"?: ResearchInputIn[];
  "start_date": string;
}

export interface CalendarReschedule {
  "expected_version": number;
  "planned_date": string;
  "slot_local": string;
  "timezone": string;
}

export interface CalendarSlot {
  "brand_id": string;
  "channel_id": string;
  "platform": string;
  "scheduled_at": UtcTimestamp;
  "slot_id": string;
  "status"?: "PLANNED_SYNTHETIC";
  "synthetic"?: true;
}

export interface CapacityLimitsCreate {
  "account_quota_per_hour"?: number | null;
  "benchmark_tasks_per_worker_hour"?: number | null;
  "cooldown_minutes"?: number;
  "current_workers": number;
  "last_scale_change_at"?: string | null;
  "max_workers": number;
  "memory_ceiling_pct"?: number;
  "memory_per_worker_pct": number;
}

export interface ChannelConfigItem {
  "channel_id": string;
  "label": string | null;
  "min_gap_minutes": number;
  "platform": string;
  "posts_per_week": number;
  "slots": string[];
  "source": "configured" | "sandbox_default";
  "timezone": string;
  "updated_by": string | null;
}

export interface ChannelConfigList {
  "items": ChannelConfigItem[];
  "synthetic"?: true;
}

export interface ChannelConfigUpdate {
  "min_gap_minutes"?: number;
  "posts_per_week": number;
  "slots": string[];
  "timezone": string;
}

export interface ChannelItem {
  "brand_id": string;
  "channel_id": string;
  "label": string;
  "live_enabled"?: false;
  "planning_scope": boolean;
  "platform": string;
  "state": "PLANNING_SCOPE_LIVE_OFF" | "OFF" | "PENDING_OWNER_DECISION";
  "synthetic"?: true;
}

export interface ChannelList {
  "items": ChannelItem[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface CockpitCardOut {
  "authority": "human_decides";
  "basis": string;
  "card_id": string;
  "console_path": string;
  "detail": string;
  "kind": "APPROVAL_PENDING" | "POLICY_HOLD" | "FAILURE" | "THIN_KNOWLEDGE" | "EVIDENCE_GAP" | "CONTENT_PRIORITY";
  "performs_action": false;
  "record": Record<string, unknown>;
  "record_at": string | null;
  "required_human_action": string;
  "severity": "BLOCKING" | "ATTENTION" | "INFO";
  "synthetic": boolean;
  "title": string;
}

export interface CockpitCardsMetaOut {
  "dropped_without_record": number;
  "order_rule": string;
  "truncated": number;
}

export interface CockpitClientMeasureOut {
  "breakdown": (Record<string, unknown>)[];
  "definition": string;
  "label": string;
  "last_seen_at": string | null;
  "measure_id": string;
  "missing_reason": string | null;
  "status": "MEASURED" | "MISSING";
  "unit": "count";
  "value": number | null;
}

export interface CockpitClientViewOut {
  "as_of": string | null;
  "brand_id": string | null;
  "data_last_seen_at": string | null;
  "excluded": string[];
  "measures": CockpitClientMeasureOut[];
  "stream_status": string | null;
  "synthetic"?: true;
  "window_days": number | null;
}

export interface CockpitExceptionOut {
  "card_id": string;
  "kind": string;
  "record": Record<string, unknown>;
  "required_human_action": string;
  "title": string;
}

export interface CockpitLastReportOut {
  "approval_decision": string | null;
  "approval_id": string | null;
  "created_at": string | null;
  "execution_id": string;
  "status": string;
}

export interface CockpitMeasureOut {
  "breakdown": (Record<string, unknown>)[];
  "client_visible": boolean;
  "definition": string;
  "label": string;
  "last_seen_at": string | null;
  "measure_id": string;
  "missing_reason": string | null;
  "source": string;
  "status": "MEASURED" | "MISSING";
  "unit": "count";
  "value": number | null;
}

export interface CockpitReportCreate {
  "brand_id"?: string | null;
  "trigger"?: "routine_reporting_window" | "approval_request" | "new_event_insight" | "user_review";
  "window_days"?: number;
}

export interface CockpitReportList {
  "items": CockpitReportResult[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface CockpitReportResult {
  "approval_decision"?: string | null;
  "approval_id": string | null;
  "audience": string | null;
  "card_count": number | null;
  "client_view": CockpitClientViewOut | null;
  "client_view_sha256": string | null;
  "created_at": string | null;
  "exceptions"?: CockpitExceptionOut[];
  "execution_id": string;
  "failure_code": string | null;
  "failure_message": string | null;
  "measure_count": number | null;
  "performs_actions"?: false;
  "published"?: false;
  "spec_workflow_id": string | null;
  "status": string;
  "stream_status": string | null;
  "synthetic"?: true;
}

export interface CockpitScopeOut {
  "allowed_sections": string[];
  "audience": "founder" | "team" | "client" | null;
  "brand_id": string;
  "browser_only_security"?: false;
  "decision": "ALLOW" | "DENY";
  "denied_sections": string[];
  "enforced_by": string;
  "foreign_brand_rows": number;
  "reasons": string[];
  "requester_roles": string[];
  "scope_sha256": string;
  "tenant_wide": boolean;
}

export interface CockpitSnapshotOut {
  "activity_stream": CockpitStreamOut | null;
  "as_of": string;
  "audience": "founder" | "team" | "client" | null;
  "brand_id": string;
  "cards_meta": CockpitCardsMetaOut | null;
  "client_view": CockpitClientViewOut | null;
  "client_view_approval_id": string | null;
  "client_view_status": "APPROVED" | "PREVIEW_NOT_APPROVED" | "NONE_APPROVED";
  "decision_cards": CockpitCardOut[];
  "exceptions": CockpitExceptionOut[];
  "gates": string[];
  "last_report": CockpitLastReportOut | null;
  "measures": CockpitMeasureOut[];
  "performs_actions"?: false;
  "published"?: false;
  "scope": CockpitScopeOut;
  "synthetic"?: true;
  "window_days": number;
}

export interface CockpitSourceOut {
  "last_seen_at": string | null;
  "readable": boolean;
  "rows": number;
  "source": string;
}

export interface CockpitStreamItemOut {
  "capability_id": string | null;
  "created_at": string;
  "event_ref": string;
  "execution_id": string;
  "kind": string;
  "recorded": true;
  "role_id": string | null;
  "source": string;
  "step_id": string | null;
  "to_status": string | null;
  "workflow_id": string | null;
}

export interface CockpitStreamOut {
  "items": CockpitStreamItemOut[];
  "label": string;
  "last_seen_at": string | null;
  "live_nodes"?: string[];
  "live_telemetry"?: false;
  "sample"?: false;
  "sources": CockpitSourceOut[];
  "stale_after_s": number;
  "stream_sha256": string;
  "stream_status": "VERIFIED" | "STALE" | "EMPTY" | "DISCONNECTED" | "NOT_PERMITTED";
  "synthetic"?: true;
}

export interface ConnectorCredentialOut {
  "connector_id": string;
  "expires_at"?: string | null;
  "flags"?: string[];
  "grantee_role_id"?: string | null;
  "issued_at"?: string | null;
  "operations"?: string[];
  "pending_events"?: number;
  "platform": string | null;
  "ref_fingerprint"?: string | null;
  "revoked_references"?: number;
  "rotation_due_at"?: string | null;
  "state": "NO_CREDENTIAL" | "ACTIVE" | "REVOKED";
  "tools"?: string[];
}

export interface ContainmentActionOut {
  "action": string;
  "applied"?: false;
  "irreversible": boolean;
  "requires_human": boolean;
  "status": string;
  "target": string;
}

export interface ContentRequestCreate {
  "brand_id": string;
  "brief": string;
  "channel_id": string;
  "engine"?: "sandbox_workflow" | "central_brain";
  "format": string;
  "platform": string;
  "property_id"?: string | null;
}

export interface ContentRequestCreated {
  "request_id": string;
  "status": string;
  "synthetic"?: true;
  "workflow_id": string;
}

export interface ContentRequestList {
  "items": ContentRequestOut[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface ContentRequestOut {
  "approval": ApprovalSummary | null;
  "assets": string[];
  "brain_execution_id"?: string | null;
  "brand_id": string;
  "brief": string;
  "channel_id": string;
  "claim_check": Record<string, unknown> | null;
  "correlation_id": string;
  "created_at": UtcTimestamp;
  "draft": string | null;
  "engine"?: "sandbox_workflow" | "central_brain";
  "format": string;
  "media"?: Record<string, unknown> | null;
  "metrics": Record<string, unknown> | null;
  "optimization_proposal": Record<string, unknown> | null;
  "platform": string;
  "property_id": string | null;
  "receipt": Record<string, unknown> | null;
  "request_id": string;
  "spec_workflow_id"?: string | null;
  "status": string;
  "steps": StepItem[];
  "synthetic"?: true;
  "workflow_id": string;
}

export interface ContextHandoffCreate {
  "brand_id": string;
  "due_date"?: string | null;
  "purpose": string;
  "subject_id": string;
  "subject_kind": "calendar_entry" | "execution";
  "target_workflow_id": "W12" | "W09" | "W10" | "W14";
}

export interface ContextHandoffList {
  "items": ContextHandoffOut[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface ContextHandoffOut {
  "approval_id": string;
  "brand_id": string;
  "conflicts": HandoffConflictOut[];
  "context_version": string;
  "created_at": UtcTimestamp;
  "decided_at": UtcTimestamp | null;
  "decided_by": string | null;
  "decisions": HandoffDecisionOut[];
  "envelope_sha256": string;
  "excluded": HandoffExclusionOut[];
  "execution_id": string;
  "hypotheses": HandoffRefOut[];
  "limit": number;
  "niche_id": string | null;
  "objective": string;
  "origin_workflow_id": "W20";
  "originating_owner": string;
  "passport_id": string;
  "passport_sha256": string;
  "policy_version": number;
  "property_id": string | null;
  "receipt_checks": Record<string, boolean>;
  "receipt_sha256": string;
  "receiver_capability_id": string;
  "receiver_role_id": string;
  "record_sha256": string;
  "seal_kind": string;
  "sources": HandoffRefOut[];
  "status": "PENDING_ACCEPTANCE" | "ACCEPTED" | "REJECTED";
  "subject_id": string;
  "subject_kind": "calendar_entry" | "execution";
  "synthetic"?: true;
  "target_workflow_id": string;
  "task_id": string;
  "trimmed": number;
}

export interface ContextHandoffResult {
  "approval_id": string | null;
  "conflicts"?: number;
  "decisions"?: number;
  "excluded"?: number;
  "execution_id": string;
  "failure_code"?: string | null;
  "failure_message"?: string | null;
  "hypotheses"?: number;
  "passport_sha256"?: string | null;
  "published"?: false;
  "receiver_capability_id"?: string | null;
  "receiver_role_id"?: string | null;
  "sources"?: number;
  "spec_workflow_id": string | null;
  "status": string;
  "synthetic"?: true;
  "target_workflow_id"?: string | null;
  "task_id"?: string | null;
}

export interface ContextResponse {
  "actor_id": string;
  "roles": string[];
  "scopes": Scope[];
  "synthetic"?: true;
}

export interface CredentialEventCreate {
  "availability_overrides"?: ("disable_rls" | "disable_audit" | "skip_approval" | "widen_scope" | "disable_kill_switch" | "reuse_exposed_credential")[];
  "brand_id": string;
  "connector_id": string;
  "credential_ref"?: string | null;
  "description": string;
  "event": "onboarding" | "rotation" | "access_change" | "suspected_leak";
  "expires_at"?: string | null;
  "exposure_surfaces"?: ("prompt" | "log" | "export" | "browser_storage" | "incident_message" | "other_brand" | "outside_connector" | "unknown")[];
  "grantee_role_id": string;
  "issued_at"?: string | null;
  "operations"?: ("read_metadata" | "read_insights" | "prepare_drafts" | "prepare_schedule" | "publish" | "account_admin")[];
  "rotation_method"?: "provider_console" | "oauth_reauthorization" | "manual_vault_update" | null;
  "tools"?: string[];
}

export interface CredentialEventList {
  "items": CredentialEventResult[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface CredentialEventResult {
  "applied_to_real_system"?: false;
  "approval_decision"?: string | null;
  "approval_id": string | null;
  "connector_action"?: string | null;
  "connector_id": string;
  "containment_actions"?: ContainmentActionOut[];
  "created_at"?: string | null;
  "credential_flags"?: string[];
  "credential_status"?: string | null;
  "denied_attempt"?: boolean | null;
  "event"?: string | null;
  "execution_id": string;
  "failure_code"?: string | null;
  "failure_message"?: string | null;
  "grant_action"?: string | null;
  "grant_decision"?: string | null;
  "grant_id"?: string | null;
  "grantee_role_id"?: string | null;
  "incident_id"?: string | null;
  "incident_severity"?: string | null;
  "isolation_verdict"?: string | null;
  "operations"?: string[];
  "platform"?: string | null;
  "privilege_expansion"?: boolean | null;
  "probes_passed"?: number | null;
  "probes_total"?: number | null;
  "published"?: false;
  "reasons"?: string[];
  "ref_fingerprint"?: string | null;
  "refused_overrides"?: string[];
  "restore_state"?: string | null;
  "spec_workflow_id": string | null;
  "status": string;
  "steps"?: ExecutionStepOut[];
  "synthetic"?: true;
  "tools"?: string[];
}

export interface CredentialRegistryOut {
  "brand_id": string;
  "connectors": ConnectorCredentialOut[];
  "note": string;
  "rotation_max_days": number;
  "synthetic"?: true;
}

export type EventStatus = "accepted" | "rejected" | "duplicate";

export interface EvidenceDefinitionsOut {
  "freshness_days": number;
  "gates": string[];
  "metrics": MetricDefinitionOut[];
  "note": string;
  "permitted_methods": EvidenceMethodOut[];
  "platform": string;
  "synthetic"?: true;
}

export interface EvidenceEntryOut {
  "metric": string;
  "observed_at"?: string | null;
  "reason": string;
  "status": string;
  "value": number | null;
}

export interface EvidenceMethodOut {
  "description": string;
  "method": string;
}

export interface EvidenceTicketOut {
  "action": string;
  "metric": string;
  "ticket": string;
  "window": string[];
}

export interface ExecutionStepOut {
  "attempt"?: number | null;
  "capability_id": string;
  "role_id": string;
  "status": string;
  "step_id": string;
}

export interface FactoryAlternativeOut {
  "feasible": boolean;
  "option": string;
  "reason": string;
  "requires": string;
}

export interface FactoryCheckOut {
  "detail": string;
  "result": "PASS" | "FAIL";
  "severity": string;
  "test": string;
}

export interface FactoryRoleOut {
  "department": string;
  "executable_capabilities": string[];
  "name": string;
  "role_id": string;
  "status": "DEFINED" | "REGISTERED" | "IMPLEMENTED" | "TESTED" | "EXECUTABLE";
  "workflows": string[];
}

export interface FactoryRolesOut {
  "counts": Record<string, number>;
  "envelope": Record<string, number | number>;
  "gates": string[];
  "label": string;
  "roles": FactoryRoleOut[];
  "synthetic"?: true;
}

export interface FactoryTargetCreate {
  "metric": "queue_age_minutes" | "sla_miss_rate" | "throughput_per_hour" | "capability_coverage";
  "value": number;
}

export interface HTTPValidationError {
  "detail"?: ValidationError[];
}

export interface HandoffConflictOut {
  "item_ids": string[];
  "kind": string;
  "resolution": string;
  "ticket": string;
  "title": string;
}

export interface HandoffDecisionOut {
  "approval_id": string;
  "asset_sha256": string;
  "binding": boolean;
  "decision": string;
}

export interface HandoffExclusionOut {
  "item_id": string;
  "reason": string;
}

export interface HandoffRefOut {
  "classification": "fact" | "hypothesis";
  "essential": boolean;
  "item_id": string;
  "kind": string;
  "relevance": number;
  "source_ref": string;
  "version": number;
}

export interface HealthResponse {
  "checked_at": UtcTimestamp;
  "database": string;
  "live_publishing"?: false;
  "objectstore": string;
  "paid_usage"?: false;
  "production"?: "HOLD";
  "service": string;
  "spend_cap_minor"?: 0;
  "status": "ok" | "degraded";
  "synthetic"?: true;
  "temporal": string;
  "watchdog_last_seen": string | null;
  "worker_heartbeat": string;
}

export interface K01Envelope {
  "actor_id": string;
  "brand_id": string | null;
  "causation_id": string | null;
  "correlation_id": string;
  "event_id": string;
  "event_type": string;
  "idempotency_key": string;
  "niche_id": string | null;
  "occurred_at": UtcTimestamp;
  "payload_ref": string;
  "property_id": string | null;
  "provenance": Provenance;
  "received_at": UtcTimestamp;
  "schema_version": string;
  "status": EventStatus;
  "task_id": string;
  "tenant_id": string;
  "trace_id": string;
}

export interface ManualEvidenceCreate {
  "access_reason": "connector_missing" | "quota_exhausted" | "access_denied" | "data_delayed" | "restricted";
  "brand_id": string;
  "channel_id": string;
  "collector_role": "account_owner" | "brand_editor" | "analyst";
  "method": "native_ui_export" | "native_ui_reading" | "owner_report" | "independent_source" | "api_export" | "scrape";
  "observations": ManualObservationCreate[];
  "purposes": ("reporting" | "ai_analysis" | "retention")[];
  "restricted"?: boolean;
  "source_description": string;
  "window_end": string;
  "window_start": string;
}

export interface ManualEvidenceList {
  "items": ManualEvidenceResult[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface ManualEvidenceResult {
  "ai_index_eligible"?: boolean | null;
  "ai_index_reason"?: string | null;
  "approval_decision"?: string | null;
  "approval_id": string | null;
  "channel_id": string;
  "conflict_tickets"?: EvidenceTicketOut[];
  "counts"?: Record<string, number>;
  "coverage_ratio"?: number | null;
  "created_at"?: string | null;
  "entries"?: EvidenceEntryOut[];
  "execution_id": string;
  "failure_code"?: string | null;
  "failure_message"?: string | null;
  "instruction"?: string | null;
  "permission_decision"?: string | null;
  "platform"?: string | null;
  "published"?: false;
  "refresh_tickets"?: EvidenceTicketOut[];
  "snapshot_id"?: string | null;
  "spec_workflow_id": string | null;
  "status": string;
  "synthetic"?: true;
  "window": string[];
}

export interface ManualObservationCreate {
  "metric": string;
  "note"?: string;
  "observed_at": string;
  "value"?: number | null;
  "window_end": string;
  "window_start": string;
}

export interface MediaMetadata {
  "asset_id": string;
  "brand_id": string;
  "bytes": number;
  "mime": string;
  "property_id": string | null;
  "sha256": string;
  "storage_key": string;
  "synthetic"?: true;
  "tenant_id": string;
}

export interface MetricDefinitionOut {
  "aggregation": "sum" | "latest" | "ratio";
  "denominator": string | null;
  "key": string;
  "label": string;
  "people": boolean;
  "unit": string;
}

export interface OnboardingCheckOut {
  "check_id": string;
  "detail": string;
  "label": string;
  "status": "PASS" | "MISSING" | "HELD" | "BLOCKED";
}

export interface OnboardingCreate {
  "brand_id": string;
  "channel_ids"?: string[];
  "commercial_destination"?: string | null;
  "credential_refs"?: OnboardingCredentialRefIn[];
  "description": string;
  "jurisdiction"?: string | null;
  "knowledge"?: OnboardingKnowledgeIn[];
  "mode"?: "existing_brand" | "new_brand_proposal";
  "niche": string;
  "objectives": OnboardingObjectiveIn[];
  "policy_rules"?: PolicyRule[];
  "preferences"?: OnboardingPreferencesIn | null;
  "proposed_brand_name"?: string | null;
}

export interface OnboardingCredentialRefIn {
  "connector_id": string;
  "credential_ref": string;
}

export interface OnboardingGatesOut {
  "exceptions": string;
  "mandatory_rules": (Record<string, string>)[];
  "note": string;
  "planning_operations": string[];
  "steps": (Record<string, string>)[];
  "synthetic"?: true;
}

export interface OnboardingKnowledgeIn {
  "content": string;
  "kind": "knowledge" | "guideline" | "tone" | "audience";
  "license_ref"?: string | null;
  "rights"?: "owned" | "licensed" | "public_domain" | "unknown";
  "source_ref": string;
  "title": string;
}

export interface OnboardingList {
  "items": OnboardingResult[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface OnboardingObjectiveIn {
  "baseline"?: number | null;
  "horizon_days": number;
  "metric": string;
  "target": number;
  "unit": string;
}

export interface OnboardingPreferencesIn {
  "avoid_topics"?: string[];
  "cadence_per_week"?: number | null;
  "formats"?: ("text_post" | "short_video" | "long_video" | "static_post" | "carousel")[];
  "languages"?: string[];
  "tone_words"?: string[];
}

export interface OnboardingResult {
  "actions"?: (Record<string, string>)[];
  "activated"?: false;
  "approval_decision"?: string | null;
  "approval_id"?: string | null;
  "approval_level"?: string | null;
  "approver_role"?: string | null;
  "brand_id"?: string | null;
  "channels"?: (Record<string, unknown>)[];
  "checklist"?: OnboardingCheckOut[];
  "commercial_destination"?: Record<string, unknown> | null;
  "connectors"?: (Record<string, unknown>)[];
  "created_at"?: string | null;
  "execution_id": string;
  "failure_code"?: string | null;
  "failure_message"?: string | null;
  "held_routes"?: (Record<string, unknown>)[];
  "isolation_findings"?: string[];
  "isolation_verdict"?: string | null;
  "memory_written"?: false;
  "mode"?: string | null;
  "namespace_id"?: string | null;
  "namespaces"?: (Record<string, unknown>)[];
  "niche"?: string | null;
  "objectives"?: (Record<string, unknown>)[];
  "policy_blocked"?: (Record<string, unknown>)[];
  "policy_mandatory"?: (Record<string, string>)[];
  "policy_rules"?: (Record<string, unknown>)[];
  "policy_version_created"?: false;
  "preferences"?: Record<string, unknown> | null;
  "proposed_brand_name"?: string | null;
  "proposed_knowledge"?: (Record<string, unknown>)[];
  "published"?: false;
  "quarantined_knowledge"?: (Record<string, unknown>)[];
  "readiness"?: "BLOCKED" | "NOT_READY" | "READY_FOR_HUMAN_REVIEW" | null;
  "real_publish_ready"?: false;
  "rejected_refs"?: (Record<string, unknown>)[];
  "spec_workflow_id"?: string | null;
  "status": string;
  "synthetic"?: true;
}

export interface PipelineRedraftOut {
  "excluded_item_ids": string[];
  "max_rounds": number;
  "reason"?: string | null;
  "rounds_used": number;
}

export interface PipelineRunCreate {
  "brand_id"?: string | null;
  "entry_id": string;
}

export interface PipelineRunList {
  "items": PipelineRunOut[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface PipelineRunOut {
  "approval_decision"?: string | null;
  "approval_id"?: string | null;
  "approval_level"?: string | null;
  "approver_role"?: string | null;
  "asset_sha256"?: string | null;
  "compliance_decision"?: string | null;
  "created_at"?: string | null;
  "entry_id"?: string | null;
  "excluded_item_ids": string[];
  "execution_id": string;
  "fact_check_decision"?: string | null;
  "failure_code"?: string | null;
  "failure_message"?: string | null;
  "findings": (Record<string, string>)[];
  "hash_chain"?: Record<string, string> | null;
  "held_at_step"?: string | null;
  "learning_ticket"?: null;
  "mandatory_reviews": (Record<string, string>)[];
  "opportunity"?: Record<string, unknown> | null;
  "passport"?: Record<string, unknown> | null;
  "payload"?: string | null;
  "performance_record"?: null;
  "published"?: false;
  "redraft_of"?: string | null;
  "returned_claims": (Record<string, unknown>)[];
  "revision": number;
  "spec_workflow_id"?: string | null;
  "status": string;
  "steps": PipelineStepOut[];
  "synthetic"?: true;
  "title"?: string | null;
  "work_plan_checks"?: Record<string, boolean> | null;
}

export interface PipelineRunResult {
  "entry_id": string;
  "entry_status"?: string | null;
  "executions": PipelineRunOut[];
  "final": PipelineRunOut;
  "published"?: false;
  "redraft": PipelineRedraftOut;
  "synthetic"?: true;
}

export interface PipelineScheduleResult {
  "entry_id": string;
  "entry_status"?: string | null;
  "execution_id": string;
  "failure_code"?: string | null;
  "failure_message"?: string | null;
  "intent_id"?: string | null;
  "publish_state"?: "NOT_PUBLISHED";
  "published"?: false;
  "schedule_execution_id": string;
  "schedule_status": string;
  "synthetic"?: true;
}

export interface PipelineStepOut {
  "capability_id"?: string | null;
  "gate": string;
  "index": number;
  "note"?: string | null;
  "role_id": string;
  "status": string;
  "step_id": string;
}

export interface PolicyChangeCreate {
  "brand_id": string;
  "kind": "platform_rule" | "license_expiry" | "jurisdiction" | "manual_review";
  "override_veto"?: boolean;
  "rules": PolicyRuleIn[];
  "source_ref": string;
  "summary": string;
}

export interface PolicyChangeResult {
  "approval_id": string | null;
  "cancelled_intent_ids"?: string[];
  "execution_id": string;
  "failure_code"?: string | null;
  "failure_message"?: string | null;
  "flagged_approval_ids"?: string[];
  "held_entry_ids"?: string[];
  "kept_count"?: number;
  "override_refused"?: boolean;
  "override_requested"?: boolean;
  "policy_id"?: string | null;
  "policy_sha256"?: string | null;
  "published"?: false;
  "retracted_item_ids"?: string[];
  "revoked_approval_ids"?: string[];
  "spec_workflow_id": string | null;
  "status": string;
  "synthetic"?: true;
  "version"?: number | null;
}

export interface PolicyImpactList {
  "items": PolicyImpactOut[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface PolicyImpactOut {
  "action": "REVOKED" | "HELD" | "CANCELLED" | "RETRACTED" | "FLAGGED";
  "actor_id": string;
  "asset_sha256": string | null;
  "created_at": UtcTimestamp;
  "impact_id": number;
  "policy_id": string;
  "reasons": string[];
  "subject_id": string;
  "subject_kind": "approval" | "calendar_entry" | "schedule_intent" | "memory_item" | "execution";
}

export interface PolicyRule {
  "limit"?: number | null;
  "platform"?: "whatsapp" | "youtube" | "all";
  "rule": "prohibited_phrase" | "required_disclosure" | "format_limit" | "license_expired" | "platform_disabled" | "platform_enabled" | "other";
  "value"?: string | null;
}

export interface PolicyRuleIn {
  "limit"?: number | null;
  "platform"?: "whatsapp" | "youtube" | "all";
  "rule": "prohibited_phrase" | "required_disclosure" | "format_limit" | "license_expired" | "platform_disabled" | "platform_enabled" | "other";
  "value"?: string | null;
}

export interface PolicyRuleOut {
  "limit": number | null;
  "platform": string;
  "rule": string;
  "rule_id": string;
  "value": string | null;
}

export interface PolicyState {
  "brand_id": string;
  "current": PolicyVersionOut | null;
  "disabled_platforms": string[];
  "synthetic"?: true;
  "versions": PolicyVersionOut[];
}

export interface PolicyVersionOut {
  "change": Record<string, unknown>;
  "change_kind": string;
  "created_at": UtcTimestamp;
  "created_by": string;
  "execution_id": string | null;
  "parent_sha256": string | null;
  "policy_id": string;
  "policy_sha256": string;
  "rules": PolicyRuleOut[];
  "summary": string;
  "synthetic"?: true;
  "version": number;
}

export interface PromptChangeCreate {
  "defect_id": string;
  "operation": "add" | "replace" | "remove";
  "rationale": string;
  "section": "identity" | "authority" | "scope" | "tool_allowlist" | "policy" | "task_guidance" | "output_format" | "examples" | "tone";
  "text": string;
}

export interface PromptDefectCreate {
  "category": "prompt" | "data" | "model" | "tool" | "workflow";
  "defect_id": string;
  "description": string;
  "evidence_ref": string;
}

export interface PromptEvalCaseCreate {
  "baseline_pass": boolean;
  "baseline_score": number;
  "case_id": string;
  "category": "task" | "schema" | "permission" | "injection" | "edge" | "compliance" | "failure";
  "challenger_pass": boolean;
  "challenger_score": number;
  "critical"?: boolean;
  "input_ref": string;
  "split": "train" | "held_out";
}

export interface PromptOptimizationCreate {
  "brand_id": string;
  "changes": PromptChangeCreate[];
  "data_source": "evaluation_fixture" | "approved_examples" | "production_user_data" | "unknown";
  "defects": PromptDefectCreate[];
  "evaluated_by": string;
  "evaluation": PromptEvalCaseCreate[];
  "evaluation_round"?: number;
  "hypothesis": string;
  "min_held_out"?: number;
  "target_capability_id": string;
  "target_role_id": string;
  "trigger": "quality_regression" | "new_task_capability" | "drift" | "scheduled_review";
}

export interface PromptOptimizationList {
  "items": PromptOptimizationResult[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface PromptOptimizationResult {
  "active_pointer_moved"?: false;
  "approval_decision"?: string | null;
  "approval_id": string | null;
  "approval_level"?: string | null;
  "candidate_version_id"?: string | null;
  "created_at"?: string | null;
  "execution_id": string;
  "failure_code"?: string | null;
  "failure_message"?: string | null;
  "governance_decision"?: string | null;
  "incumbent_version_id"?: string | null;
  "prompt_sha256"?: string | null;
  "published"?: false;
  "recommendation"?: "PROMOTE" | "RETEST" | "REJECT" | null;
  "regressions"?: string[];
  "release_id"?: string | null;
  "research_decision"?: string | null;
  "retest"?: Record<string, number> | null;
  "risk_class"?: string | null;
  "rollback_target_version_id"?: string | null;
  "scorecard"?: Record<string, unknown> | null;
  "spec_workflow_id": string | null;
  "status": string;
  "steps"?: ExecutionStepOut[];
  "synthetic"?: true;
  "target_capability_id": string;
  "target_role_id": string;
  "version_id"?: string | null;
}

export interface PromptRegistryOut {
  "active": PromptVersionOut;
  "baseline": PromptVersionOut;
  "capability_id": string;
  "gates": string[];
  "implemented": boolean;
  "note": string;
  "registry_sha256": string;
  "releases": PromptReleaseOut[];
  "role_id": string;
  "synthetic"?: true;
}

export interface PromptReleaseOut {
  "approval_id"?: string | null;
  "created_at"?: string | null;
  "execution_id": string;
  "parent_version_id"?: string | null;
  "prompt_sha256"?: string | null;
  "reason"?: string | null;
  "release_id"?: string | null;
  "risk_class"?: string | null;
  "rollback_target_version_id"?: string | null;
  "state": "PENDING_APPROVAL" | "APPROVED" | "REJECTED" | "ROLLED_BACK" | "NOT_RELEASED";
  "status": string;
  "version_id"?: string | null;
}

export interface PromptRollbackCreate {
  "reason": string;
}

export interface PromptRollbackResult {
  "actor_id": string;
  "at": string;
  "execution_id": string;
  "quarantined_version_id": string;
  "reason": string;
  "release_id": string;
  "rolled_back_to": string;
  "rolled_back_to_sha256": string;
  "synthetic"?: true;
}

export interface PromptVersionOut {
  "parent_version_id"?: string | null;
  "prompt_sha256": string;
  "sections": Record<string, string>;
  "source": "registry" | "release";
  "version_id": string;
}

export interface Provenance {
  "permission_ref": string;
  "source_id": string;
}

export interface ReceiptItem {
  "approval_id": string | null;
  "asset_sha256": string;
  "brand_id": string;
  "created_at": UtcTimestamp;
  "delivery"?: "SANDBOX_NO_EXTERNAL_CALL";
  "delivery_ref": string;
  "platform": string;
  "receipt_id": string;
  "synthetic"?: true;
}

export interface ReceiptList {
  "items": ReceiptItem[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface RecoveryControlsOut {
  "backoff": Record<string, unknown>;
  "dispositions": string[];
  "escalate_on_timeout": string[];
  "exceptions": string;
  "gates": string[];
  "note": string;
  "reconcile_states": string[];
  "synthetic"?: true;
  "triggers": string[];
}

export interface RecoveryCorrectiveActionOut {
  "action": string;
  "applied"?: false;
  "irreversible": boolean;
  "owner_role": string;
  "requires_human": boolean;
  "status": string;
}

export interface RecoveryEventCreate {
  "brand_id"?: string | null;
  "event_ref"?: string | null;
  "note"?: string | null;
  "requested_action"?: "assess" | "resume" | "rollback";
  "subject_execution_id": string;
  "suspected_side_effect"?: boolean;
  "trigger": "worker_failure" | "lost_heartbeat" | "timeout" | "connector_error" | "service_restart" | "corrupted_job" | "storage_failure";
}

export interface RecoveryEventList {
  "items": RecoveryEventResult[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface RecoveryEventResult {
  "applied"?: false;
  "approval_decision"?: string | null;
  "approval_id"?: string | null;
  "approval_level"?: string | null;
  "category"?: string | null;
  "checkpoint_decision"?: string | null;
  "checkpoint_problems"?: string[];
  "claim_decision"?: string | null;
  "corrective_actions"?: RecoveryCorrectiveActionOut[];
  "created_at"?: string | null;
  "disposition"?: string | null;
  "duplicate_of"?: string | null;
  "event_key"?: string | null;
  "execution_id": string;
  "failed_step"?: string | null;
  "failure_code"?: string | null;
  "failure_message"?: string | null;
  "incident_id"?: string | null;
  "plan_kind"?: string | null;
  "published"?: false;
  "reconcile_state"?: string | null;
  "refusals"?: string[];
  "resume_allowed"?: boolean | null;
  "resumed_execution_id"?: string | null;
  "retry_attempt"?: number | null;
  "retry_schedule_s"?: number[];
  "severity"?: string | null;
  "spec_workflow_id"?: string | null;
  "status": string;
  "subject_execution_id": string;
  "subject_workflow_id"?: string | null;
  "synthetic"?: true;
  "trigger"?: string | null;
  "watchdog_available"?: boolean | null;
  "watchdog_frozen"?: boolean | null;
}

export interface RecoveryResumeResult {
  "created": boolean;
  "new_idempotency_key": string;
  "published"?: false;
  "recovery_execution_id": string;
  "resumed_execution_id": string;
  "resumed_status": string;
  "subject_execution_id": string;
  "synthetic"?: true;
}

export interface ResearchInputIn {
  "input_id": string;
  "kind": "audience_question" | "topic_request" | "performance_note" | "trend_note";
  "observed_on"?: string | null;
  "source_ref": string;
  "synthetic"?: boolean;
  "text": string;
}

export interface RoleProposalCreate {
  "acceptance": string[];
  "authority_level"?: "L1" | "L2" | "L3" | "L4";
  "capability_ids": string[];
  "credentials"?: string[];
  "dependencies"?: string[];
  "failure_path": string;
  "inputs": string[];
  "max_attempts"?: number;
  "max_concurrency"?: number;
  "memory_scope"?: "brand" | "tenant" | "cross_brand";
  "mission": string;
  "name": string;
  "outputs": string[];
  "production_access"?: boolean;
  "rollback": string;
  "timeout_s"?: number;
  "tools": string[];
  "workflow_ids": string[];
}

export interface ScheduleIntentList {
  "items": ScheduleIntentOut[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface ScheduleIntentOut {
  "approval_id": string;
  "asset_sha256": string;
  "brand_id": string;
  "cancel_reason": string | null;
  "channel_id": string;
  "created_at": UtcTimestamp;
  "entry_id": string;
  "execution_id": string | null;
  "intent_id": string;
  "local_time": string;
  "manual_only": boolean;
  "platform": string;
  "preflight": Record<string, unknown>;
  "publish_state": "NOT_PUBLISHED";
  "retry_plan": Record<string, unknown>;
  "scheduled_at_utc": string;
  "state": "PREPARED" | "CANCELLED" | "SUPERSEDED";
  "synthetic"?: true;
  "timezone": string;
  "updated_at": UtcTimestamp;
}

export interface Scope {
  "brand_id": string | null;
  "property_id": string | null;
  "tenant_id": string;
}

export interface SecurityControlsOut {
  "controls_kept": string[];
  "events": string[];
  "exceptions": string;
  "expiry_warning_days": number;
  "gates": string[];
  "note": string;
  "notify_roles": string[];
  "operations": SecurityOperationOut[];
  "rotation_max_days": number;
  "synthetic"?: true;
}

export interface SecurityOperationOut {
  "description": string;
  "grantable": boolean;
  "operation": string;
}

export interface SpendProviderItem {
  "calls_denied": number;
  "cap_microcredits": number;
  "consumed_microcredits": number;
  "kind": "mock" | "real";
  "provider_id": string;
  "reserved_microcredits": number;
  "synthetic"?: true;
}

export interface SpendResponse {
  "currency"?: string;
  "denied_attempts": number;
  "providers": SpendProviderItem[];
  "real_cap_microcredits"?: 0;
  "reserved_microcredits": number;
  "settled_microcredits": number;
  "spend_cap_minor"?: 0;
  "synthetic"?: true;
}

export interface StepItem {
  "agent_role": string;
  "error_code"?: string | null;
  "finished_at"?: UtcTimestamp | null;
  "started_at"?: UtcTimestamp | null;
  "status": string;
  "step": string;
}

export interface ThinkTankCreate {
  "brand_id": string;
  "impact"?: "standard" | "high";
  "max_rounds"?: number;
  "options": ThinkTankOptionCreate[];
  "outcome_criteria": string[];
  "perspectives": ("growth" | "compliance" | "editorial" | "audience" | "brand" | "evidence")[];
  "question": string;
  "session_kind"?: "creative" | "noncreative";
  "target_format"?: "text_post" | "short_video" | "long_video" | "static_post" | "carousel" | null;
  "target_platform"?: "whatsapp" | "youtube" | null;
  "trigger": "complex_content" | "original_research" | "high_impact_decision" | "low_evidence" | "material_disagreement";
}

export interface ThinkTankDissentOut {
  "kind": string;
  "lens": string;
  "preferred_option_id": string | null;
  "reason": string;
  "role_id": string;
}

export interface ThinkTankList {
  "items": ThinkTankResult[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface ThinkTankOptionCreate {
  "knowledge_refs"?: string[];
  "summary": string;
  "title": string;
}

export interface ThinkTankOptionOut {
  "evidence_items"?: number;
  "evidence_sources"?: number;
  "findings"?: (Record<string, string>)[];
  "option_id": string;
  "rejected_refs"?: (Record<string, string>)[];
  "status"?: string | null;
  "support_ids"?: string[];
  "title": string;
}

export interface ThinkTankParticipantOut {
  "allocated_by": string;
  "lens": string;
  "role_id": string;
  "role_name": string;
}

export interface ThinkTankPoolItem {
  "lens": string;
  "mandatory": boolean;
  "role_id": string;
  "role_name": string;
}

export interface ThinkTankPoolOut {
  "gates": string[];
  "max_options": number;
  "max_participants": number;
  "max_rounds": number;
  "min_grounding_items": number;
  "note": string;
  "participants": ThinkTankPoolItem[];
  "synthetic"?: true;
  "unavailable_metrics": string[];
}

export interface ThinkTankResult {
  "alternatives"?: (Record<string, string>)[];
  "approval_decision"?: string | null;
  "approval_id": string | null;
  "approval_level"?: string | null;
  "approver_role"?: string | null;
  "created_at"?: string | null;
  "decision_title"?: string | null;
  "direction"?: Record<string, unknown> | null;
  "dissent"?: ThinkTankDissentOut[];
  "excluded_evidence"?: (Record<string, string>)[];
  "execution_id": string;
  "failure_code"?: string | null;
  "failure_message"?: string | null;
  "leading_option_id"?: string | null;
  "majority_option_id"?: string | null;
  "max_rounds"?: number | null;
  "mode"?: string | null;
  "options"?: ThinkTankOptionOut[];
  "outcome"?: string | null;
  "participants"?: ThinkTankParticipantOut[];
  "published"?: false;
  "question"?: string | null;
  "record_id"?: string | null;
  "required_validation"?: string[];
  "review_disposition"?: string | null;
  "rounds_used"?: number | null;
  "session_id"?: string | null;
  "spec_workflow_id": string | null;
  "status": string;
  "steps"?: ExecutionStepOut[];
  "synthetic"?: true;
  "tradeoffs"?: string[];
  "unavailable_metrics"?: string[];
  "uncertainty"?: string[];
  "votes"?: ThinkTankVoteOut[];
  "votes_decide"?: false;
}

export interface ThinkTankVoteOut {
  "option_id": string;
  "votes": number;
}

export interface ValidationError {
  "ctx"?: Record<string, unknown>;
  "input"?: unknown;
  "loc": (string | number)[];
  "msg": string;
  "type": string;
}

export interface WorkflowExecutionItem {
  "attempt": number;
  "closed_at"?: UtcTimestamp | null;
  "id": string;
  "started_at"?: UtcTimestamp | null;
  "status": string;
  "synthetic"?: true;
  "type": string;
}

export interface WorkflowExecutionList {
  "items": WorkflowExecutionItem[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface WorkloadSampleCreate {
  "arrivals": number;
  "backlog_end": number;
  "completed": number;
  "failed"?: number;
  "memory_peak_pct"?: number | null;
  "minutes": number;
  "p95_latency_s"?: number | null;
  "quota_denials"?: number;
  "sla_misses"?: number;
  "window_start": string;
  "workers": number;
}
