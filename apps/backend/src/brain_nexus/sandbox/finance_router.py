"""/sandbox/v1/finance: countries, licences, market data and trading signals (Mission 47, PROPOSED ADR-0081; sandbox, pre-T00).

* ``GET /records/{kind}``                       what is on record: ``jurisdiction``, ``market_data``, ``asset_class`` (platform), ``licence`` (client)
* ``POST /countries/{country}``                 one page, one confirmation: a new version of the record of a country
* ``POST /sources/{key}``, ``/instruments/{key}``, ``/licences``  the same for a source of prices, a kind of instrument, a licence
* ``POST /withdraw``                            a record stops counting at once
* ``POST /check-text``                          which kind of financial text this is and what it would need; stores nothing
* ``GET|POST /signals`` and ``/signals/{id}/check|approve|correct|recall``

The rules are in ``core.finance_records``, ``core.trading_signals`` and ``core.financial_eligibility``. Nothing here publishes or orders anything.
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Header, Query
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.agents.central_brain import financial_checks
from brain_nexus.agents.central_brain.financial_classes import GROUPS, classify
from brain_nexus.core import financial_eligibility as E
from brain_nexus.core.contracts import AnswerTimestamp
from brain_nexus.core.finance_records import Adviser, AssetClass, CountryRules, PriceSource, FinanceRecords, Group, InstrumentKind, Kind, Licence
from brain_nexus.core.signal_values import SignalIn, SignalTexts, Timeframe
from brain_nexus.core.trading_signals import TradingSignals
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.client_spending_router import call

Name = Field(min_length=3, max_length=120)
Why = Field(min_length=5, max_length=500)


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Save(_In):
    confirm: bool = Field(description="false: a draft that counts for nothing")
    full_name: str | None = Field(default=None, min_length=3, max_length=120)
    ends_on: date | None = None


class CountrySave(_Save):
    value: CountryRules
    adviser: Adviser | None = None


class SourceSave(_Save):
    value: PriceSource


class InstrumentSave(_Save):
    value: InstrumentKind


class LicenceSave(_Save):
    value: Licence
    tenant_id: str | None = Field(default=None, max_length=128)
    brand_id: str | None = Field(default=None, max_length=128, description="only for this brand; empty: for every brand of the client")


class RecordWithdraw(_In):
    kind: Kind
    record_id: uuid.UUID
    reason: str = Why
    full_name: str = Name
    tenant_id: str | None = Field(default=None, max_length=128)


class RecordDecision(BaseModel):
    event: Literal["authorized", "withdrawn"]
    person_name: str
    adviser_name: str | None
    adviser_qualification: str | None = Field(description="as stated; nobody here checked it")
    adviser_confirmation: str | None
    valid_until: AnswerTimestamp | None
    reason: str | None
    decided_at: AnswerTimestamp


class FinanceRecord(BaseModel):
    record_id: str
    version: int
    state: Literal["draft", "authorized", "ended", "withdrawn"]
    state_label: str
    value: dict[str, Any] = Field(description="CountryRules, PriceSource, InstrumentKind or Licence")
    for_brand: str | None
    written_at: AnswerTimestamp
    decision: RecordDecision | None
    ends_soon: bool = Field(description="a reminder; nothing stops before the end date")


class FinanceSubject(BaseModel):
    subject_key: str
    state: Literal["draft", "authorized", "ended", "withdrawn"]
    state_label: str
    newest: FinanceRecord
    in_force: FinanceRecord | None
    versions: list[FinanceRecord]


class FinanceRecordsOut(BaseModel):
    kind: Kind
    items: list[FinanceSubject]
    statement: str
    connected_sources: list[str]
    built_in: dict[str, int] = Field(description="the kinds of instruments the program brings, with their limit in seconds")


class FinanceReason(BaseModel):
    code: str
    country: str | None
    text: str
    who: Literal["owner", "platform", "client", "writer"]


class TextCheck(_In):
    text: str = Field(min_length=1, max_length=20000)
    language: str = Field(pattern=r"^[a-z]{2,3}$")
    called: Group | None = None
    source_days: list[date] = Field(default_factory=list, max_length=20, description="on which day each source was looked at")
    brand_id: str | None = Field(default=None, max_length=128)
    tenant_id: str | None = Field(default=None, max_length=128)
    countries: list[str] = Field(default_factory=list, max_length=60)
    platform: str = Field(default="youtube", pattern=r"^[a-z_]{1,40}$")
    asset_class: AssetClass | None = None


class TextFound(BaseModel):
    label: str
    why: str
    sentence: str


class CheckResult(BaseModel):
    id: str
    state: Literal["pass", "not_needed", "hold", "block"]
    text: str


class TextCheckOut(BaseModel):
    group: str
    label: str
    doubtful: bool
    found: list[TextFound]
    decision: Literal["BLOCKED", "HELD", "ELIGIBLE"]
    reasons: list[FinanceReason]
    checks: list[CheckResult]


class SignalCreate(_In):
    signal: SignalIn
    brand_id: str | None = Field(default=None, max_length=128)


class SignalVersion(_In):
    version: int = Field(ge=1)
    brand_id: str | None = Field(default=None, max_length=128)


class SignalApprove(SignalVersion):
    full_name: str = Name
    qualification_stated: str = Field(min_length=3, max_length=300, description="kept as stated")
    words_sha256: list[str] = Field(min_length=1, max_length=5, description="the words that were shown")


class SignalCorrect(SignalVersion):
    signal: SignalIn
    reason: str = Why


class SignalRecall(SignalVersion):
    reason: str = Why


class SignalPrice(BaseModel):
    price: str
    exchange_time: AnswerTimestamp
    test: bool


class SignalWords(BaseModel):
    language: str
    text: str
    sha256: str


class SignalStep(BaseModel):
    event: str
    label: str
    at: AnswerTimestamp
    person: str | None
    reason: str | None
    receipt: str | None


class SignalSource(BaseModel):
    title: str
    url: str
    looked_on: date


class TradingSignal(BaseModel):
    signal_id: str
    version: int
    state: Literal["draft", "checked", "held", "eligible", "published", "expired", "corrected", "recalled"]
    state_label: str
    instrument: str
    asset_class: str
    market: str
    exchange: str
    currency: str
    direction: Literal["long", "short"]
    analysis_at: AnswerTimestamp
    market_data_at: AnswerTimestamp
    timeframe: Timeframe
    entry_low: str
    entry_high: str
    stop_loss: str
    targets: list[str]
    risk_reward: list[str] = Field(description="for each target, computed on the server from the worst entry, rounded down")
    texts: dict[str, SignalTexts]
    sources: list[SignalSource]
    confidence: Literal["low", "medium", "high"]
    expires_at: AnswerTimestamp
    countries: list[str]
    platform: str
    responsible: str | None
    origin: Literal["person", "ai"]
    written_at: AnswerTimestamp
    written_by_you: bool
    price: SignalPrice | None = Field(description="the market price of the last check; test: it is no market price")
    reasons: list[FinanceReason]
    words: list[SignalWords]
    history: list[SignalStep]
    may_check: bool
    may_approve: bool
    may_correct: bool
    may_recall: bool


class TradingSignalList(BaseModel):
    brand_id: str
    items: list[TradingSignal]
    may_write: bool
    why_not: str | None
    asset_classes: list[str]
    real_data: bool = Field(description="a licensed source of market data is connected")


def build_finance_router(svc: Any) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/finance", tags=["finance"], responses=STANDARD_ERRORS)
    records, signals = FinanceRecords(svc.db, svc.settings), TradingSignals(svc.db, svc.settings)
    who = svc.principal

    @r.get("/records/{kind}", response_model=FinanceRecordsOut)
    def on_record(kind: Kind, tenant_id: str | None = Query(default=None, max_length=128), authorization: str | None = Header(default=None)):
        return call(records.view, who(authorization), kind, tenant_id)

    @r.post("/countries/{country}", status_code=201, response_model=FinanceRecordsOut)
    def country(country: str, body: CountrySave, authorization: str | None = Header(default=None)):
        return call(records.save, who(authorization), "jurisdiction", country, body.value.model_dump(mode="json"), confirm=body.confirm, full_name=body.full_name, ends_on=body.ends_on,
                    adviser=body.adviser.model_dump() if body.adviser else None)

    @r.post("/sources/{key}", status_code=201, response_model=FinanceRecordsOut)
    def source(key: str, body: SourceSave, authorization: str | None = Header(default=None)):
        return call(records.save, who(authorization), "market_data", key, body.value.model_dump(mode="json"), confirm=body.confirm, full_name=body.full_name, ends_on=body.ends_on)

    @r.post("/instruments/{key}", status_code=201, response_model=FinanceRecordsOut)
    def instrument(key: str, body: InstrumentSave, authorization: str | None = Header(default=None)):
        return call(records.save, who(authorization), "asset_class", key, body.value.model_dump(mode="json"), confirm=body.confirm, full_name=body.full_name, ends_on=body.ends_on)

    @r.post("/licences", status_code=201, response_model=FinanceRecordsOut)
    def licence(body: LicenceSave, authorization: str | None = Header(default=None)):
        v = body.value
        return call(records.save, who(authorization), "licence", f"{v.country}:{v.number}"[:113], v.model_dump(mode="json"), confirm=body.confirm, full_name=body.full_name, ends_on=body.ends_on,
                    tenant_id=body.tenant_id, brand_id=body.brand_id)

    @r.post("/withdraw", status_code=201, response_model=FinanceRecordsOut)
    def withdraw(body: RecordWithdraw, authorization: str | None = Header(default=None)):
        return call(records.withdraw, who(authorization), body.kind, body.record_id, reason=body.reason, full_name=body.full_name, tenant_id=body.tenant_id)

    @r.post("/check-text", response_model=TextCheckOut)
    def check_text(body: TextCheck, authorization: str | None = Header(default=None)):
        return call(_check_text, signals, who(authorization), body)

    @r.get("/signals", response_model=TradingSignalList)
    def all_signals(brand_id: str | None = Query(default=None, max_length=128), tenant_id: str | None = Query(default=None, max_length=128), authorization: str | None = Header(default=None)):
        return call(signals.view, who(authorization), brand_id, tenant_id)

    @r.post("/signals", status_code=201, response_model=TradingSignal)
    def create(body: SignalCreate, authorization: str | None = Header(default=None)):
        return call(signals.create, who(authorization), body.signal, body.brand_id)

    @r.post("/signals/{signal_id}/check", response_model=TradingSignal)
    def check(signal_id: uuid.UUID, body: SignalVersion, authorization: str | None = Header(default=None)):
        return call(signals.check, who(authorization), signal_id, body.version, body.brand_id)

    @r.post("/signals/{signal_id}/approve", response_model=TradingSignal)
    def approve(signal_id: uuid.UUID, body: SignalApprove, authorization: str | None = Header(default=None)):
        return call(signals.approve, who(authorization), signal_id, **body.model_dump())

    @r.post("/signals/{signal_id}/correct", response_model=TradingSignal)
    def correct(signal_id: uuid.UUID, body: SignalCorrect, authorization: str | None = Header(default=None)):
        return call(signals.correct, who(authorization), signal_id, body.version, body.signal, reason=body.reason, brand_id=body.brand_id)

    @r.post("/signals/{signal_id}/recall", response_model=TradingSignal)
    def recall(signal_id: uuid.UUID, body: SignalRecall, authorization: str | None = Header(default=None)):
        return call(signals.recall, who(authorization), signal_id, **body.model_dump())

    return r


def _check_text(signals: TradingSignals, p: Any, body: TextCheck) -> dict[str, Any]:
    tid, brand = signals.store.brand(p, body.brand_id, body.tenant_id)
    with signals.db.scoped(tid, brand) as conn:
        piece = E.Piece(tid, brand, body.platform, body.language, tuple(body.countries), body.text, asset_class=body.asset_class, declared=body.called)
        facts = E.gather(conn, piece)
    c = classify(body.text, language=body.language, model=body.called, notices=(facts.notice,) if facts.notice else ())
    answer = E.decide(piece, facts)
    return {"group": answer.group, "label": GROUPS[answer.group], "doubtful": c.doubtful, "found": [{"label": GROUPS[g], "why": why, "sentence": s} for g, why, s in c.why], "decision": answer.decision,
            "reasons": answer.as_dict()["reasons"],
            "checks": financial_checks.run(body.text, language=body.language, now=facts.now, notice=facts.notice, sources=[{"looked_on": d} for d in body.source_days], called=body.called, answer=answer)}


__all__ = ["build_finance_router"]
