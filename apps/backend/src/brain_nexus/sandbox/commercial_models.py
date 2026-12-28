"""Bodies and answers of ``commercial_router`` and ``my_plan_router`` (Mission 45, T29 to T43)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from brain_nexus.core.commercial.prices import AddOn, PlanTerms

Class = Literal["reconciled", "measured", "estimated", "unknown", "not_charged", "simulated"]
Group = Literal["provider", "client", "brand", "platform", "role", "department", "workflow", "format", "piece", "attempt", "operation", "model",
                "day", "part", "file"]
State = Literal["draft", "trial", "active", "grace", "suspended", "expired"]
Period = Literal["month", "year"]
Provider = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")
Slug = Field(pattern=r"^[a-z0-9][a-z0-9_-]{1,62}$")
Reason = Field(min_length=5, max_length=500)
Person = Field(min_length=3, max_length=120)
Money = Field(ge=1, le=10**15)


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---- supplier costs -----------------------------------------------------------------------------------------------------------
class CostOut(BaseModel):
    cost_class: Class = Field(alias="class")
    currency: str
    micro: int | None = Field(description="millionths of the currency; null: not known")
    inr_micropaisa: int | None = Field(description="null: no exchange rate was entered")
    rate_ref: str | None
    fx_ref: str | None
    fx_rate: str | None
    example: bool = Field(description="a rate that is only an example was used")


class OrderOut(BaseModel):
    request_id: str
    tenant_id: str
    client_name: str | None
    brand_id: str | None
    brand_name: str | None
    provider_id: str
    account: str | None = Field(description="the paid account that was used, as a person named it; null: not named")
    operation: str
    model_id: str | None
    state: str
    attempt: int | None
    tries: int
    part: str | None
    asset_sha256: str | None = Field(description="the stored file this order made; null: none, or not known")
    role_id: str | None
    role_name: str | None
    department: str | None
    workflow_id: str | None
    workflow_name: str | None
    execution_id: str | None
    content_id: str | None
    content_title: str | None
    platform: str | None
    format: str | None
    delivered: bool | None
    decision: str | None
    checked: str | None
    input_units: int | None
    output_units: int | None
    provider_credits: int | None
    day: str
    created_at: str
    seconds: float | None
    synthetic: bool
    cost: CostOut


class OrderEnded(BaseModel):
    state: Literal["CANCELLED"]


class ClassSum(BaseModel):
    orders: int
    usd_micro: int
    inr_micropaisa: int
    without_inr: int = Field(description="orders of this class without an amount in rupees")


class CostSum(BaseModel):
    orders: int
    real_orders: int
    failed_orders: int
    unclear_orders: int
    classes: dict[str, ClassSum]
    total_inr_micropaisa: int | None = Field(description="only when every real order has an amount in rupees")
    total_usd_micro: int | None
    examples: bool


class CostGroup(CostSum):
    value: str | None
    name: str | None
    client_name: str | None


class PiecesOut(BaseModel):
    with_real_orders: int
    delivered: int
    inr_micropaisa_per_delivered: int | None


class AdjustmentOut(BaseModel):
    provider_id: str
    invoice_id: str
    currency: str
    adjustment_micro: int
    person_name: str
    decided_at: str


class BesideThePrice(BaseModel):
    """What the invoices of one provider name beside the price. No rate of a tax is assumed: null is "not named", not zero."""

    provider_id: str
    currency: str
    invoices: int
    tax_micro: int | None
    fee_micro: int | None
    without_tax: int = Field(description="invoices that name no tax, or not its amount")
    without_fee: int


class CostReport(BaseModel):
    start: str
    end: str
    group: Group
    totals: CostSum
    groups: list[CostGroup]
    group_count: int
    orders: list[OrderOut] | None
    order_count: int | None
    pieces: PiecesOut
    adjustments: list[AdjustmentOut]
    beside_the_price: list[BesideThePrice] = Field(description="taxes and payment fees of real invoices; in no total of this report")


class ReportedCost(BaseModel):
    """A shared cost that counts and touches the period; its amount is the whole one, not cut to the days."""

    cost_id: str
    name: str
    category: str
    purpose: Literal["OPERATION", "GROWTH"] | None
    currency: str
    amount_micro: int
    tax_micro: int | None
    fee_micro: int | None
    period_start: str
    period_end: str
    example: bool


class OperationClient(BaseModel):
    tenant_id: str
    client_name: str
    costs: CostSum
    pieces: int
    pieces_delivered: int
    credits_used_microcredits: int


class OperationReport(BaseModel):
    """What running the business cost and delivered. It holds no figure of the report about growth."""

    start: str
    end: str
    costs: CostSum
    without_a_purpose: CostSum = Field(description="orders that name neither a piece nor an agent; in no other sum")
    clients: list[OperationClient]
    shared_costs: list[ReportedCost]
    beside_the_price: list[BesideThePrice]


class DepartmentCost(BaseModel):
    department: str
    costs: CostSum


class Applications(BaseModel):
    waiting: int
    approved: int
    refused: int


class GrowthReport(BaseModel):
    """What was done to grow, and what came of it. It holds no figure of the report about operation."""

    start: str
    end: str
    costs: CostSum
    departments: list[DepartmentCost]
    shared_costs: list[ReportedCost]
    active_clients: int
    new_clients: int
    running_subscriptions: int
    subscription_events: dict[str, int]
    applications: Applications


class EngineRow(BaseModel):
    engine: str
    orders: int
    succeeded: int
    failed: int
    unclear: int
    repeats: int
    pieces: int
    pieces_accepted: int
    pieces_refused: int
    checks_passed: int
    checks_failed: int
    usd_micro_per_success: int | None
    inr_micropaisa_per_success: int | None
    cost_classes: list[Class]
    median_seconds: float | None
    few: bool


class EngineWork(BaseModel):
    operation: str
    part: str | None
    engines: list[EngineRow]
    comparable: bool


class EngineReport(BaseModel):
    start: str
    end: str
    items: list[EngineWork]


class Second(BaseModel):
    """Whether another named administrator approved an entry. Without it the entry does not count."""

    kind: Literal["CREDIT_PRICE", "PLAN_TERMS", "SUPPLIER_RATE", "EXCHANGE_RATE", "SHARED_COST"]
    ref: str
    state: Literal["not_needed", "waiting", "approved", "refused"] = Field(description="not_needed: entered before a second person was asked")
    own: bool = Field(description="the person who looks entered it, and so can never decide")
    person_name: str | None
    reason: str | None
    decided_by: str | None
    decided_at: str | None


class SecondIn(_In):
    kind: Literal["CREDIT_PRICE", "PLAN_TERMS", "SUPPLIER_RATE", "EXCHANGE_RATE", "SHARED_COST"]
    ref: str = Field(min_length=1, max_length=200)
    outcome: Literal["APPROVED", "REFUSED"]
    person_name: str = Person
    reason: str = Reason


Stated = Literal["NOT_INCLUDED", "INCLUDED", "NOT_KNOWN"]


class RateCard(BaseModel):
    taxes: Stated | None = Field(description="whether the rate has taxes in it; null: nobody said")
    fees: Stated | None = Field(description="whether the rate has payment fees in it; null: nobody said")
    rate_card_id: str
    provider_id: str
    meter: str
    unit: str
    version: int
    rate_per_unit: str | None
    currency: str
    effective_from: str
    source_ref: str | None
    recorded_by: str
    created_at: str
    example: bool
    in_force: bool
    second: Second


class FxRate(BaseModel):
    fx_id: str
    from_currency: str
    rate: str | None
    as_of: str
    source_ref: str | None
    recorded_by: str
    created_at: str
    example: bool
    in_force: bool
    second: Second


class Meter(BaseModel):
    provider_id: str
    meter: str
    unit: str


class Rates(BaseModel):
    cards: list[RateCard]
    fx: list[FxRate]
    meters: list[Meter]


class RateIn(_In):
    provider_id: str = Provider
    meter: str = Field(pattern=r"^[a-z][a-z_]{1,40}$")
    unit: str = Field(pattern=r"^[a-z][a-z_]{1,40}$")
    rate_per_unit: Decimal = Field(ge=0, max_digits=24, decimal_places=12)
    currency: Literal["USD", "INR"]
    effective_from: datetime
    source_ref: str = Field(min_length=3, max_length=300)
    example: bool
    taxes: Stated = "NOT_KNOWN"
    fees: Stated = "NOT_KNOWN"
    expected_version: int = Field(ge=0)


class FxIn(_In):
    from_currency: str = Field(pattern=r"^[A-Z]{3}$")
    rate: Decimal = Field(gt=0, max_digits=24, decimal_places=9)
    as_of: datetime
    source_ref: str = Field(min_length=3, max_length=300)
    example: bool


class ShareOut(BaseModel):
    client_id: str
    client_name: str
    weight: str | None
    share_micro: int
    share_inr_micropaisa: int | None


class SharedCost(BaseModel):
    cost_id: str
    name: str
    category: str
    provider_id: str | None
    amount_micro: int
    currency: str
    inr_micropaisa: int | None
    period_start: str
    period_end: str
    basis: Literal["EQUAL", "USAGE", "WEIGHTS", "NOT_SHARED_YET"]
    source_ref: str
    example: bool
    replaces: str | None
    replaced: bool
    tax_micro: int | None = Field(description="beside the amount, never in it; null: not named")
    fee_micro: int | None = Field(description="payment fees beside the amount; null: not named")
    purpose: Literal["OPERATION", "GROWTH"] | None = Field(description="the report it belongs to; null: nobody said")
    reason: str
    recorded_by: str
    recorded_at: str
    shares: list[ShareOut]
    second: Second
    correction_waits: bool = Field(description="a correction of this cost waits for a second person; until then this one counts")


class ClientRef(BaseModel):
    tenant_id: str
    name: str


class SharedCosts(BaseModel):
    items: list[SharedCost]
    clients: list[ClientRef]


class ShareIn(_In):
    client_id: str = Slug
    weight: Decimal | None = Field(default=None, ge=0, le=1, decimal_places=12)


class SharedCostIn(_In):
    name: str = Field(min_length=3, max_length=200)
    category: Literal["subscription", "compute", "storage", "research", "other"]
    provider_id: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    amount_micro: int = Money
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    period_start: date
    period_end: date
    basis: Literal["EQUAL", "USAGE", "WEIGHTS", "NOT_SHARED_YET"]
    shares: list[ShareIn] = Field(default_factory=list, max_length=500)
    source_ref: str = Field(min_length=3, max_length=300)
    example: bool
    replaces: str | None = Field(default=None, max_length=64)
    tax_micro: int | None = Field(default=None, ge=0, le=10**15, description="as the document names it; null: it names none")
    fee_micro: int | None = Field(default=None, ge=0, le=10**15)
    purpose: Literal["OPERATION", "GROWTH"] | None = None
    reason: str = Reason


Charge = Literal["PRICE", "TAX", "PAYMENT_FEE"]


class SupplierInvoiceLine(BaseModel):
    charge: Charge | None = Field(description="null: nobody said; it is compared like a price")
    line_id: str
    revision: int
    meter: str
    quantity: str | None
    amount: str | None
    replaced: bool


class SupplierInvoice(BaseModel):
    provider_id: str
    invoice_id: str
    currency: str
    period_start: str
    period_end: str
    example: bool
    revision: int
    price_micro: int | None
    tax_micro: int | None = Field(description="null: the invoice names no tax, or not its amount")
    fee_micro: int | None
    case_id: str | None = Field(description="the newest comparison of all invoices of this provider and period")
    lines: list[SupplierInvoiceLine]


class CaseDecision(BaseModel):
    outcome: Literal["INVOICE_ACCEPTED", "ASKED_PROVIDER", "EXPLAINED"]
    adjustment_micro: int | None
    person_name: str
    reason: str
    decided_by: str
    decided_at: str


class BillingCase(BaseModel):
    case_id: str
    provider_id: str
    invoice_id: str
    currency: str
    kind: Literal["MATCH", "DIFFERENCE", "NOT_COMPARABLE"]
    invoiced_micro: int | None
    measured_micro: int | None
    estimated_micro: int | None
    unknown_orders: int
    booked_micro: int = Field(description="differences that a person accepted before; not counted again")
    difference_micro: int | None
    opened_by: str
    opened_at: str
    decisions: list[CaseDecision]
    latest: bool
    open: bool


class WaitingInvoice(BaseModel):
    provider_id: str
    month: str
    orders: int


class SupplierInvoices(BaseModel):
    invoices: list[SupplierInvoice]
    cases: list[BillingCase]
    waiting: list[WaitingInvoice]
    new_lines: int | None
    ignored_lines: int | None


class SupplierLineIn(_In):
    line_id: str = Field(min_length=1, max_length=100)
    meter: str = Field(pattern=r"^[a-z][a-z_]{1,40}$")
    quantity: Decimal | None = Field(default=None, ge=0, max_digits=24, decimal_places=6)
    amount: Decimal | None = Field(default=None, max_digits=18, decimal_places=6, description="negative: the provider gives it back")
    charge: Charge = "PRICE"


class SupplierInvoiceIn(_In):
    provider_id: str = Provider
    invoice_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,99}$")
    revision: int = Field(ge=1, le=100)
    currency: Literal["USD", "INR"]
    period_start: date
    period_end: date
    example: bool
    lines: list[SupplierLineIn] = Field(min_length=1, max_length=200)


class SupplierInvoiceRef(_In):
    provider_id: str = Provider
    invoice_id: str = Field(min_length=1, max_length=100)


class CaseDecisionIn(_In):
    outcome: Literal["INVOICE_ACCEPTED", "ASKED_PROVIDER", "EXPLAINED"]
    person_name: str = Person
    reason: str = Reason


# ---- prices and plans -----------------------------------------------------------------------------------------------------------
class PriceVersion(BaseModel):
    version: int
    status: Literal["EXAMPLE", "OWNER_SET"]
    currency: str
    credit_price_micropaisa: int
    credit_basis_micropaisa: int | None
    spread_micropaisa: int | None
    charges: dict[str, int]
    effective_from: str
    rolls_back_to: int | None
    person_name: str
    reason: str
    recorded_by: str
    recorded_at: str
    in_force: bool
    second: Second


class PriceVersions(BaseModel):
    items: list[PriceVersion]
    in_force: int | None
    pipelines: dict[str, str]
    work: dict[str, str] = Field(description="work outside a finished piece and the unit it is counted in; a price may leave it out")
    extra_key: str = Field(description="the name under which ``charges`` holds the share for extra work of a piece, in percent")
    spread_note: str


class PriceIn(_In):
    status: Literal["EXAMPLE", "OWNER_SET"] = "EXAMPLE"
    credit_price_micropaisa: int | None = Field(default=None, ge=1, le=10**15)
    credit_basis_micropaisa: int | None = Field(default=None, ge=1, le=10**15)
    charges: dict[str, int] | None = None
    effective_from: datetime | None = None
    rolls_back_to: int | None = Field(default=None, ge=1)
    person_name: str = Person
    reason: str = Reason
    expected_version: int = Field(ge=0)


class PlanVersion(BaseModel):
    version: int
    terms: PlanTerms
    status: Literal["EXAMPLE", "OWNER_SET"]
    person_name: str
    reason: str
    recorded_by: str
    recorded_at: str
    second: Second


class PlanWithTerms(BaseModel):
    plan_id: str
    name: str
    limits: dict[str, int]
    active: bool
    version: int
    terms: PlanVersion | None
    history: list[PlanVersion]


class PlansWithTerms(BaseModel):
    items: list[PlanWithTerms]
    pipelines: dict[str, str]


class PlanTermsIn(_In):
    terms: PlanTerms
    status: Literal["EXAMPLE", "OWNER_SET"]
    person_name: str = Person
    reason: str = Reason
    expected_version: int = Field(ge=0)


# ---- a client's subscription, credits and documents --------------------------------------------------------------------------------
class NextPlan(BaseModel):
    plan_id: str
    plan_name: str | None
    billing_period: Period


class SubscriptionOut(BaseModel):
    subscription_id: str
    plan_id: str
    plan_name: str
    plan_version: int
    terms_status: str | None
    billing_period: Period
    state: State
    works: bool
    period_no: int
    period_start: str | None
    period_end: str | None
    grace_until: str | None
    grace_days: int
    payment_needed: bool
    ends_at_period_end: bool
    after_end: Literal["STOP", "GO_ON"]
    next_plan: NextPlan | None
    add_ons: list[AddOn]
    offered_add_ons: list[AddOn]
    simulated: bool
    version: int
    price_version: int
    price_paisa: int | None = Field(description="null: not decided, or this person does not see it")
    credits_per_period_microcredits: int
    unused_credits: Literal["end", "stay"]
    pipelines: list[str] | None
    platforms: list[str] | None
    charges: dict[str, int | None]
    created_at: str


class SubscriptionEvent(BaseModel):
    event: str
    from_state: str | None
    to_state: str
    happened_at: str
    detail: dict[str, Any] | None = None
    actor_id: str | None = None
    recorded_at: str | None = None


class WorkException(BaseModel):
    """The newest record that lets a client work without a subscription."""
    state: Literal["in_force", "over", "withdrawn", "replaced"]
    origin: Literal["person", "system"]
    valid_until: str | None
    recorded_at: str
    reason: str | None = Field(description="for the platform only")
    actor_id: str | None = Field(description="for the platform only")


class WorkExceptionIn(_In):
    reason: str = Reason
    valid_until: AwareDatetime


class WorkExceptionEnd(_In):
    reason: str = Reason


class SubscriptionView(BaseModel):
    subscription: SubscriptionOut | None
    history: list[SubscriptionEvent]
    may_work: bool = Field(description="new paid work may start: a running subscription, or a recorded exception")
    exception: WorkException | None


class ClientCommercial(BaseModel):
    tenant_id: str
    name: str
    client_status: str
    state: State | None
    plan_name: str | None
    period_end: str | None
    works: bool
    available_microcredits: int | None
    held_microcredits: int | None
    used_this_period_microcredits: int | None
    draft_documents: int
    unpaid_documents: int


class ClientsCommercial(BaseModel):
    items: list[ClientCommercial]


class SubscriptionStart(_In):
    plan_id: str = Field(min_length=1, max_length=64)
    billing_period: Period
    with_trial: bool = False
    payment_needed: bool = False
    reason: str = Reason


class PlanChange(_In):
    plan_id: str = Field(min_length=1, max_length=64)
    billing_period: Period
    when: Literal["now", "period_end"]
    reason: str = Reason
    expected_version: int = Field(ge=0)


class SubscriptionAct(_In):
    action: Literal["end_later", "keep", "end_now", "suspend", "restore", "go_on", "stop"]
    go_on_without: bool = Field(default=False, description="after the end the client works on under its own limits")
    reason: str = Reason
    expected_version: int = Field(ge=0)


class AddOnOrder(_In):
    add_on_id: str = Field(min_length=2, max_length=41)
    reason: str = Reason
    expected_version: int = Field(ge=0)


class EndingCredits(BaseModel):
    microcredits: int
    ends_at: str
    kind: str | None


class CreditEntry(BaseModel):
    entry_id: str
    kind: Literal["grant", "reserve", "settle", "release", "adjustment", "expiry"]
    available_change: int
    held_change: int
    used_change: int
    reason: str | None
    grant_kind: str | None
    ends_at: str | None
    brand_id: str | None
    piece: str | None
    price_version: int | None
    hold_id: str | None
    created_at: str


class CreditHold(BaseModel):
    reservation_id: str
    amount_microcredits: int
    state: Literal["RESERVED", "SETTLED", "RELEASED"]
    settled_microcredits: int | None
    refunded_microcredits: int
    used_by_brand_id: str | None
    pipeline: str | None
    piece: str | None
    price_version: int | None
    work_kind: str | None
    parent_reservation_id: str | None = Field(description="the hold of the piece this extra work belongs to")
    unit: str | None
    quantity: int | None
    created_at: str
    closed_at: str | None


class WalletOut(BaseModel):
    exists: bool
    available_microcredits: int | None
    held_microcredits: int | None
    used_microcredits: int | None
    used_this_period_microcredits: int | None
    ending: list[EndingCredits]
    entries: list[CreditEntry]
    holds: list[CreditHold]
    balanced: bool | None


class CreditsGive(_In):
    microcredits: int = Money
    kind: Literal["promotional", "manual"]
    ends_at: datetime | None = None
    reason: str = Reason


class CreditsCorrect(_In):
    microcredits: int = Field(ge=-10**15, le=10**15)
    reason: str = Reason


class CreditsRefund(_In):
    microcredits: int = Money
    reason: str = Reason


class ReasonIn(_In):
    reason: str = Reason


class InvoiceLine(BaseModel):
    text: str
    quantity: int
    unit_paisa: int
    amount_paisa: int


class InvoiceEvent(BaseModel):
    event: str
    created_at: str
    detail: dict[str, Any] | None = None
    actor_id: str | None = None


class InvoiceOut(BaseModel):
    invoice_id: str
    kind: Literal["INVOICE", "CREDIT_NOTE"]
    corrects: str | None
    status: Literal["DRAFT", "ISSUED", "DISCARDED"]
    number: str | None
    period_start: str | None
    period_end: str | None
    currency: str
    price_version: int | None
    lines: list[InvoiceLine]
    net_paisa: int
    tax_rate_percent: str | None = Field(description="null: nobody decided a tax rate")
    tax_note: str | None
    tax_paisa: int | None
    total_paisa: int | None
    amount_due_paisa: int
    credited_paisa: int
    due_on: str | None
    payment: Literal["not_needed", "open", "waiting", "failed", "paid"]
    simulated: bool
    created_at: str
    issued_at: str | None
    events: list[InvoiceEvent]


class InvoiceList(BaseModel):
    items: list[InvoiceOut]


class TaxIn(_In):
    tax_rate_percent: Decimal | None = Field(default=None, ge=0, le=100, max_digits=7, decimal_places=4)
    tax_note: str | None = Field(default=None, max_length=300)
    due_on: date | None = None


class CreditNoteIn(_In):
    net_paisa: int = Field(ge=1, le=10**15)
    reason: str = Reason


class PaymentAnswer(_In):
    answer: Literal["payment.pending", "payment.failed", "payment.succeeded"]


class PaymentEventOut(BaseModel):
    outcome: str
    acted: bool


# ---- the client's own page ---------------------------------------------------------------------------------------------------------
class LimitUse(BaseModel):
    limit: str
    text: str
    allowed: int | None
    in_use: int | None = Field(description="null: not counted here")


class CreditPrice(BaseModel):
    version: int
    currency: str
    micropaisa: int
    status: Literal["EXAMPLE", "OWNER_SET"]


class BrandLimit(BaseModel):
    """The credits of the client that one brand may use in this month (India)."""

    brand_id: str
    brand_name: str
    month_microcredits: int | None = Field(description="null: no limit of its own; the brand shares the client's credits")
    used_microcredits: int = Field(description="used, and held for pieces in work, by pieces that were started this month")
    left_microcredits: int | None
    version: int = Field(description="0: never set")
    reason: str | None
    changed_by: str | None
    changed_at: str | None


class BrandLimitList(BaseModel):
    items: list[BrandLimit]
    may_change: bool


class BrandLimitIn(_In):
    month_microcredits: int | None = Field(ge=0, le=10**15, description="null: take the limit away; 0: nothing may start")
    reason: str = Reason
    expected_version: int = Field(ge=0)


class MyPlan(SubscriptionView):
    limits: list[LimitUse]
    credits: WalletOut
    sees_documents: bool
    own_brands_only: bool  # the list of changes names only the pieces of this person's brands; the totals are the client's
    monthly_credit_limit_microcredits: int | None
    credit_price: CreditPrice | None
    payments_on: bool


# ---- a client's data ---------------------------------------------------------------------------------------------------------------
class PrivacyRule(BaseModel):
    rule: Literal["ERASE", "KEEP"]
    what: str


class PrivacyRequest(BaseModel):
    request_id: str
    kind: Literal["EXPORT", "DELETION"]
    state: Literal["requested", "approved", "refused", "withdrawn", "done"]
    reason: str
    requested_by: str
    requested_at: str
    decided_at: str | None
    decision_reason: str | None
    not_before: str | None
    records_kept_to: str | None
    result: dict[str, Any] | None
    done_at: str | None


class LegalHold(BaseModel):
    entry_id: str
    reason: str
    person_name: str
    recorded_at: str


class PrivacyState(BaseModel):
    requests: list[PrivacyRequest]
    on_hold: bool
    holds: list[LegalHold]


class MyData(PrivacyState):
    rules: list[PrivacyRule]
    waiting_days: list[int]
    not_reached: list[str]


class ClientData(PrivacyState):
    tenant_id: str
    name: str
    client_status: str


class ClientsData(BaseModel):
    items: list[ClientData]
    rules: list[PrivacyRule]
    waiting_days: list[int]
    not_reached: list[str]


class ExportIn(_In):
    with_files: bool = False


class DeletionDecision(_In):
    approve: bool
    reason: str = Reason
    waiting_days: int = Field(default=14, ge=7, le=90)
    records_kept_to: date | None = Field(default=None, description="null: not decided; the records stay")


class HoldIn(_In):
    lifts: str | None = Field(default=None, max_length=64)
    person_name: str = Person
    reason: str = Reason


class Problem(BaseModel):
    code: str
    text: str


class MissingFiles(BaseModel):
    place: str
    records: int
    bytes_not_found: int | None


class LossSaid(BaseModel):
    by: str
    person_name: str
    reason: str
    at: str


class FilesLost(_In):
    person_name: str = Person
    reason: str = Reason


class DeletionPreview(BaseModel):
    request_id: str
    rows: int
    tables: dict[str, int]
    undecided: dict[str, int]
    files_elsewhere: int
    folders: int
    missing: list[MissingFiles] = Field(description="places that should hold files of the client and show none of them")
    loss_stated: LossSaid | None = Field(description="one person said that these files are lost for good; a second one has to confirm it")
    loss_confirmed: bool
    problems: list[Problem]


class CarryOut(_In):
    confirm: str = Field(min_length=1, max_length=64, description="the id of the client, typed again")


class SupportEntry(BaseModel):
    at: str
    what: str
    read_only: bool
    reason: str | None


class SupportLog(BaseModel):
    items: list[SupportEntry]
    limit: int


# ---- applications ------------------------------------------------------------------------------------------------------------------
class OfferedPlan(BaseModel):
    plan_id: str
    name: str
    price_month_paisa: int | None
    trial_days: int


class SignupOffer(BaseModel):
    open: bool
    plans: list[OfferedPlan]


class SignupIn(_In):
    company: str = Field(min_length=2, max_length=200)
    website: str | None = Field(default=None, max_length=300, pattern=r"^https?://[^\s<>\"]+$")
    contact_name: str = Field(min_length=2, max_length=120)
    contact_email: str = Field(min_length=5, max_length=254)
    brand_name: str = Field(min_length=2, max_length=200)
    about: str = Field(min_length=10, max_length=2000)
    language: str | None = Field(default=None, pattern=r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})?$")
    timezone: str | None = Field(default=None, max_length=64)
    platforms: list[str] = Field(default_factory=list, max_length=10)
    words_to_use: list[str] = Field(default_factory=list, max_length=30)
    words_to_avoid: list[str] = Field(default_factory=list, max_length=30)
    proof: str = Field(min_length=10, max_length=2000, description="how the applicant can show that the accounts are its own")
    plan_id: str | None = Field(default=None, max_length=64)
    agreed: bool

    @model_validator(mode="after")
    def _short(self) -> "SignupIn":
        if any(not 1 <= len(w.strip()) <= 60 for w in (*self.platforms, *self.words_to_use, *self.words_to_avoid)):
            raise ValueError("a word has 1 to 60 characters")
        return self


class SignupReceipt(BaseModel):
    request_id: str
    secret: str = Field(description="shown once; it opens the state of this application")
    state: Literal["waiting"]


class SignupLook(_In):
    request_id: str = Field(min_length=36, max_length=36)
    secret: str = Field(min_length=20, max_length=100)


class SignupState(BaseModel):
    request_id: str
    state: Literal["waiting", "approved", "refused"]
    created_at: str
    decided_at: str | None
    reason: str | None


class SignupAnswers(BaseModel):
    about: str | None = None
    language: str | None = None
    timezone: str | None = None
    platforms: list[str] | None = None
    words_to_use: list[str] | None = None
    words_to_avoid: list[str] | None = None
    proof: str | None = None


class SignupItem(BaseModel):
    request_id: str
    company: str
    website: str | None
    contact_name: str | None
    contact_email: str | None
    brand_name: str
    answers: SignupAnswers
    plan_id: str | None
    state: Literal["waiting", "approved", "refused"]
    created_at: str
    client_id: str | None
    accounts_proved: bool | None
    person_name: str | None
    decision_reason: str | None
    decided_by: str | None
    decided_at: str | None
    suggested_client_id: str | None


class SignupInvitation(BaseModel):
    client_id: str
    invitation_id: str
    email: str
    token: str | None = Field(description="shown once; null when the invitation was made before")
    expires_at: str


class SignupQueue(BaseModel):
    open: bool
    items: list[SignupItem]
    invitation: SignupInvitation | None = None


class SignupDecision(_In):
    approve: bool
    client_id: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9_-]{1,62}$")
    accounts_proved: bool = False
    person_name: str = Person
    reason: str = Reason

    @model_validator(mode="after")
    def _named(self) -> "SignupDecision":
        if self.approve and not self.client_id:
            raise ValueError("an approval needs the id of the new client")
        return self
