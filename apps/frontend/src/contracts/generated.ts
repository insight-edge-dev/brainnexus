/**
 * AUTO-GENERATED — do not edit by hand.
 * Source: packages/contracts/openapi.json (exported from the backend prototype by
 * apps/backend/scripts/export_openapi.py). Regenerate with: npm run gen:api
 * PROTOTYPE /sandbox/v1 contract; not T04 and not the frozen baseline.
 */

/** RFC 3339 UTC timestamp, exactly YYYY-MM-DDTHH:MM:SS.mmmZ */
export type UtcTimestamp = string;

export interface AcceptCompleteIn {
  "code": string;
  "redirect_uri": string;
  "state": string;
  "tenant_id": string;
  "token": string;
}

export interface AcceptStartIn {
  "redirect_uri": string;
  "tenant_id": string;
}

export interface AcceptStartOut {
  "authorization_url": string;
  "expires_in_s": number;
  "state": string;
}

export interface AccessBody {
  "brand_id"?: string | null;
  "purpose"?: "preview" | "download";
  "ttl_s"?: number;
}

export interface AccessGrant {
  "brand_id": string;
  "brand_name": string;
  "created_at": string;
  "created_by": string;
  "expires_at": string | null;
  "grant_id": string;
  "property_id": string | null;
  "revoked_at": string | null;
  "revoked_by": string | null;
  "revoked_reason": string | null;
  "role": "viewer" | "analyst" | "approver" | "editor" | "publisher" | "full";
  "source": "person" | "new_brand";
  "state": "active" | "ended" | "withdrawn";
}

export interface AccessGrantIn {
  "brand_id": string;
  "expires_at"?: UtcTimestamp | null;
  "property_id"?: string | null;
  "role": "viewer" | "analyst" | "approver" | "editor" | "publisher" | "full";
}

export interface AccessOut {
  "asset_sha256": string;
  "content_path": string;
  "expires_at_epoch": number;
  "purpose": string;
  "synthetic": boolean;
  "token": string;
  "ttl_s": number;
}

export interface AccessProbe {
  "actor_tenant": string;
  "observed": "DENIED" | "ALLOWED" | "NOT_RUN";
  "probe_id": string;
  "surface": "api" | "export" | "sse";
  "synthetic"?: boolean;
  "target_tenant": string;
}

export interface AccessWithdrawIn {
  "reason": string;
}

export interface AccountCreate {
  "account_id"?: string | null;
  "approval_required"?: boolean;
  "approved_formats"?: string[];
  "brand_id": string;
  "budget_microcredits"?: number | null;
  "content_categories"?: string[];
  "credential_ref"?: string | null;
  "display_name": string;
  "handle": string;
  "instructions"?: string | null;
  "language"?: string | null;
  "owner_actor_id"?: string | null;
  "platform": string;
  "posting_frequency"?: Record<string, unknown>;
  "property_id"?: string | null;
  "target_audience"?: string | null;
  "timezone"?: string | null;
}

export interface AccountList {
  "items": AccountOut[];
  "limit": number;
  "offset": number;
  "total": number;
}

export interface AccountOut {
  "account_id": string;
  "authorization_state": string;
  "brand_id": string;
  /** what is really there: connected, renewal_failed, needs_sign_in, permission_missing, disconnected, test, by_hand, not_ready, waiting, not_connected, paused, off, closed, unavailable or archived */
  "connection_state": string;
  "connection_text": string;
  "credential_configured": boolean;
  "display_name": string;
  "handle": string;
  "live_enabled": false;
  /** where this account can go from here */
  "next_statuses": string[];
  "platform": string;
  "platform_state": string;
  "status": string;
  "tenant_id": string;
  "version": number;
}

export interface AccountStatusOut {
  "previous_status": string;
  "revoked_sessions": number;
  "sign_in"?: SignInResult | null;
  "status": string;
  "tenant_id": string;
  "user_id": string;
}

export interface AccountTransition {
  "expected_version": number;
  "reason": string;
  "status": "draft" | "pending_authorization" | "connected_synthetic" | "suspended" | "disabled" | "archived";
}

export interface AccountUpdate {
  "approval_required"?: boolean | null;
  "approved_formats"?: string[] | null;
  "budget_microcredits"?: number | null;
  "content_categories"?: string[] | null;
  "credential_ref"?: string | null;
  "display_name"?: string | null;
  "expected_version": number;
  "instructions"?: string | null;
  "language"?: string | null;
  "owner_actor_id"?: string | null;
  "posting_frequency"?: Record<string, unknown> | null;
  "property_id"?: string | null;
  "target_audience"?: string | null;
  "timezone"?: string | null;
}

export interface Ack {
  "record_id": string;
  "schema_version"?: string;
  "status": AckStatus;
  "trace_id": string;
}

export type AckStatus = "accepted" | "duplicate" | "held";

export interface ActionTest {
  "may_be_put_forward": boolean;
  "state": "COLLECTING" | "NO_DIFFERENCE" | "PEOPLE_LEAVE" | "LEAVING_NOT_MEASURED" | "PRACTICE_ONLY" | "PROVEN" | "NOT_THIS_TEST" | "NOT_CHECKED";
  "text": string;
}

export interface ActivationAmounts {
  "elevenlabs_microcredits": number;
  "heygen_microcredits": number;
  "openai_microcredits": number;
  "total_microcredits": number;
}

export interface ActivationApprove {
  "accept": boolean;
  /** the price list that was shown */
  "config_sha256": string;
  /** absent: it has no end */
  "days"?: number | null;
  "elevenlabs_microcredits": number;
  "full_name": string;
  "heygen_microcredits": number;
  "openai_microcredits": number;
  "total_microcredits": number;
}

export interface ActivationCheck {
  "id": string;
  "text": string;
}

export interface ActivationConfirm {
  "accept": boolean;
  "approval_seq": number;
  "checks": string[];
  "full_name": string;
}

export interface ActivationEnd {
  "reason": string;
}

export interface ActivationEnded {
  "at": UtcTimestamp;
  "by": string;
  "reason": string;
}

export interface ActivationMost {
  "days": number;
  "provider_microcredits": number;
  "total_microcredits": number;
}

export interface ActivationPhaseIn {
  "experimental"?: boolean;
  "feature": string;
  "owner"?: string | null;
  "phase": "P0" | "P1" | "P2" | "P3";
}

export interface ActivationPrice {
  "model": string;
  "page": string;
  "provider_id": string;
  "unit": string;
  "usd_in": string | null;
  "usd_out": string | null;
}

export interface ActivationRecord {
  "approved_at": UtcTimestamp;
  "approved_by": string;
  "confirmed_at": UtcTimestamp | null;
  "confirmed_by": string | null;
  "elevenlabs_microcredits": number;
  "expires_at": UtcTimestamp | null;
  "heygen_microcredits": number;
  "openai_microcredits": number;
  "seq": number;
  "total_microcredits": number;
}

export interface ActiveTime {
  "end": string;
  "hours": number;
  "start": string;
  "visits": number;
}

export interface ActiveTimes {
  "basis": "channel" | "platform";
  "channel_id": string;
  "days": number;
  "pieces": number;
  "plan_slots": string[];
  "plan_text": string;
  "platform": string;
  "since_days": number;
  "state": "known" | "none" | "too_few";
  "text": string;
  "times": ActiveTime[];
  "timezone": string;
  "visits": number;
}

export interface ActiveTimesList {
  "items": ActiveTimes[];
}

export interface ActivityEntry {
  "action": string;
  "actor_id": string | null;
  "actor_name": string | null;
  "at": string;
  "brand_id": string | null;
  "client_name": string;
  "seq": number;
  "subject": string | null;
  "tenant_id": string;
}

export interface ActivityList {
  "days": number;
  "items": ActivityEntry[];
  "people": ActivityPerson[];
  "total": number;
}

export interface ActivityPerson {
  "actor_id": string;
  "name": string | null;
}

export interface AddOn {
  "add_on_id": string;
  /** microcredits, or how much the limit grows */
  "amount": number;
  "kind": string;
  "name": string;
  /** null: not decided yet */
  "price_paisa"?: number | null;
}

export interface AddOnOrder {
  "add_on_id": string;
  "expected_version": number;
  "reason": string;
}

export interface AddedTopic {
  "subject": string;
  "topic_id": string;
}

export interface AdjustmentOut {
  "adjustment_micro": number;
  "currency": string;
  "decided_at": string;
  "invoice_id": string;
  "person_name": string;
  "provider_id": string;
}

export interface AdminAccess {
  "actor_id": string;
  "assignable_roles": string[];
  "auth_method": string;
  "can_administer": boolean;
  "issuer_configured": boolean;
  "mfa": boolean;
  "privileged_roles": string[];
  "reason": string | null;
  "statuses": string[];
  "tenant_id": string;
}

export interface AdminSessionList {
  "items": AdminSessionOut[];
}

export interface AdminSessionOut {
  "absolute_expires_at": UtcTimestamp;
  "actor_id": string;
  "auth_method": string;
  "brand_id": string | null;
  "created_at": UtcTimestamp;
  "idle_expires_at": UtcTimestamp;
  "last_seen_at": UtcTimestamp;
  "mfa": boolean;
  "property_id": string | null;
  "roles": string[];
  "session_id": string;
  "user_id": string | null;
}

export interface Adviser {
  /** which letter or message, of which day, and what it confirms */
  "confirmation": string;
  "name": string;
  /** as stated */
  "qualification": string;
}

export interface AgencyFigure {
  /** where the counted records are */
  "href": string;
  "key": string;
  "label": string;
  /** what exactly is counted */
  "meaning": string;
  "needs_somebody": boolean;
  /** null: it could not be counted completely yet */
  "value": number | null;
}

export interface AgencyFigures {
  "clients": number;
  "complete": boolean;
  "figures": AgencyFigure[];
  "read_at": string;
}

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
  /** the approved number is in force in the queue of the brand */
  "activated"?: boolean;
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
  /** this server counted the figures; an approval then takes effect */
  "measured_here"?: boolean;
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

export interface AgentKnowledge {
  "department": string;
  "last_at"?: string | null;
  "name": string;
  "needs": AgentNeed[];
  "role_id": string;
  "times": number;
  "why": string;
  /** how many of its tasks really got at least one entry */
  "with_knowledge": number;
}

export interface AgentKnowledgeList {
  "brand_id": string;
  "items": AgentKnowledge[];
}

export interface AgentList {
  "items": AgentItem[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface AgentNeed {
  "count"?: number | null;
  "label": string;
  "source": string;
  "stored": boolean;
}

export interface Agreement {
  "average_distance": number;
  "compared": number;
  "within_one_point": number;
}

export interface AiPieceListenedIn {
  /** the sentence was read and confirmed */
  "accept": boolean;
  /** the version that was heard */
  "asset_sha256": string;
  "person_name": string;
}

export interface AiPieceListening {
  "asset_sha256": string | null;
  "at": UtcTimestamp | null;
  "heard": boolean;
  "may": boolean;
  /** everything else is in order: one person has to listen to this spoken piece, and no more */
  "needed": boolean;
  /** null when it was confirmed with the approval of the piece */
  "person_name": string | null;
  "statement": string;
}

export interface AiResponsibility {
  "agent": string;
  "capability_id": string;
  "checks": string[];
  "checks_failed": string[];
  "checks_known": boolean;
  "does": string;
  "done": number;
  "given": string;
  "gives": string;
  "held": number;
  /** name and version of the instructions; none: fixed rules only */
  "instructions": string[];
  "key": string;
  "knows": string;
  "last_at": UtcTimestamp | null;
  "may": string;
  "passes_on": string;
  "role_id": string;
  /** made by a stand-in model: no real check */
  "simulated": number;
  "state": "works" | "problem" | "no_record";
  "title": string;
}

export interface AiResponsibilityList {
  "checks": string[];
  /** verdicts take the place of the individual look at a routine piece */
  "counts_as_check": boolean;
  "days": number;
  "disagreements": number;
  "items": AiResponsibility[];
  "never_decided_by_ai": string[];
  /** the three agents take the place of a person for a routine release */
  "releases_count": boolean;
}

export interface AiReviewCheck {
  "id": string;
  "state": "pass" | "not_needed" | "hold" | "block";
  "text": string;
}

export interface AiReviewFinding {
  "action": string;
  "excerpt": string;
  "rule": string;
  "what": string;
}

export interface AiReviewLast {
  "mode": "OFF" | "REVIEW" | "ROUTINE";
  "person_name": string;
  "since": UtcTimestamp;
  "until": UtcTimestamp | null;
}

export interface AiReviewMaker {
  "role_id": string;
}

export interface AiReviewModeIn {
  /** the sentence of this mode was read and confirmed */
  "accept": boolean;
  /** only for ROUTINE; null: until somebody ends it */
  "days"?: number | null;
  "mode": "OFF" | "REVIEW" | "ROUTINE";
  "person_name": string;
}

export interface AiReviewOfPiece {
  "checked": boolean;
  "checks": AiReviewVerdict[];
  "earlier": number;
  "goes_on": "routine" | "rehearsal" | "person";
  "listening": AiPieceListening;
  "makers": AiReviewMaker[];
  "mode": "OFF" | "REVIEW" | "ROUTINE";
  "publishing": string;
  "run_id": string;
  /** made by a simulated model: no real review */
  "simulated": boolean;
  /** why a person decides */
  "why": string[];
}

export interface AiReviewSetting {
  "brand_id": string;
  /** routine operation is over; the checks go on, a person decides */
  "ended": boolean;
  "last": AiReviewLast | null;
  "may_change": boolean;
  /** what counts now */
  "mode": "OFF" | "REVIEW" | "ROUTINE";
  "statements": AiReviewStatements;
}

export interface AiReviewStatements {
  "off": string;
  "review": string;
  "routine": string;
}

export interface AiReviewVerdict {
  "at": UtcTimestamp | null;
  "checks": AiReviewCheck[];
  "found": AiReviewFinding[];
  "kind": "REVIEW" | "VERIFY" | "COMPLIANCE";
  /** for the platform's team only */
  "model": string | null;
  "reasons": string[];
  "result": "PASS" | "HOLD" | "BLOCK" | "MISSING";
  "role_id": string;
  /** for the platform's team only */
  "same_model_as_maker": boolean | null;
  "simulated": boolean;
  "title": string;
  "until": UtcTimestamp | null;
}

export interface AiUseDecision {
  "ai_use": "allowed" | "refused";
  "decided": number;
  "sentence": string;
}

export interface AiUseDecisionIn {
  "answer": "allowed" | "refused";
  "items": AiUseRef[];
  "note": string;
}

export interface AiUseOverview {
  "counts": Record<string, number>;
  "items": AiUseSource[];
  "level": "shared" | "client";
  "not_shown": number;
  "sentence": string;
  "state": "unknown" | "allowed" | "refused";
  "tenant_id": string;
}

export interface AiUseRef {
  "brand_id"?: string | null;
  "id": string;
  "kind": "source" | "entry" | "note" | "research_source" | "research_item";
}

export interface AiUseSource {
  "ai_use": "unknown" | "allowed" | "refused";
  "ai_use_at"?: string | null;
  "ai_use_by"?: string | null;
  "ai_use_note"?: string | null;
  "brand_id"?: string | null;
  "created_at"?: string | null;
  "created_by"?: string | null;
  "id": string;
  "kind": "source" | "entry" | "note" | "research_source" | "research_item";
  "may_decide": boolean;
  "name": string;
  "permission_basis"?: string | null;
  "sentence": string;
  "texts": number;
  "url"?: string | null;
}

export interface Alike {
  "confirmed": AlikeWord | null;
  "posts": EarlierPost[];
  "text": string;
}

export interface AlikeBody {
  "like": string[];
  "reason": string;
}

export interface AlikeWord {
  "at": string;
  "by": string;
  "reason": string;
}

export interface AllFeedback {
  "brand_id": string;
  "counts": Record<string, number>;
  "items": FeedbackRow[];
  "matching": number;
  "more": boolean;
  "open": number;
  "team": boolean;
  "tenant_id": string;
  "total": number;
}

export interface Allowed {
  "allowed": boolean;
  "reason": string | null;
}

export interface AmendmentAnswer {
  "accepted": boolean;
  "part": number;
}

export interface AmendmentDecision {
  "created_at": UtcTimestamp;
  "decision_sha256": string;
  "document_sha256": string;
  "l00_actor": string;
  "l06_actor": string;
  "person_name": string;
  "reviews": AmendmentReview[];
  "seq": number;
  "withdrawn": boolean;
}

export interface AmendmentDecisionIn {
  /** the sentence was read and confirmed */
  "accept": boolean;
  "answers": AmendmentAnswer[];
  /** of the file that was read */
  "document_sha256": string;
  /** account of the integration lead */
  "l00_actor": string;
  /** account of the independent person */
  "l06_actor": string;
  "person_name": string;
}

export interface AmendmentEvent {
  "created_at": UtcTimestamp;
  "document_sha256": string;
  "kind": "DECISION" | "REVIEW" | "EVIDENCE" | "WITHDRAWN";
  "part": number | null;
  "parts": Record<string, boolean> | null;
  "person_name": string;
  "remarks": string | null;
  "result": "ACCEPTED" | "NOT_ACCEPTED" | null;
  "review_role": "L00" | "L06" | null;
  "seq": number;
}

export interface AmendmentEvidence {
  "at": UtcTimestamp | null;
  /** a person may name it while no record here holds it */
  "by_person": boolean;
  "digest": string | null;
  "item": string;
  "reference": string | null;
  /** null: open */
  "source": "release" | "record" | "person" | null;
  "title": string;
  /** why it is open */
  "why": string | null;
}

export interface AmendmentEvidenceIn {
  "accept": boolean;
  /** only for what lies outside the software and has no record here */
  "added"?: AmendmentPlace[];
  "part": number;
  "person_name": string;
  /** of the list that was shown (evidence_seen) */
  "seen": string;
}

export interface AmendmentPart {
  /** of the founder; null: none that still counts */
  "answer": boolean | null;
  "evidence": AmendmentEvidence[];
  "evidence_confirmed_at": UtcTimestamp | null;
  "evidence_confirmed_by": string | null;
  "evidence_seen": string;
  "in_force": boolean;
  "missing": string[];
  "part": number;
  "since": UtcTimestamp | null;
  "title": string;
}

export interface AmendmentPlace {
  "item": string;
  /** where it is */
  "reference": string;
}

export interface AmendmentReview {
  "at": UtcTimestamp | null;
  "person_name": string | null;
  "remarks": string | null;
  "result": "ACCEPTED" | "NOT_ACCEPTED" | null;
  "role": "L00" | "L06";
}

export interface AmendmentReviewIn {
  "accept": boolean;
  "decision_seq": number;
  "decision_sha256": string;
  /** of the file that was read */
  "document_sha256": string;
  "person_name": string;
  "remarks": string;
  "result": "ACCEPTED" | "NOT_ACCEPTED";
  "role": "L00" | "L06";
}

export interface AmendmentState {
  "decision": AmendmentDecision | null;
  "history": AmendmentEvent[];
  "may_confirm_evidence": boolean;
  "may_decide": boolean;
  "may_review": ("L00" | "L06")[];
  "may_withdraw": boolean;
  "parts": AmendmentPart[];
  /** accounts of the platform's team, for the Super Admin */
  "people": string[];
  "statements": AmendmentStatements;
}

export interface AmendmentStatements {
  "decision": string;
  "evidence": string;
  "l00": string;
  "l06": string;
  "withdrawn": string;
}

export interface AmendmentWithdrawalIn {
  /** null: everything */
  "part"?: number | null;
  "person_name": string;
  "reason": string;
}

export interface AnalysisRequest {
  "window_days"?: number;
}

export interface AnalysisRunResult {
  "generated_at": UtcTimestamp;
  "items_analyzed": number;
  "opportunities": OpportunityReport;
  "signals_created": number;
  "signals_expired": number;
  "trends": TrendReport;
  "window_days": number;
}

export interface AnalyticsAttributionCreate {
  "brand_id"?: string | null;
  "comparison_window_end_at"?: string | null;
  "comparison_window_start_at"?: string | null;
  "events"?: (Record<string, unknown>)[];
  /** Mission 45: the server reads the stored visits and results of the brand in both windows itself; send no events and no observations then */
  "from_records"?: boolean;
  "note"?: string | null;
  "observations"?: (Record<string, unknown>)[];
  "trigger"?: "authorized_click" | "journey_event" | "qualified_visit" | "verified_outcome";
  "variant"?: "link_tag_validation" | "funnel_metric_definitions" | null;
  "window_end_at": string;
  "window_start_at": string;
}

export interface AnalyticsFigures {
  "approvals_pending": number | null;
  "content_packages": number | null;
  "provider_requests": ProviderCounts;
  "runs": RunCounts;
}

export interface AnalyticsMetricsCreate {
  "brand_id"?: string | null;
  "note"?: string | null;
  "observations"?: (Record<string, unknown>)[];
  "trigger"?: "scheduled_cadence" | "first_party_event" | "manual_import";
  "variant"?: "first_party_interaction_facts" | null;
  "window_end_at": string;
  "window_start_at": string;
}

export interface AnalyticsOptimizationCreate {
  "brand_id"?: string | null;
  "note"?: string | null;
  "objective_metric"?: string | null;
  "source_execution_ids": string[];
  "trigger"?: "metric_anomaly" | "cohort_review" | "missed_objective" | "trend_opportunity" | "completed_content_cycle";
  "variant"?: "first_party_interaction_signal" | null;
}

export interface AnalyticsRunList {
  "items": AnalyticsRunResult[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface AnalyticsRunResult {
  "applied"?: false;
  "approval_decision"?: string | null;
  "approval_id"?: string | null;
  "approval_level"?: string | null;
  "approver_id"?: string | null;
  "approver_kind"?: string | null;
  "created_at"?: string | null;
  "data_status"?: string | null;
  "evidence_synthetic_only"?: boolean | null;
  "execution_id": string;
  "failure_code"?: string | null;
  "failure_message"?: string | null;
  "from_records"?: boolean;
  "insufficient_evidence"?: boolean | null;
  "kind"?: string | null;
  "payload"?: string | null;
  "proposal_id"?: string | null;
  "proposal_status"?: string | null;
  "published"?: false;
  "report"?: Record<string, unknown> | null;
  "source_execution_ids"?: string[];
  "spec_workflow_id"?: string | null;
  "status": string;
  "synthetic"?: true;
  "verdict"?: string | null;
  "workflow"?: string | null;
}

export interface AnswerIn {
  "answer": "accept" | "done" | "return";
  "assignment_id": string;
  "kind": "approval" | "incident" | "alert" | "hold" | "task";
  "reason"?: string | null;
  "ref": string;
}

export interface ApplicationUpload {
  "basis": "GO" | "STANDING";
  /** the single first upload of this place */
  "canary": boolean;
  "created_at": string;
  "ended_at": string | null;
  "job_id": string;
  /** as YouTube answered; private although another one was asked: YouTube locked it */
  "seen_visibility": string | null;
  "state": "SENDING" | "PUBLISHED" | "NOT_SENT";
  "video_id": string | null;
  "visibility": string;
}

export interface Applications {
  "approved": number;
  "refused": number;
  "waiting": number;
}

export interface ApprovalAbout {
  "content_id": string | null;
  "execution": ApprovalAboutExecution | null;
  "format_label": string | null;
  "media_status": MediaStatus | null;
  "status_label": string | null;
  "thumbnail_sha256": string | null;
  "words": string | null;
  "workflow": string | null;
}

export interface ApprovalAboutExecution {
  "id": string;
  "kind": "production" | "workflow";
}

export interface ApprovalCounts {
  "approved": number;
  "drafts": number;
  "pending": number;
  "rejected": number;
  "revoked": number;
  "stopped": number;
  "working_steps": number;
}

export interface ApprovalDecisionRequest {
  "asset_hash": string;
  "confirmed_checks"?: string[];
  "content_version"?: number | null;
  "decision": "approve" | "reject";
  "for_publication"?: boolean;
  "note"?: string | null;
  "passport_sha256"?: string | null;
}

export interface ApprovalDecisionResponse {
  "approval_id": string;
  "approver_id": string;
  "approver_kind"?: "SANDBOX_SYNTHETIC" | "HUMAN_PUBLICATION";
  "capacity"?: "content" | "financial" | null;
  "decision": "GO" | "REJECTED" | "PENDING";
  "receipt": Record<string, unknown> | null;
  "signoff_id"?: string | null;
  "signoffs"?: Record<string, unknown> | null;
  "synthetic"?: true;
}

export interface ApprovalEnd {
  "reason": string;
  "tenant_id"?: string | null;
}

export interface ApprovalItem {
  "about"?: ApprovalAbout | null;
  "approval_id": string;
  "approver_id": string | null;
  "approver_kind": string | null;
  "asset_hash": string | null;
  "brand_id": string | null;
  "brand_name"?: string | null;
  "content_version"?: number | null;
  "decision": "PENDING" | "GO" | "REJECTED" | "REVOKED";
  "display_title"?: string | null;
  "group"?: "content" | "draft" | "working_step" | null;
  "hold_reason": string | null;
  "kind": "content" | "regulated" | "signal";
  "note": string | null;
  "property_id": string | null;
  "property_name"?: string | null;
  "regulated": boolean;
  "requested_at": UtcTimestamp;
  "revoked_reason"?: string | null;
  "separation_of_duties"?: "OK" | "VIOLATED_LEGACY" | "AUTHOR_UNKNOWN" | null;
  "subject_ref": string;
  "synthetic"?: true;
  "title": string;
  "urgent_until"?: UtcTimestamp | null;
  "viewer_is_author"?: boolean | null;
  "why_not"?: "ROLE" | "OTHER_PROPERTY" | "OWN_WORK" | "TAKEN_OVER" | "SIGNED" | "CLOSED" | null;
  "why_not_publish"?: "ROLE" | "OTHER_PROPERTY" | "OWN_WORK" | "TAKEN_OVER" | "SIGNED" | "CLOSED" | "NO_ACCOUNT" | null;
}

export interface ApprovalList {
  "counts"?: ApprovalCounts | null;
  "deciding": Deciding;
  "items": ApprovalItem[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface ApprovalSummary {
  "approval_id": string;
  "asset_hash"?: string | null;
  "status": string;
}

export interface ApproveIn {
  "note": string;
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
  "variant"?: "article_keyword_metadata" | "glossary" | "claim_ledger" | null;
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
  "closing"?: string | null;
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
  "opening"?: string | null;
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

export interface AssetLifecycleResponse {
  "asset": MediaAssetRecord;
  "history": LifecycleEvent_Output[];
  "physical_purge"?: "OWNER_OPERATION_PENDING" | "PURGED_BY_OPERATOR" | "FILE_STILL_STORED" | "STORAGE_NOT_CHECKED";
  "publish": PublishEligibility;
  "synthetic"?: true;
}

export interface AssetListResponse {
  "items": StoredAsset[];
  "synthetic": true;
}

export interface AssetNeed {
  "height"?: number | null;
  "language"?: "en" | "hi" | null;
  "max_seconds"?: number | null;
  "need_id": string;
  "purpose": "hero" | "scene" | "infographic" | "thumbnail" | "b_roll" | "voice_over" | "presenter";
  "required"?: boolean;
  "role": "artwork" | "narration" | "presenter" | "b_roll";
  "text": string;
  "unit_id"?: string | null;
  "width"?: number | null;
}

export interface AssetSpec {
  "alt_text": string;
  "asset_id": string;
  "color_space": string;
  "file_name": string;
  "height": number;
  "max_bytes": number;
  "mime": string;
  "rendered"?: false;
  "rights": Record<string, unknown>;
  "slide_no": number;
  "spec_sha256": string;
  "status"?: "SPEC_ONLY_NOT_RENDERED";
  "width": number;
}

export interface AssetValidateResponse {
  "asset_sha256": string;
  "report": ValidationReport;
  "synthetic": true;
}

export interface AssignIn {
  "assignee": string;
  "due_at"?: UtcTimestamp | null;
  "kind": "approval" | "incident" | "alert" | "hold" | "task";
  "note"?: string | null;
  /** the assignments about the same subject this page showed */
  "others"?: string[];
  "ref": string;
  /** the open assignment this page showed; null: none */
  "replaces"?: string | null;
  /** when somebody else has work about the same subject: this person gets all of it, or two people do it and the note says why */
  "same"?: "together" | "separate" | null;
}

export interface AssignmentList {
  "items": WorkAssignment[];
}

export interface AssignmentView {
  "current": WorkAssignment | null;
  "history": WorkAssignment[];
  "kind": "approval" | "incident" | "alert" | "hold" | "task";
  /** why somebody limited to one property does not hand this out */
  "not_yours"?: string | null;
  "people": WorkPerson[];
  "ref": string;
  /** other open work of this kind and brand about the same subject, on any channel */
  "same_subject": SameSubject[];
}

export interface AudienceEntry {
  "author_id": string;
  "created_at": string;
  "entry_id": string;
  /** may this signed-in person approve (confirm, activate) this record now */
  "may_decide"?: boolean;
  "status": "ACTIVE" | "PENDING_REVIEW" | "REJECTED";
  "value": AudienceValue;
  /** why not: nothing waits for a decision (NOT_OPEN), another role decides (ROLE), it is this person's own work, also under another account (OWN_WORK), this person started the check that proposed it (STARTED_REPAIR), the account is not connected (NOT_CONNECTED), its test did not pass (NOT_READY), it does not belong to the property this person is limited to (OTHER_PROPERTY) */
  "why_not"?: "NOT_OPEN" | "ROLE" | "OWN_WORK" | "STARTED_REPAIR" | "NOT_CONNECTED" | "NOT_READY" | "OTHER_PROPERTY" | null;
}

export interface AudienceValue {
  "seen_on": string;
  "until": string;
  "what_was_seen": string;
}

export interface AudienceWithdrawn {
  "at": string;
  "by": string;
  "note": string | null;
}

export interface AudioClearanceBody {
  "assets"?: ClearanceItem[];
  "brand_id"?: string | null;
  "workflow_id": "W10" | "W26";
}

export interface AudioQABody {
  "asset_sha256": string;
  "brand_id"?: string | null;
  "language"?: string;
  "max_duration_ms"?: number | null;
  "script": string;
  "workflow_id": "W08" | "W09";
}

export interface AuditList {
  "items": brain_nexus__sandbox__multiclient_router__AuditItem[];
  "total": number;
}

export interface AuditResponse {
  "chain_reason": string;
  "chain_valid": boolean;
  "items": brain_nexus__sandbox__models__AuditItem[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface AuthStatus {
  "dev_tokens_allowed": boolean;
  "login_available": boolean;
  "oidc": string;
  "reason": string | null;
  "rp_logout_available": boolean;
  "session_cookie": string;
}

export interface AuthorizedNode {
  "authorization_id": string;
  "created_at"?: string | null;
  "created_by"?: string | null;
  "description"?: string | null;
  "effective_status": string;
  "keywords"?: string[];
  "level": string;
  "name": string;
  "node_id": string;
  "parent_id"?: string | null;
  "path"?: TaxonomyPathEntry[];
  "path_label": string;
  "retired_at"?: string | null;
  "retired_by"?: string | null;
  "sandbox_seed"?: string | null;
  "slug": string;
  "status": string;
  "updated_at"?: string | null;
  "updated_by"?: string | null;
  "version": number;
}

export interface AutomaticFormat {
  "format": string;
  "missing": ("TIMES" | "DAY" | "AUDIENCE")[];
}

export interface AutomationCreate {
  "brand_id": string;
  "definition"?: Record<string, unknown> | null;
  "name": string;
  "settings"?: Record<string, unknown> | null;
  "template_id": string;
}

export interface AutomationEventOut {
  "event": string;
  "listeners": number;
  "reference": string;
  "refused": EventRefusal[];
  "runs": EventRun[];
}

export interface AutomationList {
  "items": AutomationOut[];
  "limit": number;
  "offset": number;
  "total": number;
}

export interface AutomationOut {
  "approved_version": number | null;
  "automation_id": string;
  "brand_id": string;
  "latest_version": number;
  "name": string;
  "production_enabled": false;
  "status": string;
  "template_id": string;
  "tenant_id": string;
  "version": number;
}

export interface AutomationVersionIn {
  "definition": Record<string, unknown>;
  "expected_latest_version": number;
  "name"?: string | null;
}

export interface AvatarVideoTask {
  "aspect_ratio"?: "16:9" | "9:16" | "1:1" | "4:5";
  "audio_duration_ms"?: number | null;
  "audio_provider"?: "elevenlabs" | "mock" | null;
  "audio_sha256"?: string | null;
  "avatar_id": string;
  "engine"?: "presenter_premium" | "presenter_economy" | null;
  "language"?: string;
  "script": string;
  "speed"?: number;
  "task_id": string;
  "use"?: "presenter_segment" | "long_form_intro" | "short_presenter";
  "variant"?: number;
  "voice_id": string;
}

export interface B6FRunList {
  "items": B6FRunResult[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface B6FRunResult {
  "acceptance_evidence"?: false;
  /** true only for a cheaper engine that an approval put into force (Mission 45) */
  "applied"?: boolean;
  "approval_decision"?: string | null;
  "approval_id"?: string | null;
  "approval_level"?: string | null;
  "created_at"?: string | null;
  /** what the approval of this run changes, in one sentence */
  "engine_change"?: string | null;
  "evidence_status"?: string | null;
  "execution_id": string;
  "failure_code"?: string | null;
  "failure_message"?: string | null;
  "from_records"?: boolean;
  "gates_pending"?: string[];
  "holds"?: string[];
  "payload"?: string | null;
  "published"?: false;
  "spec_workflow_id"?: string | null;
  "status": string;
  "steps"?: B6FStepSummary[];
  "synthetic"?: true;
  "workflow"?: string | null;
}

export interface B6FStepSummary {
  "capability_id": string;
  /** what the server read from the records and found good (W31 and W32 from_records) */
  "checks"?: string[];
  /** W33 from_records: every engine that was compared, and why it is not put forward */
  "compared"?: string[];
  "findings"?: string[];
  "holds"?: string[];
  "status": string;
  "step": number;
}

export interface BackupAnswer {
  "state": "ok" | "warning" | "critical" | "unknown";
  "text": string;
  "value": number | null;
}

export interface BackupAway {
  "copies": BackupCopy[];
  "destination": CopyDestination | null;
  "key": CopyKey | null;
  "problem": string | null;
  /** the switch BN_BACKUP_AWAY_SEND */
  "sending": boolean;
}

export interface BackupCopy {
  "bytes": number;
  /** false: at the last look it was missing or changed */
  "found": boolean | null;
  "holds": CopyFile[];
  /** a date for the person who keeps the destination; nothing is deleted by the application */
  "keep_until": string | null;
  "looked_at": string | null;
  "made_at": string;
  /** the time of the backup it holds */
  "name": string;
  /** when a copy was opened with the private key, restored and compared */
  "returned_at": string | null;
  "returned_ok": boolean | null;
  "revision": string | null;
  "sent_at": string | null;
  "sent_to": number | null;
  "sha256": string;
}

export interface BackupHealth {
  "answers": Record<string, BackupAnswer>;
  "away": BackupAway;
  "backup_at": string | null;
  "backup_where": string | null;
  "failed_at": string | null;
  "restore_at": string | null;
  "restore_problems": string[];
}

export interface BalanceIn {
  /** millionths of a US dollar, or credits */
  "amount": number;
  "as_of": UtcTimestamp;
  "person_name": string;
  "proof": string;
  "provider_id": string;
  "unit": "usd_micro" | "credits";
}

export interface BalanceStatement {
  "amount": number;
  "as_of": string;
  "person_name": string;
  "proof": string;
  "provider_id": string;
  "recorded_at": string;
  "recorded_by": string;
  "unit": string;
}

export interface BalanceStatementList {
  "items": BalanceStatement[];
}

export interface BenchmarkActivationPresence {
  "billing_approve": boolean;
  "go": boolean;
  "owner_verify": boolean;
  "provider_approve": boolean;
  "provider_id": string;
}

export interface BenchmarkAssetStatus {
  "media_status": MediaStatus;
  "sha256": string;
}

export interface BenchmarkBriefInput {
  "artwork_led"?: boolean | null;
  "aspect": "1:1" | "4:5" | "9:16" | "16:9";
  "calc_inputs"?: Record<string, number> | null;
  "calc_kind"?: string | null;
  "copy_override"?: Record<string, unknown> | null;
  "format_key": string;
  "platform": "youtube" | "whatsapp";
  "topic": string;
  "topic_key"?: string | null;
  "units"?: number | null;
}

export interface BenchmarkDefinition {
  "composed_script": Record<string, unknown>;
  "definition_sha256"?: string;
  "deliverables": BenchmarkDeliverable[];
  "label"?: string;
  "niche": Record<string, string>;
  "pieces": BenchmarkPiece[];
  "rules": string[];
  "samples": BenchmarkSample[];
  "schema_id"?: "bn.benchmark.m41.v1";
  "stages": BenchmarkStage[];
  "version"?: string;
}

export interface BenchmarkDeliverable {
  "aspect": string;
  "brief": BenchmarkBriefInput;
  "category": "static_graphic" | "financial_infographic" | "carousel" | "youtube_thumbnail" | "motion_graphic" | "faceless_short" | "presenter_short" | "hybrid_short" | "longform";
  "compliance": Record<string, unknown>;
  "content_of"?: string | null;
  "deliverable_id": string;
  "format_key": string;
  "kind": "static" | "carousel" | "thumbnail" | "video";
  "knowledge_refs": string[];
  "max_duration_ms"?: number | null;
  "min_duration_ms"?: number | null;
  "narration_max_chars"?: number | null;
  "platform": "youtube" | "whatsapp";
  "presenter_max_chars"?: number | null;
  "production_pipeline": "whatsapp" | "shorts" | "longform" | "static" | "carousel";
  "production_topic": string;
  "stages": ("smoke" | "full")[];
  "steps": BenchmarkStep[];
  "title": string;
  "variant": string;
  "workflow_id": string;
}

export interface BenchmarkEvidenceOut {
  "human_acceptance"?: "PENDING";
  "items": (Record<string, unknown>)[];
  "label": string;
  "mode": string | null;
  "not_reported": string;
  "publish"?: "BLOCKED";
  "run_id": string;
  "stage": string | null;
  "status": string;
  "synthetic": boolean;
}

export interface BenchmarkMost {
  "clip_seconds": number;
  "clips": number;
  "longest_clip": number;
  "motion": number;
  "motion_seconds": number;
  "pictures": number;
  "scene_seconds": number;
  "scenes": number;
  "speech_characters": number;
  "speeches": number;
}

export interface BenchmarkPiece {
  "aspect": string;
  "category": string;
  "format": string;
  "knowledge": string[];
  "language"?: "en" | "hi" | null;
  "most": BenchmarkMost;
  "piece_id": string;
  "platform": string;
  "stage": "smoke" | "full";
  "title": string;
  "topic": string;
}

export interface BenchmarkPlanOut {
  "brand_id": string | null;
  "by_provider"?: (Record<string, unknown>)[];
  "conflicts": (Record<string, unknown>)[];
  "fits"?: boolean;
  "label": string;
  "left_out"?: (Record<string, unknown>)[];
  "lines": (Record<string, unknown>)[];
  "live_command"?: string | null;
  "max_usd"?: string | null;
  "media_store": string;
  "mode": string;
  "pending_owner": string[];
  "providers": Record<string, string>;
  "stage": string;
  "stage_maximum": string;
  "store_uploads"?: Record<string, unknown> | null;
  "synthetic"?: boolean;
}

export interface BenchmarkReadinessCount {
  "count": number;
  "status": string;
}

export interface BenchmarkReadinessOut {
  "activation_records": BenchmarkActivationPresence[];
  "available": boolean;
  "checks": (Record<string, unknown>)[];
  "counts": BenchmarkReadinessCount[];
  "generated_on": string | null;
  "held": string[];
  "label": string;
  "network_calls"?: number;
  "pending_owner": string[];
  "providers": string[];
  "ready_for_live_first_stage": boolean;
  "rows": (Record<string, unknown>)[];
}

export interface BenchmarkRunCreate {
  "avatar_id"?: string | null;
  "brand_id": string;
  "confirm_spend"?: boolean;
  /** optional subset of the stage's deliverables (D01..D12) */
  "deliverables"?: string[] | null;
  "hindi_voice_id"?: string | null;
  /** live: the most this run may cost; above the approved limits it is refused anyway */
  "max_microcredits"?: number | null;
  "mode"?: "mock" | "live";
  "narration_voice_id"?: string | null;
  "planned_offset_days"?: number;
  "presenter_voice_id"?: string | null;
  "property_id"?: string | null;
  /** one call of the creative lab's bounded component repair when the QC asks for it (at most 3 attempts per item) */
  "repair"?: boolean;
  /** live: piece id -> which paid remake of it a person asks for (1 = the first) */
  "retakes"?: Record<string, number>;
  /** run the stage's provider samples and the composed video */
  "samples"?: boolean;
  /** 1 = platform size; 2..4 = previews (QC holds a preview as not deliverable) */
  "scale"?: number;
  "stage"?: "smoke" | "full";
}

export interface BenchmarkRunList {
  "items": BenchmarkRunSummary[];
  "label"?: string;
  "synthetic"?: boolean;
}

export interface BenchmarkRunOut {
  "approval_effect"?: "NONE";
  "asset_statuses"?: BenchmarkAssetStatus[] | null;
  "brand_id": string;
  "created_at": string;
  "definition_sha256": string | null;
  "definition_version": string | null;
  "deliverables": (Record<string, unknown>)[];
  "failure": Record<string, unknown> | null;
  "human_acceptance"?: "PENDING";
  "label": string;
  "mode": string | null;
  "plan": Record<string, unknown>;
  "property_id": string | null;
  "publish"?: "BLOCKED";
  "requested_by": string;
  "result": Record<string, unknown>;
  "run_id": string;
  "samples": (Record<string, unknown>)[];
  "stage": string | null;
  "status": string;
  "synthetic": boolean;
  "tenant_id": string;
  "updated_at": string;
}

export interface BenchmarkRunSummary {
  "brand_id": string;
  "completed": number;
  "created_at": string;
  "deliverables": number;
  "mode": string | null;
  "run_id": string;
  "stage": string | null;
  "status": string;
  "synthetic": boolean;
  "updated_at": string;
}

export interface BenchmarkSample {
  "aspect"?: string | null;
  "deliverable_id": string;
  "height"?: number | null;
  "live_provider"?: "openai" | "elevenlabs" | "heygen" | null;
  "max_chars"?: number | null;
  "note"?: string;
  "op": "artwork_image" | "narration" | "presenter" | "composed_video";
  "role": "copy" | "text" | "narration" | "presenter" | "local" | "store" | "qc";
  "sample_id": "L1" | "L2" | "L3" | "L4";
  "section_index"?: number | null;
  "text"?: string;
  "width"?: number | null;
}

export interface BenchmarkStage {
  "deliverables": string[];
  "live": "DEFINED" | "NOT_DEFINED";
  "note": string;
  "samples": string[];
  "stage": "smoke" | "full";
}

export interface BenchmarkStep {
  "note"?: string;
  "role": "copy" | "text" | "narration" | "presenter" | "local" | "store" | "qc";
  "step": "copy" | "artwork" | "narration" | "presenter" | "composition" | "qc" | "store";
}

export interface BesideThePrice {
  "currency": string;
  "fee_micro": number | null;
  "invoices": number;
  "provider_id": string;
  "tax_micro": number | null;
  "without_fee": number;
  /** invoices that name no tax, or not its amount */
  "without_tax": number;
}

export interface BillingCase {
  /** differences that a person accepted before; not counted again */
  "booked_micro": number;
  "case_id": string;
  "currency": string;
  "decisions": CaseDecision[];
  "difference_micro": number | null;
  "estimated_micro": number | null;
  "invoice_id": string;
  "invoiced_micro": number | null;
  "kind": "MATCH" | "DIFFERENCE" | "NOT_COMPARABLE";
  "latest": boolean;
  "measured_micro": number | null;
  "open": boolean;
  "opened_at": string;
  "opened_by": string;
  "provider_id": string;
  "unknown_orders": number;
}

export interface Box {
  "h": number;
  "w": number;
  "x": number;
  "y": number;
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

export interface BrainTaskReadiness {
  "blockers": string[];
  "complexity": string;
  "fallback"?: "deterministic";
  "input_schema": string;
  "live_validated"?: false;
  "max_context_chars": number;
  "max_output_units": number;
  "model_ready": boolean;
  "operation": string;
  "output_schema": string;
  "repair_budget": number;
  "task_kind": string;
  "template_id": string;
  "template_version": string;
  "tests": string[];
  "title": string;
}

export interface BrainTaskReadinessList {
  "checked_at": string;
  "items": BrainTaskReadiness[];
  "live_validated": number;
  "model_ready": number;
  "real_provider_calls"?: 0;
  "synthetic"?: true;
}

export interface BrandAnalytics {
  "approvals_pending": number | null;
  "brand_id": string;
  "content_packages": number | null;
  "provider_requests": ProviderCounts;
  "runs": RunCounts;
}

export interface BrandBasicsOut {
  "brand_id": string;
  "items": BrandPoint[];
  "name": string;
  "ready": number;
}

export interface BrandIn {
  "brand_id": string;
  "name": string;
  "regulated"?: boolean;
  "settings"?: Record<string, unknown>;
}

export interface BrandItem {
  "brand_id": string;
  "memory_item_count": number;
  "name": string;
  "synthetic"?: true;
  "tenant_id": string;
  "voice_summary": string;
}

export interface BrandLimit {
  "brand_id": string;
  "brand_name": string;
  "changed_at": string | null;
  "changed_by": string | null;
  "left_microcredits": number | null;
  /** null: no limit of its own; the brand shares the client's credits */
  "month_microcredits": number | null;
  "reason": string | null;
  /** used, and held for pieces in work, by pieces that were started this month */
  "used_microcredits": number;
  /** 0: never set */
  "version": number;
}

export interface BrandLimitIn {
  "expected_version": number;
  /** null: take the limit away; 0: nothing may start */
  "month_microcredits": number | null;
  "reason": string;
}

export interface BrandLimitList {
  "items": BrandLimit[];
  "may_change": boolean;
}

export interface BrandList {
  "items": BrandItem[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface BrandNiches {
  "active_knowledge_grants": number;
  "available": TaxonomyNodeOut[];
  "brand_id": string;
  "changes"?: Record<string, string[]> | null;
  "label": string;
  "max_selections": number;
  "selections": NicheSelection[];
  "tenant_id": string;
}

export interface BrandNichesIn {
  "node_ids"?: string[];
  "primary_node_id"?: string | null;
}

export interface BrandNow {
  "brand_id": string;
  "brand_name": string;
  "client_name": string | null;
  "ended": number;
  "health": number | null;
  "last_change_at": string | null;
  "made": number;
  "manual_by": string | null;
  "running": number;
  "stuck": number;
  "tenant_id": string;
  "waiting": number;
}

export interface BrandOut {
  "brand_id": string;
  "name": string;
  "properties"?: BrandProperty[];
  "settings": Record<string, unknown>;
  "status": string;
  "version": number;
}

export interface BrandPlaces {
  "brand_id": string;
  "client_limit": number;
  /** the approved number in force; null: only the limit of the client counts */
  "current": PlacesEntry | null;
  "earlier": PlacesEntry[];
  "hours": number;
  "in_force": number;
  /** pieces one place makes in an hour, from how long the finished runs took */
  "per_place_hour": number | null;
  "running": number;
  "waiting": number;
  "windows": PlacesWindow[];
}

export interface BrandPoint {
  "detail": string;
  "key": "audience" | "voice" | "niche" | "pillars" | "look" | "strategy" | "approval" | "workflows" | "schedule" | "logo" | "presenter";
  "label": string;
  "state": "set" | "standard" | "open";
}

export interface BrandPolicies {
  "approval_policy": string;
  "brand_id": string;
  "brand_version": number;
  "language": string;
  "source": Record<string, string>;
  "timezone": string;
  "tone": string | null;
}

export interface BrandProperty {
  "kind": string;
  "name": string;
  "property_id": string;
  "risk_class": string;
  "slug": string;
  "status": string;
}

export interface BrandUpdate {
  "expected_version": number;
  "name"?: string | null;
  "settings"?: Record<string, unknown> | null;
  "status"?: "active" | "paused" | "archived" | null;
}

export interface BriefOut {
  "brief_id": string;
  "brief_type": string;
  "created_at": UtcTimestamp;
  "generated_at"?: UtcTimestamp | null;
  "item_ids"?: string[] | null;
  "requested_by"?: string | null;
  "reviewed_at"?: UtcTimestamp | null;
  "reviewed_by"?: string | null;
  "sections"?: (Record<string, unknown>)[] | null;
  "status": string;
  "summary"?: string | null;
  "synthetic": boolean;
  "title": string;
}

export interface BriefRequest {
  "brief_type"?: "daily" | "weekly" | "ad_hoc" | "alert";
  "title": string;
}

export interface BriefReviewRequest {
  "decision": "reviewed" | "rejected";
  "note"?: string;
}

export interface Broadcast {
  /** this person may say that it is prepared, or give it back */
  "can_decide": boolean;
  "changed_at": string;
  "changed_by": string;
  "checks": BroadcastCheck[];
  /** it was called prepared and nothing is missing now */
  "holds": boolean;
  "language": string;
  "last_step": "content" | "check" | "prepared" | "back" | "withdrawn";
  "minutes": number;
  "moderator": string;
  "note": string | null;
  "notice": string | null;
  "place": string;
  "plan_id": string;
  "problems": string[];
  /** never published */
  "purpose": string;
  "replacement": BroadcastSpare | null;
  "revision": number;
  "rules": string;
  "segments": BroadcastPartOut[];
  "sha256": string;
  "starts_at": string;
  "state": "draft" | "prepared" | "withdrawn";
  "title": string;
  /** why this person cannot say now that it is prepared */
  "why_not_prepared": string | null;
}

export interface BroadcastChangeIn {
  "brand_id": string;
  "language"?: "en" | "hi";
  "moderator": string;
  /** said at the beginning */
  "notice"?: string | null;
  "place": string;
  "purpose": string;
  /** an approved video that is shown when the broadcast fails */
  "replacement"?: string | null;
  "revision": number;
  /** what the moderator answers, removes and passes on */
  "rules": string;
  "segments": BroadcastPart[];
  "starts_at": UtcTimestamp;
  "title": string;
}

export interface BroadcastCheck {
  "at": string | null;
  "by": string | null;
  "done": boolean;
  "key": string;
  "label": string;
  "note": string | null;
}

export interface BroadcastCheckIn {
  "brand_id": string;
  "done": boolean;
  "key": string;
  /** what was looked at and what was seen; needed when it is done */
  "note"?: string | null;
  "revision": number;
}

export interface BroadcastDecisionIn {
  "brand_id": string;
  "note": string;
  /** false: it is given back with a reason */
  "prepared": boolean;
  "revision": number;
  /** the content that was read */
  "sha256": string;
}

export interface BroadcastIn {
  "brand_id": string;
  "language"?: "en" | "hi";
  "moderator": string;
  /** said at the beginning */
  "notice"?: string | null;
  "place": string;
  "purpose": string;
  /** an approved video that is shown when the broadcast fails */
  "replacement"?: string | null;
  /** what the moderator answers, removes and passes on */
  "rules": string;
  "segments": BroadcastPart[];
  "starts_at": UtcTimestamp;
  "title": string;
}

export interface BroadcastPart {
  /** what the speaker reads or keeps to */
  "card": string;
  "minutes": number;
  /** where the figures of this part come from */
  "source"?: string | null;
  "speaker": string;
  "title": string;
}

export interface BroadcastPartOut {
  "card": string;
  "from_minute": number;
  "minutes": number;
  "source": string | null;
  "speaker": string;
  "title": string;
}

export interface BroadcastRecording {
  "blocked": string | null;
  "content_id": string;
  "seconds": number | null;
  "title": string;
}

export interface BroadcastSpare {
  "content_id": string;
  "title": string;
}

export interface BroadcastsView {
  "brand_id": string;
  "can_change": boolean;
  "can_check": boolean;
  "plans": Broadcast[];
  /** approved videos of the brand, newest first */
  "recordings": BroadcastRecording[];
  "why_not": string | null;
}

export interface BudgetAllow {
  /** absent: every brand of the client */
  "brand_id"?: string | null;
  /** the code from ./dev.sh paid-starts code; not needed on a server */
  "code"?: string | null;
  /** after so many days it ends by itself; absent: it has no end */
  "days"?: number | null;
  "full_name": string;
  "max_microcredits": number;
  /** the most one piece may cost of it */
  "per_run_max_microcredits": number;
  "period": "day" | "week" | "month";
  "provider_id": "openai" | "elevenlabs" | "heygen";
  "reason": string;
  /** the client; needed for a platform administrator only */
  "tenant_id"?: string | null;
}

export interface BudgetCheckOut {
  "ceiling": number;
  "code": string;
  "fits": boolean;
  "limit": number;
  "ref": string | null;
  "remaining": number;
  "reserved": number;
  "scope": "account" | "automation" | "automation_runs_per_day" | "brand" | "client_credits" | "client";
}

export interface BudgetOut {
  "automation_id": string;
  "basis": "approved" | "test";
  "ceiling_microcredits": number | null;
  "checks": BudgetCheckOut[];
  "fits": boolean | null;
  "refusal_code": string | null;
  "reservation": string;
  "synthetic": true;
  "version": number | null;
}

export interface BuildOut {
  "built_at": UtcTimestamp | null;
  "changed": boolean | null;
  "commit": string | null;
  "source": "release" | "checkout" | "unknown";
}

export interface Cadence {
  "items_per_week": number;
  "median_gap_hours": number | null;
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
  "language"?: "en" | "hi" | null;
  "planned_date": string;
  "priority"?: number;
  "property_id"?: string | null;
  "slot_local": string;
  "test_run"?: boolean;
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
  "conflicts"?: string[];
  "content_execution_id": string | null;
  "created_at": UtcTimestamp;
  "created_by": string;
  "decision_sha256": string | null;
  "entry_id": string;
  "financial": boolean;
  "format": string;
  "knowledge_item_ids": string[];
  "language"?: string | null;
  "last_error": string | null;
  "media_status"?: MediaStatus | null;
  "plan_approval_id": string | null;
  "planned_date": string;
  "platform": string;
  "priority": number;
  "property_id": string | null;
  "property_kind"?: "branded" | "generic" | "adjacent" | null;
  "property_name"?: string | null;
  "publication_planned_for"?: UtcTimestamp | null;
  "publication_progress"?: JobProgress | null;
  "schedule_execution_id": string | null;
  "scheduled_at_utc": string | null;
  "slot_local": string;
  "source": string;
  "source_execution_id": string | null;
  "status": string;
  "stopped"?: StoppedPiece | null;
  "synthetic"?: true;
  "test_run"?: boolean;
  "time_passed"?: boolean;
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

export interface CalendarNeighbour {
  "entry_id": string;
  "minutes": number;
  "planned_date": string;
  "slot_local": string;
  "timezone": string;
  "topic": string;
}

export interface CalendarPage {
  "kind": "branded" | "generic" | "adjacent";
  "name": string;
  "property_id": string;
  "status": "draft" | "requested" | "active" | "paused";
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

export interface CalendarSlotCheck {
  "channel_id": string;
  "conflicts": CalendarNeighbour[];
  "min_gap_minutes": number;
  "notes": string[];
  "past": boolean;
  "scheduled_at_utc": UtcTimestamp;
  "taken": boolean;
  "timezone": string;
}

export interface CalibrationPiece {
  "content_id": string;
  "content_type": string;
  "made_at"?: string | null;
  "title": string;
}

export interface CalibrationType {
  "content_type": string;
  "label": string;
  "platform": string;
  "proposal": Criterion[];
  /** empty: nobody has adopted one */
  "rubric": RubricOut | null;
}

export interface CalibrationView {
  "brand_id": string;
  "can_manage": boolean;
  "can_rate": boolean;
  "examples": ExampleOut[];
  "languages": KeyLabel[];
  "limits": LimitOut[];
  "pieces": CalibrationPiece[];
  "results": RatingResult[];
  "to_rate": ToRate[];
  "types": CalibrationType[];
  "why_not_manage": string | null;
  "why_not_rate": string | null;
}

export interface CallbackRequest {
  "code": string;
  "redirect_uri": string;
  "state": string;
}

export interface CanaryIn {
  "brand_id"?: string | null;
  "max_regression"?: number;
  "min_samples"?: number;
  "percent"?: number;
  "proposal_id": string;
  "scope_level"?: "brand" | "shared";
  "tenant_id"?: string | null;
}

export interface CanaryList {
  "canaries": CanaryOut[];
}

export interface CanaryOut {
  "activates_anything": boolean;
  "auto_promote": boolean;
  "baseline_ref": string;
  "canary_id": string;
  "end_reason"?: string | null;
  "ended_at"?: string | null;
  "ended_by"?: string | null;
  "label": string;
  "max_regression": number;
  "min_samples": number;
  "percent": number;
  "progress": Record<string, unknown>;
  "proposal_id": string;
  "started_at": string;
  "started_by": string;
  "status": "RUNNING" | "PASSED" | "FAILED" | "STOPPED";
  "verdict"?: Record<string, unknown> | null;
}

export interface CanaryPlanIn {
  "asset_ref": string;
  "exit_criteria"?: string[];
  "platform": string;
  "rollback_ref"?: string | null;
  "route_id": string;
  "targets"?: number;
}

export interface CanarySample {
  "quality": number;
  "unit": string;
}

export interface CanarySamplesIn {
  "brand_id"?: string | null;
  "samples": CanarySample[];
  "scope_level"?: "brand" | "shared";
  "tenant_id"?: string | null;
}

export interface CanaryStopIn {
  "brand_id"?: string | null;
  "reason": string;
  "scope_level"?: "brand" | "shared";
  "tenant_id"?: string | null;
}

export interface CancelBody {
  "brand_id"?: string | null;
}

export interface CancelIn {
  "reason": string;
}

export interface CapabilityRun {
  "capability_id": string;
  "error"?: string | null;
  "evidence_digest"?: string | null;
  "evidence_id"?: string | null;
  "evidence_synthetic"?: boolean;
  "execution_id"?: string | null;
  "failure_class"?: string | null;
  "manifest_version"?: string | null;
  "output": Record<string, unknown> | null;
  "plan_sha256"?: string | null;
  "record_download_path"?: string | null;
  "record_sha256"?: string | null;
  "role_id": string;
  "runtime"?: "central_brain.step_engine";
  "status": string;
  "step_id"?: string | null;
  "tools_used": string[];
  "warnings": string[];
  "workflow_id": string;
  "workflow_version"?: string | null;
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

export interface CaptionOutput {
  "audio": Record<string, string>;
  "captions_sha256": string;
  "checks": Record<string, boolean>;
  "cues": Cue_Input[];
  "language": string;
  "srt": string;
}

export interface CarryOut {
  /** the id of the client, typed again */
  "confirm": string;
}

export interface CaseDecision {
  "adjustment_micro": number | null;
  "decided_at": string;
  "decided_by": string;
  "outcome": "INVOICE_ACCEPTED" | "ASKED_PROVIDER" | "EXPLAINED";
  "person_name": string;
  "reason": string;
}

export interface CaseDecisionIn {
  "outcome": "INVOICE_ACCEPTED" | "ASKED_PROVIDER" | "EXPLAINED";
  "person_name": string;
  "reason": string;
}

export interface CatalogAvatar {
  "approved_voice_ids": string[];
  "avatar_id": string;
  "avatar_type"?: string | null;
  "blocked_reason"?: string | null;
  "consent": CatalogConsent;
  "default_voice_id"?: string | null;
  "gender"?: string | null;
  "group_id"?: string | null;
  "name": string;
  "preferred_orientation"?: string | null;
  "preview_image_url"?: string | null;
  "preview_video_url"?: string | null;
  "selectable": boolean;
  "status"?: string | null;
  "supported_api_engines": string[];
  "tags"?: string[];
}

export interface CatalogConsent {
  "allowed_uses": string[];
  "expires_on"?: string | null;
  "reason"?: string | null;
  "status": "IN_FORCE" | "MISSING" | "EXPIRED" | "BRAND_NOT_COVERED" | "USE_NOT_COVERED" | "RECORDER_INVALID" | "NOT_REQUIRED_MOCK";
  "voice_ids": string[];
}

export interface CatalogVoice {
  "gender"?: string | null;
  "language"?: string | null;
  "locale"?: string | null;
  "mode"?: string | null;
  "name": string;
  "status"?: string | null;
  "voice_id": string;
}

export interface CatalogWallet {
  "billing_type"?: string | null;
  "currency"?: string | null;
  "plan"?: string | null;
  "remaining_balance"?: number | null;
}

export interface CenterDocuments {
  "ai_undecided": number;
  "archived": number;
  "changed_at": string | null;
  "expired": number;
  "failed": number;
  "in_use": number;
  "not_ready": number;
  "not_yet_valid": number;
  "to_approve": number;
}

export interface CenterFeedback {
  /** true: there is more than was counted here; the figures are 'at least' */
  "more": boolean;
  "open": number;
  "total": number;
}

export interface CenterKnown {
  "brand": number;
  "category": number;
  "client": number;
  "learning": number;
  "market": number;
  "plans": number;
  "results": number;
  "rules": number;
  "voice": boolean;
}

export interface CenterLearning {
  "applied": number;
  "waiting": number;
}

export interface CenterPiece {
  "execution_id": string;
  "given": number;
  "named": number;
  "title": string | null;
  "used_at": string;
}

export interface CenterQuestions {
  "last_at": string | null;
  "n": number;
}

export interface CenterReferences {
  "approved": number;
  "waiting": number;
}

export interface CenterSources {
  "active": number;
  "failing": number;
  /** null: no source was ever read */
  "last_read_at": string | null;
  "paused": number;
}

export interface CenterWork {
  "last_finished_at": string | null;
  "running": number;
}

export interface CertificationRunCreate {
  "authorized_client_scopes"?: string[];
  "brand_id"?: string | null;
  "commercial_gates"?: CommercialGate[];
  "decisions"?: InheritedDecision[];
  "gates"?: GateChecklistIn[];
  "note"?: string | null;
  "requested_client_scopes"?: string[];
}

export interface ChannelConfigItem {
  "channel_id": string;
  "label": string | null;
  "min_gap_minutes": number;
  "platform": string;
  "posts_per_week": number;
  "quiet_from": string | null;
  "quiet_to": string | null;
  "slots": string[];
  "source": "configured" | "sandbox_default";
  "timezone": string;
  "updated_by": string | null;
}

export interface ChannelConfigList {
  "items": ChannelConfigItem[];
  "pages"?: CalendarPage[];
  "synthetic"?: true;
}

export interface ChannelConfigUpdate {
  /** left out: the stored gap stays; 60 for a channel without one */
  "min_gap_minutes"?: number;
  "posts_per_week": number;
  /** on the clock of the channel; nothing is posted from here. Left out: stays as it is; null: no quiet hours */
  "quiet_from"?: string | null;
  /** until here; may be on the next day. Left out: stays as it is; null: no quiet hours */
  "quiet_to"?: string | null;
  "slots": string[];
  "timezone": string;
}

export interface ChannelConnectionList {
  "items": ChannelConnectionView[];
}

export interface ChannelConnectionView {
  "account_id": string;
  /** after taking the access back: what a person still does at the platform */
  "at_the_platform"?: string | null;
  "brand_id": string;
  "connected_at": string;
  "connected_by": string;
  "connection_id": string;
  "data_access_expires_at": string | null;
  /** the id of the channel or Page at the platform; the account is bound to exactly this one */
  "external_id": string;
  "granted": string[];
  "last_checked_at": string | null;
  "last_health_code": string | null;
  "live_enabled": false;
  /** the bot, or the person at Facebook, through whom the application posts */
  "operator_id": string;
  "operator_name": string | null;
  "paused_schedules"?: number | null;
  "platform": "telegram" | "facebook";
  "revoked_at": string | null;
  "revoked_by": string | null;
  "status": "connected" | "needs_reauth" | "revoked";
  "synthetic": boolean;
  "title": string | null;
  "token_expires_at": string | null;
  "token_stored": boolean;
  "transport": "mock" | "real";
  "updated_at": string;
  "username": string | null;
  "version": number;
}

export interface ChannelDecisions {
  "account_id": string;
  "approval_id": string;
  /** only for a reel on Facebook */
  "contains_synthetic_media"?: boolean | null;
  "not_before"?: UtcTimestamp | null;
  "paid_promotion": boolean;
  /** Facebook only; private: not published on the Page. A Telegram post is public at once */
  "privacy_status"?: "private" | "public" | null;
}

export interface ChannelFiguresView {
  "account_id": string;
  "items": ChannelReading[];
  "platform": "telegram" | "facebook";
}

export interface ChannelGrowth {
  "accounts": GrowthAccount[];
  "brand_id": string;
  "channels": GrowthChannel[];
  "invitations": Invitation[];
}

export interface ChannelHealthView {
  "account_id": string;
  "account_status": string;
  "blockers": ChannelReason[];
  "brand_id": string;
  /** false: connecting is switched off on this installation */
  "can_connect": boolean;
  "connection": ChannelConnectionView | null;
  "healthy": boolean;
  "live_enabled": false;
  "platform": "telegram" | "facebook";
  "readiness": "SANDBOX_PUBLISH_READY" | "CONNECTED_PUBLISHING_OFF" | "CONNECTED_RELEASE_NEEDED" | "HELD" | "UNHEALTHY" | "NOT_CONNECTED";
  "synthetic": boolean;
  "transport": string;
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

export interface ChannelNow {
  "accounts": number;
  "active": number;
  "made": number;
  "platform": "youtube" | "instagram" | "x" | "whatsapp" | "telegram" | "google";
  "stuck": number;
}

export interface ChannelPackage {
  "account_id": string;
  "account_name": string | null;
  "asset_sha256": string;
  "channel": ChannelTarget | null;
  "characters": number;
  "contains_synthetic_media": boolean | null;
  "content_sha256": string;
  "files": ChannelPostFile[];
  "format": string;
  "job_id": string;
  "media_type": "none" | "image" | "album" | "video";
  "paid_promotion": boolean | null;
  "planned_at": UtcTimestamp | null;
  "platform": "telegram" | "facebook";
  "text": string;
  "visibility": "private" | "public";
}

export interface ChannelPlanBody {
  "account_id": string;
  "approval_id": string;
  /** only for a reel on Facebook */
  "contains_synthetic_media"?: boolean | null;
  /** the fingerprint of the preview the person agreed to */
  "content_sha256": string;
  "not_before"?: UtcTimestamp | null;
  "paid_promotion": boolean;
  /** Facebook only; private: not published on the Page. A Telegram post is public at once */
  "privacy_status"?: "private" | "public" | null;
}

export interface ChannelPolicy {
  "account_id": string;
  "account_name": string;
  "brand_category": string | null;
  "brand_id": string;
  "category_names": Record<string, string>;
  /** how much may go out on one day, as set in the content calendar */
  "limits": FormatLimit[];
  "min_gap_minutes": number | null;
  "open_corrections": number;
  "platform": string;
  /** a standing permission can be given on this platform */
  "publishes": boolean;
  "quiet_from": string | null;
  "quiet_to": string | null;
  "reason": string | null;
  "rules": PolicyRules;
  "set_at": string | null;
  "set_by": string | null;
  "state": "none" | "active" | "paused";
  "timezone": string;
  "version": number;
}

export interface ChannelPolicyList {
  "items": ChannelPolicy[];
}

export interface ChannelPostFile {
  "duration_seconds": number | null;
  "file_size_bytes": number;
  "height": number | null;
  "mime_type": string;
  "sha256": string;
  "width": number | null;
}

export interface ChannelPreview {
  "account_id": string;
  "approval_id": string;
  "asset_sha256": string;
  "channel": ChannelTarget | null;
  "characters": number;
  "contains_synthetic_media": boolean | null;
  "content_sha256": string;
  "files": ChannelPostFile[];
  "format": string;
  "media_type": "none" | "image" | "album" | "video";
  "paid_promotion": boolean | null;
  "planned_at": UtcTimestamp | null;
  "platform": "telegram" | "facebook";
  "text": string;
  "visibility": "private" | "public";
  "warnings": string[];
}

export interface ChannelProfileOut {
  "account_id": string;
  "actions": ProfileActions;
  "brand_id": string;
  /** the account that is really connected; null: none */
  "connected_as": ProfileConnected | null;
  "current": ProfileVersion | null;
  /** the newest suggestion of a work run for a channel of this platform; null: none */
  "draft": ProfileDraft | null;
  "earlier": ProfileVersion[];
  "handle": string;
  /** null: nothing to compare */
  "identity_fits": boolean | null;
  "name": string;
  "pages": ProfilePage[];
  "people": ProfilePick[];
  "platform": string;
  "proposed": ProfileVersion | null;
  /** of the newest text, whatever was decided about it; 0: there is none */
  "version": number;
}

export interface ChannelReading {
  /** null: the platform gave none, and ``not_reported`` says why */
  "figures": Record<string, unknown>;
  "job_id": string | null;
  "level": "channel" | "post";
  "not_reported": Record<string, string>;
  "post_url": string | null;
  "read_at": string;
  "synthetic": boolean;
}

export interface ChannelReason {
  "code": string;
  "detail": string;
}

export interface ChannelReasonBody {
  "reason": string;
}

export interface ChannelTarget {
  "external_id": string;
  "status": string;
  "synthetic": boolean;
  "title": string | null;
  "username": string | null;
}

export interface Characteristic {
  "origin": "measured" | "recorded" | "unknown";
  "part": string;
  "value": string;
}

export interface CharacteristicsIn {
  "accent_colour"?: string | "" | null;
  "brand_id"?: string | null;
  "primary_colour"?: string | "" | null;
  "recorded": Record<string, string>;
}

export interface Check {
  "name": string;
  "ok": boolean;
}

export interface CheckResult {
  "id": string;
  "state": "pass" | "not_needed" | "hold" | "block";
  "text": string;
}

export interface ChunkView {
  "chars": number;
  "index": number;
  "sha256": string;
}

export interface CiAnswer {
  "category": string;
  "collected_at": string | null;
  "confidence": number;
  "event_confidence": string;
  "event_from": string | null;
  "event_to": string | null;
  "fact_id": string;
  "found_by": string[] | string | null;
  "good_until": string | null;
  "kind": string;
  "page_title": string | null;
  "places": number;
  "published_at": string | null;
  "published_confidence": string;
  "quote": string;
  "relevance": number;
  "source": string;
  "statement": string;
  "subject": string | null;
  "synthetic": boolean;
  "url": string;
  "why"?: unknown;
}

export interface CiAnswers {
  "answered": boolean;
  "at_another_time": number;
  "gap_id": string | null;
  "hold": string | null;
  "period": CiPeriod | null;
  "question": string;
  "statements": CiAnswer[];
  "why": string | null;
}

export interface CiBatch {
  "attempts": number;
  "batch_id": string;
  "counts": Record<string, number>;
  "error": string | null;
  "error_code": string | null;
  "finished_at": string | null;
  "host": string;
  "next_try_at": string | null;
  "source": string;
  "source_id": string;
  "started_at": string | null;
  "state": string;
  "step": string;
  "window_end": string;
  "window_start": string;
}

export interface CiBatches {
  "batches": CiBatch[];
  "job": CiJob;
  "total": number;
}

export interface CiChange {
  "action": string;
  "actor_id": string;
  "by_program": boolean;
  "created_at": string;
  "detail": Record<string, unknown>;
  "seq": number;
}

export interface CiCompetitor {
  "kinds": Record<string, number>;
  "latest": CiEvent[];
  "name": string;
  "note": string | null;
  "sources": CiCompetitorSource[];
  "statements": number;
  "waiting": number;
}

export interface CiCompetitorSource {
  "host": string;
  "name": string;
  "source_id": string;
  "state": string;
}

export interface CiCompetitors {
  "competitors": CiCompetitor[];
}

export interface CiContradictions {
  "more": boolean;
  "pairs": CiPair[];
}

export interface CiCoverage {
  "last_finished_at": string | null;
  "meaning": string;
  "parts": CiPart[];
  "range": CiCoverageRange;
  "read_share": number | null;
  "sources": CiCoverageSource[];
  "sources_not_listed": number;
  "totals": Record<string, number>;
}

export interface CiCoverageRange {
  "from": string;
  "moves_along": boolean;
  "part": string;
  "to": string;
}

export interface CiCoverageSource {
  "category": string;
  "competitor": string | null;
  "deleted": number;
  "failed": number;
  "failures": number;
  "first_day": string | null;
  "found": number;
  "gone": number;
  "host": string;
  "kind": string;
  "last_day": string | null;
  "last_error": string | null;
  "last_read_at": string | null;
  "listed_all": boolean | null;
  "max_pages": number;
  "name": string;
  "open_again_at": string | null;
  "outside": number;
  "read": number;
  /** null: the source's own list of pages is not complete, so there is nothing to compare with */
  "read_share": number | null;
  "robots": string | null;
  "same": number;
  "skipped": number;
  "source_id": string;
  "state": string;
  "undated": number;
}

export interface CiDecideIn {
  "decision": "approve" | "refuse";
  /** exactly the statements that were chosen; there is no 'all' */
  "fact_ids": string[];
  "note"?: string | null;
}

export interface CiDecided {
  "done": boolean;
  "fact_id": string;
  "item_id"?: string | null;
  "why"?: string | null;
}

export interface CiDecisions {
  "decided": number;
  "decision": string;
  "results": CiDecided[];
}

export interface CiEvent {
  "also_in": string[];
  "category": string;
  "confidence": number;
  "event_confidence": string;
  "event_from": string | null;
  "event_to": string | null;
  "fact_id": string;
  "figures": (Record<string, unknown>)[];
  "kind": string;
  "page_title": string | null;
  "published_at": string | null;
  "published_confidence": string;
  "quote": string;
  "source": string;
  "state": string;
  "statement": string;
  "subject": string | null;
  "synthetic": boolean;
  "url": string;
}

export interface CiFact {
  "also_in": string[];
  "category": string;
  "collected_at": string | null;
  "competitor": string | null;
  "confidence": number;
  "created_at": string;
  "decided_at": string | null;
  "decided_by": string | null;
  "decision_note": string | null;
  "discovered_at": string;
  "document_id": string;
  "document_version": number;
  "entities": (Record<string, unknown>)[];
  "event_confidence": string;
  "event_from": string | null;
  "event_to": string | null;
  "extracted_by": string;
  "fact_id": string;
  "figures": (Record<string, unknown>)[];
  "good_until": string | null;
  "held_why": string | null;
  "host": string;
  "item_id": string | null;
  "kind": "launch" | "funding" | "acquisition" | "leadership" | "partnership" | "pricing" | "regulation" | "result" | "event" | "figure" | "statement";
  "may_decide": boolean;
  "modified_at": string | null;
  "page_title": string | null;
  "proposed_by": string;
  "published_at": string | null;
  "published_confidence": string;
  "published_how": string | null;
  "quote": string;
  "quote_start": number | null;
  "relations": (Record<string, unknown>)[];
  "source": string;
  "source_id": string;
  "source_state": string;
  "stale_since": string | null;
  "stale_why": string | null;
  "state": "waiting" | "held" | "approved" | "refused" | "revoked";
  "statement": string;
  "subject": string | null;
  "synthetic": boolean;
  "topics": string[];
  "url": string;
}

export interface CiFactIn {
  "event_from"?: string | null;
  "event_to"?: string | null;
  "kind": "launch" | "funding" | "acquisition" | "leadership" | "partnership" | "pricing" | "regulation" | "result" | "event" | "figure" | "statement";
  /** copied from the page, letter by letter */
  "quote": string;
  "statement": string;
  "subject"?: string | null;
}

export interface CiFactState {
  "fact_id": string;
  "pieces_held"?: number;
  "state": string;
}

export interface CiFacts {
  "counts": Record<string, number>;
  "facts": CiFact[];
  "may_change": boolean;
  "total": number;
}

export interface CiGap {
  "closed_by": string | null;
  "created_at": string;
  "created_by": string;
  "gap_id": string;
  "question": string;
  "state": string;
  "times": number;
  "updated_at": string;
  "why": string;
}

export interface CiGapState {
  "gap_id": string;
  "state": string;
}

export interface CiGaps {
  "gaps": CiGap[];
  "may_ask": boolean;
  "may_change": boolean;
}

export interface CiHistory {
  "changes": CiChange[];
  "total": number;
}

export interface CiIdea {
  "key": string;
  "kind": "new" | "season" | "story" | "topic";
  /** null: nobody proposed, refused or planned this subject yet */
  "known": "in_the_queue" | "refused" | "planned" | null;
  "reason": string;
  "statements": CiIdeaFact[];
  "subject": string;
  "use_by": string | null;
}

export interface CiIdeaFact {
  "event_from": string | null;
  "fact_id": string;
  "item_id": string;
  "source": string;
  "statement": string;
  "url": string;
}

export interface CiIdeas {
  "audience": string[];
  "closed_because": string | null;
  "ideas": CiIdea[];
  "may_change": boolean;
}

export interface CiIdeasIn {
  "keys": string[];
}

export interface CiIdeasTaken {
  "added": CiTopicAdded[];
  "refused": CiTopicRefused[];
}

export interface CiJob {
  "changed_by": string | null;
  "created_at": string;
  "created_by": string;
  "duplicate"?: boolean;
  "finished_at": string | null;
  "job_id": string;
  "kind": string;
  "max_pages": number;
  "pages_used": number;
  "parts": Record<string, number>;
  "parts_total": number;
  "profile_version": number;
  "reason": string | null;
  "started_how": string;
  "state": "running" | "paused" | "budget" | "done" | "failed" | "cancelled";
  "updated_at": string;
  "window_end": string;
  "window_start": string;
}

export interface CiJobChange {
  "action": "pause" | "go_on" | "cancel";
  "reason": string;
}

export interface CiJobIn {
  "date_from"?: string | null;
  "date_to"?: string | null;
  "kind": "history" | "refresh" | "discovery" | "reread";
  "max_pages"?: number | null;
  /** empty: every approved source */
  "source_ids"?: string[];
}

export interface CiJobs {
  "jobs": CiJob[];
  "may_change": boolean;
}

export interface CiMissing {
  "categories_without_source": string[];
  "competitors": string[];
  "pages_without_a_day": number;
  "parts_not_read": CiPart[];
  "parts_without_page": CiPart[];
  "people": string[];
  "products": string[];
  "questions_open": number;
  "regulators": string[];
  "topics": string[];
}

export interface CiModel {
  /** measured from the paid orders of this company; null: none yet, so no estimate is given */
  "average_page_microcredits": number | null;
  "closed_because": string | null;
  "may_change": boolean;
  "month_microcredits": number;
  "orders": CiModelOrder[];
  "readable_pages": number;
  /** true: this installation is no server; a stand-in answers and nothing is paid */
  "simulated": boolean;
  "used_microcredits": number;
}

export interface CiModelIn {
  /** the code of the person's second step, where the money rules ask for it */
  "code"?: string | null;
  "document_ids": string[];
  "max_microcredits"?: number;
}

export interface CiModelOrder {
  "created_at": string;
  "duplicate"?: boolean;
  "finished_at": string | null;
  "max_microcredits": number;
  "order_id": string;
  "ordered_by": string;
  "pages": number;
  "pages_done": number;
  "real": boolean;
  "spent_microcredits": number;
  "state": string;
  "statements": number;
  "why": string | null;
}

export interface CiPage {
  "bytes": number | null;
  "category": string;
  "checked_at": string | null;
  "collected_at": string | null;
  "competitor": string | null;
  "discovered_at": string;
  "document_id": string;
  "flags": string[] | null;
  "language": string | null;
  "media": string | null;
  "modified_at": string | null;
  /** null: nobody knows; it is never guessed from the day it was found */
  "published_at": string | null;
  "published_confidence": string;
  "published_how": string | null;
  "same_as": string | null;
  "source": string;
  "source_id": string;
  "state": "found" | "read" | "outside" | "skipped" | "gone" | "failed" | "deleted";
  "state_why": string | null;
  "statements": number;
  "synthetic": boolean | null;
  "title": string | null;
  "truncated": boolean | null;
  "url": string;
  "version": number;
}

export interface CiPageOne {
  "bytes": number | null;
  "category": string;
  "checked_at": string | null;
  "collected_at": string | null;
  "competitor": string | null;
  "discovered_at": string;
  "document_id": string;
  "flags": string[] | null;
  "language": string | null;
  "media": string | null;
  "modified_at": string | null;
  /** null: nobody knows; it is never guessed from the day it was found */
  "published_at": string | null;
  "published_confidence": string;
  "published_how": string | null;
  "same_as": string | null;
  "source": string;
  "source_id": string;
  "state": "found" | "read" | "outside" | "skipped" | "gone" | "failed" | "deleted";
  "state_why": string | null;
  "statements": number;
  "synthetic": boolean | null;
  "title": string | null;
  "truncated": boolean | null;
  "url": string;
  "version": number;
  "versions": CiPageVersion[];
}

export interface CiPageVersion {
  "bytes": number | null;
  "collected_at": string;
  /** true: only the beginning is sent to the page */
  "cut_off": boolean;
  "flags": string[];
  "language": string | null;
  "media": string | null;
  "reader": string | null;
  "synthetic": boolean;
  "text": string;
  "text_sha256": string;
  "truncated": boolean;
  "version": number;
}

export interface CiPages {
  "counts": Record<string, number>;
  "may_change": boolean;
  "pages": CiPage[];
  "total": number;
}

export interface CiPair {
  "one": CiEvent;
  "other": CiEvent;
  "why": string;
}

export interface CiPart {
  "from": string;
  "note": string | null;
  "pages_read": number;
  "statements": number;
  "to": string;
  "work": "not_started" | "open" | "done" | "failed";
}

export interface CiPeriod {
  "from": string;
  "to": string;
}

export interface CiProfile {
  "brand_id": string;
  "created_at": string;
  "created_by": string;
  "frequency": "manual" | "six_hours" | "daily" | "weekly" | "monthly";
  "history_from": string;
  "history_to": string | null;
  "last_refresh_at": string | null;
  "next_refresh_at": string | null;
  "part": "month" | "quarter" | "year";
  "profile_id": string;
  "range": CiRange;
  "settings": CiProfileIn;
  "status": "active" | "paused" | "archived";
  "tenant_id": string;
  "updated_at": string;
  "version": number;
  "version_at": string;
  "version_by": string;
}

export interface CiProfileIn {
  "audience"?: string[];
  "categories"?: ("company" | "competitor" | "partner" | "regulator" | "industry" | "news" | "social")[];
  "competitors"?: string[];
  "depth"?: number;
  "description"?: string | null;
  "domains"?: string[];
  "frequency"?: "manual" | "six_hours" | "daily" | "weekly" | "monthly";
  "fresh_days"?: number;
  "history_from": string;
  "history_to"?: string | null;
  "industry"?: string | null;
  "keep_text_days"?: number;
  "languages"?: string[];
  "leave_out"?: string[];
  "leave_out_domains"?: string[];
  "money_month_microcredits"?: number;
  "names"?: string[];
  "node_id"?: string | null;
  "pages_history"?: number;
  "pages_month"?: number;
  "pages_per_source"?: number;
  "part"?: "month" | "quarter" | "year";
  "people"?: string[];
  "products"?: string[];
  "regions"?: string[];
  "regulators"?: string[];
  "sub_industries"?: string[];
  "topics"?: string[];
  "undated"?: "keep" | "leave_out";
  "uses"?: ("find_sources" | "read_history" | "look_again" | "model_reading" | "suggest_topics")[];
  "website"?: string | null;
}

export interface CiProfileRead {
  "may_change": boolean;
  /** null: nobody wrote down yet what this company wants to know */
  "profile": CiProfile | null;
  "versions": CiProfileVersion[];
}

export interface CiProfileSave {
  /** refused when somebody else changed the profile in between */
  "expected_version"?: number | null;
  "settings": CiProfileIn;
}

export interface CiProfileSaved {
  "changed"?: string[];
  "profile": CiProfile;
}

export interface CiProfileVersion {
  "changed": string[];
  "created_at": string;
  "created_by": string;
  "history_from": string;
  "history_to": string | null;
  "version": number;
}

export interface CiProposed {
  /** new candidates; empty: the addresses of the profile are in the list already */
  "source_ids": string[];
}

export interface CiQuestion {
  "keep_gap"?: boolean;
  "question": string;
}

export interface CiRange {
  "from": string;
  /** true: no last day was given, so the range grows every day */
  "moves_along": boolean;
  "parts": number;
  "to": string;
}

export interface CiReason {
  "reason": string;
}

export interface CiRemoved {
  "document_id": string;
  "pieces_held": number;
  "state": string;
  "statements": number;
}

export interface CiSearch {
  "connected": boolean;
  "why": string | null;
}

export interface CiSeason {
  "fact_ids": string[];
  "kind": string;
  "month": number;
  "statements": number;
  "subjects": string[];
  "years": number[];
}

export interface CiSeasons {
  "meaning": string;
  "repeats": CiSeason[];
  "years_seen": number[];
}

export interface CiSource {
  "category": "company" | "competitor" | "partner" | "regulator" | "industry" | "news" | "social";
  "competitor": string | null;
  "decided_at": string | null;
  "decided_by": string | null;
  "decision_note": string | null;
  "evidence": string;
  "failures": number;
  "found_at_url": string | null;
  "found_by": string;
  "full_text": boolean;
  "host": string;
  "kind": string;
  "knowledge_source_id": string | null;
  "last_error": string | null;
  "last_read_at": string | null;
  "listed_all": boolean;
  "max_pages": number;
  "min_delay_ms": number;
  "name": string;
  "open_again_at": string | null;
  "proposed_at": string;
  "proposed_by": string;
  /** 0 to 100, by fixed rules; relevance_why names them */
  "relevance": number;
  "relevance_why": string[];
  "robots": string | null;
  "source_id": string;
  "state": "candidate" | "approved" | "refused" | "paused" | "revoked";
  "synthetic": boolean;
  "terms_url": string | null;
  "url": string;
}

export interface CiSourceAi {
  "answer": "allowed" | "refused";
  /** what the answer rests on: a contract, the terms, the word of the owner */
  "note": string;
}

export interface CiSourceChange {
  "action": "pause" | "go_on" | "revoke";
  "reason": string;
}

export interface CiSourceDecision {
  /** may AI read what comes from here; null: undecided, so it may not */
  "ai_use"?: "allowed" | "refused" | null;
  "ai_use_note"?: string | null;
  "decision": "approve" | "refuse";
  "full_text"?: boolean | null;
  "max_pages"?: number | null;
  "min_delay_ms"?: number | null;
  "note"?: string | null;
  "permission_basis"?: string | null;
  "terms_read"?: boolean;
  "terms_url"?: string | null;
}

export interface CiSourceIn {
  "category"?: "company" | "competitor" | "partner" | "regulator" | "industry" | "news" | "social" | null;
  "competitor"?: string | null;
  "full_text"?: boolean;
  "kind": "website" | "feed" | "document" | "api" | "youtube_channel";
  "name"?: string | null;
  "terms_url"?: string | null;
  "url": string;
  "why"?: string | null;
}

export interface CiSourceRow {
  "ai_use": string | null;
  "category": "company" | "competitor" | "partner" | "regulator" | "industry" | "news" | "social";
  "competitor": string | null;
  "decided_at": string | null;
  "decided_by": string | null;
  "decision_note": string | null;
  "evidence": string;
  "failures": number;
  "found_at_url": string | null;
  "found_by": string;
  "full_text": boolean;
  "host": string;
  "kind": string;
  "knowledge_source_id": string | null;
  "last_error": string | null;
  "last_read_at": string | null;
  "library_status": string | null;
  "listed_all": boolean;
  "max_pages": number;
  "may_decide": boolean;
  "min_delay_ms": number;
  "name": string;
  "open_again_at": string | null;
  "pages_found": number;
  "pages_read": number;
  "permission_basis": string | null;
  "proposed_at": string;
  "proposed_by": string;
  /** 0 to 100, by fixed rules; relevance_why names them */
  "relevance": number;
  "relevance_why": string[];
  "robots": string | null;
  "source_id": string;
  "state": "candidate" | "approved" | "refused" | "paused" | "revoked";
  "synthetic": boolean;
  "terms_url": string | null;
  "url": string;
}

export interface CiSources {
  "counts": Record<string, number>;
  "may_change": boolean;
  "search": CiSearch;
  "sources": CiSourceRow[];
  /** with the chosen filters, on all pages of the list */
  "total": number;
}

export interface CiStatus {
  /** what the company does, in the words of the profile */
  "about": string | null;
  /** false: the research worker is not switched on at this installation, so nothing is read */
  "collecting": boolean;
  "last_look_at": string | null;
  "last_read_at": string | null;
  "next_look_at": string | null;
  "out_of_date": number;
  "pages_failed": number;
  "pages_month": number | null;
  "pages_open": number;
  "pages_read": number;
  "pages_this_month": number;
  "profile": boolean;
  "profile_status": string | null;
  "questions_open": number;
  "search": CiSearch;
  "sources": Record<string, number>;
  "sources_waiting": number;
  "statements": Record<string, number>;
  "way_out": CiWayOut;
  "work_open": number;
}

export interface CiStatusIn {
  "reason": string;
  "status": "active" | "paused" | "archived";
}

export interface CiTimeline {
  "events": CiEvent[];
  "more": boolean;
  "without_a_day": CiEvent[];
}

export interface CiTopicAdded {
  "subject": string;
  "topic_id": string;
}

export interface CiTopicCount {
  "statements": number;
  "topic": string;
  "without_a_day": number;
  "years": CiTopicYear[];
}

export interface CiTopicCounts {
  "meaning": string;
  "topics": CiTopicCount[];
}

export interface CiTopicRefused {
  "code": string;
  "subject": string;
  "why": string;
}

export interface CiTopicYear {
  "statements": number;
  "year": number;
}

export interface CiWayOut {
  "open": boolean;
  "why": string | null;
}

export interface ClaimCalculationIn {
  "expression": string;
  "result": number | string;
}

export interface ClaimCalculationOut {
  "expression": string;
  "result": string;
}

export interface ClaimDecisionIn {
  "brand_id": string;
  "checked"?: ("sources_opened" | "words_support_it" | "figures_correct")[];
  "decision": "supported" | "expert_confirmed" | "rejected" | "challenged" | "upheld" | "withdrawn";
  "note": string;
}

export interface ClaimDecisionOut {
  "actor_id": string;
  "checked": string[];
  "decided_at": string;
  "decision": "supported" | "expert_confirmed" | "rejected" | "challenged" | "upheld" | "withdrawn";
  "note": string;
}

export interface ClaimIn {
  "brand_id": string;
  "calculation"?: ClaimCalculationIn | null;
  "expires_at"?: UtcTimestamp | null;
  "jurisdiction"?: string | null;
  "kind": "fact" | "number" | "regulated";
  "sources": ClaimSourceIn[];
  "statement": string;
  "topic"?: string | null;
}

export interface ClaimList {
  "brand_id": string;
  "items": ClaimOut[];
}

export interface ClaimOut {
  "brand_id": string;
  "calculation"?: ClaimCalculationOut | null;
  "chunk_id": string;
  "claim_id": string;
  "decisions": ClaimDecisionOut[];
  "expires_at"?: string | null;
  "jurisdiction"?: string | null;
  "kind": "fact" | "number" | "regulated";
  /** what the person asking may do with it now */
  "options": ("supported" | "expert_confirmed" | "rejected" | "challenged" | "upheld" | "withdrawn")[];
  "sources": ClaimSourceOut[];
  "state": "waiting_for_review" | "waiting_for_second_review" | "in_use" | "challenged" | "expired" | "rejected" | "withdrawn";
  "statement": string;
  "submitted_at": string;
  "submitted_by": string;
  "topic"?: string | null;
  /** runs that were given or cited it */
  "used_by": number;
  /** runs that wait because of it */
  "waiting": number;
}

export interface ClaimPathView {
  "brand_id": string;
  "claims": PathClaimUse[];
  "content_id": string;
  "follow_ups": PathFollowUp[];
  "missing": PathMissing[];
  "other_knowledge": PathKnowledge[];
  "publications": PathPublication[];
  "versions": PathVersion[];
}

export interface ClaimSourceIn {
  "published_on"?: string | null;
  /** the words of the source that support the statement */
  "quote": string;
  "title": string;
  "url"?: string | null;
}

export interface ClaimSourceOut {
  "published_on"?: string | null;
  "quote": string;
  "title": string;
  "url"?: string | null;
}

export interface ClassSum {
  "inr_micropaisa": number;
  "orders": number;
  "usd_micro": number;
  /** orders of this class without an amount in rupees */
  "without_inr": number;
}

export interface ClearanceItem {
  "asset_sha256": string;
  "role"?: "music" | "sfx" | "voice" | "ambience";
  "title"?: string;
}

export interface ClientAnalytics {
  "brands": BrandAnalytics[];
  "month": string;
  "totals": AnalyticsFigures;
}

export interface ClientCommercial {
  "available_microcredits": number | null;
  "client_status": string;
  "draft_documents": number;
  "held_microcredits": number | null;
  "name": string;
  "period_end": string | null;
  "plan_name": string | null;
  "state": "draft" | "trial" | "active" | "grace" | "suspended" | "expired" | null;
  "tenant_id": string;
  "unpaid_documents": number;
  "used_this_period_microcredits": number | null;
  "works": boolean;
}

export interface ClientContentRequest {
  "automation_run_id": string | null;
  "brand_id": string;
  "brand_name": string | null;
  "can_accept": boolean;
  "can_cancel": boolean;
  "can_decline": boolean;
  "client_name": string | null;
  "content_id": string | null;
  "content_status": string | null;
  "content_status_label": string | null;
  "content_status_reason": string | null;
  "created_at": string;
  "decided_at": string | null;
  "decided_by": string | null;
  "decision_note": string | null;
  "details": string | null;
  "format": "whatsapp" | "shorts" | "longform" | "static" | "carousel";
  "format_label": string;
  "from_signal": RequestSignal | null;
  "language": string | null;
  "request_id": string;
  "requested_by": string;
  "starting": boolean;
  "state": "SUBMITTED" | "ACCEPTED" | "DECLINED" | "CANCELLED";
  "tenant_id": string;
  "topic": string;
  "updated_at": string;
  "wanted_by": string | null;
}

export interface ClientContentRequestAccept {
  "automation_id"?: string | null;
  "paid"?: ContentPaidVersion | null;
}

export interface ClientContentRequestDecline {
  "reason": string;
}

export interface ClientContentRequestIn {
  "brand_id"?: string | null;
  "details"?: string | null;
  "format": "whatsapp" | "shorts" | "longform" | "static" | "carousel";
  "language"?: string | null;
  "topic": string;
  "wanted_by"?: string | null;
}

export interface ClientContentRequestList {
  "can_accept_with_automation": boolean;
  "can_submit": boolean;
  "items": ClientContentRequest[];
  "limit": number;
  "offset": number;
  "state_counts": ClientContentRequestStateCount[];
  "total": number;
}

export interface ClientContentRequestStateCount {
  "count": number;
  "state": "SUBMITTED" | "ACCEPTED" | "DECLINED" | "CANCELLED";
}

export interface ClientCounts {
  "accounts": number;
  "automations": number;
  "brands": number;
  "connected_accounts": number;
  "failed_runs": number;
  "members": number;
  "pending_approvals": number;
  "running_runs": number;
}

export interface ClientCreate {
  "brands"?: BrandIn[];
  "credit_allocation_microcredits"?: number;
  "display_name": string;
  "max_accounts"?: number | null;
  "max_automations"?: number | null;
  "max_brands"?: number | null;
  "max_concurrent_runs"?: number | null;
  "plan_id"?: string | null;
  "reason"?: string | null;
  "settings"?: Record<string, unknown>;
  "spend_limit_microcredits"?: number;
  "tenant_id": string;
}

export interface ClientData {
  "client_status": string;
  "holds": LegalHold[];
  "name": string;
  "on_hold": boolean;
  "requests": PrivacyRequest[];
  "tenant_id": string;
}

export interface ClientIntelItem {
  "collected_at"?: string | null;
  "content": string;
  "created_at"?: string | null;
  "created_by": string;
  "expires_at"?: string | null;
  "item_id": string;
  "node_id"?: string | null;
  "node_path"?: string | null;
  "origin": string;
  "permission_basis": string;
  "published_at"?: string | null;
  "review_state": string;
  "reviewed_at"?: string | null;
  "revoke_reason"?: string | null;
  "revoked_at"?: string | null;
  "revoked_by"?: string | null;
  "source_label": string;
  "status": string;
  "synthetic": boolean;
  "title": string;
}

export interface ClientIntelItemIn {
  "ai_use"?: "allowed" | "refused" | null;
  "ai_use_note"?: string | null;
  "content": string;
  "expires_at"?: string | null;
  "external_ref"?: string | null;
  "node_id"?: string | null;
  "permission_basis"?: "own_property" | "public_api_terms" | "licensed" | "client_supplied" | "open_license";
  "published_at"?: string | null;
  "source_label"?: string | null;
  "synthetic"?: boolean;
  "title": string;
}

export interface ClientIntelList {
  "brand_id"?: string | null;
  "items": ClientIntelItem[];
  "tenant_id": string;
  "visibility": string;
}

export interface ClientLaunch {
  "brands": LaunchBrand[];
  "client_name": string;
  "client_status": string;
  "max_brands": number | null;
  "may_edit": boolean;
  "properties": LaunchProperty[];
  "tenant_id": string;
}

export interface ClientLimits {
  "credit_allocation_microcredits"?: number | null;
  "expected_version": number;
  "max_accounts"?: number | null;
  "max_automations"?: number | null;
  "max_brands"?: number | null;
  "max_concurrent_runs"?: number | null;
  "overrides"?: Record<string, unknown> | null;
  "spend_limit_microcredits"?: number | null;
}

export interface ClientList {
  "items": ClientSummary[];
  "limit": number;
  "offset": number;
  "total": number;
}

export interface ClientMessageAddress {
  "address": string;
  "asked_at": string;
  "asked_by": string;
  "brand_id": string | null;
  "brand_name": string | null;
  "client_name": string;
  "decided_at": string | null;
  "decided_person": string | null;
  "decided_reason": string | null;
  /** given up in the last 30 days */
  "given_up": number;
  "last_sent_at": string | null;
  "name": string;
  "next_at": string | null;
  "problem": string | null;
  /** received in the last 30 days */
  "sent": number;
  "state": "asked" | "allowed" | "refused" | "stopped";
  "stopped_at": string | null;
  "target_id": string;
  "tenant_id": string;
  /** of the message that waits now */
  "tries": number;
}

export interface ClientMessageAddresses {
  "items": ClientMessageAddress[];
  "on": boolean;
}

export interface ClientName {
  "name": string;
  "tenant_id": string;
}

export interface ClientOut {
  "brands": BrandOut[];
  "display_name": string | null;
  "entitlements": EntitlementsOut | null;
  "name": string;
  "paid_execution_enabled": false;
  "plan_id": string | null;
  "publishing_enabled": false;
  "settings": Record<string, unknown>;
  "status": string;
  "status_reason": string | null;
  "tenant_id": string;
  "version": number;
}

export interface ClientPaidRun {
  "brand_id": string;
  "created_at": UtcTimestamp;
  "ended_at": UtcTimestamp | null;
  "execution_id": string;
  "max_microcredits": number;
  "origin": "PERSON" | "AUTOMATION";
  "reserved_microcredits": number;
  /** the person who answers for the orders of this run */
  "started_by": string;
  "topic": string | null;
}

export interface ClientRef {
  "name": string;
  "tenant_id": string;
}

export interface ClientResources {
  /** brands with a step in this period */
  "brands": number;
  /** time the processor worked on the measured steps */
  "cpu_ms": number | null;
  "measured": number;
  /** the most the whole worker held when a measured step ended; an upper limit, not a share */
  "memory_mb": number | null;
  /** the most one step used */
  "most_cpu_ms": number | null;
  "not_measured": number;
  "steps": number;
}

export interface ClientSelection {
  "accept_blocked": string | null;
  "brands": number | null;
  "checksum": string;
  /** as calculated when the file was read in; null: a draft of an earlier version */
  "costs": SelectionCosts | null;
  /** with the prices of this moment, while it is a draft */
  "costs_now": SelectionCostsNow | null;
  /** what was different from the file, in plain words */
  "difference": string[];
  "imported_at": string;
  "imported_by": string;
  "made_at": string;
  "review_blocked": string | null;
  "review_note": string | null;
  "reviewed_at": string | null;
  "reviewed_by": string | null;
  "selection_id": string;
  "state": "draft" | "accepted" | "rejected";
  "title": string;
  "wishes": SelectionPiece[];
}

export interface ClientSelectionDecisionIn {
  "accept": boolean;
  "note": string;
  /** the costs of today on the page; needed to accept */
  "seen_total_paisa"?: number | null;
}

export interface ClientSelectionFile {
  "costs": SelectionCosts;
  "filename": string;
  "text": string;
}

export interface ClientSelectionIn {
  /** the whole file; a file of more than 100 kilobytes is refused */
  "text": string;
}

export interface ClientSelectionView {
  "can_change": boolean;
  "items": ClientSelection[];
  "offer": SelectionOffer;
  "why_not": string | null;
}

export interface ClientSpendingOut {
  "automations": SpendingAutomation[];
  "budgets": SpendingApproval[];
  "closed_because": SpendingMissing | null;
  "code_needed": boolean;
  /** where the person gets the code */
  "command": string | null;
  /** instead of every amount, for somebody who approves no spending */
  "in_force"?: SpendingInForce | null;
  "may_approve": boolean;
  /** real content for clients is switched on here */
  "open": boolean;
  "owner_limits": OwnerLimits | null;
  "runs": ClientPaidRun[];
  "standing": SpendingApproval[];
  "tenant_id": string;
}

export interface ClientSummary {
  "counts": ClientCounts;
  "created_at": string;
  "display_name": string | null;
  "name": string;
  "plan_id": string | null;
  "status": string;
  "status_reason": string | null;
  "tenant_id": string;
  "updated_at": string;
  "version": number;
}

export interface ClientTaxonomy {
  "authorizations": TaxonomyAuthorizationCell[];
  "label": string;
  "nodes": AuthorizedNode[];
  "tenant_id": string;
}

export interface ClientTransition {
  "expected_version": number;
  "reason": string;
  "status": "active" | "suspended" | "archived";
}

export interface ClientUpdate {
  "display_name"?: string | null;
  "expected_version": number;
  "plan_id"?: string | null;
  "settings"?: Record<string, unknown> | null;
}

export interface ClientsCommercial {
  "items": ClientCommercial[];
}

export interface ClientsData {
  "items": ClientData[];
  "not_reached": string[];
  "rules": PrivacyRule[];
  "waiting_days": number[];
}

export interface CloneIn {
  "name": string;
}

export interface CockpitActionIn {
  "action_id": string;
  "target_brand_id": string;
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

export interface CockpitMetric {
  "metric_id": string;
  "observed_status": "GREEN" | "AMBER" | "RED" | "UNKNOWN";
  "value": number | null;
  "visibility": "public" | "private";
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

export interface CockpitSilentTraceOut {
  "execution_id": string;
  "label": string;
  "last_seen_at": string;
  "last_status": string;
  "silent_for_s": number;
  "workflow_id": string | null;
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
  "silent_traces"?: CockpitSilentTraceOut[];
  "sources": CockpitSourceOut[];
  "stale_after_s": number;
  "stream_sha256": string;
  "stream_status": "VERIFIED" | "STALE" | "EMPTY" | "DISCONNECTED" | "NOT_PERMITTED";
  "synthetic"?: true;
}

export interface CodecProfile {
  "audio_codec": string;
  "audio_encoder": string;
  "container": "mp4" | "webm";
  "encoder_licences": string[];
  "licence_decision"?: "PENDING_OWNER";
  "mime_type": string;
  "patent_notes": string[];
  "profile_id": "h264_aac_mp4" | "vp9_opus_webm" | "av1_opus_webm";
  "sources": string[];
  "video_codec": string;
  "video_encoder": string | null;
}

export interface CollectRequest {
  "days"?: number | null;
  "entries"?: ManualEntry[];
  "mode"?: "incremental" | "backfill" | "manual";
}

export interface CollectionRun {
  "actor_id": string | null;
  "collection_id": string;
  "collector": string | null;
  "completed_at": UtcTimestamp | null;
  "created_at": UtcTimestamp;
  "cursor_after": Record<string, unknown> | null;
  "cursor_before": Record<string, unknown> | null;
  "detail": Record<string, unknown>;
  "duplicate"?: boolean;
  "duplicate_count": number;
  "error_code": string | null;
  "error_detail": string | null;
  "idempotency_key": string | null;
  "items_collected": number | null;
  "items_processed": number | null;
  "mode": string | null;
  "new_count": number;
  "quarantined_count": number;
  "rejected_count": number;
  "source_id": string | null;
  "started_at": UtcTimestamp | null;
  "status": string;
  "synthetic": boolean;
  "temporal_workflow_id": string | null;
  "trigger": string | null;
  "window_end": UtcTimestamp | null;
  "window_start": UtcTimestamp | null;
}

export interface CommandOverviewOut {
  "brands": BrandNow[];
  "brands_total": number;
  "bucket": "hour" | "day";
  "buckets": string[];
  "channels": ChannelNow[];
  "clients": number;
  "days": number;
  "deciding": Deciding;
  "decisions": WaitingDecision[];
  "decisions_total": number;
  "from": string;
  "health": HealthFigure;
  "made": MadeFigure;
  "now": RightNow;
  "oldest_waiting_at": string | null;
  "reach": ReachFigure;
  "to": string;
  "truncated": boolean;
}

export interface CommercialGate {
  "evidence_synthetic": boolean;
  "gate_id": string;
  "status": "VERIFIED" | "PENDING" | "HELD" | "FAILED";
}

export interface CompetitorAddresses {
  "instagram"?: string | null;
  "telegram"?: string | null;
  "website"?: string | null;
  "whatsapp"?: string | null;
  "youtube"?: string | null;
}

export interface CompetitorAnalysis {
  "by_type": TypeCount[];
  "by_week": WeekCount[];
  "cadence": Cadence | null;
  "competitor_id": string;
  "cta_kinds": KindCount[];
  "formats": FormatCount[];
  "hook_patterns": PatternCount[];
  "item_count": number;
  "latest_items": LatestItem[];
  "name": string;
  "sources": SourceFreshnessRef[];
  "status": "ok" | "no_data";
  "synthetic": boolean;
  "top_topics": TopicCount[];
  "usage": string;
  "window_days": number;
}

export interface CompetitorBook {
  "aspects": Record<string, string>;
  "brand_id": string;
  "competitors": Rival[];
  "may_change": boolean;
  "notes": RivalNote[];
  "study": RivalStudy;
}

export interface CompetitorCreate {
  "category"?: string;
  "description"?: string;
  "display_name"?: string | null;
  "name": string;
  "tags"?: string[];
  "website_url"?: string | null;
}

export interface CompetitorOut {
  "brand_id": string;
  "category"?: string | null;
  "competitor_id": string;
  "created_at": UtcTimestamp;
  "description"?: string | null;
  "display_name"?: string | null;
  "name": string;
  "source_count"?: number;
  "status": string;
  "tags"?: string[] | null;
  "tenant_id": string;
  "updated_at": UtcTimestamp;
  "website_url"?: string | null;
}

export interface CompetitorUpdate {
  "category"?: string | null;
  "description"?: string | null;
  "display_name"?: string | null;
  "status"?: "active" | "archived" | "monitoring" | null;
  "tags"?: string[] | null;
  "website_url"?: string | null;
}

export interface ComplianceNotices {
  "brand_id": string | null;
  "categories": NoticeCategory[];
  /** what a notice can be written in */
  "languages": NoticeLanguage[];
  "longest": number;
  "max_days": number;
  "missing": number;
  "tenant_id": string | null;
}

export interface ComposeIn {
  "brand_id": string;
  "k"?: number;
  "levels"?: ("shared" | "client" | "brand")[];
  "query": string;
  "tenant_id"?: string | null;
}

export interface ComposeOut {
  "brand_id": string;
  "candidates": Record<string, number | null>;
  "composer_version": string;
  "embedding_space": string;
  "grants": (Record<string, unknown>)[];
  "items": ComposedItem[];
  "label": string;
  "levels": string[];
  "niches": (Record<string, unknown>)[];
  "quarantined": string[];
  "query_sha256": string;
  "search": SearchStateOut;
  "synthetic_embeddings": boolean;
  "tenant_id": string;
  "weights": Record<string, number>;
  "weights_source": string;
}

export interface ComposedItem {
  "brand_only"?: boolean;
  "claim_support": boolean;
  "content": string;
  "distance"?: number | null;
  "entry_id"?: string | null;
  "found_by"?: string[];
  "item_id": string;
  "item_ref": string;
  "level": string;
  "meaning"?: boolean;
  "provenance": ComposedProvenance;
  "relevance": number;
  "score": number;
  "synthetic": boolean;
  "title"?: string | null;
  "trust"?: string;
  "usage": string;
  "version"?: number | null;
}

export interface ComposedProvenance {
  "access_basis": string;
  "collected_at"?: string | null;
  "expires_at"?: string | null;
  "freshness": string;
  "level": string;
  "node_id"?: string | null;
  "node_path"?: string | null;
  "permission_basis"?: string | null;
  "published_at"?: string | null;
  "review_state"?: string | null;
  "source_kind"?: string | null;
  "source_label"?: string | null;
  "synthetic": boolean;
}

export interface CompositionBody {
  "brand_id"?: string | null;
  "pacing_rules"?: PacingRules;
  "storyboard": Storyboard;
}

export interface CompositionResponse {
  "manifest": Record<string, unknown>;
  "pacing": Record<string, unknown>;
  "preview_svg": string;
  "rendered": Record<string, boolean>;
  "synthetic": true;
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

export interface ConnectorEntry {
  "decided_at": string | null;
  "decided_by": string | null;
  "decided_person": string | null;
  "decided_reason": string | null;
  /** null: it waits for the second person */
  "decision": "APPROVED" | "REFUSED" | null;
  "may": ("read" | "send")[];
  "person_name": string;
  "record_id": string;
  "recorded_at": string;
  "recorded_by": string;
  "stopped_at": string | null;
  "stopped_person": string | null;
  "stopped_reason": string | null;
  /** what the terms allow and forbid, in the words of the person who read them */
  "terms": string;
  "terms_read_on": string;
  "terms_url": string;
  /** the last day the connector may run */
  "until": string;
  /** which data, and for what */
  "what": string;
}

export interface ConnectorRecordIn {
  "may": ("read" | "send")[];
  "person_name": string;
  "terms": string;
  "terms_read_on": string;
  "terms_url": string;
  "until": string;
  "what": string;
}

export interface ConnectorReviewIn {
  "approve": boolean;
  "person_name": string;
  "reason": string;
  "record_id": string;
}

export interface ConnectorState {
  "about": string;
  "connector_id": string;
  "counts": ConnectorEntry | null;
  /** what its code can do at all; a record never allows more */
  "does": ("read" | "send")[];
  "history": ConnectorEntry[];
  "label": string;
  /** only approved and ends_soon let it run */
  "state": "none" | "waiting" | "refused" | "approved" | "ends_soon" | "ended" | "stopped";
  "waits": ConnectorEntry | null;
  "you_may_decide": boolean;
}

export interface ConnectorStateList {
  "items": ConnectorState[];
}

export interface ConnectorStopIn {
  "person_name": string;
  "reason": string;
}

export interface ConsentEntry {
  "allowed_uses": string[];
  "avatar_id": string;
  "covers_brand": boolean;
  "expires_on": string;
  "in_force": boolean;
  "subject": string;
  "voice_ids": string[];
}

export interface ContainmentActionOut {
  "action": string;
  "applied"?: false;
  "irreversible": boolean;
  "requires_human": boolean;
  "status": string;
  "target": string;
}

export interface ContentAbout {
  "category": ContentCategory[] | null;
  "generation": "real" | "simulated" | "mixed" | null;
  "internal": ContentInternal | null;
  "rights": ContentRights | null;
}

export interface ContentActionOut {
  "action": "approve" | "reject" | "request_revision" | "regenerate" | "archive" | "restore";
  "approval_decision": string | null;
  "content_id": string;
  "item": ContentItemDetail;
  "new_version": number | null;
  "outcome": string;
  "production_run_id": string | null;
}

export interface ContentActionState {
  "allowed": boolean;
  "reason": string | null;
}

export interface ContentActions {
  "approve": ContentActionState;
  "archive"?: ContentActionState | null;
  "asset_hash": string | null;
  "cancel_schedule"?: ContentScheduleAction | null;
  "content_version": number | null;
  "expected_version": number;
  "needs_purpose"?: boolean;
  "regenerate": ContentActionState;
  "reject": ContentActionState;
  "request_revision": ContentActionState;
  "restore"?: ContentActionState | null;
  "resume": ContentRunAction;
  "retry_automation": ContentRunAction;
  /** why the person who asks cannot approve for a publication; a rehearsal and a refusal can still be possible */
  "why_not_publish": "ROLE" | "OTHER_PROPERTY" | "OWN_WORK" | "TAKEN_OVER" | "SIGNED" | "CLOSED" | "NO_ACCOUNT" | null;
}

export interface ContentAgent {
  "capability"?: string | null;
  "capability_id": string | null;
  "role"?: string | null;
  "role_id": string | null;
  "status": string | null;
}

export interface ContentApproval {
  "approval_id": string;
  "approver_id": string | null;
  "approver_kind": string | null;
  "asset_hash": string;
  "content_version": number;
  "decision": string;
  "expires_at": string | null;
  "note": string | null;
  "requested_at": string | null;
  "revoked_reason": string | null;
  "rule": string;
  "signoffs": ContentSignoff[];
}

export interface ContentArchiveIn {
  "expected_version": number;
  "reason"?: string | null;
}

export interface ContentAsset {
  "duration_ms": number | null;
  "height": number | null;
  "kind": "image" | "video" | "audio" | "subtitle" | "manifest" | "document";
  "media_status"?: MediaStatus | null;
  "mime_type": string | null;
  "previewable": boolean;
  "role": string | null;
  "sha256": string;
  "slide_index": number | null;
  "stage_key": string;
  "synthetic": boolean;
  "version": number;
  "width": number | null;
}

export interface ContentAutomationRef {
  "attempt": number;
  "automation_id": string;
  "name": string | null;
  "run_id": string;
  "trigger": string;
}

export interface ContentBoard {
  "archived_count": number;
  "columns": ContentBoardColumn[];
  "facets": ContentFacets;
  "ideas": ContentIdea[];
  "ideas_count": number;
  "live_publishing": "OFF";
  "synthetic": true;
  "total": number;
  "truncated": boolean;
}

export interface ContentBoardColumn {
  "count": number;
  "items": ContentItemSummary[];
  "label": string;
  "phase": "requested" | "researching" | "planning" | "generating" | "rendering" | "quality_review" | "awaiting_approval" | "approved" | "scheduled" | "publishing" | "published" | "performance" | "learning";
}

export interface ContentByOrigin {
  "no_media": number;
  "own_render": number;
  "real_ai_generated": number;
  "test_fixture": number;
  "unknown": number;
  "uploaded": number;
}

export interface ContentCategory {
  "path": string;
  "primary": boolean;
}

export interface ContentCheck {
  "detail": string;
  "group": string | null;
  "key": string;
  "ok": boolean;
  "present": boolean;
  "required": boolean;
}

export interface ContentCosts {
  "automation_actual_microcredits": number | null;
  "automation_estimated_microcredits": number | null;
  "estimated_upper_bound_units": number | null;
  "media"?: StepRequest[];
  "mock_requests": number | null;
  "provider_requests": number | null;
  "real_requests": number | null;
  "real_spend_authorized": boolean;
  "real_spent_microcredits": number | null;
}

export interface ContentDecisionIn {
  "asset_hash": string;
  "confirmed_checks"?: string[];
  "content_version"?: number | null;
  "expected_version": number;
  "for_publication"?: boolean;
  "note"?: string | null;
  "passport_sha256"?: string | null;
}

export interface ContentDestination {
  "handle": string | null;
  "id": string;
  "kind": "account" | "channel";
  "label": string | null;
  "platform": string | null;
  "status": string | null;
}

export interface ContentEvent {
  "at": string | null;
  "detail": string | null;
  "kind": string;
}

export interface ContentFacet {
  "id": string;
  "label": string;
}

export interface ContentFacets {
  "automations": ContentFacet[];
  "brands": ContentFacet[];
  "clients": ContentFacet[];
  "destinations": ContentFacet[];
  "formats": ContentFacet[];
  "languages"?: ContentFacet[];
  "platforms": ContentFacet[];
  "providers"?: ContentFacet[];
}

export interface ContentFigures {
  "fetched_at": string;
  "job_id": string;
  "metrics": ContentObservation[];
  "period_end": string;
  "period_start": string;
  "platform": string;
  "source": "analytics_api" | "reporting_api";
  "state": "current" | "old" | "ended";
  "synthetic": boolean;
  "video_id": string;
}

export interface ContentFinding {
  "code": string | null;
  "level": "stops" | "note";
  "text": string;
}

export interface ContentFormat {
  "key": string;
  "name": string;
  "platform": string;
}

export interface ContentHold {
  "reason": string;
  "stage_index": number;
  "stage_key": string;
  "status": string;
}

export interface ContentIdea {
  "brand_id": string;
  "brand_name": string | null;
  "client_name": string | null;
  "created_at": string | null;
  "format_label": string;
  "request_id": string;
  "requested_by": string;
  "tenant_id": string;
  "topic": string;
  "wanted_by": string | null;
}

export interface ContentInternal {
  "agents": ContentAgent[] | null;
  "providers": ContentProvider[] | null;
  "research": ContentResearch[] | null;
}

export interface ContentItemDetail {
  "about": ContentAbout;
  "actions": ContentActions;
  "approval": ContentApproval | null;
  "approval_decision": string | null;
  "approval_id": string | null;
  "archive_reason"?: string | null;
  "archived"?: boolean;
  "archived_at"?: string | null;
  "archived_by"?: string | null;
  "asset_count": number;
  "assets": ContentAsset[];
  "automation": ContentAutomationRef | null;
  "brand_id": string | null;
  "brand_name": string | null;
  "client_name": string | null;
  "content_id": string;
  "costs": ContentCosts | null;
  "costs_visible": boolean;
  "created_at": string | null;
  "destination": ContentDestination | null;
  "format": string | null;
  "format_label": string | null;
  "holds": number;
  "knowledge_references": number | null;
  "language"?: string | null;
  "links": ContentLinks;
  "live_publishing": "OFF";
  "may_decide"?: boolean;
  "media_kind"?: "video" | "image" | "audio" | null;
  "media_status"?: MediaStatus | null;
  "next_step"?: string | null;
  "origin": "automation" | "retry" | "manual" | "regeneration" | "manual_edit";
  "performance": ContentPerformance;
  "phase"?: "requested" | "researching" | "planning" | "generating" | "rendering" | "quality_review" | "awaiting_approval" | "approved" | "scheduled" | "publishing" | "published" | "performance" | "learning" | null;
  "phase_label"?: string | null;
  "platform": string | null;
  "production_run_id": string | null;
  "property_id": string | null;
  "providers"?: string[] | null;
  "publication": ContentPublication;
  "publication_note": string;
  "publication_progress"?: JobProgress | null;
  "published_at": string | null;
  "quality": ContentQuality;
  "real_asset_count": number;
  "reason_text"?: string | null;
  "required_action": string | null;
  "retry": ContentRetry;
  "revisions": ContentRevisionOut[];
  "schedule": ContentSchedule | null;
  "scheduled_at": string | null;
  "script": ContentScript | null;
  "selected_next_step"?: string | null;
  "selected_reason_text"?: string | null;
  "selected_required_action": string | null;
  "selected_status": "researching" | "planning" | "generating" | "rendering" | "quality_review" | "revision_required" | "awaiting_approval" | "approved" | "scheduled" | "publishing" | "published" | "failed" | "held" | "cancelled";
  "selected_status_label": string;
  "selected_status_reason": string;
  "selected_version": number;
  "stalled": boolean;
  "status": "researching" | "planning" | "generating" | "rendering" | "quality_review" | "revision_required" | "awaiting_approval" | "approved" | "scheduled" | "publishing" | "published" | "failed" | "held" | "cancelled";
  "status_label": string;
  "status_reason": string;
  "stopped_label"?: string | null;
  "synthetic": boolean;
  "tenant_id": string;
  "thumbnail_sha256": string | null;
  "timeline": ContentPhase[];
  "title": string;
  "topic": string | null;
  "updated_at": string | null;
  "version": number;
  "versions": ContentVersion[];
  "versions_count": number;
}

export interface ContentItemList {
  "archived_count"?: number;
  "facets": ContentFacets;
  "items": ContentItemSummary[];
  "limit": number;
  "live_publishing": "OFF";
  "offset": number;
  "status_counts": ContentStatusCount[];
  "synthetic": true;
  "total": number;
  "truncated": boolean;
}

export interface ContentItemSummary {
  "approval_decision": string | null;
  "approval_id": string | null;
  "archive_reason"?: string | null;
  "archived"?: boolean;
  "archived_at"?: string | null;
  "archived_by"?: string | null;
  "asset_count": number;
  "automation": ContentAutomationRef | null;
  "brand_id": string | null;
  "brand_name": string | null;
  "client_name": string | null;
  "content_id": string;
  "created_at": string | null;
  "destination": ContentDestination | null;
  "format": string | null;
  "format_label": string | null;
  "holds": number;
  "language"?: string | null;
  "may_decide"?: boolean;
  "media_kind"?: "video" | "image" | "audio" | null;
  "media_status"?: MediaStatus | null;
  "next_step"?: string | null;
  "origin": "automation" | "retry" | "manual" | "regeneration" | "manual_edit";
  "phase"?: "requested" | "researching" | "planning" | "generating" | "rendering" | "quality_review" | "awaiting_approval" | "approved" | "scheduled" | "publishing" | "published" | "performance" | "learning" | null;
  "phase_label"?: string | null;
  "platform": string | null;
  "production_run_id": string | null;
  "property_id": string | null;
  "providers"?: string[] | null;
  "publication_progress"?: JobProgress | null;
  "published_at": string | null;
  "real_asset_count": number;
  "reason_text"?: string | null;
  "required_action": string | null;
  "scheduled_at": string | null;
  "stalled": boolean;
  "status": "researching" | "planning" | "generating" | "rendering" | "quality_review" | "revision_required" | "awaiting_approval" | "approved" | "scheduled" | "publishing" | "published" | "failed" | "held" | "cancelled";
  "status_label": string;
  "status_reason": string;
  "stopped_label"?: string | null;
  "synthetic": boolean;
  "tenant_id": string;
  "thumbnail_sha256": string | null;
  "title": string;
  "topic": string | null;
  "updated_at": string | null;
  "version": number;
  "versions_count": number;
}

export interface ContentLifecycle {
  "content_id": string | null;
  "current": "requested" | "researching" | "planning" | "generating" | "rendering" | "quality_review" | "awaiting_approval" | "approved" | "scheduled" | "publishing" | "published" | "performance" | "learning";
  "current_label": string;
  "item_id": string;
  "phases": ContentLifecyclePhase[];
  "reason": string;
  "request_id": string | null;
  "required_action": string | null;
  "status": "researching" | "planning" | "generating" | "rendering" | "quality_review" | "revision_required" | "awaiting_approval" | "approved" | "scheduled" | "publishing" | "published" | "failed" | "held" | "cancelled" | null;
  "status_label": string | null;
  "stopped": "held" | "rejected" | "failed" | "cancelled" | "revision_requested" | null;
  "stopped_label": string | null;
  "tenant_id": string;
  "version": number | null;
  "versions_count": number;
}

export interface ContentLifecyclePhase {
  "finished_at": string | null;
  "key": "requested" | "researching" | "planning" | "generating" | "rendering" | "quality_review" | "awaiting_approval" | "approved" | "scheduled" | "publishing" | "published" | "performance" | "learning";
  "label": string;
  "note": string | null;
  "outputs": ContentPhaseOutput[];
  "started_at": string | null;
  "state": "done" | "current" | "held" | "failed" | "rejected" | "cancelled" | "not_needed" | "not_started";
}

export interface ContentLink {
  "code": string;
  "page": string | null;
  "text": string;
}

export interface ContentLinks {
  "automation": string | null;
  "execution": string | null;
  "production_run": string | null;
}

export interface ContentObservation {
  "metric": string;
  "value": number | null;
}

export interface ContentOverview {
  "by_origin": ContentByOrigin;
  "clients": OverviewClient[];
  "generated_at": string;
  "in_production": number;
  "items": number;
  "live_publishing": "OFF";
  "pending_approvals": number;
  "performance": OverviewPerformance;
  "published_verified": number;
  "scheduled_next_7_days": number;
  "status_counts": ContentStatusCount[];
  "synthetic": true;
  "truncated": boolean;
}

export interface ContentPaidOfferIn {
  "expected_version": number;
}

export interface ContentPaidVersion {
  /** the code of the person; not needed on a server */
  "code"?: string | null;
  /** the person has read the highest cost and wants the real version */
  "confirm": boolean;
  /** exactly the highest cost that was shown */
  "max_microcredits": number;
}

export interface ContentPerformance {
  "figures": ContentFigures[];
  "note": string;
  "observations": ContentObservation[];
  "reason": string | null;
  "status": string;
  "synthetic": boolean;
  "verified_analytics": boolean;
}

export interface ContentPhase {
  "duration_ms": number | null;
  "errors": ContentStageError[];
  "events": ContentEvent[];
  "finished_at": string | null;
  "key": string;
  "name": string;
  "reason": string;
  "stages": ContentStageRef[];
  "started_at": string | null;
  "status": string;
}

export interface ContentPhaseOutput {
  "assets": string[];
  "kind": "research" | "script" | "media" | "quality" | "approval" | "schedule" | "publication" | "performance";
  "label": string;
}

export interface ContentProvider {
  "kind": "real" | "simulated" | "computed";
  "model_id": string | null;
  "origin": string | null;
  "provider_id": string | null;
  "stage": string;
  "stage_index": number;
}

export interface ContentPublication {
  "jobs": ContentPublicationJob[];
  "note": string;
  "synthetic_deliveries": number;
  "verified": ContentVerifiedPublication[];
}

export interface ContentPublicationJob {
  "attempts": number;
  "job_id": string;
  "last_code": string | null;
  "planned_for": string | null;
  "platform": string;
  "progress": JobProgress;
  "state": string;
  "synthetic": boolean;
  "updated_at": string | null;
}

export interface ContentQuality {
  "advisory": boolean;
  "checks": ContentCheck[];
  "evaluation_reason": string | null;
  "evaluation_status": string | null;
  "findings"?: ContentFinding[];
  "holds": ContentHold[];
  "note": string;
  "package_complete": boolean | null;
  "package_failing": string[];
  "package_missing": string[];
  "scores": ContentScore[];
}

export interface ContentRegenerateIn {
  "expected_version": number;
  "feedback"?: string | null;
  "other_purpose"?: string | null;
  "paid"?: ContentPaidVersion | null;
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

export interface ContentRequestFromSignal {
  "brand_id": string;
  /** of an answer; a news update is always a text for the channel */
  "format"?: "whatsapp" | "shorts" | "longform" | "static" | "carousel";
  "run_id": string;
  "signal_id": string;
}

export interface ContentRequestLine {
  "approval_id": string | null;
  "brand_id": string;
  "channel_id": string;
  "created_at": UtcTimestamp;
  "engine": "sandbox_workflow" | "central_brain";
  "format": string;
  "platform": string;
  "property_id": string | null;
  "request_id": string;
  "status": string;
  "subject": string;
  "synthetic"?: true;
}

export interface ContentRequestList {
  "items": ContentRequestLine[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
  "total": number;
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

export interface ContentResearch {
  "category": string | null;
  "freshness": string | null;
  "item_id"?: string | null;
  "level": string;
  "permission"?: string | null;
  "source": string | null;
  "source_kind": string | null;
  "supports_claims"?: boolean;
  "synthetic": boolean;
  "title": string;
  "usage": string;
  "used_at"?: string | null;
  "used_by"?: string[];
}

export interface ContentRetry {
  "attempt": number | null;
  "automation_run_id": string | null;
  "automation_status": string | null;
  "error": string | null;
  "error_code": string | null;
  "max_attempts": number | null;
  "retryable": boolean;
}

export interface ContentRevisionIn {
  "asset_hash": string;
  "content_version"?: number | null;
  "expected_version": number;
  "feedback": string;
}

export interface ContentRevisionOut {
  "created_at": string | null;
  "feedback": string | null;
  "kind": "revision_requested" | "regeneration" | "manual_edit";
  "new_version": number | null;
  "requested_by": string;
  "requested_human": boolean;
  "revision_id": string;
  "source_version": number;
}

export interface ContentRights {
  "by_status": ContentRightsCount[];
  "not_in_library": number;
}

export interface ContentRightsCount {
  "files": number;
  "status": string;
}

export interface ContentRule {
  "action": "HOLD" | "BLOCK";
  "allowed": string[];
  "category": string;
  "created_at": UtcTimestamp;
  "decided_at": UtcTimestamp | null;
  "for_brand": string | null;
  "for_tenant": string | null;
  "forbidden": string[];
  "language": "en" | "hi";
  "may_decide": boolean;
  "may_end": boolean;
  "notice_required": boolean;
  "person_name": string | null;
  "person_role": string | null;
  "policy_id": string;
  "policy_sha256": string;
  "qualification_stated": string | null;
  "qualification_stated_by": string | null;
  "reason": string | null;
  "state": "draft" | "approved" | "replaced" | "over" | "refused" | "ended";
  "title": string;
  "valid_until": UtcTimestamp | null;
  "version": number;
  "written_by": string;
}

export interface ContentRuleDecisionIn {
  /** null: until it is ended or replaced */
  "days"?: number | null;
  "decision": "approved" | "refused" | "ended";
  "person_name": string;
  "person_role": string;
  /** the version that was read */
  "policy_sha256": string;
  /** as stated; the platform did not verify it */
  "qualification_stated"?: string | null;
  "qualification_stated_by"?: string | null;
  "reason": string;
}

export interface ContentRuleIn {
  "action": "HOLD" | "BLOCK";
  "allowed"?: string[];
  "category": string;
  "for_brand"?: string | null;
  "for_tenant"?: string | null;
  "forbidden"?: string[];
  "language": "en" | "hi";
  "notice_required": boolean;
  "title": string;
}

export interface ContentRules {
  "always_refused": string[];
  "items": ContentRule[];
  "may_write": boolean;
  "you": "platform_admin" | "financial_reviewer";
}

export interface ContentRunAction {
  "allowed": boolean;
  "reason": string | null;
  "run_id": string | null;
}

export interface ContentSchedule {
  "cancel_reason": string | null;
  "channel_id": string;
  "created_at": string | null;
  "intent_id": string;
  "local_time": string;
  "manual_only": boolean;
  "platform": string;
  "publish_state": string;
  "scheduled_at": string | null;
  "state": string;
  "timezone": string;
}

export interface ContentScheduleAction {
  "allowed": boolean;
  "intent_id": string | null;
  "reason": string | null;
}

export interface ContentScore {
  "criterion": string;
  "score": number;
}

export interface ContentScript {
  "alt_texts": string[];
  "caption": string | null;
  "chars": number;
  "generation_execution_id": string;
  "measured_link"?: ContentLink | null;
  "metadata_description": string | null;
  "metadata_title": string | null;
  "payload_sha256": string | null;
  "synthetic": boolean;
  "tags": string[];
  "text": string;
  "title": string | null;
  "truncated": boolean;
  "workflow_id": string | null;
}

export interface ContentSignoff {
  "approver_id": string;
  "capacity": string;
  "content_version": number;
  "decision": string;
  "human": boolean;
  "note": string | null;
  "policy": string;
  "signed_at": string | null;
}

export interface ContentStageError {
  "code": string;
  "message": string;
  "recoverable": boolean;
  "recovery": string;
  "stage_index": number;
  "stage_key": string;
}

export interface ContentStageRef {
  "duration_ms": number | null;
  "finished_at": string | null;
  "index": number;
  "key": string;
  "name": string;
  "reason": string;
  "started_at": string | null;
  "status": string;
}

export interface ContentStatusCount {
  "count": number;
  "label": string;
  "status": "researching" | "planning" | "generating" | "rendering" | "quality_review" | "revision_required" | "awaiting_approval" | "approved" | "scheduled" | "publishing" | "published" | "failed" | "held" | "cancelled";
}

export interface ContentStoryboard {
  "content_id": string;
  "storyboard": PieceStoryboard | null;
  "version": number;
}

export interface ContentTextPreview {
  "mime_type": string;
  "sha256": string;
  "synthetic": boolean;
  "text": string;
  "truncated": boolean;
}

export interface ContentVerifiedPublication {
  "account_id": string;
  "job_id": string;
  "platform": string;
  "platform_ref": string;
  "progress": JobProgress;
  "published_at": string | null;
}

export interface ContentVersion {
  "approval_decision": string | null;
  "approval_id": string | null;
  "asset_count": number;
  "automation_run_id": string | null;
  "created_at": string | null;
  "origin": "automation" | "retry" | "manual" | "regeneration" | "manual_edit";
  "package_complete": boolean | null;
  "payload_sha256": string | null;
  "production_run_id": string | null;
  "reason_text"?: string | null;
  "requested_by": string | null;
  "run_status": string | null;
  "status": "researching" | "planning" | "generating" | "rendering" | "quality_review" | "revision_required" | "awaiting_approval" | "approved" | "scheduled" | "publishing" | "published" | "failed" | "held" | "cancelled";
  "status_label": string;
  "status_reason": string;
  "title": string | null;
  "version": number;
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
  "due_date"?: string | null;
  "envelope_sha256": string;
  "excluded": HandoffExclusionOut[];
  "execution_id": string;
  "expired"?: boolean;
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

export interface ContextPassport {
  "allowed_by": PassportAccess;
  "answered_by"?: string | null;
  "context_id": string;
  "entries": PassportEntry[];
  /** the good and the bad example of the role; null in a record from before */
  "examples"?: PassportExamples | null;
  "instruction"?: string | null;
  /** the approved version that was added to the fixed rules; null: the rules alone */
  "instruction_version"?: string | null;
  /** the guide for the language and region that this step read */
  "language_guide"?: PassportGuide | null;
  "learning": PassportLearning[];
  "market": PassportSignal[];
  /** sources of market research left out because nobody has said whether AI may read them */
  "market_waiting"?: number;
  "missing": string[];
  "own": PassportOwn[];
  /** approved events, seasons and search words that fit the subject of the task */
  "plans"?: PassportPlan[];
  "prompt_sha256"?: string | null;
  "read_at": string;
  "recorded_at": string;
  "results": PassportResult[];
  "role_id": string;
  "role_name": string;
  "rules_version"?: number | null;
  "search"?: string | null;
  "sha256": string;
  "task": string;
  "voice_version"?: string | null;
  "workflow": string;
}

export interface ContextPassportList {
  "brand_id": string;
  "execution_id": string;
  "items": ContextPassport[];
  /** this person may say how a role worked in the run */
  "may_evaluate"?: boolean;
}

export interface ContextResponse {
  "actor_id": string;
  "build"?: BuildOut | null;
  /** the property this person is limited to; null: the whole brand or client */
  "limited_to_property"?: string | null;
  "roles": string[];
  "scopes": Scope[];
  "synthetic"?: true;
}

export interface ContinuityCheckCreate {
  "billing"?: (Record<string, unknown>)[];
  "brand_id"?: string | null;
  /** Mission 45: the server reads the observations from the stored records of this brand; then none may be sent */
  "from_records"?: boolean;
  "lanes"?: (Record<string, unknown>)[];
  "note"?: string | null;
  "provider_events"?: (Record<string, unknown>)[];
  "restore_receipt"?: Record<string, unknown> | null;
  "security_incidents"?: (Record<string, unknown>)[];
  "trigger"?: "scheduled_check" | "usage_event" | "lifecycle_event" | "authorized_request";
}

export interface ContractRecord {
  "contract": "K02" | "K03" | "K04" | "K05" | "K06" | "K07" | "K08" | "K09" | "K10" | "K11" | "K15" | "K16" | "K17" | "K18" | "K19" | "K20" | "K21" | "K22" | "K23" | "K24";
  "fields": Record<string, unknown>;
  "not_known": Record<string, string>;
  "record_ref": string;
  "state"?: string | null;
  "synthetic": boolean;
}

export interface ContractRecords {
  "contract": "K02" | "K03" | "K04" | "K05" | "K06" | "K07" | "K08" | "K09" | "K10" | "K11" | "K15" | "K16" | "K17" | "K18" | "K19" | "K20" | "K21" | "K22" | "K23" | "K24";
  "items": ContractRecord[];
  "review"?: "PROPOSED: the L00 contract review is open";
  "sources": Record<string, string>;
  "version": string;
}

export interface ConversionAck {
  "counted": boolean;
  "duplicate": boolean;
  "event_id": string;
  "kind": "click" | "qualified" | "conversion" | "reversal" | "opt_out" | "page";
  "origin": "known" | "unknown";
  "practice": boolean;
}

export interface ConversionEventBody {
  "brand_id"?: string | null;
  /** a qualified visit names the definition in force */
  "definition"?: string | null;
  "evidence_ref": string;
  /** empty: a result of which nobody knows the piece */
  "journey"?: string | null;
  "kind": "click" | "qualified" | "conversion" | "reversal" | "opt_out";
  "occurred_at": UtcTimestamp;
  "reverses"?: string | null;
  "visit"?: string | null;
}

export interface ConversionEventRow {
  "event_id": string;
  "evidence_ref": string | null;
  "journey": string;
  "kind": "click" | "qualified" | "conversion" | "reversal";
  "occurred_at": string;
  "practice": boolean;
  "recorded_via": "callback" | "person";
  "visit": string;
}

export interface ConversionFigures {
  "clicks": number;
  "conversions": number;
  "how": "reported" | "by_hand" | "practice";
  "last_at": string | null;
  "taken_back": number;
}

export interface ConversionJourney {
  "destination": string;
  "expires_on": string;
  "figures": ConversionFigures[];
  "helped": Helped[];
  /** other pieces that visits of this one's results came through before; never added to a figure */
  "helped_by": HelpedBy[];
  "job_id": string;
  "journey": string;
  "name": string;
  "paths": JourneyPath[];
  "piece": string;
  "platform": string;
  "practice": boolean;
  "qualified": QualifiedVisits[];
  "source": string | null;
  "stopped": string | null;
}

export interface ConversionReport {
  "brand_id": string;
  "definitions": VisitDefinition[];
  "end": string;
  /** the next four weeks, apart from every figure and never added; it does not depend on the period asked for */
  "estimates": ResultEstimate[];
  "events": ConversionEventRow[];
  "journeys": ConversionJourney[];
  /** visits of the period that asked not to be measured; they are in no other figure */
  "opted_out": number;
  "sources": ConversionSource[];
  "start": string;
  "totals": ConversionFigures[];
  "unknown": UnknownResults;
}

export interface ConversionSource {
  "destination": string;
  "key_present": boolean;
  "key_ref": string;
  "provider": string;
  "provider_account": string;
  "source": string;
}

export interface CopyDestination {
  "address": string;
  "approved_at": string;
  "approved_by": string;
  "keep_days": number;
  "kind": "disk" | "s3";
  "n": number;
  "reason": string;
  "region": string;
}

export interface CopyFile {
  "bytes": number;
  "file": string;
}

export interface CopyKey {
  /** public keys; the private ones are never known here */
  "keys": string[];
  "recorded_at": string;
  "recorded_by": string;
}

export interface CorrectionCloseIn {
  "note": string;
}

export interface CorrectionIn {
  "kind": "wrong_fact" | "outdated" | "rights" | "wrong_media" | "link" | "disclosure" | "policy" | "other";
  "remedy": "correct" | "withdraw";
  "what_is_right"?: string | null;
  "what_is_wrong": string;
}

export interface CorrectionItem {
  "done_at": string | null;
  "done_by": string | null;
  "evidence": string | null;
  "item_id": string;
  "kind": "published" | "job" | "schedule" | "approval" | "version" | "native" | "related";
  "label": string;
  "link": string | null;
  "note": string | null;
  "observed_at": string | null;
  "platform": string | null;
  "ref": string;
  "state": "open" | "stopped" | "done" | "not_needed";
  "todo": string;
  "todo_label": string;
}

export interface CorrectionItemIn {
  "evidence"?: string | null;
  "needed"?: boolean;
  "note": string;
  "observed_at"?: UtcTimestamp | null;
}

export interface CorrectionList {
  "can_open": boolean;
  "items": CorrectionOut[];
  "kinds": KeyLabel[];
  "why_not": string | null;
}

export interface CorrectionOut {
  "brand_id": string;
  "can_act": boolean;
  "close_blocked": string | null;
  "closed_at": string | null;
  "closed_by": string | null;
  "closed_note": string | null;
  "content_id": string;
  "content_version": number;
  "correction_id": string;
  "items": CorrectionItem[];
  "kind": "wrong_fact" | "outdated" | "rights" | "wrong_media" | "link" | "disclosure" | "policy" | "other";
  "kind_label": string;
  "open_items": number;
  "opened_at": string;
  "opened_by": string;
  "property_id": string | null;
  "remedy": "correct" | "withdraw";
  "state": "open" | "closed";
  "times": CorrectionTimes;
  /** was approved and not sent when the mistake was found: each needs a new approval, also after the correction is closed */
  "waiting": CorrectionWaiting[];
  "what_is_right": string | null;
  "what_is_wrong": string;
  "why_not": string | null;
}

export interface CorrectionTimes {
  /** until a person saw the last public place gone or changed; null: not yet, or nothing was public */
  "minutes_public_after": number | null;
  "minutes_until_closed": number | null;
  "public_places": number;
  "seen_changed": number;
}

export interface CorrectionWaiting {
  "approval_id": string;
  "content_id": string | null;
  "native": boolean;
  "state": "waiting" | "approved_again" | "refused";
  "title": string;
}

export interface CostGroup {
  "classes": Record<string, ClassSum>;
  "client_name": string | null;
  "examples": boolean;
  "failed_orders": number;
  "name": string | null;
  "orders": number;
  "real_orders": number;
  /** only when every real order has an amount in rupees */
  "total_inr_micropaisa": number | null;
  "total_usd_micro": number | null;
  "unclear_orders": number;
  "value": string | null;
}

export interface CostOut {
  "class": "reconciled" | "measured" | "estimated" | "unknown" | "not_charged" | "simulated";
  "currency": string;
  /** a rate that is only an example was used */
  "example": boolean;
  "fx_rate": string | null;
  "fx_ref": string | null;
  /** null: no exchange rate was entered */
  "inr_micropaisa": number | null;
  /** millionths of the currency; null: not known */
  "micro": number | null;
  "rate_ref": string | null;
}

export interface CostReport {
  "adjustments": AdjustmentOut[];
  /** taxes and payment fees of real invoices; in no total of this report */
  "beside_the_price": BesideThePrice[];
  "end": string;
  "group": "provider" | "client" | "brand" | "platform" | "role" | "department" | "workflow" | "format" | "piece" | "attempt" | "operation" | "model" | "day" | "part" | "file";
  "group_count": number;
  "groups": CostGroup[];
  "order_count": number | null;
  "orders": OrderOut[] | null;
  "pieces": PiecesOut;
  "start": string;
  "totals": CostSum;
}

export interface CostSum {
  "classes": Record<string, ClassSum>;
  "examples": boolean;
  "failed_orders": number;
  "orders": number;
  "real_orders": number;
  /** only when every real order has an amount in rupees */
  "total_inr_micropaisa": number | null;
  "total_usd_micro": number | null;
  "unclear_orders": number;
}

export interface CountedResults {
  "how": "reported" | "by_hand" | "practice";
  "results": number;
  "visits": number;
}

export interface CountryRules {
  "advertising_limits"?: string;
  "asset_classes"?: string[];
  "disclosures"?: string;
  /** each_piece: a qualified person approves every piece; policy: a qualified person approves the policy once. A kind that is missing is not decided */
  "kinds"?: Record<string, "each_piece" | "policy" | "not_allowed">;
  "languages"?: string[];
  /** kinds that need a licence here besides signals, recommendations and promotions, which always do */
  "licence_for"?: ("education" | "market_news" | "market_analysis" | "technical_analysis" | "commentary" | "recommendation" | "trading_signal" | "promotion")[];
  "licences_needed"?: string;
  /** its rules ask that only certain people can see the piece */
  "limited_audience"?: "yes" | "no" | "not_known";
  "promotion_limits"?: string;
  "publishing_limits"?: string;
  /** its rules also count for a piece that somebody can see there although it is aimed elsewhere, or the other way round */
  "reaches_viewers_elsewhere"?: "yes" | "no" | "not_known";
  "requirements"?: string;
  "sources"?: OfficialSource[];
}

export interface CountrySave {
  "adviser"?: Adviser | null;
  /** false: a draft that counts for nothing */
  "confirm": boolean;
  "ends_on"?: string | null;
  "full_name"?: string | null;
  "value": CountryRules;
}

export interface CoverConcept {
  "asset_sha256"?: string | null;
  "concept_id": string;
  "headline": string;
  "keywords"?: string[];
}

export interface CoverConceptsBody {
  "brand_id"?: string | null;
  "concepts": CoverConcept[];
  "image_format"?: "png" | "jpeg";
  "template_id"?: string | null;
  "variant": "16:9" | "9:16";
  "workflow_id": "W08" | "W09" | "W10";
}

export interface CoverOutput {
  "checks": Record<string, boolean>;
  "cover_sha256": string;
  "image_spec": Record<string, unknown>;
  "selected_variant_id": string | null;
  "selection_reason": string;
  "variants": CoverVariant[];
}

export interface CoverVariant {
  "clipped": boolean;
  "controlled_factor": string;
  "eligible": boolean;
  "headline": string;
  "headline_lines": string[];
  "misleading_signals": string[];
  "score": number;
  "variant_id": string;
}

export interface CreativeFormat {
  "competitor_count": number;
  "count": number;
  "cta_kinds": KindCount[];
  "example_item_ids": string[];
  "format": string;
  "hook_patterns": PatternCount[];
  "median_chapters": number | null;
  "median_duration_seconds": number | null;
  "median_reading_minutes": number | null;
  "median_slides": number | null;
  "synthetic": boolean;
}

export interface CreativeLabBatchBody {
  "brand_id"?: string | null;
  "items": CreativeLabItem[];
  "seed": string;
  "use_dna"?: boolean;
  "use_references"?: boolean;
  "use_research"?: boolean;
}

export interface CreativeLabBatchOut {
  "approval_effect"?: "NONE";
  "batch_id": string;
  "briefs": (Record<string, unknown>)[];
  "copy_duplicates": (Record<string, string>)[];
  "design_duplicates": (Record<string, unknown>)[];
  "dna": Record<string, unknown>;
  "existing": string[];
  "label": string;
  "research": Record<string, unknown>;
  "seed": string;
  "status"?: "BRIEF_READY_PENDING_HUMAN_REVIEW";
  "stored": string[];
  "synthetic"?: boolean;
  "threshold": number;
  "variation": Record<string, number>;
}

export interface CreativeLabBriefList {
  "items": CreativeLabBriefSummary[];
  "label": string;
  "synthetic"?: boolean;
}

export interface CreativeLabBriefOut {
  "brief": Record<string, unknown>;
  "integrity"?: "VERIFIED";
  "label": string;
  "reports": CreativeLabQcSummary[];
  "summary": CreativeLabBriefSummary;
}

export interface CreativeLabBriefSummary {
  "approval_effect": string;
  "batch_id": string;
  "brief_id": string;
  "brief_sha256": string;
  "created_at": string;
  "created_by": string;
  "format_key": string;
  "latest_report_id"?: string | null;
  "latest_score"?: number | null;
  "latest_verdict"?: string | null;
  "layout_family": string;
  "platform": string;
  "slot": number;
  "status": string;
  "synthetic": boolean;
  "topic_key": string;
}

export interface CreativeLabCopy {
  /** what stands behind the presenter and the words */
  "background"?: "auto" | "studio" | "category_place" | "motion_graphics" | "brand_colour";
  /** a finished script: only these words, no sandbox playbook text */
  "exact"?: boolean;
  "fact"?: string;
  "headline"?: string;
  "highlight"?: string;
  "hook"?: string;
  "key_message"?: string;
  "myth"?: string;
  /** what each scene's picture shows: opening, one per point, closing */
  "pictures"?: string[];
  /** the one place the piece plays in, in English */
  "place"?: string;
  "points"?: string[];
  /** what carries each scene: opening, one per point, closing */
  "scenes"?: SceneDirection[];
  "script_ref": string;
  /** names of the sources the script rests on (shown on the page) */
  "sources"?: string[];
  "takeaway"?: string;
}

export interface CreativeLabDnaAnalyzeOut {
  "analyzer": string;
  "existing": string[];
  "fetch": string;
  "ineligible": (Record<string, unknown>)[];
  "label": string;
  "references": number;
  "stored": string[];
  "synthetic"?: boolean;
}

export interface CreativeLabDnaBody {
  "brand_id"?: string | null;
  "limit"?: number;
}

export interface CreativeLabDnaLibrary {
  "active": number;
  "analyzer": string;
  "dimensions": string[];
  "fetch"?: string;
  "hints": Record<string, unknown>;
  "label": string;
  "profiles": (Record<string, unknown>)[];
  "synthetic"?: boolean;
}

export interface CreativeLabFormatsOut {
  "calculations": string[];
  "formats": (Record<string, unknown>)[];
  "label": string;
  "mandatory_overrides": string[];
  "pass_score": number;
  "refused": (Record<string, string>)[];
  "repair_limits": Record<string, number>;
  "rubric": (Record<string, unknown>)[];
  "synthetic"?: boolean;
  "topics": (Record<string, unknown>)[];
}

export interface CreativeLabItem {
  /** use a layout that shows the picture large */
  "artwork_led"?: boolean;
  "aspect"?: "1:1" | "4:5" | "9:16" | "16:9" | null;
  "calc_inputs"?: Record<string, number> | null;
  "calc_kind"?: string | null;
  /** decides the notice on every page (empty: the industry of the brand's primary niche); financial words bring the finance rules back */
  "category"?: "finance" | "education" | "technology" | "healthcare" | "real_estate" | "general" | null;
  "copy_override"?: CreativeLabCopy | null;
  /** supplied figures with their source and date */
  "dataset"?: DataRequest | null;
  "format_key": string;
  /** language of the piece; Hindi needs its own copy (copy_override), nothing is translated */
  "language"?: "en" | "hi";
  "platform": "youtube" | "whatsapp";
  "topic": string;
  "topic_key"?: string | null;
  "units"?: number | null;
}

export interface CreativeLabProductionBody {
  "ai_advisory"?: boolean;
  "aspects"?: ("1:1" | "4:5" | "9:16" | "16:9")[];
  "brand_id"?: string | null;
  "brief_id": string;
  "burn_in"?: boolean;
  "provider_media"?: CreativeLabProviderMedia | null;
  "request_artwork"?: boolean;
  /** no stand-in: a missing picture, speech or clip refuses the piece with REAL_ASSET_MISSING and nothing is rendered */
  "require_real"?: boolean;
  /** 1 = platform size; 2..4 = preview at 1/scale (QC holds a preview as not deliverable) */
  "scale"?: number;
}

export interface CreativeLabProductionOut {
  "approval_effect"?: "NONE";
  /** new provider assets a defect needs; requested only, nothing was sent or paid for */
  "asset_requests"?: NewAssetRequest[];
  /** checks whose new asset would exceed the limit per item */
  "asset_requests_refused"?: string[];
  "history": CreativeLabQcSummary[];
  "integrity"?: "VERIFIED";
  "label": string;
  "latest_for_brief": boolean;
  "production": Record<string, unknown>;
  "publish"?: "BLOCKED";
  "qc": CreativeQcReport;
  "registered_assets": number;
  "repair"?: Record<string, unknown> | null;
  "summary": CreativeLabQcSummary;
}

export interface CreativeLabProviderAsset {
  "asset_sha256": string;
  "created_at": string;
  "duration_ms"?: number | null;
  "height"?: number | null;
  "label": string;
  "license_status": string;
  "mime_type": string;
  "model_id"?: string | null;
  "provider_id": string;
  "receipt": string;
  "rights": "UNDECIDED" | "CLEARED" | "RESTRICTED" | "REVOKED";
  "rights_expires_at"?: string | null;
  "rights_uses": string[];
  "role": "artwork" | "narration" | "presenter";
  "width"?: number | null;
}

export interface CreativeLabProviderMedia {
  /** unit id -> its own picture */
  "artwork"?: Record<string, string>;
  /** one picture for the whole piece */
  "artwork_sha256"?: string | null;
  /** unit id -> generated scene */
  "b_roll"?: Record<string, string>;
  /** unit id -> motion graphic */
  "motion"?: Record<string, string>;
  /** unit id -> speech asset */
  "narration"?: Record<string, string>;
  /** unit id -> avatar clip */
  "presenter"?: Record<string, string>;
}

export interface CreativeLabProviderMediaList {
  "items": CreativeLabProviderAsset[];
  "label": string;
}

export interface CreativeLabQcList {
  "items": CreativeLabQcSummary[];
  "label": string;
  "synthetic"?: boolean;
}

export interface CreativeLabQcOut {
  "approval_effect"?: "NONE";
  /** new provider assets a defect needs; requested only, nothing was sent or paid for */
  "asset_requests"?: NewAssetRequest[];
  /** checks whose new asset would exceed the limit per item */
  "asset_requests_refused"?: string[];
  "history": CreativeLabQcSummary[];
  "integrity"?: "VERIFIED";
  "label": string;
  "latest_for_brief": boolean;
  "production": Record<string, unknown>;
  "publish"?: "BLOCKED";
  "qc": CreativeQcReport;
  "repair"?: Record<string, unknown> | null;
  "summary": CreativeLabQcSummary;
}

export interface CreativeLabQcSummary {
  "attempts": number;
  "brief_id": string;
  "created_at": string;
  "created_by": string;
  "human_acceptance"?: "NOT_ACCEPTED";
  "job_id"?: string | null;
  "repair_kind"?: string | null;
  "repair_of"?: string | null;
  "report_id": string;
  "score"?: number | null;
  "strategy"?: string | null;
  "synthetic": boolean;
  "verdict": string;
}

export interface CreativeLabRepairBody {
  "ai_advisory"?: boolean;
  "brand_id"?: string | null;
}

export interface CreativeLabRepairOut {
  "approval_effect"?: "NONE";
  "attempts": CreativeLabQcSummary[];
  "attempts_used": number;
  "budget_units": number;
  "final": CreativeLabQcOut;
  "history": (Record<string, unknown>)[];
  "label": string;
  "max_attempts": number;
  "prior_units": number;
  "publish"?: "BLOCKED";
  "registered_assets": number;
  "reserved_units": number;
}

export interface CreativeProfilesResponse {
  "approved_count": number;
  "items": ProposedYouTubeCreativeProfile[];
  "status": "PROPOSED";
  "synthetic": boolean;
}

export interface CreativeQcAdvisory {
  "kind": string;
  "label"?: string;
  "note"?: string;
  "provider_id": string;
  "reservation"?: Record<string, unknown> | null;
  "scores"?: (Record<string, unknown>)[];
  "synthetic": boolean;
}

export interface CreativeQcCheck {
  "check_id": string;
  "component": "typography" | "chart" | "artwork" | "layout" | "subtitle" | "audio" | "render" | "copy" | "calculation" | "rights" | "compliance" | "authorization" | "presenter" | "narration" | "plan" | "none";
  "criterion": string;
  "detail": string;
  "method"?: "deterministic" | "external_review";
  "passed": boolean;
  "repairable"?: boolean;
  "severity": "blocker" | "major" | "minor" | "info";
  "target"?: string;
}

export interface CreativeQcCriterion {
  "checks": number;
  "failed": number;
  "key": string;
  "label": string;
  "points": number;
  "score": number;
  "weight": number;
}

export interface CreativeQcDefect {
  "check_id": string;
  "component": "typography" | "chart" | "artwork" | "layout" | "subtitle" | "audio" | "render" | "copy" | "calculation" | "rights" | "compliance" | "authorization" | "presenter" | "narration" | "plan" | "none";
  "detail": string;
  "needs": "render" | "new_asset" | "decision" | "copy" | "none";
  "target"?: string;
}

export interface CreativeQcReport {
  "advice"?: CreativeQcDefect[];
  "advisory": CreativeQcAdvisory;
  "attempt": number;
  "awaiting_decision"?: CreativeQcDefect[];
  "batch_id": string;
  "blocking_defects"?: CreativeQcDefect[];
  "brand_id": string;
  "brief_id": string;
  "brief_sha256": string;
  "checks": CreativeQcCheck[];
  "commercial_acceptance"?: string;
  "criteria": CreativeQcCriterion[];
  "external_review"?: CreativeQcReview | null;
  "format_key": string;
  "human_acceptance"?: "NOT_ACCEPTED";
  "label"?: string;
  "mandatory_holds": (Record<string, string>)[];
  "output_origin"?: "synthetic_sandbox" | "provider_composed";
  "pass_score"?: number;
  "primary_sha256": string;
  "production_manifest_sha256": string;
  "reasons": string[];
  "repairable": string[];
  "report_id": string;
  "report_sha256"?: string;
  "rubric_score"?: number | null;
  "rubric_version"?: string;
  "schema_id"?: "bn.creative_qc.v1";
  "score": number;
  "synthetic"?: boolean;
  "tenant_id": string;
  "verdict": "QC_PASSED_PENDING_HUMAN_REVIEW" | "REPAIR_REQUIRED" | "HELD";
}

export interface CreativeQcReview {
  "findings"?: number;
  "note"?: string;
  "reviewer": string;
  "status": "done" | "failed";
  "synthetic": boolean;
}

export interface CreativeReferenceReport {
  "cta_kinds": KindCount[];
  "formats": CreativeFormat[];
  "hook_patterns": PatternCount[];
  "item_count": number;
  "usage": string;
  "window_days": number;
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
  "retention_days"?: number | null;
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

export interface CreditDiscrepancyOut {
  "balance"?: number | null;
  "field": string;
  "ledger_sum"?: number | null;
}

export interface CreditEntry {
  "available_change": number;
  "brand_id": string | null;
  "created_at": string;
  "ends_at": string | null;
  "entry_id": string;
  "grant_kind": string | null;
  "held_change": number;
  "hold_id": string | null;
  "kind": "grant" | "reserve" | "settle" | "release" | "adjustment" | "expiry";
  "piece": string | null;
  "price_version": number | null;
  "reason": string | null;
  "used_change": number;
}

export interface CreditHold {
  "amount_microcredits": number;
  "closed_at": string | null;
  "created_at": string;
  /** the hold of the piece this extra work belongs to */
  "parent_reservation_id": string | null;
  "piece": string | null;
  "pipeline": string | null;
  "price_version": number | null;
  "quantity": number | null;
  "refunded_microcredits": number;
  "reservation_id": string;
  "settled_microcredits": number | null;
  "state": "RESERVED" | "SETTLED" | "RELEASED";
  "unit": string | null;
  "used_by_brand_id": string | null;
  "work_kind": string | null;
}

export interface CreditLedgerEntryOut {
  "actor_id": string;
  "available_delta": number;
  "consumed_delta": number;
  "created_at"?: string | null;
  "execution_id"?: string | null;
  "granted_delta": number;
  "idempotency_key": string;
  "kind": string;
  "reason": string;
  "reservation_id"?: string | null;
  "reserved_delta": number;
  "synthetic"?: true;
  "transaction_id": string;
}

export interface CreditLedgerOut {
  "brand_id": string;
  "items": CreditLedgerEntryOut[];
  "reservations"?: CreditReservationOut[];
  "synthetic"?: true;
}

export interface CreditNoteIn {
  "net_paisa": number;
  "reason": string;
}

export interface CreditOpenHoldOut {
  "amount_microcredits": number;
  "hold_id": string;
  "piece": string;
  "quantity"?: number | null;
  "says": "GOES_ON" | "MADE" | "NOT_MADE" | "UNKNOWN";
  "used_microcredits": number;
  "why": string;
}

export interface CreditOperationCreate {
  "amount_microcredits"?: number | null;
  "op": "grant" | "reserve" | "settle" | "release";
  "op_key": string;
  "outcome"?: "accepted" | "declined" | "cancelled" | null;
  "quantity"?: number | null;
  "reservation_op_key"?: string | null;
  "spend_reservation_id"?: string | null;
  "unit"?: string | null;
  "usage_record_id"?: string | null;
}

export interface CreditPrice {
  "currency": string;
  "micropaisa": number;
  "status": "EXAMPLE" | "OWNER_SET";
  "version": number;
}

export interface CreditPriceBookOut {
  "audience": "internal" | "client";
  "brand_id": string;
  "credit_definition": Record<string, unknown>;
  "items": CreditPriceEntryOut[];
  "synthetic"?: true;
}

export interface CreditPriceChangeCreate {
  "effective_from": UtcTimestamp;
  "rate_microcredits"?: number | null;
  "rate_status": "SYNTHETIC" | "PENDING_OWNER";
  "rollback_to_version"?: number | null;
  "supplier_cost_microcredits"?: number | null;
  "unit_key": string;
}

export interface CreditPriceEntryOut {
  "approval_decision"?: string | null;
  "commercial"?: false;
  "effective_from"?: string | null;
  "entry_id"?: string | null;
  "gross_spread"?: Record<string, unknown> | null;
  "rate_microcredits"?: number | null;
  "rate_status": string;
  "supplier_cost_microcredits"?: number | null;
  "supplier_cost_visibility"?: string;
  "synthetic"?: true;
  "unit_key": string;
  "version": number;
}

export interface CreditReconciliationOut {
  "auto_fixed"?: false;
  "brand_id": string;
  "discrepancies": CreditDiscrepancyOut[];
  "entry_count": number;
  "state": string;
  "sums": Record<string, number>;
  "synthetic"?: true;
}

export interface CreditReservationOut {
  "amount_microcredits": number;
  "closed_at"?: string | null;
  "created_at"?: string | null;
  "idempotency_key": string;
  "release_reason"?: string | null;
  "reservation_id": string;
  "settled_microcredits"?: number | null;
  "spend_reservation_id"?: string | null;
  "state": string;
  "synthetic": boolean;
  "usage_record_id"?: string | null;
}

export interface CreditRunCreate {
  "brand_id"?: string | null;
  "note"?: string | null;
  "operations"?: CreditOperationCreate[];
  "price_changes"?: CreditPriceChangeCreate[];
  "trigger"?: "scheduled_reconciliation" | "usage_event" | "price_change_request" | "authorized_request";
}

export interface CreditRunList {
  "items": CreditRunResult[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface CreditRunResult {
  "activated"?: false;
  "approval_decision"?: string | null;
  "approval_id"?: string | null;
  "billed"?: false;
  "created_at"?: string | null;
  "execution_id": string;
  "failure_code"?: string | null;
  "failure_message"?: string | null;
  "findings"?: (Record<string, string>)[];
  "held"?: string[];
  "ledger_results"?: (Record<string, unknown>)[];
  "price_book_decision"?: string | null;
  "price_errors"?: string[];
  "proposed_versions"?: (Record<string, unknown>)[];
  "reconciliation_state"?: string | null;
  "review_decision"?: string | null;
  "spec_workflow_id"?: string | null;
  "status": string;
  "synthetic"?: true;
  "wallet_of"?: "client" | "test";
}

export interface CreditWalletOut {
  "available_microcredits"?: number | null;
  "billed"?: false;
  "brand_id": string;
  "consumed_microcredits"?: number | null;
  "created_at"?: string | null;
  "granted_microcredits"?: number | null;
  "open_holds"?: CreditOpenHoldOut[];
  "open_reservations"?: number;
  "price_version"?: number | null;
  "reserved_microcredits"?: number | null;
  "stop"?: string | null;
  "synthetic"?: true;
  "wallet_exists": boolean;
  "wallet_of"?: "client" | "test";
  "work"?: CreditWorkPriceOut[];
}

export interface CreditWorkPriceOut {
  "microcredits"?: number | null;
  "name": string;
  "unit": string;
}

export interface CreditsCorrect {
  "microcredits": number;
  "reason": string;
}

export interface CreditsGive {
  "ends_at"?: UtcTimestamp | null;
  "kind": "promotional" | "manual";
  "microcredits": number;
  "reason": string;
}

export interface CreditsRefund {
  "microcredits": number;
  "reason": string;
}

export interface Criterion {
  "high": string;
  "key": string;
  "label": string;
  "low": string;
  "question": string;
}

export interface CtaDestinationIn {
  "cta_id": string;
  "regulated_destination"?: boolean;
}

export interface CtaIntent {
  "cta_id": string;
  "destination_id": string;
  "destination_intent": "informational" | "navigational" | "commercial";
  "stage_id": string;
}

export interface CtaSpec {
  "account_feature_eligible"?: boolean | null;
  "cta_id": string;
  "disclosed"?: boolean;
  "disclosure_required"?: boolean;
  "form_fields"?: string[];
  "label": string;
  "surface"?: "end_screen" | "related_video" | "profile_link" | "description" | null;
  "url": string;
  "video_format"?: "short" | "long" | null;
}

export interface Cue_Input {
  "chars_per_second": number;
  "end_s": number;
  "index": number;
  "lines": string[];
  "start_s": number;
}

export interface Cue_Output {
  "end_ms": number;
  "index": number;
  "lines": string[];
  "start_ms": number;
}

export interface CutCheck {
  "key": string;
  "ok": boolean;
  "text": string;
}

export interface CutWindow {
  "end_ms": number;
  "key": string;
  "start_ms": number;
}

export interface DataRequest {
  "compared_with"?: string;
  "market"?: boolean;
  "measure": string;
  "rows": DataRow[];
  "shape": "trend" | "compare" | "snapshot";
  "source": DataSource;
  "title": string;
  "unit": "INR" | "percent" | "points" | "count";
}

export interface DataRow {
  "label": string;
  "previous"?: number | null;
  "value": number;
}

export interface DataSource {
  "as_of": string;
  "as_of_time"?: string;
  "basis": "licensed_feed" | "official_publication" | "client_records" | "sample";
  "name": string;
  "reference"?: string;
}

export interface DataUseIn {
  "approval_ref"?: string | null;
  "kind": "prompt_context" | "analytics_aggregate" | "client_data_to_provider" | "cross_brand_memory";
  "use_id": string;
}

export interface DayItem {
  "conflicts": StepConflict[];
  "due": string | null;
  "gaps": string[];
  "goal": string;
  "kind": "step" | "goal" | "launch";
  "metric": string;
  "owner": string | null;
  "owner_name": string | null;
  "ref": string;
  "state": "open" | "late" | "this_week" | "later" | "stopped";
  "target": number | null;
  "title": string;
  "waits_for": string[];
}

export interface DayNews {
  "claim": string;
  "day": string;
  "expires_at": string;
  "observed_at": string;
  "run_id": string;
  "seen_by": string[];
  "signal_id": string;
  "topic": string;
}

export interface DayPlan {
  "day": string;
  /** how many of its steps were done by the end of that day */
  "done": number;
  "items": DayItem[];
  "kept_at": string;
  "kept_by": string;
  "steps": number;
  "version": number;
}

export interface DayPlans {
  "brand_id": string;
  "days": DayPlan[];
  /** false: nothing changed since the last one */
  "kept": boolean | null;
  "today": string;
}

export interface Deciding {
  /** the caller's account may decide; never about a piece they made themselves */
  "may_decide": boolean;
  /** people of the client's team with one of these roles; null: not told here */
  "people": number | null;
  /** the roles that may decide */
  "roles": string[];
}

export interface DecisionAdvice {
  "because": string[];
  "headline": string;
  "option": "approve" | "look" | "wait" | "request_revision" | "reject" | null;
}

export interface DecisionBinding {
  "asset_hash": string | null;
  "brand": string | null;
  /** when an earlier decision about it became invalid */
  "changed_since": string | null;
  "client": string | null;
  "files": number | null;
  "piece_version": number | null;
  "property": string | null;
  "version": number;
}

export interface DecisionCard {
  "approval_id": string;
  "bound_to": DecisionBinding;
  "content_id": string | null;
  "deadline": DecisionDeadline;
  "decided_by": string | null;
  /** about this piece first, then the last ones of the brand */
  "earlier": EarlierDecision[];
  "effect": string;
  "evidence": DecisionPoint[];
  "for_publication": boolean;
  "group": "content" | "draft" | "working_step";
  "note": string | null;
  "nothing_happened": string;
  /** what happens with the piece at this moment */
  "now": DecisionNow | null;
  "options": DecisionOption[];
  "owner": DecisionOwner;
  "recommendation": DecisionAdvice;
  "requested_at": string;
  "requested_by": string;
  "risk": DecisionRisk;
  "signatures": DecisionSignatures;
  "state": "open" | "approved" | "rejected" | "withdrawn" | "expired" | "superseded";
  "state_reason": string;
  "tenant_id": string;
  /** all the words of a draft that has no page of its own */
  "text"?: string | null;
  "title": string;
  "uncertainty": string[];
  "worst": "ok" | "warn" | "bad" | "unknown";
}

export interface DecisionDeadline {
  "assigned": string | null;
  "expires_at": string | null;
  "planned_for": string | null;
}

export interface DecisionIn {
  "brand_id"?: string | null;
  "reason": string;
  "verdict": "approved" | "rejected";
}

export interface DecisionNow {
  "detail": string;
  "label": string;
}

export interface DecisionOption {
  "allowed": boolean;
  "effect": string;
  "key": "approve" | "approve_for_publication" | "request_revision" | "reject" | "wait";
  "label": string;
  "reason": string | null;
  "undo": string;
}

export interface DecisionOwner {
  "assignment": WorkAssignment | null;
  /** people who may decide this one */
  "people": WorkPerson[];
}

export interface DecisionPoint {
  "detail": string;
  "key": string;
  "label": string;
  "link": string | null;
  "state": "ok" | "warn" | "bad" | "unknown";
}

export interface DecisionRisk {
  "because": string[];
  "level": "low" | "medium" | "high";
}

export interface DecisionSignatures {
  "have": number;
  "missing": string[];
  "needed": number;
}

export interface DecisionSummary {
  "approval_level": string | null;
  "approval_reasons": string[];
  "missing_context": string[];
  "reason_codes": string[];
  "strategy_refs": string[];
  "summary": string;
  "topic": string | null;
  "topic_reason": string | null;
  "workflow_id": string | null;
  "workflow_name": string | null;
}

export interface DefinitionCheck {
  "automation_id"?: string | null;
  "brand_id": string;
  "definition": Record<string, unknown>;
}

export interface DeletionDecision {
  "approve": boolean;
  "reason": string;
  /** null: not decided; the records stay */
  "records_kept_to"?: string | null;
  "waiting_days"?: number;
}

export interface DeletionPreview {
  "files_elsewhere": number;
  "folders": number;
  "loss_confirmed": boolean;
  /** one person said that these files are lost for good; a second one has to confirm it */
  "loss_stated": LossSaid | null;
  /** places that should hold files of the client and show none of them */
  "missing": MissingFiles[];
  "problems": Problem[];
  "request_id": string;
  "rows": number;
  "tables": Record<string, number>;
  "undecided": Record<string, number>;
}

export interface DeletionRequest {
  "legal_hold"?: boolean;
  "record_id": string;
  "retention_until"?: string | null;
}

export interface DeliveryApiResponse {
  "approval_effect"?: "NONE";
  "asset"?: RenderedAsset | null;
  "probe": Record<string, unknown> | null;
  "profile": CodecProfile | null;
  "publish"?: "BLOCKED";
  "reason": string;
  "source_asset_sha256": string;
  "status": "RENDERED" | "RENDERED_WITH_ISSUES" | "RENDERER_UNAVAILABLE" | "FAILED" | "INPUT_INVALID";
  "synthetic"?: true;
}

export interface DeliveryBody {
  "asset_sha256": string;
  "brand_id"?: string | null;
  "profile_id"?: "vp9_opus_webm" | "av1_opus_webm" | null;
}

export interface DepartmentCost {
  "costs": CostSum;
  "department": string;
}

export interface DerivedBody {
  "choices"?: DerivedChoice[];
  "cut"?: DerivedCut | null;
  "most_seconds"?: number | null;
  "parts"?: DerivedPart[];
  "points"?: number[];
  "seconds"?: number | null;
  "subtitles"?: string | null;
  "terms"?: DerivedTerm[];
  "translator"?: string | null;
  "words"?: Record<string, string>;
}

export interface DerivedChoice {
  "heading": string;
  "number": number;
  "seconds": number;
}

export interface DerivedCut {
  "checks": CutCheck[];
  /** video, srt, vtt, poster: content hashes */
  "files": Record<string, string>;
  "film_sha256": string;
  "synthetic": boolean;
  "windows": CutWindow[];
}

export interface DerivedDecisionIn {
  "accept": boolean;
  "note": string;
  "revision": number;
}

export interface DerivedGuide {
  "language": string;
  "name": string;
  "text": string;
}

export interface DerivedLine {
  "key": string;
  "label": string;
  "text": string;
}

export interface DerivedPart {
  "key": string;
  "label": string;
  "seconds": number;
  "text": string;
}

export interface DerivedTerm {
  "source": string;
  "target": string;
}

export interface DerivedVersion {
  "body": DerivedBody;
  "content_id": string;
  "content_version": number;
  "created_at": string;
  "decide_blocked": string | null;
  "decided_at": string | null;
  "decided_by": string | null;
  "decision_note": string | null;
  "derived_id": string;
  "kind": "translation" | "short";
  "language": string;
  "language_label": string;
  "made_by": string;
  "outdated": boolean;
  "piece_sha256": string;
  "problems": string[];
  "request_id": string | null;
  "revision": number;
  "state": "draft" | "accepted" | "rejected";
}

export interface DerivedView {
  "can_change": boolean;
  "content_id": string;
  /** the guides of the brand for the region of this piece, one per language */
  "guides": DerivedGuide[];
  "language": string;
  "languages": KeyLabel[];
  "lines": DerivedLine[];
  "sample": boolean;
  "short_choices": DerivedChoice[];
  "short_reason": string | null;
  "shorts": DerivedVersion[];
  "translations": DerivedVersion[];
  "why_not": string | null;
  /** per language: the terms of the brand from its accepted translations */
  "word_lists": Record<string, DerivedTerm[]>;
}

export interface DesignAsk {
  "background"?: "auto" | "studio" | "category_place" | "motion_graphics" | "brand_colour";
  "calc_inputs"?: Record<string, number> | null;
  "calc_kind"?: string | null;
  "format"?: "faceless_short" | "presenter_short" | "hybrid_short" | "motion_graphic" | "longform_education" | "carousel" | "educational_graphic" | "social_static" | "financial_infographic" | "youtube_thumbnail" | null;
}

export interface DesignOutput {
  "assets": AssetSpec[];
  "checks": Record<string, boolean>;
  "design_sha256": string;
  "image_prompts": ImagePrompt[];
  "layouts": SlideLayout[];
  "note"?: string;
  "rendered"?: false;
  "selected_version_id": string;
  "selection_reason": string;
  "versions": DesignVersion[];
}

export interface DesignVersion {
  "background": string;
  "colors": Record<string, string>;
  "contrast_ok": boolean;
  "label": string;
  "min_contrast": number;
  "version_id": string;
}

export interface DestinationDecision {
  "decision": "approve" | "refuse" | "withdraw";
  "expected_version": number;
  "note"?: string | null;
}

export interface DestinationIn {
  "label": string;
  "purpose": "website" | "article" | "contact_form" | "community" | "shop" | "booking" | "other";
  "url": string;
}

export interface DestinationOut {
  /** what an approval of this address holds for, in words */
  "covers": string;
  "decided_at": string | null;
  "decided_by": string | null;
  "destination_id": string;
  "label": string;
  /** may this signed-in person approve (confirm, activate) this record now */
  "may_decide"?: boolean;
  "note": string | null;
  "proposed_at": string;
  "proposed_by": string;
  "purpose": "website" | "article" | "contact_form" | "community" | "shop" | "booking" | "other";
  "state": "proposed" | "approved" | "refused" | "withdrawn";
  "url": string;
  "version": number;
  /** why not: nothing waits for a decision (NOT_OPEN), another role decides (ROLE), it is this person's own work, also under another account (OWN_WORK), this person started the check that proposed it (STARTED_REPAIR), the account is not connected (NOT_CONNECTED), its test did not pass (NOT_READY), it does not belong to the property this person is limited to (OTHER_PROPERTY) */
  "why_not"?: "NOT_OPEN" | "ROLE" | "OWN_WORK" | "STARTED_REPAIR" | "NOT_CONNECTED" | "NOT_READY" | "OTHER_PROPERTY" | null;
}

export interface DigestChangeIn {
  "brand_id": string;
  "closing"?: string | null;
  "intro"?: string | null;
  "pages"?: string[];
  /** empty: all approved news of the day */
  "picks"?: NewsPick[];
  "revision": number;
}

export interface DigestIn {
  "brand_id": string;
  "closing"?: string | null;
  "day": string;
  "intro"?: string | null;
  "pages"?: string[];
  /** empty: all approved news of the day */
  "picks"?: NewsPick[];
}

export interface Direction {
  "delivery"?: "steady" | "natural" | "expressive";
  "pace"?: "slower" | "normal" | "faster";
  "say"?: Say[];
}

export interface DocumentIn {
  "brand_id": string;
  "content": string;
  "domain"?: "general" | "brand" | "audience" | "performance" | "financial";
  "source_ref": string;
  "tags"?: string[];
  "title": string;
  "topic"?: string | null;
}

export interface DraftTestIn {
  "automation_id"?: string | null;
  "brand_id": string;
  "definition"?: Record<string, unknown> | null;
  "topic"?: string | null;
  "version"?: number | null;
}

export interface DraftTestOut {
  "automation_id": string | null;
  "brand_id": string;
  "ceiling_microcredits": number;
  "definition_sha256": string;
  "language": string | null;
  "pipeline": string;
  "providers": "mock";
  "published": false;
  "routing": Record<string, unknown> | null;
  "run_id": string;
  "run_status": string;
  "scheduled": false;
  "synthetic": true;
  "test_run": true;
  "topic": string;
  "trigger": "test";
  "version": number | null;
  "warnings": (Record<string, unknown>)[];
}

export interface DriftAckIn {
  "brand_id"?: string | null;
  "note"?: string | null;
  "scope_level"?: "brand" | "shared";
  "tenant_id"?: string | null;
}

export interface DriftAlertList {
  "alerts": DriftAlertOut[];
}

export interface DriftAlertOut {
  "acknowledged_at"?: string | null;
  "acknowledged_by"?: string | null;
  "alert_id": string;
  "auto_action": boolean;
  "brand_id"?: string | null;
  "created_at": string;
  "current": Record<string, unknown>;
  "method": string;
  "metric_key": string;
  "note"?: string | null;
  "reference": Record<string, unknown>;
  "severity": "warning" | "critical";
  "statistic": number;
  "status": "OPEN" | "ACKNOWLEDGED";
  "threshold": number;
  "window_key": string;
}

export interface DriftScanIn {
  "brand_id"?: string | null;
  "scope_level"?: "brand" | "shared";
  "tenant_id"?: string | null;
  "window_days"?: number;
}

export interface DriftScanOut {
  "alerts": DriftAlertOut[];
  "automatic_action": boolean;
  "brand_id": string;
  "checks": (Record<string, unknown>)[];
  "label": string;
  "tenant_id": string;
  "window_days": number;
}

export interface DrillIn {
  "drill_id": string;
  "environment": "sandbox" | "test_account" | "staging" | "production";
  "evidence_kind": "ci_log" | "manual" | "synthetic";
  "kind": "fault_restart" | "duplicate_publish" | "rate_limit" | "backup_restore" | "alert" | "rollback";
  "real_side_effect"?: boolean;
  "ref"?: string | null;
  "result": "PASS" | "FAIL" | "NOT_RUN";
}

export interface DryRunFunction {
  "function": "research" | "content" | "publishing" | "analytics" | "seo" | "website" | "cta";
  "label": string;
  "result": string;
  "wanted": boolean;
  "would_run": boolean;
}

export interface DryRunRoute {
  "account": string | null;
  "action": "publish" | "read_analytics" | "reply";
  "format": string;
  "mode": "off" | "manual" | "automatic";
  "platform": string;
  "result": string;
  "route_id": string;
}

export interface EarlierDecision {
  "approval_id": string;
  "approved": boolean;
  "at": string;
  "by": string;
  /** this decision is still the one in force; false: replaced, withdrawn or for an earlier version */
  "counts": boolean;
  "note": string | null;
  "same_piece": boolean;
  "title": string;
}

export interface EarlierPost {
  "job_id": string;
  "share": number;
  /** false: it may have gone out; its result is not known yet */
  "sure": boolean;
  "text": string;
  "went_out_at": string | null;
}

export interface EditIn {
  "call_to_action"?: string;
  "expected_version": number;
  "fence": number;
  /** for the reviewer: what was changed and why */
  "note"?: string | null;
  "text": string;
  "title": string;
}

export interface EffectiveRights {
  "expires_at": string | null;
  "reasons": string[];
  "sources": RightsSource[];
  "status": "CLEARED" | "BLOCKED";
  "uses": string[];
}

export interface ElevenLabsNextAction {
  "action": string;
  "order": number;
  "who": string;
}

export interface ElevenLabsReadiness {
  "checked_at": string;
  "checks": ElevenLabsReadinessCheck[];
  "missing": string[];
  "model_id"?: string | null;
  "network_calls"?: 0;
  "next_actions": ElevenLabsNextAction[];
  "provider"?: "elevenlabs";
  "ready": boolean;
  "real_execution": "DISABLED" | "ENABLED";
  "synthetic"?: true;
  "voices": Record<string, string>;
}

export interface ElevenLabsReadinessCheck {
  "check": string;
  "code"?: string | null;
  "detail": string;
  "status": "PASS" | "FAIL" | "NOT_CHECKED";
}

export interface EncodingQABody {
  "asset_sha256": string;
  "brand_id"?: string | null;
  "format": "short_video" | "long_video";
  "manifest_duration_ms"?: number | null;
  "workflow_id": "W08" | "W09";
}

export interface EndConfirmIn {
  "tenant_id": string;
}

export interface EndItem {
  "brand_id": string;
  "created_at": string;
  "ended_at"?: string | null;
  "ending_id": string;
  "item_id": string;
  "job_id": string;
  "observed_at": string | null;
  "outcome": "taken_down" | "renewed" | "never_public" | null;
  "platform": string;
  "platform_ref": string | null;
  "report_note": string | null;
  "reported_by": string | null;
  "settled_at": string | null;
  "settled_by": string | null;
  "state": "open" | "reported" | "settled";
  "tenant_id": string;
  "todo": "take_down_or_renew" | "find_out";
  "why"?: "expired" | "revoked" | null;
}

export interface EndReportIn {
  "note": string;
  "observed_at": UtcTimestamp;
  "outcome": "taken_down" | "renewed" | "never_public";
  "tenant_id": string;
}

export interface EndRunIn {
  "reason": string;
}

export interface EndingCredits {
  "ends_at": string;
  "kind": string | null;
  "microcredits": number;
}

export interface EndingList {
  "items": EndItem[];
  "sweep": GuardianPass;
  /** posts that have not started and wait */
  "waiting": WaitingPost[];
}

export interface EndsItem {
  "brand_id": string | null;
  "days_left": number;
  "ends_at": string;
  "key": string;
  "kind": string;
  "kind_label": string;
  /** the last day it works, in UTC */
  "last_day": string;
  "name": string;
  "note": string | null;
  /** the page where it is renewed; null: only the platform team can */
  "page": string | null;
  "state": "ok" | "warning" | "critical" | "unknown";
  /** what stops when it has ended */
  "stops": string;
  "tenant_id": string;
  /** who renews it; the system never does */
  "who": string;
  "words": string;
}

export interface EndsList {
  "at": string;
  "days": number;
  "items": EndsItem[];
  "no_end_known": EndsUnknown[];
  /** so many days before the end a warning is given, each once */
  "steps": number[];
}

export interface EndsUnknown {
  "brand_id": string | null;
  "kind": string;
  "kind_label": string;
  "name": string;
  "page": string | null;
  "tenant_id": string;
  "why": string;
}

export interface EngineBackIn {
  "brand_id": string;
  "execution_id": string;
  "reason": string;
}

export interface EngineChange {
  "applied": boolean;
  "at": string;
  /** this change is the last one and still in force */
  "can_go_back": boolean;
  "execution_id": string;
  "from_value": string;
  "id": string;
  "own_before"?: string | null;
  /** how much less one order (of a moving scene: one second) cost, in percent */
  "saving_pct": number;
  "setting": "narration" | "speech_model" | "pictures" | "broll";
  /** only for the change that is in force */
  "since"?: SinceChange | null;
  "taken_back"?: TakenBack | null;
  "to_value": string;
  "why": string;
}

export interface EngineCheck {
  "check": "engine" | "right" | "account" | "price" | "money" | "words";
  "detail": string;
  "ok": boolean;
}

export interface EngineComparison {
  "comparison_id": string;
  "state": "ready" | "not_open" | "fewer_approved" | "not_cheaper" | "not_measured" | "not_enough_runs" | "nothing_to_compare" | "tried_and_worse" | "worse_since_the_change";
  "text": string;
}

export interface EngineLine {
  "approved": number;
  "charged_microcredits"?: number | null;
  "charged_per_order_microcredits"?: number | null;
  "comparable": boolean;
  "delivered": number;
  "failed": number;
  "first_at": string;
  "last_at": string;
  "model_id"?: string | null;
  "note": string;
  "operation": string;
  "orders": number;
  "pieces": number;
  "practice": boolean;
  "provider_id": string;
  "rejected": number;
  "reviewed": number;
  "sent_back": number;
  "unclear": number;
  "usual_ms"?: number | null;
}

export interface EngineOption {
  "approved_after_pct": number;
  "approved_before_pct": number;
  "charged_after_microcredits": number | null;
  /** null: what a supplier charges is not told to a client */
  "charged_before_microcredits": number | null;
  "from_value": string;
  "id": string;
  /** what the two charges below are for */
  "per": "order" | "second";
  "reviewed_after": number;
  "reviewed_before": number;
  /** how much less one order (of a moving scene: one second) cost, in percent */
  "saving_pct": number;
  "setting": "narration" | "speech_model" | "pictures" | "broll";
  "state": "ready" | "not_open" | "fewer_approved" | "tried_and_worse";
  "to_value": string;
  "usual_after_ms": number | null;
  /** the usual time from the order to the file */
  "usual_before_ms": number | null;
}

export interface EngineReport {
  "end": string;
  "items": EngineWork[];
  "start": string;
}

export interface EngineResults {
  "brand_id": string;
  "changes": EngineChange[];
  "enough": number;
  "lines": EngineLine[];
  "options": EngineOption[];
}

export interface EngineRow {
  "checks_failed": number;
  "checks_passed": number;
  "cost_classes": ("reconciled" | "measured" | "estimated" | "unknown" | "not_charged" | "simulated")[];
  "engine": string;
  "failed": number;
  "few": boolean;
  "inr_micropaisa_per_success": number | null;
  "median_seconds": number | null;
  "orders": number;
  "pieces": number;
  "pieces_accepted": number;
  "pieces_refused": number;
  "repeats": number;
  "succeeded": number;
  "unclear": number;
  "usd_micro_per_success": number | null;
}

export interface EngineWork {
  "comparable": boolean;
  "engines": EngineRow[];
  "operation": string;
  "part": string | null;
}

export interface EntitlementsOut {
  "credit_allocation_microcredits": number;
  "max_accounts": number;
  "max_automations": number;
  "max_brands": number;
  "max_concurrent_runs": number;
  "plan_id": string | null;
  "spend_limit_microcredits": number;
  "version": number;
}

export interface ErrorBody {
  "correlation_id": string;
  "details"?: Record<string, unknown> | null;
  "error_code": string;
  "message": string;
  "retryable"?: boolean;
}

export interface EstimateBefore {
  "came": number;
  "end": string;
  "high": number;
  "inside": boolean;
  "low": number;
  "start": string;
  "value": number;
}

export interface EstimateClip {
  "bound_seconds": number;
  "chars": number;
  "cost_bound_microcredits"?: number | null;
  "index": number;
}

export interface EvalAggregate {
  "checks_passed": number;
  "checks_total": number;
  "cost_microcredits": number | null;
  "cost_status": "NONE" | "KNOWN" | "ESTIMATED" | "UNKNOWN";
  "failure_classes": Record<string, number>;
  "fallbacks": number;
  "guard_findings": number;
  "input_units": number | null;
  "items": number;
  "latency_ms_max": number | null;
  "latency_ms_p50": number | null;
  "model_output_valid": number;
  "not_run": number;
  "output_units": number | null;
  "real_provider_calls": number;
  "requests": number;
  "schema_valid_rate": number | null;
}

export interface EvalItemReport {
  "cached_input_units"?: number | null;
  "charge_status": string | null;
  "checks": QualityCheck[];
  "complexity": string;
  "cost_microcredits": number | null;
  "cost_status": "NONE" | "KNOWN" | "ESTIMATED" | "UNKNOWN";
  "error_kind": string | null;
  "failure_class": string | null;
  "fallback_reason": string | null;
  "fallback_used": boolean;
  "gateway_reasons": string[];
  "guard_findings": string[];
  "input_units": number | null;
  "latency_ms": number | null;
  "model_id": string | null;
  "operation": string;
  "outcome": "MODEL_OUTPUT_VALID" | "FALLBACK" | "NOT_RUN";
  "output_units": number | null;
  "provider_id": string;
  "provider_request_refs"?: string[];
  "purpose": string;
  "reasoning_units"?: number | null;
  "requests": number;
  "schema_valid": boolean;
  "synthetic": boolean;
  "task_kind": string;
}

export interface EvalReport {
  "aggregate": EvalAggregate;
  "attribution": Record<string, string>;
  "brand_id": string | null;
  "created_at": string;
  "evidence_eligible": boolean;
  "gate_refusals": GateItem[];
  "items": EvalItemReport[];
  "kind": "brain_tasks" | "smoke";
  "max_microcredits": number | null;
  "mode": "mock" | "real";
  "notes"?: string[];
  "report_id": string;
  "requested_by": string;
  "run_id": string;
  "status": "COMPLETED" | "REFUSED" | "HALTED";
  "synthetic": boolean;
  "tenant_id": string;
}

export interface EvalReportSummary {
  "cost_microcredits": number | null;
  "cost_status": string;
  "created_at": string;
  "items": number;
  "kind": string;
  "mode": string;
  "model_output_valid": number;
  "real_provider_calls": number;
  "report_id": string;
  "requested_by": string;
  "status": string;
  "synthetic": boolean;
}

export interface EventKeepingIn {
  /** null: without end */
  "days": number | null;
  "person_name": string;
  "reason": string;
  "version": number;
}

export interface EventKeepingView {
  /** the duration that counts now; null: without end */
  "days": number | null;
  "events": number;
  "history": KeepingRecord[];
  "last_at": string | null;
  "last_text": string | null;
  /** recorded, but it does not count yet */
  "next": KeepingNext | null;
  "oldest_at": string | null;
  "version": number;
}

export interface EventRefusal {
  "automation_id": string;
  "brand_id": string;
  "reason": string;
}

export interface EventRun {
  "automation_id": string;
  "brand_id": string;
  "created": boolean;
  "run_id": string;
  "status": string;
  "temporal_workflow_id"?: string | null;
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

export interface EvidenceIn {
  "fence": number;
  /** what it shows */
  "note"?: string | null;
  /** what it is and who says it */
  "source": string;
  "url"?: string | null;
}

export interface EvidenceMethodOut {
  "description": string;
  "method": string;
}

export interface EvidenceRef {
  "item": string;
  "kind": "staging_actual" | "native_receipt" | "manual" | "synthetic";
  "ref": string | null;
  "synthetic": boolean;
}

export interface EvidenceTicketOut {
  "action": string;
  "metric": string;
  "ticket": string;
  "window": string[];
}

export interface ExampleIn {
  "brand_id": string;
  "content_id": string;
  "label": "good" | "bad";
  "why": string;
}

export interface ExampleOut {
  "content_id": string;
  "content_type": string;
  "created_at": string;
  "example_id": string;
  "label": "good" | "bad";
  "labelled_by": string;
  "title": string;
  "why": string;
}

export interface ExecutionGraphOut {
  "attempt": number;
  "automation_id": string | null;
  "brand_id": string;
  "client_view": boolean;
  "content_id": string | null;
  "correlation_id": string | null;
  "costs_visible": boolean;
  "created_at": string;
  "current": string[];
  "duration_ms": number | null;
  "edges": GraphEdge[];
  "error_code": string | null;
  "files": RunFile[];
  "id": string;
  "kind": "automation" | "production" | "workflow";
  "media_status": MediaStatus | null;
  "moving": boolean;
  "next": string[];
  "nodes": GraphNode[];
  "origin": "simulated" | "real_provider";
  "parent": RunLink | null;
  "production_run_id"?: string | null;
  "provider_hold"?: ProviderHoldOut | null;
  "revision": string;
  "stalled": boolean;
  "started_by": string | null;
  "state": "not_started" | "queued" | "running" | "waiting_dependency" | "waiting_approval" | "completed" | "failed" | "retrying" | "held" | "skipped" | "cancelled";
  "tenant_id": string;
  "test_run"?: boolean;
  "timeline": TimelineEntry[];
  "title": string;
  "totals": RunTotals | null;
  "unfinished"?: Unfinished | null;
  "updated_at": string;
  "workflow": string | null;
}

export interface ExecutionPage {
  "counts": StateCount[];
  "items": ExecutionRow[];
  "next_cursor": string | null;
}

export interface ExecutionRow {
  "attempt": number;
  "automation_id": string | null;
  "brand_id": string;
  "correlation_id": string | null;
  "created_at": string;
  "duration_ms": number | null;
  "error_code": string | null;
  "id": string;
  "kind": "automation" | "production" | "workflow";
  "origin": "simulated" | "real_provider";
  "parent": RunLink | null;
  "published_externally": boolean;
  "stalled"?: boolean;
  "state": "not_started" | "queued" | "running" | "waiting_dependency" | "waiting_approval" | "completed" | "failed" | "retrying" | "held" | "skipped" | "cancelled";
  "stored_status": string | null;
  "test_run": boolean;
  "title": string;
  "trigger": string | null;
  "updated_at": string;
  "workflow": string | null;
}

export interface ExecutionStepOut {
  "attempt"?: number | null;
  "capability_id": string;
  "role_id": string;
  "status": string;
  "step_id": string;
}

export interface Experiment {
  "account_id": string;
  "action_test"?: ActionTest | null;
  "brand_id": string;
  "created_at": string;
  "created_by": string;
  "events": ExperimentEvent[];
  "experiment_id": string;
  "format": string;
  "metric": string;
  "metric_label": string;
  "next_version"?: "A" | "B" | null;
  "pieces": ExperimentPiece[];
  "pieces_per_version": number;
  "proposal_id"?: string | null;
  "question": string;
  "result": ExperimentResult;
  "state": "waiting_for_approval" | "collecting" | "no_difference" | "difference" | "stopped" | "put_forward";
  "tenant_id": string;
  "variable": string;
  "variable_label": string;
  "version_a": string;
  "version_b": string;
  "window_days": number;
}

export interface ExperimentAccount {
  "account_id": string;
  "name": string;
}

export interface ExperimentChoice {
  "key": string;
  "label": string;
}

export interface ExperimentEvent {
  "at": string;
  "by": string;
  "kind": "approved" | "stopped" | "promoted";
  "note": string;
}

export interface ExperimentIn {
  "account_id": string;
  "brand_id": string;
  "format": string;
  "metric": string;
  "pieces_per_version": number;
  "question": string;
  "tenant_id"?: string | null;
  "variable": string;
  "version_a": string;
  "version_b": string;
  "window_days": number;
}

export interface ExperimentJob {
  "account_id": string;
  "format": string;
  "job_id": string;
  "practice": boolean;
  "title"?: string | null;
}

export interface ExperimentList {
  "accounts": ExperimentAccount[];
  "brand_id": string;
  "can_join": ExperimentJob[];
  "fewest_pieces": number;
  "items": Experiment[];
  "metrics": ExperimentChoice[];
  "tenant_id": string;
  "variables": ExperimentChoice[];
}

export interface ExperimentNoteIn {
  "brand_id": string;
  "note": string;
  "tenant_id"?: string | null;
}

export interface ExperimentPiece {
  "arm": "A" | "B";
  /** the last day that counts, YYYY-MM-DD */
  "counts_through"?: string | null;
  "job_id": string;
  "place": number;
  "practice": boolean;
  "published_on"?: string | null;
  "state": string;
  "title"?: string | null;
  /** from the platform's own report for exactly these days; null: not there */
  "value"?: number | null;
}

export interface ExperimentPieceIn {
  "brand_id": string;
  "job_id": string;
  "tenant_id"?: string | null;
}

export interface ExperimentResult {
  "better"?: "A" | "B" | null;
  "difference"?: number | null;
  "high"?: number | null;
  "low"?: number | null;
  "may_be_put_forward": boolean;
  "mean_a"?: number | null;
  "mean_b"?: number | null;
  "measured_a": number;
  "measured_b": number;
  "needed": number;
  "practice": boolean;
  "state": "collecting" | "no_difference" | "difference";
  "text": string;
}

export interface ExportIn {
  "with_files"?: boolean;
}

export interface ExportRequest {
  "assets": string[];
  "request_id": string;
  "requester_tenant": string;
  "subject_tenant": string;
}

export interface FFmpegCapabilities {
  "aac_encoder"?: boolean;
  "binary_name"?: string | null;
  "binary_sha256"?: string | null;
  "configure_flags"?: string[];
  "decoders"?: Record<string, boolean>;
  "enable_gpl"?: boolean;
  "enable_nonfree"?: boolean;
  "enable_version3"?: boolean;
  "filters"?: Record<string, boolean>;
  "h264_encoders_listed"?: string[];
  "h264_trials"?: Record<string, boolean>;
  "licence_class"?: "LGPL" | "GPL" | "NONFREE_NOT_REDISTRIBUTABLE" | "UNKNOWN";
  "licence_decision"?: "PENDING_OWNER";
  "path_source": "BN_FFMPEG_PATH" | "dev_wheel" | "none";
  "pcm_encoder"?: boolean;
  "policy"?: "any" | "lgpl_only";
  "reason": string;
  "selected_encoder_gpl"?: boolean | null;
  "selected_h264_encoder"?: string | null;
  "status": "AVAILABLE" | "RENDERER_UNAVAILABLE";
  "subtitle_burn_in"?: boolean;
  "synthetic"?: true;
  "version"?: string | null;
}

export interface FacebookCallbackBody {
  "code"?: string | null;
  "error"?: string | null;
  "state": string;
}

export interface FacebookChooseBody {
  "page_id": string;
}

export interface FacebookPage {
  "may_post": boolean;
  "name": string | null;
  "page_id": string;
}

export interface FacebookPages {
  "account_id": string;
  "choose_until": string;
  "pages": FacebookPage[];
  "session_id": string;
  "synthetic": boolean;
}

export interface FacebookPracticeBody {
  "state": string;
}

export interface FacebookPracticeView {
  "code": string;
  "state": string;
  "synthetic": true;
}

export interface FacebookStartBody {
  "redirect_uri"?: string | null;
  /** also ask for the permission to read the figures of posts */
  "with_figures"?: boolean;
}

export interface FacebookStartView {
  "account_id": string;
  "authorization_url": string;
  "expires_at": string;
  "purpose": "connect" | "reconnect";
  "redirect_uri": string;
  "scopes": string[];
  "session_id": string;
  "state": string;
  "synthetic": boolean;
  "transport": string;
}

export interface Fact {
  "name": string;
  "value": string;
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

export interface FamilyMember {
  "brand_id": string;
  "created_at": string;
  "execution_id": string;
  "kind": "production_run" | "workflow";
  "pipeline": string | null;
  "relation": "this" | "production_run" | "generation" | "delegated";
  "run_status": string | null;
  "state": "not_started" | "queued" | "running" | "waiting_dependency" | "waiting_approval" | "completed" | "failed" | "retrying" | "held" | "skipped" | "cancelled";
  "status": string;
  "tenant_id": string;
  "topic": string | null;
  "updated_at": string;
  "workflow_id": string | null;
}

export interface FeedApproval {
  "url": string;
}

export interface FeedState {
  "approved_at"?: UtcTimestamp | null;
  "may_approve": boolean;
  "sentence": string;
  "state": "ready" | "waiting" | "off" | "no_record" | "host_not_listed" | "no_address";
}

export interface FeedbackAverage {
  /** false: too few people to conclude anything */
  "enough": boolean;
  "key": string;
  "label": string;
  /** empty: nobody scored this point */
  "mean": number | null;
  "ratings": number;
}

export interface FeedbackCorrection {
  "at": string;
  "content_id": string;
  "part": string;
  "right": string;
  "wrong": string | null;
}

export interface FeedbackDecision {
  "at": string;
  "decision": string;
  "note": string | null;
}

export interface FeedbackEntry {
  "content_id": string;
  "content_type": string;
  "content_version": number;
  "correct_part": string | null;
  "correct_right": string | null;
  "correct_wrong": string | null;
  "created_at": string;
  "example": "good" | "bad" | null;
  "example_why": string | null;
  "feedback_id": string;
  "given_by": string;
  "made_by": FeedbackStep[];
  "piece_sha256": string;
  "practice": boolean;
  "run_id": string | null;
  "scores": Record<string, number>;
  "sources": string[];
  "verdict": "use" | "do_not_use" | null;
  "wish": string | null;
}

export interface FeedbackExample {
  "at": string;
  "content_id": string;
  "content_type": string;
  "label": "good" | "bad";
  "why": string;
}

export interface FeedbackIn {
  "correct_part"?: "title" | "words" | "picture" | "voice" | "captions" | "cta" | "other" | null;
  "correct_right"?: string | null;
  "correct_wrong"?: string | null;
  "example"?: "good" | "bad" | null;
  "example_why"?: string | null;
  "piece_sha256": string;
  "scores"?: Record<string, number>;
  "verdict"?: "use" | "do_not_use" | null;
  "version": number;
  "wish"?: string | null;
}

export interface FeedbackInstruction {
  "enough": boolean;
  "instruction": string;
  "overall": number | null;
  "ratings": number;
  "step": string;
}

export interface FeedbackLedTo {
  "ref": string | null;
  "state": "open" | "waiting" | "applied" | "closed" | "counted";
  "text": string;
  "to": string | null;
}

export interface FeedbackObservation {
  "at": string;
  "id": string;
  "kind": "change_request" | "rejection" | "approval_note" | "correction" | "wish" | "example";
  "piece": string;
  "practice": boolean;
  "said": string;
  "version"?: number | null;
}

export interface FeedbackRow {
  "about": "piece" | "reference" | "knowledge" | "instruction";
  "at": string;
  "id": string;
  "kind": string;
  "kind_text": string;
  "led_to": FeedbackLedTo;
  "practice": boolean;
  "ref": string | null;
  "said": string | null;
  "subject": string | null;
  "version": number | null;
  "yours": boolean;
}

export interface FeedbackStep {
  "agent": string | null;
  "instruction": string | null;
  "instruction_sha256": string | null;
  "kind": string | null;
  "model": string | null;
  "name": string | null;
  "prompt_sha256": string | null;
  "prompt_version": string | null;
  "provider": string | null;
  "step": string | null;
  "workflow": string | null;
}

export interface FeedbackSummary {
  "averages": FeedbackAverage[];
  "brand_id": string;
  "by_instruction": FeedbackInstruction[];
  "corrections": FeedbackCorrection[];
  "entries": number;
  "examples": FeedbackExample[];
  /** entries about practice pieces; they count nowhere else here */
  "practice": number;
  "wishes": FeedbackWish[];
}

export interface FeedbackView {
  "averages": FeedbackAverage[];
  "can_give": boolean;
  "content_id": string;
  /** approvals, rejections and change requests people gave on this piece */
  "decisions": FeedbackDecision[];
  "dimensions": KeyLabel[];
  "entries": FeedbackEntry[];
  "made_by": FeedbackStep[];
  "parts": KeyLabel[];
  "piece_sha256": string | null;
  "version": number;
  "why_not": string | null;
}

export interface FeedbackWish {
  "at": string;
  "content_id": string;
  "wish": string;
}

export interface FigureDefinition {
  "counts": string;
  "denominator"?: string | null;
  "label": string;
  "numerator"?: string | null;
  "permission"?: string | null;
  "refresh"?: string | null;
  "source_url": string;
  "split_by"?: string | null;
  "unit": string;
  "window": string | null;
}

export interface FigureDifference {
  /** weak: found among many looks, so chance may have made it; never a cause */
  "confidence": "firm" | "weak";
  "confidence_text": string;
  "format": string;
  "group": string;
  "jobs": string[];
  "key": string;
  "median_group": number;
  "median_others": number;
  "metric": string;
  "others": string;
  "pieces_group": number;
  "pieces_others": number;
  "question": string;
  "trait": "time" | "day" | "length" | "language";
  "trait_label": string;
}

export interface FilesLost {
  "person_name": string;
  "reason": string;
}

export interface FinanceReason {
  "code": string;
  "country": string | null;
  "text": string;
  "who": "owner" | "platform" | "client" | "writer";
}

export interface FinanceRecord {
  "decision": RecordDecision | null;
  /** a reminder; nothing stops before the end date */
  "ends_soon": boolean;
  "for_brand": string | null;
  "record_id": string;
  "state": "draft" | "authorized" | "ended" | "withdrawn";
  "state_label": string;
  /** CountryRules, PriceSource, InstrumentKind or Licence */
  "value": Record<string, unknown>;
  "version": number;
  "written_at": UtcTimestamp;
}

export interface FinanceRecordsOut {
  /** the kinds of instruments the program brings, with their limit in seconds */
  "built_in": Record<string, number>;
  "connected_sources": string[];
  "items": FinanceSubject[];
  "kind": "jurisdiction" | "market_data" | "asset_class" | "licence";
  "statement": string;
}

export interface FinanceSubject {
  "in_force": FinanceRecord | null;
  "newest": FinanceRecord;
  "state": "draft" | "authorized" | "ended" | "withdrawn";
  "state_label": string;
  "subject_key": string;
  "versions": FinanceRecord[];
}

export interface FinancialReviewIn {
  "expected_content_version": number;
  "reason": string;
}

export interface FinancialReviewOut {
  "approval_id": string;
  "content_version": number;
  "decision": "PENDING";
  "previous_decision": "GO";
  /** signatures for a publication still count; those of a rehearsal ended */
  "signatures_kept": boolean;
  "synthetic": true;
}

export interface FireList {
  "items": (Record<string, unknown>)[];
  "limit": number;
  "offset": number;
  "total": number;
}

export interface FocusedTask {
  "capability_id": string;
  "capability_name": string;
  "format": string;
  "page": string | null;
  "platforms": string[];
  "prefix": string | null;
  "role_id": string;
  "role_name": string;
  "start": "objective" | "evidence_run" | "page";
  "step": number;
  "workflow_id": string;
  "workflow_name": string;
}

export interface FocusedTaskList {
  "items": FocusedTask[];
  "synthetic": true;
}

export interface ForecastIn {
  "brand_id": string;
  "reason": string;
  "strategy_id": string;
  "tenant_id"?: string | null;
  "way": "as_planned" | "as_measured" | "later";
}

export interface FormatCount {
  "count": number;
  "format": string;
  "share": number;
}

export interface FormatDay {
  "day": string;
  "full": boolean;
  /** more is planned than may go out */
  "over": boolean;
  "planned": number;
  "published": number;
  /** a person holds the work order and may have posted it */
  "released": number;
}

export interface FormatLimit {
  "format": string;
  "per_day": number | null;
  "weekly_target": number | null;
}

export interface FormatSettingBody {
  "expected_version": number;
  "level": "main" | "regular" | "occasional";
  "per_day"?: number | null;
  "reason": string;
  "weekly_target"?: number | null;
}

export interface FormatSettingSaved {
  "version": number;
}

export interface FormatSettingView {
  "account_id": string;
  "account_name": string;
  "changed_at": string | null;
  "changed_by": string | null;
  "days": FormatDay[];
  "format": string;
  "level": "main" | "regular" | "occasional" | null;
  /** how many may go out on one day of the channel; null: no limit of its own */
  "per_day": number | null;
  "planned": number;
  "platform": string;
  "published": number;
  "reason": string | null;
  "timezone": string;
  "version": number;
  "weekly_target": number | null;
}

export interface FormatSettingsView {
  "end": string;
  "items": FormatSettingView[];
  "start": string;
}

export interface FormatsOut {
  "formats": (Record<string, unknown>)[];
  "refused": (Record<string, string>)[];
  "synthetic"?: boolean;
}

export interface FoundLater {
  "job_id": string;
  "piece": string | null;
  "results": number;
}

export interface FreshnessCount {
  "count": number;
  "freshness": string;
}

export interface FreshnessReport {
  "generated_at": UtcTimestamp;
  "rule": string;
  "sources": FreshnessSource[];
  "summary": FreshnessCount[];
}

export interface FreshnessSource {
  "age_seconds": number | null;
  "collector": string;
  "error_count": number;
  "fresh_within_seconds": number;
  "freshness": string;
  "interval_seconds": number;
  "last_collected_at": UtcTimestamp | null;
  "last_error_code": string | null;
  "last_run_status": string | null;
  "name": string;
  "schedule_state": string | null;
  "source_id": string;
  "source_type": string;
  "stale_after_seconds": number;
  "status": string;
}

export interface FunnelEvent {
  "count": number | null;
  "source": "search_console_export" | "owned_site_audit_export" | "manual" | "synthetic";
  "stage_id": string;
}

export interface FxIn {
  "as_of": UtcTimestamp;
  "example": boolean;
  "from_currency": string;
  "rate": number | string;
  "source_ref": string;
}

export interface FxRate {
  "as_of": string;
  "created_at": string;
  "example": boolean;
  "from_currency": string;
  "fx_id": string;
  "in_force": boolean;
  "rate": string | null;
  "recorded_by": string;
  "second": Second;
  "source_ref": string | null;
}

export interface Gate {
  "name": "evidence" | "current" | "wording" | "rights" | "repeat" | "rules";
  "outcome": "passed" | "open" | "failed";
  "why": string;
}

export interface GateChecklistIn {
  "checklist": string[];
  "evidence"?: EvidenceRef[];
  "gate": "T19" | "T47" | "T50" | "T51";
}

export interface GateItem {
  "code": string;
  "detail": string;
}

export interface GateItemOut {
  "code": string;
  "detail": string;
}

export interface GenerationActivationOut {
  "accounts_fresh": boolean;
  "accounts_read_at": UtcTimestamp | null;
  "checks": ActivationCheck[];
  "config_sha256": string | null;
  "ended": ActivationEnded | null;
  "environment": string | null;
  "in_force": ActivationRecord | null;
  "may_approve": boolean;
  "may_confirm": boolean;
  "may_end": boolean;
  "missing": SpendingMissing[];
  "most": ActivationMost;
  "open": boolean;
  /** the platform's own organization, into which the reviewer is invited */
  "organization": string;
  "owner_statement": string;
  "prices": ActivationPrice[];
  "review_statement": string;
  /** false on a development computer: there is nothing to open */
  "server": boolean;
  /** what this installation ever ordered; the limits count from there */
  "used": ActivationAmounts;
  /** approved, the reviewer has not confirmed it yet */
  "waiting": ActivationRecord | null;
  "why_not": string | null;
  "you": "owner" | "reviewer";
}

export interface GenerationBody {
  "automation_id"?: string | null;
  "avatar_id"?: string | null;
  "brand_id"?: string | null;
  "brief_id": string;
  "confirm_spend"?: boolean;
  /** the workflow execution this order belongs to */
  "execution_id"?: string | null;
  "max_images"?: number;
  /** the most this piece may cost */
  "max_microcredits": number;
  "presenter_voice_id"?: string | null;
  /** need id -> number of the paid replacement a person asks for */
  "retakes"?: Record<string, number>;
  /** language -> narration voice */
  "voice_ids"?: Record<string, string>;
}

export interface GenerationClip {
  "asset_sha256": string;
  "need_id": string;
  "role": "artwork" | "narration" | "presenter" | "b_roll" | "motion";
  "unit_id"?: string | null;
}

export interface GenerationCreditLine {
  "microcredits": number;
  "name": string;
  "quantity": number;
  "unit": string;
}

export interface GenerationCredits {
  "lines": GenerationCreditLine[];
  "microcredits": number | null;
  "problem"?: GenerationProblem | null;
}

export interface GenerationItem {
  "asset_sha256"?: string | null;
  "duration_ms"?: number | null;
  "max_microcredits"?: number | null;
  "model_id"?: string | null;
  "need_id": string;
  "provider_id": string;
  "reason"?: string;
  "replayed"?: boolean;
  "request_key"?: string | null;
  "required": boolean;
  "role": "artwork" | "narration" | "presenter" | "b_roll" | "motion";
  /** engine, reasons and what was passed over */
  "route"?: Record<string, unknown> | null;
  "status": "READY" | "DROPPED" | "FAILED" | "UNCERTAIN" | "RENDERING" | "NOT_SENT";
  "unit_id"?: string | null;
}

export interface GenerationOrigin {
  "asset_sha256"?: string | null;
  "brief_id": string;
  "execution_id"?: string | null;
  "need_id": string;
  "ordered_at": string;
  "ordered_by": string;
  "provider_id": string;
  "request_key": string;
  "role": "artwork" | "narration" | "presenter" | "b_roll" | "motion";
  "route": Record<string, unknown>;
}

export interface GenerationOrigins {
  "items": GenerationOrigin[];
  /** set for an internal test client: its media cannot be published */
  "label"?: string | null;
}

export interface GenerationOut {
  "approval_effect"?: "NONE";
  "brief_id": string;
  "clips": GenerationClip[];
  "items": GenerationItem[];
  "max_microcredits": number;
  "provider_media": Record<string, unknown>;
  "publish"?: "BLOCKED";
  "run_id": string;
  "selection": GenerationSelection;
  "status": "COMPLETE" | "INCOMPLETE";
  "stopped_by"?: string | null;
}

export interface GenerationPlanOut {
  "brief_id": string;
  "credits"?: GenerationCredits | null;
  "dropped": GenerationItem[];
  "max_microcredits": number;
  "network_calls"?: 0;
  "ok": boolean;
  "problems": GenerationProblem[];
  "requests": GenerationPlannedRequest[];
  "selection": GenerationSelection;
}

export interface GenerationPlannedRequest {
  "max_microcredits"?: number | null;
  "need_id": string;
  "prepared": boolean;
  "provider_id": string;
  "reason": string;
  "route"?: Record<string, unknown> | null;
}

export interface GenerationProblem {
  "code": string;
  "detail": string;
  "provider_id"?: string | null;
  "sample_id"?: string | null;
}

export interface GenerationProviderCost {
  "cost_microcredits": number;
  "provider_id": string;
}

export interface GenerationSelection {
  "artwork": string;
  "narration": string;
  "presenter": string;
  "presenter_audio": string;
}

export interface GenerationUsageItem {
  "asset_sha256"?: string | null;
  "brief_id": string;
  "cost_microcredits"?: number | null;
  "cost_status"?: string | null;
  "created_at": string;
  "execution_id"?: string | null;
  "kind": "picture" | "voice" | "clip" | "request";
  "model_id"?: string | null;
  "need_id"?: string | null;
  "provider_id": string;
  "reserved_microcredits"?: number | null;
  "role"?: "artwork" | "narration" | "presenter" | "b_roll" | "motion" | null;
  "route"?: Record<string, unknown> | null;
  "status": string;
  "units"?: number | null;
}

export interface GenerationUsageOut {
  "by_provider": GenerationProviderCost[];
  "cost_microcredits"?: number | null;
  "items": GenerationUsageItem[];
  /** set for an internal test client: its media cannot be published */
  "label"?: string | null;
  "note": string;
  "unsettled": number;
}

export interface GlossaryTerm {
  "source": string;
  "target": Record<string, string>;
}

export interface GraphEdge {
  "source": string;
  "state": "idle" | "active" | "taken";
  "target": string;
}

export interface GraphNode {
  "assets": number;
  "attempts"?: number | null;
  "child": RunLink | null;
  "cost_microcredits"?: number | null;
  "duration_ms": number | null;
  "finished_at": string | null;
  "group": string | null;
  "id": string;
  "kind": string;
  "label": string;
  "made_with"?: string | null;
  "origin": "real" | "simulated" | "none";
  "position": GraphPosition | null;
  "preview_sha256"?: string | null;
  "reason": string | null;
  "started_at": string | null;
  "state": "not_started" | "queued" | "running" | "waiting_dependency" | "waiting_approval" | "completed" | "failed" | "retrying" | "held" | "skipped" | "cancelled";
  "sub": string | null;
}

export interface GraphPosition {
  "x": number;
  "y": number;
}

export interface GrowthAccount {
  "account_id": string;
  "audience": AudienceEntry | null;
  "automatic": AutomaticFormat[];
  "last_day": string | null;
  "name": string;
  "platform": string;
  "rules"?: string | null;
  "withdrawn": AudienceWithdrawn | null;
}

export interface GrowthChannel {
  "channel_id": string;
  "label": string | null;
  "platform": string;
  "series": GrowthSeries[];
  "unknown": string[];
}

export interface GrowthPoint {
  "end_at": string;
  "reason": string | null;
  "run_id": string;
  "start_at": string;
  "value": number | null;
}

export interface GrowthReport {
  "active_clients": number;
  "applications": Applications;
  "costs": CostSum;
  "departments": DepartmentCost[];
  "end": string;
  "new_clients": number;
  "running_subscriptions": number;
  "shared_costs": ReportedCost[];
  "start": string;
  "subscription_events": Record<string, number>;
}

export interface GrowthSeries {
  "change": number | null;
  "channel_id": string;
  "days": number | null;
  "kind": string;
  "metric": string;
  "platform": string;
  "points": GrowthPoint[];
  "practice": boolean;
  /** the figure is about this country or region only; null: the whole channel */
  "region": string | null;
  "stands": boolean;
  "unit": string;
}

export interface GscRow {
  "clicks"?: number | null;
  "impressions"?: number | null;
  "key": string;
  "source": "search_console_export" | "owned_site_audit_export" | "manual" | "synthetic";
  "window": "before" | "after";
}

export interface GuardianAlert {
  "action": string;
  "alert_id": string;
  "brand_id": string | null;
  "detail": string;
  "first_seen_at": string;
  "kind": string;
  "last_seen_at": string;
  "level": string | null;
  "link": string | null;
  "notified_at": string | null;
  "notify_count": number;
  "occurrences": number;
  "resolution": string | null;
  "resolved_at": string | null;
  "resolved_by": string | null;
  "seen_at": string | null;
  "seen_by": string | null;
  "severity": "info" | "warning" | "critical";
  "source": string;
  "state": "open" | "resolved";
  "subject_id": string | null;
  "subject_type": string | null;
  "tenant_id": string;
  "title": string;
}

export interface GuardianAlertDetail {
  "action": string;
  "alert_id": string;
  "brand_id": string | null;
  "detail": string;
  "events": GuardianAlertEvent[];
  "first_seen_at": string;
  "kind": string;
  "last_seen_at": string;
  "level": string | null;
  "link": string | null;
  "notified_at": string | null;
  "notify_count": number;
  "occurrences": number;
  "resolution": string | null;
  "resolved_at": string | null;
  "resolved_by": string | null;
  "seen_at": string | null;
  "seen_by": string | null;
  "severity": "info" | "warning" | "critical";
  "source": string;
  "state": "open" | "resolved";
  "subject_id": string | null;
  "subject_type": string | null;
  "tenant_id": string;
  "title": string;
}

export interface GuardianAlertEvent {
  "actor": string;
  "at": string;
  "detail": Record<string, unknown>;
  "event": string;
}

export interface GuardianAlertList {
  "items": GuardianAlert[];
}

export interface GuardianConnection {
  "account_id": string;
  "brand_id": string;
  "code": string | null;
  /** null: the platform does not say when the permission ends */
  "ends_at": string | null;
  "name": string;
  "platform": string;
  "posts_wait": boolean;
  "renewed_at": string | null;
  "since": string;
  "state": "ok" | "warning" | "critical" | "unknown";
  "tenant_id": string;
  "test_connection": boolean;
  "text": string;
}

export interface GuardianConnectionList {
  "items": GuardianConnection[];
}

export interface GuardianIncident {
  "alert_id": string | null;
  "brand_id": string | null;
  "cause": "provider" | "connection" | "content" | "software" | "server" | "person" | "other" | null;
  "close_note": string | null;
  "closed_at": string | null;
  "closed_by": string | null;
  "incident_id": string;
  "opened_at": string;
  "opened_by": string;
  "pause_ref": string | null;
  "repair": string | null;
  "repair_proof": string | null;
  "repaired_at": string | null;
  "repaired_by": string | null;
  "scope_key": string;
  "scope_level": string;
  /** name of the client or brand; null: read the key */
  "scope_name"?: string | null;
  "severity": "warning" | "critical";
  "state": "open" | "repaired" | "closed";
  "tenant_id": string;
  "title": string;
  "what_happened": string;
  "work_stopped": boolean;
}

export interface GuardianIncidentDetail {
  "alert_id": string | null;
  "brand_id": string | null;
  "cause": "provider" | "connection" | "content" | "software" | "server" | "person" | "other" | null;
  "close_note": string | null;
  "closed_at": string | null;
  "closed_by": string | null;
  "events": GuardianAlertEvent[];
  "incident_id": string;
  "opened_at": string;
  "opened_by": string;
  "pause_ref": string | null;
  "repair": string | null;
  "repair_proof": string | null;
  "repaired_at": string | null;
  "repaired_by": string | null;
  "scope_key": string;
  "scope_level": string;
  /** name of the client or brand; null: read the key */
  "scope_name"?: string | null;
  "severity": "warning" | "critical";
  "state": "open" | "repaired" | "closed";
  "tenant_id": string;
  "title": string;
  "what_happened": string;
  "work_stopped": boolean;
}

export interface GuardianIncidentList {
  "items": GuardianIncident[];
}

export interface GuardianLink {
  "brand_id": string;
  "content": LinkContent;
  "last_check": LinkCheck | null;
  "may_be_published": boolean;
  "reason": string | null;
  "search": LinkSearch | null;
  "state": "healthy" | "unhealthy" | "not_checked";
  "tenant_id": string;
  "url": string;
}

export interface GuardianLinkList {
  "checks_enabled": boolean;
  "items": GuardianLink[];
}

export interface GuardianMeasurement {
  "detail": Record<string, unknown>;
  "measure": string;
  "measured_at": string;
  /** measured too long ago; its state is then unknown */
  "old": boolean;
  "source": string;
  "state": "ok" | "warning" | "critical" | "unknown";
  "subject": string;
  "unit": string;
  /** null: nobody could read it. A zero was measured */
  "value": number | null;
}

export interface GuardianOverview {
  "checks": GuardianPass;
  "measurements": GuardianMeasurement[];
  "open_alerts": Record<string, number>;
}

export interface GuardianPass {
  "at": string | null;
  "every_minutes": number;
  "failed": number | null;
  /** false: the checks do not run, so nothing on the pages is current */
  "running": boolean;
}

export interface GuardianRunList {
  "items": GuardianRunResult[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface GuardianRunResult {
  "applied"?: false;
  "approval_decision"?: string | null;
  "approval_id"?: string | null;
  "approval_level"?: string | null;
  "created_at"?: string | null;
  "execution_id": string;
  "failure_code"?: string | null;
  "failure_message"?: string | null;
  "from_records"?: boolean;
  "guardian_status"?: string | null;
  "p0"?: string[];
  "payload"?: string | null;
  "probed"?: false;
  "published"?: false;
  "recharged"?: false;
  "report"?: Record<string, unknown> | null;
  "restored"?: false;
  "spec_workflow_id"?: string | null;
  "status": string;
  "synthetic"?: true;
  "workflow"?: string | null;
}

export interface GuideIn {
  "audience"?: string | null;
  "brand_id"?: string | null;
  "formats"?: string[];
  "fresh_days"?: number | null;
  "newest"?: number | null;
  "node_id": string;
  "note"?: string | null;
  "restrictions"?: string[];
  "strategy"?: string | null;
  "terms"?: GuideTerm[];
  "visual"?: string | null;
}

export interface GuideOut {
  "format_kind": string;
  "guide": ReferenceGuide | null;
}

export interface GuideParts {
  "audience"?: string | null;
  "formats"?: string[];
  "fresh_days"?: number | null;
  "restrictions"?: string[];
  "strategy"?: string | null;
  "terms"?: GuideTerm[];
  "visual"?: string | null;
}

export interface GuideProposal {
  "brand_id"?: string | null;
  "entry_id": string;
  "left_out": number;
  "node_id"?: string | null;
  "parts": GuideParts;
  "taken": number;
  "title": string;
  "version": number;
}

export interface GuideTerm {
  "meaning": string;
  "term": string;
}

export interface GuideVersion {
  "created_at"?: string | null;
  "created_by": string;
  "note"?: string | null;
  "parts": GuideParts;
  "reviewed_by"?: string | null;
  "version": number;
}

export interface HTTPValidationError {
  "detail"?: ValidationError[];
}

export interface HandBackIn {
  "fence": number;
  /** what the person saw */
  "note": string;
  "outcome": "go_on" | "stop";
}

export interface HandOverBody {
  "account_id": string;
  "approval_id": string;
}

export interface HandOverList {
  "items": HandOverPiece[];
}

export interface HandOverPiece {
  "account_id": string;
  "account_name": string;
  "approval_id": string;
  "planned": string | null;
  "ready": boolean;
  "title": string;
  "why": string | null;
}

export interface HandedBack {
  "decided": number;
  "productions": number;
  "runs": number;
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

export interface HealthFigure {
  "before": number | null;
  "ended": number;
  "good": number;
  "value": number | null;
}

export interface HealthResponse {
  "checked_at": UtcTimestamp;
  "database": string | null;
  "live_publishing"?: false;
  "objectstore": string | null;
  "paid_usage"?: false;
  "production"?: "HOLD";
  "service": string;
  "spend_cap_minor"?: 0;
  "status": "ok" | "degraded";
  "synthetic"?: true;
  "temporal": string | null;
  "watchdog_last_seen": string | null;
  "worker_heartbeat": string | null;
}

export interface HeldPart {
  /** the provider did not answer, or the part was not ordered any more */
  "because": "unavailable" | "not_ordered";
  "part": string;
  "provider_id": string | null;
  "unit_id": string | null;
}

export interface HeldPieceOut {
  "created_at": string;
  "execution_id": string;
  "status": string;
  "title"?: string | null;
}

export interface Helped {
  "how": "reported" | "by_hand" | "practice";
  /** results that count for another piece and came through this one before */
  "results": number;
}

export interface HelpedBy {
  "how": "reported" | "by_hand" | "practice";
  "journey": string;
  "name": string;
  "results": number;
}

export interface HistoryHeld {
  "ai_use": "unknown" | "refused";
  "source_id": string;
}

export interface HistoryPoint {
  "end_at": string;
  "run_id": string;
  "start_at": string;
  "value": number;
}

export interface HistorySeries {
  "covers": string;
  "kind": string;
  "metric": string;
  "points": HistoryPoint[];
  "practice": boolean;
  "region"?: string | null;
  "source_id": string;
  "unit": string;
}

export interface HistorySignal {
  "expires_at": string;
  "in_force": boolean;
  "observed_at": string;
  "practice": boolean;
  "run_id": string;
  "source_id": string;
  "topic": string;
}

export interface HoldIn {
  "lifts"?: string | null;
  "person_name": string;
  "reason": string;
}

export interface HoldList {
  "complete": boolean;
  "items": HoldOut[];
  "total": number;
}

export interface HoldOut {
  "assignment": WorkAssignment | null;
  "brand_id": string | null;
  "brand_name": string | null;
  "client_name": string | null;
  "content_id": string;
  "hours": number;
  "label": string;
  "reason": string;
  "required_action": string | null;
  "since": string | null;
  "status": string;
  "tenant_id": string;
  "title": string;
}

export interface IdpReadiness {
  "checks"?: ReadinessCheck[] | null;
  "env"?: string | null;
  "missing"?: string[] | null;
  "status": string;
}

export interface ImageGenerateBody {
  "brand_id"?: string | null;
  "image": ImageTask;
  "provider_id"?: string;
  "submit"?: boolean;
}

export interface ImageGenerateResponse {
  "asset"?: Record<string, unknown> | null;
  "asset_is_mock": boolean;
  "decision": string;
  "error_kind"?: string | null;
  "ingested"?: Record<string, unknown> | null;
  "note"?: string | null;
  "operation": "image";
  "prepared": string;
  "presented_as": string;
  "provider_generated_pixels": boolean;
  "reason"?: string | null;
  "spec_sha256"?: string | null;
  "synthetic": boolean;
  "task_id": string;
  "used_in_render": false;
}

export interface ImagePrompt {
  "adapter"?: null;
  "aspect": string;
  "box": Box;
  "executed"?: false;
  "negative_prompt": string[];
  "prompt": string;
  "prompt_id": string;
  "reason"?: string;
  "slide_no": number;
  "status"?: "PREPARED_NOT_EXECUTED";
}

export interface ImageRow {
  "alt"?: string | null;
  "bytes"?: number | null;
  "caption"?: string | null;
  "licensed"?: boolean | null;
  "src": string;
}

export interface ImageTask {
  "brief": string;
  "height": number;
  "n"?: number;
  "purpose"?: "thumbnail" | "cover" | "feed_visual" | "scene_still";
  "quality"?: "low" | "medium" | "high";
  "task_id": string;
  "width": number;
}

export interface IncidentAckIn {
  "incident_id": string;
  "reason": string;
}

export interface IncidentAckList {
  "items": IncidentAckOut[];
}

export interface IncidentAckOut {
  "acknowledged_at": string;
  "acknowledged_by": string;
  "incident_id": string;
  "kind": string;
  "opened_at": string;
  "reason": string;
  "service_id": string;
  /** whether the service was working again when it was acknowledged */
  "service_recovered": boolean;
}

export interface IncidentIn {
  "alert_id"?: string | null;
  /** the brand, platform or provider */
  "scope_key"?: string | null;
  "scope_level": "global" | "tenant" | "brand" | "platform" | "provider";
  "severity": "warning" | "critical";
  "tenant_id"?: string | null;
  "title": string;
  "what_happened": string;
}

export interface IncidentReasonIn {
  "reason": string;
  "tenant_id": string;
}

export interface IncidentRepairIn {
  "cause": "provider" | "connection" | "content" | "software" | "server" | "person" | "other";
  /** how one sees that it works again */
  "proof": string;
  /** what was repaired */
  "repair": string;
  "tenant_id": string;
}

export interface IngestOut {
  "approval_state": string;
  "brand_id": string;
  "chunk_ids": string[];
  "duplicates": number;
}

export interface InheritedDecision {
  "change_record"?: string | null;
  "changed"?: boolean;
  "decision_id": string;
  "mapped_to": string[];
  "rollback_tested"?: boolean | null;
}

export interface InheritedDecisionItem {
  /** null: not decided here */
  "decided_at": string | null;
  "decision": OwnerDecisionRecord | null;
  "earlier": OwnerDecisionRecord[];
  /** its number in the specification, whose text is not part of this software */
  "item_id": string;
  "item_sha256": string;
  "named_at": string | null;
  /** null: nobody is named */
  "owner_name": string | null;
  "recordable": boolean;
  /** the role the specification makes answerable for the closing of these decisions */
  "role": string;
  "set": "inherited" | "founder" | "team";
  /** fixed: the specification itself settled it */
  "state": "open" | "decided" | "fixed";
}

export interface InheritedDecisionList {
  "items": InheritedDecisionItem[];
  "not_named": number;
  "open": number;
  "total": number;
}

export interface InsightDecisionIn {
  "brand_id": string;
  "decision"?: "set_aside" | "taken_up_again";
  "insight_key": string;
  "reason": string;
  "tenant_id"?: string | null;
}

export interface InsightEvidence {
  "at": string;
  "id": string;
  "kind": string;
  "piece": string;
  "practice": boolean;
  "version"?: number | null;
}

export interface InsightProposeIn {
  "brand_id": string;
  "insight_key": string;
  "rationale"?: string | null;
  "tenant_id"?: string | null;
  /** the guidance in your own words; empty: as it was said */
  "text"?: string | null;
}

export interface InsightSetAside {
  "at": string;
  "by": string;
  "reason": string;
}

export interface InstrumentKind {
  /** how old a market price may be when a signal goes out */
  "fresh_seconds": number;
  "name": string;
}

export interface InstrumentSave {
  /** false: a draft that counts for nothing */
  "confirm": boolean;
  "ends_on"?: string | null;
  "full_name"?: string | null;
  "value": InstrumentKind;
}

export interface IntelligenceDashboard {
  "active_sources"?: number;
  "active_trends"?: number;
  "briefs_generated"?: number;
  "collections_last_24h"?: number;
  "competitor_count"?: number;
  "failed_collections_last_7d"?: number;
  "freshness_counts"?: Record<string, number>;
  "items_last_24h"?: number;
  "items_last_7d"?: number;
  "items_total"?: number;
  "quarantined_items"?: number;
  "sentiment_distribution"?: Record<string, number>;
  "source_count"?: number;
  "source_health"?: (Record<string, unknown>)[];
  "synthetic_items"?: number;
  "top_topics"?: (Record<string, unknown>)[];
}

export interface InterfaceAbout {
  /** null: the key reads every brand of the client */
  "brand_id": string | null;
  "client_id": string;
  "expires_at": string;
  "key_name": string;
  "left_in_this_minute": number;
  "may_ask_for_content": boolean;
  "per_minute": number;
  "reads": string[];
  "schema_version": "1";
}

export interface InterfaceBrand {
  "brand_id": string;
  "name": string;
}

export interface InterfaceCalendar {
  "complete": boolean;
  "from": string;
  "planned": InterfacePlanned[];
  "scheduled": InterfaceScheduled[];
  "schema_version": "1";
  "to": string;
}

export interface InterfaceKey {
  "brand_id": string | null;
  "brand_name": string | null;
  "created_at": string;
  "created_by": string;
  "ends_soon": boolean;
  "expires_at": string;
  "key_id": string;
  "last_used_at": string | null;
  "may": ("pieces" | "results" | "calendar" | "ask")[];
  "name": string;
  "per_minute": number;
  "revoked_at": string | null;
  /** maker_left: the person who made it is no administrator any more */
  "state": "works" | "ended" | "withdrawn" | "maker_left";
  /** the last 30 days, days without a request left out */
  "used": InterfaceKeyDay[];
}

export interface InterfaceKeyDay {
  "asked": number;
  "day": string;
  /** of these: refused because the key asked too often */
  "refused": number;
}

export interface InterfaceKeyIn {
  /** null: every brand of the client */
  "brand_id"?: string | null;
  "days"?: number;
  /** what the key opens; it never changes afterwards */
  "may"?: ("pieces" | "results" | "calendar" | "ask")[];
  /** the system that gets the key */
  "name": string;
  "per_minute"?: number;
}

export interface InterfaceKeyMade {
  "address": string;
  "brands": InterfaceBrand[];
  "items": InterfaceKey[];
  /** shown once; only its hash is stored */
  "key": string;
  "most": InterfaceMost;
  /** false: the operator has not switched it on; no key can be made and none opens anything */
  "on": boolean;
}

export interface InterfaceKeys {
  "address": string;
  "brands": InterfaceBrand[];
  "items": InterfaceKey[];
  "most": InterfaceMost;
  /** false: the operator has not switched it on; no key can be made and none opens anything */
  "on": boolean;
}

export interface InterfaceMost {
  "days": number;
  "keys": number;
  "per_minute": number;
}

export interface InterfacePiece {
  "approved_for_publication": boolean;
  "archived": boolean;
  "brand_id": string;
  "created_at": string;
  "format": string | null;
  "language": string | null;
  "piece_id": string;
  "platform": string | null;
  "scheduled_at": string | null;
  "status": string;
  /** made with test material, not for publication */
  "test_material": boolean;
  "title": string;
  "updated_at": string;
}

export interface InterfacePieces {
  /** false: some changes are still being worked in; they come with a later request */
  "complete": boolean;
  "items": InterfacePiece[];
  /** ask again at once with next_cursor */
  "more": boolean;
  /** keep it: the next request with it brings what changed since */
  "next_cursor": string | null;
  "schema_version": "1";
}

export interface InterfacePlanned {
  "brand_id": string;
  "entry_id": string;
  "format": string | null;
  "planned_date": string;
  "platform": string;
  "slot_local": string;
  "status": string;
  "timezone": string;
  "topic": string | null;
}

export interface InterfaceResult {
  "brand_id": string;
  "format": string;
  /** null: not known, which is not zero */
  "metrics": Record<string, number | null>;
  "period_end": string;
  "period_start": string;
  "platform": string;
  /** a practice publication: it reached nobody */
  "practice": boolean;
  "publication_id": string;
  "published_at": string;
  "results": number | null;
  /** no_figures: this platform gives none here */
  "state": "measured" | "running" | "not_fetched" | "private" | "withdrawn" | "no_figures";
  "title": string;
  /** counted visits of the days; null: none were counted */
  "visits": number | null;
}

export interface InterfaceResults {
  /** false: only the newest 500 are here */
  "complete": boolean;
  "days": 7 | 30;
  "items": InterfaceResult[];
  "schema_version": "1";
}

export interface InterfaceScheduled {
  "brand_id": string;
  "format": string | null;
  "piece_id": string;
  "platform": string | null;
  "scheduled_at": string;
  "status": string;
  "title": string;
}

export interface InterfaceWish {
  "asked_at": string;
  "brand_id": string;
  "decided_at": string | null;
  "format": "whatsapp" | "shorts" | "longform" | "static" | "carousel";
  "piece_id": string | null;
  "reason": string | null;
  "request_id": string;
  "schema_version": "1";
  /** accepted: a person started it; that is no approval of the piece */
  "state": "waiting" | "accepted" | "declined" | "withdrawn";
  "topic": string;
}

export interface InterfaceWishIn {
  /** may be left out when the key belongs to one brand */
  "brand_id"?: string | null;
  "details"?: string | null;
  "format": "whatsapp" | "shorts" | "longform" | "static" | "carousel";
  "language"?: string | null;
  "topic": string;
  "wanted_by"?: string | null;
}

export interface Invitation {
  "account_id": string;
  "content_id": string;
  "destination": string;
  "figures": StepFigures[] | null;
  "platform": "whatsapp" | "youtube";
  "status": "ACTIVE" | "PENDING_REVIEW" | "REJECTED";
  "title": string;
  "words": string;
}

export interface InvitationCreated {
  "account_ids": string[] | null;
  "actor_id": string;
  "brand_id": string | null;
  "created_at": string;
  "created_by": string;
  "display_name": string;
  "email_normalized": string | null;
  "expires_at": string;
  "failed_attempts": number;
  "invitation_id": string;
  "kind": "internal" | "client";
  "replayed"?: boolean;
  "roles": string[];
  /** what happened at the sign-in service, after a change */
  "sign_in"?: SignInResult | null;
  "status": "pending" | "accepted" | "revoked" | "expired" | "locked";
  "subject_binding": string | null;
  "tenant_id": string;
  "token": string | null;
  "version": number;
}

export interface InvitationIn {
  "account_ids"?: string[] | null;
  "actor_id": string;
  "address_checked"?: boolean;
  "brand_id"?: string | null;
  "choose_access"?: boolean;
  "display_name": string;
  "email"?: string | null;
  "expires_in_hours"?: number | null;
  "roles": string[];
  "subject"?: string | null;
}

export interface InvitationList {
  "items": InvitationOut[];
  "total": number;
}

export interface InvitationOut {
  "account_ids": string[] | null;
  "actor_id": string;
  "brand_id": string | null;
  "created_at": string;
  "created_by": string;
  "display_name": string;
  "email_normalized": string | null;
  "expires_at": string;
  "failed_attempts": number;
  "invitation_id": string;
  "kind": "internal" | "client";
  "roles": string[];
  /** what happened at the sign-in service, after a change */
  "sign_in"?: SignInResult | null;
  "status": "pending" | "accepted" | "revoked" | "expired" | "locked";
  "subject_binding": string | null;
  "tenant_id": string;
  "version": number;
}

export interface InviteIn {
  "delivery"?: "origin_post" | "direct_message";
  "destination_url": string;
  "incentive"?: string | null;
  "invite_id": string;
  "origin_platform": string;
  "origin_surface": string;
  "post_approval_id": string;
  "post_sha256": string;
  "promise": string;
  "promise_kind": "daily_digest" | "update";
  "requires_join_to_access"?: boolean;
  "stage_id": string;
}

export interface Invoice {
  "content_sha256": string;
  "invoice_id": string;
  "issued": boolean;
  "tenant_id": string;
}

export interface InvoiceChange {
  "invoice_id": string;
  "new_content_sha256": string;
}

export interface InvoiceEvent {
  "actor_id"?: string | null;
  "created_at": string;
  "detail"?: Record<string, unknown> | null;
  "event": string;
}

export interface InvoiceLine {
  "amount_paisa": number;
  "quantity": number;
  "text": string;
  "unit_paisa": number;
}

export interface InvoiceList {
  "items": InvoiceOut[];
}

export interface InvoiceOut {
  "amount_due_paisa": number;
  "corrects": string | null;
  "created_at": string;
  "credited_paisa": number;
  "currency": string;
  "due_on": string | null;
  "events": InvoiceEvent[];
  "invoice_id": string;
  "issued_at": string | null;
  "kind": "INVOICE" | "CREDIT_NOTE";
  "lines": InvoiceLine[];
  "net_paisa": number;
  "number": string | null;
  "payment": "not_needed" | "open" | "waiting" | "failed" | "paid";
  "period_end": string | null;
  "period_start": string | null;
  "price_version": number | null;
  "simulated": boolean;
  "status": "DRAFT" | "ISSUED" | "DISCARDED";
  "tax_note": string | null;
  "tax_paisa": number | null;
  /** null: nobody decided a tax rate */
  "tax_rate_percent": string | null;
  "total_paisa": number | null;
}

export interface ItemIn {
  "brand_id": string;
  "confidence"?: "low" | "medium" | "high" | null;
  "confidence_reason"?: string | null;
  "content": string;
  "expires_at"?: UtcTimestamp | null;
  "kind": "knowledge" | "guideline" | "tone" | "audience";
  "replaces"?: string | null;
  "source_ref": string;
  "tags"?: string[];
  "title": string;
  "topic"?: string | null;
}

export interface ItemKnowledgeRef {
  "chunk_id": string;
  "status": string | null;
}

export interface ItemOut {
  "brand_id": string;
  "item_id": string;
  "kind": string;
}

export interface ItemSourceRef {
  "collector": string;
  "name": string;
  "permission_basis": string | null;
  "source_id": string;
  "source_type": string;
  "status": string;
}

export interface JobProgress {
  "key": string;
  "label": string;
  "text": string;
}

export interface JourneyChoices {
  "consents": string[];
  "destinations": string[];
  "pieces": JourneyPiece[];
  "sources": JourneySource[];
}

export interface JourneyPath {
  "how": "reported" | "practice";
  "moves": PageMove[];
  "pages": PageVisits[];
  /** pages that too few visits opened to be listed */
  "rare": number;
  /** visits that went on to another registered page */
  "visits": number;
}

export interface JourneyPiece {
  "destinations": string[];
  "job_id": string;
  "platform": string;
  "practice": boolean;
  "title": string;
}

export interface JourneyRunCreate {
  "allowed_hosts"?: string[];
  "asset_intent": "informational" | "navigational" | "commercial";
  "brand_id"?: string | null;
  "cta_intents"?: CtaIntent[];
  "ctas"?: CtaSpec[];
  "destinations"?: CtaDestinationIn[];
  "eligible_destinations"?: string[];
  "funnel_events"?: FunnelEvent[];
  "funnel_stage_order"?: string[];
  "invites"?: InviteIn[];
  "note"?: string | null;
  "stages"?: Stage[];
  "tags"?: TagRequest[];
  "target_platform": string;
  "variant"?: "playlists" | "end_screen" | "youtube_diagnostics" | "whatsapp_channel_review" | "whatsapp_invite" | "cta_copy_placement" | "conversion_ingestion" | "attribution_privacy" | null;
}

export interface JourneySource {
  "destination": string;
  "source": string;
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
  "provenance": brain_nexus__core__contracts__Provenance;
  "received_at": UtcTimestamp;
  "schema_version": string;
  "status": EventStatus;
  "task_id": string;
  "tenant_id": string;
  "trace_id": string;
}

export interface KeepingNext {
  "days": number | null;
  "from_at": string;
}

export interface KeepingRecord {
  "days": number | null;
  "effective_from": string;
  "person_name": string;
  "reason": string;
  "recorded_at": string;
  "recorded_by": string;
}

export interface KeptPart {
  "count": number;
  "part": string;
}

export interface KeyLabel {
  "key": string;
  "label": string;
}

export interface KindCount {
  "count": number;
  "kind": string;
  "share": number;
}

export interface KnowledgeCollectIn {
  "entries"?: KnowledgeEntryIn[] | null;
  "mode"?: "backfill" | "incremental";
}

export interface KnowledgeDecisionIn {
  "decision": "approve" | "reject";
  "note"?: string | null;
}

export interface KnowledgeDecisionOut {
  "item_id": string;
  "review_state": string;
}

export interface KnowledgeDocumentIn {
  "content_base64": string;
  "filename": string;
}

export interface KnowledgeDocumentList {
  "documents": KnowledgeDocumentRow[];
  "source_id": string;
}

export interface KnowledgeDocumentRow {
  "byte_size": number;
  "char_count": number;
  "created_at"?: string | null;
  "document_id": string;
  "extractor": string;
  "filename": string;
  "media_type": string;
  "part_count": number;
  "run_id": string;
  "sha256": string;
  "truncated": boolean;
  "uploaded_by": string;
}

export interface KnowledgeEntryIn {
  "content": string;
  "external_ref"?: string | null;
  "published_at"?: string | null;
  "title": string;
}

export interface KnowledgeGrantIn {
  "node_id"?: string | null;
  "reason": string;
}

export interface KnowledgeGrantList {
  "brand_id": string;
  "default": string;
  "grants": KnowledgeGrantRow[];
  "tenant_id": string;
}

export interface KnowledgeGrantOut {
  "brand_id": string;
  "created": boolean;
  "grant_id": string;
  "node_id"?: string | null;
}

export interface KnowledgeGrantRow {
  "brand_id": string;
  "grant_id": string;
  "granted_at"?: string | null;
  "granted_by": string;
  "node_id"?: string | null;
  "node_path"?: string | null;
  "reason": string;
  "revoke_reason"?: string | null;
  "revoked_at"?: string | null;
  "revoked_by"?: string | null;
  "scope": string;
  "status": string;
}

export interface KnowledgeInsights {
  "brand_id"?: string | null;
  "competitor_basis": string;
  "competitors": (Record<string, unknown>)[];
  "generated_at": string;
  "items_considered": number;
  "label": string;
  "method": string;
  "node_id"?: string | null;
  "node_path"?: string | null;
  "opportunities": Record<string, unknown>;
  "synthetic": boolean;
  "tenant_id": string;
  "trends": Record<string, unknown>;
  "window_days": number;
}

export interface KnowledgeItemCreated {
  "item_id": string;
  "node_id"?: string | null;
  "review_state": string;
  "status": string;
}

export interface KnowledgeOut {
  "brand_id": string;
  "chunks": (Record<string, unknown>)[];
  "chunks_total": number;
  "items": (Record<string, unknown>)[];
  "pending_review": number;
}

export interface KnowledgeReasonIn {
  "reason"?: string | null;
}

export interface KnowledgeReference {
  "capability_id"?: string | null;
  "claim_support": boolean;
  "composer_version": string;
  "created_at"?: string | null;
  "distance"?: number | null;
  "freshness"?: string | null;
  "item_id": string;
  "item_ref": string;
  "level": string;
  "node_id"?: string | null;
  "node_path"?: string | null;
  "permission_basis"?: string | null;
  "purpose": string;
  "role_id"?: string | null;
  "score"?: number | null;
  "source_kind"?: string | null;
  "source_label"?: string | null;
  "step_id": string;
  "synthetic": boolean;
  "title"?: string | null;
  "usage": string;
}

export interface KnowledgeRunList {
  "runs": KnowledgeRunOut[];
  "source_id": string;
}

export interface KnowledgeRunOut {
  "attempt"?: number;
  "collector": string;
  "detail"?: Record<string, unknown> | null;
  "duplicate"?: boolean;
  "duplicate_count": number;
  "error_code"?: string | null;
  "finished_at"?: string | null;
  "level": string;
  "mode": string;
  "new_count": number;
  "quarantined_count": number;
  "rejected_count": number;
  "retry_of"?: string | null;
  "run_id": string;
  "source_id": string;
  "started_at"?: string | null;
  "status": string;
  "synthetic": boolean;
  "tenant_id": string;
  "trigger": string;
  "window_end"?: string | null;
  "window_start"?: string | null;
}

export interface KnowledgeScheduleOut {
  "desired_state": string;
  "interval_seconds": number;
  "recorded_state"?: string | null;
  "schedule_error"?: string | null;
  "source_id": string;
  "sync_enabled": boolean;
  "synthetic": boolean;
  "temporal"?: Record<string, unknown> | null;
  "temporal_schedule_id": string;
}

export interface KnowledgeSourceChange {
  "fetch_interval_minutes"?: number | null;
  "fresh_for_days"?: number | null;
  "name"?: string | null;
  "trust"?: "high" | "normal" | "low" | null;
}

export interface KnowledgeSourceIn {
  "ai_use"?: "allowed" | "refused" | null;
  "ai_use_note"?: string | null;
  "attribution_required"?: boolean;
  "attribution_text"?: string | null;
  "backfill_days"?: number;
  "collector"?: "fixture" | "manual" | "rss" | "website_fetch" | "public_api" | "youtube_channel" | "document_upload" | "licensed_import" | "social_export" | "client_knowledge";
  "competitor_label"?: string | null;
  "compliance_notes"?: string | null;
  "fetch_interval_minutes"?: number;
  "fresh_for_days"?: number | null;
  "max_items_per_run"?: number;
  "min_interval_minutes"?: number;
  "name": string;
  "node_id": string;
  "permission_basis": "own_property" | "public_api_terms" | "licensed" | "client_supplied" | "open_license";
  "rate_limit_per_minute"?: number;
  "retention_days"?: number;
  "robots_policy"?: "allowed" | "disallowed" | "not_applicable" | "unknown";
  "sandbox_interval_seconds"?: 30 | 60 | null;
  "source_type"?: "website" | "rss_feed" | "api" | "dataset" | "publication" | "manual_entry" | "fixture" | "youtube_channel" | "competitor" | "social" | "licensed_data" | "document" | "client_knowledge" | null;
  "terms_reviewed"?: boolean;
  "terms_url"?: string | null;
  "trust"?: "high" | "normal" | "low";
  "url"?: string | null;
}

export interface KnowledgeSourceList {
  "label": string;
  "level": string;
  "may_change"?: boolean;
  "network_access": boolean;
  "sources": KnowledgeSourceOut[];
  "tenant_id": string;
}

export interface KnowledgeSourceOut {
  "ai_use": "unknown" | "allowed" | "refused";
  "ai_use_at"?: string | null;
  "ai_use_by"?: string | null;
  "ai_use_note"?: string | null;
  "backfill_days": number;
  "collector": string;
  "collector_enabled": boolean;
  "competitor_label"?: string | null;
  "compliance_notes"?: string | null;
  "consecutive_failures"?: number;
  "created_at"?: string | null;
  "created_by": string;
  "cursor"?: Record<string, unknown>;
  "fetch_interval_minutes": number;
  "fresh_for_days"?: number | null;
  "freshness": string;
  "last_collected_at"?: string | null;
  "last_error_code"?: string | null;
  "last_run_at"?: string | null;
  "level": string;
  "max_items_per_run": number;
  "min_interval_minutes": number;
  "name": string;
  "network_access": boolean;
  "next_collection_at"?: string | null;
  "next_retry_at"?: string | null;
  "node_id": string;
  "node_path"?: string | null;
  "permission_basis": string;
  "rate_limit_per_minute": number;
  "retention_days": number;
  "robots_checked_at"?: string | null;
  "robots_policy": string;
  "sandbox_interval_seconds"?: number | null;
  "schedule_error"?: string | null;
  "schedule_state"?: string | null;
  "schedule_synced_at"?: string | null;
  "source_id": string;
  "source_type": string;
  "status": string;
  "synthetic": boolean;
  "tenant_id": string;
  "terms_reviewed_at"?: string | null;
  "terms_url"?: string | null;
  "trust"?: "high" | "normal" | "low";
  "updated_at"?: string | null;
  "url"?: string | null;
}

export interface KnowledgeSourceStatusIn {
  "status": "active" | "paused" | "revoked";
}

export interface KnowledgeStatusOut {
  "held"?: number | null;
  "status": string;
}

export interface Kpi {
  "metric": "views" | "impressions" | "reach" | "likes" | "comments" | "shares" | "saves" | "clicks" | "subscribers_gained" | "watch_time_minutes" | "average_view_duration" | "engagement_rate" | "click_through_rate" | "reactions" | "replies";
  "target"?: number | null;
}

export interface Lane {
  "lane_id": string;
  "platform": string;
  "restricted"?: boolean;
  "verified"?: boolean;
}

export interface LatestItem {
  "format": string | null;
  "item_id": string;
  "item_type": string;
  "published_at": UtcTimestamp;
  "title": string;
}

export interface LaunchBrand {
  "brand_id": string;
  "name": string;
  "status": string;
}

export interface LaunchMetricIn {
  "fallback"?: string | null;
  "metric_id": string;
  "observed_at"?: string | null;
  "shown_as_verified"?: boolean;
  "source": "native" | "first_party" | "estimated" | "manual" | "synthetic" | "none";
  "value"?: number | null;
}

export interface LaunchProperty {
  "brand_id": string;
  "brand_name": string | null;
  "from_form"?: string | null;
  "kind": "branded" | "generic" | "adjacent";
  /** may this signed-in person approve (confirm, activate) this record now */
  "may_decide"?: boolean;
  "missing": string[];
  "name": string;
  "property_id": string;
  "requested_by": string | null;
  "status": "draft" | "requested" | "active" | "paused" | "archived";
  "version": number;
  /** why not: nothing waits for a decision (NOT_OPEN), another role decides (ROLE), it is this person's own work, also under another account (OWN_WORK), this person started the check that proposed it (STARTED_REPAIR), the account is not connected (NOT_CONNECTED), its test did not pass (NOT_READY), it does not belong to the property this person is limited to (OTHER_PROPERTY) */
  "why_not"?: "NOT_OPEN" | "ROLE" | "OWN_WORK" | "STARTED_REPAIR" | "NOT_CONNECTED" | "NOT_READY" | "OTHER_PROPERTY" | null;
}

export interface LaunchReadinessRunCreate {
  "activation_phases"?: ActivationPhaseIn[];
  "brand_id"?: string | null;
  "canary"?: CanaryPlanIn | null;
  "data_uses"?: DataUseIn[];
  "drills"?: DrillIn[];
  "launch_lanes": string[];
  "metrics"?: LaunchMetricIn[];
  "note"?: string | null;
  "requested_platforms"?: string[];
  "rights"?: RightsClaimIn[];
  "rollback_ref"?: string | null;
  "security_tests"?: SecurityTestIn[];
}

export interface LayoutElement {
  "box": Box;
  "color"?: string | null;
  "element_id": string;
  "est_lines"?: number | null;
  "font_px"?: number | null;
  "max_lines"?: number | null;
  "role": "headline" | "body" | "footer" | "index" | "illustration" | "background_shape";
  "text"?: string | null;
  "weight"?: "regular" | "semibold" | "bold" | null;
}

export interface LearningBenchmark {
  "benchmark_id": string;
  "benchmark_sha256": string;
  "cases": (Record<string, unknown>)[];
  "counts_as_evidence": boolean;
  "default_weights": Record<string, number>;
  "label": string;
  "synthetic": boolean;
}

export interface LearningChangeControl {
  "concurrent_change"?: boolean | null;
  "corrects_proposal_id"?: string | null;
  "held": boolean;
  "hold_codes": string[];
  "hold_stage"?: string | null;
  "label": string;
  "live_state_unchanged"?: boolean | null;
  "next_step": string;
  "origin": string;
  "recheck_verifier"?: string | null;
  "rechecked": boolean;
  "replay_sha256"?: string | null;
  "replay_wrote_live_state"?: boolean | null;
  "replayed": boolean;
}

export interface LearningFromExecutionIn {
  "brand_id": string;
  "brief_guidance"?: string[] | null;
  "cadence_per_week"?: number | null;
  "execution_id": string;
  "format_mix"?: Record<string, number> | null;
  "hook_style"?: "lesson" | "question" | "key_fact" | null;
  "language"?: "en" | "hi" | null;
  "note"?: string | null;
  "notes"?: string | null;
  "tenant_id"?: string | null;
  "topic_mix": Record<string, number>;
}

export interface LearningFromMemoryIn {
  "brand_id": string;
  "memory_proposal_id": string;
  "tenant_id"?: string | null;
}

export interface LearningHealthIn {
  "brand_id"?: string | null;
  "kind": "retrieval_weighting" | "prompt_template" | "strategy";
  "scope_level"?: "brand" | "shared";
  "target_key"?: string | null;
  "tenant_id"?: string | null;
}

export interface LearningHealthIsolation {
  "authority_sha256": string;
  "authority_unchanged": boolean;
  "concurrent_change": boolean;
  "live_patch_applied": boolean;
  "live_state_sha256": string;
  "live_state_unchanged": boolean;
  "own_writes"?: Record<string, Record<string, number>> | null;
  "writes": string[];
}

export interface LearningHealthOut {
  "active_proposal_id"?: string | null;
  "active_version"?: number | null;
  "brand_id"?: string | null;
  "checked_at": string;
  "incident": "NO_ACTIVE_VERSION" | "HEALTHY" | "OPEN" | "REPAIR_PROPOSED" | "CLOSED";
  "isolation": LearningHealthIsolation;
  "kind": string;
  "label": string;
  "note"?: string | null;
  "problems": LearningHealthProblem[];
  "repair"?: LearningProposalOut | null;
  "repair_created": boolean;
  "scope_level": string;
  "target_key": string;
  "tenant_id": string;
}

export interface LearningHealthProblem {
  "code": string;
  "detail": string;
}

export interface LearningInsight {
  "certainty": "little" | "several";
  "certainty_text": string;
  "evidence": InsightEvidence[];
  "key": string;
  "part": string;
  "part_label": string;
  "people": number;
  "pieces": number;
  "practice": boolean;
  "proposal_id"?: string | null;
  "proposal_status"?: string | null;
  "set_aside"?: InsightSetAside | null;
  "state": "open" | "proposed" | "set_aside";
  "text": string;
}

export interface LearningInsightList {
  "brand_id": string;
  "insights": LearningInsight[];
  "not_usable": NotUsable[];
  "observations": FeedbackObservation[];
  "observations_total": number;
  "tenant_id": string;
}

export interface LearningLineageRef {
  "id": string;
  "kind": "memory_item" | "client_intelligence_item" | "memory_proposal" | "learning_proposal";
}

export interface LearningProposalIn {
  "brand_id"?: string | null;
  "corrects_proposal_id"?: string | null;
  "kind": "retrieval_weighting" | "prompt_template" | "strategy";
  "lineage"?: LearningLineageRef[] | null;
  "node_id"?: string | null;
  "payload": Record<string, unknown>;
  "rationale": string;
  "scope_level"?: "brand" | "shared";
  "target_key"?: string | null;
  "tenant_id"?: string | null;
}

export interface LearningProposalList {
  "active_weights"?: Record<string, number> | null;
  "active_weights_source"?: string | null;
  "benchmark_id": string;
  "brand_id"?: string | null;
  "cross_client_learning": boolean;
  "fine_tuning": boolean;
  "label": string;
  "proposals": LearningProposalOut[];
  "scope_level": string;
  "tenant_id": string;
}

export interface LearningProposalOut {
  "activated_at"?: string | null;
  "activated_by"?: string | null;
  "approved_at"?: string | null;
  "approved_by"?: string | null;
  "auto_apply": boolean;
  "base_proposal_id"?: string | null;
  "brand_id"?: string | null;
  "change_control": LearningChangeControl;
  "corrects_proposal_id"?: string | null;
  "counts_as_evidence": boolean;
  "evaluated_at"?: string | null;
  "evaluation"?: Record<string, unknown> | null;
  "evaluation_label": string;
  "evaluation_synthetic": boolean;
  "fine_tuning": boolean;
  "held_at"?: string | null;
  "held_by"?: string | null;
  "hold"?: Record<string, unknown> | null;
  "kind": string;
  "lineage"?: (Record<string, unknown>)[];
  /** may this signed-in person approve (confirm, activate) this record now */
  "may_decide"?: boolean;
  "node_id"?: string | null;
  "origin"?: "human" | "memory" | "self_heal";
  "payload": Record<string, unknown>;
  "payload_sha256": string;
  "previous_proposal_id"?: string | null;
  "proposal_id": string;
  "proposed_at"?: string | null;
  "proposed_by": string;
  "rationale": string;
  "recheck"?: Record<string, unknown> | null;
  "reject_reason"?: string | null;
  "rejected_at"?: string | null;
  "rejected_by"?: string | null;
  "restored"?: string | null;
  "rollback_reason"?: string | null;
  "rolled_back_at"?: string | null;
  "rolled_back_by"?: string | null;
  "scope_level": string;
  "source_memory_proposal_id"?: string | null;
  "status": string;
  "superseded"?: string | null;
  "superseded_at"?: string | null;
  "target_key": string;
  "tenant_id": string;
  "version": number;
  /** why not: nothing waits for a decision (NOT_OPEN), another role decides (ROLE), it is this person's own work, also under another account (OWN_WORK), this person started the check that proposed it (STARTED_REPAIR), the account is not connected (NOT_CONNECTED), its test did not pass (NOT_READY), it does not belong to the property this person is limited to (OTHER_PROPERTY) */
  "why_not"?: "NOT_OPEN" | "ROLE" | "OWN_WORK" | "STARTED_REPAIR" | "NOT_CONNECTED" | "NOT_READY" | "OTHER_PROPERTY" | null;
}

export interface LearningTransitionIn {
  "brand_id"?: string | null;
  "reason"?: string | null;
  "scope_level"?: "brand" | "shared";
  "tenant_id"?: string | null;
}

export interface LegalHold {
  "entry_id": string;
  "person_name": string;
  "reason": string;
  "recorded_at": string;
}

export interface LibraryAgent {
  "department": string;
  "name": string;
  "role_id": string;
}

export interface LibraryAsset {
  "asset_id": string;
  "asset_role": string | null;
  "brand_id": string;
  "byte_size": number;
  "content": LibraryContent | null;
  "created_at": string | null;
  "duration_ms": number | null;
  "expired_by_date": boolean;
  "expires_at": string | null;
  /** PURGED, and the file is still stored: its removal is not finished; null = the storage could not be asked */
  "file_left"?: boolean | null;
  "final_deliverable": boolean;
  "height": number | null;
  "in_use": boolean;
  "in_use_reason": string | null;
  "kind": "image" | "video" | "audio" | "document";
  "label": string;
  "license_status": string;
  "made_for"?: MadeFor | null;
  "media_status"?: MediaStatus | null;
  "mime_type": string | null;
  "on_hold": boolean;
  "registered_by": string;
  "retention_days": number;
  "rights_status": string;
  "sha256": string;
  "source": string;
  "state": "ACTIVE" | "SOFT_DELETED" | "EXPIRED" | "PURGE_PENDING" | "PURGED";
  "synthetic": boolean;
  "tier": "MANAGED" | "WORKING";
  "upload": LibraryUpload | null;
  "width": number | null;
}

export interface LibraryAssetDetail {
  "asset_id": string;
  "asset_role": string | null;
  "brand_id": string;
  "byte_size": number;
  "content": LibraryContent | null;
  "created_at": string | null;
  "duration_ms": number | null;
  "expired_by_date": boolean;
  "expires_at": string | null;
  /** PURGED, and the file is still stored: its removal is not finished; null = the storage could not be asked */
  "file_left"?: boolean | null;
  "final_deliverable": boolean;
  "height": number | null;
  "history": LifecycleEvent_Output[];
  "holds": LibraryHoldEvent[];
  "in_use": boolean;
  "in_use_reason": string | null;
  "kind": "image" | "video" | "audio" | "document";
  "label": string;
  "license_status": string;
  "made_by"?: LibraryMadeBy | null;
  "made_for"?: MadeFor | null;
  "made_from": LibraryRelated[];
  "made_from_unregistered": string[];
  "made_into": LibraryRelated[];
  "media_status"?: MediaStatus | null;
  "mime_type": string | null;
  "on_hold": boolean;
  /** the pages and channels of the brand it can be named for */
  "properties": LibraryPlace[];
  "provenance": Record<string, unknown>;
  "registered_by": string;
  /** every try to remove the file of a purged record, newest first */
  "removals"?: LibraryRemoval[];
  /** when the file was really gone; null while it is stored, and for files removed before this was recorded */
  "removed_at"?: string | null;
  "retention_days": number;
  "rights": LibraryRights;
  "rights_status": string;
  "sha256": string;
  "source": string;
  "state": "ACTIVE" | "SOFT_DELETED" | "EXPIRED" | "PURGE_PENDING" | "PURGED";
  "storage_object": MediaStorageObject | null;
  "synthetic": boolean;
  "tier": "MANAGED" | "WORKING";
  "upload": LibraryUpload | null;
  "used_by": LibraryUse[];
  "versions": LibraryVersion[];
  "width": number | null;
}

export interface LibraryBrandIn {
  "brand_id"?: string | null;
}

export interface LibraryBrandUsage {
  "brand_id": string;
  "brand_name": string;
  "by_kind": LibraryKindSize[];
  "by_state": LibraryStateSize[];
  "managed": LibrarySize;
  "managed_usage": MediaStorageUsage | null;
  "on_hold": number;
  "total": LibrarySize;
  /** files without a page or channel */
  "unnamed": number;
  "uploads_failed": number;
  "uploads_open": number;
  "working": LibrarySize;
}

export interface LibraryBrandWithout {
  "brand_id": string;
  "name": string;
  "partly": boolean;
}

export interface LibraryConsequence {
  "brands": number;
  "bytes": number;
  "clients": number;
  "entry_id": string;
  "pieces": number;
  "text": string;
  "title": string;
  "versions": number;
}

export interface LibraryContent {
  "content_id": string | null;
  "production_run_id": string;
  "title": string | null;
}

export interface LibraryCopy {
  "asset_role": string | null;
  "brand_id": string;
  "brand_name": string;
  "byte_size": number;
  "created_at": string | null;
  "kind": "image" | "video" | "audio" | "document";
  "label": string;
}

export interface LibraryDecisionIn {
  "decision": "approve" | "reject";
  "note"?: string | null;
}

export interface LibraryDeleted {
  "entry_id": string;
  "held": number;
  "status": string;
}

export interface LibraryDetails {
  "agents"?: string[] | null;
  "brand_id"?: string | null;
  "description"?: string | null;
  "node_id"?: string | null;
  "owner"?: string | null;
  "permission_basis"?: "own_property" | "public_api_terms" | "licensed" | "client_supplied" | "open_license" | null;
  "tags"?: string[] | null;
  "title"?: string | null;
  "trust"?: "high" | "normal" | "low" | null;
  "valid_from"?: string | null;
  "valid_until"?: string | null;
}

export interface LibraryDuplicate {
  "byte_size": number;
  "copies": LibraryCopy[];
  "extra_bytes": number;
  "kind": "image" | "video" | "audio" | "document";
  "sha256": string;
}

export interface LibraryDuplicates {
  "brands_compared": number;
  "extra_bytes": number | null;
  "items": LibraryDuplicate[];
  "limit": number;
  "offset": number;
  "total": number;
}

export interface LibraryEntries {
  "brands_without_access"?: LibraryBrandWithout[];
  "counts": Record<string, number>;
  "entries": LibraryEntry[];
  "may_feed": LibraryMayFeed;
  "total": number;
}

export interface LibraryEntry {
  "agents": string[];
  "ai_use": "unknown" | "allowed" | "refused";
  "ai_use_at"?: string | null;
  "ai_use_by"?: string | null;
  "ai_use_note"?: string | null;
  "brand_id"?: string | null;
  "created_at"?: string | null;
  "created_by": string;
  "current"?: LibraryEntryVersion | null;
  "current_version"?: number | null;
  "description"?: string | null;
  "end_reason"?: string | null;
  "ended_at"?: string | null;
  "ended_by"?: string | null;
  "entry_id": string;
  "kind": "file" | "text" | "address" | "image" | "transcript";
  "last_job"?: LibraryJobState | null;
  "level": "shared" | "client";
  "node_id"?: string | null;
  "node_path"?: string | null;
  "owner": string;
  "permission_basis": "own_property" | "public_api_terms" | "licensed" | "client_supplied" | "open_license";
  "purpose"?: "facts" | "guide" | "competitors";
  "scope": "platform" | "category" | "client" | "brand";
  "source_url"?: string | null;
  "state": "working" | "waits_for_review" | "failed" | "stopped" | "in_use" | "not_yet_valid" | "expired" | "archived" | "deleted";
  "synthetic": boolean;
  "tags": string[];
  "title": string;
  "trust": "high" | "normal" | "low";
  "updated_at"?: string | null;
  "valid_from"?: string | null;
  "valid_until"?: string | null;
  "versions": number;
}

export interface LibraryEntryDetail {
  "agents": string[];
  "ai_use": "unknown" | "allowed" | "refused";
  "ai_use_at"?: string | null;
  "ai_use_by"?: string | null;
  "ai_use_note"?: string | null;
  "brand_id"?: string | null;
  "created_at"?: string | null;
  "created_by": string;
  "current"?: LibraryEntryVersion | null;
  "current_version"?: number | null;
  "description"?: string | null;
  "end_reason"?: string | null;
  "ended_at"?: string | null;
  "ended_by"?: string | null;
  "entry_id": string;
  "history": LibraryEntryVersion[];
  "jobs": LibraryJob[];
  "kind": "file" | "text" | "address" | "image" | "transcript";
  "language"?: string | null;
  "last_job"?: LibraryJobState | null;
  "level": "shared" | "client";
  "may": LibraryMay;
  "may_belong_to"?: LibraryMayBelong[];
  "node_id"?: string | null;
  "node_path"?: string | null;
  "owner": string;
  "permission_basis": "own_property" | "public_api_terms" | "licensed" | "client_supplied" | "open_license";
  "purpose"?: "facts" | "guide" | "competitors";
  "scope": "platform" | "category" | "client" | "brand";
  "sections": LibrarySection[];
  "shown_version": number;
  "source_url"?: string | null;
  "state": "working" | "waits_for_review" | "failed" | "stopped" | "in_use" | "not_yet_valid" | "expired" | "archived" | "deleted";
  "synthetic": boolean;
  "tags": string[];
  "title": string;
  "trust": "high" | "normal" | "low";
  "updated_at"?: string | null;
  "used_by": LibraryEntryUse[];
  "valid_from"?: string | null;
  "valid_until"?: string | null;
  "versions": number;
}

export interface LibraryEntryUse {
  "brand_id": string;
  "cited": boolean;
  "execution_id"?: string | null;
  "status": string;
  "tenant_id": string;
  "title"?: string | null;
  "used_at"?: string | null;
  "version"?: number | null;
}

export interface LibraryEntryVersion {
  "byte_size": number;
  "char_count": number;
  "created_at"?: string | null;
  "created_by": string;
  "extractor"?: string | null;
  "filename"?: string | null;
  "has_original": boolean;
  "measured"?: Record<string, unknown>;
  "media_type": string;
  "note"?: string | null;
  "review_note"?: string | null;
  "review_state": "unreviewed" | "approved" | "rejected";
  "reviewed_at"?: string | null;
  "reviewed_by"?: string | null;
  "section_count": number;
  "sha256": string;
  "status": "preparing" | "review" | "current" | "old" | "failed" | "erased";
  "truncated": boolean;
  "version": number;
}

export interface LibraryFed {
  "already_there": boolean;
  "also_in"?: LibraryTwin[];
  "entry": LibraryEntry;
  "job"?: LibraryJobState | null;
}

export interface LibraryFeedIn {
  "agents"?: string[] | null;
  "ai_use"?: "allowed" | "refused" | null;
  "ai_use_note"?: string | null;
  "batch_id"?: string | null;
  "brand_id"?: string | null;
  "content_base64"?: string | null;
  "description"?: string | null;
  "filename"?: string | null;
  "node_id"?: string | null;
  "owner"?: string | null;
  "permission_basis"?: "own_property" | "public_api_terms" | "licensed" | "client_supplied" | "open_license" | null;
  "purpose"?: "facts" | "competitors";
  "synthetic"?: boolean;
  "tags"?: string[] | null;
  "text"?: string | null;
  "text_kind"?: "text" | "transcript";
  "title"?: string | null;
  "trust"?: "high" | "normal" | "low" | null;
  "url"?: string | null;
  "valid_from"?: string | null;
  "valid_until"?: string | null;
}

export interface LibraryFile {
  "label": string;
  "sha256": string;
}

export interface LibraryHoldEvent {
  "action": "PLACE" | "RELEASE";
  "actor_id": string;
  "created_at": string | null;
  "reason": string;
}

export interface LibraryHoldIn {
  "action": "PLACE" | "RELEASE";
  "brand_id"?: string | null;
  "reason": string;
}

export interface LibraryJob {
  "action": "add" | "new_version" | "again" | "refresh";
  "attempts": number;
  "batch_id": string;
  "brand_id"?: string | null;
  "byte_size": number;
  "can_retry": boolean;
  "created_at"?: string | null;
  "created_by": string;
  "entry_deleted"?: boolean;
  "entry_id": string;
  "error_code"?: string | null;
  "error_text"?: string | null;
  "filename"?: string | null;
  "finished_at"?: string | null;
  "history"?: LibraryStage[];
  "job_id": string;
  "kind": "file" | "text" | "address" | "image" | "transcript";
  "stage": "uploaded" | "queued" | "extracting" | "checking" | "indexing" | "ready" | "review" | "failed" | "stopped";
  "title": string;
  "updated_at"?: string | null;
  "version": number;
  "what_to_do"?: string | null;
}

export interface LibraryJobState {
  "action": "add" | "new_version" | "again" | "refresh";
  "attempts": number;
  "batch_id": string;
  "created_at"?: string | null;
  "created_by": string;
  "entry_id": string;
  "error_code"?: string | null;
  "error_text"?: string | null;
  "finished_at"?: string | null;
  "history"?: LibraryStage[];
  "job_id": string;
  "stage": "uploaded" | "queued" | "extracting" | "checking" | "indexing" | "ready" | "review" | "failed" | "stopped";
  "updated_at"?: string | null;
  "version": number;
  "what_to_do"?: string | null;
}

export interface LibraryJobs {
  "jobs": LibraryJob[];
  "waiting": number;
}

export interface LibraryKindSize {
  "bytes": number | null;
  "files": number;
  "kind": "image" | "video" | "audio" | "document";
}

export interface LibraryList {
  "items": LibraryAsset[];
  "limit": number;
  "offset": number;
  "total": number;
}

export interface LibraryMadeBy {
  "id": string;
  "kind": "production";
}

export interface LibraryMadeForIn {
  "brand_id"?: string | null;
  /** null: the file is for the whole brand */
  "property_id": string | null;
}

export interface LibraryMay {
  "edit": boolean;
  "review": boolean;
}

export interface LibraryMayBelong {
  "node_id": string;
  "path": string;
  "words": string[];
}

export interface LibraryMayFeed {
  "all": boolean;
  "brand_id"?: string | null;
}

export interface LibraryOptions {
  "agents": LibraryAgent[];
  "file_types": string[];
  "largest_by_type": Record<string, number>;
  "largest_file": number;
  "reads_web_pages"?: boolean;
}

export interface LibraryPlace {
  "kind": "branded" | "generic" | "adjacent";
  "name": string;
  "property_id": string;
}

export interface LibraryPurgeIn {
  "brand_id"?: string | null;
  /** The first 12 or more characters of the file's hash */
  "confirm": string;
  "reason": string;
}

export interface LibraryReasonIn {
  "reason": string;
}

export interface LibraryReconcile {
  "files": number;
  "managed_different_total": number;
  "managed_files": number;
  /** recorded there, but not listed there; the file on the disk is the copy that is left */
  "managed_missing": LibraryFile[];
  "managed_missing_total": number;
  "managed_not_checked": number;
  /** did the managed store itself answer for this comparison */
  "managed_state": "NOT_ASKED" | "COMPARED" | "PARTLY" | "NOT_REACHED";
  "managed_unregistered_total": number;
  "missing_files": LibraryFile[];
  "missing_files_total": number;
  "records": number;
  "repairs_made": number;
  "unregistered_files": LibraryFile[];
  "unregistered_files_total": number;
}

export interface LibraryRegistered {
  "registered": number;
}

export interface LibraryRelated {
  "asset_role": string | null;
  "created_at": string | null;
  "label": string;
  "sha256": string;
  "source": string;
}

export interface LibraryRemoval {
  "actor_id": string;
  "created_at": string | null;
  "removed": boolean;
  /** why it is still there; null when it was removed */
  "why": string | null;
}

export interface LibraryRights {
  "expires_at": string | null;
  "reasons": string[];
  "status": string;
  "uses": string[];
}

export interface LibrarySection {
  "content": string;
  "item_id": string;
  "quarantine_reason"?: string | null;
  "section": number;
  "status": string;
  "title": string;
  "topics"?: string[];
}

export interface LibrarySize {
  "bytes": number | null;
  "files": number;
}

export interface LibraryStage {
  "at": string;
  "stage": string;
}

export interface LibraryStateSize {
  "bytes": number | null;
  "files": number;
  "state": "ACTIVE" | "SOFT_DELETED" | "EXPIRED" | "PURGE_PENDING" | "PURGED";
}

export interface LibraryStoreHealth {
  "backend": string;
  "codes": string[];
  "free_bytes": number | null;
  "managed_provider": string | null;
  "managed_state": "NOT_SELECTED" | "AUTHORIZED" | "REFUSED";
  "managed_uploads": "NOT_SELECTED" | "AUTHORIZED" | "REFUSED";
  "provider_contacted": false;
  "working_state": "AVAILABLE" | "UNAVAILABLE" | "NOT_CREATED";
}

export interface LibraryTwin {
  "brand_id"?: string | null;
  "category"?: string | null;
  "entry_id": string;
  "title": string;
}

export interface LibraryUpload {
  "asset_role": string | null;
  "attempts": number;
  "brand_id": string;
  "created_at": string | null;
  "last_code": string | null;
  "reason": "FINAL_DELIVERABLE" | "REUSABLE_ASSET";
  "requested_by": string;
  "retryable": boolean;
  "sha256": string;
  "source_ref": string;
  "state": "QUEUED" | "STORED" | "FAILED" | "UNCERTAIN";
  "stored_at": string | null;
  "task_id": string;
  "updated_at": string | null;
}

export interface LibraryUploadFailure {
  "code": string;
  "retryable": boolean;
  "sha256": string;
}

export interface LibraryUploadRun {
  "collected": number;
  "failed": LibraryUploadFailure[];
  "managed_store": boolean;
  "missing_files": string[];
  "open_tasks": number | null;
  "queued": number;
  "stopped_by": string | null;
  "stored": number;
  "unregistered_real": string[];
}

export interface LibraryUploads {
  "items": LibraryUpload[];
  "limit": number;
  "offset": number;
  "total": number;
}

export interface LibraryUsage {
  "brands": LibraryBrandUsage[];
  "managed": LibrarySize;
  "tenant_id": string;
  "total": LibrarySize;
  "working": LibrarySize;
}

export interface LibraryUse {
  "approval_id": string;
  "brand_id": string;
  "production_run_id": string;
  "reason": string;
}

export interface LibraryVersion {
  "asset_role": string | null;
  "created_at": string | null;
  "current": boolean;
  "production_run_id": string;
  "sha256": string;
  "version": number;
}

export interface LibraryVersionIn {
  /** the newest version the person saw; refused when there is a newer one */
  "after_version"?: number | null;
  "content_base64"?: string | null;
  "description"?: string | null;
  "filename"?: string | null;
  "note"?: string | null;
  "text"?: string | null;
  "text_kind"?: "text" | "transcript";
}

export interface Licence {
  "asset_classes": string[];
  "authority": string;
  "country": string;
  /** the person or company that is responsible */
  "holder": string;
  "kinds": ("education" | "market_news" | "market_analysis" | "technical_analysis" | "commentary" | "recommendation" | "trading_signal" | "promotion")[];
  "number": string;
  /** where the public register shows it */
  "register_url": string;
  "what": string;
}

export interface LicenceSave {
  /** only for this brand; empty: for every brand of the client */
  "brand_id"?: string | null;
  /** false: a draft that counts for nothing */
  "confirm": boolean;
  "ends_on"?: string | null;
  "full_name"?: string | null;
  "tenant_id"?: string | null;
  "value": Licence;
}

export interface LifecycleBody {
  "action": "soft_delete" | "restore" | "request_purge";
  "brand_id"?: string | null;
  "reason"?: string | null;
}

export interface LifecycleCheckCreate {
  "assets"?: (Record<string, unknown>)[];
  "brand_id"?: string | null;
  "capacity"?: (Record<string, unknown>)[];
  "credentials"?: (Record<string, unknown>)[];
  "endpoints"?: (Record<string, unknown>)[];
  /** Mission 45: the server reads the observations from the stored records of this brand; then none may be sent */
  "from_records"?: boolean;
  "note"?: string | null;
  "trigger"?: "scheduled_check" | "usage_event" | "lifecycle_event" | "authorized_request";
}

export interface LifecycleEvent_Input {
  "effective_at": string;
  "event_id": string;
  "kind": "downgrade" | "upgrade" | "expiry" | "renewal";
  "to_plan_id"?: string | null;
}

export interface LifecycleEvent_Output {
  "actor_human": boolean;
  "actor_id": string;
  "created_at"?: string | null;
  "event": "REGISTERED" | "SOFT_DELETED" | "RESTORED" | "EXPIRED" | "PURGE_REQUESTED" | "PURGED";
  "event_id": string;
  "reason"?: string | null;
  "state_after": "ACTIVE" | "SOFT_DELETED" | "EXPIRED" | "PURGE_PENDING" | "PURGED";
}

export interface LifecycleEventOut {
  "actor_id": string;
  "created_at": string;
  "event_id": string;
  "from_status": string | null;
  "reason": string;
  "to_status": string;
}

export interface LifecycleExpireResponse {
  "expired": number;
  "synthetic"?: true;
}

export interface LifecycleIn {
  "expected_version": number;
  "reason": string;
  "to": "active" | "suspended" | "removed";
}

export interface LifecycleList {
  "items": LifecycleEventOut[];
}

export interface LifecycleListResponse {
  "items": MediaAssetRecord[];
  "storage_usage"?: MediaStorageUsage | null;
  "store_backend": "local" | "s3" | "cloudinary" | "managed";
  "synthetic"?: true;
}

export interface LimitIn {
  "brand_id": string;
  "content_type": string;
  "language": string;
  "min_raters"?: number | null;
  /** empty: lift the limit */
  "min_scores"?: Record<string, number> | null;
  /** the name of the person who sets it */
  "name": string;
  "platform": string;
  "reason": string;
}

export interface LimitOut {
  "content_type": string;
  "language": string;
  "min_raters": number;
  "min_scores": Record<string, number>;
  "platform": string;
  "reason": string;
  "set_at": string;
  "set_by_name": string;
  "version": number;
}

export interface LimitUse {
  "allowed": number | null;
  /** null: not counted here */
  "in_use": number | null;
  "limit": string;
  "text": string;
}

export interface LineageEdge {
  "recorded": boolean;
  "source": string;
  "target": string;
}

export interface LineageEvidence {
  "at": string | null;
  "id": string;
  "label": string | null;
  "state": "not_started" | "queued" | "running" | "waiting_dependency" | "waiting_approval" | "completed" | "failed" | "retrying" | "held" | "skipped" | "cancelled" | null;
  "synthetic": boolean | null;
  "type": string;
}

export interface LineageNode {
  "count": number;
  "evidence": LineageEvidence[];
  "id": string;
  "label": string;
  "recorded": boolean;
  "state": "not_started" | "queued" | "running" | "waiting_dependency" | "waiting_approval" | "completed" | "failed" | "retrying" | "held" | "skipped" | "cancelled" | null;
  "summary": string;
}

export interface LinkCheck {
  "certificate_ends_at": string | null;
  "checked_at": string;
  "checked_by": string;
  "code": string;
  "duration_ms": number | null;
  "final_host": string | null;
  "http_status": number | null;
  "mobile_ready": boolean | null;
  "redirects": number | null;
  "result": "healthy" | "unhealthy" | "not_checked";
  "stand_in": boolean;
}

export interface LinkCheckIn {
  "brand_id": string;
  "tenant_id": string;
  "url": string;
}

export interface LinkContent {
  "found": string[];
  "holds": LinkHold[];
  /** null: not looked at by a person */
  "look": LinkLook | null;
  /** the digest of what a visitor sees: a look of a person counts as long as it stays the same */
  "look_sha256": string | null;
  "notice": LinkNotice | null;
  "read_at": string | null;
  /** the digest of the page as it was read */
  "sha256": string | null;
  "state": "ok" | "open" | "hold" | "unknown" | "not_asked";
  "unknown": string[];
}

export interface LinkHold {
  "code": string;
  "text": string;
}

export interface LinkLook {
  "approved_by": string | null;
  "device": string;
  "entry_id": string;
  "form": "refuses_wrong_input" | "accepts_wrong_input" | "no_form";
  "looked_by": string;
  "looked_on": string;
  /** may this signed-in person approve (confirm, activate) this record now */
  "may_decide"?: boolean;
  "notice": "seen" | "not_seen";
  "remark": string | null;
  "state": "in_order" | "problem" | "out_of_date" | "waiting" | "rejected";
  "thanks": "appears" | "does_not_appear" | "no_form";
  "touch": "easy" | "too_small";
  /** why not: nothing waits for a decision (NOT_OPEN), another role decides (ROLE), it is this person's own work, also under another account (OWN_WORK), this person started the check that proposed it (STARTED_REPAIR), the account is not connected (NOT_CONNECTED), its test did not pass (NOT_READY), it does not belong to the property this person is limited to (OTHER_PROPERTY) */
  "why_not"?: "NOT_OPEN" | "ROLE" | "OWN_WORK" | "STARTED_REPAIR" | "NOT_CONNECTED" | "NOT_READY" | "OTHER_PROPERTY" | null;
}

export interface LinkNotice {
  /** unknown: nobody looked for these words in the last 24 hours */
  "found": "visible" | "hidden" | "missing" | "unknown";
  /** the notice a person registered for this page */
  "words": string;
}

export interface LinkSearch {
  "points": string[];
  "read_at": string;
  "robots_read": boolean;
  "state": "ok" | "warning" | "unknown";
}

export interface LocalizeBody {
  "brand_id"?: string | null;
  "glossary"?: GlossaryTerm[];
  "source_asset_sha256"?: string | null;
  "source_segments": ScriptSegment[];
  "target_locales": string[];
  "translations"?: Translation[];
  "workflow_id": "W08" | "W09";
}

export interface LoginDenialList {
  "items": LoginDenialOut[];
}

export interface LoginDenialOut {
  "brand_id": string | null;
  "chain_index": number;
  "property_id": string | null;
  "reason": string | null;
  "recorded_at": UtcTimestamp;
  "subject_hash": string | null;
}

export interface LoginStartRequest {
  "brand_id"?: string | null;
  "property_id"?: string | null;
  "redirect_uri": string;
  "tenant_id": string;
}

export interface LoginStartResponse {
  "authorization_url": string;
  "expires_in_s": number;
  "state": string;
}

export interface LogoIn {
  "brand_id": string;
  "reference_id": string;
}

export interface LogoutResponse {
  "logout_url": string | null;
  "revoked": boolean;
  "revoked_sessions"?: number;
}

export interface LookBackCapacity {
  "came_in": number;
  "failed": number;
  "finished": number;
  "hours": number;
  /** null: nothing was finished, so it is not known */
  "hours_per_piece": number | null;
  /** begun later than two hours after they came in */
  "late": number;
  /** pieces that may be made at the same time */
  "places": number;
  "running": number;
  "state": "not_measured" | "full" | "room";
  "waiting": number;
}

export interface LookBackChoice {
  "key": "go_on" | "compare" | "change" | "stop" | "wait" | "more";
  "label": string;
}

export interface LookBackIn {
  "brand_id": string;
  "days": 7 | 30;
  "do_by": string;
  "expected_version": number;
  "finding": string;
  "job_id": string;
  "next_step": "go_on" | "compare" | "change" | "stop" | "wait" | "more";
  "next_text": string;
  "person": string;
}

export interface LookBackItem {
  "account_id": string;
  "baseline": StartingFigures;
  "days": 7 | 30;
  "due_on": string;
  "earlier": LookBackReview[];
  "format": string;
  "job_id": string;
  "limits": string[];
  "metrics": Record<string, number | null>;
  /** why this person may not write it: the piece belongs to another property */
  "not_yours"?: string | null;
  "period_end": string;
  "period_start": string;
  "platform": string;
  "published_at": string;
  "results": CountedResults[];
  "review": LookBackReview | null;
  "state": "measured" | "running" | "not_fetched" | "private" | "withdrawn" | "no_platform_figures";
  "state_text": string;
  "step": "not_yet" | "figures_missing" | "to_write" | "written" | "not_counted";
  "synthetic": boolean;
  "title": string;
  "version": number;
  "video_id": string | null;
}

export interface LookBackKept {
  "baseline": StartingFigures;
  /** null in a review written before this was kept */
  "capacity"?: LookBackCapacity | null;
  "metrics": Record<string, number | null>;
  "period_end": string;
  "period_start": string;
  "published_at": string;
  "results": CountedResults[];
  "state": "measured" | "running" | "not_fetched" | "private" | "withdrawn" | "no_platform_figures";
}

export interface LookBackPerson {
  "actor_id": string;
  "name": string;
}

export interface LookBackReview {
  "do_by": string;
  /** as they stood when it was written */
  "figures": LookBackKept;
  "finding": string;
  "limits": string[];
  "next_label": string;
  "next_step": "go_on" | "compare" | "change" | "stop" | "wait" | "more";
  "next_text": string;
  "person": string;
  "person_name": string;
  "version": number;
  "written_at": string;
  "written_by": string;
  "written_by_name": string;
}

export interface LookBackView {
  "brand_id": string;
  "capacity": LookBackCapacity;
  "days": number[];
  "items": LookBackItem[];
  "may_write": boolean;
  "next_steps": LookBackChoice[];
  "people": LookBackPerson[];
  "practice": boolean;
  "waiting": number;
  "why_not": string | null;
}

export interface LossSaid {
  "at": string;
  "by": string;
  "person_name": string;
  "reason": string;
}

export interface MadeFigure {
  "before": number;
  "series": number[];
  "series_before": number[];
  "test_fixture": number;
  "value": number;
}

export interface MadeFor {
  "audience": string | null;
  "basis": "work" | "only_property" | "made_from" | "person";
  "named_at": string;
  "named_by": string;
  "property_id": string | null;
  "property_kind"?: "branded" | "generic" | "adjacent" | null;
  "property_name": string | null;
}

export interface ManualEntry {
  "content"?: string;
  "format"?: string | null;
  "item_type"?: "article" | "social_post" | "metric" | "claim" | "quote" | "announcement" | "product_update" | "regulatory_change" | "market_signal" | "trend" | "opportunity" | "threat" | "financial_data" | "sentiment" | "custom" | "video" | null;
  "published_at"?: UtcTimestamp | null;
  "synthetic"?: boolean;
  "tags"?: string[];
  "title": string;
  "url"?: string | null;
}

export interface ManualEvidenceCreate {
  "access_reason": "connector_missing" | "quota_exhausted" | "access_denied" | "data_delayed" | "restricted";
  "ai_permission"?: "unknown" | "allowed" | "refused";
  "brand_id": string;
  "channel_id": string;
  "collector_role": "account_owner" | "brand_editor" | "analyst";
  "method": "native_ui_export" | "native_ui_reading" | "owner_report" | "independent_source" | "api_export" | "scrape";
  "observations": ManualObservationCreate[];
  "purposes": ("reporting" | "ai_analysis" | "retention")[];
  "restricted"?: boolean;
  "source_description": string;
  "variant"?: "youtube_search_diagnostics" | "whatsapp_channel_performance" | null;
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

export interface MapAdvice {
  "headline": string;
  "may_go_on": boolean;
  "text": string;
}

export interface MapAlert {
  "action": string;
  "at": string;
  /** null: it concerns the whole client */
  "brand_id": string | null;
  "client_name": string | null;
  "detail": string;
  "kind": "alert" | "incident";
  "link": string | null;
  "ref": string;
  /** somebody has seen it; it is still open */
  "seen": boolean;
  "severity": "info" | "warning" | "critical";
  /** repaired: a second person has not confirmed it yet */
  "state": "open" | "repaired";
  "tenant_id": string;
  "title": string;
}

export interface MapAlerts {
  /** the worst and newest first, not all */
  "items": MapAlert[];
  "serious": number;
  "total": number;
}

export interface MapBasis {
  /** how old the oldest or newest record behind it is; null: there is none */
  "at": string | null;
  "key": "search" | "relations" | "links" | "channels" | "rules";
  "label": string;
  "link": string | null;
  /** unknown: not recorded, not checked lately or only a stand-in */
  "state": "good" | "attention" | "unknown";
  "text": string;
}

export interface MapCounts {
  "approved": number;
  "decision": number;
  "ended": number;
  "person": number;
  "published": number;
  "scheduled": number;
  /** in the making, but without news for 30 minutes */
  "silent": number;
  "working": number;
  "wrong": number;
}

export interface MapMoney {
  "estimated_microcredits": number | null;
  "real_requests": number;
  "requests_without_cost": number;
  "runs": number;
  "runs_without_estimate": number;
  "used_microcredits": number | null;
}

export interface MapNode {
  "counts": MapCounts;
  "id": string;
  "label": string;
  "last_news": string | null;
  "level": "agency" | "subject" | "client" | "brand" | "property" | "platform" | "role" | "automation" | "piece";
  /** a client that takes no part now: nothing starts for it and it is not counted above */
  "standing"?: "suspended" | "archived" | null;
  "state": "stopped" | "wrong" | "unknown" | "person" | "decision" | "working" | "ok" | "empty";
  "status"?: string | null;
}

export interface MapPerson {
  "part": string;
  "who": string;
}

export interface MapPiece {
  "approval_id": string | null;
  /** the stored steps contradict each other; nothing about the piece is then taken as known */
  "broken": string | null;
  "content_id": string;
  "costs_visible": boolean;
  "execution": string | null;
  /** who has to do with it now; null: not shown to a client account */
  "people": MapPerson[] | null;
  "reason": string;
  /** null: not shown to a client account */
  "requests": MapRequest[] | null;
  "required_action": string | null;
  "status": string;
  "status_label": string;
  "steps": MapPieceStep[];
  "version": number;
}

export interface MapPieceStep {
  "at": string | null;
  "key": string;
  "label": string;
  "reason": string;
  "status": string;
}

export interface MapPlan {
  "accepted": number;
  "approved": number;
  "brand_id": string;
  "brand_name": string;
  "live": number;
  /** planned pieces this month; null: nothing is planned */
  "planned": number | null;
  "proposed": number;
  "staged": number;
}

export interface MapPlatform {
  /** connected or planned accounts; null: not counted on this level */
  "accounts": number | null;
  "counts": MapCounts;
  "id": string;
  "label": string;
  "last_news": string | null;
  "level": "agency" | "subject" | "client" | "brand" | "property" | "platform" | "role" | "automation" | "piece";
  /** a client that takes no part now: nothing starts for it and it is not counted above */
  "standing"?: "suspended" | "archived" | null;
  "state": "stopped" | "wrong" | "unknown" | "person" | "decision" | "working" | "ok" | "empty";
  "status"?: string | null;
}

export interface MapReached {
  /** by the website, by a person, or practice; never added up */
  "how": "reported" | "by_hand" | "practice";
  "results": number;
  "visits": number;
}

export interface MapRequest {
  "at": string | null;
  "cost_microcredits": number | null;
  "model": string | null;
  "note": string | null;
  "provider": string;
  "real": boolean;
  "reserved_microcredits": number | null;
  "state": string;
  "what": string | null;
}

export interface MapStep {
  /** '-' where nothing is recorded for this level */
  "id": string;
  "label": string;
  "level": "agency" | "subject" | "client" | "brand" | "property" | "platform" | "role" | "automation" | "piece";
}

export interface MapStop {
  "level": string;
  "message": string;
}

export interface MapStream {
  /** null: no source has reported any, see why */
  "figures": MapReached[] | null;
  /** different opportunities of this kind in the research that is read */
  "found": number;
  "key": string;
  "label": string;
  "meaning": string;
  /** those that have not run out */
  "open": number;
  /** pieces about the same subject */
  "pieces": number;
  /** those that come from test material */
  "practice": number;
  "published": number;
  "why": string | null;
}

export interface MeasuredReviewIn {
  "brand_id": string;
  "hours"?: 6 | 24 | 72;
  /** how long a piece may wait before the work on it begins */
  "longest_wait_minutes": number;
  /** what the accounts at the providers allow, from the contract; not known: the number is never raised */
  "provider_pieces_per_hour"?: number | null;
}

export interface MediaAssetRecord {
  "asset_id": string;
  "asset_role"?: string | null;
  "backend": "local" | "s3" | "cloudinary" | "managed";
  "brand_id": string;
  "byte_size": number;
  "created_at"?: string | null;
  "duration_ms"?: number | null;
  "expired_by_date": boolean;
  "expires_at"?: string | null;
  "height"?: number | null;
  "kind"?: string | null;
  "label": string;
  "license_status": string;
  "made_for"?: MadeFor | null;
  "mime_type"?: string | null;
  "on_hold"?: boolean;
  "provenance": Record<string, unknown>;
  "registered_by": string;
  "registered_human": boolean;
  "retention_days": number;
  "rights_status": "BLOCKED" | "CLEARED_PENDING_HUMAN";
  "sha256": string;
  "source": string;
  "state": "ACTIVE" | "SOFT_DELETED" | "EXPIRED" | "PURGE_PENDING" | "PURGED";
  "storage_key": string;
  "storage_object"?: MediaStorageObject | null;
  "synthetic": boolean;
  "width"?: number | null;
}

export interface MediaCapabilityResponse {
  "approval_effect"?: "NONE";
  "assets"?: RenderedAsset[];
  "capability": "encoding_qa" | "audio_qa" | "localization" | "audio_clearance";
  "publish"?: "BLOCKED";
  "reason": string;
  "runs": CapabilityRun[];
  "source_assets": string[];
  "status": "COMPLETED" | "NEEDS_REVIEW" | "HELD" | "DENIED" | "FAILED";
  "synthetic"?: true;
  "workflow_id": string;
}

export interface MediaInfo {
  "aspect"?: string | null;
  "audio_codec"?: string | null;
  "audio_stats"?: Record<string, number> | null;
  "bits_per_sample"?: number | null;
  "byte_size": number;
  "channels"?: number | null;
  "duration_ms"?: number | null;
  "format": "png" | "jpeg" | "gif" | "svg" | "wav" | "mp4" | "mp3" | "webm" | "unknown";
  "height"?: number | null;
  "inspected_by"?: "stdlib-header-parser.v1";
  "kind": "image" | "audio" | "video" | "unknown";
  "mime_type": string | null;
  "problems"?: string[];
  "sample_rate_hz"?: number | null;
  "sha256": string;
  "tracks"?: TrackInfo[];
  "video_codec"?: string | null;
  "width"?: number | null;
}

export interface MediaItem {
  "brand_id": string;
  "bytes": number;
  "created_at": string | null;
  "kind": "image" | "video" | "audio" | "subtitle" | "document";
  "mime": string | null;
  "run_id": string | null;
  "sha256": string;
  "source": "render" | "provider" | "upload";
  "synthetic": boolean;
}

export interface MediaJobList {
  "items": MediaJobOut[];
  "synthetic"?: true;
}

export interface MediaJobLive {
  "activity"?: Record<string, unknown> | null;
  "workflow_status"?: string | null;
}

export interface MediaJobOut {
  "activity_attempts": number;
  "attempt": number;
  "brand_id": string;
  "cancel_requested_at": UtcTimestamp | null;
  "correlation_id": string;
  "created_at": UtcTimestamp;
  "created_by": string;
  "error_code": string | null;
  "error_detail": string | null;
  "events"?: (Record<string, unknown>)[] | null;
  "finished_at": UtcTimestamp | null;
  "job_id": string;
  "job_type": string;
  "live": MediaJobLive | null;
  "outcome"?: "created" | "existing" | "requeued" | null;
  "output": Record<string, unknown> | null;
  "output_assets": string[];
  "output_sha256": string | null;
  "progress_pct": number;
  "publish": "BLOCKED";
  "request_sha256": string;
  "reused_output": boolean;
  "stage": string;
  "started_at": UtcTimestamp | null;
  "state": "QUEUED" | "RUNNING" | "SUCCEEDED" | "FAILED" | "CANCELLED";
  "synthetic": true;
  "terminal": boolean;
  "updated_at": UtcTimestamp;
  "worker_identity": string | null;
  "workflow_id": string;
}

export interface MediaList {
  "items": MediaItem[];
  "total": number;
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

export interface MediaRightsBody {
  "brand_id"?: string | null;
  "decision": "CLEARED" | "RESTRICTED" | "REVOKED";
  /** reference to the licence record; never the document or a secret */
  "evidence_ref"?: string | null;
  "expires_at"?: UtcTimestamp | null;
  "licensor"?: string | null;
  "reason": string;
  "uses"?: ("youtube" | "whatsapp" | "telegram" | "facebook")[];
}

export interface MediaRightsResponse {
  "approval_effect"?: "NONE";
  "asset_sha256": string;
  "decidable": boolean;
  "effective": EffectiveRights;
  "history": RightsDecisionRecord[];
  "registered_by": string;
  "source": string;
  "synthetic": boolean;
}

export interface MediaStatus {
  "approved_at": string | null;
  "approved_by": string | null;
  "code": string | null;
  "development_test": boolean;
  "origin": "TEST_FIXTURE" | "REAL_AI_GENERATED" | "OWN_RENDER" | "UPLOADED" | "UNKNOWN";
  "reason": string | null;
  "rehearsed": boolean;
  "release": "NOT_APPROVED" | "APPROVED_FOR_PUBLICATION";
}

export interface MediaStorageObject {
  "bytes": number;
  "delivery_type": "authenticated" | "private";
  "etag"?: string | null;
  "format"?: string | null;
  "provider": string;
  "public_id": string;
  "resource_type": "image" | "video" | "raw";
  "synthetic": boolean;
  "version": number;
}

export interface MediaStorageUsage {
  "billing_scope": "NON_BILLABLE";
  "client_urls_issued": number;
  "delivered_bytes"?: number | null;
  "deliveries": number;
  "derived_operations"?: number | null;
  "price": "PENDING_OWNER";
  "provider": string;
  "purges": number;
  "stored_bytes"?: number | null;
  "stored_objects": number;
  "uploaded_bytes"?: number | null;
  "uploads": number;
  "uploads_uncertain": number;
}

export interface MediaStoreConnect {
  "file_mb": number;
  /** stated by the person; another plan is refused */
  "plan_costs_nothing_extra": boolean;
  "reason": string;
  "total_gb": number;
  "uploads": number;
}

export interface MediaStoreStop {
  "reason": string;
}

export interface MediaStoreView {
  "bytes_stored": number;
  "keys_present": boolean;
  "limits": StoreLimits | null;
  /** finished pieces are stored there now */
  "open": boolean;
  "problems": StoreProblem[];
  /** the switch and the place for the keys belong to whoever runs the server */
  "switched_on": boolean;
  "uploads_used": number;
}

export interface MediaWorkersOut {
  "core_pollers": number | null;
  "core_queue": string;
  "dispatch": string;
  "limits": Record<string, unknown>;
  "media_pollers": number | null;
  "media_queue": string;
  "note": string;
  "synthetic"?: true;
}

export interface MemberAccess {
  "access_expires_at": string | null;
  "access_mode": "all" | "selected";
  "actor_id": string;
  "brand_id": string | null;
  "display_name": string;
  "ended": boolean;
  "grants": AccessGrant[];
  "include_new_brands": boolean;
  "include_role": "viewer" | "analyst" | "approver" | "editor" | "publisher" | "full" | null;
  /** the account itself is limited to this property; no grant goes beyond it */
  "only_property": OnlyProperty | null;
  "possible_roles": ("viewer" | "analyst" | "approver" | "editor" | "publisher" | "full")[];
  "roles": string[];
  "status": string;
  "version": number;
  "whole_client": boolean;
}

export interface MemberAccessIn {
  "access_expires_at"?: UtcTimestamp | null;
  "expected_version": number;
  "grants": AccessGrantIn[];
  "include_new_brands"?: boolean;
  "include_role"?: "viewer" | "analyst" | "approver" | "editor" | "publisher" | "full" | null;
  "reason": string;
}

export interface MemberEffects {
  "revoked_invitations": number;
  "revoked_memberships": number;
  "revoked_sessions": number;
}

export interface MemberEventList {
  "items": MemberEventOut[];
  "total": number;
}

export interface MemberEventOut {
  "actor_id": string;
  "changed_by": string;
  "created_at": string;
  "detail": Record<string, unknown> | null;
  "event_id": string | number;
  "from_status": string | null;
  "member_version": number;
  "reason": string | null;
  "to_status": string;
}

export interface MemberLifecycleOut {
  "account_ids"?: string[] | null;
  "actor_id": string;
  "brand_id": string | null;
  "created_at": string;
  "display_name": string;
  "effects": MemberEffects;
  "roles": string[];
  "sign_in"?: SignInResult | null;
  "status": "invited" | "active" | "suspended" | "removed" | "disabled";
  "status_reason"?: string | null;
  "updated_at": string;
  "version": number;
}

export interface MembershipCreate {
  "actor_id": string;
  "brand_id"?: string | null;
  "issuer"?: string | null;
  "kind"?: "internal" | "client";
  "property_id"?: string | null;
  "roles": string[];
  "subject": string;
}

export interface MembershipList {
  "items": MembershipOut[];
}

export interface MembershipOut {
  "account_status": string;
  "account_status_reason": string | null;
  "active": boolean;
  "actor_id": string;
  "brand_id": string | null;
  "created_at": UtcTimestamp;
  "created_by": string;
  "human": boolean;
  "kind": string;
  "last_login_at": UtcTimestamp | null;
  "membership_id": string;
  "mfa_required_roles": string[];
  "previous_membership_id"?: string | null;
  "property_id": string | null;
  "revoked_at": UtcTimestamp | null;
  "revoked_by": string | null;
  "revoked_sessions"?: number;
  "roles": string[];
  "sign_in"?: SignInResult | null;
  "subject": string;
  "tenant_id": string;
  "user_id": string;
}

export interface MemoryList {
  "brand_id": string;
  "embedder_id": string;
  "items": (Record<string, unknown>)[];
  "real_embeddings": "DISABLED" | "ENABLED";
  "synthetic": boolean;
}

export interface MessageAddress {
  "address": string;
  "asked_at": string;
  "asked_by": string;
  "brand_id": string | null;
  "brand_name": string | null;
  "decided_at": string | null;
  "decided_person": string | null;
  "decided_reason": string | null;
  /** given up in the last 30 days */
  "given_up": number;
  "last_sent_at": string | null;
  "name": string;
  "next_at": string | null;
  "problem": string | null;
  /** received in the last 30 days */
  "sent": number;
  "state": "asked" | "allowed" | "refused" | "stopped";
  "stopped_at": string | null;
  "target_id": string;
  /** of the message that waits now */
  "tries": number;
}

export interface MessageAddressIn {
  /** https, a name, no port, no question mark */
  "address": string;
  /** null: every brand of the client */
  "brand_id"?: string | null;
  /** the system that gets the messages */
  "name": string;
}

export interface MessageAddresses {
  "brands": InterfaceBrand[];
  "items": MessageAddress[];
  "most": number;
  /** false: the operator has not switched messages on; nothing is sent */
  "on": boolean;
}

export interface MessageDecisionIn {
  "outcome": "allow" | "refuse" | "stop";
  "person_name": string;
  "reason": string;
}

export interface Meter {
  "meter": string;
  "provider_id": string;
  "unit": string;
}

export interface MetricDefinitionOut {
  "aggregation": "sum" | "latest" | "ratio";
  "denominator": string | null;
  "key": string;
  "label": string;
  "people": boolean;
  "unit": string;
}

export interface MissingFiles {
  "bytes_not_found": number | null;
  "place": string;
  "records": number;
}

export interface ModalityEvalCreate {
  "inputs"?: Record<string, Record<string, unknown>> | null;
  "modalities"?: ("text" | "image" | "embedding" | "speech")[] | null;
  "mode"?: "mock";
}

export interface ModalityEvalReport {
  "approval_effect"?: "NONE";
  "counts": Record<string, number>;
  "evidence_effect"?: "NONE";
  "live_validated"?: false;
  "network_calls": number;
  "provider_id"?: "mock";
  "results": ModalityResultOut[];
  "synthetic"?: true;
}

export interface ModalityResultOut {
  "checks": string[];
  "modality": "text" | "image" | "embedding" | "speech";
  "problems": string[];
  "request": Record<string, unknown>;
  "status": "PASS" | "FAIL" | "HELD" | "ERROR";
  "synthetic"?: true;
}

export interface MonitorAgent {
  "department": string | null;
  "failed_steps": number;
  "has_handler": boolean;
  "last_active_at": string | null;
  "name": string;
  "on_request": boolean;
  "owns_steps_in": string[];
  "path": "EXECUTABLE" | "PROPOSED_ONLY" | "BLOCKED_BY_POLICY" | "DISABLED_BY_SCOPE" | "NO_PATH";
  "path_reason": string | null;
  "ran_in": string[];
  "recently_active": boolean;
  "role_id": string;
  "steps": number;
}

export interface MonitorCheck {
  "id": string;
  "name": string | null;
  "reason": string | null;
  "state": "not_started" | "queued" | "running" | "waiting_dependency" | "waiting_approval" | "completed" | "failed" | "retrying" | "held" | "skipped" | "cancelled";
  "status": string;
}

export interface MonitorContext {
  "execution_id": string;
  "key": string | null;
  "records": number;
  "source": string | null;
  "status": string | null;
  "trust": string | null;
}

export interface MonitorCounts {
  "executable": number;
  "executions": number;
  "on_request_only": number;
  "recently_active": number;
  "registered": number;
  "with_handler": number;
}

export interface MonitorDefinitions {
  "executable": string;
  "on_request_only": string;
  "recently_active": string;
  "registered": string;
  "with_handler": string;
}

export interface MonitorExecution {
  "brand_id": string;
  "created_at": string;
  "execution_id": string;
  "kind": "production_run" | "workflow";
  "pipeline": string | null;
  "run_status": string | null;
  "state": "not_started" | "queued" | "running" | "waiting_dependency" | "waiting_approval" | "completed" | "failed" | "retrying" | "held" | "skipped" | "cancelled";
  "status": string;
  "tenant_id": string;
  "topic": string | null;
  "updated_at": string;
  "workflow_id": string | null;
}

export interface MonitorExecutionList {
  "items": MonitorExecution[];
  "more": boolean;
  "synthetic": true;
}

export interface MonitorExplanation {
  "checks": MonitorCheck[];
  "context": MonitorContext[];
  "costs_visible": boolean;
  "decision": DecisionSummary;
  "detail_level": "internal" | "client";
  "execution": MonitorExecution;
  "family": FamilyMember[];
  "knowledge": MonitorKnowledge[];
  "memory": MonitorMemory;
  "proposals": MonitorProposal[];
  "providers": MonitorProvider[];
  "routing": MonitorRouting[];
  "sources": MonitorSource[];
  "synthetic": true;
  "withheld": string[];
}

export interface MonitorKnowledge {
  "capability_id": string | null;
  "claim_support": boolean;
  "created_at": string;
  "execution_id": string;
  "freshness": string | null;
  "item_id": string;
  "item_ref": string;
  "level": "shared" | "client" | "brand";
  "node_path": string | null;
  "permission_basis": string | null;
  "purpose": string;
  "role_id": string | null;
  "score": number | null;
  "source_label": string | null;
  "step_id": string;
  "synthetic": boolean;
  "title": string | null;
  "usage": "context" | "provided" | "cited";
}

export interface MonitorLineage {
  "edges": LineageEdge[];
  "execution": MonitorExecution;
  "missing": string[];
  "nodes": LineageNode[];
  "root_execution_id": string;
  "synthetic": true;
  "withheld": string[];
}

export interface MonitorMemory {
  "brand": number;
  "category": number;
  "written": string[];
}

export interface MonitorOverview {
  "agents": MonitorAgent[];
  "clients": number;
  "counts": MonitorCounts;
  "definitions": MonitorDefinitions;
  "note": string;
  "since": string;
  "synthetic": true;
  "window_days": number;
  "workflows": MonitorWorkflow[];
}

export interface MonitorProposal {
  "at": string | null;
  "id": string | null;
  "kind": "learning" | "annex" | "supporting";
  "label": string;
  "state": "not_started" | "queued" | "running" | "waiting_dependency" | "waiting_approval" | "completed" | "failed" | "retrying" | "held" | "skipped" | "cancelled";
  "status": string | null;
}

export interface MonitorProvider {
  "attempts": number;
  "cost_microcredits": number | null;
  "created_at": string;
  "error_kind": string | null;
  "model_id": string | null;
  "operation": string;
  "provider_id": string;
  "request_id": string;
  "state": string;
  "synthetic": boolean;
}

export interface MonitorRouting {
  "attempt": number | null;
  "authorized": boolean;
  "capability_id": string | null;
  "execution_id": string;
  "rejected": RejectedAgent[];
  "restrictions": string[];
  "role_id": string;
  "role_name": string | null;
  "selected_because": string[];
  "status": string;
  "step_id": string | null;
  "workflow_id": string | null;
}

export interface MonitorSource {
  "freshness": string | null;
  "items": number;
  "kind": string | null;
  "label": string | null;
  "level": "shared" | "client" | "brand" | "research";
  "permission_basis": string | null;
  "source_ref": string;
  "synthetic": boolean;
}

export interface MonitorWorkflow {
  "agents": string[];
  "executable_steps": number;
  "executions": number;
  "name": string;
  "path": "EXECUTABLE" | "PROPOSED_ONLY" | "BLOCKED_BY_POLICY" | "DISABLED_BY_SCOPE" | "NO_PATH";
  "status_counts": StatusCount[];
  "steps": number;
  "workflow_id": string;
}

export interface MonitoringRunCreate {
  "actions"?: CockpitActionIn[];
  "brand_id"?: string | null;
  "candidates"?: OptimizationCandidate[];
  "compared"?: EngineComparison[];
  "decision_actions"?: string[];
  /** Mission 45: the server reads everything below from the stored records of the brand; send none of it then */
  "from_records"?: boolean;
  "metrics"?: CockpitMetric[];
  "note"?: string | null;
  "records"?: OpsRecord[];
  "viewer"?: "client" | "team";
}

export interface MyData {
  "holds": LegalHold[];
  "not_reached": string[];
  "on_hold": boolean;
  "requests": PrivacyRequest[];
  "rules": PrivacyRule[];
  "waiting_days": number[];
}

export interface MyPlan {
  "credit_price": CreditPrice | null;
  "credits": WalletOut;
  "exception": WorkException | null;
  "history": SubscriptionEvent[];
  "limits": LimitUse[];
  /** new paid work may start: a running subscription, or a recorded exception */
  "may_work": boolean;
  "monthly_credit_limit_microcredits": number | null;
  "own_brands_only": boolean;
  "payments_on": boolean;
  "sees_documents": boolean;
  "subscription": SubscriptionOut | null;
}

export interface NamedPerson {
  "actor_id": string;
  "name": string;
}

export interface NativeApproval {
  "approval_id": string;
  "approver_id": string | null;
  "asset_hash": string;
  "content_version": number;
  "decision": string;
  "for_publication": boolean;
  "requested_by": string;
  /** why the person who asks cannot decide, by the rules of the decision itself; empty: they may */
  "why_not": "ROLE" | "OTHER_PROPERTY" | "OWN_WORK" | "TAKEN_OVER" | "SIGNED" | "CLOSED" | null;
  /** the same for an approval for publication, which also needs a person signed in with an account of their own */
  "why_not_publish": "ROLE" | "OTHER_PROPERTY" | "OWN_WORK" | "TAKEN_OVER" | "SIGNED" | "CLOSED" | "NO_ACCOUNT" | null;
}

export interface NativeBody {
  "description": string | null;
  "poll_options": string[];
  "poll_question": string | null;
  "tags": string[];
  "text": string | null;
  "title": string | null;
}

export interface NativeBodyIn {
  "description"?: string | null;
  "poll_options"?: string[] | null;
  "poll_question"?: string | null;
  "tags"?: string[] | null;
  "text"?: string | null;
  "title"?: string | null;
}

export interface NativeEditIn {
  "body": NativeBodyIn;
  "revision": number;
}

export interface NativeFormat {
  "available": boolean;
  "format": string;
  "label": string;
  "limits": NativeLimit[];
  "note": string | null;
  "platform": string;
  "reason": string | null;
  "settings": Record<string, unknown>;
  "settings_from": string;
}

export interface NativeLimit {
  "field": string;
  "unit": string;
  "value": number | null;
}

export interface NativeMakeIn {
  "format": string;
  "language"?: string | null;
  "platform": string;
}

export interface NativeRevisionIn {
  "revision": number;
}

export interface NativeSettingsIn {
  "format": string;
  "language"?: string | null;
  "note"?: string | null;
  "platform": string;
  "settings": Record<string, unknown>;
  "whole_brand"?: boolean;
}

export interface NativeVersion {
  "approval": NativeApproval | null;
  "body": NativeBody;
  "changed_after_approval": boolean;
  "checks": PassportCheck[];
  "created_at": string;
  "created_by": string;
  "fields": string[];
  "files": Record<string, string[]>;
  "format": string;
  "label": string;
  /** empty: the language of the piece */
  "language": string | null;
  "link": string | null;
  "native_id": string;
  "note": string | null;
  "passport_sha256": string;
  "platform": string;
  "revision": number;
  "settings_from": string;
  "withdrawn": boolean;
}

export interface NativeView {
  "can_change": boolean;
  "content_id": string;
  "formats": NativeFormat[];
  "off": PlatformOff[];
  "property_id": string | null;
  "versions": NativeVersion[];
  "why_not": string | null;
}

export interface NativeWithdrawIn {
  "note": string;
  "revision": number;
}

export interface NewAssetRequest {
  "checks": string[];
  "need": AssetNeed;
  "reason": string;
  "status"?: "REQUESTED_NOT_AUTHORIZED";
}

export interface NewPageRequest {
  "cluster_key": string;
  "title": string;
}

export interface NewsPick {
  "run_id": string;
  "signal_id": string;
}

export interface NextPerson {
  /** null: nobody is named for the channel, or the person is no longer active */
  "actor_id": string | null;
  "name": string | null;
  "text": string;
}

export interface NextPlan {
  "billing_period": "month" | "year";
  "plan_id": string;
  "plan_name": string | null;
}

export interface NextSteps {
  "brand_id": string;
  "groups": StepGroup[];
  "pieces": StepPiece[];
  "places": StepWord[];
  "purposes": StepWord[];
}

export interface NicheSelection {
  "is_primary": boolean;
  "node"?: TaxonomyNodeOut | null;
  "node_id": string;
  "selected_at"?: string | null;
  "selected_by": string;
  "selection_id": string;
  "unusable_reason"?: string | null;
  "usable": boolean;
}

export interface NodeChange {
  "field": string;
  "kind": "added" | "removed" | "changed";
}

export interface NodeInspector {
  "agents"?: StepAgent[] | null;
  "approval": StepApproval | null;
  "assets": number;
  "attempts"?: number | null;
  "checks": Check[];
  "child": RunLink | null;
  "component"?: string | null;
  "confidence"?: number | string | null;
  "content_id": string | null;
  "cost"?: StepCost | null;
  "cost_microcredits"?: number | null;
  "decision"?: StepDecision | null;
  "duration_ms": number | null;
  "error_code"?: string | null;
  "evidence_ids"?: string[] | null;
  "facts": Fact[];
  "finished_at": string | null;
  "gate"?: string | null;
  "group": string | null;
  "history": TimelineEntry[];
  "id": string;
  "inputs"?: string[] | null;
  "kind": string;
  "label": string;
  "made_with"?: string | null;
  "media": StepAsset[];
  "origin": "real" | "simulated" | "none";
  "outputs"?: string[] | null;
  "position": GraphPosition | null;
  "preview_sha256"?: string | null;
  "provider"?: StepProvider | null;
  "purpose": string | null;
  "reason": string | null;
  "recovery"?: string | null;
  "requests"?: StepRequest[] | null;
  "sources"?: StepSource[] | null;
  "stages": StageOfStep[];
  "started_at": string | null;
  "state": "not_started" | "queued" | "running" | "waiting_dependency" | "waiting_approval" | "completed" | "failed" | "retrying" | "held" | "skipped" | "cancelled";
  "sub": string | null;
  "tools"?: string[] | null;
}

export interface NotAddedTopic {
  "code": string;
  "same_as"?: string | null;
  "subject": string;
  "why": string;
}

export interface NotDecidedTopic {
  "code": string;
  "subject"?: string | null;
  "topic_id": string;
  "why": string;
}

export interface NotPublications {
  "prepared_schedules": number;
  "private_uploads": number;
  "synthetic_deliveries": number;
  "synthetic_receipts": number;
}

export interface NotUsable {
  "id": string;
  "source": string;
  "text": string;
  "why": string;
}

export interface NoticeCategory {
  "category": string;
  "name": string;
  "sides": NoticeSide[];
}

export interface NoticeDecision {
  /** UTC */
  "decided_at": string;
  "decision": "approved" | "refused" | "withdrawn";
  "event_id": string;
  "person_name": string;
  /** as stated by whoever recorded it; nobody checked it */
  "qualification_stated": string;
  "reason": string;
  "role": "platform_admin" | "financial_reviewer";
  /** UTC; only an approval has an end */
  "valid_until": string | null;
}

export interface NoticeDecisionIn {
  /** the decision shown on the page */
  "after"?: string | null;
  "brand_id"?: string | null;
  /** how long an approval counts; null: until it is withdrawn or replaced */
  "days"?: number | null;
  "decision": "approved" | "refused" | "withdrawn";
  /** who read the notice and decided */
  "person_name": string;
  /** as this person states it */
  "qualification": string;
  "reason": string;
  /** with brand_id: only for this brand */
  "tenant_id"?: string | null;
}

export interface NoticeIn {
  "brand_id"?: string | null;
  "category": string;
  /** one of ``languages`` */
  "language": string;
  "reason": string;
  /** with brand_id: only for this brand */
  "tenant_id"?: string | null;
  "text": string;
}

export interface NoticeLanguage {
  "language": string;
  "name": string;
}

export interface NoticeSide {
  /** the digest of the version in force for this place */
  "in_force": string | null;
  "language": string;
  "language_name": string;
  /** why none is in force */
  "missing": string | null;
  /** newest first; the brand's own come before those for everybody */
  "versions": NoticeVersion[];
}

export interface NoticeVersion {
  "decision": NoticeDecision | null;
  "for_brand": string | null;
  /** the digest a decision is about */
  "notice_sha256": string;
  "origin": "built_in" | "page";
  "state": "draft" | "in_force" | "replaced" | "refused" | "withdrawn" | "ended";
  "text": string;
  "version": number;
  "written_at": string | null;
  /** null: a text of the software */
  "written_by": string | null;
}

export interface NotificationList {
  "items": NotificationOut[];
  "total": number;
}

export interface NotificationOut {
  "brand_id": string | null;
  "created_at": string;
  "detail": string;
  "kind": string;
  "notification_id": string;
  "read_at": string | null;
  "severity": "info" | "warning" | "critical";
  "subject_id": string | null;
  "subject_type": string | null;
  "title": string;
}

export interface Observation {
  "evidence_ref": string;
  "measure_class"?: string;
  "metric": string;
  "missing_reason"?: string | null;
  "observation_id": string;
  "observed_at": string;
  "platform": string;
  "source": string;
  "synthetic": boolean;
  "unit"?: string;
  "value": number;
  "window_end_at": string;
  "window_start_at": string;
}

export interface ObservationFigure {
  "label": string;
  "platform": string;
  "value": number;
}

export interface ObservationPiece {
  "approved_at": string | null;
  "content_id": string;
  "results": ObservationFigure[];
  "state": "approved" | "in_work" | "refused" | "taken_back";
  "title": string;
  "why": string | null;
}

export interface ObservationResult {
  "begun": boolean;
  "confirmed_at": string | null;
  "first_step_minutes": number | null;
  "how": "entered" | "taken_over" | "found";
  "piece_minutes": number | null;
  "pieces": ObservationPiece[];
  "practice": boolean;
  "ref": string;
  "seen_by": string[];
  "topic": string;
  "why_no_piece": string | null;
}

export interface ObservationResultList {
  "brand_id": string;
  "items": ObservationResult[];
  "limited": boolean;
  "more": number;
  "pieces_not_recorded": number;
  "sources": ObservationSource[];
}

export interface ObservationSource {
  "approved": number;
  "practice": boolean;
  "read_after_minutes": number | null;
  "read_every_minutes": number | null;
  "source": string;
  "usual_piece_minutes": number | null;
  "usual_step_minutes": number | null;
  "with_piece": number;
}

export interface OfferProvider {
  "max_microcredits": number;
  "max_usd": string;
  "provider_id": string;
}

export interface OfferedNews {
  "claim": string;
  "day": string;
  "expires_at": string;
  "language": string;
  "observed_at": string;
  /** it names a mail address, a phone or a card number; the statement is left empty */
  "personal": boolean;
  "run_id": string;
  "seen_by": string[];
  "signal_id": string;
  "topic": string;
  "why_not": string | null;
}

export interface OfferedPage {
  /** empty: for texts in every language */
  "languages": string[] | null;
  "purpose": string;
  "url": string;
}

export interface OfferedPlan {
  "name": string;
  "plan_id": string;
  "price_month_paisa": number | null;
  "trial_days": number;
}

export interface OfficialSource {
  "looked_on": string;
  "title": string;
  "url": string;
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

export interface OnlyProperty {
  "brand_id": string;
  "name": string;
  "property_id": string;
}

export interface OpenOrder {
  "brand_id": string | null;
  "brand_name": string | null;
  "charged": "yes" | "no" | "unknown";
  "client_name": string | null;
  "model_id": string | null;
  /** false: the answer may still come */
  "needs_person": boolean;
  "operation": string;
  "provider_id": string;
  /** the number of the order at the provider, where it is known */
  "provider_ref": string | null;
  "request_id": string;
  /** stays reserved until the order is settled */
  "reserved_micro_usd": number | null;
  "sent_at": string;
  "since": string;
  "tenant_id": string;
  "why": string;
  /** only a billing approver of this client may */
  "you_may_settle": boolean;
}

export interface OpenOrderList {
  "answer_limit_minutes": number;
  "items": OpenOrder[];
}

export interface OperationClient {
  "client_name": string;
  "costs": CostSum;
  "credits_used_microcredits": number;
  "pieces": number;
  "pieces_delivered": number;
  "tenant_id": string;
}

export interface OperationReport {
  "beside_the_price": BesideThePrice[];
  "clients": OperationClient[];
  "costs": CostSum;
  "end": string;
  "shared_costs": ReportedCost[];
  "start": string;
  /** orders that name neither a piece nor an agent; in no other sum */
  "without_a_purpose": CostSum;
}

export interface Opportunity {
  "competitors": string[];
  "components": OpportunityComponents;
  "confidence": number;
  "decision": "act" | "prepare" | "observe";
  "engine": string;
  "evidence_item_ids": string[];
  "external_count": number;
  "gates": Gate[];
  "label": string;
  "latest_published_at": UtcTimestamp;
  "own_count": number | null;
  "rationale": string;
  "score": number;
  "synthetic": boolean;
  "topic": string;
}

export interface OpportunityComponents {
  "competitor_coverage": number;
  "evidence": number;
  "gap": number | null;
  "recency": number;
}

export interface OpportunityReport {
  "formula": string;
  "opportunities": Opportunity[];
  "own_coverage_basis": "own_property_sources" | "not_reported";
  "window_days": number;
}

export interface OpsRecord {
  "brand_id": string;
  "label": string;
  "record_id": string;
  "supplier_cost"?: number | null;
  "value": number | null;
}

export interface OptimizationCandidate {
  "baseline_units": number;
  "candidate_id": string;
  "candidate_units": number;
  "independent_regression": "PASS" | "FAIL" | null;
  "proposed_by": string;
  "regression_run_by"?: string | null;
}

export interface OrchestrationSegment {
  "action": "SUBMITTED" | "REUSED" | "RETRIED" | "RECLAIMED" | "RECONCILE_BY_ID" | "FAILED_RETRY_NOT_REQUESTED" | "NOT_ATTEMPTED" | "STATUS_ONLY";
  "attempt"?: number | null;
  "captions_sha256"?: string | null;
  "chars": number;
  "chunk_sha256": string;
  "clip_sha256"?: string | null;
  "duplicate_reason"?: string | null;
  "duration_ms"?: number | null;
  "failure_code"?: string | null;
  "hold_reason"?: string | null;
  "index": number;
  "job_id"?: string | null;
  "next_step": string;
  "prior_state"?: string | null;
  "state": string;
  "synthetic": boolean;
  "task_id": string;
}

export interface OrderEnded {
  "state": "CANCELLED";
}

export interface OrderOut {
  /** the paid account that was used, as a person named it; null: not named */
  "account": string | null;
  /** the stored file this order made; null: none, or not known */
  "asset_sha256": string | null;
  "attempt": number | null;
  "brand_id": string | null;
  "brand_name": string | null;
  "checked": string | null;
  "client_name": string | null;
  "content_id": string | null;
  "content_title": string | null;
  "cost": CostOut;
  "created_at": string;
  "day": string;
  "decision": string | null;
  "delivered": boolean | null;
  "department": string | null;
  "execution_id": string | null;
  "format": string | null;
  "input_units": number | null;
  "model_id": string | null;
  "operation": string;
  "output_units": number | null;
  "part": string | null;
  "platform": string | null;
  "provider_credits": number | null;
  "provider_id": string;
  "request_id": string;
  "role_id": string | null;
  "role_name": string | null;
  "seconds": number | null;
  "state": string;
  "synthetic": boolean;
  "tenant_id": string;
  "tries": number;
  "workflow_id": string | null;
  "workflow_name": string | null;
}

export interface OriginPiece {
  "job_id": string;
  "platform": string;
  "title": string;
  "went_out_at": string | null;
}

export interface OriginWord {
  "author_id": string;
  "basis": string;
  "created_at": string;
  "entry_id": string;
  "job_id": string;
  /** may this signed-in person approve (confirm, activate) this record now */
  "may_decide"?: boolean;
  "piece": string | null;
  "result_id": string;
  "status": "ACTIVE" | "PENDING_REVIEW" | "REJECTED";
  /** why not: nothing waits for a decision (NOT_OPEN), another role decides (ROLE), it is this person's own work, also under another account (OWN_WORK), this person started the check that proposed it (STARTED_REPAIR), the account is not connected (NOT_CONNECTED), its test did not pass (NOT_READY), it does not belong to the property this person is limited to (OTHER_PROPERTY) */
  "why_not"?: "NOT_OPEN" | "ROLE" | "OWN_WORK" | "STARTED_REPAIR" | "NOT_CONNECTED" | "NOT_READY" | "OTHER_PROPERTY" | null;
}

export interface OtherEngine {
  "engine": string;
  "label": string;
  "provider_id": string;
}

export interface OverviewChangeIn {
  "brand_id": string;
  "closing"?: string | null;
  "intro"?: string | null;
  "pages"?: string[];
  "picks": OverviewPick[];
  "revision": number;
}

export interface OverviewClient {
  "awaiting_approval": number;
  "failed": number;
  "held": number;
  "items": number;
  "name": string | null;
  "pending_approvals": number;
  "published": number;
  "revision_required": number;
  "scheduled": number;
  "tenant_id": string;
}

export interface OverviewEntry {
  "by_person": boolean;
  "content_id": string;
  "kind": "week" | "resource";
  "line": string;
  "link": string;
  "title": string;
}

export interface OverviewIn {
  "brand_id": string;
  "closing"?: string | null;
  "intro"?: string | null;
  "pages"?: string[];
  "picks": OverviewPick[];
  "week": string;
}

export interface OverviewPerformance {
  "engagement_rate": number | null;
  "reason": string;
  "reported": boolean;
  "views": number | null;
}

export interface OverviewPick {
  "content_id": string;
  /** empty: the main sentence of the piece */
  "line"?: string | null;
}

export interface OwnNameIn {
  "display_name": string;
  "expected_version": number;
}

export interface OwnPost {
  "approval": NativeApproval | null;
  "body": NativeBody;
  "changed_after_approval": boolean;
  "checks": PassportCheck[];
  "closing": string | null;
  "content_id": string;
  "created_at": string;
  "created_by": string;
  /** the day of an update that joins approved news */
  "day": string | null;
  "entries": OverviewEntry[];
  "fields": string[];
  "files": Record<string, string[]>;
  "format": string;
  "intro": string | null;
  "label": string;
  /** empty: the language of the piece */
  "language": string | null;
  "link": string | null;
  "native_id": string;
  "news": DayNews[];
  /** why somebody limited to a property may not change it */
  "not_yours"?: string | null;
  "note": string | null;
  "pages": UsefulPage[];
  "passport_sha256": string;
  "platform": string;
  "poll_ends_on": string | null;
  "poll_multiple": boolean;
  /** what the team wants to learn; never published */
  "purpose": string | null;
  "revision": number;
  "settings_from": string;
  /** the Monday of an overview; empty: a question to the audience or the update of a day */
  "week": string | null;
  "withdrawn": boolean;
}

export interface OwnPostRevisionIn {
  "brand_id": string;
  "revision": number;
}

export interface OwnPostWithdrawIn {
  "brand_id": string;
  "note": string;
  "revision": number;
}

export interface OwnPostsView {
  "brand_id": string;
  /** why somebody limited to a property makes no question and no news of a day */
  "brand_only"?: string | null;
  "can_change": boolean;
  "languages": KeyLabel[];
  "most_pages": number;
  /** approved news of today and yesterday that an update of the day can tell */
  "news": OfferedNews[];
  /** approved pages of the brand an overview may lead to */
  "pages": OfferedPage[];
  /** pieces everybody can open now, newest first */
  "pieces": PublicPiece[];
  "poll_places": PollPlace[];
  "posts": OwnPost[];
  /** today in the time zone of the brand's WhatsApp channel */
  "today": string;
  "why_not": string | null;
}

export interface OwnProfileOut {
  "actor_id": string;
  "brands": ProfileBrand[];
  "client_name": string | null;
  "display_name": string | null;
  "every_brand": boolean;
  "may_rename": boolean;
  "reason": string | null;
  "version": number | null;
}

export interface OwnerDecisionGroup {
  "key": string;
  "title": string;
}

export interface OwnerDecisionIn {
  /** the wording that was read */
  "item_sha256": string;
  "note": string;
  /** follow the recommendation, decide something else (say what in the note), or later */
  "outcome": "recommendation" | "other" | "later";
  /** who decided */
  "person_name": string;
  /** the decision shown on the page */
  "replaces"?: string | null;
}

export interface OwnerDecisionItem {
  "decision": OwnerDecisionRecord | null;
  "earlier": OwnerDecisionRecord[];
  "effect": string;
  "group": string;
  "item_id": string;
  "item_sha256": string;
  "link": string | null;
  "question": string;
  "recommendation": string;
  /** false: this decision is typed in a terminal */
  "recordable": boolean;
  "refs": string[];
  "title": string;
  "where": string;
}

export interface OwnerDecisionList {
  "decided": number;
  "effect"?: "NONE";
  "groups": OwnerDecisionGroup[];
  "items": OwnerDecisionItem[];
  "open": number;
}

export interface OwnerDecisionRecord {
  /** UTC */
  "decided_at": string;
  "decided_by": string;
  "decision_id": string;
  "note": string;
  "outcome": "recommendation" | "other" | "later";
  "person_name": string;
  "replaces": string | null;
  /** false: the text of the question changed after this decision */
  "same_wording": boolean;
}

export interface OwnerLimits {
  /** microcredits */
  "by_provider": Record<string, number>;
  "note": string;
  "total_microcredits": number;
}

export interface OwnerToggleEvent {
  "actor_id": string;
  "brand_id"?: string | null;
  "created"?: boolean | null;
  "created_at"?: string | null;
  "effects": Record<string, unknown>;
  "event_id": string;
  "reason": string;
  "requested": "ON" | "OFF";
  "scope": string;
  "scope_key": string;
  "scope_kind": string;
  "tenant_id": string;
}

export interface OwnerToggleIn {
  "brand_id"?: string | null;
  "reason": string;
  "requested": "ON" | "OFF";
  "scope_key"?: string;
  "scope_kind": "all" | "provider" | "platform" | "automation";
  "tenant_id"?: string | null;
}

export interface OwnerToggleStatus {
  "brand_id"?: string | null;
  "env": Record<string, unknown>;
  "events": OwnerToggleEvent[];
  "generated_at": string;
  "rules": string[];
  "scopes": ToggleScopeState[];
  "tenant_id": string;
}

export interface PacingRules {
  "hook_max_ms"?: number;
  "max_same_length_run"?: number;
  "max_shot_ms"?: number;
  "min_shot_ms"?: number;
  "source"?: string;
}

export interface PackageFile {
  "bytes": number | null;
  "in_library": boolean;
  "mime": string | null;
  "name": string;
  "sha256": string;
}

export interface PageAudit {
  "blocked_resources"?: number | null;
  "canonical"?: string | null;
  "cta_accessible"?: boolean | null;
  "in_sitemap"?: boolean | null;
  "lastmod"?: string | null;
  "layout_overflow"?: boolean | null;
  "noindex"?: boolean;
  "owned": boolean;
  "page_weight_kb"?: number | null;
  "robots_allowed"?: boolean | null;
  "schema_items"?: SchemaItem[];
  "source": "search_console_export" | "owned_site_audit_export" | "manual" | "synthetic";
  "status_code"?: number | null;
  "url": string;
  "viewport_meta"?: boolean | null;
}

export interface PageLinks {
  "breadcrumb": boolean;
  "cluster_key": string;
  "expires_at"?: string | null;
  "images"?: ImageRow[];
  "inbound_internal_links": number;
  "source_facts_changed"?: boolean | null;
  "title": string;
  "update_reason"?: string | null;
  "updated_at"?: string | null;
  "url": string;
  "video"?: VideoRef | null;
}

export interface PageMove {
  "came_from": string;
  "page": string;
  "visits": number;
}

export interface PageTakenBack {
  "code": string | null;
  "job_id": string;
  "message": string;
  "receipt": Record<string, unknown> | null;
  "state": "TAKEN_BACK" | "NOT_CONFIRMED";
}

export interface PageVisits {
  "page": string;
  "visits": number;
}

export interface PaidOffer {
  /** empty for the people of a client */
  "by_provider": OfferProvider[];
  "code_needed": boolean;
  "command": string | null;
  "format": string;
  /** empty for somebody of the client who may not start the piece */
  "max_microcredits": number | null;
  "max_usd": string | null;
  "missing": SpendingMissing[];
  "possible": boolean;
}

export interface PaidPiece {
  "brand_id": string;
  "design"?: DesignAsk | null;
  "language"?: "en" | "hi" | null;
  "pipeline": "whatsapp" | "shorts" | "longform" | "static" | "carousel" | "article";
  "planned_date"?: string | null;
  "property_id"?: string | null;
  "slot_local"?: string | null;
  "studio"?: StudioRun | null;
  /** a WhatsApp update of words only: no picture is ordered. An article is always words only */
  "text_only"?: boolean;
  "topic"?: string | null;
}

export interface PaidStartBody {
  "brand_id": string;
  /** the code from ./dev.sh paid-starts code; not needed on a server */
  "code"?: string | null;
  /** the person has read the highest cost and wants the piece */
  "confirm": boolean;
  "design"?: DesignAsk | null;
  "language"?: "en" | "hi" | null;
  /** exactly the highest cost that was shown */
  "max_microcredits": number;
  "pipeline": "whatsapp" | "shorts" | "longform" | "static" | "carousel" | "article";
  "planned_date"?: string | null;
  "property_id"?: string | null;
  "slot_local"?: string | null;
  "studio"?: StudioRun | null;
  /** a WhatsApp update of words only: no picture is ordered. An article is always words only */
  "text_only"?: boolean;
  "topic"?: string | null;
}

export interface PartFigures {
  "gap": string | null;
  "names": string[];
  /** null: not a part of a piece */
  "platform": string | null;
}

export interface PassOnIn {
  "fence": number;
  "reason": string;
  "to": string;
}

export interface PassedOver {
  "engine": string;
  "reason": string;
}

export interface PassportAccess {
  "grants": number;
  "niches": string[];
}

export interface PassportApproval {
  "approval_id": string;
  "confirmed": string[];
  "decision": string;
  "for_publication": boolean;
  /** the version the approval is about; empty: approved before passports existed, or open */
  "passport_version": number | null;
  "state": "open" | "rejected" | "changed" | "covers" | "older";
  "stopped_by": string | null;
  "voided_because": string | null;
}

export interface PassportCheck {
  "key": string;
  "label": string;
  "reasons": string[];
  "state": "pass" | "open" | "fail";
}

export interface PassportComponent {
  "detail": Record<string, unknown>;
  "key": string;
  "label": string;
  "present": boolean;
  "sha256": string;
  "summary": string;
}

export interface PassportEntry {
  "age_days"?: number | null;
  "approved": boolean;
  "expires_at"?: string | null;
  "freshness"?: string | null;
  "level": "shared" | "client" | "brand";
  "node_path"?: string | null;
  "now": "in_use" | "withdrawn" | "expired" | "replaced" | "unknown";
  "now_text": string;
  "ref": string;
  "synthetic": boolean;
  /** null for an entry of the shared level: it may come from elsewhere */
  "title"?: string | null;
  "trust"?: string | null;
  /** named: the output cites it; given: it was in the request; found: it was not used */
  "use": "named" | "given" | "found";
  "version"?: number | null;
  /** why the retrieval found it */
  "why"?: string | null;
}

export interface PassportExamples {
  "bad": string | null;
  /** what was handed over in the good example; null when the wording changed since */
  "good": string | null;
  "same_wording": boolean;
  "sha256": string;
  /** given: a model read them; rules: the step works by written rules; withheld: a person said one is not right */
  "use": "given" | "rules" | "withheld";
}

export interface PassportGuide {
  "name": string;
  "version": string;
}

export interface PassportLearning {
  "ref": string;
  "synthetic": boolean;
  "version"?: number | null;
}

export interface PassportOwn {
  "now": "in_use" | "withdrawn" | "expired" | "replaced" | "unknown";
  "now_text": string;
  "title"?: string | null;
}

export interface PassportPlan {
  "approved_by": string;
  "kind": "event" | "word" | "season";
  "ref": string;
  "says": string;
  "source": string;
  "title": string;
  "use": "given" | "found";
}

export interface PassportPublication {
  "at": string;
  "exact": boolean;
  "has_receipt": boolean;
  "job_id": string;
  "platform": string;
  "platform_ref": string | null;
  "practice": boolean;
  "state": string;
}

export interface PassportRecordIn {
  /** the passport that was shown */
  "passport_sha256": string;
}

export interface PassportResult {
  "metrics": Record<string, number>;
  "topic": string;
}

export interface PassportSignal {
  "kind": string;
  "ref": string;
  "synthetic": boolean;
  "use": string;
}

export interface PassportVersion {
  "changed": string[];
  "created_at": string;
  "passport_sha256": string;
  "recorded_by": string;
  "version": number;
}

export interface PassportView {
  "approval": PassportApproval | null;
  "can_record": boolean;
  "changed": string[];
  "checks": PassportCheck[];
  "components": PassportComponent[];
  "content_id": string;
  "finished": boolean;
  "history": PassportVersion[];
  "is_recorded": boolean;
  "offers": string[];
  "passport_sha256": string | null;
  "publications": PassportPublication[];
  "recorded_version": number | null;
  "why_not": string | null;
}

export interface PathClaim {
  /** the figure comes from a calculation that was done again */
  "calculated": boolean;
  "claim_id": string;
  "confirmed_by": string[];
  "entered_by": string;
  "kind": "fact" | "number" | "regulated";
  "sources": PathSource[];
  "state": string;
  "state_text": string;
  "statement": string;
}

export interface PathClaimUse {
  /** a statement of the piece rests on it; else it was only given to an agent */
  "cited": boolean;
  "claim": PathClaim;
  "level": "brand" | "client" | "shared";
  "practice": boolean;
  "source"?: string | null;
  "title": string;
  "versions": number[];
}

export interface PathFigure {
  "label": string;
  "value": number;
}

export interface PathFigures {
  "from_day": string;
  "practice": boolean;
  "read_at": string;
  "to_day": string;
  "values": PathFigure[];
}

export interface PathFollowUp {
  "content_id": string;
  /** to: the other piece follows this one; from: this one follows it */
  "direction": "to" | "from";
  "format_label": string;
  "kind_label": string;
  /** its address, only while everybody can open it */
  "link"?: string | null;
  "reason": string;
  "state": "proposed" | "accepted";
  "title": string;
}

export interface PathKnowledge {
  /** a statement of the piece rests on it; else it was only given to an agent */
  "cited": boolean;
  "level": "brand" | "client" | "shared";
  "practice": boolean;
  "source"?: string | null;
  "title": string;
  "versions": number[];
}

export interface PathLinkResult {
  "clicks": number;
  "how": "reported" | "by_hand" | "practice";
  "how_text": string;
  "last_at"?: string | null;
  "results": number;
}

export interface PathMissing {
  "step": "claims" | "sources" | "versions" | "publications" | "figures" | "follow_ups";
  "text": string;
}

export interface PathPublication {
  "address"?: string | null;
  /** it carried exactly the approved version */
  "exact": boolean;
  "figures"?: PathFigures | null;
  "job_id": string;
  "link_results": PathLinkResult[];
  "placed_by"?: string | null;
  "platform": string;
  "platform_ref"?: string | null;
  "practice": boolean;
  "published_at"?: string | null;
  "state": string;
  "version"?: number | null;
}

export interface PathSource {
  "quote": string;
  "title": string;
  "url"?: string | null;
}

export interface PathVersion {
  "approval_id"?: string | null;
  "decided_at"?: string | null;
  "decided_by"?: string | null;
  "decision"?: string | null;
  "execution_id"?: string | null;
  "made_at"?: string | null;
  /** the passport the decision was about */
  "passport_version"?: number | null;
  "version": number;
}

export interface PatternCount {
  "count": number;
  "pattern": string;
  "share": number;
}

export interface PaymentAnswer {
  "answer": "payment.pending" | "payment.failed" | "payment.succeeded";
}

export interface PaymentEventOut {
  "acted": boolean;
  "outcome": string;
}

export interface PeopleActivityItem {
  "action": string;
  "at": UtcTimestamp;
  "by": string | null;
  "client": string | null;
  "person": string | null;
  "reason": string | null;
  "roles": string[] | null;
  "seq": number;
}

export interface PeopleActivityList {
  "items": PeopleActivityItem[];
  "total": number;
}

export interface PeopleOut {
  "accounts_read_at": UtcTimestamp | null;
  "brand_id": string | null;
  "notes": string[];
  "presenters": PresenterChoice[];
  "recommended": RecommendedPresenter[];
  "tenant_id": string;
  "total_presenters": number;
  "voices": VoiceChoice[];
}

export interface PersonConsent {
  "expires_on": string | null;
  /** IN_FORCE, or why this avatar or voice cannot be used for this brand yet */
  "status": string;
}

export interface PieceActions {
  "edit": Allowed;
  "evidence": Allowed;
  "hand_back": Allowed;
  "reassign": Allowed;
  "take": Allowed;
}

export interface PieceContext {
  "median": number | null;
  "metric": string;
  /** how many measured videos are missing before a place is given */
  "missing": number;
  /** measured videos of the same channel and format that report this figure */
  "of": number;
  /** 1 is the highest; null while there are too few videos to compare with */
  "place": number | null;
  "value": number | null;
}

export interface PieceControlOut {
  "actions": PieceActions;
  "active": boolean;
  "brand_id": string;
  "content_id": string;
  "edited": boolean;
  "events": PieceEvent[];
  "fence": number;
  "holder": string | null;
  "holder_name": string | null;
  "limits": PieceLimits;
  "mine": boolean;
  "people": WorkPerson[];
  "reason": string | null;
  "since": string | null;
  "tenant_id": string;
  /** orders without a known outcome; until they are settled the piece can only be stopped */
  "unclear": UnclearOrders | null;
  "version": number;
  "words": PieceWords | null;
}

export interface PieceEvent {
  "actor": string;
  "actor_name": string;
  "at": string;
  "detail": Record<string, unknown>;
  "event": "taken" | "edited" | "reassigned" | "evidence_added" | "handed_back";
  "fence": number;
  "reason": string | null;
  "to_actor": string | null;
  "to_name": string | null;
}

export interface PieceLimits {
  "call_to_action": number;
  "text": number;
  "title": number;
}

export interface PiecePerformanceItem {
  "age": "current" | "old" | "ended" | null;
  "approval_id": string | null;
  "context": PieceContext[];
  "fetched_at": string | null;
  "format": string;
  "job_id": string;
  "language": string | null;
  "metrics": Record<string, number | null>;
  "period_end": string;
  "period_start": string;
  "published_at": string;
  "seconds": number | null;
  "state": "measured" | "running" | "not_fetched" | "private" | "withdrawn";
  "state_text": string;
  "synthetic": boolean;
  "title": string | null;
  "video_id": string;
  /** null: no figure is weak, too few videos to say so, or a client account is reading */
  "weak": WeakFigure | null;
}

export interface PiecePerformanceView {
  "account_id": string;
  "days": number;
  /** the figures whose meaning is recorded and approved */
  "definitions"?: Record<string, FigureDefinition>;
  "differences": FigureDifference[];
  "enough": number;
  "fetched"?: number | null;
  /** who has the next step; null: not shown to a client account */
  "next_person": NextPerson | null;
  "pieces": PiecePerformanceItem[];
  "synthetic": boolean;
  "timezone": string;
  "timezone_set": boolean;
  /** videos whose days are over and whose figures nobody has fetched */
  "waiting": number;
}

export interface PieceStoryboard {
  "direction": StoryboardDirection;
  "scenes": StoryboardScene[];
}

export interface PieceWindowBody {
  /** days after the publication of each video: 7 or 28 */
  "days": number;
}

export interface PieceWords {
  "call_to_action": string;
  "text": string;
  "title": string;
}

export interface PiecesOut {
  "delivered": number;
  "inr_micropaisa_per_delivered": number | null;
  "with_real_orders": number;
}

export interface Pillar {
  "name": string;
  "share": number;
  "words"?: string[];
}

export interface PipelineOverride {
  "avatar"?: string | null;
  "broll"?: "picture" | "auto" | "video_1" | "elevenlabs_clip" | null;
  "client_may"?: Record<string, string[]> | null;
  "delivery"?: "steady" | "natural" | "expressive" | null;
  "mode"?: "manual" | "automatic" | null;
  "motion"?: "own" | "auto" | "hyperframes" | null;
  "narration"?: "elevenlabs" | "heygen" | "openai" | "mock" | "none" | null;
  "pace"?: "slower" | "normal" | "faster" | null;
  "pictures"?: "openai_image" | "elevenlabs_image" | null;
  "presenter"?: "heygen" | "mock" | "none" | null;
  "presenter_audio"?: "provider_tts" | "external_audio_lipsync" | "assembly" | null;
  "presenter_engine"?: "auto" | "avatar_6" | "avatar_3" | null;
  "quality"?: "economy" | "standard" | "premium" | null;
  "script"?: "openai_text" | "own_script" | null;
  "speech_model"?: string | null;
  "text"?: "openai" | "mock" | null;
  "voices"?: Record<string, string>;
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

export interface Place {
  "id": string | null;
  "kind": "all" | "client" | "brand" | "channel";
  "name": string | null;
}

export interface PlaceCell {
  "accounts": number;
  "platform": string;
  "property_id": string;
  "state": "PLATFORM_OFF" | "NO_ACCOUNT" | "OFF" | "MANUAL" | "AUTOMATIC";
  "ways": PlaceWay[];
}

export interface PlaceFormat {
  "goes_out_as": string[];
  "key": string;
  "label": string;
  "possible": boolean;
  "sent": boolean;
}

export interface PlaceMap {
  "cells": PlaceCell[];
  "platforms": PlacePlatform[];
  "properties": PlaceProperty[];
  "tenant_id": string;
}

export interface PlacePlatform {
  "formats": PlaceFormat[];
  "kind": "posting" | "search";
  "label": string;
  "on": boolean;
  "planned": number;
  "platform": string;
  "why_off": string | null;
}

export interface PlaceProperty {
  "brand_id": string;
  "brand_name": string;
  "kind": string;
  "name": string;
  "property_id": string;
  "status": "draft" | "requested" | "active" | "paused" | "archived";
}

export interface PlaceWay {
  "account_id": string | null;
  "account_name": string | null;
  "evidence_state": "none" | "declared" | "verified";
  "format": string;
  "mode": "off" | "manual" | "automatic";
}

export interface PlacesEndIn {
  "brand_id": string;
  "reason": string;
}

export interface PlacesEntry {
  "approval_id": string;
  "decided_by": string;
  "end_reason": string | null;
  "ended_at": string | null;
  "ended_by": string | null;
  "execution_id": string;
  "places": number;
  "places_before": number;
  "places_id": string;
  "since": string;
}

export interface PlacesWindow {
  "arrivals": number;
  "backlog_end": number;
  "completed": number;
  "failed": number;
  "minutes": number;
  /** work on them began more than two hours after they arrived */
  "sla_misses": number;
  "window_start": string;
  "workers": number;
}

export interface PlanBalance {
  "far_off": boolean;
  "measured": number | null;
  "pieces": number;
  "unknown": number;
  "wanted": number | null;
}

export interface PlanCatalogue {
  "items": PlanCatalogueOut[];
}

export interface PlanCatalogueOut {
  "description": string | null;
  "entitlements": Record<string, unknown>;
  "limits": Record<string, unknown>;
  "name": string;
  "plan_id": string;
  "price_status": "PENDING_OWNER";
}

export interface PlanChange {
  "billing_period": "month" | "year";
  "expected_version": number;
  "plan_id": string;
  "reason": string;
  "when": "now" | "period_end";
}

export interface PlanChangeIn {
  /** the new values of plan-preview, exactly */
  "confirmed_limits": Record<string, number>;
  "expected_client_version": number;
  "expected_limits_version": number;
  /** null: no plan; the limits then stay as they are */
  "plan_id": string | null;
  "reason": string;
}

export interface PlanChangePreview {
  "changes": number;
  "client_version": number;
  "limits": PlanLimitChange[];
  "limits_version": number;
  "new_plan_id": string | null;
  "new_plan_name": string | null;
  "old_plan_id": string | null;
  "tenant_id": string;
}

export interface PlanForecast {
  "came": number;
  "expected_by_now": number;
  "first_day": string;
  "forecast_id": string;
  "kept_at": string;
  "kept_by": string;
  "last_day": string;
  "over": boolean;
  "pieces": number;
  "reason": string;
  "strategy_version": number;
  "way": "as_planned" | "as_measured" | "later";
}

export interface PlanIn {
  "active"?: boolean;
  "description"?: string | null;
  "entitlements"?: Record<string, unknown>;
  "expected_version"?: number | null;
  "limits"?: Record<string, number>;
  "name": string;
  "plan_id": string;
}

export interface PlanLimitChange {
  /** what the client has now; null where nothing is counted */
  "in_use": number | null;
  "limit": "max_brands" | "max_accounts" | "max_automations" | "max_concurrent_runs";
  "new": number;
  "old": number;
  /** the client has more than the new limit: it stays, but nothing can be added */
  "too_low": boolean;
}

export interface PlanList {
  "items": PlanOut[];
}

export interface PlanMeasure {
  "branded": number;
  "days": number;
  /** for pages without the brand's name */
  "other": number;
  "per_week": number | null;
  "pieces": number;
  "unknown": number;
  "why_not": string | null;
}

export interface PlanOut {
  "active": boolean;
  "description": string | null;
  "entitlements": Record<string, unknown>;
  "limits": Record<string, unknown>;
  "name": string;
  "plan_id": string;
  "price_status": "PENDING_OWNER";
  "version": number;
}

export interface PlanPerson {
  "actor_id": string;
  "name": string;
}

export interface PlanScenarios {
  "balance": PlanBalance;
  "brand_id": string;
  "can_keep": boolean;
  "first_day": string | null;
  "forecasts": PlanForecast[];
  "last_day": string | null;
  "measured": PlanMeasure;
  "strategy_id": string | null;
  "version": number | null;
  "ways": PlanWay[];
}

export interface PlanStep {
  "after": string[];
  "approved_by": string;
  "behind": string | null;
  "brand_id": string;
  "can_mark": boolean;
  "conflicts": StepConflict[];
  "done": StepDone | null;
  "due": string;
  "goal": string;
  "metric": string;
  "owner": string;
  "owner_name": string;
  "question_id": string | null;
  "rank": number;
  "ref": string;
  "state": "late" | "this_week" | "later" | "stopped" | "done";
  "strategy_version": number;
  "target": number | null;
  "tenant_id": string;
  "title": string;
  /** the steps before it that are not done */
  "waits_for": string[];
}

export interface PlanTerms {
  "add_ons"?: AddOn[];
  "credits_month_microcredits": number;
  "credits_year_microcredits": number;
  "grace_days"?: number;
  /** kinds of content; null: all */
  "pipelines"?: string[] | null;
  /** null: all */
  "platforms"?: string[] | null;
  "price_month_paisa"?: number | null;
  "price_year_paisa"?: number | null;
  "trial_days"?: number;
  "trial_microcredits"?: number;
  /** what happens to them at the end of a period */
  "unused_credits"?: string;
}

export interface PlanTermsIn {
  "expected_version": number;
  "person_name": string;
  "reason": string;
  "status": "EXAMPLE" | "OWNER_SET";
  "terms": PlanTerms;
}

export interface PlanVersion {
  "person_name": string;
  "reason": string;
  "recorded_at": string;
  "recorded_by": string;
  "second": Second;
  "status": "EXAMPLE" | "OWNER_SET";
  "terms": PlanTerms;
  "version": number;
}

export interface PlanWay {
  "channels": Rhythm[];
  "fits": boolean | null;
  "gives_up": string;
  "last_day": string;
  "per_week": number;
  "pieces": number;
  "way": "as_planned" | "as_measured" | "later";
}

export interface PlanWithTerms {
  "active": boolean;
  "history": PlanVersion[];
  "limits": Record<string, number>;
  "name": string;
  "plan_id": string;
  "terms": PlanVersion | null;
  "version": number;
}

export interface PlanningDate {
  "from": string;
  "to": string;
}

export interface PlanningDateIn {
  "from": string;
  "to": string;
}

export interface PlanningDecisionIn {
  "brand_id": string;
  "decision": "approved" | "rejected" | "withdrawn";
  "note": string;
  "tenant_id"?: string | null;
}

export interface PlanningEntry {
  "all_year"?: boolean | null;
  "basis": "person" | "figures";
  "created_at": string;
  "created_by": string;
  "dates": PlanningDate[];
  "decided_at"?: string | null;
  "decided_by"?: string | null;
  "entry_id": string;
  "figures"?: PlanningFigures | null;
  /** MM-DD, of a season */
  "from_day"?: string | null;
  /** what people want with a search word */
  "intent"?: "learn" | "compare" | "do" | "find" | null;
  "kind": "event" | "word" | "season";
  "kind_label": string;
  "language": string;
  /** so many days before the event its subjects are preferred */
  "lead_days"?: number | null;
  "note"?: string | null;
  /** counts for the choice of a topic today */
  "now": boolean;
  /** written by the reader, who cannot approve it */
  "own": boolean;
  /** the part of a piece a search word is meant for */
  "place"?: "title" | "description" | "words" | "article" | "tags" | null;
  "remark"?: string | null;
  "source": string;
  "state": "waiting" | "approved" | "rejected" | "withdrawn";
  "title": string;
  "to_day"?: string | null;
}

export interface PlanningEntryIn {
  "brand_id": string;
  "dates"?: PlanningDateIn[];
  /** needed for a search word */
  "intent"?: "learn" | "compare" | "do" | "find" | null;
  "kind": "event" | "word" | "season";
  "language"?: string;
  "lead_days"?: number | null;
  /** needed for a search word */
  "place"?: "title" | "description" | "words" | "article" | "tags" | null;
  "remark"?: string | null;
  "season"?: PlanningSeasonIn | null;
  /** where the person knows it from */
  "source": string;
  "tenant_id"?: string | null;
  "title": string;
}

export interface PlanningFigures {
  "asked_by": string;
  "months": PlanningMonth[];
  "videos": number;
}

export interface PlanningFiguresIn {
  "brand_id": string;
  "language"?: string;
  "tenant_id"?: string | null;
  /** the subject */
  "title": string;
}

export interface PlanningList {
  "brand_id": string;
  "can_approve": boolean;
  "can_write": boolean;
  "items": PlanningEntry[];
  "tenant_id": string;
}

export interface PlanningMonth {
  /** year and month, 2026-01 */
  "month": string;
  /** views per day and video */
  "views": number;
}

export interface PlanningSeasonIn {
  "all_year": boolean;
  "from_day"?: string | null;
  "to_day"?: string | null;
}

export interface PlansWithTerms {
  "items": PlanWithTerms[];
  "pipelines": Record<string, string>;
}

export interface PlatformAdminDecision {
  "decision": "confirm" | "refuse";
  "note": string;
}

export interface PlatformAdminList {
  /** administrators with an active account; never less than one after a change */
  "able_to_act": number;
  "items": PlatformAdminOut[];
  "requests": PlatformAdminRequestOut[];
  "wait_hours": number;
}

export interface PlatformAdminOut {
  "account_status": string;
  "actor_id": string;
  "added_at": UtcTimestamp;
  "added_by": string;
  "last_sign_in_at": UtcTimestamp | null;
  "membership_id": string;
  "open_sessions": number;
  "you": boolean;
}

export interface PlatformAdminReason {
  "reason": string;
}

export interface PlatformAdminRequestOut {
  "actor_id": string;
  "closed_at": UtcTimestamp | null;
  "closed_by": string | null;
  "closed_in": "app" | "server" | null;
  "closed_note": string | null;
  "expires_at": UtcTimestamp;
  /** the signed-in person is the one it is for, and cannot confirm it */
  "for_you": boolean;
  "person_name": string;
  "reason": string;
  "request_id": string;
  "requested_at": UtcTimestamp;
  "requested_by": string;
  /** from then on a second person can confirm it on the server */
  "server_confirmation_from": UtcTimestamp;
  "state": "open" | "confirmed" | "refused" | "expired";
}

export interface PlatformBlockerView {
  "code": string;
  "dependency": string;
}

export interface PlatformCancelBody {
  "brand_id"?: string | null;
  "reason": string;
}

export interface PlatformChannelConfigList {
  "items": PlatformChannelConfigView[];
}

export interface PlatformChannelConfigUpdate {
  "brand_id"?: string | null;
  "credential_refs"?: PlatformCredentialRefView[];
  "display_name": string;
  "expected_version": number;
  "manual_daily_capacity"?: number | null;
  "oauth_redirect_uri"?: string | null;
  "oauth_scopes"?: string[];
  "property_id"?: string | null;
  "timezone": string;
}

export interface PlatformChannelConfigView {
  "channel_id": string;
  "configured": boolean;
  "credential_refs": PlatformCredentialRefView[];
  "display_name": string;
  "label": string;
  "live_enabled": false;
  "manual_daily_capacity": number | null;
  "oauth_redirect_uri": string | null;
  "oauth_scopes": string[];
  "platform": "whatsapp" | "youtube";
  "property_id": string | null;
  "publishing_method": "MANUAL_ADMIN" | "API_PREPARED_DISABLED";
  "synthetic": boolean;
  "timezone": string;
  "updated_at": string | null;
  "updated_by": string | null;
  "version": number;
}

export interface PlatformChannelHealthList {
  "items": PlatformChannelHealthView[];
}

export interface PlatformChannelHealthView {
  "adapter": "DISABLED";
  "analytics_source": "DISABLED";
  "blockers": PlatformBlockerView[];
  "channel_id": string;
  "configured": boolean;
  "credentials": PlatformCredentialStatusView[];
  "feedback_source": "DISABLED";
  "kill_switch_engaged": boolean;
  "label": string;
  "live_enabled": false;
  "oauth": PlatformOAuthStatusView | null;
  "platform": "whatsapp" | "youtube";
  "publishing_method": "MANUAL_ADMIN" | "API_PREPARED_DISABLED";
  "readiness": "PREPARATION_READY" | "NOT_CONFIGURED";
  "work_orders": PlatformStateCount[];
}

export interface PlatformConfigEventList {
  "items": PlatformConfigEventView[];
}

export interface PlatformConfigEventView {
  "actor_id": string;
  "change": Record<string, unknown>;
  "channel_id": string;
  "created_at": string;
  "version": number;
}

export interface PlatformConnectorList {
  "items": PlatformConnectorView[];
  "live_publishing_enabled"?: false;
}

export interface PlatformConnectorView {
  "analytics_source": "DISABLED" | "NONE";
  "fallback_method": "MANUAL_ADMIN" | "API_PREPARED_DISABLED" | "NONE";
  "feedback_source": "DISABLED" | "NONE";
  "label": string;
  "live_enabled": false;
  "oauth_supported": boolean;
  "planning_channel_count": number;
  "platform": string;
  "publishing_method": "MANUAL_ADMIN" | "API_PREPARED_DISABLED" | "NONE";
  "reason": string;
  "sources": PlatformSourceView[];
  "state": "ENABLED_PLANNING" | "DISABLED_BY_SCOPE" | "EXCLUDED" | "PENDING_SCOPE" | "CLOSED";
}

export interface PlatformCredentialRefView {
  "kind": string;
  "ref": string;
}

export interface PlatformCredentialStatusView {
  "kind": string;
  "ref": string;
  "status": "NOT_CONFIGURED" | "UNRESOLVED" | "RESOLVABLE";
}

export interface PlatformFeedbackItemView {
  "count": number;
  "kind": "question" | "feedback" | "poll_response" | "community_note";
  "synthetic": boolean;
  "text": string;
}

export interface PlatformFormatResultView {
  "issues": PlatformIssueView[];
  "platform": string;
  "verdict": "VALID" | "VALID_WITH_PENDING_LIMITS" | "INVALID";
}

export interface PlatformImportCreate {
  "brand_id"?: string | null;
  "channel_id": string;
  "kind": "analytics" | "feedback";
  "period_end": string;
  "period_start": string;
  "rows": (Record<string, unknown>)[];
  "synthetic": boolean;
}

export interface PlatformImportList {
  "items": PlatformImportView[];
}

export interface PlatformImportView {
  "channel_id": string;
  "content_sha256": string;
  "created_at": string;
  "import_id": string;
  "kind": "analytics" | "feedback";
  "period_end": string;
  "period_start": string;
  "platform": "whatsapp" | "youtube";
  "recorded_by": string;
  "removed_pii": number;
  "row_count": number;
  "rows": (Record<string, unknown>)[];
  "synthetic": true;
}

export interface PlatformIssueView {
  "code": string;
  "field": string;
  "message": string;
  "severity": "error" | "warning";
  "source_url"?: string | null;
}

export interface PlatformLimitList {
  "items": PlatformLimitView[];
}

export interface PlatformLimitView {
  "accessed": string;
  "field": string;
  "note": string;
  "platform": string;
  "source_url": string;
  "status": "VERIFIED" | "PENDING";
  "unit": string;
  "value": number | null;
}

export interface PlatformMetricView {
  "definition": string;
  "metric": string;
  "segment": string | null;
  "synthetic": boolean;
  "value": number | null;
}

export interface PlatformNativeAnalyticsView {
  "coverage": "NONE" | "SYNTHETIC" | "AUTHORIZED";
  "metrics": PlatformMetricView[];
  "platform": "whatsapp" | "youtube";
  "reason": string;
  "synthetic": boolean;
}

export interface PlatformNativeFeedbackView {
  "coverage": "NONE" | "SYNTHETIC" | "AUTHORIZED";
  "items": PlatformFeedbackItemView[];
  "platform": "whatsapp" | "youtube";
  "reason": string;
  "synthetic": boolean;
}

export interface PlatformOAuthCallbackBody {
  "brand_id"?: string | null;
  "code"?: string | null;
  "error"?: string | null;
  "state": string;
}

export interface PlatformOAuthStartBody {
  "brand_id"?: string | null;
}

export interface PlatformOAuthStartView {
  "authorization_url_template": string;
  "channel_id": string;
  "client_id_ref": string;
  "client_id_resolved": false;
  "code_challenge": string;
  "code_challenge_method": "S256";
  "exchange_enabled": false;
  "expires_at": string;
  "redirect_uri": string;
  "scopes": string[];
  "state": string;
  "state_id": string;
  "token_stored": false;
}

export interface PlatformOAuthStatusView {
  "connected": false;
  "exchange_enabled": false;
  "last_attempt_outcome": string | null;
  "token_stored": false;
}

export interface PlatformOff {
  "label": string;
  "platform": string;
}

export interface PlatformOverview {
  "active_plans": number;
  "clients": Record<string, number>;
  "credits": Record<string, number>;
  "governance": Record<string, unknown>;
  "infrastructure": Record<string, unknown>;
  "provider_requests": Record<string, number>;
  "recent_audit": (Record<string, unknown>)[];
  "totals": Record<string, number>;
}

export interface PlatformQuotaBody {
  "operations": PlatformQuotaOp[];
}

export interface PlatformQuotaDay {
  "day": string;
  "fits": boolean;
  "units": number;
  "uploads": number;
}

export interface PlatformQuotaOp {
  "at": UtcTimestamp;
  "method": string;
}

export interface PlatformQuotaView {
  "code": string;
  "days": PlatformQuotaDay[];
  "ok": boolean;
  "quota_source": "DOCUMENTED_DEFAULT";
  "source_url": string;
}

export interface PlatformReadinessItem {
  "blockers": PlatformBlockerView[];
  "configured_count": number;
  "live_enabled": false;
  "planning_channel_count": number;
  "platform": string;
  "publish_path": string;
  "state": string;
}

export interface PlatformReadinessView {
  "brand_id": string;
  "items": PlatformReadinessItem[];
  "live_publishing_enabled"?: false;
  "production"?: "HOLD";
}

export interface PlatformReceiptCreate {
  "asset_sha256": string;
  "brand_id"?: string | null;
  "failure_code"?: "RATE_LIMITED" | "TEMPORARY_UNAVAILABLE" | "TIMEOUT" | "QUOTA_EXCEEDED" | "PERMISSION_DENIED" | "CREDENTIAL_MISSING" | "FORMAT_REJECTED" | "CHANNEL_NOT_FOUND" | "POLICY_REJECTED" | "UNKNOWN_OUTCOME" | null;
  "kind": "PUBLISHED" | "FAILED";
  "note"?: string | null;
  "observed_at": UtcTimestamp;
  "placement_url"?: string | null;
  "synthetic": boolean;
}

export interface PlatformReceiptView {
  "asset_sha256": string;
  "created_at": string;
  "failure_code": string | null;
  "kind": "PUBLISHED" | "FAILED";
  "note": string | null;
  "observed_at": string;
  "placement_url": string | null;
  "receipt_id": string;
  "recorded_by": string;
  "recorded_human": boolean;
  "synthetic": true;
  "verdict": "MATCHED" | "MISMATCH" | "FAILURE_RECORDED";
}

export interface PlatformRequeueBody {
  "brand_id"?: string | null;
  "reason": string;
  "reconciled_not_published"?: boolean;
}

export interface PlatformRetryDecisionView {
  "action": "RETRY" | "RECONCILE" | "STOP";
  "delay_seconds": number | null;
  "reason": string;
}

export interface PlatformRules {
  "brand_id": string;
  "items": RulesItem[];
  "max_days": number;
}

export interface PlatformSourceView {
  "accessed": string;
  "note": string;
  "url": string;
}

export interface PlatformStateCount {
  "count": number;
  "state": string;
}

export interface PlatformSwitchBody {
  "expected_version": number;
  "open": boolean;
  "reason": string;
  /** for this client only; without it for the whole installation */
  "tenant_id"?: string | null;
}

export interface PlatformSwitchEvent {
  "created_at": UtcTimestamp;
  "level": "installation" | "client";
  "open": boolean;
  "platform": string;
  "reason": string;
  "set_by": string;
  "version": number;
}

export interface PlatformSwitchItem {
  "can_open": boolean;
  "client": PlatformSwitchState | null;
  "installation": PlatformSwitchState;
  "label": string;
  /** what is missing before it could be opened */
  "needs": string | null;
  "open": boolean;
  "platform": string;
}

export interface PlatformSwitchState {
  "created_at": UtcTimestamp | null;
  "open": boolean;
  "reason": string | null;
  "set_by": string | null;
  "version": number;
}

export interface PlatformSwitchesView {
  "history": PlatformSwitchEvent[];
  "items": PlatformSwitchItem[];
  "tenant_id": string | null;
}

export interface PlatformValidateBody {
  "content": Record<string, unknown>;
}

export interface PlatformWorkOrderCreate {
  "asset_sha256": string;
  "brand_id"?: string | null;
  "channel_id": string;
  "content": Record<string, unknown>;
  "intent_id"?: string | null;
}

export interface PlatformWorkOrderList {
  "items": PlatformWorkOrderView[];
}

export interface PlatformWorkOrderView {
  "asset_sha256": string;
  "attempts": number;
  "channel_id": string;
  "created_at": string;
  "created_by": string;
  "format_verdict": "VALID" | "VALID_WITH_PENDING_LIMITS";
  "idempotency_key": string;
  "intent_id": string | null;
  "last_failure": string | null;
  "max_attempts": number;
  "method": "manual_admin_work_order" | "videos.insert";
  "platform": "whatsapp" | "youtube";
  "prepared_request": Record<string, unknown>;
  "published"?: false;
  "receipts": PlatformReceiptView[];
  "request_sha256": string;
  "retry_decision"?: PlatformRetryDecisionView | null;
  "sent": false;
  "state": "PREPARED_HELD" | "RECEIPT_RECORDED" | "FAILED_RETRYABLE" | "FAILED_TERMINAL" | "RECONCILE_REQUIRED" | "CANCELLED";
  "synthetic": boolean;
  "updated_at": string;
  "work_order_id": string;
}

export interface PlaygroundAnswer {
  "asked_at": string;
  "asked_by": string;
  "brand_id": string;
  "brief"?: PlaygroundBrief | null;
  "items": PlaygroundHit[];
  "left_out": Record<string, number>;
  "question": string;
  "screened": number;
  "search": SearchStateOut;
  "try_id": string;
  "uncertainty": "nothing_found" | "context_only" | "supported";
  "with_instruction"?: PlaygroundBrief | null;
}

export interface PlaygroundAsk {
  "agent_role"?: string | null;
  "brand_id": string;
  "brief_for"?: "whatsapp" | "instagram" | "youtube" | "facebook" | "linkedin" | "x" | null;
  "instruction"?: string | null;
  "k"?: number;
  "max_age_days"?: number | null;
  "min_trust"?: "high" | "normal" | "low" | null;
  "node_id"?: string | null;
  "question": string;
  "tenant_id"?: string | null;
}

export interface PlaygroundBrief {
  "audience"?: string | null;
  "avoid": string[];
  "brief": string;
  "emphasis": string[];
  "enough": boolean;
  "followed": string[];
  "ideas": PlaygroundIdea[];
  "instead": string[];
  "made_by"?: "fixed_rules";
  "manner": string;
  "not_followed": PlaygroundLeft[];
  "points": PlaygroundPoint[];
  "reason"?: string | null;
  "remarks": string[];
  "title": string;
}

export interface PlaygroundHit {
  "age_days"?: number | null;
  "brand_only"?: boolean;
  "claim_support": boolean;
  "content": string;
  "distance"?: number | null;
  "entry_id"?: string | null;
  "found_by"?: string[];
  "item_id": string;
  "item_ref": string;
  "level": string;
  "meaning"?: boolean;
  "provenance": ComposedProvenance;
  "relevance": number;
  "retrieved_at"?: string | null;
  "score": number;
  "synthetic": boolean;
  "title"?: string | null;
  "trust"?: string;
  "usage": string;
  "valid_until"?: string | null;
  "version"?: number | null;
  "why": string;
}

export interface PlaygroundIdea {
  "angle": string;
  "chosen": boolean;
  "score": number;
  "title": string;
}

export interface PlaygroundLeft {
  "source": string;
  "text": string;
  "why": string;
}

export interface PlaygroundPoint {
  "item_ref": string;
  "text": string;
}

export interface PlaygroundTries {
  "tries": PlaygroundTry[];
}

export interface PlaygroundTry {
  "created_at": string;
  "created_by": string;
  "filters": Record<string, unknown>;
  "hits": PlaygroundTryHit[];
  "question": string;
  "search_mode": "words" | "meaning";
  "try_id": string;
}

export interface PlaygroundTryHit {
  "entry_id"?: string | null;
  "title"?: string | null;
  "usage": string;
  "version"?: number | null;
}

export interface Playlist {
  "about": string;
  "account_id": string;
  "active_videos": number;
  "author_id": string;
  "created_at": string;
  "decided_by": string | null;
  "entry_id": string;
  "in_force": boolean;
  "key": string;
  /** may this signed-in person approve (confirm, activate) this record now */
  "may_decide"?: boolean;
  "practice": boolean;
  "status": "ACTIVE" | "PENDING_REVIEW" | "REJECTED";
  "title": string;
  "videos": PlaylistVideo[];
  /** why not: nothing waits for a decision (NOT_OPEN), another role decides (ROLE), it is this person's own work, also under another account (OWN_WORK), this person started the check that proposed it (STARTED_REPAIR), the account is not connected (NOT_CONNECTED), its test did not pass (NOT_READY), it does not belong to the property this person is limited to (OTHER_PROPERTY) */
  "why_not"?: "NOT_OPEN" | "ROLE" | "OWN_WORK" | "STARTED_REPAIR" | "NOT_CONNECTED" | "NOT_READY" | "OTHER_PROPERTY" | null;
}

export interface PlaylistAccount {
  "account_id": string;
  "name": string;
}

export interface PlaylistSuggestion {
  "account_id": string;
  "practice": boolean;
  "title": string;
  "videos": string[];
  "why": string;
}

export interface PlaylistVideo {
  "account_id": string;
  "active": boolean;
  "content_id": string | null;
  "job_id": string;
  "link": string | null;
  "practice": boolean;
  "title": string;
  "why_not": string | null;
}

export interface Playlists {
  "accounts": PlaylistAccount[];
  "brand_id": string;
  "largest": number;
  "playlists": Playlist[];
  "smallest": number;
  "suggestions": PlaylistSuggestion[];
  "videos": PlaylistVideo[];
}

export interface PolicyBody {
  "categories"?: string[] | null;
  /** 1 is Monday, 7 is Sunday */
  "days"?: number[] | null;
  "expected_version": number;
  /** on the clock of the channel */
  "from_time"?: string | null;
  "languages"?: ("en" | "hi")[] | null;
  /** how long after its approval a piece may still go out */
  "max_age_days"?: number | null;
  "max_attempts"?: number;
  /** the lowest score for publication of the quality check */
  "min_score"?: number | null;
  /** only while an approved logo of the brand may be used */
  "needs_logo"?: boolean;
  "reason": string;
  "to_time"?: string | null;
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

export interface PolicyRules {
  "categories"?: string[] | null;
  /** 1 is Monday, 7 is Sunday */
  "days"?: number[] | null;
  /** on the clock of the channel */
  "from_time"?: string | null;
  "languages"?: ("en" | "hi")[] | null;
  /** how long after its approval a piece may still go out */
  "max_age_days"?: number | null;
  "max_attempts"?: number;
  /** the lowest score for publication of the quality check */
  "min_score"?: number | null;
  /** only while an approved logo of the brand may be used */
  "needs_logo"?: boolean;
  "to_time"?: string | null;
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

export interface PollChangeIn {
  "answers": string[];
  "brand_id": string;
  "ends_on"?: string | null;
  "language"?: "en" | "hi";
  "multiple"?: boolean;
  "purpose": string;
  "question": string;
  "revision": number;
}

export interface PollIn {
  "answers": string[];
  "brand_id": string;
  "ends_on"?: string | null;
  "language"?: "en" | "hi";
  "multiple"?: boolean;
  "platform"?: "whatsapp" | "youtube";
  "purpose": string;
  "question": string;
}

export interface PollPlace {
  "available": boolean;
  "label": string;
  "platform": string;
  "reason": string | null;
  "rules": PollRules | null;
  /** people may choose several answers there */
  "several": boolean;
}

export interface PollRules {
  "answer": number;
  "least": number;
  "most": number;
  "question": number;
}

export interface PortalLogo {
  /** false: it stands on a light plate */
  "on_dark": boolean;
  /** asks for the file again when the look changed (/portal/look/preview) */
  "version": number;
}

export interface PortalLook {
  "accent_colour": string | null;
  "button_colour": string | null;
  "logo": PortalLogo | null;
  "name": string;
}

export interface PortalMe {
  "actor_id": string;
  "brand_id": string | null;
  "client_role": "client_admin" | "approver" | "editor" | "client_viewer" | "member" | null;
  "human": boolean;
  /** how the application looks for the people of this client; null: as always */
  "look"?: PortalLook | null;
  "notes": string[];
  "operator_tenant_id": string;
  "permissions": string[];
  "platform_role": "platform_admin" | "platform_operator" | "platform_reviewer" | "platform_member" | null;
  "portal": "super_admin" | "client";
  "property_id": string | null;
  "roles": string[];
  "tenant_id": string;
}

export interface PreparedRequestView {
  "idempotency_key": string;
  "max_output_units": number | null;
  "operation": string;
  "options": Record<string, unknown>;
  "provider_id": string;
  "untrusted_input": true;
}

export interface PresenterCancelResponse {
  "billing": "NONE" | "RECONCILE";
  "effect": "CANCELLED_NOT_SENT" | "CANCEL_REQUESTED_PROVIDER_MAY_STILL_BILL";
  "job": PresenterJob;
}

export interface PresenterCatalog {
  "avatars": CatalogAvatar[];
  "fetched"?: Record<string, string | null> | null;
  "note": string;
  "publish"?: "BLOCKED";
  "source": "heygen" | "presenter" | "mock";
  "state": "CACHED" | "UNAVAILABLE" | "INVALID" | "MOCK";
  "synthetic": boolean;
  "use": string;
  "voices": CatalogVoice[];
  "wallet"?: CatalogWallet | null;
}

export interface PresenterChoice {
  "avatar_id": string;
  "client_may_choose": boolean;
  "consent": PersonConsent;
  /** avatar_6 and avatar_3, as HeyGen lists them */
  "engines": string[];
  "gender": string | null;
  "in_use": boolean;
  "name": string;
  "orientation": string | null;
  "preview_image_url": string | null;
  "preview_video_url": string | null;
  "tags": string[];
}

export interface PresenterEstimate {
  "blockers": string[];
  "chunk_limit_chars": number;
  "clips": EstimateClip[];
  "cost_note": string;
  "per_clip_max_microcredits"?: number | null;
  "per_video_microcredits"?: number | null;
  "provider_id": string;
  "rate_source"?: string | null;
  "sent"?: false;
  "spend_limits": SpendLimitView;
  "synthetic": boolean;
  "usd_per_video_bound"?: number | null;
  "within_limits"?: boolean | null;
}

export interface PresenterEstimateBody {
  "brand_id"?: string | null;
  "max_clips"?: number;
  "provider_id"?: string;
  "script": string;
  "speed"?: number;
}

export interface PresenterJob {
  "asset_sha256"?: string | null;
  "attempt": number;
  "avatar_id": string;
  "bound_seconds": number;
  "cancel_requested_at"?: UtcTimestamp | null;
  "captions_path"?: string | null;
  "captions_sha256"?: string | null;
  "completed_at"?: UtcTimestamp | null;
  "consent_expires_on"?: string | null;
  "cost_bound_microcredits"?: number | null;
  "created_at": UtcTimestamp;
  "download_path"?: string | null;
  "duration_ms"?: number | null;
  "failure_code"?: string | null;
  "gateway_reason"?: string | null;
  "hold_reason"?: string | null;
  "job_id": string;
  "last_signal"?: string | null;
  "preview_path"?: string | null;
  "provider_id": string;
  "provider_video_id"?: string | null;
  "publish_status": "BLOCKED";
  "rights_status": "UNKNOWN";
  "run_id"?: string | null;
  "script_chars": number;
  "state": "PREPARED" | "SUBMITTED" | "PROCESSING" | "COMPLETED" | "FAILED" | "CANCELLED" | "UNCERTAIN" | "REFUSED" | "HELD";
  "status_reads": number;
  "synthetic": boolean;
  "task_id": string;
  "thumbnail_path"?: string | null;
  "thumbnail_sha256"?: string | null;
  "updated_at": UtcTimestamp;
  "voice_id": string;
  "warnings": string[];
  "workflow_id"?: string | null;
}

export interface PresenterJobDetail {
  "events": PresenterJobEvent[];
  "job": PresenterJob;
  "publish"?: "BLOCKED";
}

export interface PresenterJobEvent {
  "actor_id": string;
  "cause": string;
  "created_at": UtcTimestamp;
  "from_state"?: string | null;
  "seq": number;
  "to_state": string;
}

export interface PresenterJobList {
  "items": PresenterJob[];
  "publish"?: "BLOCKED";
}

export interface PresenterOrchestrateBody {
  "assemble"?: boolean;
  "avatar_id"?: string;
  "brand_id"?: string | null;
  "burn_in"?: boolean;
  "chunks": ValidatedChunk[];
  "dry_run"?: boolean;
  "expected_script_sha256"?: string | null;
  "provider_id"?: string;
  "retry_failed"?: boolean;
  "run_id"?: string | null;
  "script_sha256": string;
  "task_prefix"?: string;
  "voice_id"?: string;
  "workflow_id"?: "W08" | "W09";
}

export interface PresenterOrchestrationResult {
  "approval_effect": "NONE";
  "chunks": ChunkView[];
  "completed_segments": number;
  "dry_run": boolean;
  "provider_id": string;
  "publish": "BLOCKED";
  "reason"?: string | null;
  "reconciliation"?: Record<string, unknown> | null;
  "resubmitted_in_flight": 0;
  "run_id"?: string | null;
  "script_sha256"?: string | null;
  "script_source"?: "caller_chunks" | "production_run_gate";
  "segments": OrchestrationSegment[];
  "status": "ASSEMBLED" | "INCOMPLETE" | "SEGMENTS_COMPLETE" | "ASSEMBLY_FAILED" | "ASSEMBLY_RENDERER_UNAVAILABLE";
  "synthetic": boolean;
  "timeline"?: PresenterTimelineResult | null;
  "total_segments": number;
  "workflow_id": string;
}

export interface PresenterPipelineOut {
  "applicable": boolean;
  "approval_effect"?: "NONE";
  "ceiling"?: Record<string, unknown> | null;
  "code"?: string | null;
  "passes"?: number;
  "pipeline": string;
  "polls"?: number;
  "provenance"?: Record<string, unknown> | null;
  "provider_id"?: string | null;
  "publish"?: "BLOCKED";
  "qc"?: Record<string, unknown> | null;
  "reason"?: string;
  "reservations"?: (Record<string, unknown>)[];
  "run_id": string;
  "segments"?: PresenterPipelineSegmentOut[];
  "stages"?: PresenterPipelineStageOut[];
  "status": "NOT_APPLICABLE" | "PENDING" | "WAITING" | "HELD" | "READY_FOR_APPROVAL";
  "synthetic"?: boolean;
  "timeline"?: Record<string, unknown> | null;
  "updated_at"?: string | null;
  "workflow_id"?: string | null;
}

export interface PresenterPipelineSegmentOut {
  "attempt"?: number | null;
  "bound_seconds"?: number | null;
  "captions_sha256"?: string | null;
  "chars": number;
  "chunk_sha256": string;
  "clip_sha256"?: string | null;
  "duration_ms"?: number | null;
  "failure_code"?: string | null;
  "index": number;
  "job_id"?: string | null;
  "next_step"?: string | null;
  "state"?: string | null;
}

export interface PresenterPipelineStageOut {
  "finished_at"?: string | null;
  "key": string;
  "name": string;
  "reason": string;
  "started_at"?: string | null;
  "status": "PENDING" | "RUNNING" | "PASS" | "HELD" | "WAITING" | "NOT_APPLICABLE";
}

export interface PresenterReadiness {
  "blockers": string[];
  "consent_registry": "ABSENT" | "LOADED" | "INVALID";
  "consents": ConsentEntry[];
  "providers": string[];
  "publish"?: "BLOCKED";
  "rate_configured": boolean;
  "real_execution_enabled": boolean;
  "renderer_available": boolean;
  "service_decision"?: string | null;
  "synthetic"?: true;
}

export interface PresenterReconcileResponse {
  "count": number;
  "items": (Record<string, unknown>)[];
  "provider_reads": "DISABLED" | "ENABLED";
  "resubmitted": 0;
}

export interface PresenterTimelineBody {
  "brand_id"?: string | null;
  "burn_in"?: boolean;
  "chunks": ValidatedChunk[];
  "run_id"?: string | null;
  "segments": TimelineSegmentIn[];
  "workflow_id"?: "W08" | "W09";
}

export interface PresenterTimelineResult {
  "approval_effect": "NONE";
  "assets": Record<string, Record<string, unknown>>;
  "checks"?: Record<string, unknown> | null;
  "manifest_sha256"?: string | null;
  "publish": "BLOCKED";
  "reason": string;
  "run_id"?: string | null;
  "segments": TimelineSegmentOut[];
  "segments_sha256"?: string | null;
  "status": "RENDERED" | "FAILED" | "RENDERER_UNAVAILABLE";
  "synthetic": boolean;
  "video_sha256"?: string | null;
  "workflow_id": string;
}

export interface PresenterVideoBody {
  "brand_id"?: string | null;
  "provider_id"?: string;
  "retry"?: boolean;
  "run_id"?: string | null;
  "submit"?: boolean;
  "video": AvatarVideoTask;
  "workflow_id"?: "W08" | "W09" | null;
}

export interface PresenterVideoResponse {
  "approval_effect": "NONE";
  "asset"?: Record<string, unknown> | null;
  "asset_is_mock": boolean;
  "billing_increment_s": number;
  "bound_seconds"?: number | null;
  "consent_required": boolean;
  "cost_bound_microcredits"?: number | null;
  "cost_estimate"?: Record<string, unknown> | null;
  "cost_note"?: string | null;
  "decision": string;
  "duplicate"?: boolean;
  "error_kind"?: string | null;
  "ingested"?: Record<string, unknown> | null;
  "job"?: PresenterJob | null;
  "note"?: string | null;
  "operation": "video";
  "prepared": string;
  "presented_as": string;
  "provider_generated_video": boolean;
  "publish": "BLOCKED";
  "rate_source"?: string | null;
  "reason"?: string | null;
  "spec_sha256"?: string | null;
  "synthetic": boolean;
  "task_id": string;
  "used_in_render": false;
  "workflow_id"?: string | null;
}

export interface PriceIn {
  "charges"?: Record<string, number> | null;
  "credit_basis_micropaisa"?: number | null;
  "credit_price_micropaisa"?: number | null;
  "effective_from"?: UtcTimestamp | null;
  "expected_version": number;
  "person_name": string;
  "reason": string;
  "rolls_back_to"?: number | null;
  "status"?: "EXAMPLE" | "OWNER_SET";
}

export interface PriceSource {
  "asset_classes": string[];
  /** the words the licence asks for beside a price */
  "attribution"?: string | null;
  "exchanges": string[];
  /** contract or licence, by its number or name */
  "licence": string;
  /** the licence allows showing the prices to the public */
  "may_show"?: "yes" | "no" | "not_known";
  "provider": string;
}

export interface PriceVersion {
  "charges": Record<string, number>;
  "credit_basis_micropaisa": number | null;
  "credit_price_micropaisa": number;
  "currency": string;
  "effective_from": string;
  "in_force": boolean;
  "person_name": string;
  "reason": string;
  "recorded_at": string;
  "recorded_by": string;
  "rolls_back_to": number | null;
  "second": Second;
  "spread_micropaisa": number | null;
  "status": "EXAMPLE" | "OWNER_SET";
  "version": number;
}

export interface PriceVersions {
  /** the name under which ``charges`` holds the share for extra work of a piece, in percent */
  "extra_key": string;
  "in_force": number | null;
  "items": PriceVersion[];
  "pipelines": Record<string, string>;
  "spread_note": string;
  /** work outside a finished piece and the unit it is counted in; a price may leave it out */
  "work": Record<string, string>;
}

export interface Priorities {
  "as_of": string;
  "brands_without_steps": number;
  /** how many have no person or no date */
  "incomplete": number;
  "items": Priority[];
  "more": number;
}

export interface Priority {
  "approved_by": string | null;
  /** the priority that comes before it by a decision */
  "behind": string | null;
  "brand_id": string;
  "brand_name": string;
  "client_name": string;
  "conflicts": StepConflict[];
  "due": string | null;
  /** what it lacks to be somebody's task */
  "gaps": string[];
  "goal": string;
  /** trial: a held trial of an instruction, only in the list of the platform */
  "kind": "step" | "goal" | "launch" | "trial";
  "metric": string;
  "owner": string | null;
  "owner_name": string | null;
  "property_id": string | null;
  /** the open question that stands against it */
  "question_id": string | null;
  "rank": number;
  "ref": string;
  "state": "open" | "late" | "this_week" | "later" | "stopped";
  "strategy_version": number | null;
  "target": number | null;
  "tenant_id": string;
  "title": string;
  "unit": string | null;
  "waits_for": string[];
}

export interface PriorityIn {
  /** 0 urgent, 1 a person waits, 2 on schedule, 3 can wait */
  "priority": number;
  "reason": string;
  "tenant_id": string;
}

export interface PriorityOut {
  "priority": number;
  "priority_name": string;
  "run_id": string;
}

export interface PriorityQuestion {
  "brand_id": string;
  "can": QuestionCan;
  "decided_at": string | null;
  "decided_by": string | null;
  "evidence": string;
  "first": string;
  /** which of the two are not on the list any more */
  "gone": string[];
  "opened_at": string;
  "opened_by": string;
  "outcome": "first" | "second" | "both" | "withdrawn" | null;
  "question": string;
  "question_id": string;
  "reason": string | null;
  "second": string;
  "waits_for": string | null;
}

export interface PriorityQuestions {
  "can_ask": boolean;
  "ended": PriorityQuestion[];
  "open": PriorityQuestion[];
}

export interface PrivacyRequest {
  "decided_at": string | null;
  "decision_reason": string | null;
  "done_at": string | null;
  "kind": "EXPORT" | "DELETION";
  "not_before": string | null;
  "reason": string;
  "records_kept_to": string | null;
  "request_id": string;
  "requested_at": string;
  "requested_by": string;
  "result": Record<string, unknown> | null;
  "state": "requested" | "approved" | "refused" | "withdrawn" | "done";
}

export interface PrivacyRule {
  "rule": "ERASE" | "KEEP";
  "what": string;
}

export interface Problem {
  "code": string;
  "text": string;
}

export interface ProductionActivityAction {
  "approval_id": string | null;
  "endpoint": string;
  "kind": "independent_approval" | "recorded_observations";
  "rule": string;
  "stage_key": string;
}

export interface ProductionActivityBudget {
  "mock_requests": number;
  "mock_reserved_units": number;
  "mock_used_units": number;
  "provider_requests": number;
  "real_requests": number;
  "real_spend_authorized"?: boolean;
  "real_spent_microcredits": number | null;
  "run_ceiling_microcredits": number | null;
}

export interface ProductionActivityHold {
  "reason": string;
  "stage_index": number;
  "stage_key": string;
  "status": "PENDING" | "PASS" | "HELD" | "BLOCKED" | "FAILED" | "WAITING" | "NOT_APPLICABLE";
}

export interface ProductionActivityOutput {
  "ai_generated": boolean;
  "origin": string;
  "provenance_kind": string;
  "stage_index": number;
  "stage_key": string;
  "status": "PENDING" | "PASS" | "HELD" | "BLOCKED" | "FAILED" | "WAITING" | "NOT_APPLICABLE";
  "summary": string;
}

export interface ProductionActivityRole {
  "capability_id": string | null;
  "role_id": string | null;
  "status": string | null;
  "step_id": string | null;
}

export interface ProductionActivityStage {
  "index": number;
  "key": string;
  "name": string;
  "status": "PENDING" | "PASS" | "HELD" | "BLOCKED" | "FAILED" | "WAITING" | "NOT_APPLICABLE";
}

export interface ProductionAdvance {
  "observations"?: Observation[];
}

export interface ProductionApprovalView {
  "approval_id": string | null;
  "approver_kind": string | null;
  "asset_hash": string | null;
  "decided_by_this_run"?: false;
  "decision": string | null;
  "endpoint": string | null;
  "rule"?: string;
  "status": "PENDING" | "PASS" | "HELD" | "BLOCKED" | "FAILED" | "WAITING" | "NOT_APPLICABLE";
}

export interface ProductionAsset {
  "asset_sha256": string | null;
  "file": string | null;
  "mime_type": string | null;
  "publish": string | null;
  "role": string | null;
  "stage_key": string;
  "synthetic": boolean;
}

export interface ProductionCostEstimate {
  "estimated_upper_bound_microcredits": number | null;
  "estimated_upper_bound_units": number;
  "mock_requests": number;
  "per_stage": (Record<string, unknown>)[];
  "provider_requests": number;
  "real_rate_status": string;
  "real_requests": number;
  "real_spend_authorized"?: boolean;
  "real_spent_microcredits": number | null;
  "reserved_units": number;
  "synthetic"?: boolean;
}

export interface ProductionModelAuthority {
  "can_approve"?: false;
  "can_authorize_spend"?: false;
  "can_change_scope"?: false;
  "can_publish"?: false;
  "guard_findings"?: number;
}

export interface ProductionOriginCount {
  "count": number;
  "kind": string;
}

export interface ProductionOut {
  "approval_effect"?: "NONE";
  "assets": (Record<string, unknown>)[];
  "format": string;
  "kind"?: string;
  "primary_sha256": string;
  "publish"?: "BLOCKED";
  "registered_assets": number;
  "status": string;
  "synthetic": boolean;
}

export interface ProductionPipelineStage {
  "duration_ms": number | null;
  "errors": (Record<string, unknown>)[];
  "estimated_upper_bound_units": number;
  "finished_at": string | null;
  "index": number;
  "key": string;
  "name": string;
  "outputs": string[];
  "package_items": string[];
  "provider_requests": number;
  "real_spent_microcredits": number | null;
  "reason": string;
  "source_stages": number[];
  "started_at": string | null;
  "status": "PENDING" | "PASS" | "HELD" | "BLOCKED" | "FAILED" | "WAITING" | "NOT_APPLICABLE";
  "synthetic"?: boolean;
}

export interface ProductionPresenterVideoBody {
  "assemble"?: boolean;
  "avatar_id"?: string;
  "burn_in"?: boolean;
  "expected_script_sha256"?: string | null;
  "provider_id"?: string;
  "retry_failed"?: boolean;
  "voice_id"?: string;
}

export interface ProductionRecoveryOut {
  "decided_by_this_run"?: boolean;
  "recovery": RecoveryEventResult;
  "run_id": string;
  "subject_execution_id": string;
  "synthetic"?: boolean;
}

export interface ProductionRecoveryRequest {
  "note"?: string | null;
  "requested_action"?: "assess" | "resume" | "rollback";
  "trigger"?: "worker_failure" | "lost_heartbeat" | "timeout" | "connector_error" | "service_restart" | "corrupted_job" | "storage_failure";
}

export interface ProductionRunActivity {
  "active_component": string;
  "active_roles": ProductionActivityRole[];
  "active_task_kind": string | null;
  "ai_generated_stages": number;
  "ai_mode": Record<string, unknown>;
  "budget": ProductionActivityBudget;
  "current_stage": ProductionActivityStage | null;
  "headline": string;
  "holds": ProductionActivityHold[];
  "latest_output": ProductionActivityOutput | null;
  "model_authority": ProductionModelAuthority;
  "origin_counts": ProductionOriginCount[];
  "phase": "running" | "waiting_for_human" | "waiting_for_evidence" | "finished";
  "recovery_endpoint"?: string | null;
  "required_action": ProductionActivityAction | null;
  "status_counts": ProductionStatusCount[];
  "synthetic"?: boolean;
  "workflow_execution_id": string | null;
  "workflow_id": string;
}

export interface ProductionRunCreate {
  "ai_mode"?: "deterministic" | "mock" | "real";
  "ai_scope"?: "all" | "script";
  "automation_id"?: string | null;
  "brand_id": string;
  "design"?: DesignAsk | null;
  "from_signal"?: SignalRef | null;
  "language"?: "en" | "hi" | null;
  "max_microcredits"?: number | null;
  "min_topic_score"?: number;
  "narration_language"?: "en" | "hi" | null;
  "narration_voice_id"?: string | null;
  "on_no_topic"?: "hold" | "use_requested";
  "other_purpose"?: string | null;
  "pipeline": "whatsapp" | "shorts" | "longform" | "static" | "carousel" | "article";
  "planned_date"?: string | null;
  "property_id"?: string | null;
  "slot_local"?: string | null;
  "studio"?: StudioRun | null;
  "text_only"?: boolean;
  "topic"?: string;
  "topic_source"?: "requested" | "knowledge";
  "wishes"?: string | null;
}

export interface ProductionRunList {
  "items": ProductionRunSummary[];
  "synthetic"?: true;
}

export interface ProductionRunOut {
  "activity": ProductionRunActivity;
  "ai": Record<string, unknown>;
  "approval"?: ProductionApprovalView | null;
  "assets"?: ProductionAsset[];
  "brand_id": string;
  "channel_id": string;
  "cost_estimate"?: ProductionCostEstimate | null;
  "created_at": string;
  "errors"?: (Record<string, unknown>)[];
  "invariants": Record<string, unknown>;
  "language"?: string | null;
  "package"?: Record<string, unknown> | null;
  "pipeline": "whatsapp" | "shorts" | "longform" | "static" | "carousel" | "article";
  "pipeline_stages"?: ProductionPipelineStage[];
  "property_id": string | null;
  "published"?: false;
  "real_spend_authorized"?: boolean;
  "requested_by": string;
  "requested_topic"?: string | null;
  "run_id": string;
  "run_status": "QUEUED" | "RUNNING" | "AWAITING_APPROVAL" | "AWAITING_EVIDENCE" | "AWAITING_REVIEW" | "COMPLETED" | "COMPLETED_WITH_HOLDS" | "REJECTED" | "FAILED";
  "stages": StageOut[];
  "status": string;
  "synthetic"?: boolean;
  "test"?: Record<string, unknown> | null;
  "test_run"?: boolean;
  "topic": string;
  "topic_source"?: "requested" | "knowledge";
  "updated_at": string;
  "version": string;
  "waiting_for": Record<string, unknown> | null;
  "workflow_id": string;
}

export interface ProductionRunSummary {
  "brand_id": string;
  "counts": Record<string, number>;
  "created_at": string;
  "language"?: string | null;
  "package_complete"?: boolean | null;
  "pipeline": "whatsapp" | "shorts" | "longform" | "static" | "carousel" | "article";
  "run_id": string;
  "run_status": "QUEUED" | "RUNNING" | "AWAITING_APPROVAL" | "AWAITING_EVIDENCE" | "AWAITING_REVIEW" | "COMPLETED" | "COMPLETED_WITH_HOLDS" | "REJECTED" | "FAILED";
  "status_counts"?: ProductionStatusCount[];
  "synthetic"?: boolean;
  "test_run"?: boolean;
  "topic": string;
}

export interface ProductionStageModel {
  "pipelines": Record<string, Record<string, unknown>>;
  "provenance_kinds": string[];
  "stages": StageDef[];
  "statuses": string[];
  "synthetic"?: true;
}

export interface ProductionStatusCount {
  "count": number;
  "status": string;
}

export interface ProfileActions {
  "decide": ProfileAllowed;
  "write": ProfileAllowed;
}

export interface ProfileAllowed {
  "allowed": boolean;
  "reason": string | null;
}

export interface ProfileBrand {
  "brand_id": string;
  "name": string;
}

export interface ProfileConnected {
  "identity": string;
  "title": string | null;
}

export interface ProfileDecisionIn {
  "approve": boolean;
  "note"?: string | null;
  "version": number;
}

export interface ProfileDraft {
  "at": string;
  /** whether the approved guidelines of the brand say who is behind it; null: not known */
  "names_who_is_behind_it": boolean | null;
  "promise": string;
  "rhythm": string | null;
  "run": string;
  "series": string[];
}

export interface ProfileIn {
  /** who runs the channel and whom it works with */
  "behind_it"?: string | null;
  "description": string;
  /** the newest version the person saw; 0: there is none */
  "expected_version": number;
  /** pages the brand has approved */
  "links"?: string[];
  "looks_after": string;
  /** the name or number of the account at the platform */
  "platform_identity"?: string | null;
  /** what people get from the channel; empty: not written yet */
  "promise"?: string | null;
  "recovery_owner": string;
  "recovery_second": string;
  /** how often it posts, in words */
  "rhythm"?: string | null;
  /** names of its recurring series */
  "series"?: string[];
}

export interface ProfilePage {
  "state": string;
  "url": string;
}

export interface ProfilePerson {
  /** false: has left the team or may not work for this brand any more */
  "active": boolean;
  "actor_id": string;
  "name": string;
  "part": "looks_after" | "recovery_owner" | "recovery_second";
}

export interface ProfilePick {
  "actor_id": string;
  "name": string;
}

export interface ProfileStatus {
  "available": boolean;
  "profile": CodecProfile;
  "reason": string;
  "selected_default": boolean;
}

export interface ProfileVersion {
  "behind_it": string | null;
  "decided_at": string | null;
  "decided_by_name": string | null;
  "decision_note": string | null;
  "description": string;
  "links": string[];
  "people": ProfilePerson[];
  "platform_identity": string | null;
  "promise": string | null;
  "rhythm": string | null;
  "series": string[];
  "state": "proposed" | "approved" | "refused" | "replaced";
  "version": number;
  "written_at": string;
  "written_by": string;
  "written_by_name": string;
}

export interface ProfilesReport {
  "configured": string;
  "configured_valid": boolean;
  "env"?: string;
  "owner_decision"?: "PENDING_OWNER";
  "profiles": ProfileStatus[];
  "synthetic"?: true;
}

export interface PromoteResult {
  "approval_state": string;
  "chunks": number;
  "duplicate": boolean;
  "item_id": string;
  "knowledge_chunk_id": string;
}

export interface PromotionConsentIn {
  "statement": string;
}

export interface PromotionCreated {
  "content": string;
  "next": string;
  "promotion_id": string;
  "status": string;
  "stripped": (Record<string, unknown>)[];
  "title": string;
}

export interface PromotionIn {
  "client_item_id": string;
  "node_id": string;
}

export interface PromotionList {
  "promotions": PromotionRow[];
  "tenant_id": string;
}

export interface PromotionQueue {
  "label": string;
  "promotions": PromotionRow[];
}

export interface PromotionRow {
  "consent_at"?: string | null;
  "consent_by"?: string | null;
  "content": string;
  "node_id": string;
  "node_path"?: string | null;
  "promotion_id": string;
  "proposed_at"?: string | null;
  "proposed_by": string;
  "status": string;
  "stripped"?: (Record<string, unknown>)[];
  "title": string;
}

export interface PromotionStatusOut {
  "promotion_id": string;
  "shared_item_id"?: string | null;
  "status": string;
}

export interface PromptAsideIn {
  "brand_id": string;
  "reason": string;
  /** administrators of the platform name the client here */
  "tenant_id"?: string | null;
}

export interface PromptBrandIn {
  "brand_id": string;
  /** administrators of the platform name the client here */
  "tenant_id"?: string | null;
}

export interface PromptChangeCreate {
  "defect_id": string;
  "operation": "add" | "replace" | "remove";
  "rationale": string;
  "section": "identity" | "authority" | "scope" | "tool_allowlist" | "policy" | "task_guidance" | "output_format" | "examples" | "tone";
  "text": string;
}

export interface PromptCheck {
  "after": boolean;
  "before": boolean;
  "case_id": string;
  "category": string;
  "critical": boolean;
  "split": string;
  "what": string;
}

export interface PromptComparison {
  "brand_id": string;
  "items": PromptVersionUse[];
}

export interface PromptDefectCreate {
  "category": "prompt" | "data" | "model" | "tool" | "workflow";
  "defect_id": string;
  "description": string;
  "evidence_ref": string;
}

export interface PromptDraft {
  "approval_id"?: string | null;
  "based_on": string;
  "capability_id": string;
  "draft_id": string;
  "execution_id"?: string | null;
  "origin": Record<string, unknown>;
  "reason": string;
  "revision": number;
  "role_id": string;
  "saved_at": string;
  "saved_by": string;
  "sections": Record<string, string[]>;
  "state": "draft" | "tested" | "sent" | "set_aside";
  "test"?: PromptTest | null;
  "used_for": string[];
}

export interface PromptDraftIn {
  "brand_id": string;
  "capability_id": string;
  "draft_id"?: string | null;
  "reason": string;
  "revision"?: number | null;
  "role_id": string;
  "sections": Record<string, string[]>;
  /** administrators of the platform name the client here */
  "tenant_id"?: string | null;
}

export interface PromptDraftList {
  "brand_id": string;
  "items": PromptDraft[];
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

export interface PromptModelState {
  "model_now"?: string | null;
  "task": string;
  "test_needed"?: boolean;
  "tested_with"?: string[];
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

export interface PromptPiece {
  "at": string;
  "execution_id": string;
  "practice": boolean;
  "topic"?: string | null;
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
  "used_for"?: string[];
}

export interface PromptReleaseOut {
  "approval_id"?: string | null;
  "created_at"?: string | null;
  "execution_id": string;
  "models"?: PromptModelState[];
  "parent_version_id"?: string | null;
  "prompt_sha256"?: string | null;
  "reason"?: string | null;
  "release_id"?: string | null;
  "risk_class"?: string | null;
  "rollback_target_version_id"?: string | null;
  "state": "PENDING_APPROVAL" | "APPROVED" | "REJECTED" | "ROLLED_BACK" | "NOT_RELEASED";
  "status": string;
  "trial"?: "running" | "held" | "stopped" | "proposed" | "accepted" | "declined" | null;
  "used_by_runs"?: number;
  "version_id"?: string | null;
}

export interface PromptRollbackCreate {
  "reason": string;
}

export interface PromptRollbackResult {
  "actor_id": string;
  "at": string;
  "execution_id": string;
  /** pieces written with this version whose approval ended because they are not published yet */
  "held": number;
  "quarantined_version_id": string;
  "reason": string;
  "release_id": string;
  "rolled_back_to": string;
  "rolled_back_to_sha256": string;
  "synthetic"?: true;
}

export interface PromptSpecialist {
  "asked_30_days": number;
  "asked_total": number;
  "last_asked_at": string | null;
  /** empty for the chief architect, who looks after everything without a specialist */
  "looks_after": string[];
  "name": string;
  "role_id": string;
}

export interface PromptSpecialists {
  "advice": SpecialistAdvice[];
  "available": boolean;
  "brand_id": string;
  "can_ask": boolean;
  "specialists": PromptSpecialist[];
}

export interface PromptTargetList {
  "items": PromptTargetOut[];
  "synthetic"?: true;
}

export interface PromptTargetOut {
  "active_version_id"?: string | null;
  "capability_id": string;
  "not_used_for"?: string[];
  "role_id": string;
  "role_name": string;
  "used_for": string[];
}

export interface PromptTest {
  "active_version": string;
  "added": string[];
  "after": string;
  "before": string;
  "changes_something": boolean;
  "checks": PromptCheck[];
  "knowledge": PromptTestEntry[];
  "limits": string;
  /** sources of market research left out because nobody has said whether AI may read them */
  "market_waiting"?: number;
  "missing": string[];
  "model_asked": false;
  /** the model each task would ask at the time of the test; none was asked */
  "models"?: PromptTestModel[];
  "passed": boolean;
  "rules": string;
  "task": string;
  "topic": string;
}

export interface PromptTestEntry {
  "level": string;
  "ref": string;
  "title"?: string | null;
}

export interface PromptTestIn {
  "brand_id": string;
  /** administrators of the platform name the client here */
  "tenant_id"?: string | null;
  "topic": string;
}

export interface PromptTestModel {
  "model_id"?: string | null;
  "task_kind": string;
}

export interface PromptTrial {
  "before": PromptTrialGroup;
  "can_decide": boolean;
  "can_propose": boolean;
  "can_resume": boolean;
  "can_stop": boolean;
  "capability_id": string;
  "events": PromptTrialEvent[];
  "execution_id": string;
  "new": PromptTrialGroup;
  "pieces": PromptTrialPiece[];
  "reason": string;
  "result": PromptTrialResult;
  "role_id": string;
  "share": number;
  "started_at": string;
  "started_by": string;
  "state": "running" | "held" | "stopped" | "proposed" | "accepted" | "declined";
  "trial_id": string;
  "used_for": string[];
  "version_id": string;
}

export interface PromptTrialDecisionIn {
  "accept": boolean;
  "brand_id": string;
  "note": string;
  /** administrators of the platform name the client here */
  "tenant_id"?: string | null;
}

export interface PromptTrialEvent {
  "at": string;
  "by": string;
  "kind": "held" | "resumed" | "stopped" | "proposed" | "accepted" | "declined";
  "note": string;
}

export interface PromptTrialGroup {
  /** of these: approved without a change */
  "as_written": number;
  /** real pieces a person decided about */
  "decided": number;
  /** the version changed on the way (stopped or taken back): not counted */
  "mixed": number;
  "pieces": number;
  "practice": number;
  /** null: no piece yet */
  "version_id"?: string | null;
}

export interface PromptTrialIn {
  "brand_id": string;
  "execution_id": string;
  "reason": string;
  /** percent of the new pieces of this brand that get the version */
  "share": number;
  /** administrators of the platform name the client here */
  "tenant_id"?: string | null;
}

export interface PromptTrialList {
  "brand_id": string;
  "items": PromptTrial[];
}

export interface PromptTrialNoteIn {
  "brand_id": string;
  "note": string;
  /** administrators of the platform name the client here */
  "tenant_id"?: string | null;
}

export interface PromptTrialPiece {
  "arm": "new" | "before";
  "at": string;
  "decision": "open" | "approved" | "refused" | "changed" | "taken_back";
  "execution_id": string;
  "mixed": boolean;
  "model_id"?: string | null;
  "practice": boolean;
  "topic"?: string | null;
  "version_id": string;
}

export interface PromptTrialResult {
  "high"?: number | null;
  "low"?: number | null;
  "may_be_proposed": boolean;
  "needed": number;
  "state": "collecting" | "better" | "no_difference" | "worse";
  "text": string;
}

export interface PromptVersionOut {
  "parent_version_id"?: string | null;
  "prompt_sha256": string;
  "sections": Record<string, string>;
  "source": "registry" | "release";
  "version_id": string;
}

export interface PromptVersionTest {
  "execution_id": string;
  "test": PromptTest;
  "version_id": string;
}

export interface PromptVersionUse {
  "pieces": PromptPiece[];
  "runs": number;
  /** null: the fixed rules alone */
  "version_id"?: string | null;
  "written_by_model": number;
}

export interface PropertyCheck {
  "detail": string;
  "key": string;
  "label": string;
  "ok": boolean;
}

export interface PropertyDryRun {
  "changed_anything": false;
  "checks": PropertyCheck[];
  "client_active": boolean;
  "functions": DryRunFunction[];
  "property_id": string;
  "ready": boolean;
  "routes": DryRunRoute[];
  "status": "draft" | "requested" | "active" | "paused" | "archived";
  /** words about who runs it that nobody could compare; who activates confirms them */
  "to_confirm"?: string | null;
  "version": number;
}

export interface PropertyEvent {
  "actor_id": string;
  "created_at": string;
  "detail": Record<string, unknown>;
  "event": string;
  "version": number;
}

export interface PropertyGoal {
  "days": number;
  "due_on"?: string | null;
  "metric": string;
  "owner"?: string | null;
  "target": number;
  "unit": string;
}

export interface PropertyIdentity {
  "audience"?: string | null;
  "description"?: string | null;
  "disclosure"?: string | null;
  "niche"?: string | null;
  "tone"?: string | null;
}

export interface PropertyIn {
  "approvers"?: string[] | null;
  "copy_from"?: string | null;
  "goals"?: PropertyGoal[] | null;
  "identity"?: PropertyIdentity | null;
  "kind"?: "branded" | "generic" | "adjacent" | null;
  "languages"?: string[] | null;
  "name": string;
  "presence"?: "website" | "social_only" | "independent_media" | null;
  "regions"?: string[] | null;
  "regulated"?: boolean | null;
  "rights"?: PropertyRights | null;
}

export interface PropertyItem {
  "activated_at": string | null;
  "activated_by": string | null;
  "approved_destinations": number;
  "approvers": string[];
  "brand_id": string;
  "brand_name": string | null;
  "carried_over": boolean;
  "created_at": string;
  "created_by": string | null;
  "goals": PropertyGoal[];
  "identity": PropertyIdentity;
  "kind": "branded" | "generic" | "adjacent";
  "languages": string[];
  "name": string;
  "open_destinations": number;
  "presence": "website" | "social_only" | "independent_media";
  "property_id": string;
  "regions": string[];
  "requested_at": string | null;
  "requested_by": string | null;
  "rights": PropertyRights;
  "risk_class": string;
  "slug": string;
  "status": "draft" | "requested" | "active" | "paused" | "archived";
  "switches": Record<string, boolean>;
  "updated_at": string;
  "updated_by": string | null;
  "version": number;
  "working_routes": number;
}

export interface PropertyList {
  "items": PropertyItem[];
  "total": number;
}

export interface PropertyMay {
  "activate": boolean;
  "confirm_switches": boolean;
  "decide_destination": boolean;
  "edit": boolean;
  "propose_destination": boolean;
  "request": boolean;
}

export interface PropertyOut {
  "activated_at": string | null;
  "activated_by": string | null;
  "approvers": string[];
  "brand_id": string;
  "brand_name": string | null;
  "carried_over": boolean;
  "created_at": string;
  "created_by": string | null;
  "destinations": DestinationOut[];
  "goals": PropertyGoal[];
  "history": PropertyEvent[];
  "identity": PropertyIdentity;
  "kind": "branded" | "generic" | "adjacent";
  "languages": string[];
  "may": PropertyMay;
  /** may this signed-in person approve (confirm, activate) this record now */
  "may_decide"?: boolean;
  "name": string;
  /** the people this answer mentions; somebody outside the team is missing */
  "people"?: NamedPerson[];
  "presence": "website" | "social_only" | "independent_media";
  "property_id": string;
  "regions": string[];
  "requested_at": string | null;
  "requested_by": string | null;
  "rights": PropertyRights;
  "risk_class": string;
  "routes": PropertyRoute[];
  "slug": string;
  "status": "draft" | "requested" | "active" | "paused" | "archived";
  "switch_request": SwitchRequest | null;
  "switches": Record<string, boolean>;
  "updated_at": string;
  "updated_by": string | null;
  "version": number;
  /** why not: nothing waits for a decision (NOT_OPEN), another role decides (ROLE), it is this person's own work, also under another account (OWN_WORK), this person started the check that proposed it (STARTED_REPAIR), the account is not connected (NOT_CONNECTED), its test did not pass (NOT_READY), it does not belong to the property this person is limited to (OTHER_PROPERTY) */
  "why_not"?: "NOT_OPEN" | "ROLE" | "OWN_WORK" | "STARTED_REPAIR" | "NOT_CONNECTED" | "NOT_READY" | "OTHER_PROPERTY" | null;
}

export interface PropertyPatch {
  "approvers"?: string[] | null;
  "expected_version": number;
  "goals"?: PropertyGoal[] | null;
  "identity"?: PropertyIdentity | null;
  "kind"?: "branded" | "generic" | "adjacent" | null;
  "languages"?: string[] | null;
  "name"?: string | null;
  "presence"?: "website" | "social_only" | "independent_media" | null;
  "regions"?: string[] | null;
  "regulated"?: boolean | null;
  "rights"?: PropertyRights | null;
}

export interface PropertyRights {
  "basis"?: "owned" | "licensed" | "mixed" | "unknown";
  "holder"?: string | null;
  "note"?: string | null;
  "reference"?: string | null;
}

export interface PropertyRoute {
  "account_connected": boolean;
  "account_id": string | null;
  "account_name": string | null;
  "account_status": string | null;
  "action": "publish" | "read_analytics" | "reply";
  "created_by": string;
  "evidence_at": string | null;
  "evidence_by": string | null;
  "evidence_ref": string | null;
  "evidence_state": "none" | "declared" | "verified";
  "format": string;
  /** may this signed-in person approve (confirm, activate) this record now */
  "may_decide"?: boolean;
  "mode": "off" | "manual" | "automatic";
  "platform": string;
  "route_id": string;
  "updated_at": string;
  "updated_by": string;
  "version": number;
  /** why not: nothing waits for a decision (NOT_OPEN), another role decides (ROLE), it is this person's own work, also under another account (OWN_WORK), this person started the check that proposed it (STARTED_REPAIR), the account is not connected (NOT_CONNECTED), its test did not pass (NOT_READY), it does not belong to the property this person is limited to (OTHER_PROPERTY) */
  "why_not"?: "NOT_OPEN" | "ROLE" | "OWN_WORK" | "STARTED_REPAIR" | "NOT_CONNECTED" | "NOT_READY" | "OTHER_PROPERTY" | null;
}

export interface PropertyRouteIn {
  "account_id": string;
  "action": "publish" | "read_analytics" | "reply";
  "expected_version"?: number | null;
  "format": string;
  "mode"?: "off" | "manual" | "automatic";
  "platform": string;
}

export interface PropertyStep {
  /** activate: this person read the words that could not be compared and confirms them */
  "confirms_who_runs_it"?: boolean;
  "expected_version": number;
  "reason": string;
  "step": "request" | "activate" | "return" | "pause" | "archive";
}

export interface ProposedAnnex {
  "capability_id": string;
  "enabled": boolean;
  "proposal_id": string;
  "role_id": string;
  "source_workflow_id": string;
  "status": "PROPOSED";
  "workflow_id": string;
}

export interface ProposedAnnexList {
  "annexes": ProposedAnnex[];
}

export interface ProposedAnnexRunIn {
  "brand_id": string;
  "source_execution_id"?: string | null;
  "target_execution_id": string;
}

export interface ProposedAnnexRunOut {
  "advisory": boolean;
  "output"?: Record<string, unknown> | null;
  "proposal_id": string;
  "proposal_status": "PROPOSED";
  "reason"?: string | null;
  "run_status": string;
  "source_execution_id": string;
  "source_step_id": string;
  "synthetic": boolean;
  "target_execution_id": string;
  "target_status": string;
  "warnings": string[];
}

export interface ProposedYouTubeCreativeProfile {
  "approved_by"?: null;
  "aspect": string;
  "audio_codec": string;
  "caption_rules": Record<string, number>;
  "chapter_rules": Record<string, number> | null;
  "container": string;
  "derived_from": string[];
  "format": "short_video" | "long_video";
  "fps": number;
  "height": number;
  "max_duration_s": number;
  "media_package_spec_id": string;
  "min_duration_s": number | null;
  "note": string;
  "pending_owner_fields": string[];
  "platform": "youtube";
  "profile_id": string;
  "safe_zone": Record<string, number>;
  "status": "PROPOSED";
  "synthetic": true;
  "thumbnail": Record<string, unknown>;
  "version": number;
  "video_codec": string;
  "width": number;
}

export interface Provenance_Output {
  "derived_from"?: string[];
  "expires_at"?: string | null;
  "license_evidence_ref"?: string | null;
  "license_status"?: "CLEARED" | "PENDING" | "UNKNOWN" | "EXPIRED" | "RESTRICTED" | "SYNTHETIC";
  "licensor"?: string | null;
  "provider_id"?: string | null;
  "recorded_by"?: string | null;
  "request_id"?: string | null;
  "source": "manual_upload" | "provider_generated" | "sandbox_rendered" | "brand_template" | "third_party" | "synthetic";
  "synthetic"?: boolean;
  "territories"?: string[];
  "uses"?: string[];
}

export interface ProviderCapability {
  "key": string;
  "name": string;
  "note": string;
  "status": "used" | "optional" | "not_used";
}

export interface ProviderChoice {
  /** HeyGen avatar id that presents */
  "avatar"?: string | null;
  "broll"?: "picture" | "auto" | "video_1" | "elevenlabs_clip" | null;
  /** setting -> options the client may choose itself (see client_options); avatar, voice_en and voice_hi take ids from /presenters */
  "client_may"?: Record<string, string[]> | null;
  "delivery"?: "steady" | "natural" | "expressive" | null;
  /** who picks avatar and voice: manual or automatic */
  "mode"?: "manual" | "automatic" | null;
  "motion"?: "own" | "auto" | "hyperframes" | null;
  "narration"?: "elevenlabs" | "heygen" | "openai" | "mock" | "none" | null;
  "pace"?: "slower" | "normal" | "faster" | null;
  "pictures"?: "openai_image" | "elevenlabs_image" | null;
  "presenter"?: "heygen" | "mock" | "none" | null;
  "presenter_audio"?: "provider_tts" | "external_audio_lipsync" | "assembly" | null;
  "presenter_engine"?: "auto" | "avatar_6" | "avatar_3" | null;
  "quality"?: "economy" | "standard" | "premium" | null;
  "script"?: "openai_text" | "own_script" | null;
  /** ElevenLabs model id */
  "speech_model"?: string | null;
  "text"?: "openai" | "mock" | null;
  "voices"?: Record<string, string>;
}

export interface ProviderChoiceIn {
  "choice": "wait" | "other_engine";
  "engine"?: string | null;
}

export interface ProviderCounts {
  "mock": number | null;
  "real": number | null;
}

export interface ProviderDecision {
  "at": UtcTimestamp;
  "by": string;
  /** what was checked for the other engine when it was chosen */
  "checks": EngineCheck[];
  "choice": "wait" | "other_engine";
  "engine": string | null;
}

export interface ProviderErrorCount {
  "count": number;
  "error_class": string;
  "provider_id": string;
}

export interface ProviderErrorItem {
  "at": string;
  "attempts": number;
  "brand_id": string | null;
  "error_class": string;
  "http_status": number | null;
  "model_id": string | null;
  "needs_settling": boolean;
  "operation": string;
  "provider_code": string | null;
  "provider_id": string;
  "request_id": string;
  "retry_after_s": number | null;
  "tenant_id": string;
  "what_happened": string;
}

export interface ProviderErrorList {
  "counts": ProviderErrorCount[];
  "days": number;
  "items": ProviderErrorItem[];
  "total": number;
}

export interface ProviderHealth {
  "models": ServedModel[];
  "plans": ProviderPlan[];
  "runway": ProviderRunway[];
}

export interface ProviderHealthItem {
  "approved_cap_microcredits": number;
  "circuit_state": "CLOSED" | "OPEN" | "HALF_OPEN";
  "configured": boolean;
  "decision": string;
  "enabled": boolean;
  "kind": "mock" | "real";
  "last_error_kind"?: string | null;
  "provider_id": string;
  "real_calls_total": number;
  "supported_operations": string[];
  "synthetic": boolean;
}

export interface ProviderHealthList {
  "checked_at": string;
  "items": ProviderHealthItem[];
  "real_execution": "DISABLED" | "ENABLED";
  "synthetic"?: true;
}

export interface ProviderHoldOut {
  /** the provider answered another order of this client after that */
  "answered_since": UtcTimestamp | null;
  "code": string;
  "decision": ProviderDecision | null;
  "held": HeldPart[];
  /** made and stored; a new try does not pay for it again */
  "kept": KeptPart[];
  "may_decide": boolean;
  /** other engines that can make the part; each is checked when it is chosen */
  "others": OtherEngine[];
  /** after a decision: the body of a new paid start */
  "piece": PaidPiece | null;
  "provider": string;
  "provider_id": string;
  "since": UtcTimestamp;
}

export interface ProviderKeyCheck {
  "at": UtcTimestamp;
  "can": string[];
  "code": string;
  /** models of the confirmed price list that this key does not reach */
  "missing_models": string[];
  "ok": boolean;
  "plan": string | null;
}

export interface ProviderKeyEvent {
  "at": UtcTimestamp;
  "by": string;
  "destroyed": boolean;
  "kind": "SET" | "REVOKE" | "USE_FILE";
  "last4": string | null;
  "reason": string;
  "version": number | null;
}

export interface ProviderKeyField {
  "hint": string;
  "label": string;
  "name": string;
  "required": boolean;
  "secret": boolean;
}

export interface ProviderKeyIn {
  /** by the names of ``fields`` */
  "values": Record<string, string>;
}

export interface ProviderKeyList {
  /** false: this installation has no key box yet */
  "can_store": boolean;
  "items": ProviderKeyState[];
  "not_yet": ProviderKeyNotYet[];
  "worker_running": boolean;
}

export interface ProviderKeyNotYet {
  "name": string;
  "provider_id": string;
  "text": string;
}

export interface ProviderKeyReason {
  "reason": string;
}

export interface ProviderKeyState {
  /** the platform's own app or account, which the API reads itself; it counts at once */
  "app": boolean;
  /** false: this server may not speak to the provider now, so what is entered stays unchecked */
  "can_ask": boolean;
  "check": ProviderKeyCheck | null;
  "fields": ProviderKeyField[];
  /** as the worker saw its settings file; null: it did not say yet */
  "file_has_key": boolean | null;
  "history": ProviderKeyEvent[];
  /** null: the key of the settings file, or none */
  "in_use": ProviderKeyVersion | null;
  "may_check": boolean;
  "may_revoke": boolean;
  "may_use_file": boolean;
  "name": string;
  "no_answer": boolean;
  /** a check nobody answered yet */
  "open_since": UtcTimestamp | null;
  "provider_id": string;
  "source": "page" | "file" | "closed";
  "state": "works" | "not_checked" | "problem" | "no_key" | "closed";
  /** a newer key that did not pass its check yet; the one before stays in use */
  "waiting": ProviderKeyVersion | null;
  "waiting_check": ProviderKeyCheck | null;
  /** what a person calls it */
  "what": "key" | "app" | "keys";
}

export interface ProviderKeyVersion {
  "at": UtcTimestamp;
  "by": string;
  /** what is no secret: the project or the number of the app */
  "label": string | null;
  "last4": string | null;
  "version": number;
}

export interface ProviderMoneyLine {
  /** the most this installation may ever order from it */
  "approved_microcredits": number | null;
  "budgets": SpendingBudget[];
  "ceilings_at": UtcTimestamp | null;
  "ceilings_by": string | null;
  "ceilings_version": number;
  "ever_microcredits": number | null;
  "health": "ok" | "look" | "problem" | "not_used";
  "health_notes": string[];
  "may_order": boolean;
  "name": string;
  "price_page": string;
  "price_state": "confirmed" | "within" | "waits" | "above" | "unknown" | "cost" | "none";
  "price_words": string;
  "prices": ProviderPrice[];
  "prices_not_confirmed": number;
  "prices_since": UtcTimestamp | null;
  "provider_id": string;
  "renews_at": UtcTimestamp | null;
  "stopped": boolean;
  "tolerance_percent": number | null;
  "unclear": ProviderUnclear[];
  "usage": ProviderUsage[];
  /** the balance of the account at the provider; never the same as the budget here */
  "wallet": ProviderWallet | null;
  "why_not": string[];
}

export interface ProviderMoneyOut {
  /** does work go on by itself when a changed price stays inside the approved maximums */
  "automatic": boolean;
  "now": UtcTimestamp;
  "providers": ProviderMoneyLine[];
  "source_note": string;
  "stopped": SpendingStopped | null;
}

export interface ProviderOption {
  "chosen": string | null;
  "in_use": string | null;
  "key": string;
  "options": string[];
}

export interface ProviderOptionsChoice {
  "avatar"?: string | null;
  "broll"?: string | null;
  "delivery"?: string | null;
  "mode"?: string | null;
  "motion"?: string | null;
  "narration"?: string | null;
  "pace"?: string | null;
  "pictures"?: string | null;
  "presenter"?: string | null;
  "presenter_engine"?: string | null;
  "quality"?: string | null;
  "script"?: string | null;
  "speech_model"?: string | null;
  "voice_en"?: string | null;
  "voice_hi"?: string | null;
}

export interface ProviderOptionsOut {
  "brand_id": string | null;
  "problem": string | null;
  "settings": ProviderOption[];
  "tenant_id": string;
  "updated_at": UtcTimestamp | null;
  "updated_by": string | null;
  "version": number;
}

export interface ProviderOptionsUpdate {
  "choice": ProviderOptionsChoice;
  "expected_version": number;
}

export interface ProviderPlan {
  "history": ProviderPlanRecord[];
  "orders_wait": boolean;
  "plan": string | null;
  "provider_id": string;
  /** the plan a test refers to */
  "record_id": string | null;
  /** changed: nobody tested the right yet */
  "state": "not_recorded" | "recorded" | "changed" | "tested" | "refused";
}

export interface ProviderPlanIn {
  /** true: the same plan, but its conditions changed */
  "other_conditions"?: boolean;
  "person_name": string;
  /** as the account names it */
  "plan": string;
  "proof": string;
  "provider_id": string;
}

export interface ProviderPlanRecord {
  "changed": boolean;
  "commercial_use": boolean | null;
  "kind": "plan" | "test";
  "orders_included": boolean | null;
  "person_name": string | null;
  "plan": string | null;
  "proof": string;
  "record_id": string;
  "recorded_at": string;
  "recorded_by": string;
  "source": "person" | "provider";
}

export interface ProviderPlanTestIn {
  /** the plan allows commercial use of the results */
  "commercial_use": boolean;
  /** the plan includes the models and functions we order */
  "orders_included": boolean;
  "person_name": string;
  "proof": string;
  "record_id": string;
}

export interface ProviderPrice {
  "before_microcredits": number | null;
  "microcredits": number;
  "model_id": string;
  "most_microcredits": number | null;
  "name": string;
  "version": string;
}

export interface ProviderPriceMost {
  "model_id": string;
  "most_microcredits": number;
  "name": string;
}

export interface ProviderPricesRemove {
  /** the code from ./dev.sh paid-starts code; not needed on a server */
  "code"?: string | null;
  /** CONTINUE or REMOVE */
  "confirmation": string;
  "full_name": string;
  "reason": string;
  "version": number;
}

export interface ProviderPricesSet {
  /** the code from ./dev.sh paid-starts code; not needed on a server */
  "code"?: string | null;
  /** the name of the provider; needed when a maximum is higher or new */
  "confirmation"?: string | null;
  /** needed when a maximum is higher or new */
  "full_name"?: string | null;
  "lines": ProviderPriceMost[];
  "reason": string;
  /** how far a price may be above the confirmed one, and a bill above what was reserved */
  "tolerance_percent": number;
  "version": number;
}

export interface ProviderRight {
  "asset_id": string;
  "export_allowed": boolean | null;
}

export interface ProviderRunway {
  "as_of": string | null;
  "balance": number | null;
  "days_left": number | null;
  "left": number | null;
  "level": "7d" | "3d" | "24h" | "used_up" | null;
  "orders_total": number;
  "per_day": number | null;
  "person_name": string | null;
  "proof": string | null;
  "provider_id": string;
  "reason": string;
  "source": "person" | "provider" | null;
  "spike": number | null;
  "state": "ok" | "warning" | "critical" | "unknown";
  "unit": "usd_micro" | "credits";
  "used_last_day": number;
  "used_since": number | null;
}

export interface ProviderSelectionCreate {
  /** one channel of the brand */
  "account_id"?: string | null;
  "automation_id"?: string | null;
  "brand_id"?: string | null;
  "content_type"?: string | null;
  "language"?: string | null;
  "max_seconds"?: number | null;
  "min_seconds"?: number | null;
  "name": string;
  "reason": string;
  "selection": ProviderChoice;
  "tenant_id"?: string | null;
}

export interface ProviderSelectionHistory {
  "items": ProviderSelectionVersion[];
  "rule_id": string;
}

export interface ProviderSelectionList {
  "capabilities": ProviderCapability[];
  "choices": Record<string, string[]>;
  "client_options": Record<string, string[]>;
  "items": ProviderSelectionOut[];
  "levels": ("platform" | "client" | "brand" | "rule" | "channel" | "automation")[];
}

export interface ProviderSelectionOut {
  "account_id"?: string | null;
  "automation_id": string | null;
  "brand_id": string | null;
  "content_type": string | null;
  "created_at": UtcTimestamp;
  "language": string | null;
  "level": "platform" | "client" | "brand" | "rule" | "channel" | "automation";
  "max_seconds": number | null;
  "min_seconds": number | null;
  "name": string;
  "reason": string;
  "rule_id": string;
  "selection": ProviderChoice;
  "status": "active" | "retired";
  "tenant_id": string | null;
  "updated_at": UtcTimestamp;
  "updated_by": string;
  "version": number;
}

export interface ProviderSelectionPreview {
  "avatar": string | null;
  "broll": string;
  "client_may": Record<string, string[]>;
  "decided_by": string[];
  "delivery": string;
  "mode": string;
  "motion": string;
  "narration": string;
  "note": string;
  "pace": string;
  "pictures": string;
  "presenter": string;
  "presenter_audio": string;
  "presenter_engine": string;
  "problem": string | null;
  "quality": string;
  "script": string;
  "speech_model": string | null;
  "text": string;
  "voices": Record<string, string>;
}

export interface ProviderSelectionRetire {
  "expected_version": number;
  "reason": string;
}

export interface ProviderSelectionUpdate {
  "expected_version": number;
  "name"?: string | null;
  "reason": string;
  "selection"?: ProviderChoice | null;
}

export interface ProviderSelectionVersion {
  "record": Record<string, unknown>;
  "recorded_at": UtcTimestamp;
  "version": number;
}

export interface ProviderTotal {
  "cost_microcredits": number | null;
  "provider": string;
  "requests": number;
}

export interface ProviderUnclear {
  "brand_name": string | null;
  "client_name": string | null;
  "operation": string;
  "request_id": string;
  "reserved_micro_usd": number | null;
  "sent_at": UtcTimestamp;
  "why": string;
}

export interface ProviderUsage {
  /** what the finished orders cost */
  "actual_microcredits": number;
  /** what was reserved for the finished orders: the most they could cost */
  "estimated_microcredits": number;
  "finished": number;
  /** orders that cost more than was reserved */
  "higher": number;
  "orders": number;
  "period_start": UtcTimestamp;
  "reserved_microcredits": number;
  "unclear_microcredits": number;
}

export interface ProviderUse {
  "model": string | null;
  "provider": string;
  "real": boolean;
}

export interface ProviderWallet {
  "as_of": UtcTimestamp | null;
  "balance": number | null;
  "days_left": number | null;
  "left": number | null;
  "reason": string;
  "source": string | null;
  "state": string;
  "unit": "usd_micro" | "credits";
}

export interface PublicPiece {
  "blocked": string | null;
  "content_id": string;
  "day": string;
  "language": string;
  "line": string;
  "link": string;
  "platform": string;
  "title": string;
}

export interface PublicationEventList {
  "items": PublicationEventView[];
}

export interface PublicationEventView {
  "actor_id": string;
  "code": string | null;
  "created_at": string;
  "detail": Record<string, unknown>;
  "event": string;
  "seq": number;
  "state": string | null;
}

export interface PublicationJobCreate {
  "account_id": string;
  "approval_id"?: string | null;
  "asset_sha256": string;
  "content": Record<string, unknown>;
  "content_version"?: number;
  "format": string;
  "not_before"?: UtcTimestamp | null;
}

export interface PublicationJobList {
  "items": PublicationJobView[];
}

export interface PublicationJobView {
  "account_id": string;
  "approval_id": string | null;
  "asset_sha256": string;
  "attempts": number;
  "automated": boolean;
  "billable_key": string;
  "brand_id": string;
  "content": Record<string, unknown>;
  /** the piece this job publishes; read with GET */
  "content_id"?: string | null;
  "content_version": number;
  "created_at": string;
  "created_by": string;
  "format": string;
  "idempotency_key": string;
  "job_id": string;
  "last_code": string | null;
  "live_enabled": false;
  "max_attempts": number;
  "next_attempt_at": string | null;
  "not_before": string | null;
  "platform": string;
  "platform_ref": string | null;
  "progress"?: JobProgress | null;
  "property_id": string | null;
  "receipt": Record<string, unknown> | null;
  "request_sha256": string;
  "state": "PENDING" | "DELIVERING" | "PUBLISHED" | "FAILED_RETRYABLE" | "FAILED_TERMINAL" | "RECONCILE_REQUIRED" | "DENIED" | "HELD" | "CANCELLED";
  "synthetic": boolean;
  "takeover_fence": number;
  "updated_at": string;
  "version": number;
}

export interface PublicationMoveBody {
  "not_before": UtcTimestamp;
}

export interface PublicationReasonBody {
  "reason": string;
}

export interface PublicationResolveBody {
  "platform_ref"?: string | null;
  "published": boolean;
  "reason": string;
}

export interface PublicationStartOutcome {
  "code": string | null;
  "history": (Record<string, unknown>)[];
  "platform_ref": string | null;
  "state": string | null;
}

export interface PublicationStartView {
  "dispatch": "queue" | "inprocess" | null;
  "job": PublicationJobView;
  "live_publishing_enabled"?: false;
  "outcome": PublicationStartOutcome | null;
  "reason": string | null;
  "status": "STARTED" | "COMPLETED" | "PENDING_WORKER" | "FAILED" | "HELD" | "ALREADY_PUBLISHED";
  "synthetic"?: true;
  "task_queue": string | null;
  "workflow_id": string | null;
}

export interface PublishAuthorizationView {
  "authorized": boolean;
  "reason": string | null;
}

export interface PublishEligibility {
  "approval_effect": "NONE";
  "eligible": boolean;
  "reasons": string[];
  "status": "BLOCKED" | "NEEDS_HUMAN_APPROVAL";
}

export interface PublishedItem {
  "account_id": string;
  "approval_id": string | null;
  "asset_sha256": string;
  "brand_id": string;
  "format": string;
  "job_id": string;
  "media_status": MediaStatus;
  "platform": string;
  "platform_ref": string;
  "progress": JobProgress;
  "published_at": string | null;
  "tenant_id": string;
}

export interface PublishedList {
  "explanation": string;
  "items": PublishedItem[];
  "limit": number;
  "live_publishing": "OFF";
  "not_publications": NotPublications;
  "offset": number;
  "rule": string;
  "total": number;
}

export interface PublishingCapabilityList {
  "disabled_platforms": string[];
  "items": PublishingCapabilityView[];
  "live_publishing_enabled"?: false;
}

export interface PublishingCapabilityView {
  "adapter": string;
  "analytics": boolean;
  "delivery_queue": "core" | "media" | "publisher";
  "formats": string[];
  "max_attempts": number;
  "native_scheduling": boolean;
  "oauth": boolean;
  "platform": string;
  "receipt_lookup": boolean;
  "reconcile_by_lookup": boolean;
  "resumable_upload": boolean;
  "sources": string[];
  "synthetic": boolean;
  "thumbnails": boolean;
  "transport": string;
}

export interface PurposeCandidateOut {
  "deprecated": boolean;
  "docs_read_usd_per_1m": Record<string, unknown> | null;
  "model_id": string;
  "notes": string | null;
  "read_at": string | null;
  "replacement": string | null;
  "shutdown_date": string | null;
  "source_url": string | null;
  "status": string;
}

export interface PurposeRouteOut {
  "candidates": PurposeCandidateOut[];
  "complexity": string;
  "model_id": string | null;
  "operation": string;
  "purpose": string;
  "status": "OWNER_VERIFIED" | "PENDING_OWNER" | "NOT_CONFIGURED";
  "verified_at": string | null;
  "warnings": string[];
}

export interface QualifiedVisits {
  "definition": string;
  "how": "reported" | "by_hand" | "practice";
  "visits": number;
}

export interface QualityCheck {
  "detail"?: string;
  "name": string;
  "passed": boolean;
}

export interface QualityRatingIn {
  "brand_id": string;
  "content_id": string;
  "note"?: string | null;
  "piece_sha256": string;
  "promise_kept": boolean;
  "scores": Record<string, number>;
  "use_it": boolean;
}

export interface QuarantineDecisionIn {
  "cleaned_content"?: string | null;
  "decision": "confirm" | "release";
  "reason"?: string | null;
}

export interface QuarantineDecisionOut {
  "decision": string;
  "item_id": string;
  "next"?: string | null;
  "released_item_id"?: string | null;
}

export interface QuarantineItem {
  "collected_at"?: string | null;
  "content": string;
  "created_by": string;
  "external_ref"?: string | null;
  "item_id": string;
  "node_id"?: string | null;
  "node_path"?: string | null;
  "quarantine_reason"?: string | null;
  "source_label": string;
  "synthetic": boolean;
  "title": string;
}

export interface QuarantineList {
  "items": QuarantineItem[];
  "label": string;
  "level": string;
  "rule": string;
  "tenant_id": string;
}

export interface QueryRow {
  "avg_position"?: number | null;
  "clicks"?: number | null;
  "definition": string;
  "impressions"?: number | null;
  "page"?: string | null;
  "query": string;
  "source": "search_console_export" | "owned_site_audit_export" | "manual" | "synthetic";
}

export interface QuestionCan {
  "decide": boolean;
  "take_back": boolean;
}

export interface QuestionEndIn {
  "outcome": "first" | "second" | "both" | "withdrawn";
  "reason": string;
  "tenant_id"?: string | null;
}

export interface QuestionIn {
  "evidence": string;
  "first": string;
  "question": string;
  "second": string;
  "tenant_id"?: string | null;
}

export interface QueueItem {
  "attempt": number;
  "automation_id": string;
  "brand_id": string;
  "created_at": string;
  "name": string;
  /** it counts as running, but nothing has moved in it since then */
  "no_progress_since": string | null;
  "priority": number;
  "priority_name": string;
  "run_id": string;
  "started_at": string | null;
  "status": "running" | "queued";
  "tenant_id": string;
  "trigger": string;
  "why": string | null;
  "why_text": string | null;
}

export interface QueueView {
  "items": QueueItem[];
  "limits": Record<string, number> | null;
  "running": number;
  "waiting": number;
}

export interface QueuedTopic {
  /** who asked the program for suggestions */
  "asked_by"?: string | null;
  /** only this automation takes it; none: any that uses the queue */
  "automation_id"?: string | null;
  "automation_name"?: string | null;
  "content_id"?: string | null;
  "decided_at"?: string | null;
  "decided_by"?: string | null;
  "decision_note"?: string | null;
  "language": string;
  "may_decide": boolean;
  "may_order": boolean;
  "may_put_back": boolean;
  "may_withdraw": boolean;
  /** the kind of piece; none: any kind */
  "pipeline"?: string | null;
  "priority": number;
  "property_id"?: string | null;
  "proposed_at": string;
  "proposed_by": string;
  "reason"?: string | null;
  "refs": TopicReference[];
  /** the automation whose run took it */
  "run_automation_id"?: string | null;
  "run_id"?: string | null;
  "run_reason"?: string | null;
  "run_status"?: string | null;
  "source": "person" | "list" | "knowledge" | "intelligence" | "calendar";
  "source_label": string;
  "state": "proposed" | "approved" | "scheduled" | "used" | "rejected" | "withdrawn" | "expired";
  "state_note"?: string | null;
  "subject": string;
  "taken_at"?: string | null;
  "topic_id": string;
  "tries": number;
  "use_by"?: string | null;
  "used_at"?: string | null;
  "why_not"?: string | null;
  "why_not_text"?: string | null;
}

export interface RateCard {
  "created_at": string;
  "currency": string;
  "effective_from": string;
  "example": boolean;
  /** whether the rate has payment fees in it; null: nobody said */
  "fees": "NOT_INCLUDED" | "INCLUDED" | "NOT_KNOWN" | null;
  "in_force": boolean;
  "meter": string;
  "provider_id": string;
  "rate_card_id": string;
  "rate_per_unit": string | null;
  "recorded_by": string;
  "second": Second;
  "source_ref": string | null;
  /** whether the rate has taxes in it; null: nobody said */
  "taxes": "NOT_INCLUDED" | "INCLUDED" | "NOT_KNOWN" | null;
  "unit": string;
  "version": number;
}

export interface RateFile {
  "mime_type": string | null;
  "sha256": string;
}

export interface RateIn {
  "currency": "USD" | "INR";
  "effective_from": UtcTimestamp;
  "example": boolean;
  "expected_version": number;
  "fees"?: "NOT_INCLUDED" | "INCLUDED" | "NOT_KNOWN";
  "meter": string;
  "provider_id": string;
  "rate_per_unit": number | string;
  "source_ref": string;
  "taxes"?: "NOT_INCLUDED" | "INCLUDED" | "NOT_KNOWN";
  "unit": string;
}

export interface Rates {
  "cards": RateCard[];
  "fx": FxRate[];
  "meters": Meter[];
}

export interface RatingGroup {
  "answers": number;
  "format_key": string;
  "language": string;
  "machine_held_people_accepted": number;
  "machine_passed_people_refused": number;
  "people": number;
  "platform": string;
  "promise_broken": number;
  "proposed_pass_mark": number | null;
  "questions": Record<string, number>;
  "weakest": string;
  "would_publish": number;
}

export interface RatingIn {
  "answers": Record<string, number>;
  "brand_id"?: string | null;
  "note"?: string;
  "promise": "kept" | "partly" | "broken" | "none";
  "publish": boolean;
  "report_id": string;
}

export interface RatingNext {
  "left": number;
  "may_rate": boolean;
  "piece": RatingPiece | null;
  "questions": Record<string, string>;
}

export interface RatingNote {
  "at": UtcTimestamp;
  "headline": string;
  "note": string;
  "publish": boolean;
  "report_id": string;
}

export interface RatingPiece {
  "assets": (Record<string, unknown>)[];
  "format_key": string;
  "headline": string;
  "language": string;
  "platform": string;
  "report_id": string;
  "synthetic": boolean;
}

export interface RatingResult {
  /** empty: fewer than two people have rated it */
  "agreement": Agreement | null;
  "content_id": string;
  "content_type": string;
  "means": Record<string, number | null>;
  "notes": string[];
  "practice": boolean;
  "promise_kept": number | null;
  "raters": number;
  "title": string;
  "use_it": number | null;
}

export interface RatingStored {
  "effect"?: "NONE";
  "stored"?: true;
}

export interface RatingSummary {
  "answers": number;
  "enough": number;
  "groups": RatingGroup[];
  "notes": RatingNote[];
  "questions": Record<string, string>;
  "synthetic"?: boolean;
}

export interface RawEvidenceView {
  "collection_id": string;
  "collector": string;
  "content_type": string;
  "expires_at": UtcTimestamp | null;
  "external_ref": string | null;
  "payload": string;
  "payload_sha256": string;
  "raw_evidence_id": string;
  "received_at": UtcTimestamp;
  "source_id": string;
  "synthetic": boolean;
}

export interface ReachFigure {
  "before": number | null;
  "reason": string;
  "value": number | null;
}

export interface ReadinessCheck {
  "check_id": string;
  "reason": string;
  "status": string;
}

export interface ReadinessItem {
  "id": string;
  "ref": string | null;
  "state": "there" | "missing" | "problem";
  "text": string;
  "title": string;
}

export interface ReadinessReport {
  /** nothing is missing. It is no decision */
  "complete": boolean;
  "created_at": UtcTimestamp;
  "for_person": string;
  "for_this_build": boolean;
  "gate": "T19" | "T47";
  "items": ReadinessItem[];
  "manifest_sha256": string | null;
  "missing": string[];
  "report_id": string;
  "report_sha256": string;
}

export interface ReasonIn {
  "reason": string;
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

export interface Receiver {
  "after_minutes": number | null;
  "enabled": boolean;
  "kind": "telegram" | "webhook";
  "last_delivery": ReceiverDelivery | null;
  "min_severity": "warning" | "critical";
  "name": string;
  "receiver_id": string;
  "secret_name": string;
  "step": 1 | 2;
  "target_name": string | null;
  "updated_at": string;
  "updated_by": string;
  "version": number;
}

export interface ReceiverChangeIn {
  "after_minutes"?: number | null;
  "enabled": boolean;
  "min_severity": "warning" | "critical";
  "version": number;
}

export interface ReceiverDelivery {
  "at"?: string | null;
  "code": string;
  "receipt": string | null;
  "result": "delivered" | "failed" | "not_sent";
  "stand_in": boolean;
}

export interface ReceiverIn {
  /** step 2: so long after the first notice */
  "after_minutes"?: number | null;
  "kind": "telegram" | "webhook";
  "min_severity"?: "warning" | "critical";
  "name": string;
  /** the name of the setting with the key or the address, never its value */
  "secret_name": string;
  /** 1: at once. 2: another person, only when nobody has seen the alert in time */
  "step"?: 1 | 2;
  /** Telegram: the name of the setting with the chat */
  "target_name"?: string | null;
}

export interface ReceiverList {
  "delivery_enabled": boolean;
  "items": Receiver[];
}

export interface RecommendedPresenter {
  "avatar_3": boolean;
  "avatar_id": string;
  "business_evidence": string[];
  "indian_evidence": string[];
  "name": string;
}

export interface ReconcileItem {
  "action": string;
  "error"?: string | null;
  "orphan"?: boolean;
  "source_id": string;
  "state": string;
}

export interface ReconcileOut {
  "absent": number;
  "created": number;
  "deleted": number;
  "errors": (Record<string, unknown>)[];
  "items": (Record<string, unknown>)[];
  "tenant_id": string;
  "updated": number;
}

export interface ReconcileReport {
  "absent": number;
  "created": number;
  "deleted": number;
  "errors": number;
  "items": ReconcileItem[];
  "sync_enabled": boolean;
  "updated": number;
}

export interface RecordDecision {
  "adviser_confirmation": string | null;
  "adviser_name": string | null;
  /** as stated; nobody here checked it */
  "adviser_qualification": string | null;
  "decided_at": UtcTimestamp;
  "event": "authorized" | "withdrawn";
  "person_name": string;
  "reason": string | null;
  "valid_until": UtcTimestamp | null;
}

export interface RecordWithdraw {
  "full_name": string;
  "kind": "jurisdiction" | "market_data" | "asset_class" | "licence";
  "reason": string;
  "record_id": string;
  "tenant_id"?: string | null;
}

export interface RecordedCheck {
  "state": "GOOD" | "PROBLEM" | "URGENT" | "UNKNOWN";
  "step": 1 | 2 | 3;
  "text": string;
  "what": string;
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
  "may_continue_now"?: boolean;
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

export interface ReferenceArchiveIn {
  "brand_id"?: string | null;
}

export interface ReferenceCandidate {
  "candidate_id": string;
  "in_approved_catalog"?: boolean;
  "kind": "editorial" | "resource_page" | "paid_link" | "link_exchange" | "link_scheme" | "fake_review" | "mass_outreach" | "traffic_purchase";
  "target": string;
}

export interface ReferenceEvent {
  "actor": string;
  "at": UtcTimestamp;
  "event": string;
}

export interface ReferenceGuide {
  "accent"?: string;
  "density"?: "" | "low" | "medium" | "high";
  "families"?: string[];
  "light"?: "" | "dark" | "light";
  "notes"?: string[];
  "pace"?: "" | "fast" | "medium" | "slow";
  "primary"?: string;
  "refs"?: string[];
}

export interface ReferenceIn {
  "accent_colour"?: string | null;
  "asset_sha256"?: string | null;
  "brand_id"?: string | null;
  "expires_on"?: string | null;
  "kind": "logo" | "palette" | "typography" | "guideline" | "social_post" | "carousel" | "infographic" | "thumbnail" | "video" | "presenter" | "example";
  "primary_colour"?: string | null;
  "rights": "own" | "licensed" | "permission" | "public_example";
  "rights_note"?: string;
  "title": string;
}

export interface ReferenceOut {
  "accent_colour": string | null;
  "archived": boolean;
  "asset_sha256": string | null;
  "brand_id": string;
  "characteristics": Characteristic[];
  "created_at": UtcTimestamp;
  "created_by": string;
  "decided_at": UtcTimestamp | null;
  "decided_by": string | null;
  "expires_on": string | null;
  "guides": boolean;
  "guides_not_because": string;
  "history"?: ReferenceEvent[];
  "kind": string;
  "measured": Record<string, unknown>;
  "mime_type": string | null;
  "primary_colour": string | null;
  "reference_id": string;
  "rights": string;
  "rights_note": string;
  "title": string;
  "used_in_briefs": number;
  "variant": string;
  "verdict": string;
  "verdict_reason": string | null;
}

export interface ReferencesOut {
  "analyzer": string;
  "guides": GuideOut[];
  "items": ReferenceOut[];
  "may_add": boolean;
  "may_decide": boolean;
  /** false: this person may add a reference, but storing a file needs the editor or publisher role */
  "may_upload": boolean;
  "note"?: string;
  /** who may store the file of a reference */
  "storing": Deciding;
  "synthetic"?: boolean;
  "vocabulary": Record<string, string[]>;
}

export interface RefusedRequest {
  "actor_id": string;
  /** empty: the request named no client that exists */
  "aimed_client": string;
  "code": string;
  "first_at": string;
  "last_at": string;
  "most_in_a_quarter": number;
  /** the client this person belongs to */
  "person_tenant": string;
  "refused": number;
  /** the pattern of the address, without any id */
  "route": string;
  /** outside: data of others; power: a right this person does not have */
  "sort": "outside" | "power";
}

export interface RefusedRequestList {
  "hours": number;
  "items": RefusedRequest[];
  "warn_from": number;
}

export interface RegistryEntryCreate {
  "action"?: "RECORD" | "REVOKE";
  "brand_id"?: string | null;
  "note"?: string | null;
  "subject_key": string;
  "value"?: Record<string, unknown>;
}

export interface RegistryEntryList {
  "items": RegistryEntryView[];
  "next_cursor"?: string | null;
}

export interface RegistryEntryView {
  "action": "RECORD" | "REVOKE";
  "author_id": string;
  "author_role": string;
  "created_at": string;
  "current"?: boolean | null;
  "entry_id": string;
  "entry_sha256": string;
  /** may this signed-in person approve (confirm, activate) this record now */
  "may_decide"?: boolean;
  "note"?: string | null;
  "published"?: false;
  "registry": "consent" | "destination" | "link_rule" | "callback_source" | "journey" | "metric" | "visit_rule" | "made_public" | "next_step" | "discovery" | "audience" | "origin" | "platform_rules" | "playlist" | "page_look";
  "review"?: RegistryReviewView | null;
  "status": "ACTIVE" | "PENDING_REVIEW" | "REJECTED" | "REVOCATION" | "SUPERSEDED" | "SYNTHETIC_NOT_COUNTED";
  "subject_key": string;
  "synthetic": boolean;
  "used_by"?: RegistryUses | null;
  "value": Record<string, unknown>;
  /** why not: nothing waits for a decision (NOT_OPEN), another role decides (ROLE), it is this person's own work, also under another account (OWN_WORK), this person started the check that proposed it (STARTED_REPAIR), the account is not connected (NOT_CONNECTED), its test did not pass (NOT_READY), it does not belong to the property this person is limited to (OTHER_PROPERTY) */
  "why_not"?: "NOT_OPEN" | "ROLE" | "OWN_WORK" | "STARTED_REPAIR" | "NOT_CONNECTED" | "NOT_READY" | "OTHER_PROPERTY" | null;
}

export interface RegistryReviewCreate {
  "brand_id"?: string | null;
  "decision": "approve" | "reject";
  "note"?: string | null;
}

export interface RegistryReviewView {
  "decision": "APPROVED" | "REJECTED";
  "reviewed_at": string;
  "reviewer_id": string;
}

export interface RegistryUses {
  "journeys": number;
  "published": number;
  "sources": number;
  "waiting": number;
}

export interface RejectedAgent {
  "capability_id": string | null;
  "reason": string | null;
  "role_id": string | null;
}

export interface RejectedRoute {
  "capability_id": string | null;
  "reason": string | null;
  "role_id": string | null;
}

export interface RelatedChoice {
  "content_id": string;
  "format_label": string;
  "title": string;
}

export interface RelatedLink {
  "label": string;
  "link": string | null;
  "to": string | null;
}

export interface RelatedPiece {
  "content_id": string;
  "format_label": string;
  "link": string | null;
  "public": boolean;
  "title": string;
}

export interface RelatedView {
  "can_change": boolean;
  "choices": RelatedChoice[];
  "content_id": string;
  "link": RelatedLink;
  "relations": Relation[];
  "why_not": string | null;
}

export interface Relation {
  "decided_by": string | null;
  "direction": "to" | "from";
  "kind": "long_version" | "article" | "post" | "next_part" | "background";
  "kind_label": string;
  "piece": RelatedPiece;
  "reason": string;
  "relation_id": string;
  "source": "planner" | "person";
  "state": "proposed" | "accepted";
}

export interface RelationDecisionIn {
  "accept": boolean;
}

export interface RelationIn {
  "kind": "long_version" | "article" | "post" | "next_part" | "background";
  "reason": string;
  "to_content": string;
}

export interface ReleaseAgentLook {
  "at": UtcTimestamp | null;
  "checks": AiReviewCheck[];
  "evidence": string[];
  "findings": string;
  "found": AiReviewFinding[];
  "result": "pass" | "hold" | "block" | "no_answer" | "missing";
  "role": "reviewer" | "verifier" | "security";
  "role_id": string;
  /** made by a stand-in model: no real look */
  "simulated": boolean;
  "title": string;
  "uncertainty": string;
  "until": UtcTimestamp | null;
}

export interface ReleaseAuthorizationIn {
  "accept": boolean;
  /** null: until somebody ends it */
  "days"?: number | null;
  "first_production": boolean;
  "from_minute": number;
  "kinds": string[];
  "per_week": number;
  "timezone": string;
  /** the same as from_minute: the whole day */
  "to_minute": number;
  "trial_minutes": number;
  /** 1 is Monday, 7 is Sunday */
  "weekdays": number[];
}

export interface ReleaseAuthorizationOut {
  "at": UtcTimestamp;
  "expires_at": UtcTimestamp | null;
  "first_production": boolean;
  "from_minute": number;
  "human_name": string;
  "kinds": string[];
  "per_week": number;
  "seq": number;
  "timezone": string;
  "to_minute": number;
  "trial_minutes": number;
  "weekdays": number[];
}

export interface ReleaseCandidateOut {
  "at": UtcTimestamp;
  "candidate_id": string;
  "commit": string;
  "conditions": ReleaseCondition[];
  "events": ReleaseStep[];
  "from_commit": string;
  "images": Record<string, string>;
  "kinds": ReleaseKindFound[];
  "may_check": boolean;
  "may_install": boolean;
  "may_refuse": boolean;
  "origin": string;
  "package_sha256": string;
  "state": "ready" | "waiting" | "held" | "older" | "running" | "installed" | "stopped" | "went_back" | "needs_person" | "settled";
  "valid_until": UtcTimestamp;
}

export interface ReleaseCenterOut {
  /** parts 1 and 2 of the amendment are accepted */
  "accepted": boolean;
  "always_person": string[];
  "checked_statement": string;
  "environment": string | null;
  "kinds": ReleaseKind[];
  "may_end": boolean;
  "may_grant": boolean;
  "may_reopen": boolean;
  "may_stop": boolean;
  "needs_people": string;
  "order_statement": string;
  "policy": ReleaseAuthorizationOut | null;
  "releases": ReleaseCandidateOut[];
  "runs": ReleaseRunOut[];
  /** false on a development computer: nothing is installed by itself there */
  "server": boolean;
  "state": "people" | "off" | "on";
  "statement": string;
  "stopped": ReleaseStopped | null;
  "why": string[];
}

export interface ReleaseCondition {
  "group": "origin" | "checks" | "reviews" | "permission";
  "id": string;
  "state": "ok" | "missing" | "failed" | "waiting" | "person";
  "text": string;
  "title": string;
}

export interface ReleaseDecision {
  "actor_id": string;
  "created_at": string;
  "evidence_ref": string | null;
  "evidence_sha256": string | null;
  "kind": string;
  "reason": string;
}

export interface ReleaseDecisionIn {
  "accept": boolean;
  "decision": "go" | "checked" | "refused";
  "reason"?: string | null;
}

export interface ReleaseEvent {
  "actor": string;
  "at": string;
  "detail": Record<string, unknown>;
  "event": string;
}

export interface ReleaseFinishIn {
  "reason": string;
  "result": "passed" | "rolled_back" | "withdrawn";
}

export interface ReleaseGateDecision {
  "decided_at": string;
  "decided_by": string;
  "decision": "GO" | "HOLD";
  "evidence_name": string;
  "evidence_sha256": string;
  /** false: made for another build, it does not count here */
  "for_this_build": boolean;
  "gate": "T19" | "T47";
  "intent": string;
}

export interface ReleaseGateDecisionIn {
  "decision": "GO" | "HOLD";
  /** where the evidence is kept */
  "evidence_name": string;
  "evidence_sha256": string;
  "gate": "T19" | "T47";
  /** what was checked and what follows */
  "intent": string;
}

export interface ReleaseIn {
  "expected_fence": number;
}

export interface ReleaseKind {
  "id": string;
  "sensitive": boolean;
  "title": string;
}

export interface ReleaseKindFound {
  "files": string[];
  "id": string;
  "sensitive": boolean;
  "title": string;
}

export interface ReleaseLooks {
  "at": UtcTimestamp;
  "change_id": string;
  "commit": string;
  "files": number;
  "kinds": string[];
  "reviews": ReleaseAgentLook[];
}

export interface ReleaseLooksList {
  "items": ReleaseLooks[];
}

export interface ReleaseMissing {
  "code": string;
  "href"?: string | null;
  "text": string;
}

export interface ReleaseNumber {
  "part": "server" | "manifest" | "specification" | "open_work";
  "release": string | null;
  "text": string;
}

export interface ReleaseObservationIn {
  /** where it can be seen: address, report, receipt */
  "evidence": string;
  "what": string;
}

export interface ReleasePlaceBody {
  "asset_sha256": string;
  "content_sha256": string;
  "reason"?: string;
}

export interface ReleaseReadinessOut {
  "name": string;
  "note": string;
  "release_id": string;
  "reports": ReadinessReport[];
}

export interface ReleaseReason {
  "code": string;
  "message": string;
}

export interface ReleaseReasonBody {
  "reason": string;
}

export interface ReleaseReceiptBody {
  "asset_sha256": string;
  "note"?: string;
  /** when the person saw the post; none: now */
  "observed_at"?: UtcTimestamp | null;
  "placement_url": string;
  "visibility"?: "private" | "unlisted" | "public" | null;
}

export interface ReleaseRecord {
  "builder": string;
  "created_at": string;
  "created_by": string;
  "decisions": ReleaseGateDecision[];
  "ended_at": string | null;
  "events": ReleaseEvent[];
  "expires_at": string;
  "human": string;
  "manifest_sha256": string | null;
  /** what still stands between this release and its trial */
  "missing": ReleaseMissing[];
  "name": string;
  "platform": string;
  "qa": string;
  "release_id": string;
  "scope_brand": string;
  "scope_property": string;
  "scope_tenant": string;
  "started_at": string | null;
  "state": "open" | "canary" | "passed" | "rolled_back" | "withdrawn";
}

export interface ReleaseRecordIn {
  /** sign-in name of who built it */
  "builder"?: string | null;
  "expires_at": UtcTimestamp;
  /** sign-in name of the independent person */
  "human"?: string | null;
  "name": string;
  "platform": "youtube" | "whatsapp" | "facebook" | "instagram" | "linkedin" | "x" | "telegram";
  /** sign-in name of who checks it on the test server */
  "qa"?: string | null;
  "scope_brand": string;
  "scope_property": string;
  "scope_tenant": string;
}

export interface ReleaseRecordList {
  "items": ReleaseRecord[];
  "me": string;
}

export interface ReleaseRequestBody {
  /** by hand, the first time: the link of the channel. Later the last one counts */
  "channel_url"?: string;
  "reason": string;
  "way"?: "by_hand" | "application";
}

export interface ReleaseReviewMoney {
  /** why nothing at all may be ordered on this installation */
  "closed_because": string | null;
  "code_needed": boolean;
  "command": string | null;
  "month_microcredits": number | null;
  "most_microcredits": number;
  "person_name": string | null;
  /** the agents may ask a real model now */
  "ready": boolean;
  "release_microcredits": number | null;
  "since": UtcTimestamp | null;
  /** waits: used up in this month, or the prices changed */
  "state": "allowed" | "missing" | "ended" | "waits";
  "used_microcredits": number;
}

export interface ReleaseReviewMoneyEnd {
  "reason": string;
}

export interface ReleaseReviewMoneyIn {
  "code"?: string | null;
  "full_name": string;
  "month_microcredits": number;
  "reason": string;
  "release_microcredits": number;
}

export interface ReleaseRunOut {
  "allowed_by": string;
  "at": UtcTimestamp;
  "commit": string;
  "events": ReleaseStep[];
  "first_production": boolean;
  "from_commit": string;
  /** a person ordered exactly this one; false: the standing authorization */
  "ordered": boolean;
  /** false: the proof came from the authority of a rehearsal */
  "real": boolean;
  "run_id": string;
  "state": "running" | "installed" | "stopped" | "went_back" | "needs_person" | "settled";
  "trust": string;
}

export interface ReleaseSignBody {
  "asset_sha256": string;
  "content_sha256": string;
  "evidence_ref"?: string | null;
  "evidence_sha256"?: string | null;
  "reason": string;
}

export interface ReleaseState {
  "key_id": string | null;
  "manifest": Record<string, unknown> | null;
  "numbers": ReleaseNumber[];
  "one_number": boolean | null;
  "release": string;
  "signed_at": UtcTimestamp | null;
  "state": "NO_MANIFEST" | "UNSIGNED" | "VALID" | "INVALID" | "CHANGED" | "UNKNOWN_KEY" | "REVOKED_KEY";
  "text": string;
}

export interface ReleaseStatus {
  "alike": Alike | null;
  "open": boolean;
  "reasons": ReleaseReason[];
  "release": ReleaseView | null;
  "roles": Record<string, string>;
  "upload"?: UploadStand | null;
}

export interface ReleaseStep {
  "at": UtcTimestamp;
  "detail": string;
  "text": string;
}

export interface ReleaseStopped {
  "at": UtcTimestamp;
  "by": string;
  "reason": string;
}

export interface ReleaseView {
  "account_id": string;
  "approval_id": string;
  "asset_sha256": string;
  /** the standing permission a hand-over rests on */
  "authorization_id"?: string | null;
  "brand_id": string;
  "channel_url": string;
  "content_sha256": string;
  "created_at": string;
  "decisions": ReleaseDecision[];
  "environment": string;
  "expires_at": string;
  "go_by": string | null;
  "job_id": string;
  "outcome": "PUBLISHED" | "NOT_PLACED" | null;
  "placed_by": string | null;
  "placement_url": string | null;
  "planned_at"?: string | null;
  "platform": "whatsapp" | "youtube" | "telegram" | "facebook";
  "release_id": string;
  "requested_by": string;
  "reviewed_by": string | null;
  "state": "REQUESTED" | "REVIEWED" | "GO" | "PLACED" | "CLOSED" | "REVOKED" | "EXPIRED";
  "updated_at": string;
  "visibility"?: "private" | "unlisted" | "public" | null;
  "way"?: "by_hand" | "application";
}

export interface RenderBody {
  "brand_id"?: string | null;
  "request": Record<string, unknown>;
}

export interface RenderBundle {
  "approval_effect"?: "NONE";
  "assets"?: RenderedAsset[];
  "capability_runs"?: CapabilityRun[];
  "checks"?: Record<string, unknown>;
  "kind": "static_creative" | "w10_design" | "thumbnail" | "short_video" | "long_video" | "carousel" | "voiceover";
  "profile_id"?: string | null;
  "profile_status"?: "PROPOSED" | "SANDBOX_CONFIG" | "NONE";
  "provider_tasks"?: (Record<string, unknown>)[];
  "publish"?: "BLOCKED";
  "reason": string;
  "status": "RENDERED" | "RENDERED_WITH_ISSUES" | "RENDERER_UNAVAILABLE" | "FAILED" | "INPUT_INVALID";
  "synthetic"?: boolean;
  "workflow_id": string | null;
}

export interface RenderCarouselBody {
  "brand_id"?: string | null;
  "design": DesignOutput;
  "height"?: number | null;
  "profile_key"?: "whatsapp:carousel" | "youtube:carousel";
  "slide_ms"?: number;
  "slideshow"?: boolean;
  "width"?: number | null;
}

export interface RenderStaticBody {
  "body"?: string;
  "brand_id"?: string | null;
  "footer"?: string;
  "headline": string;
  "image_format"?: "png" | "jpeg";
  "profile_key"?: "whatsapp:static_post" | "whatsapp:carousel" | "youtube:static_post" | "youtube:carousel";
  "workflow_id"?: "W10" | "W12";
}

export interface RenderThumbnailBody {
  "brand_id"?: string | null;
  "cover"?: CoverOutput | null;
  "headline"?: string | null;
  "image_format"?: "png" | "jpeg";
  "variant": "16:9" | "9:16";
  "workflow_id"?: "W08" | "W09" | "W10";
}

export interface RenderVideoBody {
  "brand_id"?: string | null;
  "burn_in"?: boolean;
  "captions"?: CaptionOutput | null;
  "format": "short_video" | "long_video";
  "fps"?: number | null;
  "height"?: number | null;
  "max_duration_ms"?: number | null;
  "storyboard": StoryboardOutput;
  "target_locales"?: string[];
  "translations"?: Translation[];
  "width"?: number | null;
}

export interface RenderW06Body {
  "body"?: string;
  "brand_id"?: string | null;
  "footer"?: string;
  "headline": string;
  "image_format"?: "png" | "jpeg";
}

export interface RenderW10Body {
  "brand_id"?: string | null;
  "design": DesignOutput;
  "profile_key"?: "whatsapp:static_post" | "whatsapp:carousel" | "youtube:static_post" | "youtube:carousel";
}

export interface RenderedAsset {
  "asset_sha256": string;
  "audio_codec"?: string | null;
  "byte_size": number;
  "download_path": string;
  "duration_ms"?: number | null;
  "fps"?: number | null;
  "height"?: number | null;
  "label": string;
  "mime_type": string;
  "pix_fmt"?: string | null;
  "provenance": Record<string, unknown>;
  "publish_status": "BLOCKED";
  "rights": Record<string, unknown>;
  "role": string;
  "synthetic": boolean;
  "video_codec"?: string | null;
  "width"?: number | null;
}

export interface RendererCapabilitiesResponse {
  "capabilities": FFmpegCapabilities;
  "env": Record<string, string>;
  "owner_decision"?: "PENDING_OWNER";
  "production_image_ffmpeg"?: "NOT_INCLUDED";
}

export interface RendererStatusResponse {
  "ffmpeg_available": boolean;
  "ffmpeg_license": string;
  "font_license": string;
  "image_renderer": "pillow";
  "layout_brand_approved": false;
  "layout_id": string;
  "real_generation": "DISABLED_REAL_MOCK_ONLY";
  "synthetic": true;
  "video_renderer": "ffmpeg" | "RENDERER_UNAVAILABLE";
}

export interface Renewal {
  "asset_id": string;
  "auto_renew": string;
  "blocks_key": string | null;
  "blocks_level": string | null;
  "blocks_now": boolean;
  "brand_id": string | null;
  "created_at": string;
  "created_by": string;
  "days_left": number | null;
  "end_known": "date" | "no_end" | "unknown";
  "ends_on": string | null;
  "kind": "host" | "domain" | "certificate" | "dns_cdn" | "provider_subscription" | "credential" | "sign_in_grant" | "storage" | "backup" | "notification" | "other";
  "name": string;
  "owner_name": string;
  "payment": string;
  "proof": string;
  "proof_on": string;
  "retired_at": string | null;
  "secret_name": string | null;
  "status": "ok" | "no_end" | "unknown" | "ends_soon" | "ran_out" | "payment_failing" | "retired";
  "tenant_id": string;
  "updated_at": string;
  "vendor": string | null;
  "version": number;
}

export interface RenewalChangeIn {
  "auto_renew": "yes" | "no" | "unknown";
  "blocks_key"?: string | null;
  "blocks_level"?: "global" | "tenant" | "brand" | "platform" | "provider" | "destination" | null;
  "owner_name": string;
  "payment": "ok" | "failing" | "not_needed" | "unknown";
  "secret_name"?: string | null;
  "vendor"?: string | null;
  "version": number;
}

export interface RenewalDetail {
  "asset_id": string;
  "auto_renew": string;
  "blocks_key": string | null;
  "blocks_level": string | null;
  "blocks_now": boolean;
  "brand_id": string | null;
  "created_at": string;
  "created_by": string;
  "days_left": number | null;
  "end_known": "date" | "no_end" | "unknown";
  "ends_on": string | null;
  "events": GuardianAlertEvent[];
  "kind": "host" | "domain" | "certificate" | "dns_cdn" | "provider_subscription" | "credential" | "sign_in_grant" | "storage" | "backup" | "notification" | "other";
  "name": string;
  "owner_name": string;
  "payment": string;
  "proof": string;
  "proof_on": string;
  "retired_at": string | null;
  "secret_name": string | null;
  "status": "ok" | "no_end" | "unknown" | "ends_soon" | "ran_out" | "payment_failing" | "retired";
  "tenant_id": string;
  "updated_at": string;
  "vendor": string | null;
  "version": number;
}

export interface RenewalIn {
  "auto_renew"?: "yes" | "no" | "unknown";
  "blocks_key"?: string | null;
  "blocks_level"?: "global" | "tenant" | "brand" | "platform" | "provider" | "destination" | null;
  "brand_id"?: string | null;
  "end_known": "date" | "no_end" | "unknown";
  /** the last day it works */
  "ends_on"?: string | null;
  "kind": "host" | "domain" | "certificate" | "dns_cdn" | "provider_subscription" | "credential" | "sign_in_grant" | "storage" | "backup" | "notification" | "other";
  "name": string;
  /** the person who takes care of it */
  "owner_name": string;
  "payment"?: "ok" | "failing" | "not_needed" | "unknown";
  /** where the date was read: contract, invoice, page of the vendor */
  "proof": string;
  "proof_on": string;
  /** the name of the setting, never the key itself */
  "secret_name"?: string | null;
  "vendor"?: string | null;
}

export interface RenewalList {
  "items": Renewal[];
  /** things this installation can depend on that nobody entered yet */
  "not_listed": RenewalMissing[];
  "steps": number[];
}

export interface RenewalMissing {
  "blocks_key": string | null;
  "blocks_level": string | null;
  "kind": "host" | "domain" | "certificate" | "dns_cdn" | "provider_subscription" | "credential" | "sign_in_grant" | "storage" | "backup" | "notification" | "other";
  "name": string;
  "secret_name": string | null;
}

export interface RenewalProofIn {
  "end_known": "date" | "no_end" | "unknown";
  "ends_on"?: string | null;
  "proof": string;
  "proof_on": string;
  "version": number;
}

export interface RenewalRetireIn {
  "reason": string;
  "version": number;
}

export interface ReportedCost {
  "amount_micro": number;
  "category": string;
  "cost_id": string;
  "currency": string;
  "example": boolean;
  "fee_micro": number | null;
  "name": string;
  "period_end": string;
  "period_start": string;
  "purpose": "OPERATION" | "GROWTH" | null;
  "tax_micro": number | null;
}

export interface RequestSignal {
  "expires_at": string;
  "in_force": boolean;
  "make": "update" | "answer";
}

export interface RequestedAction {
  "action_id": string;
  "kind": "analysis" | "change_proposal" | "outreach_draft" | "deploy_to_site" | "publish" | "buy_traffic" | "bot_traffic" | "policy_circumvention";
}

export interface RequirementSigner {
  "approver_id": string;
  "capacity": string;
  "signed_at": string | null;
}

export interface ResearchBackfillCreate {
  "brand_id"?: string | null;
  "content_window_end_at"?: string | null;
  "content_window_start_at"?: string | null;
  "demand_window_end_at": string;
  "demand_window_start_at": string;
  "note"?: string | null;
  "records"?: (Record<string, unknown>)[];
  "sources": (Record<string, unknown>)[];
  "trigger"?: "new_universe" | "missing_coverage" | "scheduled_refresh";
  "variant"?: "weekly_trend_synthesis" | "monthly_theme_synthesis" | null;
}

export interface ResearchConnectorList {
  "items": ResearchConnectorRow[];
  "real_adapters_enabled"?: false;
  "synthetic"?: true;
}

export interface ResearchConnectorRow {
  "admitted_now": boolean;
  "connector_id": string;
  "entitlement": string;
  "env_var_names"?: string[];
  "kind": string;
  "paid"?: boolean | null;
  "provider_category": string;
}

export interface ResearchEventIn {
  "brand_id": string;
  "reference": string;
}

export interface ResearchHistory {
  "approved_runs": number;
  "brand_id": string;
  "can_ask": boolean;
  "held_back"?: HistoryHeld[];
  "pieces": SignalPiece[];
  "series": HistorySeries[];
  "signals": HistorySignal[];
}

export interface ResearchInputIn {
  "input_id": string;
  "kind": "audience_question" | "topic_request" | "performance_note" | "trend_note";
  "observed_on"?: string | null;
  "source_ref": string;
  "synthetic"?: boolean;
  "text": string;
}

export interface ResearchItemCreate {
  "ai_use"?: "allowed" | "refused" | null;
  "ai_use_note"?: string | null;
  "competitor_id"?: string | null;
  "content"?: string | null;
  "extracted_data"?: Record<string, unknown>;
  "item_type": "article" | "social_post" | "metric" | "claim" | "quote" | "announcement" | "product_update" | "regulatory_change" | "market_signal" | "trend" | "opportunity" | "threat" | "financial_data" | "sentiment" | "custom";
  "published_at"?: UtcTimestamp | null;
  "source_id"?: string | null;
  "synthetic"?: boolean;
  "tags"?: string[];
  "title"?: string | null;
  "url"?: string | null;
}

export interface ResearchItemDetail {
  "item": Record<string, unknown>;
  "knowledge": ItemKnowledgeRef | null;
  "raw_evidence": RawEvidenceView | null;
  "raw_evidence_state": "present" | "expired" | "not_recorded";
  "source": ItemSourceRef | null;
}

export interface ResearchItemOut {
  "brand_id": string;
  "collected_at"?: UtcTimestamp | null;
  "collection_id"?: string | null;
  "competitor_id"?: string | null;
  "content"?: string | null;
  "created_at": UtcTimestamp;
  "expires_at"?: UtcTimestamp | null;
  "extracted_data"?: Record<string, unknown> | null;
  "item_id": string;
  "item_type": string;
  "knowledge_chunk_id"?: string | null;
  "processing_status": string;
  "published_at"?: UtcTimestamp | null;
  "relevance_score"?: number | null;
  "sentiment"?: string | null;
  "source_id"?: string | null;
  "synthetic": boolean;
  "tags"?: string[] | null;
  "tenant_id": string;
  "title"?: string | null;
  "trust": string;
  "url"?: string | null;
}

export interface ResearchRunList {
  "items": ResearchRunResult[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface ResearchRunResult {
  "applied"?: false;
  "approval_decision"?: string | null;
  "approval_id"?: string | null;
  "approval_level"?: string | null;
  "created_at"?: string | null;
  "day1_hold"?: false;
  "evidence_status"?: string | null;
  "evidence_synthetic_only"?: boolean | null;
  "execution_id": string;
  "failure_code"?: string | null;
  "failure_message"?: string | null;
  "kind"?: string | null;
  "payload"?: string | null;
  "published"?: false;
  "queued"?: number | null;
  "report"?: Record<string, unknown> | null;
  "route_to"?: string | null;
  "route_to_w04"?: string[];
  "spec_workflow_id"?: string | null;
  "status": string;
  "synthetic"?: true;
  "workflow"?: string | null;
}

export interface ResearchSignalsCreate {
  "audience"?: (Record<string, unknown>)[];
  "brand_id"?: string | null;
  "note"?: string | null;
  "signals"?: (Record<string, unknown>)[];
  "sources": (Record<string, unknown>)[];
  "trigger"?: "poll" | "webhook" | "scheduled_release" | "manual_observation";
  "variant"?: "emerging_signals" | "unanswered_questions" | "predictive_hypotheses" | null;
}

export interface Reseller {
  "clients": ResellerClient[];
  /** the reseller's own client account; its brand assets hold the logo */
  "home": string | null;
  "home_tenant_id": string | null;
  "look": ResellerLook | null;
  "name": string;
  "note": string;
  "recorded_at": UtcTimestamp;
  "recorded_by": string;
  "reseller_id": string;
}

export interface ResellerBoard {
  "clients": ClientName[];
  "resellers": Reseller[];
}

export interface ResellerClient {
  "assigned_by": string;
  "assignment_id": string;
  "client": string;
  "ended_at": UtcTimestamp | null;
  "ended_because": string | null;
  "ended_by": string | null;
  /** the last day; null: without an end */
  "ends_on": string | null;
  "note": string;
  "starts_on": string;
  "state": "planned" | "in_force" | "over" | "ended";
  "tenant_id": string;
}

export interface ResellerClientEndIn {
  "note": string;
}

export interface ResellerClientIn {
  "ends_on"?: string | null;
  "note": string;
  "starts_on": string;
  "tenant_id": string;
}

export interface ResellerIn {
  "home_tenant_id"?: string | null;
  "name": string;
  "note": string;
}

export interface ResellerLogo {
  "brand_id": string;
  /** why it is not shown now; null: it is shown */
  "held_because": string | null;
  "reference_id": string;
  "title": string;
}

export interface ResellerLogoChoice {
  "brand": string;
  "brand_id": string;
  /** why it is not shown now; null: it is shown */
  "held_because": string | null;
  "reference_id": string;
  "title": string;
}

export interface ResellerLogos {
  "logos": ResellerLogoChoice[];
}

export interface ResellerLook {
  "accent_colour": string | null;
  "button_colour": string | null;
  "logo": ResellerLogo | null;
  "note": string;
  "recorded_at": UtcTimestamp;
  "recorded_by": string;
  /** only recorded: nothing is sent from it */
  "sender_address": string | null;
  "sender_name": string | null;
  "shown_name": string;
  "version": number;
}

export interface ResellerLookIn {
  "accent_colour"?: string | null;
  "button_colour"?: string | null;
  /** the version on the page; 0: there was none */
  "expected_version": number;
  "logo"?: LogoIn | null;
  "note": string;
  "sender_address"?: string | null;
  "sender_name"?: string | null;
  "shown_name": string;
}

export interface ResolvedTemplate {
  "brand_approved": boolean;
  "brand_id": string | null;
  "font_family": string;
  "font_file_verified": boolean;
  "font_licence": string;
  "label": string;
  "name": string;
  "palette": Record<string, string>;
  "problems"?: string[];
  "safe_areas": Record<string, Record<string, number>>;
  "status": "SANDBOX_NOT_BRAND_APPROVED" | "PENDING_HUMAN_APPROVAL" | "APPROVED_BY_HUMAN_RECORD";
  "synthetic": boolean;
  "template_id": string;
}

export interface ResourceTotal {
  /** time the processor worked on the measured steps */
  "cpu_ms": number | null;
  "measured": number;
  /** the most the whole worker held when a measured step ended; an upper limit, not a share */
  "memory_mb": number | null;
  /** the most one step used */
  "most_cpu_ms": number | null;
  "not_measured": number;
  "steps": number;
}

export interface ResourceUse {
  "brand": ResourceTotal;
  "brand_id": string;
  /** null: the reader does not see every brand of the client */
  "client": ClientResources | null;
  "hours": number;
  /** roles without a step in this period */
  "resting": string[];
  "roles": RoleResources[];
  "without_role": ResourceTotal;
}

export interface RestoreIn {
  "expected_latest_version": number;
}

export interface RestoredDecisionIn {
  /** where the person looked and what was there */
  "compared": string;
  "decision": "release" | "done";
  /** done, for a post: its number on the platform, which the platform confirms */
  "platform_ref"?: string | null;
}

export interface RestoredItem {
  "account_name": string | null;
  /** how often it had been sent when the backup was made */
  "attempts": number | null;
  "brand_id": string | null;
  "brand_name": string | null;
  "compared": string | null;
  "decided_at": string | null;
  "decided_by": string | null;
  "file": string | null;
  "handle": string | null;
  "held_at": string;
  "hold_id": string;
  "kind": "publication" | "account" | "paid_run" | "orders";
  /** the last post of this account, or the last order of this client, that the backup knows of */
  "last_known_at": string | null;
  "most_micro_usd": number | null;
  "planned_for": string | null;
  "platform": string | null;
  "ref": string;
  "started_at": string | null;
  "started_by": string | null;
  /** settled: the post was closed through its own work order */
  "state": "waiting" | "released" | "done" | "settled";
  "you_may_decide": boolean;
}

export interface RestoredList {
  /** false: this database is a restored copy and post-restore has not run, so nothing goes out at all */
  "checked": boolean;
  "earlier": RestoredItem[];
  /** more than these wait */
  "more": boolean;
  "waiting": RestoredItem[];
}

export interface ResultEstimate {
  "assumption": string;
  /** null: four weeks ago there was too little for an estimate */
  "before": EstimateBefore | null;
  "end": string;
  "from_end": string;
  "from_start": string;
  "high": number | null;
  "how": "reported" | "by_hand" | "practice";
  "low": number | null;
  /** counted results it is made from */
  "results": number;
  "start": string;
  "state": "estimated" | "too_few" | "too_short";
  "text": string;
  "value": number | null;
}

export interface ResultFinding {
  "job_id": string;
  "proposal": ResultProposal | null;
  "results": number;
  "run_id": string;
  "text": string;
  "topic": string;
  "visits": number;
}

export interface ResultGroup {
  "findings": ResultFinding[];
  "how": "reported" | "by_hand" | "practice";
  "pieces": number;
  "platform": string;
  "results": number;
  "state": "too_few" | "no_difference" | "found";
  "text": string;
  "visits": number;
}

export interface ResultLearningView {
  "applied_by_itself": false;
  "brand_id": string;
  "groups": ResultGroup[];
  "rule": string;
}

export interface ResultOrigins {
  "brand_id": string;
  "found_later": FoundLater[];
  "pieces": OriginPiece[];
  "words": OriginWord[];
}

export interface ResultProposal {
  "proposal_id": string;
  "status": string;
}

export interface ResultProposeIn {
  "brand_id": string;
  "how": "reported" | "by_hand" | "practice";
  "job_id": string;
  "note"?: string | null;
}

export interface RetentionPoint {
  /** elapsed part of the video, 0 to 1 */
  "at": number;
  /** relativeRetentionPerformance beside videos of similar length on YouTube */
  "beside_others": number | null;
  /** audienceWatchRatio; above 1 when a part is watched again */
  "watching": number | null;
}

export interface RetentionPolicy {
  "auto_request_purge_synthetic"?: boolean;
  "other_days"?: number;
  "provider_generated_days"?: number;
  "source"?: "SANDBOX_DEFAULT" | "CONFIG_FILE";
  "synthetic_days"?: number;
}

export interface RetentionPolicyResponse {
  "physical_delete"?: "NEVER_BY_CODE";
  "policy": RetentionPolicy;
  "policy_errors": string[];
}

export interface RetentionResult {
  "applied_at": UtcTimestamp;
  "items_deleted": number;
  "promoted_items_kept": number;
  "raw_evidence_deleted": number;
  "signals_expired": number;
}

export interface RetentionSweepResponse {
  "expired": number;
  "physical_delete": "NEVER_BY_CODE";
  "physical_purge": string;
  "policy": RetentionPolicy;
  "policy_errors": string[];
  "purge_needs_human_request": string[];
  "purge_requested": string[];
  "synthetic"?: true;
}

export interface ReviewIn {
  "brand_id": string;
  "decision": "APPROVED" | "REJECTED";
  "note": string;
}

export interface ReviewOut {
  "chunk_id": string;
  "decision": string;
  "review_id": string;
}

export interface RevisionIn {
  "asset_hash": string;
  "expected_content_version": number;
  "reason": string;
}

export interface RevisionOut {
  "approval_id": string;
  "asset_hash": string;
  "content_version": number;
  "decision": "PENDING";
  "previous_content_version": number;
  "previous_decision": string;
  "synthetic": true;
  "voided_signoffs": number;
}

export interface Revocation {
  "grant_id": string;
  "last_access_at"?: string | null;
  "revoked_at": string;
}

export interface RevokeIn {
  "expected_version": number;
  "reason": string;
}

export interface RevokeResult {
  "revoked_sessions": number;
}

export interface Rhythm {
  "formats": ("whatsapp_text" | "whatsapp_image" | "whatsapp_carousel" | "youtube_short" | "youtube_longform" | "presenter_video" | "static_graphic" | "carousel")[];
  "platform": "youtube" | "whatsapp" | "instagram" | "facebook" | "linkedin" | "x" | "telegram" | "website";
  "posts_per_week": number;
}

export interface RightNow {
  "manual": number;
  "running": number;
  "scheduled": number;
  "silent": number;
  "stuck": number;
  "waiting": number;
}

export interface RightsBody {
  "as_of": string;
  "assets": RightsItem[];
  "brand_id"?: string | null;
  "use": string;
}

export interface RightsCheckResponse {
  "all_publishable": boolean;
  "items": RightsDecision[];
  "synthetic": true;
}

export interface RightsClaimIn {
  "asset_id": string;
  "right_kind": "content" | "music" | "image" | "footage" | "trademark" | "data";
  "rights_ref"?: string | null;
}

export interface RightsDecision {
  "asset_sha256": string;
  "publishable": boolean;
  "reasons": string[];
  "status": "CLEARED" | "BLOCKED";
}

export interface RightsDecisionRecord {
  "created_at": string;
  "decided_by": string;
  "decision": "CLEARED" | "RESTRICTED" | "REVOKED";
  "decision_id": string;
  "evidence_ref": string | null;
  "expires_at": string | null;
  "licensor": string | null;
  "reason": string;
  "uses": string[];
}

export interface RightsItem {
  "asset_sha256": string;
  "provenance"?: brain_nexus__media__rights__Provenance | null;
}

export interface RightsSource {
  "decision": "CLEARED" | "RESTRICTED" | "REVOKED" | null;
  "decision_id": string | null;
  "expires_at": string | null;
  "sha256": string;
  "source": string;
  "uses": string[];
}

export interface Rival {
  "addresses": CompetitorAddresses;
  "competitor_id": string;
  "concluded": number;
  "created_at"?: string | null;
  "description"?: string | null;
  "last_observed_on"?: string | null;
  "name": string;
  "observed": number;
  "status": "active" | "monitoring" | "archived";
  "updated_at"?: string | null;
}

export interface RivalIn {
  "addresses"?: CompetitorAddresses;
  "description"?: string | null;
  "name": string;
  "status"?: "active" | "monitoring" | "archived";
}

export interface RivalNote {
  "aspect": "themes" | "formats" | "frequency" | "hooks" | "titles" | "thumbnails" | "composition" | "structure" | "education" | "positioning" | "calls_to_action" | "engagement" | "gaps" | "differentiation";
  "based_on"?: string[];
  "body": string;
  "certainty"?: "low" | "medium" | "high" | null;
  "competitor_id": string;
  "created_at"?: string | null;
  "created_by": string;
  "entry_id"?: string | null;
  "entry_title"?: string | null;
  "evidence_url"?: string | null;
  "holds": boolean;
  "kind": "observed" | "concluded";
  "metric"?: string | null;
  "metric_value"?: number | null;
  "note_id": string;
  "observed_on"?: string | null;
  "status": "active" | "withdrawn";
  "synthetic": boolean;
  "withdrawn_at"?: string | null;
  "withdrawn_by"?: string | null;
  "withdrawn_reason"?: string | null;
}

export interface RivalNoteIn {
  "aspect": "themes" | "formats" | "frequency" | "hooks" | "titles" | "thumbnails" | "composition" | "structure" | "education" | "positioning" | "calls_to_action" | "engagement" | "gaps" | "differentiation";
  "based_on"?: string[];
  "body": string;
  "certainty"?: "low" | "medium" | "high" | null;
  "competitor_id": string;
  "entry_id"?: string | null;
  "evidence_url"?: string | null;
  "kind": "observed" | "concluded";
  "metric"?: string | null;
  "metric_value"?: number | null;
  "observed_on"?: string | null;
  "synthetic"?: boolean;
}

export interface RivalPattern {
  "aspect": "themes" | "formats" | "frequency" | "hooks" | "titles" | "thumbnails" | "composition" | "structure" | "education" | "positioning" | "calls_to_action" | "engagement" | "gaps" | "differentiation";
  "competitors": string[];
  "note_ids": string[];
  "observations": number;
}

export interface RivalReason {
  "reason": string;
}

export interface RivalStep {
  "certainty": "low" | "medium" | "high";
  "evidence": string[];
  "text": string;
  "why": string;
}

export interface RivalStudy {
  "enough": boolean;
  "entry_id"?: string | null;
  "entry_state"?: string | null;
  "made_by"?: "fixed_rules";
  "not_seen": string[];
  "patterns": RivalPattern[];
  "reason"?: string | null;
  "steps": RivalStep[];
}

export interface RoleChange {
  "asked_at": string;
  "asked_by": string;
  "asked_by_me": boolean;
  "change_id": string;
  "confirmed_at": string | null;
  "confirmed_because": string | null;
  "confirmed_by": string | null;
  "ended_at": string | null;
  "ended_because": string | null;
  "ended_by": string | null;
  "reason": string;
  "role": string;
  "role_id": string;
  "state": "held" | "ready" | "retired" | "taken_back" | "put_back";
  /** what depends on the role now; empty is required for the confirmation */
  "still_needed": StillNeeded[];
  /** the role that takes the work; null: the role is retired without one */
  "successor": string | null;
  "successor_id": string | null;
}

export interface RoleChangeBoard {
  "changes": RoleChange[];
  /** the role the question was about, before anybody asks for a change */
  "look": RoleLook | null;
  "roles": RoleOfPlatform[];
}

export interface RoleChangeEndIn {
  "event": "confirmed" | "taken_back" | "put_back";
  "note": string;
}

export interface RoleChangeIn {
  "reason": string;
  "role_id": string;
  "successor_id"?: string | null;
}

export interface RoleEvaluation {
  "execution_id": string | null;
  "given_at": string;
  "given_by": string | null;
  "note": string;
  "outcome": "like_good" | "like_bad" | "unclear";
  "outcome_text": string;
  "practice": boolean;
  "same_wording": boolean;
  "scope": "brand" | "client" | "platform";
}

export interface RoleEvaluationIn {
  /** the brand the person works in; the scope says for whom it is meant */
  "brand_id": string;
  "example_sha256": string;
  /** only for a brand: the run it is about */
  "execution_id"?: string | null;
  "note": string;
  "outcome": "like_good" | "like_bad" | "unclear";
  "scope": "brand" | "client" | "platform";
}

export interface RoleExample {
  "asked": string;
  "handed": string;
  /** the automatic test that shows it; null: no test shows it yet */
  "test": string | null;
  "why": string;
}

export interface RoleExampleList {
  "effect"?: "NONE";
  /** roles with a judgement about the present wording */
  "judged": number;
  /** for whom this person may say something */
  "may_evaluate": ("brand" | "client" | "platform")[];
  "may_record": boolean;
  "note": string;
  "roles": RoleExamples[];
  "verdicts": VerdictChoice[];
}

export interface RoleExamples {
  "bad": RoleExample;
  "earlier": RoleJudgement[];
  /** newest first, at most 20 */
  "evaluations": RoleEvaluation[];
  "example_sha256": string;
  "good": RoleExample;
  /** null: nobody judged this role yet */
  "judgement": RoleJudgement | null;
  "like_bad": number;
  "like_good": number;
  "role_id": string;
}

export interface RoleJudgement {
  "bad_is_wrong": boolean;
  /** where the person's own words are kept */
  "evidence_ref": string | null;
  "finding": string | null;
  "good_is_right": boolean;
  "judgement_id": string | null;
  "person_name": string | null;
  "recorded_at": string;
  "recorded_by": string | null;
  "replaces": string | null;
  /** false: the examples changed since; it no longer counts */
  "same_wording": boolean;
  "verdict": "fits" | "with_changes" | "does_not_fit";
  "verdict_text": string;
}

export interface RoleJudgementIn {
  "bad_is_wrong": boolean;
  /** where the person's own words are kept */
  "evidence_ref": string;
  /** the wording the person read */
  "example_sha256": string;
  "finding": string;
  "good_is_right": boolean;
  /** the person made neither the role nor its examples */
  "independent": boolean;
  /** who judged */
  "person_name": string;
  /** the judgement shown on the page */
  "replaces"?: string | null;
  "verdict": "fits" | "with_changes" | "does_not_fit";
}

export interface RoleLook {
  "role_id": string;
  "still_needed": StillNeeded[];
  "successor_id": string | null;
}

export interface RoleOfPlatform {
  "name": string;
  "retired": boolean;
  "role_id": string;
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

export interface RoleResources {
  /** time the processor worked on the measured steps */
  "cpu_ms": number | null;
  "id": string;
  "measured": number;
  /** the most the whole worker held when a measured step ended; an upper limit, not a share */
  "memory_mb": number | null;
  /** the most one step used */
  "most_cpu_ms": number | null;
  "name": string;
  "not_measured": number;
  "steps": number;
}

export interface RolesIn {
  "expected_version": number;
  "roles": string[];
}

export interface RolesOut {
  "actor_id": string;
  "revoked_sessions": number;
  "roles": string[];
  "sign_in": SignInResult | null;
  "version": number;
}

export interface RolesUpdate {
  "roles": string[];
}

export interface RouteEvidenceIn {
  "expected_version": number;
  "reference"?: string | null;
  "step": "declare" | "verify" | "reset";
}

export interface RubricIn {
  "brand_id": string;
  "content_type": string;
  "criteria": Criterion[];
}

export interface RubricOut {
  "content_type": string;
  "created_at": string;
  "created_by": string;
  "criteria": Criterion[];
  "rubric_id": string;
  "version": number;
}

export interface RulesItem {
  "hold": "PLATFORM_RULES_UNKNOWN" | "PLATFORM_RULES_TOO_OLD" | "PLATFORM_RULES_CHANGED" | null;
  "hosts": string[];
  "in_use": boolean;
  "platform": string;
  "platform_label": string;
  "record": RulesRecord | null;
  "seen": RulesSeen | null;
  "subject_key": string;
  "topic": "content" | "tools";
  "topic_label": string;
  "why": string | null;
}

export interface RulesRecord {
  "entry_id": string;
  /** may this signed-in person approve (confirm, activate) this record now */
  "may_decide"?: boolean;
  "recorded_at": string;
  "recorded_by": string;
  "reviewed_at": string | null;
  "reviewed_by": string | null;
  "status": "ACTIVE" | "PENDING_REVIEW" | "REJECTED";
  "value": RulesValue;
  /** why not: nothing waits for a decision (NOT_OPEN), another role decides (ROLE), it is this person's own work, also under another account (OWN_WORK), this person started the check that proposed it (STARTED_REPAIR), the account is not connected (NOT_CONNECTED), its test did not pass (NOT_READY), it does not belong to the property this person is limited to (OTHER_PROPERTY) */
  "why_not"?: "NOT_OPEN" | "ROLE" | "OWN_WORK" | "STARTED_REPAIR" | "NOT_CONNECTED" | "NOT_READY" | "OTHER_PROPERTY" | null;
}

export interface RulesSeen {
  "follows": string | null;
  "looked_by": string;
  "looked_on": string | null;
  "platform": string;
  "read": string;
  "reviewed_by": string | null;
  "sha256": string | null;
  "source_url": string;
  "topic": "content" | "tools";
}

export interface RulesValue {
  "applies_to"?: string | null;
  "follows": string;
  "looked_on": string;
  "sha256": string;
  "source_url": string;
  /** whether the rules allow trading signals; null: nobody knows, and then none goes out */
  "trading_calls"?: "allowed" | "not_allowed" | null;
  "until": string;
}

export interface RunCounts {
  "failed": number | null;
  "held": number | null;
  "succeeded": number | null;
  "total": number | null;
}

export interface RunDecisionOut {
  "approval_id": string | null;
  "id": string;
  "result": "continued" | "ended";
  "scheduler": string;
  "status": string;
}

export interface RunDetailOut {
  "controls": Record<string, unknown>;
  "failure": Record<string, unknown> | null;
  "fire": Record<string, unknown> | null;
  "production_run_id": string | null;
  "progress": Record<string, unknown>;
  "published": false;
  "run": Record<string, unknown>;
  "stages": (Record<string, unknown>)[];
  "status": string;
  "synthetic": boolean;
  "timing"?: Record<string, unknown> | null;
}

export interface RunFile {
  "in_content"?: boolean;
  "media_status"?: MediaStatus | null;
  "mime_type": string | null;
  "node": string;
  "role": string | null;
  "sha256": string;
  "synthetic": boolean;
}

export interface RunIn {
  "account_id"?: string | null;
  "trigger"?: "manual" | "test";
}

export interface RunLink {
  "id": string;
  "kind": "automation" | "production" | "workflow";
}

export interface RunList {
  "items": RunOut[];
  "limit": number;
  "offset": number;
  "total": number;
}

export interface RunOut {
  "actual_cost_microcredits": number | null;
  "automation_id": string;
  "automation_version": number;
  "error_code": string | null;
  "estimated_cost_microcredits": number | null;
  "idempotency_key": string;
  "run_id": string;
  "status": string;
  "synthetic": boolean;
  "timing"?: Record<string, unknown> | null;
  "trigger": string;
}

export interface RunTakenOver {
  "approval_withdrawn": boolean;
  "message": string;
  "run_id": string;
  "status": string;
}

export interface RunTotals {
  "by_provider": ProviderTotal[];
  "cost_microcredits": number | null;
  "provider_requests": number;
  "real_requests": number;
  "reserved_microcredits": number | null;
  "without_cost": number;
}

export interface SameSubject {
  "assignee": string;
  "assignee_name": string;
  "assignment_id": string;
  "due_at": string | null;
  "ref": string;
  "subject": string;
}

export interface Say {
  "spoken": string;
  "written": string;
}

export interface Scene {
  "asset_sha256"?: string | null;
  "duration_ms": number;
  "narration"?: string;
  "on_screen_text"?: string;
  "scene_id": string;
  "transition"?: "cut" | "crossfade" | "none";
  "visual"?: string;
}

export interface SceneDirection {
  "diagram"?: string;
  "treatment"?: "" | "presenter" | "diagram" | "place";
}

export interface ScheduleAction {
  "scheduled_at"?: UtcTimestamp | null;
  "started_at"?: UtcTimestamp | null;
  "workflow_id"?: string | null;
}

export interface ScheduleIn {
  "account_id"?: string | null;
  "kind": "daily" | "weekly" | "interval" | "sandbox_interval";
  "missed_policy"?: "skip" | "run_once";
  "overlap_policy"?: "skip" | "buffer_one" | "cancel_other";
  "spec": Record<string, unknown>;
  "timezone"?: string | null;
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

export interface ScheduleOut {
  "automation_id": string;
  "kind": string;
  "next_run_at": string | null;
  "production_enabled": false;
  "schedule_id": string;
  "spec": Record<string, unknown>;
  "status": string;
  "timezone": string;
  "version": number;
}

export interface SchedulePatch {
  "account_id"?: string | null;
  "expected_version": number;
  "kind"?: "daily" | "weekly" | "interval" | "sandbox_interval" | null;
  "missed_policy"?: "skip" | "run_once" | null;
  "overlap_policy"?: "skip" | "buffer_one" | "cancel_other" | null;
  "spec"?: Record<string, unknown> | null;
  "timezone"?: string | null;
}

export interface ScheduleProposalOut {
  "account_id"?: string | null;
  "brand_id": string;
  "kind": "daily" | "interval";
  "per_day"?: number | null;
  "reason": string;
  "spec"?: Record<string, unknown> | null;
  "timezone": string;
  "timezone_from": "account" | "brand" | "client" | "default";
}

export interface ScheduleStateOut {
  "fires": (Record<string, unknown>)[];
  "in_sync": boolean;
  "schedule": Record<string, unknown>;
  "synthetic": true;
  "temporal": Record<string, unknown>;
}

export interface ScheduleStatus {
  "desired_state": string;
  "interval_seconds": number;
  "recorded_state": string;
  "sandbox_cadence": boolean;
  "schedule_error": string | null;
  "schedule_synced_at": UtcTimestamp | null;
  "source_id": string;
  "sync_enabled": boolean;
  "synthetic": boolean;
  "temporal": TemporalScheduleView | null;
  "temporal_schedule_id": string;
}

export interface SchemaItem {
  "json_valid"?: boolean | null;
  "properties"?: string[];
  "type": string;
  "visible_properties"?: string[];
}

export interface Scope {
  "brand_id": string | null;
  "property_id": string | null;
  "tenant_id": string;
}

export interface ScriptSegment {
  "end_ms"?: number | null;
  "start_ms"?: number | null;
  "text": string;
}

export interface SearchAskIn {
  "country"?: string;
  "language"?: string;
  "pages"?: string[];
  "terms"?: string[];
}

export interface SearchChoice {
  "key": string;
  "label": string;
}

export interface SearchConnection {
  "confirm_blocked": string | null;
  "connection_id": string;
  "created_at": string;
  /** the last day that has been read; the next request starts after it */
  "cursor_day": string | null;
  "daily_quota": number;
  "decided_at": string | null;
  "decided_by": string | null;
  "ended": boolean;
  "expires_on": string | null;
  "failures": number;
  "fresh": boolean;
  "fresh_for_hours": number;
  "health": string;
  "last_outcome": string | null;
  "last_success_at": string | null;
  "newest_day": string | null;
  "not_before": string | null;
  "registered_by": string;
  "rights": string;
  "rights_note": string;
  "rows": number;
  "runs": SearchRun[];
  "site": string;
  "state": "registered" | "confirmed" | "withdrawn";
  "used_today": number;
}

export interface SearchDecisionIn {
  "confirm": boolean;
  "note": string;
}

export interface SearchFigure {
  "figures": Record<string, unknown>;
  "from_file": string | null;
  "kind": string;
  "observed_on": string;
  "practice": boolean;
  "subject": Record<string, unknown>;
}

export interface SearchFigureList {
  "connection_id": string;
  "rows": SearchFigure[];
  "site": string;
  "source": string;
}

export interface SearchFileIn {
  "content_base64": string;
  "exported_on": string;
  "filename": string;
}

export interface SearchNeed {
  "ok": boolean;
  "what": string;
  "who": string;
}

export interface SearchRegisterIn {
  "brand_id": string;
  "daily_quota"?: number | null;
  "expires_on"?: string | null;
  "fresh_for_hours"?: number | null;
  "rights": string;
  "rights_note": string;
  "source": string;
  "subject": string;
}

export interface SearchRun {
  "created_at": string;
  "deleted_at": string | null;
  "exported_on": string | null;
  "kind": "upload" | "fetch";
  "message": string;
  "outcome": string;
  "period_end": string | null;
  "period_start": string | null;
  "requests": number | null;
  "rows_new": number | null;
  "rows_received": number | null;
  "run_id": string;
  "source_name": string | null;
  "started_by": string;
  /** true: from a stand-in, never from Google */
  "synthetic": boolean;
}

export interface SearchSource {
  "connections": SearchConnection[];
  "default_daily": number;
  "default_fresh_hours": number;
  "export": string;
  "key": string;
  "label": string;
  "needs": SearchNeed[];
  "note": string | null;
  "rights": SearchChoice[];
  "subject": string;
  "unit": string;
  "what": string;
}

export interface SearchStateOut {
  "code"?: string | null;
  "mode": "words" | "meaning";
  "reason"?: string | null;
  "space_id"?: string | null;
  "test_vectors"?: boolean;
}

export interface SearchTermGroup {
  "active": boolean;
  "en": string[];
  "hi": string[];
  "key": string;
  "source": string;
  "updated_at"?: string | null;
  "updated_by"?: string | null;
  "version"?: number | null;
}

export interface SearchTermIn {
  "active"?: boolean;
  "en"?: string[];
  "hi"?: string[];
}

export interface SearchTermList {
  "groups": SearchTermGroup[];
}

export interface SearchView {
  "brand_id": string;
  "can_change": boolean;
  "can_decide": boolean;
  "countries": SearchChoice[];
  "sources": SearchSource[];
  "why_not": string | null;
}

export interface Second {
  "decided_at": string | null;
  "decided_by": string | null;
  "kind": "CREDIT_PRICE" | "PLAN_TERMS" | "SUPPLIER_RATE" | "EXCHANGE_RATE" | "SHARED_COST";
  /** the person who looks entered it, and so can never decide */
  "own": boolean;
  "person_name": string | null;
  "reason": string | null;
  "ref": string;
  /** not_needed: entered before a second person was asked */
  "state": "not_needed" | "waiting" | "approved" | "refused";
}

export interface SecondIn {
  "kind": "CREDIT_PRICE" | "PLAN_TERMS" | "SUPPLIER_RATE" | "EXCHANGE_RATE" | "SHARED_COST";
  "outcome": "APPROVED" | "REFUSED";
  "person_name": string;
  "reason": string;
  "ref": string;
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

export interface SecurityTestIn {
  "area": "access" | "tenant_isolation" | "credentials" | "data_use";
  "evidence_kind": "ci_log" | "manual" | "synthetic";
  "ref"?: string | null;
  "result": "PASS" | "FAIL" | "NOT_RUN";
  "test_id": string;
}

export interface SelectionBrand {
  /** null: a brand that is not set up yet */
  "brand": string | null;
  "pieces": SelectionWanted[];
}

export interface SelectionChoice {
  "brands": SelectionBrand[];
  "extras": SelectionExtra[];
  "pay_every": "month" | "year";
  "plan": string;
}

export interface SelectionCostLine {
  /** null: not decided, never zero */
  "amount_paisa": number | null;
  "count": number;
  "kind": "plan" | "extra" | "credits";
  "ref": string | null;
  "text": string;
  "unit_paisa": number | null;
}

export interface SelectionCosts {
  "before_tax": true;
  "credit_price_version": number | null;
  "currency": "INR";
  /** true: at least one price is an example and not a price of the owner */
  "example": boolean;
  "included_microcredits": number | null;
  "lines": SelectionCostLine[];
  "missing": string[];
  "needed_microcredits": number | null;
  "period": "month" | "year";
  "plan_terms_version": number | null;
  /** null: cannot be calculated, see missing */
  "total_paisa": number | null;
}

export interface SelectionCostsNow {
  "missing": string[];
  "total_paisa": number | null;
}

export interface SelectionExtra {
  /** 1 to 100 */
  "count": number;
  "extra": string;
}

export interface SelectionFormat {
  "channel": string;
  "channel_label": string;
  "format": string;
  "label": string;
  /** what one piece uses; null: no approved price of a credit */
  "microcredits": number | null;
}

export interface SelectionOffer {
  "brands": SelectionOwnBrand[];
  "formats": SelectionFormat[];
  "most_extras": number;
  "most_pieces": number;
  "plans": SelectionPlan[];
}

export interface SelectionOwnBrand {
  "brand": string;
  "name": string;
}

export interface SelectionPiece {
  "brand": string;
  "channel": string;
  "format": string;
  "pieces_per_month": number;
}

export interface SelectionPlan {
  "example": boolean;
  "extras": SelectionPlanExtra[];
  "formats": string[];
  "most_brands": number | null;
  "most_channels": number | null;
  "name": string;
  "plan": string;
  "price_month_paisa": number | null;
  "price_year_paisa": number | null;
  /** false: no terms that a second person approved */
  "priced": boolean;
}

export interface SelectionPlanExtra {
  "extra": string;
  "name": string;
  "price_paisa": number | null;
}

export interface SelectionWanted {
  "channel": string;
  "format": string;
  /** 1 to 1000 */
  "pieces_per_month": number;
}

export interface SemanticIndexIn {
  "brand_id"?: string | null;
  "levels": ("shared" | "client" | "brand")[];
  "max_microcredits": number;
}

export interface SemanticJobOut {
  "attempts": number;
  "batches": number;
  "done": number;
  "estimated_microcredits"?: number | null;
  "finished_at"?: string | null;
  "job_id": string;
  "levels": string[];
  "passages": number;
  "reason"?: string | null;
  "reused": number;
  "space_id": string;
  /** null: what the supplier took is not told to a client */
  "spent_microcredits": number | null;
  "started_at"?: string | null;
  "started_by": string;
  "status": string;
  "updated_at"?: string | null;
}

export interface SemanticStateOut {
  "code"?: string | null;
  "estimated_microcredits"?: number | null;
  "items_left_out": number;
  "job"?: SemanticJobOut | null;
  "may_start": boolean;
  "mode": "words" | "meaning";
  "model_id"?: string | null;
  "passages_missing": number;
  "passages_ready": number;
  "reason"?: string | null;
  "space_id"?: string | null;
  "start_refusal"?: string | null;
  "test_vectors"?: boolean;
}

export interface SeoDiagnosticsRunCreate {
  "actions"?: RequestedAction[];
  "brand_id"?: string | null;
  "design"?: "none" | "pre_post" | "controlled";
  "new_page_requests"?: NewPageRequest[];
  "note"?: string | null;
  "pages_audit"?: PageAudit[];
  "pages_links"?: PageLinks[];
  "queries"?: QueryRow[];
  "reference_candidates"?: ReferenceCandidate[];
  "search_console_rows"?: GscRow[];
  "variant"?: "cannibalization" | "sitemap" | "structured_data" | "page_experience" | "image_seo" | "video_seo" | "content_freshness" | "followup_metric_definitions" | null;
}

export interface ServedModel {
  "at": string;
  "ordered": string;
  "provider_id": string;
  "request_id": string;
  /** null: the answer names no model */
  "served": string | null;
  "state": "ok" | "warning" | "critical" | "unknown";
  "tenant_id": string;
}

export interface ServerRequest {
  "at": string;
  "billable"?: boolean;
  "request_id": string;
  "units": number;
}

export interface ServerStop {
  "key": string;
  "level": string;
}

export interface SessionMembership {
  "brand_id": string | null;
  "current": boolean;
  "kind": string;
  "property_id": string | null;
  "roles": string[];
  "tenant_id": string;
}

export interface SessionScope {
  "brand_id": string | null;
  "property_id": string | null;
  "tenant_id": string;
}

export interface SessionUser {
  "issuer": string | null;
  "user_id": string;
}

export interface SessionView {
  "absolute_expires_in_s": number;
  "acr"?: string | null;
  "actor_id": string;
  "amr"?: string[];
  "audience": string;
  "auth_method": string;
  "human": boolean;
  "idle_expires_in_s": number;
  "memberships"?: SessionMembership[];
  "mfa"?: boolean;
  "mfa_required_roles"?: string[];
  "roles": string[];
  "scope": SessionScope;
  "session_id": string;
  "user"?: SessionUser | null;
}

export interface SettleIn {
  /** what the bill of the provider shows; null: nothing was charged */
  "charged_usd": string | null;
  "evidence": string;
  "tenant_id": string;
}

export interface SettledOrder {
  "charged_micro_usd": number;
  "request_id": string;
  "settled": true;
}

export interface ShadowIn {
  "brand_id"?: string | null;
  "corpus"?: "benchmark" | "recorded_references";
  "proposal_id": string;
  "scope_level"?: "brand" | "shared";
  "tenant_id"?: string | null;
}

export interface ShadowList {
  "shadow_runs": ShadowOut[];
}

export interface ShadowOut {
  "auto_promote": boolean;
  "baseline_metrics": Record<string, unknown>;
  "baseline_ref": string;
  "candidate_metrics": Record<string, unknown>;
  "case_count": number;
  "comparison": Record<string, unknown>;
  "corpus_id": string;
  "counts_as_evidence": boolean;
  "created_at": string;
  "created_by": string;
  "label": string;
  "proposal_id": string;
  "shadow_id": string;
  "synthetic": boolean;
  "verdict": "no_regression" | "regression" | "insufficient_data";
}

export interface ShareIn {
  "client_id": string;
  "weight"?: number | string | null;
}

export interface ShareOut {
  "client_id": string;
  "client_name": string;
  "share_inr_micropaisa": number | null;
  "share_micro": number;
  "weight": string | null;
}

export interface SharedCost {
  "amount_micro": number;
  "basis": "EQUAL" | "USAGE" | "WEIGHTS" | "NOT_SHARED_YET";
  "category": string;
  /** a correction of this cost waits for a second person; until then this one counts */
  "correction_waits": boolean;
  "cost_id": string;
  "currency": string;
  "example": boolean;
  /** payment fees beside the amount; null: not named */
  "fee_micro": number | null;
  "inr_micropaisa": number | null;
  "name": string;
  "period_end": string;
  "period_start": string;
  "provider_id": string | null;
  /** the report it belongs to; null: nobody said */
  "purpose": "OPERATION" | "GROWTH" | null;
  "reason": string;
  "recorded_at": string;
  "recorded_by": string;
  "replaced": boolean;
  "replaces": string | null;
  "second": Second;
  "shares": ShareOut[];
  "source_ref": string;
  /** beside the amount, never in it; null: not named */
  "tax_micro": number | null;
}

export interface SharedCostIn {
  "amount_micro": number;
  "basis": "EQUAL" | "USAGE" | "WEIGHTS" | "NOT_SHARED_YET";
  "category": "subscription" | "compute" | "storage" | "research" | "other";
  "currency": string;
  "example": boolean;
  "fee_micro"?: number | null;
  "name": string;
  "period_end": string;
  "period_start": string;
  "provider_id"?: string | null;
  "purpose"?: "OPERATION" | "GROWTH" | null;
  "reason": string;
  "replaces"?: string | null;
  "shares"?: ShareIn[];
  "source_ref": string;
  /** as the document names it; null: it names none */
  "tax_micro"?: number | null;
}

export interface SharedCosts {
  "clients": ClientRef[];
  "items": SharedCost[];
}

export interface SharedKnowledgeIn {
  "content": string;
  "expires_at"?: string | null;
  "external_ref"?: string | null;
  "node_id"?: string | null;
  "published_at"?: string | null;
  "source_id": string;
  "synthetic"?: boolean;
  "title": string;
}

export interface SharedKnowledgeItem {
  "collected_at"?: string | null;
  "content": string;
  "created_at"?: string | null;
  "expires_at"?: string | null;
  "item_id": string;
  "node_id"?: string | null;
  "node_path"?: string | null;
  "permission_basis": string;
  "published_at"?: string | null;
  "review_state": string;
  "revoke_reason"?: string | null;
  "revoked_at"?: string | null;
  "revoked_by"?: string | null;
  "source_kind": string;
  "source_label": string;
  "status": string;
  "synthetic": boolean;
  "title": string;
}

export interface SharedKnowledgeList {
  "items": SharedKnowledgeItem[];
  "label": string;
  "scope": string;
}

export interface ShortCutIn {
  "revision": number;
}

export interface ShortPlanIn {
  /** empty: as many whole points as fit */
  "points"?: number[] | null;
}

export interface Shot {
  "beat_id": string;
  "end_s": number;
  "layout": "title_card" | "text_card" | "end_card" | "disclosure_card";
  "on_screen_lines": string[];
  "safe_zone_ok": boolean;
  "shot_id": string;
  "start_s": number;
  "text_box_px": Record<string, number>;
  "visual": string;
}

export interface SignInAction {
  "action": "repeat" | "renew";
  "address_checked"?: boolean;
  "spoke_with_person"?: boolean;
}

export interface SignInResult {
  /** false: the application did its part, the sign-in service did not; it can be repeated */
  "done": boolean;
  /** only without an e-mail service, only here and only once */
  "one_time_password": string | null;
  "text": string;
}

export interface SignInService {
  "mail": boolean;
  /** false: this installation does not make accounts at the sign-in service */
  "managed": boolean;
  /** false: without an e-mail service the platform administrator does it */
  "may_invite": boolean;
  /** roles that can be given here */
  "roles": string[];
}

export interface SignInState {
  "account": "unknown" | "none" | "invited" | "waiting" | "ready" | "off" | "administrator";
  /** the sign-in service gives exactly what the application says */
  "fits": boolean;
  "mail": boolean;
  "managed": boolean;
  "may_renew": boolean;
  "may_repair": boolean;
  "second_step": boolean | null;
  "text": string;
}

export interface SignalApprove {
  "brand_id"?: string | null;
  "full_name": string;
  /** kept as stated */
  "qualification_stated": string;
  "version": number;
  /** the words that were shown */
  "words_sha256": string[];
}

export interface SignalCorrect {
  "brand_id"?: string | null;
  "reason": string;
  "signal": SignalIn;
  "version": number;
}

export interface SignalCreate {
  "brand_id"?: string | null;
  "signal": SignalIn;
}

export interface SignalIn {
  "analysis_at": UtcTimestamp;
  "asset_class": string;
  "confidence": "low" | "medium" | "high";
  "countries": string[];
  "currency": string;
  "direction": "long" | "short";
  /** as text, with a point: 2400.50 */
  "entry_high": string;
  /** as text, with a point: 2400.50 */
  "entry_low": string;
  "exchange": string;
  "expires_at": UtcTimestamp;
  "instrument": string;
  "market": string;
  "market_data_at": UtcTimestamp;
  "origin": "person" | "ai";
  "platform": string;
  /** the licensed person or company that answers for it */
  "responsible"?: string | null;
  "sources": OfficialSource[];
  /** as text, with a point: 2400.50 */
  "stop_loss": string;
  "targets": string[];
  "texts": Record<string, SignalTexts>;
  "timeframe": "5m" | "15m" | "1h" | "4h" | "1d" | "1w";
}

export interface SignalPiece {
  "claim": string;
  "content_id": string | null;
  "expires_at": string;
  "make": "update" | "answer";
  "observed_at": string;
  "request_state": "SUBMITTED" | "ACCEPTED" | "DECLINED" | "CANCELLED" | null;
  "run_id": string;
  "seen_by": string[];
  "signal_id": string;
  "topic": string;
  "why_not": string | null;
}

export interface SignalPrice {
  "exchange_time": UtcTimestamp;
  "price": string;
  "test": boolean;
}

export interface SignalRecall {
  "brand_id"?: string | null;
  "reason": string;
  "version": number;
}

export interface SignalRef {
  "run_id": string;
  "signal_id": string;
}

export interface SignalSource {
  "looked_on": string;
  "title": string;
  "url": string;
}

export interface SignalStep {
  "at": UtcTimestamp;
  "event": string;
  "label": string;
  "person": string | null;
  "reason": string | null;
  "receipt": string | null;
}

export interface SignalTexts {
  "analysis": string;
  /** what ends the idea */
  "invalidation": string;
  /** what is not known, and why the confidence is what it is */
  "uncertainty": string;
}

export interface SignalVersion {
  "brand_id"?: string | null;
  "version": number;
}

export interface SignalWords {
  "language": string;
  "sha256": string;
  "text": string;
}

export interface SigningKey {
  "key": string;
  "target_id": string;
}

export interface SignoffEntry {
  "approver_id": string;
  "asset_hash": string;
  "capacity": "content" | "financial";
  "content_version": number;
  "decision": "approve" | "reject";
  "expires_at": string;
  "human": boolean;
  "signed_at": string;
  "signoff_id": string;
}

export interface SignoffRequirement {
  "client_regulated": boolean;
  "collected": number;
  "financial_collected": boolean;
  "financial_review_required": boolean;
  "human_required": boolean;
  "legacy_single_record": boolean;
  "min_signers": number;
  "missing": string[];
  "policy": string;
  "policy_source": string;
  /** who else has to sign before it can be approved for publication or released */
  "publication_missing": string[];
  "regulated_content": boolean;
  "run_min_approvers": number | null;
  "satisfied": boolean;
  "signers": RequirementSigner[];
}

export interface SignoffsOut {
  "approval_id": string;
  "asset_hash": string | null;
  "content_version": number;
  "decision": string;
  "history": SignoffEntry[];
  /** why somebody limited to one property may not change it; empty: it is theirs, or they are not limited */
  "not_yours": string | null;
  "publish_authorization": PublishAuthorizationView;
  "requirement": SignoffRequirement;
  "synthetic": true;
}

export interface SignupAnswers {
  "about"?: string | null;
  "language"?: string | null;
  "platforms"?: string[] | null;
  "proof"?: string | null;
  "timezone"?: string | null;
  "words_to_avoid"?: string[] | null;
  "words_to_use"?: string[] | null;
}

export interface SignupDecision {
  "accounts_proved"?: boolean;
  "approve": boolean;
  "client_id"?: string | null;
  "person_name": string;
  "reason": string;
}

export interface SignupIn {
  "about": string;
  "agreed": boolean;
  "brand_name": string;
  "company": string;
  "contact_email": string;
  "contact_name": string;
  "language"?: string | null;
  "plan_id"?: string | null;
  "platforms"?: string[];
  /** how the applicant can show that the accounts are its own */
  "proof": string;
  "timezone"?: string | null;
  "website"?: string | null;
  "words_to_avoid"?: string[];
  "words_to_use"?: string[];
}

export interface SignupInvitation {
  "client_id": string;
  "email": string;
  "expires_at": string;
  "invitation_id": string;
  /** shown once; null when the invitation was made before */
  "token": string | null;
}

export interface SignupItem {
  "accounts_proved": boolean | null;
  "answers": SignupAnswers;
  "brand_name": string;
  "client_id": string | null;
  "company": string;
  "contact_email": string | null;
  "contact_name": string | null;
  "created_at": string;
  "decided_at": string | null;
  "decided_by": string | null;
  "decision_reason": string | null;
  "person_name": string | null;
  "plan_id": string | null;
  "request_id": string;
  "state": "waiting" | "approved" | "refused";
  "suggested_client_id": string | null;
  "website": string | null;
}

export interface SignupLook {
  "request_id": string;
  "secret": string;
}

export interface SignupOffer {
  "open": boolean;
  "plans": OfferedPlan[];
}

export interface SignupQueue {
  "invitation"?: SignupInvitation | null;
  "items": SignupItem[];
  "open": boolean;
}

export interface SignupReceipt {
  "request_id": string;
  /** shown once; it opens the state of this application */
  "secret": string;
  "state": "waiting";
}

export interface SignupState {
  "created_at": string;
  "decided_at": string | null;
  "reason": string | null;
  "request_id": string;
  "state": "waiting" | "approved" | "refused";
}

export interface SinceChange {
  "approved_before_pct": number | null;
  "approved_pct": number | null;
  "reviewed": number;
  "reviewed_before": number;
  "state": "not_enough_runs" | "as_good" | "fewer_approved";
}

export interface SlideLayout {
  "background": string;
  "elements": LayoutElement[];
  "layout_sha256": string;
  "slide_no": number;
}

export interface SmokePlanRequestOut {
  "complexity": string;
  "indicative": Record<string, string | null>;
  "max_output_units": number;
  "model_id": string | null;
  "operation": string;
  "rate_source": string | null;
  "refused": string | null;
  "worst_case_microcredits": number | null;
}

export interface SourceBulkCreate {
  "sources": SourceCreate[];
}

export interface SourceBulkResult {
  "count": number;
  "created": (Record<string, unknown>)[];
}

export interface SourceCreate {
  "ai_use"?: "allowed" | "refused" | null;
  "ai_use_note"?: string | null;
  "backfill_days"?: number;
  "collector"?: "fixture" | "manual" | "rss" | "youtube_api" | "website_fetch" | null;
  "competitor_ids"?: string[];
  "config"?: Record<string, unknown>;
  "fetch_interval_minutes"?: number;
  "name": string;
  "permission_basis"?: "own_property" | "public_api_terms" | "licensed" | "client_supplied" | null;
  "retention_days"?: number;
  "sandbox_interval_seconds"?: 30 | 60 | null;
  "source_type": "rss_feed" | "api_endpoint" | "social_account" | "web_page" | "document" | "manual_entry" | "competitor_feed" | "industry_report" | "regulatory_filing" | "news_aggregator" | "podcast" | "newsletter" | "financial_data" | "market_data" | "custom" | "website" | "youtube_channel" | "whatsapp_channel";
  "url"?: string | null;
}

export interface SourceFreshnessRef {
  "freshness": string;
  "name": string;
  "source_id": string;
  "source_type": string;
  "status": string;
}

export interface SourceHealthList {
  "generated_at": string;
  "label": string;
  "level": string;
  "sources": SourceHealthRow[];
  "tenant_id": string;
}

export interface SourceHealthRow {
  "collector": string;
  "competitor_label"?: string | null;
  "consecutive_failures": number;
  "freshness": string;
  "last_collected_at"?: string | null;
  "last_error_code"?: string | null;
  "name": string;
  "newest_item_at"?: string | null;
  "next_retry_at"?: string | null;
  "reliability": SourceReliability;
  "source_id": string;
  "source_type": string;
  "status": string;
}

export interface SourceOut {
  "backfill_days": number;
  "brand_id": string;
  "collector": string;
  "config"?: Record<string, unknown> | null;
  "created_at": UtcTimestamp;
  "error_count"?: number | null;
  "feed"?: FeedState | null;
  "fetch_interval_minutes"?: number | null;
  "freshness": string;
  "last_collected_at"?: UtcTimestamp | null;
  "name": string;
  "permission_basis"?: string | null;
  "retention_days": number;
  "sandbox_interval_seconds"?: number | null;
  "schedule_error"?: string | null;
  "schedule_state": string;
  "schedule_synced_at"?: UtcTimestamp | null;
  "source_id": string;
  "source_type": string;
  "status": string;
  "synthetic": boolean;
  "tenant_id": string;
  "updated_at": UtcTimestamp;
  "url"?: string | null;
}

export interface SourceReliability {
  "basis": string;
  "components": Record<string, number | null>;
  "missing": string[];
  "score"?: number | null;
  "weights": Record<string, number>;
}

export interface SourceRevokeResult {
  "already_revoked": boolean;
  "items_revoked": number;
  "knowledge_revoked": number;
  "raw_evidence_deleted": number;
  "schedule_state": string;
  "signals_expired": number;
  "source_id": string;
  "status": string;
}

export interface SourceSave {
  /** false: a draft that counts for nothing */
  "confirm": boolean;
  "ends_on"?: string | null;
  "full_name"?: string | null;
  "value": PriceSource;
}

export interface SourceUpdate {
  "backfill_days"?: number | null;
  "collector"?: "fixture" | "manual" | "rss" | "youtube_api" | "website_fetch" | null;
  "config"?: Record<string, unknown> | null;
  "fetch_interval_minutes"?: number | null;
  "name"?: string | null;
  "permission_basis"?: "own_property" | "public_api_terms" | "licensed" | "client_supplied" | null;
  "retention_days"?: number | null;
  "sandbox_interval_seconds"?: 0 | 30 | 60 | null;
  "status"?: "active" | "paused" | "revoked" | "pending_review" | null;
  "url"?: string | null;
}

export interface SpecialistAdvice {
  "asked_at": string;
  "asked_by": string | null;
  "chosen_because": string;
  "execution_id": string;
  "good": string[];
  "missing": string[];
  "problems": string[];
  "result": "fine" | "could_be_better" | "problem" | "no_answer";
  "specialist": string;
}

export interface SpendLimitView {
  "daily_max_microcredits"?: number | null;
  "max_microcredits"?: number | null;
  "per_request_max_microcredits"?: number | null;
  "per_run_max_microcredits"?: number | null;
  "state": "APPROVED" | "NONE";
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

export interface SpendingApproval {
  "automation_id": string | null;
  "automation_name"?: string | null;
  "brand_id": string | null;
  "created_at": UtcTimestamp;
  "expires_at": UtcTimestamp | null;
  /** set aside for pieces that are being made */
  "held_microcredits": number;
  "human_name": string;
  "human_role": string;
  "left_microcredits": number;
  "max_microcredits": number | null;
  "per_run_max_microcredits": number | null;
  "period": "day" | "week" | "month" | "total" | null;
  "provider_id": string | null;
  "reason": string;
  /** ordered, the bill is not in yet */
  "reserved_microcredits": number;
  "seq": number;
  "spent_microcredits": number;
  "state": "in_force" | "used_up" | "expired" | "prices_changed" | "ended";
  /** may have been charged; nobody knows yet */
  "unclear_microcredits": number;
}

export interface SpendingAutomation {
  "automation_id": string;
  "name": string;
}

export interface SpendingAutomationChoice {
  "automation_id": string;
  "name": string;
}

export interface SpendingBrandChoice {
  "automations": SpendingAutomationChoice[];
  "brand_id": string;
  "name": string;
  "pieces": SpendingPieceChoice[];
  "properties": SpendingPropertyChoice[];
}

export interface SpendingBudget {
  "automation_id": string | null;
  "client_brand_id": string | null;
  "client_id": string | null;
  "client_property_id": string | null;
  "created_at": UtcTimestamp;
  "ends_at": UtcTimestamp | null;
  /** set aside for pieces that are being made */
  "held_microcredits": number;
  "human_name": string;
  "label": string;
  "left_microcredits": number;
  "max_microcredits": number;
  "paused": boolean;
  "per_piece_max_microcredits": number | null;
  "per_run_max_microcredits": number | null;
  "per_video_max_microcredits": number | null;
  "period": "day" | "week" | "month" | "custom" | "once";
  "period_end": UtcTimestamp | null;
  "period_start": UtcTimestamp;
  "provider_id": string | null;
  "reason": string;
  /** ordered, the bill is not known yet */
  "reserved_microcredits": number;
  "scope": "global" | "provider" | "client" | "brand" | "property" | "automation" | "workflow" | "task";
  "seq": number;
  "spent_microcredits": number;
  "starts_at": UtcTimestamp | null;
  "state": "active" | "reached" | "paused" | "over" | "planned";
  "task_id": string | null;
  /** ordered, and nobody knows yet whether it was charged; counts as spent */
  "unclear_microcredits": number;
  "used_percent": number;
  "version": number;
  "warn_percents": number[];
  "workflow_kind": string | null;
}

export interface SpendingBudgetLoosen {
  /** the code from ./dev.sh paid-starts code; not needed on a server */
  "code"?: string | null;
  /** CONTINUE or REMOVE */
  "confirmation": string;
  "full_name": string;
  "reason": string;
}

export interface SpendingBudgetPause {
  "reason": string;
}

export interface SpendingBudgetSet {
  "automation_id"?: string | null;
  "brand_id"?: string | null;
  "client_id"?: string | null;
  /** the code from ./dev.sh paid-starts code; not needed on a server */
  "code"?: string | null;
  /** the amount in USD typed again; needed when more money is allowed */
  "confirmation"?: string | null;
  /** its last day (UTC); absent: it begins again with each period */
  "ends_on"?: string | null;
  /** needed when more money is allowed */
  "full_name"?: string | null;
  "max_microcredits": number;
  /** the most one piece may cost of it; absent: no own limit */
  "per_piece_max_microcredits"?: number | null;
  /** the same for one run of an automation */
  "per_run_max_microcredits"?: number | null;
  /** the same for one video */
  "per_video_max_microcredits"?: number | null;
  "period": "day" | "week" | "month" | "custom" | "once";
  "property_id"?: string | null;
  "provider_id"?: "openai" | "elevenlabs" | "heygen" | "cloudinary" | null;
  "reason": string;
  "scope": "global" | "provider" | "client" | "brand" | "property" | "automation" | "workflow" | "task";
  /** its first day (UTC); only for the period custom */
  "starts_on"?: string | null;
  /** one single piece that is being made; its period is once */
  "task_id"?: string | null;
  /** the version that was shown; 0: there is no budget for this now */
  "version": number;
  /** 1 to 99; a warning once for each in a period */
  "warn_percents"?: number[];
  "workflow_kind"?: "whatsapp" | "shorts" | "longform" | "static" | "carousel" | "article" | null;
}

export interface SpendingBudgetValues {
  "ends_at": UtcTimestamp | null;
  "max_microcredits": number;
  "paused": boolean;
  "per_piece_max_microcredits": number | null;
  "per_run_max_microcredits": number | null;
  "per_video_max_microcredits": number | null;
  "starts_at": UtcTimestamp | null;
  "warn_percents": number[];
}

export interface SpendingBudgetsOut {
  "budgets": SpendingBudget[];
  /** what the owner or the two people of this server approved, for everything ever ordered; no budget raises it */
  "ceilings": SpendingCeilings;
  "code_needed": boolean;
  "command": string | null;
  "may_raise": boolean;
  "not_set": string[];
  "now": UtcTimestamp;
  "options": SpendingOptions;
  "server": boolean;
  /** emergency stops that are on */
  "stops": SpendingStop[];
  "totals": SpendingPeriodTotals[];
  "waiting": SpendingWait[];
  "why_not": string | null;
}

export interface SpendingCeilings {
  "elevenlabs_microcredits": number;
  "heygen_microcredits": number;
  "openai_microcredits": number;
  "total_microcredits": number;
}

export interface SpendingChoice {
  "id": string;
  "name": string;
}

export interface SpendingClientChoice {
  "brands": SpendingBrandChoice[];
  "client_id": string;
  "name": string;
}

export interface SpendingDecision {
  "after": SpendingBudgetValues | null;
  "before": SpendingBudgetValues | null;
  "change": "set" | "raised" | "lowered" | "changed" | "paused" | "continued" | "removed";
  "created_at": UtcTimestamp;
  "human_name": string;
  "label": string;
  "more_money": boolean;
  "period": "day" | "week" | "month" | "custom" | "once";
  "reason": string;
  "scope": "global" | "provider" | "client" | "brand" | "property" | "automation" | "workflow" | "task";
  "seq": number;
  "version": number;
}

export interface SpendingHistory {
  "items": SpendingDecision[];
  "next_before": number | null;
}

export interface SpendingInForce {
  "budget": boolean;
  "standing": number;
}

export interface SpendingMissing {
  "code": string;
  "detail": string;
  "provider_id": string | null;
  /** who can give what is missing */
  "who": string;
}

export interface SpendingNamedSums {
  /** set aside for pieces that are being made */
  "held_microcredits": number;
  "id": string;
  "name": string;
  /** ordered, the bill is not known yet */
  "reserved_microcredits": number;
  "spent_microcredits": number;
  /** ordered, and nobody knows yet whether it was charged; counts as spent */
  "unclear_microcredits": number;
}

export interface SpendingOptions {
  "clients": SpendingClientChoice[];
  "providers": SpendingChoice[];
  "workflows": SpendingChoice[];
}

export interface SpendingOtherDecision {
  "change": "stopped" | "released" | "prices_set" | "prices_removed";
  "created_at": UtcTimestamp;
  "human_name": string;
  "name": string;
  "provider_id": string | null;
  "reason": string;
  "tolerance_percent": number | null;
}

export interface SpendingOtherDecisions {
  "items": SpendingOtherDecision[];
}

export interface SpendingPastPeriod {
  "max_microcredits": number | null;
  "period_end": UtcTimestamp | null;
  "period_start": UtcTimestamp;
  "used_microcredits": number;
}

export interface SpendingPastPeriods {
  "items": SpendingPastPeriod[];
}

export interface SpendingPeriodTotals {
  "clients": SpendingNamedSums[];
  /** set aside for pieces that are being made */
  "held_microcredits": number;
  "period": "day" | "week" | "month";
  "period_end": UtcTimestamp;
  "period_start": UtcTimestamp;
  "providers": SpendingNamedSums[];
  /** ordered, the bill is not known yet */
  "reserved_microcredits": number;
  "spent_microcredits": number;
  /** real orders that belong to no client: tests of the owner and evaluation */
  "tests": SpendingSums;
  /** ordered, and nobody knows yet whether it was charged; counts as spent */
  "unclear_microcredits": number;
  "workflows": SpendingNamedSums[];
}

export interface SpendingPieceChoice {
  "name": string;
  "task_id": string;
}

export interface SpendingPropertyChoice {
  "name": string;
  "property_id": string;
}

export interface SpendingStop {
  "at": UtcTimestamp;
  "by": string;
  "name": string;
  "provider_id": string | null;
  "reason": string;
}

export interface SpendingStopRelease {
  /** the code from ./dev.sh paid-starts code; not needed on a server */
  "code"?: string | null;
  /** RELEASE */
  "confirmation": string;
  "full_name": string;
  /** absent: everything */
  "provider_id"?: "openai" | "elevenlabs" | "heygen" | "cloudinary" | null;
  "reason": string;
}

export interface SpendingStopSet {
  /** absent: everything */
  "provider_id"?: "openai" | "elevenlabs" | "heygen" | "cloudinary" | null;
  "reason": string;
}

export interface SpendingStopped {
  "at": UtcTimestamp;
  "by": string;
  "reason": string;
}

export interface SpendingSums {
  /** set aside for pieces that are being made */
  "held_microcredits": number;
  /** ordered, the bill is not known yet */
  "reserved_microcredits": number;
  "spent_microcredits": number;
  /** ordered, and nobody knows yet whether it was charged; counts as spent */
  "unclear_microcredits": number;
}

export interface SpendingWait {
  "client": string;
  "kind": string;
  "reasons": string[];
  "since": UtcTimestamp;
}

export interface Stage {
  "asset_active"?: boolean | null;
  "asset_ref": string;
  "commercial"?: boolean;
  "disclosed"?: boolean;
  "exit_available"?: boolean;
  "library_approved"?: boolean;
  "next_stage_ids"?: string[];
  "requires_signup_to_continue"?: boolean;
  "stage_id": string;
  "theme"?: string | null;
  "uses_identity_inference"?: boolean;
  "video_id"?: string | null;
}

export interface StageDef {
  "index": number;
  "key": string;
  "name": string;
}

export interface StageOfStep {
  "finished_at": string | null;
  "id": string;
  "label": string;
  "reason": string | null;
  "started_at": string | null;
  "state": "not_started" | "queued" | "running" | "waiting_dependency" | "waiting_approval" | "completed" | "failed" | "retrying" | "held" | "skipped" | "cancelled";
}

export interface StageOut {
  "artifacts": string[];
  "cost"?: Record<string, unknown>;
  "duration_ms"?: number | null;
  "error"?: Record<string, unknown> | null;
  "evidence": Record<string, unknown>;
  "finished_at": string | null;
  "index": number;
  "inputs"?: string[];
  "key": string;
  "media": (Record<string, unknown>)[];
  "name": string;
  "outputs"?: string[];
  "provenance": Record<string, unknown>;
  "reason": string;
  "started_at": string | null;
  "status": "PENDING" | "PASS" | "HELD" | "BLOCKED" | "FAILED" | "WAITING" | "NOT_APPLICABLE";
}

export interface StagingAuthorizationCreate {
  "allowed_models": string[];
  "evidence_ref": string;
  "expires_at": UtcTimestamp;
  "provider_id"?: "openai";
}

export interface StagingControlCreate {
  "reason": string;
}

export interface StagingControlResult {
  "action": "AUTHORIZE" | "REVOKE" | "SHUTDOWN" | "RESUME" | "CORRECTION";
  "actor_id": string;
  "recorded_at": string;
  "seq": number;
  "synthetic"?: boolean;
  "tenant_id": string;
}

export interface StagingCorrectionCreate {
  "corrects_seq": number;
  "cost_microcredits": number | null;
  "evidence_ref": string;
  "input_units"?: number | null;
  "output_units"?: number | null;
  "reason": string;
}

export interface StagingEvalReadiness {
  "approved_cap_microcredits": number;
  "checked_at": string;
  "missing": GateItemOut[];
  "proposed_initial_cap_usd": string;
  "purposes": PurposeRouteOut[];
  "ready_for_real_run": boolean;
  "real_calls_total": number;
  "real_execution": "DISABLED" | "ENABLED";
  "sdk": Record<string, string>;
  "synthetic"?: true;
  "tasks": TaskRouteOut[];
  "warnings": string[];
}

export interface StagingEvalReportList {
  "items": EvalReportSummary[];
  "synthetic"?: true;
}

export interface StagingEvalRunCreate {
  "inputs"?: Record<string, unknown> | null;
  "max_microcredits"?: number | null;
  "mode"?: "mock" | "real";
  "task_kinds"?: string[] | null;
}

export interface StagingRevokeCreate {
  "provider_id"?: "openai";
  "reason": string;
}

export interface StagingSmokePlan {
  "approved_cap_microcredits": number;
  "indicative_note": string;
  "indicative_status": "DOCS_READ_UNVERIFIED";
  "indicative_upper_bound_usd": string | null;
  "kind": "smoke_plan";
  "local_checks_pass": boolean;
  "network_calls": 0;
  "proposed_initial_cap_usd": string;
  "refusals": string[];
  "request_count": number;
  "requests": SmokePlanRequestOut[];
  "run_id": string;
  "worst_case_status": "KNOWN" | "UNKNOWN";
  "worst_case_total_microcredits": number | null;
}

export interface StagingUsageSummary {
  "billing_scope": "NON_BILLABLE";
  "commercial_billing": "OFF";
  "corrected_requests": number;
  "input_units": number;
  "items": (Record<string, unknown>)[];
  "output_units": number;
  "purpose": string;
  "records": number;
  "requests": number;
  "reserved_open_microcredits": number;
  "settled_cost_microcredits": number;
  "uncertain_request_keys": string[];
  "variance_microcredits": number;
  "window_end": string;
  "window_start": string;
}

export interface StandingAllow {
  "automation_id": string;
  "brand_id": string;
  /** the code from ./dev.sh paid-starts code; not needed on a server */
  "code"?: string | null;
  /** after so many days it ends by itself; absent: it has no end */
  "days"?: number | null;
  "full_name": string;
  "max_microcredits": number;
  /** the most one piece may cost of it */
  "per_run_max_microcredits": number;
  "reason": string;
  /** the client; needed for a platform administrator only */
  "tenant_id"?: string | null;
}

export interface StandingRole {
  "account": string | null;
  "duty": "builder" | "first_check" | "second_check" | "release_go";
  "looked_at": UtcTimestamp | null;
  "person_name": string | null;
  "since": UtcTimestamp | null;
  "state": "open" | "active" | "suspended";
  "title": string;
  "why": string[];
}

export interface StandingRoleIn {
  "accept": boolean;
  /** only to appoint: an account of the platform's team */
  "account"?: string | null;
  "action": "appoint" | "confirm" | "withdraw";
  /** who decides this */
  "own_name": string;
  /** only to appoint */
  "person_name"?: string | null;
}

export interface StandingRoleList {
  "duties": StandingRole[];
  /** false: people are named for each release, as before */
  "in_force": boolean;
  "people": string[];
}

export interface StartingFigures {
  "metrics": Record<string, number | null>;
  /** comparable pieces that went out before; 0: there are no starting figures */
  "pieces": number;
}

export interface StateCount {
  "count": number;
  "state": "not_started" | "queued" | "running" | "waiting_dependency" | "waiting_approval" | "completed" | "failed" | "retrying" | "held" | "skipped" | "cancelled";
}

export interface StatusCount {
  "count": number;
  "status": string;
}

export interface StatusIn {
  "expected_version": number;
  "status": "active" | "paused" | "archived";
}

export interface StatusUpdate {
  "reason": string;
  "status": "active" | "suspended" | "disabled";
}

export interface Step {
  "after"?: string[];
  "due": string;
  "goal": string;
  "metric": "views" | "impressions" | "reach" | "likes" | "comments" | "shares" | "saves" | "clicks" | "subscribers_gained" | "watch_time_minutes" | "average_view_duration" | "engagement_rate" | "click_through_rate" | "reactions" | "replies";
  "owner": string;
  "target"?: number | null;
  "title": string;
}

export interface StepAgent {
  "capability": string | null;
  "capability_id": string | null;
  "role": string | null;
  "role_id": string | null;
}

export interface StepApproval {
  "approval_id": string;
  "approver": string | null;
  "decision": string | null;
  "note": string | null;
  "revoked": boolean;
}

export interface StepAsset {
  "in_content"?: boolean;
  "media_status"?: MediaStatus | null;
  "mime_type": string | null;
  "role": string | null;
  "sha256": string;
  "synthetic": boolean;
}

export interface StepConflict {
  "evidence": string;
  "text": string;
}

export interface StepCost {
  "actual_microcredits": number | null;
  "basis": string | null;
  "estimated_bound_microcredits": number | null;
  "provider_requests": number;
  "real_requests": number;
  "reserved_units": number | null;
  "used_units": number | null;
}

export interface StepDecision {
  "rejected": RejectedRoute[];
  "restrictions": string[];
  "selected_because": string[];
}

export interface StepDone {
  "at": string;
  "by": string;
  "evidence": string;
  "result": number | null;
}

export interface StepEntry {
  "author_id": string;
  "created_at": string;
  "entry_id": string;
  /** may this signed-in person approve (confirm, activate) this record now */
  "may_decide"?: boolean;
  "status": "ACTIVE" | "PENDING_REVIEW" | "REJECTED";
  "value": StepValue;
  /** why not: nothing waits for a decision (NOT_OPEN), another role decides (ROLE), it is this person's own work, also under another account (OWN_WORK), this person started the check that proposed it (STARTED_REPAIR), the account is not connected (NOT_CONNECTED), its test did not pass (NOT_READY), it does not belong to the property this person is limited to (OTHER_PROPERTY) */
  "why_not"?: "NOT_OPEN" | "ROLE" | "OWN_WORK" | "STARTED_REPAIR" | "NOT_CONNECTED" | "NOT_READY" | "OTHER_PROPERTY" | null;
}

export interface StepFigures {
  "clicks": number;
  "how": "reported" | "by_hand";
  "results": number;
}

export interface StepGroup {
  "figures": StepFigures[];
  "label": string;
  "measured": number;
  "pieces": number;
  "purpose": "none" | "resource" | "comparison" | "inquiry" | "registration" | "follow";
}

export interface StepItem {
  "agent_role": string;
  "error_code"?: string | null;
  "finished_at"?: UtcTimestamp | null;
  "started_at"?: UtcTimestamp | null;
  "status": string;
  "step": string;
}

export interface StepMarkIn {
  "brand_id": string;
  "done": boolean;
  /** what shows it, or why it is open again */
  "evidence": string;
  "ref": string;
  "result"?: number | null;
  "tenant_id"?: string | null;
}

export interface StepPiece {
  "content_id": string;
  "entry": StepEntry | null;
  "figures": StepFigures[] | null;
  "format": string | null;
  "platform": "whatsapp" | "youtube";
  "says": string | null;
  "title": string;
}

export interface StepProvider {
  "mode": "real" | "simulated" | "none";
  "uses"?: ProviderUse[];
}

export interface StepRequest {
  "asset_sha256": string | null;
  "cost_microcredits": number | null;
  "cost_status": string | null;
  "engine": string | null;
  "finished_at": string | null;
  "model": string | null;
  "need_id": string;
  "note": string | null;
  "passed_over": PassedOver[];
  "provider": string;
  "real": boolean;
  "reasons": string[];
  "reserved_microcredits": number | null;
  "role": string;
  "started_at": string | null;
  "state": "queued" | "running" | "completed" | "held" | "failed" | "skipped";
  "units": number | null;
}

export interface StepSource {
  "key": string | null;
  "references": string[];
  "source": string | null;
  "status": string | null;
  "trust": string | null;
}

export interface StepValue {
  "account_id"?: string | null;
  "destination"?: string | null;
  "need": string;
  "notice"?: string | null;
  "purpose": "none" | "resource" | "comparison" | "inquiry" | "registration" | "follow";
  "step"?: string | null;
  "where"?: "text" | "description" | "spoken" | null;
  "words"?: string | null;
}

export interface StepWord {
  "key": string;
  "label": string;
}

export interface StillMissing {
  "code": string;
  "what": string;
  "who": string;
}

export interface StillNeeded {
  "count": number;
  "kind": "steps" | "abilities" | "duties" | "waited_for" | "in_charge" | "misfit" | "took_over" | "runs" | "trials";
  /** release: only a new version of the program moves it; here: people do it in the application */
  "moved_by": "release" | "here";
  "text": string;
  /** steps, abilities or roles by name; for runs and trials the clients */
  "which": string[];
}

export interface StopAffected {
  "publications": number;
  /** runs in progress: they finish the step they are in, then wait */
  "running": number;
  /** active schedules: their slots are skipped during a stop */
  "schedules": number;
  "waiting": number;
}

export interface StopEndIn {
  "reason": string;
}

export interface StopEnded {
  "handed_back": HandedBack;
  "pause_id": string;
  "resumed_at": string;
}

export interface StopIn {
  "brand_id"?: string | null;
  /** what the client may read */
  "client_message"?: string | null;
  /** ALL, or the id of the client or brand that is stopped */
  "confirm": string;
  "level": "global" | "tenant" | "brand";
  "reason": string;
  "tenant_id"?: string | null;
}

export interface StopPreview {
  "affected": StopAffected;
  "brand_id": string | null;
  "level": "global" | "tenant" | "brand";
  "tenant_id": string | null;
}

export interface StoppedPiece {
  "content_id": string;
  "label": string;
  "next_step": string | null;
  "reason": string;
  "status": "held" | "failed" | "cancelled";
}

export interface StoreLimits {
  "created_at": string;
  "expires_at": string | null;
  "max_file_bytes": number;
  "max_total_bytes": number;
  "max_uploads": number;
}

export interface StoreProblem {
  "code": string;
  "text": string;
}

export interface StoredAsset {
  "brand_id": string;
  "byte_size": number;
  "duplicate"?: boolean;
  "info": MediaInfo;
  "label"?: string;
  "provenance": Provenance_Output;
  "sha256": string;
  "tenant_id": string;
}

export interface Storyboard {
  "fps": number;
  "frame": unknown[];
  "qa_invalidated"?: boolean;
  "scenes": Scene[];
  "storyboard_id": string;
  "version"?: number;
}

export interface StoryboardDirection {
  "audience": string | null;
  "cta": string | null;
  "disclosures": string[];
  "hook": string | null;
  "motion": string | null;
  "narrative": string | null;
  "objective": string | null;
  "presenter": string | null;
  "prohibited": string[];
  "setting": string | null;
  "visual_concept": string | null;
}

export interface StoryboardOutput {
  "checks": Record<string, boolean>;
  "destination_profile": string;
  "duration_s": number;
  "frame": Record<string, number>;
  "safe_area_px": Record<string, number>;
  "shots": Shot[];
  "storyboard_sha256": string;
  "style_notes": string[];
  "third_party_media": string[];
}

export interface StoryboardPresenter {
  "framing": string | null;
  "position": string | null;
  "seconds": number | null;
  "visible": boolean | null;
}

export interface StoryboardRelevance {
  "note": string | null;
  "ok": boolean;
  "reasons": string[];
  "score": number | null;
}

export interface StoryboardScene {
  "background": string | null;
  "carried_by": string | null;
  "end_s": number | null;
  "foreground": string | null;
  "narration": string | null;
  "objective": string | null;
  "presenter": StoryboardPresenter | null;
  "relevance": StoryboardRelevance | null;
  "scene_id": string;
  "shots": StoryboardShot[];
  "start_s": number | null;
  "subject": string | null;
  "transition": string | null;
  "words": string | null;
}

export interface StoryboardShot {
  "end_s": number | null;
  "kind": string | null;
  "motion": string | null;
  "start_s": number | null;
  "words": string | null;
}

export interface Strategy {
  "assumptions"?: string[];
  "audience": string;
  "avoid"?: string[];
  "branded_share"?: number | null;
  "channels": Rhythm[];
  "goals": string[];
  "kpis"?: Kpi[];
  "languages": ("en" | "hi")[];
  "pillars": Pillar[];
  "steps"?: Step[];
  "tone"?: string[];
}

export interface StrategyBasis {
  "from": string;
  "refs": string[];
}

export interface StrategyCan {
  "decide": boolean;
  "edit": boolean;
  "submit": boolean;
  "withdraw": boolean;
}

export interface StrategyDecisionIn {
  "approve": boolean;
  "brand_id": string;
  "note"?: string | null;
  "tenant_id"?: string | null;
}

export interface StrategyDraftIn {
  "brand_id": string;
  "from_proposal"?: boolean;
  "strategy": Strategy;
  "tenant_id"?: string | null;
  "valid_from"?: string | null;
  "valid_to"?: string | null;
}

export interface StrategyOverview {
  "brand_id": string;
  "can_write": boolean;
  "in_force": string | null;
  /** the steps of the version in force */
  "next_steps": PlanStep[];
  "note": string;
  "planned_items": number;
  /** who can be given a step; empty for a reader */
  "team": PlanPerson[];
  "tenant_id": string;
  "used_by_runs": number;
  "versions": StrategyVersion[];
}

export interface StrategyProposal {
  "basis": Record<string, StrategyBasis>;
  "brand_id": string;
  "is_proposal": true;
  "note": string;
  "open": Record<string, string>;
  "suggested": Record<string, unknown>;
  "tenant_id": string;
  "valid_from": string;
  "valid_to": string;
}

export interface StrategyRow {
  "brand_id": string;
  "brand_name": string;
  "client_name": string;
  "in_force_version": number | null;
  "latest_status": "DRAFT" | "SUBMITTED" | "APPROVED" | "REJECTED" | "WITHDRAWN" | null;
  "latest_version": number | null;
  "tenant_id": string;
  "valid_to": string | null;
}

export interface StrategyRows {
  "items": StrategyRow[];
}

export interface StrategyTargetIn {
  "brand_id": string;
  "tenant_id"?: string | null;
}

export interface StrategyVersion {
  "basis": Record<string, unknown>;
  "brand_id": string;
  "can": StrategyCan;
  "created_at": string;
  "created_by": string;
  "decided_at": string | null;
  "decided_by": string | null;
  "decision_note": string | null;
  "edited_by": string;
  "expired": boolean;
  /** what the plan leaves open */
  "gaps": string[];
  "payload": Strategy;
  "payload_sha256": string;
  "ref": string;
  "source": "person" | "proposal";
  "status": "DRAFT" | "SUBMITTED" | "APPROVED" | "REJECTED" | "WITHDRAWN";
  "strategy_id": string;
  "submitted_at": string | null;
  "tenant_id": string;
  "updated_at": string;
  "valid_from": string | null;
  "valid_to": string | null;
  "version": number;
  "waits_for": string | null;
}

export interface StudioAsk {
  "account_id"?: string | null;
  "audience"?: string | null;
  "automation_id"?: string | null;
  "brand_id": string;
  "category"?: string | null;
  "content_format"?: string;
  "language"?: "en" | "hi";
  "max_microcredits"?: number | null;
  "preferences"?: StudioChanges | null;
  /** null: the settings and the format decide */
  "presenter"?: boolean | null;
  "seconds"?: number | null;
  /** false: only people with everything real generation needs are taken */
  "simulated"?: boolean;
}

export interface StudioBalance {
  "allowed": number;
  /** reserved by open orders of ours */
  "held": number;
  "left": number;
  "read_at": UtcTimestamp;
  /** used by finished orders of ours since then */
  "spent_since": number;
  /** as the account said at read_at */
  "used": number;
}

export interface StudioCandidate {
  "engines": string[];
  "gender"?: string | null;
  "name": string;
  "needed_for_real": StudioNote[];
  "person_id": string;
  "points": number;
  "provider_id": string;
  "reasons": string[];
  "rights": string;
  /** a voice that its provider is going to end, with the day */
  "warning"?: string | null;
}

export interface StudioCatalogueState {
  /** ElevenLabs speech credits; null: nobody has read them yet */
  "credits": StudioBalance | null;
  "lists": StudioListState[];
  "readings": StudioReading[];
  "switch": StudioSwitch;
}

export interface StudioChanges {
  "avatar"?: string | null;
  "broll"?: string | null;
  "delivery"?: string | null;
  "mode"?: string | null;
  "motion"?: string | null;
  "narration"?: string | null;
  "pace"?: string | null;
  "pictures"?: string | null;
  "presenter"?: string | null;
  "presenter_audio"?: string | null;
  "presenter_engine"?: string | null;
  "quality"?: string | null;
  "script"?: string | null;
  "speech_model"?: string | null;
  "voice_en"?: string | null;
  "voice_hi"?: string | null;
}

export interface StudioCollection {
  "avatars": number;
  "clients": string[];
  "collection_id": string;
  "description": string;
  "name": string;
  "status": "active" | "retired";
  "updated_at": UtcTimestamp;
  "version": number;
  "voices": number;
}

export interface StudioCollectionCreate {
  "add"?: StudioPersonRef[];
  "clients"?: string[];
  "description"?: string;
  "name": string;
}

export interface StudioCollectionUpdate {
  "add"?: StudioPersonRef[];
  /** the whole list; null leaves it unchanged */
  "clients"?: string[] | null;
  "description"?: string | null;
  "expected_version": number;
  "name"?: string | null;
  "remove"?: StudioPersonRef[];
  "retire"?: boolean | null;
}

export interface StudioCollections {
  "items": StudioCollection[];
}

export interface StudioCredits {
  /** null: nobody has read the balance yet */
  "enough": boolean | null;
  /** the most speech credits this piece can use */
  "highest": number;
  /** of the provider account; for a platform administrator only */
  "left": number | null;
  "source": string;
}

export interface StudioEngine {
  "clip_seconds": number[] | null;
  "key": string;
  "label": string;
  "languages": string[] | null;
  "needed_for_real": StudioNote[];
  "note": string;
  "part": string;
  "price": StudioPrice;
  "provider_id": string;
  /** the preference that chooses it */
  "setting": string | null;
}

export interface StudioEngineChoice {
  "engine": string | null;
  "passed_over": (Record<string, string>)[];
  "provider_id": string | null;
  "reasons": string[];
}

export interface StudioEngines {
  "items": StudioEngine[];
}

export interface StudioEstimate {
  /** false: for somebody signed in for a client. No step has an amount then, and the whole amount is null unless this person may approve the client's spending */
  "amounts_visible"?: boolean;
  "assumed": string[];
  /** false: at least one price is not known, so the real total is higher */
  "complete": boolean | null;
  "credits"?: StudioCredits | null;
  "expected_microcredits": number | null;
  "expected_usd": string | null;
  "highest_microcredits": number | null;
  "highest_usd": string | null;
  "lines": StudioEstimateLine[];
  "needed_for_real": StudioNote[];
  /** parts the provider only prices 'from'; the owner states a maximum before an order */
  "not_confirmed": string[];
  "not_known": string[];
  "note": string;
  "shape": string;
  "simulated_microcredits"?: 0;
  "within_budget": boolean | null;
}

export interface StudioEstimateBody {
  "account_id"?: string | null;
  "audience"?: string | null;
  "automation_id"?: string | null;
  "b_roll"?: number | null;
  "brand_id": string;
  "category"?: string | null;
  "characters"?: number | null;
  "content_format"?: string;
  "language"?: "en" | "hi";
  "max_microcredits"?: number | null;
  "motion"?: number | null;
  "pictures"?: number | null;
  "preferences"?: StudioChanges | null;
  /** null: the settings and the format decide */
  "presenter"?: boolean | null;
  "seconds"?: number | null;
  /** false: only people with everything real generation needs are taken */
  "simulated"?: boolean;
}

export interface StudioEstimateLine {
  "engine": string | null;
  "expected_microcredits": number | null;
  "highest_microcredits": number | null;
  "label": string;
  "part": string;
  /** null: what a supplier takes is not told to a client */
  "price": StudioPrice | null;
  /** null: which company makes it is not told to a client */
  "provider_id": string | null;
  "reasons": string[];
  "requests": number;
  "unit": string | null;
  "units": number;
}

export interface StudioFavourite {
  "favourite": boolean;
  "kind": "avatar" | "voice";
  "person_id": string;
  "provider_id": "heygen" | "elevenlabs" | "mock";
}

export interface StudioFilterValue {
  "count": number;
  "value": string;
}

export interface StudioFilters {
  "filters": Record<string, StudioFilterValue[]>;
  "kind": "avatar" | "voice";
  "sorts": string[];
  "source": string;
}

export interface StudioLastTry {
  /** the next reading starts at the page where this one stopped */
  "can_go_on": boolean;
  "error_code": string | null;
  "started_at": UtcTimestamp;
  "status": "RUNNING" | "DONE" | "PARTIAL" | "FAILED";
}

export interface StudioLibraryAdd {
  /** exactly: ADD THIS VOICE TO THE ACCOUNT */
  "confirm": string;
  /** how the voice is called in the account */
  "name": string;
}

export interface StudioLibraryAdded {
  "in_voice_list": boolean;
  "voice_id": string;
}

export interface StudioLibraryVoice {
  "accent": string | null;
  "age": string | null;
  "blocked_by": StudioNote[];
  "can_be_added": boolean;
  "category": string | null;
  "description": string | null;
  "descriptive": string | null;
  "free_plan_allowed": boolean | null;
  "gender": string | null;
  "has_preview": boolean;
  "in_account": boolean;
  "language": string | null;
  "locale": string | null;
  "name": string;
  "notice_days": number | null;
  /** factor on the credits, set by the owner of the voice */
  "rate": number | null;
  "read_at": UtcTimestamp;
  "selectable": false;
  "use_case": string | null;
  "voice_id": string;
}

export interface StudioLibraryVoices {
  "items": StudioLibraryVoice[];
  "limit": number;
  "more": boolean;
  "page": number;
  "problem": StudioNote | null;
  /** stored: seen earlier; the provider was not asked or did not answer */
  "source": "provider" | "stored";
  "total": number | null;
}

export interface StudioListAge {
  "age_days": number;
  /** when the whole list was read last; null: never to its end */
  "complete_read_at": UtcTimestamp | null;
  "provider_id": string;
  /** the newest entry */
  "read_at": UtcTimestamp | null;
  /** older than 7 days; the entries stay usable */
  "stale": boolean;
}

export interface StudioListState {
  "age_days": number;
  "available": number;
  /** when the whole list was read last; null: never to its end */
  "complete_read_at": UtcTimestamp | null;
  "kind": "avatar" | "voice";
  /** a failed one changes nothing in the list */
  "last_try": StudioLastTry | null;
  "provider_id": string;
  /** the newest entry */
  "read_at": UtcTimestamp | null;
  /** older than 7 days; the entries stay usable */
  "stale": boolean;
  "total": number;
}

export interface StudioModelChoice {
  "automatic": boolean;
  "model_id": string | null;
  "passed_over": StudioModelPassedOver[];
  "reasons": string[];
}

export interface StudioModelPassedOver {
  "model_id": string;
  "reason": string;
}

export interface StudioNote {
  "code": string;
  "message": string;
}

export interface StudioOverride {
  "avatar_id"?: string | null;
  "presenter_engine"?: "avatar_6" | "avatar_3" | null;
  "reason": string;
  "speech_model"?: string | null;
  "voice_id"?: string | null;
}

export interface StudioPassedOver {
  "kind": "avatar" | "voice";
  "name": string;
  "person_id": string;
  "provider_id": string;
  "reason": string;
}

export interface StudioPeople {
  "brand_id": string | null;
  "items": StudioPerson[];
  "kind": "avatar" | "voice";
  "limit": number;
  /** how old each provider's list is */
  "lists": StudioListAge[];
  "offset": number;
  "tenant_id": string;
  "total": number;
}

export interface StudioPerson {
  "accents": string[];
  "available": boolean;
  "backgrounds": string[];
  /** why it cannot be chosen; empty when it can */
  "blocked_by": StudioNote[];
  "clothing": string[];
  "collections": string[];
  /** avatar_6 and avatar_3, as far as the provider lists them */
  "engines": string[];
  "favourite": boolean;
  /** the provider's own label */
  "gender"?: string | null;
  "group_id"?: string | null;
  "kind": "avatar" | "voice";
  "languages": string[];
  "last_seen_at"?: UtcTimestamp | null;
  "name": string;
  /** needed for real generation only; never an error in a simulated run */
  "needed_for_real": StudioNote[];
  "orientation"?: string | null;
  /** belongs to the provider account, not to the public list */
  "own": boolean;
  "person_id": string;
  /** previews our own route can deliver */
  "previews": ("image" | "video" | "audio")[];
  "provider_engines": string[];
  "provider_id": "heygen" | "elevenlabs" | "mock";
  "rights": StudioRightState;
  "selectable": boolean;
  /** words from the provider's own name and tags */
  "styles": string[];
  "tags": string[];
  "type"?: string | null;
  "voice"?: StudioVoiceFacts | null;
}

export interface StudioPersonRef {
  "kind": "avatar" | "voice";
  "person_id": string;
  "provider_id": "heygen" | "elevenlabs" | "mock";
}

export interface StudioPreferences {
  "account_id": string | null;
  "automation_id": string | null;
  "brand_id": string | null;
  "client_may": Record<string, string[]>;
  "level": "platform" | "client" | "brand" | "rule" | "channel" | "automation" | "request" | "installation" | "built_in";
  "levels": ("platform" | "client" | "brand" | "rule" | "channel" | "automation" | "request" | "installation" | "built_in")[];
  "problem": string | null;
  "settings": StudioSetting[];
  "tenant_id": string | null;
  /** of this level's own record; 0: there is none */
  "version": number;
}

export interface StudioPreferencesUpdate {
  /** only the named settings change; null: use the inherited value */
  "changes": StudioChanges;
  /** what clients may choose (platform administrator) */
  "client_may"?: Record<string, string[]> | null;
  "expected_version": number;
  "reason"?: string;
}

export interface StudioPrice {
  "expected_per_unit": number | null;
  "highest_per_unit": number | null;
  "source": string;
  /** STARTING_PRICE: the provider only says 'from'; the highest figure is our planning limit, not its price */
  "status": "VERIFIED" | "PUBLISHED" | "STARTING_PRICE" | "NOT_KNOWN" | "NO_REQUEST";
  "unit": string | null;
}

export interface StudioPronunciation {
  "created_at": UtcTimestamp;
  "created_by": string;
  /** null: in every language */
  "language": "en" | "hi" | null;
  "pronunciation_id": string;
  "spoken": string;
  "written": string;
}

export interface StudioPronunciationSet {
  "language"?: "en" | "hi" | null;
  "spoken": string;
  "written": string;
}

export interface StudioPronunciations {
  "brand_id": string;
  "items": StudioPronunciation[];
  "may_change": boolean;
  "most": number;
  "tenant_id": string;
}

export interface StudioProposal {
  "avatar"?: StudioCandidate | null;
  "candidates": Record<string, StudioCandidate[]>;
  /** how the voice speaks; null: a silent format or an older choice */
  "direction"?: Direction | null;
  "engine"?: StudioEngineChoice | null;
  "mode": "manual" | "automatic";
  /** why this speech model; null: ElevenLabs does not narrate */
  "model"?: StudioModelChoice | null;
  "narration"?: string | null;
  "needed_for_real": StudioNote[];
  "notes": string[];
  "passed_over": StudioPassedOver[];
  "presenter"?: string | null;
  "quality"?: string | null;
  "simulated": boolean;
  "speech_model"?: string | null;
  "status": "CHOSEN" | "PROPOSED" | "OVERRIDDEN";
  "voice"?: StudioCandidate | null;
}

export interface StudioReading {
  "added": number;
  "complete": boolean | null;
  "error_code": string | null;
  "finished_at": UtcTimestamp | null;
  "gone": number;
  "kind": string;
  "pages": number;
  "provider_id": string;
  "rows_read": number;
  "source": "file" | "provider";
  "started_at": UtcTimestamp;
  "started_by": string;
  "status": "RUNNING" | "DONE" | "PARTIAL" | "FAILED";
  "sync_id": string;
  "updated": number;
}

export interface StudioRecent {
  "items": StudioRecentItem[];
  "kind": "avatar" | "voice";
}

export interface StudioRecentItem {
  "last_used_at": UtcTimestamp;
  "person_id": string;
  "provider_id": string;
  /** used in simulated runs only */
  "simulated": boolean;
  "times": number;
}

export interface StudioRight {
  "brands": string[];
  "consent_ref": string | null;
  "created_at": UtcTimestamp;
  "custom": boolean;
  "decided_at"?: UtcTimestamp | null;
  "decided_by"?: string | null;
  "decision_note"?: string | null;
  "display_name": string;
  "expires_on": string;
  "in_force": boolean;
  "kind": "avatar" | "voice";
  "languages": string[];
  /** may this signed-in person approve (confirm, activate) this record now */
  "may_decide"?: boolean;
  "person_id": string;
  "provider_id": string;
  "requested_by": string;
  "right_id": string;
  "status": "REQUESTED" | "APPROVED" | "REJECTED" | "REVOKED";
  "subject": string;
  "uses": string[];
  "voice_ids": string[];
  /** why not: nothing waits for a decision (NOT_OPEN), another role decides (ROLE), it is this person's own work, also under another account (OWN_WORK), this person started the check that proposed it (STARTED_REPAIR), the account is not connected (NOT_CONNECTED), its test did not pass (NOT_READY), it does not belong to the property this person is limited to (OTHER_PROPERTY) */
  "why_not"?: "NOT_OPEN" | "ROLE" | "OWN_WORK" | "STARTED_REPAIR" | "NOT_CONNECTED" | "NOT_READY" | "OTHER_PROPERTY" | null;
}

export interface StudioRightCreate {
  "brands": string[];
  /** where the signed consent or licence is filed */
  "consent_ref": string;
  /** the client's own avatar or voice, not one of the provider's public ones */
  "custom": boolean;
  "display_name": string;
  "expires_on": string;
  "kind": "avatar" | "voice";
  "languages"?: ("en" | "hi")[];
  "person_id": string;
  "provider_id": "heygen" | "elevenlabs";
  "subject": "self" | "employee" | "contractor" | "stock" | "provider_library";
  "uses": string[];
  "voice_ids"?: string[];
}

export interface StudioRightDecision {
  "decision": "APPROVED" | "REJECTED" | "REVOKED";
  "note": string;
}

export interface StudioRightState {
  "expires_on"?: string | null;
  "status": "IN_FORCE" | "NOT_RECORDED" | "REQUESTED" | "REJECTED" | "REVOKED" | "EXPIRED" | "NOT_COVERED" | "NOT_NEEDED";
}

export interface StudioRights {
  "items": StudioRight[];
}

export interface StudioRun {
  /** the channel */
  "account_id"?: string | null;
  "audience"?: string | null;
  "category"?: string | null;
  "preferences"?: PipelineOverride | null;
  "presenter"?: boolean | null;
  /** a choice stored beforehand */
  "selection_id"?: string | null;
}

export interface StudioSelection {
  "account_id": string | null;
  "ask": Record<string, unknown>;
  "automation_id": string | null;
  "avatar_id": string | null;
  "avatar_provider": string | null;
  "brand_id": string;
  "created_at": UtcTimestamp;
  "execution_id": string | null;
  "made_by": string;
  "made_by_human": boolean;
  "mode": "manual" | "automatic";
  "presenter_engine": string | null;
  "result": StudioProposal;
  "selection_id": string;
  "simulated": boolean;
  "status": "CHOSEN" | "PROPOSED" | "OVERRIDDEN";
  "supersedes": string | null;
  "tenant_id": string;
  "voice_id": string | null;
  "voice_provider": string | null;
}

export interface StudioSelections {
  "brand_id": string | null;
  "items": StudioSelection[];
  "limit": number;
  "offset": number;
  "tenant_id": string;
  "total": number;
}

export interface StudioSetting {
  /** only a start value of this installation */
  "fallback": boolean;
  "inherited": string | null;
  "inherited_name"?: string | null;
  "key": string;
  "label": string;
  /** the level the value comes from */
  "level": "platform" | "client" | "brand" | "rule" | "channel" | "automation" | "request" | "installation" | "built_in";
  "may_change": boolean;
  /** closed settings only; people are chosen in the libraries */
  "options": string[];
  "set_by": "super_admin" | "client" | "workflow_step" | "request" | "settings_file" | ".env" | "product";
  /** this level's own value; null: the inherited one counts */
  "set_here": string | null;
  /** what a piece uses now */
  "value": string | null;
  "value_name"?: string | null;
}

export interface StudioSpeechModel {
  "account": "LISTED" | "NOT_LISTED" | "NEEDS_ACCESS" | "NOT_READ";
  "credits_from": "documentation" | "account";
  /** null: not known, at least 1 is counted */
  "credits_per_character": number | null;
  "good_for": string;
  /** of the languages this product uses */
  "languages": string[];
  /** per request; longer texts become several requests */
  "max_characters": number;
  "model_id": string;
  "name": string;
  "price": StudioPrice;
  "usable": boolean;
  "why_not": string | null;
}

export interface StudioSpeechModels {
  "automatic": string;
  "items": StudioSpeechModel[];
  /** when the account's own list was read; null: documentation only */
  "read_at": UtcTimestamp | null;
}

export interface StudioSwitch {
  "changed_at": UtcTimestamp | null;
  "changed_by": string | null;
  "not_possible_here": string | null;
  "on": boolean;
  "reason": string | null;
}

export interface StudioSwitchBody {
  "on": boolean;
  "reason": string;
}

export interface StudioSync {
  /** true: not from the page where the last reading stopped */
  "from_start"?: boolean;
  /** elevenlabs: voices, speech models and credits */
  "provider_id": "heygen" | "elevenlabs";
}

export interface StudioVoiceFacts {
  "characteristics": Record<string, string>;
  "description"?: string | null;
  "ends_on"?: string | null;
  "free_plan_allowed"?: boolean | null;
  "from_voice_library": boolean;
  "models": string[];
  "note"?: string | null;
  "notice_days"?: number | null;
  "tiers": string[];
  "verified_languages": (Record<string, string>)[];
}

export interface SubjectEngine {
  "family": "demand" | "audience" | "compounding" | "conversion";
  "found": number;
  "key": string;
  "meaning": string;
  "name": string;
  "source": string | null;
}

export interface SubjectFound {
  "confidence": number;
  "decision": "act" | "prepare" | "observe";
  "engine": string;
  "engine_name": string;
  "expires_at": string | null;
  "found_by": "plan" | "observation" | "market";
  "gates": Gate[];
  "practice": boolean;
  "run_id": string | null;
  "topic": string;
}

export interface SubjectGuide {
  "entry": LibraryEntry;
  "in_force"?: GuideVersion | null;
  "newest": number;
  "waiting"?: GuideVersion | null;
}

export interface SubjectGuides {
  "guides": SubjectGuide[];
  "may_change": LibraryMayFeed;
  "parts": Record<string, string>;
}

export interface SubjectSeason {
  "basis"?: "person" | "figures" | null;
  "confirmed_at"?: string | null;
  "confirmed_by"?: string | null;
  /** MM-DD; the season may run over the new year */
  "from_day"?: string | null;
  "in_season"?: boolean | null;
  "source"?: string | null;
  "state": "all_year" | "seasonal" | "not_known";
  "subject": string;
  "text": string;
  "to_day"?: string | null;
  /** an entry exists that nobody confirmed yet */
  "waiting": boolean;
}

export interface SubjectSeasonList {
  "brand_id": string;
  "items": SubjectSeason[];
}

export interface SubjectsFound {
  "brand_id": string;
  "engines": SubjectEngine[];
  "items": SubjectFound[];
}

export interface SubmitBody {
  "brand_id"?: string | null;
  "job_type": "video_render" | "audio_voiceover" | "subtitles" | "image_static" | "carousel" | "presenter_timeline" | "presenter_clip" | "media_validation" | "content_package" | "production_render" | "voiced_video" | "delivery_transcode";
  "params"?: Record<string, unknown>;
  "retry"?: boolean;
}

export interface Subscription {
  "expires_at": string;
  "grace_approval_ref"?: string | null;
  "period_units_used"?: number;
  "plan_id": string;
  "status": "active" | "expired" | "cancelled";
}

export interface SubscriptionAct {
  "action": "end_later" | "keep" | "end_now" | "suspend" | "restore" | "go_on" | "stop";
  "expected_version": number;
  /** after the end the client works on under its own limits */
  "go_on_without"?: boolean;
  "reason": string;
}

export interface SubscriptionEvent {
  "actor_id"?: string | null;
  "detail"?: Record<string, unknown> | null;
  "event": string;
  "from_state": string | null;
  "happened_at": string;
  "recorded_at"?: string | null;
  "to_state": string;
}

export interface SubscriptionOut {
  "add_ons": AddOn[];
  "after_end": "STOP" | "GO_ON";
  "billing_period": "month" | "year";
  "charges": Record<string, number | null>;
  "created_at": string;
  "credits_per_period_microcredits": number;
  "ends_at_period_end": boolean;
  "grace_days": number;
  "grace_until": string | null;
  "next_plan": NextPlan | null;
  "offered_add_ons": AddOn[];
  "payment_needed": boolean;
  "period_end": string | null;
  "period_no": number;
  "period_start": string | null;
  "pipelines": string[] | null;
  "plan_id": string;
  "plan_name": string;
  "plan_version": number;
  "platforms": string[] | null;
  /** null: not decided, or this person does not see it */
  "price_paisa": number | null;
  "price_version": number;
  "simulated": boolean;
  "state": "draft" | "trial" | "active" | "grace" | "suspended" | "expired";
  "subscription_id": string;
  "terms_status": string | null;
  "unused_credits": "end" | "stay";
  "version": number;
  "works": boolean;
}

export interface SubscriptionRunCreate {
  "brand_id"?: string | null;
  /** Mission 45: the server reads everything below from the stored records; send none of it then */
  "from_records"?: boolean;
  "invoice_changes"?: InvoiceChange[];
  "invoices"?: Invoice[];
  "lifecycle"?: LifecycleEvent_Input[];
  "note"?: string | null;
  /** filled by the server, never by a request */
  "recorded"?: RecordedCheck[];
  "requests"?: ServerRequest[];
  "subscription"?: Subscription | null;
  "webhooks"?: Webhook[];
}

export interface SubscriptionStart {
  "billing_period": "month" | "year";
  "payment_needed"?: boolean;
  "plan_id": string;
  "reason": string;
  "with_trial"?: boolean;
}

export interface SubscriptionView {
  "exception": WorkException | null;
  "history": SubscriptionEvent[];
  /** new paid work may start: a running subscription, or a recorded exception */
  "may_work": boolean;
  "subscription": SubscriptionOut | null;
}

export interface SubtitleCheckBody {
  "brand_id"?: string | null;
  "format": "srt" | "vtt";
  "media_duration_ms"?: number | null;
  "text": string;
}

export interface SubtitleCheckResponse {
  "cues": number;
  "errors": string[];
  "synthetic": true;
  "valid": boolean;
}

export interface SubtitleSyncBody {
  "brand_id"?: string | null;
  "format": "srt" | "vtt";
  "media_duration_ms": number;
  "text": string;
  "windows"?: unknown[][];
}

export interface SubtitleSyncResponse {
  "cues": number;
  "errors": string[];
  "in_sync": boolean;
  "last_cue_end_ms": number;
  "max_start_drift_ms": number;
  "media_duration_ms": number;
  "method": string;
  "readability_warnings": string[];
  "synthetic"?: true;
  "tolerance_ms": number;
}

export interface SubtitlesBody {
  "brand_id"?: string | null;
  "language"?: string | null;
  "media_duration_ms"?: number | null;
  "segments": ScriptSegment[];
}

export interface SubtitlesResponse {
  "cues": Cue_Output[];
  "errors": string[];
  "machine_translated": false;
  "speech_recognized": false;
  "srt": string;
  "synthetic": true;
  "vtt": string;
}

export interface SupplierInvoice {
  /** the newest comparison of all invoices of this provider and period */
  "case_id": string | null;
  "currency": string;
  "example": boolean;
  "fee_micro": number | null;
  "invoice_id": string;
  "lines": SupplierInvoiceLine[];
  "period_end": string;
  "period_start": string;
  "price_micro": number | null;
  "provider_id": string;
  "revision": number;
  /** null: the invoice names no tax, or not its amount */
  "tax_micro": number | null;
}

export interface SupplierInvoiceIn {
  "currency": "USD" | "INR";
  "example": boolean;
  "invoice_id": string;
  "lines": SupplierLineIn[];
  "period_end": string;
  "period_start": string;
  "provider_id": string;
  "revision": number;
}

export interface SupplierInvoiceLine {
  "amount": string | null;
  /** null: nobody said; it is compared like a price */
  "charge": "PRICE" | "TAX" | "PAYMENT_FEE" | null;
  "line_id": string;
  "meter": string;
  "quantity": string | null;
  "replaced": boolean;
  "revision": number;
}

export interface SupplierInvoiceRef {
  "invoice_id": string;
  "provider_id": string;
}

export interface SupplierInvoices {
  "cases": BillingCase[];
  "ignored_lines": number | null;
  "invoices": SupplierInvoice[];
  "new_lines": number | null;
  "waiting": WaitingInvoice[];
}

export interface SupplierLineIn {
  /** negative: the provider gives it back */
  "amount"?: number | string | null;
  "charge"?: "PRICE" | "TAX" | "PAYMENT_FEE";
  "line_id": string;
  "meter": string;
  "quantity"?: number | string | null;
}

export interface SupportEntry {
  "at": string;
  "read_only": boolean;
  "reason": string | null;
  "what": string;
}

export interface SupportLog {
  "items": SupportEntry[];
  "limit": number;
}

export interface SupportingRunIn {
  "brand_id": string;
  "capability_id": string;
  "role_id": string;
}

export interface SupportingRunOut {
  "advisory": true;
  "after_step": string;
  "capability_id": string;
  "execution_id": string;
  "execution_status": string;
  "output": Record<string, unknown> | null;
  "proposal_id": string;
  "proposal_status": "PROPOSED";
  "reason": string | null;
  "role_id": string;
  "run_status": string;
  "synthetic": true;
  "warnings": string[];
  "workflow_id": string;
}

export interface SweepBody {
  "brand_id"?: string | null;
}

export interface SweepOut {
  "direct_holds": (Record<string, unknown>)[];
  "held_assets": string[];
  "needs_human_purge": string[];
  "physical_delete"?: "NEVER_BY_CODE";
  "propagated_holds": (Record<string, unknown>)[];
  "purge_requested": string[];
  "soft_deleted": string[];
  "synthetic"?: boolean;
}

export interface SwitchDecisionIn {
  "decision": "confirm" | "return";
  "expected_version": number;
  "reason": string;
}

export interface SwitchRequest {
  "asked_at": string;
  "asked_by": string;
  "functions": ("research" | "content" | "publishing" | "analytics" | "seo" | "website" | "cta")[];
  "reason": string;
}

export interface SwitchesIn {
  "expected_version": number;
  "reason": string;
  "switches": Record<string, boolean>;
}

export interface TagRequest {
  "cta_id": string;
  "params": string[];
}

export interface TakeIn {
  "expected_version": number;
  "reason": string;
}

export interface TakenBack {
  "at": string;
  "by": string;
  "reason": string;
}

export interface TakeoverIn {
  "reason": string;
}

export interface TakeoverOut {
  "active": boolean;
  "approvals_revoked"?: string[] | null;
  "brand_id": string;
  "fence": number;
  "reason"?: string | null;
  "released_at"?: string | null;
  "released_by"?: string | null;
  "runs_held"?: string[] | null;
  "taken_at"?: string | null;
  "taken_by"?: string | null;
  "tenant_id": string;
  "version": number;
}

export interface TaskBody {
  "brand_id"?: string | null;
  "image"?: ImageTask | null;
  "kind": "image" | "voiceover";
  "provider_id"?: string;
  "voiceover"?: VoiceTask | null;
}

export interface TaskPrepareResponse {
  "generation": string;
  "reason": string;
  "request": PreparedRequestView | null;
  "sent": false;
  "spec_sha256": string | null;
  "status": "PREPARED" | "HELD";
  "synthetic": true;
  "task_id": string;
}

export interface TaskRouteOut {
  "complexity": string;
  "model_id": string | null;
  "model_ready": boolean;
  "operation": string;
  "purpose": string;
  "refused": string | null;
  "task_kind": string;
}

export interface TaxIn {
  "due_on"?: string | null;
  "tax_note"?: string | null;
  "tax_rate_percent"?: number | string | null;
}

export interface TaxonomyAuthorizationCell {
  "authorization_id": string;
  "effective_status"?: string | null;
  "granted_at"?: string | null;
  "granted_by": string;
  "node_id": string;
  "path_label"?: string | null;
  "reason"?: string | null;
  "tenant_id": string;
}

export interface TaxonomyAuthorizationIn {
  "node_id": string;
  "reason"?: string | null;
}

export interface TaxonomyAuthorizationOut {
  "authorization_id": string;
  "created": boolean;
  "node": TaxonomyNodeOut;
  "node_id": string;
  "tenant_id": string;
}

export interface TaxonomyMatrix {
  "authorizations": TaxonomyAuthorizationCell[];
  "clients": (Record<string, unknown>)[];
  "label": string;
  "nodes": TaxonomyNodeOut[];
}

export interface TaxonomyNodeCreate {
  "description"?: string | null;
  "keywords"?: string[];
  "level": "industry" | "category" | "subcategory" | "niche";
  "name": string;
  "parent_id"?: string | null;
  "reason"?: string | null;
  "slug": string;
}

export interface TaxonomyNodeDetail {
  "children"?: TaxonomyNodeOut[];
  "created_at"?: string | null;
  "created_by"?: string | null;
  "description"?: string | null;
  "effective_status": string;
  "keywords"?: string[];
  "level": string;
  "name": string;
  "node_id": string;
  "parent_id"?: string | null;
  "path"?: TaxonomyPathEntry[];
  "path_label": string;
  "retired_at"?: string | null;
  "retired_by"?: string | null;
  "sandbox_seed"?: string | null;
  "slug": string;
  "status": string;
  "updated_at"?: string | null;
  "updated_by"?: string | null;
  "version": number;
  "versions"?: TaxonomyNodeVersion[];
}

export interface TaxonomyNodeList {
  "counts": Record<string, number>;
  "label": string;
  "nodes": TaxonomyNodeOut[];
  "sandbox_seed_nodes": number;
}

export interface TaxonomyNodeMove {
  "expected_version": number;
  "parent_id": string;
  "reason"?: string | null;
}

export interface TaxonomyNodeOut {
  "created_at"?: string | null;
  "created_by"?: string | null;
  "description"?: string | null;
  "effective_status": string;
  "keywords"?: string[];
  "level": string;
  "name": string;
  "node_id": string;
  "parent_id"?: string | null;
  "path"?: TaxonomyPathEntry[];
  "path_label": string;
  "retired_at"?: string | null;
  "retired_by"?: string | null;
  "sandbox_seed"?: string | null;
  "slug": string;
  "status": string;
  "updated_at"?: string | null;
  "updated_by"?: string | null;
  "version": number;
}

export interface TaxonomyNodeUpdate {
  "description"?: string | null;
  "expected_version": number;
  "keywords"?: string[] | null;
  "name"?: string | null;
  "reason"?: string | null;
  "slug"?: string | null;
}

export interface TaxonomyNodeVersion {
  "action": string;
  "actor_id": string;
  "created_at"?: string | null;
  "level": string;
  "name": string;
  "parent_id"?: string | null;
  "reason"?: string | null;
  "slug": string;
  "status": string;
  "version": number;
}

export interface TaxonomyPathEntry {
  "level": string;
  "name": string;
  "node_id": string;
}

export interface TaxonomyReasonIn {
  "reason": string;
}

export interface TaxonomyRevokeOut {
  "authorization_id": string;
  "node_id": string;
  "status": string;
  "tenant_id": string;
}

export interface TaxonomySeedResult {
  "created": number;
  "existing": number;
  "label": string;
  "seed_id": string;
  "synthetic": boolean;
}

export interface TaxonomyStatusChange {
  "expected_version": number;
  "reason": string;
}

export interface TeamList {
  "items": TeamMember[];
  "total": number;
}

export interface TeamMember {
  "access_expires_at": string | null;
  "access_mode": "all" | "selected";
  "account_ids"?: string[] | null;
  "actor_id": string;
  "brand_id": string | null;
  "created_at": string;
  "display_name": string;
  "include_new_brands": boolean;
  "roles": string[];
  "status": "invited" | "active" | "suspended" | "removed" | "disabled";
  "status_reason"?: string | null;
  "updated_at": string;
  "version": number;
}

export interface TeamMemberChanged {
  "access_expires_at": string | null;
  "access_mode": "all" | "selected";
  "account_ids"?: string[] | null;
  "actor_id": string;
  "brand_id": string | null;
  "created_at": string;
  "display_name": string;
  "include_new_brands": boolean;
  "roles": string[];
  "sign_in"?: SignInResult | null;
  "status": "invited" | "active" | "suspended" | "removed" | "disabled";
  "status_reason"?: string | null;
  "updated_at": string;
  "version": number;
}

export interface TeamMemberIn {
  "account_ids"?: string[] | null;
  "actor_id": string;
  "brand_id"?: string | null;
  "choose_access"?: boolean;
  "display_name": string;
  "roles": string[];
}

export interface TeamMemberPatch {
  "account_ids"?: string[] | null;
  "brand_id"?: string | null;
  "expected_version": number;
  "roles"?: string[] | null;
  "status"?: "active" | "disabled" | null;
}

export interface TelegramConnectBody {
  /** the key of the bot, as BotFather shows it. It is stored encrypted and never returned */
  "bot_token": string;
  /** @name, the link of the channel, or its id that begins with -100 */
  "channel": string;
}

export interface TemplatesResponse {
  "approval_by_code": "NEVER";
  "default_template_id": string;
  "items": ResolvedTemplate[];
  "load_errors": string[];
}

export interface TemporalScheduleView {
  "error"?: string | null;
  "next_action_times"?: UtcTimestamp[];
  "note"?: string | null;
  "num_actions"?: number | null;
  "recent_actions"?: ScheduleAction[];
  "state": string;
  "task_queue"?: string | null;
  "temporal_schedule_id": string;
}

export interface TenancyRunCreate {
  "brand_id"?: string | null;
  "deletions"?: DeletionRequest[];
  "exports"?: ExportRequest[];
  /** Mission 45: the server reads everything below from the stored records; send none of it then */
  "from_records"?: boolean;
  "lanes"?: Lane[];
  "niche_config"?: Record<string, unknown> | null;
  "note"?: string | null;
  "probes"?: AccessProbe[];
  "provider_rights"?: ProviderRight[];
  /** filled by the server, never by a request */
  "recorded"?: RecordedCheck[];
  "revocations"?: Revocation[];
  "usage"?: TenantUsage[];
}

export interface TenantUsage {
  "halted"?: boolean;
  "quota_units": number | null;
  "tenant_id": string;
  "used_units": number;
}

export interface TestModeOut {
  "available_here": boolean;
  "closed_because"?: string | null;
  "counts_as_gate_evidence"?: false;
  "label": string;
  "mode": "none" | "development" | "staging";
  /** empty for the people of a client */
  "providers": TestModeProvider[];
  "rate_verification": string;
  "read_at": UtcTimestamp;
  "ready": boolean;
  "stopped"?: TestModeStopped | null;
  /** for the people of a client: what this client was given, not the installation */
  "total_limit_microcredits": number | null;
  "total_remaining_microcredits": number | null;
  "total_reserved_microcredits": number | null;
  "total_spent_microcredits": number | null;
}

export interface TestModeProvider {
  "authorized_by"?: string | null;
  "daily_microcredits"?: number | null;
  "expires_at"?: UtcTimestamp | null;
  "limit_microcredits": number;
  "max_requests"?: number | null;
  "operator"?: string | null;
  "per_request_microcredits"?: number | null;
  "per_run_microcredits"?: number | null;
  "provider_id": string;
  "ready": boolean;
  "reasons": TestModeReason[];
  "remaining_microcredits": number;
  "requests_used": number;
  "reserved_microcredits": number;
  "spent_microcredits": number;
}

export interface TestModeReason {
  "code": string;
  "message": string;
}

export interface TestModeStop {
  "reason"?: string;
}

export interface TestModeStopped {
  "code": string;
  "detail": string;
  "provider_id"?: string | null;
  "reason": string;
  "stopped_at": UtcTimestamp;
}

export interface TextCheck {
  "asset_class"?: string | null;
  "brand_id"?: string | null;
  "called"?: "education" | "market_news" | "market_analysis" | "technical_analysis" | "commentary" | "recommendation" | "trading_signal" | "promotion" | null;
  "countries"?: string[];
  "language": string;
  "platform"?: string;
  /** on which day each source was looked at */
  "source_days"?: string[];
  "tenant_id"?: string | null;
  "text": string;
}

export interface TextCheckOut {
  "checks": CheckResult[];
  "decision": "BLOCKED" | "HELD" | "ELIGIBLE";
  "doubtful": boolean;
  "found": TextFound[];
  "group": string;
  "label": string;
  "reasons": FinanceReason[];
}

export interface TextFound {
  "label": string;
  "sentence": string;
  "why": string;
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

export interface ThumbnailComposeBody {
  "base_asset_sha256"?: string | null;
  "brand_id"?: string | null;
  "headline": string;
  "image_format"?: "png" | "jpeg";
  "template_id"?: string | null;
  "variant": "16:9" | "9:16" | "1:1";
}

export interface TickIn {
  "execute"?: boolean;
  "max_execute"?: number | null;
  "now"?: UtcTimestamp | null;
}

export interface TickOut {
  "executed": (Record<string, unknown>)[];
  "missed": number;
  "queued": string[];
  "refused": string | null;
  "skipped": (Record<string, unknown>)[];
  "tenant_id": string;
}

export interface TimelineEntry {
  "at": string;
  "node": string;
  "state": "not_started" | "queued" | "running" | "waiting_dependency" | "waiting_approval" | "completed" | "failed" | "retrying" | "held" | "skipped" | "cancelled";
  "text": string | null;
}

export interface TimelineSegmentIn {
  "chunk_sha256": string;
  "index": number;
  "job_id": string;
}

export interface TimelineSegmentOut {
  "caption_source": "provider" | "mock_captions" | "derived_from_script" | "none";
  "captions_sha256"?: string | null;
  "chunk_chars": number;
  "chunk_sha256": string;
  "clip_duration_ms": number;
  "clip_sha256": string;
  "cues": number;
  "duration_ms": number;
  "fps"?: number | null;
  "height": number;
  "index": number;
  "job_id": string;
  "offset_ms": number;
  "provider_id": string;
  "provider_video_id"?: string | null;
  "synthetic": boolean;
  "width": number;
}

export interface ToRate {
  "content_id": string;
  "content_type": string;
  "files": RateFile[];
  "piece_sha256": string;
  "practice": boolean;
  "text": string | null;
  "title": string;
}

export interface ToggleLive {
  "real_admitted": boolean;
  "real_blocked_by": string[];
  "sandbox_blocked_by": string[];
  "sandbox_work": "ADMITTED" | "REFUSED" | "NOT_APPLICABLE";
  "state": "LIVE" | "SANDBOX_ONLY" | "OFF";
}

export interface ToggleRequested {
  "actor_id"?: string | null;
  "effective": "ON" | "OFF" | "NOT_RECORDED";
  "event_id"?: string | null;
  "inherited_off"?: Record<string, unknown> | null;
  "reason"?: string | null;
  "recorded_at"?: string | null;
  "state": "ON" | "OFF" | "NOT_RECORDED";
}

export interface ToggleScope {
  "brand_id"?: string | null;
  "kind": "client" | "brand" | "provider" | "platform" | "automation";
  "label": string;
  "scope_key": string;
  "scope_kind": string;
}

export interface ToggleScopeState {
  "approved": Record<string, unknown>;
  "live": ToggleLive;
  "requested": ToggleRequested;
  "scope": ToggleScope;
  "staged": Record<string, unknown>;
}

export interface ToolRefusal {
  "at": string;
  "execution_id": string;
  "message"?: string | null;
  "workflow_id"?: string | null;
}

export interface TopicAutomation {
  "automation_id": string;
  "left": number;
  "level"?: number | null;
  "level_by"?: string | null;
  "level_to"?: number | null;
  "may_set": boolean;
  "name": string;
  /** list: its own list first; queue: also the subjects of the brand for any automation */
  "source": "list" | "queue";
  "status": string;
  /** proposals that wait for a decision */
  "suggested": number;
}

export interface TopicCount {
  "count": number;
  "label": string;
  "share": number;
  "topic": string;
}

export interface TopicDecisionIn {
  "brand_id": string;
  "decision": "approved" | "rejected";
  /** needed for a refusal */
  "note"?: string | null;
  "tenant_id"?: string | null;
  /** every subject by name; there is no approval of all */
  "topic_ids": string[];
}

export interface TopicIn {
  "priority"?: number | null;
  "reason"?: string | null;
  "subject": string;
  /** after this day the subject leaves the queue */
  "use_by"?: string | null;
}

export interface TopicLevelIn {
  "brand_id": string;
  "level"?: number | null;
  "level_to"?: number | null;
  "tenant_id"?: string | null;
}

export interface TopicList {
  "automations": TopicAutomation[];
  "brand_id": string;
  "can_add": boolean;
  "can_decide": boolean;
  "counts": Record<string, number>;
  "items": QueuedTopic[];
  "limit": number;
  "offset": number;
  "tenant_id": string;
  "total": number;
}

export interface TopicOrderIn {
  /** move among the subjects of this automation */
  "automation_id"?: string | null;
  "brand_id": string;
  "move"?: "first" | "up" | "down" | "last" | null;
  "priority"?: number | null;
  "tenant_id"?: string | null;
}

export interface TopicPutBackIn {
  "brand_id": string;
  "tenant_id"?: string | null;
}

export interface TopicReference {
  "ref": string;
  "says"?: string | null;
  "source_label"?: string | null;
  "title"?: string | null;
}

export interface TopicSuggestions {
  "added": AddedTopic[];
  "automation_id": string;
  "level"?: number | null;
  "level_to"?: number | null;
  /** approved subjects that are left */
  "ready": number;
  /** why nothing, or not enough, was found */
  "reason"?: string | null;
  "refused": NotAddedTopic[];
  /** proposals that wait for a decision */
  "waiting": number;
}

export interface TopicSuggestionsIn {
  "brand_id": string;
  "tenant_id"?: string | null;
}

export interface TopicWithdrawIn {
  "brand_id": string;
  "note": string;
  "tenant_id"?: string | null;
}

export interface TopicsAdded {
  "added": AddedTopic[];
  "refused": NotAddedTopic[];
}

export interface TopicsDecided {
  "decision": "approved" | "rejected";
  "done": string[];
  "refused": NotDecidedTopic[];
}

export interface TopicsIn {
  "automation_id"?: string | null;
  "brand_id": string;
  "language"?: string | null;
  "pipeline"?: "whatsapp" | "carousel" | "shorts" | "longform" | "static" | null;
  "property_id"?: string | null;
  "reason"?: string | null;
  /** notes the subjects rest on */
  "references"?: string[];
  "subjects": TopicIn[];
  "tenant_id"?: string | null;
}

export interface TrackInfo {
  "codec"?: string | null;
  "codec_fourcc"?: string | null;
  "height"?: number | null;
  "kind": "video" | "audio" | "other";
  "width"?: number | null;
}

export interface TradingSignal {
  "analysis_at": UtcTimestamp;
  "asset_class": string;
  "confidence": "low" | "medium" | "high";
  "countries": string[];
  "currency": string;
  "direction": "long" | "short";
  "entry_high": string;
  "entry_low": string;
  "exchange": string;
  "expires_at": UtcTimestamp;
  "history": SignalStep[];
  "instrument": string;
  "market": string;
  "market_data_at": UtcTimestamp;
  "may_approve": boolean;
  "may_check": boolean;
  "may_correct": boolean;
  "may_recall": boolean;
  "origin": "person" | "ai";
  "platform": string;
  /** the market price of the last check; test: it is no market price */
  "price": SignalPrice | null;
  "reasons": FinanceReason[];
  "responsible": string | null;
  /** for each target, computed on the server from the worst entry, rounded down */
  "risk_reward": string[];
  "signal_id": string;
  "sources": SignalSource[];
  "state": "draft" | "checked" | "held" | "eligible" | "published" | "expired" | "corrected" | "recalled";
  "state_label": string;
  "stop_loss": string;
  "targets": string[];
  "texts": Record<string, SignalTexts>;
  "timeframe": "5m" | "15m" | "1h" | "4h" | "1d" | "1w";
  "version": number;
  "words": SignalWords[];
  "written_at": UtcTimestamp;
  "written_by_you": boolean;
}

export interface TradingSignalList {
  "asset_classes": string[];
  "brand_id": string;
  "items": TradingSignal[];
  "may_write": boolean;
  /** a licensed source of market data is connected */
  "real_data": boolean;
  "why_not": string | null;
}

export interface TrafficSource {
  /** the platform's own figure; never the same as views */
  "engaged_views": number | null;
  "label": string;
  /** middle value of comparable videos; null: too few of them */
  "middle_share": number | null;
  "minutes": number | null;
  /** part of the reported views of this video */
  "share": number | null;
  "source": string;
  "views": number | null;
}

export interface TrainingCenter {
  "brand_id": string;
  "client_knowledge_allowed": boolean;
  "documents": CenterDocuments;
  "feedback": CenterFeedback;
  "instruction_drafts": number | null;
  "known": CenterKnown | null;
  "last_pieces": CenterPiece[];
  "learning": CenterLearning | null;
  "memory_waiting": number | null;
  "questions_30_days": CenterQuestions;
  "references": CenterReferences;
  "sources": CenterSources;
  /** false: a read-only account of the client; null figures are kept for the team */
  "team": boolean;
  "tenant_id": string;
  "work": CenterWork;
}

export interface TransformBody {
  "brand_id"?: string | null;
  "format": "short_video" | "long_video";
  "storyboard": Storyboard;
  "target_id": string;
}

export interface TransformResponse {
  "notes": string[];
  "profile_id": string;
  "profile_status": "PROPOSED";
  "storyboard": Storyboard;
  "synthetic": true;
}

export interface Translation {
  "lines": string[];
  "locale": string;
  "method": "human";
  "translator": string;
}

export interface TranslationIn {
  "language": string;
  "terms"?: DerivedTerm[];
  /** the person who translated it; no model translates here */
  "translator": string;
  "words": Record<string, string>;
}

export interface TrendComponents {
  "competitor_breadth": number;
  "growth": number;
  "source_breadth": number;
  "volume": number;
}

export interface TrendReport {
  "current_window_start": UtcTimestamp;
  "formula": string;
  "history_days": number;
  "min_items": number;
  "previous_window_start": UtcTimestamp;
  "required_history_days": number;
  "status": "ok" | "INSUFFICIENT_HISTORY";
  "topics": TrendTopic[];
  "window_days": number;
  "window_end": UtcTimestamp;
}

export interface TrendSignalOut {
  "confidence"?: number | null;
  "created_at": UtcTimestamp;
  "description"?: string | null;
  "expires_at"?: UtcTimestamp | null;
  "metadata"?: Record<string, unknown> | null;
  "recommended_actions"?: (Record<string, unknown>)[] | null;
  "signal_id": string;
  "signal_type": string;
  "source_items"?: unknown[] | null;
  "status": string;
  "synthetic": boolean;
  "title": string;
  "urgency"?: string | null;
}

export interface TrendTopic {
  "competitors": number;
  "components": TrendComponents | null;
  "confidence": number | null;
  "current_count": number;
  "direction": string;
  "evidence_item_ids": string[];
  "growth": number | null;
  "label": string;
  "previous_count": number | null;
  "sources": number;
  "synthetic": boolean;
  "topic": string;
}

export interface TypeCount {
  "count": number;
  "item_type": string;
  "share": number;
}

export interface UnclearOrders {
  "count": number;
  /** null: not shown to the people of a client */
  "providers": string[] | null;
  "since": string;
  "text": string;
}

export interface Unfinished {
  "can_continue": boolean;
  "can_end": boolean;
  "text": string;
}

export interface UniverseOut {
  "days": number;
  "level": "client" | "brand" | "channel" | "piece";
  "parts": UniversePart[];
  "path": Place[];
  "total": number;
  "truncated": boolean;
}

export interface UniversePart {
  /** connected or prepared accounts of a channel; null where it has no meaning */
  "accounts": number | null;
  "at": string | null;
  "id": string;
  "kind": "client" | "brand" | "channel" | "piece";
  "made": number;
  "name": string | null;
  "running": number;
  "status": string | null;
  "status_label": string | null;
  "stuck": number;
  "tenant_id": string;
  "test_fixture": boolean;
  "waiting": number;
}

export interface UnknownResult {
  "evidence_ref": string | null;
  "occurred_at": string;
  "recorded_via": "callback" | "person";
  "reported_as": string | null;
  "result_id": string;
  "source": string;
  "taken_back": boolean;
}

export interface UnknownResults {
  "by_hand": number;
  "items": UnknownResult[];
  "reported": number;
  "taken_back": number;
}

export interface UploadPermissionBody {
  /** only what this automation makes; none: every ordinary piece of the channel and format */
  "automation_id"?: string | null;
  /** the person read the sentence of the page (``statement``) and confirms it */
  "confirmed": boolean;
  /** none: until a person ends it */
  "expires_at"?: UtcTimestamp | null;
  /** one of the formats of the channel */
  "format": string;
  /** none: no limit in all, only the one per day */
  "in_all"?: number | null;
  "per_day": number;
  "reason": string;
  "visibility": "private" | "unlisted" | "public";
}

export interface UploadPermissionView {
  "account_id": string;
  "authorization_id": string;
  "automation_id": string | null;
  /** the category of the brand it was given for */
  "category": string | null;
  "created_at": string;
  "end_reason": string | null;
  "ended_at": string | null;
  "ended_by": string | null;
  "expires_at": string | null;
  "format": string;
  "given_by": string;
  "in_all": number | null;
  "per_day": number;
  "reason": string;
  "state": "active" | "used_up" | "over" | "ended";
  "used": number;
  "visibility": string;
}

export interface UploadStand {
  "basis": "GO" | "STANDING" | null;
  "missing": StillMissing[];
  "ready": boolean;
  "switched_on": boolean;
}

export interface UploadedAssetResponse {
  "brand_id": string;
  "byte_size": number;
  "duplicate"?: boolean;
  "info": MediaInfo;
  "label"?: string;
  /** null: nobody has named the page or channel yet */
  "made_for": MadeFor | null;
  "provenance": Provenance_Output;
  "rights": RightsDecision;
  "sha256": string;
  "tenant_id": string;
}

export interface UploadsView {
  "account_id": string;
  "authorizations": UploadPermissionView[];
  /** the main category of the brand now; a standing permission is given for it */
  "category": string | null;
  /** what a standing permission can be given for on this channel */
  "formats": string[];
  "missing": StillMissing[];
  "platform": string;
  /** 0: this channel has no publishing policy yet */
  "policy_version": number;
  "stage": "closed" | "trial" | "open";
  /** what a person confirms who gives a standing permission for this channel */
  "statement": string;
  "switched_on": boolean;
  "uploads": ApplicationUpload[];
  "visibilities": string[];
  /** part 4 of the amendment is in force: ordinary pieces need no approval each */
  "without_a_person": boolean;
}

export interface UrlCheckIn {
  "url": string;
}

export interface UrlCheckOut {
  "allowed": boolean;
  "dns_checked": boolean;
  "host"?: string | null;
  "message"?: string | null;
  "network_calls": number;
  "reason_code"?: string | null;
  "url": string;
}

export interface UsageAllocationWeight {
  "brand_id": string;
  "weight": string;
}

export interface UsageControlsOut {
  "billing_owner_role": string;
  "exceptions": string;
  "gates": string[];
  "note": string;
  "outcomes": string[];
  "rate_sources": string[];
  "real_spend_cap_microcredits"?: 0;
  "sources": string[];
  "synthetic"?: true;
  "target_currency": string;
  "unknown": string;
}

export interface UsageEscalationOut {
  "auto_resolved"?: false;
  "currency"?: string | null;
  "discrepancy_kind"?: string | null;
  "escalation_key": string;
  "invoiced"?: string | null;
  "kind": string;
  "metered"?: string | null;
  "owner_role": string;
  "provider_id"?: string | null;
  "status": string;
}

export interface UsageFxCreate {
  "as_of": string;
  "from_currency": string;
  "rate": string;
  "source": "RECORDED" | "SYNTHETIC";
  "source_ref": string;
  "synthetic"?: boolean;
}

export interface UsageFxOut {
  "as_of": string | null;
  "duplicate"?: boolean;
  "from_currency": string;
  "fx_id": string;
  "rate": string;
  "source": string;
  "source_ref": string;
  "synthetic": boolean;
  "to_currency": string;
}

export interface UsageInvoiceEntryCreate {
  "amount"?: string | null;
  "currency": string;
  "invoice_id": string;
  "line_id": string;
  "meter": string;
  "period_end": string;
  "period_start": string;
  "provider_id": string;
  "quantity"?: string | null;
  "revision"?: number;
  "source": "RECORDED_EXPORT" | "SYNTHETIC";
  "synthetic"?: boolean;
}

export interface UsageInvoiceEntryOut {
  "amount": string;
  "currency": string;
  "duplicate"?: boolean;
  "entry_id": string;
  "entry_sha256": string;
  "invoice_id": string;
  "line_id": string;
  "meter": string;
  "period_end": string | null;
  "period_start": string | null;
  "provider_id": string;
  "quantity": string;
  "revision": number;
  "synthetic": boolean;
}

export interface UsageOut {
  "alerts": (Record<string, unknown>)[];
  "by_account": (Record<string, unknown>)[];
  "by_automation": (Record<string, unknown>)[];
  "by_brand": (Record<string, unknown>)[];
  "credit_allocation_microcredits": number | null;
  "limits_withheld"?: boolean;
  "month": string | null;
  "prices": "PENDING_OWNER";
  "real_spend_authorized": boolean;
  "reserved_ceiling_microcredits": number;
  "spend_limit_microcredits": number | null;
  "supplier_costs": (Record<string, unknown>)[] | null;
  "supplier_costs_visible": boolean;
  "tenant_id": string;
  "wallets": (Record<string, unknown>)[];
}

export interface UsageRateCardCreate {
  "currency": string;
  "effective_from": string;
  "meter": string;
  "provider_id": string;
  "rate_card_id": string;
  "rate_per_unit": string;
  "source": "RECORDED" | "SYNTHETIC";
  "source_ref": string;
  "synthetic"?: boolean;
  "unit": string;
  "version": number;
}

export interface UsageRateCardList {
  "items": UsageRateCardOut[];
  "synthetic"?: true;
}

export interface UsageRateCardOut {
  "currency": string;
  "duplicate"?: boolean;
  "effective_from": string | null;
  "meter": string;
  "provider_id": string;
  "rate_card_id": string;
  "rate_per_unit": string;
  "source": string;
  "source_ref": string;
  "synthetic": boolean;
  "unit": string;
  "version": number;
}

export interface UsageRecordCreate {
  "asset_sha256"?: string | null;
  "brand_id"?: string | null;
  "capability_id"?: string | null;
  "execution_id"?: string | null;
  "line_id": string;
  "meter": string;
  "occurred_at": string;
  "outcome": "SUCCEEDED" | "FAILED" | "INCOMPLETE";
  "provider_account_ref"?: string | null;
  "provider_id": string;
  "quantity"?: string | null;
  "request_id": string;
  "reservation_id"?: string | null;
  "role_id"?: string | null;
  "source": "MOCK_GATEWAY" | "RECORDED_EXPORT" | "SYNTHETIC";
  "step_id"?: string | null;
  "synthetic"?: boolean;
  "task_id"?: string | null;
  "unit": string;
}

export interface UsageRecordList {
  "items": UsageRecordOut[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface UsageRecordOut {
  "asset_sha256": string | null;
  "brand_id": string | null;
  "capability_id": string | null;
  "created_at": string | null;
  "duplicate"?: boolean;
  "execution_id": string | null;
  "line_id": string;
  "meter": string;
  "occurred_at": string | null;
  "outcome": string;
  "provider_account_ref"?: string | null;
  "provider_id": string;
  "quantity": string;
  "record_sha256": string;
  "request_id": string;
  "reservation_id": string | null;
  "role_id": string | null;
  "source": string;
  "step_id": string | null;
  "synthetic": boolean;
  "task_id": string | null;
  "unit": string;
  "usage_record_id": string;
}

export interface UsageRunCreate {
  "allocation_basis"?: UsageAllocationWeight[];
  /** Mission 45: stored_size: the server measures the stored files of every brand itself; send no weights then */
  "basis_from"?: "supplied" | "stored_size";
  "brand_id"?: string | null;
  "period_end": string;
  "period_start": string;
  "trace_asset_sha256"?: string | null;
  "trace_execution_id"?: string | null;
  "trace_task_id"?: string | null;
  "trigger"?: "scheduled_usage_event" | "authorized_request";
}

export interface UsageRunForClient {
  "allocation_basis"?: UsageAllocationWeight[];
  /** Mission 45: stored_size: the server measures the stored files of every brand itself; send no weights then */
  "basis_from"?: "supplied" | "stored_size";
  "brand_id": string;
  "period_end": string;
  "period_start": string;
  "tenant_id": string;
  "trace_asset_sha256"?: string | null;
  "trace_execution_id"?: string | null;
  "trace_task_id"?: string | null;
  "trigger"?: "scheduled_usage_event" | "authorized_request";
}

export interface UsageRunList {
  "items": UsageRunResult[];
  "next_cursor"?: string | null;
  "synthetic"?: true;
}

export interface UsageRunResult {
  "allocation_balanced"?: boolean | null;
  /** null: nothing was shared */
  "allocation_basis_from"?: "supplied" | "stored_size" | null;
  "allocation_basis_measured_at"?: string | null;
  "allocation_decision"?: string | null;
  "approval_decision"?: string | null;
  "approval_id": string | null;
  /** credits of the client this brand used in the window; null: none recorded */
  "client_credits_used_microcredits"?: number | null;
  "conflicts"?: number | null;
  "cost_dna_reconciled"?: boolean | null;
  "created_at"?: string | null;
  "duplicates_ignored"?: number | null;
  "escalations"?: UsageEscalationOut[];
  "execution_id": string;
  "failed_lines"?: number | null;
  "failure_code"?: string | null;
  "failure_message"?: string | null;
  "incomplete_lines"?: number | null;
  "known_total_inr"?: string | null;
  "others_redacted"?: boolean | null;
  "period_end"?: string | null;
  "period_start"?: string | null;
  "problems"?: string[];
  "published"?: false;
  "shares"?: UsageShareOut[];
  "spec_workflow_id": string | null;
  "spend_committed"?: false;
  "status": string;
  "synthetic"?: true;
  "total_inr"?: string | null;
  "unique_lines"?: number | null;
  "unknown_lines"?: number | null;
}

export interface UsageShareOut {
  "brand_id": string;
  "share_inr": string;
  "weight": string;
}

export interface UsageStoredSizeBrand {
  "brand_id": string;
  "brand_name": string;
  "bytes": number;
  "files": number;
  /** share of everything the client stores; null: nothing is stored */
  "share_percent": number | null;
}

export interface UsageStoredSizeOut {
  "brands": UsageStoredSizeBrand[];
  "measured_at": string;
  "total_bytes": number;
}

export interface UsefulPage {
  "purpose": string;
  "url": string;
}

export interface ValidatedChunk {
  "chars": number;
  "index": number;
  "sha256": string;
  "text"?: string | null;
}

export interface ValidationError {
  "ctx"?: Record<string, unknown>;
  "input"?: unknown;
  "loc": (string | number)[];
  "msg": string;
  "type": string;
}

export interface ValidationOut {
  "estimate": Record<string, unknown> | null;
  "issues": (Record<string, unknown>)[];
  "order": string[];
  "valid": boolean;
  "warnings"?: (Record<string, unknown>)[];
}

export interface ValidationReport {
  "approval_effect"?: "NONE";
  "checked": string[];
  "rules_id": string;
  "rules_status": string;
  "unverifiable": string[];
  "verdict": "PASS" | "FAIL" | "UNVERIFIABLE";
  "violations": string[];
}

export interface VerdictChoice {
  "key": "fits" | "with_changes" | "does_not_fit";
  "label": string;
}

export interface VersionCompareOut {
  "automation_id": string;
  "edges": Record<string, (Record<string, string>)[]>;
  "from_state": string;
  "from_version": number;
  "identical": boolean;
  "layout_changed": string[];
  "nodes": Record<string, (Record<string, unknown>)[]>;
  "settings": NodeChange[];
  "to_state": string;
  "to_version": number;
}

export interface VideoRef {
  "approved"?: boolean;
  "has_supporting_text"?: boolean | null;
  "thumbnail"?: boolean | null;
  "upload_date"?: string | null;
  "video_id": string;
  "visible_on_page"?: boolean | null;
}

export interface VideoRetention {
  "fetched_at": string | null;
  "points": RetentionPoint[];
  "state": "not_fetched" | "not_reported" | "reported";
}

export interface VideoTraffic {
  "compared_with": number;
  "fetched_at": string | null;
  /** how many comparable videos are missing before a comparison is shown */
  "missing": number;
  "question": ViewingQuestion | null;
  "sources": TrafficSource[];
  "state": "not_fetched" | "not_reported" | "reported";
}

export interface VideoViewing {
  "account_id": string;
  "days": number;
  "format": string;
  "job_id": string;
  "over": boolean;
  "period_end": string;
  "period_start": string;
  "retention": VideoRetention;
  "state_text": string | null;
  "synthetic": boolean;
  "title": string | null;
  "traffic": VideoTraffic;
}

export interface VideoViewingBody {
  "days"?: number;
  "job_id": string;
}

export interface ViewingQuestion {
  "more": boolean;
  "source": string;
  "text": string;
}

export interface VisitDefinition {
  "definition": string;
  "in_force": boolean;
  "label": string;
  "meaning": string;
  "recorded_at": string;
}

export interface VoiceChoice {
  "client_may_choose": Record<string, boolean>;
  "consent": PersonConsent;
  "in_use_for": string[];
  "languages": string[];
  "name": string;
  /** what the account says about how long the voice stays available */
  "note": string | null;
  "preview_url": string | null;
  "voice_id": string;
}

export interface VoiceTask {
  "language"?: string;
  "script": string;
  "task_id": string;
  "voice_id"?: string | null;
}

export interface VoiceoverBody {
  "brand_id"?: string | null;
  "direction"?: Direction | null;
  "language"?: string;
  "provider_id"?: string;
  "segments"?: ScriptSegment[];
  "speech_model"?: string | null;
  "storyboard"?: StoryboardOutput | null;
  "submit"?: boolean;
  "task_id": string;
  "voice_id"?: string | null;
  "workflow_id"?: "W06" | "W08" | "W09" | "W10" | "W12" | null;
}

export interface WaitingDecision {
  "brand_id": string | null;
  "brand_name": string | null;
  "client_name": string | null;
  "content_id": string;
  "level": "high" | "normal";
  /** it waits for an approval and the caller may give it */
  "may_decide": boolean;
  "since": string | null;
  "status": string;
  "tenant_id": string;
  "test_fixture": boolean;
  "title": string;
}

export interface WaitingInvoice {
  "month": string;
  "orders": number;
  "provider_id": string;
}

export interface WaitingPost {
  "brand_id": string;
  "job_id": string;
  "platform": string;
  "since": string;
  "tenant_id": string;
  "why": "APPROVAL_EXPIRED" | "RIGHTS_ENDED";
}

export interface WalletOut {
  "available_microcredits": number | null;
  "balanced": boolean | null;
  "ending": EndingCredits[];
  "entries": CreditEntry[];
  "exists": boolean;
  "held_microcredits": number | null;
  "holds": CreditHold[];
  "used_microcredits": number | null;
  "used_this_period_microcredits": number | null;
}

export interface WatchdogFreezeOut {
  "actions": string[];
  "frozen_at": string;
  "incident_id": string;
  "scope": string;
}

export interface WatchdogIncidentOut {
  "acknowledged": boolean;
  "escalation_level": number;
  "incident_id": string;
  "kind": string;
  "opened_at": string;
  "scope": string;
  "service_id": string;
  "service_recovered": boolean;
  "severity": string;
  "status": "OPEN" | "ACKED";
}

export interface WatchdogServiceOut {
  "cadence_s": number;
  "grace_s": number;
  "last_heartbeat_at": string | null;
  "scope": string;
  "service_id": string;
  "state": string;
}

export interface WatchdogStateOut {
  "active_freezes"?: WatchdogFreezeOut[];
  "age_s"?: number | null;
  "auto_restart"?: false;
  "checked_at": string;
  "frozen"?: boolean | null;
  "last_activity_at"?: string | null;
  "monitoring_only"?: true;
  "note"?: string;
  "open_incidents"?: WatchdogIncidentOut[];
  "read_only"?: true;
  "reason": string;
  "services"?: WatchdogServiceOut[];
  "stale_after_s"?: number | null;
  "status": "OK" | "MISSING" | "STALE" | "INVALID";
  "synthetic"?: true;
  "truncated"?: boolean;
}

export interface WeakFigure {
  "applied": false;
  "file_sha256": string | null;
  "median": number;
  "metric": string;
  "of": number;
  "part": "opening" | "picture" | "title";
  "part_label": string;
  "status": "PROPOSED";
  "test": WeakTest;
  "test_text": string;
  "text": string;
  "value": number;
  "version": number;
  "version_sha256": string;
  /** the title or the first sentence of this version; null: a picture, or not stored */
  "words": string | null;
}

export interface WeakTest {
  "account_id": string;
  "brand_id": string;
  "format": string;
  "metric": string;
  "pieces_per_version": number;
  "question": string;
  "variable": "opening" | "picture" | "title";
  "version_a": string;
  "window_days": number;
}

export interface Webhook {
  "amount_units": number;
  "event_id": string;
  "kind": "payment.captured" | "payment.pending" | "payment.failed" | "refund";
  "payload": string;
  "sent_at": string;
  "signature"?: string | null;
  "tenant_id": string;
}

export interface WebhookAck {
  "acted": boolean;
  "event_id": string;
  "outcome": "ACCEPTED" | "DUPLICATE" | "UNKNOWN_VIDEO" | "IGNORED_EVENT";
  "publish_effect"?: "NONE";
  "signal_only"?: true;
}

export interface WebsiteContractView {
  "contract": string;
  "format": string;
  "missing": WebsiteMissing[];
  "on": boolean;
  "page_schema": Record<string, unknown>;
  "receipt_schema": Record<string, unknown>;
  "synthetic": boolean;
  "tried_with": string;
}

export interface WebsiteMissing {
  "code": string;
  "text": string;
}

export interface WeekCount {
  "count": number;
  "week_start": string;
}

export interface WhatsAppFromApproval {
  "account_id": string;
  "approval_id": string;
}

export interface WhatsAppKillBody {
  "account_id"?: string | null;
  "engaged": boolean;
  "reason": string;
  "scope": "tenant" | "account";
}

export interface WhatsAppManualReceiptBody {
  "asset_sha256": string;
  "note"?: string | null;
  "observed_at": UtcTimestamp;
  "placement_url": string;
  "synthetic": boolean;
}

export interface WhatsAppPackage {
  "approval_id": string | null;
  "asset_sha256": string;
  "channel_name": string | null;
  "channel_url": string | null;
  "characters": number;
  "content_sha256": string;
  "file": PackageFile | null;
  "files": PackageFile[];
  "job_id": string;
  "may_post": boolean;
  "notes": string[];
  "poll_options": string[];
  "poll_question": string | null;
  "steps": string[];
  "test_material": boolean;
  "text": string;
  "text_sha256": string;
}

export interface WhatsAppPlannedJob {
  "account_id": string;
  "created": boolean;
  "job_id": string;
  "state": string;
}

export interface WhatsAppReasonBody {
  "reason": string;
}

export interface WhatsAppSettingsBody {
  "destination_id"?: string | null;
  "destination_type"?: "channel" | "group" | "community" | null;
  "engine"?: "baileys" | "wwebjs" | null;
  "mode": "manual" | "experimental";
  "reason": string;
  "test_account"?: boolean;
}

export interface WhatsAppSwitchBody {
  "engine": "baileys" | "wwebjs";
  "reason": string;
}

export interface WhyClientVoiceOut {
  "not_followed": WhySaidOut[];
  "settings": WhySaidOut[];
  "wishes": WhySaidOut[];
}

export interface WhyInfluenceOut {
  "changed": string[];
  "effect"?: Record<string, unknown> | null;
  "hook_style"?: string | null;
  "learning": WhyLearningOut[];
  "measured_results": (Record<string, unknown>)[];
  "plans"?: WhyPlanOut[];
  "signals"?: WhySignalOut[];
  "synthetic_numbers_ignored": number;
  "writing_guidance"?: string[];
}

export interface WhyLearningOut {
  "basis_label"?: string | null;
  "ref": string;
  "synthetic"?: boolean | null;
  "target_key"?: string | null;
  "uses"?: string[] | null;
}

export interface WhyPlanOut {
  "approved_by": string;
  "kind": "event" | "word" | "season";
  "ref": string;
  "says": string;
  "source": string;
  "title": string;
}

export interface WhySaidOut {
  "name"?: string | null;
  "source": string;
  "text": string;
  "why"?: string | null;
}

export interface WhySignalOut {
  "expires_at": string;
  "run_id": string;
  "score": number;
  "topic": string;
}

export interface WhyThisTopic {
  "brand_id": string;
  "client_voice"?: WhyClientVoiceOut | null;
  "counts": Record<string, number>;
  "execution_id": string;
  "influence"?: WhyInfluenceOut | null;
  "label": string;
  "rationale": string;
  "rationale_method": string;
  "references": KnowledgeReference[];
  "selected"?: Record<string, unknown> | null;
  "status": string;
  "synthetic"?: boolean | null;
  "tenant_id": string;
  "topic"?: string | null;
  "workflow_id"?: string | null;
}

export interface WithdrawIn {
  "brand_id": string;
  "reason": string;
}

export interface WithdrawalList {
  "brand_id": string;
  "items": WithdrawalOut[];
}

export interface WithdrawalOut {
  "actor_id": string;
  "approvals_waiting": number;
  "can_release": boolean;
  "created_at": string;
  "pieces": HeldPieceOut[];
  "released_at"?: string | null;
  "released_by"?: string | null;
  "subject_kind": string;
  "title"?: string | null;
  "tombstone_id": string;
  "what": string;
}

export interface WithdrawalReleaseIn {
  "brand_id": string;
  "reason": string;
}

export interface WithdrawalReleaseOut {
  "released_by": string;
  "tombstone_id": string;
}

export interface WithdrawalRestoreIn {
  "reason": string;
}

export interface WithdrawalRestoreOut {
  "brands_released": number;
  "item_id": string;
  "review_state": string;
  "status": string;
}

export interface WorkAbility {
  "agent": string;
  "agent_id": string;
  "asks_a_model": boolean;
  /** checking roles that wait for the results of its owner; empty: only people check */
  "checked_by": string[];
  "department": string;
  "figures": PartFigures[];
  /** the formats this ability is a part of; empty: work inside the application */
  "formats": string[];
  "id": string;
  "last_at"?: string | null;
  "name": string;
  "platform": string;
  "priority": string;
  "runs": number;
  "state": "works" | "proposal" | "stopped" | "out_of_scope" | "not_built";
  "state_text": string;
  "tests": number;
  "tools": string[];
  "versions": string[];
  "workflows": string[];
}

export interface WorkAgent {
  "abilities": string[];
  "advises_in": string[];
  "department": string;
  "gets": string[];
  "gives": string[];
  "group": "approved" | "added";
  "id": string;
  "in_charge": string;
  "last_at"?: string | null;
  "may_decide": string;
  "mission": string;
  "name": string;
  "own_steps_in": string[];
  "runs": number;
  "state": "works" | "proposal" | "stopped" | "out_of_scope" | "not_built";
  "state_text": string;
  "tests": number;
  "tools": string[];
  "used_text": string;
  "waited_for_by": string[];
  "waits_for": string[];
  "workflows": string[];
}

export interface WorkAssignment {
  "accepted_at": string | null;
  "assigned_at": string;
  "assigned_by": string;
  "assignee": string;
  "assignee_name"?: string | null;
  "assignment_id": string;
  "brand_id": string | null;
  "due_at": string | null;
  "end_reason": string | null;
  "ended_at": string | null;
  "ended_by": string | null;
  "kind": "approval" | "incident" | "alert" | "hold" | "task";
  "note": string | null;
  "outcome": "reassigned" | "done" | "returned" | null;
  "ref": string;
  "tenant_id": string;
}

export interface WorkEvent {
  "actor": string;
  "at": string;
  "brand_id": string | null;
  /** written by a program, not by a person */
  "by_program": boolean;
  "client_name": string | null;
  "event": string;
  "link": string | null;
  "note": string;
  "part": "alert" | "incident" | "stop" | "piece" | "given";
  "ref": string;
  "severity": "info" | "warning" | "critical";
  "tenant_id": string;
  "title": string;
}

export interface WorkException {
  /** for the platform only */
  "actor_id": string | null;
  "origin": "person" | "system";
  /** for the platform only */
  "reason": string | null;
  "recorded_at": string;
  "state": "in_force" | "over" | "withdrawn" | "replaced";
  "valid_until": string | null;
}

export interface WorkExceptionEnd {
  "reason": string;
}

export interface WorkExceptionIn {
  "reason": string;
  "valid_until": UtcTimestamp;
}

export interface WorkFlow {
  "id": string;
  "last_at"?: string | null;
  "name": string;
  "runs": number;
  "starts_when": string;
  "state": "works" | "proposal" | "stopped" | "out_of_scope" | "not_built";
  "state_text": string;
  "steps": WorkStep[];
  "steps_that_work": number;
  "when_it_fails": string;
}

export interface WorkMapOut {
  "advice": MapAdvice;
  /** open alerts and unfinished incidents of this place; null: not shown to a client account */
  "alerts": MapAlerts | null;
  /** what the work of this client or brand stands on; null: not shown here */
  "basis": MapBasis[] | null;
  "below": "agency" | "subject" | "client" | "brand" | "property" | "platform" | "role" | "automation" | "piece" | null;
  "children": MapNode[];
  /** false: the list of a client is still being built */
  "complete": boolean;
  "counts": MapCounts;
  "last_news": string | null;
  "level": "agency" | "subject" | "client" | "brand" | "property" | "platform" | "role" | "automation" | "piece";
  "money": MapMoney | null;
  "path": MapStep[];
  "piece": MapPiece | null;
  "plan": MapPlan[] | null;
  "platforms": MapPlatform[];
  "read_at": string;
  "state": "stopped" | "wrong" | "unknown" | "person" | "decision" | "working" | "ok" | "empty";
  "stop": MapStop | null;
  /** the twelve kinds of demand; null: not counted on this level or not shown to a client account */
  "streams": MapStream[] | null;
  /** the work of all clients by the main subject of the brand; null: only for all clients */
  "subjects": MapNode[] | null;
}

export interface WorkPerson {
  "actor_id": string;
  "name": string;
  "roles"?: string[] | null;
}

export interface WorkRegistry {
  "abilities": WorkAbility[];
  "agents": WorkAgent[];
  "brand_id": string;
  "formats": ContentFormat[];
  "refused_tools": ToolRefusal[];
  "tools": WorkTool[];
  "version": string;
  "workflows": WorkFlow[];
}

export interface WorkStep {
  "agent": string;
  "agent_id": string;
  "condition": string;
  "place": number;
  "result": string;
  "state": "works" | "proposal" | "stopped" | "out_of_scope" | "not_built";
  "state_text": string;
}

export interface WorkStop {
  "affected"?: StopAffected | null;
  "brand_id": string | null;
  "brand_name": string | null;
  "client_message": string | null;
  "client_name": string | null;
  "key": string;
  "level": "global" | "tenant" | "brand" | "platform" | "provider";
  "may_end": boolean;
  "pause_id": string;
  "paused_at": string;
  "paused_by": string | null;
  /** only for the platform administrator */
  "reason": string | null;
  /** incident:<id> when an incident holds this stop */
  "ref": string | null;
  "resume_reason": string | null;
  "resumed_at": string | null;
  "resumed_by": string | null;
  "tenant_id": string;
}

export interface WorkStopList {
  "active": WorkStop[];
  "may_stop": boolean;
  /** stopped on the server; only the server starts these again */
  "on_the_server": ServerStop[];
  "recent": WorkStop[];
}

export interface WorkTimelineOut {
  "days": number;
  "items": WorkEvent[];
  /** true: there are older entries in this period that are not listed */
  "more": boolean;
  "read_at": string;
}

export interface WorkTool {
  "agents": string[];
  "name": string;
  "used_by": string[];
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

export interface YouTubeAnalyticsIngestBody {
  "end": string;
  "start": string;
  "video_id"?: string | null;
}

export interface YouTubeCaptions {
  "mime_type": string;
  "sha256": string;
}

export interface YouTubeChoices {
  "captions": YouTubeCaptions[];
  "covers": YouTubeCover[];
  "language": string | null;
}

export interface YouTubeCompareRow {
  "current": number | null;
  "delta": number | null;
  "delta_pct": number | null;
  "metric": string;
  "previous": number | null;
}

export interface YouTubeCompareView {
  "account_id": string;
  "current": boolean;
  "current_figures": YouTubeFigureStand | null;
  "metrics": YouTubeCompareRow[];
  "previous": boolean;
  "previous_figures": YouTubeFigureStand | null;
  "synthetic": boolean;
}

export interface YouTubeConnectionList {
  "items": YouTubeConnectionView[];
}

export interface YouTubeConnectionView {
  "access_expires_at": string | null;
  "account_id": string;
  "brand_id": string;
  "channel_title": string | null;
  "connected_at": string;
  "connected_by": string;
  "connection_id": string;
  "granted_scopes": string[];
  "last_health_code": string | null;
  "last_refresh_at": string | null;
  "live_enabled": false;
  "paused_schedules"?: number | null;
  "provider_revocation"?: string | null;
  "revoked_at": string | null;
  "revoked_by": string | null;
  "status": "connected" | "needs_reauth" | "revoked";
  "synthetic": boolean;
  "token_stored": boolean;
  "transport": "mock" | "real";
  "updated_at": string;
  "version": number;
  "youtube_channel_id": string;
}

export interface YouTubeCover {
  "height": number | null;
  "of_this_piece": boolean;
  "sha256": string;
  "title": string | null;
  "width": number | null;
}

export interface YouTubeDecisions {
  "account_id": string;
  "approval_id": string;
  "captions_sha256"?: string | null;
  "category_id"?: string | null;
  "contains_synthetic_media": boolean;
  "not_before"?: UtcTimestamp | null;
  "paid_promotion": boolean;
  "self_declared_made_for_kids": boolean;
  "thumbnail_sha256"?: string | null;
}

export interface YouTubeFigureStand {
  "fetched_at": string;
  "revision": number;
  "state": "current" | "old" | "ended";
}

export interface YouTubeFile {
  "bytes": number | null;
  "height": number | null;
  "in_library": boolean;
  "mime": string | null;
  "name": string;
  "role": "video" | "cover" | "captions";
  "seconds": number | null;
  "sha256": string;
  "width": number | null;
}

export interface YouTubeHealthView {
  "account_id": string;
  "account_status": string;
  "blockers": YouTubeReason[];
  "brand_id": string;
  "config": "READY_FOR_SANDBOX" | "NOT_READY";
  "connection": YouTubeConnectionView | null;
  "healthy": boolean;
  "live_enabled": false;
  "readiness": "SANDBOX_PUBLISH_READY" | "CONNECTED_PUBLISHING_OFF" | "CONNECTED_RELEASE_NEEDED" | "UNHEALTHY" | "NOT_CONNECTED";
  "transport": string;
}

export interface YouTubeMockConsentBody {
  "state": string;
}

export interface YouTubeMockConsentView {
  "code": string;
  "state": string;
  "synthetic": true;
}

export interface YouTubeOAuthCallbackBody {
  "code"?: string | null;
  "error"?: string | null;
  "redirect_uri"?: string | null;
  "state": string;
}

export interface YouTubeOAuthStartBody {
  "redirect_uri"?: string | null;
  "scopes"?: string[] | null;
}

export interface YouTubeOAuthStartView {
  "account_id": string;
  "authorization_url": string;
  "code_challenge": string;
  "code_challenge_method": "S256";
  "expires_at": string;
  "purpose": "connect" | "reconnect";
  "redirect_uri": string;
  "scopes": string[];
  "session_id": string;
  "state": string;
  "synthetic": boolean;
  "transport": string;
}

export interface YouTubeObservationList {
  "items": (Record<string, unknown>)[];
}

export interface YouTubePackage {
  "approval_id": string | null;
  "asset_sha256": string;
  "channel_id": string | null;
  "channel_name": string | null;
  "channel_url": string | null;
  "content_sha256": string;
  "description": string;
  "files": YouTubeFile[];
  "format": "short_video" | "long_video";
  "job_id": string;
  "may_post": boolean;
  "notes": string[];
  "settings": YouTubeSetting[];
  "steps": string[];
  "test_material": boolean;
  "title": string;
}

export interface YouTubePlanBody {
  "account_id": string;
  "approval_id": string;
  "captions_sha256"?: string | null;
  "category_id"?: string | null;
  "contains_synthetic_media": boolean;
  "content_sha256": string;
  "not_before"?: UtcTimestamp | null;
  "paid_promotion": boolean;
  "self_declared_made_for_kids": boolean;
  "thumbnail_sha256"?: string | null;
}

export interface YouTubePreview {
  "account_id": string;
  "approval_id": string;
  "asset_sha256": string;
  "channel_id": string | null;
  "channel_name": string | null;
  "content_sha256": string;
  "description": string;
  "files": YouTubeFile[];
  "format": "short_video" | "long_video";
  "planned_at": UtcTimestamp | null;
  "settings": YouTubeSetting[];
  "title": string;
  "warnings": string[];
}

export interface YouTubeProposalList {
  "account_id": string;
  "applied": false;
  "not_reported": string[];
  "note": string;
  "proposals": YouTubeProposalView[];
  "requires_human_approval": true;
  "status": "PROPOSED";
  "synthetic": boolean;
}

export interface YouTubeProposalView {
  "applied": false;
  "evidence": Record<string, unknown>;
  "kind": string;
  "metric": string;
  "proposal": string;
  "status": "PROPOSED";
}

export interface YouTubeQuotaConfig {
  "daily_units": number;
  "daily_uploads": number;
  "source": "DOCUMENTED_DEFAULT" | "OWNER_CONFIGURED";
}

export interface YouTubeQuotaView {
  "accessed": string;
  "daily_units": number;
  "daily_uploads": number;
  "day": string;
  "project_usage": Record<string, number>;
  "scope"?: "PROJECT_WIDE";
  "source": string;
  "source_url": string;
}

export interface YouTubeReachView {
  "job_created": boolean;
  "note"?: string | null;
  "reports": number;
  "snapshots": YouTubeSnapshotView[];
}

export interface YouTubeReadinessView {
  "chunk_bytes": number;
  "connect_enabled"?: boolean;
  "credentials": Record<string, "present" | "absent">;
  "live_publishing_enabled"?: false;
  "owner_actions_pending": string[];
  "project_id": string | null;
  "project_id_configured": boolean;
  "publish_enabled"?: boolean;
  "quota": YouTubeQuotaConfig;
  "real_transport_flag": boolean;
  "real_transport_usable": false;
  "reasons": YouTubeReason[];
  "redirect_uris": string[];
  "status": "READY_FOR_SANDBOX" | "NOT_READY";
  "transport": string;
}

export interface YouTubeReason {
  "code": string;
  "detail": string;
}

export interface YouTubeSetting {
  "label": string;
  "value": string;
}

export interface YouTubeSnapshotList {
  "items": YouTubeSnapshotView[];
}

export interface YouTubeSnapshotView {
  "account_id": string;
  "approval_id"?: string | null;
  "availability": Record<string, "REPORTED" | "NOT_REPORTED" | "REPORTING_API_ONLY">;
  "content_sha256": string;
  "fetched_at": string;
  "job_id"?: string | null;
  "level": "channel" | "video";
  "metrics": Record<string, number | null>;
  "period_end": string;
  "period_start": string;
  "revision": number;
  "snapshot_id": string;
  "source": "analytics_api" | "reporting_api";
  "state": "current" | "old" | "ended";
  "superseded": boolean;
  "synthetic": boolean;
  "title"?: string | null;
  "video_id": string | null;
}

export interface _Body {
  "brand_id"?: string | null;
}

export interface brain_nexus__core__contracts__Provenance {
  "permission_ref": string;
  "source_id": string;
}

export interface brain_nexus__media__rights__Provenance {
  "derived_from"?: string[];
  "expires_at"?: string | null;
  "license_evidence_ref"?: string | null;
  "license_status"?: "CLEARED" | "PENDING" | "UNKNOWN" | "EXPIRED" | "RESTRICTED" | "SYNTHETIC";
  "licensor"?: string | null;
  "provider_id"?: string | null;
  "recorded_by"?: string | null;
  "request_id"?: string | null;
  "source": "manual_upload" | "provider_generated" | "sandbox_rendered" | "brand_template" | "third_party" | "synthetic";
  "synthetic"?: boolean;
  "territories"?: string[];
  "uses"?: string[];
}

export interface brain_nexus__sandbox__models__AuditItem {
  "actor_id": string;
  "brand_id": string | null;
  "chain_index": number;
  "correlation_id": string;
  "created_at": UtcTimestamp;
  "event_type": string;
  "key_id": string;
  "record_hash": string;
}

export interface brain_nexus__sandbox__multiclient_router__AuditItem {
  "action": string;
  "actor_id": string | null;
  "brand_id": string | null;
  "created_at": string;
  "seq": number;
  "subject_id": string | null;
  "subject_type": string | null;
}

export interface brain_nexus__sandbox__release_center_router__ReleaseReasonIn {
  "reason"?: string | null;
}

export interface brain_nexus__sandbox__release_router__ReleaseReasonIn {
  "reason": string;
}
