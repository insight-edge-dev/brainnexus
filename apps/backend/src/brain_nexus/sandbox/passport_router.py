"""``/sandbox/v1/content/...`` and ``/sandbox/v1/quality/...`` (Mission 45, T08 and T12): the passport of a piece, related content,
corrections after a publication, native versions, and the ratings of people with their rubric and limits.

Reading follows ``ContentCenter``; every change needs a person of the client's own team (``core.piece_store``). Every POST needs an
``Idempotency-Key``. Nothing here publishes, sends or asks a provider.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from brain_nexus.core.authz import Principal
from brain_nexus.core.broadcasts import Broadcasts
from brain_nexus.core.clients import ClientError
from brain_nexus.core.content_feedback import ContentFeedback
from brain_nexus.core.corrections import Corrections
from brain_nexus.core.derived_versions import DerivedVersions
from brain_nexus.core.native_versions import NativeVersions
from brain_nexus.core.own_posts import OwnPosts
from brain_nexus.core.passport_store import Passports
from brain_nexus.core.quality_calibration import Calibration
from brain_nexus.core.related_content import RelatedContent
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.service import SandboxError

CID = r"^(pr|ar|nv)-[0-9a-f-]{36}$"
SHA = r"^[0-9a-f]{64}$"
SLUG = r"^[a-z][a-z0-9_]{1,39}$"


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---- passport --------------------------------------------------------------------------------------------------------------
class PassportComponent(_Out):
    key: str
    label: str
    sha256: str
    present: bool
    summary: str
    detail: dict[str, Any]


class PassportCheck(_Out):
    key: str
    label: str
    state: Literal["pass", "open", "fail"]
    reasons: list[str]


class PassportApproval(_Out):
    approval_id: str
    decision: str
    for_publication: bool
    passport_version: int | None = Field(description="the version the approval is about; empty: approved before passports existed, or open")
    state: Literal["open", "rejected", "changed", "covers", "older"]
    confirmed: list[str]
    stopped_by: str | None
    voided_because: str | None


class PassportVersion(_Out):
    version: int
    passport_sha256: str
    changed: list[str]
    recorded_by: str
    created_at: str


class PassportPublication(_Out):
    job_id: str
    platform: str
    state: str
    practice: bool
    platform_ref: str | None
    has_receipt: bool
    exact: bool  # the job carried exactly the approved version of this piece
    at: str


class PassportView(_Out):
    content_id: str
    finished: bool
    passport_sha256: str | None
    recorded_version: int | None
    is_recorded: bool
    changed: list[str]
    components: list[PassportComponent]
    checks: list[PassportCheck]
    offers: list[str]
    approval: PassportApproval | None
    history: list[PassportVersion]
    publications: list[PassportPublication]
    can_record: bool
    why_not: str | None


class PassportRecordIn(_In):
    passport_sha256: str = Field(pattern=SHA, description="the passport that was shown")


# ---- related content -----------------------------------------------------------------------------------------------------------
RelationKind = Literal["long_version", "article", "post", "next_part", "background"]


class RelatedPiece(_Out):
    content_id: str
    title: str
    format_label: str
    public: bool
    link: str | None


class Relation(_Out):
    relation_id: str
    direction: Literal["to", "from"]
    kind: RelationKind
    kind_label: str
    state: Literal["proposed", "accepted"]
    source: Literal["planner", "person"]
    reason: str
    piece: RelatedPiece
    decided_by: str | None


class RelatedLink(_Out):
    to: str | None
    link: str | None
    label: str


class RelatedChoice(_Out):
    content_id: str
    title: str
    format_label: str


class RelatedView(_Out):
    content_id: str
    link: RelatedLink
    relations: list[Relation]
    choices: list[RelatedChoice]
    can_change: bool
    why_not: str | None


class RelationIn(_In):
    to_content: str = Field(pattern=CID)
    kind: RelationKind
    reason: str = Field(min_length=3, max_length=500)


class RelationDecisionIn(_In):
    accept: bool


# ---- corrections ------------------------------------------------------------------------------------------------------------------
CorrectionKind = Literal["wrong_fact", "outdated", "rights", "wrong_media", "link", "disclosure", "policy", "other"]


class CorrectionItem(_Out):
    item_id: str
    kind: Literal["published", "job", "schedule", "approval", "version", "native", "related"]
    ref: str
    label: str
    platform: str | None
    link: str | None
    todo: str
    todo_label: str
    state: Literal["open", "stopped", "done", "not_needed"]
    done_by: str | None
    done_at: str | None
    note: str | None
    observed_at: str | None
    evidence: str | None


class CorrectionWaiting(_Out):
    approval_id: str
    title: str
    content_id: str | None
    native: bool
    state: Literal["waiting", "approved_again", "refused"]


class CorrectionTimes(_Out):
    """How long it took from the record of the mistake. Everything not sent yet stops in the same step, so that takes no time of its own."""
    public_places: int
    seen_changed: int
    minutes_public_after: int | None = Field(description="until a person saw the last public place gone or changed; null: not yet, or nothing was public")
    minutes_until_closed: int | None


class CorrectionOut(_Out):
    correction_id: str
    brand_id: str
    property_id: str | None
    content_id: str
    content_version: int
    kind: CorrectionKind
    kind_label: str
    remedy: Literal["correct", "withdraw"]
    what_is_wrong: str
    what_is_right: str | None
    state: Literal["open", "closed"]
    opened_by: str
    opened_at: str
    closed_by: str | None
    closed_note: str | None
    closed_at: str | None
    items: list[CorrectionItem]
    open_items: int
    waiting: list[CorrectionWaiting] = Field(description="was approved and not sent when the mistake was found: each needs a new approval, also after the correction is closed")
    times: CorrectionTimes
    can_act: bool
    why_not: str | None
    close_blocked: str | None


class KeyLabel(_Out):
    key: str
    label: str


class CorrectionList(_Out):
    items: list[CorrectionOut]
    kinds: list[KeyLabel]
    can_open: bool
    why_not: str | None


class CorrectionIn(_In):
    kind: CorrectionKind
    remedy: Literal["correct", "withdraw"]
    what_is_wrong: str = Field(min_length=5, max_length=2000)
    what_is_right: str | None = Field(default=None, max_length=2000)


class CorrectionItemIn(_In):
    note: str = Field(min_length=5, max_length=1000)
    needed: bool = True
    observed_at: datetime | None = None
    evidence: str | None = Field(default=None, max_length=500)


class CorrectionCloseIn(_In):
    note: str = Field(min_length=5, max_length=1000)


# ---- native versions -----------------------------------------------------------------------------------------------------------------
class NativeBody(_Out):
    title: str | None
    description: str | None
    text: str | None
    tags: list[str]
    poll_question: str | None
    poll_options: list[str]


class NativeApproval(_Out):
    approval_id: str
    decision: str
    approver_id: str | None
    for_publication: bool
    asset_hash: str
    content_version: int
    requested_by: str
    why_not: Literal["ROLE", "OTHER_PROPERTY", "OWN_WORK", "TAKEN_OVER", "SIGNED", "CLOSED"] | None = Field(
        description="why the person who asks cannot decide, by the rules of the decision itself; empty: they may")
    why_not_publish: Literal["ROLE", "OTHER_PROPERTY", "OWN_WORK", "TAKEN_OVER", "SIGNED", "CLOSED", "NO_ACCOUNT"] | None = Field(
        description="the same for an approval for publication, which also needs a person signed in with an account of their own")


class NativeVersion(_Out):
    native_id: str
    revision: int
    platform: str
    format: str
    label: str
    body: NativeBody
    fields: list[str]
    files: dict[str, list[str]]
    language: str | None = Field(description="empty: the language of the piece")
    link: str | None
    note: str | None
    withdrawn: bool
    created_by: str
    created_at: str
    settings_from: str
    checks: list[PassportCheck]
    passport_sha256: str
    changed_after_approval: bool
    approval: NativeApproval | None


class NativeLimit(_Out):
    field: str
    value: int | None
    unit: str


class NativeFormat(_Out):
    platform: str
    format: str
    label: str
    available: bool
    reason: str | None
    note: str | None
    settings: dict[str, Any]
    settings_from: str
    limits: list[NativeLimit]


class PlatformOff(_Out):
    platform: str
    label: str


class NativeView(_Out):
    content_id: str
    versions: list[NativeVersion]
    formats: list[NativeFormat]
    property_id: str | None
    off: list[PlatformOff]
    can_change: bool
    why_not: str | None


class NativeMakeIn(_In):
    platform: str = Field(pattern=SLUG)
    format: str = Field(pattern=SLUG)
    language: str | None = Field(default=None, pattern=r"^[a-z]{2,3}$")


class NativeBodyIn(_In):
    title: str | None = Field(default=None, max_length=300)
    description: str | None = Field(default=None, max_length=10_000)
    text: str | None = Field(default=None, max_length=10_000)
    tags: list[str] | None = Field(default=None, max_length=30)
    poll_question: str | None = Field(default=None, max_length=500)
    poll_options: list[str] | None = Field(default=None, max_length=12)


class NativeEditIn(_In):
    revision: int = Field(ge=1)
    body: NativeBodyIn


class NativeRevisionIn(_In):
    revision: int = Field(ge=1)


class NativeWithdrawIn(NativeRevisionIn):
    note: str = Field(min_length=5, max_length=500)


class NativeSettingsIn(NativeMakeIn):
    settings: dict[str, Any]
    whole_brand: bool = False
    note: str | None = Field(default=None, max_length=500)


# ---- posts of their own -------------------------------------------------------------------------------------------------------------
class OverviewEntry(_Out):
    content_id: str
    title: str
    line: str
    link: str
    kind: Literal["week", "resource"]
    by_person: bool


class UsefulPage(_Out):
    url: str
    purpose: str


class OfferedPage(UsefulPage):
    languages: list[str] | None = Field(description="empty: for texts in every language")


class DayNews(_Out):
    run_id: str
    signal_id: str
    topic: str
    claim: str
    seen_by: list[str]
    observed_at: str
    expires_at: str
    day: str


class OfferedNews(DayNews):
    language: str
    why_not: str | None
    personal: bool = Field(description="it names a mail address, a phone or a card number; the statement is left empty")


class OwnPost(NativeVersion):
    content_id: str
    week: str | None = Field(description="the Monday of an overview; empty: a question to the audience or the update of a day")
    day: str | None = Field(description="the day of an update that joins approved news")
    news: list[DayNews]
    intro: str | None
    closing: str | None
    entries: list[OverviewEntry]
    pages: list[UsefulPage]
    purpose: str | None = Field(description="what the team wants to learn; never published")
    poll_multiple: bool
    poll_ends_on: str | None
    not_yours: str | None = Field(default=None, description="why somebody limited to a property may not change it")


class PublicPiece(_Out):
    content_id: str
    title: str
    line: str
    link: str
    platform: str
    language: str
    day: str
    blocked: str | None


class PollRules(_Out):
    question: int
    answer: int
    least: int
    most: int


class PollPlace(_Out):
    platform: str
    label: str
    available: bool
    reason: str | None
    several: bool = Field(description="people may choose several answers there")
    rules: PollRules | None


class OwnPostsView(_Out):
    brand_id: str
    posts: list[OwnPost]
    pieces: list[PublicPiece] = Field(description="pieces everybody can open now, newest first")
    pages: list[OfferedPage] = Field(description="approved pages of the brand an overview may lead to")
    most_pages: int
    news: list[OfferedNews] = Field(description="approved news of today and yesterday that an update of the day can tell")
    today: str = Field(description="today in the time zone of the brand's WhatsApp channel")
    languages: list[KeyLabel]
    poll_places: list[PollPlace]
    can_change: bool
    why_not: str | None
    brand_only: str | None = Field(default=None, description="why somebody limited to a property makes no question and no news of a day")


class OverviewPick(_In):
    content_id: str = Field(pattern=CID)
    line: str | None = Field(default=None, max_length=400, description="empty: the main sentence of the piece")


class OverviewParts(_In):
    brand_id: str = Field(min_length=1, max_length=128)
    picks: list[OverviewPick] = Field(min_length=1, max_length=10)
    intro: str | None = Field(default=None, max_length=600)
    closing: str | None = Field(default=None, max_length=600)
    pages: list[str] = Field(default_factory=list, max_length=10)


class OverviewIn(OverviewParts):
    week: date = Field(strict=False)


class OverviewChangeIn(OverviewParts):
    revision: int = Field(ge=1)


class NewsPick(_In):
    run_id: UUID = Field(strict=False)
    signal_id: str = Field(min_length=1, max_length=80)


class DigestParts(_In):
    brand_id: str = Field(min_length=1, max_length=128)
    picks: list[NewsPick] = Field(default_factory=list, max_length=20, description="empty: all approved news of the day")
    intro: str | None = Field(default=None, max_length=600)
    closing: str | None = Field(default=None, max_length=600)
    pages: list[str] = Field(default_factory=list, max_length=10)


class DigestIn(DigestParts):
    day: date = Field(strict=False)


class DigestChangeIn(DigestParts):
    revision: int = Field(ge=1)


class PollParts(_In):
    brand_id: str = Field(min_length=1, max_length=128)
    question: str = Field(min_length=1, max_length=500)
    answers: list[str] = Field(min_length=1, max_length=20)
    multiple: bool = False
    ends_on: date | None = Field(default=None, strict=False)
    purpose: str = Field(min_length=5, max_length=500)
    language: Literal["en", "hi"] = "en"


class PollIn(PollParts):
    platform: Literal["whatsapp", "youtube"] = "whatsapp"


class PollChangeIn(PollParts):
    revision: int = Field(ge=1)


class OwnPostRevisionIn(_In):
    brand_id: str = Field(min_length=1, max_length=128)
    revision: int = Field(ge=1)


class OwnPostWithdrawIn(OwnPostRevisionIn):
    note: str = Field(min_length=5, max_length=500)


# ---- the preparation of a live broadcast ------------------------------------------------------------------------------------------------
class BroadcastPart(_In):
    title: str = Field(min_length=2, max_length=120)
    minutes: int = Field(ge=1, le=240)
    speaker: str = Field(min_length=2, max_length=120)
    card: str = Field(min_length=1, max_length=800, description="what the speaker reads or keeps to")
    source: str | None = Field(default=None, max_length=300, description="where the figures of this part come from")


class BroadcastParts(_In):
    brand_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=3, max_length=120)
    purpose: str = Field(min_length=5, max_length=500)
    starts_at: AwareDatetime = Field(strict=False)
    place: str = Field(min_length=2, max_length=200)
    language: Literal["en", "hi"] = "en"
    moderator: str = Field(min_length=2, max_length=120)
    rules: str = Field(min_length=10, max_length=1000, description="what the moderator answers, removes and passes on")
    notice: str | None = Field(default=None, max_length=500, description="said at the beginning")
    replacement: str | None = Field(default=None, pattern=CID, description="an approved video that is shown when the broadcast fails")
    segments: list[BroadcastPart] = Field(min_length=1, max_length=20)


class BroadcastIn(BroadcastParts):
    pass


class BroadcastChangeIn(BroadcastParts):
    revision: int = Field(ge=1)


class BroadcastCheckIn(OwnPostRevisionIn):
    key: str = Field(min_length=1, max_length=40)
    done: bool
    note: str | None = Field(default=None, max_length=500, description="what was looked at and what was seen; needed when it is done")


class BroadcastDecisionIn(OwnPostWithdrawIn):
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$", description="the content that was read")
    prepared: bool = Field(description="false: it is given back with a reason")


class BroadcastPartOut(_Out):
    title: str
    minutes: int
    from_minute: int
    speaker: str
    card: str
    source: str | None


class BroadcastCheck(_Out):
    key: str
    label: str
    done: bool
    by: str | None
    at: str | None
    note: str | None


class BroadcastSpare(_Out):
    content_id: str
    title: str


class Broadcast(_Out):
    plan_id: str
    revision: int
    sha256: str
    state: Literal["draft", "prepared", "withdrawn"]
    holds: bool = Field(description="it was called prepared and nothing is missing now")
    title: str
    purpose: str = Field(description="never published")
    starts_at: str
    place: str
    language: str
    moderator: str
    rules: str
    notice: str | None
    replacement: BroadcastSpare | None
    segments: list[BroadcastPartOut]
    minutes: int
    problems: list[str]
    checks: list[BroadcastCheck]
    last_step: Literal["content", "check", "prepared", "back", "withdrawn"]
    note: str | None
    changed_by: str
    changed_at: str
    can_decide: bool = Field(description="this person may say that it is prepared, or give it back")
    why_not_prepared: str | None = Field(description="why this person cannot say now that it is prepared")


class BroadcastRecording(BroadcastSpare):
    seconds: int | None
    blocked: str | None


class BroadcastsView(_Out):
    brand_id: str
    plans: list[Broadcast]
    recordings: list[BroadcastRecording] = Field(description="approved videos of the brand, newest first")
    can_change: bool
    can_check: bool
    why_not: str | None


# ---- quality --------------------------------------------------------------------------------------------------------------------------
class Criterion(_In):
    key: str = Field(pattern=SLUG)
    label: str = Field(min_length=2, max_length=80)
    question: str = Field(min_length=5, max_length=300)
    low: str = Field(max_length=200)
    high: str = Field(max_length=200)


class RubricOut(_Out):
    rubric_id: str
    content_type: str
    version: int
    criteria: list[Criterion]
    created_by: str
    created_at: str


class CalibrationType(_Out):
    content_type: str
    label: str
    platform: str
    rubric: RubricOut | None = Field(description="empty: nobody has adopted one")
    proposal: list[Criterion]


class RateFile(_Out):
    sha256: str
    mime_type: str | None


class ToRate(_Out):
    content_id: str
    content_type: str
    title: str
    text: str | None
    files: list[RateFile]
    practice: bool
    piece_sha256: str


class Agreement(_Out):
    within_one_point: float
    average_distance: float
    compared: int


class RatingResult(_Out):
    content_id: str
    content_type: str
    title: str
    practice: bool
    raters: int
    means: dict[str, float | None]
    use_it: int | None
    promise_kept: int | None
    agreement: Agreement | None = Field(description="empty: fewer than two people have rated it")
    notes: list[str]


class ExampleOut(_Out):
    example_id: str
    content_type: str
    content_id: str
    title: str
    label: Literal["good", "bad"]
    why: str
    labelled_by: str
    created_at: str


class LimitOut(_Out):
    content_type: str
    platform: str
    language: str
    min_scores: dict[str, float]
    min_raters: int
    reason: str
    set_by_name: str
    set_at: str
    version: int


class CalibrationPiece(_Out):
    content_id: str
    title: str
    content_type: str
    made_at: str | None = None


class CalibrationView(_Out):
    brand_id: str
    types: list[CalibrationType]
    to_rate: list[ToRate]
    results: list[RatingResult]
    examples: list[ExampleOut]
    limits: list[LimitOut]
    pieces: list[CalibrationPiece]
    languages: list[KeyLabel]
    can_rate: bool
    why_not_rate: str | None
    can_manage: bool
    why_not_manage: str | None


class RubricIn(_In):
    brand_id: str = Field(min_length=1, max_length=128)
    content_type: str = Field(pattern=SLUG)
    criteria: list[Criterion] = Field(min_length=2, max_length=12)


class QualityRatingIn(_In):
    brand_id: str = Field(min_length=1, max_length=128)
    content_id: str = Field(pattern=CID)
    piece_sha256: str = Field(pattern=SHA)
    scores: dict[str, int]
    promise_kept: bool
    use_it: bool
    note: str | None = Field(default=None, max_length=1000)


class ExampleIn(_In):
    brand_id: str = Field(min_length=1, max_length=128)
    content_id: str = Field(pattern=CID)
    label: Literal["good", "bad"]
    why: str = Field(min_length=5, max_length=1000)


class LimitIn(_In):
    brand_id: str = Field(min_length=1, max_length=128)
    content_type: str = Field(pattern=SLUG)
    platform: str = Field(pattern=SLUG)
    language: str = Field(pattern=r"^[a-z]{2,3}$")
    min_scores: dict[str, float] | None = Field(default=None, description="empty: lift the limit")
    min_raters: int | None = Field(default=None, ge=1, le=20)
    reason: str = Field(min_length=5, max_length=500)
    name: str = Field(min_length=3, max_length=120, description="the name of the person who sets it")


# ---- other languages and Shorts ------------------------------------------------------------------------------------------------
class DerivedLine(_Out):
    key: str
    label: str
    text: str


class DerivedTerm(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    source: str = Field(min_length=1, max_length=80)
    target: str = Field(min_length=1, max_length=80)


class DerivedPart(_Out):
    key: str
    label: str
    text: str
    seconds: float


class DerivedChoice(_Out):
    number: int
    heading: str
    seconds: float


class CutCheck(_Out):
    key: str
    ok: bool
    text: str


class CutWindow(_Out):
    key: str
    start_ms: int
    end_ms: int


class DerivedCut(_Out):
    """A Short that was cut out of the stored film: its files, what was taken and the checks of exactly this file."""

    files: dict[str, str] = Field(description="video, srt, vtt, poster: content hashes")
    film_sha256: str
    windows: list[CutWindow]
    synthetic: bool
    checks: list[CutCheck]


class DerivedBody(_Out):
    """A translation has words, terms, a translator and subtitles; the plan of a Short has parts, points and its length."""

    words: dict[str, str] = Field(default_factory=dict)
    terms: list[DerivedTerm] = Field(default_factory=list)
    translator: str | None = None
    subtitles: str | None = None
    parts: list[DerivedPart] = Field(default_factory=list)
    points: list[int] = Field(default_factory=list)
    choices: list[DerivedChoice] = Field(default_factory=list)
    seconds: float | None = None
    most_seconds: float | None = None
    cut: DerivedCut | None = None


class DerivedVersion(_Out):
    derived_id: str
    revision: int
    content_id: str
    content_version: int
    piece_sha256: str
    kind: Literal["translation", "short"]
    language: str
    language_label: str
    body: DerivedBody
    problems: list[str]
    state: Literal["draft", "accepted", "rejected"]
    outdated: bool
    made_by: str
    created_at: str
    decided_by: str | None
    decided_at: str | None
    decision_note: str | None
    request_id: str | None
    decide_blocked: str | None


class DerivedGuide(_Out):
    language: str
    name: str
    text: str


class DerivedView(_Out):
    content_id: str
    language: str
    lines: list[DerivedLine]
    sample: bool
    languages: list[KeyLabel]
    translations: list[DerivedVersion]
    word_lists: dict[str, list[DerivedTerm]] = Field(description="per language: the terms of the brand from its accepted translations")
    guides: list[DerivedGuide] = Field(description="the guides of the brand for the region of this piece, one per language")
    shorts: list[DerivedVersion]
    short_choices: list[DerivedChoice]
    short_reason: str | None
    can_change: bool
    why_not: str | None


class TranslationIn(_In):
    language: str = Field(pattern=r"^[a-z]{2,3}$")
    words: dict[str, str] = Field(min_length=1, max_length=120)
    terms: list[DerivedTerm] = Field(default_factory=list, max_length=100)
    translator: str = Field(min_length=3, max_length=120, description="the person who translated it; no model translates here")


class ShortPlanIn(_In):
    points: list[int] | None = Field(default=None, max_length=30, description="empty: as many whole points as fit")


class ShortCutIn(_In):
    revision: int = Field(ge=1)


class DerivedDecisionIn(_In):
    revision: int = Field(ge=1)
    accept: bool
    note: str = Field(min_length=5, max_length=1000)


# ---- feedback --------------------------------------------------------------------------------------------------------------
class FeedbackAverage(_Out):
    key: str
    label: str
    mean: float | None = Field(description="empty: nobody scored this point")
    ratings: int
    enough: bool = Field(description="false: too few people to conclude anything")


class FeedbackStep(_Out):
    """How a version was made, as its own records say. An empty field was not recorded."""

    step: str | None
    name: str | None
    agent: str | None
    workflow: str | None
    instruction: str | None
    instruction_sha256: str | None
    prompt_version: str | None
    prompt_sha256: str | None
    provider: str | None
    model: str | None
    kind: str | None


class FeedbackEntry(_Out):
    feedback_id: str
    content_id: str
    content_version: int
    piece_sha256: str
    run_id: str | None
    content_type: str
    scores: dict[str, int]
    verdict: Literal["use", "do_not_use"] | None
    correct_part: str | None
    correct_wrong: str | None
    correct_right: str | None
    wish: str | None
    example: Literal["good", "bad"] | None
    example_why: str | None
    made_by: list[FeedbackStep]
    sources: list[str]
    practice: bool
    given_by: str
    created_at: str


class FeedbackDecision(_Out):
    decision: str
    note: str | None
    at: str


class FeedbackView(_Out):
    content_id: str
    version: int
    piece_sha256: str | None
    dimensions: list[KeyLabel]
    parts: list[KeyLabel]
    averages: list[FeedbackAverage]
    entries: list[FeedbackEntry]
    decisions: list[FeedbackDecision] = Field(description="approvals, rejections and change requests people gave on this piece")
    made_by: list[FeedbackStep]
    can_give: bool
    why_not: str | None


class FeedbackIn(_In):
    version: int = Field(ge=1, le=1000)
    piece_sha256: str = Field(pattern=SHA)
    scores: dict[str, int] = Field(default_factory=dict)
    verdict: Literal["use", "do_not_use"] | None = None
    correct_part: Literal["title", "words", "picture", "voice", "captions", "cta", "other"] | None = None
    correct_wrong: str | None = Field(default=None, max_length=2000)
    correct_right: str | None = Field(default=None, max_length=2000)
    wish: str | None = Field(default=None, min_length=3, max_length=2000)
    example: Literal["good", "bad"] | None = None
    example_why: str | None = Field(default=None, min_length=5, max_length=500)


class FeedbackInstruction(_Out):
    step: str
    instruction: str
    ratings: int
    overall: float | None
    enough: bool


class FeedbackCorrection(_Out):
    content_id: str
    part: str
    wrong: str | None
    right: str
    at: str


class FeedbackWish(_Out):
    content_id: str
    wish: str
    at: str


class FeedbackExample(_Out):
    content_id: str
    content_type: str
    label: Literal["good", "bad"]
    why: str
    at: str


class FeedbackSummary(_Out):
    brand_id: str
    entries: int
    practice: int = Field(description="entries about practice pieces; they count nowhere else here")
    averages: list[FeedbackAverage]
    by_instruction: list[FeedbackInstruction]
    corrections: list[FeedbackCorrection]
    wishes: list[FeedbackWish]
    examples: list[FeedbackExample]


def call(fn: Any, *a: Any, **kw: Any) -> Any:
    try:
        return fn(*a, **kw)
    except ClientError as e:
        raise SandboxError(e.status, e.code, e.message, details=e.details) from None


def posted(svc: Any, p: Principal, request: Request, body: BaseModel | None, model: type[BaseModel], fn: Any) -> JSONResponse:
    """The usual rule of a POST here: an ``Idempotency-Key``, and the same key with the same request gives the same answer."""
    key = request.headers.get("Idempotency-Key")
    if not key or not key.strip() or len(key) > 200:
        raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
    op = f"content:{request.url.path}"
    h = hashlib.sha256(json.dumps({"op": op, "body": body.model_dump(mode="json") if body else None}, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    with svc.state.key_lock(p.scope.tenant_id, op, key):
        if (prior := svc._check_idem(p, op, key, h)) is not None:
            return JSONResponse(status_code=prior[0], content=prior[1])
        out = model.model_validate(call(fn)).model_dump(mode="json")
        svc._save_idem(p, op, key, h, 200, out)
        return JSONResponse(status_code=200, content=out)


def build_passport_router(svc: Any) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1", tags=["content"], responses=STANDARD_ERRORS)
    passports, related, corrections = (c(svc.db, svc.settings) for c in (Passports, RelatedContent, Corrections))
    native, quality, feedback, derived = (c(svc.db, svc.settings) for c in (NativeVersions, Calibration, ContentFeedback, DerivedVersions))
    own, broadcasts = OwnPosts(svc.db, svc.settings), Broadcasts(svc.db, svc.settings)

    def who(authorization: str | None) -> Principal:
        return svc.principal(authorization, client_ok=True)

    I, Q = "/content/items/{content_id}", "/quality"  # noqa: E741

    @r.get(I + "/passport", response_model=PassportView)
    def passport(content_id: str, tenant_id: str | None = None, authorization: str | None = Header(default=None)):
        return call(passports.view, who(authorization), content_id, tenant_id)

    @r.post(I + "/passport", response_model=PassportView)
    def record_passport(content_id: str, body: PassportRecordIn, request: Request, authorization: str | None = Header(default=None)):
        """Record the piece as it is now. A changed piece gets the next version and needs a new approval."""
        p = who(authorization)
        return posted(svc, p, request, body, PassportView, lambda: passports.record(p, content_id, body.passport_sha256))

    @r.get(I + "/related", response_model=RelatedView)
    def related_view(content_id: str, tenant_id: str | None = None, authorization: str | None = Header(default=None)):
        return call(related.view, who(authorization), content_id, tenant_id)

    @r.post(I + "/related", response_model=RelatedView)
    def related_add(content_id: str, body: RelationIn, request: Request, authorization: str | None = Header(default=None)):
        p = who(authorization)
        return posted(svc, p, request, body, RelatedView, lambda: related.add(p, content_id, body.to_content, body.kind, body.reason))

    @r.post(I + "/related/propose", response_model=RelatedView)
    def related_propose(content_id: str, request: Request, authorization: str | None = Header(default=None)):
        p = who(authorization)
        return posted(svc, p, request, None, RelatedView, lambda: related.propose(p, content_id))

    @r.post(I + "/related/{relation_id}/decision", response_model=RelatedView)
    def related_decide(content_id: str, relation_id: str, body: RelationDecisionIn, request: Request,
                       authorization: str | None = Header(default=None)):
        p = who(authorization)
        return posted(svc, p, request, body, RelatedView, lambda: related.decide(p, content_id, relation_id, body.accept))

    # ---- posts of their own: the overview of a week, a question to the audience ---------------------------------------------
    P = "/content/posts"

    def parts(body: PollParts | OverviewParts | DigestParts) -> dict[str, Any]:
        return body.model_dump(mode="json", exclude={"brand_id", "revision", "week", "day", "platform"})

    @r.get(P, response_model=OwnPostsView)
    def own_posts(brand_id: str | None = Query(default=None, max_length=128), tenant_id: str | None = None,
                  authorization: str | None = Header(default=None)):
        return call(own.view, who(authorization), brand_id, tenant_id)

    @r.post(P + "/overview", response_model=OwnPostsView)
    def own_overview(body: OverviewIn, request: Request, authorization: str | None = Header(default=None)):
        """Join published pieces of a week with their links. Nothing is published by it."""
        p = who(authorization)
        return posted(svc, p, request, body, OwnPostsView, lambda: own.overview(p, body.brand_id, week=body.week.isoformat(), **parts(body)))

    @r.post(P + "/overview/{post_id}", response_model=OwnPostsView)
    def own_overview_change(post_id: str, body: OverviewChangeIn, request: Request, authorization: str | None = Header(default=None)):
        p = who(authorization)
        return posted(svc, p, request, body, OwnPostsView, lambda: own.change(p, body.brand_id, post_id, body.revision, overview=parts(body)))

    @r.post(P + "/digest", response_model=OwnPostsView)
    def own_digest(body: DigestIn, request: Request, authorization: str | None = Header(default=None)):
        """Join the approved news of a day word for word, each with its day and its sources. Nothing is published by it."""
        p = who(authorization)
        return posted(svc, p, request, body, OwnPostsView, lambda: own.digest(p, body.brand_id, body.day.isoformat(), parts(body)))

    @r.post(P + "/digest/{post_id}", response_model=OwnPostsView)
    def own_digest_change(post_id: str, body: DigestChangeIn, request: Request, authorization: str | None = Header(default=None)):
        p = who(authorization)
        return posted(svc, p, request, body, OwnPostsView, lambda: own.change(p, body.brand_id, post_id, body.revision, digest=parts(body)))

    @r.post(P + "/question", response_model=OwnPostsView)
    def own_question(body: PollIn, request: Request, authorization: str | None = Header(default=None)):
        """A question to the audience. A person posts it by hand after its approval."""
        p = who(authorization)
        return posted(svc, p, request, body, OwnPostsView, lambda: own.question(p, body.brand_id, body.platform, parts(body)))

    @r.post(P + "/question/{post_id}", response_model=OwnPostsView)
    def own_question_change(post_id: str, body: PollChangeIn, request: Request, authorization: str | None = Header(default=None)):
        p = who(authorization)
        return posted(svc, p, request, body, OwnPostsView, lambda: own.change(p, body.brand_id, post_id, body.revision, question=parts(body)))

    @r.post(P + "/{post_id}/ask", response_model=OwnPostsView)
    def own_ask(post_id: str, body: OwnPostRevisionIn, request: Request, authorization: str | None = Header(default=None)):
        p = who(authorization)
        return posted(svc, p, request, body, OwnPostsView, lambda: own.ask(p, body.brand_id, post_id, body.revision))

    @r.post(P + "/{post_id}/withdraw", response_model=OwnPostsView)
    def own_withdraw(post_id: str, body: OwnPostWithdrawIn, request: Request, authorization: str | None = Header(default=None)):
        p = who(authorization)
        return posted(svc, p, request, body, OwnPostsView, lambda: own.withdraw(p, body.brand_id, post_id, body.revision, body.note))

    # ---- the preparation of a live broadcast; the application starts none -----------------------------------------------------
    def broadcast(body: BroadcastParts) -> dict[str, Any]:
        return body.model_dump(mode="json", exclude={"brand_id", "revision"})

    @r.get(P + "/broadcasts", response_model=BroadcastsView)
    def broadcast_list(brand_id: str | None = Query(default=None, max_length=128), tenant_id: str | None = None,
                       authorization: str | None = Header(default=None)):
        return call(broadcasts.view, who(authorization), brand_id, tenant_id)

    @r.post(P + "/broadcasts", response_model=BroadcastsView)
    def broadcast_make(body: BroadcastIn, request: Request, authorization: str | None = Header(default=None)):
        """Write down how a live broadcast is prepared. A person goes live, never the application."""
        p = who(authorization)
        return posted(svc, p, request, body, BroadcastsView, lambda: broadcasts.make(p, body.brand_id, broadcast(body)))

    @r.post(P + "/broadcasts/{plan_id}", response_model=BroadcastsView)
    def broadcast_change(plan_id: str, body: BroadcastChangeIn, request: Request, authorization: str | None = Header(default=None)):
        p = who(authorization)
        return posted(svc, p, request, body, BroadcastsView, lambda: broadcasts.change(p, body.brand_id, plan_id, body.revision, broadcast(body)))

    @r.post(P + "/broadcasts/{plan_id}/check", response_model=BroadcastsView)
    def broadcast_check(plan_id: str, body: BroadcastCheckIn, request: Request, authorization: str | None = Header(default=None)):
        p = who(authorization)
        return posted(svc, p, request, body, BroadcastsView, lambda: broadcasts.check(p, body.brand_id, plan_id, body.revision, body.key, body.done, body.note))

    @r.post(P + "/broadcasts/{plan_id}/decision", response_model=BroadcastsView)
    def broadcast_decision(plan_id: str, body: BroadcastDecisionIn, request: Request, authorization: str | None = Header(default=None)):
        """Another person says that the broadcast is prepared, or gives it back. It starts nothing."""
        p = who(authorization)
        return posted(svc, p, request, body, BroadcastsView, lambda: broadcasts.decide(
            p, body.brand_id, plan_id, body.revision, body.sha256, body.prepared, body.note))

    @r.post(P + "/broadcasts/{plan_id}/withdraw", response_model=BroadcastsView)
    def broadcast_withdraw(plan_id: str, body: OwnPostWithdrawIn, request: Request, authorization: str | None = Header(default=None)):
        p = who(authorization)
        return posted(svc, p, request, body, BroadcastsView, lambda: broadcasts.withdraw(p, body.brand_id, plan_id, body.revision, body.note))

    # ---- corrections ------------------------------------------------------------------------------------------------------
    @r.get("/content/corrections", response_model=CorrectionList)
    def correction_list(content_id: str | None = Query(default=None, pattern=CID), brand_id: str | None = Query(default=None, max_length=128),
                        tenant_id: str | None = None, authorization: str | None = Header(default=None)):
        return call(corrections.list, who(authorization), content_id=content_id, brand_id=brand_id, tenant_id=tenant_id)

    @r.get("/content/corrections/{correction_id}", response_model=CorrectionOut)
    def correction(correction_id: str, tenant_id: str | None = None, authorization: str | None = Header(default=None)):
        return call(corrections.get, who(authorization), correction_id, tenant_id)

    @r.post(I + "/corrections", response_model=CorrectionOut)
    def correction_open(content_id: str, body: CorrectionIn, request: Request, authorization: str | None = Header(default=None)):
        """Record a mistake: approvals of the piece end, unsent work of the same property waits, everything that depends on it is listed."""
        p = who(authorization)
        return posted(svc, p, request, body, CorrectionOut, lambda: corrections.open(
            p, content_id, kind=body.kind, remedy=body.remedy, wrong=body.what_is_wrong, right=body.what_is_right))

    @r.post("/content/corrections/{correction_id}/items/{item_id}", response_model=CorrectionOut)
    def correction_item(correction_id: str, item_id: str, body: CorrectionItemIn, request: Request,
                        authorization: str | None = Header(default=None)):
        p = who(authorization)
        return posted(svc, p, request, body, CorrectionOut, lambda: corrections.done(
            p, correction_id, item_id, note=body.note, observed_at=body.observed_at, evidence=body.evidence, needed=body.needed))

    @r.post("/content/corrections/{correction_id}/close", response_model=CorrectionOut)
    def correction_close(correction_id: str, body: CorrectionCloseIn, request: Request, authorization: str | None = Header(default=None)):
        p = who(authorization)
        return posted(svc, p, request, body, CorrectionOut, lambda: corrections.close(p, correction_id, body.note))

    # ---- native versions -------------------------------------------------------------------------------------------------------
    @r.get(I + "/native", response_model=NativeView)
    def native_view(content_id: str, tenant_id: str | None = None, authorization: str | None = Header(default=None)):
        return call(native.view, who(authorization), content_id, tenant_id)

    @r.post(I + "/native", response_model=NativeView)
    def native_make(content_id: str, body: NativeMakeIn, request: Request, authorization: str | None = Header(default=None)):
        p = who(authorization)
        return posted(svc, p, request, body, NativeView, lambda: native.make(p, content_id, body.platform, body.format, body.language))

    @r.post(I + "/native-settings", response_model=NativeView)
    def native_settings(content_id: str, body: NativeSettingsIn, request: Request, authorization: str | None = Header(default=None)):
        p = who(authorization)
        return posted(svc, p, request, body, NativeView, lambda: native.set_profile(
            p, content_id, body.platform, body.format, body.settings, whole_brand=body.whole_brand, note=body.note))

    @r.post(I + "/native/{native_id}/edit", response_model=NativeView)
    def native_edit(content_id: str, native_id: str, body: NativeEditIn, request: Request, authorization: str | None = Header(default=None)):
        p = who(authorization)
        return posted(svc, p, request, body, NativeView, lambda: native.edit(
            p, content_id, native_id, body.revision, body.body.model_dump(exclude_unset=True)))

    @r.post(I + "/native/{native_id}/withdraw", response_model=NativeView)
    def native_withdraw(content_id: str, native_id: str, body: NativeWithdrawIn, request: Request,
                        authorization: str | None = Header(default=None)):
        p = who(authorization)
        return posted(svc, p, request, body, NativeView, lambda: native.withdraw(p, content_id, native_id, body.revision, body.note))

    @r.post(I + "/native/{native_id}/ask", response_model=NativeView)
    def native_ask(content_id: str, native_id: str, body: NativeRevisionIn, request: Request, authorization: str | None = Header(default=None)):
        """Ask for the approval of exactly this revision; it is decided with ``POST /approvals/{approval_id}/decision``."""
        p = who(authorization)
        return posted(svc, p, request, body, NativeView, lambda: native.ask(p, content_id, native_id, body.revision))

    # ---- other languages and Shorts ------------------------------------------------------------------------------------------------
    @r.get(I + "/derived", response_model=DerivedView)
    def derived_view(content_id: str, tenant_id: str | None = None, authorization: str | None = Header(default=None)):
        return call(derived.view, who(authorization), content_id, tenant_id)

    @r.post(I + "/derived/translation", response_model=DerivedView)
    def derived_translate(content_id: str, body: TranslationIn, request: Request, authorization: str | None = Header(default=None)):
        """Store a translation a person wrote, line by line. It is checked and waits for another person."""
        p = who(authorization)
        return posted(svc, p, request, body, DerivedView, lambda: derived.translate(
            p, content_id, body.language, body.words, [t.model_dump() for t in body.terms], body.translator))

    @r.post(I + "/derived/short", response_model=DerivedView)
    def derived_short(content_id: str, body: ShortPlanIn, request: Request, authorization: str | None = Header(default=None)):
        """Plan a Short from the finished long video. Nothing is rendered or ordered."""
        p = who(authorization)
        return posted(svc, p, request, body, DerivedView, lambda: derived.cut(p, content_id, body.points))

    @r.post(I + "/derived/{derived_id}/cut", response_model=DerivedView)
    def derived_cut(content_id: str, derived_id: str, body: ShortCutIn, request: Request, authorization: str | None = Header(default=None)):
        """Cut the planned Short out of the stored film. Nothing is ordered; another person watches and accepts the file."""
        p = who(authorization)
        return posted(svc, p, request, body, DerivedView, lambda: derived.cut_film(
            p, content_id, derived_id, body.revision, correlation_id=getattr(request.state, "correlation_id", "derived")))

    @r.post(I + "/derived/{derived_id}/decision", response_model=DerivedView)
    def derived_decide(content_id: str, derived_id: str, body: DerivedDecisionIn, request: Request, authorization: str | None = Header(default=None)):
        p = who(authorization)
        return posted(svc, p, request, body, DerivedView, lambda: derived.decide(p, content_id, derived_id, body.revision, body.accept, body.note))

    # ---- feedback -----------------------------------------------------------------------------------------------------------------
    @r.get(I + "/feedback", response_model=FeedbackView)
    def feedback_view(content_id: str, tenant_id: str | None = None, authorization: str | None = Header(default=None)):
        return call(feedback.view, who(authorization), content_id, tenant_id)

    @r.post(I + "/feedback", response_model=FeedbackView)
    def feedback_give(content_id: str, body: FeedbackIn, request: Request, authorization: str | None = Header(default=None)):
        """Say what is good or wrong about exactly this version. It changes neither the piece nor its approval."""
        p = who(authorization)
        return posted(svc, p, request, body, FeedbackView, lambda: feedback.give(p, content_id, **body.model_dump()))

    @r.get(Q + "/feedback", response_model=FeedbackSummary)
    def feedback_summary(brand_id: str | None = Query(default=None, max_length=128), tenant_id: str | None = None,
                         authorization: str | None = Header(default=None)):
        return call(feedback.brand_view, who(authorization), brand_id, tenant_id)

    # ---- quality ------------------------------------------------------------------------------------------------------------------
    @r.get(Q + "/calibration", response_model=CalibrationView)
    def calibration(brand_id: str | None = Query(default=None, max_length=128), tenant_id: str | None = None,
                    authorization: str | None = Header(default=None)):
        return call(quality.view, who(authorization), brand_id, tenant_id)

    @r.post(Q + "/rubrics", response_model=CalibrationView)
    def rubric(body: RubricIn, request: Request, authorization: str | None = Header(default=None)):
        p = who(authorization)
        return posted(svc, p, request, body, CalibrationView, lambda: quality.adopt(
            p, body.brand_id, body.content_type, [c.model_dump() for c in body.criteria]))

    @r.post(Q + "/ratings", response_model=CalibrationView)
    def rating(body: QualityRatingIn, request: Request, authorization: str | None = Header(default=None)):
        p = who(authorization)
        return posted(svc, p, request, body, CalibrationView, lambda: quality.rate(
            p, body.brand_id, body.content_id, body.piece_sha256, body.scores, promise_kept=body.promise_kept, use_it=body.use_it, note=body.note))

    @r.post(Q + "/examples", response_model=CalibrationView)
    def example(body: ExampleIn, request: Request, authorization: str | None = Header(default=None)):
        p = who(authorization)
        return posted(svc, p, request, body, CalibrationView, lambda: quality.example(p, body.brand_id, body.content_id, body.label, body.why))

    @r.post(Q + "/limits", response_model=CalibrationView)
    def limit(body: LimitIn, request: Request, authorization: str | None = Header(default=None)):
        p = who(authorization)
        return posted(svc, p, request, body, CalibrationView, lambda: quality.limit(
            p, body.brand_id, body.content_type, body.platform, body.language, min_scores=body.min_scores, min_raters=body.min_raters,
            reason=body.reason, name=body.name))

    return r


__all__ = ["build_passport_router", "call", "posted"]
