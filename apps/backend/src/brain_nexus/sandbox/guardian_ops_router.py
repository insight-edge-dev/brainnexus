"""Guardian API (Mission 45, T09 and T20 to T28; sandbox, pre-T00): ``/sandbox/v1/guardian``. Migration 0069.

Measured values, alerts, renewals, checks of links, balances, backups, connections, the queue of work and incidents. Reads:
a platform administrator over every client, a client's staff over their own client. Nothing here publishes, buys, renews or
starts a paid order.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, Path, Query
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from brain_nexus.core import access_refusals
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, is_platform_admin, operator_tenant, require_platform_admin
from brain_nexus.core.connector_records import ConnectorRecords
from brain_nexus.core.guardian import alerts as AL
from brain_nexus.core.guardian import backups, connections, destinations, ends_soon, unusual
from brain_nexus.core.guardian import measure as ME
from brain_nexus.core.guardian.checks import Checks, fresh_s
from brain_nexus.core.guardian.incidents import Incidents
from brain_nexus.publishing.registries.store import RegistryStore
from brain_nexus.sandbox.category_router import STANDARD_ERRORS, UUID_RE
from brain_nexus.sandbox.owner_decision_router import _call
from brain_nexus.sandbox.second_person import SecondPerson
from brain_nexus.sandbox.wire_times import WireDetail, WireTime
from brain_nexus.workflows.automation.places import Queue

Auth = Annotated[str | None, Header()]
Client = Annotated[str | None, Query(pattern=r"^[a-z0-9][a-z0-9_-]{1,62}$", description="one client; without it: yours, or every client")]
Id = Annotated[str, Path(pattern=UUID_RE)]
ConnectorId = Annotated[str, Path(pattern=r"^[a-z][a-z0-9_]{2,63}$")]
State = Literal["ok", "warning", "critical", "unknown"]
Kind = Literal["host", "domain", "certificate", "dns_cdn", "provider_subscription", "credential", "sign_in_grant", "storage", "backup",
               "notification", "other"]
Level = Literal["global", "tenant", "brand", "platform", "provider", "destination"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---- alerts --------------------------------------------------------------------------------------------------------
class GuardianAlertEvent(BaseModel):
    event: str
    detail: WireDetail
    actor: str
    at: WireTime


class GuardianAlert(BaseModel):
    alert_id: str
    tenant_id: str
    brand_id: str | None
    source: str
    kind: str
    subject_type: str | None
    subject_id: str | None
    severity: Literal["info", "warning", "critical"]
    level: str | None
    title: str
    detail: str
    action: str
    link: str | None
    state: Literal["open", "resolved"]
    first_seen_at: WireTime
    last_seen_at: WireTime
    occurrences: int
    notified_at: WireTime | None
    notify_count: int
    seen_at: WireTime | None
    seen_by: str | None
    resolved_at: WireTime | None
    resolved_by: str | None
    resolution: str | None


class GuardianAlertDetail(GuardianAlert):
    events: list[GuardianAlertEvent]


class GuardianAlertList(BaseModel):
    items: list[GuardianAlert]


# ---- measurements --------------------------------------------------------------------------------------------------
class GuardianMeasurement(BaseModel):
    measure: str
    subject: str
    value: float | None = Field(description="null: nobody could read it. A zero was measured")
    unit: str
    state: State
    detail: WireDetail
    source: str
    measured_at: WireTime
    old: bool = Field(description="measured too long ago; its state is then unknown")


class GuardianPass(BaseModel):
    at: WireTime | None
    every_minutes: int
    failed: int | None
    running: bool = Field(description="false: the checks do not run, so nothing on the pages is current")


class GuardianOverview(BaseModel):
    checks: GuardianPass
    measurements: list[GuardianMeasurement]
    open_alerts: dict[str, int]


# ---- renewals ------------------------------------------------------------------------------------------------------
class RenewalIn(_In):
    kind: Kind
    name: str = Field(min_length=2, max_length=160)
    vendor: str | None = Field(default=None, max_length=160)
    owner_name: str = Field(min_length=2, max_length=120, description="the person who takes care of it")
    secret_name: str | None = Field(default=None, max_length=210, description="the name of the setting, never the key itself")
    end_known: Literal["date", "no_end", "unknown"]
    ends_on: date | None = Field(default=None, description="the last day it works")
    auto_renew: Literal["yes", "no", "unknown"] = "unknown"
    payment: Literal["ok", "failing", "not_needed", "unknown"] = "unknown"
    proof: str = Field(min_length=5, max_length=500, description="where the date was read: contract, invoice, page of the vendor")
    proof_on: date
    blocks_level: Level | None = None
    blocks_key: str | None = Field(default=None, max_length=500)
    brand_id: str | None = Field(default=None, max_length=64)


class RenewalChangeIn(_In):
    version: int = Field(ge=1)
    vendor: str | None = Field(default=None, max_length=160)
    owner_name: str = Field(min_length=2, max_length=120)
    secret_name: str | None = Field(default=None, max_length=210)
    auto_renew: Literal["yes", "no", "unknown"]
    payment: Literal["ok", "failing", "not_needed", "unknown"]
    blocks_level: Level | None = None
    blocks_key: str | None = Field(default=None, max_length=500)


class RenewalProofIn(_In):
    version: int = Field(ge=1)
    end_known: Literal["date", "no_end", "unknown"]
    ends_on: date | None = None
    proof: str = Field(min_length=5, max_length=500)
    proof_on: date


class RenewalRetireIn(_In):
    version: int = Field(ge=1)
    reason: str = Field(min_length=5, max_length=500)


class Renewal(BaseModel):
    asset_id: str
    tenant_id: str
    brand_id: str | None
    kind: Kind
    name: str
    vendor: str | None
    owner_name: str
    secret_name: str | None
    end_known: Literal["date", "no_end", "unknown"]
    ends_on: str | None
    auto_renew: str
    payment: str
    proof: str
    proof_on: str
    blocks_level: str | None
    blocks_key: str | None
    status: Literal["ok", "no_end", "unknown", "ends_soon", "ran_out", "payment_failing", "retired"]
    days_left: int | None
    blocks_now: bool
    version: int
    created_by: str
    created_at: WireTime
    updated_at: WireTime
    retired_at: WireTime | None


class RenewalDetail(Renewal):
    events: list[GuardianAlertEvent]


class RenewalMissing(BaseModel):
    kind: Kind
    name: str
    secret_name: str | None
    blocks_level: str | None
    blocks_key: str | None


class RenewalList(BaseModel):
    items: list[Renewal]
    not_listed: list[RenewalMissing] = Field(description="things this installation can depend on that nobody entered yet")
    steps: list[int]


# ---- what ends soon (Mission 48, B-05) -------------------------------------------------------------------------------
class EndsItem(BaseModel):
    kind: str
    kind_label: str
    key: str
    name: str
    tenant_id: str
    brand_id: str | None
    last_day: str = Field(description="the last day it works, in UTC")
    ends_at: WireTime
    days_left: int
    state: Literal["ok", "warning", "critical", "ended"]
    words: str
    stops: str = Field(description="what stops when it has ended")
    who: str = Field(description="who renews it; the system never does")
    page: str | None = Field(description="the page where it is renewed; null: only the platform team can")
    note: str | None


class EndsUnknown(BaseModel):
    kind: str
    kind_label: str
    name: str
    tenant_id: str
    brand_id: str | None
    why: str
    page: str | None


class EndsList(BaseModel):
    items: list[EndsItem]
    no_end_known: list[EndsUnknown]
    steps: list[int] = Field(description="so many days before the end a warning is given, each once")
    days: int
    at: WireTime


# ---- links, connections ----------------------------------------------------------------------------------------------
class LinkCheck(BaseModel):
    result: Literal["healthy", "unhealthy", "not_checked"]
    code: str
    http_status: int | None
    redirects: int | None
    final_host: str | None
    certificate_ends_at: WireTime | None
    mobile_ready: bool | None
    duration_ms: int | None
    stand_in: bool
    checked_by: str
    checked_at: WireTime


class LinkSearch(BaseModel):
    """What the page says to search engines. ``points`` are open points in words; ``unknown``: read too long ago."""

    state: Literal["ok", "warning", "unknown"]
    points: list[str]
    robots_read: bool
    read_at: WireTime


class LinkHold(BaseModel):
    code: str
    text: str


class LinkNotice(BaseModel):
    words: str = Field(description="the notice a person registered for this page")
    found: Literal["visible", "hidden", "missing", "unknown"] = Field(description="unknown: nobody looked for these words in the last 24 hours")


class LinkLook(SecondPerson):
    """What a person saw on a phone, and what became of it. Only ``in_order`` counts."""

    entry_id: str
    state: Literal["in_order", "problem", "out_of_date", "waiting", "rejected"]
    looked_by: str
    approved_by: str | None
    looked_on: str
    device: str
    notice: Literal["seen", "not_seen"]
    touch: Literal["easy", "too_small"]
    form: Literal["refuses_wrong_input", "accepts_wrong_input", "no_form"]
    thanks: Literal["appears", "does_not_appear", "no_form"]
    remark: str | None


class LinkContent(BaseModel):
    """What stands on the page. ``holds`` stop a real release; ``unknown`` says what the reading cannot see."""

    state: Literal["ok", "open", "hold", "unknown", "not_asked"]
    holds: list[LinkHold]
    found: list[str]
    unknown: list[str]
    notice: LinkNotice | None
    sha256: str | None = Field(description="the digest of the page as it was read")
    look_sha256: str | None = Field(description="the digest of what a visitor sees: a look of a person counts as long as it stays the same")
    look: LinkLook | None = Field(description="null: not looked at by a person")
    read_at: WireTime | None


class GuardianLink(BaseModel):
    url: str
    tenant_id: str
    brand_id: str
    state: Literal["healthy", "unhealthy", "not_checked"]
    may_be_published: bool
    reason: str | None
    search: LinkSearch | None
    content: LinkContent
    last_check: LinkCheck | None


class GuardianLinkList(BaseModel):
    checks_enabled: bool
    items: list[GuardianLink]


class LinkCheckIn(_In):
    tenant_id: str = Field(max_length=64)
    brand_id: str = Field(max_length=64)
    url: str = Field(min_length=9, max_length=500)


class GuardianConnection(BaseModel):
    tenant_id: str
    platform: str
    account_id: str
    brand_id: str
    name: str
    state: State
    posts_wait: bool
    text: str
    code: str | None
    renewed_at: WireTime | None
    since: WireTime
    test_connection: bool
    ends_at: WireTime | None = Field(description="null: the platform does not say when the permission ends")


class RefusedRequest(BaseModel):
    person_tenant: str = Field(description="the client this person belongs to")
    actor_id: str
    aimed_client: str = Field(description="empty: the request named no client that exists")
    sort: Literal["outside", "power"] = Field(description="outside: data of others; power: a right this person does not have")
    refused: int
    most_in_a_quarter: int
    first_at: WireTime
    last_at: WireTime
    code: str
    route: str = Field(description="the pattern of the address, without any id")


class RefusedRequestList(BaseModel):
    hours: int
    warn_from: int
    items: list[RefusedRequest]


class GuardianConnectionList(BaseModel):
    items: list[GuardianConnection]


# ---- providers -----------------------------------------------------------------------------------------------------
class ProviderRunway(BaseModel):
    provider_id: str
    unit: Literal["usd_micro", "credits"]
    balance: int | None
    as_of: WireTime | None
    source: Literal["person", "provider"] | None
    person_name: str | None
    proof: str | None
    used_since: int | None
    used_last_day: float
    orders_total: int
    spike: float | None
    left: int | None
    per_day: float | None
    days_left: float | None
    level: Literal["7d", "3d", "24h", "used_up"] | None
    state: State
    reason: str


class ProviderErrorCount(BaseModel):
    provider_id: str
    error_class: str
    count: int


class ProviderErrorItem(BaseModel):
    request_id: str
    tenant_id: str
    brand_id: str | None
    provider_id: str
    operation: str
    model_id: str | None
    error_class: str
    provider_code: str | None
    http_status: int | None
    attempts: int
    at: WireTime
    retry_after_s: float | None
    needs_settling: bool
    what_happened: str


class ProviderErrorList(BaseModel):
    days: int
    total: int
    counts: list[ProviderErrorCount]
    items: list[ProviderErrorItem]


class ServedModel(BaseModel):
    provider_id: str
    ordered: str
    served: str | None = Field(description="null: the answer names no model")
    state: State
    request_id: str
    tenant_id: str
    at: WireTime


class ProviderPlanRecord(BaseModel):
    record_id: str
    kind: Literal["plan", "test"]
    plan: str | None
    source: Literal["person", "provider"]
    changed: bool
    orders_included: bool | None
    commercial_use: bool | None
    proof: str
    person_name: str | None
    recorded_by: str
    recorded_at: WireTime


class ProviderPlan(BaseModel):
    provider_id: str
    state: Literal["not_recorded", "recorded", "changed", "tested", "refused"] = Field(description="changed: nobody tested the right yet")
    orders_wait: bool
    plan: str | None
    record_id: str | None = Field(description="the plan a test refers to")
    history: list[ProviderPlanRecord]


class ProviderPlanIn(_In):
    provider_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    plan: str = Field(min_length=1, max_length=120, pattern=r"\S", description="as the account names it")
    other_conditions: bool = Field(default=False, description="true: the same plan, but its conditions changed")
    person_name: str = Field(min_length=3, max_length=120)
    proof: str = Field(min_length=5, max_length=500)


class ProviderPlanTestIn(_In):
    record_id: str = Field(pattern=UUID_RE)
    orders_included: bool = Field(description="the plan includes the models and functions we order")
    commercial_use: bool = Field(description="the plan allows commercial use of the results")
    person_name: str = Field(min_length=3, max_length=120)
    proof: str = Field(min_length=5, max_length=500)


class ProviderHealth(BaseModel):
    runway: list[ProviderRunway]
    models: list[ServedModel]
    plans: list[ProviderPlan]


# ---- what each connector may do (Mission 46, T07) ----
class ConnectorEntry(BaseModel):
    record_id: str
    may: list[Literal["read", "send"]]
    what: str = Field(description="which data, and for what")
    terms_url: str
    terms_read_on: str
    terms: str = Field(description="what the terms allow and forbid, in the words of the person who read them")
    until: str = Field(description="the last day the connector may run")
    person_name: str
    recorded_by: str
    recorded_at: WireTime
    decision: Literal["APPROVED", "REFUSED"] | None = Field(description="null: it waits for the second person")
    decided_person: str | None
    decided_reason: str | None
    decided_by: str | None
    decided_at: WireTime | None
    stopped_person: str | None
    stopped_reason: str | None
    stopped_at: WireTime | None


class ConnectorState(BaseModel):
    connector_id: str
    label: str
    does: list[Literal["read", "send"]] = Field(description="what its code can do at all; a record never allows more")
    about: str
    state: Literal["none", "waiting", "refused", "approved", "ends_soon", "ended", "stopped"] = Field(description="only approved and ends_soon let it run")
    counts: ConnectorEntry | None
    waits: ConnectorEntry | None
    you_may_decide: bool
    history: list[ConnectorEntry]


class ConnectorStateList(BaseModel):
    items: list[ConnectorState]


class ConnectorRecordIn(_In):
    may: list[Literal["read", "send"]] = Field(min_length=1, max_length=2)
    what: str = Field(min_length=10, max_length=500, pattern=r"\S")
    terms_url: str = Field(min_length=12, max_length=500, pattern=r"^https://\S+$")
    terms_read_on: date
    terms: str = Field(min_length=10, max_length=1000, pattern=r"\S")
    until: date
    person_name: str = Field(min_length=3, max_length=120, pattern=r"\S")


class ConnectorReviewIn(_In):
    record_id: str = Field(pattern=UUID_RE)
    approve: bool
    person_name: str = Field(min_length=3, max_length=120, pattern=r"\S")
    reason: str = Field(min_length=5, max_length=500, pattern=r"\S")


class ConnectorStopIn(_In):
    person_name: str = Field(min_length=3, max_length=120, pattern=r"\S")
    reason: str = Field(min_length=5, max_length=500, pattern=r"\S")


class OpenOrder(BaseModel):
    request_id: str
    tenant_id: str
    client_name: str | None
    brand_id: str | None
    brand_name: str | None
    provider_id: str
    operation: str
    model_id: str | None
    sent_at: WireTime
    since: WireTime
    needs_person: bool = Field(description="false: the answer may still come")
    charged: Literal["yes", "no", "unknown"]
    provider_ref: str | None = Field(description="the number of the order at the provider, where it is known")
    reserved_micro_usd: int | None = Field(description="stays reserved until the order is settled")
    why: str
    you_may_settle: bool = Field(description="only a billing approver of this client may")


class OpenOrderList(BaseModel):
    answer_limit_minutes: int
    items: list[OpenOrder]


class SettleIn(_In):
    tenant_id: str = Field(min_length=1, max_length=128)
    charged_usd: str | None = Field(pattern=r"^[0-9]{1,6}(\.[0-9]{1,6})?$", description="what the bill of the provider shows; null: nothing was charged")
    evidence: str = Field(min_length=5, max_length=300)


class SettledOrder(BaseModel):
    request_id: str
    settled: Literal[True]
    charged_micro_usd: int


class BalanceIn(_In):
    provider_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    unit: Literal["usd_micro", "credits"]
    amount: int = Field(ge=0, le=10**15, description="millionths of a US dollar, or credits")
    as_of: datetime
    person_name: str = Field(min_length=3, max_length=120)
    proof: str = Field(min_length=5, max_length=500)


class BalanceStatement(BaseModel):
    provider_id: str
    unit: str
    amount: int
    as_of: WireTime
    person_name: str
    proof: str
    recorded_by: str
    recorded_at: WireTime


class BalanceStatementList(BaseModel):
    items: list[BalanceStatement]


# ---- backups -------------------------------------------------------------------------------------------------------
class BackupAnswer(BaseModel):
    value: float | None
    state: State
    text: str


class CopyFile(BaseModel):
    file: str
    bytes: int


class BackupCopy(BaseModel):
    name: str = Field(description="the time of the backup it holds")
    sha256: str
    bytes: int
    holds: list[CopyFile]
    revision: str | None
    made_at: WireTime
    sent_at: WireTime | None
    sent_to: int | None
    keep_until: WireTime | None = Field(description="a date for the person who keeps the destination; nothing is deleted by the application")
    looked_at: WireTime | None
    found: bool | None = Field(description="false: at the last look it was missing or changed")
    returned_at: WireTime | None = Field(description="when a copy was opened with the private key, restored and compared")
    returned_ok: bool | None


class CopyKey(BaseModel):
    keys: list[str] = Field(description="public keys; the private ones are never known here")
    recorded_by: str
    recorded_at: WireTime


class CopyDestination(BaseModel):
    n: int
    kind: Literal["disk", "s3"]
    address: str
    region: str
    keep_days: int
    approved_by: str
    approved_at: WireTime
    reason: str


class BackupAway(BaseModel):
    key: CopyKey | None
    destination: CopyDestination | None
    sending: bool = Field(description="the switch BN_BACKUP_AWAY_SEND")
    copies: list[BackupCopy]
    problem: str | None


class BackupHealth(BaseModel):
    away: BackupAway
    backup_at: WireTime | None
    backup_where: str | None
    failed_at: WireTime | None
    restore_at: WireTime | None
    restore_problems: list[str]
    answers: dict[str, BackupAnswer]


# ---- queue ---------------------------------------------------------------------------------------------------------
class QueueItem(BaseModel):
    run_id: str
    tenant_id: str
    brand_id: str
    automation_id: str
    name: str
    trigger: str
    status: Literal["running", "queued"]
    priority: int
    priority_name: str
    created_at: WireTime
    started_at: WireTime | None
    attempt: int
    why: str | None
    why_text: str | None
    no_progress_since: WireTime | None = Field(description="it counts as running, but nothing has moved in it since then")


class QueueView(BaseModel):
    items: list[QueueItem]
    running: int
    waiting: int
    limits: dict[str, int] | None


class PriorityIn(_In):
    tenant_id: str = Field(max_length=64)
    priority: int = Field(ge=0, le=3, description="0 urgent, 1 a person waits, 2 on schedule, 3 can wait")
    reason: str = Field(min_length=5, max_length=500)


class PriorityOut(BaseModel):
    run_id: str
    priority: int
    priority_name: str


# ---- incidents -----------------------------------------------------------------------------------------------------
class IncidentIn(_In):
    title: str = Field(min_length=5, max_length=160)
    severity: Literal["warning", "critical"]
    what_happened: str = Field(min_length=10, max_length=2000)
    scope_level: Literal["global", "tenant", "brand", "platform", "provider"]
    scope_key: str | None = Field(default=None, max_length=200, description="the brand, platform or provider")
    tenant_id: str | None = Field(default=None, max_length=64)
    alert_id: str | None = Field(default=None, pattern=UUID_RE)


class IncidentReasonIn(_In):
    tenant_id: str = Field(max_length=64)
    reason: str = Field(min_length=5, max_length=500)


Cause = Literal["provider", "connection", "content", "software", "server", "person", "other"]


class IncidentRepairIn(_In):
    tenant_id: str = Field(max_length=64)
    repair: str = Field(min_length=10, max_length=2000, description="what was repaired")
    proof: str = Field(min_length=5, max_length=500, description="how one sees that it works again")
    cause: Cause


class GuardianIncident(BaseModel):
    incident_id: str
    tenant_id: str
    brand_id: str | None
    title: str
    severity: Literal["warning", "critical"]
    what_happened: str
    scope_level: str
    scope_key: str
    scope_name: str | None = Field(default=None, description="name of the client or brand; null: read the key")
    alert_id: str | None
    state: Literal["open", "repaired", "closed"]
    work_stopped: bool
    pause_ref: str | None
    opened_by: str
    opened_at: WireTime
    repair: str | None
    repair_proof: str | None
    cause: Cause | None
    repaired_by: str | None
    repaired_at: WireTime | None
    close_note: str | None
    closed_by: str | None
    closed_at: WireTime | None


class GuardianIncidentDetail(GuardianIncident):
    events: list[GuardianAlertEvent]


class GuardianIncidentList(BaseModel):
    items: list[GuardianIncident]


# ---- receivers -----------------------------------------------------------------------------------------------------
_NAME = r"^BN_ALERT_[A-Z0-9_]{2,60}$"


class ReceiverIn(_In):
    kind: Literal["telegram", "webhook"]
    name: str = Field(min_length=2, max_length=120)
    secret_name: str = Field(pattern=_NAME, description="the name of the setting with the key or the address, never its value")
    target_name: str | None = Field(default=None, pattern=_NAME, description="Telegram: the name of the setting with the chat")
    min_severity: Literal["warning", "critical"] = "critical"
    step: Literal[1, 2] = Field(default=1, description="1: at once. 2: another person, only when nobody has seen the alert in time")
    after_minutes: int | None = Field(default=None, ge=5, le=1440, description="step 2: so long after the first notice")


class ReceiverChangeIn(_In):
    version: int = Field(ge=1)
    enabled: bool
    min_severity: Literal["warning", "critical"]
    after_minutes: int | None = Field(default=None, ge=5, le=1440)


class ReceiverDelivery(BaseModel):
    result: Literal["delivered", "failed", "not_sent"]
    code: str
    receipt: str | None
    stand_in: bool
    at: WireTime | None = None


class Receiver(BaseModel):
    receiver_id: str
    kind: Literal["telegram", "webhook"]
    name: str
    secret_name: str
    target_name: str | None
    min_severity: Literal["warning", "critical"]
    enabled: bool
    step: Literal[1, 2]
    after_minutes: int | None
    version: int
    updated_by: str
    updated_at: WireTime
    last_delivery: ReceiverDelivery | None


class ReceiverList(BaseModel):
    delivery_enabled: bool
    items: list[Receiver]


class GuardianReads:
    """Whose data a person may read here, and the reads that need no store of their own."""

    def __init__(self, svc: Any, checks: Checks):
        self.db, self.store, self.checks = svc.db, checks.store, checks

    def tenants(self, p: Principal, tenant_id: str | None, *, operator: bool = False) -> list[str]:
        if is_platform_admin(p):
            if tenant_id:
                return [tenant_id]
            ids = self.store.tenant_ids()
            return list(dict.fromkeys([operator_tenant(), *ids])) if operator else ids
        if tenant_id not in (None, p.scope.tenant_id):
            raise ClientError(403, "SCOPE_DENIED", "client is outside the authenticated scope")
        return [p.scope.tenant_id]

    def alerts(self, p: Principal, tenant_id: str | None, state: str) -> dict[str, Any]:
        out: list[dict[str, Any]] = []
        for t in self.tenants(p, tenant_id, operator=True):
            with self.db.scoped(t) as conn:
                out += AL.rows(conn, t, state, {p.scope.brand_id} if p.scope.brand_id else None)
        return {"items": sorted(out, key=lambda a: a["last_seen_at"], reverse=True)[:500]}

    def alert(self, p: Principal, alert_id: str, *, seen: bool = False) -> dict[str, Any]:
        if seen and not p.human:  # it ends the reminders and the message to the second person (Mission 48)
            raise ClientError(403, "HUMAN_REQUIRED", "only a person can say that they have seen an alert")
        for t in self.tenants(p, None, operator=True):
            with self.db.scoped(t) as conn:
                a = AL.view_one(conn, t, alert_id)
                if a is None or (p.scope.brand_id and a["brand_id"] not in (None, p.scope.brand_id)):
                    continue
                return AL.seen(conn, t, alert_id, p.actor_id) or a if seen else a
        raise ClientError(404, "NOT_FOUND", "alert not found")

    def overview(self, p: Principal) -> dict[str, Any]:
        require_platform_admin(p)
        n = {"critical": 0, "warning": 0, "info": 0}
        for a in self.alerts(p, None, "open")["items"]:
            n[a["severity"]] += 1
        with self.db.scoped(operator_tenant()) as conn:
            m = ME.latest(conn, operator_tenant(), fresh_s=fresh_s())
        return {"checks": self.checks.last_pass(), "measurements": [x for x in m if x["measure"] not in ("check", "check_pass", "endings_pass") and not x["measure"].startswith(unusual.PREFIX)],
                "open_alerts": n}

    def links(self, p: Principal, tenant_id: str | None) -> dict[str, Any]:
        out = []
        for t in self.tenants(p, tenant_id):
            for b in [p.scope.brand_id] if p.scope.brand_id else self.checks._brands(t):
                out += self._links(p, t, b)
        return {"checks_enabled": destinations.enabled(), "items": out}

    def _links(self, p: Principal, tenant: str, brand: str) -> list[dict[str, Any]]:
        found = [{**x, "tenant_id": tenant} for x in self.checks.links.list(tenant, brand)]
        RegistryStore(self.db).say(p, tenant, brand, (x["content"]["look"] for x in found))
        return found

    def check_link(self, p: Principal, tenant: str, brand: str, url: str) -> dict[str, Any]:
        self.tenants(p, tenant)
        if p.scope.brand_id not in (None, brand):
            raise ClientError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        if not is_platform_admin(p) and not p.roles & {"tenant_admin", "brand_editor", "publisher"}:
            raise ClientError(403, "ROLE_REQUIRED", "checking a link needs the right to edit or publish")
        if not destinations.enabled():
            raise ClientError(409, "CHECKS_OFF", "checks of outside addresses are switched off on this computer")
        links = self.checks.links
        if url not in links.approved(tenant, brand):
            raise ClientError(404, "NOT_FOUND", "this link is not approved for the brand")
        links.check_one(tenant, brand, url, p.actor_id)
        links.check_due(tenant, brand, limit=0)
        return next(x for x in self._links(p, tenant, brand) if x["url"] == url)

    def connections(self, p: Principal, tenant_id: str | None) -> dict[str, Any]:
        out = []
        for t in self.tenants(p, tenant_id):
            with self.db.scoped(t) as conn:
                out += [{**x, "tenant_id": t} for x in connections.read(conn, t)
                        if p.scope.brand_id in (None, x["brand_id"])]
        return {"items": out}

    def refused(self, p: Principal, hours: int) -> dict[str, Any]:
        require_platform_admin(p)
        return {"hours": hours, "warn_from": access_refusals.WARN, "items": self.checks.refusals.list(hours)}

    def ends(self, p: Principal, tenant_id: str | None, days: int) -> dict[str, Any]:
        """The Super Admin: the platform and every client. A client's people: their own."""
        from brain_nexus.core.contracts import format_utc

        su = is_platform_admin(p)
        out = ends_soon.listing(self.db, self.checks.settings, self.tenants(p, tenant_id, operator=True), datetime.now(timezone.utc), platform_view=su,
                                brand=None if su else p.scope.brand_id, admin=su or (p.scope.brand_id is None and "tenant_admin" in p.roles), days=days)
        return {**out, "at": format_utc(out["at"]), "items": [{**x, "ends_at": format_utc(x["ends_at"])} for x in out["items"]]}

    def backups(self, p: Principal) -> dict[str, Any]:
        require_platform_admin(p)
        b = backups.read()
        return {**{k: b[k] for k in ("backup_at", "backup_where", "failed_at", "restore_at", "restore_problems", "away")},
                "answers": backups.judge(b, datetime.now().astimezone())}


