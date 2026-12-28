"""``/sandbox/v1/platform/commercial``: what suppliers cost, prices, plans, clients' credits and documents (Mission 45, T29 to T43).

Platform administrators only; every service refuses anybody else. Commercially switched off: every document of a client is
simulated, the only payment gateway is the stand-in, and nothing here takes money or orders from a supplier.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Header, Request

from brain_nexus.core.commercial.books import Books
from brain_nexus.core.commercial.brand_limits import BrandLimits
from brain_nexus.core.commercial.costs import Costs
from brain_nexus.core.commercial.invoices import Invoices
from brain_nexus.core.commercial.payments import Payments
from brain_nexus.core.commercial.prices import Prices
from brain_nexus.core.commercial.privacy import Privacy
from brain_nexus.core.commercial.reports import Reports
from brain_nexus.core.commercial.second import SecondPerson
from brain_nexus.core.commercial.signup import Signups
from brain_nexus.core.commercial.subscriptions import Subscriptions
from brain_nexus.core.commercial.work_exceptions import WorkExceptions
from brain_nexus.core.commercial.wallet import WalletDesk
from brain_nexus.sandbox import commercial_models as m
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.owner_decision_router import _call
from brain_nexus.sandbox.service import SandboxError

Auth = Header(default=None)


def request_key(request: Request) -> str:
    key = (request.headers.get("Idempotency-Key") or "").strip()
    if not key or len(key) > 128:
        raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
    return key


def build_commercial_router(svc: Any, payments: Payments) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/platform/commercial", tags=["commercial"], responses=STANDARD_ERRORS)
    x = (svc.db, svc.settings)
    costs, books, price, subs, desk, docs, privacy, signups = (Costs(*x), Books(*x), Prices(*x), Subscriptions(*x), WalletDesk(*x), Invoices(*x),
                                                               Privacy(*x), Signups(*x))
    another, limits, reports, who = SecondPerson(*x), BrandLimits(*x), Reports(*x), svc.principal
    exceptions = WorkExceptions(*x)

    # ---- suppliers ---------------------------------------------------------------------------------------------------------
    @r.get("/costs", response_model=m.CostReport)
    def supplier_costs(group: m.Group = "provider", start: date | None = None, end: date | None = None, client: str | None = None,
                       provider: str | None = None, value: str | None = None, authorization: str | None = Auth) -> Any:
        return _call(costs.report, who(authorization), start=start, end=end, group=group, tenant=client, provider=provider, value=value)

    @r.post("/clients/{tenant_id}/orders/{request_id}/cancel", response_model=m.OrderEnded)
    def cancel_unsent_order(tenant_id: str, request_id: str, body: m.ReasonIn, authorization: str | None = Auth) -> Any:
        return _call(costs.cancel_order, who(authorization), svc.brain.gateway, tenant_id, request_id, body.reason)

    @r.get("/engines", response_model=m.EngineReport)
    def compare_engines(start: date | None = None, end: date | None = None, authorization: str | None = Auth) -> Any:
        return _call(costs.compare, who(authorization), start=start, end=end)

    @r.get("/reports/operation", response_model=m.OperationReport)
    def report_about_operation(start: date | None = None, end: date | None = None, authorization: str | None = Auth) -> Any:
        return _call(reports.operation, who(authorization), start=start, end=end)

    @r.get("/reports/growth", response_model=m.GrowthReport)
    def report_about_growth(start: date | None = None, end: date | None = None, authorization: str | None = Auth) -> Any:
        return _call(reports.growth, who(authorization), start=start, end=end)

    @r.get("/rates", response_model=m.Rates)
    def supplier_rates(authorization: str | None = Auth) -> Any:
        return _call(books.rates, who(authorization))

    @r.post("/rates", response_model=m.Rates, status_code=201)
    def add_supplier_rate(body: m.RateIn, authorization: str | None = Auth) -> Any:
        return _call(books.add_rate, who(authorization), body.model_dump())

    @r.post("/exchange-rates", response_model=m.Rates, status_code=201)
    def add_exchange_rate(body: m.FxIn, authorization: str | None = Auth) -> Any:
        return _call(books.add_fx, who(authorization), body.model_dump())

    @r.get("/shared-costs", response_model=m.SharedCosts)
    def shared_costs(authorization: str | None = Auth) -> Any:
        return _call(books.shared, who(authorization))

    @r.post("/shared-costs", response_model=m.SharedCosts, status_code=201)
    def add_shared_cost(body: m.SharedCostIn, authorization: str | None = Auth) -> Any:
        return _call(books.add_shared, who(authorization), body.model_dump())

    @r.get("/supplier-invoices", response_model=m.SupplierInvoices)
    def supplier_invoices(authorization: str | None = Auth) -> Any:
        return _call(books.invoices, who(authorization))

    @r.post("/supplier-invoices", response_model=m.SupplierInvoices, status_code=201)
    def enter_supplier_invoice(body: m.SupplierInvoiceIn, authorization: str | None = Auth) -> Any:
        return _call(books.enter_invoice, who(authorization), body.model_dump())

    @r.post("/supplier-invoices/compare", response_model=m.SupplierInvoices)
    def compare_supplier_invoice(body: m.SupplierInvoiceRef, authorization: str | None = Auth) -> Any:
        return _call(books.check_invoice, who(authorization), body.provider_id, body.invoice_id)

    @r.post("/billing-cases/{case_id}", response_model=m.SupplierInvoices, status_code=201)
    def decide_billing_case(case_id: str, body: m.CaseDecisionIn, authorization: str | None = Auth) -> Any:
        return _call(books.decide, who(authorization), case_id, body.model_dump())

    @r.post("/second-person", response_model=m.Second, status_code=201)
    def decide_as_second_person(body: m.SecondIn, authorization: str | None = Auth) -> Any:
        return _call(another.decide, who(authorization), body.model_dump())

    # ---- prices and plans ----------------------------------------------------------------------------------------------------
    @r.get("/prices", response_model=m.PriceVersions)
    def credit_prices(authorization: str | None = Auth) -> Any:
        return _call(price.price_versions, who(authorization))

    @r.post("/prices", response_model=m.PriceVersions, status_code=201)
    def add_credit_price(body: m.PriceIn, authorization: str | None = Auth) -> Any:
        return _call(price.add_price, who(authorization), body.model_dump())

    @r.get("/plans", response_model=m.PlansWithTerms)
    def plans_with_terms(authorization: str | None = Auth) -> Any:
        return _call(price.plans, who(authorization))

    @r.post("/plans/{plan_id}/terms", response_model=m.PlansWithTerms, status_code=201)
    def set_plan_terms(plan_id: str, body: m.PlanTermsIn, authorization: str | None = Auth) -> Any:
        return _call(price.set_terms, who(authorization), plan_id, body.model_dump())

    # ---- clients ---------------------------------------------------------------------------------------------------------------
    @r.get("/clients", response_model=m.ClientsCommercial)
    def commercial_clients(authorization: str | None = Auth) -> Any:
        return _call(subs.overview, who(authorization))

    @r.get("/clients/{tenant_id}/subscription", response_model=m.SubscriptionView)
    def client_subscription(tenant_id: str, authorization: str | None = Auth) -> Any:
        return _call(subs.view, who(authorization), tenant_id)

    @r.post("/clients/{tenant_id}/subscription", response_model=m.SubscriptionView, status_code=201)
    def start_subscription(tenant_id: str, body: m.SubscriptionStart, authorization: str | None = Auth) -> Any:
        return _call(subs.start, who(authorization), tenant_id, body.model_dump())

    @r.post("/clients/{tenant_id}/work-exception", response_model=m.SubscriptionView, status_code=201)
    def give_work_exception(tenant_id: str, body: m.WorkExceptionIn, authorization: str | None = Auth) -> Any:
        """The client may start paid work without a subscription until the given moment. For a platform administrator."""
        return _call(exceptions.give, who(authorization), tenant_id, body.reason, body.valid_until)

    @r.post("/clients/{tenant_id}/work-exception/withdraw", response_model=m.SubscriptionView)
    def withdraw_work_exception(tenant_id: str, body: m.WorkExceptionEnd, authorization: str | None = Auth) -> Any:
        return _call(exceptions.withdraw, who(authorization), tenant_id, body.reason)

    @r.post("/clients/{tenant_id}/subscription/plan", response_model=m.SubscriptionView)
    def change_subscription_plan(tenant_id: str, body: m.PlanChange, authorization: str | None = Auth) -> Any:
        return _call(subs.change_plan, who(authorization), tenant_id, body.model_dump())

    @r.post("/clients/{tenant_id}/subscription/action", response_model=m.SubscriptionView)
    def act_on_subscription(tenant_id: str, body: m.SubscriptionAct, authorization: str | None = Auth) -> Any:
        return _call(subs.act, who(authorization), tenant_id, body.model_dump())

    @r.post("/clients/{tenant_id}/subscription/add-ons", response_model=m.SubscriptionView)
    def add_subscription_add_on(tenant_id: str, body: m.AddOnOrder, authorization: str | None = Auth) -> Any:
        return _call(subs.add_on, who(authorization), tenant_id, body.model_dump())

    @r.get("/clients/{tenant_id}/credits", response_model=m.WalletOut)
    def client_credits(tenant_id: str, authorization: str | None = Auth) -> Any:
        return _call(desk.view, who(authorization), tenant_id)

    @r.get("/clients/{tenant_id}/brand-limits", response_model=m.BrandLimitList)
    def client_brand_limits(tenant_id: str, authorization: str | None = Auth) -> Any:
        return _call(limits.view, who(authorization), tenant_id)

    @r.put("/clients/{tenant_id}/brand-limits/{brand_id}", response_model=m.BrandLimitList)
    def set_client_brand_limit(tenant_id: str, brand_id: str, body: m.BrandLimitIn, authorization: str | None = Auth) -> Any:
        return _call(limits.set, who(authorization), tenant_id, brand_id, body.model_dump())

    @r.post("/clients/{tenant_id}/credits/give", response_model=m.WalletOut)
    def give_credits(tenant_id: str, body: m.CreditsGive, request: Request, authorization: str | None = Auth) -> Any:
        return _call(desk.give, who(authorization), tenant_id, body.model_dump(), request_key(request))

    @r.post("/clients/{tenant_id}/credits/correct", response_model=m.WalletOut)
    def correct_credits(tenant_id: str, body: m.CreditsCorrect, request: Request, authorization: str | None = Auth) -> Any:
        return _call(desk.correct, who(authorization), tenant_id, body.model_dump(), request_key(request))

    @r.post("/clients/{tenant_id}/credits/{hold_id}/refund", response_model=m.WalletOut)
    def refund_credits(tenant_id: str, hold_id: str, body: m.CreditsRefund, request: Request, authorization: str | None = Auth) -> Any:
        return _call(desk.refund, who(authorization), tenant_id, hold_id, body.model_dump(), request_key(request))

    @r.post("/clients/{tenant_id}/credits/{hold_id}/release", response_model=m.WalletOut)
    def release_credits(tenant_id: str, hold_id: str, body: m.ReasonIn, authorization: str | None = Auth) -> Any:
        return _call(desk.let_go, who(authorization), tenant_id, hold_id, body.model_dump())

    @r.get("/clients/{tenant_id}/invoices", response_model=m.InvoiceList)
    def client_invoices(tenant_id: str, authorization: str | None = Auth) -> Any:
        return _call(docs.list, who(authorization), tenant_id)

    @r.put("/clients/{tenant_id}/invoices/{invoice_id}/tax", response_model=m.InvoiceList)
    def set_invoice_tax(tenant_id: str, invoice_id: str, body: m.TaxIn, authorization: str | None = Auth) -> Any:
        return _call(docs.set_tax, who(authorization), tenant_id, invoice_id, body.model_dump())

    @r.post("/clients/{tenant_id}/invoices/{invoice_id}/issue", response_model=m.InvoiceList)
    def issue_invoice(tenant_id: str, invoice_id: str, authorization: str | None = Auth) -> Any:
        return _call(docs.issue, who(authorization), tenant_id, invoice_id)

    @r.post("/clients/{tenant_id}/invoices/{invoice_id}/discard", response_model=m.InvoiceList)
    def discard_invoice(tenant_id: str, invoice_id: str, body: m.ReasonIn, authorization: str | None = Auth) -> Any:
        return _call(docs.discard, who(authorization), tenant_id, invoice_id, body.reason)

    @r.post("/clients/{tenant_id}/invoices/{invoice_id}/credit-note", response_model=m.InvoiceList, status_code=201)
    def draft_credit_note(tenant_id: str, invoice_id: str, body: m.CreditNoteIn, authorization: str | None = Auth) -> Any:
        return _call(docs.credit_note, who(authorization), tenant_id, invoice_id, body.model_dump())

    @r.post("/clients/{tenant_id}/invoices/{invoice_id}/payment", response_model=m.InvoiceList, status_code=201)
    def ask_simulated_payment(tenant_id: str, invoice_id: str, authorization: str | None = Auth) -> Any:
        return _call(payments.ask, who(authorization), tenant_id, invoice_id)

    @r.post("/clients/{tenant_id}/invoices/{invoice_id}/payment/answer", response_model=m.InvoiceList)
    def answer_simulated_payment(tenant_id: str, invoice_id: str, body: m.PaymentAnswer, authorization: str | None = Auth) -> Any:
        return _call(payments.simulate, who(authorization), tenant_id, invoice_id, body.answer)

    # ---- clients' data -----------------------------------------------------------------------------------------------------------
    @r.get("/client-data", response_model=m.ClientsData)
    def clients_data(authorization: str | None = Auth) -> Any:
        return _call(privacy.overview, who(authorization))

    @r.post("/clients/{tenant_id}/deletion/{request_id}", response_model=m.ClientsData)
    def decide_deletion(tenant_id: str, request_id: str, body: m.DeletionDecision, authorization: str | None = Auth) -> Any:
        return _call(privacy.decide, who(authorization), tenant_id, request_id, body.model_dump())

    @r.get("/clients/{tenant_id}/deletion/{request_id}", response_model=m.DeletionPreview)
    def preview_deletion(tenant_id: str, request_id: str, authorization: str | None = Auth) -> Any:
        return _call(privacy.preview, who(authorization), tenant_id, request_id)

    @r.post("/clients/{tenant_id}/deletion/{request_id}/carry-out", response_model=m.ClientsData)
    def carry_out_deletion(tenant_id: str, request_id: str, body: m.CarryOut, authorization: str | None = Auth) -> Any:
        return _call(privacy.carry_out, who(authorization), tenant_id, request_id, body.confirm)

    @r.post("/clients/{tenant_id}/deletion/{request_id}/files-lost", response_model=m.ClientsData)
    def say_files_are_lost(tenant_id: str, request_id: str, body: m.FilesLost, authorization: str | None = Auth) -> Any:
        """The first call says it, the call of a second person confirms it."""
        return _call(privacy.files_lost, who(authorization), tenant_id, request_id, body.model_dump())

    @r.post("/clients/{tenant_id}/legal-holds", response_model=m.ClientsData, status_code=201)
    def change_legal_hold(tenant_id: str, body: m.HoldIn, authorization: str | None = Auth) -> Any:
        return _call(privacy.hold, who(authorization), tenant_id, body.model_dump())

    # ---- applications --------------------------------------------------------------------------------------------------------------
    @r.get("/applications", response_model=m.SignupQueue)
    def applications(authorization: str | None = Auth) -> Any:
        return _call(signups.queue, who(authorization))

    @r.post("/applications/{request_id}", response_model=m.SignupQueue)
    def decide_application(request_id: str, body: m.SignupDecision, authorization: str | None = Auth) -> Any:
        return _call(signups.decide, who(authorization), request_id, body.model_dump())

    return r


__all__ = ["build_commercial_router", "request_key"]
