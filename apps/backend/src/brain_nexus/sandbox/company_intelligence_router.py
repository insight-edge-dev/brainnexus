"""``/sandbox/v1/clients/{tenant_id}/brands/{brand_id}/company-intelligence`` (Mission 48; PROPOSED ADR-0089, beyond RC4; pre-T00).

The rules are in ``brain_nexus.intelligence``; this file only names the paths and what goes in and out. Readers are people of the brand and the platform's
administrators; changes are for editors of the brand and administrators of the client. A read-only account of the client sees the same
lists without any button. Nothing here asks a website: that is the research worker's work.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, Query
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.intelligence.by_model import ModelReading
from brain_nexus.intelligence.facts import Facts
from brain_nexus.intelligence.ideas import History, Ideas
from brain_nexus.intelligence.jobs import Jobs
from brain_nexus.intelligence.keeping import Keeping, Pages
from brain_nexus.intelligence.overview import Overview
from brain_nexus.intelligence.profiles import CiProfileIn, Profiles
from brain_nexus.intelligence.questions import Questions
from brain_nexus.intelligence.sources import Sources
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.intelligence_ops_router import guarded, idem

BASE = "/sandbox/v1/clients/{tenant_id}/brands/{brand_id}/company-intelligence"
Auth = Annotated[str | None, Header()]
Key = Annotated[str | None, Header(min_length=8, max_length=200, description="the same key is the same order")]
Limit = Annotated[int, Query(ge=1, le=500)]
Offset = Annotated[int, Query(ge=0, le=1_000_000)]
Q = Annotated[str | None, Query(max_length=200)]
Kind = Literal["website", "feed", "document", "api", "youtube_channel"]
Category = Literal["company", "competitor", "partner", "regulator", "industry", "news", "social"]
SourceState = Literal["candidate", "approved", "refused", "paused", "revoked"]
FactState = Literal["waiting", "held", "approved", "refused", "revoked"]
FactKind = Literal["launch", "funding", "acquisition", "leadership", "partnership", "pricing", "regulation", "result", "event", "figure", "statement"]
PageState = Literal["found", "read", "outside", "skipped", "gone", "failed", "deleted"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---- profile ---------------------------------------------------------------------------------------------------------------------------
class CiRange(_Out):
    from_: str = Field(alias="from")
    to: str
    moves_along: bool = Field(description="true: no last day was given, so the range grows every day")
    parts: int


class CiProfile(_Out):
    profile_id: str
    tenant_id: str
    brand_id: str
    status: Literal["active", "paused", "archived"]
    version: int
    history_from: str
    history_to: str | None
    part: Literal["month", "quarter", "year"]
    frequency: Literal["manual", "six_hours", "daily", "weekly", "monthly"]
    next_refresh_at: str | None
    last_refresh_at: str | None
    created_by: str
    created_at: str
    updated_at: str
    version_by: str
    version_at: str
    settings: CiProfileIn
    range: CiRange


class CiProfileVersion(_Out):
    version: int
    changed: list[str]
    created_by: str
    created_at: str
    history_from: str
    history_to: str | None


class CiProfileRead(_Out):
    profile: CiProfile | None = Field(description="null: nobody wrote down yet what this company wants to know")
    versions: list[CiProfileVersion]
    may_change: bool


class CiProfileSave(_In):
    settings: CiProfileIn
    expected_version: int | None = Field(default=None, ge=1, description="refused when somebody else changed the profile in between")


class CiProfileSaved(_Out):
    profile: CiProfile
    changed: list[str] = Field(default_factory=list)


class CiStatusIn(_In):
    status: Literal["active", "paused", "archived"]
    reason: str = Field(min_length=3, max_length=500)


class CiReason(_In):
    reason: str = Field(min_length=3, max_length=500)


# ---- sources ---------------------------------------------------------------------------------------------------------------------------
class CiSource(_Out):
    source_id: str
    url: str
    host: str
    kind: str
    category: Category
    name: str
    competitor: str | None
    found_by: str
    found_at_url: str | None
    evidence: str
    relevance: int = Field(description="0 to 100, by fixed rules; relevance_why names them")
    relevance_why: list[str]
    terms_url: str | None
    robots: str | None
    full_text: bool
    state: SourceState
    proposed_by: str
    proposed_at: str
    decided_by: str | None
    decided_at: str | None
    decision_note: str | None
    knowledge_source_id: str | None
    max_pages: int
    min_delay_ms: int
    failures: int
    open_again_at: str | None
    last_error: str | None
    last_read_at: str | None
    listed_all: bool
    synthetic: bool


class CiSourceRow(CiSource):
    permission_basis: str | None
    ai_use: str | None
    library_status: str | None
    pages_found: int
    pages_read: int
    may_decide: bool


class CiSearch(_Out):
    connected: bool
    why: str | None


class CiSources(_Out):
    sources: list[CiSourceRow]
    total: int = Field(description="with the chosen filters, on all pages of the list")
    counts: dict[str, int]
    may_change: bool
    search: CiSearch


class CiSourceIn(_In):
    url: str = Field(min_length=9, max_length=2048)
    kind: Kind
    name: str | None = Field(default=None, max_length=200)
    why: str | None = Field(default=None, max_length=500)
    category: Category | None = None
    competitor: str | None = Field(default=None, max_length=120)
    terms_url: str | None = Field(default=None, max_length=2048)
    full_text: bool = False


class CiSourceDecision(_In):
    decision: Literal["approve", "refuse"]
    note: str | None = Field(default=None, max_length=1000)
    terms_url: str | None = Field(default=None, max_length=2048)
    terms_read: bool = False
    permission_basis: str | None = Field(default=None, max_length=64)
    ai_use: Literal["allowed", "refused"] | None = Field(default=None, description="may AI read what comes from here; null: undecided, so it may not")
    ai_use_note: str | None = Field(default=None, max_length=500)
    full_text: bool | None = None
    max_pages: int | None = Field(default=None, ge=1, le=100_000)
    min_delay_ms: int | None = Field(default=None, ge=0, le=600_000)


class CiSourceChange(_In):
    action: Literal["pause", "go_on", "revoke"]
    reason: str = Field(min_length=3, max_length=500)


class CiSourceAi(_In):
    answer: Literal["allowed", "refused"]
    note: str = Field(min_length=3, max_length=1000, description="what the answer rests on: a contract, the terms, the word of the owner")


class CiProposed(_Out):
    source_ids: list[str] = Field(description="new candidates; empty: the addresses of the profile are in the list already")


# ---- work ------------------------------------------------------------------------------------------------------------------------------
class CiJobIn(_In):
    kind: Literal["history", "refresh", "discovery", "reread"]
    source_ids: list[str] = Field(default_factory=list, max_length=500, description="empty: every approved source")
    date_from: date | None = None
    date_to: date | None = None
    max_pages: int | None = Field(default=None, ge=1, le=1_000_000)


class CiJob(_Out):
    job_id: str
    kind: str
    state: Literal["running", "paused", "budget", "done", "failed", "cancelled"]
    profile_version: int
    started_how: str
    window_start: str
    window_end: str
    max_pages: int
    reason: str | None
    created_by: str
    changed_by: str | None
    created_at: str
    updated_at: str
    finished_at: str | None
    parts: dict[str, int]
    parts_total: int
    pages_used: int
    duplicate: bool = False


class CiJobs(_Out):
    jobs: list[CiJob]
    may_change: bool


class CiJobChange(_In):
    action: Literal["pause", "go_on", "cancel"]
    reason: str = Field(min_length=3, max_length=300)


class CiBatch(_Out):
    batch_id: str
    source_id: str
    source: str
    host: str
    step: str
    window_start: str
    window_end: str
    state: str
    attempts: int
    next_try_at: str | None
    counts: dict[str, int]
    error_code: str | None
    error: str | None
    started_at: str | None
    finished_at: str | None


class CiBatches(_Out):
    job: CiJob
    batches: list[CiBatch]
    total: int


# ---- pages -----------------------------------------------------------------------------------------------------------------------------
class CiPage(_Out):
    document_id: str
    source_id: str
    url: str
    title: str | None
    state: PageState
    state_why: str | None
    version: int
    published_at: str | None = Field(description="null: nobody knows; it is never guessed from the day it was found")
    published_confidence: str
    published_how: str | None
    modified_at: str | None
    discovered_at: str
    collected_at: str | None
    checked_at: str | None
    same_as: str | None
    source: str
    category: str
    competitor: str | None
    language: str | None
    media: str | None
    bytes: int | None
    flags: list[str] | None
    synthetic: bool | None
    truncated: bool | None
    statements: int


class CiPages(_Out):
    pages: list[CiPage]
    total: int
    counts: dict[str, int]
    may_change: bool


class CiPageVersion(_Out):
    version: int
    text: str
    text_sha256: str
    language: str | None
    media: str | None
    bytes: int | None
    reader: str | None
    truncated: bool
    flags: list[str]
    synthetic: bool
    collected_at: str
    cut_off: bool = Field(description="true: only the beginning is sent to the page")


class CiPageOne(CiPage):
    versions: list[CiPageVersion]


class CiRemoved(_Out):
    document_id: str
    state: str
    statements: int
    pieces_held: int


# ---- statements ------------------------------------------------------------------------------------------------------------------------
class CiFact(_Out):
    fact_id: str
    document_id: str
    document_version: int
    source_id: str
    kind: FactKind
    statement: str
    quote: str
    quote_start: int | None
    event_from: str | None
    event_to: str | None
    event_confidence: str
    subject: str | None
    topics: list[str]
    entities: list[dict[str, Any]]
    relations: list[dict[str, Any]]
    figures: list[dict[str, Any]]
    confidence: int
    extracted_by: str
    also_in: list[str]
    state: FactState
    held_why: str | None
    stale_since: str | None
    stale_why: str | None
    good_until: str | None
    proposed_by: str
    decided_by: str | None
    decided_at: str | None
    decision_note: str | None
    item_id: str | None
    synthetic: bool
    created_at: str
    url: str
    page_title: str | None
    published_at: str | None
    published_confidence: str
    published_how: str | None
    modified_at: str | None
    discovered_at: str
    collected_at: str | None
    source: str
    category: str
    competitor: str | None
    host: str
    source_state: str
    may_decide: bool


class CiFacts(_Out):
    facts: list[CiFact]
    total: int
    counts: dict[str, int]
    may_change: bool


class CiDecideIn(_In):
    fact_ids: list[str] = Field(min_length=1, max_length=200, description="exactly the statements that were chosen; there is no 'all'")
    decision: Literal["approve", "refuse"]
    note: str | None = Field(default=None, max_length=1000)


class CiDecided(_Out):
    fact_id: str
    done: bool
    why: str | None = None
    item_id: str | None = None


class CiDecisions(_Out):
    decision: str
    results: list[CiDecided]
    decided: int


class CiFactIn(_In):
    kind: FactKind
    statement: str = Field(min_length=10, max_length=600)
    quote: str = Field(min_length=10, max_length=1000, description="copied from the page, letter by letter")
    event_from: date | None = None
    event_to: date | None = None
    subject: str | None = Field(default=None, max_length=120)


class CiFactState(_Out):
    fact_id: str
    state: str
    pieces_held: int = 0


# ---- questions -------------------------------------------------------------------------------------------------------------------------
class CiQuestion(_In):
    question: str = Field(min_length=3, max_length=500)
    keep_gap: bool = True


class CiAnswer(_Out):
    fact_id: str
    kind: str
    statement: str
    quote: str
    event_from: str | None
    event_to: str | None
    event_confidence: str
    subject: str | None
    confidence: int
    synthetic: bool
    good_until: str | None
    places: int
    url: str
    page_title: str | None
    published_at: str | None
    published_confidence: str
    collected_at: str | None
    source: str
    category: str
    found_by: list[str] | str | None
    relevance: float
    why: Any = None


class CiPeriod(_Out):
    from_: str = Field(alias="from")
    to: str


class CiAnswers(_Out):
    question: str
    answered: bool
    hold: str | None
    why: str | None
    statements: list[CiAnswer]
    at_another_time: int
    period: CiPeriod | None
    gap_id: str | None


class CiGap(_Out):
    gap_id: str
    question: str
    why: str
    times: int
    state: str
    created_by: str
    closed_by: str | None
    created_at: str
    updated_at: str


class CiGaps(_Out):
    gaps: list[CiGap]
    may_ask: bool
    may_change: bool


class CiGapState(_Out):
    gap_id: str
    state: str


# ---- overview --------------------------------------------------------------------------------------------------------------------------
class CiWayOut(_Out):
    open: bool
    why: str | None


class CiStatus(_Out):
    about: str | None = Field(description="what the company does, in the words of the profile")
    profile: bool
    profile_status: str | None
    statements: dict[str, int]
    sources: dict[str, int]
    out_of_date: int
    pages_read: int
    pages_open: int
    pages_failed: int
    questions_open: int
    work_open: int
    sources_waiting: int
    last_read_at: str | None
    next_look_at: str | None
    last_look_at: str | None
    pages_this_month: int
    pages_month: int | None
    search: CiSearch
    way_out: CiWayOut
    collecting: bool = Field(description="false: the research worker is not switched on at this installation, so nothing is read")


class CiCoverageRange(_Out):
    from_: str = Field(alias="from")
    to: str
    part: str
    moves_along: bool


class CiCoverageSource(_Out):
    source_id: str
    name: str
    host: str
    kind: str
    category: str
    competitor: str | None
    state: str
    listed_all: bool | None
    robots: str | None
    last_read_at: str | None
    last_error: str | None
    failures: int
    open_again_at: str | None
    max_pages: int
    found: int
    read: int
    outside: int
    skipped: int
    gone: int
    failed: int
    deleted: int
    undated: int
    same: int
    first_day: str | None
    last_day: str | None
    read_share: float | None = Field(description="null: the source's own list of pages is not complete, so there is nothing to compare with")


class CiPart(_Out):
    from_: str = Field(alias="from")
    to: str
    pages_read: int
    statements: int
    work: Literal["not_started", "open", "done", "failed"]
    note: str | None


class CiCoverage(_Out):
    range: CiCoverageRange
    sources: list[CiCoverageSource]
    parts: list[CiPart]
    totals: dict[str, int]
    read_share: float | None
    sources_not_listed: int
    meaning: str
    last_finished_at: str | None


class CiEvent(_Out):
    fact_id: str
    kind: str
    statement: str
    quote: str
    subject: str | None
    event_from: str | None
    event_to: str | None
    event_confidence: str
    confidence: int
    state: str
    figures: list[dict[str, Any]]
    synthetic: bool
    also_in: list[str]
    url: str
    page_title: str | None
    published_at: str | None
    published_confidence: str
    source: str
    category: str


class CiTimeline(_Out):
    events: list[CiEvent]
    without_a_day: list[CiEvent]
    more: bool


class CiCompetitorSource(_Out):
    source_id: str
    name: str
    host: str
    state: str


class CiCompetitor(_Out):
    name: str
    statements: int
    waiting: int
    kinds: dict[str, int]
    latest: list[CiEvent]
    sources: list[CiCompetitorSource]
    note: str | None


class CiCompetitors(_Out):
    competitors: list[CiCompetitor]


class CiPair(_Out):
    why: str
    one: CiEvent
    other: CiEvent


class CiContradictions(_Out):
    pairs: list[CiPair]
    more: bool


class CiSeason(_Out):
    kind: str
    month: int
    years: list[int]
    statements: int
    subjects: list[str]
    fact_ids: list[str]


class CiSeasons(_Out):
    repeats: list[CiSeason]
    years_seen: list[int]
    meaning: str


class CiTopicYear(_Out):
    year: int
    statements: int


class CiTopicCount(_Out):
    topic: str
    statements: int
    without_a_day: int
    years: list[CiTopicYear]


class CiTopicCounts(_Out):
    topics: list[CiTopicCount]
    meaning: str


class CiMissing(_Out):
    topics: list[str]
    competitors: list[str]
    products: list[str]
    people: list[str]
    regulators: list[str]
    categories_without_source: list[str]
    parts_without_page: list[CiPart]
    parts_not_read: list[CiPart]
    pages_without_a_day: int
    questions_open: int


# ---- reading by a model ----------------------------------------------------------------------------------------------------------------
class CiModelOrder(_Out):
    order_id: str
    state: str
    pages: int
    pages_done: int
    max_microcredits: int
    spent_microcredits: int
    statements: int
    real: bool
    why: str | None
    ordered_by: str
    created_at: str
    finished_at: str | None
    duplicate: bool = False


class CiModel(_Out):
    orders: list[CiModelOrder]
    readable_pages: int
    month_microcredits: int
    used_microcredits: int
    average_page_microcredits: int | None = Field(description="measured from the paid orders of this company; null: none yet, so no estimate is given")
    simulated: bool = Field(description="true: this installation is no server; a stand-in answers and nothing is paid")
    closed_because: str | None
    may_change: bool


class CiModelIn(_In):
    document_ids: list[str] = Field(min_length=1, max_length=50)
    max_microcredits: int = Field(default=0, ge=0, le=1_500_000_000)
    code: str | None = Field(default=None, max_length=12, description="the code of the person's second step, where the money rules ask for it")


# ---- planning and history ----------------------------------------------------------------------------------------------------------------
class CiIdeaFact(_Out):
    fact_id: str
    item_id: str
    statement: str
    url: str
    source: str
    event_from: str | None


class CiIdea(_Out):
    key: str
    kind: Literal["new", "season", "story", "topic"]
    subject: str
    reason: str
    use_by: str | None
    statements: list[CiIdeaFact]
    known: Literal["in_the_queue", "refused", "planned"] | None = Field(description="null: nobody proposed, refused or planned this subject yet")


class CiIdeas(_Out):
    ideas: list[CiIdea]
    audience: list[str]
    closed_because: str | None
    may_change: bool


class CiIdeasIn(_In):
    keys: list[str] = Field(min_length=1, max_length=50)


class CiTopicAdded(_Out):
    topic_id: str
    subject: str


class CiTopicRefused(_Out):
    subject: str
    code: str
    why: str


class CiIdeasTaken(_Out):
    added: list[CiTopicAdded]
    refused: list[CiTopicRefused]


class CiChange(_Out):
    seq: int
    action: str
    actor_id: str
    by_program: bool
    detail: dict[str, Any]
    created_at: str


class CiHistory(_Out):
    changes: list[CiChange]
    total: int


def build_company_intelligence_router(svc: Any) -> APIRouter:
    r = APIRouter(prefix=BASE, tags=["company-intelligence"], responses=STANDARD_ERRORS)

    def of(kind: Any) -> Any:
        return kind(svc.db, svc.settings)

    def who(authorization: str | None, change: bool = False) -> Any:
        return svc.principal(authorization) if change else svc.principal(authorization, client_ok=True)

    # profile
    @r.get("/profile", response_model=CiProfileRead, operation_id="ci_profile")
    def profile(tenant_id: str, brand_id: str, authorization: Auth = None) -> Any:
        return guarded(of(Profiles).read, who(authorization), tenant_id, brand_id)

    @r.put("/profile", response_model=CiProfileSaved, operation_id="ci_profile_save")
    def save(tenant_id: str, brand_id: str, body: CiProfileSave, authorization: Auth = None) -> Any:
        return guarded(of(Profiles).save, who(authorization, True), tenant_id, brand_id, body.settings, expected_version=body.expected_version)

    @r.post("/profile/status", response_model=CiProfileSaved, operation_id="ci_profile_status")
    def status(tenant_id: str, brand_id: str, body: CiStatusIn, authorization: Auth = None) -> Any:
        return guarded(of(Profiles).set_status, who(authorization, True), tenant_id, brand_id, body.status, body.reason)

    # sources
    @r.get("/sources", response_model=CiSources, operation_id="ci_sources")
    def sources(tenant_id: str, brand_id: str, state: SourceState | None = None, category: Category | None = None, limit: Limit = 100, offset: Offset = 0,
                authorization: Auth = None) -> Any:
        return guarded(of(Sources).listing, who(authorization), tenant_id, brand_id, state=state, category=category, limit=limit, offset=offset)

    @r.post("/sources", response_model=CiSource, status_code=201, operation_id="ci_source_propose")
    def propose(tenant_id: str, brand_id: str, body: CiSourceIn, authorization: Auth = None) -> Any:
        return guarded(of(Sources).propose, who(authorization, True), tenant_id, brand_id, body.model_dump())

    @r.post("/sources/from-profile", response_model=CiProposed, operation_id="ci_sources_from_profile")
    def from_profile(tenant_id: str, brand_id: str, authorization: Auth = None) -> Any:
        return {"source_ids": guarded(of(Sources).from_profile, who(authorization, True), tenant_id, brand_id)}

    @r.post("/sources/{source_id}/decision", response_model=CiSource, operation_id="ci_source_decide")
    def decide_source(tenant_id: str, brand_id: str, source_id: str, body: CiSourceDecision, authorization: Auth = None) -> Any:
        return guarded(of(Sources).decide, who(authorization, True), tenant_id, brand_id, source_id, body.model_dump(exclude_none=True))

    @r.post("/sources/{source_id}/change", response_model=CiSource, operation_id="ci_source_change")
    def change_source(tenant_id: str, brand_id: str, source_id: str, body: CiSourceChange, authorization: Auth = None) -> Any:
        return guarded(of(Sources).change, who(authorization, True), tenant_id, brand_id, source_id, body.action, body.reason)

    @r.post("/sources/{source_id}/ai-use", response_model=CiSource, operation_id="ci_source_ai_use")
    def source_ai_use(tenant_id: str, brand_id: str, source_id: str, body: CiSourceAi, authorization: Auth = None) -> Any:
        return guarded(of(Sources).ai, who(authorization, True), tenant_id, brand_id, source_id, body.answer, body.note)

    # work
    @r.get("/work", response_model=CiJobs, operation_id="ci_work")
    def work(tenant_id: str, brand_id: str, limit: Annotated[int, Query(ge=1, le=100)] = 20, authorization: Auth = None) -> Any:
        return guarded(of(Jobs).listing, who(authorization), tenant_id, brand_id, limit=limit)

    @r.post("/work", response_model=CiJob, status_code=202, operation_id="ci_work_start")
    def start(tenant_id: str, brand_id: str, body: CiJobIn, idempotency_key: Key = None, authorization: Auth = None) -> Any:
        return guarded(of(Jobs).start, who(authorization, True), tenant_id, brand_id, body.kind, source_ids=body.source_ids or None, date_from=body.date_from,
                       date_to=body.date_to, max_pages=body.max_pages, idempotency_key=idem(idempotency_key))

    @r.get("/work/{job_id}/parts", response_model=CiBatches, operation_id="ci_work_parts")
    def batches(tenant_id: str, brand_id: str, job_id: str, state: Literal["waiting", "running", "done", "failed", "cancelled"] | None = None, limit: Limit = 200,
                offset: Offset = 0, authorization: Auth = None) -> Any:
        return guarded(of(Jobs).batches, who(authorization), tenant_id, brand_id, job_id, state=state, limit=limit, offset=offset)

    @r.post("/work/{job_id}/change", response_model=CiJob, operation_id="ci_work_change")
    def change_work(tenant_id: str, brand_id: str, job_id: str, body: CiJobChange, authorization: Auth = None) -> Any:
        return guarded(of(Jobs).change, who(authorization, True), tenant_id, brand_id, job_id, body.action, body.reason)

    @r.post("/work/{job_id}/retry", response_model=CiJob, operation_id="ci_work_retry")
    def retry(tenant_id: str, brand_id: str, job_id: str, authorization: Auth = None) -> Any:
        return guarded(of(Jobs).retry, who(authorization, True), tenant_id, brand_id, job_id)

    # pages
    @r.get("/pages", response_model=CiPages, operation_id="ci_pages")
    def pages(tenant_id: str, brand_id: str, state: PageState | None = None, source_id: Q = None, q: Q = None, date_from: date | None = None, date_to: date | None = None,
              undated: bool | None = None, limit: Limit = 50, offset: Offset = 0, authorization: Auth = None) -> Any:
        return guarded(of(Pages).listing, who(authorization), tenant_id, brand_id, state=state, source_id=source_id, q=q, date_from=date_from, date_to=date_to, undated=undated,
                       limit=limit, offset=offset)

    @r.get("/pages/{document_id}", response_model=CiPageOne, operation_id="ci_page")
    def page(tenant_id: str, brand_id: str, document_id: str, authorization: Auth = None) -> Any:
        return guarded(of(Pages).one, who(authorization), tenant_id, brand_id, document_id)

    @r.post("/pages/{document_id}/remove", response_model=CiRemoved, operation_id="ci_page_remove")
    def remove(tenant_id: str, brand_id: str, document_id: str, body: CiReason, authorization: Auth = None) -> Any:
        return guarded(of(Keeping).remove, who(authorization, True), tenant_id, brand_id, document_id, body.reason)

    @r.post("/pages/{document_id}/statements", response_model=CiFactState, status_code=201, operation_id="ci_fact_add")
    def add_fact(tenant_id: str, brand_id: str, document_id: str, body: CiFactIn, authorization: Auth = None) -> Any:
        return guarded(of(Facts).add, who(authorization, True), tenant_id, brand_id, document_id, body.model_dump())

    # statements
    @r.get("/statements", response_model=CiFacts, operation_id="ci_facts")
    def facts(tenant_id: str, brand_id: str, state: FactState | None = None, kind: Q = None, category: Category | None = None, subject: Q = None, source_id: Q = None, document_id: Q = None,
              fact_id: Q = None, topic: Q = None, q: Q = None, date_from: date | None = None, date_to: date | None = None, stale: bool | None = None, limit: Limit = 50, offset: Offset = 0, authorization: Auth = None) -> Any:
        return guarded(of(Facts).listing, who(authorization), tenant_id, brand_id, state=state, kind=kind, category=category, subject=subject, source_id=source_id, document_id=document_id, fact_id=fact_id, topic=topic, q=q,
                       date_from=date_from, date_to=date_to, stale=stale, limit=limit, offset=offset)

    @r.post("/statements/decisions", response_model=CiDecisions, operation_id="ci_facts_decide")
    def decide_facts(tenant_id: str, brand_id: str, body: CiDecideIn, authorization: Auth = None) -> Any:
        return guarded(of(Facts).decide, who(authorization, True), tenant_id, brand_id, body.fact_ids, body.decision, body.note)

    @r.post("/statements/{fact_id}/revoke", response_model=CiFactState, operation_id="ci_fact_revoke")
    def revoke(tenant_id: str, brand_id: str, fact_id: str, body: CiReason, authorization: Auth = None) -> Any:
        return guarded(of(Facts).revoke, who(authorization, True), tenant_id, brand_id, fact_id, body.reason)

    # questions
    @r.post("/questions", response_model=CiAnswers, operation_id="ci_ask")
    def ask(tenant_id: str, brand_id: str, body: CiQuestion, authorization: Auth = None) -> Any:
        return guarded(of(Questions).ask, who(authorization, True), tenant_id, brand_id, body.question, keep_gap=body.keep_gap)

    @r.get("/questions/open", response_model=CiGaps, operation_id="ci_gaps")
    def gaps(tenant_id: str, brand_id: str, state: Literal["open", "answered", "dismissed"] = "open", limit: Limit = 100, authorization: Auth = None) -> Any:
        return guarded(of(Questions).gaps, who(authorization), tenant_id, brand_id, state, limit)

    @r.post("/questions/{gap_id}/dismiss", response_model=CiGapState, operation_id="ci_gap_dismiss")
    def dismiss(tenant_id: str, brand_id: str, gap_id: str, authorization: Auth = None) -> Any:
        return guarded(of(Questions).dismiss, who(authorization, True), tenant_id, brand_id, gap_id)

    # overview
    @r.get("/status", response_model=CiStatus, operation_id="ci_status")
    def overview(tenant_id: str, brand_id: str, authorization: Auth = None) -> Any:
        from brain_nexus.sandbox.knowledge_collectors import collection_on

        return {**guarded(of(Overview).status, who(authorization), tenant_id, brand_id), "collecting": collection_on()}

    @r.get("/coverage", response_model=CiCoverage, operation_id="ci_coverage")
    def coverage(tenant_id: str, brand_id: str, authorization: Auth = None) -> Any:
        return guarded(of(Overview).coverage, who(authorization), tenant_id, brand_id)

    @r.get("/timeline", response_model=CiTimeline, operation_id="ci_timeline")
    def timeline(tenant_id: str, brand_id: str, date_from: date | None = None, date_to: date | None = None, subject: Q = None, kind: Q = None,
                 limit: Limit = 300, authorization: Auth = None) -> Any:
        return guarded(of(Overview).timeline, who(authorization), tenant_id, brand_id, date_from=date_from, date_to=date_to, subject=subject, kind=kind, limit=limit)

    @r.get("/competitors", response_model=CiCompetitors, operation_id="ci_competitors")
    def competitors(tenant_id: str, brand_id: str, authorization: Auth = None) -> Any:
        return guarded(of(Overview).competitors, who(authorization), tenant_id, brand_id)

    @r.get("/contradictions", response_model=CiContradictions, operation_id="ci_contradictions")
    def contradictions(tenant_id: str, brand_id: str, authorization: Auth = None) -> Any:
        return guarded(of(Overview).contradictions, who(authorization), tenant_id, brand_id)

    @r.get("/seasons", response_model=CiSeasons, operation_id="ci_seasons")
    def seasons(tenant_id: str, brand_id: str, authorization: Auth = None) -> Any:
        return guarded(of(Overview).seasons, who(authorization), tenant_id, brand_id)

    @r.get("/topics", response_model=CiTopicCounts, operation_id="ci_topic_counts")
    def topic_counts(tenant_id: str, brand_id: str, authorization: Auth = None) -> Any:
        return guarded(of(Overview).topics, who(authorization), tenant_id, brand_id)

    @r.get("/missing", response_model=CiMissing, operation_id="ci_missing")
    def missing(tenant_id: str, brand_id: str, authorization: Auth = None) -> Any:
        return guarded(of(Overview).missing, who(authorization), tenant_id, brand_id)

    # planning and history
    @r.get("/ideas", response_model=CiIdeas, operation_id="ci_ideas")
    def ideas(tenant_id: str, brand_id: str, authorization: Auth = None) -> Any:
        return guarded(of(Ideas).listing, who(authorization), tenant_id, brand_id)

    @r.post("/ideas/propose", response_model=CiIdeasTaken, operation_id="ci_ideas_propose")
    def take(tenant_id: str, brand_id: str, body: CiIdeasIn, authorization: Auth = None) -> Any:
        return guarded(of(Ideas).take, who(authorization, True), tenant_id, brand_id, body.keys)

    @r.get("/history", response_model=CiHistory, operation_id="ci_history")
    def history(tenant_id: str, brand_id: str, limit: Limit = 100, offset: Offset = 0, authorization: Auth = None) -> Any:
        return guarded(of(History).listing, who(authorization), tenant_id, brand_id, limit=limit, offset=offset)

    # reading by a model
    @r.get("/model-reading", response_model=CiModel, operation_id="ci_model")
    def model(tenant_id: str, brand_id: str, authorization: Auth = None) -> Any:
        return guarded(of(ModelReading).listing, who(authorization), tenant_id, brand_id)

    @r.post("/model-reading", response_model=CiModelOrder, status_code=202, operation_id="ci_model_order")
    def order(tenant_id: str, brand_id: str, body: CiModelIn, idempotency_key: Key = None, authorization: Auth = None) -> Any:
        return guarded(of(ModelReading).order, who(authorization, True), tenant_id, brand_id, body.document_ids, max_microcredits=body.max_microcredits,
                       idempotency_key=idem(idempotency_key), code=body.code)

    @r.post("/model-reading/{order_id}/cancel", response_model=CiModelOrder, operation_id="ci_model_cancel")
    def cancel(tenant_id: str, brand_id: str, order_id: str, body: CiReason, authorization: Auth = None) -> Any:
        return guarded(of(ModelReading).cancel, who(authorization, True), tenant_id, brand_id, order_id, body.reason)

    @r.post("/export", response_model=dict[str, Any], operation_id="ci_export")
    def export(tenant_id: str, brand_id: str, authorization: Auth = None) -> Any:
        return guarded(of(Keeping).export, who(authorization, True), tenant_id, brand_id)

    return r


__all__ = ["build_company_intelligence_router"]