# ---- how long events are kept ------------------------------------------------------------------------------------------
class KeepingRecord(BaseModel):
    days: int | None
    effective_from: WireTime
    person_name: str
    reason: str
    recorded_by: str
    recorded_at: WireTime


class KeepingNext(BaseModel):
    days: int | None
    from_at: WireTime


class EventKeepingView(BaseModel):
    version: int
    days: int | None = Field(description="the duration that counts now; null: without end")
    next: KeepingNext | None = Field(description="recorded, but it does not count yet")
    events: int
    oldest_at: WireTime | None
    last_text: str | None
    last_at: WireTime | None
    history: list[KeepingRecord]


class EventKeepingIn(_In):
    version: int = Field(ge=0)
    days: int | None = Field(ge=90, le=3650, description="null: without end")
    person_name: str = Field(min_length=3, max_length=120)
    reason: str = Field(min_length=5, max_length=500)


# ---- approvals and rights that ended ----------------------------------------------------------------------------------
class EndItem(BaseModel):
    item_id: str
    tenant_id: str
    brand_id: str
    job_id: str
    ending_id: str
    platform: str
    platform_ref: str | None
    todo: Literal["take_down_or_renew", "find_out"]
    state: Literal["open", "reported", "settled"]
    created_at: WireTime
    outcome: Literal["taken_down", "renewed", "never_public"] | None
    report_note: str | None
    observed_at: WireTime | None
    reported_by: str | None
    settled_by: str | None
    settled_at: WireTime | None
    why: Literal["expired", "revoked"] | None = None
    ended_at: WireTime | None = None


