"""Avatar & Voice Studio API (operator-approved 2026-12-25, beyond RC4; sandbox, pre-T00; PROPOSED ADR-0074). Migration ``0055``.

``/sandbox/v1/studio``: one set of routes for both dashboards. A platform administrator names the client (``tenant_id``); a
client's people are pinned to their own. Answers never hold a provider's address, key or account data: pictures, videos and
sound come from ``/people/.../preview/...``. Nothing here orders, pays or publishes anything.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Header, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import DBAPIError

from brain_nexus.connectors import speech_credits as sc
from brain_nexus.connectors import speech_models as sm
from brain_nexus.core.audit import AuditUnavailable
from brain_nexus.core.clients import ClientError, is_platform_admin, require_platform_admin
from brain_nexus.core.contracts import AnswerTimestamp, format_utc
from brain_nexus.core.service_names import Told
from brain_nexus.media import provider_accounts as pa
from brain_nexus.media import provider_pipeline as pp
from brain_nexus.media import studio_estimate as se
from brain_nexus.media.http_range import UNSATISFIABLE, parse_range
from brain_nexus.media.studio_catalogue import Preview, Reader
from brain_nexus.media.studio_choice import Ask, Studio, narrated
from brain_nexus.media.studio_library import Library
from brain_nexus.media.studio_preferences import Preferences
from brain_nexus.media.voice_direction import Direction, Pronunciations
from brain_nexus.sandbox import studio_for_client as fc
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.second_person import SecondPerson
from brain_nexus.sandbox.service import SandboxError, platform_only

PERSON = r"^[A-Za-z0-9_-]{1,128}$"
SCOPE = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$"
Kind = Literal["avatar", "voice"]
Provider = Literal["heygen", "elevenlabs", "mock"]
Level = Literal["platform", "client", "brand", "rule", "channel", "automation", "request", "installation", "built_in"]
Mode = Literal["manual", "automatic"]
T = Query(default=None, max_length=128, description="the client; needed for a platform administrator only")
B = Query(default=None, max_length=128)


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StudioNote(BaseModel):
    code: str
    message: str


class StudioRightState(BaseModel):
    status: Literal["IN_FORCE", "NOT_RECORDED", "REQUESTED", "REJECTED", "REVOKED", "EXPIRED", "NOT_COVERED", "NOT_NEEDED"]
    expires_on: date | None = None


class StudioVoiceFacts(BaseModel):
    characteristics: dict[str, str]
    description: str | None = None
    verified_languages: list[dict[str, str]]
    tiers: list[str]
    models: list[str]
    from_voice_library: bool
    notice_days: int | None = None
    free_plan_allowed: bool | None = None
    ends_on: date | None = None
    note: str | None = None


class StudioPerson(BaseModel):
    provider_id: Provider
    kind: Kind
    person_id: str
    name: str
    type: str | None = None
    group_id: str | None = None
    gender: str | None = Field(default=None, description="the provider's own label")
    orientation: str | None = None
    engines: list[str] = Field(description="avatar_6 and avatar_3, as far as the provider lists them")
    provider_engines: list[str]
    tags: list[str]
    styles: list[str] = Field(description="words from the provider's own name and tags")
    clothing: list[str]
    backgrounds: list[str]
    languages: list[str]
    accents: list[str]
    previews: list[Literal["image", "video", "audio"]] = Field(description="previews our own route can deliver")
    available: bool
    own: bool = Field(description="belongs to the provider account, not to the public list")
    last_seen_at: AnswerTimestamp | None = None
    selectable: bool
    blocked_by: list[StudioNote] = Field(description="why it cannot be chosen; empty when it can")
    needed_for_real: list[StudioNote] = Field(description="needed for real generation only; never an error in a simulated run")
    rights: StudioRightState
    collections: list[str]
    favourite: bool
    voice: StudioVoiceFacts | None = None


class StudioListAge(BaseModel):
    provider_id: str
    read_at: AnswerTimestamp | None = Field(description="the newest entry")
    complete_read_at: AnswerTimestamp | None = Field(description="when the whole list was read last; null: never to its end")
    age_days: int
    stale: bool = Field(description="older than 7 days; the entries stay usable")


class StudioPeople(BaseModel):
    tenant_id: str
    brand_id: str | None
    kind: Kind
    total: int
    limit: int
    offset: int
    lists: list[StudioListAge] = Field(description="how old each provider's list is")
    items: list[StudioPerson]


class StudioFilterValue(BaseModel):
    value: str
    count: int


class StudioFilters(BaseModel):
    kind: Kind
    filters: dict[str, list[StudioFilterValue]]
    sorts: list[str]
    source: str


class StudioPersonRef(_In):
    provider_id: Provider
    kind: Kind
    person_id: str = Field(pattern=PERSON)


class StudioFavourite(StudioPersonRef):
    favourite: bool


class StudioRecentItem(BaseModel):
    provider_id: str
    person_id: str
    last_used_at: AnswerTimestamp
    times: int
    simulated: bool = Field(description="used in simulated runs only")


class StudioRecent(BaseModel):
    kind: Kind
    items: list[StudioRecentItem]


class StudioCollection(BaseModel):
    collection_id: str
    name: str
    description: str
    status: Literal["active", "retired"]
    version: int
    avatars: int
    voices: int
    clients: list[str]
    updated_at: AnswerTimestamp


class StudioCollections(BaseModel):
    items: list[StudioCollection]


class StudioCollectionCreate(_In):
    name: str = Field(min_length=2, max_length=80)
    description: str = Field(default="", max_length=500)
    add: list[StudioPersonRef] = Field(default_factory=list, max_length=500)
    clients: list[str] = Field(default_factory=list, max_length=500)


class StudioCollectionUpdate(_In):
    expected_version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=2, max_length=80)
    description: str | None = Field(default=None, max_length=500)
    retire: bool | None = None
    add: list[StudioPersonRef] = Field(default_factory=list, max_length=500)
    remove: list[StudioPersonRef] = Field(default_factory=list, max_length=500)
    clients: list[str] | None = Field(default=None, max_length=500, description="the whole list; null leaves it unchanged")


class StudioRightCreate(_In):
    provider_id: Literal["heygen", "elevenlabs"]
    kind: Kind
    person_id: str = Field(pattern=PERSON)
    display_name: str = Field(min_length=1, max_length=200)
    custom: bool = Field(description="the client's own avatar or voice, not one of the provider's public ones")
    subject: Literal["self", "employee", "contractor", "stock", "provider_library"]
    consent_ref: str = Field(min_length=3, max_length=200, description="where the signed consent or licence is filed")
    brands: list[str] = Field(min_length=1, max_length=100)
    languages: list[Literal["en", "hi"]] = Field(default_factory=list, max_length=2)
    uses: list[str] = Field(min_length=1, max_length=3)
    voice_ids: list[str] = Field(default_factory=list, max_length=20)
    expires_on: date


class StudioRightDecision(_In):
    decision: Literal["APPROVED", "REJECTED", "REVOKED"]
    note: str = Field(min_length=3, max_length=500)


class StudioRight(SecondPerson):
    right_id: str
    provider_id: str
    kind: Kind
    person_id: str
    display_name: str
    custom: bool
    subject: str
    consent_ref: str | None
    brands: list[str]
    languages: list[str]
    uses: list[str]
    voice_ids: list[str]
    expires_on: date
    status: Literal["REQUESTED", "APPROVED", "REJECTED", "REVOKED"]
    in_force: bool
    requested_by: str
    decided_by: str | None = None
    decided_at: AnswerTimestamp | None = None
    decision_note: str | None = None
    created_at: AnswerTimestamp


class StudioRights(BaseModel):
    items: list[StudioRight]


class StudioSetting(BaseModel):
    key: str
    label: str
    value: str | None = Field(description="what a piece uses now")
    value_name: str | None = None
    level: Level = Field(description="the level the value comes from")
    set_by: Literal["super_admin", "client", "workflow_step", "request", "settings_file", ".env", "product"]
    set_here: str | None = Field(description="this level's own value; null: the inherited one counts")
    inherited: str | None
    inherited_name: str | None = None
    options: list[str] = Field(description="closed settings only; people are chosen in the libraries")
    may_change: bool
    fallback: bool = Field(description="only a start value of this installation")


class StudioPreferences(BaseModel):
    tenant_id: str | None
    brand_id: str | None
    account_id: str | None
    automation_id: str | None
    level: Level
    levels: list[Level]
    problem: str | None
    version: int = Field(description="of this level's own record; 0: there is none")
    settings: list[StudioSetting]
    client_may: dict[str, list[str]]


class StudioChanges(_In):
    mode: str | None = Field(default=None, max_length=40)
    avatar: str | None = Field(default=None, pattern=PERSON)
    voice_en: str | None = Field(default=None, pattern=PERSON)
    voice_hi: str | None = Field(default=None, pattern=PERSON)
    speech_model: str | None = Field(default=None, max_length=40)
    pace: str | None = Field(default=None, max_length=40)
    delivery: str | None = Field(default=None, max_length=40)
    presenter_engine: str | None = Field(default=None, max_length=40)
    narration: str | None = Field(default=None, max_length=40)
    presenter: str | None = Field(default=None, max_length=40)
    presenter_audio: str | None = Field(default=None, max_length=40)
    script: str | None = Field(default=None, max_length=40)
    pictures: str | None = Field(default=None, max_length=40)
    broll: str | None = Field(default=None, max_length=40)
    motion: str | None = Field(default=None, max_length=40)
    quality: str | None = Field(default=None, max_length=40)


class StudioPreferencesUpdate(_In):
    changes: StudioChanges = Field(description="only the named settings change; null: use the inherited value")
    expected_version: int = Field(ge=0)
    reason: str = Field(default="changed in the studio", min_length=3, max_length=500)
    client_may: dict[str, list[str]] | None = Field(default=None, description="what clients may choose (platform administrator)")


class StudioAsk(_In):
    """What the piece needs. ``preferences`` are the choices of this one request."""

    brand_id: str = Field(pattern=SCOPE)
    account_id: str | None = Field(default=None, pattern=SCOPE)
    automation_id: str | None = Field(default=None, pattern=SCOPE)
    content_format: str = Field(default="", max_length=40, pattern=r"^[a-z0-9_]*$")
    category: str | None = Field(default=None, max_length=120)
    language: Literal["en", "hi"] = "en"
    audience: str | None = Field(default=None, max_length=300)
    seconds: int | None = Field(default=None, ge=1, le=3600)
    max_microcredits: int | None = Field(default=None, ge=1)
    presenter: bool | None = Field(default=None, description="null: the settings and the format decide")
    simulated: bool = Field(default=True, description="false: only people with everything real generation needs are taken")
    preferences: StudioChanges | None = None

    def ask(self) -> Ask:
        return Ask(**self.model_dump(exclude={"brand_id", "preferences"}))

    def wish(self) -> pp.PipelineOverride | None:
        d = self.preferences.model_dump(exclude_none=True) if self.preferences else {}
        return to_override(d) if d else None


class StudioCandidate(BaseModel):
    provider_id: str
    person_id: str
    name: str
    gender: str | None = None
    engines: list[str]
    points: int
    reasons: list[str]
    rights: str
    needed_for_real: list[StudioNote]
    warning: str | None = Field(default=None, description="a voice that its provider is going to end, with the day")


class StudioPassedOver(BaseModel):
    kind: Kind
    provider_id: str
    person_id: str
    name: str
    reason: str


class StudioModelPassedOver(BaseModel):
    model_id: str
    reason: str


class StudioModelChoice(BaseModel):
    model_id: str | None
    automatic: bool
    reasons: list[str]
    passed_over: list[StudioModelPassedOver]


class StudioPronunciation(BaseModel):
    pronunciation_id: str
    language: Literal["en", "hi"] | None = Field(description="null: in every language")
    written: str
    spoken: str
    created_by: str
    created_at: AnswerTimestamp


class StudioPronunciations(BaseModel):
    tenant_id: str
    brand_id: str
    items: list[StudioPronunciation]
    may_change: bool
    most: int


class StudioPronunciationSet(_In):
    written: str = Field(min_length=2, max_length=60)
    spoken: str = Field(min_length=1, max_length=120)
    language: Literal["en", "hi"] | None = None


class StudioEngineChoice(BaseModel):
    engine: str | None
    provider_id: str | None
    reasons: list[str]
    passed_over: list[dict[str, str]]


class StudioProposal(BaseModel):
    mode: Mode
    status: Literal["CHOSEN", "PROPOSED", "OVERRIDDEN"]
    simulated: bool
    avatar: StudioCandidate | None = None
    voice: StudioCandidate | None = None
    engine: StudioEngineChoice | None = None
    narration: str | None = None
    presenter: str | None = None
    speech_model: str | None = None
    model: StudioModelChoice | None = Field(default=None, description="why this speech model; null: ElevenLabs does not narrate")
    direction: Direction | None = Field(default=None, description="how the voice speaks; null: a silent format or an older choice")
    quality: str | None = None
    candidates: dict[str, list[StudioCandidate]]
    passed_over: list[StudioPassedOver]
    notes: list[str]
    needed_for_real: list[StudioNote]


class StudioSelection(BaseModel):
    selection_id: str
    tenant_id: str
    brand_id: str
    execution_id: str | None
    automation_id: str | None
    account_id: str | None
    mode: Mode
    status: Literal["CHOSEN", "PROPOSED", "OVERRIDDEN"]
    simulated: bool
    avatar_provider: str | None
    avatar_id: str | None
    voice_provider: str | None
    voice_id: str | None
    presenter_engine: str | None
    supersedes: str | None
    made_by: str
    made_by_human: bool
    created_at: AnswerTimestamp
    ask: dict[str, Any]
    result: StudioProposal


class StudioSelections(BaseModel):
    tenant_id: str
    brand_id: str | None
    total: int
    limit: int
    offset: int
    items: list[StudioSelection]


class StudioOverride(_In):
    avatar_id: str | None = Field(default=None, pattern=PERSON)
    voice_id: str | None = Field(default=None, pattern=PERSON)
    presenter_engine: Literal["avatar_6", "avatar_3"] | None = None
    speech_model: str | None = Field(default=None, pattern=PERSON)
    reason: str = Field(min_length=3, max_length=300)


class StudioEstimateBody(StudioAsk):
    characters: int | None = Field(default=None, ge=0, le=200_000)
    pictures: int | None = Field(default=None, ge=0, le=12)
    b_roll: int | None = Field(default=None, ge=0, le=20)
    motion: int | None = Field(default=None, ge=0, le=20)


class StudioPrice(BaseModel):
    status: Literal["VERIFIED", "PUBLISHED", "STARTING_PRICE", "NOT_KNOWN", "NO_REQUEST"] = Field(
        description="STARTING_PRICE: the provider only says 'from'; the highest figure is our planning limit, not its price")
    unit: str | None
    expected_per_unit: int | None
    highest_per_unit: int | None
    source: Told


class StudioEstimateLine(BaseModel):
    part: str
    label: str
    engine: str | None
    provider_id: str | None = Field(description="null: which company makes it is not told to a client")
    requests: int
    units: int
    unit: str | None
    expected_microcredits: int | None
    highest_microcredits: int | None
    price: StudioPrice | None = Field(description="null: what a supplier takes is not told to a client")
    reasons: list[str]


class StudioCredits(BaseModel):
    highest: int = Field(description="the most speech credits this piece can use")
    left: int | None = Field(description="of the provider account; for a platform administrator only")
    enough: bool | None = Field(description="null: nobody has read the balance yet")
    source: str


class StudioEstimate(BaseModel):
    lines: list[StudioEstimateLine]
    amounts_visible: bool = Field(default=True, description="false: for somebody signed in for a client. No step has an amount then, and the "
                                  "whole amount is null unless this person may approve the client's spending")
    expected_microcredits: int | None
    highest_microcredits: int | None
    expected_usd: str | None
    highest_usd: str | None
    complete: bool | None = Field(description="false: at least one price is not known, so the real total is higher")
    not_known: list[str]
    not_confirmed: list[str] = Field(description="parts the provider only prices 'from'; the owner states a maximum before an order")
    credits: StudioCredits | None = None
    assumed: list[str]
    shape: str
    within_budget: bool | None
    simulated_microcredits: Literal[0] = 0
    needed_for_real: list[StudioNote]
    note: str


class StudioSwitch(BaseModel):
    on: bool
    changed_by: str | None
    changed_at: AnswerTimestamp | None
    reason: str | None
    not_possible_here: str | None


class StudioSwitchBody(_In):
    on: bool
    reason: str = Field(min_length=3, max_length=500)


class StudioLastTry(BaseModel):
    status: Literal["RUNNING", "DONE", "PARTIAL", "FAILED"]
    error_code: str | None
    started_at: AnswerTimestamp
    can_go_on: bool = Field(description="the next reading starts at the page where this one stopped")


class StudioListState(StudioListAge):
    kind: Kind
    total: int
    available: int
    last_try: StudioLastTry | None = Field(description="a failed one changes nothing in the list")


class StudioBalance(BaseModel):
    allowed: int
    used: int = Field(description="as the account said at read_at")
    read_at: AnswerTimestamp
    held: int = Field(description="reserved by open orders of ours")
    spent_since: int = Field(description="used by finished orders of ours since then")
    left: int


class StudioReading(BaseModel):
    sync_id: str
    provider_id: str
    kind: str
    source: Literal["file", "provider"]
    status: Literal["RUNNING", "DONE", "PARTIAL", "FAILED"]
    rows_read: int
    pages: int
    added: int
    updated: int
    gone: int
    complete: bool | None
    error_code: str | None
    started_by: str
    started_at: AnswerTimestamp
    finished_at: AnswerTimestamp | None


class StudioCatalogueState(BaseModel):
    switch: StudioSwitch
    lists: list[StudioListState]
    readings: list[StudioReading]
    credits: StudioBalance | None = Field(description="ElevenLabs speech credits; null: nobody has read them yet")


class StudioSync(_In):
    provider_id: Literal["heygen", "elevenlabs"] = Field(description="elevenlabs: voices, speech models and credits")
    from_start: bool = Field(default=False, description="true: not from the page where the last reading stopped")


class StudioSpeechModel(BaseModel):
    model_id: str
    name: str
    good_for: Told
    languages: list[str] = Field(description="of the languages this product uses")
    max_characters: int = Field(description="per request; longer texts become several requests")
    usable: bool
    why_not: Told | None
    account: Literal["LISTED", "NOT_LISTED", "NEEDS_ACCESS", "NOT_READ"]
    price: StudioPrice
    credits_per_character: float | None = Field(description="null: not known, at least 1 is counted")
    credits_from: Literal["documentation", "account"]


class StudioSpeechModels(BaseModel):
    items: list[StudioSpeechModel]
    read_at: AnswerTimestamp | None = Field(description="when the account's own list was read; null: documentation only")
    automatic: str


class StudioLibraryVoice(BaseModel):
    voice_id: str
    name: str
    gender: str | None
    language: str | None
    accent: str | None
    category: str | None
    use_case: str | None
    descriptive: str | None
    age: str | None
    description: str | None
    locale: str | None
    rate: float | None = Field(description="factor on the credits, set by the owner of the voice")
    notice_days: int | None
    free_plan_allowed: bool | None
    in_account: bool
    selectable: Literal[False]
    can_be_added: bool
    blocked_by: list[StudioNote]
    has_preview: bool
    read_at: AnswerTimestamp


class StudioLibraryVoices(BaseModel):
    items: list[StudioLibraryVoice]
    page: int
    limit: int
    total: int | None
    more: bool
    source: Literal["provider", "stored"] = Field(description="stored: seen earlier; the provider was not asked or did not answer")
    problem: StudioNote | None


class StudioLibraryAdd(_In):
    name: str = Field(min_length=1, max_length=100, description="how the voice is called in the account")
    confirm: str = Field(max_length=100, description="exactly: ADD THIS VOICE TO THE ACCOUNT")


class StudioLibraryAdded(BaseModel):
    voice_id: str
    in_voice_list: bool


class StudioEngine(BaseModel):
    key: str
    part: str
    label: Told
    provider_id: str
    setting: str | None = Field(description="the preference that chooses it")
    languages: list[str] | None
    clip_seconds: list[int] | None
    price: StudioPrice
    needed_for_real: list[StudioNote]
    note: Told


class StudioEngines(BaseModel):
    items: list[StudioEngine]


def to_override(d: dict[str, str]) -> pp.PipelineOverride:
    try:
        return pp.PipelineOverride.model_validate({**{k: v for k, v in d.items() if not k.startswith("voice_")}, "voices": {
            k[6:]: v for k, v in d.items() if k.startswith("voice_")}})
    except ValueError:
        raise ClientError(422, "SELECTION_INVALID", "a setting has a value that does not exist") from None


SETTING = {"script": "script", "artwork": "pictures", "narration": "narration", "presenter": "presenter_engine", "b_roll": "broll", "motion": "motion"}
SECOND = "The second engine, for when the usual one is away. It needs the Pro plan of ElevenLabs or a higher one, a confirmed price and a route."
ENGINE_NOTE = {
    "openai_text": "Writes the script from approved knowledge.",
    "own_script": "The second writer, for when OpenAI is away: whole approved sentences of the brand, put together by fixed rules. Plainer, and free.",
    "openai_image": "Makes the pictures.",
    "elevenlabs_image": SECOND, "elevenlabs_clip": SECOND,
    "elevenlabs": "Commercial use needs a paid ElevenLabs plan (read from the account) and a recorded right to the voice.",
    "heygen": "HeyGen's own speech. It uses a voice that the avatar's recorded right names.",
    "avatar_6": "The premium presenter. Not every avatar supports it.", "avatar_3": "The cheaper presenter. Fewer avatars support it.",
    "video_1": "Moving background scenes without people speaking.", "picture": "Our own animated pictures. No provider request.",
    "hyperframes": "Motion graphics rendered by HeyGen.", "own": "Our own motion and chart engine. No provider request."}


def engines_view(rates: Any, facts: Any) -> list[dict[str, Any]]:
    """Every engine the product can use, with what is known about price and account; it activates nothing."""
    from brain_nexus.media import provider_routing as pr
    from brain_nexus.media.studio_library import needs

    out = []
    for e in pr.ENGINES:
        key = "heygen_speech" if (e.role, e.key) == ("narration", "heygen") else e.key
        m = {"status": "NO_REQUEST", "unit": None, "expected_per_unit": 0, "highest_per_unit": 0,
             "source": "made here"} if e.provider_id == "local" else se.price(
                 key, e.provider_id, se.MODEL.get(key, "speech"), rates)
        missing = [needs({"ACCOUNT_NOT_READ": "PLAN_NOT_READ", "PLAN_NOT_KNOWN": "PLAN_NOT_READ",
                          "ACCOUNT_READ_TOO_OLD": "PLAN_READ_TOO_OLD"}.get(c, "PAID_PLAN_REQUIRED"))
                   for c, _p, _m in pa.problems(facts, (e.provider_id,))]
        out.append({"key": e.key, "part": e.role, "label": e.label, "provider_id": e.provider_id, "setting": SETTING[e.role],
                    "languages": list(e.languages) if e.languages else None,
                    "clip_seconds": list(e.seconds) if e.seconds != (1, 300) else None, "price": m,
                    "needed_for_real": missing, "note": ENGINE_NOTE[e.key]})
    return out


def models_view(rows: dict[str, dict[str, Any]], rates: Any) -> dict[str, Any]:
    return {"items": [{"model_id": m.model_id, "name": m.name, "good_for": m.good_for, "languages": sorted(m.languages),
                       "max_characters": m.max_characters, "usable": m.usable is None, "why_not": m.usable, "account": m.account,
                       "price": se.price("elevenlabs", "elevenlabs", m.model_id, rates),
                       "credits_per_character": m.credits_per_character, "credits_from": m.factor_from}
                      for m in sm.catalogue(rows).values()],
            "read_at": max((r["read_at"] for r in rows.values()), default=None),
            "automatic": "By language, length, quality, price and credits: short premium pieces get the most expressive model, "
                         "long ones the most even voice, economy the cheapest. Speed does not count for a finished file."}


def _file(x: Preview, range_: str | None) -> Response:
    data, mime = x.data, x.mime
    head = {"Accept-Ranges": "bytes", "Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox", "Content-Disposition": "inline",
            "X-Preview-Source": "stored" if x.stored_at else "provider",
            **({"X-Preview-Stored-At": format_utc(x.stored_at)} if x.stored_at else {})}
    got = parse_range(range_, len(data))
    if got == UNSATISFIABLE:
        return Response(status_code=416, headers={**head, "Content-Range": f"bytes */{len(data)}"})
    if got is None:
        return Response(data, media_type=mime, headers=head)
    a, b = got
    return Response(data[a:b + 1], status_code=206, media_type=mime,
                    headers={**head, "Content-Range": f"bytes {a}-{b}/{len(data)}"})


def build_studio_router(svc: Any, *, reader: Reader | None = None) -> APIRouter:
    """``reader``: replaced in tests (another environment and transport)."""
    r = APIRouter(prefix="/sandbox/v1/studio", tags=["studio"], responses=STANDARD_ERRORS)
    lib, prefs, studio = Library(svc.db, svc.settings), Preferences(svc.db, svc.settings), Studio(svc.db, svc.settings)
    say = Pronunciations(svc.db, svc.settings)
    read = reader or Reader(svc.db, svc.settings)

    def who(authorization: str | None) -> Any:
        return svc.principal(authorization, client_ok=True)

    def ours(authorization: str | None) -> Any:
        return platform_only(who(authorization), fc.WHY, also="team")

    def call(fn: Any, *a: Any, **kw: Any) -> Any:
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
                raise SandboxError(409, "ALREADY_EXISTS", "an entry like this exists already") from None
            if state in ("23514", "23503"):
                raise SandboxError(409, "CONSTRAINT_VIOLATION", "the database refused this combination") from None
            raise

    # -- libraries --
    @r.get("/people", response_model=StudioPeople)
    def people(kind: Kind, tenant_id: str | None = T, brand_id: str | None = B,
               q: str | None = Query(default=None, max_length=100, description="words in name, tags, description or id"),
               only: str | None = Query(default=None, max_length=40, description="selectable, favourites, recent or a collection id"),
               sort: Literal["name", "newest", "group"] = "name", limit: int = Query(default=48, ge=1, le=100),
               offset: int = Query(default=0, ge=0, le=100_000), include_gone: bool = False,
               provider: Provider | None = None, gender: str | None = Query(default=None, max_length=40),
               orientation: str | None = Query(default=None, max_length=40), type: str | None = Query(default=None, max_length=64),
               group: str | None = Query(default=None, max_length=128),
               engine: Literal["avatar_6", "avatar_3"] | None = None, style: str | None = Query(default=None, max_length=64),
               clothing: str | None = Query(default=None, max_length=64),
               background: str | None = Query(default=None, max_length=64), language: str | None = Query(default=None, max_length=8),
               accent: str | None = Query(default=None, max_length=64), tag: str | None = Query(default=None, max_length=64),
               authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """One page of avatars or voices. A client also sees what is not open to it, with the reason."""
        return call(lib.browse, who(authorization), kind, tenant_id=tenant_id, brand_id=brand_id, q=q, only=only, sort=sort,
                    limit=limit, offset=offset, include_gone=include_gone, provider=provider, gender=gender,
                    orientation=orientation, type=type, group=group, engine=engine, style=style, clothing=clothing,
                    background=background, language=language, accent=accent, tag=tag)

    @r.get("/people/filters", response_model=StudioFilters)
    def filters(kind: Kind, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(lib.filters, who(authorization), kind)

    @r.get("/people/{provider_id}/{kind}/{person_id}", response_model=StudioPerson)
    def person(provider_id: Provider, kind: Kind, person_id: str, tenant_id: str | None = T, brand_id: str | None = B,
               language: str | None = Query(default=None, max_length=8),
               authorization: str | None = Header(default=None)) -> dict[str, Any]:
        from brain_nexus.media.studio_library import person_view, standing

        p = who(authorization)

        def one() -> dict[str, Any]:
            t, b = lib.scope(p, tenant_id, brand_id)
            x = lib.person(p, t, b, kind, provider_id, person_id)
            return person_view(standing(svc.db, p, t, b), x, language=language)
        return call(one)

    @r.get("/people/{provider_id}/{kind}/{person_id}/preview/{part}", response_class=Response,
           responses={200: {"content": {"image/*": {}, "video/mp4": {}, "audio/mpeg": {}}}})
    def preview(provider_id: Provider, kind: Kind, person_id: str, part: Literal["image", "video", "audio"],
                tenant_id: str | None = T, range_: str | None = Header(default=None, alias="Range"),
                authorization: str | None = Header(default=None)) -> Response:
        """The preview file itself, read by the backend from the provider's own file host. Byte ranges are supported.
        ``X-Preview-Source``: ``stored`` (kept earlier, with ``X-Preview-Stored-At``) or ``provider``."""
        p = who(authorization)

        def load() -> Preview:
            t, b = lib.scope(p, tenant_id, None)
            return read.preview(lib.person(p, t, b, kind, provider_id, person_id), part, actor=p.actor_id)
        return _file(call(load), range_)

    @r.put("/favourites", response_model=StudioFavourite)
    def favourite(body: StudioFavourite, tenant_id: str | None = T, authorization: str | None = Header(default=None)
                  ) -> dict[str, Any]:
        return call(lib.favourite, who(authorization), tenant_id=tenant_id, kind=body.kind, provider_id=body.provider_id,
                    person_id=body.person_id, on=body.favourite)

    @r.get("/recent", response_model=StudioRecent)
    def recent(kind: Kind, tenant_id: str | None = T, brand_id: str | None = B, authorization: str | None = Header(default=None)
               ) -> dict[str, Any]:
        """From the records of real work: ordered presenter clips and the choices stored with runs."""
        p = who(authorization)
        t, b = call(lib.scope, p, tenant_id, brand_id)
        return {"kind": kind, "items": call(lib.recent, p, t, b, kind)}

    # -- collections --
    @r.get("/collections", response_model=StudioCollections)
    def collections(tenant_id: str | None = T, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return {"items": call(lib.collections, who(authorization), tenant_id=tenant_id)}

    @r.post("/collections", response_model=StudioCollection, status_code=201)
    def create_collection(body: StudioCollectionCreate, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(lib.save_collection, svc.principal(authorization), None, **body.model_dump())

    @r.patch("/collections/{collection_id}", response_model=StudioCollection)
    def change_collection(collection_id: str, body: StudioCollectionUpdate, authorization: str | None = Header(default=None)
                          ) -> dict[str, Any]:
        return call(lib.save_collection, svc.principal(authorization), collection_id, **body.model_dump())

    # -- rights --
    @r.get("/rights", response_model=StudioRights)
    def rights(tenant_id: str | None = T, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return {"items": call(lib.rights, who(authorization), tenant_id=tenant_id)}

    @r.post("/rights", response_model=StudioRight, status_code=201)
    def request_right(body: StudioRightCreate, tenant_id: str | None = T, authorization: str | None = Header(default=None)
                      ) -> dict[str, Any]:
        """Record a documented right (own avatar or voice, or the licence of a provider's). It counts once approved."""
        return call(lib.request_right, svc.principal(authorization), tenant_id=tenant_id, body=body.model_dump())

    @r.post("/rights/{right_id}/decision", response_model=StudioRight)
    def decide_right(right_id: str, body: StudioRightDecision, tenant_id: str | None = T,
                     authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(lib.decide_right, svc.principal(authorization), right_id, tenant_id=tenant_id, decision=body.decision,
                    note=body.note)

    # -- preferences --
    @r.get("/preferences", response_model=StudioPreferences)
    def preferences(tenant_id: str | None = T, brand_id: str | None = B, account_id: str | None = Query(default=None, max_length=128),
                    automation_id: str | None = Query(default=None, max_length=128),
                    authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Every setting with its value and the level it comes from. A platform administrator without ``tenant_id``: the
        platform level."""
        return call(prefs.get, who(authorization), tenant_id=tenant_id, brand_id=brand_id, account_id=account_id,
                    automation_id=automation_id)

    @r.put("/preferences", response_model=StudioPreferences)
    def change_preferences(body: StudioPreferencesUpdate, tenant_id: str | None = T, brand_id: str | None = B,
                           account_id: str | None = Query(default=None, max_length=128),
                           automation_id: str | None = Query(default=None, max_length=128),
                           authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(prefs.put, svc.principal(authorization), changes=body.changes.model_dump(exclude_unset=True),
                    expected_version=body.expected_version, reason=body.reason, client_may=body.client_may, tenant_id=tenant_id,
                    brand_id=brand_id, account_id=account_id, automation_id=automation_id)

    # -- how the voices of a brand say its names and abbreviations --
    @r.get("/pronunciations", response_model=StudioPronunciations)
    def pronunciations(tenant_id: str | None = T, brand_id: str | None = B, authorization: str | None = Header(default=None)
                       ) -> dict[str, Any]:
        return call(say.list, who(authorization), tenant_id=tenant_id, brand_id=brand_id)

    @r.post("/pronunciations", response_model=StudioPronunciations, status_code=201)
    def set_pronunciation(body: StudioPronunciationSet, tenant_id: str | None = T, brand_id: str | None = B,
                          authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """A new entry; one for the same word and language is ended. Script, captions and approval keep the written word."""
        return call(say.add, svc.principal(authorization), tenant_id=tenant_id, brand_id=brand_id, **body.model_dump())

    @r.post("/pronunciations/{pronunciation_id}/end", response_model=StudioPronunciations)
    def end_pronunciation(pronunciation_id: str, tenant_id: str | None = T, brand_id: str | None = B,
                          authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(say.end, svc.principal(authorization), pronunciation_id, tenant_id=tenant_id, brand_id=brand_id)

    @r.get("/engines", response_model=StudioEngines)
    def engines(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Every engine with its price and account: for the platform, never for somebody signed in for a client."""
        p = ours(authorization)
        rates = se.verified_rates(svc.db, svc.settings, p.scope.tenant_id, p.scope.brand_id or "")
        return {"items": engines_view(rates, pa.load())}

    @r.get("/speech-models", response_model=StudioSpeechModels)
    def speech_models(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Every ElevenLabs speech model with limits, price, credits and why it can or cannot be used. Not for a client: what is
        open to one is in the options of ``/preferences``."""
        p = ours(authorization)
        with svc.db.scoped(p.scope.tenant_id) as conn:
            rows = sm.stored(conn)
        return models_view(rows, se.verified_rates(svc.db, svc.settings, p.scope.tenant_id, p.scope.brand_id or ""))

    # -- choice --
    @r.post("/recommend", response_model=StudioProposal)
    def recommend(body: StudioAsk, tenant_id: str | None = T, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Who would present and speak, with candidates and reasons. Stores nothing."""
        p = who(authorization)
        plan = call(lambda: studio.propose(p, tenant_id=tenant_id, brand_id=body.brand_id, ask=body.ask(), request=body.wish()))
        return fc.proposal(plan) if fc.outside(p) else plan

    @r.post("/selections", response_model=StudioSelection, status_code=201)
    def select(body: StudioAsk, tenant_id: str | None = T, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Store a choice before a run is started; the run names it (``studio_selection_id``)."""
        p = svc.principal(authorization)

        def go() -> dict[str, Any]:
            from brain_nexus.media.studio_choice import WRITERS

            if not p.human or not p.roles & WRITERS:
                raise ClientError(403, "FORBIDDEN", "a person who may edit this brand's content stores a choice")
            return studio.store(p, studio.propose(p, tenant_id=tenant_id, brand_id=body.brand_id, ask=body.ask(),
                                                  request=body.wish()))
        kept = call(go)
        return fc.selection(kept) if fc.outside(p) else kept

    @r.get("/selections", response_model=StudioSelections)
    def selections(tenant_id: str | None = T, brand_id: str | None = B,
                   execution_id: str | None = Query(default=None, max_length=128), limit: int = Query(default=50, ge=1, le=200),
                   offset: int = Query(default=0, ge=0, le=100_000), authorization: str | None = Header(default=None)
                   ) -> dict[str, Any]:
        p = who(authorization)
        found = call(studio.history, p, tenant_id=tenant_id, brand_id=brand_id, execution_id=execution_id, limit=limit, offset=offset)
        return {**found, "items": [fc.selection(x) for x in found["items"]]} if fc.outside(p) else found

    @r.post("/selections/{selection_id}/override", response_model=StudioSelection, status_code=201)
    def override(selection_id: str, body: StudioOverride, tenant_id: str | None = T, brand_id: str | None = B,
                 authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Replace presenter, voice or engine until something was ordered for the run. The first choice stays on record."""
        p = svc.principal(authorization)
        kept = call(studio.override, p, selection_id, tenant_id=tenant_id, brand_id=brand_id, **body.model_dump())
        return fc.selection(kept) if fc.outside(p) else kept

    @r.post("/estimate", response_model=StudioEstimate)
    def estimate(body: StudioEstimateBody, tenant_id: str | None = T, authorization: str | None = Header(default=None)
                 ) -> dict[str, Any]:
        """Expected and highest cost of the piece, before anything is ordered. Somebody signed in for a client reads the steps without
        amounts, and the whole amount when they may approve the client's spending."""
        p = who(authorization)

        def go() -> dict[str, Any]:
            ask = Ask(**body.model_dump(exclude={"brand_id", "preferences", "characters", "pictures", "b_roll", "motion"}))
            plan = studio.propose(p, tenant_id=tenant_id, brand_id=body.brand_id, ask=ask, request=body.wish())
            sel, _why = pp.resolve_safe(body.brand_id, body.automation_id, tenant_id=plan["tenant_id"], db=svc.db,
                                        account_id=body.account_id, language=body.language, request=body.wish(),
                                        content_type=body.content_format or None, seconds=body.seconds)
            sel = narrated(sel, plan["narration"]).model_copy(update={"speech_model": plan["speech_model"]})
            out = se.estimate(sel, ask, rates=se.verified_rates(svc.db, svc.settings, plan["tenant_id"], body.brand_id),
                              characters=body.characters, pictures=body.pictures, b_roll=body.b_roll, motion=body.motion,
                              avatar_engines=(plan["avatar"] or {}).get("engines"))
            out |= {"needed_for_real": plan["needed_for_real"]}
            return fc.estimate(p, out) if fc.outside(p) else {**out, "credits": credits(p, plan, out)}

        def credits(p: Any, plan: dict[str, Any], out: dict[str, Any]) -> dict[str, Any] | None:
            line = next((x for x in out["lines"] if x["part"] == "narration" and x["provider_id"] == "elevenlabs"), None)
            if line is None:
                return None
            voice = plan["voice"] or {}
            with svc.db.scoped(plan["tenant_id"], plan["brand_id"]) as conn:
                have = sc.balance(conn, pa.load())
                rate = sc.voice_rate(conn, voice["person_id"]) if voice.get("provider_id") == "elevenlabs" else None
                model = sm.catalogue(sm.stored(conn)).get(plan["speech_model"] or sm.DEFAULT)
            return se.credits_of(model, line["units"], voice_rate=rate, left=have.left if have else None,
                                 show_left=is_platform_admin(p))
        return call(go)

    # -- the lists (platform administrator) --
    @r.get("/catalogue", response_model=StudioCatalogueState)
    def catalogue(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        call(require_platform_admin, svc.principal(authorization))
        return call(read.status)

    @r.post("/catalogue/import", response_model=StudioCatalogueState)
    def import_lists(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Take over the lists a person already read (no request). The first time it also stores the first platform
        preferences, which stay editable."""
        p = svc.principal(authorization)
        out = call(read.import_files, p)
        call(prefs.first_start, p)
        return out

    @r.put("/catalogue/switch", response_model=StudioSwitch)
    def switch(body: StudioSwitchBody, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Allow or stop reading the providers' free lists and previews from this installation."""
        return call(read.set_switch, svc.principal(authorization), body.on, body.reason)

    @r.post("/catalogue/sync", response_model=StudioCatalogueState, status_code=202)
    def sync(body: StudioSync, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Read a provider's whole list in the background. A reading that fails or stops changes nothing about the entries it
        did not see and goes on later from its page."""
        return call(read.sync, svc.principal(authorization), body.provider_id, from_start=body.from_start)

    @r.post("/catalogue/credits", response_model=StudioCatalogueState)
    def read_credits(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Read the credits of the ElevenLabs account now: one free question, asked by a named platform administrator."""
        return call(read.read_credits, svc.principal(authorization))

    # -- the public Voice Library (platform administrator) --
    @r.get("/library-voices", response_model=StudioLibraryVoices)
    def library_voices(q: str | None = Query(default=None, max_length=100), page: int = Query(default=0, ge=0, le=1000),
                       limit: int = Query(default=30, ge=1, le=100),
                       category: Literal["professional", "famous", "high_quality"] | None = None,
                       gender: str | None = Query(default=None, max_length=40, pattern=r"^[A-Za-z_ -]*$"),
                       age: str | None = Query(default=None, max_length=40, pattern=r"^[A-Za-z_ -]*$"),
                       accent: str | None = Query(default=None, max_length=64), language: Literal["en", "hi"] | None = None,
                       use_case: str | None = Query(default=None, max_length=64),
                       min_notice_days: int | None = Query(default=None, ge=0, le=3650),
                       sort: Literal["trending", "created_date", "usage_character_count_1y", "cloned_by_count"] = "trending",
                       authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Voices anybody can add to an ElevenLabs account. None can be chosen here: it must be in the account first."""
        return call(read.library_voices, who(authorization), page=page, limit=limit, search=q or None, category=category,
                    gender=gender or None, age=age or None, accent=accent or None, language=language, use_cases=use_case or None,
                    min_notice_period_days=min_notice_days, sort=sort)

    @r.get("/library-voices/{voice_id}/preview", response_class=Response, responses={200: {"content": {"audio/mpeg": {}}}})
    def library_preview(voice_id: str, range_: str | None = Header(default=None, alias="Range"),
                        authorization: str | None = Header(default=None)) -> Response:
        return _file(call(read.library_preview, who(authorization), voice_id), range_)

    @r.post("/library-voices/{voice_id}/add", response_model=StudioLibraryAdded, status_code=201)
    def add_library_voice(voice_id: str, body: StudioLibraryAdd, authorization: str | None = Header(default=None)
                          ) -> dict[str, Any]:
        """Changes the ElevenLabs account: takes one of its voice places. A person confirms it in words; nothing is billed."""
        return call(read.add_library_voice, svc.principal(authorization), voice_id, name=body.name, confirm=body.confirm)

    return r


__all__ = ["build_studio_router"]
