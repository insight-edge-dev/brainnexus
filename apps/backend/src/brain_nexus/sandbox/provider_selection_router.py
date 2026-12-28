"""Provider selections API (Mission 43, operator OP-11, beyond RC4; sandbox, pre-T00). Migration ``0049``.

``/sandbox/v1/platform/provider-selections``: a human platform administrator chooses which provider writes, narrates
and presents, for the platform, a client, a brand, an automation, or by language, content type and length; every change
is versioned and audited. ``/preview`` shows what one piece would use and which selection decided it. A selection never
activates a provider, approves spending or records a consent.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, Query
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, TypeAdapter
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.audit import AuditUnavailable
from brain_nexus.core.authz import Principal
from brain_nexus.core.client_words import choice, choice_meant
from brain_nexus.core.clients import ClientError, is_client_person, require_platform_admin
from brain_nexus.core.contracts import AnswerTimestamp
from brain_nexus.core.service_names import ServiceId
from brain_nexus.core.taxonomy import db_message
from brain_nexus.media import provider_pipeline as pp
from brain_nexus.media.provider_selection import ClientChoices, ProviderSelections
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.service import SandboxError

PERSON = r"^[A-Za-z0-9_-]{1,128}$"
NAME = r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,59}$"
_TIME = TypeAdapter(AnswerTimestamp | None)
# the database writes the row as JSON into the history, its times included
StoredRow = Annotated[dict[str, Any], BeforeValidator(lambda v: {k: _TIME.dump_python(_TIME.validate_python(x), mode="json")
                                                                 if k.endswith("_at") else x for k, x in dict(v).items()})]
Level = Literal["platform", "client", "brand", "rule", "channel", "automation"]


class ProviderChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: Literal["openai", "mock"] | None = None
    narration: pp.Narration | None = None
    presenter: pp.Presenter | None = None
    presenter_audio: pp.PresenterAudio | None = None
    presenter_engine: pp.PresenterEngine | None = None
    script: pp.Script | None = None
    pictures: pp.Pictures | None = None
    broll: pp.Broll | None = None
    motion: pp.Motion | None = None
    quality: pp.Quality | None = None
    mode: pp.Mode | None = Field(default=None, description="who picks avatar and voice: manual or automatic")
    speech_model: str | None = Field(default=None, pattern=PERSON, description="ElevenLabs model id")
    pace: pp.Pace | None = None
    delivery: pp.Delivery | None = None
    avatar: str | None = Field(default=None, pattern=PERSON, description="HeyGen avatar id that presents")
    voices: dict[str, str] = Field(default_factory=dict, max_length=20)
    client_may: dict[str, list[str]] | None = Field(default=None, max_length=16, description="setting -> options the client "
                                                    "may choose itself (see client_options); avatar, voice_en and voice_hi "
                                                    "take ids from /presenters")


class ProviderSelectionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=NAME)
    tenant_id: str | None = Field(default=None, min_length=1, max_length=128)
    brand_id: str | None = Field(default=None, min_length=1, max_length=128)
    account_id: str | None = Field(default=None, min_length=1, max_length=128, description="one channel of the brand")
    automation_id: str | None = Field(default=None, min_length=1, max_length=128)
    language: str | None = Field(default=None, pattern=r"^[a-z]{2}$")
    content_type: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{1,39}$")
    min_seconds: int | None = Field(default=None, ge=1, le=86_400)
    max_seconds: int | None = Field(default=None, ge=1, le=86_400)
    selection: ProviderChoice
    reason: str = Field(min_length=3, max_length=500)


class ProviderSelectionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    name: str | None = Field(default=None, pattern=NAME)
    selection: ProviderChoice | None = None
    reason: str = Field(min_length=3, max_length=500)


class ProviderSelectionRetire(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=3, max_length=500)


class ProviderSelectionOut(BaseModel):
    rule_id: str
    name: str
    level: Level
    tenant_id: str | None
    brand_id: str | None
    account_id: str | None = None
    automation_id: str | None
    language: str | None
    content_type: str | None
    min_seconds: int | None
    max_seconds: int | None
    selection: ProviderChoice
    status: Literal["active", "retired"]
    version: int
    reason: str
    updated_by: str
    created_at: AnswerTimestamp
    updated_at: AnswerTimestamp


class ProviderCapability(BaseModel):
    key: str
    name: str
    status: Literal["used", "optional", "not_used"]
    note: str


class ProviderSelectionList(BaseModel):
    items: list[ProviderSelectionOut]
    levels: list[Level]
    choices: dict[str, list[str]]
    client_options: dict[str, list[str]]
    capabilities: list[ProviderCapability]


class ProviderSelectionVersion(BaseModel):
    version: int
    recorded_at: AnswerTimestamp
    record: StoredRow


class ProviderSelectionHistory(BaseModel):
    rule_id: str
    items: list[ProviderSelectionVersion]


class ProviderSelectionPreview(BaseModel):
    text: str
    narration: str
    presenter: str
    presenter_audio: str
    presenter_engine: str
    script: str
    pictures: str
    broll: str
    motion: str
    quality: str
    mode: str
    speech_model: str | None
    pace: str
    delivery: str
    avatar: str | None
    client_may: dict[str, list[str]]
    voices: dict[str, str]
    decided_by: list[str]
    problem: str | None
    note: str


class ProviderOptionsChoice(BaseModel):
    """A client's own choices; only settings and options the Super Admin opened are accepted."""

    model_config = ConfigDict(extra="forbid")

    narration: str | None = Field(default=None, max_length=40)
    presenter: str | None = Field(default=None, max_length=40)
    presenter_engine: str | None = Field(default=None, max_length=40)
    script: str | None = Field(default=None, max_length=40)
    pictures: str | None = Field(default=None, max_length=40)
    broll: str | None = Field(default=None, max_length=40)
    motion: str | None = Field(default=None, max_length=40)
    quality: str | None = Field(default=None, max_length=40)
    mode: str | None = Field(default=None, max_length=40)
    speech_model: str | None = Field(default=None, max_length=40)
    pace: str | None = Field(default=None, max_length=40)
    delivery: str | None = Field(default=None, max_length=40)
    avatar: str | None = Field(default=None, pattern=PERSON)
    voice_en: str | None = Field(default=None, pattern=PERSON)
    voice_hi: str | None = Field(default=None, pattern=PERSON)


class ProviderOptionsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    choice: ProviderOptionsChoice
    expected_version: int = Field(ge=0)


class ProviderOption(BaseModel):
    key: str
    options: list[str]
    chosen: str | None
    in_use: str | None


class ProviderOptionsOut(BaseModel):
    tenant_id: str
    brand_id: str | None
    problem: str | None
    settings: list[ProviderOption]
    version: int
    updated_by: str | None
    updated_at: AnswerTimestamp | None


class PersonConsent(BaseModel):
    status: str = Field(description="IN_FORCE, or why this avatar or voice cannot be used for this brand yet")
    expires_on: str | None


class PresenterChoice(BaseModel):
    avatar_id: str
    name: str
    tags: list[str]
    gender: str | None
    orientation: str | None
    engines: list[str] = Field(description="avatar_6 and avatar_3, as HeyGen lists them")
    preview_image_url: str | None
    preview_video_url: str | None
    consent: PersonConsent
    client_may_choose: bool
    in_use: bool


class VoiceChoice(BaseModel):
    voice_id: str
    name: str
    languages: list[str]
    preview_url: str | None
    consent: PersonConsent
    client_may_choose: dict[str, bool]
    in_use_for: list[str]
    note: str | None = Field(description="what the account says about how long the voice stays available")


class RecommendedPresenter(BaseModel):
    avatar_id: str
    name: str
    avatar_3: bool
    business_evidence: list[str]
    indian_evidence: list[str]


class PeopleOut(BaseModel):
    tenant_id: str
    brand_id: str | None
    accounts_read_at: AnswerTimestamp | None
    presenters: list[PresenterChoice]
    total_presenters: int
    voices: list[VoiceChoice]
    recommended: list[RecommendedPresenter]
    notes: list[str]