class WaitingPost(BaseModel):
    tenant_id: str
    brand_id: str
    job_id: str
    platform: str
    why: Literal["APPROVAL_EXPIRED", "RIGHTS_ENDED"]
    since: WireTime


class EndingList(BaseModel):
    items: list[EndItem]
    waiting: list[WaitingPost] = Field(description="posts that have not started and wait")
    sweep: GuardianPass


class EndReportIn(_In):
    tenant_id: str = Field(max_length=64)
    outcome: Literal["taken_down", "renewed", "never_public"]
    note: str = Field(min_length=5, max_length=500)
    observed_at: AwareDatetime


class EndConfirmIn(_In):
    tenant_id: str = Field(max_length=64)


def build_guardian_ops_router(svc: Any, checks: Checks | None = None) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/guardian", tags=["guardian"], responses=STANDARD_ERRORS)
    ch = checks or Checks(svc.db, svc.settings)
    cr = ConnectorRecords(svc.db, svc.settings)
    rd, inv, inc, q = GuardianReads(svc, ch), ch.inventory, Incidents(svc.db, svc.settings), Queue(svc.db, svc.settings)

    @r.get("/overview", response_model=GuardianOverview)
    def guardian_overview(authorization: Auth = None) -> dict[str, Any]:
        return _call(rd.overview, svc.principal(authorization))

    @r.post("/checks/run", response_model=GuardianPass)
    def guardian_run_checks(authorization: Auth = None) -> dict[str, Any]:
        def go(p: Principal) -> dict[str, Any]:
            require_platform_admin(p)
            ch.run()
            return ch.last_pass()
        return _call(go, svc.principal(authorization))

    # ---- alerts ----
    @r.get("/alerts", response_model=GuardianAlertList)
    def guardian_alerts(state: Literal["open", "resolved", "all"] = "open", tenant_id: Client = None, authorization: Auth = None) -> dict[str, Any]:
        return _call(rd.alerts, svc.principal(authorization), tenant_id, state)

    @r.get("/alerts/{alert_id}", response_model=GuardianAlertDetail)
    def guardian_alert(alert_id: Id, authorization: Auth = None) -> dict[str, Any]:
        return _call(rd.alert, svc.principal(authorization), alert_id)

    @r.post("/alerts/{alert_id}/seen", response_model=GuardianAlertDetail)
    def guardian_alert_seen(alert_id: Id, authorization: Auth = None) -> dict[str, Any]:
        return _call(rd.alert, svc.principal(authorization), alert_id, seen=True)

    # ---- renewals ----
    @r.get("/renewals", response_model=RenewalList)
    def guardian_renewals(tenant_id: Client = None, authorization: Auth = None) -> dict[str, Any]:
        return _call(inv.list, svc.principal(authorization), tenant_id)

    @r.post("/renewals", response_model=Renewal, status_code=201)
    def guardian_renewal_add(body: RenewalIn, tenant_id: Client = None, authorization: Auth = None) -> dict[str, Any]:
        return _call(inv.add, svc.principal(authorization), tenant_id, body.model_dump())

    @r.get("/renewals/{asset_id}", response_model=RenewalDetail)
    def guardian_renewal(asset_id: Id, tenant_id: Client = None, authorization: Auth = None) -> dict[str, Any]:
        return _call(inv.history, svc.principal(authorization), tenant_id, asset_id)

    @r.post("/renewals/{asset_id}/change", response_model=Renewal)
    def guardian_renewal_change(asset_id: Id, body: RenewalChangeIn, tenant_id: Client = None, authorization: Auth = None) -> dict[str, Any]:
        return _call(inv.change, svc.principal(authorization), tenant_id, asset_id, body.model_dump(exclude={"version"}), body.version)

    @r.post("/renewals/{asset_id}/renew", response_model=Renewal)
    def guardian_renewal_renew(asset_id: Id, body: RenewalProofIn, tenant_id: Client = None, authorization: Auth = None) -> dict[str, Any]:
        return _call(inv.renew, svc.principal(authorization), tenant_id, asset_id, **body.model_dump())

    @r.post("/renewals/{asset_id}/retire", response_model=Renewal)
    def guardian_renewal_retire(asset_id: Id, body: RenewalRetireIn, tenant_id: Client = None, authorization: Auth = None) -> dict[str, Any]:
        return _call(inv.retire, svc.principal(authorization), tenant_id, asset_id, body.reason, body.version)

    # ---- links, connections ----
    @r.get("/ends-soon", response_model=EndsList)
    def guardian_ends_soon(tenant_id: Client = None, days: Annotated[int, Query(ge=1, le=400)] = ends_soon.AHEAD, authorization: Auth = None) -> dict[str, Any]:
        return _call(rd.ends, svc.principal(authorization), tenant_id, days)

    @r.get("/links", response_model=GuardianLinkList)
    def guardian_links(tenant_id: Client = None, authorization: Auth = None) -> dict[str, Any]:
        return _call(rd.links, svc.principal(authorization), tenant_id)

    @r.post("/links/check", response_model=GuardianLink)
    def guardian_link_check(body: LinkCheckIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(rd.check_link, svc.principal(authorization), body.tenant_id, body.brand_id, body.url)

    @r.get("/connections", response_model=GuardianConnectionList)
    def guardian_connections(tenant_id: Client = None, authorization: Auth = None) -> dict[str, Any]:
        return _call(rd.connections, svc.principal(authorization), tenant_id)

    @r.get("/refused-requests", response_model=RefusedRequestList)
    def guardian_refused_requests(hours: Annotated[int, Query(ge=1, le=720)] = 24, authorization: Auth = None) -> dict[str, Any]:
        return _call(rd.refused, svc.principal(authorization), hours)

    # ---- providers ----
    @r.get("/providers", response_model=ProviderHealth)
    def guardian_providers(authorization: Auth = None) -> dict[str, Any]:
        def go(p: Principal) -> dict[str, Any]:
            require_platform_admin(p)
            return {"runway": ch.runway.read(), "models": ch.models.read(), "plans": ch.plans.read()}
        return _call(go, svc.principal(authorization))

    @r.get("/provider-errors", response_model=ProviderErrorList)
    def guardian_provider_errors(tenant_id: Client = None, days: Annotated[int, Query(ge=1, le=90)] = 7, authorization: Auth = None) -> dict[str, Any]:
        def go(p: Principal) -> dict[str, Any]:
            return ch.errors.read(rd.tenants(p, tenant_id, operator=True), brand=p.scope.brand_id, days=days)
        return _call(go, svc.principal(authorization))

    @r.get("/open-orders", response_model=OpenOrderList)
    def guardian_open_orders(authorization: Auth = None) -> dict[str, Any]:
        return _call(ch.orders.view, svc.principal(authorization))

    @r.post("/open-orders/{request_id}/settle", response_model=SettledOrder)
    def guardian_settle_order(request_id: Annotated[str, Path(pattern=UUID_RE)], body: SettleIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(ch.orders.settle, svc.principal(authorization), request_id, body.tenant_id, body.charged_usd, body.evidence)

    @r.post("/balances", response_model=BalanceStatement, status_code=201)
    def guardian_balance(body: BalanceIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(ch.runway.state_balance, svc.principal(authorization), body.provider_id, **body.model_dump(exclude={"provider_id"}))

    @r.post("/plans", response_model=ProviderPlan, status_code=201)
    def guardian_plan(body: ProviderPlanIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(ch.plans.state_plan, svc.principal(authorization), body.provider_id, **body.model_dump(exclude={"provider_id"}))

    @r.post("/plans/{provider_id}/test", response_model=ProviderPlan)
    def guardian_plan_test(provider_id: Annotated[str, Path(pattern=r"^[a-z][a-z0-9_-]{0,63}$")], body: ProviderPlanTestIn,
                           authorization: Auth = None) -> dict[str, Any]:
        return _call(ch.plans.test, svc.principal(authorization), provider_id, **body.model_dump())

    # ---- connectors ----
    @r.get("/connectors", response_model=ConnectorStateList)
    def guardian_connectors(authorization: Auth = None) -> dict[str, Any]:
        return _call(cr.read, svc.principal(authorization))

    @r.post("/connectors/{connector_id}/records", response_model=ConnectorState, status_code=201)
    def guardian_connector_record(connector_id: ConnectorId, body: ConnectorRecordIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(cr.record, svc.principal(authorization), connector_id, **body.model_dump())

    @r.post("/connectors/{connector_id}/review", response_model=ConnectorState)
    def guardian_connector_review(connector_id: ConnectorId, body: ConnectorReviewIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(cr.review, svc.principal(authorization), connector_id, **body.model_dump())

    @r.post("/connectors/{connector_id}/stop", response_model=ConnectorState)
    def guardian_connector_stop(connector_id: ConnectorId, body: ConnectorStopIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(cr.stop, svc.principal(authorization), connector_id, **body.model_dump())

    @r.get("/balances/{provider_id}", response_model=BalanceStatementList)
    def guardian_balances(provider_id: Annotated[str, Path(pattern=r"^[a-z][a-z0-9_-]{0,63}$")], authorization: Auth = None) -> dict[str, Any]:
        def go(p: Principal) -> dict[str, Any]:
            require_platform_admin(p)
            return {"items": ch.runway.statements(provider_id)}
        return _call(go, svc.principal(authorization))

    @r.get("/backups", response_model=BackupHealth)
    def guardian_backups(authorization: Auth = None) -> dict[str, Any]:
        return _call(rd.backups, svc.principal(authorization))

    # ---- how long events are kept ----
    @r.get("/event-keeping", response_model=EventKeepingView)
    def guardian_event_keeping(authorization: Auth = None) -> dict[str, Any]:
        def go(p: Principal) -> dict[str, Any]:
            require_platform_admin(p)
            return ch.keeping.read()
        return _call(go, svc.principal(authorization))

    @r.post("/event-keeping", response_model=EventKeepingView, status_code=201)
    def guardian_event_keeping_record(body: EventKeepingIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(lambda p: ch.keeping.record(p, **body.model_dump()), svc.principal(authorization))

    # ---- queue ----
    @r.get("/queue", response_model=QueueView)
    def guardian_queue(tenant_id: Client = None, authorization: Auth = None) -> dict[str, Any]:
        return _call(q.read, svc.principal(authorization), tenant_id)

    @r.post("/queue/{run_id}/priority", response_model=PriorityOut)
    def guardian_queue_priority(run_id: Id, body: PriorityIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(q.set_priority, svc.principal(authorization), body.tenant_id, run_id, body.priority, body.reason)

    # ---- approvals and rights that ended ----
    @r.get("/endings", response_model=EndingList)
    def guardian_endings(tenant_id: Client = None, authorization: Auth = None) -> dict[str, Any]:
        def go(p: Principal) -> dict[str, Any]:
            return ch.endings.list(rd.tenants(p, tenant_id), p.scope.brand_id)
        return _call(go, svc.principal(authorization))

    @r.post("/endings/{item_id}/report", response_model=EndItem)
    def guardian_ending_report(item_id: Id, body: EndReportIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(ch.endings.report, svc.principal(authorization), body.tenant_id, item_id, body.outcome, body.note, body.observed_at)

    @r.post("/endings/{item_id}/confirm", response_model=EndItem)
    def guardian_ending_confirm(item_id: Id, body: EndConfirmIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(ch.endings.confirm, svc.principal(authorization), body.tenant_id, item_id)

    # ---- incidents ----
    @r.get("/incidents", response_model=GuardianIncidentList)
    def guardian_incidents(state: Literal["open", "repaired", "closed", "unfinished", "all"] = "all", tenant_id: Client = None,
                           authorization: Auth = None) -> dict[str, Any]:
        return {"items": _call(inc.list, svc.principal(authorization), tenant_id, state)}

    @r.post("/incidents", response_model=GuardianIncident, status_code=201)
    def guardian_incident_open(body: IncidentIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(inc.open, svc.principal(authorization), body.model_dump())

    @r.get("/incidents/{incident_id}", response_model=GuardianIncidentDetail)
    def guardian_incident(incident_id: Id, tenant_id: Client = None, authorization: Auth = None) -> dict[str, Any]:
        return _call(inc.one, svc.principal(authorization), tenant_id, incident_id)

    @r.post("/incidents/{incident_id}/freeze", response_model=GuardianIncident)
    def guardian_incident_freeze(incident_id: Id, body: IncidentReasonIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(inc.freeze, svc.principal(authorization), body.tenant_id, incident_id, body.reason)

    @r.post("/incidents/{incident_id}/release", response_model=GuardianIncident)
    def guardian_incident_release(incident_id: Id, body: IncidentReasonIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(inc.release, svc.principal(authorization), body.tenant_id, incident_id, body.reason)

    @r.post("/incidents/{incident_id}/notes", response_model=GuardianIncident)
    def guardian_incident_note(incident_id: Id, body: IncidentReasonIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(inc.note, svc.principal(authorization), body.tenant_id, incident_id, body.reason)

    @r.post("/incidents/{incident_id}/repair", response_model=GuardianIncident)
    def guardian_incident_repair(incident_id: Id, body: IncidentRepairIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(inc.repair, svc.principal(authorization), body.tenant_id, incident_id, body.repair, body.proof, body.cause)

    @r.post("/incidents/{incident_id}/refuse-repair", response_model=GuardianIncident)
    def guardian_incident_refuse(incident_id: Id, body: IncidentReasonIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(inc.refuse_repair, svc.principal(authorization), body.tenant_id, incident_id, body.reason)

    @r.post("/incidents/{incident_id}/close", response_model=GuardianIncident)
    def guardian_incident_close(incident_id: Id, body: IncidentReasonIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(inc.close, svc.principal(authorization), body.tenant_id, incident_id, body.reason)

    # ---- receivers ----
    @r.get("/receivers", response_model=ReceiverList)
    def guardian_receivers(authorization: Auth = None) -> dict[str, Any]:
        return _call(ch.receivers.list, svc.principal(authorization))

    @r.post("/receivers", response_model=Receiver, status_code=201)
    def guardian_receiver_add(body: ReceiverIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(ch.receivers.add, svc.principal(authorization), **body.model_dump())

    @r.post("/receivers/{receiver_id}", response_model=Receiver)
    def guardian_receiver_change(receiver_id: Id, body: ReceiverChangeIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(ch.receivers.change, svc.principal(authorization), receiver_id, enabled_=body.enabled, min_severity=body.min_severity,
                     version=body.version, after_minutes=body.after_minutes)

    @r.post("/receivers/{receiver_id}/test", response_model=ReceiverDelivery)
    def guardian_receiver_test(receiver_id: Id, authorization: Auth = None) -> dict[str, Any]:
        return _call(ch.receivers.test, svc.principal(authorization), receiver_id)

    return r


__all__ = ["build_guardian_ops_router"]
