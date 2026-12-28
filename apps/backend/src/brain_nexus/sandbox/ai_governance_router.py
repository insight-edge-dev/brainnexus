"""AI review of finished pieces, the rules for content, and the evidence reports of a release (Mission 47, PROPOSED ADR-0080; migration 0129).

* ``/sandbox/v1/ai-review/brands/{brand_id}``   what a named person set for a brand: off, review, routine
* ``/sandbox/v1/ai-review/pieces/{run_id}``     who made a piece, who checked it, what was found
* ``/sandbox/v1/ai-review/pieces/{run_id}/listened``  one person listened to a spoken piece that waits for nothing else
* ``/sandbox/v1/platform/content-rules``        versions of the rules; written by a Super Admin, approved by another person
* ``/sandbox/v1/platform/ai-reviews/releases``     what the three agents said about each exact release; a Super Admin can ask them on a development computer
* ``/sandbox/v1/platform/ai-reviews/money``        what the platform itself pays for these looks; allowed and ended by a Super Admin
* ``/sandbox/v1/platform/ai-responsibilities``     the twelve responsibilities, which agent has each, and what it did in the last 30 days
* ``/sandbox/v1/platform/standing-roles``           who builds, checks and lets go of a release until somebody ends it (counts with part 5 of the amendment)
* ``/sandbox/v1/platform/releases/{id}/readiness`` the evidence for the two people who check a release

Nothing here approves a piece, publishes, or decides a check of a release. No verdict can be written over this API.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, Path, Query
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.core.ai_governance import AiGovernance
from brain_nexus.core.ai_responsibilities import AiResponsibilities
from brain_nexus.core.compliance_policies import CompliancePolicies
from brain_nexus.core.contracts import AnswerTimestamp
from brain_nexus.core.release_ai_reviews import ReleaseReviews
from brain_nexus.core.release_readiness import ReleaseReadiness
from brain_nexus.core.release_review_money import ReleaseMoney
from brain_nexus.core.standing_roles import StandingRoles
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.owner_decision_router import _call

Auth = Annotated[str | None, Header()]
Id = Annotated[str, Path(pattern=r"^[0-9a-fA-F-]{36}$")]
Client = Annotated[str | None, Query(max_length=64, description="a client, for the platform's team")]
Mode = Literal["OFF", "REVIEW", "ROUTINE"]
Kind = Literal["REVIEW", "VERIFY", "COMPLIANCE"]
Phrase = Annotated[str, Field(min_length=2, max_length=200)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AiReviewModeIn(_In):
    mode: Mode
    person_name: str = Field(min_length=3, max_length=120)
    accept: bool = Field(description="the sentence of this mode was read and confirmed")
    days: int | None = Field(default=None, ge=1, le=3650, description="only for ROUTINE; null: until somebody ends it")


class AiReviewLast(BaseModel):
    mode: Mode
    person_name: str
    since: AnswerTimestamp
    until: AnswerTimestamp | None


class AiReviewStatements(BaseModel):
    off: str
    review: str
    routine: str


class AiReviewSetting(BaseModel):
    brand_id: str
    mode: Mode = Field(description="what counts now")
    ended: bool = Field(description="routine operation is over; the checks go on, a person decides")
    last: AiReviewLast | None
    may_change: bool
    statements: AiReviewStatements


class AiReviewCheck(BaseModel):
    id: str
    state: Literal["pass", "not_needed", "hold", "block"]
    text: str


class AiReviewFinding(BaseModel):
    excerpt: str
    rule: str
    what: str
    action: str


class AiReviewMaker(BaseModel):
    role_id: str


class AiReviewVerdict(BaseModel):
    kind: Kind
    title: str
    role_id: str
    result: Literal["PASS", "HOLD", "BLOCK", "MISSING"]
    simulated: bool
    at: AnswerTimestamp | None
    until: AnswerTimestamp | None
    reasons: list[str]
    found: list[AiReviewFinding]
    checks: list[AiReviewCheck]
    model: str | None = Field(description="for the platform's team only")
    same_model_as_maker: bool | None = Field(description="for the platform's team only")


class AiPieceListenedIn(_In):
    asset_sha256: str = Field(pattern=r"^[0-9a-f]{64}$", description="the version that was heard")
    person_name: str = Field(min_length=3, max_length=120)
    accept: bool = Field(description="the sentence was read and confirmed")


class AiPieceListening(BaseModel):
    needed: bool = Field(description="everything else is in order: one person has to listen to this spoken piece, and no more")
    may: bool
    statement: str
    asset_sha256: str | None
    heard: bool
    person_name: str | None = Field(description="null when it was confirmed with the approval of the piece")
    at: AnswerTimestamp | None


class AiReviewOfPiece(BaseModel):
    run_id: str
    mode: Mode
    checked: bool
    simulated: bool = Field(description="made by a simulated model: no real review")
    goes_on: Literal["routine", "rehearsal", "person"]
    why: list[str] = Field(description="why a person decides")
    makers: list[AiReviewMaker]
    checks: list[AiReviewVerdict]
    earlier: int
    publishing: str
    listening: AiPieceListening


class ContentRuleIn(_In):
    for_tenant: str | None = Field(default=None, max_length=64)
    for_brand: str | None = Field(default=None, max_length=128)
    category: str = Field(pattern=r"^[a-z][a-z_]{1,39}$")
    language: Literal["en", "hi"]
    title: str = Field(min_length=5, max_length=160)
    allowed: list[Phrase] = Field(default_factory=list, max_length=100)
    forbidden: list[Phrase] = Field(default_factory=list, max_length=200)
    notice_required: bool
    action: Literal["HOLD", "BLOCK"]


class ContentRuleDecisionIn(_In):
    decision: Literal["approved", "refused", "ended"]
    policy_sha256: str = Field(pattern=r"^[0-9a-f]{64}$", description="the version that was read")
    person_name: str = Field(min_length=3, max_length=120)
    person_role: str = Field(min_length=3, max_length=120)
    reason: str = Field(min_length=5, max_length=1000)
    days: int | None = Field(default=None, ge=1, le=3650, description="null: until it is ended or replaced")
    qualification_stated: str | None = Field(default=None, min_length=5, max_length=300, description="as stated; the platform did not verify it")
    qualification_stated_by: str | None = Field(default=None, min_length=3, max_length=120)


class ContentRule(BaseModel):
    policy_id: str
    for_tenant: str | None
    for_brand: str | None
    category: str
    language: Literal["en", "hi"]
    version: int
    title: str
    allowed: list[str]
    forbidden: list[str]
    notice_required: bool
    action: Literal["HOLD", "BLOCK"]
    policy_sha256: str
    created_at: AnswerTimestamp
    written_by: str
    state: Literal["draft", "approved", "replaced", "over", "refused", "ended"]
    valid_until: AnswerTimestamp | None
    person_name: str | None
    person_role: str | None
    qualification_stated: str | None
    qualification_stated_by: str | None
    reason: str | None
    decided_at: AnswerTimestamp | None
    may_decide: bool
    may_end: bool


class ContentRules(BaseModel):
    items: list[ContentRule]
    you: Literal["platform_admin", "financial_reviewer"]
    may_write: bool
    always_refused: list[str]


class ReadinessItem(BaseModel):
    id: str
    title: str
    state: Literal["there", "missing", "problem"]
    text: str
    ref: str | None


class ReadinessReport(BaseModel):
    report_id: str
    gate: Literal["T19", "T47"]
    for_person: str
    items: list[ReadinessItem]
    missing: list[str]
    report_sha256: str
    manifest_sha256: str | None
    for_this_build: bool
    complete: bool = Field(description="nothing is missing. It is no decision")
    created_at: AnswerTimestamp


class ReleaseReadinessOut(BaseModel):
    release_id: str
    name: str
    note: str
    reports: list[ReadinessReport]


class ReleaseAgentLook(BaseModel):
    role: Literal["reviewer", "verifier", "security"]
    title: str
    role_id: str
    result: Literal["pass", "hold", "block", "no_answer", "missing"]
    simulated: bool = Field(description="made by a stand-in model: no real look")
    at: AnswerTimestamp | None
    until: AnswerTimestamp | None
    evidence: list[str]
    findings: str
    uncertainty: str
    checks: list[AiReviewCheck]
    found: list[AiReviewFinding]


class ReleaseLooks(BaseModel):
    change_id: str
    commit: str
    at: AnswerTimestamp
    files: int
    kinds: list[str]
    reviews: list[ReleaseAgentLook]


class ReleaseLooksList(BaseModel):
    items: list[ReleaseLooks]


class ReleaseReviewMoney(BaseModel):
    state: Literal["allowed", "missing", "ended", "waits"] = Field(description="waits: used up in this month, or the prices changed")
    ready: bool = Field(description="the agents may ask a real model now")
    closed_because: str | None = Field(description="why nothing at all may be ordered on this installation")
    month_microcredits: int | None
    release_microcredits: int | None
    used_microcredits: int
    most_microcredits: int
    person_name: str | None
    since: AnswerTimestamp | None
    code_needed: bool
    command: str | None


class ReleaseReviewMoneyIn(_In):
    month_microcredits: int = Field(ge=1, le=1_500_000_000)
    release_microcredits: int = Field(ge=1, le=1_500_000_000)
    full_name: str = Field(min_length=3, max_length=120)
    reason: str = Field(min_length=3, max_length=300)
    code: str | None = Field(default=None, max_length=40)


class ReleaseReviewMoneyEnd(_In):
    reason: str = Field(min_length=3, max_length=300)


class AiResponsibility(BaseModel):
    key: str
    title: str
    role_id: str
    capability_id: str
    agent: str
    does: str
    may: str
    given: str
    gives: str
    knows: str
    passes_on: str
    instructions: list[str] = Field(description="name and version of the instructions; none: fixed rules only")
    done: int
    held: int
    simulated: int = Field(description="made by a stand-in model: no real check")
    last_at: AnswerTimestamp | None
    checks: list[str]
    checks_known: bool
    checks_failed: list[str]
    state: Literal["works", "problem", "no_record"]


class AiResponsibilityList(BaseModel):
    days: int
    items: list[AiResponsibility]
    disagreements: int
    never_decided_by_ai: list[str]
    counts_as_check: bool = Field(description="verdicts take the place of the individual look at a routine piece")
    releases_count: bool = Field(description="the three agents take the place of a person for a routine release")
    checks: list[str]


Duty = Literal["builder", "first_check", "second_check", "release_go"]


class StandingRoleIn(_In):
    action: Literal["appoint", "confirm", "withdraw"]
    account: str | None = Field(default=None, min_length=1, max_length=200, description="only to appoint: an account of the platform's team")
    person_name: str | None = Field(default=None, min_length=3, max_length=120, description="only to appoint")
    own_name: str = Field(min_length=3, max_length=120, description="who decides this")
    accept: bool


class StandingRole(BaseModel):
    duty: Duty
    title: str
    state: Literal["open", "active", "suspended"]
    account: str | None
    person_name: str | None
    since: AnswerTimestamp | None
    looked_at: AnswerTimestamp | None
    why: list[str]


class StandingRoleList(BaseModel):
    in_force: bool = Field(description="false: people are named for each release, as before")
    people: list[str]
    duties: list[StandingRole]


def build_ai_governance_router(svc: Any) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1", tags=["ai-governance"], responses=STANDARD_ERRORS)
    ai, rules, ready = AiGovernance(svc.db, svc.settings), CompliancePolicies(svc.db, svc.settings), ReleaseReadiness(svc.db, svc.settings)

    @r.get("/ai-review/brands/{brand_id}", response_model=AiReviewSetting)
    def ai_review_setting(brand_id: str, tenant_id: Client = None, authorization: Auth = None) -> dict[str, Any]:
        return _call(ai.view, svc.principal(authorization), tenant_id, brand_id)

    @r.post("/ai-review/brands/{brand_id}", response_model=AiReviewSetting, status_code=201)
    def ai_review_set(brand_id: str, body: AiReviewModeIn, tenant_id: Client = None, authorization: Auth = None) -> dict[str, Any]:
        return _call(ai.set_mode, svc.principal(authorization), tenant_id, brand_id, **body.model_dump())

    @r.get("/ai-review/pieces/{run_id}", response_model=AiReviewOfPiece)
    def ai_review_of_piece(run_id: Id, tenant_id: Client = None, authorization: Auth = None) -> dict[str, Any]:
        return _call(ai.of_run, svc.principal(authorization), tenant_id, run_id)

    @r.post("/ai-review/pieces/{run_id}/listened", response_model=AiReviewOfPiece, status_code=201)
    def ai_piece_listened(run_id: Id, body: AiPieceListenedIn, tenant_id: Client = None, authorization: Auth = None) -> dict[str, Any]:
        from brain_nexus.workflows.automation.continuation import after_decision

        p = svc.principal(authorization)
        done = _call(ai.listened, p, tenant_id, run_id, **body.model_dump())
        after_decision(svc.db, done["tenant_id"], done["approval_id"])  # the automated run goes on by itself, as after an approval
        return _call(ai.of_run, p, tenant_id, run_id)

    @r.get("/platform/content-rules", response_model=ContentRules)
    def content_rules(authorization: Auth = None) -> dict[str, Any]:
        return _call(rules.view, svc.principal(authorization))

    @r.post("/platform/content-rules", response_model=ContentRules, status_code=201)
    def content_rule_write(body: ContentRuleIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(rules.draft, svc.principal(authorization), **body.model_dump())

    @r.post("/platform/content-rules/{policy_id}/decisions", response_model=ContentRules, status_code=201)
    def content_rule_decide(policy_id: Id, body: ContentRuleDecisionIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(rules.decide, svc.principal(authorization), policy_id, **body.model_dump())

    @r.get("/platform/releases/{release_id}/readiness", response_model=ReleaseReadinessOut)
    def release_readiness(release_id: Id, authorization: Auth = None) -> dict[str, Any]:
        return _call(ready.view, svc.principal(authorization), release_id)

    @r.post("/platform/releases/{release_id}/readiness", response_model=ReleaseReadinessOut, status_code=201)
    def release_readiness_prepare(release_id: Id, authorization: Auth = None) -> dict[str, Any]:
        return _call(ready.prepare, svc.principal(authorization), release_id)

    looks = ReleaseReviews(svc.db, svc.settings)

    @r.get("/platform/ai-reviews/releases", response_model=ReleaseLooksList)
    def release_looks(authorization: Auth = None) -> dict[str, Any]:
        return _call(looks.view, svc.principal(authorization))

    @r.post("/platform/ai-reviews/releases/{change_id}/look", response_model=ReleaseLooksList, status_code=201)
    def release_look_now(change_id: Id, authorization: Auth = None) -> dict[str, Any]:
        return _call(looks.ask_now, svc.principal(authorization), change_id)

    money = ReleaseMoney(svc.db, svc.settings)

    @r.get("/platform/ai-reviews/money", response_model=ReleaseReviewMoney)
    def release_review_money(authorization: Auth = None) -> dict[str, Any]:
        return _call(money.view, svc.principal(authorization))

    @r.post("/platform/ai-reviews/money", response_model=ReleaseReviewMoney, status_code=201)
    def release_review_money_allow(body: ReleaseReviewMoneyIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(money.allow, svc.principal(authorization), **body.model_dump())

    @r.post("/platform/ai-reviews/money/end", response_model=ReleaseReviewMoney, status_code=201)
    def release_review_money_end(body: ReleaseReviewMoneyEnd, authorization: Auth = None) -> dict[str, Any]:
        return _call(money.end, svc.principal(authorization), reason=body.reason)

    duties = StandingRoles(svc.db, svc.settings)

    @r.get("/platform/standing-roles", response_model=StandingRoleList)
    def standing_roles(authorization: Auth = None) -> dict[str, Any]:
        return _call(duties.view, svc.principal(authorization))

    @r.post("/platform/standing-roles/{duty}", response_model=StandingRoleList, status_code=201)
    def standing_role_change(duty: Duty, body: StandingRoleIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(duties.change, svc.principal(authorization), duty, **body.model_dump())

    twelve = AiResponsibilities(svc.db, svc.settings)

    @r.get("/platform/ai-responsibilities", response_model=AiResponsibilityList)
    def ai_responsibilities(authorization: Auth = None) -> dict[str, Any]:
        return _call(twelve.view, svc.principal(authorization))

    return r


__all__ = ["build_ai_governance_router"]