def _caller(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except ClientError as e:
        raise SandboxError(e.status, e.code, e.message, details=e.details) from None
    except AuditUnavailable:
        raise SandboxError(503, "AUDIT_UNAVAILABLE", "the audit chain is unavailable; nothing was changed",
                           retryable=True) from None


class TestModeReason(BaseModel):
    __test__ = False
    code: str
    message: str


class TestModeProvider(BaseModel):
    __test__ = False
    provider_id: ServiceId
    ready: bool
    reasons: list[TestModeReason]
    limit_microcredits: int
    spent_microcredits: int
    reserved_microcredits: int
    remaining_microcredits: int
    per_request_microcredits: int | None = None
    per_run_microcredits: int | None = None
    daily_microcredits: int | None = None
    requests_used: int
    max_requests: int | None = None
    expires_at: AnswerTimestamp | None = None
    operator: str | None = None
    authorized_by: str | None = None


class TestModeStopped(BaseModel):
    __test__ = False
    code: str
    reason: str
    provider_id: ServiceId | None = None
    detail: str
    stopped_at: AnswerTimestamp


class TestModeOut(BaseModel):
    """Development testing (PROPOSED ADR-0072): the money is that of the whole installation, over all authorizations."""
    __test__ = False
    mode: Literal["none", "development", "staging"]
    ready: bool
    available_here: bool
    closed_because: str | None = None
    providers: list[TestModeProvider] = Field(description="empty for the people of a client")
    total_limit_microcredits: int | None = Field(description="for the people of a client: what this client was given, not the installation")
    total_spent_microcredits: int | None
    total_reserved_microcredits: int | None
    total_remaining_microcredits: int | None
    stopped: TestModeStopped | None = None
    label: str
    rate_verification: str
    counts_as_gate_evidence: Literal[False] = False
    read_at: AnswerTimestamp


class TestModeStop(BaseModel):
    __test__ = False
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(default="stopped in the dashboard", min_length=3, max_length=200)


def test_mode_stop(svc: Any, p: Any, reason: str) -> None:
    """Stop at once, also between two orders. Starting again needs a new typed decision of the owner at a terminal."""
    from brain_nexus.connectors import development_mode as dev

    dev.stop_now(svc.db, svc.settings, p, "STOPPED_BY_PERSON", detail=reason)


test_mode_stop.__test__ = False  # type: ignore[attr-defined]


def build_provider_options_router(svc: Any) -> APIRouter:
    """``/sandbox/v1/provider-options``: a client's limited settings. It names no price, account or activation."""
    r = APIRouter(prefix="/sandbox/v1/provider-options", tags=["clients"], responses=STANDARD_ERRORS)
    store = ClientChoices(svc.db, svc.settings)

    def told(p: Principal, view: dict[str, Any]) -> dict[str, Any]:
        """The options by what they do; ``put`` takes the same words back."""
        if not is_client_person(p):
            return view
        return {**view, "settings": [{**s, "options": [choice(o) for o in s["options"]], "chosen": choice(s["chosen"]), "in_use": choice(s["in_use"])}
                                     for s in view["settings"]]}

    @r.get("", response_model=ProviderOptionsOut)
    def get(tenant_id: str | None = Query(default=None, max_length=128), brand_id: str | None = Query(default=None, max_length=128),
            authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization, client_ok=True)
        return told(p, _caller(store.get, p, tenant_id=tenant_id, brand_id=brand_id))

    @r.get("/presenters", response_model=PeopleOut)
    def presenters(tenant_id: str | None = Query(default=None, max_length=128),
                   brand_id: str | None = Query(default=None, max_length=128),
                   authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """The avatars and voices this client may choose, with previews and the state of the consent. Nothing else of the
        provider's list or of the accounts is shown."""
        from brain_nexus.media import provider_people as who

        return _caller(who.for_client, store, svc.principal(authorization, client_ok=True), tenant_id=tenant_id,
                       brand_id=brand_id)

    @r.put("", response_model=ProviderOptionsOut)
    def put(body: ProviderOptionsUpdate, tenant_id: str | None = Query(default=None, max_length=128),
            brand_id: str | None = Query(default=None, max_length=128),
            authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        return told(p, _caller(store.put, p, tenant_id=tenant_id, brand_id=brand_id, expected_version=body.expected_version,
                               choice={k: choice_meant(v) for k, v in body.choice.model_dump().items()}))

    return r


def build_provider_selection_router(svc: Any) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/platform/provider-selections", tags=["platform"], responses=STANDARD_ERRORS)
    store = ProviderSelections(svc.db, svc.settings)

    def call(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None
        except AuditUnavailable:
            raise SandboxError(503, "AUDIT_UNAVAILABLE", "the audit chain is unavailable; nothing was changed",
                               retryable=True) from None
        except DBAPIError as e:
            state = getattr(getattr(e, "orig", None), "sqlstate", None)
            if state == "42501":
                raise SandboxError(403, "RLS_DENIED", "the database refused this change") from None
            if state == "23505":
                raise SandboxError(409, "SELECTION_EXISTS", "an active selection already covers exactly this case; edit "
                                   "or retire it") from None
            if state in ("23514", "23503"):
                raise SandboxError(409, "CONSTRAINT_VIOLATION", db_message(e)) from None
            raise

    @r.get("", response_model=ProviderSelectionList)
    def list_selections(tenant_id: str | None = Query(default=None, max_length=128), include_retired: bool = False,
                        authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(store.list, svc.principal(authorization), tenant_id=tenant_id, include_retired=include_retired)

    @r.get("/preview", response_model=ProviderSelectionPreview)
    def preview(tenant_id: str = Query(min_length=1, max_length=128), brand_id: str = Query(min_length=1, max_length=128),
                automation_id: str | None = Query(default=None, max_length=128),
                language: str | None = Query(default=None, pattern=r"^[a-z]{2}$"),
                content_type: str | None = Query(default=None, pattern=r"^[a-z][a-z0-9_]{1,39}$"),
                seconds: int | None = Query(default=None, ge=1, le=86_400),
                authorization: str | None = Header(default=None)) -> dict[str, Any]:
        call(require_platform_admin, svc.principal(authorization))
        sel, problem = store.resolve(tenant_id, brand_id, automation_id, language=language, content_type=content_type,
                                     seconds=seconds)
        return {**sel.model_dump(mode="json", exclude={"source"}), "decided_by": list(sel.source), "problem": problem,
                "note": "This is the configured choice. A paid request still needs its activation, budget and consent; "
                        "a test run always uses the simulated provider."}

    @r.get("/presenters", response_model=PeopleOut)
    def presenters(tenant_id: str = Query(min_length=1, max_length=128),
                   brand_id: str | None = Query(default=None, max_length=128),
                   q: str | None = Query(default=None, max_length=60, description="words in the name or tags"),
                   avatar_3: bool = Query(default=False, description="only looks that also work with Avatar 3"),
                   limit: int = Query(default=60, ge=1, le=200), offset: int = Query(default=0, ge=0, le=20_000),
                   authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Every avatar and voice of the last account reading, for one client or brand: preview, consent, whether the
        client may choose it, and the recommended ones. Allow them with ``client_may`` in a selection."""
        from brain_nexus.media import provider_people as who

        p = svc.principal(authorization)
        call(require_platform_admin, p)
        return call(who.for_admin, svc.db, tenant_id=tenant_id, brand_id=brand_id, q=q, avatar_3=avatar_3, limit=limit,
                    offset=offset)

    @r.get("/test-mode", response_model=TestModeOut)
    def test_mode(tenant_id: str = Query(min_length=1, max_length=128),
                  authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Mode, limits, spent, reserved and left for one client, and why development testing stopped."""
        from brain_nexus.connectors import development_mode as dev

        call(require_platform_admin, svc.principal(authorization))
        return dev.status(svc.db, svc.settings, tenant_id)

    @r.post("/test-mode/stop", response_model=TestModeOut)
    def test_mode_stop_now(body: TestModeStop, tenant_id: str = Query(min_length=1, max_length=128),
                           authorization: str | None = Header(default=None)) -> dict[str, Any]:
        from brain_nexus.connectors import development_mode as dev
        from brain_nexus.core.contracts import Scope

        p = svc.principal(authorization)
        call(require_platform_admin, p)
        test_mode_stop(svc, Principal(actor_id=p.actor_id, roles=p.roles, human=p.human, scope=Scope(
            tenant_id=tenant_id, brand_id=None, property_id=None)), body.reason)
        return dev.status(svc.db, svc.settings, tenant_id)

    @r.post("", response_model=ProviderSelectionOut, status_code=201)
    def create(body: ProviderSelectionCreate, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        d = body.model_dump(exclude={"selection"})
        return call(store.create, svc.principal(authorization), selection=body.selection.model_dump(exclude_none=True), **d)

    @r.patch("/{rule_id}", response_model=ProviderSelectionOut)
    def update(rule_id: str, body: ProviderSelectionUpdate, authorization: str | None = Header(default=None)
               ) -> dict[str, Any]:
        return call(store.update, svc.principal(authorization), rule_id, expected_version=body.expected_version,
                    name=body.name, reason=body.reason,
                    selection=body.selection.model_dump(exclude_none=True) if body.selection else None)

    @r.post("/{rule_id}/retire", response_model=ProviderSelectionOut)
    def retire(rule_id: str, body: ProviderSelectionRetire, authorization: str | None = Header(default=None)
               ) -> dict[str, Any]:
        return call(store.update, svc.principal(authorization), rule_id, expected_version=body.expected_version,
                    reason=body.reason, retire=True)

    @r.get("/{rule_id}/history", response_model=ProviderSelectionHistory)
    def history(rule_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(store.history, svc.principal(authorization), rule_id)

    return r


__all__ = ["build_provider_options_router", "build_provider_selection_router"]
